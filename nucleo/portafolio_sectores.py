"""Portafolio diversificado por sectores a partir de los veredictos del Cuadro (pestaña 2️⃣ Portafolio).

Solo propone: no abre ni modifica posiciones. El sector de cada activo se pide a Yahoo una vez y se guarda en
la caché de tickers (.ticker_cache.json); los ETF conocidos se clasifican a mano y los demás, por la categoría que
les da Yahoo.
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import re
import time
from typing import Callable

import numpy as np
import pandas as pd

from nucleo import pares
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

# Grupos de los ETF que no son de acciones: cuentan como un sector más.
MATERIAS_PRIMAS = "Materias primas"
BONOS = "Bonos"
CRIPTO = "Cripto"
DIVISAS = "Divisas"
GRUPOS_ETF = (MATERIAS_PRIMAS, BONOS, CRIPTO)

# Categoría de Yahoo (en minúsculas) de los ETF de un solo sector.
_SECTOR_POR_CATEGORIA = {
    "technology": "Tecnología",
    "communications": "Comunicaciones",
    "consumer cyclical": "Consumo discrecional",
    "consumer defensive": "Consumo básico",
    "health": "Salud",
    "financial": "Finanzas",
    "equity energy": "Energía",
    "energy limited partnership": "Energía",
    "industrials": "Industria",
    "natural resources": "Materiales",
    "equity precious metals": "Materiales",
    "real estate": "Inmobiliario",
    "global real estate": "Inmobiliario",
    "utilities": "Servicios públicos",
}
_GRUPO_POR_CATEGORIA = (
    (re.compile(r"\bdigital assets?\b"), CRIPTO),
    (re.compile(r"\bcommodit"), MATERIAS_PRIMAS),
    (re.compile(r"\b(bonds?|government|treasury|muni|debt|bank loan|inflation-protected|mortgage-backed)\b"), BONOS),
)

# ETF que se clasifican sin preguntar a Yahoo.
SECTOR_ETF = {
    "XLK": "Tecnología", "VGT": "Tecnología", "SMH": "Tecnología", "SOXX": "Tecnología",
    "XLC": "Comunicaciones", "XLY": "Consumo discrecional", "XLP": "Consumo básico",
    "XLV": "Salud", "XBI": "Salud", "IBB": "Salud",
    "XLF": "Finanzas", "KRE": "Finanzas", "KBE": "Finanzas",
    "XLE": "Energía", "XOP": "Energía", "XLI": "Industria", "ITA": "Industria",
    "XLB": "Materiales", "GDX": "Materiales", "XLRE": "Inmobiliario", "VNQ": "Inmobiliario",
    "XLU": "Servicios públicos",
    "DBC": MATERIAS_PRIMAS, "GLD": MATERIAS_PRIMAS, "SLV": MATERIAS_PRIMAS, "USO": MATERIAS_PRIMAS,
    "TLT": BONOS, "IEF": BONOS, "LQD": BONOS, "HYG": BONOS, "BND": BONOS, "AGG": BONOS,
    "IBIT": CRIPTO, "FBTC": CRIPTO, "ETHA": CRIPTO,
}
for _tk in ("SPY", "QQQ", "DIA", "IWM", "VOO", "VTI", "IVV", "RSP", "QQQM", "MDY"):
    SECTOR_ETF[_tk] = INDICES

# Ejemplos líquidos por sector para completar el radar: el ETF del sector y dos acciones grandes (en los grupos de ETF,
# tres ETF). Son todos los sectores que existen, sin contar «Índices».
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
    MATERIAS_PRIMAS: ("DBC", "GLD", "USO"),
    BONOS: ("TLT", "LQD", "HYG"),
    CRIPTO: ("IBIT", "FBTC", "ETHA"),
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


def sector_fijo(ticker: str) -> str | None:
    """El de los ETF conocidos y las criptos («BTC-USD»), divisas («EURUSD=X»), índices y materias primas, que no se pregunta ni se lee de la caché; None en los demás."""
    if pares.es_materia(ticker):
        return MATERIAS_PRIMAS
    return SECTOR_ETF.get(ticker) or {pares.CRIPTO: CRIPTO, pares.DIVISA: DIVISAS, pares.INDICE: INDICES}.get(pares.clase(ticker))


def sector_de_etf(categoria) -> str:
    """Sector o grupo de un ETF según su categoría de Yahoo; INDICES si no la tiene o abarca varios sectores."""
    cat = str(categoria or "").strip().lower()
    if cat in _SECTOR_POR_CATEGORIA:
        return _SECTOR_POR_CATEGORIA[cat]
    return next((grupo for patron, grupo in _GRUPO_POR_CATEGORIA if patron.search(cat)), INDICES)


def hay_que_pedir(item, ahora: float) -> bool:
    """Si falta por preguntar a Yahoo el sector guardado de un activo, o ya es viejo."""
    if not isinstance(item, dict):
        return True
    edad = ahora - float(item.get("t", 0) or 0)
    if item.get("fallo") or not item.get("sector"):
        return edad >= _SEG_REINTENTO_FALLO
    # Antes todo ETF desconocido se guardaba como índice, también los de oro o bonos.
    return edad >= _DIAS_VALIDEZ * 86400 or (item["sector"] == INDICES and not item.get("por_categoria"))


def _consultar_yahoo(ticker: str) -> str | None:
    """Sector traducido; el de su categoría en los fondos; None si Yahoo no respondió."""
    import yfinance as yf

    try:
        info = yf.Ticker(ticker).info or {}
    except Exception:
        return None
    sector = str(info.get("sector") or "").strip()
    if sector:
        return SECTORES_YAHOO.get(sector, sector)
    if str(info.get("quoteType") or "").upper() in ("ETF", "MUTUALFUND", "INDEX"):
        return sector_de_etf(info.get("category"))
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
        if fijo := sector_fijo(tk):
            salida[tk] = fijo
            continue
        item = cache.get(tk)
        if hay_que_pedir(item, ahora):
            pedir.append(tk)
        else:
            salida[tk] = str(item.get("sector") or SIN_SECTOR)

    if pedir:
        with ThreadPoolExecutor(max_workers=min(8, len(pedir))) as ex:
            resultados = dict(zip(pedir, ex.map(consultar, pedir)))
        for tk, sector in resultados.items():
            if sector:
                cache[tk] = {"sector": sector, "t": ahora, "por_categoria": True}
                salida[tk] = sector
            else:  # Yahoo falló: se reintenta en unas horas y, mientras, vale el que hubiera
                previo = cache.get(tk)
                previo = str(previo.get("sector") or "") if isinstance(previo, dict) else ""
                cache[tk] = {"sector": previo, "t": ahora, "fallo": True}
                salida[tk] = previo or SIN_SECTOR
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


def cupos(max_por_sector: int, por_sector: dict[str, int] | None, incluir_indices: bool, sectores) -> dict[str, int]:
    """Cuántos activos caben en cada uno de esos sectores."""
    maximo = max(1, int(max_por_sector))
    base = {s: maximo if s != INDICES or incluir_indices else 0 for s in sectores}
    return {s: max(0, int((por_sector or {}).get(s, n))) for s, n in base.items()}


MOTIVO_EXCLUIDO = "Lo excluiste"


def armar_portafolio(
    cuadro_est: pd.DataFrame | None,
    sectores: dict[str, str],
    *,
    direccion: str = "Solo compras",
    max_por_sector: int = 1,
    por_sector: dict[str, int] | None = None,
    incluir_indices: bool = False,
    precios: dict[str, float] | None = None,
    capital: float | None = None,
    solo_veredicto: bool = True,
    plan: Callable[[str, str], dict] | None = None,
    plan_en_todos: bool = False,
    activos: dict[str, str] | None = None,
    elegir: Callable[[list[dict], dict[str, int]], tuple[dict, dict]] | None = None,
    a_mano: tuple[str, ...] = (),
    excluidos: tuple[str, ...] = (),
) -> dict:
    """Elige, por sector, los activos con veredicto en la dirección pedida y mayor Confluencia.

    Con `solo_veredicto=False` entra cualquiera: cuenta en la dirección pedida o, en «Compras y ventas», en la de su
    señal o su Confluencia. Esos no traen tamaño ni Stop en el Cuadro: salen de `plan(ticker, "COMPRA" | "VENTA")`, que
    con `plan_en_todos` se usa en todos los elegidos.

    Con `elegir(candidatos, maximo)` (`criterios_portafolio.elegir_por`) no decide la Confluencia, que cambia en horas, sino los
    motivos que devuelve de quién no entra; sus datos van en sus columnas y salen en el orden del Radar.

    `por_sector` ({sector: cuántos}) manda sobre `max_por_sector` y, en «Índices», sobre `incluir_indices`; 0 = ninguno.

    Los de `a_mano` entran además de los elegidos, aunque su sector esté completo o a 0, y no cambian a quién se elige.
    Los `excluidos` se quitan después de elegir, sin que entre otro en su sitio: así pasa justo lo que dice la tabla de los
    que se podrían quitar. Si uno está en los dos, entra.

    Con `activos` ({ticker: "COMPRA" | "VENTA"}) no se elige nada: son esos, cada uno en su dirección.

    Devuelve {"filas": DataFrame elegido, "descartados": DataFrame de los que no entraron (con motivo),
    "resumen": {...}}.
    """
    validos = VEREDICTOS_DIRECCION.get(direccion, ("COMPRA",))
    precios = precios or {}
    candidatos = []
    if isinstance(cuadro_est, pd.DataFrame) and not cuadro_est.empty and "Ticker" in cuadro_est.columns:
        for _, f in cuadro_est.iterrows():
            tk = str(f.get("Ticker", "")).strip().upper()
            ver = str(f.get("Veredicto", "")).strip().upper()
            if not tk or (tk not in activos if activos is not None else solo_veredicto and ver not in validos):
                continue
            score = _num(f.get("Score_Total"))
            if activos is not None:
                hacia = activos[tk]
            elif len(validos) == 1:
                hacia = validos[0]
            elif ver.startswith(validos):
                hacia = "VENTA" if ver.startswith("VENTA") else "COMPRA"
            else:
                hacia = "VENTA" if (score or 0.0) < 0 else "COMPRA"
            acciones = _num(f.get("Acciones"))
            precio = _num(precios.get(tk))
            inversion = _num(f.get("Inversion_$"))
            if inversion is None and acciones and precio:
                inversion = acciones * precio
            candidatos.append(
                {
                    "Ticker": tk,
                    "Sector": sectores.get(tk, SIN_SECTOR),
                    "Dirección": "Compra" if hacia == "COMPRA" else "Venta",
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

    def a_favor(c: dict) -> float:
        """Confluencia hacia el lado en el que cuenta: para comprar, un -9 es el peor, no el mejor."""
        v = c["Confluencia"] or 0.0
        return abs(v) if solo_veredicto else (v if c["Dirección"] == "Compra" else -v)

    elegidos, descartados = [], []
    grupos: dict[str, list[dict]] = {}
    cupo = cupos(max_por_sector, por_sector, incluir_indices, {c["Sector"] for c in candidatos})
    motivos: dict[str, str] = {}
    if elegir is not None and activos is None:
        datos, motivos = elegir([c for c in candidatos if cupo[c["Sector"]]], cupo)
        for c in candidatos:
            c.update({columna: d.get(c["Ticker"]) for columna, d in datos.items()})
    for c in candidatos:
        grupos.setdefault(c["Sector"], []).append(c)
    for sector, filas in grupos.items():
        filas.sort(key=a_favor, reverse=True)
        if activos is not None:
            elegidos += filas
            continue
        maximo = cupo[sector]
        if not maximo:
            motivo = f"Pusiste 0 en {sector}" if sector in (por_sector or {}) else "Índice (casilla desactivada)"
            descartados += [{**c, "Motivo": motivo} for c in filas]
            continue
        if elegir is not None:
            elegidos += [c for c in filas if c["Ticker"] not in motivos]
            descartados += [{**c, "Motivo": motivos[c["Ticker"]]} for c in filas if c["Ticker"] in motivos]
            continue
        elegidos += filas[:maximo]
        descartados += [
            {**c, "Motivo": f"Ya hay {maximo} de {sector} con más Confluencia"}
            for c in filas[maximo:]
        ]
    quitados = {c["Ticker"]: c["Sector"] for c in candidatos if c["Ticker"] in excluidos and c["Ticker"] not in a_mano}
    if quitados and activos is None:
        ocupaban: dict[str, list[str]] = {}
        for c in elegidos:
            if c["Ticker"] in quitados:
                ocupaban.setdefault(c["Sector"], []).append(c["Ticker"])
        for c in descartados:
            if c["Ticker"] in quitados:
                c["Motivo"] = MOTIVO_EXCLUIDO
            elif c["Sector"] in ocupaban and c["Motivo"].startswith("Ya hay"):
                c["Motivo"] += f" (contando {', '.join(ocupaban[c['Sector']])}, que excluiste)"
        descartados += [{**c, "Motivo": MOTIVO_EXCLUIDO} for c in elegidos if c["Ticker"] in quitados]
        elegidos = [c for c in elegidos if c["Ticker"] not in quitados]
    anadidos = [c for c in descartados if c["Ticker"] in a_mano]
    if anadidos:
        descartados = [c for c in descartados if c["Ticker"] not in a_mano]
        elegidos += [{k: v for k, v in c.items() if k != "Motivo"} for c in anadidos]
    if elegir is None:
        elegidos.sort(key=a_favor, reverse=True)
    else:
        orden = {c["Ticker"]: k for k, c in enumerate(candidatos)}
        elegidos.sort(key=lambda c: orden[c["Ticker"]])
    for c in elegidos:
        hacia = c["Dirección"].upper()
        if plan is not None and (plan_en_todos or c["Veredicto"] != hacia):
            c.update(plan(c["Ticker"], hacia))
        elif plan is not None and c["SL"] is None:
            supuesto = plan(c["Ticker"], hacia)
            c.update({k: supuesto.get(k) for k in ("SL", "TP")})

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
            "a_mano": [c["Ticker"] for c in anadidos],
            "excluidos": list(quitados),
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


def _calculo_supuesto(info: dict, marco: str, veredicto: str, params: dict, ticker: str = "") -> dict:
    """Tamaño, Stop y riesgo que tendría el activo con lo guardado en 💼 Gestión de Riesgo, aunque esté apagada o el
    activo no tenga veredicto."""
    from sl_live_sync import recalcular_fila_ejecucion

    df = info.get(marco)
    if not isinstance(df, pd.DataFrame) or df.empty or "Close" not in df.columns:
        return {}

    def ultimo(col: str) -> float:
        if col not in df.columns:
            return 0.0
        s = pd.to_numeric(df[col], errors="coerce").dropna()
        return float(s.iloc[-1]) if not s.empty else 0.0

    orb_h = orb_l = None
    df_5m = info.get("5m")
    if isinstance(df_5m, pd.DataFrame) and not df_5m.empty and isinstance(df_5m.index, pd.DatetimeIndex):
        orb = df_5m[df_5m.index.date == df_5m.index[-1].date()].between_time("09:30", "09:44")
        if not orb.empty:
            orb_h, orb_l = float(orb["High"].max()), float(orb["Low"].min())
    return recalcular_fila_ejecucion(
        precio=ultimo("Close"), atr=ultimo("ATR") or ultimo("ATR_14"), veredicto=veredicto, df_marco=df,
        orb_high=orb_h, orb_low=orb_l, params=params, ticker=ticker,
    )  # fmt: skip


def plan_supuesto(info: dict, marco: str, veredicto: str, params: dict, ticker: str = "") -> dict:
    """Las columnas de dinero de un activo que no las trae en el Cuadro (sin veredicto, o con la gestión apagada)."""
    calc = _calculo_supuesto(info, marco, veredicto, params, ticker)
    acciones = _num(calc.get("acciones"))
    con = bool(acciones and acciones > 0)
    if not con:
        # El capital no llega a una acción, pero su Stop y su objetivo son los mismos.
        calc = _calculo_supuesto(info, marco, veredicto, {**params, "permitir_fraccionadas": True}, ticker)
    return {
        "Acciones": acciones if con else None,
        "Inversión $": _num(calc.get("inversion_usd")) if con else None,
        "SL": _num(calc.get("sl")),
        "TP": _num(calc.get("tp")),
        "Riesgo $": _num(calc.get("riesgo_usd")) if con else None,
    }


def _riesgo_supuesto(info: dict, marco: str, veredicto: str, params: dict, ticker: str = "") -> float | None:
    # Si el capital no llega a una acción, su parte se mide con fracciones para que el peso siempre salga.
    for p in (params, {**params, "permitir_fraccionadas": True}):
        if riesgo := _num(_calculo_supuesto(info, marco, veredicto, p, ticker).get("riesgo_usd")):
            return riesgo
    return None


def pesos_del_riesgo(filas: pd.DataFrame, datos_mtf: dict, marco: str, params: dict) -> list[float | None]:
    """% del riesgo total que aporta cada activo del portafolio. Con la Gestión de Riesgo apagada se usa el riesgo que
    tendría con lo que hay guardado en ella."""
    if params.get("gestion_riesgo_activa", True):
        riesgos = [_num(r) for r in filas["Riesgo $"]]
    else:
        riesgos = [
            _riesgo_supuesto(datos_mtf.get(tk) or {}, marco, str(hacia).upper(), params, tk)
            for tk, hacia in zip(filas["Ticker"], filas["Dirección"])
        ]
    total = sum(r or 0.0 for r in riesgos)
    return [100.0 * r / total if r and total > 0 else None for r in riesgos]
