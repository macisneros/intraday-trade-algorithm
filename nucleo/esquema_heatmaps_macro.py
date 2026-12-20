"""Constantes y normalizadores puros de marcos temporales, heatmaps y escenas macro.

Este módulo NO importa streamlit.
"""
from __future__ import annotations

import json


MARCOS_INTRADIA = ["5m", "15m", "1h"]
MARCOS_SWING = ["4h", "1D", "1W"]
OPCIONES_MARCO = MARCOS_INTRADIA + MARCOS_SWING
OPCIONES_FILTRO_FILAS = ["Todos los activos", "Solo favoritos", "Activos en específico"]
OPCIONES_ORDEN_HEATMAPS = (
    "Sin ordenamiento",
    "Mayor cantidad de métricas en verde",
    "Menor cantidad de métricas en verde",
    "Mayor cantidad de métricas en rojo",
    "Menor cantidad de métricas en rojo",
    "Mayor cantidad de métricas en gris",
    "Menor cantidad de métricas en gris",
)

ESTADOS_LONG_ALCISTA = {"LONG", "ALCISTA"}
ESTADOS_SHORT_BAJISTA = {"SHORT", "BAJISTA"}
ESTADOS_NEUTRAL = {"NEUTRAL"}
ESTADOS_VALIDOS_HM = {"LONG_ALCISTA", "SHORT_BAJISTA", "NEUTRAL"}
ORDEN_ESTADOS_HM = ("LONG_ALCISTA", "NEUTRAL", "SHORT_BAJISTA")
ETIQUETAS_ESTADOS_HM = {
    "LONG_ALCISTA": "LONG / ALCISTA",
    "NEUTRAL": "NEUTRAL",
    "SHORT_BAJISTA": "SHORT / BAJISTA",
}

CLAVES_FILTRO_ESTADOS_HM = (
    "hm_filtro_estados_activo",
    "hm_chk_long_alcista",
    "hm_chk_neutral",
    "hm_chk_short_bajista",
    "hm_subconjuntos_estados",
    "hm_orden_metricas",
)

ESCENAS_MACRO = {
    "Día normal": ("NORMAL", "NEUTRAL", False),
    "Mercado alcista": ("RIESGO_ON", "ALCISTA", False),
    "Mercado defensivo": ("RIESGO_OFF", "BAJISTA", False),
    "Pausa por noticia / dato": ("EVENTO_PROXIMO", "NEUTRAL", True),
    "Personalizado": (None, None, None),
}

ALIAS_ESCENAS_MACRO = {
    "Mercado alcista (a favor de compras)": "Mercado alcista",
    "Mercado defensivo / cautela": "Mercado defensivo",
}

ETIQUETAS_MODO_MACRO = {
    "NORMAL": "Normal",
    "RIESGO_ON": "Apetito de riesgo",
    "RIESGO_OFF": "Cautela / Defensivo",
    "EVENTO_PROXIMO": "Evento próximo",
}

ETIQUETAS_SESGO_MACRO = {
    "NEUTRAL": "Neutral",
    "ALCISTA": "Alcista",
    "BAJISTA": "Bajista",
}


def estilo_activo(marco: str) -> str:
    return "Swing Trading" if marco in MARCOS_SWING else "Day Trading"


def escena_desde_cfg(cfg: dict) -> str:
    escena_guardada = str(cfg.get("escena_macro", "")).strip()
    escena_guardada = ALIAS_ESCENAS_MACRO.get(escena_guardada, escena_guardada)
    if escena_guardada in ESCENAS_MACRO:
        return escena_guardada

    modo = str(cfg.get("modo_macro", "NORMAL")).upper()
    sesgo = str(cfg.get("sesgo_macro", "NEUTRAL")).upper()
    bloqueo = bool(cfg.get("bloquear_evento_macro", False))

    if modo == "NORMAL" and sesgo == "NEUTRAL" and not bloqueo:
        return "Día normal"
    if modo == "RIESGO_ON" and sesgo == "ALCISTA" and not bloqueo:
        return "Mercado alcista"
    if modo == "RIESGO_OFF" and sesgo == "BAJISTA" and not bloqueo:
        return "Mercado defensivo"
    if modo == "EVENTO_PROXIMO" and bloqueo:
        return "Pausa por noticia / dato"
    return "Personalizado"


def normalizar_subconjunto_estados(
    long_alcista: bool = False,
    neutral: bool = False,
    short_bajista: bool = False,
) -> list[str]:
    """Devuelve el subconjunto ordenado de estados marcados."""
    estados: list[str] = []
    if long_alcista:
        estados.append("LONG_ALCISTA")
    if neutral:
        estados.append("NEUTRAL")
    if short_bajista:
        estados.append("SHORT_BAJISTA")
    return estados


def normalizar_subconjuntos_hm(raw_subconjuntos) -> list[list[str]]:
    """Normaliza una lista de subconjuntos evitando duplicados exactos y respetando el orden canónico."""
    datos = raw_subconjuntos
    if isinstance(datos, str) and datos.strip():
        try:
            datos = json.loads(datos.strip())
        except Exception:
            datos = []

    if not isinstance(datos, (list, tuple)):
        return []

    resultado: list[list[str]] = []
    vistos: set[tuple[str, ...]] = set()

    for item in datos:
        if isinstance(item, dict):
            candidatos = [
                k
                for k, v in item.items()
                if str(k).strip().upper() in ESTADOS_VALIDOS_HM and bool(v)
            ]
        elif isinstance(item, (list, tuple, set)):
            candidatos = [str(x).strip().upper() for x in item if str(x).strip()]
        else:
            candidatos = []

        set_est = {c for c in candidatos if c in ESTADOS_VALIDOS_HM}
        if not set_est:
            continue

        ordenado = [est for est in ORDEN_ESTADOS_HM if est in set_est]
        clave = tuple(ordenado)
        if clave not in vistos:
            vistos.add(clave)
            resultado.append(ordenado)

    return resultado


def formatear_subconjunto_estados(estados: list[str] | set[str] | tuple[str, ...]) -> str:
    set_est = {str(e).strip().upper() for e in (estados or []) if str(e).strip()}
    partes = [
        ETIQUETAS_ESTADOS_HM[est]
        for est in ORDEN_ESTADOS_HM
        if est in set_est
    ]
    return " + ".join(partes)
