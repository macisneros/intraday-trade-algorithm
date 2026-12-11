"""Niveles de marcos mayores cerca del precio: máximo/mínimo del día, semana y mes anteriores.

Es un aviso INFORMATIVO ("Resistencia 1D cerca en $X"): en las simulaciones (60 días de 5m, 20 activos)
el precio no va antes al nivel ni rebota más en él que sin nivel, así que no indica dirección; solo
avisa de que hay una referencia importante a poca distancia.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

# Marcos donde se avisa (en swing estos niveles quedan dentro de las propias velas).
NIVELES_HTF_MARCOS = ("5m", "15m", "1h")
# Distancia máxima para considerar "cerca", en ATR de las velas del marco activo.
NIVELES_HTF_CERCA_ATR = 3.0
# Dos niveles a menos de esta fracción de ATR se muestran como uno solo (p. ej. máx. de ayer = máx. semana).
_FUSION_ATR = 0.10

_NOMBRES = {
    ("1D", "max"): "máx. de ayer",
    ("1D", "min"): "mín. de ayer",
    ("1W", "max"): "máx. semana anterior",
    ("1W", "min"): "mín. semana anterior",
    ("1M", "max"): "máx. mes anterior",
    ("1M", "min"): "mín. mes anterior",
}


def _fechas(df: pd.DataFrame) -> np.ndarray:
    if "Fecha" in df.columns:
        return np.array([pd.Timestamp(x).date() for x in df["Fecha"]])
    return np.array([pd.Timestamp(x).date() for x in df.index])


def niveles_previos(df_1d: pd.DataFrame | None, fecha_actual) -> dict[tuple[str, str], float]:
    """Máx/mín del día, semana (ISO) y mes anteriores a `fecha_actual`, a partir de velas diarias."""
    if not isinstance(df_1d, pd.DataFrame) or df_1d.empty or fecha_actual is None:
        return {}
    fechas = _fechas(df_1d)
    previo = df_1d[fechas < fecha_actual]
    f_prev = fechas[fechas < fecha_actual]
    if previo.empty:
        return {}
    niveles: dict[tuple[str, str], float] = {
        ("1D", "max"): float(previo["High"].iloc[-1]),
        ("1D", "min"): float(previo["Low"].iloc[-1]),
    }
    sem_act = tuple(pd.Timestamp(fecha_actual).isocalendar()[:2])
    semanas = [tuple(pd.Timestamp(f).isocalendar()[:2]) for f in f_prev]
    antes = [s for s in semanas if s < sem_act]
    if antes:
        ult = antes[-1]
        m = np.array([s == ult for s in semanas])
        niveles[("1W", "max")] = float(previo["High"][m].max())
        niveles[("1W", "min")] = float(previo["Low"][m].min())
    mes_act = (fecha_actual.year, fecha_actual.month)
    meses = [(f.year, f.month) for f in f_prev]
    antes_m = [x for x in meses if x < mes_act]
    if antes_m:
        ult = antes_m[-1]
        m = np.array([x == ult for x in meses])
        niveles[("1M", "max")] = float(previo["High"][m].max())
        niveles[("1M", "min")] = float(previo["Low"][m].min())
    return {k: v for k, v in niveles.items() if np.isfinite(v) and v > 0}


def niveles_htf_cercanos(
    datos_ticker: dict | None,
    marco: str,
    max_atr: float = NIVELES_HTF_CERCA_ATR,
) -> list[dict]:
    """Niveles 1D/1W/1M a ≤ `max_atr` ATR del último cierre del marco activo, del más cercano al más lejano.

    Cada elemento: {tipo: "Resistencia"/"Soporte", nivel, marcos: ["1D", ...], nombres: [...],
    distancia, distancia_pct, distancia_atr, precio, fecha, ts}.
    """
    if str(marco) not in NIVELES_HTF_MARCOS or not isinstance(datos_ticker, dict):
        return []
    df_m = datos_ticker.get(str(marco))
    if not isinstance(df_m, pd.DataFrame) or df_m.empty:
        return []
    col_atr = "ATR" if "ATR" in df_m.columns else ("ATR_14" if "ATR_14" in df_m.columns else None)
    if col_atr is None:
        return []
    precio = float(df_m["Close"].iloc[-1])
    atr = float(df_m[col_atr].iloc[-1])
    if not (np.isfinite(precio) and np.isfinite(atr)) or precio <= 0 or atr <= 0:
        return []
    ts = pd.Timestamp(df_m.index[-1])
    fecha = ts.date()
    niveles = niveles_previos(datos_ticker.get("1D"), fecha)

    cerca = []
    for (marco_n, lado), valor in niveles.items():
        dist = valor - precio
        if abs(dist) > max_atr * atr:
            continue
        cerca.append({"marco_n": marco_n, "lado": lado, "nivel": valor, "dist": dist})
    if not cerca:
        return []

    # Fusiona niveles casi iguales (p. ej. el máx. de ayer que también es el de la semana).
    cerca.sort(key=lambda x: x["nivel"])
    grupos: list[list[dict]] = []
    for c in cerca:
        if grupos and abs(c["nivel"] - grupos[-1][-1]["nivel"]) <= _FUSION_ATR * atr:
            grupos[-1].append(c)
        else:
            grupos.append([c])

    orden = {"1M": 0, "1W": 1, "1D": 2}
    res = []
    for g in grupos:
        g.sort(key=lambda x: orden[x["marco_n"]])  # el marco mayor primero
        nivel = g[0]["nivel"]
        dist = nivel - precio
        res.append({
            "tipo": "Resistencia" if dist > 0 else "Soporte",
            "nivel": round(nivel, 4),
            "marcos": [x["marco_n"] for x in g],
            "nombres": [_NOMBRES[(x["marco_n"], x["lado"])] for x in g],
            "distancia": round(abs(dist), 4),
            "distancia_pct": round(abs(dist) / precio * 100.0, 3),
            "distancia_atr": round(abs(dist) / atr, 2),
            "precio": precio,
            "fecha": fecha,
            "ts": ts,
        })
    res.sort(key=lambda x: x["distancia"])
    return res
