"""🌐 Contexto Macro y Eventos desde la API: lectura normalizada y validación, sin Streamlit.

Los ajustes macro son compartidos (no son por marco). Se guardan con las mismas claves y formatos que la
barra lateral de Streamlit (`render_contexto_macro`): la escena fija el entorno y la dirección salvo en
«Personalizado», los activos pausados se guardan como texto «AAA, BBB» y los eventos como lista de filas
normalizadas.

Este módulo NO importa streamlit ni ui/.
"""
from __future__ import annotations

import re

from nucleo.eventos_macro import PARA_TODOS, fecha_valida, separar_activos
from nucleo.esquema_heatmaps_macro import ALIAS_ESCENAS_MACRO, ESCENAS_MACRO, escena_desde_cfg, normalizar_df_eventos

MODOS = ("NORMAL", "RIESGO_ON", "RIESGO_OFF", "EVENTO_PROXIMO")
SESGOS = ("NEUTRAL", "ALCISTA", "BAJISTA")
ALCANCES = ("Todos los activos", "Solo activos indicados")
IMPACTOS = ("ALTO", "MEDIO", "BAJO")
CLAVES = (
    "contexto_macro_activo",
    "escena_macro",
    "modo_macro",
    "sesgo_macro",
    "pausa_inmediata_noticia",
    "alcance_pausa_noticia",
    "tickers_pausa_noticia",
    "bloquear_evento_macro",
    "ventana_macro_min",
    "mult_evento_macro",
    "eventos_macro",
)
_REGEX_TICKER = re.compile(r"^[A-Z0-9^][A-Z0-9.\-=^]{0,14}$")
_REGEX_HORA = re.compile(r"^([01]?\d|2[0-3]):[0-5]\d$")
MAX_EVENTOS = 50
MAX_TEXTO_ACTIVOS = 400


def lista_tickers(texto) -> list[str]:
    """«AAA, bbb; AAA» → ["AAA", "BBB"] (como la barra lateral)."""
    if isinstance(texto, (list, tuple)):
        texto = ",".join(str(t) for t in texto)
    return list(dict.fromkeys(t.strip().upper() for t in str(texto or "").replace(";", ",").split(",") if t.strip()))


def _tabla(eventos) -> list[dict]:
    """Filas normalizadas. Sin ninguna, vacía: `normalizar_df_eventos` pondría una de ejemplo."""
    filas = eventos if isinstance(eventos, list) else []
    filas = [e for e in filas if isinstance(e, dict) and any(str(e.get(c) or "").strip() for c in ("hora_ny", "evento", "activos"))]
    return normalizar_df_eventos(filas).to_dict(orient="records") if filas else []


def valores(cfg: dict) -> dict:
    """Lo guardado, tal como lo muestra la barra lateral al abrirla."""
    escena = escena_desde_cfg(cfg)
    modo = str(cfg.get("modo_macro", "NORMAL")).upper()
    sesgo = str(cfg.get("sesgo_macro", "NEUTRAL")).upper()
    if escena != "Personalizado":
        modo, sesgo, _ = ESCENAS_MACRO[escena]
    alcance = str(cfg.get("alcance_pausa_noticia", "Todos los activos")).strip()
    return {
        "contexto_macro_activo": bool(cfg.get("contexto_macro_activo", True)),
        "escena_macro": escena,
        "modo_macro": modo if modo in MODOS else "NORMAL",
        "sesgo_macro": sesgo if sesgo in SESGOS else "NEUTRAL",
        "pausa_inmediata_noticia": bool(cfg.get("pausa_inmediata_noticia", False)),
        "alcance_pausa_noticia": alcance if alcance in ALCANCES else "Todos los activos",
        "tickers_pausa_noticia": lista_tickers(cfg.get("tickers_pausa_noticia", "")),
        "bloquear_evento_macro": bool(cfg.get("bloquear_evento_macro", False)),
        "ventana_macro_min": int(min(max(int(cfg.get("ventana_macro_min", 15)), 5), 60)),
        "mult_evento_macro": float(min(max(float(cfg.get("mult_evento_macro", 0.65)), 0.20), 1.20)),
        "eventos_macro": _tabla(cfg.get("eventos_macro")),
    }


def _numero(valor, minimo, maximo, paso, entero=False):
    if isinstance(valor, bool) or not isinstance(valor, (int, float)):
        raise ValueError("debe ser un número")
    num = float(valor)
    if num != num or num < minimo - 1e-9 or num > maximo + 1e-9:
        raise ValueError(f"debe estar entre {minimo:g} y {maximo:g}")
    pasos = (num - minimo) / paso
    if abs(pasos - round(pasos)) > 1e-6:
        raise ValueError(f"debe ir en pasos de {paso:g}")
    return int(round(num)) if entero else round(num, 6)


def _activos(texto, fila: int) -> str:
    """«spy qqq» → «SPY, QQQ»; vacío o con «todos», «TODOS»."""
    tks = separar_activos(texto)
    malos = [t for t in tks if not _REGEX_TICKER.match(t)]
    if malos:
        raise ValueError(f"fila {fila}: activos con formato inválido: {', '.join(malos)}")
    return "TODOS" if not tks or PARA_TODOS & set(tks) else ", ".join(tks)


def _eventos(raw, n_actuales: int = 0) -> list[dict]:
    if not isinstance(raw, list):
        raise ValueError("debe ser una lista de eventos")
    # Si ya hay más del máximo (p. ej. al importar), se pueden seguir editando y quitando.
    if len(raw) > max(MAX_EVENTOS, n_actuales):
        raise ValueError(f"máximo {MAX_EVENTOS} eventos")
    salida = []
    for i, ev in enumerate(raw, start=1):
        if not isinstance(ev, dict):
            raise ValueError(f"fila {i}: formato inválido")
        textos = [str(ev.get(c, "") or "").strip() for c in ("hora_ny", "evento", "activos")]
        if not any(textos):
            continue
        hora = textos[0]
        if not hora and ev.get("todo_el_dia") is not True:
            raise ValueError(f"fila {i}: escribe la hora (HH:MM) o marca «Todo el día»")
        if hora and not _REGEX_HORA.match(hora):
            raise ValueError(f"fila {i}: la hora debe ser HH:MM (NY)")
        imp = str(ev.get("impacto", "") or "").strip().upper()
        if imp and imp not in IMPACTOS:
            raise ValueError(f"fila {i}: impacto válido ALTO, MEDIO o BAJO")
        fecha = str(ev.get("fecha", "") or "").strip()
        if fecha and not fecha_valida(fecha):
            raise ValueError(f"fila {i}: la fecha debe ser AAAA-MM-DD")
        if len(str(ev.get("auto_id", "") or "")) > 40:
            raise ValueError(f"fila {i}: formato inválido")
        for campo in ("evento", "activos"):
            if len(str(ev.get(campo, "") or "")) > (MAX_TEXTO_ACTIVOS if campo == "activos" else 120):
                raise ValueError(f"fila {i}: «{campo}» es demasiado largo")
        for campo in ("activo", "todo_el_dia"):
            if campo in ev and not isinstance(ev[campo], bool):
                raise ValueError(f"fila {i}: «{campo}» debe ser verdadero o falso")
        salida.append({**ev, "activos": _activos(ev.get("activos"), i)})
    return _tabla(salida)


def validar(cambios: dict, actual: dict) -> tuple[dict, dict[str, str]]:
    """(valores listos para guardar, errores por clave). `actual` es la configuración guardada."""
    ok: dict = {}
    errores: dict[str, str] = {}
    for k, v in cambios.items():
        try:
            if k in ("contexto_macro_activo", "pausa_inmediata_noticia", "bloquear_evento_macro"):
                if not isinstance(v, bool):
                    raise ValueError("debe ser verdadero o falso")
                ok[k] = v
            elif k == "escena_macro":
                esc = ALIAS_ESCENAS_MACRO.get(str(v), str(v))
                if esc not in ESCENAS_MACRO:
                    raise ValueError(f"valores válidos: {', '.join(ESCENAS_MACRO)}")
                ok[k] = esc
            elif k == "modo_macro":
                if v not in MODOS:
                    raise ValueError(f"valores válidos: {', '.join(MODOS)}")
                ok[k] = v
            elif k == "sesgo_macro":
                if v not in SESGOS:
                    raise ValueError(f"valores válidos: {', '.join(SESGOS)}")
                ok[k] = v
            elif k == "alcance_pausa_noticia":
                if v not in ALCANCES:
                    raise ValueError(f"valores válidos: {', '.join(ALCANCES)}")
                ok[k] = v
            elif k == "tickers_pausa_noticia":
                tks = lista_tickers(v)
                malos = [t for t in tks if not _REGEX_TICKER.match(t)]
                if malos:
                    raise ValueError(f"formato inválido: {', '.join(malos)}")
                ok[k] = ", ".join(tks)
            elif k == "ventana_macro_min":
                ok[k] = _numero(v, 5, 60, 5, entero=True)
            elif k == "mult_evento_macro":
                ok[k] = _numero(v, 0.20, 1.20, 0.05)
            elif k == "eventos_macro":
                ok[k] = _eventos(v, len(actual.get(k) or []))
        except ValueError as e:
            errores[k] = str(e)
    if errores:
        return {}, errores
    # La escena fija entorno y dirección, salvo en «Personalizado»; el bloqueo de eventos solo hereda el default
    # al cambiar de escena si el usuario no lo especificó aparte (como `_sincronizar_escena_macro` en Streamlit).
    escena = ok.get("escena_macro", escena_desde_cfg(actual))
    if escena != "Personalizado":
        modo, sesgo, bloquear = ESCENAS_MACRO[escena]
        if "escena_macro" in ok or "modo_macro" in ok or "sesgo_macro" in ok:
            ok["modo_macro"], ok["sesgo_macro"] = modo, sesgo
        if "escena_macro" in ok and "bloquear_evento_macro" not in ok:
            ok["bloquear_evento_macro"] = bool(bloquear)
    return ok, {}
