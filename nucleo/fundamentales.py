"""🏢 PER, dividendo, valor en bolsa, ROE y crecimiento de cada empresa, para elegir los activos de Portafolio.

Se piden a Yahoo solo si se elige uno de esos criterios, como mucho una vez por semana, y se guardan en
`<carpeta del motor>/fundamentales.json` (`nucleo/cache_yahoo.py`). Si falta un dato no se inventa.
"""
from __future__ import annotations

import math
from pathlib import Path

from nucleo import cache_yahoo, motor_estado

_fallidos: dict[str, float] = {}
_SIN_DATOS = {"per": None, "dividendo": None, "tamano": None, "roe": None, "crecimiento": None}


def ruta_archivo() -> Path:
    return motor_estado.carpeta_motor() / "fundamentales.json"


def _num(v) -> float | None:
    try:
        n = float(v)
    except (TypeError, ValueError):
        return None
    return n if math.isfinite(n) else None


def calcular(info: dict) -> dict:
    """{"per", "dividendo" (% al año), "tamano" (USD), "roe" (%), "crecimiento" (% de las ventas del último trimestre frente al
    mismo del año anterior)}. Un ETF no es una empresa: sin datos."""
    if str(info.get("quoteType") or "").upper() != "EQUITY":
        return dict(_SIN_DATOS)
    per = _num(info.get("trailingPE"))
    precio = next((p for k in ("currentPrice", "regularMarketPrice", "previousClose") if (p := _num(info.get(k))) and p > 0), None)
    pago = next((d for k in ("dividendRate", "trailingAnnualDividendRate") if (d := _num(info.get(k))) is not None), 0.0)
    valor = _num(info.get("marketCap"))
    roe, crecimiento = _num(info.get("returnOnEquity")), _num(info.get("revenueGrowth"))
    return {
        # Con pérdidas no hay PER.
        "per": round(per, 2) if per and per > 0 else None,
        "dividendo": round(100 * pago / precio, 2) if precio else None,
        "tamano": valor if valor and valor > 0 and info.get("currency", "USD") == "USD" else None,
        "roe": None if roe is None else round(100 * roe, 2),
        "crecimiento": None if crecimiento is None else round(100 * crecimiento, 2),
    }


def _bajar(ticker: str) -> dict:
    import yfinance as yf

    info = yf.Ticker(ticker).info or {}
    if not info.get("quoteType"):
        raise ValueError("Yahoo no respondió")
    return calcular(info)


def fundamentales(tickers) -> dict[str, dict]:
    return cache_yahoo.pedir(tickers, ruta_archivo(), lambda t: _bajar(t), _fallidos, "crecimiento")
