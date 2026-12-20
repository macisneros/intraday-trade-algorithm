"""Componentes Streamlit reutilizables de la pestaña de Posiciones (tamaño, plan, condiciones)."""
from __future__ import annotations

from datetime import datetime
import math
import numpy as np
import pandas as pd
import streamlit as st
from advisor.desaceleracion import VEREDICTOS_NEUTRALES
from nucleo.posiciones_logica import (
    _extraer_impulso_pct_de_fila_motor,
    _fmt_fecha_ny,
    _fmt_precio,
    _fmt_precio_md,
    _fmt_qty,
    calcular_cantidad_desde_monto,
)
from positions_manager import (
    CONDICIONES_CIERRE_DEFAULT,
    MARCOS_EVAL_CONDICION,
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
from ui.market_service import MarketDataService
from ui.sidebar_helpers import radio_persistente
from ui.state_manager import IntradayStateManager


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

