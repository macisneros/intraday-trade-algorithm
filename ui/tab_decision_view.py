import numpy as np
import pandas as pd
import streamlit as st
from positions_manager import PositionManager
from sl_live_sync import (
    es_veredicto_accionable,
    obtener_parametros_sl_activos,
    recalcular_fila_ejecucion,
)
from ui.sidebar_helpers import (
    filtrar_df_por_ticker,
    filtrar_heatmaps_conjuntos_por_estados,
    normalizar_subconjuntos_hm,
)
from ui.charts_view import IntradayChartsView
from ui.tab_posiciones_view import extraer_plan_ticker_desde_tablero


class TabDecisionView:
    """Renderiza Favoritos, mapas de calor y cuadro de ejecución y sizing."""

    @staticmethod
    def _estilizar_veredicto(val: str) -> str:
        txt = str(val).strip().upper()
        if txt == "COMPRA":
            return "background-color: #00c853; color: #000000; font-weight: 800;"
        if txt == "COMPRA DESACELERANDO":
            return "background-color: #f9a825; color: #000000; font-weight: 800;"
        if txt == "VENTA":
            return "background-color: #ff1744; color: #ffffff; font-weight: 800;"
        if txt == "VENTA DESACELERANDO":
            return "background-color: #ef6c00; color: #ffffff; font-weight: 800;"
        if any(k in txt for k in ("EXTENDIDO", "LATERAL", "RECHAZO", "CERCA", "SIN CAPITAL")):
            return "background-color: #f39c12; color: #000000; font-weight: 700;"
        return "background-color: #2f3542; color: #ced6e0; font-weight: 500;"

    @staticmethod
    def _estilizar_regimen(val: str) -> str:
        txt = str(val).strip().upper()
        if txt == "TENDENCIA":
            return "color: #00c853; font-weight: 700;"
        if "LATERAL" in txt or "CHOP" in txt:
            return "color: #f39c12; font-weight: 700;"
        return ""

    @staticmethod
    def _estilizar_espacio(
        val: str,
        umbral_pct: float = 50.0,
        umbral_atr: float = 1.5,
    ) -> str:
        txt = str(val).strip()
        if txt == "Libre":
            return "color: #00c853; font-weight: 600;"
        if txt.startswith("Cerca:"):
            return "color: #f39c12; font-weight: 700;"
        if " ATR (" in txt:
            try:
                parte = txt.split(" ATR (", 1)[0].replace("Cerca:", "").strip()
                if float(parte) < umbral_atr:
                    return "color: #f39c12; font-weight: 700;"
            except (TypeError, ValueError):
                pass
        if "Choca al " in txt and "%" in txt:
            try:
                parte = txt.split("Choca al ", 1)[1].split("%", 1)[0].strip()
                if float(parte) < umbral_pct:
                    return "color: #f39c12; font-weight: 700;"
            except (TypeError, ValueError):
                pass
        return ""

    @staticmethod
    def _estilizar_macro_mult(val) -> str:
        if pd.isna(val):
            return ""
        try:
            num = float(val)
        except (TypeError, ValueError):
            return ""
        if num > 1.00:
            return "color: #2e7d32; font-weight: 700;"
        if num < 1.00:
            return "color: #c62828; font-weight: 700;"
        return ""

    @staticmethod
    def _obtener_columnas_visibles(vistas: dict) -> list[str]:
        cols: list[str] = []
        if vistas.get("ticker", True):
            cols.append("Ticker")
        if vistas.get("metricas", True):
            cols.extend(["Est_Neto", "Ind_Neto", "Flujo_Inst", "Sesgo"])
        if vistas.get("mtf", True):
            cols.extend(["MTF_Corto", "MTF_Largo"])
        if vistas.get("contexto", True):
            cols.append("Contexto")
        if vistas.get("volumen", True):
            cols.extend(["RVOL", "Rango_ORB_%", "ATR"])
        if vistas.get("estructura", True):
            cols.extend(["Regimen", "Setup", "Ext_ATR", "Espacio", "Impulso"])
        if vistas.get("gestion_riesgo", True):
            cols.extend(["Acciones", "Inversion_$", "SL", "TP", "Riesgo_$"])
        if vistas.get("veredicto", True):
            cols.extend(["Confluencia", "Veredicto"])
        return cols

    def _render_tabla_estilizada(
        self,
        df: pd.DataFrame,
        columnas_visibles: list[str],
        config_num: dict,
        umbral_espacio_pct: float = 50.0,
        umbral_espacio_atr: float = 1.5,
    ):
        cols_presentes = [c for c in columnas_visibles if c in df.columns]
        df_filtrado = df[cols_presentes].copy()
        estilo = df_filtrado.style
        if "Contexto" in df_filtrado.columns:
            estilo = estilo.map(self._estilizar_macro_mult, subset=["Contexto"])
        if "Regimen" in df_filtrado.columns:
            estilo = estilo.map(self._estilizar_regimen, subset=["Regimen"])
        if "Espacio" in df_filtrado.columns:
            estilo = estilo.map(
                lambda v: self._estilizar_espacio(
                    v, umbral_espacio_pct, umbral_espacio_atr
                ),
                subset=["Espacio"],
            )
        if "Veredicto" in df_filtrado.columns:
            estilo = estilo.map(self._estilizar_veredicto, subset=["Veredicto"])

        st.dataframe(
            estilo,
            column_config=config_num,
            width="stretch",
            hide_index=True,
        )

    def render(
        self,
        params: dict,
        datos_mtf: dict,
        cuadro_ind: pd.DataFrame,
        cuadro_est: pd.DataFrame,
        posiciones_abiertas: list[dict] | None = None,
        datos_mtf_raw: dict | None = None,
    ):
        marco_activo = params["marco"]
        cols_base = [
            "Ticker",
            "Est_Neto",
            "Ind_Neto",
            "Flujo_Inst",
            "MTF_Corto",
            "MTF_Largo",
            "RVOL",
            "Rango_ORB_%",
            "Score_Total",
            "Acciones",
            "SL",
            "TP",
        ]
        if "ATR" in cuadro_est.columns:
            cols_base.insert(8, "ATR")
        if "Ext_ATR" in cuadro_est.columns:
            cols_base.append("Ext_ATR")
        if "Regimen" in cuadro_est.columns:
            cols_base.append("Regimen")
        if "Setup" in cuadro_est.columns:
            cols_base.append("Setup")
        if "Espacio" in cuadro_est.columns:
            cols_base.append("Espacio")

        df_ejecucion = cuadro_est[cols_base].copy()
        for col_mixta in ("Acciones", "SL", "TP"):
            if col_mixta in df_ejecucion.columns:
                df_ejecucion[col_mixta] = df_ejecucion[col_mixta].astype(object)

        riesgos_reales: dict = {}
        inversiones_reales: dict = {}
        veredictos_finales: dict = {}
        gestion_riesgo_activa = bool(params.get("gestion_riesgo_activa", True))
        sl_cfg_vivo = obtener_parametros_sl_activos(params)
        permitir_frac = bool(sl_cfg_vivo.get("permitir_fraccionadas", False))
        cap_info_tab1 = (
            PositionManager.calcular_capital_disponible(
                posiciones_abiertas,
                capital_cuenta=float(sl_cfg_vivo.get("capital", params.get("capital", 25000.0))),
            )
            if (gestion_riesgo_activa and posiciones_abiertas is not None)
            else None
        )
        capital_disponible_tab1 = (
            float(cap_info_tab1["capital_disponible"])
            if isinstance(cap_info_tab1, dict)
            else None
        )

        for idx_fila, fila_est in cuadro_est.iterrows():
            tk_fila = str(fila_est.get("Ticker", "")).strip().upper()
            ver_fila = str(fila_est.get("Veredicto", "NEUTRAL")).strip()
            veredictos_finales[idx_fila] = ver_fila
            if not gestion_riesgo_activa or not es_veredicto_accionable(ver_fila):
                df_ejecucion.at[idx_fila, "Acciones"] = "-"
                df_ejecucion.at[idx_fila, "SL"] = "-"
                df_ejecucion.at[idx_fila, "TP"] = "-"
                inversiones_reales[idx_fila] = "-"
                riesgos_reales[idx_fila] = "-"
                continue

            df_m_fila = (
                datos_mtf.get(tk_fila, {}).get(marco_activo)
                if isinstance(datos_mtf, dict)
                else None
            )
            precio_fila = 0.0
            atr_fila = 0.0
            if isinstance(df_m_fila, pd.DataFrame) and not df_m_fila.empty:
                if "Close" in df_m_fila.columns:
                    s_close = pd.to_numeric(df_m_fila["Close"], errors="coerce").dropna()
                    if not s_close.empty:
                        precio_fila = float(s_close.iloc[-1])
                for col_atr in ("ATR", "ATR_14"):
                    if col_atr in df_m_fila.columns:
                        s_atr = pd.to_numeric(df_m_fila[col_atr], errors="coerce").dropna()
                        if not s_atr.empty and float(s_atr.iloc[-1]) > 0.0:
                            atr_fila = float(s_atr.iloc[-1])
                            break

            orb_h_fila, orb_l_fila = None, None
            df_5m_fila = (
                datos_mtf.get(tk_fila, {}).get("5m")
                if isinstance(datos_mtf, dict)
                else None
            )
            if isinstance(df_5m_fila, pd.DataFrame) and not df_5m_fila.empty:
                try:
                    fechas_5m = (
                        df_5m_fila["Fecha"]
                        if "Fecha" in df_5m_fila.columns
                        else pd.Series(df_5m_fila.index.date, index=df_5m_fila.index)
                    )
                    orb_df_f = df_5m_fila[
                        fechas_5m == fechas_5m.max()
                    ].between_time("09:30", "09:44")
                    if not orb_df_f.empty:
                        orb_h_fila = float(orb_df_f["High"].max())
                        orb_l_fila = float(orb_df_f["Low"].min())
                except Exception:
                    pass

            calc_vivo = recalcular_fila_ejecucion(
                precio=precio_fila,
                atr=atr_fila,
                veredicto=ver_fila,
                df_marco=df_m_fila,
                orb_high=orb_h_fila,
                orb_low=orb_l_fila,
                params=params,
                capital_disponible=capital_disponible_tab1,
            )
            if (
                calc_vivo["acciones"] is None
                or calc_vivo["sl"] is None
                or calc_vivo["tp"] is None
            ):
                df_ejecucion.at[idx_fila, "Acciones"] = "-"
                df_ejecucion.at[idx_fila, "SL"] = "-"
                df_ejecucion.at[idx_fila, "TP"] = "-"
                inversiones_reales[idx_fila] = "-"
                riesgos_reales[idx_fila] = "-"
                veredictos_finales[idx_fila] = (
                    f"{ver_fila} (SIN CAPITAL)"
                    if calc_vivo.get("sin_capital_disponible")
                    else "ESPERAR / NEUTRAL"
                )
                if (
                    params.get("espacio_solo_con_veredicto", False)
                    and "Espacio" in df_ejecucion.columns
                ):
                    df_ejecucion.at[idx_fila, "Espacio"] = "-"
            else:
                acc_val = calc_vivo["acciones"]
                df_ejecucion.at[idx_fila, "Acciones"] = (
                    float(acc_val) if permitir_frac else int(acc_val)
                )
                df_ejecucion.at[idx_fila, "SL"] = f"${float(calc_vivo['sl']):,.2f}"
                df_ejecucion.at[idx_fila, "TP"] = f"${float(calc_vivo['tp']):,.2f}"
                inv_val = calc_vivo.get("inversion_usd")
                inversiones_reales[idx_fila] = (
                    f"${float(inv_val):,.2f}" if inv_val is not None else "-"
                )
                riesgo_val = calc_vivo.get("riesgo_usd")
                riesgos_reales[idx_fila] = (
                    f"${float(riesgo_val):,.2f}"
                    if riesgo_val is not None
                    else f"${params['capital'] * params['riesgo_pct']:,.2f}"
                )

        pares_aporte = [
            ("Est_Neto", "Pct_Est", False),
            ("Ind_Neto", "Pct_Ind", False),
            ("Flujo_Inst", "Pct_Flujo", False),
        ]
        for col_val, col_pct, es_decimal in pares_aporte:
            pcts = (
                cuadro_est[col_pct]
                if col_pct in cuadro_est.columns
                else pd.Series(0.0, index=cuadro_est.index)
            )
            df_ejecucion[col_val] = [
                (
                    f"{float(val):.2f} ({float(pct):.1f}%)"
                    if es_decimal
                    else f"{int(round(float(val)))} ({float(pct):.1f}%)"
                )
                for val, pct in zip(df_ejecucion[col_val], pcts)
            ]

        idx_contexto = df_ejecucion.columns.get_loc("MTF_Corto")
        df_ejecucion.insert(idx_contexto, "Contexto", cuadro_est["Mult_Macro"].values)
        df_ejecucion = df_ejecucion.rename(columns={"Score_Total": "Confluencia"})

        for col in ("SL", "TP"):
            df_ejecucion[col] = df_ejecucion[col].apply(
                lambda v: (
                    "-"
                    if v == "-" or pd.isna(v)
                    else (f"${float(v):,.2f}" if not isinstance(v, str) else v)
                )
            )

        df_ejecucion["Inversion_$"] = [
            inversiones_reales.get(idx_fila, "-") for idx_fila in cuadro_est.index
        ]
        df_ejecucion["Riesgo_$"] = [
            riesgos_reales.get(idx_fila, "-") for idx_fila in cuadro_est.index
        ]
        def _fmt_acciones(v) -> str:
            if v == "-" or pd.isna(v):
                return "-"
            num = float(v)
            if permitir_frac:
                return f"{num:.2f}" if num >= 1.0 else f"{num:.4f}"
            return str(int(round(num)))

        df_ejecucion["Acciones"] = df_ejecucion["Acciones"].apply(_fmt_acciones)
        df_ejecucion["Veredicto"] = [
            veredictos_finales.get(idx_fila, "ESPERAR / NEUTRAL")
            for idx_fila in cuadro_est.index
        ]
        df_ejecucion["Sesgo"] = (
            cuadro_est["Sesgo"]
            if "Sesgo" in cuadro_est.columns
            else pd.Series("0.0%", index=cuadro_est.index)
        )
        df_ejecucion["Impulso"] = (
            cuadro_est["Impulso"]
            if "Impulso" in cuadro_est.columns
            else pd.Series("-", index=cuadro_est.index)
        )

        config_num_ejecucion = {
            "Est_Neto": st.column_config.TextColumn("Est_Neto"),
            "Ind_Neto": st.column_config.TextColumn("Ind_Neto"),
            "Flujo_Inst": st.column_config.TextColumn("Flujo_Inst"),
            "MTF_Corto": st.column_config.TextColumn("MTF Corto"),
            "MTF_Largo": st.column_config.TextColumn("MTF Largo"),
            "Contexto": st.column_config.NumberColumn(format="%.2f"),
            "Regimen": st.column_config.TextColumn("Régimen"),
            "Setup": st.column_config.TextColumn("Setup"),
            "Espacio": st.column_config.TextColumn("Espacio", width="medium"),
            "ATR": st.column_config.NumberColumn(
                "ATR",
                format="$%.2f",
                help="Volatilidad promedio por vela (ATR_14 Wilder) en el marco activo.",
            ),
            "Ext_ATR": st.column_config.NumberColumn(
                "Dist. VWAP",
                format="%+.2f ATR",
                help="Distancia entre el precio actual y el VWAP (o Ref Vol 20 en swing) medida en múltiplos de ATR_14.",
            ),
            "RVOL": st.column_config.NumberColumn(format="%.2f"),
            "Rango_ORB_%": st.column_config.NumberColumn(format="%.2f"),
            "Confluencia": st.column_config.NumberColumn(format="%.2f"),
            "Impulso": st.column_config.TextColumn("Impulso", width="medium"),
            "Acciones": st.column_config.TextColumn("Acciones"),
            "Inversion_$": st.column_config.TextColumn("Inversión $"),
            "Riesgo_$": st.column_config.TextColumn("Riesgo $"),
            "Sesgo": st.column_config.TextColumn(
                "Sesgo",
                help="Variación % total aplicada al puntaje base antes del recorte: MTF × Contexto Macro × Estructura (Régimen/Setup) × Entrada (RVOL/Extensión+Espacio).",
            ),
        }

        vistas_activas = params.get(
            "vistas",
            {
                "ticker": bool(st.session_state.get("vista_col_ticker", True)),
                "contexto": bool(st.session_state.get("vista_col_contexto", True)),
                "mtf": bool(st.session_state.get("vista_col_mtf", True)),
                "estructura": bool(st.session_state.get("vista_col_estructura", True)),
                "gestion_riesgo": bool(
                    st.session_state.get("vista_col_gestion_riesgo", True)
                ),
                "volumen": bool(st.session_state.get("vista_col_volumen", True)),
                "veredicto": bool(st.session_state.get("vista_col_veredicto", True)),
                "metricas": bool(st.session_state.get("vista_col_metricas", True)),
                "ocultar_cuadro_ejecucion": bool(
                    st.session_state.get("vista_ocultar_cuadro_ejecucion", False)
                ),
                "ocultar_favoritos": bool(
                    st.session_state.get("vista_ocultar_favoritos", False)
                ),
            },
        )
        vistas_efectivas = dict(vistas_activas)
        if not gestion_riesgo_activa:
            vistas_efectivas["gestion_riesgo"] = False
        if not bool(params.get("contexto_macro_activo", True)):
            vistas_efectivas["contexto"] = False
        columnas_visibles = self._obtener_columnas_visibles(vistas_efectivas)
        ocultar_ejecucion = bool(
            vistas_activas.get("ocultar_cuadro_ejecucion", False)
        )
        ocultar_favoritos = bool(
            st.session_state.get(
                "vista_ocultar_favoritos",
                vistas_activas.get("ocultar_favoritos", False),
            )
        )

        tickers_disponibles = df_ejecucion["Ticker"].tolist()
        contenedor_heatmaps = st.container()

        if not ocultar_favoritos:
            if "favoritos_ejecucion" not in st.session_state:
                st.session_state["favoritos_ejecucion"] = []

            base_favs = st.session_state.get(
                "multiselect_favoritos_ejecucion",
                st.session_state["favoritos_ejecucion"],
            )
            favoritos_validos = list(
                dict.fromkeys(
                    str(t).strip().upper()
                    for t in base_favs
                    if str(t).strip().upper() in tickers_disponibles
                )
            )
            st.session_state["favoritos_ejecucion"] = favoritos_validos
            st.session_state["multiselect_favoritos_ejecucion"] = favoritos_validos

            st.markdown("#### ⭐ Favoritos")
            favoritos_sel = st.multiselect(
                "Selecciona activos para fijar en Favoritos:",
                options=tickers_disponibles,
                key="multiselect_favoritos_ejecucion",
            )
            favoritos_sel = list(
                dict.fromkeys(str(t).strip().upper() for t in favoritos_sel)
            )
            st.session_state["favoritos_ejecucion"] = favoritos_sel
        else:
            favoritos_sel = list(
                dict.fromkeys(
                    str(t).strip().upper()
                    for t in st.session_state.get("favoritos_ejecucion", [])
                    if str(t).strip().upper() in tickers_disponibles
                )
            )

        modo_filtro = str(
            st.session_state.get(
                "filtro_filas_modo",
                params.get("filtro_filas", {}).get("modo", "Todos los activos"),
            )
        ).strip()
        tickers_filtro_esp = list(
            dict.fromkeys(
                str(t).strip().upper()
                for t in (
                    st.session_state.get("filtro_filas_especificos")
                    if "filtro_filas_especificos" in st.session_state
                    else params.get("filtro_filas", {}).get("tickers", [])
                )
                if str(t).strip()
            )
        )

        habilitar_filtro_estados = bool(
            st.session_state.get(
                "hm_filtro_estados_activo",
                params.get("hm_filtro_estados_activo", False),
            )
        )
        chk_long_alcista = bool(
            st.session_state.get(
                "hm_chk_long_alcista",
                params.get("hm_chk_long_alcista", True),
            )
        )
        chk_short_bajista = bool(
            st.session_state.get(
                "hm_chk_short_bajista",
                params.get("hm_chk_short_bajista", True),
            )
        )
        chk_neutral = bool(
            st.session_state.get(
                "hm_chk_neutral",
                params.get("hm_chk_neutral", True),
            )
        )
        subconjuntos_activos = normalizar_subconjuntos_hm(
            st.session_state.get(
                "hm_subconjuntos_estados",
                params.get("hm_subconjuntos_estados", []),
            )
        )

        aviso_heatmap = ""
        if modo_filtro == "Solo favoritos" and not favoritos_sel:
            aviso_heatmap = (
                "Todavia no hay favoritos marcados para mostrar en los mapas de calor."
            )
        elif modo_filtro == "Activos en específico" and not tickers_filtro_esp:
            aviso_heatmap = (
                "Selecciona al menos un activo en 'Ajustes Avanzados -> Filtrar filas de tablas' para los mapas de calor."
            )

        cuadro_est_heatmap = filtrar_df_por_ticker(
            cuadro_est, modo_filtro, favoritos_sel, tickers_filtro_esp
        )
        cuadro_ind_heatmap = filtrar_df_por_ticker(
            cuadro_ind, modo_filtro, favoritos_sel, tickers_filtro_esp
        )

        est_hm_final, ind_hm_final = filtrar_heatmaps_conjuntos_por_estados(
            df_est=cuadro_est_heatmap,
            df_ind=cuadro_ind_heatmap,
            activo=habilitar_filtro_estados,
            long_alcista=chk_long_alcista,
            short_bajista=chk_short_bajista,
            neutral=chk_neutral,
            subconjuntos=subconjuntos_activos,
        )

        if not aviso_heatmap and (est_hm_final.empty or ind_hm_final.empty):
            if habilitar_filtro_estados and not subconjuntos_activos:
                aviso_heatmap = (
                    "Agrega al menos un subconjunto de estados en el sidebar para mostrar filas."
                )
            else:
                aviso_heatmap = (
                    "No hay filas que coincidan con los filtros seleccionados en los mapas de calor."
                )

        with contenedor_heatmaps:
            if aviso_heatmap or est_hm_final.empty or ind_hm_final.empty:
                st.info(
                    aviso_heatmap
                    or "Sin filas para mostrar en los mapas de calor con el filtro actual."
                )
            else:
                col_hm1, col_hm2 = st.columns(2)
                with col_hm1:
                    fig_heatmap_est = IntradayChartsView.graficar_matriz_consenso(
                        est_hm_final, marco=marco_activo
                    )
                    st.plotly_chart(fig_heatmap_est, width="stretch")
                with col_hm2:
                    fig_heatmap_ind = IntradayChartsView.graficar_matriz_indicadores(
                        ind_hm_final, marco=marco_activo
                    )
                    st.plotly_chart(fig_heatmap_ind, width="stretch")

        if not ocultar_favoritos:
            if not columnas_visibles:
                st.info("Todavía no se han añadido vistas")
            elif not favoritos_sel:
                st.info("Todavia no hay favoritos")
            else:
                df_favoritos = (
                    df_ejecucion[df_ejecucion["Ticker"].isin(favoritos_sel)]
                    .set_index("Ticker")
                    .loc[favoritos_sel]
                    .reset_index()
                )
                self._render_tabla_estilizada(
                    df=df_favoritos,
                    columnas_visibles=columnas_visibles,
                    config_num=config_num_ejecucion,
                    umbral_espacio_pct=float(params.get("espacio_min_tp_pct", 50.0)),
                    umbral_espacio_atr=float(params.get("espacio_min_atr", 1.50)),
                )

        if not ocultar_ejecucion:
            st.markdown("#### Cuadro Detallado de Ejecución y Sizing")
            if (
                gestion_riesgo_activa
                and isinstance(cap_info_tab1, dict)
                and cap_info_tab1["n_abiertas"] > 0
            ):
                tope_op_cfg_t1 = float(cap_info_tab1["capital_cuenta"]) * (
                    float(sl_cfg_vivo.get("exposicion_max_pct", 50.0)) / 100.0
                )
                tope_ef_t1 = min(tope_op_cfg_t1, float(cap_info_tab1["capital_disponible"]))
                if float(cap_info_tab1["capital_disponible"]) <= 0.0:
                    st.warning(
                        f"⚠️ Sin capital disponible (**\\$0.00** libres · invertido: "
                        f"**\\${cap_info_tab1['capital_invertido']:,.2f}** en {cap_info_tab1['n_abiertas']} pos.): "
                        "las nuevas señales no tienen tamaño asignado hasta liberar capital."
                    )
                else:
                    st.caption(
                        f"💰 Sizing ajustado a capital disponible: **\\${cap_info_tab1['capital_disponible']:,.2f}** libres "
                        f"de \\${cap_info_tab1['capital_cuenta']:,.2f} "
                        f"(invertido: \\${cap_info_tab1['capital_invertido']:,.2f} en {cap_info_tab1['n_abiertas']} pos.) · "
                        f"Tope efectivo/op: **\\${tope_ef_t1:,.2f}**"
                    )
            if posiciones_abiertas:
                tks_en_tabla = set(df_ejecucion["Ticker"].astype(str).str.upper())
                en_radar = [
                    ev
                    for ev in posiciones_abiertas
                    if str(ev.get("ticker", "")).upper() in tks_en_tabla
                ]
                if en_radar:
                    chips = []
                    for ev in en_radar:
                        r_val = ev.get("r_actual")
                        if r_val is not None:
                            r_f = 0.0 if abs(float(r_val)) < 0.005 else float(r_val)
                            r_s = f" · {'0.00R' if r_f == 0.0 else f'{r_f:+.2f}R'}"
                        else:
                            r_s = ""
                        al_s = (
                            " · 🚨 SL"
                            if ev.get("evento_critico") == "SL_TOCADO"
                            else (" · 🎯 TP" if ev.get("evento_critico") == "TP_TOCADO" else "")
                        )
                        chips.append(f"**{ev['ticker']}** ({ev['direccion']}{r_s}{al_s})")
                    st.caption(f"📌 Posiciones abiertas en este radar: {' · '.join(chips)}")
            if not columnas_visibles:
                st.info("Todavía no se han añadido vistas")
            else:
                self._render_tabla_estilizada(
                    df=df_ejecucion,
                    columnas_visibles=columnas_visibles,
                    config_num=config_num_ejecucion,
                    umbral_espacio_pct=float(params.get("espacio_min_tp_pct", 50.0)),
                    umbral_espacio_atr=float(params.get("espacio_min_atr", 1.50)),
                )

        fb_tab1 = st.session_state.pop("_tab1_pos_feedback", None)
        if fb_tab1:
            st.session_state["exp_tab1_pos_rapida"] = True
        elif "exp_tab1_pos_rapida" not in st.session_state:
            st.session_state["exp_tab1_pos_rapida"] = False
        try:
            exp_tab1 = st.expander(
                "📌 Registrar posición rápida desde el tablero",
                key="exp_tab1_pos_rapida",
                on_change="rerun",
            )
        except TypeError:
            exp_tab1 = st.expander(
                "📌 Registrar posición rápida desde el tablero",
                expanded=bool(fb_tab1),
            )
        with exp_tab1:
            if isinstance(fb_tab1, (tuple, list)) and len(fb_tab1) == 2:
                niv_t1, msg_t1 = fb_tab1
                if niv_t1 == "success":
                    st.success(msg_t1)
                elif niv_t1 == "warning":
                    st.warning(msg_t1)
                elif niv_t1 == "error":
                    st.error(msg_t1)
                else:
                    st.info(msg_t1)

            if bool(params.get("modo_replay", False)):
                st.caption(
                    "⏪ Sal de Modo Replay (⏹️ Vivo) para abrir posiciones reales al precio actual de mercado."
                )
            elif PositionManager.es_fin_de_semana_ny():
                st.info(
                    "🏖️ **Mercado cerrado (fin de semana)** — La bolsa no opera sábados ni domingos; "
                    "no se pueden abrir posiciones en vivo hoy. Si quieres anotar una operación de un día hábil anterior, "
                    "usa **Entrada manual** en **5️⃣ Posiciones**."
                )
            else:
                df_ord_p = cuadro_est.copy()
                df_ord_p["_prio"] = df_ord_p["Veredicto"].apply(
                    lambda v: 0 if es_veredicto_accionable(v) else 1
                )
                df_ord_p = df_ord_p.sort_values(["_prio", "Ticker"])
                tks_rap = [
                    str(t).strip().upper()
                    for t in df_ord_p["Ticker"].tolist()
                    if str(t).strip()
                ]
                ver_rap = {
                    str(f["Ticker"]).strip().upper(): str(f.get("Veredicto", "NEUTRAL")).strip()
                    for _, f in df_ord_p.iterrows()
                }
                if tks_rap:
                    tk_q = st.selectbox(
                        "Activo a operar:",
                        options=tks_rap,
                        format_func=lambda t: f"{t} — {ver_rap.get(t, 'NEUTRAL')}",
                        key="tab1_pos_rapida_ticker",
                    )
                    datos_ref_q = datos_mtf_raw if datos_mtf_raw is not None else datos_mtf
                    plan_base_q = extraer_plan_ticker_desde_tablero(
                        tk_q, cuadro_est, datos_ref_q, params
                    )
                    q1, q2, q3, q4, q5 = st.columns(5)
                    dir_q = q1.selectbox(
                        "Dir.",
                        options=["LONG", "SHORT"],
                        index=0 if plan_base_q["direccion"] == "LONG" else 1,
                        key=f"tab1_q_dir_{tk_q}",
                    )
                    plan_q = extraer_plan_ticker_desde_tablero(
                        tk_q,
                        cuadro_est,
                        datos_ref_q,
                        params,
                        direccion_override=dir_q,
                        posiciones_abiertas=posiciones_abiertas,
                    )
                    cap_sig_q = (
                        round(float(capital_disponible_tab1), 2)
                        if capital_disponible_tab1 is not None
                        else None
                    )
                    k_tab1_qty = f"tab1_q_qty_{tk_q}_{dir_q}"
                    def_tab1_qty = max(0.01, float(plan_q["cantidad"]))
                    if st.session_state.get(f"_tab1_q_cap_sig_{tk_q}_{dir_q}") != cap_sig_q:
                        st.session_state[f"_tab1_q_cap_sig_{tk_q}_{dir_q}"] = cap_sig_q
                        st.session_state[k_tab1_qty] = def_tab1_qty
                    else:
                        q_t1_cur = st.session_state.get(k_tab1_qty, def_tab1_qty)
                        st.session_state[k_tab1_qty] = max(
                            0.0001, float(def_tab1_qty if q_t1_cur is None else q_t1_cur)
                        )
                    px_q = q2.number_input(
                        "Entrada ($)",
                        min_value=0.01,
                        value=max(0.01, round(float(plan_q["precio_entrada"]), 2)),
                        step=0.05,
                        format="%.2f",
                        key=f"tab1_q_px_{tk_q}",
                    )
                    qty_q = q3.number_input(
                        "Acciones",
                        min_value=0.0001,
                        step=1.0,
                        format="%.2f",
                        key=k_tab1_qty,
                    )
                    sl_q = q4.number_input(
                        "SL ($ · 0=sin SL)",
                        min_value=0.0,
                        value=max(0.0, round(float(plan_q["sl"]), 2)),
                        step=0.05,
                        format="%.2f",
                        key=f"tab1_q_sl_{tk_q}_{dir_q}",
                    )
                    tp_q = q5.number_input(
                        "TP ($ · 0=sin TP)",
                        min_value=0.0,
                        value=max(0.0, round(float(plan_q["tp"]), 2)),
                        step=0.05,
                        format="%.2f",
                        key=f"tab1_q_tp_{tk_q}_{dir_q}",
                    )

                    px_mkt_q = float(plan_q["precio_entrada"])
                    errores_q = PositionManager.validar_niveles_posicion(
                        direccion=dir_q,
                        precio_entrada=float(px_q),
                        sl=(float(sl_q) if sl_q > 0.0 else None),
                        tp=(float(tp_q) if tp_q > 0.0 else None),
                        cantidad=float(qty_q),
                        es_apertura=True,
                        precio_actual_ref=px_mkt_q,
                    )
                    errs_riesgo_q, _ = PositionManager.validar_riesgo_y_capital_posicion(
                        direccion=dir_q,
                        precio_entrada=float(px_q),
                        cantidad=float(qty_q),
                        sl=(float(sl_q) if sl_q > 0.0 else None),
                        posiciones_abiertas=posiciones_abiertas,
                        gestion_riesgo_activa=bool(params.get("gestion_riesgo_activa", True)),
                        capital_cuenta=float(params.get("capital", 25000.0)),
                        riesgo_pct=float(params.get("riesgo_pct", 0.005)),
                        exposicion_max_pct=float(params.get("exposicion_max_pct", 50.0)),
                        permitir_fraccionadas=bool(params.get("permitir_fraccionadas", False)),
                        es_edicion=False,
                    )
                    if bool(params.get("gestion_riesgo_activa", True)):
                        cap_q = PositionManager.calcular_capital_disponible(
                            posiciones_abiertas,
                            capital_cuenta=float(params.get("capital", 25000.0)),
                        )
                        tope_q = float(params.get("capital", 25000.0)) * (
                            float(params.get("exposicion_max_pct", 50.0)) / 100.0
                        )
                        st.caption(
                            f"💵 Inversión: **\\${float(px_q) * float(qty_q):,.2f}** · "
                            f"Disponible: **\\${cap_q['capital_disponible']:,.2f}** · "
                            f"Tope/op ({float(params.get('exposicion_max_pct', 50.0)):.0f}%): **\\${tope_q:,.2f}**"
                        )
                    errs_px_q, avisos_px_q = PositionManager.validar_coherencia_precio_mercado(
                        precio_entrada=float(px_q),
                        precio_ref=px_mkt_q,
                        ticker=tk_q,
                    )
                    errores_q.extend(errs_px_q)
                    for err_q in errores_q:
                        st.error(f"⚠️ {err_q.replace('$', '\\$')}")
                    for av_px_q in avisos_px_q:
                        st.warning(f"⚠️ {av_px_q.replace('$', '\\$')}")
                    forzar_riesgo_q = True
                    if errs_riesgo_q:
                        for err_rq in errs_riesgo_q:
                            st.warning(f"⚠️ {err_rq.replace('$', '\\$')}")
                        forzar_riesgo_q = st.checkbox(
                            "Forzar registro superando límites de Gestión de Riesgo / Capital (orden ya ejecutada en bróker)",
                            value=False,
                            key=f"tab1_forzar_riesgo_{tk_q}",
                        )

                    existentes_q = [
                        ev
                        for ev in (posiciones_abiertas or [])
                        if str(ev.get("ticker", "")).upper() == tk_q
                    ]
                    es_dup_exacta_q = PositionManager.es_duplicada_abierta(
                        posiciones_abiertas,
                        ticker=tk_q,
                        direccion=dir_q,
                        precio_entrada=float(px_q),
                        cantidad=float(qty_q),
                        sl=(float(sl_q) if sl_q > 0.0 else None),
                        tp=(float(tp_q) if tp_q > 0.0 else None),
                        entrada_ts=plan_q["entrada_ts"],
                        exigir_misma_hora=True,
                    )
                    permitir_extra_q = True
                    if es_dup_exacta_q:
                        st.error(
                            f"⚠️ Ya existe una posición abierta idéntica en **{tk_q} ({dir_q})** "
                            "con el mismo precio, cantidad y niveles."
                        )
                        permitir_extra_q = False
                    elif existentes_q:
                        opuestas_q = [
                            ev for ev in existentes_q if str(ev.get("direccion", "")).upper() != dir_q
                        ]
                        aviso_op_q = (
                            f" (incluye dirección opuesta: **{opuestas_q[0]['direccion']}**)"
                            if opuestas_q
                            else ""
                        )
                        st.info(
                            f"📌 Ya tienes **{len(existentes_q)}** posición(es) abierta(s) en **{tk_q}**{aviso_op_q}."
                        )
                        permitir_extra_q = st.checkbox(
                            f"Confirmar añadir otra entrada en {tk_q}",
                            value=False,
                            key=f"tab1_allow_extra_{tk_q}_{len(existentes_q)}",
                        )

                    if st.button(
                        f"📌 Tomar posición en {tk_q} ({dir_q})",
                        key="btn_tab1_tomar_posicion",
                        type="primary",
                        disabled=bool(errores_q) or not permitir_extra_q or not forzar_riesgo_q,
                        use_container_width=True,
                    ):
                        try:
                            PositionManager.abrir_posicion(
                                ticker=tk_q,
                                direccion=dir_q,
                                precio_entrada=float(px_q),
                                cantidad=float(qty_q),
                                sl=(float(sl_q) if sl_q > 0.0 else None),
                                tp=(float(tp_q) if tp_q > 0.0 else None),
                                marco=plan_q["marco"],
                                setup=plan_q["setup"],
                                entrada_ts=plan_q["entrada_ts"],
                                params_riesgo=params,
                                ignorar_limites_riesgo=bool(errs_riesgo_q and forzar_riesgo_q),
                                permitir_duplicado=bool(existentes_q and permitir_extra_q),
                            )
                            msg_ok = (
                                f"✅ Posición **{tk_q} ({dir_q})** registrada (@ \\${float(px_q):,.2f}). "
                                "Puedes gestionarla en **5️⃣ Posiciones**."
                            )
                            st.session_state["_tab1_pos_feedback"] = ("success", msg_ok)
                            st.session_state["_posiciones_feedback"] = ("success", msg_ok)
                            try:
                                st.rerun(scope="app")
                            except TypeError:
                                st.rerun()
                        except ValueError as exc:
                            st.error(f"⚠️ {str(exc).replace('$', '\\$')}")