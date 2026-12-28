"""💵 Rentabilidad de un portafolio guardado, llevada como una libreta: el dinero que salió en cada compra y entró en cada
venta, más lo que valían cada día las acciones que quedaban. De ahí salen lo ganado en cada mes y año y lo que habría hecho
el SPY con el mismo dinero en las mismas fechas.

- `real`: lo ganado con sus posiciones. Los % son sobre el capital del portafolio; si lo cambias, lo de antes se queda medido
  con el que había (`capital_antes`, `capturas_portafolio.py`), sin que meter o sacar dinero parezca ganar o perder. Si falta
  un cierre y no se puede medir por tramos, sobre el que tenía al empezar (nunca el de hoy).
- Nada se guarda: sale siempre de las posiciones y de los cierres diarios ajustados. Solo informa. NO importa streamlit.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import pandas as pd

from nucleo import pares

TZ_NY = ZoneInfo("America/New_York")
MAX_ATRASO_DIAS = 7  # un activo sin cierres desde hace más ya no cotiza
_CENTAVO = 1e-4
_NADA = 1e-9  # de una cripto se puede tener muy poco: 0.0001 BTC no es un redondeo
# Lo que puede separarse un precio de verdad del cierre de su día: con las compras corregidas a mano, y sin tocar (los
# cierres de hace años llevan los dividendos descontados).
_CERCA, _LEJOS = 1.10, 1.40


def abierta(p: dict) -> bool:
    return str(p.get("estado", "")).upper() == "ABIERTA"


def momento(texto) -> pd.Timestamp | None:
    try:
        t = pd.Timestamp(texto)
    except (TypeError, ValueError):
        return None
    if pd.isna(t):
        return None
    return t.tz_localize(TZ_NY) if t.tzinfo is None else t


def _num(v) -> float:
    try:
        return float(v or 0.0)
    except (TypeError, ValueError):
        return 0.0


def _signo(p: dict) -> float:
    return -1.0 if p["direccion"] == "SHORT" else 1.0


def _raiz(p: dict) -> str:
    """La posición de la que salió: una vendida por partes son varias filas."""
    return str(p.get("posicion_origen_id") or p["id"])


def _grupos(suyas: list[dict]) -> list[list[dict]]:
    grupos: dict[str, list[dict]] = {}
    for p in suyas:
        grupos.setdefault(_raiz(p), []).append(p)
    return list(grupos.values())


def cierre_de(serie: pd.Series, dia: date) -> tuple[date, float] | None:
    """El último cierre de ese día o anterior."""
    n = int(serie.index.searchsorted(dia, side="right")) if len(serie) else 0
    return (serie.index[n - 1], float(serie.iloc[n - 1])) if n else None


def _cierre(serie: pd.Series, dia: date) -> float | None:
    c = cierre_de(serie, dia)
    return c[1] if c and (dia - c[0]).days <= MAX_ATRASO_DIAS else None


# ── La libreta ──────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class Movimiento:
    cuando: pd.Timestamp
    acciones: float  # las compradas; en negativo, las vendidas
    precio: float

    @property
    def dia(self) -> date:
        return self.cuando.date()


def _parecido(precio: float, cierre: float | None, margen: float) -> bool:
    return precio > 0 and (cierre is None or 1 / margen <= precio / cierre <= margen)


def _tras_split(m: Movimiento, serie: pd.Series) -> Movimiento:
    """Esa compra o venta en acciones de ahora: tras un split, los cierres de antes ya vienen repartidos y tu precio no."""
    c = _cierre(serie, m.dia)
    r = m.precio / c if c else 1.0
    if 1 / _LEJOS < r < _LEJOS:
        return m
    veces = lambda x: 1.5 if x < 1.75 else float(round(x))  # noqa: E731
    f = veces(r) if r > 1 else 1 / veces(1 / r)
    return Movimiento(m.cuando, m.acciones * f, m.precio / f)


def _compras(entrada: pd.Timestamp, despues: list[Movimiento], ventas: list[Movimiento], quedan: float, coste: float, serie: pd.Series, corregida: bool) -> list[Movimiento]:
    """Las compras de una posición: las de `despues`, tal como se apuntaron, y la primera, que es lo que falta hasta las
    acciones que hubo y lo que costaron.

    Si eso no cuadra es que corregiste a mano el precio o las acciones (o hubo un split, o borraste lo que quedaba abierto) y
    lo apuntado entonces ya no vale: cada compra va al cierre de su día, ajustado para que juntas cuesten lo que costaron."""

    def con(adic: list[Movimiento], vend: list[Movimiento], margen: float) -> list[Movimiento] | None:
        n = quedan - sum(m.acciones for m in vend) - sum(m.acciones for m in adic)
        if n <= (_NADA if quedan - sum(m.acciones for m in vend) < 1 else _CENTAVO):
            return None
        precio = (coste - sum(m.acciones * m.precio for m in adic)) / n
        if _parecido(precio, _cierre(serie, entrada.date()), margen):
            return [Movimiento(entrada, n, precio), *adic]
        # Las acciones cuadran y el precio de alguna no: el de su día.
        van = [(entrada, n), *((m.cuando, m.acciones) for m in adic)]
        k = a_mercado(van)
        return k[1] if k and 1 / _CERCA <= k[0] <= _CERCA else None

    def a_mercado(van: list[tuple[pd.Timestamp, float]]) -> tuple[float, list[Movimiento]] | None:
        cierres = [_cierre(serie, t.date()) for t, _ in van]
        if None in cierres:
            return None
        k = coste / sum(n * c for (_, n), c in zip(van, cierres))
        return k, [Movimiento(t, n, k * c) for (t, n), c in zip(van, cierres)]

    hechas = con(despues, ventas, _CERCA if corregida else _LEJOS)
    if hechas:
        return hechas
    if corregida:
        adic, vend = ([_tras_split(m, serie) for m in ms] for ms in (despues, ventas))
        hechas = con(adic, vend, _CERCA)
        if hechas:
            ventas[:] = vend
            return hechas
    total = quedan - sum(m.acciones for m in ventas)
    n = total - sum(m.acciones for m in despues)
    van = [(entrada, n), *((m.cuando, m.acciones) for m in despues)]
    if n <= (_NADA if total < 1 else _CENTAVO):
        # No se sabe cuántas fueron en cada compra: a partes iguales, y en la primera las que hagan falta para lo vendido.
        ultima = max(m.cuando for m in despues)
        n = min(total, max(total / len(van), -sum(m.acciones for m in ventas if m.cuando <= ultima)))
        van = [(entrada, n), *((m.cuando, (total - n) / len(despues)) for m in despues)]
    k = a_mercado(van)
    return k[1] if k else [Movimiento(t, n, coste / total) for t, n in van]


def movimientos(filas: list[dict], serie: pd.Series) -> list[Movimiento] | None:
    """Las compras y ventas de una posición con sus ventas por partes (`filas`), en orden. None si no se sabe cuándo fueron.

    Juntas dan exactamente lo que ganan sus filas."""
    # La que lleva apuntadas todas las compras.
    ultima = max(filas, key=lambda p: (len(p.get("historial_scale_in") or []), abierta(p)))
    entrada = momento(ultima.get("entrada_ts"))
    ventas = []
    for p in filas:
        if abierta(p):
            continue
        t = momento(p.get("salida_ts"))
        if t is None:
            return None
        ventas.append(Movimiento(t, -p["cantidad"], p["precio_entrada"] + _signo(p) * _num(p.get("pnl_usd_realizado")) / p["cantidad"]))
    if entrada is None:
        return None
    apuntadas = [(momento(h.get("ts")), _num(h.get("cantidad")), _num(h.get("precio")), h) for h in ultima.get("historial_scale_in") or []]
    apuntadas = [a for a in apuntadas if a[0] is not None and a[1] > 0 and a[2] > 0]
    # Sin tocar nada, el precio de la posición es la media que quedó en su última compra.
    media = (_num(apuntadas[-1][3].get("precio_promedio")) or ultima["precio_entrada"]) if apuntadas else min(p["precio_entrada"] for p in filas)
    igual = pares.tolerancia(media, ultima["ticker"], _CENTAVO)
    corregida = abs(media - ultima["precio_entrada"]) > igual or (not apuntadas and any(abs(p["precio_entrada"] - media) > igual for p in filas))
    compras = _compras(
        entrada,
        [Movimiento(t, n, precio) for t, n, precio, _ in apuntadas],
        ventas,
        sum(p["cantidad"] for p in filas if abierta(p)),
        sum(p["precio_entrada"] * p["cantidad"] for p in filas),
        serie,
        corregida,
    )
    # A la misma hora, antes la compra que la venta.
    return sorted([*compras, *ventas], key=lambda m: (m.cuando, -m.acciones))


def _ganado_hasta(movs: list[Movimiento], signo: float, dia: date, serie: pd.Series, ahora: float | None) -> float | None:
    """Lo que llevaba ganado al acabar ese día. `ahora`: su último precio. None si falta el cierre."""
    van = [m for m in movs if m.dia <= dia]
    quedan, dinero = sum(m.acciones for m in van), -sum(m.acciones * m.precio for m in van)
    if abs(quedan) <= (_NADA if max((abs(m.acciones) for m in van), default=0.0) < 1 else _CENTAVO):
        return signo * dinero
    precio = _cierre(serie, dia)
    if precio is None:
        return None
    # Desde ese día no ha vuelto a haber bolsa: vale lo mismo que ahora, no lo que diga el cierre oficial.
    if ahora and serie.index[-1] <= dia:
        precio = ahora
    return signo * (dinero + quedan * precio)


def _en_el_spy(movs: list[Movimiento], dia: date, spy: pd.Series) -> float | None:
    """Lo que llevaría ganado ese día el mismo dinero en el SPY: entra con cada compra y, al vender una parte de las acciones,
    sale esa misma parte. Lo comprado hoy, o después del último cierre que hay, aún no se ha movido."""
    if not len(spy):
        return None
    dentro = acciones = dinero = 0.0
    for m in movs:
        if m.dia > dia:
            break
        c = _cierre(spy, min(m.dia, spy.index[-1]))
        if c is None:
            return None
        if m.acciones > 0:
            dentro, dinero = dentro + m.acciones * m.precio / c, dinero - m.acciones * m.precio
        elif acciones > 0:
            parte = min(1.0, -m.acciones / acciones)
            dentro, dinero = dentro * (1 - parte), dinero + dentro * parte * c
        acciones = max(0.0, acciones + m.acciones)
    if dentro <= 0:
        return dinero
    c = _cierre(spy, min(dia, spy.index[-1]))
    return None if c is None else dinero + dentro * c


# ── Los % ───────────────────────────────────────────────────────────────────


def _cambios(capital_antes, primera: date, hoy: date) -> list[tuple[date, float]]:
    """[(último día, capital que había)]. Hasta el día de tu primera compra aún lo estabas montando: ese cuenta desde el
    principio con el que quedó."""
    van = {date.fromisoformat(c["hasta"]): float(c["capital"]) for c in capital_antes or []}
    return [(d, van[d]) for d in sorted(van) if primera < d <= hoy]


def _tramos(cortes: set[date], primera: date, ganado, total: float, capital: float, cambios: list[tuple[date, float]]) -> list[tuple[date, float]] | None:
    """[(primer día, por cuánto se multiplicó el dinero)] entre un corte y el siguiente. `ganado(dia)`: lo que llevaba al
    acabar ese día. None si falta algún dato o te quedaste sin dinero."""
    salida, desde, llevaba = [], primera, 0.0
    for fin in [*sorted(cortes), None]:
        lleva = total if fin is None else ganado(fin)
        habia = next((c for d, c in cambios if d >= desde), capital) + llevaba
        if lleva is None or habia <= 0:
            return None
        salida.append((desde, 1.0 + (lleva - llevaba) / habia))
        if fin is not None:
            desde, llevaba = fin + timedelta(days=1), lleva
    return salida


def _junto(tramos: list[tuple[date, float]]) -> float:
    veces = 1.0
    for _, f in tramos:
        veces *= f
    return round(100.0 * (veces - 1.0), 2) + 0.0


def _por(clave, tramos: list[tuple[date, float]]) -> list[tuple]:
    """Del último al primero."""
    grupos: dict = {}
    for d, f in tramos:
        grupos.setdefault(clave(d), []).append((d, f))
    return [(k, _junto(v)) for k, v in reversed(grupos.items())]


def _ventas(suyas: list[dict]) -> list[dict]:
    """Lo que ya cerraste de cada activo, junto: cada venta por separado está en el Diario."""
    van: dict[tuple[str, bool], dict] = {}
    for p in suyas:
        if not abierta(p):
            v = van.setdefault((p["ticker"], p["direccion"] == "SHORT"), {"acciones": 0.0, "usd": 0.0})
            v["acciones"] += p["cantidad"]
            v["usd"] += _num(p.get("pnl_usd_realizado"))
    return [{"ticker": t, "venta": s, "acciones": pares.redondear_cantidad(v["acciones"], t), "usd": round(v["usd"], 2)} for (t, s), v in van.items()]


def real(suyas: list[dict], precio_de, spy: pd.Series, capital: float | None, series: dict[str, pd.Series], hoy: date, capital_antes=None) -> dict | None:
    """Lo que has ganado con las posiciones de un portafolio (`suyas`). Los % son sobre su capital: sobre la suma de las
    compras, el dinero que se vende y se vuelve a invertir contaría dos veces. Sin saber cuál es, sobre lo que se puso.

    `meses` y `anos`: del último al primero, desde tu primera compra. Cada % es sobre el dinero que tenía al empezarlo, así
    que juntos dan el total. Vacíos si falta algún cierre: no se inventa."""
    invertido = sum(p["precio_entrada"] * p["cantidad"] for p in suyas)
    if not suyas or invertido <= 0:
        return None
    precios = {p["ticker"]: precio_de(p["ticker"]) for p in suyas if abierta(p)}
    abierto = sum(_signo(p) * ((precios[p["ticker"]] or p["precio_entrada"]) - p["precio_entrada"]) * p["cantidad"] for p in suyas if abierta(p))
    vendido = sum(_num(p.get("pnl_usd_realizado")) for p in suyas if not abierta(p))
    total, sobre = abierto + vendido, capital or invertido
    # Si no se puede encadenar por tramos (falta algún cierre), con el que tenía al empezar, no con el de hoy: cambiar el
    # capital después no mueve el %.
    entradas = [t.date() for p in suyas if (t := momento(p.get("entrada_ts"))) is not None]
    inicial = next((c for _, c in _cambios(capital_antes, min(entradas), hoy)), sobre) if capital and entradas else sobre

    vacia = pd.Series(dtype=float)
    libretas = [(movimientos(g, series.get(g[0]["ticker"], vacia)), g[0]) for g in _grupos(suyas)]
    pct, contra, meses, anos = 100.0 * total / inicial, None, [], []
    if all(movs for movs, _ in libretas):

        def suma(cuanto):
            van = [cuanto(movs, p) for movs, p in libretas]
            return None if None in van else sum(van)

        ganado = lambda d: suma(lambda movs, p: _ganado_hasta(movs, _signo(p), d, series.get(p["ticker"], vacia), precios.get(p["ticker"])))  # noqa: E731
        en_spy = lambda d: suma(lambda movs, _: _en_el_spy(movs, d, spy))  # noqa: E731
        primera = min(m.dia for movs, _ in libretas for m in movs)
        cambios = _cambios(capital_antes, primera, hoy) if capital else []
        por_capital = {d for d, _ in cambios if d < hoy}
        if cambios and (t := _tramos(por_capital, primera, ganado, total, sobre, cambios)):
            pct = _junto(t)
        spy_total = en_spy(hoy)
        if spy_total is not None:
            t = _tramos(por_capital, primera, en_spy, spy_total, sobre, cambios) if cambios else None
            contra = _junto(t) if t else round(100.0 * spy_total / inicial, 2)
        fines, inicio = set(), primera.replace(day=1)
        while (inicio := (inicio + timedelta(days=32)).replace(day=1)) <= hoy:
            fines.add(inicio - timedelta(days=1))
        t = _tramos(fines | por_capital, primera, ganado, total, sobre, cambios) or []
        meses = [{"mes": k, "pct": v} for k, v in _por(lambda d: f"{d:%Y-%m}", t)]
        anos = [{"ano": k, "pct": v} for k, v in _por(lambda d: d.year, t)]
    return {
        "usd": round(total, 2),
        "pct": round(pct, 2),
        "vendido": round(vendido, 2),
        "abierto": round(abierto, 2),
        "spy": contra,
        "meses": meses,
        "anos": anos,
        "ventas": _ventas(suyas),
        "abiertas": sum(map(abierta, suyas)),
        "cerradas": sum(not abierta(p) for p in suyas),
    }


def cierres_que_faltan(suyas: list[dict], diarios: dict, hoy: date, por_dia, capital_antes=None) -> set[str]:
    """Los activos que tuvo de un mes a otro (o al cambiar el capital) y cuyos cierres no llegan hasta entonces: hacen falta
    para repartir lo ganado. `por_dia`: deja una serie con un cierre por fecha."""
    faltan = set()
    for g in _grupos(suyas):
        compras = [momento(t) for p in g for t in (p.get("entrada_ts"), *(h.get("ts") for h in p.get("historial_scale_in") or []))]
        ventas = [momento(p.get("salida_ts")) for p in g if not abierta(p)]
        if None in ventas or not any(compras):
            continue
        desde = min(t for t in compras if t is not None).date()
        hasta = hoy if any(map(abierta, g)) else max(ventas).date()
        cambia = any(desde <= d < hasta for d, _ in _cambios(capital_antes, date.min, hoy))
        if cambia or (desde.year, desde.month) != (hasta.year, hasta.month):
            s = por_dia(diarios.get(g[0]["ticker"]))
            if not len(s) or s.index[0] > desde:
                faltan.add(g[0]["ticker"])
    return faltan


def hoy_ny() -> date:
    return datetime.now(TZ_NY).date()
