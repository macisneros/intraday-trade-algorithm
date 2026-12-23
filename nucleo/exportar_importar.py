"""📦 Pasar la información de la app de una instancia a otra con un solo CSV (`seccion,clave,valor`).

Al exportar y al importar se elige qué partes. Las listas (operaciones, señales, Chunckies, alertas, eventos y avisos) se combinan:
se añade lo que falta y lo que ya había se queda. Los ajustes y el capital se reemplazan, y con los activos y favoritos se
elige si añadirlos o reemplazarlos. Todo se puede deshacer mientras la API siga abierta.

No viajan el tema de ntfy (ni ningún otro secreto), el Modo Replay ni lo que la app descarga sola (velas, calendario
macro, sectores…). Este módulo NO importa streamlit.
"""
from __future__ import annotations

import copy
from datetime import datetime
import io
import json
import re
import threading
from typing import Callable

import pandas as pd

from nucleo import (
    ajustes_presets,
    config_escritura,
    config_persistencia,
    eventos_macro,
    historial_notificaciones,
    motor_estado,
    ticker_cache_disco,
)
from nucleo.presets_manager import SECCIONES_PRESET, PresetManager
from positions_manager import TZ_NY, PositionManager
from signal_history import COLUMNAS_HISTORIAL, SignalHistoryManager

VERSION = 1
COLUMNAS = ["seccion", "clave", "valor"]

# Orden y nombre de cada parte en la pantalla.
SECCIONES: dict[str, str] = {
    "operaciones": "💼 Posiciones abiertas",
    "diario": "📒 Diario de operaciones cerradas",
    "capital": "💰 Capital de la cuenta",
    "activos": "📡 Activos en Radar y favoritos",
    "ajustes": "⚙️ Ajustes",
    "chunckies": "🧩 Chunckies",
    "alertas": "🎯 Alertas de precio",
    "eventos": "📅 Eventos programados por ti",
    "senales": "📹 Señales grabadas",
    "notificaciones": "🔔 Historial de notificaciones",
}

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

_LOCK = threading.Lock()
# Lo que hizo la última importación, para poder deshacerla.
_DESHACER: dict | None = None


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
    "chunckies": ("Chunckie", "Chunckies"),
    "alertas": ("alerta", "alertas"),
    "eventos": ("evento", "eventos"),
    "senales": ("señal", "señales"),
    "notificaciones": ("notificación", "notificaciones"),
}


def _filas_exportar(elegidas: set[str]) -> dict[str, list[tuple[str, str, str]]]:
    """Filas del CSV de cada parte pedida (sin las que están vacías)."""
    partes: dict[str, list[tuple[str, str, str]]] = {}
    if elegidas & {"operaciones", "diario"}:
        posiciones = PositionManager.cargar_posiciones()
        abiertas = {raiz for raiz, grupo in _por_operacion(posiciones).items() if _abierta(grupo)}
        for p in posiciones:
            sec = "operaciones" if _raiz(p) in abiertas else "diario"
            partes.setdefault(sec, []).append(("posicion", p["id"], _json(p)))

    cfg = config_persistencia.cargar_configuracion()
    mapa = _mapa_config(cfg)
    partes["capital"] = [("capital", "capital", mapa.get("capital", ""))]
    partes["activos"] = [("activos", k, mapa.get(k, "")) for k in _CLAVES_ACTIVOS]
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
    if "notificaciones" in elegidas:
        partes["notificaciones"] = [
            ("notificacion", datetime.fromtimestamp(n["creada"], TZ_NY).isoformat(timespec="seconds"), _json(n))
            for n in historial_notificaciones.exportar()
        ]
    return {s: partes[s] for s in SECCIONES if s in elegidas and partes.get(s)}


def _csv(filas: list[tuple[str, str, str]], cabecera: bool = True) -> str:
    return pd.DataFrame(filas, columns=COLUMNAS).to_csv(index=False, header=cabecera)


def partes_exportables() -> list[dict]:
    """Lo que se puede exportar ahora mismo: cuánto hay de cada cosa y cuánto ocuparía."""
    salida = []
    for sec, filas in _filas_exportar(set(SECCIONES)).items():
        n = len(filas)
        if sec in ("operaciones", "diario"):
            n = len(_por_operacion([json.loads(v) for _, _, v in filas]))
        elif sec == "activos":
            n = len([t for t in dict((k, v) for s, k, v in filas if s == "activos")["tickers"].split(",") if t.strip()])
        salida.append(
            {
                "id": sec,
                "etiqueta": SECCIONES[sec],
                "detalle": _plural(n, *_UNIDADES[sec]) if sec in _UNIDADES else "",
                "bytes": len(_csv(filas, cabecera=False).encode("utf-8")),
            }
        )
    return salida


def exportar(secciones: list[str] | None = None) -> str:
    """CSV con esas partes de la información de la app (todas si no se dice cuáles)."""
    elegidas = set(SECCIONES if secciones is None else secciones) & set(SECCIONES)
    if not elegidas:
        raise ErrorImportacion("Elige al menos una parte para exportar.")
    filas: list[tuple[str, str, str]] = [
        ("warren", "version", str(VERSION)),
        ("warren", "exportado", datetime.now(TZ_NY).strftime("%Y-%m-%d %H:%M NY")),
    ]
    for parte in _filas_exportar(elegidas).values():
        filas += parte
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
    pares = ((k, _leer_objeto(v)) for k, v in datos.get(seccion) or [])
    return [(k, o) for k, o in pares if o is not None]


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


def _va_mas_avanzada(nueva: dict[str, dict], mia: dict[str, dict]) -> bool:
    """La del archivo es la misma operación pero posterior: cerrada aquí abierta, o con más ventas o compras."""
    if not set(mia) <= set(nueva) or not _abierta(mia):
        return False
    compras = [sum(len(p.get("historial_scale_in") or []) for p in g.values() if p["estado"] == "ABIERTA") for g in (nueva, mia)]
    return not _abierta(nueva) or len(nueva) > len(mia) or compras[0] > compras[1]


def _plan_operaciones(datos: dict, actuales: list[dict]) -> dict[str, dict]:
    validas = [p for p in (_posicion_valida(o) for _, o in _objetos(datos, "posicion")) if p]
    mias = _por_operacion(actuales)
    planes = {s: {"total": 0, "nuevas": {}, "al_dia": {}} for s in ("operaciones", "diario")}
    for raiz, grupo in _por_operacion(validas).items():
        plan = planes["operaciones" if _abierta(grupo) else "diario"]
        plan["total"] += 1
        if raiz not in mias:
            plan["nuevas"][raiz] = grupo
        elif _va_mas_avanzada(grupo, mias[raiz]):
            plan["al_dia"][raiz] = grupo
    return planes


def _plan_ajustes(datos: dict, mapa: dict[str, str]) -> dict[str, str]:
    """Ajustes del archivo que son distintos de los de aquí."""
    cambios = {
        k: v for k, v in datos.get("ajuste") or [] if k in mapa and _es_ajuste(k) and _texto_sin_secretos(v) == v
    }
    if any(v.lower() in ("nan", "inf", "-inf", "infinity", "-infinity") for v in cambios.values()):
        raise ErrorImportacion("El archivo tiene un ajuste con un valor que no es válido.")
    if not cambios:
        return {}
    try:
        # Con los valores ya normalizados: lo que esta versión no acepte no cuenta como cambio.
        final = _mapa_config(config_persistencia.configuracion_desde_mapa({**mapa, **cambios}))
    except Exception as exc:
        raise ErrorImportacion("El archivo tiene un ajuste con un valor que no es válido.") from exc
    return {k: final[k] for k in cambios if _texto_sin_secretos(final[k]) != _texto_sin_secretos(mapa[k])}


def _lista(texto: str) -> list[str]:
    return list(dict.fromkeys(t for t in (x.strip().upper() for x in texto.split(",")) if t))


def _plan_activos(datos: dict, mapa: dict[str, str], modo: str) -> dict:
    """Radar, favoritos y listas del gráfico. «anadir» deja los de aquí en su orden y pone detrás los que faltan."""

    def juntar(mios: list[str], vienen: list[str]) -> list[str]:
        return list(dict.fromkeys([*mios, *vienen])) if modo == "anadir" else vienen

    vienen = {k: [t for t in _lista(v) if _TICKER.match(t)] for k, v in datos.get("activos") or [] if k in _CLAVES_ACTIVOS}
    cambios, movs = {}, []
    for k, nombre in zip(_CLAVES_ACTIVOS, ("Activos", "Favoritos")):
        # El Radar no puede quedarse vacío; los favoritos sí.
        if k not in vienen or (k == "tickers" and not vienen[k]):
            continue
        mios = _lista(mapa.get(k, ""))
        final = juntar(mios, vienen[k])
        if final == mios:
            continue
        cambios[k] = ", ".join(final)
        entran, salen = len(set(final) - set(mios)), len(set(mios) - set(final))
        partes = [f"entran {entran}" if entran else "", f"salen {salen}" if salen else ""]
        if any(partes):
            movs.append(f"{nombre}: {' y '.join(x for x in partes if x)}")
    actuales = ticker_cache_disco._leer_payload_cache_disco().get("listas_ui")
    actuales = actuales if isinstance(actuales, dict) else {}
    listas = {}
    for nombre, obj in _objetos(datos, "lista"):
        normalizar = ticker_cache_disco.normalizar_lista_tickers
        tickers = [t for t in normalizar(obj.get("tickers") or []) if _TICKER.match(t)]
        mia = actuales.get(nombre) if isinstance(actuales.get(nombre), dict) else {}
        limpia = {
            "tickers": juntar(normalizar(mia.get("tickers") or []), tickers),
            "activo": str((mia.get("activo") if modo == "anadir" else "") or obj.get("activo") or "").strip().upper(),
        }
        if nombre and tickers and mia != limpia:
            listas[nombre] = limpia
    if cambios or listas:
        detalle = " · ".join(movs) or "Cambia el orden o la lista del gráfico"
    else:
        detalle = "Ya los tienes todos" if modo == "anadir" else "Ya son los mismos"
    return {"cambios": cambios, "listas": listas, "detalle": detalle}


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
            "datos": {k: v for k, v in _sin_secretos(obj["datos"]).items() if k in claves},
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


def _plan_alertas(datos: dict, cfg: dict, precio_de: Callable[[str], float | None] | None) -> dict[str, list[dict]]:
    from nucleo.ajustes_alertas import _ahora_ny_str, condicion_se_cumple
    from nucleo.config_schema import _parsear_lista_alertas

    mias = [a for e in ("activas", "disparadas") for a in cfg.get(f"alertas_precio_{e}") or []]
    ids, claves = {str(a.get("id")) for a in mias}, {_clave_alerta(a) for a in _parsear_lista_alertas(mias)}
    nuevas: dict[str, list[dict]] = {"activas": [], "disparadas": []}
    for estado, obj in _objetos(datos, "alerta"):
        for a in _parsear_lista_alertas([obj]):
            if estado not in nuevas or not _TICKER.match(a["ticker"]) or a["id"] in ids or _clave_alerta(a) in claves:
                continue
            ids.add(a["id"])
            claves.add(_clave_alerta(a))
            precio = precio_de(a["ticker"]) if precio_de and estado == "activas" else None
            if precio and condicion_se_cumple(a["condicion"], a["precio_objetivo"], precio):
                # El precio ya pasó por ahí: queda como disparada (se puede reactivar) en vez de avisar al importar.
                nuevas["disparadas"].append({**a, "disparada_en": _ahora_ny_str(), "precio_disparo": precio})
            else:
                nuevas[estado].append(a)
    return nuevas


def _eventos_propios(eventos) -> list[dict]:
    """Los que agregó la app llevan `auto_id`: cada instancia descarga los suyos."""
    return [e for e in eventos_macro.filas(eventos) if not e.get("auto_id")]


def _clave_evento(e: dict) -> tuple:
    return tuple(str(e.get(k) or "").strip().upper() for k in ("fecha", "hora_ny", "evento"))


def _plan_eventos(datos: dict, cfg: dict) -> list[dict]:
    claves = {_clave_evento(e) for e in eventos_macro.filas(cfg.get("eventos_macro"))}
    nuevos = []
    for _, e in _objetos(datos, "evento"):
        clave = _clave_evento(e)
        if not clave[2] or clave in claves or any(isinstance(v, (dict, list)) for v in e.values()):
            continue
        claves.add(clave)
        nuevos.append({k: v for k, v in e.items() if k != "auto_id"})
    return nuevos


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


def _plan_senales(datos: dict, hist: pd.DataFrame) -> tuple[int, list[dict]]:
    vienen = [s for _, s in _objetos(datos, "senal") if _senal_valida(s)]
    if not vienen:
        return 0, []
    ids = set(hist["id"].astype(str))
    claves = {_clave_senal(s) for s in hist.astype(object).where(hist.notna(), "").to_dict(orient="records")}
    nuevas = []
    for s in vienen:
        if str(s["id"]) in ids or _clave_senal(s) in claves:
            continue
        ids.add(str(s["id"]))
        nuevas.append({c: "" if s.get(c) is None else str(s[c]) for c in COLUMNAS_HISTORIAL})
    return len(vienen), nuevas


def _planes(datos: dict, precio_de=None, secciones: set[str] | None = None) -> dict:
    """Qué traería cada parte del archivo (solo las pedidas)."""
    pide = lambda s: secciones is None or s in secciones  # noqa: E731
    cfg = config_persistencia.cargar_configuracion()
    mapa = _mapa_config(cfg)
    planes: dict = {"cfg": cfg, "mapa": mapa}
    if pide("operaciones") or pide("diario"):
        planes.update(_plan_operaciones(datos, PositionManager.cargar_posiciones()))
    if pide("capital"):
        planes["capital"] = _plan_capital(datos, mapa)
    if pide("activos"):
        planes["activos"] = {m: _plan_activos(datos, mapa, m) for m in MODOS_ACTIVOS}
    if pide("ajustes"):
        planes["ajustes"] = _plan_ajustes(datos, mapa)
    if pide("chunckies"):
        planes["chunckies"] = _plan_chunckies(datos)
    if pide("alertas"):
        planes["alertas"] = _plan_alertas(datos, cfg, precio_de)
    if pide("eventos"):
        planes["eventos"] = _plan_eventos(datos, cfg)
    if pide("senales"):
        planes["senales"] = _plan_senales(datos, SignalHistoryManager.cargar_historial(estricto=True))
    if pide("notificaciones"):
        vienen = [n for _, n in _objetos(datos, "notificacion")]
        planes["notificaciones"] = (len(vienen), historial_notificaciones.las_que_faltan(vienen))
    return planes


def _resumen(planes: dict, datos: dict) -> list[dict]:
    """Una línea por parte que trae el archivo, con lo que cambiaría aquí."""
    filas: list[dict] = []

    def fila(sec: str, detalle: str, cambia: bool) -> None:
        filas.append({"id": sec, "etiqueta": SECCIONES[sec], "detalle": detalle, "cambia": cambia})

    def suma(sec: str, total: int, nuevas: int, extra: str = "") -> None:
        if not total:
            return
        if nuevas or extra:
            g = "o" if sec in ("chunckies", "eventos") else "a"
            partes = [_plural(nuevas, f"nuev{g}", f"nuev{g}s")] if nuevas else []
            fila(sec, " · ".join([*partes, *([extra] if extra else [])]) + f" (de {total} en el archivo)", True)
        else:
            fila(sec, "Ya lo tienes todo aquí", False)

    for sec in ("operaciones", "diario"):
        p = planes[sec]
        n = len(p["al_dia"])
        suma(sec, p["total"], len(p["nuevas"]), _plural(n, "se pone al día", "se ponen al día") if n else "")
    if planes["capital"] is not None:
        mio, suyo = float(planes["cfg"].get("capital") or 0.0), planes["capital"]
        igual = abs(mio - suyo) < 0.005
        fila("capital", "Ya es el mismo" if igual else f"Pasa de ${mio:,.2f} a ${suyo:,.2f}", not igual)
    act = planes["activos"]
    if datos.get("activos"):
        cambia = {m: bool(a["cambios"] or a["listas"]) for m, a in act.items()}
        fila("activos", act["reemplazar"]["detalle"], any(cambia.values()))
        # Aquí se elige entre añadir y reemplazar: qué pasaría con cada una.
        filas[-1]["modos"] = {m: {"detalle": a["detalle"], "cambia": cambia[m]} for m, a in act.items()}
    if datos.get("ajuste"):
        n = len(planes["ajustes"])
        fila("ajustes", f"Reemplaza los tuyos: {_plural(n, 'cambia', 'cambian')}" if n else "Ya son los mismos", bool(n))
    suma("chunckies", len(_objetos(datos, "chunckie")), len(planes["chunckies"]))
    suma("alertas", len(_objetos(datos, "alerta")), sum(map(len, planes["alertas"].values())))
    suma("eventos", len(_objetos(datos, "evento")), len(planes["eventos"]))
    suma("senales", planes["senales"][0], len(planes["senales"][1]))
    suma("notificaciones", planes["notificaciones"][0], len(planes["notificaciones"][1]))
    orden = list(SECCIONES)
    return sorted(filas, key=lambda f: orden.index(f["id"]))


def analizar(texto: str) -> dict:
    """Qué trae el archivo y qué cambiaría aquí, sin tocar nada."""
    datos = _leer(texto)
    return {
        "exportado": dict(datos["warren"]).get("exportado", ""),
        "secciones": _resumen(_planes(datos), datos),
    }


# ---------------------------------------------------------------------------
# Importar y deshacer
# ---------------------------------------------------------------------------


def importar(
    texto: str,
    secciones: list[str],
    precio_de: Callable[[str], float | None] | None = None,
    modo_activos: str = "anadir",
) -> dict:
    """Trae solo esas partes del archivo. `precio_de(ticker)` da el último precio conocido (alertas de precio).
    `modo_activos`: «anadir» los activos y favoritos a los de aquí o «reemplazar» los de aquí."""
    global _DESHACER
    elegidas = {s for s in secciones if s in SECCIONES}
    if not elegidas:
        raise ErrorImportacion("Elige al menos una parte para importar.")
    datos = _leer(texto)
    with _LOCK:
        # Se comprueba todo el archivo antes de escribir nada.
        planes = _planes(datos, precio_de, elegidas)
        if "activos" in planes:
            planes["activos"] = planes["activos"][modo_activos]
        hecho: dict = {"operaciones": {}, "senales": [], "notificaciones": [], "chunckies": {}, "config": {}, "listas": None}
        _DESHACER = hecho

        if elegidas & {"operaciones", "diario"}:
            _importar_operaciones(datos, elegidas, hecho)
        nuevas = planes["senales"][1] if "senales" in elegidas else []
        if nuevas:
            with SignalHistoryManager.bloqueo_historial():
                hist = SignalHistoryManager.cargar_historial(estricto=True)
                df = pd.DataFrame(nuevas, columns=COLUMNAS_HISTORIAL)
                SignalHistoryManager.guardar_historial(df if hist.empty else pd.concat([hist, df], ignore_index=True))
            hecho["senales"] = [s["id"] for s in nuevas]
        if "notificaciones" in elegidas:
            hecho["notificaciones"] = historial_notificaciones.importar(planes["notificaciones"][1])
        if planes.get("chunckies"):
            with ajustes_presets._LOCK:
                PresetManager._escribir_presets({**PresetManager.cargar_presets(), **planes["chunckies"]})
            hecho["chunckies"] = planes["chunckies"]
        claves = _importar_config(planes, hecho)

    partes = ", ".join(etiqueta.split(" ", 1)[1] for s, etiqueta in SECCIONES.items() if s in elegidas)
    return {"ok": True, "claves": claves, "puede_deshacer": hay_deshacer(), "mensaje": f"✅ Importado: {partes}."}


def _importar_operaciones(datos: dict, elegidas: set[str], hecho: dict) -> None:
    with PositionManager.bloqueo_posiciones():
        actuales = PositionManager.cargar_posiciones()
        # Se mira otra vez con el archivo bloqueado: el motor pudo cerrar algo entre medias.
        planes = _plan_operaciones(datos, actuales)
        grupos: dict[str, dict[str, dict]] = {}
        for sec in elegidas & set(planes):
            grupos.update({**planes[sec]["nuevas"], **planes[sec]["al_dia"]})
        if not grupos:
            return
        antes = {r: g for r, g in _por_operacion(actuales).items() if r in grupos}
        quedan = [p for p in actuales if _raiz(p) not in grupos]
        orden = {pid: i for i, (pid, _) in enumerate(datos["posicion"])}
        llegan = sorted((p for g in grupos.values() for p in g.values()), key=lambda p: orden.get(p["id"], 0))
        PositionManager.guardar_posiciones([*quedan, *llegan])
        hecho["operaciones"] = {r: {"antes": antes.get(r, {}), "despues": copy.deepcopy(g)} for r, g in grupos.items()}


def _importar_config(planes: dict, hecho: dict) -> list[str]:
    """Ajustes, activos, capital, alertas y eventos, en una sola escritura. Devuelve qué claves cambiaron."""
    cambios = dict(planes.get("ajustes") or {})
    activos = planes.get("activos") or {}
    cambios.update(activos.get("cambios") or {})
    if planes.get("capital") is not None and abs(planes["capital"] - float(planes["cfg"].get("capital") or 0.0)) >= 0.005:
        cambios["capital"] = str(planes["capital"])
    alertas = {f"alertas_precio_{e}": lista for e, lista in (planes.get("alertas") or {}).items() if lista}
    propios = planes.get("eventos") or []

    def anadir(cfg: dict) -> None:
        for k, lista in alertas.items():
            cfg[k] = [*(cfg.get(k) or []), *lista]
        if propios:
            cfg["eventos_macro"] = [*eventos_macro.filas(cfg.get("eventos_macro")), *propios]

    _escribir_config(cambios, anadir if alertas or propios else None)
    hecho["config"] = {k: planes["mapa"][k] for k in cambios}
    hecho["alertas"] = [a["id"] for lista in alertas.values() for a in lista]
    hecho["eventos"] = [_clave_evento(e) for e in propios]
    if activos.get("listas"):
        payload = ticker_cache_disco._leer_payload_cache_disco()
        previas = payload.get("listas_ui") if isinstance(payload.get("listas_ui"), dict) else {}
        hecho["listas"] = previas
        ticker_cache_disco._escribir_payload_cache_disco({**payload, "listas_ui": {**previas, **activos["listas"]}})
    # Una alerta o una posición de un activo que no está en el Radar también necesita sus velas.
    return sorted({*cambios, *alertas, *(["eventos_macro"] if propios else []), *(["tickers"] if alertas or hecho["operaciones"] else [])})


def hay_deshacer() -> bool:
    return bool(_DESHACER) and any(_DESHACER.values())


def deshacer() -> dict:
    """Quita lo que trajo la última importación y devuelve los ajustes que había.

    Lo que hayas cambiado después se respeta: una operación importada que ya moviste se queda como está."""
    global _DESHACER
    with _LOCK:
        if not hay_deshacer():
            raise ErrorImportacion("No hay ninguna importación reciente para deshacer.")
        d = _DESHACER
        if d["operaciones"]:
            with PositionManager.bloqueo_posiciones():
                actuales = PositionManager.cargar_posiciones()
                grupos = _por_operacion(actuales)
                vuelven = {r: x["antes"] for r, x in d["operaciones"].items() if grupos.get(r) == x["despues"]}
                quedan = [p for p in actuales if _raiz(p) not in vuelven]
                PositionManager.guardar_posiciones([*quedan, *(p for g in vuelven.values() for p in g.values())])
        SignalHistoryManager.eliminar_senales_por_id(d["senales"])
        historial_notificaciones.borrar(*d["notificaciones"])
        if d["chunckies"]:
            with ajustes_presets._LOCK:
                mios = PresetManager.cargar_presets()
                PresetManager._escribir_presets({n: i for n, i in mios.items() if d["chunckies"].get(n) != i})
        ids, claves = set(d.get("alertas") or []), set(d.get("eventos") or [])

        def quitar(cfg: dict) -> None:
            for k in ("alertas_precio_activas", "alertas_precio_disparadas"):
                cfg[k] = [a for a in cfg.get(k) or [] if str(a.get("id")) not in ids]
            cfg["eventos_macro"] = [
                e for e in eventos_macro.filas(cfg.get("eventos_macro")) if e.get("auto_id") or _clave_evento(e) not in claves
            ]

        _escribir_config(d["config"], quitar if ids or claves else None)
        if d["listas"] is not None:
            payload = ticker_cache_disco._leer_payload_cache_disco()
            ticker_cache_disco._escribir_payload_cache_disco({**payload, "listas_ui": d["listas"]})
        _DESHACER = None
    return {"ok": True, "claves": sorted({*d["config"], "tickers"}), "puede_deshacer": False, "mensaje": "↩️ Importación deshecha."}
