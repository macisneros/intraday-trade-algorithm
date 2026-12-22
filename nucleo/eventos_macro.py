"""📅 Eventos de 🌐 Contexto Macro con fecha: cuándo cuentan, a quién afectan y qué se avisa, sin Streamlit.

Cada fila de `eventos_macro` puede llevar `fecha` («AAAA-MM-DD», hora NY). Sin fecha cuenta todos los días, como
siempre; con fecha, solo ese día. Las que agrega la app (`nucleo/calendario_macro.py`) llevan además `auto_id`.

Un evento con fecha e impacto ALTO o MEDIO, además de su ventana de siempre:
- es un motivo para entrar por partes ese mismo día, hasta 2 horas después de su hora;
- pone en pausa las partes nuevas desde 30 minutos antes hasta que pasa su ventana (mínimo 15 minutos después).
"""
from __future__ import annotations

from datetime import date, datetime

import pandas as pd

_TZ_NY = "America/New_York"
_MIN_CAUTELA_DESPUES = 120
_MIN_PAUSA_ANTES = 30
_MIN_PAUSA_DESPUES = 15
_IMPACTOS_CAUTELA = ("ALTO", "MEDIO")


def _si(v) -> bool:
    return v.strip().lower() in ("true", "1", "yes", "si", "sí") if isinstance(v, str) else bool(v)


def fecha_valida(txt) -> str:
    """«AAAA-MM-DD» si es una fecha real, "" si está vacía o no lo es."""
    s = str(txt or "").strip()
    try:
        return s if len(s) == 10 and date.fromisoformat(s) else ""
    except ValueError:
        return ""


def filas(eventos) -> list[dict]:
    if isinstance(eventos, pd.DataFrame):
        eventos = eventos.to_dict(orient="records")
    return [e for e in eventos if isinstance(e, dict)] if isinstance(eventos, (list, tuple)) else []


def cuenta_ese_dia(ev: dict, fecha_ny: str) -> bool:
    """Una fila sin fecha cuenta todos los días; con fecha, solo el suyo."""
    f = str(ev.get("fecha") or "").strip()
    return not f or f == str(fecha_ny or "")


def momento(params: dict | None = None) -> datetime:
    """Ahora en NY, o el instante del Modo Replay si `params` está en Replay."""
    p = params or {}
    if p.get("modo_replay") and p.get("replay_ts_iso"):
        try:
            t = pd.Timestamp(p["replay_ts_iso"])
            t = t.tz_localize(_TZ_NY) if t.tzinfo is None else t.tz_convert(_TZ_NY)
            return t.to_pydatetime()
        except Exception:
            pass
    return pd.Timestamp.now(tz=_TZ_NY).to_pydatetime()


def activos_del_dia(eventos, fecha_ny: str) -> list[dict]:
    """Filas marcadas como «Activa» que cuentan ese día."""
    return [e for e in filas(eventos) if _si(e.get("activo", False)) and cuenta_ese_dia(e, fecha_ny)]


def para_firma(params: dict) -> dict:
    """`params` con solo los eventos de hoy: que la app agregue uno para dentro de un mes, o que edites uno lejano,
    no cuenta como un cambio de ajustes de evaluación."""
    if "eventos_macro" not in params:
        return params
    return {**params, "eventos_macro": activos_del_dia(params.get("eventos_macro"), momento(params).date().isoformat())}


def _minutos(hora) -> int | None:
    try:
        h, m = str(hora or "").strip().split(":")[:2]
        return int(h) * 60 + int(m)
    except ValueError:
        return None


def en_ventana_ahora(params: dict, margen_min: int = 6) -> bool:
    """¿Estamos cerca de la hora de algún evento de hoy? Solo entonces la evaluación depende del minuto exacto."""
    if not params.get("contexto_macro_activo", True):
        return False
    t = momento(params)
    ahora = t.hour * 60 + t.minute
    ventana = max(5, int(params.get("ventana_macro_min", 15) or 15)) + margen_min
    for e in activos_del_dia(params.get("eventos_macro"), t.date().isoformat()):
        m = _minutos(e.get("hora_ny"))
        if m is not None and not _si(e.get("todo_el_dia", False)) and abs(ahora - m) <= ventana:
            return True
    return False


def _afecta(ev: dict, ticker: str) -> bool:
    objetivos = {t.strip().upper() for t in str(ev.get("activos") or "TODOS").replace(";", ",").split(",") if t.strip()}
    return bool(objetivos & {"TODOS", "ALL", str(ticker or "").strip().upper()})


def _con_fecha_de_hoy(params: dict | None, t: datetime) -> list[dict]:
    p = params or {}
    if not p.get("contexto_macro_activo", True):
        return []
    hoy = t.date().isoformat()
    return [e for e in activos_del_dia(p.get("eventos_macro"), hoy) if str(e.get("fecha") or "").strip() == hoy]


def _nombres(evs: list[dict]) -> str:
    nombres = list(dict.fromkeys(str(e.get("evento") or "Evento").strip() for e in evs))
    return nombres[0] if len(nombres) == 1 else ", ".join(nombres[:-1]) + " y " + nombres[-1]


def _cuando(evs: list[dict]) -> str:
    horas = sorted({str(e.get("hora_ny") or "") for e in evs if not _si(e.get("todo_el_dia", False))})
    return " y ".join(horas)


def motivo_cautela(params: dict | None, ticker: str, ahora: datetime | None = None) -> str:
    """Motivo para entrar por partes si hoy hay un evento importante para `ticker` («hoy a las 14:00: …»), o ""."""
    t = ahora or momento(params)
    minuto = t.hour * 60 + t.minute
    evs = []
    for e in _con_fecha_de_hoy(params, t):
        if str(e.get("impacto") or "").upper() not in _IMPACTOS_CAUTELA or not _afecta(e, ticker):
            continue
        m = _minutos(e.get("hora_ny"))
        if _si(e.get("todo_el_dia", False)) or (m is not None and minuto <= m + _MIN_CAUTELA_DESPUES):
            evs.append(e)
    if not evs:
        return ""
    cuando = _cuando(evs)
    return f"hoy{' a las ' + cuando if cuando else ''}: {_nombres(evs)}"


def pausa_partes(params: dict | None, ticker: str, ahora: datetime | None = None) -> str:
    """Motivo para no comprar otra parte ahora mismo por un evento importante a punto de salir o recién salido."""
    t = ahora or momento(params)
    minuto = t.hour * 60 + t.minute
    despues = max(_MIN_PAUSA_DESPUES, int((params or {}).get("ventana_macro_min", 15) or 15))
    for e in _con_fecha_de_hoy(params, t):
        m = _minutos(e.get("hora_ny"))
        if m is None or _si(e.get("todo_el_dia", False)) or not _afecta(e, ticker):
            continue
        if str(e.get("impacto") or "").upper() in _IMPACTOS_CAUTELA and m - _MIN_PAUSA_ANTES <= minuto <= m + despues:
            return f"{str(e.get('evento') or 'evento').strip()} a las {e.get('hora_ny')}"
    return ""


def aviso_del_dia(params: dict | None) -> str:
    """Una línea con lo que queda hoy: «📅 Hoy a las 08:30 (NY): Inflación PCE y PIB.», o ""."""
    t = momento(params)
    minuto = t.hour * 60 + t.minute
    todo_dia, por_hora = [], {}
    for e in _con_fecha_de_hoy(params, t):
        if _si(e.get("todo_el_dia", False)):
            todo_dia.append(e)
            continue
        m = _minutos(e.get("hora_ny"))
        if m is not None and m >= minuto:
            por_hora.setdefault((m, str(e.get("hora_ny"))), []).append(e)
    partes = [_nombres(todo_dia)] if todo_dia else []
    partes += [f"{_nombres(evs)} ({hora} NY)" for (_, hora), evs in sorted(por_hora.items(), key=lambda x: x[0])]
    return f"📅 **Hoy:** {' · '.join(partes)}." if partes else ""


def conservar_automaticos(nuevos, actuales) -> list[dict]:
    """Al restablecer o aplicar un Chunckie: los eventos que agregó la app se quedan como están ahora."""
    return [e for e in filas(actuales) if e.get("auto_id")] + [e for e in filas(nuevos) if not e.get("auto_id")]
