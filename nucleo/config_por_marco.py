"""Esquema y normalización pura de ajustes propios por marco temporal.

Compartido por persistencia de configuración, motor en segundo plano y barra lateral.
Este módulo NO importa streamlit.
"""
from __future__ import annotations

import copy

from nucleo.presets_manager import SECCIONES_PRESET

# Secciones de evaluación: completas, por marco.
SECCIONES_EVALUACION = (
    "umbral",
    "combustible",
    "chasing_chop",
    "moduladores",
    "vela_espacio",
    "mtf",
    "ponderacion",
    "busqueda_1d",
    "desaceleracion",
    "confirmacion",
)
# De la gestión de riesgo, solo el stop y el R:R son por marco (capital, % de riesgo, exposición y
# límites de pérdida son tuyos, no del marco).
CLAVES_STOP = (
    "ratio_rr",
    "metodo_sl",
    "mult_atr_sl",
    "piso_sl_pct",
    "piso_sl_valor",
    "tipo_piso_sl",
    "sl_pct_fijo",
    "lookback_estructura_sl",
    "mult_rango_sl",
    "delta_sl_pct",
    "delta_sl_valor",
    "tipo_delta_sl",
)
SECCIONES_APLICAR = (*SECCIONES_EVALUACION, "riesgo")
CLAVES_POR_MARCO = frozenset(
    [c for sec in SECCIONES_EVALUACION for c in SECCIONES_PRESET[sec]["claves"]] + list(CLAVES_STOP)
)

CLAVE_CFG = "config_por_marco"
# Parámetros de evaluación de cada marco tal como los usa el motor ({marco: {"params", "estado_ui"}}):
# con ellos evalúa los marcos vigilados que no se están viendo.
CLAVE_EVAL = "eval_por_marco"

# Activos y tipo de señal de las notificaciones de cada marco (señales, desaceleración y divergencia).
# Las posiciones, los favoritos, los canales y el topic son comunes.
CLAVES_NTFY_MARCO = (
    "ntfy_alcance",
    "ntfy_tipo_senal",
    "ntfy_tickers_especificos",
    "ntfy_reglas_tickers",
    "ntfy_sectores",
    "ntfy_desac_alcance",
    "ntfy_desac_tipo",
    "ntfy_desac_tickers",
    "ntfy_desac_sectores",
    "ntfy_diverg_alcance",
    "ntfy_diverg_tipo",
    "ntfy_diverg_tickers",
    "ntfy_diverg_sectores",
    # Qué se avisa en cada marco vigilado: señales y/o movimientos fuertes (con su dirección y activos).
    "ntfy_alertar_senales",
    "ntfy_mov_activo",
    "ntfy_mov_direccion",
    "ntfy_mov_alcance",
    "ntfy_mov_tickers",
    "ntfy_mov_sectores",
)
CLAVE_NTFY = "ntfy_por_marco"


def normalizar(raw) -> dict:
    """{marco: {clave: valor}} solo con claves por marco (descarta lo que no lo sea)."""
    if not isinstance(raw, dict):
        return {}
    limpio: dict = {}
    for marco, valores in raw.items():
        if isinstance(valores, dict):
            limpio[str(marco)] = {k: copy.deepcopy(v) for k, v in valores.items() if k in CLAVES_POR_MARCO}
    return limpio


def es_clave_eval(clave: str) -> bool:
    """Parámetro de evaluación propio del marco: los por marco y sus valores derivados (p. ej. el umbral
    o los filtros «guardados» mientras su interruptor maestro está apagado)."""
    clave = str(clave)
    if clave in CLAVES_POR_MARCO or clave == "umbral_slider_guardado":
        return True
    return clave.endswith("_guardado") and clave[: -len("_guardado")] in CLAVES_POR_MARCO


def normalizar_eval(raw) -> dict:
    if not isinstance(raw, dict):
        return {}
    limpio: dict = {}
    for marco, ent in raw.items():
        if isinstance(ent, dict) and isinstance(ent.get("params"), dict):
            limpio[str(marco)] = {
                "params": {k: copy.deepcopy(v) for k, v in ent["params"].items() if es_clave_eval(k)},
                "estado_ui": dict(ent.get("estado_ui") or {}),
            }
    return limpio


def normalizar_ntfy(raw) -> dict:
    if not isinstance(raw, dict):
        return {}
    return {
        str(m): {k: copy.deepcopy(v) for k, v in ent.items() if k in CLAVES_NTFY_MARCO}
        for m, ent in raw.items()
        if isinstance(ent, dict)
    }


def _igual(a, b) -> bool:
    """Compara valores de la sesión y del archivo sin dar por distintos 2 y 2.0, o una tupla y una lista."""
    if isinstance(a, bool) or isinstance(b, bool):
        return bool(a) == bool(b) if isinstance(a, bool) and isinstance(b, bool) else a == b
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        return abs(float(a) - float(b)) < 1e-9
    if isinstance(a, (list, tuple)) and isinstance(b, (list, tuple)):
        return len(a) == len(b) and all(_igual(x, y) for x, y in zip(a, b))
    if isinstance(a, dict) and isinstance(b, dict):
        return set(a) == set(b) and all(_igual(a[k], b[k]) for k in a)
    return a == b
