import streamlit as st
from ui.sidebar_alertas_ntfy import render_notificaciones, render_seccion_alertas
from ui.sidebar_general import render_config_y_radar, render_vistas
from ui.sidebar_helpers import normalizar_subconjuntos_hm, recolectar_activos_disponibles
from ui.sidebar_riesgo_macro import (
    render_ajustes_avanzados,
    render_contexto_macro,
    render_gestion_riesgo,
)
from ui.state_manager import IntradayStateManager


class IntradaySidebarView:
    """Orquestador modular de la barra lateral."""

    def render(self) -> dict:
        cfg = st.session_state["cfg_inicial"]

        params: dict = {}
        params.update(render_config_y_radar(cfg))
        vistas_sel = render_vistas()
        params["vistas"] = vistas_sel
        params.update(render_gestion_riesgo(cfg))
        params.update(render_contexto_macro(cfg))

        todos_los_activos = recolectar_activos_disponibles(params["tickers"], cfg)
        params.update(render_ajustes_avanzados(cfg, activos_disponibles=todos_los_activos))
        params.update(render_notificaciones(cfg, todos_los_activos))
        params.update(render_seccion_alertas(todos_los_activos))

        st.sidebar.divider()
        forzar_recarga = st.sidebar.button(
            "🔄 Actualizar Datos Ahora",
            type="primary",
            use_container_width=True,
        )
        favoritos_actuales = list(st.session_state.get("favoritos_ejecucion", []))

        params["favoritos_ejecucion"] = favoritos_actuales
        params["filtro_filas_modo"] = st.session_state.get("filtro_filas_modo", "Todos los activos")
        params["filtro_filas_especificos"] = list(
            st.session_state.get("filtro_filas_especificos", [])
        )
        params["forzar_recarga"] = forzar_recarga

        if st.sidebar.button("💾 Guardar Configuración", use_container_width=True):
            params_a_guardar = dict(params)
            params_a_guardar["favoritos_ejecucion"] = list(
                st.session_state.get("favoritos_ejecucion", [])
            )
            params_a_guardar["filtro_filas_modo"] = st.session_state.get(
                "filtro_filas_modo", "Todos los activos"
            )
            params_a_guardar["filtro_filas_especificos"] = list(
                st.session_state.get("filtro_filas_especificos", [])
            )
            params_a_guardar["ntfy_tickers_especificos"] = list(
                st.session_state.get("ntfy_tickers_especificos", [])
            )
            params_a_guardar["ntfy_reglas_tickers"] = dict(
                st.session_state.get("ntfy_reglas_tickers", {})
            )
            params_a_guardar["alertas_precio_activas"] = list(
                st.session_state.get("alertas_precio_activas", [])
            )
            params_a_guardar["alertas_precio_disparadas"] = list(
                st.session_state.get("alertas_precio_disparadas", [])
            )
            params_a_guardar["hm_filtro_estados_activo"] = bool(
                st.session_state.get("hm_filtro_estados_activo", False)
            )
            params_a_guardar["hm_chk_long_alcista"] = bool(
                st.session_state.get("hm_chk_long_alcista", True)
            )
            params_a_guardar["hm_chk_neutral"] = bool(
                st.session_state.get("hm_chk_neutral", True)
            )
            params_a_guardar["hm_chk_short_bajista"] = bool(
                st.session_state.get("hm_chk_short_bajista", True)
            )
            params_a_guardar["hm_subconjuntos_estados"] = normalizar_subconjuntos_hm(
                st.session_state.get("hm_subconjuntos_estados", [])
            )
            IntradayStateManager.guardar_configuracion(params_a_guardar)
            st.session_state["cfg_inicial"] = dict(params_a_guardar)
            st.sidebar.success("✅ Configuración guardada")

        ocultar_favoritos = bool(vistas_sel.get("ocultar_favoritos", False))
        prev_ocultar_fav = st.session_state.get("_prev_vista_ocultar_favoritos", ocultar_favoritos)
        if ocultar_favoritos != bool(prev_ocultar_fav):
            st.session_state["_prev_vista_ocultar_favoritos"] = ocultar_favoritos
            st.rerun()
        st.session_state["_prev_vista_ocultar_favoritos"] = ocultar_favoritos

        return params
