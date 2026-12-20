"""Sub-vista del expander '➕ Registrar Nueva Posición' (desde señal/radar y entrada manual)."""
from __future__ import annotations

from datetime import datetime, time as dt_time, timedelta
import pandas as pd
import streamlit as st
from nucleo.posiciones_logica import (
    _fmt_precio,
    _fmt_precio_md,
    _fmt_qty,
    _fmt_signed_usd_md,
)
from positions_manager import (
    CONDICIONES_CIERRE_DEFAULT,
    TZ_NY,
    PositionManager,
    normalizar_condiciones_cierre,
    resumir_condiciones_cierre,
)
from sl_live_sync import es_veredicto_accionable, obtener_parametros_sl_activos
from ui.market_service import MarketDataService, _REGEX_TICKER_VALIDO
from ui.posiciones_widgets import (
    _escribir_condiciones_en_session_state,
    _render_editor_condiciones_cierre,
    _rerun_app,
    _resolver_accion_posicion_existente,
    extraer_plan_ticker_desde_tablero,
    render_campo_tamano_posicion,
)
from ui.sidebar_helpers import expander_persistente, radio_persistente
from ui.state_manager import IntradayStateManager
from ui.ticker_cache import obtener_tickers_cache


def render_registrar_nueva_posicion(
    *,
    params: dict,
    datos_mtf_raw: dict | None,
    datos_mtf: dict | None,
    cuadro_est: pd.DataFrame | None,
    evaluaciones_abiertas: list[dict],
    posiciones_cerradas: list[dict],
    motor_por_tk_marco: dict | None,
    advisor_activo,
    desac_activa_cfg: bool,
    marco_activo_cfg: str,
    modo_replay: bool,
    replay_ficticias: bool,
    replay_ts_iso_eff: str | None,
    etq_replay_ny: str,
    gestion_riesgo_activa: bool,
    cap_disp_tot: float,
    limite_diario: dict,
    limite_diario_alcanzado: bool,
    cond_tpl_default: dict,
    tpl_ver_actual: int,
    chunckie_cond_ver: int,
) -> None:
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

