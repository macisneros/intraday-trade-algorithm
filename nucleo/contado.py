"""📐 Índices al precio de contado, como los CFD «Cash» de los brókers.

Yahoo solo da los índices con el nombre de su futuro (NQ=F, ES=F, YM=F, RTY=F), que cotiza por encima del índice de
verdad: lleva dentro lo que cuesta mantenerlo hasta el vencimiento (la «base», ~1 % a tres meses), que se va gastando y
salta al cambiar de contrato. Para que sus precios sean los del índice al contado (^NDX, ^GSPC, ^DJI, ^RUT), cada vela se
multiplica por el cociente contado / futuro del último cierre de la bolsa (16:00 NY) que ya había pasado a su hora. La
forma de las velas no cambia; el nivel sí, y se parece mucho al de un CFD «Cash».

⏱️ Yahoo da los futuros con ~10 minutos de retraso, pero ^NDX, ^GSPC y ^DJI en tiempo real: mientras la bolsa está
abierta (09:30–16:00 NY) las velas de 5m de NAS100, US500 y US30 son las del índice de verdad (`mezclar`), con el volumen
del futuro (o, si aún no lo tiene, el que suele tener a esa hora). US2000 no, porque ^RUT va con 15 minutos de retraso.

🎚️ Fuera de esas horas cada bróker pone su propio precio «al contado» a partir del futuro, y no se publica: a las velas
de 5m que salen del futuro se les suman los puntos de `AJUSTE_FINO` (`fino`, en `mezclar`), medidos frente a Pepperstone;
las del índice de verdad no lo llevan, ni las diarias y semanales.

Solo en la app real (`habilitar`, en el motor y en la API), nunca en las pruebas. Si no se pueden leer los cierres o el
índice, las velas siguen como las da Yahoo. Sin Streamlit.
"""

from __future__ import annotations

import threading
import time

import pandas as pd

from nucleo import pares

TZ_NY = "America/New_York"
CONTADO = {"NAS100": "^NDX", "US500": "^GSPC", "US30": "^DJI", "US2000": "^RUT"}
_CADA_S = 30 * 60
_SALTO = 0.004
_OHLC = ("Open", "High", "Low", "Close")

# Los índices que Yahoo da sin retraso.
SIN_RETRASO = {"NAS100", "US500", "US30"}
_REUTILIZAR_S = 10

_HABILITADO = False
_LOCK = threading.Lock()
_CACHE: dict[str, tuple[float, pd.Series | None]] = {}
_CACHE_5M: dict[tuple[str, str], tuple[float, pd.DataFrame]] = {}


def habilitar(activa: bool = True) -> None:
    global _HABILITADO
    _HABILITADO = bool(activa)


# 🎚️ Lo que va un CFD «Cash» (Pepperstone) por encima del futuro ya ajustado, fuera del horario de la bolsa: medido
# comparando sus velas de 5m con las de la app (28/12/2026). Solo en las velas que salen del futuro.
AJUSTE_FINO = {"NAS100": 23.5}


def fino(ticker: str) -> float:
    return float(AJUSTE_FINO.get(str(ticker or "").strip().upper(), 0.0))


def _cierre_ny(dia) -> pd.Timestamp:
    """La hora a la que cerró la bolsa ese día (16:00 NY)."""
    return pd.Timestamp(pd.Timestamp(dia).date()).tz_localize(TZ_NY) + pd.Timedelta(hours=16)


def cocientes(ticker: str) -> pd.Series | None:
    """Contado / futuro en cada cierre de la bolsa de los últimos 5 años, indexado por la hora de ese cierre; None si no
    es un índice, no está habilitado o Yahoo no responde. Se vuelve a pedir cada 30 minutos."""
    tk = str(ticker or "").strip().upper()
    if not _HABILITADO or tk not in CONTADO:
        return None
    with _LOCK:
        guardado = _CACHE.get(tk)
    if guardado is not None and time.monotonic() - guardado[0] < _CADA_S:
        return guardado[1]
    serie = None
    try:
        import yfinance as yf

        cierres = {}
        for nombre in (CONTADO[tk], pares.yahoo(tk)):
            h = yf.Ticker(nombre).history(period="5y", interval="1d", auto_adjust=True, actions=False, timeout=8)
            c = pd.to_numeric(h["Close"], errors="coerce").dropna()
            cierres[nombre] = pd.Series(c.values, index=[pd.Timestamp(d).date() for d in c.index])
        juntos = pd.concat(cierres, axis=1, join="inner").dropna()
        juntos = juntos[(juntos > 0).all(axis=1)]
        if len(juntos):
            serie = (juntos[CONTADO[tk]] / juntos[pares.yahoo(tk)]).astype(float)
            serie.index = pd.DatetimeIndex([_cierre_ny(d) for d in serie.index])
            serie = serie[~serie.index.duplicated(keep="last")].sort_index()
            # Un día suelto que se aparta de sus vecinos (el del vencimiento del contrato) no vale.
            vecinos = serie.rolling(3, center=True, min_periods=1).median()
            serie = serie[(serie - vecinos).abs() <= _SALTO]
    except Exception:
        serie = guardado[1] if guardado is not None else None
    with _LOCK:
        _CACHE[tk] = (time.monotonic(), serie)
    return serie


def ajustar(ticker: str, df: pd.DataFrame | None) -> pd.DataFrame | None:
    """Las velas de un índice al precio de contado (el resto, tal cual). Cada vela usa el cociente del último cierre de la
    bolsa anterior a su hora (las diarias y semanales, a la de su cierre); las de antes del primero, el primero."""
    if df is None or not isinstance(df, pd.DataFrame) or df.empty:
        return df
    serie = cocientes(ticker)
    if serie is None or serie.empty or not any(c in df.columns for c in _OHLC):
        return df
    idx = pd.DatetimeIndex(df.index)
    horas = idx.tz_localize(TZ_NY) if idx.tz is None else idx.tz_convert(TZ_NY)
    # Una vela diaria o semanal (a las 00:00) va con el cociente de su cierre: el de ese día, o el viernes de esa semana.
    if len(horas) and (horas.hour == 0).all() and (horas.minute == 0).all():
        semanal = len(horas) > 1 and pd.Series(horas).diff().dropna().median() >= pd.Timedelta(days=5)
        horas = horas + pd.Timedelta(days=4 if semanal else 0, hours=16)
    pos = serie.index.searchsorted(horas, side="right") - 1
    factor = serie.to_numpy()[pos.clip(min=0)]
    salida = df.copy()
    for col in _OHLC:
        if col in salida.columns:
            salida[col] = (pd.to_numeric(salida[col], errors="coerce") * factor).round(2)
    return salida


def _indice_5m(ticker: str, periodo: str) -> pd.DataFrame:
    """Las velas de 5m del índice de verdad (sin retraso), solo de la sesión regular; vacío si no responde."""
    clave = (ticker, periodo)
    with _LOCK:
        guardado = _CACHE_5M.get(clave)
    if guardado is not None and time.monotonic() - guardado[0] < _REUTILIZAR_S:
        return guardado[1]
    try:
        import yfinance as yf

        h = yf.Ticker(CONTADO[ticker]).history(period=periodo, interval="5m", prepost=False, auto_adjust=True, actions=False, timeout=8)
        df = h[list(_OHLC)].astype(float).dropna()
        df = df[(df > 0).all(axis=1)]
        idx = pd.DatetimeIndex(df.index)
        df.index = idx.tz_localize(TZ_NY) if idx.tz is None else idx.tz_convert(TZ_NY)
        minutos = df.index.hour * 60 + df.index.minute
        df = df[(minutos >= 9 * 60 + 30) & (minutos < 16 * 60)]
    except Exception:
        df = guardado[1] if guardado is not None else pd.DataFrame()
    with _LOCK:
        _CACHE_5M[clave] = (time.monotonic(), df)
    return df


def _con_fino(df: pd.DataFrame, puntos: float) -> pd.DataFrame:
    if not puntos:
        return df
    salida = df.copy()
    for col in (*_OHLC, "Adj Close"):
        if col in salida.columns:
            salida[col] = (pd.to_numeric(salida[col], errors="coerce") + puntos).round(2)
    return salida


def mezclar(
    ticker: str, df: pd.DataFrame | None, periodo: str = "5d", indice: pd.DataFrame | None = None, puntos: float | None = None
) -> pd.DataFrame | None:
    """Las velas de 5m de un índice (ya al contado) con las del índice de verdad en la sesión regular: sin el retraso de
    Yahoo. Las que el futuro aún no tiene se añaden con el volumen que suele tener a esa hora. Las que siguen saliendo
    del futuro llevan el «Ajuste fino» de ese índice."""
    tk = str(ticker or "").strip().upper()
    if df is None or not isinstance(df, pd.DataFrame) or df.empty or tk not in CONTADO:
        return df
    if puntos is None:
        puntos = fino(tk) if _HABILITADO else 0.0
    df = _con_fino(df, puntos)
    if tk not in SIN_RETRASO:
        return df
    if indice is None:
        if not _HABILITADO:
            return df
        indice = _indice_5m(tk, periodo)
    if indice is None or indice.empty or "Close" not in df.columns:
        return df
    idx = pd.DatetimeIndex(df.index)
    zona = idx.tz
    salida = df.copy()
    salida.index = idx.tz_localize(TZ_NY) if zona is None else idx.tz_convert(TZ_NY)
    indice = indice[indice.index >= salida.index[0]]
    if indice.empty:
        return df
    nuevas = indice.index.difference(salida.index)
    if len(nuevas):
        vol = None
        if "Volume" in salida.columns:
            v = pd.to_numeric(salida["Volume"], errors="coerce")
            por_hora = v.groupby(salida.index.hour * 60 + salida.index.minute).mean()
            vol = [float(por_hora.get(t.hour * 60 + t.minute, v.median())) for t in nuevas]
        extra = pd.DataFrame(index=nuevas, columns=salida.columns, dtype=float)
        if vol is not None:
            extra["Volume"] = vol
        salida = pd.concat([salida, extra]).sort_index()
    cols = [c for c in _OHLC if c in salida.columns]
    salida.loc[indice.index, cols] = indice[cols].round(2).to_numpy()
    if "Adj Close" in salida.columns:
        salida.loc[indice.index, "Adj Close"] = indice["Close"].round(2).to_numpy()
    if zona is None:
        salida.index = salida.index.tz_localize(None)
    elif str(zona) != TZ_NY:
        salida.index = salida.index.tz_convert(zona)
    return salida
