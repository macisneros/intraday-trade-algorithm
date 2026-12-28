"""Análisis del portafolio a la vista: 📊 comparar métodos, 🔍 radiografía del riesgo, 🔄 qué activo añadir o quitar,
🧪 prueba histórica contra el SPY y 🏦 Altman Z.

Todos reciben los activos y lo elegido en ⚖️ Optimizar. Solo informan: no guardan ajustes ni abren posiciones. Se usan los
cierres diarios publicados por el motor; la prueba histórica pide además a Yahoo 5 años de esos activos (una vez al día,
`nucleo/historico_largo.py`) y el Altman Z, sus balances (una vez por semana, `nucleo/solvencia.py`).
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

import pandas as pd
from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

import config
from api.lectura_segura import leer_con_reintento, leer_paquete_datos_vivo_seguro
from api.rutas.ajustes import _exigir_origen_local
from api.rutas.radar import _unir_marcos
from api.seguridad import sanear_json
from nucleo import analisis_portafolio, historico_largo, motor_estado, optimizar_portafolio, pares, prueba_historica, sesion_bolsa, solvencia

router = APIRouter(prefix="/api/portafolio", tags=["portafolio"])
MERCADO = analisis_portafolio.MERCADO
MAX_ACTIVOS = 100


class ActivoOptimizar(BaseModel):
    ticker: str = Field(..., min_length=1, max_length=20)
    # Hacia dónde cuenta. `senal` es su veredicto de verdad, si no es ese.
    veredicto: Literal["COMPRA", "VENTA"]
    senal: str = Field("", max_length=60)
    sector: str = Field("", max_length=60)
    precio: float | None = None
    inversion: float | None = None


class Opinion(BaseModel):
    """🧠 «activo rendirá rendimiento % al año» o, con `contra`, «rendirá tanto más que contra»."""

    activo: str = Field(..., min_length=1, max_length=20)
    contra: str = Field("", max_length=20)
    rendimiento: float = Field(..., ge=-100, le=500)
    confianza: float = Field(50.0, ge=1, le=100)


class OptimizarBody(BaseModel):
    """⚖️ Los porcentajes van en % (40 = 40 %)."""

    activos: list[ActivoOptimizar] = Field(..., max_length=5000)
    objetivo: Literal[optimizar_portafolio.TODOS] = "sharpe"
    periodo: Literal["6m", "1a", "2a"] = "1a"
    tasa_libre: float = Field(4.0, ge=0, le=50)
    peso_min: float = Field(0.0, ge=0, le=100)
    peso_max: float = Field(40.0, ge=1, le=100)
    max_sector: float = Field(100.0, ge=1, le=100)
    volatilidad_max: float = Field(15.0, ge=1, le=200)
    rendimiento_min: float = Field(15.0, ge=0, le=500)
    confianza: Literal[90, 95, 99] = 95
    monto: float | None = Field(None, ge=0, le=1e9)
    opiniones: list[Opinion] = Field(default_factory=list, max_length=50)
    prima_mercado: float = Field(5.5, ge=0, le=50)

    def metas(self) -> dict[str, float]:
        return {"max_rendimiento": self.volatilidad_max / 100, "min_vol_rendimiento": self.rendimiento_min / 100}

    def limites(self) -> dict:
        return {
            "periodo": self.periodo,
            "tasa_libre": self.tasa_libre / 100,
            "peso_min": self.peso_min / 100,
            "peso_max": self.peso_max / 100,
            "max_sector": self.max_sector / 100,
            "confianza": self.confianza / 100,
        }

    def comunes(self) -> dict:
        opiniones = [
            {"activo": o.activo.upper(), "contra": o.contra.upper(), "rendimiento": o.rendimiento / 100, "confianza": o.confianza / 100}
            for o in self.opiniones
        ]
        return {**self.limites(), "opiniones": opiniones, "prima": self.prima_mercado / 100}


def _leido_en(paquete: dict) -> float | None:
    """Cuándo se descargaron las velas diarias publicadas (van en bloques de media hora, aparte de las de 5m)."""
    if paquete.get("bloque_diario"):
        return float(paquete["bloque_diario"]) * max(60, int(getattr(config, "TTL_HISTORICO_DIARIO_SEG", 1800)))
    return paquete.get("descargado_en")


def _dias_de_bolsa(s: pd.Series) -> pd.Series:
    """Los cierres de una cripto sin los del fin de semana: así un año tiene los mismos días que en las acciones."""
    return s[[pd.Timestamp(d).weekday() < 5 for d in s.index]]


def cierres_diarios(datos_mtf: dict, tickers, paquete: dict) -> dict[str, pd.Series]:
    """Cierres diarios publicados, sin el de hoy hasta que cierra la bolsa: a medias, el reparto dependería de la hora."""
    leido, series = _leido_en(paquete), {}
    for t in tickers:
        df = (datos_mtf.get(t) or {}).get("1D")
        if isinstance(df, pd.DataFrame) and "Close" in df.columns and len(df):
            dia = pd.Timestamp(df.index[-1])
            if cls := pares.clase(t):
                a_medias = leido and pd.Timestamp(leido, unit="s", tz="UTC") < pares.sesion_dia(dia, cls)[1]
            else:
                a_medias = leido and sesion_bolsa.dia_sin_cerrar(dia.date(), leido)
            s = df["Close"].iloc[:-1] if a_medias else df["Close"]
            series[t] = _dias_de_bolsa(s) if cls else s
    return {t: s for t, s in series.items() if len(s)}


@dataclass
class Contexto:
    params: dict
    activos: list[dict]
    datos_mtf: dict
    en_replay: bool
    paquete: dict

    def cierres(self, tickers=None) -> dict[str, pd.Series]:
        """Cierres diarios publicados (en Replay, solo lo que ya había pasado)."""
        tickers = [a["ticker"] for a in self.activos] if tickers is None else tickers
        return cierres_diarios(self.datos_mtf, tickers, self.paquete)

    def cierres_largos(self, tickers: list[str]) -> tuple[dict[str, pd.Series], list[str]]:
        """Los de 5 años; los que no se consigan, con los publicados (y sus nombres)."""
        publicados = self.cierres(tickers)
        largos = historico_largo.cierres(tickers)
        if self.en_replay:
            # El instante del Replay es el último día publicado que ya había pasado.
            hasta = max((pd.Timestamp(s.index[-1]).date() for s in publicados.values()), default=None)
            largos = {t: s[[hasta is not None and d <= hasta for d in s.index]] for t, s in largos.items()}
        largos = {t: _dias_de_bolsa(s) if pares.clase(t) else s for t, s in largos.items() if len(s)}
        return {**publicados, **largos}, [t for t in tickers if t not in largos]

    def mercado(self) -> pd.Series | None:
        publicado = self.cierres([MERCADO]).get(MERCADO)
        return publicado if publicado is not None else self.cierres_largos([MERCADO])[0].get(MERCADO)


def preparar_analisis(cuerpo: OptimizarBody) -> Contexto:
    from api.rutas.replay import aplicar_replay_a_datos

    if cuerpo.peso_min > cuerpo.peso_max:
        raise HTTPException(status_code=422, detail="El peso mínimo por activo no puede ser mayor que el máximo.")
    if len(cuerpo.activos) > MAX_ACTIVOS:
        raise HTTPException(
            status_code=422,
            detail=f"Hay {len(cuerpo.activos)} activos y como mucho se pueden repartir {MAX_ACTIVOS} a la vez: deja entrar menos de cada sector.",
        )
    foto = leer_con_reintento(motor_estado.leer_foto_config, por_defecto=None)
    params = dict((foto if isinstance(foto, dict) else {}).get("params") or {})
    _, paquete = leer_paquete_datos_vivo_seguro()
    if not isinstance(paquete, dict):
        raise HTTPException(status_code=422, detail="El motor aún no ha publicado velas.")
    # Siempre en el mismo orden: con otro (el Radar ordenado de otra forma) los mismos activos podían dar otro reparto.
    porticker = {a.ticker.upper(): {**a.model_dump(), "ticker": a.ticker.upper()} for a in cuerpo.activos}
    activos = [porticker[t] for t in sorted(porticker)]
    datos_mtf = _unir_marcos(paquete.get("tickers"), paquete.get("intra") or {}, paquete.get("diario") or {})
    # En Replay, solo lo que ya había pasado en ese momento.
    datos_mtf, en_replay = aplicar_replay_a_datos(datos_mtf, str(params.get("marco", "5m")))[:2]
    return Contexto(params, activos, datos_mtf, bool(en_replay), paquete)


def _calcular(f, *args, **kw) -> dict:
    try:
        return sanear_json(f(*args, **kw))
    except optimizar_portafolio.ErrorOptimizar as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.post("/comparar")
def comparar(cuerpo: OptimizarBody, request: Request) -> dict:
    """📊 Todos los métodos con los mismos activos y límites, y la frontera eficiente."""
    _exigir_origen_local(request)
    ctx = preparar_analisis(cuerpo)
    return _calcular(analisis_portafolio.comparar, ctx.activos, ctx.cierres(), metas=cuerpo.metas(), **cuerpo.comunes())


@router.post("/radiografia")
def radiografia(cuerpo: OptimizarBody, request: Request) -> dict:
    """🔍 Beta, activos que se mueven igual y cuánto riesgo quita combinarlos."""
    _exigir_origen_local(request)
    ctx = preparar_analisis(cuerpo)
    return _calcular(
        analisis_portafolio.radiografia,
        ctx.activos,
        ctx.cierres(),
        ctx.mercado(),
        objetivo=cuerpo.objetivo,
        meta=cuerpo.metas().get(cuerpo.objetivo),
        **cuerpo.comunes(),
    )


class CandidatosBody(OptimizarBody):
    # Hacia dónde contaría el activo nuevo.
    hacia: Literal["COMPRA", "VENTA"] = "COMPRA"


@router.post("/candidatos")
def candidatos(cuerpo: CandidatosBody, request: Request) -> dict:
    """🔄 Qué cambiaría al poner cada activo del Radar que no está en el portafolio, y cuáles de dentro convendría quitar."""
    from nucleo import riesgo_correlacionado

    _exigir_origen_local(request)
    ctx = preparar_analisis(cuerpo)
    dentro = {a["ticker"] for a in ctx.activos}
    tickers = [t for t in dict.fromkeys(str(x).strip().upper() for x in ctx.params.get("tickers") or []) if t and t not in dentro]
    sectores = riesgo_correlacionado.sectores_conocidos(tickers)
    otros = [{"ticker": t, "veredicto": cuerpo.hacia, "sector": sectores.get(t, "")} for t in tickers]
    return _calcular(
        analisis_portafolio.candidatos,
        ctx.activos,
        otros,
        ctx.cierres([*dentro, *tickers]),
        periodo=cuerpo.periodo,
        tasa_libre=cuerpo.tasa_libre / 100,
    )


class PruebaBody(OptimizarBody):
    cada: Literal["mes", "trimestre"] = "trimestre"
    # Comisiones y diferencia de precio, en % de lo que se compra o vende.
    coste: float = Field(0.05, ge=0, le=5)


@router.post("/prueba")
def prueba(cuerpo: PruebaBody, request: Request) -> dict:
    """🧪 Qué habría pasado siguiendo el optimizador, contra el SPY y contra pesos iguales."""
    _exigir_origen_local(request)
    ctx = preparar_analisis(cuerpo)
    if cuerpo.objetivo == "black_litterman" or cuerpo.objetivo in optimizar_portafolio.SIMPLES:
        series, cortos = {}, []  # no se va a poder: que lo diga sin bajar nada
    else:
        series, cortos = ctx.cierres_largos(list(dict.fromkeys([*(a["ticker"] for a in ctx.activos), MERCADO])))
    r = _calcular(
        prueba_historica.probar,
        ctx.activos,
        series,
        series.get(MERCADO),
        objetivo=cuerpo.objetivo,
        meta=cuerpo.metas().get(cuerpo.objetivo),
        cada=cuerpo.cada,
        coste=cuerpo.coste / 100,
        **cuerpo.limites(),
    )
    if cortos:
        r["avisos"].append(f"Yahoo no dio ahora los 5 años de {', '.join(cortos)}: se usaron los 2 que ya tiene la app.")
    return r


@router.post("/solvencia")
def obtener_solvencia(cuerpo: OptimizarBody, request: Request) -> dict:
    """🏦 Altman Z de cada empresa. En Replay no: el balance es el de ahora, no el de entonces."""
    _exigir_origen_local(request)
    ctx = preparar_analisis(cuerpo)
    if ctx.en_replay:
        return {"solvencia": {}}
    return {"solvencia": solvencia.solvencia(a["ticker"] for a in ctx.activos)}
