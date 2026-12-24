"""📈 Seguimiento de los portafolios guardados: qué posiciones son de cada uno y cómo va.

- Una posición es de un portafolio si lleva su `portafolio_id`. Solo cuentan las reales.
- `como_va`: lo que has ganado de verdad con esas posiciones (`real`) y lo que habrían hecho sus pesos desde el día en que lo
  guardaste, sin comisiones (`plan`), al lado del SPY y de repartir por igual.

Todo se mide con cierres diarios ajustados, así que un split o un dividendo no lo falsea. Solo informa. NO importa streamlit.
"""
from __future__ import annotations

from datetime import date, datetime
from zoneinfo import ZoneInfo

import pandas as pd

from nucleo.frente_al_mercado import _dia, _por_dia

# Los de posiciones de varios días: una operación intradía no es parte de ningún portafolio.
MARCOS_LARGOS = ("4h", "1D", "1W")
_MAX_ATRASO_DIAS = 7  # un activo sin cierres desde hace más ya no cotiza
_TZ_NY = ZoneInfo("America/New_York")


def es_venta(fila: dict) -> bool:
    """Las primeras capturas no llevan «Dirección»: la decía su veredicto."""
    if fila.get("Dirección"):
        return fila["Dirección"] == "Venta"
    return str(fila.get("Veredicto") or "").startswith("VENTA")


def activos_de(captura: dict) -> set[tuple[str, bool]]:
    """{(ticker, es venta)} de los que tienen peso en el portafolio: con 0 % no están en él, aunque se eligieran (el mismo
    límite que «Qué hacer», `web/src/portafolio/seguimiento.ts`)."""
    optimo = ((captura.get("optimizacion") or {}).get("resultado") or {}).get("filas")
    con_peso = {f["Ticker"] for f in optimo if (f.get("Peso óptimo") or 0) >= 0.05} if optimo else None
    return {(f["Ticker"], es_venta(f)) for f in captura["filas"] if con_peso is None or f["Ticker"] in con_peso}


def _abierta(p: dict) -> bool:
    return str(p.get("estado", "")).upper() == "ABIERTA"


def posiciones_de(ident: str, posiciones: list[dict]) -> list[dict]:
    return [p for p in posiciones if p.get("portafolio_id") == ident and not p.get("ficticia")]


def _momento(texto) -> pd.Timestamp | None:
    try:
        t = pd.Timestamp(texto)
    except (TypeError, ValueError):
        return None
    if pd.isna(t):
        return None
    return t.tz_localize(_TZ_NY) if t.tzinfo is None else t


def vendidas(ident: str, posiciones: list[dict]) -> dict[tuple[str, bool], float]:
    """{(ticker, es venta): acciones} que cerraste después de tu última compra de ese activo en el portafolio: si saliste, no
    toca volver a comprarlas. Al comprar otra vez se empieza de cero."""
    grupos: dict[tuple[str, bool], list[dict]] = {}
    for p in posiciones_de(ident, posiciones):
        grupos.setdefault((p["ticker"], p["direccion"] == "SHORT"), []).append(p)
    salida = {}
    for clave, suyas in grupos.items():
        compras = [_momento(t) for p in suyas for t in (p.get("entrada_ts"), *(h.get("ts") for h in p.get("historial_scale_in") or []))]
        ultima = max((t for t in compras if t is not None), default=None)
        cierres = [(_momento(p.get("salida_ts")), p["cantidad"]) for p in suyas if not _abierta(p)]
        n = sum(c for t, c in cierres if t is not None and (ultima is None or t >= ultima))
        if n > 0:
            salida[clave] = n
    return salida


def para_enlazar(ident: str, activos: set[tuple[str, bool]], posiciones: list[dict], guardados: set[str]) -> list[dict]:
    """Posiciones abiertas de los activos del portafolio, en su dirección, que son de él o que podrían serlo (no son de otro)."""
    return [
        p
        for p in posiciones
        if _abierta(p)
        and not p.get("ficticia")
        and (p["ticker"], p["direccion"] == "SHORT") in activos
        and (p.get("portafolio_id") == ident or (p.get("portafolio_id") not in guardados and p.get("marco") in MARCOS_LARGOS))
    ]


def _en(serie: pd.Series, dia: date) -> tuple[date, float] | None:
    """El último cierre de ese día o anterior."""
    previos = serie[[d <= dia for d in serie.index]]
    return (previos.index[-1], float(previos.iloc[-1])) if len(previos) else None


def _cambio(serie: pd.Series, desde: date, hasta: date) -> float | None:
    a, b = _en(serie, desde), _en(serie, hasta)
    if not a or not b or max((desde - a[0]).days, (hasta - b[0]).days) > _MAX_ATRASO_DIAS:
        return None
    return b[1] / a[1] - 1.0


def _plan(captura: dict, series: dict[str, pd.Series], spy: pd.Series) -> dict | None:
    filas = ((captura.get("optimizacion") or {}).get("resultado") or {}).get("filas") or []
    base = _en(spy, datetime.fromtimestamp(captura["creada"], _TZ_NY).date())
    if not filas or not base:
        return None
    desde, hasta = base[0], spy.index[-1]
    if hasta <= desde:
        return {"dias": 0, "desde": desde.isoformat(), "pct": None, "iguales": None, "spy": None, "faltan": []}
    cambios, faltan, total = [], [], sum(f["Peso óptimo"] for f in filas)
    for f in filas:
        c = _cambio(series.get(f["Ticker"], pd.Series(dtype=float)), desde, hasta)
        if c is None:
            faltan.append(f["Ticker"])
        else:
            cambios.append((f["Peso óptimo"], -c if es_venta(f) else c))
    # Con un activo que pesa y sin datos no se inventa el resultado.
    pesan = [f["Ticker"] for f in filas if f["Ticker"] in faltan and f["Peso óptimo"] >= 0.05]
    return {
        "dias": int(sum(desde < d <= hasta for d in spy.index)),
        "desde": desde.isoformat(),
        "pct": None if pesan or total <= 0 else round(100.0 * sum(w * c for w, c in cambios) / total, 2),
        "iguales": None if faltan else round(100.0 * sum(c for _, c in cambios) / len(cambios), 2),
        "spy": round(100.0 * _cambio(spy, desde, hasta), 2),
        "faltan": faltan,
    }


def _spy_con_sus_compras(p: dict, comprado: float, spy: pd.Series) -> float | None:
    """Lo que habría hecho el SPY con el dinero de esa posición, metido los mismos días. `comprado`: sus acciones en total."""
    if spy.empty:
        return None
    salida = None if _abierta(p) else _dia(p.get("salida_ts"))
    fin = min(salida or spy.index[-1], spy.index[-1])
    despues = [(_dia(h.get("ts")), float(h.get("cantidad") or 0.0)) for h in p.get("historial_scale_in") or []]
    lotes = [(_dia(p.get("entrada_ts")), max(0.0, comprado - sum(n for _, n in despues))), *despues]
    suma = peso = 0.0
    for dia, n in lotes:
        if dia is None or n <= 0:
            continue
        # Comprado hoy, o después del último cierre que hay: aún no se ha movido.
        c = 0.0 if dia >= fin else _cambio(spy, dia, fin)
        if c is None:
            return None
        suma, peso = suma + n * c, peso + n
    return suma / peso if peso else None


def _real(suyas: list[dict], precio_de, spy: pd.Series) -> dict | None:
    if not suyas:
        return None
    raiz = lambda p: str(p.get("posicion_origen_id") or p["id"])  # noqa: E731
    comprado: dict[str, float] = {}
    for p in suyas:
        comprado[raiz(p)] = comprado.get(raiz(p), 0.0) + p["cantidad"]
    usd = invertido = 0.0
    contra: float | None = 0.0
    for p in suyas:
        coste = p["precio_entrada"] * p["cantidad"]
        if _abierta(p):
            signo = -1.0 if p["direccion"] == "SHORT" else 1.0
            usd += signo * ((precio_de(p["ticker"]) or p["precio_entrada"]) - p["precio_entrada"]) * p["cantidad"]
        else:
            usd += float(p.get("pnl_usd_realizado") or 0.0)
        invertido += coste
        c = _spy_con_sus_compras(p, comprado[raiz(p)], spy)
        contra = None if contra is None or c is None else contra + coste * c
    if invertido <= 0:
        return None
    return {
        "usd": round(usd, 2),
        "pct": round(100.0 * usd / invertido, 2),
        "spy": None if contra is None else round(100.0 * contra / invertido, 2),
        "abiertas": sum(map(_abierta, suyas)),
        "cerradas": sum(not _abierta(p) for p in suyas),
    }


def tickers_de(captura: dict) -> list[str]:
    filas = ((captura.get("optimizacion") or {}).get("resultado") or {}).get("filas") or []
    return [f["Ticker"] for f in filas]


def llega_hasta(serie, creada: float) -> bool:
    """Si esos cierres empiezan antes de guardar el portafolio y siguen al día."""
    s = _por_dia(serie)
    return len(s) > 0 and s.index[0] <= datetime.fromtimestamp(creada, _TZ_NY).date()


def como_va(captura: dict, posiciones: list[dict], cierres: dict[str, pd.Series], spy, precio_de) -> dict:
    """{plan, real}, cada uno None si no hay con qué calcularlo. `precio_de(ticker)`: su último precio."""
    ref = _por_dia(spy)
    series = {t: _por_dia(s) for t, s in cierres.items()}
    return {
        "plan": _plan(captura, series, ref) if len(ref) else None,
        "real": _real(posiciones_de(captura["id"], posiciones), precio_de, ref),
    }
