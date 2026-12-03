from datetime import datetime
import time
from zoneinfo import ZoneInfo
import pandas as pd
import streamlit as st
from market_data import YFinanceMultiTimeframeHandler
from scanner import IntradayScanner
from intraday_advisor import MultiTimeframeIntradayAdvisor
from ui.state_manager import IntradayStateManager
from ui.sidebar_view import IntradaySidebarView
from ui.charts_view import IntradayChartsView


@st.cache_data(ttl=290, show_spinner="Descargando velas...")
def cargar_datos_cacheados(
    tickers_tuple: tuple[str, ...],
    periodo: str,
    bloque_5m: int,
    horario_extendido: bool,
):
    """bloque_5m cambia automáticamente cada 300 segundos para obligar a yfinance a descargar velas nuevas."""
    provider = YFinanceMultiTimeframeHandler()
    return provider.descargar_watchlist_mtf(
        list(tickers_tuple),
        periodo=periodo,
        incluir_extendido=horario_extendido,
    )


class IntradayDashboardApp:
    """Controlador principal de la interfaz web Streamlit para Day Trading y Swing Trading."""

    MARCOS_SWING = {"4h", "1D", "1W"}

    def __init__(self):
        st.set_page_config(
            page_title="Warren Strategy",
            page_icon="📈",
            layout="wide",
            initial_sidebar_state="expanded",
        )
        IntradayStateManager.inicializar()
        self.sidebar = IntradaySidebarView()

    @classmethod
    def _estilo_de_marco(cls, marco: str) -> str:
        return "Swing Trading" if str(marco) in cls.MARCOS_SWING else "Day Trading"

    @staticmethod
    def _estilizar_veredicto(val: str) -> str:
        txt = str(val).strip().upper()
        if txt == "COMPRA":
            return "background-color: #00c853; color: #000000; font-weight: 800;"
        if txt == "VENTA":
            return "background-color: #ff1744; color: #ffffff; font-weight: 800;"
        return "background-color: #2f3542; color: #ced6e0; font-weight: 500;"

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
            cols.extend(["Est_Neto", "Ind_Neto", "Flujo_Inst"])
        if vistas.get("mtf", True):
            cols.extend(["MTF_Corto", "MTF_Largo"])
        if vistas.get("contexto", True):
            cols.append("Contexto")
        if vistas.get("volumen", True):
            cols.extend(["RVOL", "Rango_ORB_%"])
        if vistas.get("veredicto", True):
            cols.append("Confluencia")
        if vistas.get("gestion_riesgo", True):
            cols.extend(["Acciones", "SL", "TP", "Riesgo_$"])
        if vistas.get("veredicto", True):
            cols.append("Veredicto")
        return cols

    def _render_tabla_estilizada(
        self,
        df: pd.DataFrame,
        columnas_visibles: list[str],
        config_num: dict,
    ):
        cols_presentes = [c for c in columnas_visibles if c in df.columns]
        df_filtrado = df[cols_presentes].copy()
        estilo = df_filtrado.style
        if "Contexto" in df_filtrado.columns:
            estilo = estilo.map(self._estilizar_macro_mult, subset=["Contexto"])
        if "Veredicto" in df_filtrado.columns:
            estilo = estilo.map(self._estilizar_veredicto, subset=["Veredicto"])

        st.dataframe(
            estilo,
            column_config=config_num,
            width="stretch",
            hide_index=True,
        )

    @staticmethod
    def _render_detalle_ticker_seleccionado(fila_est: pd.Series, marco_activo: str) -> None:
        """Cuadro de detalle / ejecución del ticker seleccionado con métrica + barras st.progress."""
        ticker = str(fila_est["Ticker"])
        veredicto = str(fila_est["Veredicto"])
        score_base = float(fila_est.get("Score_Base", 0.0))
        score_total = float(fila_est.get("Score_Total", 0.0))
        acciones = int(fila_est.get("Acciones", 0))
        sl_txt = str(fila_est.get("SL", "-"))
        tp_txt = str(fila_est.get("TP", "-"))
        riesgo_txt = str(fila_est.get("Riesgo_$", "-"))

        est_aporte = float(fila_est.get("Est_Aporte", 0.0))
        ind_aporte = float(fila_est.get("Ind_Aporte", 0.0))
        flujo_aporte = float(fila_est.get("Flujo_Aporte", 0.0))

        pct_est = float(fila_est.get("Pct_Est", 0.0))
        pct_ind = float(fila_est.get("Pct_Ind", 0.0))
        pct_flujo = float(fila_est.get("Pct_Flujo", 0.0))

        if (pct_est + pct_ind + pct_flujo) <= 1e-9:
            info = MultiTimeframeIntradayAdvisor.construir_desglose_bloques(
                est_aporte, ind_aporte, flujo_aporte
            )
            pct_est = info["pct_estrategias"]
            pct_ind = info["pct_indicadores"]
            pct_flujo = info["pct_flujo"]

        st.markdown(f"#### 🎯 Detalle y Ejecución — **{ticker}** ({marco_activo})")

        m1, m2, m3, m4, m5 = st.columns(5)
        m1.metric("Veredicto", veredicto)
        m2.metric("Score Base", f"{score_base:+.2f}")
        m3.metric("Confluencia Total", f"{score_total:+.2f}")
        m4.metric("Acciones (Riesgo)", f"{acciones} ({riesgo_txt})")
        m5.metric("SL / TP", f"{sl_txt} / {tp_txt}")

        st.caption("Dominio del Score Base por bloque (aporte ponderado y % de participación):")
        bloques = [
            ("Estrategias", est_aporte, pct_est),
            ("Indicadores", ind_aporte, pct_ind),
            ("Flujo", flujo_aporte, pct_flujo),
        ]

        b_cols = st.columns(3)
        for col_ui, (nombre, valor, pct) in zip(b_cols, bloques):
            signo = "+" if valor > 0 else ""
            with col_ui:
                st.markdown(f"**{nombre}:** `{signo}{valor:.2f}` *({pct:.1f}% del score base)*")
                st.progress(min(max(pct / 100.0, 0.0), 1.0))

    def _render_contenido_datos(self, params: dict):
        marco_activo = params["marco"]
        estilo_activo = self._estilo_de_marco(marco_activo)
        es_swing = estilo_activo == "Swing Trading"
        tickers_sel = params["tickers"]
        auto_activo = params.get("auto_refresh", True)

        if params.get("forzar_recarga", False):
            st.cache_data.clear()

        horario_extendido = bool(params.get("horario_extendido", False))
        bloque_5m = int(time.time() // 300) if auto_activo else 0
        tickers_tuple = tuple(sorted({t.strip().upper() for t in tickers_sel if t.strip()}))

        datos_mtf = cargar_datos_cacheados(
            tickers_tuple=tickers_tuple,
            periodo=params["periodo"],
            bloque_5m=bloque_5m,
            horario_extendido=horario_extendido,
        )

        if not datos_mtf:
            st.error("No se pudieron descargar datos. Intenta nuevamente en unos segundos.")
            return

        hora_ny = datetime.now(ZoneInfo("America/New_York")).strftime("%H:%M:%S EST")
        if "SPY" in datos_mtf and marco_activo in datos_mtf["SPY"] and not datos_mtf["SPY"][marco_activo].empty:
            idx_spy = datos_mtf["SPY"][marco_activo].index[-1]
            ultima_vela_spy = idx_spy.strftime("%Y-%m-%d") if marco_activo in ("1D", "1W") else idx_spy.strftime("%H:%M NY")
        else:
            ultima_vela_spy = "-"

        estado_auto = "Activo (cada 5m)" if auto_activo else "Pausado"
        st.caption(
            f"🕒 Descarga: **{hora_ny}** | Última vela ({marco_activo}): **{ultima_vela_spy}** | "
            f"Auto-refresco: **{estado_auto}** | Macro: **{params.get('modo_macro', 'NORMAL')} / {params.get('sesgo_macro', 'NEUTRAL')}**"
        )

        scanner_df = IntradayScanner.generar_ranking_actividad(datos_mtf)

        ponderacion_activa = bool(st.session_state.get("chk_ponderacion_score", params.get("ponderacion_personalizada_activa", False)))
        peso_est = float(st.session_state.get("slider_peso_est", params.get("peso_estrategias", 0.50)))
        peso_ind = float(st.session_state.get("slider_peso_ind", params.get("peso_indicadores", 0.30)))
        peso_flujo = float(st.session_state.get("slider_peso_flujo", params.get("peso_flujo", 0.20)))

        advisor = MultiTimeframeIntradayAdvisor(
            capital=params["capital"],
            riesgo_pct=params["riesgo_pct"],
            ratio_rr=params["ratio_rr"],
            umbral_veredicto=params["umbral_veredicto"],
            filtros_combustible_activos=params.get("filtros_combustible_activos", False),
            rvol_min_senal=params["rvol_min_senal"],
            rvol_min_ruptura=params["rvol_min_ruptura"],
            rango_orb_min_pct=params["rango_orb_min_pct"],
            exigir_alineacion_mtf=params["exigir_alineacion_mtf"],
            marcos_consenso_mtf=params.get("marcos_consenso_mtf", ["5m", "15m", "1h"]),
            consenso_mtf_estricto=params.get("consenso_mtf_estricto", True),
            ponderacion_personalizada_activa=ponderacion_activa,
            peso_estrategias=peso_est,
            peso_indicadores=peso_ind,
            peso_flujo=peso_flujo,
            modo_macro=params.get("modo_macro", "NORMAL"),
            sesgo_macro=params.get("sesgo_macro", "NEUTRAL"),
            bloquear_evento_macro=params.get("bloquear_evento_macro", False),
            ventana_macro_min=params.get("ventana_macro_min", 15),
            mult_evento_macro=params.get("mult_evento_macro", 0.65),
            eventos_macro=params.get("eventos_macro"),
            pausa_inmediata_noticia=params.get("pausa_inmediata_noticia", False),
            alcance_pausa_noticia=params.get("alcance_pausa_noticia", "Todos los activos"),
            tickers_pausa_noticia=params.get("tickers_pausa_noticia", ""),
        )

        cuadro_ind, cuadro_est = advisor.generar_tableros(datos_mtf, tickers_sel, marco=marco_activo)

        if cuadro_est.empty:
            st.warning("No hay suficientes velas para evaluar los activos seleccionados en este marco temporal.")
            return

        col1, col2, col3, col4 = st.columns(4)
        senales_activas = cuadro_est[~cuadro_est["Veredicto"].str.startswith("ESPERAR")]
        lider_rvol = scanner_df.iloc[0]["Ticker"] if not scanner_df.empty else "-"
        rvol_top = scanner_df.iloc[0]["RVOL_Apertura"] if not scanner_df.empty else 0.0

        col1.metric("Marco Temporal", marco_activo)
        col2.metric("Señales Accionables", f"{len(senales_activas)} / {len(cuadro_est)}")
        col3.metric("Líder Actividad (RVOL)", f"{lider_rvol} ({rvol_top:.2f}x)")
        col4.metric("Riesgo por Operación", f"${params['capital'] * params['riesgo_pct']:,.2f}")

        tab1, tab2, tab3 = st.tabs([
            "1️⃣ Tablero de Decisión",
            "2️⃣ Escáner RVOL & Diagnóstico",
            "3️⃣ Gráfico de Velas",
        ])

        with tab1:
            st.subheader(f"Confluencia Integrada en {marco_activo}: Estrategias + Indicadores + Flujo")

            col_hm1, col_hm2 = st.columns(2)
            with col_hm1:
                fig_heatmap_est = IntradayChartsView.graficar_matriz_consenso(cuadro_est, marco=marco_activo)
                st.plotly_chart(fig_heatmap_est, width="stretch")
            with col_hm2:
                fig_heatmap_ind = IntradayChartsView.graficar_matriz_indicadores(cuadro_ind, marco=marco_activo)
                st.plotly_chart(fig_heatmap_ind, width="stretch")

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
            df_ejecucion = cuadro_est[cols_base].copy()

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
                    lambda v: f"${float(v):,.2f}" if pd.notna(v) else "-"
                )

            df_ejecucion["Riesgo_$"] = df_ejecucion["Acciones"].apply(
                lambda a: f"${params['capital'] * params['riesgo_pct']:,.2f}" if a > 0 else "-"
            )
            df_ejecucion["Veredicto"] = cuadro_est["Veredicto"]

            config_num_ejecucion = {
                "Est_Neto": st.column_config.TextColumn("Est_Neto"),
                "Ind_Neto": st.column_config.TextColumn("Ind_Neto"),
                "Flujo_Inst": st.column_config.TextColumn("Flujo_Inst"),
                "MTF_Corto": st.column_config.TextColumn("MTF Corto"),
                "MTF_Largo": st.column_config.TextColumn("MTF Largo"),
                "Contexto": st.column_config.NumberColumn(format="%.2f"),
                "RVOL": st.column_config.NumberColumn(format="%.2f"),
                "Rango_ORB_%": st.column_config.NumberColumn(format="%.2f"),
                "Confluencia": st.column_config.NumberColumn(format="%.2f"),
            }

            vistas_activas = params.get(
                "vistas",
                {
                    "ticker": bool(st.session_state.get("vista_col_ticker", True)),
                    "contexto": bool(st.session_state.get("vista_col_contexto", True)),
                    "mtf": bool(st.session_state.get("vista_col_mtf", True)),
                    "gestion_riesgo": bool(st.session_state.get("vista_col_gestion_riesgo", True)),
                    "volumen": bool(st.session_state.get("vista_col_volumen", True)),
                    "veredicto": bool(st.session_state.get("vista_col_veredicto", True)),
                    "metricas": bool(st.session_state.get("vista_col_metricas", True)),
                    "ocultar_cuadro_ejecucion": bool(st.session_state.get("vista_ocultar_cuadro_ejecucion", False)),
                    "ocultar_favoritos": bool(st.session_state.get("vista_ocultar_favoritos", False)),
                },
            )
            columnas_visibles = self._obtener_columnas_visibles(vistas_activas)
            ocultar_ejecucion = bool(vistas_activas.get("ocultar_cuadro_ejecucion", False))
            ocultar_favoritos = bool(
                st.session_state.get(
                    "vista_ocultar_favoritos",
                    vistas_activas.get("ocultar_favoritos", False),
                )
            )

            tickers_disponibles = df_ejecucion["Ticker"].tolist()

            if not ocultar_favoritos:
                if "favoritos_ejecucion" not in st.session_state:
                    st.session_state["favoritos_ejecucion"] = []

                favoritos_validos = [
                    t for t in st.session_state["favoritos_ejecucion"] if t in tickers_disponibles
                ]
                st.session_state["favoritos_ejecucion"] = favoritos_validos

                st.markdown("#### ⭐ Favoritos")
                favoritos_sel = st.multiselect(
                    "Selecciona activos para fijar en Favoritos:",
                    options=tickers_disponibles,
                    default=favoritos_validos,
                    key="multiselect_favoritos_ejecucion",
                )
                st.session_state["favoritos_ejecucion"] = list(favoritos_sel)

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
                    )

            if not ocultar_ejecucion:
                st.markdown(f"#### Cuadro Detallado de Ejecución y Sizing ({marco_activo})")
                if not columnas_visibles:
                    st.info("Todavía no se han añadido vistas")
                else:
                    self._render_tabla_estilizada(
                        df=df_ejecucion,
                        columnas_visibles=columnas_visibles,
                        config_num=config_num_ejecucion,
                    )

            st.divider()
            ticker_detalle = st.selectbox(
                "Inspeccionar ticker en detalle (Estrategias / Indicadores / Flujo):",
                options=tickers_disponibles,
                key="ticker_detalle_ejecucion",
            )
            fila_est_sel = cuadro_est[cuadro_est["Ticker"] == ticker_detalle].iloc[0].copy()
            fila_ejec_sel = df_ejecucion[df_ejecucion["Ticker"] == ticker_detalle].iloc[0]
            fila_est_sel["SL"] = fila_ejec_sel["SL"]
            fila_est_sel["TP"] = fila_ejec_sel["TP"]
            fila_est_sel["Riesgo_$"] = fila_ejec_sel["Riesgo_$"]
            self._render_detalle_ticker_seleccionado(fila_est_sel, marco_activo=marco_activo)

        with tab2:
            st.subheader("1. Escáner de Volúmenes y Flujo Institucional (Apertura y RVOL)")
            config_num_scanner = {
                "Precio": st.column_config.NumberColumn(format="%.2f"),
                "Var_Dia_%": st.column_config.NumberColumn(format="%.2f"),
                "RVOL_Apertura": st.column_config.NumberColumn(format="%.2f"),
                "RVOL_Actual": st.column_config.NumberColumn(format="%.2f"),
                "Rango_ORB_%": st.column_config.NumberColumn(format="%.2f"),
                "Score_Actividad": st.column_config.NumberColumn(format="%.2f"),
            }
            st.dataframe(
                scanner_df,
                column_config=config_num_scanner,
                width="stretch",
                hide_index=True,
            )

            st.divider()

            st.subheader(f"2. Diagnóstico Numérico Puro ({marco_activo})")
            cols_numericas = [
                "Ticker", "Marco", "Hora_NY", "Precio", "Volumen",
                "VWAP", "EMA_9", "EMA_21", "SuperTrend",
                "BB_%B", "RSI_Val", "ADX_Val", "CMF_Val",
                "Alpha_%", "Ind_Neto"
            ]
            config_num_diag = {
                "Precio": st.column_config.NumberColumn(format="%.2f"),
                "VWAP": st.column_config.NumberColumn(format="%.2f"),
                "EMA_9": st.column_config.NumberColumn(format="%.2f"),
                "EMA_21": st.column_config.NumberColumn(format="%.2f"),
                "BB_%B": st.column_config.NumberColumn(format="%.2f"),
                "RSI_Val": st.column_config.NumberColumn(format="%.2f"),
                "ADX_Val": st.column_config.NumberColumn(format="%.2f"),
                "CMF_Val": st.column_config.NumberColumn(format="%.2f"),
                "Alpha_%": st.column_config.NumberColumn(format="%.2f"),
            }
            st.dataframe(
                cuadro_ind[cols_numericas],
                column_config=config_num_diag,
                width="stretch",
                hide_index=True,
            )

        with tab3:
            st.subheader(f"Inspección Visual de Estructura ({marco_activo})")
            opciones_grafico = [t for t in datos_mtf.keys() if marco_activo in datos_mtf[t] and not datos_mtf[t][marco_activo].empty]
            if not opciones_grafico:
                st.info(f"No hay datos disponibles para graficar en el marco {marco_activo}.")
            else:
                ticker_chart = st.selectbox(
                    "Selecciona el Activo:",
                    options=opciones_grafico,
                    key="ticker_grafico_activo",
                )

                orb_h = None
                orb_l = None
                if not es_swing and "5m" in datos_mtf[ticker_chart] and not datos_mtf[ticker_chart]["5m"].empty:
                    df_5m_hoy = datos_mtf[ticker_chart]["5m"]
                    fechas_5m = df_5m_hoy["Fecha"] if "Fecha" in df_5m_hoy.columns else pd.Series(df_5m_hoy.index.date, index=df_5m_hoy.index)
                    ultima_fecha = fechas_5m.max()
                    orb_df = df_5m_hoy[fechas_5m == ultima_fecha].between_time("09:30", "09:44")
                    if not orb_df.empty:
                        orb_h = float(orb_df["High"].max())
                        orb_l = float(orb_df["Low"].min())

                fig_velas = IntradayChartsView.graficar_velas_mtf(
                    df=datos_mtf[ticker_chart][marco_activo],
                    ticker=ticker_chart,
                    marco=marco_activo,
                    orb_high=orb_h,
                    orb_low=orb_l,
                )
                st.plotly_chart(fig_velas, width="stretch")

    def run(self):
        params = self.sidebar.render()
        st.title(f"⚡ Mesa de Análisis — Marco Activo: {params['marco']}")

        if not params["tickers"]:
            st.warning("⚠️ Selecciona al menos un activo en la barra lateral para iniciar el análisis.")
            st.stop()

        intervalo = 300 if params.get("auto_refresh", True) else None

        @st.fragment(run_every=intervalo)
        def panel_en_vivo():
            self._render_contenido_datos(params)

        panel_en_vivo()


if __name__ == "__main__":
    app = IntradayDashboardApp()
    app.run()