import json

import pandas as pd
import streamlit as st
from positions_manager import PositionManager
from ui.sidebar_alertas_ntfy import (
    render_notificaciones,
    render_registro_senales,
    render_seccion_alertas,
)
from ui import cambios_pendientes, config_por_marco
from ui.sidebar_general import render_config_y_radar, render_vistas
from ui.sidebar_helpers import normalizar_subconjuntos_hm, recolectar_activos_disponibles
from ui.sidebar_presets import (
    cambio_externo_sin_aplicar,
    detectar_cambio_externo,
    procesar_accion_config_pendiente,
    render_presets_parciales,
)
from ui.sidebar_riesgo_macro import (
    render_ajustes_avanzados,
    render_contexto_macro,
    render_gestion_riesgo,
)
from ui.state_manager import IntradayStateManager
from ui.table_controls import TABLAS_CON_MENU, leer_estado_menu_tabla


class IntradaySidebarView:
    """Orquestador modular de la barra lateral."""

    @staticmethod
    def _enriquecer_params_desde_session(params: dict) -> dict:
        completo = dict(params)
        # Ajustes de disciplina que solo se editan en la app React: se conservan los guardados.
        cfg_ini = st.session_state.get("cfg_inicial") or {}
        for clave_disc, defecto_disc in (
            ("limite_operaciones_dia", 0),
            ("pausa_perdidas_seguidas", 0),
            ("pausa_minutos", 30),
            ("escalonar_con_probabilidad", True),
        ):
            completo.setdefault(clave_disc, cfg_ini.get(clave_disc, defecto_disc))
        completo["grabar_senales"] = bool(
            st.session_state.get(
                "toggle_grabar_senales",
                completo.get("grabar_senales", False),
            )
        )
        completo["grabar_vivo_alcance"] = str(
            st.session_state.get(
                "_mem_grabar_vivo_alcance",
                completo.get("grabar_vivo_alcance", "Todos los activos"),
            )
            or "Todos los activos"
        )
        completo["grabar_vivo_tickers"] = list(
            st.session_state.get(
                "_mem_grabar_vivo_tickers",
                completo.get("grabar_vivo_tickers", []),
            )
            or []
        )
        completo["grabar_retro_alcance"] = str(
            st.session_state.get(
                "_mem_grabar_retro_alcance",
                completo.get("grabar_retro_alcance", "Todos los activos"),
            )
            or "Todos los activos"
        )
        completo["grabar_direccion"] = str(
            st.session_state.get(
                "_mem_grabar_direccion",
                completo.get("grabar_direccion", "Ambos"),
            )
            or "Ambos"
        )
        completo["grabar_retro_tickers"] = list(
            st.session_state.get(
                "_mem_grabar_retro_tickers",
                completo.get("grabar_retro_tickers", []),
            )
            or []
        )
        completo["auto_refresh"] = bool(
            st.session_state.get(
                "toggle_auto_refresh",
                completo.get("auto_refresh", True),
            )
        )
        completo["auto_guardar_config"] = bool(
            st.session_state.get(
                "toggle_auto_guardar_config",
                completo.get("auto_guardar_config", False),
            )
        )
        completo["solo_velas_cerradas"] = bool(
            st.session_state.get(
                "toggle_solo_velas_cerradas",
                completo.get("solo_velas_cerradas", True),
            )
        )
        completo["sync_buffer_seg"] = int(
            st.session_state.get(
                "num_sync_buffer_seg",
                completo.get("sync_buffer_seg", 15),
            )
        )
        modo_replay_guardar = bool(
            st.session_state.get(
                "toggle_modo_replay",
                completo.get("modo_replay", False),
            )
        )
        completo["modo_replay"] = modo_replay_guardar
        completo["replay_ts_iso"] = (
            str(
                st.session_state.get(
                    "replay_ts_iso",
                    completo.get("replay_ts_iso", ""),
                )
                or ""
            ).strip()
            if modo_replay_guardar
            else ""
        )
        if isinstance(completo.get("vistas"), dict):
            vistas_guardar = dict(completo["vistas"])
            if not completo.get("gestion_riesgo_activa", True):
                vistas_guardar["gestion_riesgo"] = bool(
                    st.session_state.get("mem_vista_col_gestion_riesgo", True)
                )
            if not completo.get("contexto_macro_activo", True):
                vistas_guardar["contexto"] = bool(
                    st.session_state.get("mem_vista_col_contexto", True)
                )
            completo["vistas"] = vistas_guardar
        completo["favoritos_ejecucion"] = list(
            st.session_state.get("favoritos_ejecucion", [])
        )
        completo["filtro_filas_modo"] = st.session_state.get(
            "filtro_filas_modo", "Todos los activos"
        )
        completo["filtro_filas_especificos"] = list(
            st.session_state.get("filtro_filas_especificos", [])
        )
        completo["ntfy_activo"] = bool(
            st.session_state.get("ntfy_activo", completo.get("ntfy_activo", True))
        )
        completo["ntfy_alertar_desaceleracion"] = bool(
            st.session_state.get(
                "ntfy_alertar_desaceleracion",
                completo.get("ntfy_alertar_desaceleracion", True),
            )
        )
        completo["ntfy_alertar_posiciones"] = bool(
            st.session_state.get(
                "ntfy_alertar_posiciones",
                completo.get("ntfy_alertar_posiciones", True),
            )
        )
        # Se usa la elección guardada: la casilla no existe fuera de 5m.
        completo["ntfy_aviso_divergencia"] = bool(
            st.session_state.get(
                "_pref_ntfy_aviso_divergencia",
                st.session_state.get("ntfy_aviso_divergencia", completo.get("ntfy_aviso_divergencia", False)),
            )
        )
        completo["ntfy_alertas_precio"] = bool(
            st.session_state.get(
                "ntfy_alertas_precio",
                completo.get("ntfy_alertas_precio", True),
            )
        )
        completo["ntfy_tickers_especificos"] = list(
            st.session_state.get("ntfy_tickers_especificos", [])
        )
        completo["ntfy_reglas_tickers"] = dict(
            st.session_state.get("ntfy_reglas_tickers", {})
        )
        completo["condiciones_cierre_default"] = IntradayStateManager.leer_condiciones_cierre_vivas(
            fallback=completo.get("condiciones_cierre_default")
        )
        completo["alertas_precio_activas"] = list(
            st.session_state.get("alertas_precio_activas", [])
        )
        completo["alertas_precio_disparadas"] = list(
            st.session_state.get("alertas_precio_disparadas", [])
        )
        completo["hm_filtro_estados_activo"] = bool(
            st.session_state.get("hm_filtro_estados_activo", False)
        )
        completo["hm_chk_long_alcista"] = bool(
            st.session_state.get("hm_chk_long_alcista", True)
        )
        completo["hm_chk_neutral"] = bool(
            st.session_state.get("hm_chk_neutral", True)
        )
        completo["hm_chk_short_bajista"] = bool(
            st.session_state.get("hm_chk_short_bajista", True)
        )
        completo["hm_subconjuntos_estados"] = normalizar_subconjuntos_hm(
            st.session_state.get("hm_subconjuntos_estados", [])
        )
        completo["hm_filtro_estados_activo"] = bool(completo["hm_subconjuntos_estados"])
        completo["hm_orden_metricas"] = str(
            st.session_state.get(
                "hm_orden_metricas",
                completo.get("hm_orden_metricas", "Sin ordenamiento"),
            )
            or "Sin ordenamiento"
        )
        for _tkey_tc, _meta_tc in TABLAS_CON_MENU.items():
            _k_tc = _meta_tc["clave_cfg"]
            completo[_k_tc] = leer_estado_menu_tabla(
                _tkey_tc,
                session_state=st.session_state,
                fallback=completo.get(_k_tc),
            )
        completo["premarket_universo_modo"] = str(
            st.session_state.get(
                "premarket_universo_modo",
                st.session_state.get(
                    "_mem_premarket_universo_modo",
                    completo.get(
                        "premarket_universo_modo", "Radar + Líderes líquidos (~35)"
                    ),
                ),
            )
        )
        completo["premarket_tickers_extra"] = str(
            st.session_state.get(
                "premarket_tickers_extra",
                st.session_state.get(
                    "_mem_premarket_tickers_extra",
                    completo.get("premarket_tickers_extra", ""),
                ),
            )
            or ""
        ).strip()
        completo["premarket_filtro_dir"] = str(
            st.session_state.get(
                "premarket_filtro_dir",
                st.session_state.get(
                    "_mem_premarket_filtro_dir",
                    completo.get("premarket_filtro_dir", "Todos"),
                ),
            )
        )
        completo["premarket_filtro_gap_min"] = float(
            st.session_state.get(
                "premarket_filtro_gap_min",
                st.session_state.get(
                    "_mem_premarket_filtro_gap_min",
                    completo.get("premarket_filtro_gap_min", 0.0),
                ),
            )
        )
        completo["premarket_filtro_vol_min"] = int(
            st.session_state.get(
                "premarket_filtro_vol_min",
                st.session_state.get(
                    "_mem_premarket_filtro_vol_min",
                    completo.get("premarket_filtro_vol_min", 0),
                ),
            )
        )
        completo["premarket_solo_recomendados"] = bool(
            st.session_state.get(
                "premarket_solo_recomendados",
                st.session_state.get(
                    "_mem_premarket_solo_recomendados",
                    completo.get("premarket_solo_recomendados", False),
                ),
            )
        )
        completo["replay_operaciones_ficticias"] = bool(
            st.session_state.get(
                "_mem_replay_operaciones_ficticias",
                st.session_state.get(
                    "chk_replay_operaciones_ficticias",
                    completo.get("replay_operaciones_ficticias", False),
                ),
            )
        )
        completo["ntfy_movil_senales"] = bool(
            st.session_state.get(
                "ntfy_movil_senales",
                completo.get("ntfy_movil_senales", True),
            )
        )
        completo["ntfy_movil_alertas"] = bool(
            st.session_state.get(
                "ntfy_movil_alertas",
                completo.get("ntfy_movil_alertas", True),
            )
        )
        completo["browser_notif_senales"] = bool(
            st.session_state.get(
                "browser_notif_senales",
                completo.get("browser_notif_senales", False),
            )
        )
        completo["browser_sonido_senales"] = bool(
            st.session_state.get(
                "_mem_browser_sonido_senales",
                st.session_state.get(
                    "browser_sonido_senales",
                    completo.get("browser_sonido_senales", True),
                ),
            )
        )
        completo["browser_notif_alertas"] = bool(
            st.session_state.get(
                "browser_notif_alertas",
                completo.get("browser_notif_alertas", False),
            )
        )
        completo["browser_sonido_alertas"] = bool(
            st.session_state.get(
                "_mem_browser_sonido_alertas",
                st.session_state.get(
                    "browser_sonido_alertas",
                    completo.get("browser_sonido_alertas", True),
                ),
            )
        )
        return completo

    @staticmethod
    def _guardar_configuracion_completa(params_completos: dict) -> None:
        """Lo mismo que hace el botón '💾 Guardar Configuración' (sin el mensaje de éxito)."""
        if cambio_externo_sin_aplicar():
            # La app React acaba de guardar otros ajustes: se recargan en la próxima ejecución.
            return
        IntradayStateManager.guardar_configuracion(params_completos)
        st.session_state["cfg_inicial"] = dict(params_completos)
        st.session_state["condiciones_cierre_default"] = dict(
            params_completos["condiciones_cierre_default"]
        )
        st.session_state["_auto_guardar_firma"] = IntradaySidebarView._firma_config(params_completos)

    @staticmethod
    def _firma_config(params: dict) -> str:
        def _serializable(v):
            if isinstance(v, pd.DataFrame):
                return v.to_dict(orient="records")
            if isinstance(v, (set, tuple)):
                return list(v)
            return str(v)

        try:
            return json.dumps(params, sort_keys=True, default=_serializable, ensure_ascii=False)
        except Exception:
            return repr(sorted((str(k), repr(v)) for k, v in params.items()))

    @classmethod
    def _auto_guardar_configuracion(cls, params_completos: dict) -> None:
        """
        '💾 Guardar configuración automáticamente': guarda en silencio solo cuando algo cambió
        respecto al último guardado. Al apagar el toggle se guarda una última vez para que
        el estado 'apagado' también quede persistido.
        """
        activo = bool(params_completos.get("auto_guardar_config", False))
        activo_prev = st.session_state.get("_auto_guardar_activo_prev")
        st.session_state["_auto_guardar_activo_prev"] = activo
        firma = cls._firma_config(params_completos)
        firma_prev = st.session_state.get("_auto_guardar_firma")

        if firma_prev is None and activo_prev is None:
            # Primera ejecución de la sesión: la configuración recién cargada es la referencia.
            st.session_state["_auto_guardar_firma"] = firma
            return
        apagado_ahora = bool(activo_prev) and not activo
        if (activo or apagado_ahora) and firma != firma_prev:
            try:
                cls._guardar_configuracion_completa(params_completos)
            except Exception:
                pass

    def render(self) -> dict:
        # Antes que los presets: si cambió el marco, sus propios ajustes (un preset aplicado después gana).
        config_por_marco.al_iniciar_render()
        # Ajustes guardados desde la app React: se recargan antes de dibujar los controles.
        detectar_cambio_externo()
        procesar_accion_config_pendiente()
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
                deteccion_desaceleracion_activa=bool(
                    params.get("deteccion_desaceleracion_activa", True)
                ),
                deteccion_divergencia_activa=bool(
                    params.get("deteccion_divergencia_activa", True)
                ),
                activos_radar=list(params["tickers"]),
                tickers_posiciones=PositionManager.obtener_tickers_abiertos(
                    [p for p in PositionManager.cargar_posiciones() if not p.get("ficticia")]
                ),
                marco_activo=str(params.get("marco", "5m")),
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

        favoritos_actuales = list(st.session_state.get("favoritos_ejecucion", []))
        params["favoritos_ejecucion"] = favoritos_actuales
        params["filtro_filas_modo"] = st.session_state.get("filtro_filas_modo", "Todos los activos")
        params["filtro_filas_especificos"] = list(
            st.session_state.get("filtro_filas_especificos", [])
        )
        params["condiciones_cierre_default"] = IntradayStateManager._parsear_condiciones_cierre_default(
            st.session_state.get(
                "condiciones_cierre_default",
                cfg.get("condiciones_cierre_default"),
            )
        )
        params["objetivo_r_calibracion"] = float(
            st.session_state.get(
                "mem_calibracion_objetivo_r",
                cfg.get("objetivo_r_calibracion", 1.0),
            )
        )
        params["sl_cfg_calibracion"] = st.session_state.get(
            "mem_sl_cfg_calibracion",
            cfg.get("sl_cfg_calibracion"),
        )
        params["forzar_recarga"] = False

        params_completos = self._enriquecer_params_desde_session(params)
        # Guarda los ajustes del marco actual en su lugar (y los deja en params para guardarlos).
        config_por_marco.al_terminar_render(params_completos)
        # El motor evalúa los marcos vigilados con los ajustes propios de cada uno.
        params[config_por_marco.CLAVE_EVAL] = params_completos.get(config_por_marco.CLAVE_EVAL, {})
        params[config_por_marco.CLAVE_NTFY] = params_completos.get(config_por_marco.CLAVE_NTFY, {})
        render_presets_parciales(params_completos)

        st.sidebar.divider()
        # Con '🔁 Actualizar automáticamente' activo (y fuera de Modo Replay, donde se pausa)
        # la sincronización es automática y el botón manual se oculta.
        auto_refresh_vigente = bool(
            params_completos.get("auto_refresh", True)
        ) and not bool(params_completos.get("modo_replay", False))
        forzar_recarga = False
        if not auto_refresh_vigente:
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

        # Aviso de cambios sin guardar del marco actual: se dibuja después de procesar el botón, para que
        # al pulsar «Guardar» desaparezca en el mismo instante.
        aviso_pendientes = st.sidebar.empty()
        # Con '💾 Guardar configuración automáticamente' activo, el guardado es automático y el botón se oculta.
        if bool(params_completos.get("auto_guardar_config", False)):
            self._auto_guardar_configuracion(params_completos)
        elif st.sidebar.button("💾 Guardar Configuración", use_container_width=True):
            self._guardar_configuracion_completa(params_completos)
            st.sidebar.success("✅ Configuración guardada")
        else:
            self._auto_guardar_configuracion(params_completos)
        hay_cambios = cambios_pendientes.render(aviso_pendientes, params_completos)
        if hay_cambios and st.sidebar.button(
            "🗑️ Descartar cambios",
            key="btn_descartar_cambios_config",
            use_container_width=True,
            help="Vuelve a la última configuración guardada: se pierden los cambios del aviso de arriba.",
        ):
            st.session_state["_pending_cfg_action"] = {"tipo": "descartar_cambios"}
            st.rerun()

        footer_fb = st.session_state.pop("_sidebar_footer_feedback", None)
        if isinstance(footer_fb, (tuple, list)) and len(footer_fb) == 2:
            nivel_f, msg_f = footer_fb
            if nivel_f == "success":
                st.sidebar.success(msg_f)
            elif nivel_f == "warning":
                st.sidebar.warning(msg_f)
            else:
                st.sidebar.info(msg_f)

        ocultar_favoritos = bool(vistas_sel.get("ocultar_favoritos", False))
        prev_ocultar_fav = st.session_state.get("_prev_vista_ocultar_favoritos", ocultar_favoritos)
        if ocultar_favoritos != bool(prev_ocultar_fav):
            st.session_state["_prev_vista_ocultar_favoritos"] = ocultar_favoritos
            st.rerun()
        st.session_state["_prev_vista_ocultar_favoritos"] = ocultar_favoritos

        return params
