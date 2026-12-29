"""Formateadores, cálculos de tamaño de posición, estados y estilos puros de posiciones.

Este módulo NO importa streamlit.
"""
from __future__ import annotations

import math
import numpy as np
import pandas as pd
from advisor.desaceleracion import VEREDICTOS_NEUTRALES
from nucleo import pares
from positions_manager import TZ_NY


def _fmt_precio(val, ticker: str = "") -> str:
    try:
        num = float(val)
        if np.isfinite(num) and pares.clase(ticker):
            return pares.texto(num, ticker)
        if np.isfinite(num):
            return f"${num:,.2f}"
    except (TypeError, ValueError):
        pass
    return "-"


def _fmt_signed_usd(val) -> str:
    try:
        num = float(val)
        if np.isfinite(num):
            if abs(num) < 0.005:
                return "$0.00"
            return f"+${num:,.2f}" if num > 0 else f"-${abs(num):,.2f}"
    except (TypeError, ValueError):
        pass
    return "-"


def _fmt_precio_md(val, ticker: str = "") -> str:
    txt = _fmt_precio(val, ticker)
    return txt.replace("$", "\\$")


def _fmt_signed_usd_md(val) -> str:
    txt = _fmt_signed_usd(val)
    return txt.replace("$", "\\$")


def _fmt_signed_pct(val) -> str:
    try:
        num = float(val)
        if np.isfinite(num):
            if abs(num) < 0.005:
                return "0.00%"
            return f"{num:+.2f}%"
    except (TypeError, ValueError):
        pass
    return "-"


def _fmt_r(val) -> str:
    try:
        num = float(val)
        if np.isfinite(num):
            if abs(num) < 0.005:
                return "0.00R"
            return f"{num:+.2f}R"
    except (TypeError, ValueError):
        pass
    return "-"


def _fmt_qty(val, ticker: str = "") -> str:
    try:
        num = float(val)
        if not np.isfinite(num):
            return "-"
        if pares.clase(ticker):
            return pares.cantidad_texto(num, ticker)
        if abs(num - round(num)) < 1e-6:
            return f"{int(round(num))}"
        return f"{num:.4f}" if num < 1.0 else f"{num:.2f}"
    except (TypeError, ValueError):
        return "-"


def _fmt_fecha_ny(ts_iso: str) -> str:
    if not ts_iso:
        return "-"
    try:
        ts = pd.Timestamp(ts_iso)
        if ts.tzinfo is None:
            ts = ts.tz_localize("America/New_York")
        else:
            ts = ts.tz_convert("America/New_York")
        return ts.strftime("%d/%m %H:%M")
    except Exception:
        return str(ts_iso)[:16]


def calcular_cantidad_desde_monto(
    monto_usd: float,
    precio_entrada: float,
    *,
    permitir_fraccionadas: bool,
    gestion_riesgo_activa: bool,
    ticker: str = "",
    apalancamiento: float | None = None,
    apalancamiento_orden: float | None = None,
) -> dict:
    """
    Convierte un monto de inversión en dólares a cantidad de acciones según el precio de entrada.
    Con apalancamiento (⚖️ `apalancamiento_orden`, o el de las divisas), el monto es el margen que retiene.
    - Si Gestión de Riesgo está activa y las acciones fraccionadas están desactivadas, redondea hacia abajo a acciones enteras.
    - Si se permiten fraccionadas (o Gestión de Riesgo está desactivada), calcula hasta 4 decimales.
    """
    monto = float(monto_usd or 0.0)
    px = float(precio_entrada or 0.0)
    solo_enteras = bool(gestion_riesgo_activa and not permitir_fraccionadas)
    if not (math.isfinite(monto) and math.isfinite(px)) or monto <= 0.0 or px <= 0.0:
        return {
            "cantidad": 0.0,
            "inversion_real": 0.0,
            "sobrante_usd": round(max(0.0, monto), 2) if math.isfinite(monto) else 0.0,
            "solo_enteras": solo_enteras,
            "error": "El monto de inversión y el precio de entrada deben ser mayores a 0.",
        }
    coste = pares.ocupa(ticker, px, 1.0, apalancamiento, orden=apalancamiento_orden)
    if pares.clase(ticker):
        qty = pares.caben(monto / coste, ticker, True)
        inv_real = round(qty * coste, 2)
        error = None if qty > 0 else (
            f"El monto (${monto:,.2f}) no alcanza para {pares.cantidad_texto(pares.MICRO, ticker)}, lo mínimo: hacen falta ${pares.MICRO * coste:,.2f}."
            if pares.clase(ticker) == pares.DIVISA else f"El monto (${monto:,.2f}) es demasiado bajo para el precio {pares.texto(px, ticker)}."
        )
        return {"cantidad": qty, "inversion_real": inv_real, "sobrante_usd": round(max(0.0, monto - inv_real), 2), "solo_enteras": False, "error": error}
    raw_qty = monto / coste
    if solo_enteras:
        qty_int = int(math.floor(raw_qty + 1e-9))
        if qty_int <= 0:
            return {
                "cantidad": 0.0,
                "inversion_real": 0.0,
                "sobrante_usd": round(monto, 2),
                "solo_enteras": True,
                "error": (
                    f"El monto (${monto:,.2f}) no alcanza para comprar 1 acción entera a ${px:,.2f}"
                    f"{'' if coste == px else f' (con tu apalancamiento, ${coste:,.2f} de margen)'}. "
                    "Aumenta el monto o activa 'Permitir acciones fraccionadas' en 💼 Gestión de Riesgo."
                ),
            }
        qty = float(qty_int)
        inv_real = round(qty * coste, 2)
        sobrante = round(max(0.0, monto - inv_real), 2)
    else:
        qty = round(raw_qty, 4)
        if qty <= 0.0:
            return {
                "cantidad": 0.0,
                "inversion_real": 0.0,
                "sobrante_usd": round(monto, 2),
                "solo_enteras": False,
                "error": f"El monto (${monto:,.2f}) es demasiado bajo para el precio ${px:,.2f}.",
            }
        inv_real = round(qty * coste, 2)
        sobrante = 0.0
    return {
        "cantidad": qty,
        "inversion_real": inv_real,
        "sobrante_usd": sobrante,
        "solo_enteras": solo_enteras,
        "error": None,
    }


def _extraer_impulso_pct_de_fila_motor(fila_m: dict | None, direccion: str) -> float | None:
    if not isinstance(fila_m, dict):
        return None
    dir_norm = str(direccion or "LONG").strip().upper()
    ver_up = str(fila_m.get("Veredicto", "-")).strip().upper()
    imp_txt = str(fila_m.get("Impulso", "-") or "-").strip()
    quiebre = bool(fila_m.get("Quiebre_Brusco", False))
    est_prev = str(fila_m.get("Estado_Previo", "") or "").strip().upper()
    en_mi_dir = (
        ver_up in ("COMPRA", "COMPRA DESACELERANDO")
        if dir_norm == "LONG"
        else ver_up in ("VENTA", "VENTA DESACELERANDO")
    )
    en_contra = (
        ver_up.startswith("VENTA")
        if dir_norm == "LONG"
        else ver_up.startswith("COMPRA")
    )
    quiebre_dir = bool(
        quiebre
        and (
            est_prev in ("", "COMPRA", "COMPRA DESACELERANDO")
            if dir_norm == "LONG"
            else est_prev in ("", "VENTA", "VENTA DESACELERANDO")
        )
    )
    if quiebre_dir or en_contra:
        return 0.0
    if en_mi_dir:
        imp_raw = fila_m.get("Impulso_%")
        if imp_raw is not None:
            try:
                val = float(imp_raw)
                if np.isfinite(val):
                    return max(0.0, min(100.0, val))
            except (TypeError, ValueError):
                pass
        decel_raw = fila_m.get("Desaceleracion_%")
        if decel_raw is not None:
            try:
                d_val = float(decel_raw)
                if np.isfinite(d_val) and (imp_txt != "-" or d_val > 0.0):
                    return max(0.0, min(100.0, 100.0 - d_val))
            except (TypeError, ValueError):
                pass
        return None
    if ver_up in VEREDICTOS_NEUTRALES:
        return 0.0
    return None


def _etiqueta_estado_abierta(ev: dict) -> str:
    crit = ev.get("evento_critico", "OK")
    partes = []
    if crit == "SL_Y_TP_MISMA_VELA":
        partes.append(f"⚠️ SL y TP misma vela ({ev.get('sl_tocado_etq', '')})")
    elif crit == "SL_TOCADO":
        suf = " · rebotó" if ev.get("reboto_tras_sl") else ""
        partes.append(f"🚨 SL tocado ({ev.get('sl_tocado_etq', '')}{suf})")
    elif crit == "TP_TOCADO":
        suf = " · retrocedió" if ev.get("retrocedio_tras_tp") else ""
        partes.append(f"🎯 TP tocado ({ev.get('tp_tocado_etq', '')}{suf})")
    elif crit == "CONDICION_CIERRE":
        partes.append("⚡ Condición cumplida")
    elif ev.get("desacelerando_en_mi_dir"):
        partes.append("🟡 Desacelerando")
    elif ev.get("en_contra_motor"):
        partes.append("🔴 Veredicto en contra")
    elif crit == "LISTO_BREAKEVEN":
        partes.append("🛡️ +1R (listo BE)")
    elif ev.get("en_breakeven"):
        partes.append("🛡️ En BE")
    elif (
        ev.get("sl") is not None
        and ev.get("precio_entrada") is not None
        and (
            (float(ev["sl"]) > float(ev["precio_entrada"]) + 1e-4)
            if str(ev.get("direccion", "LONG")).upper() == "LONG"
            else (float(ev["sl"]) < float(ev["precio_entrada"]) - 1e-4)
        )
    ):
        partes.append("🛡️ SL en ganancia")
    elif ev.get("precio_actual") is None:
        partes.append("⏳ Sin datos")
    else:
        partes.append("🟢 En curso")

    if ev.get("fuera_de_radar"):
        partes.append("Fuera radar")
    return " · ".join(partes)


def _estilo_pnl_col(val):
    txt = str(val or "").strip()
    if txt.startswith("+"):
        return "color: #4caf50; font-weight: 700;"
    if txt.startswith("-") and txt != "-":
        return "color: #ef5350; font-weight: 700;"
    return ""


def _estilo_estado_col(val):
    txt = str(val or "")
    if "🚨" in txt or "⚠️ SL y TP" in txt:
        return "background-color: #7a1c1c; color: #ffffff; font-weight: 700;"
    if "🎯" in txt:
        return "background-color: #145a32; color: #ffffff; font-weight: 700;"
    if "⚡" in txt:
        return "background-color: #8a4b08; color: #fff8e1; font-weight: 700;"
    if "🟡" in txt:
        return "background-color: #7d5a10; color: #fff8e1; font-weight: 700;"
    if "🔴" in txt:
        return "background-color: #641e16; color: #ffcdd2; font-weight: 700;"
    if "🛡️ +1R" in txt:
        return "background-color: #1b4f72; color: #e3f2fd; font-weight: 700;"
    return ""


def _estilo_tipo_col(val) -> str:
    txt = str(val or "")
    if "Ficticia" in txt:
        return "background-color: #4a235a; color: #f3e5f5; font-weight: 700;"
    return "color: #b0bec5;"

