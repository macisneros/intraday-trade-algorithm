"""Detección de movimientos fuertes de precio (subidas y caídas) para el menú 🔔 Notificaciones.

Siempre se mide con velas de 5m (las más finas de la app), sea cual sea el marco activo. Solo informa:
no cambia veredictos ni posiciones.
Este módulo NO importa streamlit.
"""

from datetime import timedelta
import json

import numpy as np
import pandas as pd

from nucleo import alcance_sector

MARCOS_MOVIMIENTO = ("5m", "15m", "1h", "4h", "1D", "1W")
MINUTOS_MARCO = {"5m": 5, "15m": 15, "1h": 60, "4h": 240}
PCT_DEFECTO = {"5m": 1.0, "15m": 2.0, "1h": 3.0, "4h": 4.0, "1D": 5.0, "1W": 8.0}
# Los marcos de un grupo comparten la cuenta de avisos repetidos. Van aparte para que un movimiento lento
# (4h, día, semana) que sigue vigente no silencie uno rápido.
GRUPO_MARCO = {"5m": "I", "15m": "I", "1h": "I", "4h": "H", "1D": "D", "1W": "W"}
# Sin tope: un movimiento fuerte puede ser mucho mayor (p. ej. en 1D o 1W).
PCT_MIN, PCT_PASO = 1.0, 0.5
MARCOS_DEFECTO = ("15m", "1D")
DIRECCIONES_MOVIMIENTO = ("Ambas", "Solo subidas", "Solo caídas")
ALCANCES_MOVIMIENTO = ("Todos", "Solo favoritos", "Activos específicos", alcance_sector.POR_SECTOR)

# Una vela de 5m más vieja que esto (mercado cerrado, datos atrasados) no genera avisos.
MINUTOS_MAX_ANTIGUEDAD = 20
# Minutos sin cumplirse tras los que el mismo movimiento intradía cuenta como uno nuevo.
MINUTOS_NUEVO_EPISODIO = 30

CLAVES_CFG = (
    "ntfy_mov_activo",
    "ntfy_mov_direccion",
    "ntfy_mov_marcos",
    "ntfy_mov_pct",
    "ntfy_mov_alcance",
    "ntfy_mov_tickers",
    "ntfy_mov_sectores",
)


def _desde_json(raw):
    if isinstance(raw, str):
        try:
            return json.loads(raw)
        except ValueError:
            return None
    return raw


def normalizar_marcos(raw) -> list[str]:
    """Marcos válidos en orden canónico. Una lista vacía se respeta; un valor ilegible da los de defecto."""
    datos = _desde_json(raw)
    if not isinstance(datos, (list, tuple, set)):
        return list(MARCOS_DEFECTO)
    elegidos = {str(m).strip() for m in datos}
    return [m for m in MARCOS_MOVIMIENTO if m in elegidos]


def normalizar_pct(raw) -> dict[str, float]:
    """Porcentaje mínimo de cada marco: desde 1%, sin tope, en pasos de 0.5%."""
    datos = _desde_json(raw)
    datos = datos if isinstance(datos, dict) else {}
    salida = {}
    for m in MARCOS_MOVIMIENTO:
        try:
            v = float(datos.get(m, PCT_DEFECTO[m]))
        except (TypeError, ValueError):
            v = PCT_DEFECTO[m]
        if not np.isfinite(v):
            v = PCT_DEFECTO[m]
        salida[m] = float(max(round(v / PCT_PASO) * PCT_PASO, PCT_MIN))
    return salida


def normalizar_config(origen: dict | None) -> dict:
    """Configuración completa y válida del aviso a partir de params, del CSV o de un Chunckie."""
    o = origen if isinstance(origen, dict) else {}
    activo = o.get("ntfy_mov_activo", False)
    if isinstance(activo, str):
        activo = activo.strip().lower() in ("true", "1", "si", "sí")
    direccion = str(o.get("ntfy_mov_direccion", "Ambas")).strip()
    alcance = str(o.get("ntfy_mov_alcance", "Todos")).strip()
    tickers = o.get("ntfy_mov_tickers") or []
    if isinstance(tickers, str):
        tickers = tickers.split(",")
    return {
        "ntfy_mov_activo": bool(activo),
        "ntfy_mov_direccion": direccion if direccion in DIRECCIONES_MOVIMIENTO else "Ambas",
        "ntfy_mov_marcos": normalizar_marcos(o.get("ntfy_mov_marcos")),
        "ntfy_mov_pct": normalizar_pct(o.get("ntfy_mov_pct")),
        "ntfy_mov_alcance": alcance if alcance in ALCANCES_MOVIMIENTO else "Todos",
        "ntfy_mov_tickers": list(dict.fromkeys(str(t).strip().upper() for t in tickers if str(t).strip())),
        "ntfy_mov_sectores": alcance_sector.normalizar(o.get("ntfy_mov_sectores")),
    }


def _cierres(df) -> pd.Series | None:
    if (
        not isinstance(df, pd.DataFrame)
        or df.empty
        or "Close" not in df.columns
        or not isinstance(df.index, pd.DatetimeIndex)
    ):
        return None
    c = pd.to_numeric(df["Close"], errors="coerce").dropna()
    c = c[c > 0]
    return c if len(c) >= 2 else None


def _cierre_antes_de(dia, c5: pd.Series, df_1d) -> float | None:
    """Último cierre anterior a `dia` (de las velas 1D; si faltan, de las de 5m)."""
    for serie in (_cierres(df_1d), c5):
        if serie is not None:
            previas = serie[[d < dia for d in serie.index.date]]
            if len(previas):
                return float(previas.iloc[-1])
    return None


def medir_movimientos(df_5m, df_1d, marcos) -> dict | None:
    """Cambio % del último precio en cada marco pedido.

    5m–4h se comparan con el precio de hace ese tiempo; al abrir, con el cierre anterior (incluye el hueco).
    1D se compara con el cierre de la sesión anterior y 1W con el último de la semana pasada. `veces` = cuántas veces el movimiento medio de ese
    activo en ese mismo marco (solo informativo).
    """
    c5 = _cierres(df_5m)
    if c5 is None:
        return None
    ts, precio = c5.index[-1], float(c5.iloc[-1])
    hoy = ts.date()
    c1 = _cierres(df_1d)
    cambios = {}
    for m in marcos:
        desde_cierre = m in ("1D", "1W")
        habitual = np.nan
        if m == "1D":
            ref = _cierre_antes_de(hoy, c5, df_1d)
            if c1 is not None:
                habitual = c1.iloc[:-1].pct_change().abs().tail(20).mean() * 100.0
        elif m == "1W":
            ref = _cierre_antes_de(hoy - timedelta(days=hoy.weekday()), c5, df_1d)
            if c1 is not None:
                semanas = c1.resample("W-FRI").last().dropna()
                habitual = semanas.iloc[:-1].pct_change().abs().tail(20).mean() * 100.0
        else:
            pos = int(c5.index.searchsorted(ts - pd.Timedelta(minutes=MINUTOS_MARCO[m]), side="right")) - 1
            ref = float(c5.iloc[pos]) if pos >= 0 else None
            desde_cierre = pos >= 0 and c5.index[pos].date() < ts.date()
            habitual = c5.pct_change(MINUTOS_MARCO[m] // 5).abs().mean() * 100.0
        if ref is None:
            continue
        pct = (precio / ref - 1.0) * 100.0
        veces = abs(pct) / habitual if np.isfinite(habitual) and habitual > 0 else None
        cambios[m] = {"pct": pct, "ref": ref, "veces": veces, "desde_cierre": desde_cierre}
    return {"precio": precio, "ts": ts, "cambios": cambios}


def es_reciente(ts, ahora=None) -> bool:
    """True si la vela de 5m que empezó en `ts` cerró hace poco (no es de una sesión terminada)."""
    ts = pd.Timestamp(ts)
    if ts.tzinfo is None:
        ts = ts.tz_localize("America/New_York")
    ahora = pd.Timestamp(ahora) if ahora is not None else pd.Timestamp.now(tz="America/New_York")
    return ahora - ts <= pd.Timedelta(minutes=5 + MINUTOS_MAX_ANTIGUEDAD)


def corresponde_avisar(previo, *, grupo: str, precio: float, ts, signo: int, pct_min: float) -> bool:
    """Evita repetir: solo avisa de nuevo si es otro episodio (otro día en 1D, otra semana en 1W) o si el precio avanzó
    otro `pct_min` % en la misma dirección desde el último aviso."""
    if not isinstance(previo, dict):
        return True
    try:
        precio_prev = float(previo["precio"])
        ts_prev = pd.Timestamp(previo["ultima_vela"])
    except (KeyError, TypeError, ValueError):
        return True
    ts_cmp = pd.Timestamp(ts)
    ts_cmp = ts_cmp.tz_localize(None) if ts_cmp.tzinfo is not None else ts_cmp
    if grupo == "D":
        if ts_prev.date() != ts_cmp.date():
            return True
    elif grupo == "W":
        if ts_prev.isocalendar()[:2] != ts_cmp.isocalendar()[:2]:
            return True
    elif ts_cmp - ts_prev > pd.Timedelta(minutes=MINUTOS_NUEVO_EPISODIO):
        return True
    return signo * (precio / precio_prev - 1.0) * 100.0 >= pct_min - 1e-9
