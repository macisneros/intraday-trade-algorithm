"""Con qué criterio entran los activos en Portafolio cuando un sector tiene más que «Máx. por sector».

Cada criterio pone una nota y solo se comparan activos del mismo sector; con varios, gana el mejor puesto medio. Los que no la tienen van detrás; si no la tiene
ninguno del sector (el Altman Z no sirve para bancos) o empatan, decide el parecido con el resto del portafolio. La señal
de hoy no cuenta: cambia en horas y un portafolio es para semanas o meses.

Los de precio usan los cierres diarios publicados, sin el último día, que puede ir a medias: la selección cambia como mucho
una vez al día. Los de empresa se piden a Yahoo solo si se eligen (`solvencia.py`, `fundamentales.py`).
"""
from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass
from typing import Callable

import numpy as np
import pandas as pd

POR_DEFECTO = "parecidos"
TASA_LIBRE = 0.04
_ANO, _MES = 252, 21
# Con menos cierres en común sería puro azar. Sin casi un año, tendencia, Sharpe y caída no se pueden comparar con las demás.
_MIN_DIAS, _MIN_ANO = 60, 240


@dataclass(frozen=True)
class Criterio:
    columna: str
    gana: str  # «Ya hay 2 de Tecnología …»
    menor_mejor: bool = False
    de_yahoo: bool = False


CRITERIOS = {
    "parecidos": Criterio("Parecido al resto", "que se mueven menos como el resto", menor_mejor=True),
    "volatilidad": Criterio("Volatilidad", "con menos volatilidad", menor_mejor=True),
    # Correlación y volatilidad a la vez: 1 = tanto como la media del portafolio.
    "conjunto": Criterio("Riesgo que añade", "que añaden menos riesgo al conjunto", menor_mejor=True),
    "tendencia": Criterio("Tendencia", "con mejor tendencia"),
    "sharpe": Criterio("Sharpe", "con mejor Sharpe"),
    "caida": Criterio("Caída máx.", "con menor caída"),
    "solvencia": Criterio("Altman Z", "con mejor Altman Z", de_yahoo=True),
    "per": Criterio("PER", "con menor PER", menor_mejor=True, de_yahoo=True),
    "dividendo": Criterio("Dividendo", "con más dividendo", de_yahoo=True),
    "tamano": Criterio("Valor en bolsa", "con más valor en bolsa", de_yahoo=True),
    "roe": Criterio("ROE", "con mejor ROE", de_yahoo=True),
    "crecimiento": Criterio("Crecimiento", "con más crecimiento", de_yahoo=True),
}
# Dependen de quién más esté en el portafolio.
_DEL_CONJUNTO = ("parecidos", "conjunto")
PUESTO = "Puesto medio"
COLUMNAS = (PUESTO, *(c.columna for c in CRITERIOS.values()))
MAX_CRITERIOS = 3


def leer(texto: str) -> tuple[str, ...]:
    """«per,crecimiento» → ("per", "crecimiento"); vacío, ninguno. ValueError si alguno no existe o son demasiados."""
    claves = tuple(dict.fromkeys(k.strip() for k in str(texto).split(",") if k.strip()))
    mal = [k for k in claves if k not in CRITERIOS]
    if mal:
        raise ValueError(f"Criterio no válido: {', '.join(mal)}")
    if len(claves) > MAX_CRITERIOS:
        raise ValueError(f"Como mucho {MAX_CRITERIOS} criterios")
    return claves


def rendimientos(candidatos: list[dict], cierres: dict[str, pd.Series]) -> pd.DataFrame:
    """Rendimientos diarios de cada uno, sin el último día; los de una venta, al revés."""
    series = {}
    for c in candidatos:
        s = cierres.get(c["Ticker"])
        if s is None:
            continue
        s = pd.to_numeric(s, errors="coerce")
        s = s[np.isfinite(s) & (s > 0)]
        s.index = [pd.Timestamp(t).date() for t in s.index]
        s = s[~s.index.duplicated(keep="last")].sort_index().pct_change()
        series[c["Ticker"]] = -s if c["Dirección"] == "Venta" else s
    r = pd.DataFrame(series).sort_index().iloc[:-1]
    # El último año de cada uno con sus propios días: una cripto cotiza también en fin de semana y no debe acortar a las acciones.
    return pd.DataFrame({t: r[t].dropna().tail(_ANO) for t in r}).sort_index()


def _de_precio(criterio: str, r: pd.Series) -> float | None:
    r = r.dropna()
    if len(r) < (_MIN_DIAS if criterio == "volatilidad" else _MIN_ANO):
        return None
    if criterio == "tendencia":
        return float((1 + r.iloc[:-_MES]).prod() - 1) * 100
    vol = float(r.std()) * np.sqrt(_ANO)
    if criterio == "volatilidad":
        return vol * 100
    if criterio == "sharpe":
        return (float(r.mean()) * _ANO - TASA_LIBRE) / vol if vol > 0 else None
    curva = np.append(1.0, (1 + r).cumprod())
    return float((curva / np.maximum.accumulate(curva)).min() - 1) * 100


def valores(criterio: str, r: pd.DataFrame, tickers: list[str]) -> dict[str, float | None]:
    """El dato de cada activo, como se enseña. Los `_DEL_CONJUNTO` no salen aquí: dependen de quién se quede."""
    if criterio in _DEL_CONJUNTO:
        return {}
    if criterio == "solvencia":
        from nucleo import solvencia

        return {t: d.get("z") for t, d in solvencia.solvencia(tickers).items()}
    if CRITERIOS[criterio].de_yahoo:
        from nucleo import fundamentales

        datos = {t: d.get(criterio) for t, d in fundamentales.fundamentales(tickers).items()}
        # El valor en bolsa, en miles de millones de dólares.
        return {t: v / 1e9 if v else None for t, v in datos.items()} if criterio == "tamano" else datos
    return {t: _de_precio(criterio, r[t]) if t in r else None for t in tickers}


def _medidor(r: pd.DataFrame, criterio: str) -> tuple[dict[str, int], Callable[[str, list[str]], float | None]]:
    """Los que tienen histórico y `medida(tk, otros)`: lo que pone `tk` junto a esos, su correlación media con ellos o, en
    «conjunto», lo que suma a la varianza de todos."""
    matriz = (r.cov if criterio == "conjunto" else r.corr)(min_periods=_MIN_DIAS).to_numpy()
    sitio = {t: k for k, t in enumerate(r.columns) if r[t].count() >= _MIN_DIAS}

    def medida(tk: str, otros: list[str]) -> float | None:
        if tk not in sitio:
            return None
        con = matriz[sitio[tk], [sitio[t] for t in otros if t != tk and t in sitio]]
        con = con[np.isfinite(con)]
        if criterio == "conjunto":
            return float(2 * con.sum() + matriz[sitio[tk], sitio[tk]])
        return float(con.mean()) if len(con) else 0.0

    return sitio, medida


def _en_su_escala(criterio: str, datos: dict[str, float | None], entran: list[str]) -> dict[str, float | None]:
    """En «conjunto», 1 = lo que pone de media un activo del portafolio."""
    if criterio != "conjunto":
        return datos
    media = np.mean([datos[t] for t in entran if datos[t] is not None] or [0.0])
    return {t: float(v / media) if v is not None and media > 0 else None for t, v in datos.items()}


def _lo_que_ponen(sector: dict[str, str], entran: list[str], medida) -> dict[str, float | None]:
    """Lo que pone cada uno: los de dentro, con los demás de dentro; los de fuera, en el sitio del peor de su sector."""
    salida = {t: medida(t, entran) for t in entran}
    for tk in (t for t in sector if t not in entran):
        peor = max(((salida[t], t) for t in entran if sector[t] == sector[tk] and salida[t] is not None), default=(None, None))[1]
        salida[tk] = medida(tk, [t for t in entran if t != peor])
    return salida


def _afinar(candidatos: list[dict], entran: list[str], medida, margen) -> dict[str, float | None]:
    """Cambia (en `entran`) un activo por otro de su sector mientras el otro ponga menos en su mismo sitio, y devuelve lo que
    pone cada uno: los de fuera, en el sitio del peor de su sector. Así el dato que se ve explica quién entró. Un casi empate
    (`margen`) no cambia nada: si no, la selección iría y vendría de un día a otro."""
    sector = {x["Ticker"]: x["Sector"] for x in candidatos}

    def puesto(tk: str) -> tuple[float, str] | None:
        """Lo que pone el peor de su sector y quién es."""
        rivales = [(m, t) for t in entran if sector[t] == sector[tk] and (m := medida(t, entran)) is not None]
        return max(rivales, default=None)

    # Cada cambio baja el total, así que acaba; el tope es solo por prudencia.
    for _ in range(10 * len(candidatos)):
        cambio = None
        for tk in (t for t in sector if t not in entran):
            peor = puesto(tk)
            suya = medida(tk, [t for t in entran if t != peor[1]]) if peor else None
            if suya is not None and suya < peor[0] - margen(peor[0]):
                cambio = (peor[1], tk)
                break
        if cambio is None:
            break
        entran[entran.index(cambio[0])] = cambio[1]
    return _lo_que_ponen(sector, entran, medida)


def _cupos(maximo: int | dict[str, int]) -> dict[str, int]:
    """Cuántos caben en cada sector: los mismos en todos o los que diga el diccionario."""
    return maximo if isinstance(maximo, dict) else defaultdict(lambda: maximo)


def elegir(candidatos: list[dict], cierres: dict[str, pd.Series], maximo: int | dict[str, int], criterio: str) -> tuple[dict[str, float | None], dict[str, str]]:
    """(dato de cada activo, motivo de los que no entran). A igualdad de todo, se queda el que va antes en el Radar."""
    c, cupo = CRITERIOS[criterio], _cupos(maximo)
    tickers = [x["Ticker"] for x in candidatos]
    r = rendimientos(candidatos, cierres)
    datos = {t: v for t, v in valores(criterio, r, tickers).items() if v is not None and np.isfinite(v)}
    sitio, medida = _medidor(r, criterio)

    # Se va quitando, de los sectores que se pasan, el peor: primero los que no tienen dato.
    quedan = list(candidatos)
    while True:
        cuantos = Counter(x["Sector"] for x in quedan)
        sobran = [(k, x["Ticker"]) for k, x in enumerate(quedan) if cuantos[x["Sector"]] > cupo[x["Sector"]]]
        if not sobran:
            break
        dentro = [x["Ticker"] for x in quedan]

        def lo_malo(x: tuple[int, str]) -> tuple:
            k, tk = x
            v = datos.get(tk)
            p = medida(tk, dentro)
            nota = 0.0 if v is None else v if c.menor_mejor else -v
            return v is None, nota, np.inf if p is None else p, k

        quedan.pop(max(sobran, key=lo_malo)[0])
    entran = [x["Ticker"] for x in quedan]

    propias: dict[str, float | None] = {}
    if criterio in _DEL_CONJUNTO:
        propias = _afinar(candidatos, entran, medida, lambda v: 0.02 * abs(v) + 1e-12 if criterio == "conjunto" else 0.02)
        propias = _en_su_escala(criterio, propias, entran)
        quedan = [x for x in candidatos if x["Ticker"] in entran]

    motivos = {}
    for x in candidatos:
        tk, sector = x["Ticker"], x["Sector"]
        if tk in entran:
            continue
        rivales = [datos[y["Ticker"]] for y in quedan if y["Sector"] == sector and y["Ticker"] in datos]
        ya = f"Ya hay {cupo[sector]} de {sector}"
        varios = cupo[sector] > 1
        if criterio == "conjunto":
            mejores = "que añaden menos riesgo al conjunto" if varios else "que añade menos riesgo al conjunto"
        else:
            mejores = "que se mueven menos como el resto" if varios else "que se mueve menos como el resto"
        if tk in datos and datos[tk] in rivales:
            motivos[tk] = f"{ya} con el mismo dato ({c.columna}) y {mejores}"
        elif tk in datos:
            motivos[tk] = f"{ya} {c.gana}"
        elif rivales:
            motivos[tk] = f"{ya} y de este no hay dato ({c.columna})"
        elif tk not in sitio:
            motivos[tk] = f"{ya} y le falta histórico para compararlo"
        elif criterio in _DEL_CONJUNTO:
            motivos[tk] = f"{ya} {mejores}"
        else:
            motivos[tk] = f"{ya} {mejores}: en este sector no hay dato ({c.columna})"
    return {t: propias.get(t) if criterio in _DEL_CONJUNTO else datos.get(t) for t in tickers}, motivos


def elegir_por(
    candidatos: list[dict], cierres: dict[str, pd.Series], maximo: int | dict[str, int], criterios: tuple[str, ...]
) -> tuple[dict[str, dict[str, float | None]], dict[str, str]]:
    """({columna: {activo: dato}}, motivo de los que no entran). Con varios criterios se ordena cada sector por cada uno y entran
    los de mejor puesto medio (1 = el mejor): así cuentan lo mismo aunque uno vaya en % y otro en veces."""
    if len(criterios) == 1:
        datos, motivos = elegir(candidatos, cierres, maximo, criterios[0])
        return {CRITERIOS[criterios[0]].columna: datos}, motivos

    tickers = [x["Ticker"] for x in candidatos]
    cupo = _cupos(maximo)
    sector = {x["Ticker"]: x["Sector"] for x in candidatos}
    del_sector: dict[str, list[str]] = {}
    for t in tickers:
        del_sector.setdefault(sector[t], []).append(t)
    r = rendimientos(candidatos, cierres)
    sitio, parecido = _medidor(r, "parecidos")
    medidas = {k: _medidor(r, k)[1] for k in criterios if k in _DEL_CONJUNTO}
    notas = {}
    for k in criterios:
        if k not in medidas:
            d = valores(k, r, tickers)
            notas[k] = {t: v if (v := d.get(t)) is not None and np.isfinite(v) else None for t in tickers}

    def puestos_medios() -> dict[str, float | None]:
        salida: dict[str, float | None] = {}
        for tks in del_sector.values():
            suyos = []
            for k in criterios:
                s = pd.Series({t: notas[k][t] for t in tks}, dtype=float)
                if s.notna().any():  # si no lo tiene ninguno del sector, ese criterio no cuenta en él
                    suyos.append(s.rank(ascending=CRITERIOS[k].menor_mejor).fillna(len(tks)))
            media = sum(suyos) / len(suyos) if suyos else None
            salida.update({t: None if media is None else round(float(media[t]), 6) for t in tks})
        return salida

    # El parecido y el riesgo en conjunto dependen de quién entre: se repite hasta que la selección no cambia.
    entran = list(tickers)
    for _ in range(10):
        for k, medida in medidas.items():
            notas[k] = _en_su_escala(k, _lo_que_ponen(sector, entran, medida), entran)
        puesto = puestos_medios()

        def orden(t: str) -> tuple:
            p = parecido(t, entran)
            return puesto[t] or 0.0, t not in entran, np.inf if p is None else p, tickers.index(t)

        nuevos = {t for s, tks in del_sector.items() for t in sorted(tks, key=orden)[: cupo[s]]}
        if nuevos == set(entran):
            break
        entran = [t for t in tickers if t in nuevos]

    motivos = {}
    for t in tickers:
        if t in entran:
            continue
        ya = f"Ya hay {cupo[sector[t]]} de {sector[t]}"
        menos = "que se mueven menos como el resto" if cupo[sector[t]] > 1 else "que se mueve menos como el resto"
        if puesto[t] is None:
            motivos[t] = f"{ya} {menos}: en este sector no hay datos" if t in sitio else f"{ya} y le falta histórico para compararlo"
        elif puesto[t] in {puesto[x] for x in entran if sector[x] == sector[t]}:
            motivos[t] = f"{ya} con el mismo puesto medio y {menos}"
        else:
            motivos[t] = f"{ya} con mejor puesto medio"
    return {PUESTO: puesto, **{CRITERIOS[k].columna: notas[k] for k in criterios}}, motivos
