"""Sub-vista del Diario de Operaciones Cerradas (filtros, KPIs, curva, setups, CSV, edición)."""
from __future__ import annotations

from datetime import datetime, timedelta
import numpy as np
import pandas as pd
import streamlit as st
from nucleo.posiciones_logica import (
    _estilo_pnl_col,
    _estilo_tipo_col,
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
)
from ui.charts_view import IntradayChartsView
from ui.posiciones_widgets import _metric_sin_flecha, _rerun_app
from ui.sidebar_helpers import (
    expander_persistente,
    preparar_paginacion,
    radio_persistente,
    render_barra_paginacion,
)
from ui.table_controls import contenedor_sin_orden_cabecera
from ui.ticker_cache import (
    obtener_tickers_cache,
    precargar_campo_cache,
    render_barra_guardar_cache_tabla,
    render_boton_cargar_cache,
    validar_tickers_manuales_multiselect,
)


def render_diario_cerradas(
    *,
    params: dict,
    posiciones_cerradas: list[dict],
) -> None:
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
        _estilo_pnl_col, subset=["PnL $", "PnL %", "R"]
    ).map(_estilo_tipo_col, subset=["Tipo"])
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
            _estilo_pnl_col,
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

