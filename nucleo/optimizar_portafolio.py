"""⚖️ Optimizar portafolio (2️⃣ Portafolio): qué parte del dinero poner en cada activo según un objetivo.

Trabaja con los cierres diarios publicados por el motor (hasta 2 años). Una VENTA gana cuando el activo baja, así que su
rendimiento cuenta al revés. Los pesos son siempre positivos y suman 100 %. Solo propone: no abre posiciones.

El rendimiento pasado no se repite: por eso el resultado incluye una prueba con días que la optimización no vio.
🧠 Black-Litterman no usa el rendimiento pasado: parte de lo que pagaría el mercado y lo mueve según tus opiniones.
Solo usa numpy. Este módulo NO importa streamlit.
"""
from __future__ import annotations

from collections.abc import Callable
import copy
import math

import numpy as np
import pandas as pd

from nucleo import pares
from nucleo.portafolio_sectores import SIN_SECTOR

DIAS_ANIO = 252
MIN_DIAS = 60  # con menos cierres en común, el resultado sería puro azar
PERIODOS = {"6m": 126, "1a": 252, "2a": 504}
CORRELACION_ALTA = 0.8
# Parte del histórico con la que se optimiza en la prueba; el resto es lo que «no vio».
_PARTE_PRUEBA = 0.7
_DIAS_PARADO = 15  # sin cierres tantos días naturales, ya no se actualiza
_MES = 21  # días de bolsa
_MIN_DIAS_MESES = 120  # con menos no hay ni medio año de meses que comparar

OBJETIVOS = (
    "sharpe", "sortino", "calmar", "min_volatilidad", "min_cvar", "min_caida",
    "max_rendimiento", "min_vol_rendimiento", "paridad_riesgo", "max_diversificacion", "black_litterman",
)  # fmt: skip
# Repartos que no buscan nada: ni miran el histórico ni usan los límites de peso.
SIMPLES = {"iguales": "Pesos iguales", "mismo_riesgo": "Mismo riesgo"}
TODOS = (*OBJETIVOS, *SIMPLES)


class ErrorOptimizar(ValueError):
    """No se puede optimizar (mensaje para el usuario)."""


# ---------------------------------------------------------------------------
# Métricas. Cada una recibe varios portafolios a la vez: W tiene uno por fila.
# ---------------------------------------------------------------------------


class _Muestra:
    """Rendimientos diarios (días × activos) y lo que se saca de ellos."""

    def __init__(self, r: np.ndarray, tasa: float, confianza: float):
        self.r = r
        self.mu = r.mean(axis=0) * DIAS_ANIO
        cov = np.atleast_2d(np.cov(r, rowvar=False)) * DIAS_ANIO
        self.cov = cov + np.eye(len(cov)) * 1e-10
        self.sigma = np.sqrt(np.diag(self.cov))
        self.tasa = tasa
        self.n_cola = max(1, int(math.ceil(len(r) * (1.0 - confianza) - 1e-9)))

    def con_rendimientos(self, mu: np.ndarray) -> _Muestra:
        """La misma muestra esperando otros rendimientos al año (los de Black-Litterman)."""
        otra = copy.copy(self)
        otra.mu = mu
        return otra

    def rendimiento(self, W):
        return W @ self.mu

    def volatilidad(self, W):
        return np.sqrt(np.maximum(((W @ self.cov) * W).sum(axis=1), 1e-16))

    def sharpe(self, W):
        return (self.rendimiento(W) - self.tasa) / self.volatilidad(W)

    def sortino(self, W):
        malos = np.minimum(self.r @ W.T - self.tasa / DIAS_ANIO, 0.0)
        return (self.rendimiento(W) - self.tasa) / np.maximum(np.sqrt((malos**2).mean(axis=0) * DIAS_ANIO), 1e-8)

    def _curva(self, W):
        return np.cumprod(np.maximum(1.0 + self.r @ W.T, 1e-9), axis=0)

    def caida(self, W):
        """Mayor caída desde un máximo (positiva: 0.2 = −20 %)."""
        c = self._curva(W)
        return (1.0 - c / np.maximum(np.maximum.accumulate(c, axis=0), 1.0)).max(axis=0)

    def calmar(self, W):
        c = self._curva(W)
        caida = (1.0 - c / np.maximum(np.maximum.accumulate(c, axis=0), 1.0)).max(axis=0)
        return (c[-1] ** (DIAS_ANIO / len(c)) - 1.0) / np.maximum(caida, 1e-4)

    def cvar(self, W):
        """Pérdida media de los peores días (positiva)."""
        return -np.partition(self.r @ W.T, self.n_cola - 1, axis=0)[: self.n_cola].mean(axis=0)

    def aporte_riesgo(self, W):
        """Parte de la varianza que pone cada activo (suma 1)."""
        parte = W * (W @ self.cov)
        return parte / np.maximum(parte.sum(axis=1, keepdims=True), 1e-16)

    def diversificacion(self, W):
        return (W @ self.sigma) / self.volatilidad(W)


# ---------------------------------------------------------------------------
# Límites y búsqueda
# ---------------------------------------------------------------------------


def _pct(v: float, arriba: bool = True) -> str:
    """Un límite en % con los decimales que hagan falta para que, al escribirlo en su campo, se cumpla."""
    cien = v * 10_000
    return f"{(math.ceil(cien - 1e-6) if arriba else math.floor(cien + 1e-6)) / 100:g} %"


class _Limites:
    """Peso mínimo y máximo por activo y máximo por sector. Si son imposibles se aflojan lo justo (`avisos`)."""

    def __init__(self, sectores: list[str], minimo: float, maximo: float, max_sector: float):
        n = len(sectores)
        self.avisos: list[str] = []
        self.lo, self.hi = min(minimo, 1.0 / n), max(maximo, 1.0 / n, minimo)
        if self.lo < minimo - 1e-9:
            self.avisos.append(f"Con {n} activos el peso mínimo no puede pasar de {_pct(1 / n, False)}: se usa ese.")
        if self.hi > maximo + 1e-9:
            self.avisos.append(f"Con {n} activos el peso máximo tiene que ser al menos {_pct(1 / n)}: se usa ese.")
        # Los que no tienen sector no son un grupo: cada uno va por su cuenta.
        nombres = [f"{s}#{i}" if s == SIN_SECTOR else s for i, s in enumerate(sectores)]
        orden = {s: k for k, s in enumerate(dict.fromkeys(nombres))}
        self.grupo = np.array([orden[s] for s in nombres])
        cuantos = np.bincount(self.grupo)
        tope = max(max_sector, float(cuantos.max()) * self.lo)
        while np.minimum(tope, cuantos * self.hi).sum() < 1.0 - 1e-9:
            tope = (math.floor(tope * 100 + 1e-6) + 1) / 100  # al siguiente % entero
        self.tope = min(tope, 1.0)
        if self.tope > max_sector + 1e-9:
            self.avisos.append(f"Con estos sectores el máximo por sector tiene que ser al menos {_pct(self.tope)}: se usa ese.")

    def punto(self, ritmo: np.ndarray) -> np.ndarray:
        """Un reparto válido: todos crecen a la vez, cada uno a su ritmo, hasta que un límite los para."""
        w = np.full(len(self.grupo), self.lo)
        for _ in range(4 * len(w) + 4):
            falta = 1.0 - w.sum()
            if falta <= 1e-12:
                break
            por_grupo = np.bincount(self.grupo, weights=w)
            activos = (w < self.hi - 1e-12) & (por_grupo[self.grupo] < self.tope - 1e-12)
            v = np.where(activos, ritmo, 0.0)
            if v.sum() <= 0:
                v = activos.astype(float)
            v_grupo = np.bincount(self.grupo, weights=v)
            paso = falta / v.sum()
            paso = min(paso, float(((self.hi - w)[activos] / np.maximum(v[activos], 1e-15)).min()))
            con = v_grupo > 0
            paso = min(paso, float(((self.tope - por_grupo)[con] / v_grupo[con]).min()))
            w = w + v * paso
        return w

    def sin_margen(self, w: np.ndarray) -> str | None:
        """Si los límites solo dejan un reparto posible, qué tocar para que haya algo que elegir."""
        n = len(w)
        todos = np.arange(n)
        if len(self.traspasos(w, todos, todos, 1.0)):
            return None
        if self.lo * n > 1.0 - 1e-9:
            arreglo = f"baja «Peso mín. por activo» de {_pct(1 / n, False)}"
        elif self.hi * n < 1.0 + 1e-9:
            arreglo = f"sube «Peso máx. por activo» por encima de {_pct(1 / n)}"
        else:
            arreglo = "sube «Peso máx. por sector»"
        return f"Con {n} activos y tus límites solo cabe este reparto, sea cual sea el objetivo. Para que haya algo que optimizar, {arreglo} o agrega activos al portafolio."

    def traspasos(self, w: np.ndarray, de: np.ndarray, a: np.ndarray, paso: float) -> np.ndarray:
        """Todos los repartos que salen de pasar hasta `paso` de un activo de `de` a otro de `a`."""
        i, j = (x.ravel() for x in np.meshgrid(de, a, indexing="ij"))
        hueco = self.tope - np.bincount(self.grupo, weights=w)
        cuanto = np.minimum(np.minimum(paso, w[i] - self.lo), self.hi - w[j])
        cuanto = np.where(self.grupo[i] == self.grupo[j], cuanto, np.minimum(cuanto, hueco[self.grupo[j]]))
        vale = (i != j) & (cuanto > 1e-7)
        i, j, cuanto = i[vale], j[vale], cuanto[vale]
        W = np.repeat(w[None, :], len(i), axis=0)
        filas = np.arange(len(i))
        W[filas, i] -= cuanto
        W[filas, j] += cuanto
        return W


_PASOS = (0.16, 0.08, 0.04, 0.02, 0.01, 0.005, 0.002, 0.001, 0.0005)
_A_PROBAR = 10


def _bajar(coste: Callable, lim: _Limites, w: np.ndarray, azar: np.ndarray, pasos=_PASOS) -> tuple[np.ndarray, float]:
    """Mejora un reparto pasando peso de un activo a otro, cada vez en trozos más pequeños. Con estos límites, si ningún
    traspaso mejora un coste suave, no hay otro reparto mejor cerca; `azar` ayuda con los que tienen picos."""
    n = len(w)
    mejor = float(coste(w[None, :])[0])
    todos = np.arange(n)
    for paso in pasos:
        for _ in range(60):
            de = a = todos
            if n > _A_PROBAR:
                # Con muchos activos solo se prueban los que más sobran y los que más faltan.
                pendiente = coste(w[None, :] + np.eye(n) * paso * 0.5)
                de = np.array(sorted(todos[w > lim.lo + 1e-7], key=lambda k: -pendiente[k])[:_A_PROBAR], dtype=int)
                a = np.array(sorted(todos[w < lim.hi - 1e-7], key=lambda k: pendiente[k])[:_A_PROBAR], dtype=int)
            W = np.vstack([lim.traspasos(w, de, a, paso), w + paso * (azar - w)])
            c = coste(W)
            k = int(np.argmin(c))
            if not c[k] < mejor - 1e-10 * max(1.0, abs(mejor)):
                break
            w, mejor = W[k], float(c[k])
    return w, mejor


def _resolver(m: _Muestra, lim: _Limites, objetivo: str, meta: float | None) -> tuple[np.ndarray, str]:
    """(pesos, aviso)."""
    n = len(m.mu)
    if n == 1:
        return np.ones(1), ""
    rng = np.random.default_rng(7)
    azar = np.array([lim.punto(rng.dirichlet(np.full(n, 0.5)) + 1e-9) for _ in range(24)])
    iguales, inverso = lim.punto(np.ones(n)), lim.punto(1.0 / m.sigma)

    def minimo(coste: Callable, *inicios) -> np.ndarray:
        inicios = [iguales, inverso, *azar[np.argsort(coste(azar))[:2]], *inicios]
        return min((_bajar(coste, lim, w, azar) for w in inicios), key=lambda x: x[1])[0]

    varianza = lambda W: ((W @ m.cov) * W).sum(axis=1)  # noqa: E731
    if objetivo in ("sharpe", "sortino", "calmar", "max_diversificacion"):
        f = {"max_diversificacion": m.diversificacion}.get(objetivo) or getattr(m, objetivo)
        return minimo(lambda W: -f(W), lim.punto(np.maximum(m.mu, 0.0) + 1e-6)), ""
    if objetivo == "min_volatilidad":
        return minimo(varianza), ""
    if objetivo == "min_cvar":
        return minimo(m.cvar, minimo(varianza)), ""
    if objetivo == "min_caida":
        return minimo(m.caida, minimo(varianza)), ""
    if objetivo == "paridad_riesgo":
        return minimo(lambda W: ((m.aporte_riesgo(W) - 1.0 / n) ** 2).sum(axis=1)), ""

    # Con una meta, la solución está en la frontera eficiente: se recorre cambiando cuánto importa el rendimiento.
    meta = float(meta or 0.0)
    prudente = minimo(varianza)
    ambicioso = minimo(lambda W: -m.rendimiento(W), prudente)
    if objetivo == "max_rendimiento":
        medir = lambda w: float(m.volatilidad(w[None, :])[0])  # noqa: E731
        if medir(prudente) >= meta:
            return prudente, f"La volatilidad más baja que se puede conseguir es {medir(prudente) * 100:.1f} %: se usa esa."
        if medir(ambicioso) <= meta:
            return ambicioso, ""
    else:
        medir = lambda w: float(m.rendimiento(w[None, :])[0])  # noqa: E731
        if medir(prudente) >= meta:
            return prudente, ""
        if medir(ambicioso) <= meta:
            return ambicioso, f"El rendimiento más alto que se puede conseguir es {medir(ambicioso) * 100:.1f} %: se usa ese."
    bajo, alto, w_bajo, w_alto = -9.0, 9.0, prudente, ambicioso
    for _ in range(18):
        t = math.exp((bajo + alto) / 2)
        w, _c = _bajar(lambda W: varianza(W) - t * m.rendimiento(W), lim, w_bajo, azar, _PASOS[2:])
        if medir(w) <= meta:
            bajo, w_bajo = (bajo + alto) / 2, w
        else:
            alto, w_alto = (bajo + alto) / 2, w
    return (w_bajo if objetivo == "max_rendimiento" else w_alto), ""


# ---------------------------------------------------------------------------
# 🧠 Black-Litterman
# ---------------------------------------------------------------------------


def opiniones_validas(opiniones: list[dict] | None, tickers: list[str]) -> tuple[list[dict], list[str]]:
    """Las que hablan de activos de este portafolio, y los nombres de los que faltan en él."""
    validas, faltan = [], []
    for o in opiniones or []:
        de = [t for t in (o["activo"], o.get("contra")) if t]
        if ausentes := [t for t in de if t not in tickers]:
            faltan += ausentes
        elif len(set(de)) == len(de):
            validas.append(o)
    return validas, list(dict.fromkeys(faltan))


def _rendimientos_bl(m: _Muestra, activos: list[dict], opiniones: list[dict], prima: float) -> np.ndarray:
    """Rendimiento anual esperado de cada activo (al revés en las VENTAS). De partida, cada uno rinde según lo que arriesga
    respecto a un reparto por igual, que gana `prima` sobre la tasa libre. Una opinión con confianza del 50 % pesa lo mismo
    que ese punto de partida; con 100 % se cumple casi tal cual."""
    signo = np.array([-1.0 if a["veredicto"] == "VENTA" else 1.0 for a in activos])
    cov = m.cov * np.outer(signo, signo)  # la de los precios, sin darle la vuelta a las ventas
    n = len(activos)
    w = np.full(n, 1.0 / n)
    exceso = cov @ w * (prima / max(float(w @ cov @ w), 1e-12))
    if opiniones:
        sitio = {a["ticker"]: k for k, a in enumerate(activos)}
        P, q = np.zeros((len(opiniones), n)), np.zeros(len(opiniones))
        c = np.clip([o["confianza"] for o in opiniones], 0.01, 0.99)
        for k, o in enumerate(opiniones):
            P[k, sitio[o["activo"]]] = 1.0
            q[k] = o["rendimiento"]
            if o.get("contra"):
                P[k, sitio[o["contra"]]] = -1.0
            else:
                q[k] -= m.tasa
        A = P @ cov @ P.T
        A = A + np.diag(np.maximum(np.diag(A), 1e-10) * (1.0 - c) / c)
        exceso = exceso + cov @ P.T @ np.linalg.solve(A, q - P @ exceso)
    return signo * (exceso + m.tasa)


# ---------------------------------------------------------------------------
# Entrada y salida
# ---------------------------------------------------------------------------


def _serie(s: pd.Series | None) -> pd.Series | None:
    """Sus cierres válidos por día, o None si son muy pocos."""
    if s is None:
        return None
    s = pd.to_numeric(s, errors="coerce")
    s = s[np.isfinite(s) & (s > 0)]
    s.index = [pd.Timestamp(t).date() for t in s.index]
    s = s[~s.index.duplicated(keep="last")]
    return s if len(s) > MIN_DIAS else None


def _rendimientos(activos: list[dict], cierres: dict[str, pd.Series], dias: int) -> tuple[list[dict], pd.DataFrame]:
    """Activos con histórico suficiente y sus rendimientos diarios en los días que comparten. Uno que dejó de actualizarse no
    entra: el histórico de todos acabaría el día en que se paró."""
    series = {a["ticker"]: s for a in activos if (s := _serie(cierres.get(a["ticker"]))) is not None}
    if series:
        ultimo = max(max(s.index) for s in series.values())
        series = {t: s for t, s in series.items() if (ultimo - max(s.index)).days <= _DIAS_PARADO}
    quedan = [a for a in activos if a["ticker"] in series]
    if not quedan:
        return [], pd.DataFrame()
    df = pd.DataFrame({a["ticker"]: series[a["ticker"]] for a in quedan}).sort_index().dropna()
    r = df.pct_change().iloc[1:].tail(dias)
    for a in quedan:
        if a["veredicto"] == "VENTA":
            r[a["ticker"]] = -r[a["ticker"]]
    return quedan, r


def _medidas(m: _Muestra, w: np.ndarray) -> dict:
    W = w[None, :]
    return {
        "Rend. anual": float(m.rendimiento(W)[0]) * 100,
        "Volatilidad": float(m.volatilidad(W)[0]) * 100,
        "Sharpe": float(m.sharpe(W)[0]),
        "Sortino": float(m.sortino(W)[0]),
        "Calmar": float(m.calmar(W)[0]),
        "Caída máx.": -float(m.caida(W)[0]) * 100,
        "CVaR": -float(m.cvar(W)[0]) * 100,
        "Diversificación": float(m.diversificacion(W)[0]),
    }


def meses_de(activos: list[dict], cierres: dict[str, pd.Series], w: np.ndarray) -> dict | None:
    """🔔 Lo que habría ganado o perdido la cartera entera en cada mes (21 días de bolsa seguidos, empezando cualquier día)
    de los últimos 2 años, sea cual sea el histórico elegido. En %. None si no hay cierres para tanto."""
    con_peso = [(a, p) for a, p in zip(activos, w, strict=True) if p > 0]
    quedan, r = _rendimientos([a for a, _ in con_peso], cierres, PERIODOS["2a"])
    if len(quedan) < len(con_peso) or len(r) < _MIN_DIAS_MESES:
        return None
    curva = np.append(1.0, np.cumprod(np.maximum(1.0 + r.to_numpy() @ np.array([p for _, p in con_peso]), 1e-9)))
    meses = (curva[_MES:] / curva[:-_MES] - 1.0) * 100
    peor, mejor = float(meses.min()), float(meses.max())
    # Tramos redondos: unos 20, y siempre con un corte en el 0.
    paso = next((p for p in (0.25, 0.5, 1, 2, 5, 10, 20, 50) if (mejor - peor) / p <= 24), 100)
    bordes = np.arange(math.floor(peor / paso), math.floor(mejor / paso) + 2) * paso
    n, _ = np.histogram(meses, bordes)
    bajo, medio, alto = (float(x) for x in np.percentile(meses, (5, 50, 95)))
    return {
        "bajo": bajo, "medio": medio, "alto": alto, "peor": peor, "mejor": mejor,
        "desde": str(r.index[0]), "hasta": str(r.index[-1]),
        "tramos": [
            {"desde": float(a), "hasta": float(b), "pct": 100.0 * int(k) / len(meses)} for a, b, k in zip(bordes[:-1], bordes[1:], n, strict=True)
        ],
    }  # fmt: skip


def _redondear(w: np.ndarray) -> np.ndarray:
    """A décimas de punto y sumando 100 % exacto (la diferencia va a los que más perdieron al redondear)."""
    mil = w * 1000
    base = np.floor(mil + 1e-9)
    for k in np.argsort(base - mil)[: int(round(1000 - base.sum()))]:
        base[k] += 1
    return base / 1000


def _parecidos(r: pd.DataFrame, w: np.ndarray) -> list[str]:
    """Parejas del portafolio óptimo que se mueven casi igual."""
    corr = np.nan_to_num(np.corrcoef(r.to_numpy(), rowvar=False))
    tks = list(r.columns)
    parejas = [
        (corr[i, j], tks[i], tks[j])
        for i in range(len(tks))
        for j in range(i + 1, len(tks))
        if corr[i, j] >= CORRELACION_ALTA and min(w[i], w[j]) >= 0.05
    ]
    return [
        f"**{a}** y **{b}** se mueven casi igual (correlación {c:.2f}): juntos diversifican poco."
        for c, a, b in sorted(parejas, reverse=True)[:3]
    ]


def _dinero(activos: list[dict], w: np.ndarray, monto: float, fraccionadas: bool) -> list[dict]:
    salida = []
    for a, p in zip(activos, w):
        usd, precio = monto * float(p), a.get("precio")
        if not precio or precio <= 0:
            salida.append({"Monto $": usd, "Acciones": None})
            continue
        if pares.clase(a["ticker"]):
            acciones = pares.caben(usd / precio, a["ticker"], True)
        else:
            acciones = math.floor(usd / precio * 10000 + 1e-9) / 10000 if fraccionadas else int(usd / precio + 1e-9)
        salida.append({"Monto $": usd, "Acciones": acciones})
    return salida


def reparto_mismo_riesgo(activos: list[dict]) -> np.ndarray | None:
    """La misma pérdida en cada uno si toca su Stop. `inversion`: lo que cuesta cada uno arriesgando lo mismo en todos (solo
    cuenta la proporción). None si falta la de alguno."""
    inversion = np.array([float(a.get("inversion") or 0.0) for a in activos])
    return inversion / inversion.sum() if (inversion > 0).all() else None


def reparto_simple(objetivo: str, activos: list[dict]) -> np.ndarray:
    if objetivo == "iguales":
        return np.full(len(activos), 1.0 / len(activos))
    w = reparto_mismo_riesgo(activos)
    if w is None:
        sin = ", ".join(a["ticker"] for a in activos if not float(a.get("inversion") or 0.0) > 0)
        raise ErrorOptimizar(f"Para arriesgar lo mismo en cada activo hace falta su Stop, y ahora no se puede calcular el de {sin}.")
    return w


def avisos_fuera(fuera: list[str], cierres: dict[str, pd.Series], pero: str = "no entran") -> list[str]:
    """Por qué no se puede medir cada uno: es muy nuevo o dejó de actualizarse."""
    parados = {t: max(s.index) for t in fuera if (s := _serie(cierres.get(t))) is not None}
    nuevos = [t for t in fuera if t not in parados]
    return [
        *([f"Sin histórico diario suficiente, {pero}: {', '.join(nuevos)}."] if nuevos else []),
        *([f"Sin cierres recientes, {pero}: {', '.join(f'{t} (el último, del {d})' for t, d in parados.items())}."] if parados else []),
    ]


def preparar(
    activos: list[dict], cierres: dict[str, pd.Series], periodo: str, pero: str = "no entran"
) -> tuple[list[dict], pd.DataFrame, list[str]]:
    """Activos que entran, sus rendimientos diarios y los avisos sobre los que no o el histórico que falta."""
    pedidos = [a["ticker"] for a in activos]
    activos, r = _rendimientos(activos, cierres, PERIODOS[periodo])
    fuera = avisos_fuera([t for t in pedidos if t not in r.columns], cierres, pero)
    if len(activos) < 2:
        raise ErrorOptimizar(" ".join(["Hacen falta al menos 2 activos con histórico diario para optimizar.", *fuera]))
    if len(r) < MIN_DIAS:
        raise ErrorOptimizar(f"Estos activos solo comparten {len(r)} días de histórico: hacen falta al menos {MIN_DIAS}.")
    avisos = fuera
    if len(r) < PERIODOS[periodo] * 0.9:
        avisos.append(f"Estos activos solo comparten {len(r)} días de histórico: se usan esos.")
    return activos, r, avisos


def _filas(activos: list[dict], w: np.ndarray, del_activo: dict[str, dict], dinero: list[dict] | None) -> list[dict]:
    """La tabla del reparto. Lo que no se puede medir de un activo sale vacío."""
    vacio = {"Aporte al riesgo": None, "Rend. anual": None, "Volatilidad": None}
    filas = [
        {
            "Ticker": a["ticker"],
            "Sector": a.get("sector") or SIN_SECTOR,
            "Veredicto": a.get("senal") or a["veredicto"],
            "Dirección": "Venta" if a["veredicto"] == "VENTA" else "Compra",
            "Peso óptimo": float(w[k]) * 100,
            **del_activo.get(a["ticker"], vacio),
            **(dinero[k] if dinero else {}),
        }
        for k, a in enumerate(activos)
    ]
    return sorted(filas, key=lambda f: -f["Peso óptimo"])


def _sin_cifras(objetivo: str, activos: list[dict], w: np.ndarray, dinero: list[dict] | None) -> dict:
    """Un reparto sencillo de activos que no comparten histórico: solo los pesos."""
    return {
        "filas": _filas(activos, w, {}, dinero),
        "comparacion": [{"Reparto": SIMPLES[objetivo]}],
        "prueba": None,
        "avisos": ["Estos activos no comparten histórico suficiente: el reparto vale, pero no se puede saber cómo habría ido."],
        "dias": 0,
        "desde": "",
        "hasta": "",
        "sin_margen": None,
        "meses": None,
    }


def optimizar(
    activos: list[dict],
    cierres: dict[str, pd.Series],
    *,
    objetivo: str = "sharpe",
    periodo: str = "1a",
    tasa_libre: float = 0.04,
    peso_min: float = 0.0,
    peso_max: float = 0.4,
    max_sector: float = 1.0,
    meta: float | None = None,
    confianza: float = 0.95,
    monto: float | None = None,
    fraccionadas: bool = False,
    opiniones: list[dict] | None = None,
    prima: float = 0.055,
) -> dict:
    """`activos`: ticker, veredicto (hacia dónde cuenta), senal (si su veredicto de verdad es otro), sector, precio e inversion (lo que propone hoy el portafolio, o None). Todo lo que es
    porcentaje entra en tanto por uno y sale en %."""
    bl, simple = objetivo == "black_litterman", objetivo in SIMPLES
    todos = activos
    # Los simples no miran el histórico: también reparten a uno recién salido a bolsa, aunque no se pueda medir.
    reparto = _redondear(reparto_simple(objetivo, todos)) if simple and len(todos) > 1 else None
    try:
        activos, r, avisos = preparar(activos, cierres, periodo, *(["entran en el reparto, pero no en las cifras"] if simple else []))
    except ErrorOptimizar:
        if reparto is None:
            raise
        return _sin_cifras(objetivo, todos, reparto, _dinero(todos, reparto, monto, fraccionadas) if monto and monto > 0 else None)

    lim = _Limites([a.get("sector") or SIN_SECTOR for a in activos], peso_min, peso_max, max_sector)
    m = _Muestra(r.to_numpy(), tasa_libre, confianza)
    if simple:
        w, aviso = reparto_simple(objetivo, activos), ""
    elif bl:
        validas, faltan = opiniones_validas(opiniones, list(r.columns))
        esperado = _rendimientos_bl(m, activos, validas, prima)
        w, aviso = _resolver(m.con_rendimientos(esperado), lim, "sharpe", None)
        if faltan:
            avisos.append(f"Estas opiniones no cuentan porque el activo no está en el portafolio: {', '.join(faltan)}.")
        opinados = {t for o in validas for t in (o["activo"], o.get("contra"))}
        if ventas := [a["ticker"] for a in activos if a["veredicto"] == "VENTA" and a["ticker"] not in opinados]:
            avisos.append(f"El modelo parte de que todo sube con el mercado, así que las ventas sin opinión salen perdiendo: {', '.join(ventas)}.")
        if not validas:
            aviso = "Sin opiniones, Black-Litterman no prefiere ningún activo: añade al menos una en «🧠 Tus opiniones»."
    else:
        w, aviso = _resolver(m, lim, objetivo, meta)
    w = _redondear(w)
    sin_margen = None if simple else lim.sin_margen(lim.punto(np.ones(len(activos))))
    avisos += [*([] if sin_margen or simple else lim.avisos), *([aviso] if aviso else [])]
    if bl and validas and float(m.con_rendimientos(esperado).sharpe(w[None, :])[0]) <= 0:
        avisos.append("Con tus opiniones ningún reparto superaría la tasa libre de riesgo: el resultado no sirve para elegir.")
    if objetivo in ("sharpe", "sortino") and float(m.sharpe(w[None, :])[0]) <= 0:
        avisos.append(
            "Con este histórico ningún reparto supera la tasa libre de riesgo, así que este ratio no sirve para elegir:"
            " prueba «Mínima volatilidad» o «Paridad de riesgo»."
        )

    iguales = reparto_simple("iguales", activos)
    mismo_riesgo = reparto_mismo_riesgo(activos)
    aporte = m.aporte_riesgo(w[None, :])[0]
    del_activo = {
        a["ticker"]: {
            "Aporte al riesgo": float(aporte[k]) * 100,
            **({"Rend. esperado": float(esperado[k]) * 100} if bl else {}),
            "Rend. anual": float(m.mu[k]) * 100,
            "Volatilidad": float(m.sigma[k]) * 100,
        }
        for k, a in enumerate(activos)
    }
    reparten, w_final = (todos, reparto) if simple else (activos, w)
    dinero = _dinero(reparten, w_final, monto, fraccionadas) if monto and monto > 0 else None
    filas = _filas(reparten, w_final, del_activo, dinero)
    comparacion = [{"Reparto": SIMPLES.get(objetivo, "⚖️ Óptimo"), **_medidas(m, w)}]
    for clave, pesos in (("mismo_riesgo", mismo_riesgo), ("iguales", iguales)):
        if pesos is not None and clave != objetivo:
            comparacion.append({"Reparto": SIMPLES[clave], **_medidas(m, pesos)})
    return {
        "filas": filas,
        "comparacion": comparacion,
        # Lo que opinas hoy no se puede probar con el pasado: ya sabes lo que pasó. Los simples no aprenden de él.
        "prueba": None if bl or simple else _prueba(r, lim, objetivo, meta, tasa_libre, confianza, iguales),
        "avisos": [*avisos, *_parecidos(r, w)],
        "dias": len(r),
        "desde": str(r.index[0]),
        "hasta": str(r.index[-1]),
        "sin_margen": sin_margen,
        "meses": meses_de(reparten, cierres, w_final),
    }


def _prueba(r: pd.DataFrame, lim: _Limites, objetivo: str, meta, tasa: float, confianza: float, iguales) -> dict | None:
    """Se optimiza con la primera parte del histórico y se mide en la última, que no se usó: así se habría portado de verdad."""
    corte = int(len(r) * _PARTE_PRUEBA)
    if corte < MIN_DIAS - 20 or len(r) - corte < 20:
        return None
    antes, despues = r.iloc[:corte].to_numpy(), r.iloc[corte:]
    w, _aviso = _resolver(_Muestra(antes, tasa, confianza), lim, objetivo, meta)
    m = _Muestra(despues.to_numpy(), tasa, confianza)

    def total(x: np.ndarray) -> dict:
        return {
            "rendimiento": float(m._curva(x[None, :])[-1, 0] - 1.0) * 100,
            "volatilidad": float(m.volatilidad(x[None, :])[0]) * 100,
            "caida": -float(m.caida(x[None, :])[0]) * 100,
        }

    return {"dias": len(despues), "desde": str(despues.index[0]), "optimo": total(w), "iguales": total(iguales)}
