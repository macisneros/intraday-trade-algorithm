"""Sub-vista de alertas críticas, KPIs, tabla de posiciones abiertas y cierre masivo EOD."""
from __future__ import annotations

from datetime import datetime, time as dt_time
import pandas as pd
import streamlit as st
from nucleo.posiciones_logica import (
    _estilo_estado_col,
    _estilo_pnl_col,
    _estilo_tipo_col,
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
    MOTIVOS_CIERRE_VALIDOS,
    TZ_NY,
    PositionManager,
    resumir_condiciones_cierre,
)
from ui.posiciones_widgets import _metric_sin_flecha, _rerun_app
from ui.sidebar_helpers import preparar_paginacion, render_barra_paginacion
from ui.table_controls import (
    aplicar_orden_tabla,
    contenedor_sin_orden_cabecera,
    evaluar_filtros_tabla,
    render_controles_tabla,
)
from ui.ticker_cache import render_barra_guardar_cache_tabla


def render_alertas_y_kpis(
    *,
    params: dict,
    evaluaciones_abiertas: list[dict],
    resumen_portafolio: dict,
    marco_activo_cfg: str,
    modo_replay: bool,
    replay_ts_iso_eff: str | None,
) -> tuple[bool, float]:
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
    return gestion_riesgo_activa, cap_disp_tot


def render_tabla_abiertas_y_eod(
    *,
    params: dict,
    evaluaciones_abiertas: list[dict],
    desac_activa_cfg: bool,
    modo_replay: bool,
    replay_ficticias: bool,
    replay_ts_iso_eff: str | None,
    etq_replay_ny: str,
) -> None:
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
                _estilo_pnl_col, subset=["PnL $", "PnL %", "R"]
            )
            .map(_estilo_tipo_col, subset=["Tipo"])
            .map(_estilo_estado_col, subset=["Estado"])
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

