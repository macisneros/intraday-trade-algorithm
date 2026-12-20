"""Portafolio diversificado por sectores a partir de los veredictos del Cuadro (pestaña 2️⃣ Portafolio).

Solo propone: no abre ni modifica posiciones. El sector de cada activo se pide a Yahoo una vez y se guarda en
la caché de tickers (.ticker_cache.json); los ETF conocidos se clasifican a mano.
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import time

import numpy as np
import pandas as pd

from nucleo import ticker_cache_disco as ticker_cache

INDICES = "Índices"
SIN_SECTOR = "Sin sector"

# Sectores de Yahoo (GICS) traducidos.
SECTORES_YAHOO = {
    "Technology": "Tecnología",
    "Communication Services": "Comunicaciones",
    "Consumer Cyclical": "Consumo discrecional",
    "Consumer Defensive": "Consumo básico",
    "Healthcare": "Salud",
    "Financial Services": "Finanzas",
    "Energy": "Energía",
    "Industrials": "Industria",
    "Basic Materials": "Materiales",
    "Real Estate": "Inmobiliario",
    "Utilities": "Servicios públicos",
}
SECTORES = tuple(SECTORES_YAHOO.values())

# ETF que Yahoo no clasifica por sector.
SECTOR_ETF = {
    "XLK": "Tecnología", "VGT": "Tecnología", "SMH": "Tecnología", "SOXX": "Tecnología",
    "XLC": "Comunicaciones", "XLY": "Consumo discrecional", "XLP": "Consumo básico",
    "XLV": "Salud", "XBI": "Salud", "IBB": "Salud",
    "XLF": "Finanzas", "KRE": "Finanzas", "KBE": "Finanzas",
    "XLE": "Energía", "XOP": "Energía", "XLI": "Industria", "ITA": "Industria",
    "XLB": "Materiales", "GDX": "Materiales", "XLRE": "Inmobiliario", "VNQ": "Inmobiliario",
    "XLU": "Servicios públicos",
}
for _tk in ("SPY", "QQQ", "DIA", "IWM", "VOO", "VTI", "IVV", "RSP", "QQQM", "MDY"):
    SECTOR_ETF[_tk] = INDICES

# Ejemplos líquidos por sector para completar el radar: el ETF del sector y dos acciones grandes.
EJEMPLOS_POR_SECTOR = {
    "Tecnología": ("XLK", "MSFT", "NVDA"),
    "Comunicaciones": ("XLC", "GOOGL", "META"),
    "Consumo discrecional": ("XLY", "AMZN", "HD"),
    "Consumo básico": ("XLP", "PG", "COST"),
    "Salud": ("XLV", "LLY", "UNH"),
    "Finanzas": ("XLF", "JPM", "V"),
    "Energía": ("XLE", "XOM", "CVX"),
    "Industria": ("XLI", "CAT", "GE"),
    "Materiales": ("XLB", "LIN", "FCX"),
    "Inmobiliario": ("XLRE", "PLD", "AMT"),
    "Servicios públicos": ("XLU", "NEE", "SO"),
}

DIRECCIONES = ("Solo compras", "Solo ventas", "Compras y ventas")
VEREDICTOS_DIRECCION = {
    "Solo compras": ("COMPRA",),
    "Solo ventas": ("VENTA",),
    "Compras y ventas": ("COMPRA", "VENTA"),
}
# Un sector con más de esta parte del riesgo total se señala como concentrado.
PCT_CONCENTRACION = 40.0

_CLAVE_CACHE = "sectores"
_DIAS_VALIDEZ = 60  # el sector casi nunca cambia
_SEG_REINTENTO_FALLO = 6 * 3600


def _consultar_yahoo(ticker: str) -> str | None:
    """Sector traducido; INDICES para fondos sin sector; None si Yahoo no respondió."""
    import yfinance as yf

    try:
        info = yf.Ticker(ticker).info or {}
    except Exception:
        return None
    sector = str(info.get("sector") or "").strip()
    if sector:
        return SECTORES_YAHOO.get(sector, sector)
    if str(info.get("quoteType") or "").upper() in ("ETF", "MUTUALFUND", "INDEX"):
        return INDICES
    return SIN_SECTOR if info else None


def obtener_sectores(tickers, *, consultar=_consultar_yahoo, ahora: float | None = None) -> dict[str, str]:
    """Sector de cada ticker. Usa la caché en disco y pide a Yahoo, en paralelo, solo los que faltan."""
    ahora = time.time() if ahora is None else float(ahora)
    tks = list(dict.fromkeys(str(t).strip().upper() for t in tickers if str(t).strip()))
    payload = ticker_cache._leer_payload_cache_disco()
    cache = payload.get(_CLAVE_CACHE)
    cache = dict(cache) if isinstance(cache, dict) else {}

    salida: dict[str, str] = {}
    pedir: list[str] = []
    for tk in tks:
        if tk in SECTOR_ETF:
            salida[tk] = SECTOR_ETF[tk]
            continue
        item = cache.get(tk)
        if isinstance(item, dict):
            edad = ahora - float(item.get("t", 0) or 0)
            if item.get("sector") and edad < _DIAS_VALIDEZ * 86400:
                salida[tk] = str(item["sector"])
                continue
            if not item.get("sector") and edad < _SEG_REINTENTO_FALLO:
                salida[tk] = SIN_SECTOR
                continue
        pedir.append(tk)

    if pedir:
        with ThreadPoolExecutor(max_workers=min(8, len(pedir))) as ex:
            resultados = dict(zip(pedir, ex.map(consultar, pedir)))
        for tk, sector in resultados.items():
            if sector:
                cache[tk] = {"sector": sector, "t": ahora}
                salida[tk] = sector
            else:
                cache[tk] = {"sector": "", "t": ahora}  # Yahoo falló: se reintenta en unas horas
                salida[tk] = SIN_SECTOR
        payload = ticker_cache._leer_payload_cache_disco()
        payload[_CLAVE_CACHE] = cache
        ticker_cache._escribir_payload_cache_disco(payload)
    return salida


def _num(valor) -> float | None:
    try:
        v = float(valor)
    except (TypeError, ValueError):
        return None
    return v if np.isfinite(v) else None


def armar_portafolio(
    cuadro_est: pd.DataFrame | None,
    sectores: dict[str, str],
    *,
    direccion: str = "Solo compras",
    max_por_sector: int = 1,
    incluir_indices: bool = False,
    precios: dict[str, float] | None = None,
    capital: float | None = None,
) -> dict:
    """Elige, por sector, los activos con veredicto en la dirección pedida y mayor Confluencia.

    Devuelve {"filas": DataFrame elegido, "descartados": DataFrame de los que no entraron (con motivo),
    "resumen": {...}}. No rellena con activos sin veredicto.
    """
    validos = VEREDICTOS_DIRECCION.get(direccion, ("COMPRA",))
    precios = precios or {}
    candidatos = []
    if isinstance(cuadro_est, pd.DataFrame) and not cuadro_est.empty and "Ticker" in cuadro_est.columns:
        for _, f in cuadro_est.iterrows():
            tk = str(f.get("Ticker", "")).strip().upper()
            ver = str(f.get("Veredicto", "")).strip().upper()
            if not tk or ver not in validos:
                continue
            score = _num(f.get("Score_Total"))
            acciones = _num(f.get("Acciones"))
            precio = _num(precios.get(tk))
            inversion = _num(f.get("Inversion_$"))
            if inversion is None and acciones and precio:
                inversion = acciones * precio
            candidatos.append(
                {
                    "Ticker": tk,
                    "Sector": sectores.get(tk, SIN_SECTOR),
                    "Dirección": "Compra" if ver == "COMPRA" else "Venta",
                    "Veredicto": ver,
                    "Confluencia": score,
                    "Precio": precio,
                    "Acciones": acciones if acciones and acciones > 0 else None,
                    "Inversión $": inversion if acciones and acciones > 0 else None,
                    "SL": _num(f.get("SL")),
                    "TP": _num(f.get("TP")),
                    "Riesgo $": _num(f.get("Riesgo_USD")) if acciones and acciones > 0 else None,
                }
            )

    elegidos, descartados = [], []
    por_sector: dict[str, list[dict]] = {}
    for c in candidatos:
        por_sector.setdefault(c["Sector"], []).append(c)
    for sector, filas in por_sector.items():
        filas.sort(key=lambda c: abs(c["Confluencia"] or 0.0), reverse=True)
        if sector == INDICES and not incluir_indices:
            descartados += [{**c, "Motivo": "Índice (casilla desactivada)"} for c in filas]
            continue
        elegidos += filas[: max(1, int(max_por_sector))]
        descartados += [
            {**c, "Motivo": f"Ya hay {int(max_por_sector)} de {sector} con más Confluencia"}
            for c in filas[max(1, int(max_por_sector)):]
        ]
    elegidos.sort(key=lambda c: -abs(c["Confluencia"] or 0.0))

    df = pd.DataFrame(elegidos)
    riesgo_total = float(sum(c["Riesgo $"] or 0.0 for c in elegidos))
    inversion_total = float(sum(c["Inversión $"] or 0.0 for c in elegidos))
    riesgo_sector: dict[str, float] = {}
    for c in elegidos:
        riesgo_sector[c["Sector"]] = riesgo_sector.get(c["Sector"], 0.0) + (c["Riesgo $"] or 0.0)
    pct_sector = (
        {s: 100.0 * r / riesgo_total for s, r in riesgo_sector.items()} if riesgo_total > 0 else {}
    )
    # Con menos de 3 sectores el reparto siempre es desigual: ahí ya avisa la poca diversificación.
    concentrados = [s for s, p in pct_sector.items() if p > PCT_CONCENTRACION and len(pct_sector) >= 3]
    riesgo_compras = float(sum(c["Riesgo $"] or 0.0 for c in elegidos if c["Dirección"] == "Compra"))
    sectores_cubiertos = sorted({c["Sector"] for c in elegidos if c["Sector"] not in (INDICES, SIN_SECTOR)})
    # Sectores con compra y venta a la vez: se compensan en parte.
    mixtos = sorted(
        s for s in {c["Sector"] for c in elegidos}
        if {"Compra", "Venta"} <= {c["Dirección"] for c in elegidos if c["Sector"] == s}
    )
    capital_v = _num(capital)
    return {
        "filas": df,
        "descartados": pd.DataFrame(descartados),
        "resumen": {
            "n_activos": len(elegidos),
            "n_candidatos": len(candidatos),
            "sectores_cubiertos": sectores_cubiertos,
            "sectores_sin_veredicto": [s for s in SECTORES if s not in sectores_cubiertos],
            "riesgo_total": riesgo_total,
            "riesgo_pct_cuenta": (100.0 * riesgo_total / capital_v) if capital_v else None,
            "inversion_total": inversion_total,
            "supera_capital": bool(capital_v and inversion_total > capital_v),
            "riesgo_por_sector": riesgo_sector,
            "pct_por_sector": pct_sector,
            "concentrados": concentrados,
            "riesgo_compras": riesgo_compras,
            "riesgo_ventas": riesgo_total - riesgo_compras,
            "sectores_mixtos": mixtos,
        },
    }


def sugerencias_para_sectores(faltantes, en_radar) -> dict[str, list[str]]:
    """Ejemplos por cada sector que falta en el radar (sin repetir los que ya están)."""
    radar = {str(t).strip().upper() for t in en_radar}
    return {
        s: [t for t in EJEMPLOS_POR_SECTOR.get(s, ()) if t not in radar]
        for s in faltantes
        if any(t not in radar for t in EJEMPLOS_POR_SECTOR.get(s, ()))
    }
