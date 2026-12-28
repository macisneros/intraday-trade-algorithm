from __future__ import annotations

from collections.abc import Mapping
from typing import Any
import numpy as np
import pandas as pd

from nucleo import pares
from stop_loss_calculator import (
    calcular_ejecucion_trade,
    es_veredicto_accionable,
    normalizar_metodo_sl,
)


# Antes se leían primero los controles de la interfaz Streamlit (session_state). Ya no hay interfaz
# Streamlit: los valores salen siempre de `params` (la configuración guardada), como en la API y el motor.
_SESION_UI: Mapping[str, Any] = {}


def _es_mapeo(obj: Any) -> bool:
    return isinstance(obj, Mapping)


def _a_float_valido(raw: Any) -> float | None:
    if raw is None:
        return None
    try:
        val = float(raw)
        if not np.isnan(val) and not np.isinf(val):
            return val
    except (TypeError, ValueError):
        return None
    return None


def _leer_numero(
    params: dict[str, Any] | None,
    session_keys: list[str],
    mem_key: str,
    cfg_key: str,
    default: float,
) -> float:
    """Lee el valor numérico priorizando los controles activos en session_state, luego params y cfg."""
    ss = _SESION_UI
    if _es_mapeo(ss):
        for s_key in session_keys:
            if s_key in ss and ss[s_key] is not None:
                val = _a_float_valido(ss[s_key])
                if val is not None:
                    return val

    if isinstance(params, dict) and cfg_key in params and params[cfg_key] is not None:
        val = _a_float_valido(params[cfg_key])
        if val is not None:
            return val

    if _es_mapeo(ss) and mem_key in ss and ss[mem_key] is not None:
        val = _a_float_valido(ss[mem_key])
        if val is not None:
            return val

    cfg = ss.get("cfg_inicial", {}) if _es_mapeo(ss) else {}
    if isinstance(cfg, Mapping) and cfg_key in cfg and cfg[cfg_key] is not None:
        val = _a_float_valido(cfg[cfg_key])
        if val is not None:
            return val

    return float(default)


def _leer_riesgo_pct_decimal(params: dict[str, Any] | None, default: float = 0.005) -> float:
    """Lee riesgo_pct sin ambigüedad entre escala UI (%) [0.1..15.0] y escala decimal [0.001..0.15]."""
    ss = _SESION_UI
    if _es_mapeo(ss):
        if "slider_riesgo_pct" in ss and ss["slider_riesgo_pct"] is not None:
            val_ui = _a_float_valido(ss["slider_riesgo_pct"])
            if val_ui is not None:
                return max(0.0, val_ui / 100.0)

    if isinstance(params, dict):
        if "riesgo_pct_ui" in params and params["riesgo_pct_ui"] is not None:
            val_ui = _a_float_valido(params["riesgo_pct_ui"])
            if val_ui is not None:
                return max(0.0, val_ui / 100.0)
        if "riesgo_pct" in params and params["riesgo_pct"] is not None:
            val_dec = _a_float_valido(params["riesgo_pct"])
            if val_dec is not None:
                return max(0.0, val_dec / 100.0 if val_dec > 1.0 else val_dec)

    if _es_mapeo(ss):
        cfg = ss.get("cfg_inicial", {})
        if isinstance(cfg, Mapping) and "riesgo_pct" in cfg and cfg["riesgo_pct"] is not None:
            val_cfg = _a_float_valido(cfg["riesgo_pct"])
            if val_cfg is not None:
                # cfg almacena porcentaje UI [0.1..15.0]; solo valores legados < 0.1 son decimales
                return max(0.0, val_cfg if val_cfg < 0.1 else val_cfg / 100.0)

    return float(default)


def _leer_texto(
    params: dict[str, Any] | None,
    session_keys: list[str],
    mem_key: str,
    cfg_key: str,
    default: str,
) -> str:
    ss = _SESION_UI
    if _es_mapeo(ss):
        for s_key in session_keys:
            if s_key in ss and ss[s_key]:
                return str(ss[s_key]).strip()
    if isinstance(params, dict) and cfg_key in params and params[cfg_key]:
        return str(params[cfg_key]).strip()
    if _es_mapeo(ss) and mem_key in ss and ss[mem_key]:
        return str(ss[mem_key]).strip()
    cfg = ss.get("cfg_inicial", {}) if _es_mapeo(ss) else {}
    if isinstance(cfg, Mapping) and cfg_key in cfg and cfg[cfg_key]:
        return str(cfg[cfg_key]).strip()
    return str(default)


def _leer_bool(
    params: dict[str, Any] | None,
    session_keys: list[str],
    mem_key: str,
    cfg_key: str,
    default: bool,
) -> bool:
    ss = _SESION_UI
    if _es_mapeo(ss):
        for s_key in session_keys:
            if s_key in ss and ss[s_key] is not None:
                return bool(ss[s_key])
    if isinstance(params, dict) and cfg_key in params and params[cfg_key] is not None:
        return bool(params[cfg_key])
    if _es_mapeo(ss) and mem_key in ss and ss[mem_key] is not None:
        return bool(ss[mem_key])
    cfg = ss.get("cfg_inicial", {}) if _es_mapeo(ss) else {}
    if isinstance(cfg, Mapping) and cfg_key in cfg and cfg[cfg_key] is not None:
        return bool(cfg[cfg_key])
    return bool(default)


def obtener_parametros_sl_activos(params: dict[str, Any] | None = None) -> dict[str, Any]:
    """Obtiene los parámetros efectivos de gestión de riesgo y Stop Loss en tiempo real."""
    p = params if isinstance(params, dict) else {}

    capital = _leer_numero(p, ["num_capital_cuenta"], "mem_capital", "capital", 25000.0)
    riesgo_pct = _leer_riesgo_pct_decimal(p, default=0.005)
    ratio_rr = _leer_numero(p, ["num_ratio_rr"], "mem_ratio_rr", "ratio_rr", 2.0)
    exposicion_max_pct = _leer_numero(
        p, ["slider_exposicion_max_pct"], "mem_exposicion_max_pct", "exposicion_max_pct", 50.0
    )
    permitir_fraccionadas = _leer_bool(
        p,
        ["chk_acciones_fraccionadas"],
        "mem_acciones_fraccionadas",
        "permitir_fraccionadas",
        False,
    )

    metodo_sl = normalizar_metodo_sl(
        _leer_texto(
            p, ["metodo_sl_select"], "mem_metodo_sl", "metodo_sl", "ATR + Piso mínimo"
        )
    )
    mult_atr_sl = _leer_numero(
        p, ["slider_mult_atr_sl"], "mem_mult_atr_sl", "mult_atr_sl", 1.50
    )
    piso_sl_pct = _leer_numero(
        p, ["piso_sl_pct_input", "slider_piso_sl_pct"], "mem_piso_sl_pct", "piso_sl_pct", 0.20
    )
    tipo_piso_sl = _leer_texto(
        p, ["tipo_piso_sl"], "mem_tipo_piso_sl", "tipo_piso_sl", "%"
    )
    if tipo_piso_sl not in ("%", "$"):
        tipo_piso_sl = "%"

    sl_pct_fijo = _leer_numero(
        p, ["slider_sl_pct_fijo"], "mem_sl_pct_fijo", "sl_pct_fijo", 0.50
    )
    lookback_estructura_sl = int(
        round(
            _leer_numero(
                p,
                ["slider_lookback_estructura_sl"],
                "mem_lookback_estructura_sl",
                "lookback_estructura_sl",
                20,
            )
        )
    )
    mult_rango_sl = _leer_numero(
        p, ["slider_mult_rango_sl"], "mem_mult_rango_sl", "mult_rango_sl", 1.00
    )
    delta_sl_valor = _leer_numero(
        p, ["delta_sl_valor"], "mem_delta_sl_valor", "delta_sl_valor", 0.0
    )
    tipo_delta_sl = _leer_texto(
        p, ["tipo_delta_sl"], "mem_tipo_delta_sl", "tipo_delta_sl", "%"
    )
    if tipo_delta_sl not in ("%", "$"):
        tipo_delta_sl = "%"

    delta_sl_pct = float(delta_sl_valor) if tipo_delta_sl == "%" else 0.0

    return {
        "capital": float(capital),
        "riesgo_pct": float(riesgo_pct),
        "ratio_rr": float(ratio_rr),
        "exposicion_max_pct": float(exposicion_max_pct),
        "permitir_fraccionadas": bool(permitir_fraccionadas),
        # ⚖️ Ya no es un ajuste: cada operación lleva el suyo, y en divisas se propone este.
        "apalancamiento_divisas": pares.APALANCAMIENTO,
        "metodo_sl": metodo_sl,
        "mult_atr_sl": float(mult_atr_sl),
        "piso_sl_pct": float(piso_sl_pct),
        "piso_sl_valor": float(piso_sl_pct),
        "tipo_piso_sl": tipo_piso_sl,
        "sl_pct_fijo": float(sl_pct_fijo),
        "lookback_estructura_sl": int(lookback_estructura_sl),
        "mult_rango_sl": float(mult_rango_sl),
        "delta_sl_valor": float(delta_sl_valor),
        "tipo_delta_sl": tipo_delta_sl,
        "delta_sl_pct": float(delta_sl_pct),
    }


def recalcular_fila_ejecucion(
    precio: float,
    atr: float,
    veredicto: Any,
    df_marco: pd.DataFrame | None = None,
    orb_high: float | None = None,
    orb_low: float | None = None,
    params: dict[str, Any] | None = None,
    capital_disponible: float | None = None,
    ticker: str = "",
) -> dict[str, Any]:
    """Recalcula una fila de ejecución leyendo los valores actuales de los controles."""
    if not es_veredicto_accionable(veredicto):
        return {
            "accionable": False,
            "acciones": None,
            "inversion_usd": None,
            "sl": None,
            "tp": None,
            "riesgo_usd": None,
            "stop_dist": 0.0,
            "limitado_por_disponible": False,
            "sin_capital_disponible": False,
        }

    sl_cfg = obtener_parametros_sl_activos(params)
    return calcular_ejecucion_trade(
        precio=precio,
        atr=atr,
        veredicto=veredicto,
        capital=sl_cfg["capital"],
        riesgo_pct=sl_cfg["riesgo_pct"],
        ratio_rr=sl_cfg["ratio_rr"],
        df_marco=df_marco,
        orb_high=orb_high,
        orb_low=orb_low,
        metodo_sl=sl_cfg["metodo_sl"],
        mult_atr_sl=sl_cfg["mult_atr_sl"],
        piso_sl_pct=sl_cfg["piso_sl_pct"],
        tipo_piso_sl=sl_cfg["tipo_piso_sl"],
        sl_pct_fijo=sl_cfg["sl_pct_fijo"],
        lookback_estructura_sl=sl_cfg["lookback_estructura_sl"],
        mult_rango_sl=sl_cfg["mult_rango_sl"],
        delta_sl_valor=sl_cfg["delta_sl_valor"],
        tipo_delta_sl=sl_cfg["tipo_delta_sl"],
        delta_sl_pct=sl_cfg["delta_sl_pct"],
        exposicion_max_pct=sl_cfg["exposicion_max_pct"],
        permitir_fraccionadas=sl_cfg["permitir_fraccionadas"],
        capital_disponible=capital_disponible,
        ticker=ticker,
        apalancamiento=sl_cfg["apalancamiento_divisas"],
        # ⚖️ El elegido para una orden concreta (plan del Radar o de Posiciones); sin él, ninguno.
        apalancamiento_orden=params.get("apalancamiento_orden") if isinstance(params, dict) else None,
    )
