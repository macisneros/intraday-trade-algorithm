from datetime import datetime
from zoneinfo import ZoneInfo
import pandas as pd
import streamlit as st
from scanner import IntradayScanner
from notifications_ntfy import NtfyNotifier
from ui.state_manager import IntradayStateManager
from ui.sidebar_view import IntradaySidebarView
from ui.market_service import MarketDataService
from ui.tab_decision_view import TabDecisionView
from ui.tab_escaner_velas_view import TabEscanerVelasView


class IntradayDashboardApp:
    """Orquestador principal de la interfaz web Streamlit para Day Trading y Swing Trading."""

    MARCOS_SWING = {"4h", "1D", "1W"}

    def __init__(self):
        st.set_page_config(
            page_title="Warren Strategy",
            page_icon="📈",
            layout="wide",
            initial_sidebar_state="expanded",
            menu_items={
                "Get Help": None,
                "Report a bug": None,
                "About": None,
            },
        )
        st.markdown(
            """
            <style>
            [data-testid="stDeployButton"],
            .stDeployButton,
            [data-testid="stToolbarActionButton"],
            [data-testid="stMainMenu"] {
                display: none !important;
                visibility: hidden !important;
            }
            </style>
            """,
            unsafe_allow_html=True,
        )
        IntradayStateManager.inicializar()
        self.sidebar = IntradaySidebarView()
        self.tab_decision = TabDecisionView()
        self.tab_escaner_velas = TabEscanerVelasView()

    @classmethod
    def _estilo_de_marco(cls, marco: str) -> str:
        return "Swing Trading" if str(marco) in cls.MARCOS_SWING else "Day Trading"

    def _procesar_notificaciones(
        self,
        params: dict,
        marco_activo: str,
        datos_mtf: dict,
        cuadro_ind: pd.DataFrame,
        cuadro_est: pd.DataFrame,
    ) -> None:
        ntfy_activo = bool(params.get("ntfy_activo", True))
        tema_ntfy = str(
            params.get("ntfy_tema") or st.secrets.get("NTFY_TOPIC", "")
        ).strip()
        ntfy_alcance = str(params.get("ntfy_alcance", "General"))
        ntfy_tipo_senal = str(params.get("ntfy_tipo_senal", "Ambas"))
        ntfy_tickers_esp = params.get("ntfy_tickers_especificos", [])
        ntfy_reglas_tickers = params.get("ntfy_reglas_tickers", {})
        favoritos_actuales = list(
            dict.fromkeys(
                str(t).strip().upper()
                for t in st.session_state.get(
                    "multiselect_favoritos_ejecucion",
                    st.session_state.get("favoritos_ejecucion", []),
                )
                if str(t).strip()
            )
        )

        notificador = NtfyNotifier(
            tema=tema_ntfy,
            alcance=ntfy_alcance,
            favoritos=favoritos_actuales,
            tickers_especificos=ntfy_tickers_esp,
            tipo_senal=ntfy_tipo_senal,
            reglas_tickers=ntfy_reglas_tickers,
        )

        alertas_disparadas_ahora = notificador.procesar_alertas_precio(
            marco=marco_activo,
            datos_mtf=datos_mtf,
            cuadro_ind=cuadro_ind,
            params_guardar=params,
        )

        if alertas_disparadas_ahora > 0:
            try:
                st.rerun(scope="app")
            except TypeError:
                st.rerun()

        if ntfy_activo:
            notificador.procesar_cuadro(
                cuadro_est,
                marco=marco_activo,
                datos_mtf=datos_mtf,
            )

    @staticmethod
    def _render_kpis(
        params: dict,
        marco_activo: str,
        cuadro_est: pd.DataFrame,
        scanner_df: pd.DataFrame,
    ) -> None:
        veredictos_norm = (
            cuadro_est["Veredicto"].astype(str).str.strip().str.upper()
            if "Veredicto" in cuadro_est.columns
            else pd.Series(dtype=str)
        )
        compras_accionables = cuadro_est[veredictos_norm.isin({"COMPRA", "LONG", "BUY"})]
        ventas_accionables = cuadro_est[veredictos_norm.isin({"VENTA", "SHORT", "SELL"})]

        lider_rvol = scanner_df.iloc[0]["Ticker"] if not scanner_df.empty else "-"
        rvol_top = scanner_df.iloc[0]["RVOL_Apertura"] if not scanner_df.empty else 0.0

        col1, col2, col3, col4, col5 = st.columns(5)
        col1.metric("Marco Temporal", marco_activo)
        col2.metric("Compras Accionables", f"{len(compras_accionables)}")
        col3.metric("Ventas Accionables", f"{len(ventas_accionables)}")
        col4.metric("Líder Actividad (RVOL)", f"{lider_rvol} ({rvol_top:.2f}x)")
        col5.metric(
            "Riesgo por Operación",
            f"${params['capital'] * params['riesgo_pct']:,.2f}",
        )

    def _render_contenido_datos(self, params: dict):
        marco_activo = params["marco"]
        estilo_activo = self._estilo_de_marco(marco_activo)
        es_swing = estilo_activo == "Swing Trading"
        auto_activo = params.get("auto_refresh", True)

        datos_mtf, ultima_vela_spy = MarketDataService.obtener_datos_mtf(params)
        if not datos_mtf:
            st.error("No se pudieron descargar datos. Intenta nuevamente en unos segundos.")
            return

        hora_ny = datetime.now(ZoneInfo("America/New_York")).strftime("%H:%M:%S EST")
        estado_auto = "Activo (cada 5m)" if auto_activo else "Pausado"
        st.caption(
            f"🕒 Descarga: **{hora_ny}** | Última vela: **{ultima_vela_spy}** | "
            f"Auto-refresco: **{estado_auto}** | Macro: **{params.get('modo_macro', 'NORMAL')} / {params.get('sesgo_macro', 'NEUTRAL')}**"
        )

        scanner_df = IntradayScanner.generar_ranking_actividad(datos_mtf)
        _, cuadro_ind, cuadro_est = MarketDataService.construir_advisor_y_tableros(
            params=params,
            datos_mtf=datos_mtf,
        )

        st.session_state["ultimo_datos_mtf"] = datos_mtf
        st.session_state["ultimo_cuadro_ind"] = cuadro_ind

        if cuadro_est.empty:
            st.warning(
                "No hay suficientes velas para evaluar los activos seleccionados en este marco temporal."
            )
            return

        self._procesar_notificaciones(
            params=params,
            marco_activo=marco_activo,
            datos_mtf=datos_mtf,
            cuadro_ind=cuadro_ind,
            cuadro_est=cuadro_est,
        )

        self._render_kpis(
            params=params,
            marco_activo=marco_activo,
            cuadro_est=cuadro_est,
            scanner_df=scanner_df,
        )

        tab1, tab2, tab3 = st.tabs([
            "1️⃣ Tablero de Decisión",
            "2️⃣ Escáner RVOL & Diagnóstico",
            "3️⃣ Gráfico de Velas",
        ])

        with tab1:
            self.tab_decision.render(
                params=params,
                datos_mtf=datos_mtf,
                cuadro_ind=cuadro_ind,
                cuadro_est=cuadro_est,
            )

        with tab2:
            self.tab_escaner_velas.render_escaner_y_diagnostico(
                scanner_df=scanner_df,
                cuadro_ind=cuadro_ind,
            )

        with tab3:
            self.tab_escaner_velas.render_grafico_velas(
                datos_mtf=datos_mtf,
                marco_activo=marco_activo,
                es_swing=es_swing,
            )

    def run(self):
        params = self.sidebar.render()
        st.title("⚡ Mesa de Análisis")

        if not params["tickers"]:
            st.warning(
                "⚠️ Selecciona al menos un activo en la barra lateral para iniciar el análisis."
            )
            st.stop()

        intervalo = 300 if params.get("auto_refresh", True) else None

        @st.fragment(run_every=intervalo)
        def panel_en_vivo():
            self._render_contenido_datos(params)

        panel_en_vivo()


if __name__ == "__main__":
    app = IntradayDashboardApp()
    app.run()