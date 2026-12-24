"""🏦 Altman Z: lo cerca que está una empresa de no poder pagar sus deudas, según su último balance anual.

Z = 1.2·X1 + 1.4·X2 + 3.3·X3 + 0.6·X4 + 1.0·X5, con X1 = capital circulante, X2 = ganancias retenidas, X3 = EBIT y X5 =
ventas (los cuatro entre los activos totales) y X4 = valor en bolsa entre deudas totales. Se pensó para empresas
industriales: no sirve para bancos ni financieras, y un ETF no tiene balance. Si falta un dato no se inventa.

Los balances se piden a Yahoo como mucho una vez por semana y se guardan en `<carpeta del motor>/solvencia.json`
(`nucleo/cache_yahoo.py`); solo en la app real, nunca en las pruebas. Este módulo NO importa streamlit.
"""
from __future__ import annotations

import math
from pathlib import Path

import pandas as pd

from nucleo import cache_yahoo, motor_estado

_fallidos: dict[str, float] = {}

SEGURA, GRIS, PELIGRO = 2.99, 1.81, "🔴 Riesgo alto"


def ruta_archivo() -> Path:
    return motor_estado.carpeta_motor() / "solvencia.json"


def zona(z: float) -> str:
    return "🟢 Segura" if z > SEGURA else "🟡 Dudosa" if z >= GRIS else PELIGRO


def _dato(df: pd.DataFrame, columna, *nombres: str) -> float | None:
    for n in nombres:
        if n in df.index:
            v = pd.to_numeric(df.loc[n, columna], errors="coerce")
            if pd.notna(v) and math.isfinite(v):
                return float(v)
    return None


def calcular(info: dict, balance: pd.DataFrame, resultados: pd.DataFrame) -> dict:
    """{"z", "zona", "ejercicio"} o {"z": None, "zona": por qué no hay}."""
    tipo = str(info.get("quoteType") or "").upper()
    if tipo and tipo != "EQUITY":
        return {"z": None, "zona": "No aplica: no es una empresa"}
    if info.get("sector") == "Financial Services":
        return {"z": None, "zona": "No aplica a financieras"}
    if info.get("financialCurrency") and info.get("currency") and info["financialCurrency"] != info["currency"]:
        return {"z": None, "zona": "Sin datos: balance en otra moneda"}
    sin_datos = {"z": None, "zona": "Sin datos"}
    if balance is None or balance.empty or resultados is None or resultados.empty:
        return sin_datos
    # El último ejercicio que esté en las dos tablas.
    comunes = sorted(set(balance.columns) & set(resultados.columns), reverse=True)
    for col in comunes[:2]:
        activos = _dato(balance, col, "Total Assets")
        deudas = _dato(balance, col, "Total Liabilities Net Minority Interest", "Total Liabilities")
        circulante = _dato(balance, col, "Working Capital")
        if circulante is None:
            ac, pc = _dato(balance, col, "Current Assets"), _dato(balance, col, "Current Liabilities")
            circulante = None if ac is None or pc is None else ac - pc
        partes = (
            circulante,
            _dato(balance, col, "Retained Earnings"),
            _dato(resultados, col, "EBIT", "Operating Income"),
            _dato(resultados, col, "Total Revenue", "Operating Revenue"),
        )
        valor = info.get("marketCap")
        if not activos or activos <= 0 or not deudas or deudas <= 0 or None in partes or not valor:
            continue
        x1, x2, x3, x5 = (p / activos for p in partes)
        z = 1.2 * x1 + 1.4 * x2 + 3.3 * x3 + 0.6 * float(valor) / deudas + x5
        return {"z": round(z, 2), "zona": zona(z), "ejercicio": str(pd.Timestamp(col).date())}
    return sin_datos


def _bajar(ticker: str) -> dict:
    import yfinance as yf

    tk = yf.Ticker(ticker)
    info = tk.info or {}
    if not info.get("quoteType"):
        raise ValueError("Yahoo no respondió")
    if str(info["quoteType"]).upper() != "EQUITY" or info.get("sector") == "Financial Services":
        return calcular(info, pd.DataFrame(), pd.DataFrame())  # sin gastar dos consultas más
    return calcular(info, tk.balance_sheet, tk.income_stmt)


def solvencia(tickers) -> dict[str, dict]:
    """La de cada activo; los que Yahoo no dé ahora salen como «Sin datos» y se vuelven a pedir más tarde."""
    tks = list(dict.fromkeys(str(t).strip().upper() for t in tickers if str(t).strip()))
    sabidos = cache_yahoo.pedir(tks, ruta_archivo(), lambda t: _bajar(t), _fallidos, "zona")
    return {t: sabidos.get(t, {"z": None, "zona": "Sin datos"}) for t in tks}
