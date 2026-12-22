"""🎲 Probabilidad de que la vela en curso cierre entre dos precios (📏 Barrido de 4️⃣ Gráfico).

Mira cuánto se movieron todos los activos publicados a esa misma hora y con ese tiempo por delante, medido en
ATR de 5m, y supone que hoy será parecido. No opina sobre la dirección: subir y bajar pesan lo mismo."""
from __future__ import annotations

import numpy as np
import pandas as pd

TZ_NY = "America/New_York"
MIN_MUESTRA = 500
# Velas de 5m que empiezan hasta estos minutos antes o después de la hora actual.
VENTANA_MIN = 5
# La vela de las 09:30 se mueve mucho más que las siguientes: solo se compara con otras aperturas.
APERTURA = 9 * 60 + 30


def preparar(datos_mtf: dict, antes_de: pd.Timestamp | None = None) -> list[tuple[np.ndarray, ...]]:
    """(día, minuto del día, apertura, cierre, ATR de la vela anterior) de las 5m de cada activo."""
    salida = []
    for marcos in (datos_mtf or {}).values():
        df = marcos.get("5m") if isinstance(marcos, dict) else None
        if not isinstance(df, pd.DataFrame) or len(df) < 2 or "ATR" not in df.columns:
            continue
        idx = df.index.tz_convert(TZ_NY)
        if antes_de is not None:
            ok = idx < antes_de
            df, idx = df[ok], idx[ok]
            if len(df) < 2:
                continue
        dia = (idx.year * 10000 + idx.month * 100 + idx.day).to_numpy()
        minuto = (idx.hour * 60 + idx.minute).to_numpy()
        apertura, cierre, atr = (df[c].to_numpy(dtype=float) for c in ("Open", "Close", "ATR"))
        salida.append((dia[1:], minuto[1:], apertura[1:], cierre[1:], atr[:-1]))
    return salida


def movimientos(muestra: list[tuple[np.ndarray, ...]], minuto: int, n: int) -> np.ndarray:
    """Lo que se movió el precio (en ATR) en `n` velas de 5m seguidas que empezaron alrededor de `minuto`, y su espejo."""
    trozos = []
    for dia, mins, apertura, cierre, atr in muestra:
        cerca = mins == APERTURA if minuto == APERTURA else (np.abs(mins - minuto) <= VENTANA_MIN) & (mins != APERTURA)
        i = np.flatnonzero(cerca)
        i = i[i + n - 1 < len(cierre)]
        j = i + n - 1
        # Mismo día y sin huecos entre medias.
        ok = (dia[i] == dia[j]) & (mins[j] - mins[i] == 5 * (n - 1)) & (atr[i] > 0)
        i, j = i[ok], j[ok]
        trozos.append((cierre[j] - apertura[i]) / atr[i])
    z = np.concatenate(trozos) if trozos else np.empty(0)
    z = z[np.isfinite(z)]
    return np.sort(np.concatenate([z, -z]))


def recorrido(muestra: list[tuple[np.ndarray, ...]], desde: pd.Timestamp, hasta: pd.Timestamp) -> tuple[np.ndarray, float] | None:
    """(movimientos en ATR ya ordenados, cuánto encogerlos) entre dos horas. None si no hay muestra suficiente."""
    quedan = (hasta - desde).total_seconds() / 300.0
    if quedan <= 0:
        return None
    ini = desde.tz_convert(TZ_NY)
    n = max(1, int(np.ceil(quedan - 1e-6)))
    z = movimientos(muestra, ini.hour * 60 + ini.minute // 5 * 5, n)
    if len(z) < MIN_MUESTRA * 2:
        return None
    # A mitad de una vela de 5m queda menos recorrido: crece con la raíz del tiempo.
    return z, float(np.sqrt(quedan / n))


def alcance(rec: tuple[np.ndarray, float] | None, atr: float | None, fuera: float = 0.01) -> float | None:
    """Distancia al precio actual (a cada lado) que deja fuera solo esa probabilidad."""
    if rec is None or not atr or atr <= 0:
        return None
    return float(np.quantile(rec[0], 1 - fuera / 2)) * rec[1] * atr


def entre(rec: tuple[np.ndarray, float] | None, desde: float, hasta: float, precio_actual: float, atr: float | None) -> float | None:
    """Probabilidad de que el cierre caiga entre dos precios."""
    if rec is None or not atr or atr <= 0:
        return None
    z, encoge = rec
    a, b = np.searchsorted(z, (np.array([desde, hasta], dtype=float) - precio_actual) / (atr * encoge), side="right")
    return float(b - a) / len(z)
