"""📚 Cierres diarios de 5 años para la 🧪 prueba histórica de Portafolio (el motor solo publica 2).

Se piden a Yahoo activo por activo, como mucho una vez al día (hora NY), y se guardan en
`<carpeta del motor>/historico_largo.db`. Se guarda la serie entera cada vez porque los cierres ajustados cambian con los
dividendos y los splits. Solo descarga la app real (mismo interruptor que el calendario de resultados), nunca las pruebas.
Este módulo NO importa streamlit.
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import date, timedelta
import json
from pathlib import Path
import sqlite3
import threading
import time

import pandas as pd

from nucleo import calendario_resultados, motor_estado, pares

_HILOS = 4
_ESPERA_REINTENTO_S = 5 * 60
_DIAS_VALIDEZ = 7  # si Yahoo falla, hasta cuándo sirve lo último que se bajó
_ERRORES = (sqlite3.Error, OSError, ValueError)
# Una descarga a la vez: si se piden los mismos activos dos veces seguidas, la segunda los encuentra ya guardados.
_LOCK = threading.Lock()
_fallidos: dict[str, float] = {}


def ruta_db() -> Path:
    return motor_estado.carpeta_comun() / "historico_largo.db"


def _conectar() -> sqlite3.Connection:
    con = sqlite3.connect(ruta_db(), timeout=3.0)
    con.execute("CREATE TABLE IF NOT EXISTS cierres (ticker TEXT PRIMARY KEY, dia TEXT NOT NULL, datos TEXT NOT NULL)")
    return con


def _leer(tickers: list[str], desde: date) -> dict[str, tuple[str, pd.Series]]:
    """{ticker: (día en que se bajó, cierres)} de los guardados desde ese día."""
    if not tickers or not ruta_db().exists():
        return {}
    try:
        with closing(_conectar()) as con:
            filas = con.execute(
                f"SELECT ticker, dia, datos FROM cierres WHERE dia >= ? AND ticker IN ({','.join('?' * len(tickers))})",
                (desde.isoformat(), *tickers),
            ).fetchall()
        salida = {}
        for tk, dia, datos in filas:
            d = json.loads(datos)
            salida[tk] = (dia, pd.Series(d["c"], index=[date.fromisoformat(x) for x in d["d"]], dtype=float))
        return salida
    except (*_ERRORES, KeyError, TypeError):
        return {}


def _guardar(series: dict[str, pd.Series], hoy: date) -> None:
    try:
        ruta_db().parent.mkdir(parents=True, exist_ok=True)
        with closing(_conectar()) as con, con:
            con.executemany(
                "INSERT OR REPLACE INTO cierres (ticker, dia, datos) VALUES (?, ?, ?)",
                [
                    (tk, hoy.isoformat(), json.dumps({"d": [d.isoformat() for d in s.index], "c": [round(float(v), 6) for v in s]}))
                    for tk, s in series.items()
                ],
            )
            con.execute("DELETE FROM cierres WHERE dia < ?", ((hoy - timedelta(days=30)).isoformat(),))
    except _ERRORES:
        pass  # sin guardar, mañana o al reabrir se vuelve a pedir


def _bajar(ticker: str) -> pd.Series:
    """Cierres ajustados de 5 años. Con `Ticker.history` y no `yf.download`, que no admite dos descargas a la vez."""
    import yfinance as yf

    from nucleo import contado

    df = contado.ajustar(ticker, yf.Ticker(pares.yahoo(ticker)).history(period="5y", interval="1d", auto_adjust=True))
    return df["Close"] if isinstance(df, pd.DataFrame) and "Close" in df.columns else pd.Series(dtype=float)


def _solo_dias_cerrados(s: pd.Series, hoy: date) -> pd.Series:
    s = pd.to_numeric(s, errors="coerce")
    s = s[(s > 0) & (s < float("inf"))]
    s.index = [pd.Timestamp(t).date() for t in s.index]
    # El día de hoy aún puede moverse, y esto se guarda para todo el día.
    return s[[d < hoy for d in s.index]]


def cierres(tickers, *, hoy: date | None = None) -> dict[str, pd.Series]:
    """Cierres diarios de cada activo hasta ayer. Los que no se consigan no salen."""
    hoy = hoy or pd.Timestamp.now(tz="America/New_York").date()
    tks = list(dict.fromkeys(str(t).strip().upper() for t in tickers if str(t).strip()))
    with _LOCK:
        guardados = _leer(tks, hoy - timedelta(days=_DIAS_VALIDEZ))
        faltan = [
            t
            for t in tks
            if (t not in guardados or guardados[t][0] != hoy.isoformat())
            and time.monotonic() - _fallidos.get(t, float("-inf")) > _ESPERA_REINTENTO_S
        ]
        nuevos: dict[str, pd.Series] = {}
        if faltan and calendario_resultados._descarga_habilitada:

            def una(tk: str) -> tuple[str, pd.Series]:
                try:
                    return tk, _solo_dias_cerrados(_bajar(tk), hoy)
                except Exception:
                    return tk, pd.Series(dtype=float)

            with ThreadPoolExecutor(max_workers=_HILOS) as pool:
                for tk, s in pool.map(una, faltan):
                    if len(s):
                        nuevos[tk] = s
                        _fallidos.pop(tk, None)
                    else:
                        _fallidos[tk] = time.monotonic()
            if nuevos:
                _guardar(nuevos, hoy)
    return {t: nuevos[t] if t in nuevos else guardados[t][1] for t in tks if t in nuevos or t in guardados}
