"""📦 Pasar la información de la app de una instancia a otra con un solo CSV (`seccion,clave,valor`).

Al exportar y al importar se elige qué partes. Las listas (operaciones, señales, Chunckies, alertas, eventos, capturas y avisos) se
combinan: se añade lo que falta y lo que ya había se queda. Los ajustes se reemplazan, y con los activos y con los favoritos, cada
uno por su lado, se elige si añadirlos o reemplazarlos. Con las operaciones se elige si lo que ganaron o perdieron se suma al capital de aquí, y el
capital del archivo es una parte más; si no se trae, la curva se recalcula con el de aquí. Todo se puede deshacer hasta la
siguiente importación, aunque se reinicie la app, y lo que cambies después de importar se queda.

No viajan el tema de ntfy ni la clave de la IA (ni ningún otro secreto), el Modo Replay ni lo que la app descarga sola (velas, calendario
macro, sectores…). Este módulo NO importa streamlit.
"""
from __future__ import annotations

from collections import Counter
from contextlib import contextmanager
import copy
from datetime import datetime
import io
import json
import logging
import re
import threading
from typing import Callable

import pandas as pd

from escritura_atomica import escribir_texto_atomico
from nucleo import (
    ajustes_avanzados,
    ajustes_presets,
    capital_cuenta,
    capturas_portafolio,
    columnas_radar,
    config_escritura,
    config_persistencia,
    config_por_marco,
    eventos_macro,
    historial_notificaciones,
    ia_historial,
    motor_estado,
    movimientos_capital,
    pares,
    ticker_cache_disco,
)
from nucleo.esquema_heatmaps_macro import con_menu_de_mapas, menu_desde_filtros_hm
from nucleo.presets_manager import SECCIONES_PRESET, PresetManager
from nucleo.seguimiento_portafolio import MARCOS_LARGOS
from positions_manager import TZ_NY, PositionManager
from signal_history import COLUMNAS_HISTORIAL, SignalHistoryManager

VERSION = 1
COLUMNAS = ["seccion", "clave", "valor"]

# Orden y nombre de cada parte en la pantalla.
SECCIONES: dict[str, str] = {
    "operaciones": "💼 Posiciones abiertas",
    "diario": "📒 Diario de operaciones cerradas",
    "capital": "💰 Capital de la cuenta",
    "activos": "📡 Activos en Radar",
    "favoritos": "⭐ Favoritos",
    "ajustes": "⚙️ Ajustes",
    "chunckies": "🧩 Chunckies",
    "alertas": "🎯 Alertas de precio",
    "eventos": "📅 Eventos programados por ti",
    "senales": "📹 Señales grabadas",
    "portafolios": "💾 Portafolios guardados",
    "notificaciones": "🔔 Historial de notificaciones",
    "ia": "🤖 Historial de la IA",
}

# Lo que más ocupa y no cuenta para nada más: al exportar se elige desde cuándo. El Diario va siempre entero, porque de él
# salen el capital y su curva.
_CON_PERIODO = ("senales", "notificaciones", "ia")
PERIODOS: dict[str, pd.DateOffset | None] = {"todo": None, "1a": pd.DateOffset(years=1), "3m": pd.DateOffset(months=3)}

_SECRETAS = frozenset({"ntfy_tema"})
_REPLAY = frozenset({"modo_replay", "replay_ts_iso", "replay_operaciones_ficticias"})
# Claves de configuración que van en su propia parte, no en «Ajustes».
_CLAVES_ACTIVOS = ("tickers", "favoritos_ejecucion")
_APARTE = frozenset(
    {*_CLAVES_ACTIVOS, "capital", "alertas_precio_activas", "alertas_precio_disparadas", "eventos_macro"}
)
_MARCOS = config_escritura.MARCOS
MODOS_ACTIVOS = ("anadir", "reemplazar")
_TICKER = config_escritura._REGEX_TICKER

# Último precio de cada uno de esos activos (sin los que no se sepan).
PreciosDe = Callable[[list[str]], dict[str, float]]

_LOCK = threading.Lock()
_log = logging.getLogger(__name__)


_CLAVES_DESHACER = {
    "operaciones", "senales", "notificaciones", "portafolios", "chunckies", "config", "listas", "borradas", "desde", "partes",
}  # fmt: skip


class ErrorImportacion(ValueError):
    """El archivo no se puede importar (mensaje para el usuario)."""


def _json(valor) -> str:
    return json.dumps(valor, ensure_ascii=False, allow_nan=False)


def _leer_objeto(texto: str) -> dict | None:
    try:
        obj = json.loads(texto)
    except (ValueError, TypeError):
        return None
    return obj if isinstance(obj, dict) else None


def _sin_secretos(obj):
    if isinstance(obj, dict):
        return {k: _sin_secretos(v) for k, v in obj.items() if k not in _SECRETAS}
    if isinstance(obj, list):
        return [_sin_secretos(v) for v in obj]
    return obj


def _plural(n: int, uno: str, varios: str) -> str:
    return f"{n} {uno if n == 1 else varios}"


# ---------------------------------------------------------------------------
# Configuración como textos, igual que en user_config.csv
# ---------------------------------------------------------------------------


def _mapa_config(cfg: dict) -> dict[str, str]:
    filas = config_persistencia.filas_configuracion(cfg, efectos=False)
    df = pd.read_csv(io.StringIO(pd.DataFrame(filas).to_csv(index=False)), dtype=str, keep_default_na=False)
    return {str(k): str(v).strip() for k, v in zip(df["parametro"], df["valor"])}


def _es_ajuste(clave: str) -> bool:
    return clave not in _SECRETAS and clave not in _REPLAY and clave not in _APARTE


def _texto_sin_secretos(valor: str) -> str:
    """Los perfiles y ajustes por marco son JSON: se quita de dentro cualquier secreto."""
    if not any(s in valor for s in _SECRETAS):
        return valor
    try:
        return _json(_sin_secretos(json.loads(valor)))
    except (ValueError, TypeError):
        return ""


def _escribir_config(cambios: dict[str, str], retocar: Callable[[dict], None] | None = None) -> None:
    """Pone esos textos sobre la configuración actual, la guarda y se lo cuenta al motor. `retocar(cfg)` cambia las listas."""
    if not cambios and retocar is None:
        return
    with config_escritura._LOCK:
        actual = config_persistencia.cargar_configuracion()
        cfg = config_persistencia.configuracion_desde_mapa({**_mapa_config(actual), **cambios}) if cambios else actual
        if retocar is not None:
            retocar(cfg)
        config_persistencia.guardar_configuracion(cfg)
        foto = motor_estado.leer_foto_config()
        if isinstance(foto, dict) and isinstance(foto.get("params"), dict):
            motor_estado.guardar_foto_config(config_escritura.foto_desde_config(cfg, foto))
        motor_estado.marcar_config_externa("api")


# ---------------------------------------------------------------------------
# Exportar
# ---------------------------------------------------------------------------


# Cómo se cuenta cada parte en el pop-up de exportar (sin esto, solo se dice lo que pesa).
_UNIDADES = {
    "operaciones": ("operación", "operaciones"),
    "diario": ("operación", "operaciones"),
    "activos": ("activo", "activos"),
    "favoritos": ("favorito", "favoritos"),
    "chunckies": ("Chunckie", "Chunckies"),
    "alertas": ("alerta", "alertas"),
    "eventos": ("evento", "eventos"),
    "senales": ("señal", "señales"),
    "portafolios": ("portafolio", "portafolios"),
    "notificaciones": ("notificación", "notificaciones"),
    "ia": ("análisis", "análisis"),
}


_DE_OPERACIONES = ("operaciones", "diario")


def _portafolios_exportar(elegidas: set[str], ids: list[str]) -> list[dict]:
    """💾 Cada portafolio con su historia si van operaciones suyas (`ids`, las que se exportan); sin ninguna, como nuevo: ni lo
    que pasó con él ni tu dinero salen de aquí. 🏁 Uno cerrado va siempre entero: con copia de las operaciones que no se exportan."""
    van = set(ids)
    reales = [p for p in PositionManager.cargar_posiciones() if p.get("portafolio_id") and not p.get("ficticia")]
    con_ellas = {p["portafolio_id"] for p in reales if p["id"] in van}
    salida = []
    for c in filter(None, map(capturas_portafolio.normalizar, reversed(capturas_portafolio.listar()))):
        if c.get("cerrado"):
            salida.append(capturas_portafolio.con_copia_de(c, [p for p in reales if p["portafolio_id"] == c["id"] and p["id"] not in van]))
            continue
        if "diario" not in elegidas:
            # Lo que recuerda son operaciones cerradas: van con el Diario.
            c.pop("memoria", None)
        salida.append(c if c["id"] in con_ellas or c.get("memoria") else capturas_portafolio.como_nueva(c))
    return salida


def _portafolios_que_llegan(vienen: list[dict], cerradas: list[dict], con_diario: bool, capital: float, precios: dict[str, float]) -> list[dict]:
    """💾 Cada portafolio del archivo busca aquí sus operaciones, ya importadas: con ellas cuenta desde la primera; sin ninguna,
    se queda como recién abierto. `cerradas`: las del archivo; si no las quisiste (`con_diario`), uno en
    marcha llega sin lo que recuerda de las suyas. 🏁 Uno cerrado llega cerrado y entero, con copia de las que no se traen."""
    suyas: dict[str, list[dict]] = {}
    for p in PositionManager.cargar_posiciones():
        if p.get("portafolio_id") and not p.get("ficticia"):
            suyas.setdefault(p["portafolio_id"], []).append(p)
    salida = []
    for c in vienen:
        if c.get("cerrado"):
            faltan = [] if con_diario else [p for p in cerradas if p.get("portafolio_id") == c["id"]]
            salida.append(capturas_portafolio.con_copia_de(c, faltan))
            continue
        if cerradas and not con_diario:
            c = {k: v for k, v in c.items() if k != "memoria"}
        ops = suyas.get(c["id"]) or []
        if ops or c.get("memoria"):
            salida.append(capturas_portafolio.con_sus_operaciones(c, ops))
        else:
            salida.append(capturas_portafolio.como_nueva(c, capital, precios))
    return salida


def _filas_exportar(elegidas: set[str]) -> dict[str, list[tuple[str, str, str]]]:
    """Filas del CSV de cada parte pedida (sin las que están vacías)."""
    partes: dict[str, list[tuple[str, str, str]]] = {}
    if elegidas & {"operaciones", "diario"}:
        posiciones = PositionManager.cargar_posiciones()
        abiertas = {raiz for raiz, grupo in _por_operacion(posiciones).items() if _abierta(grupo)}
        for p in posiciones:
            sec = "operaciones" if _raiz(p) in abiertas else "diario"
            partes.setdefault(sec, []).append(("posicion", p["id"], _json(p)))
    if "diario" in elegidas:
        # 💵 Los depósitos y retiros van con el Diario, donde se ven.
        partes["diario"] = partes.get("diario", []) + [("movimiento", m["id"], _json(m)) for m in movimientos_capital.listar()]

    cfg = config_persistencia.cargar_configuracion()
    mapa = _mapa_config(cfg)
    partes["capital"] = [("capital", "capital", mapa.get("capital", ""))]
    partes["activos"] = [("activos", "tickers", mapa.get("tickers", ""))]
    if favoritos := mapa.get("favoritos_ejecucion"):
        partes["favoritos"] = [("activos", "favoritos_ejecucion", favoritos)]
    listas = ticker_cache_disco._leer_payload_cache_disco().get("listas_ui")
    if isinstance(listas, dict):
        partes["activos"] += [("lista", str(k), _json(v)) for k, v in listas.items() if isinstance(v, dict)]
    partes["ajustes"] = [("ajuste", k, _texto_sin_secretos(v)) for k, v in mapa.items() if _es_ajuste(k)]
    if "chunckies" in elegidas:
        partes["chunckies"] = [("chunckie", n, _json(_sin_secretos(i))) for n, i in PresetManager.cargar_presets().items()]
    partes["alertas"] = [
        ("alerta", e, _json(a)) for e in ("activas", "disparadas") for a in cfg.get(f"alertas_precio_{e}") or []
    ]
    partes["eventos"] = [
        ("evento", str(e.get("fecha") or ""), _json(e)) for e in _eventos_propios(cfg.get("eventos_macro"))
    ]
    if "senales" in elegidas:
        hist = SignalHistoryManager.cargar_historial(estricto=True)
        if not hist.empty:
            # A texto como en su propio CSV, para no guardar NaN.
            txt = pd.read_csv(io.StringIO(hist.to_csv(index=False)), dtype=str, keep_default_na=False)
            partes["senales"] = [
                ("senal", s["id"], _json({k: v for k, v in s.items() if v != ""})) for s in txt.to_dict(orient="records")
            ]
    if "portafolios" in elegidas:
        partes["portafolios"] = [
            ("portafolio", c["id"], _json(c)) for c in _portafolios_exportar(elegidas, [f[1] for s in _DE_OPERACIONES for f in partes.get(s) or []])
        ]
    if "notificaciones" in elegidas:
        partes["notificaciones"] = [
            ("notificacion", datetime.fromtimestamp(n["creada"], TZ_NY).isoformat(timespec="seconds"), _json(n))
            for n in historial_notificaciones.exportar()
        ]
    if "ia" in elegidas:
        partes["ia"] = [
            ("analisis_ia", datetime.fromtimestamp(a["creado"], TZ_NY).isoformat(timespec="seconds"), _json(a)) for a in ia_historial.exportar()
        ]
    return {s: partes[s] for s in SECCIONES if s in elegidas and partes.get(s)}


def _dia(fila: tuple[str, str, str]) -> str:
    """Día (NY) de una señal, notificación o análisis, o vacío si no se sabe."""
    tipo, clave, valor = fila
    return clave[:10] if tipo in ("notificacion", "analisis_ia") else str(json.loads(valor).get("fecha_ny") or "")[:10]


def _primer_dia(periodo: str) -> str:
    atras = PERIODOS[periodo]
    return "" if atras is None else (pd.Timestamp(datetime.now(TZ_NY).date()) - atras).strftime("%Y-%m-%d")


def _del_periodo(filas: list[tuple[str, str, str]], periodo: str) -> list[tuple[str, str, str]]:
    """Las de ese periodo y las que no tienen fecha."""
    desde = _primer_dia(periodo)
    return [f for f in filas if not (dia := _dia(f)) or dia >= desde] if desde else filas


def _csv(filas: list[tuple[str, str, str]], cabecera: bool = True) -> str:
    return pd.DataFrame(filas, columns=COLUMNAS).to_csv(index=False, header=cabecera)


def partes_exportables() -> list[dict]:
    """Lo que se puede exportar ahora mismo: cuánto hay de cada cosa y cuánto ocuparía (con `periodos`, según desde cuándo)."""

    def medida(sec: str, n: int, filas: list) -> dict:
        detalle = _plural(n, *_UNIDADES[sec]) if sec in _UNIDADES else ""
        return {"detalle": detalle, "bytes": len(_csv(filas, cabecera=False).encode("utf-8"))}

    salida, partes = [], _filas_exportar(set(SECCIONES))
    portafolios = [json.loads(v) for _, _, v in partes.get("portafolios") or []]
    # Los 🏁 cerrados van siempre enteros: no dependen de qué más se exporte.
    guardados = {c["id"] for c in portafolios if not c.get("cerrado")}
    for sec, filas in partes.items():
        n, enlazadas = len(filas), 0
        if sec in ("operaciones", "diario"):
            grupos = _por_operacion([json.loads(v) for t, _, v in filas if t == "posicion"])
            n, enlazadas = len(grupos), _enlaces(list(grupos.values()), guardados)
        elif sec in ("activos", "favoritos"):
            n = len([t for t in filas[0][2].split(",") if t.strip()])
        todo = medida(sec, n, filas)
        parte = {"id": sec, "etiqueta": SECCIONES[sec], **todo}
        if enlazadas:
            parte["enlazadas"] = enlazadas
        if sec == "portafolios" and len(guardados) < n:
            parte["cerrados"] = n - len(guardados)
        if sec in _CON_PERIODO:
            parte["periodos"] = {}
            for p in PERIODOS:
                suyas = _del_periodo(filas, p)
                parte["periodos"][p] = todo if len(suyas) == n else medida(sec, len(suyas), suyas)
        salida.append(parte)
    return salida


def exportar(secciones: list[str] | None = None, periodo: str = "todo") -> str:
    """CSV con esas partes de la información de la app (todas si no se dice cuáles). `periodo`: desde cuándo van las señales,
    las notificaciones y los análisis de la IA."""
    elegidas = set(SECCIONES if secciones is None else secciones) & set(SECCIONES)
    if not elegidas:
        raise ErrorImportacion("Elige al menos una parte para exportar.")
    filas: list[tuple[str, str, str]] = [
        ("warren", "version", str(VERSION)),
        ("warren", "exportado", datetime.now(TZ_NY).strftime("%Y-%m-%d %H:%M NY")),
    ]
    for sec, parte in _filas_exportar(elegidas).items():
        filas += _del_periodo(parte, periodo) if sec in _CON_PERIODO else parte
    return _csv(filas)


# ---------------------------------------------------------------------------
# Leer el archivo
# ---------------------------------------------------------------------------


def _leer(texto: str) -> dict[str, list[tuple[str, str]]]:
    """Filas del archivo por sección. También vale si Excel lo guardó con `;`."""
    texto = str(texto or "").lstrip("\ufeff")
    cabecera = texto.split("\n", 1)[0].replace('"', "").strip().lower()
    sep = next((s for s in (",", ";", "\t") if cabecera == s.join(COLUMNAS)), None)
    if sep is None:
        raise ErrorImportacion("Este archivo no es una exportación de la app.")
    try:
        df = pd.read_csv(io.StringIO(texto), dtype=str, keep_default_na=False, sep=sep)
    except Exception as exc:
        raise ErrorImportacion("El archivo está dañado o incompleto y no se puede leer.") from exc
    salida: dict[str, list[tuple[str, str]]] = {}
    for s, k, v in zip(df["seccion"], df["clave"], df["valor"]):
        salida.setdefault(str(s).strip(), []).append((str(k).strip(), str(v).strip()))
    try:
        version = int(dict(salida.get("warren") or [])["version"])
    except (KeyError, ValueError) as exc:
        raise ErrorImportacion("Este archivo no es una exportación de la app.") from exc
    if version > VERSION:
        raise ErrorImportacion("El archivo viene de una versión más nueva de la app. Actualiza esta antes de importarlo.")
    return salida


def _objetos(datos: dict, seccion: str) -> list[tuple[str, dict]]:
    leidos = ((k, _leer_objeto(v)) for k, v in datos.get(seccion) or [])
    return [(k, o) for k, o in leidos if o is not None]


def _datos_danados(datos: dict) -> int:
    """Filas que no se entienden (cortadas o tocadas con otro programa): no se traen, y se avisa."""
    malas = sum(_leer_objeto(v) is None for s in ("lista", "chunckie", "alerta", "evento", "notificacion") for _, v in datos.get(s) or [])
    malas += sum(_posicion_valida(_leer_objeto(v) or {}) is None for _, v in datos.get("posicion") or [])
    malas += sum(not capturas_portafolio.valida(_leer_objeto(v) or {}) for _, v in datos.get("portafolio") or [])
    malas += sum(not movimientos_capital.valido(_leer_objeto(v)) for _, v in datos.get("movimiento") or [])
    malas += sum(ia_historial.valido(_leer_objeto(v)) is None for _, v in datos.get("analisis_ia") or [])
    return malas + sum(not _senal_valida(_leer_objeto(v) or {}) for _, v in datos.get("senal") or [])


# ---------------------------------------------------------------------------
# Comparar con lo que hay aquí. Cada plan dice qué se traería, sin escribir nada.
# ---------------------------------------------------------------------------


def _fecha_ok(texto) -> bool:
    try:
        return not pd.isna(pd.Timestamp(str(texto)))
    except (ValueError, TypeError):
        return False


def _posicion_valida(obj: dict) -> dict | None:
    try:
        p = PositionManager._normalizar_registro(obj)
    except Exception:
        return None
    if p is None or not str(obj.get("id") or "").strip() or not _fecha_ok(p["entrada_ts"]):
        return None
    if p["estado"] == "CERRADA" and not _fecha_ok(p["salida_ts"]):
        return None
    if p.get("capital_cierre") and not _fecha_ok(p["capital_cierre"]["ts"]):
        p.pop("capital_cierre")
    return p


def _raiz(p: dict) -> str:
    return str(p.get("posicion_origen_id") or p["id"])


def _por_operacion(posiciones: list[dict]) -> dict[str, dict[str, dict]]:
    """Cada operación con sus ventas parciales juntas: van siempre a la vez para que cuadren las acciones."""
    grupos: dict[str, dict[str, dict]] = {}
    for p in posiciones:
        grupos.setdefault(_raiz(p), {})[p["id"]] = p
    return grupos


def _abierta(grupo: dict[str, dict]) -> bool:
    return any(p["estado"] == "ABIERTA" for p in grupo.values())


def _le_falta_una_parte(nueva: dict[str, dict], mia: dict[str, dict]) -> bool:
    """La operación es la misma, pero aquí borraste del Diario alguna de sus ventas."""
    return set(mia) < set(nueva) and not _abierta(mia) and _misma({i: nueva[i] for i in mia}, mia)


def _va_mas_avanzada(nueva: dict[str, dict], mia: dict[str, dict]) -> bool:
    """La del archivo es la misma operación pero posterior: cerrada aquí abierta, o con más ventas o compras (y sin que le falte
    ninguna de las de aquí)."""
    if _le_falta_una_parte(nueva, mia):
        return True
    if not set(mia) <= set(nueva) or not _abierta(mia):
        return False
    compras = [max(len(p.get("historial_scale_in") or []) for p in g.values()) for g in (nueva, mia)]
    if compras[0] < compras[1]:
        return False
    return not _abierta(nueva) or len(nueva) > len(mia) or compras[0] > compras[1]


_CAMPOS_OPERACION = (
    "direccion", "estado", "ficticia", "cantidad", "precio_entrada", "sl", "tp", "nota", "salida_ts", "precio_salida",
    "motivo_cierre", "pnl_usd_realizado",
)  # fmt: skip


def _misma(una: dict[str, dict], otra: dict[str, dict]) -> bool:
    campos = lambda g: {i: tuple(p.get(k) for k in _CAMPOS_OPERACION) for i, p in g.items()}  # noqa: E731
    return campos(una) == campos(otra)


def _huella(grupo: dict[str, dict]) -> tuple:
    """La misma operación apuntada a mano en las dos instancias tiene otro id, pero mismo activo, acciones, precios y días."""

    def dia(texto) -> str:
        return str(capital_cuenta._instante(texto).date()) if texto else ""

    return tuple(
        sorted(
            (
                p["ticker"], p["direccion"], str(bool(p.get("ficticia"))), p["estado"], pares.redondear_cantidad(p["cantidad"], p["ticker"]),
                pares.redondear(p["precio_entrada"], p["ticker"]), dia(p["entrada_ts"]), pares.redondear(p.get("precio_salida") or 0.0, p["ticker"]), dia(p.get("salida_ts")),
            )
            for p in grupo.values()
        )
    )  # fmt: skip


def _portafolio_de(grupo: dict[str, dict], conocidos: set[str]) -> str:
    """El portafolio guardado de esa operación; vacío si no tiene o si no es de los que hay aquí o vienen en el archivo."""
    return next((p["portafolio_id"] for p in grupo.values() if p.get("portafolio_id") in conocidos), "")


def _enlaces(grupos: list[dict[str, dict]], conocidos: set[str]) -> int:
    """Cuántas de esas operaciones (reales) son de uno de esos portafolios."""
    return sum(bool(_portafolio_de(g, conocidos)) and not any(p.get("ficticia") for p in g.values()) for g in grupos)


def _enlazada(grupo: dict[str, dict], de: dict[str, dict], conocidos: set[str]) -> dict[str, dict] | None:
    """Esa operación con el portafolio que tiene en `de`, y el marco en que allí se vigila; None si no hay nada que poner."""
    cual = _portafolio_de(de, conocidos)
    if not cual or cual == _portafolio_de(grupo, conocidos) or any(p.get("ficticia") for p in grupo.values()):
        return None
    marco = next((p["marco"] for p in de.values() if p.get("marco") in MARCOS_LARGOS), None)
    corta = lambda p: marco and p["estado"] == "ABIERTA" and p.get("marco") not in MARCOS_LARGOS  # noqa: E731
    return {i: {**copy.deepcopy(p), "portafolio_id": cual, **({"marco": marco} if corta(p) else {})} for i, p in grupo.items()}


def _plan_operaciones(datos: dict, actuales: list[dict], capital: float) -> dict[str, dict]:
    validas = [p for p in (_posicion_valida(o) for _, o in _objetos(datos, "posicion")) if p]
    mias = _por_operacion(actuales)
    planes = {
        s: {"total": 0, "nuevas": {}, "al_dia": {}, "distintas": [], "repetidas": [], "cierres": []}
        for s in ("operaciones", "diario")
    }
    suyas = _por_operacion(validas)
    solo_aqui: dict[tuple, list[str]] = {}
    for r, g in mias.items():
        if r not in suyas:
            solo_aqui.setdefault(_huella(g), []).append(r)
    conocidas = {p["id"]: capital_cuenta._usd(p) for p in validas if p["estado"] == "CERRADA"}
    portafolios = {c["id"] for _, c in _objetos(datos, "portafolio") if capturas_portafolio.valida(c)}
    guardados = capturas_portafolio.ids_guardados()
    portafolios |= {p["portafolio_id"] for p in actuales if p.get("portafolio_id")} if guardados is None else guardados
    # Si su portafolio ya la cuenta con su copia, enlazar además la que apuntaste a mano la contaría dos veces.
    recordadas = {(c, i) for c, ids in capturas_portafolio.ids_en_memoria().items() for i in ids}
    ya_la_cuenta = lambda g: any((p.get("portafolio_id"), i) in recordadas for i, p in g.items())  # noqa: E731
    for raiz, grupo in suyas.items():
        plan = planes["operaciones" if _abierta(grupo) else "diario"]
        plan["total"] += 1
        ticker = next(iter(grupo.values()))["ticker"]
        if raiz not in mias:
            if iguales := solo_aqui.get(_huella(grupo)):
                mia = iguales.pop(0)
                conocidas.update({i: capital_cuenta._usd(p) for i, p in mias[mia].items()})
                if not ya_la_cuenta(grupo) and not _portafolio_de(mias[mia], portafolios) and (con_el := _enlazada(mias[mia], grupo, portafolios)):
                    plan["al_dia"][mia] = con_el
                else:
                    plan["repetidas"].append(ticker)
            else:
                plan["nuevas"][raiz] = grupo
        elif _va_mas_avanzada(grupo, mias[raiz]):
            # Si solo le falta una parte, las que están aquí se quedan como las tienes.
            nueva = {**grupo, **copy.deepcopy(mias[raiz])} if _le_falta_una_parte(grupo, mias[raiz]) else grupo
            # Si aquí ya es de un portafolio, lo sigue siendo.
            plan["al_dia"][raiz] = _enlazada(nueva, mias[raiz], portafolios) or nueva
        else:
            if not _misma(grupo, mias[raiz]) and not _va_mas_avanzada(mias[raiz], grupo):
                plan["distintas"].append(ticker)
            if not _portafolio_de(mias[raiz], portafolios) and (con_el := _enlazada(mias[raiz], grupo, portafolios)):
                plan["al_dia"][raiz] = con_el
    for plan in planes.values():
        llegan = {**plan["nuevas"], **plan["al_dia"]}
        # Las que llegan a su portafolio con esta parte (las que aquí ya son de uno, no).
        plan["con_portafolio"] = [g for r, g in llegan.items() if not _portafolio_de(mias.get(r) or {}, portafolios)]
        for r, g in llegan.items():
            plan["cierres"] += capital_cuenta.cierres_que_entran(g, mias.get(r) or {})
    # Una operación que borraste del Diario sigue contada en tu capital: si vuelve, no se suma otra vez.
    entran = [p for s in ("operaciones", "diario") for p in planes[s]["cierres"]]
    suyo = _plan_capital(datos, {"capital": ""})
    # Las que borraste con esta versión se recuerdan; las demás se reconocen por cómo encajan.
    planes["recordadas"], planes["faltan"] = capital_cuenta.recordadas(entran)
    sabidas = {t["id"] for t in planes["recordadas"]}
    otras = [p for p in entran if p["id"] not in sabidas]
    base, con_ellas = capital_cuenta.con_las_recordadas(actuales, entran, planes["recordadas"], capital)
    planes["contados"] = capital_cuenta.ya_contados(
        base, otras, validas, con_ellas, misma_cuenta=suyo is not None and abs(suyo - capital) < capital_cuenta.CENTAVO
    )
    planes["quiza"] = capital_cuenta.quiza_contados(actuales, otras, validas) - set(planes["contados"])
    planes["contados"].update({i: None for i, falta in planes["faltan"].items() if abs(falta) < capital_cuenta.CENTAVO})
    # Si aquí hay cierres que el archivo no conoce, su capital no los cuenta.
    reales = [p for p in actuales if capital_cuenta._cuenta(p)]
    planes["cierres_solo_aqui"] = sum(conocidas.get(p["id"]) != capital_cuenta._usd(p) for p in reales)
    planes["cierres_aqui"] = len(reales)
    return planes


def _plan_ajustes(datos: dict, mapa: dict[str, str]) -> dict[str, str]:
    """Ajustes del archivo que son distintos de los de aquí."""
    cambios = {
        k: v for k, v in datos.get("ajuste") or [] if k in mapa and _es_ajuste(k) and _texto_sin_secretos(v) == v
    }
    antes = dict(datos.get("ajuste") or [])
    if columnas_radar.CLAVE not in antes and antes.get("vistas"):
        # De una versión en la que las columnas del Radar se elegían por bloques.
        if (vistas := _leer_objeto(antes["vistas"])) is None:
            raise ErrorImportacion("Los ajustes del archivo están dañados.")
        vistas["ocultar_favoritos"] = antes.get("ocultar_favoritos") == "True"
        cambios[columnas_radar.CLAVE] = _json(columnas_radar.desde_vistas(vistas))
    for k, v in cambios.items():
        # Un ajuste cortado se leería como vacío y borraría los de aquí.
        if v[:1] in ("{", "[") or mapa[k][:1] in ("{", "["):
            try:
                json.loads(v)
            except ValueError as exc:
                raise ErrorImportacion("Los ajustes del archivo están dañados.") from exc
    if any(v.lower() in ("nan", "inf", "-inf", "infinity", "-infinity") for v in cambios.values()):
        raise ErrorImportacion("El archivo tiene un ajuste con un valor que no es válido.")
    if not cambios:
        return {}
    try:
        # Con los valores ya normalizados: lo que esta versión no acepte no cuenta como cambio.
        final_cfg = config_persistencia.configuracion_desde_mapa({**mapa, **cambios})
        if "hm_orden_metricas" in cambios and "tc_mapas_calor" not in cambios:
            # De una versión en la que los mapas de calor tenían sus propios filtros.
            final_cfg["tc_mapas_calor"] = menu_desde_filtros_hm(final_cfg)
            cambios["tc_mapas_calor"] = ""
        final = _mapa_config(final_cfg)
    except Exception as exc:
        raise ErrorImportacion("El archivo tiene un ajuste con un valor que no es válido.") from exc
    return {k: final[k] for k in cambios if _texto_sin_secretos(final[k]) != _texto_sin_secretos(mapa[k])}


def _lista(texto: str) -> list[str]:
    return list(dict.fromkeys(t for t in (x.strip().upper() for x in texto.split(",")) if t))


def _tickers_del_archivo(datos: dict, clave: str) -> list[str] | None:
    """Los de esa lista, o None si el archivo no la trae."""
    return next(([t for t in _lista(v) if _TICKER.match(t)] for k, v in datos.get("activos") or [] if k == clave), None)


def _juntar(modo: str, mios: list[str], vienen: list[str]) -> list[str]:
    """«anadir» deja los de aquí en su orden y pone detrás los que faltan."""
    return list(dict.fromkeys([*mios, *vienen])) if modo == "anadir" else vienen


def _entran_y_salen(mios: list[str], final: list[str]) -> str:
    entran, salen = len(set(final) - set(mios)), len(set(mios) - set(final))
    partes = [f"{verbo}{'n' if n > 1 else ''} {n}" for verbo, n in (("entra", entran), ("sale", salen)) if n]
    return " y ".join(partes).capitalize()


def _plan_activos(datos: dict, mapa: dict[str, str], modo: str) -> dict:
    """Radar y listas del gráfico. `favoritos`: cómo quedan los de aquí si no se traen los del archivo (el que sale del Radar
    deja de serlo)."""
    mios, favoritos = _lista(mapa.get("tickers", "")), _lista(mapa.get("favoritos_ejecucion", ""))
    # Un archivo sin activos no vacía tu Radar.
    vienen = _tickers_del_archivo(datos, "tickers")
    final = _juntar(modo, mios, vienen) if vienen else mios
    cambios = {"tickers": ", ".join(final)} if final != mios else {}
    n = len({*favoritos} & {*mios} - {*final})
    # Uno que quedó guardado sin estar en el Radar tampoco aparece como favorito porque ahora llegue el activo.
    quedan = [t for t in favoritos if (t in final) == (t in mios)]
    actuales = ticker_cache_disco._leer_payload_cache_disco().get("listas_ui")
    actuales = actuales if isinstance(actuales, dict) else {}
    listas = {}
    for nombre, obj in _objetos(datos, "lista"):
        normalizar = ticker_cache_disco.normalizar_lista_tickers
        tickers = [t for t in normalizar(obj.get("tickers") or []) if _TICKER.match(t)]
        mia = actuales.get(nombre) if isinstance(actuales.get(nombre), dict) else {}
        limpia = {
            "tickers": _juntar(modo, normalizar(mia.get("tickers") or []), tickers),
            "activo": str((mia.get("activo") if modo == "anadir" else "") or obj.get("activo") or "").strip().upper(),
        }
        if nombre and tickers and mia != limpia:
            listas[nombre] = limpia
    if cambios or listas:
        detalle = _entran_y_salen(mios, final) or "Cambia el orden o la lista del gráfico"
    else:
        detalle = "Ya los tienes todos" if modo == "anadir" else "Ya son los mismos"
    return {
        "cambios": cambios,
        "listas": listas,
        "detalle": detalle,
        "favoritos": {"favoritos_ejecucion": ", ".join(quedan)} if quedan != favoritos else {},
        "sin_favoritos": _plural(n, "deja de ser favorito", "dejan de ser favoritos") if n else "",
    }


def _plan_favoritos(datos: dict, mapa: dict[str, str], modo: str, radar: dict | None = None) -> dict:
    """`radar`: el plan de los activos, si también se traen. Un favorito que no está en el Radar no se ve: no se guarda."""
    antes, mios = set(_lista(mapa.get("tickers", ""))), _lista(mapa.get("favoritos_ejecucion", ""))
    quedan = set(_lista(((radar or {}).get("cambios") or {}).get("tickers", mapa.get("tickers", ""))))
    vienen = _tickers_del_archivo(datos, "favoritos_ejecucion") or []
    caben = [t for t in vienen if t in quedan]
    final = _juntar(modo, [t for t in mios if (t in quedan) == (t in antes)], caben)
    fuera = len(vienen) - len(caben)
    detalle = _entran_y_salen(mios, final) or ("Cambia el orden" if final != mios else "")
    if fuera:
        detalle = " · ".join([*([detalle] if detalle else []), _plural(fuera, "no está en tu Radar", "no están en tu Radar")])
    return {
        "cambios": {"favoritos_ejecucion": ", ".join(final)} if final != mios else {},
        "detalle": detalle or ("Ya los tienes todos" if modo == "anadir" else "Ya son los mismos"),
    }


def _plan_capital(datos: dict, mapa: dict[str, str]) -> float | None:
    try:
        valor = round(float(dict(datos.get("capital") or [])["capital"]), 2)
    except (KeyError, ValueError):
        return None
    return valor if 1.0 <= valor <= 50_000_000.0 else None


def _plan_chunckies(datos: dict) -> dict[str, dict]:
    """Los que faltan. Si hay otro distinto con el mismo nombre se conservan los dos."""
    mios = {n: _sin_secretos(i) for n, i in PresetManager.cargar_presets().items()}
    nuevos: dict[str, dict] = {}
    for nombre, obj in _objetos(datos, "chunckie"):
        secs = PresetManager.normalizar_secciones(obj.get("secciones"))
        claves = {c for s in secs for c in SECCIONES_PRESET[s]["claves"]} - _SECRETAS
        if not nombre or not secs or not isinstance(obj.get("datos"), dict):
            continue
        info = {
            "secciones": secs,
            "datos": {k: v for k, v in columnas_radar.en_chunckie(con_menu_de_mapas(secs, _sin_secretos(obj["datos"]))).items() if k in claves},
            "actualizado_en": str(obj.get("actualizado_en") or "").strip(),
        }
        final, n = nombre, 1
        while (otro := mios.get(final) or nuevos.get(final)) is not None:
            if (otro["secciones"], otro["datos"]) == (info["secciones"], info["datos"]):
                break
            final = f"{nombre} (importado{f' {n}' if n > 1 else ''})"
            n += 1
        else:
            nuevos[final] = info
    return nuevos


def _clave_alerta(a: dict) -> tuple:
    return a["ticker"], a["condicion"], a["precio_objetivo"]


def _plan_alertas(datos: dict, cfg: dict, precios_de: PreciosDe | None) -> dict[str, list[dict]]:
    """«sin_precio»: las que irían activas pero no se sabe si su precio ya se alcanzó."""
    from nucleo.ajustes_alertas import _ahora_ny_str, condicion_se_cumple
    from nucleo.config_schema import _parsear_lista_alertas

    mias = [a for e in ("activas", "disparadas") for a in cfg.get(f"alertas_precio_{e}") or []]
    ids, claves = {str(a.get("id")) for a in mias}, {_clave_alerta(a) for a in _parsear_lista_alertas(mias)}
    nuevas: dict[str, list[dict]] = {"activas": [], "disparadas": []}
    distintas: list[str] = []
    for estado, obj in _objetos(datos, "alerta"):
        for a in _parsear_lista_alertas([obj]):
            if estado not in nuevas or not _TICKER.match(a["ticker"]) or a["id"] in ids or _clave_alerta(a) in claves:
                if a["id"] in ids and _clave_alerta(a) not in claves:
                    distintas.append(a["ticker"])
                continue
            ids.add(a["id"])
            claves.add(_clave_alerta(a))
            nuevas[estado].append(a)
    sin_precio: list[dict] = []
    if precios_de and nuevas["activas"]:
        activas, nuevas["activas"] = nuevas["activas"], []
        precios, ahora = precios_de(sorted({a["ticker"] for a in activas})), _ahora_ny_str()
        for a in activas:
            precio = precios.get(a["ticker"])
            if not precio:
                sin_precio.append(a)
            elif condicion_se_cumple(a["condicion"], a["precio_objetivo"], precio):
                # El precio ya pasó por ahí: queda como disparada (se puede reactivar) en vez de avisar al importar.
                nuevas["disparadas"].append({**a, "disparada_en": ahora, "precio_disparo": precio})
            else:
                # Se vigila desde ahora: un toque de antes de importar no cuenta.
                nuevas["activas"].append({**a, "creada_en": ahora})
    return {**nuevas, "sin_precio": sin_precio, "distintas": distintas}


def _eventos_propios(eventos) -> list[dict]:
    """Los que agregó la app llevan `auto_id`: cada instancia descarga los suyos."""
    return [e for e in eventos_macro.filas(eventos) if not e.get("auto_id")]


def _clave_evento(e: dict) -> tuple:
    return tuple(str(e.get(k) or "").strip().upper() for k in ("fecha", "hora_ny", "evento"))


def _plan_eventos(datos: dict, cfg: dict) -> dict[str, list]:
    mios = {_clave_evento(e): e for e in eventos_macro.filas(cfg.get("eventos_macro"))}
    claves = set(mios)
    nuevos: list[dict] = []
    distintos: list[str] = []
    for _, e in _objetos(datos, "evento"):
        clave = _clave_evento(e)
        if not clave[2] or clave in claves or any(isinstance(v, (dict, list)) for v in e.values()):
            if clave in mios and any(str(e.get(k)) != str(mios[clave].get(k)) for k in ("activo", "impacto", "activos")):
                distintos.append(str(e.get("evento")))
            continue
        claves.add(clave)
        nuevos.append({k: v for k, v in e.items() if k != "auto_id"})
    return {"nuevos": nuevos, "distintas": distintos}


def _clave_senal(s: dict) -> tuple:
    """La misma señal con los mismos ajustes, aunque cada instancia la grabara por su cuenta (con otro id)."""
    t = {k: str(s.get(k) if s.get(k) is not None else "").strip() for k in COLUMNAS_HISTORIAL}
    firma = SignalHistoryManager._firma_config_desde_snapshot(
        t["config_snapshot"],
        ajustes_txt=t["ajustes_avanzados"],
        contexto_txt=t["contexto_macro"],
        objetivo_r=t["objetivo_r"],
        metodo_r=t["metodo_r"],
    )
    return t["fecha_ny"], t["marco"], t["ticker"].upper(), t["veredicto"].upper(), firma


def _senal_valida(s: dict) -> bool:
    return (
        bool(str(s.get("id") or "").strip())
        and bool(_TICKER.match(str(s.get("ticker") or "").strip().upper()))
        and str(s.get("marco") or "").strip() in _MARCOS
        and str(s.get("veredicto") or "").strip().upper() in ("COMPRA", "VENTA")
        and bool(re.fullmatch(r"\d{4}-\d{2}-\d{2}", str(s.get("fecha_ny") or "").strip()))
        and _fecha_ok(s["fecha_ny"])
    )


def _apuntes_senal(s: dict) -> tuple[str, ...]:
    """Lo que puede cambiar en una señal ya grabada: Operada, Nota y si salió bien."""

    def limpio(valor) -> str:
        t = str(valor if valor is not None else "").strip()
        try:
            return f"{float(t):g}"
        except ValueError:
            return {"true": "1", "false": ""}.get(t.lower(), t)

    operada = limpio(s.get("operada"))
    return "" if operada == "0" else operada, limpio(s.get("nota")), limpio(s.get("exito_1r"))


def _plan_senales(datos: dict, hist: pd.DataFrame) -> dict:
    vienen = [s for _, s in _objetos(datos, "senal") if _senal_valida(s)]
    if not vienen:
        return {"total": 0, "nuevas": [], "distintas": []}
    mias = hist.astype(object).where(hist.notna(), "").to_dict(orient="records")
    ids, claves = {str(s["id"]): s for s in mias}, {_clave_senal(s): s for s in mias}
    nuevas: list[dict] = []
    distintas: list[str] = []
    for s in vienen:
        if (mia := ids.get(str(s["id"])) or claves.get(_clave_senal(s))) is not None:
            # Solo cuenta lo que el archivo trae apuntado: que aquí haya más no es perder nada.
            if any(suyo and suyo != mio for suyo, mio in zip(_apuntes_senal(s), _apuntes_senal(mia))):
                distintas.append(str(s["ticker"]).upper())
            continue
        ids[str(s["id"])] = s
        nuevas.append({c: "" if s.get(c) is None else str(s[c]) for c in COLUMNAS_HISTORIAL})
    return {"total": len(vienen), "nuevas": nuevas, "distintas": distintas}


def _planes(datos: dict, precios_de: PreciosDe | None = None, secciones: set[str] | None = None) -> dict:
    """Qué traería cada parte del archivo (solo las pedidas; sin decir cuáles, todas: unos ajustes dañados son None)."""
    pide = lambda s: secciones is None or s in secciones  # noqa: E731
    cfg = config_persistencia.cargar_configuracion()
    mapa = _mapa_config(cfg)
    planes: dict = {"cfg": cfg, "mapa": mapa}
    if pide("operaciones") or pide("diario"):
        planes.update(_plan_operaciones(datos, PositionManager.cargar_posiciones(), float(planes["cfg"].get("capital") or 0.0)))
    if pide("capital"):
        planes["capital"] = _plan_capital(datos, mapa)
    if pide("activos") or pide("favoritos"):
        planes["activos"] = {m: _plan_activos(datos, mapa, m) for m in MODOS_ACTIVOS}
        # Según se traigan o no los activos, y cómo.
        radares = {None: None, **planes["activos"]}
        planes["favoritos"] = {r: {m: _plan_favoritos(datos, mapa, m, plan) for m in MODOS_ACTIVOS} for r, plan in radares.items()}
    if pide("ajustes"):
        try:
            planes["ajustes"] = _plan_ajustes(datos, mapa)
        except ErrorImportacion:
            if secciones is not None:
                raise
            planes["ajustes"] = None
    if pide("chunckies"):
        planes["chunckies"] = _plan_chunckies(datos)
    if pide("alertas"):
        planes["alertas"] = _plan_alertas(datos, cfg, precios_de)
    if pide("eventos"):
        planes["eventos"] = _plan_eventos(datos, cfg)
    if pide("senales"):
        planes["senales"] = _plan_senales(datos, SignalHistoryManager.cargar_historial(estricto=True))
    if pide("portafolios"):
        vienen = [c for _, c in _objetos(datos, "portafolio")]
        # Lo que recuerdan de operaciones que aquí siguen en el Diario no hace falta.
        aqui = {p["id"] for p in PositionManager.cargar_posiciones()}
        vienen = [
            {**c, "memoria": [m for m in c["memoria"] if not (isinstance(m, dict) and m.get("id") in aqui)]} if isinstance(c.get("memoria"), list) else c
            for c in vienen
        ]
        planes["portafolios"] = (len(vienen), capturas_portafolio.las_que_faltan(vienen))
        planes["portafolios_archivo"] = vienen
    if pide("notificaciones"):
        vienen = [n for _, n in _objetos(datos, "notificacion")]
        planes["notificaciones"] = (len(vienen), historial_notificaciones.las_que_faltan(vienen))
    if pide("ia"):
        vienen = [a for _, a in _objetos(datos, "analisis_ia")]
        planes["ia"] = (len(vienen), *ia_historial.las_que_faltan(vienen))
    return planes


def _cierres_que_suman(planes: dict, secciones) -> list[dict]:
    """Los que entran con esas partes y tu capital aún no cuenta."""
    entran = [p for s in ("operaciones", "diario") if s in secciones for p in planes[s]["cierres"]]
    return [p for p in entran if p["id"] not in planes["contados"]]


def _resultado(planes: dict, cierres: list[dict]) -> float:
    """Lo que pasaría de ellos a tu capital."""
    return round(sum(planes["faltan"].get(p["id"], capital_cuenta._usd(p)) for p in cierres), 2)


def _avisos_capital(planes: dict, plan: dict, suman: list[dict]) -> list[str]:
    """Lo que tu capital ya cuenta de los cierres que entran en esa parte."""
    avisos, varias = [], max(len(plan["nuevas"]), len(plan["cierres"]))
    if n := len(plan["cierres"]) - len(suman):
        avisos.append("tu capital ya cuenta " + (str(n) if n < varias else "esta" if n == 1 else "estas"))
    if n := sum(p["id"] in planes["quiza"] for p in suman):
        avisos.append("puede que tu capital ya " + (f"cuente {n}" if n < varias else "la cuente" if n == 1 else "las cuente"))
    if any(not t["restada"] and abs(planes["faltan"][t["id"]]) >= capital_cuenta.CENTAVO for t in planes["recordadas"]):
        if {t["id"] for t in planes["recordadas"] if not t["restada"]} & {p["id"] for p in suman}:
            avisos.append("tu capital ya cuenta el resultado de antes")
    return avisos


def _propone_capital_del_archivo(planes: dict) -> bool:
    """Solo si va por delante: trae cierres nuevos y cuenta todos los de aquí. Uno más antiguo te rebajaría el capital."""
    if planes["cierres_solo_aqui"]:
        return False
    return not planes["cierres_aqui"] or bool(_cierres_que_suman(planes, ("operaciones", "diario")))


def _movimientos_del_archivo(datos: dict) -> list[dict]:
    """💵 Depósitos y retiros que trae el archivo (no tocan el capital al importarlos: el capital viaja aparte)."""
    return [o for _, o in _objetos(datos, "movimiento") if movimientos_capital.valido(o)]


def _resumen(planes: dict, datos: dict) -> list[dict]:
    """Una línea por parte que trae el archivo, con lo que cambiaría aquí."""
    filas: list[dict] = []

    def fila(sec: str, detalle: str, cambia: bool, propuesta: bool | None = None, **extra) -> None:
        propuesta = cambia if propuesta is None else propuesta
        filas.append({"id": sec, "etiqueta": SECCIONES[sec], "detalle": detalle, "cambia": cambia, "propuesta": propuesta, **extra})

    def cuales(nombres: list[str]) -> str:
        unicos = list(dict.fromkeys(nombres))
        return ", ".join(unicos[:3]) + (f" y {len(unicos) - 3} más" if len(unicos) > 3 else "")

    def suma(sec: str, total: int, nuevas: int, extra: str = "", distintas=(), repetidas=(), avisos=()) -> None:
        if not total:
            return
        g = "o" if sec in ("chunckies", "eventos", "ia") else "a"
        notas = [*avisos]
        if repetidas:
            notas.append(f"{_plural(len(repetidas), 'ya está apuntada', 'ya están apuntadas')} aquí ({cuales(repetidas)})")
        if distintas:
            se_queda = f"se queda {'el tuyo' if g == 'o' else 'la tuya'}" if len(distintas) == 1 else f"se quedan l{g}s tuy{g}s"
            es = _plural(len(distintas), f"es distint{g}", f"son distint{g}s")
            notas.append(f"{es} aquí ({cuales(distintas)}): {se_queda}")
        if nuevas or extra:
            partes = [_plural(nuevas, f"nuev{g}", f"nuev{g}s")] if nuevas else []
            texto = " · ".join([*partes, *([extra] if extra else [])]) + f" (de {total} en el archivo)"
            fila(sec, " · ".join([texto, *notas]), True)
        else:
            fila(sec, " · ".join(["Nada nuevo", *notas]) if notas else "Ya lo tienes todo aquí", False)

    for sec in ("operaciones", "diario"):
        p = planes[sec]
        n, suman = len(p["al_dia"]), _cierres_que_suman(planes, (sec,))
        extra = _plural(n, "se pone al día", "se ponen al día") if n else ""
        total = p["total"]
        if sec == "diario":
            movs = _movimientos_del_archivo(datos)
            hay = {m["id"] for m in movimientos_capital.listar()}
            if nuevos := [m for m in movs if m["id"] not in hay]:
                extra = " · ".join(x for x in (extra, _plural(len(nuevos), "depósito o retiro nuevo", "depósitos o retiros nuevos")) if x)
            total = total or len(movs)
        suma(sec, total, len(p["nuevas"]), extra, p["distintas"], p["repetidas"], _avisos_capital(planes, p, suman))
        if suman:
            filas[-1]["suma"] = _resultado(planes, suman)
        if enlazadas := _enlaces(p["con_portafolio"], {c["id"] for c in planes["portafolios"][1] if not c.get("cerrado")}):
            filas[-1]["enlazadas"] = enlazadas
    if planes["capital"] is not None:
        mio, suyo, n = float(planes["cfg"].get("capital") or 0.0), planes["capital"], planes["cierres_solo_aqui"]
        cambia = abs(mio - suyo) >= capital_cuenta.CENTAVO
        detalle = f"Pasa de ${mio:,.2f} a ${suyo:,.2f}" if cambia else "Ya es el mismo"
        if cambia and n:
            detalle += f" · no cuenta {_plural(n, 'cierre', 'cierres')} de aquí"
        fila("capital", detalle, cambia, cambia and _propone_capital_del_archivo(planes))
    # Aquí se elige entre añadir y reemplazar: qué pasaría con cada una. Se propone añadir.
    act, con_activos = planes["activos"], False
    if datos.get("lista") or _tickers_del_archivo(datos, "tickers") is not None:
        cambia = {m: bool(a["cambios"] or a["listas"]) for m, a in act.items()}
        modos = {m: {"detalle": a["detalle"], "cambia": cambia[m], "sin_favoritos": a["sin_favoritos"]} for m, a in act.items()}
        con_activos = cambia["anadir"]
        fila("activos", act["reemplazar"]["detalle"], any(cambia.values()), con_activos, modos=modos)
    if _tickers_del_archivo(datos, "favoritos_ejecucion") is not None:
        solos, *juntos = [
            {m: {"detalle": f["detalle"], "cambia": bool(f["cambios"])} for m, f in planes["favoritos"][r].items()}
            for r in (None, *MODOS_ACTIVOS)
        ]
        propuesta = (juntos[0] if con_activos else solos)["anadir"]
        cambia_alguno = any(x["cambia"] for d in (solos, *juntos) for x in d.values())
        extra = {"modos": solos, "con_activos": dict(zip(MODOS_ACTIVOS, juntos))}
        fila("favoritos", propuesta["detalle"], cambia_alguno, propuesta["cambia"], **extra)
    if planes["ajustes"] is None:
        fila("ajustes", "Están dañados en el archivo: se quedan los tuyos", False)
    elif datos.get("ajuste"):
        n = len(planes["ajustes"])
        fila("ajustes", f"Reemplaza los tuyos: {_plural(n, 'cambia', 'cambian')}" if n else "Ya son los mismos", bool(n))
    suma("chunckies", len(_objetos(datos, "chunckie")), len(planes["chunckies"]))
    al = planes["alertas"]
    suma("alertas", len(_objetos(datos, "alerta")), len(al["activas"]) + len(al["disparadas"]), distintas=al["distintas"])
    ev, se = planes["eventos"], planes["senales"]
    suma("eventos", len(_objetos(datos, "evento")), len(ev["nuevos"]), distintas=ev["distintas"])
    suma("senales", se["total"], len(se["nuevas"]), distintas=se["distintas"])
    recordadas = capturas_portafolio.memoria_que_falta(planes.get("portafolios_archivo") or [])
    suma("portafolios", planes["portafolios"][0], len(planes["portafolios"][1]),
         extra=f"{_plural(recordadas, 'operación borrada que recuerdan', 'operaciones borradas que recuerdan')} y aquí no" if recordadas else "")  # fmt: skip
    if n := sum(bool(c.get("cerrado")) for c in planes["portafolios"][1]):
        filas[-1]["cerrados"] = n
    suma("notificaciones", planes["notificaciones"][0], len(planes["notificaciones"][1]))
    suma("ia", planes["ia"][0], len(planes["ia"][1]), distintas=planes["ia"][2])
    orden = list(SECCIONES)
    return sorted(filas, key=lambda f: orden.index(f["id"]))


def analizar(texto: str) -> dict:
    """Qué trae el archivo y qué cambiaría aquí, sin tocar nada."""
    datos = _leer(texto)
    planes, n = _planes(datos), _datos_danados(datos)
    capital = float(planes["cfg"].get("capital") or 0.0)
    suma = _resultado(planes, _cierres_que_suman(planes, ("operaciones", "diario")))
    del_archivo = planes["capital"] is not None and _propone_capital_del_archivo(planes)
    aviso = _plural(n, "dato del archivo está dañado y no se traerá", "datos del archivo están dañados y no se traerán")
    return {
        "exportado": dict(datos["warren"]).get("exportado", ""),
        "aviso": f"⚠️ {aviso}." if n else "",
        "secciones": _resumen(planes, datos),
        # Si lo que ganaron o perdieron las operaciones se suma al capital de aquí (lo propuesto).
        "capital": {"actual": capital, "sumar": not del_archivo and not planes["quiza"] and capital + suma >= 1.0},
    }


# ---------------------------------------------------------------------------
# Importar y deshacer
# ---------------------------------------------------------------------------


def importar(
    texto: str,
    secciones: list[str],
    precios_de: PreciosDe | None = None,
    modo_activos: str = "anadir",
    sumar_capital: bool = False,
    modo_favoritos: str = "anadir",
) -> dict:
    """Trae solo esas partes del archivo. `precios_de(tickers)` da los últimos precios (alertas de precio y portafolios
    que llegan sin operaciones, que empiezan ahora).
    `modo_activos` y `modo_favoritos`: «anadir» los del archivo a los de aquí o «reemplazar» los de aquí.
    `sumar_capital`: sumar al de aquí lo que ganaron o perdieron las operaciones que entran (si no se trae el del archivo)."""
    elegidas = {s for s in secciones if s in SECCIONES}
    if not elegidas:
        raise ErrorImportacion("Elige al menos una parte para importar.")
    datos = _leer(texto)
    with _LOCK:
        # Se comprueba todo el archivo antes de escribir nada.
        planes = _planes(datos, precios_de, elegidas)
        if "portafolios" in elegidas:
            con_ellas = {p.get("portafolio_id") for _, p in _objetos(datos, "posicion")} if elegidas & set(_DE_OPERACIONES) else set()
            nuevos = {f["Ticker"] for c in planes["portafolios"][1] if c["id"] not in con_ellas and not c.get("cerrado") for f in c["filas"]}
            planes["precios_portafolios"] = precios_de(sorted(nuevos)) if precios_de and nuevos else {}
        if "activos" in planes:
            act = planes["activos"][modo_activos] if "activos" in elegidas else {}
            favoritos = act.get("favoritos") or {}
            if "favoritos" in elegidas:
                favoritos = planes["favoritos"][modo_activos if act else None][modo_favoritos]["cambios"]
            planes["activos"] = {"cambios": {**(act.get("cambios") or {}), **favoritos}, "listas": act.get("listas")}
        hecho: dict = {"operaciones": {}, "senales": [], "notificaciones": [], "chunckies": {}, "config": {}, "listas": {}}
        hecho.update(portafolios=[], movimientos=[], borradas=capital_cuenta.borradas(), desde=datetime.now(TZ_NY).isoformat())
        # 🧠 Lo que ya recordaba cada portafolio: al deshacer, solo se olvida lo que llegó o se recordó después.
        hecho.update(memoria=capturas_portafolio.ids_en_memoria(), memoria_traida={})
        partes = hecho["partes"] = ", ".join(etiqueta.split(" ", 1)[1] for s, etiqueta in SECCIONES.items() if s in elegidas)
        if planes.get("capital") is not None and abs(planes["capital"] - float(planes["cfg"].get("capital") or 0.0)) < 0.005:
            planes["capital"] = None  # Ya es el mismo.
        reemplaza_capital = planes.get("capital") is not None
        sumar = sumar_capital and not reemplaza_capital
        llegan = _cierres_que_suman(planes, elegidas) if sumar else []
        if sumar and float(planes["cfg"].get("capital") or 0.0) + _resultado(planes, llegan) < 1.0:
            raise ErrorImportacion(
                f"Esas operaciones perdieron ${-_resultado(planes, llegan):,.2f}, más que tu capital: elige «No cambiar mi capital»"
                " o corrígelo antes en 💼 Gestión de Riesgo."
            )
        with _recordando(hecho):
            if elegidas & {"operaciones", "diario"}:
                _importar_operaciones(datos, elegidas, hecho, sumar=None if reemplaza_capital else sumar)
            if "diario" in elegidas:
                hecho["movimientos"] = movimientos_capital.importar(_movimientos_del_archivo(datos))
            nuevas = planes["senales"]["nuevas"] if "senales" in elegidas else []
            if nuevas:
                with SignalHistoryManager.bloqueo_historial():
                    hist = SignalHistoryManager.cargar_historial(estricto=True)
                    df = pd.DataFrame(nuevas, columns=COLUMNAS_HISTORIAL)
                    SignalHistoryManager.guardar_historial(df if hist.empty else pd.concat([hist, df], ignore_index=True))
                hecho["senales"] = [s["id"] for s in nuevas]
            if "portafolios" in elegidas:
                # Los que ya estaban aquí reciben lo que el archivo recuerda de ellos y aquí no.
                hecho["memoria_traida"] = capturas_portafolio.juntar_memoria(planes.get("portafolios_archivo") or [])
            if "notificaciones" in elegidas:
                hecho["notificaciones"] = historial_notificaciones.importar(planes["notificaciones"][1])
            if "ia" in elegidas:
                hecho["ia"] = ia_historial.importar(planes["ia"][1])
            if planes.get("chunckies"):
                with ajustes_presets._LOCK:
                    PresetManager._escribir_presets({**PresetManager.cargar_presets(), **planes["chunckies"]})
                hecho["chunckies"] = planes["chunckies"]
            claves = _importar_config(planes, hecho)
            capital = float(config_persistencia.cargar_configuracion().get("capital") or 0.0)
            if "portafolios" in elegidas:
                # Después de las operaciones y del capital: de ahí sale cómo empieza cada uno.
                cerradas = [p for p in (_posicion_valida(o) for _, o in _objetos(datos, "posicion")) if p and p["estado"] == "CERRADA"]
                hecho["portafolios"] = capturas_portafolio.importar(
                    _portafolios_que_llegan(planes["portafolios"][1], cerradas, "diario" in elegidas, capital, planes["precios_portafolios"])
                )
            # Uno cerrado no puede tener nada abierto.
            capturas_portafolio.reabrir(*(p["portafolio_id"] for p in PositionManager.cargar_posiciones() if p.get("portafolio_id") and p["estado"] == "ABIERTA"))
            ops = hecho["operaciones"].values()
            sumado = round(sum(x["sumado"] for x in ops), 2)
            vuelve = float(planes["cfg"].get("capital") or 0.0) - capital if reemplaza_capital else 0.0
            if reemplaza_capital:
                capital_cuenta.olvidar_borradas()
            if sumado or abs(vuelve) >= capital_cuenta.CENTAVO or any(x["cierres"] for x in ops):
                hecho["capital"] = {
                    "vuelve": vuelve,
                    "queda": capital,
                    "desde": datetime.now(TZ_NY).isoformat(),
                    "descuadre": capital_cuenta.descuadre(PositionManager.cargar_posiciones()),
                }
    mensaje = f"✅ Importado: {partes}."
    if sumado:
        mensaje += f" 💰 Tu capital: ${capital:,.2f}, con lo que ganaron o perdieron esas operaciones."
        claves = sorted({*claves, "capital"})
    if n := len((planes.get("alertas") or {}).get("sin_precio") or []):
        mensaje += (
            f" ⚠️ {_plural(n, 'alerta quedó', 'alertas quedaron')} sin activar porque no se pudo comprobar su precio:"
            " puedes reactivarlas en 🎯 Alertas de precio."
        )
    return {"ok": True, "claves": claves, "deshacer": pendiente_de_deshacer(), "mensaje": mensaje}


def _importar_operaciones(datos: dict, elegidas: set[str], hecho: dict, *, sumar: bool | None) -> None:
    """`sumar`: si su resultado pasa al capital de aquí; None si se pone el del archivo, que ya lo cuenta."""
    with PositionManager.bloqueo_posiciones():
        actuales = PositionManager.cargar_posiciones()
        # Se mira otra vez con el archivo bloqueado: el motor pudo cerrar algo entre medias.
        planes = _plan_operaciones(datos, actuales, float(config_persistencia.cargar_configuracion().get("capital") or 0.0))
        contados = planes["contados"]
        grupos: dict[str, dict[str, dict]] = {}
        for sec in elegidas & set(planes):
            grupos.update({**planes[sec]["nuevas"], **planes[sec]["al_dia"]})
        if not grupos:
            return
        antes = {r: g for r, g in _por_operacion(actuales).items() if r in grupos}
        entran = {p["id"] for r, g in grupos.items() for p in capital_cuenta.cierres_que_entran(g, antes.get(r) or {})}
        if sumar is not None:
            # Los que ya estaban cerrados aquí conservan su capital: el del archivo es el de la otra instancia.
            for r, g in antes.items():
                for i, mia in g.items():
                    if i in grupos[r] and i not in entran:
                        grupos[r][i].pop(capital_cuenta.CLAVE, None)
                        grupos[r][i].update({k: v for k, v in mia.items() if k == capital_cuenta.CLAVE})
        quedan = [p for p in actuales if _raiz(p) not in grupos]
        orden = {pid: i for i, (pid, _) in enumerate(datos["posicion"])}
        llegan = sorted((p for g in grupos.values() for p in g.values()), key=lambda p: orden.get(p["id"], 0))
        apuntes = [t for t in planes["recordadas"] if t["id"] in entran]
        encajan = capital_cuenta.encajar_importados(
            [*quedan, *llegan], entran, sumar=sumar, contados=contados, apuntes=apuntes
        )
        PositionManager.guardar_posiciones([*quedan, *llegan])
        final = _por_operacion(PositionManager.cargar_posiciones())
        hecho["operaciones"] = {}
        for r in grupos:
            suyos = [p for i, p in final[r].items() if i in entran and i not in contados]
            hecho["operaciones"][r] = {
                "antes": antes.get(r, {}),
                "despues": copy.deepcopy(final[r]),
                "ids": {i for i in final[r] if i in entran},
                # (cuándo, lo que mueve el capital, lo que se sumó al de aquí)
                "cierres": [
                    (capital_cuenta._hora_cierre(p).isoformat(), *encajan[i]) for i, p in final[r].items() if i in encajan
                ],
                "sumado": _resultado(planes, suyos) if sumar else 0.0,
            }


def _marcos_fijados(cfg: dict) -> dict[str, str]:
    """Los ajustes de cada marco con todos los marcos, también los que solo enseñan los del marco a la vista."""
    cfg = copy.deepcopy(cfg)
    vigente = str(cfg.get("marco", ""))
    ajustes_avanzados.fijar_otros_marcos(cfg, vigente)
    ajustes_avanzados.aplicar_a_config(cfg, vigente, {}, marco_vigente=vigente)
    return {k: _json(cfg.get(k) or {}) for k in (config_por_marco.CLAVE_CFG, config_por_marco.CLAVE_EVAL)}


def _importar_config(planes: dict, hecho: dict) -> list[str]:
    """Ajustes, activos, capital, alertas y eventos, en una sola escritura. Devuelve qué claves cambiaron."""
    cambios = dict(planes.get("ajustes") or {})
    activos = planes.get("activos") or {}
    cambios.update(activos.get("cambios") or {})
    if planes.get("capital") is not None and abs(planes["capital"] - float(planes["cfg"].get("capital") or 0.0)) >= 0.005:
        cambios["capital"] = str(planes["capital"])
    al = planes.get("alertas") or {}
    # Sin saber el precio no se activa: podría avisar nada más importar. Queda para reactivar, que lo comprueba.
    por_estado = {"activas": al.get("activas"), "disparadas": [*al.get("disparadas", []), *al.get("sin_precio", [])]}
    alertas = {f"alertas_precio_{e}": lista for e, lista in por_estado.items() if lista}
    propios = (planes.get("eventos") or {}).get("nuevos") or []

    def anadir(cfg: dict) -> None:
        for k, lista in alertas.items():
            cfg[k] = [*(cfg.get(k) or []), *lista]
        if propios:
            cfg["eventos_macro"] = [*eventos_macro.filas(cfg.get("eventos_macro")), *propios]

    _escribir_config(cambios, anadir if alertas or propios else None)
    quedo = config_persistencia.cargar_configuracion()
    puesto = _mapa_config(quedo)
    # El capital se deshace aparte: los cierres de después también lo mueven.
    hecho["config"] = {k: {"antes": planes["mapa"][k], "puesto": puesto[k]} for k in cambios if k != "capital"}
    if planes.get("ajustes"):
        # Un marco sin ajustes propios los recibe al tocar otro (`fijar_otros_marcos`): al deshacer vuelve a lo que enseñaba.
        antes_f, puesto_f = _marcos_fijados(planes["cfg"]), _marcos_fijados(quedo)
        for k in antes_f:
            hecho["config"][k] = {"antes": planes["mapa"][k], "puesto": puesto[k], "fijados": [antes_f[k], puesto_f[k]]}
    hecho["alertas"] = [a["id"] for lista in alertas.values() for a in lista]
    hecho["eventos"] = [_clave_evento(e) for e in propios]
    if activos.get("listas"):
        payload = ticker_cache_disco._leer_payload_cache_disco()
        previas = payload.get("listas_ui") if isinstance(payload.get("listas_ui"), dict) else {}
        hecho["listas"] = {n: {"antes": previas.get(n), "puesto": lista} for n, lista in activos["listas"].items()}
        ticker_cache_disco._escribir_payload_cache_disco({**payload, "listas_ui": {**previas, **activos["listas"]}})
    # Una alerta o una posición de un activo que no está en el Radar también necesita sus velas.
    return sorted({*cambios, *alertas, *(["eventos_macro"] if propios else []), *(["tickers"] if alertas or hecho["operaciones"] else [])})


def _ruta_deshacer():
    return motor_estado.carpeta_motor() / "importacion_deshacer.json"


def _guardar_deshacer(hecho: dict | None) -> None:
    """Lo que hizo la última importación, para poder deshacerla también después de reiniciar la app."""
    try:
        # Los conjuntos y las tuplas quedan como listas.
        escribir_texto_atomico(_ruta_deshacer(), json.dumps(hecho, ensure_ascii=False, default=sorted))
    except (OSError, TypeError, ValueError) as exc:
        _log.warning("No se pudo guardar cómo deshacer la importación: %s", exc)


@contextmanager
def _recordando(hecho: dict):
    """Olvida la importación anterior y guarda lo que haga esta, aunque se quede a medias."""
    _guardar_deshacer(None)
    try:
        yield
    finally:
        _guardar_deshacer(hecho)


def _leer_deshacer() -> dict | None:
    try:
        d = json.loads(_ruta_deshacer().read_text(encoding="utf-8"))
        if not isinstance(d, dict) or not _CLAVES_DESHACER <= set(d):
            return None
        d["eventos"] = [tuple(e) for e in d.get("eventos") or []]
    except (OSError, ValueError, TypeError):
        return None
    # Lo demás solo sirve para deshacer esto.
    return d if any(v for k, v in d.items() if k not in ("desde", "borradas", "partes", "memoria")) else None


def pendiente_de_deshacer() -> dict | None:
    """Cuándo fue la última importación y qué trajo, si se puede deshacer."""
    d = _leer_deshacer()
    return {"desde": d["desde"], "partes": d["partes"]} if d else None


def _volver(antes, puesto, ahora):
    """El valor de antes de importar, salvo lo que se haya cambiado después (en un JSON, solo esa parte)."""
    if ahora == puesto:
        return antes
    if not all(isinstance(x, dict) for x in (antes, puesto, ahora)):
        return ahora
    nada = object()
    claves = [*antes, *(k for k in ahora if k not in antes)]
    partes = {k: _volver(antes.get(k, nada), puesto.get(k, nada), ahora.get(k, nada)) for k in claves}
    return {k: v for k, v in partes.items() if v is not nada}


def _volver_texto(clave: str, antes: str, puesto: str, ahora: str) -> str:
    if ahora == puesto:
        return antes
    if clave in _CLAVES_ACTIVOS:
        a, p, h = _lista(antes), _lista(puesto), _lista(ahora)
        quitados = set(p) - set(h)
        final = list(dict.fromkeys([*(t for t in a if t not in quitados), *(t for t in h if t not in p)]))
        return ", ".join(final or a)
    objs = [_leer_objeto(t) for t in (antes, puesto, ahora)]
    return ahora if None in objs else _json(_volver(*objs))


def _sin_capital(grupo: dict[str, dict] | None) -> dict:
    """Para saber si la moviste después: el capital anotado cambia solo al cerrar o corregir otras."""
    return {i: {k: v for k, v in p.items() if k != capital_cuenta.CLAVE} for i, p in (grupo or {}).items()}


def _deshacer_operaciones(d: dict) -> bool:
    """Devuelve las operaciones y el capital a como estaban. True si el capital lo cambiaste a mano después y se queda."""
    capital = d.get("capital")
    if not d["operaciones"] and not capital:
        return False
    with PositionManager.bloqueo_posiciones():
        actuales = PositionManager.cargar_posiciones()
        grupos = _por_operacion(actuales)
        vuelven = {r: x["antes"] for r, x in d["operaciones"].items() if _sin_capital(grupos.get(r)) == _sin_capital(x["despues"])}
        quedan = [p for p in actuales if _raiz(p) not in vuelven]
        # Las que borraste del Diario después también se deshacen, con lo que hizo el borrado.
        fuera = [x for r, x in d["operaciones"].items() if r in vuelven or r not in grupos]
        a_mano = bool(capital) and capital_cuenta.cambiado_a_mano(actuales, capital)
        ids = {i for x in fuera for i in x["ids"]}
        resto = capital_cuenta.revertir_borrados(quedan, ids, d["desde"])
        movido = not capital or capital_cuenta.al_deshacer_importacion(
            quedan,
            [c for x in fuera for c in x["cierres"]],
            sum(x["sumado"] for x in fuera),
            capital,
            a_mano=a_mano,
        )
        PositionManager.guardar_posiciones([*quedan, *(p for g in vuelven.values() for p in g.values())])
        if resto and not a_mano:
            capital_cuenta._sumar_a_config(resto)
        capital_cuenta.recuperar_borradas(d["borradas"], ids, olvidadas=movido)
        # 🧠 Las importadas que borraste después dejan también la memoria de su portafolio (con la versión de antes, si la había).
        capturas_portafolio.olvidar(
            ids, salvo=d.get("memoria"), volver={i: p for x in fuera for g in (x["antes"],) for i, p in g.items() if i in ids}
        )
        return not movido or bool(resto and a_mano)


def deshacer() -> dict:
    """Quita lo que trajo la última importación y devuelve los ajustes que había.

    Lo que hayas cambiado después se respeta: una operación importada que ya moviste, un activo que añadiste, un ajuste que
    tocaste o lo que sumaron al capital los cierres de después."""
    with _LOCK:
        d = _leer_deshacer()
        if d is None:
            raise ErrorImportacion("No hay ninguna importación para deshacer.")
        capital_a_mano = _deshacer_operaciones(d)
        SignalHistoryManager.eliminar_senales_por_id(d["senales"])
        historial_notificaciones.borrar(*d["notificaciones"])
        ia_historial.quitar_importados(d.get("ia") or {})
        capturas_portafolio.borrar(*d["portafolios"])
        capturas_portafolio.olvidar({i for v in (d.get("memoria_traida") or {}).values() for i in v}, salvo=d.get("memoria"))
        movimientos_capital.quitar(*(d.get("movimientos") or []))
        if d["chunckies"]:
            with ajustes_presets._LOCK:
                mios = PresetManager.cargar_presets()
                PresetManager._escribir_presets({n: i for n, i in mios.items() if d["chunckies"].get(n) != i})
        ids, claves = set(d.get("alertas") or []), set(d.get("eventos") or [])

        ahora = _mapa_config(config_persistencia.cargar_configuracion()) if d["config"] else {}
        vuelta = {
            k: x["antes"] if ahora[k] == x["puesto"] else _volver_texto(k, *(x.get("fijados") or (x["antes"], x["puesto"])), ahora[k])
            for k, x in d["config"].items()
        }
        if "tickers" in vuelta and "favoritos_ejecucion" not in vuelta:
            # Los que marcaste después entre los que se van dejan de ser favoritos, como al quitarlos del Radar.
            se_van = set(_lista(ahora["tickers"])) - set(_lista(vuelta["tickers"]))
            vuelta["favoritos_ejecucion"] = ", ".join(t for t in _lista(ahora["favoritos_ejecucion"]) if t not in se_van)
        tocados = any(ahora[k] != x["puesto"] for k, x in d["config"].items())

        def quitar(cfg: dict) -> None:
            if tocados:
                # Los ajustes a la vista son los de su marco: si se tocó algo después, se vuelven a leer de ahí.
                for clave, normalizar in (
                    (config_por_marco.CLAVE_CFG, config_por_marco.normalizar),
                    (config_por_marco.CLAVE_NTFY, config_por_marco.normalizar_ntfy),
                ):
                    if clave in vuelta:
                        cfg.update(copy.deepcopy(normalizar(cfg.get(clave)).get(cfg.get("marco"), {})))
                if any(x.get("fijados") for x in d["config"].values()):
                    ajustes_avanzados.fijar_otros_marcos(cfg, str(cfg.get("marco", "")))
            for k in ("alertas_precio_activas", "alertas_precio_disparadas"):
                cfg[k] = [a for a in cfg.get(k) or [] if str(a.get("id")) not in ids]
            cfg["eventos_macro"] = [
                e for e in eventos_macro.filas(cfg.get("eventos_macro")) if e.get("auto_id") or _clave_evento(e) not in claves
            ]

        _escribir_config(vuelta, quitar if ids or claves or tocados else None)
        if d["listas"]:
            payload = ticker_cache_disco._leer_payload_cache_disco()
            listas = dict(payload.get("listas_ui") or {})
            for n, x in d["listas"].items():
                if listas.get(n) == x["puesto"]:
                    listas = {**listas, n: x["antes"]} if x["antes"] else {k: v for k, v in listas.items() if k != n}
            ticker_cache_disco._escribir_payload_cache_disco({**payload, "listas_ui": listas})
        _guardar_deshacer(None)
    mensaje = "↩️ Importación deshecha."
    if capital_a_mano:
        mensaje += " Tu capital se queda como lo cambiaste después: revísalo en 💼 Gestión de Riesgo."
    return {"ok": True, "claves": sorted({*d["config"], "tickers", "capital"}), "deshacer": None, "mensaje": mensaje}
