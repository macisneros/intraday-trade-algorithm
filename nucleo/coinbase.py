"""🪙 Velas de las criptos desde la API pública de Coinbase Exchange (sin cuenta ni clave), con Yahoo de respaldo.

Yahoo tarda en dar las velas de 5m de las criptos alrededor de las 00:00 UTC (las 19:00 en Nueva York) y deja huecos de
horas; Coinbase las da del mercado real al momento. Solo para las criptos que cotizan allí (`BTC-USD`, `ETH-USD`…): si un
activo no está, o Coinbase no responde, se usa Yahoo como siempre (quien llama recibe None).

- 5m: caché en memoria por activo; la primera vez se pide todo el periodo y después solo desde dos horas antes de la última
  que se tiene (por si Coinbase corrige alguna).
- 1D: cada 30 minutos, con fecha del día UTC como las de Yahoo; las semanales se arman con ellas, con fecha del lunes.
- Volumen en dólares (cantidad × cierre), como el de Yahoo.

Solo descarga en la app real (`habilitar`, motor y API), nunca en las pruebas. Sin Streamlit.
"""
from __future__ import annotations

import logging
import re
import threading
import time

import pandas as pd

from nucleo import pares

URL = "https://api.exchange.coinbase.com/products/{producto}/candles"
_MAX_VELAS = 300  # por petición
_PAUSA_S = 0.12  # entre peticiones: el límite público es de unas 10 por segundo
_TIMEOUT_S = 8
_REPEDIR = pd.Timedelta(hours=2)
_TTL_DIA_S = 1800
_RE_PRODUCTO = re.compile(r"^[A-Z0-9]{2,11}-[A-Z]{3,4}$")

_log = logging.getLogger(__name__)
_habilitada = False
_LOCKS: dict[str, threading.Lock] = {}
_LOCK = threading.Lock()
_CACHE_5M: dict[str, pd.DataFrame] = {}
_CACHE_DIA: dict[str, tuple[float, pd.DataFrame]] = {}
_NO_ESTA: set[str] = set()


def habilitar(activa: bool = True) -> None:
    global _habilitada
    _habilitada = bool(activa)


def producto(ticker: str) -> str | None:
    """El nombre en Coinbase de una cripto (el mismo que en Yahoo), o None si no es una cripto o allí no está."""
    if pares.clase(ticker) != pares.CRIPTO:
        return None
    nombre = str(pares.yahoo(ticker) or "").strip().upper()
    return nombre if _RE_PRODUCTO.match(nombre) and nombre not in _NO_ESTA else None


def _lock(p: str) -> threading.Lock:
    with _LOCK:
        return _LOCKS.setdefault(p, threading.Lock())


class _NoEsta(Exception):
    pass


def _pedir(p: str, segundos: int, inicio: pd.Timestamp, fin: pd.Timestamp) -> list[list]:
    """Todas las velas de ese tramo, en trozos de 300. Lanza si alguna petición falla."""
    import requests

    filas: list[list] = []
    paso = pd.Timedelta(seconds=segundos * _MAX_VELAS)
    desde = inicio
    while desde < fin:
        hasta = min(desde + paso, fin)
        for intento in range(2):
            r = requests.get(
                URL.format(producto=p),
                params={"granularity": segundos, "start": desde.isoformat(), "end": hasta.isoformat()},
                headers={"User-Agent": "warren-strategy", "Accept": "application/json"},
                timeout=_TIMEOUT_S,
            )
            if r.status_code == 429 and not intento:
                time.sleep(1.0)
                continue
            break
        if r.status_code in (400, 404):
            raise _NoEsta(p)
        r.raise_for_status()
        datos = r.json()
        if isinstance(datos, list):
            filas += [f for f in datos if isinstance(f, list) and len(f) >= 6]
        desde = hasta
        if desde < fin:
            time.sleep(_PAUSA_S)
    return filas


def _tabla(filas: list[list]) -> pd.DataFrame:
    if not filas:
        return pd.DataFrame(columns=["Open", "High", "Low", "Close", "Volume"])
    df = pd.DataFrame(filas, columns=["t", "Low", "High", "Open", "Close", "Cantidad"]).astype(float)
    df.index = pd.to_datetime(df["t"].astype("int64"), unit="s", utc=True)
    df["Volume"] = df["Cantidad"] * df["Close"]
    df = df[["Open", "High", "Low", "Close", "Volume"]]
    df.index.name = None
    return df[~df.index.duplicated(keep="last")].sort_index()


def _fallo(p: str, exc: Exception) -> None:
    if isinstance(exc, _NoEsta):
        _NO_ESTA.add(p)
        _log.info("Coinbase no tiene %s: sus velas siguen saliendo de Yahoo.", p)
    else:
        _log.warning("Coinbase no respondió para %s (%s): se usa Yahoo.", p, exc)


def velas_5m(ticker: str, dias: float) -> pd.DataFrame | None:
    """Velas de 5m de los últimos `dias` (hora UTC, la última puede estar en curso), o None para usar Yahoo."""
    p = producto(ticker)
    if not _habilitada or p is None:
        return None
    with _lock(p):
        ahora = pd.Timestamp.now(tz="UTC")
        desde = (ahora - pd.Timedelta(days=float(dias))).floor("5min")
        previas = _CACHE_5M.get(p)
        if previas is not None and not previas.empty and previas.index[0] <= desde + pd.Timedelta(hours=1):
            inicio = max(previas.index[-1] - _REPEDIR, desde)
        else:
            previas, inicio = None, desde
        try:
            nuevas = _tabla(_pedir(p, 300, inicio, ahora + pd.Timedelta(minutes=5)))
        except Exception as exc:
            _fallo(p, exc)
            return None
        if nuevas.empty and previas is None:
            return None
        juntas = nuevas if previas is None else pd.concat([previas[previas.index < (nuevas.index[0] if len(nuevas) else ahora)], nuevas])
        # Se guarda lo más largo que se haya pedido (hasta 61 días): pedir menos no lo recorta.
        _CACHE_5M[p] = juntas[juntas.index >= ahora - pd.Timedelta(days=61)]
        return juntas[juntas.index >= desde].copy()


def velas_dia(ticker: str, dias: int = 730) -> pd.DataFrame | None:
    """Velas diarias de los últimos `dias` con la fecha de su día UTC (sin hora, como las de Yahoo), o None."""
    p = producto(ticker)
    if not _habilitada or p is None:
        return None
    with _lock(p):
        guardado = _CACHE_DIA.get(p)
        if guardado is None or time.monotonic() - guardado[0] >= _TTL_DIA_S or len(guardado[1]) < min(dias, 30):
            ahora = pd.Timestamp.now(tz="UTC")
            try:
                df = _tabla(_pedir(p, 86400, (ahora - pd.Timedelta(days=dias)).normalize(), ahora + pd.Timedelta(days=1)))
            except Exception as exc:
                _fallo(p, exc)
                return None
            if df.empty:
                return None
            df.index = pd.DatetimeIndex(df.index.tz_convert(None).normalize())
            guardado = (time.monotonic(), df)
            _CACHE_DIA[p] = guardado
        df = guardado[1]
        return df[df.index >= df.index[-1] - pd.Timedelta(days=dias)].copy()


def semanales(dias: pd.DataFrame) -> pd.DataFrame:
    """Velas semanales (lunes a domingo, con la fecha del lunes, como las de Yahoo) armadas con las diarias."""
    if dias is None or dias.empty:
        return pd.DataFrame()
    agg = {"Open": "first", "High": "max", "Low": "min", "Close": "last", "Volume": "sum"}
    return dias.resample("W-MON", label="left", closed="left").agg(agg).dropna(subset=["Open", "High", "Low", "Close"])
