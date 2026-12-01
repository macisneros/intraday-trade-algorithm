import streamlit as st
from ui.state_manager import IntradayStateManager


class IntradaySidebarView:
    """Barra lateral con selector global de marco temporal, watchlist y parámetros de riesgo."""

    def render(self) -> dict:
        cfg = st.session_state["cfg_inicial"]
        st.sidebar.header("⚙️ Configuración Intradía")

        opciones_marco = ["5m", "15m", "1h"]
        idx_marco = opciones_marco.index(cfg["marco"]) if cfg["marco"] in opciones_marco else 0
        marco_global = st.sidebar.radio(
            "⏱️ Marco Temporal Global (Todas las pestañas):",
            options=opciones_marco,
            index=idx_marco,
            horizontal=True,
        )

        auto_refresh = st.sidebar.toggle(
            "🔁 Auto-actualizar yfinance cada 5 min",
            value=bool(cfg["auto_refresh"]),
            help="Descarga velas frescas desde yfinance automáticamente cada 5 minutos.",
        )

        st.sidebar.divider()

        st.sidebar.text_input(
            "Agregar Tickers (presiona Enter):",
            placeholder="Ej: COIN, PLTR, SMCI",
            key="input_nuevo_ticker",
            on_change=IntradayStateManager.procesar_enter_ticker,
        )

        pills_key = f"tickers_pills_{st.session_state.get('pills_version', 0)}"
        tickers_sel = list(
            st.sidebar.pills(
                "Activos en Radar (clic en etiqueta para borrar):",
                options=st.session_state["opciones_tickers"],
                default=st.session_state["tickers_intradia"],
                selection_mode="multi",
                key=pills_key,
                on_change=IntradayStateManager.sincronizar_borrado_etiquetas,
            )
        )

        st.sidebar.divider()
        st.sidebar.subheader("💰 Gestión de Riesgo (Sizing ATR)")

        capital = st.sidebar.number_input(
            "Capital de Cuenta ($)",
            min_value=1000.0,
            max_value=5000000.0,
            value=float(cfg["capital"]),
            step=1000.0,
        )

        riesgo_pct = (
                st.sidebar.slider(
                    "Riesgo Máximo por Trade (%)",
                    min_value=0.1,
                    max_value=3.0,
                    value=float(cfg["riesgo_pct"]),
                    step=0.1,
                )
                / 100.0
        )

        ratio_rr = st.sidebar.slider(
            "Ratio Beneficio / Riesgo (Take Profit)",
            min_value=1.0,
            max_value=5.0,
            value=float(cfg["ratio_rr"]),
            step=0.25,
        )

        umbral_veredicto = st.sidebar.slider(
            "Umbral Score para Señal (±)",
            min_value=2.0,
            max_value=7.5,
            value=float(cfg["umbral_veredicto"]),
            step=0.1,
            help="Puntaje ponderado mínimo (escala -8 a +8) para emitir COMPRA o VENTA.",
        )

        opciones_periodo = ["5d", "10d", "1mo", "60d"]
        idx_periodo = opciones_periodo.index(cfg["periodo"]) if cfg["periodo"] in opciones_periodo else 1
        periodo = st.sidebar.selectbox(
            "Historial Intradía (yfinance 5m)",
            options=opciones_periodo,
            index=idx_periodo,
        )

        st.sidebar.divider()
        forzar_recarga = st.sidebar.button("🔄 Actualizar Datos Ahora", type="primary", width="stretch")

        params = {
            "marco": marco_global,
            "auto_refresh": auto_refresh,
            "tickers": tickers_sel,
            "capital": capital,
            "riesgo_pct": riesgo_pct,
            "ratio_rr": ratio_rr,
            "umbral_veredicto": umbral_veredicto,
            "periodo": periodo,
            "forzar_recarga": forzar_recarga,
        }

        if st.sidebar.button("💾 Guardar Configuración", width="stretch"):
            IntradayStateManager.guardar_configuracion(params)
            st.sidebar.success("✅ Configuración guardada")

        return params
