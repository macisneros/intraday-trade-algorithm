import pandas as pd
import streamlit as st
from ui.charts_view import IntradayChartsView


class TabEscanerVelasView:
    """Renderiza las pestañas de Escáner RVOL & Diagnóstico y Gráfico de Velas."""

    @staticmethod
    def render_escaner_y_diagnostico(scanner_df: pd.DataFrame, cuadro_ind: pd.DataFrame):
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

        st.subheader("2. Diagnóstico Numérico Puro")
        cols_numericas = [
            "Ticker",
            "Marco",
            "Hora_NY",
            "Precio",
            "Volumen",
            "VWAP",
            "EMA_9",
            "EMA_21",
            "SuperTrend",
            "BB_%B",
            "RSI_Val",
            "ADX_Val",
            "CMF_Val",
            "Alpha_%",
            "Ind_Neto",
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

    @staticmethod
    def render_grafico_velas(datos_mtf: dict, marco_activo: str, es_swing: bool):
        st.subheader("Inspección Visual de Estructura")
        opciones_grafico = [
            t
            for t in datos_mtf.keys()
            if marco_activo in datos_mtf[t] and not datos_mtf[t][marco_activo].empty
        ]
        if not opciones_grafico:
            st.info(
                f"No hay datos disponibles para graficar en el marco {marco_activo}."
            )
            return

        ticker_chart = st.selectbox(
            "Selecciona el Activo:",
            options=opciones_grafico,
            key="ticker_grafico_activo",
        )

        orb_h = None
        orb_l = None
        if (
            not es_swing
            and "5m" in datos_mtf[ticker_chart]
            and not datos_mtf[ticker_chart]["5m"].empty
        ):
            df_5m_hoy = datos_mtf[ticker_chart]["5m"]
            fechas_5m = (
                df_5m_hoy["Fecha"]
                if "Fecha" in df_5m_hoy.columns
                else pd.Series(df_5m_hoy.index.date, index=df_5m_hoy.index)
            )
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