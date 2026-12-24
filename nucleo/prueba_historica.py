"""🧪 Prueba histórica de Portafolio: qué habría pasado siguiendo el optimizador todos estos años, contra el SPY.

Cada mes o trimestre se vuelven a calcular los pesos solo con los días anteriores, se pagan comisiones por lo que se
compra y se vende, y entre medias cada peso cambia con su precio. Los activos son los del portafolio de hoy, así que las
cifras salen mejores de lo que habrían sido (hoy se sabe cuáles aguantaron): por eso se compara con pesos iguales, que
tiene la misma ventaja. Este módulo NO importa streamlit.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from nucleo import optimizar_portafolio as op
from nucleo.analisis_portafolio import _beta, _limites

CADA = {"mes": 1, "trimestre": 3}
_DIAS_DESEADOS = 756  # con unos 3 años de histórico ya se ve más de una racha
_MIN_PRUEBA = 60


def _con_historico(activos: list[dict], cierres: dict[str, pd.Series], ventana: int) -> tuple[list[dict], list[str]]:
    """Deja fuera los que empezaron a cotizar hace poco: acortarían la prueba de todos."""
    dias = {a["ticker"]: len(cierres.get(a["ticker"], ())) for a in activos}
    largo = max(dias.values(), default=0)
    pedir = max(ventana + _MIN_PRUEBA, min(_DIAS_DESEADOS, int(largo * 0.8)))
    quedan = [a for a in activos if dias[a["ticker"]] >= pedir]
    fuera = [a["ticker"] for a in activos if dias[a["ticker"]] < pedir]
    return quedan, fuera


def _recorrer(r: np.ndarray, cambios: list[int], pesos_en, coste: float) -> tuple[np.ndarray, float]:
    """(rendimientos diarios netos, rotación total: 1 = comprar o vender una vez todo el dinero)."""
    w = np.zeros(r.shape[1])
    netos, rotacion, siguientes = np.empty(len(r)), 0.0, set(cambios)
    for t, dia in enumerate(r):
        gasto = 0.0
        if t in siguientes:
            nuevo = pesos_en(t)
            movido = float(np.abs(nuevo - w).sum())
            rotacion, gasto, w = rotacion + movido, movido * coste, nuevo
        bruto = float(dia @ w)
        netos[t] = (1.0 + bruto) * (1.0 - gasto) - 1.0
        w = w * (1.0 + dia) / max(1.0 + bruto, 1e-9)
    return netos, rotacion


def _curva(x: np.ndarray) -> np.ndarray:
    return np.cumprod(np.maximum(1.0 + x, 1e-9))


def _caidas(c: np.ndarray) -> np.ndarray:
    return c / np.maximum(np.maximum.accumulate(c), 1.0) - 1.0


def _medidas(clave: str, x: np.ndarray, spy: np.ndarray, tasa: float, rotacion: float, coste: float) -> dict:
    c, anios = _curva(x), len(x) / op.DIAS_ANIO
    vol = float(x.std(ddof=1)) * op.DIAS_ANIO**0.5
    return {
        "clave": clave,
        "Ganancia total": (float(c[-1]) - 1.0) * 100,
        "Ganancia al año": (float(c[-1]) ** (1.0 / anios) - 1.0) * 100,
        "Volatilidad": vol * 100,
        "Sharpe": (float(x.mean()) * op.DIAS_ANIO - tasa) / max(vol, 1e-9),
        "Caída máx.": float(_caidas(c).min()) * 100,
        "Beta": _beta(x, spy)[0],
        "Rotación al año": rotacion / anios * 100,
        "Comisiones": rotacion * coste * 100,
    }


def probar(
    activos: list[dict],
    cierres: dict[str, pd.Series],
    mercado: pd.Series | None,
    *,
    objetivo: str,
    periodo: str,
    cada: str,
    coste: float,
    tasa_libre: float,
    peso_min: float,
    peso_max: float,
    max_sector: float,
    meta: float | None,
    confianza: float,
) -> dict:
    """`periodo`: cuántos días se miran hacia atrás en cada cálculo. `coste` en tanto por uno de lo que se mueve."""
    if objetivo == "black_litterman":
        raise op.ErrorOptimizar(
            "Black-Litterman no se puede probar con el pasado: tus opiniones son de hoy y ya sabes lo que pasó. Elige otro objetivo."
        )
    if objetivo == "iguales":
        raise op.ErrorOptimizar("«Pesos iguales» no calcula nada con el pasado y ya sale en esta prueba junto a los demás. Elige otro objetivo.")
    if objetivo == "mismo_riesgo":
        raise op.ErrorOptimizar("«Mismo riesgo» depende de tu Stop de hoy, así que no se puede probar con el pasado. Elige otro objetivo.")
    if mercado is None or not len(mercado):
        raise op.ErrorOptimizar("No se pudo conseguir el histórico del SPY para comparar. Inténtalo dentro de unos minutos.")
    ventana = op.PERIODOS[periodo]
    activos, fuera = _con_historico(activos, cierres, ventana)
    pedidos = [a["ticker"] for a in activos]
    ref = "*mercado*"
    todos, r = op._rendimientos([*activos, {"ticker": ref, "veredicto": "COMPRA"}], {**cierres, ref: mercado}, 10**6)
    activos = [a for a in todos if a["ticker"] != ref]
    if len(activos) < 2 or ref not in r.columns or len(r) < ventana + _MIN_PRUEBA:
        raise op.ErrorOptimizar(
            "No hay histórico suficiente para la prueba: hacen falta al menos 2 activos con más días que los que usa cada cálculo."
            " Prueba un «Histórico» más corto."
        )
    avisos = [f"Cotizan desde hace poco y no entran en la prueba: {', '.join(fuera)}."] if fuera else []
    avisos += op.avisos_fuera([t for t in pedidos if t not in r.columns], cierres)
    spy, x = r[ref].to_numpy(), r.drop(columns=ref).to_numpy()
    lim = _limites(activos, peso_min, peso_max, max_sector)

    meses = [d.year * 12 + d.month - 1 for d in r.index]
    paso = CADA[cada]
    cambios = [0] + [t - ventana for t in range(ventana + 1, len(r)) if meses[t] // paso != meses[t - 1] // paso]
    iguales = np.full(len(activos), 1.0 / len(activos))

    def optimos(t: int) -> np.ndarray:
        # Solo los `ventana` días anteriores al día en que se cambia.
        return op._resolver(op._Muestra(x[t : t + ventana], tasa_libre, confianza), lim, objetivo, meta)[0]

    dentro, ref_dentro = x[ventana:], spy[ventana:]
    opt, rot_opt = _recorrer(dentro, cambios, optimos, coste)
    igu, rot_igu = _recorrer(dentro, cambios, lambda _t: iguales, coste)
    # El SPY se compra el primer día y no se toca.
    mer, rot_mer = _recorrer(ref_dentro[:, None], [0], lambda _t: np.ones(1), coste)
    curvas = {"optimo": opt, "iguales": igu, "spy": mer}
    rotaciones = {"optimo": rot_opt, "iguales": rot_igu, "spy": rot_mer}

    mes_dentro = np.array(meses[ventana:])
    ganados = [
        float(np.prod(1 + opt[mes_dentro == k])) > float(np.prod(1 + mer[mes_dentro == k])) for k in dict.fromkeys(mes_dentro)
    ]
    return {
        "filas": [_medidas(k, v, mer, tasa_libre, rotaciones[k], coste) for k, v in curvas.items()],
        "fechas": [str(d) for d in r.index[ventana:]],
        "curvas": {k: ((_curva(v) - 1.0) * 100).round(2).tolist() for k, v in curvas.items()},
        "caidas": {k: (_caidas(_curva(v)) * 100).round(2).tolist() for k, v in curvas.items()},
        "meses": len(ganados),
        "meses_ganados": sum(ganados),
        "cambios": len(cambios),
        "activos": [a["ticker"] for a in activos],
        "ventas": [a["ticker"] for a in activos if a["veredicto"] == "VENTA"],
        "avisos": avisos,
        "dias": len(dentro),
        "desde": str(r.index[ventana]),
        "hasta": str(r.index[-1]),
    }
