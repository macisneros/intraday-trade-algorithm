from __future__ import annotations

from datetime import datetime, time as dt_time, timedelta
import math
import numpy as np
import pandas as pd
import streamlit as st
from advisor.desaceleracion import VEREDICTOS_NEUTRALES
from positions_manager import (
    CONDICIONES_CIERRE_DEFAULT,
    MARCOS_EVAL_CONDICION,
    MOTIVOS_CIERRE_VALIDOS,
    TZ_NY,
    PositionManager,
    normalizar_condiciones_cierre,
    resumir_condiciones_cierre,
)
from sl_live_sync import (
    es_veredicto_accionable,
    obtener_parametros_sl_activos,
    recalcular_fila_ejecucion,
)
from ui.charts_view import IntradayChartsView
from ui.market_service import MarketDataService, _REGEX_TICKER_VALIDO
from ui.sidebar_helpers import (
    expander_persistente,
    preparar_paginacion,
    radio_persistente,
    render_barra_paginacion,
)
from ui.state_manager import IntradayStateManager
from ui.table_controls import (
    aplicar_orden_tabla,
    contenedor_sin_orden_cabecera,
    evaluar_filtros_tabla,
    render_controles_tabla,
)
from ui.ticker_cache import (
    obtener_tickers_cache,
    render_barra_guardar_cache_tabla,
    precargar_campo_cache,
    render_boton_cargar_cache,
    validar_tickers_manuales_multiselect,
)

_TAB_POSICIONES_REV = 4


def _rerun_app() -> None:
    try:
        st.rerun(scope="app")
    except TypeError:
        st.rerun()


def _metric_sin_flecha(
    col,
    label: str,
    value: str,
    delta: str | None = None,
    delta_color: str = "off",
) -> None:
    if delta is None:
        col.metric(label, value)
        return
    try:
        col.metric(
            label,
            value,
            delta=delta,
            delta_color=delta_color,
            delta_arrow="off",
        )
    except TypeError:
        col.metric(label, value, delta=delta, delta_color=delta_color)


def _fmt_precio(val) -> str:
    try:
        num = float(val)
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


def _fmt_precio_md(val) -> str:
    txt = _fmt_precio(val)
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


def _fmt_qty(val) -> str:
    try:
        num = float(val)
        if not np.isfinite(num):
            return "-"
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
) -> dict:
    """
    Convierte un monto de inversión en dólares a cantidad de acciones según el precio de entrada.
    - Si Gestión de Riesgo está activa y las acciones fraccionadas están desactivadas, redondea hacia abajo a acciones enteras.
    - Si se permiten fraccionadas (o Gestión de Riesgo está desactivada), calcula hasta 4 decimales.
    """
    monto = float(monto_usd or 0.0)
    px = float(precio_entrada or 0.0)
    solo_enteras = bool(gestion_riesgo_activa and not permitir_fraccionadas)
    if monto <= 0.0 or px <= 0.0:
        return {
            "cantidad": 0.0,
            "inversion_real": 0.0,
            "sobrante_usd": round(max(0.0, monto), 2),
            "solo_enteras": solo_enteras,
            "error": "El monto de inversión y el precio de entrada deben ser mayores a 0.",
        }
    raw_qty = monto / px
    if solo_enteras:
        qty_int = int(math.floor(raw_qty + 1e-9))
        if qty_int <= 0:
            return {
                "cantidad": 0.0,
                "inversion_real": 0.0,
                "sobrante_usd": round(monto, 2),
                "solo_enteras": True,
                "error": (
                    f"El monto (${monto:,.2f}) no alcanza para comprar 1 acción entera a ${px:,.2f}. "
                    "Aumenta el monto o activa 'Permitir acciones fraccionadas' en 💼 Gestión de Riesgo."
                ),
            }
        qty = float(qty_int)
        inv_real = round(qty * px, 2)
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
        inv_real = round(qty * px, 2)
        sobrante = 0.0
    return {
        "cantidad": qty,
        "inversion_real": inv_real,
        "sobrante_usd": sobrante,
        "solo_enteras": solo_enteras,
        "error": None,
    }


def render_campo_tamano_posicion(
    *,
    col_campo,
    modo_tamano: str,
    key_modo: str,
    key_qty: str,
    key_monto: str,
    precio_entrada: float,
    default_qty: float,
    label_qty: str = "Cantidad",
    permitir_fraccionadas: bool = False,
    gestion_riesgo_activa: bool = True,
    forzar_sync_monto: bool = False,
) -> tuple[float, str | None, str | None]:
    """
    Renderiza el campo de tamaño de posición en modo 'Acciones' o 'Monto ($)' y devuelve
    (cantidad_acciones, error_monto_o_None, caption_conversion_o_None).
    """
    prev_key = f"_prev_modo_{key_modo}"
    last_qty_key = f"_last_qty_{key_modo}"
    prev_modo = str(st.session_state.get(prev_key, "Acciones"))
    st.session_state[prev_key] = modo_tamano
    px_f = max(0.01, float(precio_entrada or 0.01))
    def_q = max(0.0001, float(default_qty or 1.0))

    if modo_tamano == "Monto ($)":
        if (
            forzar_sync_monto
            or prev_modo != "Monto ($)"
            or key_monto not in st.session_state
        ):
            q_base = float(st.session_state.get(key_qty, def_q) or def_q)
            st.session_state[key_monto] = max(1.0, round(q_base * px_f, 2))
        else:
            m_cur = st.session_state.get(key_monto)
            st.session_state[key_monto] = max(
                1.0, float(round(def_q * px_f, 2) if m_cur is None else m_cur)
            )
        monto_val = float(
            col_campo.number_input(
                "Inversión ($)",
                min_value=1.0,
                step=50.0,
                format="%.2f",
                key=key_monto,
                help="Monto total en dólares que deseas invertir; la app calcula automáticamente las acciones según el precio de entrada.",
            )
        )
        conv = calcular_cantidad_desde_monto(
            monto_val,
            px_f,
            permitir_fraccionadas=permitir_fraccionadas,
            gestion_riesgo_activa=gestion_riesgo_activa,
        )
        qty_calc = float(conv["cantidad"])
        if qty_calc > 0.0:
            st.session_state[last_qty_key] = qty_calc
        if conv["error"]:
            return 0.0, str(conv["error"]), None
        if conv["solo_enteras"] and float(conv["sobrante_usd"]) >= 0.01:
            cap_txt = (
                f"🧮 **\\${monto_val:,.2f}** ÷ \\${px_f:,.2f} = **{_fmt_qty(qty_calc)} acc.** enteras · "
                f"Inversión real: **\\${conv['inversion_real']:,.2f}** (sobrante: \\${conv['sobrante_usd']:,.2f})"
            )
        else:
            cap_txt = (
                f"🧮 **\\${monto_val:,.2f}** ÷ \\${px_f:,.2f} = **{_fmt_qty(qty_calc)} acc.** · "
                f"Inversión: **\\${conv['inversion_real']:,.2f}**"
            )
        return qty_calc, None, cap_txt

    # Modo "Acciones"
    if prev_modo == "Monto ($)":
        last_q = st.session_state.get(last_qty_key)
        if last_q is not None and float(last_q) > 0.0:
            st.session_state[key_qty] = max(0.0001, float(last_q))
    q_cur = st.session_state.get(key_qty, def_q)
    st.session_state[key_qty] = max(0.0001, float(def_q if q_cur is None else q_cur))
    qty_val = float(
        col_campo.number_input(
            label_qty,
            min_value=0.0001,
            step=1.0,
            format="%.2f",
            key=key_qty,
        )
    )
    st.session_state[last_qty_key] = qty_val
    return qty_val, None, None


def extraer_plan_ticker_desde_tablero(
    ticker: str,
    cuadro_est: pd.DataFrame | None,
    datos_mtf: dict | None,
    params: dict,
    direccion_override: str | None = None,
    posiciones_abiertas: list[dict] | None = None,
) -> dict:
    """Extrae precio, dirección, acciones, SL, TP y Setup sugeridos para un ticker del radar."""
    tk = str(ticker or "").strip().upper()
    marco = str(params.get("marco", "5m") or "5m")
    ts_ult, precio_ult = PositionManager.obtener_ultima_vela_ny(
        datos_mtf, tk, marco_preferido=marco
    )
    p_base = round(float(precio_ult), 2) if precio_ult is not None else 100.0
    plan = {
        "ticker": tk,
        "direccion": "LONG",
        "precio_entrada": p_base,
        "cantidad": 10.0,
        "sl": 0.0,
        "tp": 0.0,
        "setup": "-",
        "marco": marco,
        "veredicto": "NEUTRAL",
        "confluencia": None,
        "entrada_ts": ts_ult.isoformat() if ts_ult is not None else datetime.now(TZ_NY).replace(microsecond=0).isoformat(),
    }

    if isinstance(cuadro_est, pd.DataFrame) and not cuadro_est.empty and "Ticker" in cuadro_est.columns:
        coinc = cuadro_est[cuadro_est["Ticker"].astype(str).str.upper() == tk]
        if not coinc.empty:
            fila = coinc.iloc[0]
            ver = str(fila.get("Veredicto", "NEUTRAL") or "NEUTRAL").strip()
            plan["veredicto"] = ver
            plan["setup"] = str(fila.get("Setup", "-") or "-").strip() or "-"
            try:
                conf_v = float(fila.get("Score_Total"))
                if np.isfinite(conf_v):
                    plan["confluencia"] = conf_v
            except (TypeError, ValueError):
                pass

            ver_up = ver.upper()
            if ver_up.startswith("VENTA"):
                plan["direccion"] = "SHORT"
            elif ver_up.startswith("COMPRA"):
                plan["direccion"] = "LONG"
            elif plan["confluencia"] is not None and plan["confluencia"] < 0:
                plan["direccion"] = "SHORT"
            else:
                plan["direccion"] = "LONG"

    if direccion_override in ("LONG", "SHORT"):
        plan["direccion"] = direccion_override

    # Recalcular plan vivo con la lógica actual de gestión de riesgo
    df_m = (
        datos_mtf.get(tk, {}).get(marco)
        if isinstance(datos_mtf, dict) and isinstance(datos_mtf.get(tk), dict)
        else None
    )
    atr_val = 0.0
    if isinstance(df_m, pd.DataFrame) and not df_m.empty:
        for col_atr in ("ATR", "ATR_14"):
            if col_atr in df_m.columns:
                s_atr = pd.to_numeric(df_m[col_atr], errors="coerce").dropna()
                if not s_atr.empty and float(s_atr.iloc[-1]) > 0.0:
                    atr_val = float(s_atr.iloc[-1])
                    break

    orb_h, orb_l = None, None
    df_5m = (
        datos_mtf.get(tk, {}).get("5m")
        if isinstance(datos_mtf, dict) and isinstance(datos_mtf.get(tk), dict)
        else None
    )
    if isinstance(df_5m, pd.DataFrame) and not df_5m.empty:
        try:
            fechas_5m = (
                df_5m["Fecha"]
                if "Fecha" in df_5m.columns
                else pd.Series(df_5m.index.date, index=df_5m.index)
            )
            orb_df = df_5m[fechas_5m == fechas_5m.max()].between_time("09:30", "09:44")
            if not orb_df.empty:
                orb_h = float(orb_df["High"].max())
                orb_l = float(orb_df["Low"].min())
        except Exception:
            pass

    ver_calc = "COMPRA" if plan["direccion"] == "LONG" else "VENTA"
    sl_cfg_plan = obtener_parametros_sl_activos(params)
    cap_disp_plan = None
    if (
        bool(params.get("gestion_riesgo_activa", True))
        and posiciones_abiertas is not None
    ):
        cap_disp_plan = float(
            PositionManager.calcular_capital_disponible(
                posiciones_abiertas,
                capital_cuenta=float(sl_cfg_plan.get("capital", params.get("capital", 25000.0))),
            )["capital_disponible"]
        )

    if plan["precio_entrada"] > 0.0 and atr_val > 0.0:
        calc = recalcular_fila_ejecucion(
            precio=plan["precio_entrada"],
            atr=atr_val,
            veredicto=ver_calc,
            df_marco=df_m,
            orb_high=orb_h,
            orb_low=orb_l,
            params=params,
            capital_disponible=cap_disp_plan,
        )
        if calc.get("sin_capital_disponible"):
            # Mantener niveles de referencia SL/TP para el formulario aunque no quede capital libre
            calc_ref = recalcular_fila_ejecucion(
                precio=plan["precio_entrada"],
                atr=atr_val,
                veredicto=ver_calc,
                df_marco=df_m,
                orb_high=orb_h,
                orb_low=orb_l,
                params=params,
                capital_disponible=None,
            )
            if calc_ref.get("sl") is not None:
                plan["sl"] = round(float(calc_ref["sl"]), 2)
            if calc_ref.get("tp") is not None:
                plan["tp"] = round(float(calc_ref["tp"]), 2)
        else:
            if calc.get("sl") is not None:
                plan["sl"] = round(float(calc["sl"]), 2)
            if calc.get("tp") is not None:
                plan["tp"] = round(float(calc["tp"]), 2)
            if calc.get("acciones") is not None and float(calc["acciones"]) > 0.0:
                plan["cantidad"] = float(calc["acciones"])

    if (
        cap_disp_plan is not None
        and cap_disp_plan > 0.0
        and plan["precio_entrada"] > 0.0
        and plan["cantidad"] * plan["precio_entrada"] > cap_disp_plan
    ):
        raw_acc = cap_disp_plan / plan["precio_entrada"]
        if bool(sl_cfg_plan.get("permitir_fraccionadas", False)):
            plan["cantidad"] = max(0.01, math.floor(raw_acc * 100.0) / 100.0)
        else:
            plan["cantidad"] = float(max(1, int(math.floor(raw_acc))))
    return plan


_COND_KEYS_SUFIJOS = (
    "activa",
    "marco",
    "logica",
    "solo_gan",
    "desac",
    "neutral",
    "contraria",
    "quiebre",
    "use_conf",
    "conf_min",
    "use_imp",
    "imp_min",
)


def _obtener_fila_motor_para_preview(
    *,
    ticker: str,
    marco: str,
    motor_por_tk_marco: dict | None,
    cuadro_est: pd.DataFrame | None,
    marco_activo: str,
    advisor_activo,
    datos_mtf_raw: dict | None,
    modo_replay: bool,
) -> dict | None:
    tk = str(ticker or "").strip().upper()
    m = str(marco or "5m").strip() or "5m"
    if not tk or modo_replay:
        return None
    if isinstance(motor_por_tk_marco, dict):
        fila = motor_por_tk_marco.get((tk, m))
        if isinstance(fila, dict):
            return fila
    if (
        m == str(marco_activo or "").strip()
        and isinstance(cuadro_est, pd.DataFrame)
        and not cuadro_est.empty
        and "Ticker" in cuadro_est.columns
    ):
        coinc = cuadro_est[cuadro_est["Ticker"].astype(str).str.upper() == tk]
        if not coinc.empty:
            return coinc.iloc[0].to_dict()
    if advisor_activo is not None and isinstance(datos_mtf_raw, dict) and tk in datos_mtf_raw:
        mapa = MarketDataService.evaluar_motor_para_posiciones(
            advisor=advisor_activo,
            posiciones=[],
            datos_mtf_raw=datos_mtf_raw,
            cuadro_est_activo=cuadro_est,
            marco_activo=marco_activo,
            pares_extra=[(tk, m)],
        )
        return mapa.get((tk, m))
    return None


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


def _resolver_accion_posicion_existente(
    *,
    prefijo: str,
    ticker: str,
    direccion: str,
    precio_entrada: float,
    cantidad: float,
    sl: float | None,
    tp: float | None,
    entrada_ts: str,
    evaluaciones_abiertas: list[dict],
    ficticia: bool = False,
) -> dict:
    """
    Si ya existen posiciones abiertas en el mismo ticker (del mismo tipo real/ficticia), permite elegir entre
    promediar (scale-in) con una posición abierta en la misma dirección o abrir una entrada separada.
    """
    existentes = [
        e
        for e in (evaluaciones_abiertas or [])
        if ticker
        and str(e.get("ticker", "")).upper() == ticker
        and bool(e.get("ficticia", False)) == bool(ficticia)
    ]
    if not existentes:
        return {
            "es_promediar": False,
            "pos_objetivo": None,
            "qty_total": float(cantidad),
            "px_prom": float(precio_entrada),
            "permitir": True,
            "existentes": [],
        }

    misma_dir = [
        e for e in existentes if str(e.get("direccion", "")).upper() == str(direccion).upper()
    ]
    opuestas = [
        e for e in existentes if str(e.get("direccion", "")).upper() != str(direccion).upper()
    ]
    aviso_op = (
        f" (incluye dirección opuesta: **{opuestas[0]['direccion']}**)" if opuestas else ""
    )
    etq_fict_ex = " ficticia(s)" if ficticia else ""
    st.info(
        f"📌 Ya tienes **{len(existentes)}** posición(es){etq_fict_ex} abierta(s) en **{ticker}**{aviso_op}."
    )

    modo_exist = "Añadir como posición separada"
    if misma_dir:
        modo_exist = st.radio(
            f"¿Cómo registrar esta entrada en {ticker} ({direccion})?",
            options=["Añadir como posición separada", "➕ Promediar con posición abierta"],
            horizontal=True,
            key=f"{prefijo}_modo_exist_{ticker}_{direccion}",
        )

    if misma_dir and modo_exist == "➕ Promediar con posición abierta":
        if len(misma_dir) == 1:
            pos_obj = misma_dir[0]
        else:
            etq_base = [
                (
                    e["id"],
                    f"{'🧪 [Ficticia] ' if e.get('ficticia') else ''}{e['ticker']} · {e['direccion']} ({_fmt_qty(e['cantidad'])} @ "
                    f"{_fmt_precio(e['precio_entrada'])} · SL {_fmt_precio(e.get('sl'))} · "
                    f"TP {_fmt_precio(e.get('tp'))} · {_fmt_fecha_ny(e.get('entrada_ts', ''))})",
                )
                for e in misma_dir
            ]
            conteo: dict[str, int] = {}
            for _, eb in etq_base:
                conteo[eb] = conteo.get(eb, 0) + 1
            mapa_m = {
                pid: (f"{eb} · #{pid[-4:]}" if conteo[eb] > 1 else eb)
                for pid, eb in etq_base
            }
            id_obj = st.selectbox(
                "Posición abierta a promediar:",
                options=list(mapa_m.keys()),
                format_func=lambda pid: mapa_m[pid],
                key=f"{prefijo}_prom_target_{ticker}_{direccion}",
            )
            pos_obj = next((e for e in misma_dir if e["id"] == id_obj), misma_dir[0])

        qty_prev = float(pos_obj.get("cantidad") or 0.0)
        px_prev = float(pos_obj.get("precio_entrada") or 0.0)
        qty_tot = round(qty_prev + float(cantidad), 4)
        px_prom = round(
            ((qty_prev * px_prev) + (float(cantidad) * float(precio_entrada))) / qty_tot,
            4,
        )
        st.caption(
            f"📊 **Promediar**: {_fmt_qty(qty_prev)} @ {_fmt_precio_md(px_prev)} + "
            f"{_fmt_qty(cantidad)} @ {_fmt_precio_md(precio_entrada)} → "
            f"**{_fmt_qty(qty_tot)} acc · Precio promedio: {_fmt_precio_md(px_prom)}** "
            "*(conserva SL, TP y condiciones de la posición elegida)*"
        )
        return {
            "es_promediar": True,
            "pos_objetivo": pos_obj,
            "qty_total": qty_tot,
            "px_prom": px_prom,
            "permitir": True,
            "existentes": existentes,
        }

    es_dup_exacta = bool(
        ticker
        and PositionManager.es_duplicada_abierta(
            evaluaciones_abiertas,
            ticker=ticker,
            direccion=direccion,
            precio_entrada=float(precio_entrada),
            cantidad=float(cantidad),
            sl=sl,
            tp=tp,
            entrada_ts=entrada_ts,
            exigir_misma_hora=True,
            ficticia=ficticia,
        )
    )
    if es_dup_exacta:
        etq_dup_f = " ficticia" if ficticia else ""
        st.error(
            f"⚠️ Ya existe una posición abierta{etq_dup_f} idéntica en **{ticker} ({direccion})** "
            "con el mismo precio, cantidad y hora. Cambia algún valor o elige **➕ Promediar con posición abierta**."
        )
        return {
            "es_promediar": False,
            "pos_objetivo": None,
            "qty_total": float(cantidad),
            "px_prom": float(precio_entrada),
            "permitir": False,
            "existentes": existentes,
        }

    return {
        "es_promediar": False,
        "pos_objetivo": None,
        "qty_total": float(cantidad),
        "px_prom": float(precio_entrada),
        "permitir": True,
        "existentes": existentes,
    }


def _escribir_condiciones_en_session_state(
    prefijo_key: str,
    cond: dict | None,
    marco_default: str = "5m",
) -> None:
    """Escribe explícitamente todos los campos del editor en session_state para emitir setValue al navegador."""
    cond_n = normalizar_condiciones_cierre(cond)
    opc_marcos = list(MARCOS_EVAL_CONDICION)
    marco_def = cond_n["marco_eval"] or (
        marco_default if marco_default in opc_marcos else "5m"
    )
    if marco_def not in opc_marcos:
        marco_def = "5m"
    logica_lbl = (
        "Y (todas a la vez)" if cond_n["logica"] == "Y" else "O (la primera que se cumpla)"
    )
    st.session_state[f"{prefijo_key}_activa"] = bool(cond_n["activa"])
    if not bool(cond_n["activa"]):
        # No escribir claves hijas cuando el bloque no se va a renderizar:
        # en Streamlit quedarían como claves fantasma de session_state que sobrescriben futuros defaults.
        for _suf in _COND_KEYS_SUFIJOS:
            if _suf != "activa":
                st.session_state.pop(f"{prefijo_key}_{_suf}", None)
        return
    st.session_state[f"{prefijo_key}_marco"] = marco_def
    st.session_state[f"{prefijo_key}_logica"] = logica_lbl
    st.session_state[f"{prefijo_key}_desac"] = bool(cond_n["en_desacelerando"])
    st.session_state[f"{prefijo_key}_neutral"] = bool(cond_n["en_neutral"])
    st.session_state[f"{prefijo_key}_contraria"] = bool(cond_n["en_senal_contraria"])
    st.session_state[f"{prefijo_key}_quiebre"] = bool(cond_n["en_quiebre_brusco"])
    st.session_state[f"{prefijo_key}_use_conf"] = bool(cond_n["usar_confluencia_min"])
    st.session_state[f"{prefijo_key}_conf_min"] = float(cond_n["confluencia_min"])
    st.session_state[f"{prefijo_key}_use_imp"] = bool(cond_n["usar_impulso_min"])
    st.session_state[f"{prefijo_key}_imp_min"] = max(1.0, float(cond_n["impulso_min"]))
    st.session_state[f"{prefijo_key}_solo_gan"] = bool(cond_n["solo_en_ganancia"])


def _render_editor_condiciones_cierre(
    *,
    prefijo_key: str,
    valor_inicial: dict | None,
    direccion: str,
    precio_entrada: float,
    precio_actual_ref: float | None,
    ticker: str,
    marco_default: str,
    motor_por_tk_marco: dict | None,
    cuadro_est: pd.DataFrame | None,
    marco_activo: str,
    advisor_activo,
    datos_mtf_raw: dict | None,
    modo_replay: bool,
    desaceleracion_activa: bool,
    forzar_sincronizacion: bool = False,
) -> tuple[dict, list[str]]:
    """Renderiza el editor de cierre condicional por motor Warren (con confirmación obligatoria y marco seleccionable)."""
    cond_ini = normalizar_condiciones_cierre(valor_inicial)
    opc_marcos = list(MARCOS_EVAL_CONDICION)
    marco_def = cond_ini["marco_eval"] or (
        marco_default if marco_default in opc_marcos else "5m"
    )
    if marco_def not in opc_marcos:
        marco_def = "5m"
    opc_log = ["O (la primera que se cumpla)", "Y (todas a la vez)"]
    k_mem = f"_mem_cond_{prefijo_key}"

    if forzar_sincronizacion:
        _escribir_condiciones_en_session_state(
            prefijo_key, cond_ini, marco_default=marco_def
        )
        cond_mem_init = dict(cond_ini)
        cond_mem_init["marco_eval"] = marco_def
        st.session_state[k_mem] = cond_mem_init
        cond_base = cond_mem_init
    else:
        mem_prev = st.session_state.get(k_mem)
        cond_base = (
            normalizar_condiciones_cierre(mem_prev)
            if isinstance(mem_prev, dict)
            else cond_ini
        )
        st.session_state[f"{prefijo_key}_activa"] = bool(
            st.session_state.get(f"{prefijo_key}_activa", cond_base["activa"])
        )

    marco_base = cond_base["marco_eval"] or marco_def
    if marco_base not in opc_marcos:
        marco_base = marco_def
    logica_base = opc_log[1] if cond_base["logica"] == "Y" else opc_log[0]

    activa = st.checkbox(
        "⚡ Activar cierre por condiciones del motor Warren",
        key=f"{prefijo_key}_activa",
        help=(
            "Evalúa en vivo el Veredicto, la Confluencia (Score_Total), el Impulso % y el Quiebre brusco "
            "del motor Warren en el marco temporal que elijas. Al cumplirse, propone el cierre automático para tu confirmación."
        ),
    )
    if not activa:
        cond_off = dict(cond_base)
        cond_off["activa"] = False
        cond_off["marco_eval"] = marco_base
        st.session_state[k_mem] = dict(cond_off)
        for _suf in _COND_KEYS_SUFIJOS:
            if _suf != "activa":
                st.session_state.pop(f"{prefijo_key}_{_suf}", None)
        return cond_off, []

    if not forzar_sincronizacion:
        marco_cur = st.session_state.get(f"{prefijo_key}_marco")
        st.session_state[f"{prefijo_key}_marco"] = (
            marco_cur if marco_cur in opc_marcos else marco_base
        )
        log_cur = st.session_state.get(f"{prefijo_key}_logica")
        st.session_state[f"{prefijo_key}_logica"] = (
            log_cur if log_cur in opc_log else logica_base
        )
        st.session_state[f"{prefijo_key}_desac"] = bool(
            st.session_state.get(f"{prefijo_key}_desac", cond_base["en_desacelerando"])
        )
        st.session_state[f"{prefijo_key}_neutral"] = bool(
            st.session_state.get(f"{prefijo_key}_neutral", cond_base["en_neutral"])
        )
        st.session_state[f"{prefijo_key}_contraria"] = bool(
            st.session_state.get(f"{prefijo_key}_contraria", cond_base["en_senal_contraria"])
        )
        st.session_state[f"{prefijo_key}_quiebre"] = bool(
            st.session_state.get(f"{prefijo_key}_quiebre", cond_base["en_quiebre_brusco"])
        )
        st.session_state[f"{prefijo_key}_use_conf"] = bool(
            st.session_state.get(f"{prefijo_key}_use_conf", cond_base["usar_confluencia_min"])
        )
        conf_cur = st.session_state.get(
            f"{prefijo_key}_conf_min", float(cond_base["confluencia_min"])
        )
        if conf_cur is None:
            conf_cur = float(cond_base["confluencia_min"])
        st.session_state[f"{prefijo_key}_conf_min"] = max(
            -10.0, min(20.0, float(conf_cur))
        )
        st.session_state[f"{prefijo_key}_use_imp"] = bool(
            st.session_state.get(f"{prefijo_key}_use_imp", cond_base["usar_impulso_min"])
        )
        imp_cur = st.session_state.get(
            f"{prefijo_key}_imp_min", max(1.0, float(cond_base["impulso_min"]))
        )
        if imp_cur is None:
            imp_cur = max(1.0, float(cond_base["impulso_min"]))
        st.session_state[f"{prefijo_key}_imp_min"] = max(
            1.0, min(100.0, float(imp_cur))
        )
        st.session_state[f"{prefijo_key}_solo_gan"] = bool(
            st.session_state.get(f"{prefijo_key}_solo_gan", cond_base["solo_en_ganancia"])
        )

    dir_norm = str(direccion or "LONG").strip().upper()
    etq_desac = "COMPRA DESACELERANDO" if dir_norm == "LONG" else "VENTA DESACELERANDO"
    etq_contra = "Señal contraria (VENTA)" if dir_norm == "LONG" else "Señal contraria (COMPRA)"

    ca1, ca2 = st.columns(2)
    marco_sel = ca1.selectbox(
        "Marco temporal a evaluar",
        options=opc_marcos,
        key=f"{prefijo_key}_marco",
        help="Timeframe del motor Warren que vigilará esta condición de salida (independiente del marco del tablero).",
    )
    logica_sel = ca2.selectbox(
        "Combinación de reglas",
        options=opc_log,
        key=f"{prefijo_key}_logica",
    )

    cv1, cv2 = st.columns(2)
    en_desac = cv1.checkbox(
        f"Veredicto {etq_desac}",
        key=f"{prefijo_key}_desac",
    )
    en_neutral = cv2.checkbox(
        "Veredicto NEUTRAL",
        key=f"{prefijo_key}_neutral",
    )
    cv3, cv4 = st.columns(2)
    en_contra = cv3.checkbox(
        etq_contra,
        key=f"{prefijo_key}_contraria",
    )
    en_quiebre = cv4.checkbox(
        "Quiebre brusco de tendencia",
        key=f"{prefijo_key}_quiebre",
    )

    cu1, cu2 = st.columns(2)
    with cu1:
        usar_conf = st.checkbox(
            "Confluencia a favor < umbral",
            key=f"{prefijo_key}_use_conf",
        )
        conf_min = st.number_input(
            "Umbral Confluencia (Score)",
            min_value=-10.0,
            max_value=20.0,
            step=0.25,
            format="%.2f",
            disabled=not usar_conf,
            key=f"{prefijo_key}_conf_min",
        )
    with cu2:
        usar_imp = st.checkbox(
            "Impulso % < umbral",
            key=f"{prefijo_key}_use_imp",
        )
        imp_min = st.number_input(
            "Umbral Impulso (%)",
            min_value=1.0,
            max_value=100.0,
            step=5.0,
            format="%.0f",
            disabled=not usar_imp,
            key=f"{prefijo_key}_imp_min",
        )

    solo_gan = st.checkbox(
        "Solo activar si la posición está en ganancia",
        key=f"{prefijo_key}_solo_gan",
    )
    st.caption(
        "🔔 Al cumplirse en vivo, la app prepara el cierre automático (pantalla + `ntfy`) esperando tu confirmación."
    )

    cond_res = normalizar_condiciones_cierre(
        {
            "activa": True,
            "marco_eval": marco_sel,
            "accion": "confirmar",
            "logica": "Y" if logica_sel.startswith("Y") else "O",
            "en_desacelerando": en_desac,
            "en_neutral": en_neutral,
            "en_senal_contraria": en_contra,
            "en_quiebre_brusco": en_quiebre,
            "usar_confluencia_min": usar_conf,
            "confluencia_min": float(conf_min),
            "usar_impulso_min": usar_imp,
            "impulso_min": float(imp_min),
            "solo_en_ganancia": solo_gan,
        }
    )
    st.session_state[k_mem] = dict(cond_res)

    errores_cond = PositionManager.validar_condiciones_cierre(cond_res)
    for err_c in errores_cond:
        st.error(f"⚠️ {err_c}")

    if not errores_cond:
        for aviso_c in PositionManager.advertencias_condiciones_cierre(cond_res):
            st.info(f"ℹ️ {aviso_c}")

    if not desaceleracion_activa and (en_desac or en_quiebre or usar_imp):
        st.caption(
            "ℹ️ *DESACELERANDO*, *Impulso %* y *Quiebre brusco* dependen de **Detección de Desaceleración** "
            "(actívala en **🔧 Ajustes Avanzados** para recibir esas métricas)."
        )

    fila_motor = _obtener_fila_motor_para_preview(
        ticker=ticker,
        marco=marco_sel,
        motor_por_tk_marco=motor_por_tk_marco,
        cuadro_est=cuadro_est,
        marco_activo=marco_activo,
        advisor_activo=advisor_activo,
        datos_mtf_raw=datos_mtf_raw,
        modo_replay=modo_replay,
    )
    if not errores_cond and isinstance(fila_motor, dict):
        imp_pct_prev = _extraer_impulso_pct_de_fila_motor(fila_motor, dir_norm)
        score_raw = fila_motor.get("Score_Total")
        try:
            score_prev = float(score_raw) if score_raw is not None and np.isfinite(float(score_raw)) else None
        except (TypeError, ValueError):
            score_prev = None
        ev_prev = PositionManager.evaluar_condiciones_cierre_motor(
            direccion=dir_norm,
            precio_entrada=float(precio_entrada),
            condiciones_cierre=cond_res,
            veredicto_motor=str(fila_motor.get("Veredicto", "-")),
            confluencia_motor=score_prev,
            impulso_pct_motor=imp_pct_prev,
            quiebre_brusco=bool(fila_motor.get("Quiebre_Brusco", False)),
            estado_previo_motor=str(fila_motor.get("Estado_Previo", "") or ""),
            precio_actual=precio_actual_ref,
        )
        if ev_prev["cumplida"]:
            mot_txt = " · ".join(ev_prev["motivos_cumplidos"])
            st.warning(
                f"⚠️ Con el estado actual del motor de **{ticker}** ({marco_sel}), esta condición "
                f"**ya se cumple ahora mismo**: {mot_txt} (al guardar aparecerá lista para confirmar cierre)."
            )

    return cond_res, errores_cond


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


class TabPosicionesView:
    """Renderiza la pestaña 6️⃣ Posiciones con barrido post-entrada de SL/TP y diario real."""

    @staticmethod
    def _estilo_pnl_col(val):
        txt = str(val or "").strip()
        if txt.startswith("+"):
            return "color: #4caf50; font-weight: 700;"
        if txt.startswith("-") and txt != "-":
            return "color: #ef5350; font-weight: 700;"
        return ""

    @staticmethod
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

    @staticmethod
    def _estilo_tipo_col(val) -> str:
        txt = str(val or "")
        if "Ficticia" in txt:
            return "background-color: #4a235a; color: #f3e5f5; font-weight: 700;"
        return "color: #b0bec5;"

    def render(
        self,
        *,
        params: dict,
        datos_mtf_raw: dict | None,
        cuadro_est: pd.DataFrame | None,
        evaluaciones_abiertas: list[dict],
        posiciones_cerradas: list[dict],
        resumen_portafolio: dict,
        modo_replay: bool = False,
        motor_por_tk_marco: dict | None = None,
        advisor_activo=None,
        limite_diario: dict | None = None,
        datos_mtf: dict | None = None,
        replay_ts_iso: str | None = None,
    ) -> None:
        st.subheader("💼 Posiciones Activas y Diario de Operaciones")
        desac_activa_cfg = bool(params.get("deteccion_desaceleracion_activa", True))
        marco_activo_cfg = str(params.get("marco", "5m") or "5m")
        replay_ficticias = bool(
            modo_replay and params.get("replay_operaciones_ficticias", False)
        )
        replay_ts_iso_eff = (
            str(replay_ts_iso or params.get("replay_ts_iso") or "").strip() or None
        )
        etq_replay_ny = ""
        if modo_replay and replay_ts_iso_eff:
            try:
                etq_replay_ny = (
                    pd.Timestamp(replay_ts_iso_eff)
                    .tz_convert("America/New_York")
                    .strftime("%Y-%m-%d %H:%M NY")
                )
            except Exception:
                etq_replay_ny = replay_ts_iso_eff
        if limite_diario is None:
            limite_diario = PositionManager.evaluar_limite_perdida_diaria(
                evaluaciones_abiertas,
                posiciones_cerradas,
                capital_cuenta=float(params.get("capital", 25000.0)),
                activo=bool(
                    params.get("gestion_riesgo_activa", True)
                    and params.get("limite_perdida_diaria_activo", False)
                ),
                tipo_limite=str(params.get("limite_perdida_diaria_tipo", "%")),
                valor_limite=float(params.get("limite_perdida_diaria_valor", 2.0)),
                max_perdidas_seguidas=int(params.get("limite_perdidas_seguidas", 0)),
                incluir_flotante=bool(params.get("limite_perdida_incluir_flotante", True)),
            )
        limite_diario_alcanzado = bool(
            isinstance(limite_diario, dict) and limite_diario.get("alcanzado")
        )

        if modo_replay and replay_ficticias:
            st.info(
                f"⏪ **Modo Replay + 🧪 Backtesting activo ({etq_replay_ny or 'Replay'})** — "
                "Tus posiciones reales permanecen protegidas con los últimos precios descargados. "
                "Las posiciones marcadas como **🧪 Ficticia** se abren, evalúan paso a paso y cierran usando las velas del Replay."
            )
        elif modo_replay:
            st.info(
                "⏪ **Modo Replay activo** — Tus posiciones reales se muestran con los últimos precios descargados "
                "(sin mezclarse con las velas históricas del Replay). El auto-refresco y las notificaciones `ntfy` "
                "permanecen en pausa hasta volver a **⏹️ Vivo**, momento en que se barrerán todas las velas posteriores a la entrada."
            )

        slot_fb = st.empty()
        fb = st.session_state.pop("_posiciones_feedback", None)
        if isinstance(fb, (tuple, list)) and len(fb) == 2:
            nivel, msg = fb
            if nivel == "success":
                slot_fb.success(msg)
            elif nivel == "warning":
                slot_fb.warning(msg)
            elif nivel == "error":
                slot_fb.error(msg)
            else:
                slot_fb.info(msg)
        else:
            slot_fb.empty()

        # 1) Alertas críticas de salida (barrido SL/TP + condiciones del motor Warren)
        alertas_criticas = [
            ev
            for ev in evaluaciones_abiertas
            if ev.get("evento_critico")
            in ("SL_TOCADO", "TP_TOCADO", "SL_Y_TP_MISMA_VELA", "CONDICION_CIERRE")
        ]
        if alertas_criticas:
            hay_cond_al = any(ev.get("evento_critico") == "CONDICION_CIERRE" for ev in alertas_criticas)
            titulo_alertas = (
                "#### 🚨 Alertas de salida detectadas (SL / TP / Condiciones del motor)"
                if hay_cond_al
                else "#### 🚨 Toques de SL / TP detectados (barrido de velas post-entrada)"
            )
            st.markdown(titulo_alertas)
            for ev in alertas_criticas:
                pid = ev["id"]
                tk = ev["ticker"]
                dir_txt = ev["direccion"]
                es_fict_al = bool(ev.get("ficticia", False))
                pref_fict_al = "🧪 [Ficticia] " if es_fict_al else ""
                crit = ev["evento_critico"]
                p_act = ev.get("precio_actual")
                ult_ts = ev.get("ultima_vela_ts") or None
                nota_cierre_al = None

                if crit == "SL_Y_TP_MISMA_VELA":
                    st.error(
                        f"⚠️ {pref_fict_al}**{tk} ({dir_txt})** cruzó tanto tu **SL ({_fmt_precio_md(ev.get('sl'))})** como tu "
                        f"**TP ({_fmt_precio_md(ev.get('tp'))})** en la misma vela **{ev.get('sl_tocado_etq')}** "
                        f"(precio actual: {_fmt_precio_md(p_act)}). Verifica tu ejecución real en el bróker."
                    )
                    motivo_sug = "SL"
                    precio_sug = float(ev.get("sl") or p_act or ev["precio_entrada"])
                    nivel_ignorar = "AMBOS"
                elif crit == "SL_TOCADO":
                    extr_txt = "mínimo" if dir_txt == "LONG" else "máximo"
                    reb_txt = " — **el precio rebotó después**" if ev.get("reboto_tras_sl") else ""
                    ext_vela = ev.get("sl_extremo_vela")
                    ext_global = ev.get("sl_extremo")
                    if (
                        ext_vela is not None
                        and ext_global is not None
                        and abs(float(ext_vela) - float(ext_global)) >= 0.005
                    ):
                        detalle_ext = (
                            f"{extr_txt} vela {_fmt_precio_md(ext_vela)} · "
                            f"{extr_txt} posterior {_fmt_precio_md(ext_global)}"
                        )
                    else:
                        detalle_ext = f"{extr_txt} vela {_fmt_precio_md(ext_vela if ext_vela is not None else ext_global)}"
                    st.error(
                        f"🚨 {pref_fict_al}**{tk} ({dir_txt})** cruzó tu **SL ({_fmt_precio_md(ev.get('sl'))})** en la vela "
                        f"**{ev.get('sl_tocado_etq')}** ({detalle_ext} · "
                        f"precio actual {_fmt_precio_md(p_act)}{reb_txt})."
                    )
                    motivo_sug = "Breakeven" if ev.get("en_breakeven") else "SL"
                    precio_sug = float(ev.get("sl") or p_act or ev["precio_entrada"])
                    nivel_ignorar = "SL"
                elif crit == "TP_TOCADO":
                    extr_txt = "máximo" if dir_txt == "LONG" else "mínimo"
                    ret_txt = " — **el precio retrocedió después**" if ev.get("retrocedio_tras_tp") else ""
                    ext_vela = ev.get("tp_extremo_vela")
                    ext_global = ev.get("tp_extremo")
                    if (
                        ext_vela is not None
                        and ext_global is not None
                        and abs(float(ext_vela) - float(ext_global)) >= 0.005
                    ):
                        detalle_ext = (
                            f"{extr_txt} vela {_fmt_precio_md(ext_vela)} · "
                            f"{extr_txt} posterior {_fmt_precio_md(ext_global)}"
                        )
                    else:
                        detalle_ext = f"{extr_txt} vela {_fmt_precio_md(ext_vela if ext_vela is not None else ext_global)}"
                    st.success(
                        f"🎯 {pref_fict_al}**{tk} ({dir_txt})** alcanzó tu **TP ({_fmt_precio_md(ev.get('tp'))})** en la vela "
                        f"**{ev.get('tp_tocado_etq')}** ({detalle_ext} · "
                        f"precio actual {_fmt_precio_md(p_act)}{ret_txt})."
                    )
                    motivo_sug = "TP"
                    precio_sug = float(ev.get("tp") or p_act or ev["precio_entrada"])
                    nivel_ignorar = "TP"
                else:
                    motivos_c = list(ev.get("condicion_motivos") or [])
                    detalle_c = " · ".join(motivos_c) if motivos_c else str(ev.get("condicion_resumen", "Condición"))
                    marco_c = ev.get("condicion_marco") or ev.get("marco", marco_activo_cfg)
                    st.warning(
                        f"⚡ {pref_fict_al}**{tk} ({dir_txt})** cumplió tu condición de salida en **{marco_c}** "
                        f"(`{ev.get('condicion_logica', 'O')}`): **{detalle_c}** "
                        f"(precio actual {_fmt_precio_md(p_act)})."
                    )
                    motivo_sug = "Condición"
                    precio_sug = float(p_act or ev["precio_entrada"])
                    nivel_ignorar = "CONDICION"
                    nota_base_al = str(ev.get("nota", "") or "").strip()
                    tag_c = f"Condición ({marco_c}): {detalle_c}"
                    nota_cierre_al = f"{nota_base_al} | {tag_c}" if nota_base_al else tag_c

                ca1, ca2, ca3 = st.columns([1.2, 1.5, 1.5])
                with ca1:
                    precio_cierre_alerta = st.number_input(
                        f"Precio {'simulado' if es_fict_al else 'real'} de cierre ({tk})",
                        min_value=0.01,
                        value=max(0.01, round(precio_sug, 2)),
                        step=0.05,
                        format="%.2f",
                        key=f"pos_alert_px_{pid}",
                    )
                with ca2:
                    st.markdown("<div style='height: 28px;'></div>", unsafe_allow_html=True)
                    if st.button(
                        f"✅ Confirmar cierre por {motivo_sug}",
                        key=f"pos_alert_confirm_{pid}",
                        type="primary",
                        use_container_width=True,
                    ):
                        if motivo_sug == "TP":
                            ts_evento = ev.get("tp_tocado_ts")
                        elif motivo_sug == "Condición":
                            ts_evento = (
                                replay_ts_iso_eff
                                if (modo_replay and es_fict_al and replay_ts_iso_eff)
                                else (
                                    ult_ts
                                    or datetime.now(TZ_NY).replace(microsecond=0).isoformat()
                                )
                            )
                        else:
                            ts_evento = ev.get("sl_tocado_ts")
                        cerr = PositionManager.cerrar_posicion(
                            pid,
                            precio_salida=float(precio_cierre_alerta),
                            motivo_cierre=motivo_sug,
                            salida_ts=ts_evento or ult_ts,
                            nota=nota_cierre_al,
                        )
                        if cerr:
                            st.session_state["_posiciones_feedback"] = (
                                "success",
                                f"✅ {pref_fict_al}Posición **{tk}** cerrada por **{motivo_sug}** a {_fmt_precio_md(precio_cierre_alerta)} "
                                f"(PnL: {_fmt_signed_usd_md(cerr.get('pnl_usd_realizado'))} · {_fmt_r(cerr.get('r_realizado'))}).",
                            )
                        _rerun_app()
                with ca3:
                    st.markdown("<div style='height: 28px;'></div>", unsafe_allow_html=True)
                    etq_ignorar = (
                        "👁️ Mantener abierta (ignorar vela)"
                        if nivel_ignorar == "CONDICION"
                        else "👁️ Mantener abierta (ignorar toque)"
                    )
                    help_ignorar = (
                        "Ignora esta alerta de condición en la vela actual; volverá a avisarte si persiste en una vela nueva."
                        if nivel_ignorar == "CONDICION"
                        else "Marca este toque previo como revisado; volverá a avisarte solo si una nueva vela cruza el nivel."
                    )
                    if st.button(
                        etq_ignorar,
                        key=f"pos_alert_ignore_{pid}",
                        use_container_width=True,
                        help=help_ignorar,
                    ):
                        if nivel_ignorar == "CONDICION":
                            PositionManager.ignorar_condicion_cierre(
                                pid,
                                hasta_ts_iso=ult_ts,
                            )
                            st.session_state["_posiciones_feedback"] = (
                                "info",
                                f"👁️ Alerta de condición en **{tk}** ignorada para la vela actual. Volverá a evaluarse en la siguiente vela.",
                            )
                        else:
                            PositionManager.ignorar_toque_nivel(
                                pid,
                                nivel=nivel_ignorar,
                                hasta_ts_iso=ult_ts,
                            )
                            st.session_state["_posiciones_feedback"] = (
                                "info",
                                f"👁️ Toque previo de **{tk}** ignorado. Se vigilarán solo las velas nuevas posteriores.",
                            )
                        _rerun_app()
            st.divider()

        # 2) KPIs de posiciones abiertas
        k1, k2, k3, k4 = st.columns(4)
        n_ab = int(resumen_portafolio.get("n_abiertas", 0))
        n_fict_ab = sum(1 for e in evaluaciones_abiertas if bool(e.get("ficticia", False)))
        n_al_sltp = int(resumen_portafolio.get("n_alertas_sl_tp", 0))
        n_al_cond = int(resumen_portafolio.get("n_alertas_condicion", 0))
        n_al_tot = int(resumen_portafolio.get("n_alertas_salida", n_al_sltp + n_al_cond))
        partes_delta_ab = []
        if n_al_tot > 0:
            if n_al_cond > 0 and n_al_sltp == 0:
                partes_delta_ab.append(f"⚡ {n_al_cond} alerta(s) condición")
            elif n_al_cond > 0:
                partes_delta_ab.append(f"⚠️ {n_al_tot} alerta(s) salida")
            else:
                partes_delta_ab.append(f"⚠️ {n_al_sltp} alerta(s) SL/TP")
        if n_fict_ab > 0:
            partes_delta_ab.append(f"🧪 {n_fict_ab} ficticia(s)")
        delta_ab = " · ".join(partes_delta_ab) if partes_delta_ab else None
        _metric_sin_flecha(
            k1,
            "Posiciones Abiertas",
            f"{n_ab}",
            delta=delta_ab,
            delta_color="inverse" if n_al_tot > 0 else "off",
        )
        pnl_fl = float(resumen_portafolio.get("pnl_flotante_usd", 0.0))
        _metric_sin_flecha(k2, "PnL Flotante", _fmt_signed_usd(pnl_fl) if n_ab > 0 else "$0.00")
        riesgo_ab = float(resumen_portafolio.get("riesgo_abierto_usd", 0.0))
        riesgo_ab_pct = float(resumen_portafolio.get("riesgo_abierto_pct", 0.0))
        gestion_riesgo_activa = bool(params.get("gestion_riesgo_activa", True))
        _metric_sin_flecha(
            k3,
            "Riesgo Abierto Real",
            f"${riesgo_ab:,.2f}",
            delta=(f"{riesgo_ab_pct:.2f}% cuenta" if (n_ab > 0 and gestion_riesgo_activa) else None),
            delta_color="inverse" if riesgo_ab_pct > 2.0 else "off",
        )
        inv_tot = float(resumen_portafolio.get("inversion_total_usd", 0.0))
        cap_disp_tot = float(
            resumen_portafolio.get(
                "capital_disponible_usd",
                max(0.0, float(params.get("capital", 25000.0)) - inv_tot),
            )
        )
        deficit_cap_tot = float(resumen_portafolio.get("deficit_capital_usd", 0.0))
        delta_inv = None
        if gestion_riesgo_activa:
            delta_inv = (
                f"Déficit: -${deficit_cap_tot:,.2f}"
                if deficit_cap_tot > 0.01
                else f"Disponible: ${cap_disp_tot:,.2f}"
            )
        _metric_sin_flecha(
            k4,
            "Capital Invertido",
            f"${inv_tot:,.2f}",
            delta=delta_inv,
            delta_color="inverse" if (deficit_cap_tot > 0.01 or (cap_disp_tot <= 0.01 and n_ab > 0)) else "off",
        )

        cond_tpl_default = IntradayStateManager._parsear_condiciones_cierre_default(
            st.session_state.get(
                "condiciones_cierre_default",
                params.get("condiciones_cierre_default", CONDICIONES_CIERRE_DEFAULT),
            )
        )
        tpl_ver_actual = int(st.session_state.get("_pos_cond_tpl_ver", 0))
        chunckie_cond_ver = int(st.session_state.get("_pos_cond_chunckie_ver", 0))

        # 3) Tabla de posiciones abiertas y gestión rápida
        if not evaluaciones_abiertas:
            st.info(
                "No tienes posiciones abiertas en este momento. Puedes registrar una abajo desde una señal del radar o de forma manual."
            )
        else:
            st.markdown("#### 📌 Posiciones Abiertas")
            filas_ab_todas = []
            for ev in evaluaciones_abiertas:
                mfe_txt = _fmt_signed_pct(ev.get("mfe_pct")) if ev.get("mfe_pct") is not None else "-"
                mae_txt = f"-{float(ev['mae_pct']):.2f}%" if ev.get("mae_pct") is not None else "-"
                filas_ab_todas.append(
                    {
                        "Ticker": ev["ticker"],
                        "Tipo": "🧪 Ficticia" if ev.get("ficticia") else "Real",
                        "Dir.": ev["direccion"],
                        "Entrada NY": _fmt_fecha_ny(ev.get("entrada_ts", "")),
                        "Setup": ev.get("setup", "-"),
                        "Cant.": _fmt_qty(ev.get("cantidad")),
                        "Entrada": _fmt_precio(ev.get("precio_entrada")),
                        "Actual": _fmt_precio(ev.get("precio_actual")),
                        "SL": _fmt_precio(ev.get("sl")),
                        "TP": _fmt_precio(ev.get("tp")),
                        "PnL $": _fmt_signed_usd(ev.get("pnl_usd")),
                        "PnL %": _fmt_signed_pct(ev.get("pnl_pct")),
                        "R": _fmt_r(ev.get("r_actual")),
                        "Riesgo $": _fmt_precio(ev.get("riesgo_abierto_usd")),
                        "MFE / MAE": f"{mfe_txt} / {mae_txt}" if ev.get("velas_barridas", 0) > 0 else "Reciente",
                        "Veredicto": ev.get("veredicto_motor", "-"),
                        "Salida Cond.": ev.get("condicion_resumen", "-"),
                        "Estado": _etiqueta_estado_abierta(ev),
                    }
                )
            df_ab_todas = pd.DataFrame(filas_ab_todas)
            cols_ab_ctrl = list(df_ab_todas.columns)
            render_controles_tabla(
                df_ab_todas,
                key="pos_abiertas",
                columnas=cols_ab_ctrl,
                key_pag="pos_abiertas",
            )
            mask_ab = evaluar_filtros_tabla(
                df_ab_todas, key="pos_abiertas", columnas=cols_ab_ctrl
            )
            df_ab_vista = aplicar_orden_tabla(
                df_ab_todas.loc[mask_ab], key="pos_abiertas", columnas=cols_ab_ctrl
            )
            if df_ab_vista.empty:
                st.info("Ninguna posición abierta cumple los filtros actuales.")
                evs_ab_pag = []
                evento_tbl_ab = None
            else:
                pag_ab = preparar_paginacion(
                    len(df_ab_vista),
                    key="pos_abiertas",
                    permitir_todos=False,
                )
                df_ab = df_ab_vista.iloc[pag_ab["inicio"] : pag_ab["fin"]]
                evs_ab_pag = [evaluaciones_abiertas[int(i)] for i in df_ab.index.tolist()]
                styler_ab = (
                    df_ab.style.map(
                        self._estilo_pnl_col, subset=["PnL $", "PnL %", "R"]
                    )
                    .map(self._estilo_tipo_col, subset=["Tipo"])
                    .map(self._estilo_estado_col, subset=["Estado"])
                )
            col_cfg_ab = {
                "Ticker": st.column_config.TextColumn(
                    "Ticker",
                    help="Símbolo bursátil del activo de esta posición abierta.",
                ),
                "Tipo": st.column_config.TextColumn(
                    "Tipo",
                    help=(
                        "Origen de la operación:\n"
                        "- **Real**: posición registrada en modo en vivo.\n"
                        "- **🧪 Ficticia**: operación simulada de Backtesting en Modo Replay (no afecta tu límite diario real ni envía ntfy)."
                    ),
                ),
                "Dir.": st.column_config.TextColumn(
                    "Dir.",
                    help=(
                        "Dirección de la operación:\n"
                        "- **LONG**: ganas si el precio sube.\n"
                        "- **SHORT**: ganas si el precio baja."
                    ),
                ),
                "Entrada NY": st.column_config.TextColumn(
                    "Entrada NY",
                    help="Fecha y hora de apertura de la posición (huso horario de Nueva York).",
                ),
                "Setup": st.column_config.TextColumn(
                    "Setup",
                    help="Patrón o estrategia registrada al abrir la operación (ej. PULLBACK, RUPTURA, SQUEEZE).",
                ),
                "Cant.": st.column_config.TextColumn(
                    "Cant.",
                    help="Cantidad de acciones actualmente abiertas en esta posición.",
                ),
                "Entrada": st.column_config.TextColumn(
                    "Entrada",
                    width=95,
                    help="Precio promedio de entrada de la posición (en dólares).",
                ),
                "Actual": st.column_config.TextColumn(
                    "Actual",
                    width=95,
                    help="Último precio de mercado disponible para el activo (en dólares).",
                ),
                "SL": st.column_config.TextColumn(
                    "SL",
                    width=95,
                    help="Nivel actual de Stop Loss configurado (- = sin Stop Loss definido).",
                ),
                "TP": st.column_config.TextColumn(
                    "TP",
                    width=95,
                    help="Nivel objetivo de Take Profit configurado (- = sin Take Profit definido).",
                ),
                "PnL $": st.column_config.TextColumn(
                    "PnL $",
                    width=100,
                    help=(
                        "Ganancia o pérdida flotante actual en dólares frente al precio de entrada:\n"
                        "- **Verde (+)**: en ganancia · **Rojo (-)**: en pérdida."
                    ),
                ),
                "PnL %": st.column_config.TextColumn(
                    "PnL %",
                    width=85,
                    help="Variación porcentual flotante actual respecto al precio de entrada.",
                ),
                "R": st.column_config.TextColumn(
                    "R",
                    width=80,
                    help=(
                        "Resultado en múltiplos de tu riesgo inicial (1R = distancia entre Entrada y Stop Loss):\n"
                        "- **+1.00R**: ganas lo mismo que arriesgaste (relación 1:1).\n"
                        "- **+2.00R**: ganas el doble de tu riesgo.\n"
                        "- **-1.00R**: pérdida igual a tu Stop Loss inicial."
                    ),
                ),
                "Riesgo $": st.column_config.TextColumn(
                    "Riesgo $",
                    width=100,
                    help=(
                        "Pérdida máxima estimada en dólares si el precio toca tu Stop Loss actual "
                        "($0.00 si tu SL ya protege breakeven o ganancia)."
                    ),
                ),
                "MFE / MAE": st.column_config.TextColumn(
                    "MFE / MAE",
                    help=(
                        "Recorrido máximo desde tu entrada en las velas barridas:\n"
                        "- **MFE (Máximo a Favor)**: mayor % de ganancia que alcanzó la operación.\n"
                        "- **MAE (Máximo en Contra)**: mayor % de retroceso en contra que sufrió.\n"
                        "- **Reciente**: aún no hay velas posteriores cerradas."
                    ),
                ),
                "Veredicto": st.column_config.TextColumn(
                    "Veredicto",
                    help="Veredicto actual para este activo en su marco de seguimiento (COMPRA, VENTA, DESACELERANDO o NEUTRAL).",
                ),
                "Salida Cond.": st.column_config.TextColumn(
                    "Salida Cond.",
                    width="medium",
                    help="Regla de cierre condicional por motor Warren activa para esta posición (- = sin cierre condicional).",
                ),
                "Estado": st.column_config.TextColumn(
                    "Estado",
                    width="medium",
                    help=(
                        "Situación actual de la posición:\n"
                        "- **Abierta**: en curso normal.\n"
                        "- **🛡️ SL en ganancia / Breakeven**: tu Stop Loss ya protege ganancias o tu entrada.\n"
                        "- **⚡ Condición / 🚨 SL / 🎯 TP**: alerta de salida o nivel alcanzado."
                    ),
                ),
            }
            if not df_ab_vista.empty:
                with contenedor_sin_orden_cabecera("pos_abiertas"):
                    evento_tbl_ab = st.dataframe(
                        styler_ab,
                        width="stretch",
                        hide_index=True,
                        column_config=col_cfg_ab,
                        on_select="rerun",
                        selection_mode="multi-row",
                        key=f"tabla_posiciones_abiertas_p{pag_ab['pagina']}",
                    )
                render_barra_paginacion(pag_ab, etiqueta_items="posiciones")
                render_barra_guardar_cache_tabla(
                    df_ab,
                    df_ab_vista,
                    key="pos_abiertas",
                    etiqueta_origen="Posiciones Abiertas",
                )

            # Borrar posiciones abiertas seleccionadas directamente desde la tabla
            if st.session_state.pop("_pos_ab_del_reset", False):
                st.session_state["pos_ab_del_confirmar"] = False
            filas_sel_ab = list(
                getattr(getattr(evento_tbl_ab, "selection", None), "rows", None) or []
            )
            ids_ab_sel = [
                evs_ab_pag[int(idx_f)]["id"]
                for idx_f in filas_sel_ab
                if 0 <= int(idx_f) < len(evs_ab_pag)
            ]
            bd_col1, bd_col2 = st.columns([2.4, 1.2], vertical_alignment="center")
            confirmar_del_ab = False
            if ids_ab_sel:
                confirmar_del_ab = bd_col1.checkbox(
                    f"Confirmo borrar permanentemente {len(ids_ab_sel)} posición(es) abierta(s) seleccionada(s) (sin registrar en el diario)",
                    key="pos_ab_del_confirmar",
                )
            else:
                st.session_state["pos_ab_del_confirmar"] = False
                bd_col1.caption(
                    "Marca una o varias filas en la tabla superior para borrarlas permanentemente (sin registrar en el diario)."
                )
            if bd_col2.button(
                f"🗑️ Borrar posiciones seleccionadas ({len(ids_ab_sel)})",
                key="btn_borrar_pos_abiertas_sel",
                disabled=(not ids_ab_sel) or (not confirmar_del_ab),
                use_container_width=True,
                help="Elimina las posiciones abiertas marcadas en la tabla sin registrarlas en el diario de cerradas.",
            ):
                n_del_ab = PositionManager.eliminar_posiciones_abiertas(ids_ab_sel)
                st.session_state["_pos_ab_del_reset"] = True
                if st.session_state.get("pos_gestion_sel_id") in set(ids_ab_sel):
                    st.session_state["pos_gestion_sel_id"] = ""
                    st.session_state["_mem_pos_gestion_sel_id"] = ""
                st.session_state["_posiciones_feedback"] = (
                    "info",
                    f"🗑️ Se eliminaron **{n_del_ab}** posición(es) abierta(s) seleccionada(s).",
                )
                _rerun_app()

            # Aviso sutil cerca del cierre NY (15:45-16:00) si hay operaciones intradía abiertas
            ahora_eod = datetime.now(TZ_NY)
            abiertas_intradia_eod = [
                ev
                for ev in evaluaciones_abiertas
                if str(ev.get("marco", "5m") or "5m") in ("5m", "15m", "1h")
            ]
            en_ventana_eod = (
                not modo_replay
                and ahora_eod.weekday() < 5
                and dt_time(15, 45) <= ahora_eod.time() <= dt_time(16, 0)
                and len(abiertas_intradia_eod) > 0
            )
            if en_ventana_eod:
                st.warning(
                    f"⏰ Cerca del cierre de mercado NY (16:00): tienes **{len(abiertas_intradia_eod)}** "
                    "posición(es) intradía abierta(s). Puedes cerrar todo de una vez con **Cierre masivo (Flat EOD)** abajo."
                )

            # Cierre masivo (Flat EOD) a precio de mercado actual (visible directamente sin desplegable)
            if st.session_state.pop("_pos_eod_reset", False):
                st.session_state["pos_eod_confirmar"] = False
                st.session_state["pos_eod_nota"] = ""
            solo_fict_eod = True if (modo_replay and replay_ficticias) else None
            evs_objetivo_eod = (
                [ev for ev in evaluaciones_abiertas if bool(ev.get("ficticia", False))]
                if solo_fict_eod
                else evaluaciones_abiertas
            )
            cerrables_eod = [
                ev
                for ev in evs_objetivo_eod
                if ev.get("precio_actual") is not None and float(ev["precio_actual"]) > 0.0
            ]
            sin_precio_eod = [
                str(ev.get("ticker", "")).upper()
                for ev in evs_objetivo_eod
                if ev.get("precio_actual") is None or float(ev.get("precio_actual") or 0.0) <= 0.0
            ]
            pnl_est_eod = sum(
                float(ev.get("pnl_usd") or 0.0) for ev in cerrables_eod
            )
            titulo_eod = (
                f"**🧹 Cierre masivo de ficticias / Replay ({len(cerrables_eod)}/{len(evs_objetivo_eod)} ficticias abiertas · "
                f"PnL est. {_fmt_signed_usd_md(pnl_est_eod)})**"
                if solo_fict_eod
                else (
                    f"**🧹 Cierre masivo / Flat EOD ({len(cerrables_eod)}/{len(evs_objetivo_eod)} abiertas · "
                    f"PnL est. {_fmt_signed_usd_md(pnl_est_eod)})**"
                )
            )
            st.markdown(titulo_eod)
            st.caption(
                (
                    "En Replay Backtesting, este cierre masivo solo cierra tus posiciones **🧪 Ficticias** "
                    f"al precio y hora de la vela actual (**{etq_replay_ny or 'Replay'}**), sin tocar posiciones reales."
                    if solo_fict_eod
                    else "Cierra todas las posiciones abiertas con cotización vigente usando su **precio actual de mercado** "
                    "y las registra automáticamente en el Diario."
                )
            )
            if sin_precio_eod:
                st.warning(
                    f"⚠️ Sin cotización actual para **{', '.join(sin_precio_eod)}**: "
                    "esas posiciones se omitirán del cierre masivo."
                )
            eo1, eo2 = st.columns([1.2, 2.0])
            idx_mot_eod = (
                list(MOTIVOS_CIERRE_VALIDOS).index("Cierre EOD")
                if "Cierre EOD" in MOTIVOS_CIERRE_VALIDOS
                else list(MOTIVOS_CIERRE_VALIDOS).index("Manual")
            )
            motivo_eod = eo1.selectbox(
                "Motivo de cierre masivo",
                options=list(MOTIVOS_CIERRE_VALIDOS),
                index=idx_mot_eod,
                key="pos_eod_motivo",
            )
            nota_eod = eo2.text_input(
                "Nota adicional (opcional)",
                placeholder="Ej: Flat EOD antes de las 16:00 NY",
                key="pos_eod_nota",
            )
            confirmar_eod = False
            if cerrables_eod:
                n_fict_eod = sum(1 for e in cerrables_eod if bool(e.get("ficticia", False)))
                tag_fict_eod = (
                    " ficticia(s) al precio del Replay"
                    if solo_fict_eod
                    else (
                        f" (incluye {n_fict_eod} 🧪 ficticia(s))"
                        if n_fict_eod > 0
                        else " a precio de mercado actual"
                    )
                )
                confirmar_eod = st.checkbox(
                    f"Confirmo cerrar {len(cerrables_eod)} posición(es) abierta(s){tag_fict_eod} "
                    f"(PnL est. {_fmt_signed_usd(pnl_est_eod)})",
                    value=False,
                    key="pos_eod_confirmar",
                )
            lbl_btn_eod = (
                f"🧹 Cerrar ficticias abiertas ({len(cerrables_eod)})"
                if solo_fict_eod
                else f"🧹 Cerrar todas las abiertas ({len(cerrables_eod)})"
            )
            if st.button(
                lbl_btn_eod,
                key="btn_cerrar_todas_eod",
                type="primary",
                disabled=(not cerrables_eod) or (not confirmar_eod),
                use_container_width=True,
            ):
                ts_cierre_eod = (
                    replay_ts_iso_eff
                    if (solo_fict_eod and replay_ts_iso_eff)
                    else (
                        None
                        if solo_fict_eod
                        else datetime.now(TZ_NY).replace(microsecond=0).isoformat()
                    )
                )
                res_eod = PositionManager.cerrar_todas_posiciones_abiertas(
                    evs_objetivo_eod,
                    motivo_cierre=motivo_eod,
                    salida_ts=ts_cierre_eod,
                    nota=nota_eod,
                    solo_con_precio_mercado=True,
                    solo_ficticias=solo_fict_eod,
                )
                st.session_state["_pos_eod_reset"] = True
                n_c_eod = int(res_eod.get("n_cerradas", 0))
                n_o_eod = int(res_eod.get("n_omitidas", 0))
                pnl_c_eod = float(res_eod.get("pnl_total_usd", 0.0))
                if n_c_eod > 0:
                    suf_om = (
                        f" · Omitidas sin precio: {', '.join(o['ticker'] for o in res_eod['omitidas'])}"
                        if n_o_eod > 0
                        else ""
                    )
                    st.session_state["_posiciones_feedback"] = (
                        "success",
                        f"🧹 **Cierre masivo ({motivo_eod})**: cerradas **{n_c_eod}** posición(es) · "
                        f"PnL neto realizado: **{_fmt_signed_usd_md(pnl_c_eod)}**{suf_om}.",
                    )
                else:
                    st.session_state["_posiciones_feedback"] = (
                        "warning",
                        "⚠️ No se pudo cerrar ninguna posición abierta por falta de precio de mercado actual.",
                    )
                _rerun_app()

            st.divider()

            # Panel de gestión rápida de la posición seleccionada
            st.markdown("#### ⚙️ Gestionar Posición Abierta")
            etiquetas_base = [
                (
                    ev["id"],
                    f"{'🧪 [Ficticia] ' if ev.get('ficticia') else ''}{ev['ticker']} · {ev['direccion']} ({_fmt_qty(ev['cantidad'])} @ "
                    f"{_fmt_precio(ev['precio_entrada'])} · SL {_fmt_precio(ev.get('sl'))} · "
                    f"TP {_fmt_precio(ev.get('tp'))} · {_fmt_fecha_ny(ev.get('entrada_ts', ''))})",
                )
                for ev in evaluaciones_abiertas
            ]
            conteo_etq: dict[str, int] = {}
            for _, etq_b in etiquetas_base:
                conteo_etq[etq_b] = conteo_etq.get(etq_b, 0) + 1
            opciones_pos = {
                "": "— Ninguna posición seleccionada —",
                **{
                    pid: (f"{etq_b} · #{pid[-4:]}" if conteo_etq[etq_b] > 1 else etq_b)
                    for pid, etq_b in etiquetas_base
                },
            }
            def _sync_mem_pos_gestion_sel() -> None:
                st.session_state["_mem_pos_gestion_sel_id"] = str(
                    st.session_state.get("pos_gestion_sel_id", "") or ""
                )

            mem_sel = str(st.session_state.get("_mem_pos_gestion_sel_id", "") or "")
            cur_sel = str(st.session_state.get("pos_gestion_sel_id", "") or "")
            target_sel = (
                mem_sel
                if mem_sel in opciones_pos
                else (cur_sel if cur_sel in opciones_pos else "")
            )
            fmt_sig_pos = tuple(opciones_pos.items())
            prev_sig_pos = st.session_state.get("_sig_pos_gestion_sel_id")
            if (
                "pos_gestion_sel_id" not in st.session_state
                or st.session_state.get("pos_gestion_sel_id") != target_sel
                or prev_sig_pos != fmt_sig_pos
            ):
                st.session_state["pos_gestion_sel_id"] = target_sel
            st.session_state["_sig_pos_gestion_sel_id"] = fmt_sig_pos
            pos_sel_id = st.selectbox(
                "Selecciona una posición abierta:",
                options=list(opciones_pos.keys()),
                format_func=lambda pid: opciones_pos[pid],
                key="pos_gestion_sel_id",
                on_change=_sync_mem_pos_gestion_sel,
            )
            st.session_state["_mem_pos_gestion_sel_id"] = str(pos_sel_id or "")
            ev_sel = (
                next((e for e in evaluaciones_abiertas if e["id"] == pos_sel_id), None)
                if pos_sel_id
                else None
            )
            if ev_sel is None:
                st.caption(
                    "Selecciona una posición abierta arriba si deseas cerrarla, editar niveles o aplicar Trailing Stop."
                )
            else:
                ult_ts_sel = ev_sel.get("ultima_vela_ts") or None
                p_act_sel = ev_sel.get("precio_actual")
                dir_sel_e = str(ev_sel.get("direccion", "LONG")).upper()
                es_fict_sel = bool(ev_sel.get("ficticia", False))
                pref_fict_sel = "🧪 [Ficticia] " if es_fict_sel else ""
                p_ent_sel = float(ev_sel["precio_entrada"])
                qty_abierta_sel = float(ev_sel.get("cantidad") or 0.0)
                marco_sel_e = str(ev_sel.get("marco", marco_activo_cfg) or marco_activo_cfg)
                if es_fict_sel:
                    st.info(
                        "🧪 **Operación Ficticia (Backtesting)** — Al cerrar o editar esta posición "
                        f"se conservará su marca de ficticia{' (hora de cierre: ' + etq_replay_ny + ')' if (modo_replay and etq_replay_ny) else ''}."
                    )

                # Vista rápida del motor Warren para esta posición (sin salir de la pestaña)
                ver_m_q = str(ev_sel.get("veredicto_motor", "-") or "-")
                conf_m_q = ev_sel.get("confluencia_motor")
                imp_m_q = str(ev_sel.get("impulso_motor", "-") or "-")
                imp_pct_m_q = ev_sel.get("impulso_pct_motor")
                marco_m_q = str(ev_sel.get("condicion_marco") or marco_sel_e)
                score_m_txt = f"{float(conf_m_q):+.2f}" if conf_m_q is not None else "-"
                imp_m_txt = (
                    f"{float(imp_pct_m_q):.0f}% ({imp_m_q})"
                    if imp_pct_m_q is not None
                    else imp_m_q
                )
                if ev_sel.get("condicion_cumplida"):
                    cond_badge_q = " · ⚡ **Condición cumplida**"
                elif ev_sel.get("condicion_activa"):
                    cond_badge_q = f" · ✅ Regla activa: {ev_sel.get('condicion_resumen', '')}"
                else:
                    cond_badge_q = " · Sin cierre condicional"
                st.caption(
                    f"📡 **Motor ({marco_m_q})**: **{ver_m_q}** · "
                    f"Confluencia: **{score_m_txt}** · Impulso: **{imp_m_txt}**{cond_badge_q}"
                )

                col_cerrar, col_editar = st.columns(2)
                with col_cerrar:
                    st.markdown("**🔒 Cerrar posición (total o parcial)**")
                    p_default_cierre = float(p_act_sel or p_ent_sel)
                    key_qty_cerrar = f"pos_cerrar_qty_{pos_sel_id}"
                    sig_qty_cerrar_k = f"_sig_qty_cerrar_{pos_sel_id}"
                    qty_ab_rnd = max(0.0001, round(qty_abierta_sel, 4))
                    pending_qc = st.session_state.pop(f"_pending_qty_cerrar_{pos_sel_id}", None)
                    if st.session_state.get(sig_qty_cerrar_k) != qty_ab_rnd:
                        st.session_state[sig_qty_cerrar_k] = qty_ab_rnd
                        st.session_state[key_qty_cerrar] = (
                            min(max(0.0001, float(pending_qc)), qty_ab_rnd)
                            if pending_qc is not None
                            else qty_ab_rnd
                        )
                    elif pending_qc is not None:
                        st.session_state[key_qty_cerrar] = min(max(0.0001, float(pending_qc)), qty_ab_rnd)
                    elif key_qty_cerrar not in st.session_state:
                        st.session_state[key_qty_cerrar] = qty_ab_rnd
                    else:
                        st.session_state[key_qty_cerrar] = min(
                            max(0.0001, float(st.session_state[key_qty_cerrar])),
                            qty_ab_rnd,
                        )

                    cc1, cc2, cc3 = st.columns(3)
                    key_px_cerrar = f"pos_cerrar_px_{pos_sel_id}"
                    def_px_cerrar = max(0.01, round(p_default_cierre, 2))
                    if es_fict_sel and modo_replay:
                        sig_cerr_rep = (replay_ts_iso_eff, def_px_cerrar)
                        if st.session_state.get(f"_sig_cerr_px_rep_{pos_sel_id}") != sig_cerr_rep:
                            st.session_state[f"_sig_cerr_px_rep_{pos_sel_id}"] = sig_cerr_rep
                            st.session_state[key_px_cerrar] = def_px_cerrar
                    st.session_state.setdefault(key_px_cerrar, def_px_cerrar)
                    precio_sal = cc1.number_input(
                        "Precio salida ($)",
                        min_value=0.01,
                        step=0.05,
                        format="%.2f",
                        key=key_px_cerrar,
                    )
                    qty_cerrar = cc2.number_input(
                        "Cant. a cerrar",
                        min_value=0.0001,
                        max_value=qty_ab_rnd,
                        step=1.0 if qty_ab_rnd >= 2.0 else 0.1,
                        format="%.2f",
                        key=key_qty_cerrar,
                        help="Deja el 100% para cierre total o ingresa menos acciones para un cierre parcial (scale-out).",
                    )
                    motivo_sal = cc3.selectbox(
                        "Motivo de cierre",
                        options=list(MOTIVOS_CIERRE_VALIDOS),
                        index=list(MOTIVOS_CIERRE_VALIDOS).index("Manual"),
                        key=f"pos_cerrar_motivo_{pos_sel_id}",
                    )

                    permitir_frac_cfg = bool(params.get("permitir_fraccionadas", False))
                    if qty_ab_rnd > 0.01:
                        qb1, qb2, qb3 = st.columns(3)
                        for q_col, pct_lbl, frac_v in (
                            (qb1, "✂️ 25%", 0.25),
                            (qb2, "✂️ 50%", 0.50),
                            (qb3, "100%", 1.00),
                        ):
                            if q_col.button(
                                pct_lbl,
                                key=f"btn_pct_cerr_{int(frac_v * 100)}_{pos_sel_id}",
                                use_container_width=True,
                            ):
                                if frac_v >= 0.999:
                                    val_q_p = qty_ab_rnd
                                elif not permitir_frac_cfg and qty_ab_rnd >= 2.0:
                                    val_q_p = float(max(1, min(int(qty_ab_rnd), int(round(qty_ab_rnd * frac_v)))))
                                else:
                                    val_q_p = round(max(0.01, qty_ab_rnd * frac_v), 2)
                                st.session_state[f"_pending_qty_cerrar_{pos_sel_id}"] = min(qty_ab_rnd, val_q_p)
                                _rerun_app()

                    es_parcial_ui = float(qty_cerrar) < (qty_ab_rnd - 1e-6)
                    if es_parcial_ui:
                        qty_rest_ui = max(0.0, round(qty_ab_rnd - float(qty_cerrar), 4))
                        pct_cerr_ui = (float(qty_cerrar) / qty_ab_rnd) * 100.0
                        diff_parc = (
                            (float(precio_sal) - p_ent_sel)
                            if dir_sel_e == "LONG"
                            else (p_ent_sel - float(precio_sal))
                        )
                        pnl_parc_est = diff_parc * float(qty_cerrar)
                        st.caption(
                            f"✂️ **Cierre parcial ({pct_cerr_ui:.0f}%)**: cierras **{_fmt_qty(qty_cerrar)}** acc · "
                            f"quedan **{_fmt_qty(qty_rest_ui)}** acc abiertas · "
                            f"PnL parcial est.: **{_fmt_signed_usd_md(pnl_parc_est)}**"
                        )

                    nota_cierre = st.text_input(
                        "Nota de cierre (opcional)",
                        value=str(ev_sel.get("nota", "") or ""),
                        key=f"pos_cerrar_nota_{pos_sel_id}",
                    )
                    p_act_cierre = p_act_sel
                    cierre_atipico = bool(
                        p_act_cierre is not None
                        and float(p_act_cierre) > 0.0
                        and abs(float(precio_sal) - float(p_act_cierre)) / float(p_act_cierre) > 0.25
                    )
                    confirmar_cierre_ok = True
                    if cierre_atipico:
                        desv_pct = (
                            abs(float(precio_sal) - float(p_act_cierre))
                            / float(p_act_cierre)
                            * 100.0
                        )
                        st.warning(
                            f"⚠️ El precio de salida ({_fmt_precio_md(precio_sal)}) difiere un "
                            f"**{desv_pct:.0f}%** del precio actual de mercado ({_fmt_precio_md(p_act_cierre)})."
                        )
                        confirmar_cierre_ok = st.checkbox(
                            f"Confirmar cierre a precio atípico ({_fmt_precio(precio_sal)})",
                            value=False,
                            key=f"pos_cerrar_confirm_atip_{pos_sel_id}",
                        )
                    btn_lbl_cerr = (
                        f"✂️ Cerrar parcial {ev_sel['ticker']} ({_fmt_qty(qty_cerrar)}/{_fmt_qty(qty_ab_rnd)})"
                        if es_parcial_ui
                        else f"🔒 Cerrar {ev_sel['ticker']}"
                    )
                    if st.button(
                        btn_lbl_cerr,
                        key=f"btn_cerrar_pos_{pos_sel_id}",
                        type="primary",
                        disabled=not confirmar_cierre_ok,
                        use_container_width=True,
                    ):
                        try:
                            if motivo_sal == "TP" and ev_sel.get("tp_tocado_ts"):
                                ts_sal_pos = ev_sel.get("tp_tocado_ts")
                            elif motivo_sal == "SL" and ev_sel.get("sl_tocado_ts"):
                                ts_sal_pos = ev_sel.get("sl_tocado_ts")
                            elif es_fict_sel:
                                ts_sal_pos = (
                                    replay_ts_iso_eff
                                    if (modo_replay and replay_ts_iso_eff)
                                    else (
                                        ult_ts_sel
                                        or ev_sel.get("entrada_ts")
                                        or datetime.now(TZ_NY).replace(microsecond=0).isoformat()
                                    )
                                )
                            else:
                                ts_sal_pos = datetime.now(TZ_NY).replace(microsecond=0).isoformat()
                            cerr = PositionManager.cerrar_posicion(
                                pos_sel_id,
                                precio_salida=float(precio_sal),
                                motivo_cierre=motivo_sal,
                                salida_ts=ts_sal_pos,
                                nota=nota_cierre,
                                cantidad_cerrar=float(qty_cerrar),
                            )
                            if cerr:
                                if cerr.get("es_parcial"):
                                    st.session_state["_posiciones_feedback"] = (
                                        "success",
                                        f"✂️ {pref_fict_sel}Cierre parcial en **{ev_sel['ticker']}**: cerradas **{_fmt_qty(cerr.get('cantidad'))}** acc "
                                        f"a {_fmt_precio_md(precio_sal)} ({motivo_sal}) · PnL parcial: "
                                        f"{_fmt_signed_usd_md(cerr.get('pnl_usd_realizado'))} ({_fmt_r(cerr.get('r_realizado'))}) · "
                                        f"Quedan **{_fmt_qty(cerr.get('cantidad_restante'))}** acc abiertas.",
                                    )
                                else:
                                    st.session_state["_posiciones_feedback"] = (
                                        "success",
                                        f"🔒 {pref_fict_sel}**{ev_sel['ticker']}** cerrada a {_fmt_precio_md(precio_sal)} ({motivo_sal}) · "
                                        f"PnL: {_fmt_signed_usd_md(cerr.get('pnl_usd_realizado'))} ({_fmt_r(cerr.get('r_realizado'))}).",
                                    )
                            _rerun_app()
                        except ValueError as exc:
                            st.error(f"⚠️ {str(exc).replace('$', '\\$')}")

                with col_editar:
                    st.markdown("**✏️ Ajustar entrada, niveles / Breakeven**")
                    sig_edit_vals = (
                        round(p_ent_sel, 4),
                        round(float(ev_sel.get("sl") or 0.0), 4),
                        round(float(ev_sel.get("tp") or 0.0), 4),
                        round(qty_abierta_sel, 4),
                    )
                    sig_edit_k = f"_sig_pos_edit_{pos_sel_id}"
                    k_ed_px = f"pos_edit_px_{pos_sel_id}"
                    k_ed_sl = f"pos_edit_sl_{pos_sel_id}"
                    k_ed_tp = f"pos_edit_tp_{pos_sel_id}"
                    k_ed_qty = f"pos_edit_qty_{pos_sel_id}"
                    def_ed_px = max(0.01, round(p_ent_sel, 2))
                    def_ed_sl = max(0.0, round(float(ev_sel.get("sl") or 0.0), 2))
                    def_ed_tp = max(0.0, round(float(ev_sel.get("tp") or 0.0), 2))
                    def_ed_qty = max(0.0001, round(qty_abierta_sel, 4))
                    if st.session_state.get(sig_edit_k) != sig_edit_vals:
                        st.session_state[sig_edit_k] = sig_edit_vals
                        st.session_state[k_ed_px] = def_ed_px
                        st.session_state[k_ed_sl] = def_ed_sl
                        st.session_state[k_ed_tp] = def_ed_tp
                        st.session_state[k_ed_qty] = def_ed_qty
                    else:
                        px_cur = st.session_state.get(k_ed_px, def_ed_px)
                        sl_cur = st.session_state.get(k_ed_sl, def_ed_sl)
                        tp_cur = st.session_state.get(k_ed_tp, def_ed_tp)
                        qty_cur = st.session_state.get(k_ed_qty, def_ed_qty)
                        st.session_state[k_ed_px] = max(
                            0.01, float(def_ed_px if px_cur is None else px_cur)
                        )
                        st.session_state[k_ed_sl] = max(
                            0.0, float(def_ed_sl if sl_cur is None else sl_cur)
                        )
                        st.session_state[k_ed_tp] = max(
                            0.0, float(def_ed_tp if tp_cur is None else tp_cur)
                        )
                        st.session_state[k_ed_qty] = max(
                            0.0001, float(def_ed_qty if qty_cur is None else qty_cur)
                        )

                    ce0, ce1, ce2, ce3 = st.columns(4)
                    px_edit = ce0.number_input(
                        "Entrada ($)",
                        min_value=0.01,
                        step=0.05,
                        format="%.2f",
                        key=k_ed_px,
                    )
                    sl_edit = ce1.number_input(
                        "SL ($ · 0=sin)",
                        min_value=0.0,
                        step=0.05,
                        format="%.2f",
                        key=k_ed_sl,
                    )
                    tp_edit = ce2.number_input(
                        "TP ($ · 0=sin)",
                        min_value=0.0,
                        step=0.05,
                        format="%.2f",
                        key=k_ed_tp,
                    )
                    qty_edit = ce3.number_input(
                        "Cantidad",
                        min_value=0.0001,
                        step=1.0,
                        format="%.2f",
                        key=k_ed_qty,
                    )
                    nota_edit = st.text_input(
                        "Nota",
                        value=str(ev_sel.get("nota", "") or ""),
                        key=f"pos_edit_nota_{pos_sel_id}",
                    )
                    st.session_state.setdefault(
                        f"_pos_edit_chunckie_ver_{pos_sel_id}", chunckie_cond_ver
                    )
                    forzar_sync_edit = bool(
                        st.session_state.pop(f"_pos_edit_forzar_sync_tpl_{pos_sel_id}", False)
                        or st.session_state.get(f"_pos_edit_chunckie_ver_{pos_sel_id}")
                        != chunckie_cond_ver
                    )
                    st.session_state[f"_pos_edit_chunckie_ver_{pos_sel_id}"] = chunckie_cond_ver
                    if forzar_sync_edit:
                        st.session_state[f"_pos_edit_tpl_aplicada_pend_{pos_sel_id}"] = True
                    cond_edit, errores_cond_edit = _render_editor_condiciones_cierre(
                        prefijo_key=f"pos_edit_cond_{pos_sel_id}",
                        valor_inicial=(
                            cond_tpl_default
                            if forzar_sync_edit
                            else ev_sel.get("condiciones_cierre")
                        ),
                        direccion=dir_sel_e,
                        precio_entrada=float(px_edit),
                        precio_actual_ref=p_act_sel,
                        ticker=ev_sel["ticker"],
                        marco_default=marco_sel_e,
                        motor_por_tk_marco=motor_por_tk_marco,
                        cuadro_est=cuadro_est,
                        marco_activo=marco_activo_cfg,
                        advisor_activo=advisor_activo,
                        datos_mtf_raw=datos_mtf_raw,
                        modo_replay=modo_replay,
                        desaceleracion_activa=desac_activa_cfg,
                        forzar_sincronizacion=forzar_sync_edit,
                    )
                    IntradayStateManager.registrar_edicion_viva_condiciones(
                        f"pos_edit_cond_{pos_sel_id}",
                        cond_edit,
                        tpl_ver_actual,
                        forzar_sync=forzar_sync_edit,
                    )
                    cond_guardada_norm = normalizar_condiciones_cierre(
                        ev_sel.get("condiciones_cierre")
                    )
                    difiere_de_guardada = (
                        cond_edit != cond_guardada_norm
                        and (
                            bool(cond_edit.get("activa"))
                            or bool(cond_guardada_norm.get("activa"))
                        )
                    )
                    if st.session_state.get(f"_pos_edit_tpl_aplicada_pend_{pos_sel_id}"):
                        if (
                            not errores_cond_edit
                            and cond_edit == cond_tpl_default
                            and difiere_de_guardada
                        ):
                            st.caption(
                                f"⚡ Plantilla cargada en este editor — pulsa **💾 Actualizar** para guardarla en **{ev_sel['ticker']}**."
                            )
                        else:
                            st.session_state.pop(
                                f"_pos_edit_tpl_aplicada_pend_{pos_sel_id}", None
                            )
                    mostrar_cargar_tpl_ed = bool(
                        cond_tpl_default.get("activa") and cond_edit != cond_tpl_default
                    )
                    mostrar_guardar_tpl_ed = bool(cond_edit.get("activa"))
                    if mostrar_cargar_tpl_ed:
                        st.caption(
                            f"📌 Plantilla activa en sesión: **{resumir_condiciones_cierre(cond_tpl_default)}**"
                        )
                    if mostrar_guardar_tpl_ed or mostrar_cargar_tpl_ed:
                        te1, te2 = st.columns(2)
                        if mostrar_guardar_tpl_ed and te1.button(
                            "⭐ Guardar como plantilla",
                            key=f"btn_guardar_tpl_cond_edit_{pos_sel_id}",
                            disabled=bool(errores_cond_edit),
                            use_container_width=True,
                            help="Guarda estas reglas como plantilla por defecto y para capturarlas en 🧩 Chunckies.",
                        ):
                            IntradayStateManager.guardar_plantilla_condiciones_cierre(
                                cond_edit, params_base=params
                            )
                            st.session_state["_posiciones_feedback"] = (
                                "success",
                                "⭐ Plantilla de condiciones de cierre guardada por defecto (también disponible en 🧩 Chunckies).",
                            )
                            _rerun_app()
                        if mostrar_cargar_tpl_ed:
                            col_cargar = te2 if mostrar_guardar_tpl_ed else te1
                            if col_cargar.button(
                                "📥 Cargar plantilla",
                                key=f"btn_cargar_tpl_cond_edit_{pos_sel_id}",
                                use_container_width=True,
                                help=f"Carga la plantilla activa ({resumir_condiciones_cierre(cond_tpl_default)}) en este editor.",
                            ):
                                st.session_state[
                                    f"_pos_edit_forzar_sync_tpl_{pos_sel_id}"
                                ] = True
                                _rerun_app()
                    errores_edit = PositionManager.validar_niveles_posicion(
                        direccion=dir_sel_e,
                        precio_entrada=float(px_edit),
                        sl=(float(sl_edit) if sl_edit > 0.0 else None),
                        tp=(float(tp_edit) if tp_edit > 0.0 else None),
                        cantidad=float(qty_edit),
                        es_apertura=False,
                        precio_actual_ref=p_act_sel,
                    )
                    avisos_px_edit: list[str] = []
                    if abs(float(px_edit) - p_ent_sel) > 1e-4:
                        ref_mkt_ed = MarketDataService.obtener_referencia_precio_fecha(
                            ev_sel["ticker"], ev_sel.get("entrada_ts"), datos_mtf_raw=datos_mtf_raw
                        )
                        p_ref_ed = (
                            ref_mkt_ed.get("precio_ref")
                            if isinstance(ref_mkt_ed, dict) and ref_mkt_ed.get("precio_ref")
                            else p_act_sel
                        )
                        if p_ref_ed is not None:
                            errs_px_ed, avisos_px_edit = PositionManager.validar_coherencia_precio_mercado(
                                precio_entrada=float(px_edit),
                                precio_ref=float(p_ref_ed),
                                low_dia=(ref_mkt_ed.get("low") if isinstance(ref_mkt_ed, dict) else None),
                                high_dia=(ref_mkt_ed.get("high") if isinstance(ref_mkt_ed, dict) else None),
                                ticker=ev_sel["ticker"],
                                fecha_txt=(ref_mkt_ed.get("fecha", "") if isinstance(ref_mkt_ed, dict) else ""),
                            )
                            errores_edit.extend(errs_px_ed)
                    errs_riesgo_edit, avisos_riesgo_edit = PositionManager.validar_riesgo_y_capital_posicion(
                        direccion=dir_sel_e,
                        precio_entrada=float(px_edit),
                        cantidad=float(qty_edit),
                        sl=(float(sl_edit) if sl_edit > 0.0 else None),
                        posiciones_abiertas=evaluaciones_abiertas,
                        gestion_riesgo_activa=gestion_riesgo_activa,
                        capital_cuenta=float(params.get("capital", 25000.0)),
                        riesgo_pct=float(params.get("riesgo_pct", 0.005)),
                        exposicion_max_pct=float(params.get("exposicion_max_pct", 50.0)),
                        permitir_fraccionadas=bool(params.get("permitir_fraccionadas", False)),
                        es_edicion=True,
                        pos_id_actual=pos_sel_id,
                        cantidad_previa=qty_abierta_sel,
                        sl_previo=ev_sel.get("sl"),
                        precio_entrada_previo=p_ent_sel,
                        solo_ficticias=es_fict_sel,
                    )
                    for err_e in errores_edit:
                        st.error(f"⚠️ {err_e.replace('$', '\\$')}")
                    for av_px_e in avisos_px_edit:
                        st.warning(f"⚠️ {av_px_e.replace('$', '\\$')}")
                    for err_re in errs_riesgo_edit:
                        st.warning(f"⚠️ {err_re.replace('$', '\\$')}")
                    for av_e in avisos_riesgo_edit:
                        st.warning(f"⚠️ {av_e.replace('$', '\\$')}")
                    forzar_riesgo_edit = True
                    if errs_riesgo_edit:
                        forzar_riesgo_edit = st.checkbox(
                            "Forzar actualización superando límites de Gestión de Riesgo / Capital",
                            value=False,
                            key=f"pos_edit_forzar_riesgo_{pos_sel_id}",
                        )

                    en_ganancia_be = (
                        p_act_sel is not None
                        and (
                            (float(p_act_sel) > p_ent_sel)
                            if dir_sel_e == "LONG"
                            else (float(p_act_sel) < p_ent_sel)
                        )
                    )
                    tp_actual_ev = ev_sel.get("tp")
                    tp_valido_be = (
                        tp_actual_ev is None
                        or (
                            (float(tp_actual_ev) > p_ent_sel)
                            if dir_sel_e == "LONG"
                            else (float(tp_actual_ev) < p_ent_sel)
                        )
                    )
                    sl_actual_ev = ev_sel.get("sl")
                    sl_ya_en_ganancia = bool(
                        sl_actual_ev is not None
                        and float(sl_actual_ev) > 0.0
                        and (
                            (float(sl_actual_ev) > p_ent_sel + 1e-4)
                            if dir_sel_e == "LONG"
                            else (float(sl_actual_ev) < p_ent_sel - 1e-4)
                        )
                    )
                    puede_be = (
                        not bool(ev_sel.get("en_breakeven"))
                        and not sl_ya_en_ganancia
                        and en_ganancia_be
                        and tp_valido_be
                    )
                    help_be = (
                        "Mueve el Stop Loss exactamente al precio de entrada (riesgo abierto $0, conservando el R original)."
                        if puede_be
                        else (
                            "Tu SL actual ya protege ganancia por encima del breakeven."
                            if sl_ya_en_ganancia
                            else (
                                "Esta posición ya está en Breakeven."
                                if bool(ev_sel.get("en_breakeven"))
                                else "Disponible solo cuando la posición está en ganancia (precio actual a favor de la entrada) y con TP válido."
                            )
                        )
                    )

                    cb1, cb2, cb3 = st.columns(3)
                    if cb1.button(
                        "🛡️ SL a BE",
                        key=f"btn_be_pos_{pos_sel_id}",
                        disabled=not puede_be,
                        use_container_width=True,
                        help=help_be,
                    ):
                        try:
                            PositionManager.mover_sl_breakeven(
                                pos_sel_id, ts_referencia_iso=ult_ts_sel
                            )
                            st.session_state["_posiciones_feedback"] = (
                                "success",
                                f"🛡️ SL de **{ev_sel['ticker']}** movido a Breakeven ({_fmt_precio_md(ev_sel['precio_entrada'])}).",
                            )
                            _rerun_app()
                        except ValueError as exc:
                            st.error(f"⚠️ {str(exc).replace('$', '\\$')}")
                    if cb2.button(
                        "💾 Actualizar",
                        key=f"btn_upd_pos_{pos_sel_id}",
                        disabled=bool(errores_edit) or bool(errores_cond_edit) or not forzar_riesgo_edit,
                        use_container_width=True,
                    ):
                        try:
                            PositionManager.actualizar_posicion(
                                pos_sel_id,
                                precio_entrada=(
                                    float(px_edit)
                                    if abs(float(px_edit) - p_ent_sel) > 1e-4
                                    else None
                                ),
                                sl=(float(sl_edit) if sl_edit > 0.0 else None),
                                tp=(float(tp_edit) if tp_edit > 0.0 else None),
                                cantidad=float(qty_edit),
                                nota=nota_edit,
                                en_breakeven=bool(
                                    sl_edit > 0.0 and abs(float(sl_edit) - float(px_edit)) < 1e-4
                                ),
                                condiciones_cierre=cond_edit,
                                params_riesgo=params,
                                ignorar_limites_riesgo=bool(errs_riesgo_edit and forzar_riesgo_edit),
                                ts_referencia_iso=ult_ts_sel,
                            )
                            st.session_state.pop(
                                f"_pos_edit_tpl_aplicada_pend_{pos_sel_id}", None
                            )
                            st.session_state[f"_cond_prev_pos_edit_cond_{pos_sel_id}"] = (
                                normalizar_condiciones_cierre(cond_edit)
                            )
                            st.session_state["_posiciones_feedback"] = (
                                "success",
                                f"💾 Posición **{ev_sel['ticker']}** actualizada.",
                            )
                            _rerun_app()
                        except ValueError as exc:
                            st.error(f"⚠️ {str(exc).replace('$', '\\$')}")
                    if cb3.button(
                        "🗑️ Eliminar",
                        key=f"btn_del_pos_{pos_sel_id}",
                        use_container_width=True,
                        help="Elimina esta posición sin registrarla en el diario de cerradas.",
                    ):
                        PositionManager.eliminar_posicion(pos_sel_id)
                        st.session_state["_posiciones_feedback"] = (
                            "info",
                            f"🗑️ Posición **{ev_sel['ticker']}** eliminada.",
                        )
                        _rerun_app()

                    # Trailing Stop sugerido por estructura (+1R, SuperTrend, EMA 9/21, última vela)
                    tk_trail = str(ev_sel.get("ticker", "")).strip().upper()
                    datos_src_trail = (
                        datos_mtf
                        if (modo_replay and es_fict_sel and isinstance(datos_mtf, dict))
                        else datos_mtf_raw
                    )
                    datos_tk_trail = (
                        datos_src_trail.get(tk_trail, {})
                        if isinstance(datos_src_trail, dict)
                        else {}
                    )
                    marco_trail = marco_sel_e
                    df_marco_trail = (
                        datos_tk_trail.get(marco_trail)
                        if isinstance(datos_tk_trail, dict)
                        else None
                    )
                    if (
                        not isinstance(df_marco_trail, pd.DataFrame)
                        or df_marco_trail.empty
                    ) and isinstance(datos_tk_trail, dict):
                        df_alt = datos_tk_trail.get(marco_activo_cfg)
                        if isinstance(df_alt, pd.DataFrame) and not df_alt.empty:
                            df_marco_trail = df_alt
                            marco_trail = marco_activo_cfg

                    niveles_trail = PositionManager.calcular_niveles_trailing_sl(
                        ev_sel,
                        df_marco=df_marco_trail,
                        precio_actual=p_act_sel,
                    )
                    if niveles_trail:
                        st.caption(
                            f"📈 **Trailing Stop sugerido ({marco_trail})** — mueve el SL a favor en un clic:"
                        )
                        for idx_fila_tr in range(0, len(niveles_trail), 3):
                            lote_tr = niveles_trail[idx_fila_tr : idx_fila_tr + 3]
                            cols_tr = st.columns(len(lote_tr))
                            for col_tr, cand_tr in zip(cols_tr, lote_tr):
                                icono_tr = "🔒" if cand_tr.get("bloquea_ganancia") else "📈"
                                sl_tr_val = float(cand_tr["sl"])
                                etq_tr = str(cand_tr["etiqueta"])
                                partes_help_tr = [
                                    f"Mover SL a ${sl_tr_val:,.2f} ({etq_tr})"
                                ]
                                if cand_tr.get("r_protegido") is not None:
                                    r_p_tr = float(cand_tr["r_protegido"])
                                    partes_help_tr.append(f"{r_p_tr:+.2f}R")
                                if cand_tr.get("pnl_protegido_usd") is not None:
                                    pnl_p_tr = float(cand_tr["pnl_protegido_usd"])
                                    partes_help_tr.append(
                                        f"protege {_fmt_signed_usd(pnl_p_tr)}"
                                        if pnl_p_tr >= 0.0
                                        else f"riesgo max {_fmt_signed_usd(pnl_p_tr)}"
                                    )
                                if col_tr.button(
                                    f"{icono_tr} {etq_tr} · ${sl_tr_val:,.2f}",
                                    key=f"btn_trail_{cand_tr['id']}_{pos_sel_id}",
                                    use_container_width=True,
                                    help=" · ".join(partes_help_tr),
                                ):
                                    try:
                                        PositionManager.aplicar_trailing_sl(
                                            pos_sel_id,
                                            nuevo_sl=sl_tr_val,
                                            precio_actual_ref=p_act_sel,
                                            ts_referencia_iso=ult_ts_sel,
                                        )
                                        st.session_state["_posiciones_feedback"] = (
                                            "success",
                                            f"{icono_tr} Trailing SL de **{ev_sel['ticker']}** movido a **{_fmt_precio_md(sl_tr_val)}** ({etq_tr}).",
                                        )
                                        _rerun_app()
                                    except ValueError as exc:
                                        st.error(f"⚠️ {str(exc).replace('$', '\\$')}")
                    elif not en_ganancia_be:
                        st.caption(
                            f"📈 **Trailing Stop ({marco_trail})**: disponible cuando la posición vaya a favor."
                        )
                    else:
                        st.caption(
                            f"📈 **Trailing Stop ({marco_trail})**: ningún nivel dinámico (+1R, SuperTrend, EMAs, vela) mejora tu SL actual."
                        )

        st.divider()

        # 4) Abrir nueva posición (expander con memoria persistente para no colapsar en reruns ni al registrar)
        if st.session_state.pop("_pos_man_limpiar_form", False):
            st.session_state["pos_man_ticker"] = ""
            st.session_state["_mem_pos_man_ticker"] = ""
            st.session_state["pos_man_px"] = 100.0
            st.session_state["pos_man_qty"] = 10.0
            st.session_state["pos_man_monto"] = 1000.0
            st.session_state["pos_man_sl"] = 0.0
            st.session_state["pos_man_tp"] = 0.0
            st.session_state["pos_man_nota"] = ""
            for _k_pop in (
                "pos_man_fecha",
                "pos_man_hora",
                "pos_man_dir",
                "pos_man_marco",
                "pos_man_setup",
                "pos_man_forzar_riesgo",
            ):
                st.session_state.pop(_k_pop, None)
            st.session_state["_pos_man_forzar_sync_cond"] = True
        if st.session_state.pop("_pos_rad_colapsar_form", False):
            st.session_state["_pos_rad_forzar_sync_cond"] = True

        default_exp_nueva = (
            len(evaluaciones_abiertas) == 0 and len(posiciones_cerradas) == 0
        )
        exp_nueva = expander_persistente(
            "➕ Registrar Nueva Posición",
            key="exp_pos_registrar_nueva",
            short_id="pnw",
            default_expanded=default_exp_nueva,
        )
        with exp_nueva:
            es_alta_ficticia = bool(replay_ficticias)
            datos_alta = (
                datos_mtf
                if (es_alta_ficticia and isinstance(datos_mtf, dict))
                else datos_mtf_raw
            )
            pool_abiertas_alta = [
                e
                for e in evaluaciones_abiertas
                if bool(e.get("ficticia", False)) == es_alta_ficticia
            ]
            if es_alta_ficticia:
                st.info(
                    f"🧪 **Modo Backtesting (Replay):** cualquier posición que registres aquí se guardará "
                    f"marcada como **Ficticia** usando las velas y la hora del Replay (**{etq_replay_ny or 'Replay'}**)."
                )
            opc_modo_alta = [
                "Desde señal / radar",
                "Entrada manual (ticker y fecha/hora)",
            ]
            modo_alta = radio_persistente(
                "Origen de la entrada:",
                options=opc_modo_alta,
                horizontal=True,
                key="pos_modo_alta_radio",
                short_id="pma",
            )
            st.session_state["_mem_pos_modo_alta"] = modo_alta
            if modo_alta == "Desde señal / radar":
                if modo_replay and not es_alta_ficticia:
                    st.caption(
                        "⏪ Modo Replay activo. Sal a **⏹️ Vivo** para abrir posiciones reales, "
                        "o activa **🧪 Habilitar operaciones ficticias (Backtesting)** en **📓 Historial y Replay** "
                        "para abrir posiciones simuladas en esta vela."
                    )
                else:
                    tickers_radar = []
                    veredictos_map = {}
                    if isinstance(cuadro_est, pd.DataFrame) and not cuadro_est.empty and "Ticker" in cuadro_est.columns:
                        # Accionables primero
                        df_ord = cuadro_est.copy()
                        df_ord["_prio"] = df_ord["Veredicto"].apply(
                            lambda v: 0 if es_veredicto_accionable(v) else 1
                        )
                        df_ord = df_ord.sort_values(["_prio", "Ticker"])
                        for _, f in df_ord.iterrows():
                            tk_i = str(f.get("Ticker", "")).strip().upper()
                            if tk_i:
                                tickers_radar.append(tk_i)
                                veredictos_map[tk_i] = str(f.get("Veredicto", "NEUTRAL")).strip()

                    if not tickers_radar:
                        st.caption("No hay tickers disponibles en el radar actual. Usa 'Entrada manual'.")
                    else:
                        def _sync_mem_pos_radar_tk() -> None:
                            val_tk = str(
                                st.session_state.get("pos_alta_radar_ticker", "") or ""
                            ).strip().upper()
                            if " — " in val_tk:
                                val_tk = val_tk.split(" — ", 1)[0].strip()
                            if val_tk:
                                st.session_state["_mem_pos_alta_radar_ticker"] = val_tk

                        mem_tk_rad = str(
                            st.session_state.get("_mem_pos_alta_radar_ticker", "") or ""
                        ).strip().upper()
                        cur_tk_rad = str(
                            st.session_state.get("pos_alta_radar_ticker", "") or ""
                        ).strip().upper()
                        if " — " in cur_tk_rad:
                            cur_tk_rad = cur_tk_rad.split(" — ", 1)[0].strip()
                        target_tk_rad = (
                            mem_tk_rad
                            if mem_tk_rad in tickers_radar
                            else (
                                cur_tk_rad
                                if cur_tk_rad in tickers_radar
                                else tickers_radar[0]
                            )
                        )
                        fmt_sig_rad = tuple(
                            f"{t} — {veredictos_map.get(t, 'NEUTRAL')}"
                            for t in tickers_radar
                        )
                        prev_sig_rad = st.session_state.get(
                            "_sig_pos_alta_radar_ticker"
                        )
                        if (
                            "pos_alta_radar_ticker" not in st.session_state
                            or st.session_state.get("pos_alta_radar_ticker")
                            != target_tk_rad
                            or prev_sig_rad != fmt_sig_rad
                        ):
                            st.session_state["pos_alta_radar_ticker"] = target_tk_rad
                        st.session_state["_sig_pos_alta_radar_ticker"] = fmt_sig_rad

                        tk_sel = st.selectbox(
                            "Activo del radar:",
                            options=tickers_radar,
                            format_func=lambda t: f"{t} — {veredictos_map.get(t, 'NEUTRAL')}",
                            key="pos_alta_radar_ticker",
                            on_change=_sync_mem_pos_radar_tk,
                        )
                        st.session_state["_mem_pos_alta_radar_ticker"] = (
                            str(tk_sel).strip().upper()
                        )
                        plan_base = extraer_plan_ticker_desde_tablero(
                            tk_sel, cuadro_est, datos_alta, params
                        )
                        modo_tam_rad = radio_persistente(
                            "Definir tamaño por:",
                            options=["Acciones", "Monto ($)"],
                            horizontal=True,
                            key="pos_rad_modo_tamano",
                            short_id="prt",
                        )
                        r1, r2, r3, r4, r5 = st.columns(5)
                        dir_n = r1.selectbox(
                            "Dirección",
                            options=["LONG", "SHORT"],
                            index=0 if plan_base["direccion"] == "LONG" else 1,
                            key=f"pos_new_dir_{tk_sel}",
                        )
                        plan = extraer_plan_ticker_desde_tablero(
                            tk_sel,
                            cuadro_est,
                            datos_alta,
                            params,
                            direccion_override=dir_n,
                            posiciones_abiertas=pool_abiertas_alta,
                        )
                        entrada_ts_rad = (
                            replay_ts_iso_eff
                            if (es_alta_ficticia and replay_ts_iso_eff)
                            else plan["entrada_ts"]
                        )
                        cap_sig_rad = (
                            round(
                                float(
                                    PositionManager.calcular_capital_disponible(
                                        evaluaciones_abiertas,
                                        capital_cuenta=float(
                                            obtener_parametros_sl_activos(params).get(
                                                "capital", params.get("capital", 25000.0)
                                            )
                                        ),
                                        solo_ficticias=es_alta_ficticia,
                                    )["capital_disponible"]
                                ),
                                2,
                            )
                            if gestion_riesgo_activa
                            else None
                        )
                        rep_sig_rad = (
                            es_alta_ficticia,
                            replay_ts_iso_eff if es_alta_ficticia else "",
                        )
                        k_rad_qty = f"pos_new_qty_{tk_sel}_{dir_n}"
                        k_rad_monto = f"pos_new_monto_{tk_sel}_{dir_n}"
                        k_rad_px = f"pos_new_px_{tk_sel}"
                        k_rad_sl = f"pos_new_sl_{tk_sel}_{dir_n}"
                        k_rad_tp = f"pos_new_tp_{tk_sel}_{dir_n}"
                        def_rad_qty = max(0.01, float(plan["cantidad"]))
                        def_rad_px = max(0.01, round(float(plan["precio_entrada"]), 2))
                        def_rad_sl = max(0.0, round(float(plan["sl"]), 2))
                        def_rad_tp = max(0.0, round(float(plan["tp"]), 2))
                        sync_monto_rad = False
                        if st.session_state.get(f"_pos_rad_rep_sig_{tk_sel}_{dir_n}") != rep_sig_rad:
                            st.session_state[f"_pos_rad_rep_sig_{tk_sel}_{dir_n}"] = rep_sig_rad
                            st.session_state[k_rad_px] = def_rad_px
                            st.session_state[k_rad_sl] = def_rad_sl
                            st.session_state[k_rad_tp] = def_rad_tp
                            st.session_state[k_rad_qty] = def_rad_qty
                            st.session_state[f"_pos_rad_cap_sig_{tk_sel}_{dir_n}"] = cap_sig_rad
                            sync_monto_rad = True
                        elif st.session_state.get(f"_pos_rad_cap_sig_{tk_sel}_{dir_n}") != cap_sig_rad:
                            st.session_state[f"_pos_rad_cap_sig_{tk_sel}_{dir_n}"] = cap_sig_rad
                            st.session_state[k_rad_qty] = def_rad_qty
                            sync_monto_rad = True
                        else:
                            rq_cur = st.session_state.get(k_rad_qty, def_rad_qty)
                            st.session_state[k_rad_qty] = max(
                                0.0001, float(def_rad_qty if rq_cur is None else rq_cur)
                            )
                        st.session_state.setdefault(k_rad_px, def_rad_px)
                        st.session_state.setdefault(k_rad_sl, def_rad_sl)
                        st.session_state.setdefault(k_rad_tp, def_rad_tp)
                        px_n = r2.number_input(
                            "Entrada ($)",
                            min_value=0.01,
                            step=0.05,
                            format="%.2f",
                            key=k_rad_px,
                        )
                        qty_n, err_monto_rad, cap_conv_rad = render_campo_tamano_posicion(
                            col_campo=r3,
                            modo_tamano=modo_tam_rad,
                            key_modo="pos_rad_modo_tamano",
                            key_qty=k_rad_qty,
                            key_monto=k_rad_monto,
                            precio_entrada=float(px_n),
                            default_qty=def_rad_qty,
                            label_qty="Cantidad",
                            permitir_fraccionadas=bool(params.get("permitir_fraccionadas", False)),
                            gestion_riesgo_activa=gestion_riesgo_activa,
                            forzar_sync_monto=sync_monto_rad,
                        )
                        sl_n = r4.number_input(
                            "SL ($ · 0=sin SL)",
                            min_value=0.0,
                            step=0.05,
                            format="%.2f",
                            key=k_rad_sl,
                        )
                        tp_n = r5.number_input(
                            "TP ($ · 0=sin TP)",
                            min_value=0.0,
                            step=0.05,
                            format="%.2f",
                            key=k_rad_tp,
                        )
                        if cap_conv_rad:
                            st.caption(cap_conv_rad)
                        nota_n = st.text_input(
                            "Nota (opcional)",
                            placeholder="Ej: Pullback limpio a VWAP con RVOL alto",
                            key=f"pos_new_nota_{tk_sel}",
                        )
                        px_mkt_ref = float(plan["precio_entrada"])
                        accion_exist_rad = _resolver_accion_posicion_existente(
                            prefijo="pos_rad",
                            ticker=tk_sel,
                            direccion=dir_n,
                            precio_entrada=float(px_n),
                            cantidad=float(qty_n),
                            sl=(float(sl_n) if sl_n > 0.0 else None),
                            tp=(float(tp_n) if tp_n > 0.0 else None),
                            entrada_ts=entrada_ts_rad,
                            evaluaciones_abiertas=evaluaciones_abiertas,
                            ficticia=es_alta_ficticia,
                        )
                        es_prom_rad = bool(accion_exist_rad["es_promediar"])
                        pos_prom_rad = accion_exist_rad["pos_objetivo"]
                        existentes_tk = accion_exist_rad["existentes"]
                        permitir_extra_rad = bool(accion_exist_rad["permitir"])

                        if es_prom_rad and isinstance(pos_prom_rad, dict):
                            errores_rad = PositionManager.validar_niveles_posicion(
                                direccion=dir_n,
                                precio_entrada=float(accion_exist_rad["px_prom"]),
                                sl=pos_prom_rad.get("sl"),
                                tp=pos_prom_rad.get("tp"),
                                cantidad=float(accion_exist_rad["qty_total"]),
                                es_apertura=False,
                                precio_actual_ref=px_mkt_ref,
                            )
                            errs_riesgo_rad, _ = PositionManager.validar_riesgo_y_capital_posicion(
                                direccion=dir_n,
                                precio_entrada=float(accion_exist_rad["px_prom"]),
                                cantidad=float(accion_exist_rad["qty_total"]),
                                sl=pos_prom_rad.get("sl"),
                                posiciones_abiertas=evaluaciones_abiertas,
                                gestion_riesgo_activa=gestion_riesgo_activa,
                                capital_cuenta=float(params.get("capital", 25000.0)),
                                riesgo_pct=float(params.get("riesgo_pct", 0.005)),
                                exposicion_max_pct=float(params.get("exposicion_max_pct", 50.0)),
                                permitir_fraccionadas=bool(params.get("permitir_fraccionadas", False)),
                                es_edicion=True,
                                pos_id_actual=pos_prom_rad["id"],
                                cantidad_previa=float(pos_prom_rad.get("cantidad") or 0.0),
                                sl_previo=pos_prom_rad.get("sl"),
                                precio_entrada_previo=float(pos_prom_rad.get("precio_entrada") or 0.0),
                                solo_ficticias=es_alta_ficticia,
                            )
                            if (
                                gestion_riesgo_activa
                                and not bool(params.get("permitir_fraccionadas", False))
                                and abs(float(qty_n) - round(float(qty_n))) > 1e-4
                            ):
                                msg_fr = (
                                    "Las acciones fraccionadas están desactivadas en 💼 Gestión de Riesgo. "
                                    "Ingresa una cantidad entera para promediar (o activa 'Permitir acciones fraccionadas')."
                                )
                                if msg_fr not in errs_riesgo_rad:
                                    errs_riesgo_rad.append(msg_fr)
                        else:
                            errores_rad = PositionManager.validar_niveles_posicion(
                                direccion=dir_n,
                                precio_entrada=float(px_n),
                                sl=(float(sl_n) if sl_n > 0.0 else None),
                                tp=(float(tp_n) if tp_n > 0.0 else None),
                                cantidad=float(qty_n),
                                es_apertura=True,
                                precio_actual_ref=px_mkt_ref,
                            )
                            errs_riesgo_rad, _ = PositionManager.validar_riesgo_y_capital_posicion(
                                direccion=dir_n,
                                precio_entrada=float(px_n),
                                cantidad=float(qty_n),
                                sl=(float(sl_n) if sl_n > 0.0 else None),
                                posiciones_abiertas=evaluaciones_abiertas,
                                gestion_riesgo_activa=gestion_riesgo_activa,
                                capital_cuenta=float(params.get("capital", 25000.0)),
                                riesgo_pct=float(params.get("riesgo_pct", 0.005)),
                                exposicion_max_pct=float(params.get("exposicion_max_pct", 50.0)),
                                permitir_fraccionadas=bool(params.get("permitir_fraccionadas", False)),
                                es_edicion=False,
                                solo_ficticias=es_alta_ficticia,
                            )

                        if gestion_riesgo_activa:
                            cap_rad = PositionManager.calcular_capital_disponible(
                                evaluaciones_abiertas,
                                capital_cuenta=float(params.get("capital", 25000.0)),
                                solo_ficticias=es_alta_ficticia,
                            )
                            tope_rad = float(params.get("capital", 25000.0)) * (
                                float(params.get("exposicion_max_pct", 50.0)) / 100.0
                            )
                            etq_disp_rad = "Disponible (ficticio)" if es_alta_ficticia else "Disponible"
                            st.caption(
                                f"💵 Inversión{' extra' if es_prom_rad else ''}: **\\${float(px_n) * float(qty_n):,.2f}** · "
                                f"{etq_disp_rad}: **\\${cap_rad['capital_disponible']:,.2f}** · "
                                f"Tope/op ({float(params.get('exposicion_max_pct', 50.0)):.0f}%): **\\${tope_rad:,.2f}**"
                            )
                        errs_px_rad, avisos_px_rad = PositionManager.validar_coherencia_precio_mercado(
                            precio_entrada=float(px_n),
                            precio_ref=px_mkt_ref,
                            ticker=tk_sel,
                        )
                        errores_rad.extend(errs_px_rad)
                        if err_monto_rad:
                            errores_rad = [
                                e for e in errores_rad if "cantidad de acciones" not in e.lower()
                            ]
                            errores_rad.insert(0, err_monto_rad)
                        for err_r in errores_rad:
                            st.error(f"⚠️ {err_r.replace('$', '\\$')}")
                        for av_px_r in avisos_px_rad:
                            st.warning(f"⚠️ {av_px_r.replace('$', '\\$')}")
                        forzar_riesgo_rad = True
                        if errs_riesgo_rad:
                            for err_rr in errs_riesgo_rad:
                                st.warning(f"⚠️ {err_rr.replace('$', '\\$')}")
                            forzar_riesgo_rad = st.checkbox(
                                "Forzar registro superando límites de Gestión de Riesgo / Capital (orden ya ejecutada en bróker)",
                                value=False,
                                key=f"pos_rad_forzar_riesgo_{tk_sel}",
                            )
                        ts_ref_mkt_rad = (
                            replay_ts_iso_eff
                            if (es_alta_ficticia and replay_ts_iso_eff)
                            else PositionManager.ahora_ny()
                        )
                        estado_mkt_rad = PositionManager.evaluar_horario_mercado_ny(ts_ref_mkt_rad)
                        habilitar_fuera_mkt_rad = True
                        if not estado_mkt_rad["en_horario_regular"]:
                            st.warning(f"🕒 {estado_mkt_rad['motivo']}")
                            habilitar_fuera_mkt_rad = st.checkbox(
                                "🕒 Habilitar operación fuera de mercado",
                                value=False,
                                key=f"pos_rad_fuera_mercado_{tk_sel}",
                                help="Permite abrir o promediar esta posición aunque el horario actual esté fuera de la sesión regular (L–V 09:30–16:00 NY).",
                            )

                        forzar_limite_diario_rad = True
                        if not es_alta_ficticia and limite_diario_alcanzado:
                            mot_ld_r = " · ".join(limite_diario.get("motivos") or []).replace("$", "\\$")
                            st.error(f"🛑 Límite de pérdida diaria alcanzado: {mot_ld_r}.")
                            forzar_limite_diario_rad = st.checkbox(
                                "Confirmo abrir/promediar pese a haber alcanzado el límite de pérdida diaria",
                                value=False,
                                key=f"pos_rad_forzar_limite_diario_{tk_sel}",
                            )

                        cond_rad = cond_tpl_default
                        errores_cond_rad: list[str] = []
                        if not es_prom_rad:
                            forzar_sync_rad = bool(
                                st.session_state.pop("_pos_rad_forzar_sync_cond", False)
                                or st.session_state.get(f"_pos_rad_tpl_ver_{tk_sel}") != tpl_ver_actual
                            )
                            st.session_state[f"_pos_rad_tpl_ver_{tk_sel}"] = tpl_ver_actual
                            cond_rad, errores_cond_rad = _render_editor_condiciones_cierre(
                                prefijo_key=f"pos_rad_cond_{tk_sel}",
                                valor_inicial=cond_tpl_default,
                                direccion=dir_n,
                                precio_entrada=float(px_n),
                                precio_actual_ref=px_mkt_ref,
                                ticker=tk_sel,
                                marco_default=plan["marco"],
                                motor_por_tk_marco=motor_por_tk_marco,
                                cuadro_est=cuadro_est,
                                marco_activo=marco_activo_cfg,
                                advisor_activo=advisor_activo,
                                datos_mtf_raw=datos_mtf_raw,
                                modo_replay=modo_replay,
                                desaceleracion_activa=desac_activa_cfg,
                                forzar_sincronizacion=forzar_sync_rad,
                            )
                            IntradayStateManager.registrar_edicion_viva_condiciones(
                                f"pos_rad_cond_{tk_sel}",
                                cond_rad,
                                tpl_ver_actual,
                                forzar_sync=forzar_sync_rad,
                            )
                            if cond_rad.get("activa"):
                                tr1, tr2 = st.columns([1.6, 2.4])
                                if tr1.button(
                                    "⭐ Guardar como plantilla por defecto",
                                    key=f"btn_guardar_tpl_cond_rad_{tk_sel}",
                                    disabled=bool(errores_cond_rad),
                                    use_container_width=True,
                                    help="Guarda estas reglas del motor Warren para pre-cargarlas en nuevas posiciones y capturarlas en 🧩 Chunckies.",
                                ):
                                    IntradayStateManager.guardar_plantilla_condiciones_cierre(
                                        cond_rad, params_base=params
                                    )
                                    st.session_state["_posiciones_feedback"] = (
                                        "success",
                                        "⭐ Plantilla de condiciones de cierre guardada por defecto (también disponible en 🧩 Chunckies).",
                                    )
                                    _rerun_app()
                                if cond_tpl_default.get("activa"):
                                    tr2.caption(
                                        f"📌 Plantilla por defecto activa: **{resumir_condiciones_cierre(cond_tpl_default)}**"
                                    )
                            elif cond_tpl_default.get("activa"):
                                tr1, tr2 = st.columns([1.6, 2.4])
                                if tr1.button(
                                    "🚫 Desactivar plantilla por defecto",
                                    key=f"btn_guardar_tpl_cond_rad_{tk_sel}",
                                    use_container_width=True,
                                    help="Deja de precargar el cierre condicional automáticamente en nuevas posiciones.",
                                ):
                                    IntradayStateManager.guardar_plantilla_condiciones_cierre(
                                        cond_rad, params_base=params
                                    )
                                    st.session_state["_posiciones_feedback"] = (
                                        "info",
                                        "🚫 Plantilla por defecto de condiciones de cierre desactivada.",
                                    )
                                    _rerun_app()
                                tr2.caption(
                                    f"📌 Plantilla por defecto activa: **{resumir_condiciones_cierre(cond_tpl_default)}**"
                                )

                        lbl_btn_rad = (
                            (
                                f"🧪 Promediar FICTICIA en {tk_sel} (+{_fmt_qty(qty_n)} acc → prom. {_fmt_precio(accion_exist_rad['px_prom'])})"
                                if es_alta_ficticia
                                else f"➕ Promediar en {tk_sel} (+{_fmt_qty(qty_n)} acc → prom. {_fmt_precio(accion_exist_rad['px_prom'])})"
                            )
                            if es_prom_rad
                            else (
                                f"🧪 Abrir posición FICTICIA en {tk_sel} ({dir_n})"
                                if es_alta_ficticia
                                else f"📌 Abrir posición en {tk_sel} ({dir_n})"
                            )
                        )
                        if st.button(
                            lbl_btn_rad,
                            key="btn_abrir_pos_radar",
                            type="primary",
                            disabled=(
                                bool(errores_rad)
                                or bool(errores_cond_rad)
                                or not permitir_extra_rad
                                or not forzar_riesgo_rad
                                or not forzar_limite_diario_rad
                                or not habilitar_fuera_mkt_rad
                            ),
                            use_container_width=True,
                        ):
                            try:
                                if es_prom_rad and isinstance(pos_prom_rad, dict):
                                    upd_rad = PositionManager.anadir_a_posicion(
                                        pos_prom_rad["id"],
                                        cantidad_extra=float(qty_n),
                                        precio_extra=float(px_n),
                                        nota_extra=nota_n,
                                        params_riesgo=params,
                                        ignorar_limites_riesgo=bool(errs_riesgo_rad and forzar_riesgo_rad),
                                        ts_referencia_iso=entrada_ts_rad,
                                    )
                                    if upd_rad:
                                        pref_f_r = "🧪 [Ficticia] " if es_alta_ficticia else ""
                                        st.session_state["_posiciones_feedback"] = (
                                            "success",
                                            f"➕ {pref_f_r}Promediada posición **{tk_sel} ({dir_n})**: +{_fmt_qty(qty_n)} acc @ {_fmt_precio_md(px_n)} · "
                                            f"Total: **{_fmt_qty(upd_rad['cantidad'])} acc** · "
                                            f"Nuevo promedio: **{_fmt_precio_md(upd_rad['precio_entrada'])}**.",
                                        )
                                else:
                                    PositionManager.abrir_posicion(
                                        ticker=tk_sel,
                                        direccion=dir_n,
                                        precio_entrada=float(px_n),
                                        cantidad=float(qty_n),
                                        sl=(float(sl_n) if sl_n > 0.0 else None),
                                        tp=(float(tp_n) if tp_n > 0.0 else None),
                                        marco=plan["marco"],
                                        setup=plan["setup"],
                                        entrada_ts=entrada_ts_rad,
                                        nota=nota_n,
                                        condiciones_cierre=cond_rad,
                                        params_riesgo=params,
                                        ignorar_limites_riesgo=bool(errs_riesgo_rad and forzar_riesgo_rad),
                                        permitir_duplicado=bool(existentes_tk and permitir_extra_rad),
                                        horario_extendido=False,
                                        permitir_fuera_mercado=bool(
                                            (not estado_mkt_rad["en_horario_regular"]) and habilitar_fuera_mkt_rad
                                        ),
                                        ficticia=es_alta_ficticia,
                                    )
                                    if es_alta_ficticia:
                                        st.session_state["_posiciones_feedback"] = (
                                            "success",
                                            f"🧪 Posición **FICTICIA** **{tk_sel} ({dir_n})** abierta: {_fmt_qty(qty_n)} acc @ {_fmt_precio_md(px_n)} "
                                            f"(SL {_fmt_precio_md(sl_n if sl_n > 0 else None)} · TP {_fmt_precio_md(tp_n if tp_n > 0 else None)}).",
                                        )
                                    else:
                                        st.session_state["_posiciones_feedback"] = (
                                            "success",
                                            f"📌 Posición **{tk_sel} ({dir_n})** abierta: {_fmt_qty(qty_n)} acc @ {_fmt_precio_md(px_n)} "
                                            f"(SL {_fmt_precio_md(sl_n if sl_n > 0 else None)} · TP {_fmt_precio_md(tp_n if tp_n > 0 else None)}).",
                                        )
                                st.session_state["_pos_rad_colapsar_form"] = True
                                _rerun_app()
                            except ValueError as exc:
                                st.error(f"⚠️ {str(exc).replace('$', '\\$')}")
            else:
                ahora_ny = PositionManager.ahora_ny()
                horario_ext_cfg = bool(params.get("horario_extendido", False))
                ultimo_habil = PositionManager.ultimo_dia_habil_ny(ahora_ny.date())
                inicio_ses = dt_time(4, 0) if horario_ext_cfg else dt_time(9, 30)
                fin_ses = dt_time(20, 0) if horario_ext_cfg else dt_time(16, 0)
                if es_alta_ficticia and replay_ts_iso_eff:
                    try:
                        ts_rep_man = pd.Timestamp(replay_ts_iso_eff).tz_convert("America/New_York")
                        fecha_def_man = ts_rep_man.date()
                        hora_def_man = dt_time(ts_rep_man.hour, ts_rep_man.minute)
                    except Exception:
                        fecha_def_man = ultimo_habil
                        hora_def_man = dt_time(15, 55)
                    rep_man_sig = replay_ts_iso_eff
                    if st.session_state.get("_pos_man_rep_ts_sig") != rep_man_sig:
                        st.session_state["_pos_man_rep_ts_sig"] = rep_man_sig
                        st.session_state["pos_man_fecha"] = fecha_def_man
                        st.session_state["pos_man_hora"] = hora_def_man
                elif PositionManager.es_fin_de_semana_ny(ahora_ny):
                    fecha_def_man = ultimo_habil
                    hora_def_man = dt_time(15, 55)
                elif ahora_ny.time() < inicio_ses:
                    fecha_def_man = PositionManager.ultimo_dia_habil_ny(
                        ahora_ny.date() - timedelta(days=1)
                    )
                    hora_def_man = dt_time(15, 55)
                elif ahora_ny.time() > fin_ses:
                    fecha_def_man = ultimo_habil
                    hora_def_man = dt_time(19, 55) if horario_ext_cfg else dt_time(15, 55)
                else:
                    fecha_def_man = ultimo_habil
                    hora_def_man = dt_time(ahora_ny.hour, ahora_ny.minute)

                if (
                    "pos_man_fecha" in st.session_state
                    and st.session_state["pos_man_fecha"] > ultimo_habil
                ):
                    st.session_state["pos_man_fecha"] = ultimo_habil
                c_rad_tam, c_rad_tk = st.columns([1.0, 1.4])
                with c_rad_tam:
                    modo_tam_man = radio_persistente(
                        "Definir tamaño por:",
                        options=["Acciones", "Monto ($)"],
                        horizontal=True,
                        key="pos_man_modo_tamano",
                        short_id="pmt",
                    )
                with c_rad_tk:
                    modo_tk_man = radio_persistente(
                        "Selección de ticker:",
                        options=["Escribir manual", "Cargar desde caché"],
                        horizontal=True,
                        key="pos_man_modo_ticker",
                        short_id="pmtk",
                    )
                m1, m2, m3, m4 = st.columns(4, vertical_alignment="bottom")
                if modo_tk_man == "Cargar desde caché":
                    cache_tks_man = obtener_tickers_cache()
                    if cache_tks_man:
                        sel_c_prev = (
                            st.session_state.get("pos_man_ticker_cache")
                            if "pos_man_ticker_cache" in st.session_state
                            else st.session_state.get("_mem_pos_man_ticker_cache")
                        )
                        if sel_c_prev not in cache_tks_man:
                            st.session_state["pos_man_ticker_cache"] = cache_tks_man[0]
                        elif "pos_man_ticker_cache" not in st.session_state:
                            st.session_state["pos_man_ticker_cache"] = sel_c_prev
                        tk_man_raw = m1.selectbox(
                            "Ticker (desde caché)",
                            options=cache_tks_man,
                            key="pos_man_ticker_cache",
                        )
                        st.session_state["_mem_pos_man_ticker_cache"] = str(tk_man_raw or "")
                    else:
                        m1.selectbox(
                            "Ticker (desde caché)",
                            options=["(Caché vacía — guarda con 💾)"],
                            disabled=True,
                            key="pos_man_ticker_cache_vacia",
                        )
                        tk_man_raw = ""
                else:
                    if "pos_man_ticker" not in st.session_state and "_mem_pos_man_ticker" in st.session_state:
                        st.session_state["pos_man_ticker"] = st.session_state["_mem_pos_man_ticker"]
                    tk_man_raw = m1.text_input(
                        "Ticker",
                        placeholder="Ej: NVDA, PLTR",
                        key="pos_man_ticker",
                    )
                    st.session_state["_mem_pos_man_ticker"] = str(tk_man_raw or "")
                tk_man = str(tk_man_raw or "").strip().upper()
                dir_man = m2.selectbox(
                    "Dirección",
                    options=["LONG", "SHORT"],
                    key="pos_man_dir",
                )
                px_m_cur = st.session_state.get("pos_man_px", 100.0)
                st.session_state["pos_man_px"] = max(
                    0.01, float(100.0 if px_m_cur is None else px_m_cur)
                )
                px_man = m3.number_input(
                    "Precio entrada ($)",
                    min_value=0.01,
                    step=0.05,
                    format="%.2f",
                    key="pos_man_px",
                )
                qty_man, err_monto_man, cap_conv_man = render_campo_tamano_posicion(
                    col_campo=m4,
                    modo_tamano=modo_tam_man,
                    key_modo="pos_man_modo_tamano",
                    key_qty="pos_man_qty",
                    key_monto="pos_man_monto",
                    precio_entrada=float(px_man),
                    default_qty=10.0,
                    label_qty="Cantidad",
                    permitir_fraccionadas=bool(params.get("permitir_fraccionadas", False)),
                    gestion_riesgo_activa=gestion_riesgo_activa,
                )
                if cap_conv_man:
                    st.caption(cap_conv_man)
                sl_m_cur = st.session_state.get("pos_man_sl", 0.0)
                tp_m_cur = st.session_state.get("pos_man_tp", 0.0)
                st.session_state["pos_man_sl"] = max(
                    0.0, float(0.0 if sl_m_cur is None else sl_m_cur)
                )
                st.session_state["pos_man_tp"] = max(
                    0.0, float(0.0 if tp_m_cur is None else tp_m_cur)
                )
                m5, m6, m7, m8 = st.columns(4)
                sl_man = m5.number_input(
                    "SL ($ · 0=sin SL)",
                    min_value=0.0,
                    step=0.05,
                    format="%.2f",
                    key="pos_man_sl",
                )
                tp_man = m6.number_input(
                    "TP ($ · 0=sin TP)",
                    min_value=0.0,
                    step=0.05,
                    format="%.2f",
                    key="pos_man_tp",
                )
                fecha_man = m7.date_input(
                    "Fecha entrada (NY)",
                    value=fecha_def_man,
                    max_value=ultimo_habil,
                    key="pos_man_fecha",
                )
                hora_man = m8.time_input(
                    "Hora entrada (NY)",
                    value=hora_def_man,
                    key="pos_man_hora",
                )
                m9, m10, m11 = st.columns([1, 1, 2])
                marco_man = m9.selectbox(
                    "Marco",
                    options=["5m", "15m", "1h", "4h", "1D", "1W"],
                    index=0,
                    key="pos_man_marco",
                )
                setup_man = m10.selectbox(
                    "Setup",
                    options=["-", "PULLBACK", "SQUEEZE", "RUPTURA", "TENDENCIA"],
                    key="pos_man_setup",
                )
                nota_man = m11.text_input(
                    "Nota (opcional)",
                    key="pos_man_nota",
                )
                dt_ent_man = datetime.combine(fecha_man, hora_man, tzinfo=TZ_NY)
                _, px_act_man = PositionManager.obtener_ultima_vela_ny(datos_alta, tk_man)
                accion_exist_man = _resolver_accion_posicion_existente(
                    prefijo="pos_man",
                    ticker=tk_man,
                    direccion=dir_man,
                    precio_entrada=float(px_man),
                    cantidad=float(qty_man),
                    sl=(float(sl_man) if sl_man > 0.0 else None),
                    tp=(float(tp_man) if tp_man > 0.0 else None),
                    entrada_ts=dt_ent_man.isoformat(),
                    evaluaciones_abiertas=evaluaciones_abiertas,
                    ficticia=es_alta_ficticia,
                )
                es_prom_man = bool(accion_exist_man["es_promediar"])
                pos_prom_man = accion_exist_man["pos_objetivo"]
                existentes_man = accion_exist_man["existentes"]
                permitir_extra_man = bool(accion_exist_man["permitir"])

                if es_prom_man and isinstance(pos_prom_man, dict):
                    errores_man = PositionManager.validar_niveles_posicion(
                        direccion=dir_man,
                        precio_entrada=float(accion_exist_man["px_prom"]),
                        sl=pos_prom_man.get("sl"),
                        tp=pos_prom_man.get("tp"),
                        cantidad=float(accion_exist_man["qty_total"]),
                        es_apertura=False,
                        precio_actual_ref=px_act_man,
                    )
                else:
                    errores_man = PositionManager.validar_niveles_posicion(
                        direccion=dir_man,
                        precio_entrada=float(px_man),
                        sl=(float(sl_man) if sl_man > 0.0 else None),
                        tp=(float(tp_man) if tp_man > 0.0 else None),
                        cantidad=float(qty_man),
                        es_apertura=True,
                    )
                if tk_man_raw and not tk_man:
                    errores_man.append("Escribe un ticker válido (sin solo espacios).")
                elif tk_man and not _REGEX_TICKER_VALIDO.match(tk_man):
                    errores_man.append(
                        f"El ticker '{tk_man}' tiene un formato inválido (usa letras/números sin espacios, ej. NVDA)."
                    )
                if dt_ent_man > ahora_ny + timedelta(minutes=2):
                    errores_man.append(
                        "La fecha y hora de entrada (NY) no pueden estar en el futuro."
                    )
                estado_mkt_man = PositionManager.evaluar_horario_mercado_ny(dt_ent_man)
                if es_prom_man and isinstance(pos_prom_man, dict):
                    errs_riesgo_man, _ = PositionManager.validar_riesgo_y_capital_posicion(
                        direccion=dir_man,
                        precio_entrada=float(accion_exist_man["px_prom"]),
                        cantidad=float(accion_exist_man["qty_total"]),
                        sl=pos_prom_man.get("sl"),
                        posiciones_abiertas=evaluaciones_abiertas,
                        gestion_riesgo_activa=gestion_riesgo_activa,
                        capital_cuenta=float(params.get("capital", 25000.0)),
                        riesgo_pct=float(params.get("riesgo_pct", 0.005)),
                        exposicion_max_pct=float(params.get("exposicion_max_pct", 50.0)),
                        permitir_fraccionadas=bool(params.get("permitir_fraccionadas", False)),
                        es_edicion=True,
                        pos_id_actual=pos_prom_man["id"],
                        cantidad_previa=float(pos_prom_man.get("cantidad") or 0.0),
                        sl_previo=pos_prom_man.get("sl"),
                        precio_entrada_previo=float(pos_prom_man.get("precio_entrada") or 0.0),
                        solo_ficticias=es_alta_ficticia,
                    )
                    if (
                        gestion_riesgo_activa
                        and not bool(params.get("permitir_fraccionadas", False))
                        and abs(float(qty_man) - round(float(qty_man))) > 1e-4
                    ):
                        msg_fm = (
                            "Las acciones fraccionadas están desactivadas en 💼 Gestión de Riesgo. "
                            "Ingresa una cantidad entera para promediar (o activa 'Permitir acciones fraccionadas')."
                        )
                        if msg_fm not in errs_riesgo_man:
                            errs_riesgo_man.append(msg_fm)
                else:
                    errs_riesgo_man, _ = PositionManager.validar_riesgo_y_capital_posicion(
                        direccion=dir_man,
                        precio_entrada=float(px_man),
                        cantidad=float(qty_man),
                        sl=(float(sl_man) if sl_man > 0.0 else None),
                        posiciones_abiertas=evaluaciones_abiertas,
                        gestion_riesgo_activa=gestion_riesgo_activa,
                        capital_cuenta=float(params.get("capital", 25000.0)),
                        riesgo_pct=float(params.get("riesgo_pct", 0.005)),
                        exposicion_max_pct=float(params.get("exposicion_max_pct", 50.0)),
                        permitir_fraccionadas=bool(params.get("permitir_fraccionadas", False)),
                        es_edicion=False,
                        solo_ficticias=es_alta_ficticia,
                    )
                ref_mkt_man = None
                avisos_px_man: list[str] = []
                if tk_man and _REGEX_TICKER_VALIDO.match(tk_man):
                    ref_mkt_man = MarketDataService.obtener_referencia_precio_fecha(
                        tk_man, dt_ent_man, datos_mtf_raw=datos_mtf_raw
                    )
                    if isinstance(ref_mkt_man, dict) and ref_mkt_man.get("precio_ref"):
                        errs_px_man, avisos_px_man = PositionManager.validar_coherencia_precio_mercado(
                            precio_entrada=float(px_man),
                            precio_ref=ref_mkt_man["precio_ref"],
                            low_dia=ref_mkt_man.get("low"),
                            high_dia=ref_mkt_man.get("high"),
                            ticker=tk_man,
                            fecha_txt=ref_mkt_man.get("fecha", ""),
                        )
                        errores_man.extend(errs_px_man)

                if isinstance(ref_mkt_man, dict) and ref_mkt_man.get("precio_ref"):
                    rango_ref_txt = (
                        f" · rango \\${ref_mkt_man['low']:,.2f}–\\${ref_mkt_man['high']:,.2f}"
                        if (ref_mkt_man.get("low") and ref_mkt_man.get("high"))
                        else ""
                    )
                    st.caption(
                        f"📊 Referencia **{tk_man}** ({ref_mkt_man.get('fecha', '')}): "
                        f"**\\${ref_mkt_man['precio_ref']:,.2f}**{rango_ref_txt}"
                    )
                if gestion_riesgo_activa:
                    cap_man = PositionManager.calcular_capital_disponible(
                        evaluaciones_abiertas,
                        capital_cuenta=float(params.get("capital", 25000.0)),
                        solo_ficticias=es_alta_ficticia,
                    )
                    tope_man = float(params.get("capital", 25000.0)) * (
                        float(params.get("exposicion_max_pct", 50.0)) / 100.0
                    )
                    etq_disp_man = "Disponible (ficticio)" if es_alta_ficticia else "Disponible"
                    st.caption(
                        f"💵 Inversión{' extra' if es_prom_man else ''}: **\\${float(px_man) * float(qty_man):,.2f}** · "
                        f"{etq_disp_man}: **\\${cap_man['capital_disponible']:,.2f}** · "
                        f"Tope/op ({float(params.get('exposicion_max_pct', 50.0)):.0f}%): **\\${tope_man:,.2f}**"
                    )
                if err_monto_man:
                    errores_man = [
                        e for e in errores_man if "cantidad de acciones" not in e.lower()
                    ]
                    errores_man.insert(0, err_monto_man)
                for err_m in errores_man:
                    st.error(f"⚠️ {err_m.replace('$', '\\$')}")
                for av_px_m in avisos_px_man:
                    st.warning(f"⚠️ {av_px_m.replace('$', '\\$')}")
                forzar_riesgo_man = True
                if errs_riesgo_man:
                    for err_rm in errs_riesgo_man:
                        st.warning(f"⚠️ {err_rm.replace('$', '\\$')}")
                    forzar_riesgo_man = st.checkbox(
                        "Forzar registro superando límites de Gestión de Riesgo / Capital (orden ya ejecutada en bróker)",
                        value=False,
                        key="pos_man_forzar_riesgo",
                    )
                habilitar_fuera_mkt_man = True
                if not estado_mkt_man["en_horario_regular"]:
                    st.warning(f"🕒 {estado_mkt_man['motivo']}")
                    habilitar_fuera_mkt_man = st.checkbox(
                        "🕒 Habilitar operación fuera de mercado",
                        value=False,
                        key="pos_man_fuera_mercado",
                        help="Permite registrar esta entrada manual aunque la fecha/hora elegida esté fuera de la sesión regular (L–V 09:30–16:00 NY).",
                    )
                forzar_limite_diario_man = True
                if not es_alta_ficticia and limite_diario_alcanzado:
                    mot_ld_m = " · ".join(limite_diario.get("motivos") or []).replace("$", "\\$")
                    st.error(f"🛑 Límite de pérdida diaria alcanzado: {mot_ld_m}.")
                    forzar_limite_diario_man = st.checkbox(
                        "Confirmo registrar entrada manual pese a haber alcanzado el límite de pérdida diaria",
                        value=False,
                        key="pos_man_forzar_limite_diario",
                    )

                cond_man = cond_tpl_default
                errores_cond_man: list[str] = []
                if not es_prom_man:
                    forzar_sync_man = bool(
                        st.session_state.pop("_pos_man_forzar_sync_cond", False)
                        or st.session_state.get("_pos_man_tpl_ver") != tpl_ver_actual
                    )
                    st.session_state["_pos_man_tpl_ver"] = tpl_ver_actual
                    cond_man, errores_cond_man = _render_editor_condiciones_cierre(
                        prefijo_key="pos_man_cond",
                        valor_inicial=cond_tpl_default,
                        direccion=dir_man,
                        precio_entrada=float(px_man),
                        precio_actual_ref=px_act_man,
                        ticker=tk_man,
                        marco_default=marco_man,
                        motor_por_tk_marco=motor_por_tk_marco,
                        cuadro_est=cuadro_est,
                        marco_activo=marco_activo_cfg,
                        advisor_activo=advisor_activo,
                        datos_mtf_raw=datos_mtf_raw,
                        modo_replay=modo_replay,
                        desaceleracion_activa=desac_activa_cfg,
                        forzar_sincronizacion=forzar_sync_man,
                    )
                    IntradayStateManager.registrar_edicion_viva_condiciones(
                        "pos_man_cond",
                        cond_man,
                        tpl_ver_actual,
                        forzar_sync=forzar_sync_man,
                    )
                    if cond_man.get("activa"):
                        tm1, tm2 = st.columns([1.6, 2.4])
                        if tm1.button(
                            "⭐ Guardar como plantilla por defecto",
                            key="btn_guardar_tpl_cond_man",
                            disabled=bool(errores_cond_man),
                            use_container_width=True,
                            help="Guarda estas reglas del motor Warren para pre-cargarlas en nuevas posiciones y capturarlas en 🧩 Chunckies.",
                        ):
                            IntradayStateManager.guardar_plantilla_condiciones_cierre(
                                cond_man, params_base=params
                            )
                            st.session_state["_posiciones_feedback"] = (
                                "success",
                                "⭐ Plantilla de condiciones de cierre guardada por defecto (también disponible en 🧩 Chunckies).",
                            )
                            _rerun_app()
                        if cond_tpl_default.get("activa"):
                            tm2.caption(
                                f"📌 Plantilla por defecto activa: **{resumir_condiciones_cierre(cond_tpl_default)}**"
                            )
                    elif cond_tpl_default.get("activa"):
                        tm1, tm2 = st.columns([1.6, 2.4])
                        if tm1.button(
                            "🚫 Desactivar plantilla por defecto",
                            key="btn_guardar_tpl_cond_man",
                            use_container_width=True,
                            help="Deja de precargar el cierre condicional automáticamente en nuevas posiciones.",
                        ):
                            IntradayStateManager.guardar_plantilla_condiciones_cierre(
                                cond_man, params_base=params
                            )
                            st.session_state["_posiciones_feedback"] = (
                                "info",
                                "🚫 Plantilla por defecto de condiciones de cierre desactivada.",
                            )
                            _rerun_app()
                        tm2.caption(
                            f"📌 Plantilla por defecto activa: **{resumir_condiciones_cierre(cond_tpl_default)}**"
                        )

                lbl_btn_man = (
                    (
                        f"🧪 Promediar FICTICIA en {tk_man} (+{_fmt_qty(qty_man)} acc → prom. {_fmt_precio(accion_exist_man['px_prom'])})"
                        if es_alta_ficticia
                        else f"➕ Promediar en {tk_man} (+{_fmt_qty(qty_man)} acc → prom. {_fmt_precio(accion_exist_man['px_prom'])})"
                    )
                    if es_prom_man
                    else (
                        "🧪 Registrar posición manual FICTICIA"
                        if es_alta_ficticia
                        else "📌 Registrar posición manual"
                    )
                )
                if st.button(
                    lbl_btn_man,
                    key="btn_abrir_pos_manual",
                    type="primary",
                    disabled=(
                        (not tk_man)
                        or bool(errores_man)
                        or bool(errores_cond_man)
                        or not permitir_extra_man
                        or not forzar_riesgo_man
                        or not forzar_limite_diario_man
                        or not habilitar_fuera_mkt_man
                    ),
                    use_container_width=True,
                ):
                    tk_ok, motivo_tk = MarketDataService.validar_ticker(tk_man)
                    if not tk_ok:
                        st.error(
                            f"⚠️ El ticker **{tk_man}** no es válido o no tiene datos recientes en mercado ({motivo_tk})."
                        )
                    else:
                        dt_ent = datetime.combine(fecha_man, hora_man, tzinfo=TZ_NY)
                        try:
                            if es_prom_man and isinstance(pos_prom_man, dict):
                                upd_man = PositionManager.anadir_a_posicion(
                                    pos_prom_man["id"],
                                    cantidad_extra=float(qty_man),
                                    precio_extra=float(px_man),
                                    nota_extra=nota_man,
                                    params_riesgo=params,
                                    ignorar_limites_riesgo=bool(errs_riesgo_man and forzar_riesgo_man),
                                    ts_referencia_iso=dt_ent.isoformat(),
                                )
                                if upd_man:
                                    pref_f_m = "🧪 [Ficticia] " if es_alta_ficticia else ""
                                    st.session_state["_posiciones_feedback"] = (
                                        "success",
                                        f"➕ {pref_f_m}Promediada posición **{tk_man} ({dir_man})**: +{_fmt_qty(qty_man)} acc @ {_fmt_precio_md(px_man)} · "
                                        f"Total: **{_fmt_qty(upd_man['cantidad'])} acc** · "
                                        f"Nuevo promedio: **{_fmt_precio_md(upd_man['precio_entrada'])}**.",
                                    )
                            else:
                                PositionManager.abrir_posicion(
                                    ticker=tk_man,
                                    direccion=dir_man,
                                    precio_entrada=float(px_man),
                                    cantidad=float(qty_man),
                                    sl=(float(sl_man) if sl_man > 0.0 else None),
                                    tp=(float(tp_man) if tp_man > 0.0 else None),
                                    marco=marco_man,
                                    setup=setup_man,
                                    entrada_ts=dt_ent.isoformat(),
                                    nota=nota_man,
                                    condiciones_cierre=cond_man,
                                    params_riesgo=params,
                                    ignorar_limites_riesgo=bool(errs_riesgo_man and forzar_riesgo_man),
                                    permitir_duplicado=bool(existentes_man and permitir_extra_man),
                                    horario_extendido=False,
                                    permitir_fuera_mercado=bool(
                                        (not estado_mkt_man["en_horario_regular"]) and habilitar_fuera_mkt_man
                                    ),
                                    ficticia=es_alta_ficticia,
                                )
                                if es_alta_ficticia:
                                    st.session_state["_posiciones_feedback"] = (
                                        "success",
                                        f"🧪 Posición manual **FICTICIA** **{tk_man} ({dir_man})** registrada desde {dt_ent.strftime('%Y-%m-%d %H:%M NY')}.",
                                    )
                                else:
                                    st.session_state["_posiciones_feedback"] = (
                                        "success",
                                        f"📌 Posición manual **{tk_man} ({dir_man})** registrada desde {dt_ent.strftime('%Y-%m-%d %H:%M NY')}.",
                                    )
                            st.session_state["_pos_man_limpiar_form"] = True
                            _rerun_app()
                        except ValueError as exc:
                            st.error(f"⚠️ {str(exc).replace('$', '\\$')}")

        if "condiciones_pos" in (
            st.session_state.get("presets_secciones_multiselect") or []
        ):
            cond_viva_sync = IntradayStateManager.leer_condiciones_cierre_vivas(
                fallback=cond_tpl_default
            )
            if st.session_state.get("_sidebar_cond_vivo_mostrado") != cond_viva_sync:
                _rerun_app()

        st.divider()

        # 5) Diario de posiciones cerradas y estadísticas reales (con filtro por rango de fechas)
        st.markdown("#### 📒 Diario de Operaciones Cerradas y Ganancia Neta")
        if not posiciones_cerradas:
            st.caption(
                "Aún no tienes operaciones cerradas. Cuando cierres posiciones abiertas, aquí se calcularán tu Ganancia Neta (ganancias menos pérdidas), Win Rate, R neto, Profit Factor y rendimiento por Setup."
            )
            return

        hoy_ny = datetime.now(TZ_NY).date()
        fechas_disp = [
            f
            for f in (
                PositionManager._normalizar_fecha_ny(p.get("salida_ts") or p.get("entrada_ts"))
                for p in posiciones_cerradas
            )
            if f is not None
        ]
        fecha_min_hist = min(fechas_disp) if fechas_disp else (hoy_ny - timedelta(days=7))
        fecha_max_hist = min(max(fechas_disp), hoy_ny) if fechas_disp else hoy_ny
        if fecha_min_hist > hoy_ny:
            fecha_min_hist = hoy_ny

        cf1, cf2, cf3 = st.columns([1.6, 1.2, 1.2])
        modo_rango = cf1.selectbox(
            "Periodo a analizar (fecha cierre NY):",
            options=[
                "Todo el historial",
                "Hoy",
                "Últimos 2 días",
                "Últimos 7 días",
                "Últimos 30 días",
                "Rango personalizado",
            ],
            key="pos_diario_modo_rango",
        )

        fecha_desde_f = None
        fecha_hasta_f = None
        if modo_rango == "Hoy":
            fecha_desde_f = hoy_ny
            fecha_hasta_f = hoy_ny
        elif modo_rango == "Últimos 2 días":
            fecha_desde_f = hoy_ny - timedelta(days=1)
            fecha_hasta_f = hoy_ny
        elif modo_rango == "Últimos 7 días":
            fecha_desde_f = hoy_ny - timedelta(days=6)
            fecha_hasta_f = hoy_ny
        elif modo_rango == "Últimos 30 días":
            fecha_desde_f = hoy_ny - timedelta(days=29)
            fecha_hasta_f = hoy_ny
        elif modo_rango == "Rango personalizado":
            if (
                "pos_diario_fecha_desde" in st.session_state
                and st.session_state["pos_diario_fecha_desde"] > hoy_ny
            ):
                st.session_state["pos_diario_fecha_desde"] = hoy_ny
            if (
                "pos_diario_fecha_hasta" in st.session_state
                and st.session_state["pos_diario_fecha_hasta"] > hoy_ny
            ):
                st.session_state["pos_diario_fecha_hasta"] = hoy_ny
            fecha_desde_f = cf2.date_input(
                "Desde (NY)",
                value=fecha_min_hist,
                max_value=hoy_ny,
                key="pos_diario_fecha_desde",
            )
            fecha_hasta_f = cf3.date_input(
                "Hasta (NY)",
                value=fecha_max_hist,
                max_value=hoy_ny,
                key="pos_diario_fecha_hasta",
            )
            if fecha_desde_f > fecha_hasta_f:
                st.warning(
                    "⚠️ La fecha **Desde** es posterior a **Hasta**; se invirtió el rango automáticamente."
                )
                fecha_desde_f, fecha_hasta_f = fecha_hasta_f, fecha_desde_f

        tks_cerr_disp = sorted(
            {
                str(p.get("ticker", "")).strip().upper()
                for p in posiciones_cerradas
                if str(p.get("ticker", "")).strip()
            }
        )
        mots_cerr_disp = sorted(
            {
                str(p.get("motivo_cierre", "")).strip()
                for p in posiciones_cerradas
                if str(p.get("motivo_cierre", "")).strip()
            }
        )
        favs_diario_raw = st.session_state.get(
            "multiselect_favoritos_ejecucion",
            st.session_state.get(
                "favoritos_ejecucion",
                params.get("favoritos_ejecucion", []),
            ),
        )
        favs_diario = list(
            dict.fromkeys(
                str(t).strip().upper()
                for t in (favs_diario_raw or [])
                if str(t).strip()
            )
        )
        usar_favs_diario = st.checkbox(
            "⭐ Filtrar por Favoritos",
            key="pos_diario_usar_favoritos",
            help="Muestra tus tickers de ⭐ Favoritos en un campo deshabilitado y filtra el diario con ellos.",
        )

        cf_t, cf_tc, cf_m, cf_tipo = st.columns(
            [1.2, 0.28, 1.25, 1.0], vertical_alignment="bottom"
        )
        invalidos_diario_tk: list[str] = []
        if usar_favs_diario:
            st.session_state["pos_diario_filtro_favoritos_ro"] = list(favs_diario)
            cf_t.multiselect(
                "Favoritos cargados:",
                options=favs_diario,
                key="pos_diario_filtro_favoritos_ro",
                disabled=True,
                placeholder="Sin favoritos cargados...",
            )
            cf_tc.button(
                "📋",
                key="btn_cache_load_diario_tickers_dis",
                disabled=True,
                help="Desactiva '⭐ Filtrar por Favoritos' para cargar desde caché.",
                use_container_width=True,
            )
            tickers_filtro_d = list(favs_diario)
        else:
            if (
                "pos_diario_filtro_tickers" not in st.session_state
                and "_mem_pos_diario_filtro_tickers" in st.session_state
            ):
                st.session_state["pos_diario_filtro_tickers"] = list(
                    st.session_state["_mem_pos_diario_filtro_tickers"]
                )
            precargar_campo_cache(
                "pos_diario_filtro_tickers",
                mirror_keys=("_mem_pos_diario_filtro_tickers",),
            )
            sel_d_prev = [
                str(t).strip().upper()
                for t in (st.session_state.get("pos_diario_filtro_tickers") or [])
                if str(t).strip()
            ]
            opts_diario_tk = list(dict.fromkeys(sel_d_prev))
            if sel_d_prev != list(st.session_state.get("pos_diario_filtro_tickers") or []):
                st.session_state["pos_diario_filtro_tickers"] = sel_d_prev
            def _validar_diario_tk_cb(_conocidos=tuple(tks_cerr_disp)) -> None:
                raw_s = list(st.session_state.get("pos_diario_filtro_tickers") or [])
                val_s, inv_s = validar_tickers_manuales_multiselect(
                    raw_s,
                    conocidos=set(_conocidos) | set(obtener_tickers_cache()),
                )
                st.session_state["pos_diario_filtro_tickers"] = val_s
                st.session_state["_mem_pos_diario_filtro_tickers"] = list(val_s)
                if inv_s:
                    st.session_state["_pos_diario_tk_invalidos"] = inv_s

            try:
                tickers_sel_raw = cf_t.multiselect(
                    "Filtrar por Ticker (vacío = todos):",
                    options=opts_diario_tk,
                    key="pos_diario_filtro_tickers",
                    accept_new_options=True,
                    on_change=_validar_diario_tk_cb,
                    placeholder="Escribe ticker o pulsa 📋...",
                )
            except TypeError:
                tickers_sel_raw = cf_t.multiselect(
                    "Filtrar por Ticker (vacío = todos):",
                    options=sorted(
                        dict.fromkeys([*tks_cerr_disp, *sel_d_prev]),
                        key=lambda s: s.lower(),
                    ),
                    key="pos_diario_filtro_tickers",
                    placeholder="Escribe o pulsa 📋...",
                )
            tickers_filtro_d = [
                str(t).strip().upper()
                for t in (tickers_sel_raw or [])
                if str(t).strip()
            ]
            st.session_state["_mem_pos_diario_filtro_tickers"] = list(tickers_filtro_d)
            invalidos_diario_tk = list(st.session_state.pop("_pos_diario_tk_invalidos", []) or [])
            render_boton_cargar_cache(
                cf_tc,
                key="btn_cache_load_diario_tickers",
                destino_widget_key="pos_diario_filtro_tickers",
                modo="multiselect",
                opciones=None,
                mirror_keys=("_mem_pos_diario_filtro_tickers",),
            )
        motivos_filtro_d = cf_m.multiselect(
            "Filtrar por Motivo de cierre (vacío = todos):",
            options=mots_cerr_disp,
            key="pos_diario_filtro_motivos",
        )
        tipo_filtro_d = cf_tipo.selectbox(
            "Tipo de operación:",
            options=["Todas", "Solo reales", "Solo ficticias"],
            key="pos_diario_filtro_tipo",
            help="Separa tus estadísticas reales de tus pruebas de backtesting (🧪 Ficticia).",
        )
        if invalidos_diario_tk:
            st.warning(
                f"⚠️ Ticker(s) inválido(s) o sin datos ignorados en el filtro: **{', '.join(invalidos_diario_tk)}**"
            )

        cerradas_filtradas = PositionManager.filtrar_cerradas(
            posiciones_cerradas,
            fecha_desde=fecha_desde_f,
            fecha_hasta=fecha_hasta_f,
            tickers=tickers_filtro_d,
            motivos=motivos_filtro_d,
            tipo_operacion=tipo_filtro_d,
        )
        resumen_diario = PositionManager.resumir_portafolio(
            [],
            cerradas_filtradas,
            capital_cuenta=float(params.get("capital", 25000.0)),
        )

        if fecha_desde_f is not None and fecha_hasta_f is not None:
            rango_txt = (
                f"{fecha_desde_f.isoformat()}"
                if fecha_desde_f == fecha_hasta_f
                else f"{fecha_desde_f.isoformat()} → {fecha_hasta_f.isoformat()}"
            )
        else:
            rango_txt = f"Todo ({fecha_min_hist.isoformat()} → {fecha_max_hist.isoformat()})"

        gan_bruta = float(resumen_diario.get("ganancia_bruta_usd", 0.0))
        per_bruta = float(resumen_diario.get("perdida_bruta_usd", 0.0))
        gan_neta = float(resumen_diario.get("ganancia_neta_usd", 0.0))
        n_cerr_f = int(resumen_diario.get("n_cerradas", 0))
        n_gan_f = int(resumen_diario.get("n_ganadoras", 0))
        n_per_f = int(resumen_diario.get("n_perdedoras", 0))

        filtros_extra_txt = []
        if tickers_filtro_d:
            filtros_extra_txt.append(f"Tickers: **{', '.join(tickers_filtro_d)}**")
        if motivos_filtro_d:
            filtros_extra_txt.append(f"Motivos: **{', '.join(motivos_filtro_d)}**")
        if tipo_filtro_d != "Todas":
            filtros_extra_txt.append(f"Tipo: **{tipo_filtro_d}**")
        extra_str_d = f" · {' · '.join(filtros_extra_txt)}" if filtros_extra_txt else ""

        st.caption(
            f"📅 Periodo: **{rango_txt}**{extra_str_d} ({n_cerr_f} de {len(posiciones_cerradas)} operaciones) · "
            f"Ganancia Neta = **{_fmt_signed_usd_md(gan_bruta)}** − **\\${per_bruta:,.2f}** = **{_fmt_signed_usd_md(gan_neta)}**"
        )

        if not cerradas_filtradas:
            st.info(
                f"No hay operaciones cerradas que coincidan con el filtro (**{rango_txt}**). Ajusta fechas, ticker o motivo."
            )
            return

        wr = resumen_diario.get("win_rate_pct", np.nan)
        r_tot = resumen_diario.get("r_total", np.nan)
        r_prom = resumen_diario.get("r_promedio", np.nan)
        pf = resumen_diario.get("profit_factor", np.nan)

        m1, m2, m3 = st.columns(3)
        _metric_sin_flecha(
            m1,
            "Ganancia Neta",
            _fmt_signed_usd(gan_neta),
            delta=f"{n_cerr_f} ops ({n_gan_f}G / {n_per_f}P)",
            delta_color="off",
        )
        _metric_sin_flecha(
            m2,
            "Ganancias",
            _fmt_signed_usd(gan_bruta) if gan_bruta > 0 else "$0.00",
            delta=f"{n_gan_f} ganadora(s)",
            delta_color="off",
        )
        _metric_sin_flecha(
            m3,
            "Pérdidas",
            f"-${per_bruta:,.2f}" if per_bruta > 0 else "$0.00",
            delta=f"{n_per_f} perdedora(s)",
            delta_color="off",
        )

        q1_k, q2_k, q3_k = st.columns(3)
        _metric_sin_flecha(q1_k, "Win Rate", f"{wr:.1f}%" if np.isfinite(wr) else "-")
        _metric_sin_flecha(
            q2_k,
            "R Neto",
            _fmt_r(r_tot) if np.isfinite(r_tot) else "-",
            delta=(
                f"Prom: {_fmt_r(r_prom)}" if np.isfinite(r_prom)
                else (None if np.isfinite(r_tot) else "posiciones sin SL")
            ),
            delta_color="off",
        )
        pf_txt = "∞" if pf == float("inf") else (f"{pf:.2f}" if np.isfinite(pf) else "-")
        _metric_sin_flecha(
            q3_k, "Profit Factor", pf_txt, delta=("sin pérdidas aún" if pf == float("inf") else None)
        )

        fig_eq = IntradayChartsView.graficar_curva_ganancia_diario(cerradas_filtradas)
        if fig_eq is not None:
            st.plotly_chart(fig_eq, width="stretch")

        cerradas_ord = sorted(
            cerradas_filtradas,
            key=lambda p: str(p.get("salida_ts") or p.get("entrada_ts") or ""),
            reverse=True,
        )
        filas_cerr = []
        for p in cerradas_ord:
            mot_val_d = str(p.get("motivo_cierre", "-") or "-")
            mot_ui_d = f"✂️ {mot_val_d}" if p.get("es_parcial") else mot_val_d
            filas_cerr.append(
                {
                    "Salida NY": _fmt_fecha_ny(p.get("salida_ts", "")),
                    "Ticker": p["ticker"],
                    "Tipo": "🧪 Ficticia" if p.get("ficticia") else "Real",
                    "Dir.": p["direccion"],
                    "Setup": p.get("setup", "-"),
                    "Marco": p.get("marco", "-"),
                    "Entrada": _fmt_precio(p.get("precio_entrada")),
                    "Salida": _fmt_precio(p.get("precio_salida")),
                    "Cant.": _fmt_qty(p.get("cantidad")),
                    "Motivo": mot_ui_d,
                    "PnL $": _fmt_signed_usd(p.get("pnl_usd_realizado")),
                    "PnL %": _fmt_signed_pct(p.get("pnl_pct_realizado")),
                    "R": _fmt_r(p.get("r_realizado")),
                    "Nota": p.get("nota", ""),
                }
            )
        df_cerr = pd.DataFrame(filas_cerr)
        pag_cerr = preparar_paginacion(
            len(df_cerr),
            key="pos_cerradas",
            permitir_todos=False,
            default_tamano=10,
            opciones_tamano=(5, 10),
        )
        df_cerr_pag = df_cerr.iloc[pag_cerr["inicio"] : pag_cerr["fin"]].copy()
        styler_cerr = df_cerr_pag.style.map(
            self._estilo_pnl_col, subset=["PnL $", "PnL %", "R"]
        ).map(self._estilo_tipo_col, subset=["Tipo"])
        st.dataframe(
            styler_cerr,
            width="stretch",
            hide_index=True,
            column_config={
                "Tipo": st.column_config.TextColumn(
                    "Tipo",
                    help=(
                        "Origen de la operación cerrada:\n"
                        "- **Real**: operación registrada en vivo.\n"
                        "- **🧪 Ficticia**: operación simulada de Backtesting en Modo Replay."
                    ),
                )
            },
        )
        render_barra_paginacion(pag_cerr, etiqueta_items="operaciones")
        if tickers_filtro_d:
            df_cache_cerr = pd.DataFrame({"Ticker": list(tickers_filtro_d)})
            render_barra_guardar_cache_tabla(
                df_cache_cerr,
                df_cache_cerr,
                key="pos_cerradas",
                etiqueta_origen="Diario de Operaciones",
            )
        else:
            render_barra_guardar_cache_tabla(
                df_cerr_pag,
                df_cerr,
                key="pos_cerradas",
                etiqueta_origen="Diario de Operaciones",
            )

        df_setups = PositionManager.resumen_cerradas_por_setup(cerradas_filtradas)
        if not df_setups.empty:
            st.markdown("**Resumen por Setup**")
            df_setups_ui = df_setups.copy()
            if "PnL $" in df_setups_ui.columns:
                df_setups_ui["PnL $"] = df_setups_ui["PnL $"].apply(_fmt_signed_usd)
            styler_setups = df_setups_ui.style.map(
                self._estilo_pnl_col,
                subset=[c for c in ("R prom.", "R total", "PnL $") if c in df_setups_ui.columns],
            )
            st.dataframe(
                styler_setups,
                width="stretch",
                hide_index=True,
            )

        cerradas_csv = [
            {**p, "ficticia": bool(p.get("ficticia", False))} for p in cerradas_ord
        ]
        csv_bytes = pd.DataFrame(cerradas_csv).to_csv(index=False).encode("utf-8")
        st.download_button(
            "⬇️ Exportar diario CSV",
            data=csv_bytes,
            file_name="diario_posiciones_cerradas.csv",
            mime="text/csv",
        )

        etq_cerr_base = [
            (
                p["id"],
                f"{'🧪 [Ficticia] ' if p.get('ficticia') else ''}{_fmt_fecha_ny(p.get('salida_ts', ''))} · {p['ticker']} ({p['direccion']}) · "
                f"{p.get('motivo_cierre', '-')} · {_fmt_signed_usd(p.get('pnl_usd_realizado'))}",
            )
            for p in cerradas_ord
        ]
        conteo_cerr: dict[str, int] = {}
        for _, eb_c in etq_cerr_base:
            conteo_cerr[eb_c] = conteo_cerr.get(eb_c, 0) + 1
        mapa_cerr = {
            pid: (f"{eb_c} · #{pid[-4:]}" if conteo_cerr[eb_c] > 1 else eb_c)
            for pid, eb_c in etq_cerr_base
        }

        with expander_persistente(
            "🛠️ Editar nota/motivo o limpiar operaciones cerradas",
            key="exp_pos_editar_cerradas",
            short_id="pce",
            default_expanded=False,
        ):
            cg_ed, cg_limp = st.columns(2)
            with cg_ed:
                st.markdown("**✏️ Editar operación cerrada**")
                cerr_sel = st.selectbox(
                    "Operación cerrada:",
                    options=list(mapa_cerr.keys()),
                    format_func=lambda pid: mapa_cerr[pid],
                    key="pos_cerrada_del_sel",
                )
                p_cerr_sel = next((p for p in cerradas_ord if p["id"] == cerr_sel), cerradas_ord[0])
                mot_actual_c = str(p_cerr_sel.get("motivo_cierre", "Manual") or "Manual")
                opts_mot_c = list(MOTIVOS_CIERRE_VALIDOS)
                if mot_actual_c not in opts_mot_c:
                    opts_mot_c.append(mot_actual_c)
                k_cmot = f"pos_cerr_mot_{cerr_sel}"
                k_cnota = f"pos_cerr_nota_{cerr_sel}"
                sig_c_k = f"_sig_cerr_edit_{cerr_sel}"
                sig_c_val = (mot_actual_c, str(p_cerr_sel.get("nota", "") or ""))
                if st.session_state.get(sig_c_k) != sig_c_val:
                    st.session_state[sig_c_k] = sig_c_val
                    st.session_state[k_cmot] = mot_actual_c
                    st.session_state[k_cnota] = str(p_cerr_sel.get("nota", "") or "")
                else:
                    st.session_state.setdefault(k_cmot, mot_actual_c)
                    st.session_state.setdefault(k_cnota, str(p_cerr_sel.get("nota", "") or ""))

                mot_cerr_ed = st.selectbox(
                    "Motivo de cierre",
                    options=opts_mot_c,
                    key=k_cmot,
                )
                nota_cerr_ed = st.text_input(
                    "Nota",
                    key=k_cnota,
                )
                bc1, bc2 = st.columns(2)
                if bc1.button(
                    "💾 Guardar cambios",
                    key=f"btn_upd_cerr_{cerr_sel}",
                    type="primary",
                    use_container_width=True,
                ):
                    PositionManager.actualizar_posicion_cerrada(
                        cerr_sel,
                        motivo_cierre=mot_cerr_ed,
                        nota=nota_cerr_ed,
                    )
                    st.session_state["_posiciones_feedback"] = (
                        "success",
                        f"💾 Registro cerrado de **{p_cerr_sel['ticker']}** actualizado ({mot_cerr_ed}).",
                    )
                    _rerun_app()
                if bc2.button(
                    "🗑️ Borrar cerrada",
                    key="btn_borrar_pos_cerrada",
                    use_container_width=True,
                ):
                    PositionManager.eliminar_posicion(cerr_sel)
                    st.session_state["_posiciones_feedback"] = (
                        "info",
                        "🗑️ Registro cerrado eliminado del diario.",
                    )
                    _rerun_app()

            with cg_limp:
                st.markdown("**🧹 Limpiar operaciones de prueba / en lote**")
                if st.session_state.pop("_pos_diario_bulk_reset", False):
                    st.session_state["pos_diario_bulk_sel"] = []
                    st.session_state["pos_diario_bulk_all"] = False
                    st.session_state["pos_diario_bulk_confirm"] = False
                else:
                    st.session_state.setdefault("pos_diario_bulk_sel", [])
                    st.session_state.setdefault("pos_diario_bulk_all", False)
                    st.session_state.setdefault("pos_diario_bulk_confirm", False)
                st.session_state["pos_diario_bulk_sel"] = [
                    pid for pid in st.session_state["pos_diario_bulk_sel"] if pid in mapa_cerr
                ]
                bulk_all_activo = bool(st.session_state.get("pos_diario_bulk_all", False))
                bulk_sel = st.multiselect(
                    "Selecciona operaciones a eliminar:",
                    options=list(mapa_cerr.keys()),
                    format_func=lambda pid: mapa_cerr[pid],
                    key="pos_diario_bulk_sel",
                    disabled=bulk_all_activo,
                )
                bulk_all = st.checkbox(
                    f"Seleccionar todas las {len(cerradas_ord)} operación(es) del filtro actual",
                    key="pos_diario_bulk_all",
                )
                ids_a_borrar = list(mapa_cerr.keys()) if bulk_all else list(bulk_sel)
                bulk_confirm = False
                if ids_a_borrar:
                    bulk_confirm = st.checkbox(
                        f"Confirmo eliminar permanentemente {len(ids_a_borrar)} operación(es) cerrada(s)",
                        key="pos_diario_bulk_confirm",
                    )
                if st.button(
                    f"🧹 Eliminar seleccionadas ({len(ids_a_borrar)})",
                    key="btn_bulk_borrar_cerradas",
                    disabled=(not ids_a_borrar) or (not bulk_confirm),
                    use_container_width=True,
                ):
                    n_borr = PositionManager.eliminar_posiciones_cerradas(ids_a_borrar)
                    st.session_state["_pos_diario_bulk_reset"] = True
                    st.session_state["_posiciones_feedback"] = (
                        "info",
                        f"🧹 Se eliminaron **{n_borr}** operación(es) cerrada(s) del diario.",
                    )
                    _rerun_app()
