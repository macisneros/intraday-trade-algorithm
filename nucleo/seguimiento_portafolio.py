"""📈 Seguimiento de los portafolios guardados: qué posiciones son de cada uno y cómo va.

- Una posición es de un portafolio si lleva su `portafolio_id`. Solo cuentan las reales. Sus operaciones cerradas que se
  borraron del Diario siguen contando: su copia está en la `memoria` del portafolio (`capturas_portafolio.recordar`).
- `como_va`: lo que has ganado de verdad con esas posiciones (`real`, en `rentabilidad_portafolio.py`) y lo que habrían
  hecho sus pesos desde el día en que lo guardaste, sin comisiones (`plan`), al lado del SPY y de repartir por igual.

Todo se mide con cierres diarios ajustados, así que un split o un dividendo no lo falsea. Solo informa. NO importa streamlit.
"""
from __future__ import annotations

from datetime import date, datetime
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

from nucleo import capturas_portafolio, optimizar_portafolio, rentabilidad_portafolio as rentabilidad
from nucleo.frente_al_mercado import _por_dia
from nucleo.rentabilidad_portafolio import MAX_ATRASO_DIAS, abierta as _abierta, cierre_de as _en, momento as _momento

# Los de posiciones de varios días: una operación intradía no es parte de ningún portafolio.
MARCOS_LARGOS = ("4h", "1D", "1W")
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


def campana(captura: dict, cierres: dict[str, pd.Series], fin: date | None = None) -> dict | None:
    """🔔 Los meses de los últimos 2 años (en uno cerrado, de los 2 años hasta `fin`) con los pesos que se guardaron. None si no
    hay cierres para tanto de todos."""
    if fin:
        cierres = {t: s[[pd.Timestamp(d).date() <= fin for d in s.index]] for t, s in cierres.items()}
    lado = dict(activos_de(captura))
    pesos = {f["Ticker"]: f["Peso óptimo"] for f in ((captura.get("optimizacion") or {}).get("resultado") or {}).get("filas") or [] if f["Ticker"] in lado}
    if not pesos:
        return None
    activos = [{"ticker": t, "veredicto": "VENTA" if lado[t] else "COMPRA"} for t in pesos]
    return optimizar_portafolio.meses_de(activos, cierres, np.array(list(pesos.values())) / sum(pesos.values()))


def posiciones_de(ident: str, posiciones: list[dict]) -> list[dict]:
    """Las suyas y, detrás, las cerradas que se borraron del Diario (si una vuelve, por ejemplo al importarla, cuenta la de
    ahora): borrar una venta no cambia lo que ganó el portafolio."""
    suyas = [p for p in posiciones if p.get("portafolio_id") == ident and not p.get("ficticia")]
    ahora = {p.get("id") for p in posiciones}
    return suyas + [m for m in capturas_portafolio.memoria(ident) if m["id"] not in ahora]


def abiertas_de(ident: str, posiciones: list[dict]) -> list[str]:
    """Los activos en los que ese portafolio aún tiene algo abierto."""
    return sorted({p["ticker"] for p in posiciones_de(ident, posiciones) if _abierta(p)})


def compras_hechas(p: dict, desde: str | None) -> int:
    """En cuántas veces se compró esa posición, para saber qué parte toca. `desde`: cuándo se eligieron las partes de su
    activo; lo comprado antes ya estaba y no es ninguna de ellas."""
    momentos = [p.get("entrada_ts"), *(h.get("ts") for h in p.get("historial_scale_in") or [])]
    corte = _momento(desde) if desde else None
    if corte is None:
        return len(momentos)
    return sum(1 for m in map(_momento, momentos) if m is not None and m > corte)


def acciones_desde(p: dict, desde: str | None) -> float:
    """Las acciones de esa posición compradas desde que se eligieron las partes de su activo (todas, sin `desde`): con ellas
    se cuenta cuántas partes van puestas. Lo vendido sale de lo de antes, y nunca pasan de las que tiene."""
    cantidad = float(p.get("cantidad") or 0.0)
    corte = _momento(desde) if desde else None
    if corte is None:
        return cantidad
    ampliaciones = [(_momento(h.get("ts")), float(h.get("cantidad") or 0.0)) for h in p.get("historial_scale_in") or [] if isinstance(h, dict)]
    primera = max(0.0, cantidad - sum(n for _, n in ampliaciones))
    entrada = _momento(p.get("entrada_ts"))
    despues = (primera if entrada is not None and entrada > corte else 0.0) + sum(n for m, n in ampliaciones if m is not None and m > corte)
    return min(cantidad, despues)


def ganado(ident: str, posiciones: list[dict]) -> float:
    """Lo que ganaron (o perdieron) las ventas de ese portafolio: se suma a su capital, porque es dinero que ya tiene."""
    return sum(float(p.get("pnl_usd_realizado") or 0.0) for p in posiciones_de(ident, posiciones) if not _abierta(p))


def _volvio_a_su_peso(p: dict, quedan: float, dinero: float, peso: float) -> bool:
    """Si esa venta solo quitó lo que sobraba: con las que quedaron, el activo seguía en su peso (con el mismo margen que «Qué
    hacer»). `dinero`: el del portafolio entonces, sin lo que ganaban las que quedaron."""
    precio = float(p.get("precio_salida") or 0.0)
    signo = -1.0 if p["direccion"] == "SHORT" else 1.0
    total = dinero + signo * (precio - p["precio_entrada"]) * quedan
    return precio > 0 and total > 0 and 100.0 * quedan * precio / total >= peso - min(5.0, peso / 4.0) - 1e-6


def vendidas(ident: str, posiciones: list[dict], captura: dict | None = None, capital: float | None = None, precio_de=None) -> dict[tuple[str, bool], float]:
    """{(ticker, es venta): acciones} que cerraste después de tu última compra de ese activo en el portafolio: si saliste, no
    toca volver a comprarlas. Al comprar otra vez se empieza de cero, y también si con su `captura` ves que después de venderlas
    dijiste de volver a comprarlo o cambiaste sus partes.

    Con su `captura` y su `capital`, lo que vendiste solo para volver a su peso no cuenta: no fue salirse. `precio_de(ticker)`:
    su último precio, por si los demás van perdiendo y había menos dinero del que parece."""
    o = (captura or {}).get("optimizacion") or {}
    filas = (o.get("resultado") or {}).get("filas") or []
    pesos = {(f["Ticker"], es_venta(f)): float(f.get("Peso óptimo") or 0.0) for f in filas}
    cerradas = [(_momento(p.get("salida_ts")), p) for p in posiciones_de(ident, posiciones) if not _abierta(p)]
    grupos: dict[tuple[str, bool], list[dict]] = {}
    for p in posiciones_de(ident, posiciones):
        grupos.setdefault((p["ticker"], p["direccion"] == "SHORT"), []).append(p)
    salida = {}
    for clave, suyas in grupos.items():
        compras = [_momento(t) for p in suyas for t in (p.get("entrada_ts"), *(h.get("ts") for h in p.get("historial_scale_in") or []))]
        elegido = [_momento((o.get(k) or {}).get(clave[0])) for k in ("partes_desde", "vuelve_desde")]
        ultima = max((t for t in [*compras, *elegido] if t is not None), default=None)
        cierres = [(t, p) for t, p in cerradas if (p["ticker"], p["direccion"] == "SHORT") == clave and t is not None]
        pierden = min(0.0, sum(
            (-1.0 if p["direccion"] == "SHORT" else 1.0) * ((precio_de(p["ticker"]) or p["precio_entrada"]) - p["precio_entrada"]) * p["cantidad"]
            for p in posiciones_de(ident, posiciones) if precio_de and _abierta(p) and (p["ticker"], p["direccion"] == "SHORT") != clave
        ))  # fmt: skip
        n, quedan = 0.0, sum(p["cantidad"] for p in suyas if _abierta(p))
        # De la última a la primera, para saber cuántas quedaron tras cada una.
        for t, p in sorted(cierres, key=lambda c: c[0], reverse=True):
            if ultima is not None and t < ultima:
                break
            hasta = sum(float(q.get("pnl_usd_realizado") or 0.0) for m, q in cerradas if m is not None and m <= t)
            if not (capital and quedan > 0 and pesos.get(clave) and _volvio_a_su_peso(p, quedan, capital + hasta + pierden, pesos[clave])):
                n += p["cantidad"]
            quedan += p["cantidad"]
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
        # ⚖️ Un portafolio es de acciones sin apalancar.
        and (p.get("portafolio_id") == ident or float(p.get("apalancamiento") or 1.0) <= 1.0)
        and (p.get("portafolio_id") == ident or (p.get("portafolio_id") not in guardados and p.get("marco") in MARCOS_LARGOS))
    ]


def _cambio(serie: pd.Series, desde: date, hasta: date) -> float | None:
    a, b = _en(serie, desde), _en(serie, hasta)
    if not a or not b or max((desde - a[0]).days, (hasta - b[0]).days) > MAX_ATRASO_DIAS:
        return None
    return b[1] / a[1] - 1.0


def fin_de(captura: dict, suyas: list[dict]) -> date | None:
    """🏁 Hasta qué día se mide uno cerrado: el de su última venta (o el que se cerró, si ya no tiene ninguna). None si sigue
    abierto."""
    if not captura.get("cerrado"):
        return None
    ventas = [t for p in suyas if not _abierta(p) and (t := _momento(p.get("salida_ts"))) is not None]
    return (max(ventas) if ventas else _momento(captura["cerrado"])).date()


def _plan(captura: dict, series: dict[str, pd.Series], spy: pd.Series, fin: date | None = None) -> dict | None:
    filas = ((captura.get("optimizacion") or {}).get("resultado") or {}).get("filas") or []
    base = _en(spy, datetime.fromtimestamp(captura["creada"], _TZ_NY).date())
    if not filas or not base:
        return None
    desde, hasta = base[0], spy.index[-1] if fin is None else (_en(spy, fin) or base)[0]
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
        **({"hasta": hasta.isoformat()} if fin else {}),
        "pct": None if pesan or total <= 0 else round(100.0 * sum(w * c for w, c in cambios) / total, 2),
        "iguales": None if faltan else round(100.0 * sum(c for _, c in cambios) / len(cambios), 2),
        "spy": round(100.0 * _cambio(spy, desde, hasta), 2),
        "faltan": faltan,
    }


def cierres_que_faltan(captura: dict, posiciones: list[dict], diarios: dict, hoy: date) -> set[str]:
    """Los activos cuyos cierres no llegan hasta donde hacen falta para repartir lo ganado por meses."""
    return rentabilidad.cierres_que_faltan(posiciones_de(captura["id"], posiciones), diarios, hoy, _por_dia, captura.get("capital_antes"))


def tickers_de(captura: dict) -> list[str]:
    filas = ((captura.get("optimizacion") or {}).get("resultado") or {}).get("filas") or []
    return [f["Ticker"] for f in filas]


def llega_hasta(serie, creada: float) -> bool:
    """Si esos cierres empiezan antes de guardar el portafolio y siguen al día."""
    s = _por_dia(serie)
    return len(s) > 0 and s.index[0] <= datetime.fromtimestamp(creada, _TZ_NY).date()


def como_va(captura: dict, posiciones: list[dict], cierres: dict[str, pd.Series], spy, precio_de, capital: float | None = None, hoy: date | None = None) -> dict:
    """{plan, real}, cada uno None si no hay con qué calcularlo. `precio_de(ticker)`: su último precio. `capital`: el suyo.
    Uno cerrado se queda como estaba en su última venta: con el `resultado` que se guardó al cerrarlo, ese."""
    ref = _por_dia(spy)
    series = {t: _por_dia(s) for t, s in cierres.items()}
    suyas = posiciones_de(captura["id"], posiciones)
    fin = fin_de(captura, suyas)
    real = rentabilidad.real(suyas, precio_de, ref, capital, series, hoy or rentabilidad.hoy_ny(), captura.get("capital_antes"))
    if fin and isinstance(captura.get("resultado"), dict):
        real = captura["resultado"]
    elif real and fin:
        # Los meses de después, sin nada dentro, no son suyos.
        real["meses"] = [m for m in real["meses"] if m["mes"] <= f"{fin:%Y-%m}"]
        real["anos"] = [a for a in real["anos"] if a["ano"] <= fin.year]
    return {"plan": _plan(captura, series, ref, fin) if len(ref) else None, "real": real}
