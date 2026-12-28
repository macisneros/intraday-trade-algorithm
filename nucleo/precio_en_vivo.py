"""⚡ Precio en vivo de las posiciones abiertas: la última vela de 5m que da Yahoo ahora mismo (la que está en curso),
como el «Precio en vivo» de 4️⃣ Gráfico (`vela_fantasma.leer_hoy`, que la reutiliza unos segundos).

Solo se pone detrás de las velas publicadas por el motor, en una copia en memoria: el Radar, los avisos y lo guardado no
cambian. Si Yahoo no responde, o lo último que dio tiene más de un minuto, se queda la última vela publicada. Solo en la app
real (`habilitar`, al arrancar la API), nunca en pruebas. Sin Streamlit.
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor

import pandas as pd

from nucleo import vela_fantasma
from positions_manager import TZ_NY

# Con Yahoo caído, `leer_hoy` repite su último dato: pasado este tiempo ya no es «en vivo».
_MAX_ANTIGUEDAD_S = 60.0
_OHLCV = ("Open", "High", "Low", "Close", "Volume")
# Apagado hasta que la API arranca de verdad: en las pruebas no se pide nada a Yahoo.
_habilitado = False


def habilitar(activo: bool = True) -> None:
    global _habilitado
    _habilitado = bool(activo)


def _ny(ts) -> pd.Timestamp:
    ts = pd.Timestamp(ts)
    return ts.tz_localize(TZ_NY) if ts.tzinfo is None else ts.tz_convert(TZ_NY)


def ultima_vela(ticker: str, extendido: bool) -> pd.DataFrame | None:
    """La vela de 5m en curso (o la última) de ese activo según Yahoo; None si no se sabe."""
    try:
        df, edad = vela_fantasma.leer_hoy(ticker, extendido)
    except Exception:
        return None
    if not isinstance(df, pd.DataFrame) or df.empty or edad > _MAX_ANTIGUEDAD_S:
        return None
    return df.tail(1)


def _con_vela(df5: pd.DataFrame, vela: pd.DataFrame) -> pd.DataFrame | None:
    """Las publicadas con la de Yahoo detrás (o en su sitio, si es la misma). None si la de Yahoo es más antigua."""
    try:
        ts = _ny(vela.index[-1])
        indice = pd.DatetimeIndex([_ny(t) for t in df5.index])
    except (TypeError, ValueError):
        return None
    if len(indice) and ts < indice[-1]:
        return None
    # Los indicadores, los de la última publicada: solo cambian el precio y el volumen.
    fila = df5.iloc[[-1]].copy()
    fila.index = pd.DatetimeIndex([ts]).tz_convert(df5.index.tz) if df5.index.tz is not None else pd.DatetimeIndex([ts.tz_localize(None)])
    for c in _OHLCV:
        if c in fila.columns and c in vela.columns:
            fila[c] = float(vela[c].iloc[-1])
    if ts == (indice[-1] if len(indice) else None) and "Open" in fila.columns:
        fila["Open"] = df5["Open"].iloc[-1]  # la misma vela: su apertura es la publicada
    return pd.concat([df5[indice < ts], fila])


def con_ultima_vela(datos_mtf: dict, tickers, extendido: bool) -> dict:
    """Copia de `datos_mtf` con la vela de 5m en curso de esos activos detrás de las publicadas."""
    tks = sorted({str(t).upper() for t in tickers or [] if isinstance(datos_mtf.get(str(t).upper()), dict)})
    if not tks or not _habilitado:
        return datos_mtf
    with ThreadPoolExecutor(max_workers=min(8, len(tks))) as ex:
        velas = dict(zip(tks, ex.map(lambda t: ultima_vela(t, extendido), tks)))
    salida = dict(datos_mtf)
    for tk, vela in velas.items():
        df5 = datos_mtf[tk].get("5m")
        if vela is None or not isinstance(df5, pd.DataFrame) or df5.empty:
            continue
        nueva = _con_vela(df5, vela)
        if nueva is not None:
            salida[tk] = {**datos_mtf[tk], "5m": nueva}
    return salida
