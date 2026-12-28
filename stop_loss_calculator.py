from __future__ import annotations

import math
from typing import Any
import numpy as np
import pandas as pd

from nucleo import pares

METODOS_SL_VALIDOS = (
    "ATR + Piso mínimo",
    "Porcentaje fijo del precio",
    "Estructura reciente",
    "Rango ORB",
    "Bandas de volatilidad",
    "Rango de velas / canal",
)

ALIAS_METODOS_SL = {
    "ATR + Piso %": "ATR + Piso mínimo",
}


def normalizar_metodo_sl(metodo_sl: Any) -> str:
    """Normaliza el nombre del método de SL manteniendo compatibilidad con nombres legados."""
    txt = str(metodo_sl or "ATR + Piso mínimo").strip()
    txt = ALIAS_METODOS_SL.get(txt, txt)
    return txt if txt in METODOS_SL_VALIDOS else "ATR + Piso mínimo"

VEREDICTOS_COMPRA = {"COMPRA", "LONG", "BUY"}
VEREDICTOS_VENTA = {"VENTA", "SHORT", "SELL"}
VEREDICTOS_ACCIONABLES = VEREDICTOS_COMPRA | VEREDICTOS_VENTA


def es_veredicto_accionable(veredicto: Any) -> bool:
    """Devuelve True solo si el veredicto es una señal accionable de compra o venta."""
    if veredicto is None or (isinstance(veredicto, float) and np.isnan(veredicto)):
        return False
    return str(veredicto).strip().upper() in VEREDICTOS_ACCIONABLES


def normalizar_direccion_veredicto(veredicto: Any) -> str | None:
    """Normaliza veredicto a 'COMPRA', 'VENTA' o None si no es accionable."""
    if veredicto is None or (isinstance(veredicto, float) and np.isnan(veredicto)):
        return None
    v = str(veredicto).strip().upper()
    if v in VEREDICTOS_COMPRA:
        return "COMPRA"
    if v in VEREDICTOS_VENTA:
        return "VENTA"
    return None


def _a_float_seguro(valor: Any, default: float = 0.0) -> float:
    if valor is None:
        return float(default)
    if isinstance(valor, str):
        limpio = valor.strip().replace("$", "").replace("%", "").replace(",", "")
        if not limpio:
            return float(default)
        valor = limpio
    try:
        res = float(valor)
    except (TypeError, ValueError):
        return float(default)
    if np.isnan(res) or np.isinf(res):
        return float(default)
    return float(res)


def _a_int_seguro(valor: Any, default: int = 20) -> int:
    try:
        res = int(round(_a_float_seguro(valor, float(default))))
    except (TypeError, ValueError):
        res = int(default)
    return max(1, res)


def calcular_delta_seguridad(
    precio: float,
    atr: float = 0.0,
    delta_sl_valor: float | None = None,
    tipo_delta_sl: str = "%",
    delta_sl_pct: float | None = None,
) -> float:
    """Calcula el margen adicional de seguridad en dólares por acción."""
    precio_val = max(0.0, _a_float_seguro(precio, 0.0))
    tipo = str(tipo_delta_sl or "%").strip()
    if tipo not in ("%", "$"):
        tipo = "%"

    if delta_sl_valor is not None:
        valor_raw = _a_float_seguro(delta_sl_valor, 0.0)
    elif delta_sl_pct is not None:
        valor_raw = _a_float_seguro(delta_sl_pct, 0.0)
        tipo = "%"
    else:
        valor_raw = 0.0

    valor_limpio = max(0.0, valor_raw)
    if valor_limpio <= 0.0:
        return 0.0

    if tipo == "$":
        return valor_limpio
    return precio_val * (valor_limpio / 100.0)


def calcular_piso_minimo_abs(
    precio: float,
    piso_sl_pct: float = 0.20,
    tipo_piso_sl: str = "%",
) -> float:
    """Calcula el piso mínimo en dólares por acción según porcentaje (%) o monto fijo ($)."""
    precio_val = max(0.0, _a_float_seguro(precio, 0.0))
    piso_val = max(0.0, _a_float_seguro(piso_sl_pct, 0.20))
    tipo = str(tipo_piso_sl or "%").strip()
    if tipo not in ("%", "$"):
        tipo = "%"
    if piso_val <= 0.0:
        return 0.0
    if tipo == "$":
        return piso_val
    return precio_val * (piso_val / 100.0)


def calcular_distancia_base_sl(
    precio: float,
    atr: float = 0.0,
    veredicto: Any = "COMPRA",
    df_marco: pd.DataFrame | None = None,
    orb_high: float | None = None,
    orb_low: float | None = None,
    metodo_sl: str = "ATR + Piso mínimo",
    mult_atr_sl: float = 1.50,
    piso_sl_pct: float = 0.20,
    tipo_piso_sl: str = "%",
    sl_pct_fijo: float = 0.50,
    lookback_estructura_sl: int = 20,
    mult_rango_sl: float = 1.00,
) -> float:
    """Calcula la distancia base (en dólares por acción) entre precio y Stop Loss."""
    precio_val = max(0.0, _a_float_seguro(precio, 0.0))
    if precio_val <= 0.0:
        return 0.0

    direccion = normalizar_direccion_veredicto(veredicto) or "COMPRA"
    metodo = normalizar_metodo_sl(metodo_sl)

    atr_val = max(0.0, _a_float_seguro(atr, 0.0))
    mult_atr = max(0.05, _a_float_seguro(mult_atr_sl, 1.50))
    fijo_pct = max(0.01, _a_float_seguro(sl_pct_fijo, 0.50))
    lookback = _a_int_seguro(lookback_estructura_sl, 20)
    mult_rango = max(0.05, _a_float_seguro(mult_rango_sl, 1.00))

    piso_abs = calcular_piso_minimo_abs(
        precio=precio_val,
        piso_sl_pct=piso_sl_pct,
        tipo_piso_sl=tipo_piso_sl,
    )
    atr_abs = atr_val * mult_atr

    if metodo == "Porcentaje fijo del precio":
        dist = precio_val * (fijo_pct / 100.0)
    elif metodo == "ATR + Piso mínimo":
        dist = max(atr_abs, piso_abs) if atr_abs > 0.0 else piso_abs
    elif metodo == "Estructura reciente":
        dist = 0.0
        if isinstance(df_marco, pd.DataFrame) and not df_marco.empty:
            ventana = df_marco.tail(lookback)
            if direccion == "COMPRA" and "Low" in ventana.columns:
                low_min = _a_float_seguro(ventana["Low"].min(), precio_val)
                if 0.0 < low_min < precio_val:
                    dist = precio_val - low_min
            elif direccion == "VENTA" and "High" in ventana.columns:
                high_max = _a_float_seguro(ventana["High"].max(), precio_val)
                if high_max > precio_val > 0.0:
                    dist = high_max - precio_val
        if dist <= 0.0:
            dist = atr_abs if atr_abs > 0.0 else (piso_abs if piso_abs > 0.0 else precio_val * 0.005)
        elif piso_abs > 0.0:
            dist = max(dist, piso_abs)
    elif metodo == "Rango ORB":
        oh = _a_float_seguro(orb_high, 0.0) if orb_high is not None else 0.0
        ol = _a_float_seguro(orb_low, 0.0) if orb_low is not None else 0.0
        if oh > ol and ol > 0.0:
            dist = (oh - ol) * mult_rango
        elif isinstance(df_marco, pd.DataFrame) and not df_marco.empty and {"High", "Low"}.issubset(df_marco.columns):
            v = df_marco.tail(min(len(df_marco), 15))
            dist = max(0.0, _a_float_seguro(v["High"].max(), 0.0) - _a_float_seguro(v["Low"].min(), 0.0)) * mult_rango
        else:
            dist = atr_abs if atr_abs > 0.0 else piso_abs
        if dist <= 0.0:
            dist = piso_abs if piso_abs > 0.0 else precio_val * 0.005
        elif piso_abs > 0.0:
            dist = max(dist, piso_abs)
    elif metodo == "Bandas de volatilidad":
        dist = 0.0
        if isinstance(df_marco, pd.DataFrame) and not df_marco.empty and "Close" in df_marco.columns:
            serie_close = pd.to_numeric(df_marco["Close"], errors="coerce").dropna().tail(20)
            if len(serie_close) >= 5:
                media = float(serie_close.mean())
                std = float(serie_close.std(ddof=0))
                if std > 0.0:
                    if direccion == "COMPRA":
                        banda_inf = media - (2.0 * std)
                        if 0.0 < banda_inf < precio_val:
                            dist = precio_val - banda_inf
                    else:
                        banda_sup = media + (2.0 * std)
                        if banda_sup > precio_val > 0.0:
                            dist = banda_sup - precio_val
        if dist <= 0.0:
            dist = atr_abs if atr_abs > 0.0 else piso_abs
        if dist <= 0.0:
            dist = precio_val * 0.005
        elif piso_abs > 0.0:
            dist = max(dist, piso_abs)
    elif metodo == "Rango de velas / canal":
        dist = 0.0
        if isinstance(df_marco, pd.DataFrame) and not df_marco.empty and {"High", "Low"}.issubset(df_marco.columns):
            ventana = df_marco.tail(lookback)
            highs = pd.to_numeric(ventana["High"], errors="coerce")
            lows = pd.to_numeric(ventana["Low"], errors="coerce")
            rangos = (highs - lows).dropna()
            if not rangos.empty:
                rango_prom = _a_float_seguro(rangos.mean(), 0.0)
                dist = rango_prom * mult_rango
        if dist <= 0.0:
            dist = atr_abs if atr_abs > 0.0 else piso_abs
        if dist <= 0.0:
            dist = precio_val * 0.005
        elif piso_abs > 0.0:
            dist = max(dist, piso_abs)
    else:
        dist = max(atr_abs, piso_abs) if atr_abs > 0.0 else piso_abs

    return max(0.0, float(dist))


def calcular_distancia_stop_loss(
    precio: float,
    atr: float = 0.0,
    veredicto: Any = "COMPRA",
    df_marco: pd.DataFrame | None = None,
    orb_high: float | None = None,
    orb_low: float | None = None,
    metodo_sl: str = "ATR + Piso mínimo",
    mult_atr_sl: float = 1.50,
    piso_sl_pct: float = 0.20,
    tipo_piso_sl: str = "%",
    sl_pct_fijo: float = 0.50,
    lookback_estructura_sl: int = 20,
    mult_rango_sl: float = 1.00,
    delta_sl_valor: float | None = None,
    tipo_delta_sl: str = "%",
    delta_sl_pct: float | None = None,
) -> float:
    """Devuelve la distancia final (base + delta de seguridad) en dólares por acción."""
    dist_base = calcular_distancia_base_sl(
        precio=precio,
        atr=atr,
        veredicto=veredicto,
        df_marco=df_marco,
        orb_high=orb_high,
        orb_low=orb_low,
        metodo_sl=metodo_sl,
        mult_atr_sl=mult_atr_sl,
        piso_sl_pct=piso_sl_pct,
        tipo_piso_sl=tipo_piso_sl,
        sl_pct_fijo=sl_pct_fijo,
        lookback_estructura_sl=lookback_estructura_sl,
        mult_rango_sl=mult_rango_sl,
    )
    delta_abs = calcular_delta_seguridad(
        precio=precio,
        atr=atr,
        delta_sl_valor=delta_sl_valor,
        tipo_delta_sl=tipo_delta_sl,
        delta_sl_pct=delta_sl_pct,
    )
    return max(0.0, float(dist_base + delta_abs))


def calcular_ejecucion_trade(
    precio: float,
    atr: float,
    veredicto: Any,
    capital: float,
    riesgo_pct: float,
    ratio_rr: float,
    df_marco: pd.DataFrame | None = None,
    orb_high: float | None = None,
    orb_low: float | None = None,
    metodo_sl: str = "ATR + Piso mínimo",
    mult_atr_sl: float = 1.50,
    piso_sl_pct: float = 0.20,
    tipo_piso_sl: str = "%",
    sl_pct_fijo: float = 0.50,
    lookback_estructura_sl: int = 20,
    mult_rango_sl: float = 1.00,
    delta_sl_valor: float | None = None,
    tipo_delta_sl: str = "%",
    delta_sl_pct: float | None = None,
    exposicion_max_pct: float = 100.0,
    permitir_fraccionadas: bool = False,
    capital_disponible: float | None = None,
    ticker: str = "",
    apalancamiento: float | None = None,
    apalancamiento_orden: float | None = None,
) -> dict[str, Any]:
    """Calcula Acciones, Inversión_$, SL, TP y Riesgo_$ solo cuando el veredicto es accionable.
    `apalancamiento_orden`: el elegido para esta operación (⚖️); la inversión es entonces el margen que retiene.

    En criptos y divisas (`nucleo/pares.py`) las acciones son unidades de la moneda y la inversión, en divisas, el margen."""
    cfg_sl = pares.sin_montos_fijos({
        "piso_sl_pct": piso_sl_pct, "tipo_piso_sl": tipo_piso_sl,
        "delta_sl_valor": delta_sl_valor, "tipo_delta_sl": tipo_delta_sl, "delta_sl_pct": delta_sl_pct,
    }, ticker)
    piso_sl_pct, tipo_piso_sl = cfg_sl["piso_sl_pct"], cfg_sl["tipo_piso_sl"]
    delta_sl_valor, tipo_delta_sl, delta_sl_pct = cfg_sl["delta_sl_valor"], cfg_sl["tipo_delta_sl"], cfg_sl["delta_sl_pct"]
    direccion = normalizar_direccion_veredicto(veredicto)
    precio_val = _a_float_seguro(precio, 0.0)
    if direccion is None or precio_val <= 0.0:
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

    stop_dist = calcular_distancia_stop_loss(
        precio=precio_val,
        atr=atr,
        veredicto=direccion,
        df_marco=df_marco,
        orb_high=orb_high,
        orb_low=orb_low,
        metodo_sl=metodo_sl,
        mult_atr_sl=mult_atr_sl,
        piso_sl_pct=piso_sl_pct,
        tipo_piso_sl=tipo_piso_sl,
        sl_pct_fijo=sl_pct_fijo,
        lookback_estructura_sl=lookback_estructura_sl,
        mult_rango_sl=mult_rango_sl,
        delta_sl_valor=delta_sl_valor,
        tipo_delta_sl=tipo_delta_sl,
        delta_sl_pct=delta_sl_pct,
    )
    if stop_dist <= (1e-15 if pares.clase(ticker) else 1e-9):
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

    cap_val = max(0.0, _a_float_seguro(capital, 0.0))
    r_pct = max(0.0, _a_float_seguro(riesgo_pct, 0.0))
    rr_val = max(0.1, _a_float_seguro(ratio_rr, 2.0))
    exp_pct = float(np.clip(_a_float_seguro(exposicion_max_pct, 100.0), 5.0, 100.0))

    riesgo_presupuesto = cap_val * r_pct
    tope_exposicion = cap_val * (exp_pct / 100.0)
    cap_disp_val = (
        max(0.0, _a_float_seguro(capital_disponible, 0.0))
        if capital_disponible is not None
        else None
    )
    poder_compra_trade = (
        min(tope_exposicion, cap_disp_val)
        if cap_disp_val is not None
        else tope_exposicion
    )
    limitado_por_disponible = bool(
        cap_disp_val is not None and cap_disp_val < tope_exposicion - 1e-9
    )
    usar_frac = bool(permitir_fraccionadas)

    es_par = bool(pares.clase(ticker))
    # Lo que se pierde por unidad si toca el Stop y lo que ocupa cada una, en dólares.
    riesgo_unidad = stop_dist * (pares.cambio(ticker, precio_val) or 1.0)
    coste_unidad = pares.ocupa(ticker, precio_val, 1.0, apalancamiento, orden=apalancamiento_orden)

    def _calcular_acciones_con_tope(tope_usd: float):
        if es_par:
            return pares.caben(min(riesgo_presupuesto / riesgo_unidad, tope_usd / coste_unidad), ticker, True)
        if usar_frac:
            acc_r = (riesgo_presupuesto / stop_dist) if riesgo_presupuesto > 0.0 else 0.0
            max_acc_c = (
                (tope_usd / coste_unidad)
                if tope_usd > 0.0 and coste_unidad > 0.0
                else 0.0
            )
            acc_b = min(acc_r, max_acc_c)
            if acc_b >= 1.0:
                return math.floor(acc_b * 100.0 + 1e-9) / 100.0
            return math.floor(acc_b * 10000.0 + 1e-9) / 10000.0
        acc_r = int(riesgo_presupuesto // stop_dist) if riesgo_presupuesto > 0.0 else 0
        max_acc_c = (
            int(tope_usd // coste_unidad)
            if tope_usd > 0.0 and coste_unidad > 0.0
            else 0
        )
        return min(acc_r, max_acc_c)

    acciones = _calcular_acciones_con_tope(poder_compra_trade)

    if acciones <= 0:
        acciones_con_tope_full = (
            _calcular_acciones_con_tope(tope_exposicion)
            if limitado_por_disponible
            else 0
        )
        return {
            "accionable": False,
            "acciones": None,
            "inversion_usd": None,
            "sl": None,
            "tp": None,
            "riesgo_usd": None,
            "stop_dist": stop_dist,
            "limitado_por_disponible": limitado_por_disponible,
            "sin_capital_disponible": bool(acciones_con_tope_full > 0),
        }

    minimo = pares.paso_precio(precio_val, ticker)
    if direccion == "COMPRA":
        sl_precio = max(minimo, precio_val - stop_dist)
        tp_precio = max(minimo, precio_val + (stop_dist * rr_val))
    else:
        sl_precio = max(minimo, precio_val + stop_dist)
        tp_precio = max(minimo, precio_val - (stop_dist * rr_val))

    riesgo_real = acciones * abs(precio_val - sl_precio) * (riesgo_unidad / stop_dist if es_par else 1.0)
    inversion_real = acciones * coste_unidad

    return {
        "accionable": True,
        "acciones": float(acciones) if es_par else round(float(acciones), 4) if usar_frac else int(acciones),
        "inversion_usd": round(float(inversion_real), 2),
        "sl": pares.redondear(sl_precio, ticker),
        "tp": pares.redondear(tp_precio, ticker),
        "riesgo_usd": round(float(riesgo_real), 2),
        "stop_dist": float(stop_dist),
        "limitado_por_disponible": limitado_por_disponible,
        "sin_capital_disponible": False,
    }