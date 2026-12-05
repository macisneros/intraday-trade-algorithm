import streamlit as st
from ui.sidebar_helpers import OPCIONES_MARCO, estilo_activo
from ui.state_manager import IntradayStateManager


def _al_cambiar_horario_extendido() -> None:
    st.cache_data.clear()
    st.session_state["_forzar_recarga_horario_ext"] = True


def render_config_y_radar(cfg: dict) -> dict:
    st.sidebar.header("⚙️ Configuración")

    idx_marco = OPCIONES_MARCO.index(cfg["marco"]) if cfg["marco"] in OPCIONES_MARCO else 0
    marco_global = st.sidebar.radio(
        "⏱️ Marco Temporal Global:",
        options=OPCIONES_MARCO,
        index=idx_marco,
        horizontal=True,
        help="Recomendados para Day Trading: 5m, 15m, 1h. Recomendados para Swing Trading: 4h, 1D, 1W.",
    )
    estilo_actual = estilo_activo(marco_global)

    auto_refresh = st.sidebar.toggle(
        "🔁 Actualizar automaticamente",
        value=bool(cfg["auto_refresh"]),
        help="Descarga velas frescas automáticamente cada 5 minutos.",
    )

    horario_extendido = st.sidebar.toggle(
        "🌙 Incluir Horario Extendido (Pre / Post)",
        value=bool(cfg.get("horario_extendido", False)),
        key="toggle_horario_extendido",
        on_change=_al_cambiar_horario_extendido,
        help="Activa datos de pre-mercado y post-mercado (04:00–20:00 NY) en lugar de solo sesión regular (09:30–15:59 NY).",
    )

    opciones_periodo = ["5d", "10d", "1mo", "60d"]
    idx_periodo = opciones_periodo.index(cfg["periodo"]) if cfg["periodo"] in opciones_periodo else 1
    periodo = st.sidebar.selectbox(
        "Historial Intradía (5m)",
        options=opciones_periodo,
        index=idx_periodo,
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

    return {
        "marco": marco_global,
        "estilo_marco": estilo_actual,
        "auto_refresh": auto_refresh,
        "horario_extendido": bool(horario_extendido),
        "periodo": periodo,
        "tickers": tickers_sel,
    }


def render_vistas() -> dict:
    st.sidebar.divider()
    with st.sidebar.expander("👁️ Vistas", expanded=False):
        vista_ticker = st.checkbox("Ticker", key="vista_col_ticker")
        vista_contexto = st.checkbox("Contexto", key="vista_col_contexto")
        vista_mtf = st.checkbox("MTF", key="vista_col_mtf")
        vista_gestion_riesgo = st.checkbox("Gestión de riesgo", key="vista_col_gestion_riesgo")
        vista_volumen = st.checkbox("Volumen", key="vista_col_volumen")
        vista_veredicto = st.checkbox("Veredicto", key="vista_col_veredicto")
        vista_metricas = st.checkbox("Métricas", key="vista_col_metricas")
        ocultar_cuadro_ejecucion = st.checkbox(
            "Ocultar Cuadro Detallado de Ejecución y Sizing",
            key="vista_ocultar_cuadro_ejecucion",
        )
        ocultar_favoritos = st.checkbox(
            "Ocultar Sección de Favoritos",
            key="vista_ocultar_favoritos",
        )

        vistas_sel = {
            "ticker": vista_ticker,
            "contexto": vista_contexto,
            "mtf": vista_mtf,
            "gestion_riesgo": vista_gestion_riesgo,
            "volumen": vista_volumen,
            "veredicto": vista_veredicto,
            "metricas": vista_metricas,
            "ocultar_cuadro_ejecucion": ocultar_cuadro_ejecucion,
            "ocultar_favoritos": ocultar_favoritos,
        }
        cols_activas = [
            k
            for k, v in vistas_sel.items()
            if k not in ("ocultar_cuadro_ejecucion", "ocultar_favoritos") and v
        ]
        if not cols_activas:
            st.caption("Todavía no se han añadido vistas")

    return vistas_sel