"""📉 Posiciones y Diario frente al SPY.

- `si_cae`: cuánto perderían tus posiciones abiertas si el SPY cae, según su beta, y cuáles se mueven muy parecido.
  Solo en `MARCOS`: la beta sale de cierres diarios y no dice nada de una operación que se cierra el mismo día.
- `contra_spy`: cuánto tendrías si el mismo dinero hubiera estado en el SPY, punto a punto de la curva del Diario.
  En todos los marcos, porque mide la cuenta entera.

Usa los cierres diarios que publica el motor (el SPY va siempre entre ellos) y solo informa: no cambia avisos, señales ni
capital. Este módulo NO importa streamlit.
"""
from __future__ import annotations

import pandas as pd

from nucleo.analisis_portafolio import _beta, _grupos

MARCOS = ("4h", "1D", "1W")
CAIDA_PCT = 2.0
_DIAS = 252  # último año de bolsa
_MIN_DIAS = 60
_MAX_ATRASO_DIAS = 7  # con cierres del SPY más viejos que esto no se compara


def _por_dia(s) -> pd.Series:
    """Cierres válidos, uno por fecha."""
    if not isinstance(s, pd.Series) or s.empty:
        return pd.Series(dtype=float)
    s = pd.to_numeric(s, errors="coerce")
    s = s[(s > 0) & (s < float("inf"))]
    s.index = [pd.Timestamp(t).date() for t in s.index]
    return s[~s.index.duplicated(keep="last")].sort_index()


def _rendimientos(series: dict[str, pd.Series]) -> pd.DataFrame:
    """Rendimientos diarios de los días que tienen todas."""
    return pd.concat(series, axis=1).dropna().pct_change().dropna().tail(_DIAS)


# ── Si cae el mercado ───────────────────────────────────────────────────────


def _parecidas(series: dict[str, pd.Series], valores: dict[str, float]) -> list[dict]:
    if len(series) < 2:
        return []
    r = _rendimientos(series)
    if len(r) < _MIN_DIAS:
        return []
    # Una venta gana cuando la acción cae: se parece a la compra de algo que se mueve al revés.
    r = r * [1.0 if valores[t] > 0 else -1.0 for t in r.columns]
    tickers, corr = list(r.columns), r.corr().fillna(0.0).to_numpy()
    total = sum(abs(v) for v in valores.values())
    return [
        {
            "tickers": [tickers[k] for k in g],
            "peso": round(sum(abs(valores[tickers[k]]) for k in g) / total * 100.0, 1),
        }
        for g in _grupos(corr)
        if len(g) > 1
    ]


def si_cae(posiciones: list[dict], cierres: dict[str, pd.Series], spy, *, caida: float = CAIDA_PCT) -> dict | None:
    """`posiciones`: {ticker, direccion, valor en $}. None si no hay con qué calcular.

    {caida, usd, filas: [{ticker, beta, usd}], sin_datos, parecidas}: `usd` es lo que cambiaría su valor (una venta suele
    ganar) y `filas` va de la que más perdería a la que más ganaría."""
    valores: dict[str, float] = {}
    for p in posiciones:
        tk = str(p["ticker"]).strip().upper()
        valores[tk] = valores.get(tk, 0.0) + float(p["valor"]) * (-1.0 if p["direccion"] == "SHORT" else 1.0)
    valores = {t: v for t, v in valores.items() if abs(v) > 0.005}
    ref = _por_dia(spy)
    if not valores or len(ref) <= _MIN_DIAS:
        return None
    filas, series = [], {}
    for tk, valor in valores.items():
        s = _por_dia(cierres.get(tk))
        r = _rendimientos({"x": s, "ref": ref}) if len(s) else s
        if len(r) < _MIN_DIAS:
            continue
        beta = _beta(r["x"].to_numpy(), r["ref"].to_numpy())[0]
        series[tk] = s
        filas.append({"ticker": tk, "beta": round(beta, 2), "usd": round(-caida / 100.0 * beta * valor, 2)})
    if not filas:
        return None
    filas.sort(key=lambda f: f["usd"])
    return {
        "caida": caida,
        "usd": round(sum(f["usd"] for f in filas), 2),
        "filas": filas,
        "sin_datos": [t for t in valores if t not in series],
        "parecidas": _parecidas(series, {t: valores[t] for t in series}),
    }


# ── Diario contra el SPY ────────────────────────────────────────────────────


def _dia(texto):
    try:
        t = pd.Timestamp(texto)
    except (TypeError, ValueError):
        return None
    return None if pd.isna(t) else t.date()


def contra_spy(crec: dict | None, spy, movimientos: list[list[tuple]] | None = None, despues: list[tuple] | None = None, al_principio: float = 0.0) -> dict | None:
    """`crec`: `capital_cuenta.crecimiento` con todos los cierres reales del periodo. None si no se puede comparar.

    El dinero entra en el SPY con el cierre anterior a tu primera entrada, y lo que metes o sacas de la cuenta se mete o se
    saca también allí. {puntos: capital en el SPY al empezar y en cada cierre, diferencia, pct}.

    `movimientos`: por cada cierre, los depósitos, retiros y correcciones de antes de él, [(día, monto, punto)]: con
    `punto`, entra o sale del SPY en su día y añade su punto antes del de su cierre; sin él (una corrección), ya entró al
    principio con `al_principio`. `despues`: los de después del último cierre, igual, al precio de su día (o al último)."""
    precios = _por_dia(spy)
    if not crec or precios.empty:
        return None
    ops = [p for p, _ in crec["puntos"]]
    salidas = [_dia(p.get("salida_ts")) for p in ops]
    if None in salidas:
        return None
    primero = min(_dia(p.get("entrada_ts")) or s for p, s in zip(ops, salidas))
    previos = precios[[d < primero for d in precios.index]]
    if previos.empty or (max(salidas) - precios.index[-1]).days > _MAX_ATRASO_DIAS:
        return None
    base = previo = float(previos.iloc[-1])
    valor = float(crec["inicio"]) + float(al_principio)
    puntos = [round(valor, 2)]

    def precio_en(dia) -> float:
        return float(precios[[d <= dia for d in precios.index]].iloc[-1]) if dia >= precios.index[0] else base

    for k, ((_, movido), dia) in enumerate(zip(crec["puntos"], salidas)):
        antes = (movimientos[k] if movimientos and k < len(movimientos) else None) or []
        for dia_mov, monto, punto in antes:
            if not punto:
                continue
            precio = precio_en(min(dia_mov, dia))
            valor = max(0.0, valor * precio / previo + float(monto))
            previo = precio
            puntos.append(round(valor, 2))
        precio = precio_en(dia)
        valor = max(0.0, valor * precio / previo + movido - sum(float(m) for _, m, _p in antes))
        previo = precio
        puntos.append(round(valor, 2))
    final = previo
    for dia_mov, monto, punto in despues or []:
        if not punto:
            continue
        precio = precio_en(max(dia_mov, salidas[-1]))
        valor = max(0.0, valor * precio / previo + float(monto))
        previo = precio
        puntos.append(round(valor, 2))
    return {"puntos": puntos, "pct": (final / base - 1.0) * 100.0}
