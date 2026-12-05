from __future__ import annotations

from typing import Any
import numpy as np
import pandas as pd
import streamlit as st

from stop_loss_calculator import (
    calcular_ejecucion_trade,
    es_veredicto_accionable,
)


def _leer_numero(
    params: dict[str, Any] | None,
    session_keys: list[str],
    mem_key: str,
    cfg_key: str,
    default: float,
) -> float:
    """Lee el valor numérico priorizando los controles activos en session_state, luego params y cfg."""
    ss = getattr(st, "session_state", {})
    if isinstance(ss, dict):
        for s_key in session_keys:
            if s_key in ss and ss[s_key] is not None:
                try:
                    val = float(ss[s_key])
                    if not np.isnan(val) and not np.isinf(val):
                        return val
                except (TypeError, ValueError):
                    pass

    if isinstance(params, dict) and cfg_key in params and params[cfg_key] is not None:
        try:
            val = float(params[cfg_key])
            if not np.isnan(val) and not np.isinf(val):
                return val
        except (TypeError, ValueError):
            pass

    if isinstance(ss, dict) and mem_key in ss and ss[mem_key] is not None:
        try:
            val = float(ss[mem_key])
            if not np.isnan(val) and not np.isinf(val):
                return val
        except (TypeError, ValueError):
            pass

    cfg = ss.get("cfg_inicial", {}) if isinstance(ss, dict) else {}
    if isinstance(cfg, dict) and cfg_key in cfg and cfg[cfg_key] is not None:
        try:
            val = float(cfg[cfg_key])
            if not np.isnan(val) and not np.isinf(val):
                return val
        except (TypeError, ValueError):
            pass

    return float(default)


def _leer_texto(
    params: dict[str, Any] | None,
    session_keys: list[str],
    mem_key: str,
    cfg_key: str,
    default: str,
) -> str:
    ss = getattr(st, "session_state", {})
    if isinstance(ss, dict):
        for s_key in session_keys:
            if s_key in ss and ss[s_key]:
                return str(ss[s_key]).strip()
    if isinstance(params, dict) and cfg_key in params and params[cfg_key]:
        return str(params[cfg_key]).strip()
    if isinstance(ss, dict) and mem_key in ss and ss[mem_key]:
        return str(ss[mem_key]).strip()
    cfg = ss.get("cfg_inicial", {}) if isinstance(ss, dict) else {}
    if isinstance(cfg, dict) and cfg_key in cfg and cfg[cfg_key]:
        return str(cfg[cfg_key]).strip()
    return str(default)


def obtener_parametros_sl_activos(params: dict[str, Any] | None = None) -> dict[str, Any]:
    """Obtiene los parámetros efectivos de gestión de riesgo y Stop Loss en tiempo real."""
    p = params if isinstance(params, dict) else {}

    capital = _leer_numero(p, ["num_capital_cuenta"], "mem_capital", "capital", 25000.0)
    riesgo_pct = _leer_numero(
        p, ["slider_riesgo_pct_raw", "slider_riesgo_pct"], "mem_riesgo_pct", "riesgo_pct", 0.005
    )
    if riesgo_pct > 0.15:
        riesgo_pct = riesgo_pct / 100.0
    ratio_rr = _leer_numero(p, ["num_ratio_rr"], "mem_ratio_rr", "ratio_rr", 2.0)

    metodo_sl = _leer_texto(
        p, ["metodo_sl_select"], "mem_metodo_sl", "metodo_sl", "ATR + Piso %"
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
) -> dict[str, Any]:
    """Recalcula una fila de ejecución leyendo los valores actuales de los controles."""
    if not es_veredicto_accionable(veredicto):
        return {
            "accionable": False,
            "acciones": None,
            "sl": None,
            "tp": None,
            "riesgo_usd": None,
            "stop_dist": 0.0,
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
    )