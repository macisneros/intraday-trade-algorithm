"""Sub-vista del panel '⚙️ Gestionar Posición Abierta' (cierre total/parcial, edición, BE, trailing)."""
from __future__ import annotations

from datetime import datetime
import math
import pandas as pd
import streamlit as st
from nucleo.posiciones_logica import (
    _etiqueta_estado_abierta,
    _fmt_fecha_ny,
    _fmt_precio,
    _fmt_precio_md,
    _fmt_qty,
    _fmt_r,
    _fmt_signed_pct,
    _fmt_signed_usd,
    _fmt_signed_usd_md,
)
from positions_manager import (
    CONDICIONES_CIERRE_DEFAULT,
    MOTIVOS_CIERRE_VALIDOS,
    TZ_NY,
    PositionManager,
    normalizar_condiciones_cierre,
    resumir_condiciones_cierre,
)
from ui.market_service import MarketDataService
from ui.posiciones_widgets import (
    _escribir_condiciones_en_session_state,
    _render_editor_condiciones_cierre,
    _rerun_app,
)
from ui.state_manager import IntradayStateManager


def render_gestion_posicion_abierta(
    *,
    params: dict,
    datos_mtf_raw: dict | None,
    datos_mtf: dict | None,
    cuadro_est: pd.DataFrame | None,
    evaluaciones_abiertas: list[dict],
    motor_por_tk_marco: dict | None,
    advisor_activo,
    desac_activa_cfg: bool,
    marco_activo_cfg: str,
    modo_replay: bool,
    replay_ts_iso_eff: str | None,
    etq_replay_ny: str,
    gestion_riesgo_activa: bool,
    cond_tpl_default: dict,
    tpl_ver_actual: int,
    chunckie_cond_ver: int,
) -> None:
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


