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

        horario_extendido = st.sidebar.toggle(
            "🌙 Incluir Horario Extendido (Pre / After)",
            value=bool(cfg.get("horario_extendido", False)),
            help="Activa datos de pre-mercado y after-hours (04:00–20:00 NY) en lugar de solo sesión regular (09:30–15:59 NY).",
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

        st.sidebar.divider()
        with st.sidebar.expander("🔧 Ajustes Avanzados", expanded=False):
            filtros_combustible_activos = st.checkbox(
                "Activar filtros de combustible y ruptura",
                value=bool(cfg.get("filtros_combustible_activos", False)),
                help="Si está desactivado, no se bloquea por RVOL/ORB ni se exige RVOL mínimo en rupturas.",
            )

            rvol_min_senal = st.slider(
                "RVOL Mínimo para Señal",
                min_value=0.50,
                max_value=3.00,
                value=float(cfg.get("rvol_min_senal", 1.10)),
                step=0.05,
                disabled=not filtros_combustible_activos,
                help="Volumen relativo mínimo en 5m para permitir COMPRA o VENTA.",
            )

            rvol_min_ruptura = st.slider(
                "RVOL Mínimo para Ruptura",
                min_value=0.80,
                max_value=4.00,
                value=float(cfg.get("rvol_min_ruptura", 1.25)),
                step=0.05,
                disabled=not filtros_combustible_activos,
                help="Volumen relativo mínimo exigido para validar rupturas (ORB, compresión y volumen).",
            )

            rango_orb_min_pct = st.slider(
                "Rango ORB Mínimo (%)",
                min_value=0.05,
                max_value=1.50,
                value=float(cfg.get("rango_orb_min_pct", 0.25)),
                step=0.05,
                disabled=not filtros_combustible_activos,
                help="Amplitud mínima del rango de apertura (09:30–09:44 NY) para evitar entradas en rangos estrechos.",
            )

            st.divider()

            ponderacion_personalizada_activa = st.checkbox(
                "Personalizar ponderación del Score",
                value=bool(cfg.get("ponderacion_personalizada_activa", False)),
                help="Si está desactivado, usa la ponderación clásica: 0.50 Estrategias, 0.30 Indicadores y 0.20 Flujo.",
            )

            peso_estrategias = st.slider(
                "Peso Estrategias (Est_Neto)",
                min_value=0.0,
                max_value=1.0,
                value=float(cfg.get("peso_estrategias", 0.50)),
                step=0.05,
                disabled=not ponderacion_personalizada_activa,
            )

            peso_indicadores = st.slider(
                "Peso Indicadores (Ind_Neto)",
                min_value=0.0,
                max_value=1.0,
                value=float(cfg.get("peso_indicadores", 0.30)),
                step=0.05,
                disabled=not ponderacion_personalizada_activa,
            )

            peso_flujo = st.slider(
                "Peso Flujo (CMF + Alpha)",
                min_value=0.0,
                max_value=1.0,
                value=float(cfg.get("peso_flujo", 0.20)),
                step=0.05,
                disabled=not ponderacion_personalizada_activa,
            )

            if ponderacion_personalizada_activa:
                suma_pesos = peso_estrategias + peso_indicadores + peso_flujo
                if suma_pesos <= 0:
                    st.caption("⚠️ La suma es 0.00; se usarán 0.50 / 0.30 / 0.20.")
                elif abs(suma_pesos - 1.0) > 1e-6:
                    st.caption(f"ℹ️ Suma actual: {suma_pesos:.2f} (se normaliza automáticamente a 1.00).")

        exigir_alineacion_mtf = st.sidebar.toggle(
            "🧭 Exigir Alineación MTF",
            value=bool(cfg.get("exigir_alineacion_mtf", True)),
            help="Bloquea señales que vayan en contra de la dirección de los otros marcos temporales.",
        )

        opciones_periodo = ["5d", "10d", "1mo", "60d"]
        idx_periodo = opciones_periodo.index(cfg["periodo"]) if cfg["periodo"] in opciones_periodo else 1
        periodo = st.sidebar.selectbox(
            "Historial Intradía (yfinance 5m)",
            options=opciones_periodo,
            index=idx_periodo,
        )

        st.sidebar.divider()
        forzar_recarga = st.sidebar.button("🔄 Actualizar Datos Ahora", type="primary", use_container_width=True)

        params = {
            "filtros_combustible_activos": filtros_combustible_activos,
            "marco": marco_global,
            "auto_refresh": auto_refresh,
            "horario_extendido": horario_extendido,
            "tickers": tickers_sel,
            "capital": capital,
            "riesgo_pct": riesgo_pct,
            "ratio_rr": ratio_rr,
            "umbral_veredicto": umbral_veredicto,
            "rvol_min_senal": rvol_min_senal,
            "rvol_min_ruptura": rvol_min_ruptura,
            "rango_orb_min_pct": rango_orb_min_pct,
            "ponderacion_personalizada_activa": ponderacion_personalizada_activa,
            "peso_estrategias": peso_estrategias,
            "peso_indicadores": peso_indicadores,
            "peso_flujo": peso_flujo,
            "exigir_alineacion_mtf": exigir_alineacion_mtf,
            "periodo": periodo,
            "forzar_recarga": forzar_recarga,
        }
        if st.sidebar.button("💾 Guardar Configuración", use_container_width=True):
            IntradayStateManager.guardar_configuracion(params)
            st.sidebar.success("✅ Configuración guardada")

        return params