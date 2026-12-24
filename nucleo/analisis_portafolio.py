"""📊 Comparar métodos, 🔍 radiografía del riesgo y ➕ qué activo le vendría bien a un portafolio (pestaña Portafolio).

Usa los mismos rendimientos, límites y métodos que ⚖️ Optimizar (`nucleo/optimizar_portafolio.py`). Una VENTA cuenta al
revés en todo: su beta, su correlación y su rendimiento. Solo informa. Este módulo NO importa streamlit.
"""
from __future__ import annotations

import math

import numpy as np
import pandas as pd

from nucleo import optimizar_portafolio as op
from nucleo.portafolio_sectores import SIN_SECTOR

MERCADO = "SPY"
_REF = "*mercado*"  # el SPY como referencia, aunque también esté en el portafolio
CORRELACION_GRUPO = 0.6  # de media, para decir que unos activos son casi la misma apuesta
PESO_CANDIDATO = 0.10
_PUNTOS_FRONTERA = 14


def _limites(activos: list[dict], peso_min: float, peso_max: float, max_sector: float) -> op._Limites:
    return op._Limites([a.get("sector") or SIN_SECTOR for a in activos], peso_min, peso_max, max_sector)


def _pesos(m, lim, activos, objetivo, meta, opiniones, prima) -> np.ndarray:
    if objetivo in op.SIMPLES:
        return op.reparto_simple(objetivo, activos)
    if objetivo == "black_litterman":
        validas, _ = op.opiniones_validas(opiniones, [a["ticker"] for a in activos])
        return op._resolver(m.con_rendimientos(op._rendimientos_bl(m, activos, validas, prima)), lim, "sharpe", None)[0]
    return op._resolver(m, lim, objetivo, meta)[0]


# ---------------------------------------------------------------------------
# 📊 Comparar métodos
# ---------------------------------------------------------------------------


def comparar(
    activos: list[dict],
    cierres: dict[str, pd.Series],
    *,
    periodo: str,
    tasa_libre: float,
    peso_min: float,
    peso_max: float,
    max_sector: float,
    metas: dict[str, float],
    confianza: float,
    opiniones: list[dict] | None = None,
    prima: float = 0.055,
) -> dict:
    """Todos los métodos con los mismos activos y límites, cómo le fue a cada uno en los días que no vio y la frontera
    eficiente (la mínima volatilidad para cada rendimiento)."""
    activos, r, avisos = op.preparar(activos, cierres, periodo)
    tickers = list(r.columns)
    lim = _limites(activos, peso_min, peso_max, max_sector)
    n = len(activos)
    iguales = np.full(n, 1.0 / n)
    sin_margen = lim.sin_margen(lim.punto(np.ones(n)))
    if not sin_margen:
        avisos += lim.avisos
    m = op._Muestra(r.to_numpy(), tasa_libre, confianza)
    corte = int(len(r) * op._PARTE_PRUEBA)
    con_prueba = corte >= op.MIN_DIAS - 20 and len(r) - corte >= 20
    antes = op._Muestra(r.iloc[:corte].to_numpy(), tasa_libre, confianza) if con_prueba else None
    despues = op._Muestra(r.iloc[corte:].to_numpy(), tasa_libre, confianza) if con_prueba else None

    def fila(clave: str, w: np.ndarray, w_antes: np.ndarray | None) -> dict:
        no_visto = despues is not None and w_antes is not None
        return {
            "clave": clave,
            **op._medidas(m, w),
            "Rend. no visto": float(despues._curva(w_antes[None, :])[-1, 0] - 1.0) * 100 if no_visto else None,
            "Sharpe no visto": float(despues.sharpe(w_antes[None, :])[0]) if no_visto else None,
            "pesos": {t: float(p) * 100 for t, p in zip(tickers, op._redondear(w))},
        }

    metodos = [o for o in op.OBJETIVOS if o != "black_litterman" or op.opiniones_validas(opiniones, tickers)[0]]
    filas = []
    for o in [] if sin_margen else metodos:
        w = _pesos(m, lim, activos, o, metas.get(o), opiniones, prima)
        w_antes = None
        if con_prueba and o != "black_litterman":
            w_antes = _pesos(antes, lim, activos, o, metas.get(o), None, prima)
        filas.append(fila(o, w, w_antes))
    actual = op.reparto_mismo_riesgo(activos)
    if actual is not None:
        filas.append(fila("actual", actual, actual))
    filas.append(fila("iguales", iguales, iguales))

    frontera = []
    if not sin_margen:
        bajo = op._resolver(m, lim, "min_volatilidad", None)[0]
        alto = op._resolver(m, lim, "min_vol_rendimiento", 99.0)[0]
        rb, ra = (float(m.rendimiento(w[None, :])[0]) for w in (bajo, alto))
        puntos = [bajo]
        if ra > rb + 1e-4:
            puntos += [op._resolver(m, lim, "min_vol_rendimiento", x)[0] for x in np.linspace(rb, ra, _PUNTOS_FRONTERA)[1:-1]]
            puntos.append(alto)
        W = np.array(puntos)
        frontera = [{"x": float(v) * 100, "y": float(y) * 100} for v, y in zip(m.volatilidad(W), m.rendimiento(W))]
    return {
        "filas": filas,
        "frontera": frontera,
        "activos": [{"ticker": t, "x": float(m.sigma[k]) * 100, "y": float(m.mu[k]) * 100} for k, t in enumerate(tickers)],
        "dias_no_vistos": len(r) - corte if con_prueba else 0,
        "avisos": avisos,
        "sin_margen": sin_margen,
        "dias": len(r),
        "desde": str(r.index[0]),
        "hasta": str(r.index[-1]),
    }


# ---------------------------------------------------------------------------
# 🔍 Radiografía del riesgo
# ---------------------------------------------------------------------------


def _con_mercado(activos: list[dict], cierres: dict, mercado: pd.Series | None, periodo: str):
    """(activos, sus rendimientos, los del SPY los mismos días o None, avisos)."""
    if mercado is not None and len(mercado) > op.MIN_DIAS:
        extra = {"ticker": _REF, "veredicto": "COMPRA"}
        try:
            todos, r, avisos = op.preparar([*activos, extra], {**cierres, _REF: mercado}, periodo)
        except op.ErrorOptimizar:
            todos = []
        if len(todos) > 2 and _REF in r:
            return [a for a in todos if a["ticker"] != _REF], r.drop(columns=_REF), r[_REF].to_numpy(), avisos
    activos, r, avisos = op.preparar(activos, cierres, periodo)
    return activos, r, None, [*avisos, f"No hay histórico del {MERCADO}: no se puede medir la beta."]


def _beta(x: np.ndarray, ref: np.ndarray) -> tuple[float, float]:
    """(beta, parte de sus vaivenes que explica el mercado)."""
    c = np.cov(x, ref)
    if c[1, 1] <= 0 or c[0, 0] <= 0:
        return 0.0, 0.0
    return float(c[0, 1] / c[1, 1]), float(c[0, 1] ** 2 / (c[0, 0] * c[1, 1]))


def _grupos(corr: np.ndarray) -> list[list[int]]:
    """Une una y otra vez los dos grupos más parecidos mientras su correlación media llegue a `CORRELACION_GRUPO`. Después
    sigue uniendo solo para el orden: los parecidos quedan juntos en el mapa."""
    grupos = [[k] for k in range(len(corr))]
    firmes = None
    while len(grupos) > 1:
        mejor, a, b = max(
            (float(corr[np.ix_(g, h)].mean()), i, j) for i, g in enumerate(grupos) for j, h in enumerate(grupos) if i < j
        )
        if firmes is None and mejor < CORRELACION_GRUPO:
            firmes = [list(g) for g in grupos]
        grupos[a] = grupos[a] + grupos[b]
        grupos.pop(b)
    orden = {k: pos for pos, k in enumerate(grupos[0])}
    firmes = firmes if firmes is not None else [list(grupos[0])]
    return sorted((sorted(g, key=orden.get) for g in firmes), key=lambda g: orden[g[0]])


def radiografia(
    activos: list[dict],
    cierres: dict[str, pd.Series],
    mercado: pd.Series | None,
    *,
    objetivo: str,
    periodo: str,
    tasa_libre: float,
    peso_min: float,
    peso_max: float,
    max_sector: float,
    meta: float | None,
    confianza: float,
    opiniones: list[dict] | None = None,
    prima: float = 0.055,
) -> dict:
    """Cuánto depende del mercado, qué activos son casi la misma apuesta y cuánto riesgo quita combinarlos."""
    activos, r, ref, avisos = _con_mercado(activos, cierres, mercado, periodo)
    x = r.to_numpy()
    m = op._Muestra(x, tasa_libre, confianza)
    tickers = list(r.columns)
    corr = np.nan_to_num(np.atleast_2d(np.corrcoef(x, rowvar=False)))
    np.fill_diagonal(corr, 1.0)
    grupos = _grupos(corr)
    orden = [k for g in grupos for k in g]

    filas = []
    for k in orden:
        a = activos[k]
        beta, r2 = _beta(x[:, k], ref) if ref is not None else (None, None)
        filas.append(
            {
                "Ticker": a["ticker"],
                "Sector": a.get("sector") or SIN_SECTOR,
                "Dirección": "Venta" if a["veredicto"] == "VENTA" else "Compra",
                "Beta": beta,
                "Movido por el mercado": None if r2 is None else r2 * 100,
                "Volatilidad": float(m.sigma[k]) * 100,
            }
        )

    lim = _limites(activos, peso_min, peso_max, max_sector)
    # Los simples ya salen con su nombre.
    repartos = [] if objetivo in op.SIMPLES else [("optimo", _pesos(m, lim, activos, objetivo, meta, opiniones, prima))]
    actual = op.reparto_mismo_riesgo(activos)
    if actual is not None:
        repartos.append(("actual", actual))
    repartos.append(("iguales", np.full(len(activos), 1.0 / len(activos))))
    if objetivo == "iguales":
        repartos.reverse()
    resumen = []
    for clave, w in repartos:
        W = w[None, :]
        beta, r2 = _beta(x @ w, ref) if ref is not None else (None, None)
        div = float(m.diversificacion(W)[0])
        resumen.append(
            {
                "clave": clave,
                "Beta": beta,
                "Si el SPY cae 10 %": None if beta is None else -10.0 * beta,
                "Movido por el mercado": None if r2 is None else r2 * 100,
                "Volatilidad": float(m.volatilidad(W)[0]) * 100,
                "Riesgo quitado": (1.0 - 1.0 / max(div, 1.0)) * 100,
                "Apuestas distintas": div**2,
            }
        )
    parecidos = [
        {
            "tickers": [tickers[k] for k in g],
            "sectores": list(dict.fromkeys(activos[k].get("sector") or SIN_SECTOR for k in g)),
            "correlacion": float(corr[np.ix_(g, g)][np.triu_indices(len(g), 1)].mean()),
        }
        for g in grupos
        if len(g) > 1
    ]
    return {
        "filas": filas,
        "resumen": resumen,
        "grupos": parecidos,
        "correlaciones": {"tickers": [tickers[k] for k in orden], "valores": corr[np.ix_(orden, orden)].round(2).tolist()},
        "avisos": avisos,
        "dias": len(r),
        "desde": str(r.index[0]),
        "hasta": str(r.index[-1]),
    }


# ---------------------------------------------------------------------------
# ➕ Qué activo le vendría bien
# ---------------------------------------------------------------------------


def _efecto(antes: np.ndarray, despues: np.ndarray, x: np.ndarray, resto: np.ndarray, tasa_libre: float) -> dict | None:
    """Qué cambia en el portafolio al pasar de `antes` a `despues` (rendimientos diarios), y lo que rindió `x` de más para lo
    que se mueve con `resto`. None si algo no se mueve y no se puede medir."""
    anio = math.sqrt(op.DIAS_ANIO)
    vol, vol_nueva = float(antes.std(ddof=1)) * anio, float(despues.std(ddof=1)) * anio
    if vol <= 0 or vol_nueva <= 0 or x.std() <= 0 or resto.std() <= 0:
        return None
    sharpe = [(float(s.mean()) * op.DIAS_ANIO - tasa_libre) / v for s, v in ((antes, vol), (despues, vol_nueva))]
    beta, _r2 = _beta(x, resto)
    diaria = tasa_libre / op.DIAS_ANIO
    propio = (x - diaria) - beta * (resto - diaria)
    return {
        "baja": 1.0 - vol_nueva / vol,
        "correlacion": float(np.corrcoef(x, resto)[0, 1]),
        "volatilidad": (vol_nueva - vol) * 100,
        "sharpe": sharpe[1] - sharpe[0],
        "exceso": float(propio.mean()) * op.DIAS_ANIO,
        "margen": 1.96 * float(propio.std(ddof=2)) * op.DIAS_ANIO / math.sqrt(len(propio)),
    }


def _riesgo(baja: float) -> str:
    return "🛡️ Baja bastante el riesgo" if baja >= 0.05 else "🙂 Baja algo el riesgo" if baja >= 0.01 else "➖ No baja el riesgo"


def _que_quitar(activos: list[dict], r: pd.DataFrame, w: np.ndarray, tasa_libre: float) -> list[dict]:
    """Los activos sin los que el portafolio mejoraría, con su dinero repartido entre los demás: baja el riesgo, o rindió de
    menos (más allá de su margen de error) sin que el riesgo suba. Con 2 no se puede quitar ninguno."""
    if len(activos) < 3:
        return []
    X = r[[a["ticker"] for a in activos]].to_numpy()
    base, filas = X @ w, []
    for k, a in enumerate(activos):
        if w[k] >= 1.0 - 1e-9:
            continue
        resto = (base - w[k] * X[:, k]) / (1.0 - w[k])
        e = _efecto(base, resto, X[:, k], resto, tasa_libre)
        if e is None:
            continue
        de_menos = e["exceso"] < -e["margen"]
        if e["baja"] < 0.01 and not (de_menos and e["baja"] > -0.01):
            continue
        texto = _riesgo(e["baja"])
        if de_menos:
            texto += " y 📉 rindió de menos"
        elif e["exceso"] > e["margen"]:
            texto += ", pero 📈 rindió de más"
        filas.append(
            {
                "Ticker": a["ticker"],
                "Sector": a.get("sector") or SIN_SECTOR,
                "Al quitarlo": texto,
                "Cambio de volatilidad": e["volatilidad"],
                "Correlación con el resto": e["correlacion"],
                "Cambio de Sharpe": e["sharpe"],
                "Rend. de más": e["exceso"] * 100,
                "Margen de error": e["margen"] * 100,
            }
        )
    return sorted(filas, key=lambda f: f["Cambio de volatilidad"])


def candidatos(
    activos: list[dict],
    otros: list[dict],
    cierres: dict[str, pd.Series],
    *,
    periodo: str,
    tasa_libre: float,
) -> dict:
    """Qué cambiaría al poner un `PESO_CANDIDATO` en cada uno de `otros`, quitándolo a partes iguales de todo lo demás, y qué
    activos de dentro convendría quitar (`_que_quitar`).

    Va primero lo que más baja la volatilidad, que se estima mucho mejor que el rendimiento. El rendimiento solo cuenta si lo
    que rindió de más, para lo que se mueve con el portafolio (regla de mejora de Luehrman y Benninga), pasa de su margen de
    error del 95 %."""
    activos, r, avisos = op.preparar(activos, cierres, periodo)
    w = op.reparto_mismo_riesgo(activos)
    hay_actual = w is not None
    w = np.full(len(activos), 1.0 / len(activos)) if w is None else w
    minimo = max(op.MIN_DIAS, int(len(r) * 0.8))
    filas, sin_datos = [], []
    for c in otros:
        juntos, rc = op._rendimientos([*activos, c], cierres, op.PERIODOS[periodo])
        if len(juntos) <= len(activos) or len(rc) < minimo:
            sin_datos.append(c["ticker"])
            continue
        x, base = rc[c["ticker"]].to_numpy(), rc[[a["ticker"] for a in activos]].to_numpy() @ w
        nuevo = (1.0 - PESO_CANDIDATO) * base + PESO_CANDIDATO * x
        e = _efecto(base, nuevo, x, base, tasa_libre)
        if e is None:
            sin_datos.append(c["ticker"])
            continue
        aporta = _riesgo(e["baja"])
        if e["exceso"] > e["margen"]:
            aporta += " y 📈 rindió de más"
        filas.append(
            {
                "Ticker": c["ticker"],
                "Sector": c.get("sector") or SIN_SECTOR,
                "Qué aporta": aporta,
                "Correlación": e["correlacion"],
                "Cambio de volatilidad": e["volatilidad"],
                "Cambio de Sharpe": e["sharpe"],
                "Rend. de más": e["exceso"] * 100,
                "Margen de error": e["margen"] * 100,
            }
        )
    if sin_datos:
        avisos.append(f"Sin histórico suficiente para compararlos: {', '.join(sin_datos)}.")
    filas.sort(key=lambda f: f["Cambio de volatilidad"])
    m = op._Muestra(r.to_numpy(), tasa_libre, 0.95)
    return {
        "filas": filas,
        "quitar": _que_quitar(activos, r, w, tasa_libre),
        "volatilidad": float(m.volatilidad(w[None, :])[0]) * 100,
        "hay_actual": hay_actual,
        "avisos": avisos,
        "dias": len(r),
        "desde": str(r.index[0]),
        "hasta": str(r.index[-1]),
    }
