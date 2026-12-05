import streamlit as st
from ui.sidebar_alertas_ntfy import (
    render_notificaciones,
    render_registro_senales,
    render_seccion_alertas,
)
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
        modo_replay_actual = bool(
            st.session_state.get("toggle_modo_replay", cfg.get("modo_replay", False))
        )
        params.update(
            render_config_y_radar(cfg, modo_replay_activo=modo_replay_actual)
        )
        todos_los_activos = recolectar_activos_disponibles(params["tickers"], cfg)
        gestion_riesgo_activa_actual = bool(
            st.session_state.get(
                "chk_gestion_riesgo_activa", cfg.get("gestion_riesgo_activa", True)
            )
        )
        contexto_macro_activo_actual = bool(
            st.session_state.get(
                "chk_contexto_macro_activo", cfg.get("contexto_macro_activo", True)
            )
        )
        vistas_sel = render_vistas(
            gestion_riesgo_activa=gestion_riesgo_activa_actual,
            contexto_macro_activo=contexto_macro_activo_actual,
        )
        params["vistas"] = vistas_sel
        params.update(render_gestion_riesgo(cfg))
        params.update(render_contexto_macro(cfg, activos_disponibles=todos_los_activos))
        params.update(
            render_ajustes_avanzados(
                cfg,
                activos_disponibles=todos_los_activos,
                gestion_riesgo_activa=bool(params.get("gestion_riesgo_activa", True)),
                marco_activo=str(params.get("marco", "5m")),
            )
        )
        params.update(
            render_notificaciones(
                cfg,
                todos_los_activos,
                modo_replay_activo=modo_replay_actual,
            )
        )
        params.update(
            render_seccion_alertas(
                todos_los_activos,
                marco_activo=params["marco"],
                cfg=cfg,
                modo_replay_activo=modo_replay_actual,
            )
        )
        params.update(
            render_registro_senales(
                cfg, marco_activo=params["marco"], tickers=params["tickers"]
            )
        )

        st.sidebar.divider()
        forzar_recarga = st.sidebar.button(
            "🔄 Actualizar Datos Ahora",
            type="primary",
            use_container_width=True,
        )
        if forzar_recarga:
            st.session_state["_forzar_recarga_manual"] = True
            st.session_state["_replay_cache_ver"] = (
                int(st.session_state.get("_replay_cache_ver", 0)) + 1
            )
        favoritos_actuales = list(st.session_state.get("favoritos_ejecucion", []))

        params["favoritos_ejecucion"] = favoritos_actuales
        params["filtro_filas_modo"] = st.session_state.get("filtro_filas_modo", "Todos los activos")
        params["filtro_filas_especificos"] = list(
            st.session_state.get("filtro_filas_especificos", [])
        )
        params["forzar_recarga"] = False

        if st.sidebar.button("💾 Guardar Configuración", use_container_width=True):
            params_a_guardar = dict(params)
            params_a_guardar["grabar_senales"] = bool(
                st.session_state.get(
                    "toggle_grabar_senales",
                    params_a_guardar.get("grabar_senales", False),
                )
            )
            params_a_guardar["auto_refresh"] = bool(
                st.session_state.get(
                    "toggle_auto_refresh",
                    params_a_guardar.get("auto_refresh", True),
                )
            )
            params_a_guardar["solo_velas_cerradas"] = bool(
                st.session_state.get(
                    "toggle_solo_velas_cerradas",
                    params_a_guardar.get("solo_velas_cerradas", True),
                )
            )
            params_a_guardar["sync_buffer_seg"] = int(
                st.session_state.get(
                    "num_sync_buffer_seg",
                    params_a_guardar.get("sync_buffer_seg", 15),
                )
            )
            modo_replay_guardar = bool(
                st.session_state.get(
                    "toggle_modo_replay",
                    params_a_guardar.get("modo_replay", False),
                )
            )
            params_a_guardar["modo_replay"] = modo_replay_guardar
            params_a_guardar["replay_ts_iso"] = (
                str(
                    st.session_state.get(
                        "replay_ts_iso",
                        params_a_guardar.get("replay_ts_iso", ""),
                    )
                    or ""
                ).strip()
                if modo_replay_guardar
                else ""
            )
            if isinstance(params_a_guardar.get("vistas"), dict):
                vistas_guardar = dict(params_a_guardar["vistas"])
                if not params_a_guardar.get("gestion_riesgo_activa", True):
                    vistas_guardar["gestion_riesgo"] = bool(
                        st.session_state.get("mem_vista_col_gestion_riesgo", True)
                    )
                if not params_a_guardar.get("contexto_macro_activo", True):
                    vistas_guardar["contexto"] = bool(
                        st.session_state.get("mem_vista_col_contexto", True)
                    )
                params_a_guardar["vistas"] = vistas_guardar
            params_a_guardar["favoritos_ejecucion"] = list(
                st.session_state.get("favoritos_ejecucion", [])
            )
            params_a_guardar["filtro_filas_modo"] = st.session_state.get(
                "filtro_filas_modo", "Todos los activos"
            )
            params_a_guardar["filtro_filas_especificos"] = list(
                st.session_state.get("filtro_filas_especificos", [])
            )
            params_a_guardar["ntfy_activo"] = bool(
                st.session_state.get("ntfy_activo", params_a_guardar.get("ntfy_activo", True))
            )
            params_a_guardar["ntfy_alertar_desaceleracion"] = bool(
                st.session_state.get(
                    "ntfy_alertar_desaceleracion",
                    params_a_guardar.get("ntfy_alertar_desaceleracion", True),
                )
            )
            params_a_guardar["ntfy_alertas_precio"] = bool(
                st.session_state.get(
                    "ntfy_alertas_precio",
                    params_a_guardar.get("ntfy_alertas_precio", True),
                )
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
