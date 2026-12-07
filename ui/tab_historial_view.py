import json
import numpy as np
import pandas as pd
import streamlit as st
from advisor.calibracion_probabilidad import CalibradorProbabilidad
from signal_history import (
    SignalHistoryManager,
    _ETIQUETAS_MODO_MACRO,
    _ETIQUETAS_SESGO_MACRO,
)
from ui.charts_view import IntradayChartsView
from ui.sidebar_helpers import (
    expander_persistente,
    preparar_paginacion,
    render_barra_paginacion,
)
from ui.table_controls import (
    aplicar_orden_tabla,
    contenedor_sin_orden_cabecera,
    evaluar_filtros_tabla,
    render_controles_tabla,
)
from ui.ticker_cache import render_barra_guardar_cache_tabla

_HIST_EDITOR_BASE_FREEZE = True


def _rerun_app() -> None:
    try:
        st.rerun(scope="app")
    except TypeError:
        st.rerun()


def _fmt_num(val, plantilla: str) -> str:
    try:
        num = float(val)
        if np.isfinite(num):
            return plantilla.format(num)
    except (TypeError, ValueError):
        pass
    return "-"


def _clave_fila(fila: pd.Series) -> tuple[str, str, str, str]:
    return (
        str(fila.get("fecha_ny", "")).strip(),
        str(fila.get("marco", "")).strip(),
        str(fila.get("ticker", "")).strip().upper(),
        str(fila.get("veredicto", "")).strip().upper(),
    )


def _auto_guardar_edicion_cb(editor_key: str) -> None:
    """Persiste al instante cambios de Operada y Nota cuando el usuario edita una celda."""
    estado_ed = st.session_state.get(editor_key)
    ids_mostrados = st.session_state.get(f"_ids_{editor_key}", [])
    if not isinstance(estado_ed, dict) or not ids_mostrados:
        return
    edited_rows = estado_ed.get("edited_rows", {})
    if not isinstance(edited_rows, dict) or not edited_rows:
        return

    cambios_por_id: dict[str, dict] = {}
    for pos_raw, cambios in edited_rows.items():
        if not isinstance(cambios, dict):
            continue
        try:
            pos = int(pos_raw)
        except (TypeError, ValueError):
            continue
        if 0 <= pos < len(ids_mostrados):
            relevantes = {}
            if "operada" in cambios:
                relevantes["operada"] = bool(cambios["operada"])
            if "nota" in cambios:
                relevantes["nota"] = "" if cambios["nota"] is None else str(cambios["nota"])
            if relevantes:
                cambios_por_id[ids_mostrados[pos]] = relevantes

    if not cambios_por_id:
        return

    df_hist = SignalHistoryManager.cargar_historial()
    if df_hist.empty:
        return

    hubo_cambio = False
    for idx_h, fila_h in df_hist.iterrows():
        sid = fila_h["id"]
        if sid in cambios_por_id:
            datos_c = cambios_por_id[sid]
            if "operada" in datos_c and bool(df_hist.at[idx_h, "operada"]) != datos_c["operada"]:
                df_hist.at[idx_h, "operada"] = datos_c["operada"]
                hubo_cambio = True
            if "nota" in datos_c and str(df_hist.at[idx_h, "nota"]) != datos_c["nota"]:
                df_hist.at[idx_h, "nota"] = datos_c["nota"]
                hubo_cambio = True

    if hubo_cambio:
        SignalHistoryManager.guardar_historial(df_hist)


class TabHistorialView:
    """Renderiza la pestaña 4️⃣ Historial de Señales (sin campos de gestión de capital)."""

    @staticmethod
    def _resumen_por_setup(df_eval: pd.DataFrame) -> pd.DataFrame:
        filas = []
        for setup_val, grp in df_eval.groupby("setup", dropna=False):
            etq = str(setup_val or "-").strip() or "-"
            evaluadas = grp[grp["estado"].isin(["A favor", "En contra", "Plano"])]
            n_eval = len(evaluadas)
            n_fav = int((evaluadas["estado"] == "A favor").sum()) if n_eval > 0 else 0
            pct_fav = (n_fav / n_eval * 100.0) if n_eval > 0 else np.nan
            s_var = pd.to_numeric(evaluadas["var_pct"], errors="coerce").dropna()
            s_mfe = pd.to_numeric(evaluadas["max_favor_pct"], errors="coerce").dropna()
            s_mae = pd.to_numeric(evaluadas["max_contra_pct"], errors="coerce").dropna()
            var_prom = float(s_var.mean()) if not s_var.empty else np.nan
            mfe_prom = float(s_mfe.mean()) if not s_mfe.empty else np.nan
            mae_prom = float(s_mae.mean()) if not s_mae.empty else np.nan
            filas.append(
                {
                    "Setup": etq,
                    "Señales": int(len(grp)),
                    "A favor (%)": _fmt_num(pct_fav, "{:.1f}%"),
                    "Var % prom.": _fmt_num(var_prom, "{:+.2f}%"),
                    "Máx. a favor prom.": _fmt_num(mfe_prom, "+{:.2f}%"),
                    "Máx. en contra prom.": _fmt_num(mae_prom, "-{:.2f}%"),
                }
            )
        return pd.DataFrame(filas).sort_values("Señales", ascending=False).reset_index(drop=True)

    @staticmethod
    def _render_calibracion_probabilidad(
        df_eval_hist: pd.DataFrame | None,
        datos_mtf: dict | None,
        marco_activo: str,
        advisor_activo=None,
        params: dict | None = None,
    ) -> None:
        st.markdown("#### 🎯 Probabilidad Calibrada (Confluencia → +1R antes de -1R)")
        cc1, cc2, cc3 = st.columns([1.8, 1.3, 1.3], vertical_alignment="bottom")
        fuente_sel = cc1.selectbox(
            "Fuente de calibración:",
            options=[
                "Historial grabado + velas actuales (recomendado)",
                "Solo historial grabado (CSV)",
            ],
            key="calibracion_fuente_sel",
        )
        filtrar_marco = cc2.checkbox(
            f"Solo marco {marco_activo}",
            value=True,
            key="calibracion_solo_marco_activo",
        )
        recalibrar_btn = cc3.button(
            "📊 Calibrar con velas actuales",
            key="btn_recalibrar_prob_velas",
            disabled=(advisor_activo is None or not isinstance(datos_mtf, dict) or not datos_mtf),
            use_container_width=True,
            help="Evalúa señales históricas sobre las velas descargadas para estimar P(+1R) incluso sin historial previo.",
        )

        marco_eval_cal = marco_activo if filtrar_marco else None
        key_cache_velas = f"_cal_velas_df_{marco_activo}"

        if recalibrar_btn and advisor_activo is not None and isinstance(datos_mtf, dict):
            df_velas_cal = CalibradorProbabilidad.generar_muestra_historica_desde_mtf(
                advisor=advisor_activo,
                datos_mtf=datos_mtf,
                marco=marco_activo,
                max_velas=180,
                mult_atr_sl=float((params or {}).get("mult_atr_sl", 1.50) or 1.50),
            )
            st.session_state[key_cache_velas] = df_velas_cal

        df_velas_guardado = st.session_state.get(key_cache_velas)
        partes_df: list[pd.DataFrame] = []
        if isinstance(df_eval_hist, pd.DataFrame) and not df_eval_hist.empty:
            partes_df.append(df_eval_hist)
        if (
            fuente_sel.startswith("Historial grabado + velas")
            and isinstance(df_velas_guardado, pd.DataFrame)
            and not df_velas_guardado.empty
        ):
            partes_df.append(df_velas_guardado)

        df_comb = pd.concat(partes_df, ignore_index=True) if partes_df else pd.DataFrame()
        etq_fuente = (
            "Historial + Velas"
            if (
                fuente_sel.startswith("Historial grabado + velas")
                and isinstance(df_velas_guardado, pd.DataFrame)
                and not df_velas_guardado.empty
            )
            else "Historial grabado"
        )
        modelo = CalibradorProbabilidad.entrenar_desde_df(
            df_comb,
            marco=marco_eval_cal,
            fuente=etq_fuente,
        )
        st.session_state["_modelo_calibracion_activo"] = {
            "marco": marco_activo,
            "modelo": modelo,
        }

        m1, m2, m3 = st.columns(3)
        m1.metric("Señales resueltas (+1R/-1R)", f"{modelo['n_total']}")
        m2.metric(
            "Tasa base +1R",
            f"{modelo['tasa_base_pct']:.1f}%" if modelo.get("tasa_base_pct") is not None else "-",
        )
        m3.metric(
            "Estado del calibrador",
            "✅ Calibrado" if modelo.get("suficiente") else f"⏳ Mín. {modelo['min_muestras']} señales",
        )

        if not modelo.get("suficiente"):
            st.info(
                f"Hay **{modelo['n_total']}** señal(es) resuelta(s) a +1R/-1R "
                f"(mínimo recomendado: **{modelo['min_muestras']}**). "
                "Pulsa **📊 Calibrar con velas actuales** arriba o graba más señales para activar la columna **Prob. Éxito** en el Tablero."
            )
            return

        if modelo.get("config_mezcladas"):
            st.caption(
                "⚠️ La muestra mezcla señales grabadas con configuraciones distintas de Ajustes Avanzados."
            )

        fig_cal = IntradayChartsView.graficar_curva_calibracion(modelo)
        if fig_cal is not None:
            st.plotly_chart(fig_cal, width="stretch")

        df_bins = pd.DataFrame(
            [
                {
                    "|Confluencia|": b["rango"],
                    "Señales (N)": b["n"],
                    "Éxitos +1R": b["exitos"],
                    "Empírica": f"{b['prob_emp_pct']:.1f}%",
                    "Calibrada (PAVA)": f"{b['prob_calibrada_pct']:.1f}%",
                    "IC 95% (Wilson)": f"{b['ic_inf_pct']:.0f}%–{b['ic_sup_pct']:.0f}%",
                }
                for b in modelo["bins"]
            ]
        )
        st.dataframe(df_bins, width="stretch", hide_index=True)

    def render(
        self,
        datos_mtf: dict | None,
        grabar_activo: bool = False,
        grabar_retro_activo: bool = False,
        marco_activo: str = "5m",
        advisor_activo=None,
        params: dict | None = None,
    ) -> None:
        if st.session_state.pop("_historial_requiere_rerun_app", False):
            _rerun_app()

        aviso_vaciado = st.session_state.pop("_aviso_historial_vaciado", "")
        if aviso_vaciado:
            st.success(aviso_vaciado)
        elif grabar_retro_activo:
            st.success(
                "📼 **Grabación retrospectiva activa (Modo Replay):** las señales nuevas hacia adelante "
                "en el tiempo se registran marcadas como **Retrospectiva** (sin duplicados por día, marco y dirección)."
            )
        elif grabar_activo:
            st.success(
                "🔴 **Grabación en vivo activa:** las señales nuevas de COMPRA/VENTA se guardan automáticamente "
                "(1 vez por día, marco y dirección, sin datos de gestión de capital)."
            )
        else:
            st.info(
                "⏸️ **Grabación apagada:** activa **🔴 Grabar señales en vivo** o **📼 Grabar señales retrospectivas** "
                "(en Modo Replay) dentro de *📓 Historial y Replay* en la barra lateral."
            )

        df_hist = SignalHistoryManager.cargar_historial()
        if df_hist.empty:
            st.caption("Todavía no hay señales grabadas en el historial.")
            st.divider()
            self._render_calibracion_probabilidad(
                df_eval_hist=None,
                datos_mtf=datos_mtf,
                marco_activo=marco_activo,
                advisor_activo=advisor_activo,
                params=params,
            )
            return

        df_eval = SignalHistoryManager.evaluar_historial_con_datos(
            df_hist,
            datos_mtf,
            persistir_resueltas=True,
        )
        df_eval = df_eval.sort_values(
            by=["fecha_ny", "hora_ny"], ascending=[False, False]
        ).reset_index(drop=True)

        f1, f2, f3, f4, f5, f6 = st.columns([1.1, 0.9, 1.1, 1.0, 1.05, 0.95], vertical_alignment="bottom")
        tickers_opc = ["Todos"] + sorted(df_eval["ticker"].dropna().unique().tolist())
        marcos_opc = ["Todos"] + sorted(df_eval["marco"].dropna().unique().tolist())
        setups_opc = ["Todos"] + sorted(df_eval["setup"].fillna("-").unique().tolist())

        tk_sel = f1.selectbox("Ticker", options=tickers_opc, key="hist_filtro_ticker")
        marco_sel = f2.selectbox("Marco", options=marcos_opc, key="hist_filtro_marco")
        setup_sel = f3.selectbox("Setup", options=setups_opc, key="hist_filtro_setup")
        ver_sel = f4.selectbox("Veredicto", options=["Todos", "COMPRA", "VENTA"], key="hist_filtro_veredicto")
        origen_sel = f5.selectbox(
            "Origen",
            options=["Todos", "En vivo", "Retrospectiva"],
            key="hist_filtro_origen",
        )
        solo_operadas = f6.checkbox("Solo operadas", key="hist_filtro_operadas")

        df_f = df_eval.copy()
        if "origen" not in df_f.columns:
            df_f["origen"] = "En vivo"
        if tk_sel != "Todos":
            df_f = df_f[df_f["ticker"] == tk_sel]
        if marco_sel != "Todos":
            df_f = df_f[df_f["marco"] == marco_sel]
        if setup_sel != "Todos":
            df_f = df_f[df_f["setup"].fillna("-") == setup_sel]
        if ver_sel != "Todos":
            df_f = df_f[df_f["veredicto"] == ver_sel]
        if origen_sel != "Todos":
            df_f = df_f[df_f["origen"].fillna("En vivo") == origen_sel]
        if solo_operadas:
            df_f = df_f[df_f["operada"] == True]  # noqa: E712

        if df_f.empty:
            st.warning("No hay señales que coincidan con los filtros seleccionados.")
            return

        evaluadas = df_f[df_f["estado"].isin(["A favor", "En contra", "Plano"])]
        n_eval = len(evaluadas)
        n_fav = int((evaluadas["estado"] == "A favor").sum()) if n_eval > 0 else 0
        pct_fav_txt = f"{n_fav}/{n_eval} ({(n_fav / n_eval) * 100.0:.0f}%)" if n_eval > 0 else "-"

        s_var = pd.to_numeric(evaluadas["var_pct"], errors="coerce").dropna()
        s_mfe = pd.to_numeric(evaluadas["max_favor_pct"], errors="coerce").dropna()
        var_prom_txt = f"{float(s_var.mean()):+.2f}%" if not s_var.empty else "-"
        mfe_prom_txt = f"+{float(s_mfe.mean()):.2f}%" if not s_mfe.empty else "-"

        k1, k2, k3, k4 = st.columns(4)
        k1.metric("Señales registradas", f"{len(df_f)}")
        k2.metric("A favor", pct_fav_txt)
        k3.metric("Var % promedio", var_prom_txt)
        k4.metric("Máx. a favor prom.", mfe_prom_txt)

        cols_export = [
            "fecha_ny",
            "hora_ny",
            "ticker",
            "marco",
            "veredicto",
            "origen",
            "precio_senal",
            "precio_actual",
            "var_pct",
            "max_favor_pct",
            "max_contra_pct",
            "estado",
            "confluencia",
            "setup",
            "regimen",
            "espacio",
            "rvol",
            "contexto_macro",
            "ajustes_avanzados",
            "config_snapshot",
            "operada",
            "nota",
        ]

        cols_hist_ctrl = [
            "fecha_ny",
            "hora_ny",
            "ticker",
            "marco",
            "veredicto",
            "origen",
            "precio_senal",
            "precio_actual",
            "var_pct",
            "max_favor_pct",
            "max_contra_pct",
            "estado",
            "confluencia",
            "setup",
            "regimen",
            "espacio",
            "rvol",
            "contexto_macro",
            "ajustes_avanzados",
            "operada",
            "nota",
        ]
        etq_hist_ctrl = {
            "fecha_ny": "Fecha",
            "hora_ny": "Hora NY",
            "ticker": "Ticker",
            "marco": "Marco",
            "veredicto": "Veredicto",
            "origen": "Origen",
            "precio_senal": "Precio Señal",
            "precio_actual": "Precio Actual",
            "var_pct": "Var %",
            "max_favor_pct": "Máx. a favor %",
            "max_contra_pct": "Máx. en contra %",
            "estado": "Estado",
            "confluencia": "Confluencia",
            "setup": "Setup",
            "regimen": "Régimen",
            "espacio": "Espacio",
            "rvol": "RVOL",
            "contexto_macro": "Contexto Macro",
            "ajustes_avanzados": "Ajustes Avanzados",
            "operada": "Operada",
            "nota": "Nota",
        }
        render_controles_tabla(
            df_f,
            key="hist_senales",
            columnas=cols_hist_ctrl,
            etiquetas=etq_hist_ctrl,
            key_pag="hist_senales",
        )
        mask_hist_tbl = evaluar_filtros_tabla(
            df_f, key="hist_senales", columnas=cols_hist_ctrl
        )
        df_f_vista = aplicar_orden_tabla(
            df_f.loc[mask_hist_tbl], key="hist_senales", columnas=cols_hist_ctrl
        )

        if df_f_vista.empty:
            st.info("Ninguna señal cumple los filtros de columna actuales.")
            ids_borrar: set[str] = set()
            ed_ver = int(st.session_state.get("_hist_editor_ver", 0))
        else:
            pag_hist = preparar_paginacion(
                len(df_f_vista),
                key="hist_senales",
                permitir_todos=False,
            )
            df_f_pag = df_f_vista.iloc[pag_hist["inicio"] : pag_hist["fin"]]

            df_editor = pd.DataFrame(
                {
                    "fecha_ny": df_f_pag["fecha_ny"].astype(str).values,
                    "hora_ny": df_f_pag["hora_ny"].astype(str).values,
                    "ticker": df_f_pag["ticker"].astype(str).values,
                    "marco": df_f_pag["marco"].astype(str).values,
                    "veredicto": df_f_pag["veredicto"].astype(str).values,
                    "origen": [
                        "📼 Retrospectiva" if str(v).strip().lower().startswith("retro") else "🔴 En vivo"
                        for v in df_f_pag["origen"].fillna("En vivo")
                    ],
                    "precio_senal": [_fmt_num(v, "${:,.2f}") for v in df_f_pag["precio_senal"]],
                    "precio_actual": [_fmt_num(v, "${:,.2f}") for v in df_f_pag["precio_actual"]],
                    "var_pct": [_fmt_num(v, "{:+.2f}%") for v in df_f_pag["var_pct"]],
                    "max_favor_pct": [_fmt_num(v, "+{:.2f}%") for v in df_f_pag["max_favor_pct"]],
                    "max_contra_pct": [_fmt_num(v, "-{:.2f}%") for v in df_f_pag["max_contra_pct"]],
                    "estado": df_f_pag["estado"].astype(str).values,
                    "confluencia": [_fmt_num(v, "{:.2f}") for v in df_f_pag["confluencia"]],
                    "setup": df_f_pag["setup"].fillna("-").astype(str).values,
                    "regimen": df_f_pag["regimen"].fillna("-").astype(str).values,
                    "espacio": df_f_pag["espacio"].fillna("-").astype(str).values,
                    "rvol": [_fmt_num(v, "{:.2f}") for v in df_f_pag["rvol"]],
                    "contexto_macro": [
                        str(v).strip() or "-" for v in df_f_pag["contexto_macro"].fillna("")
                    ],
                    "ajustes_avanzados": [
                        str(v).strip() or "-" for v in df_f_pag["ajustes_avanzados"].fillna("")
                    ],
                    "operada": df_f_pag["operada"].astype(bool).values,
                    "nota": df_f_pag["nota"].fillna("").astype(str).values,
                    "eliminar": False,
                },
                index=df_f_pag["id"].values,
            )

            cols_solo_lectura = [
                "fecha_ny",
                "hora_ny",
                "ticker",
                "marco",
                "veredicto",
                "origen",
                "precio_senal",
                "precio_actual",
                "var_pct",
                "max_favor_pct",
                "max_contra_pct",
                "estado",
                "confluencia",
                "setup",
                "regimen",
                "espacio",
                "rvol",
                "contexto_macro",
                "ajustes_avanzados",
            ]

            ed_ver = int(st.session_state.get("_hist_editor_ver", 0))
            suf_origen = "" if origen_sel == "Todos" else f"_{origen_sel}"
            filtro_sig = (
                f"{tk_sel}_{marco_sel}_{setup_sel}_{ver_sel}{suf_origen}_{int(solo_operadas)}"
                f"_p{pag_hist['pagina']}_t{pag_hist['tamano']}"
            )
            editor_key = f"editor_historial_{ed_ver}_{filtro_sig}"
            ids_actuales = tuple(df_f_pag["id"].tolist())
            ro_sig = (
                ids_actuales,
                tuple(df_editor[cols_solo_lectura].itertuples(index=False, name=None)),
            )
            base_df_key = f"_base_df_{editor_key}"
            ro_sig_key = f"_ro_sig_{editor_key}"
            prev_ro_sig = st.session_state.get(ro_sig_key)
            if base_df_key not in st.session_state or prev_ro_sig != ro_sig:
                if (
                    prev_ro_sig is not None
                    and isinstance(prev_ro_sig, tuple)
                    and len(prev_ro_sig) == 2
                    and prev_ro_sig[0] != ids_actuales
                ):
                    ed_ver += 1
                    st.session_state["_hist_editor_ver"] = ed_ver
                    editor_key = f"editor_historial_{ed_ver}_{filtro_sig}"
                    base_df_key = f"_base_df_{editor_key}"
                    ro_sig_key = f"_ro_sig_{editor_key}"
                st.session_state[base_df_key] = df_editor.copy()
                st.session_state[ro_sig_key] = ro_sig

            df_editor_base = st.session_state[base_df_key]
            st.session_state[f"_ids_{editor_key}"] = list(ids_actuales)

            with contenedor_sin_orden_cabecera("hist_senales"):
                editado = st.data_editor(
                    df_editor_base,
                    width="stretch",
                    hide_index=True,
                    disabled=cols_solo_lectura,
                    on_change=_auto_guardar_edicion_cb,
                    args=(editor_key,),
                    column_config={
                        "fecha_ny": st.column_config.TextColumn("Fecha", width="small"),
                        "hora_ny": st.column_config.TextColumn("Hora NY", width="small"),
                        "ticker": st.column_config.TextColumn("Ticker", width="small"),
                        "marco": st.column_config.TextColumn("Marco", width="small"),
                        "veredicto": st.column_config.TextColumn("Veredicto", width="small"),
                        "origen": st.column_config.TextColumn("Origen", width="small"),
                        "precio_senal": st.column_config.TextColumn("Precio Señal"),
                        "precio_actual": st.column_config.TextColumn("Precio Actual"),
                        "var_pct": st.column_config.TextColumn("Var %", width="small"),
                        "max_favor_pct": st.column_config.TextColumn("Máx. a favor %"),
                        "max_contra_pct": st.column_config.TextColumn("Máx. en contra %"),
                        "estado": st.column_config.TextColumn("Estado", width="small"),
                        "confluencia": st.column_config.TextColumn("Confluencia", width="small"),
                        "setup": st.column_config.TextColumn("Setup"),
                        "regimen": st.column_config.TextColumn("Régimen"),
                        "espacio": st.column_config.TextColumn("Espacio", width="medium"),
                        "rvol": st.column_config.TextColumn("RVOL", width="small"),
                        "contexto_macro": st.column_config.TextColumn("Contexto Macro", width="medium"),
                        "ajustes_avanzados": st.column_config.TextColumn("Ajustes Avanzados", width="large"),
                        "operada": st.column_config.CheckboxColumn("Operada", width="small"),
                        "nota": st.column_config.TextColumn("Nota"),
                        "eliminar": st.column_config.CheckboxColumn("Eliminar", width="small"),
                    },
                    key=editor_key,
                )
            render_barra_paginacion(pag_hist, etiqueta_items="señales")
            render_barra_guardar_cache_tabla(
                df_f_pag,
                df_f_vista,
                key="hist_senales",
                col_ticker="ticker",
                etiqueta_origen="Señales Registradas",
            )

            # Respaldo de auto-guardado por si se editó Operada/Nota fuera del callback
            ids_borrar = set(editado.index[editado["eliminar"] == True].tolist())  # noqa: E712
        n_sel_borrar = len(ids_borrar)

        a1, a2, a3, a4 = st.columns([1.6, 1.2, 1.3, 1.3], vertical_alignment="center")
        etq_borrar = (
            f"🗑️ Eliminar seleccionadas ({n_sel_borrar})"
            if n_sel_borrar > 0
            else "🗑️ Eliminar seleccionadas"
        )
        if a1.button(
            etq_borrar,
            key="btn_eliminar_filas_historial",
            disabled=n_sel_borrar == 0,
            use_container_width=True,
        ):
            suprimidas = set(st.session_state.get("_senales_suprimidas", set()))
            df_borradas = df_hist[df_hist["id"].isin(ids_borrar)]
            for _, fila_b in df_borradas.iterrows():
                suprimidas.add(_clave_fila(fila_b))
            st.session_state["_senales_suprimidas"] = suprimidas

            df_actualizado = df_hist[~df_hist["id"].isin(ids_borrar)].reset_index(drop=True)
            SignalHistoryManager.guardar_historial(df_actualizado)
            st.session_state["_hist_editor_ver"] = ed_ver + 1
            _rerun_app()

        csv_export = df_f[cols_export].to_csv(index=False).encode("utf-8")
        a2.download_button(
            "⬇️ Descargar CSV",
            data=csv_export,
            file_name="historial_senales.csv",
            mime="text/csv",
            key="btn_descargar_historial_csv",
            use_container_width=True,
        )

        def _vaciar_historial_cb() -> None:
            df_actual = SignalHistoryManager.cargar_historial()
            suprimidas = set(st.session_state.get("_senales_suprimidas", set()))
            if not df_actual.empty:
                for _, fila_b in df_actual.iterrows():
                    suprimidas.add(_clave_fila(fila_b))
            st.session_state["_senales_suprimidas"] = suprimidas
            SignalHistoryManager.limpiar_historial()
            st.session_state["chk_confirmar_vaciar_hist"] = False
            st.session_state["toggle_grabar_senales"] = False
            st.session_state["_prev_grabar_senales"] = False
            st.session_state["toggle_grabar_retrospectiva"] = False
            st.session_state["_prev_grabar_retrospectiva"] = False
            st.session_state.pop("_retro_sesion", None)
            st.session_state.pop("_retro_barrido_pendiente", None)
            st.session_state["_hist_editor_ver"] = int(st.session_state.get("_hist_editor_ver", 0)) + 1
            st.session_state["_aviso_historial_vaciado"] = (
                "🗑️ Historial vaciado. Se pausó la grabación para no volver a registrar las señales actuales."
            )
            st.session_state["_historial_requiere_rerun_app"] = True

        confirmar_vaciar = a3.checkbox("Confirmar borrado total", key="chk_confirmar_vaciar_hist")
        a4.button(
            "🗑️ Vaciar historial",
            key="btn_vaciar_historial_senales",
            disabled=not confirmar_vaciar,
            use_container_width=True,
            on_click=_vaciar_historial_cb,
        )

        st.markdown("#### Resumen por Setup")
        df_resumen = self._resumen_por_setup(df_f)
        st.dataframe(
            df_resumen,
            width="stretch",
            hide_index=True,
        )

        st.divider()
        self._render_calibracion_probabilidad(
            df_eval_hist=df_eval,
            datos_mtf=datos_mtf,
            marco_activo=marco_activo,
            advisor_activo=advisor_activo,
            params=params,
        )

        with expander_persistente(
            "🔎 Detalle de configuración grabada por señal",
            key="exp_hist_detalle_cfg",
            short_id="hdc",
            default_expanded=False,
        ):
            etiquetas_detalle = [
                f"{r['fecha_ny']} {r['hora_ny']} · {r['ticker']} ({r['marco']}) · {r['veredicto']} [{r['id']}]"
                for _, r in df_f.iterrows()
            ]
            etq_elegida = st.selectbox(
                "Selecciona una señal:",
                options=etiquetas_detalle,
                key="hist_detalle_cfg_sel",
            )
            pos_det = etiquetas_detalle.index(etq_elegida)
            fila_det = df_f.iloc[pos_det]
            snap_raw = str(fila_det.get("config_snapshot", "") or "").strip()
            if not snap_raw:
                st.caption("Esta señal se grabó antes de activar el registro de configuración avanzada y contexto macro.")
            else:
                try:
                    snap_obj = json.loads(snap_raw)
                except Exception:
                    snap_obj = {}
                cm_obj = snap_obj.get("contexto_macro", {}) if isinstance(snap_obj, dict) else {}
                av_obj = snap_obj.get("ajustes_avanzados", {}) if isinstance(snap_obj, dict) else {}

                cd1, cd2 = st.columns(2)
                with cd1:
                    st.markdown("**🌐 Contexto Macro y Eventos**")
                    if not cm_obj.get("activo", True):
                        st.caption("Desactivado (multiplicador fijo 1.00)")
                    else:
                        modo_etq = _ETIQUETAS_MODO_MACRO.get(
                            str(cm_obj.get("modo", "-")).upper(), str(cm_obj.get("modo", "-"))
                        )
                        sesgo_etq = _ETIQUETAS_SESGO_MACRO.get(
                            str(cm_obj.get("sesgo", "-")).upper(), str(cm_obj.get("sesgo", "-"))
                        )
                        st.markdown(
                            f"- **Escena:** {cm_obj.get('escena', '-')}\n"
                            f"- **Entorno / Dirección:** {modo_etq} / {sesgo_etq}\n"
                            f"- **Multiplicador aplicado:** {cm_obj.get('mult_macro', '-')}\n"
                            f"- **Pausa inmediata noticia:** {'Sí' if cm_obj.get('pausa_inmediata_noticia') else 'No'}"
                            + (
                                f" ({cm_obj.get('alcance_pausa_noticia', '')}"
                                + (
                                    f": {cm_obj.get('tickers_pausa_noticia')}"
                                    if cm_obj.get("tickers_pausa_noticia")
                                    else ""
                                )
                                + ")"
                                if cm_obj.get("pausa_inmediata_noticia")
                                else ""
                            )
                            + f"\n- **Pausar cerca de eventos:** {'Sí' if cm_obj.get('bloquear_evento_macro') else 'No'} "
                            f"(±{cm_obj.get('ventana_macro_min', 15)} min · fuerza {cm_obj.get('mult_evento_macro', 0.65)})"
                        )
                        evs_act = cm_obj.get("eventos_activos") or []
                        if evs_act:
                            st.caption("Eventos activos en ese momento:")
                            st.dataframe(
                                pd.DataFrame(evs_act),
                                width="stretch",
                                hide_index=True,
                            )
                with cd2:
                    st.markdown("**🔧 Ajustes Avanzados**")
                    marcos_lst = ", ".join(av_obj.get("marcos_consenso_mtf") or []) or "-"
                    regla_mtf = "100% alineados" if av_obj.get("consenso_mtf_estricto", True) else "Mayoría (>50%)"
                    st.markdown(
                        f"- **Umbral confluencia:** {av_obj.get('umbral_veredicto', 7.0)} "
                        f"({'personalizado' if av_obj.get('usar_umbral_personalizado') else 'estándar'})\n"
                        f"- **MTF:** {'Activo' if av_obj.get('exigir_alineacion_mtf') else 'Apagado'}"
                        + (
                            f" · {av_obj.get('mtf_modo_seleccion', 'Automático')} ({marcos_lst}) · {regla_mtf}"
                            if av_obj.get("exigir_alineacion_mtf")
                            else ""
                        )
                        + f"\n- **Búsqueda 1D:** {av_obj.get('modo_busqueda_1d', '-') if av_obj.get('busqueda_direccional_1d') else 'Apagada'}\n"
                        f"- **Combustible (RVOL/ORB):** {'Activo' if av_obj.get('filtros_combustible_activos') else 'Apagado'}"
                        + (
                            f" (RVOL ≥ {av_obj.get('rvol_min_senal')}, Ruptura ≥ {av_obj.get('rvol_min_ruptura')}, ORB ≥ {av_obj.get('rango_orb_min_pct')}%)"
                            if av_obj.get("filtros_combustible_activos")
                            else ""
                        )
                        + f"\n- **Anti-chasing:** {'Activo' if av_obj.get('filtro_anti_chasing') else 'Apagado'}"
                        + (f" (máx. {av_obj.get('max_ext_vwap_atr')}× ATR)" if av_obj.get("filtro_anti_chasing") else "")
                        + f"\n- **Bloquear lateral / Calidad vela:** "
                        f"{'Sí' if av_obj.get('filtro_regimen_chop') else 'No'} / "
                        f"{'Sí' if av_obj.get('filtro_calidad_vela') else 'No'}\n"
                        f"- **Moduladores Confluencia:** "
                        f"Régimen={'Sí' if av_obj.get('mod_confluencia_regimen', av_obj.get('mult_estructura_activo', True)) else 'No'} · "
                        f"Setup={'Sí' if av_obj.get('mod_confluencia_setup', av_obj.get('mult_estructura_activo', True)) else 'No'} · "
                        f"RVOL={'Sí' if av_obj.get('mod_confluencia_rvol', True) else 'No'} · "
                        f"Ext+Espacio={'Sí' if av_obj.get('mod_confluencia_ext_espacio', True) else 'No'}\n"
                        f"- **Espacio libre:** {'Activo' if av_obj.get('filtro_espacio_niveles') else 'Apagado'} "
                        f"(TP ≥ {av_obj.get('espacio_min_tp_pct')}% / {av_obj.get('espacio_min_atr')} ATR · "
                        f"solo veredicto: {'Sí' if av_obj.get('espacio_solo_con_veredicto') else 'No'})\n"
                        f"- **Ponderación:** "
                        + (
                            f"Personalizada ({av_obj.get('peso_estrategias')}/{av_obj.get('peso_indicadores')}/{av_obj.get('peso_flujo')})"
                            if av_obj.get("ponderacion_personalizada_activa")
                            else "Estándar (50/30/20)"
                        )
                        + (
                            f"\n- **Desaceleración:** {av_obj.get('sensibilidad_desaceleracion', 'Balanceada')}"
                            + (
                                f" · Cierre auto: "
                                + " o ".join(
                                    [
                                        *(
                                            [f"Conf ≤ {av_obj.get('desac_umbral_confluencia_salida', 2.0):g}"]
                                            if av_obj.get("desac_salida_por_confluencia", True)
                                            else []
                                        ),
                                        *(
                                            [f"Impulso ≤ {int(round(float(av_obj.get('desac_umbral_impulso_salida', 20.0))))}%"]
                                            if av_obj.get("desac_salida_por_impulso", True)
                                            else []
                                        ),
                                    ]
                                    or ["Sin condiciones"]
                                )
                                if av_obj.get("desac_salida_personalizada_activa")
                                else ""
                            )
                            if av_obj.get("deteccion_desaceleracion_activa", True)
                            else "\n- **Desaceleración:** Apagada"
                        )
                    )
