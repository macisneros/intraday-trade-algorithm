import streamlit as st
from ui.sidebar_helpers import OPCIONES_MARCO, estilo_activo, expander_persistente
from ui.state_manager import IntradayStateManager
from ui.ticker_cache import (
    KEY_TOGGLE_CACHE_PRECARGADA,
    reiniciar_precarga_cache,
)


def _al_cambiar_horario_extendido() -> None:
    st.session_state["_forzar_recarga_horario_ext"] = True
    st.session_state.pop("_mtf_intradia_cache", None)


def render_config_y_radar(cfg: dict, modo_replay_activo: bool = False) -> dict:
    with expander_persistente(
        "⚙️ Configuración", key="exp_sb_config", short_id="cfg", sidebar=True
    ):
        if "radio_marco_global" not in st.session_state:
            marco_init = str(cfg.get("marco", "5m")).strip()
            st.session_state["radio_marco_global"] = (
                marco_init if marco_init in OPCIONES_MARCO else OPCIONES_MARCO[0]
            )
        marco_global = st.radio(
            "⏱️ Marco Temporal Global:",
            options=OPCIONES_MARCO,
            horizontal=True,
            key="radio_marco_global",
            help="Recomendados para Day Trading: 5m, 15m, 1h. Recomendados para Swing Trading: 4h, 1D, 1W.",
        )
        from ui import config_por_marco

        config_por_marco.render_indicador(marco_global)
        estilo_actual = estilo_activo(marco_global)

        if "toggle_auto_refresh" not in st.session_state:
            st.session_state["toggle_auto_refresh"] = bool(cfg["auto_refresh"])
        auto_refresh = st.toggle(
            "🔁 Actualizar automáticamente",
            key="toggle_auto_refresh",
            disabled=modo_replay_activo,
            help=(
                "Pausado temporalmente mientras Modo Replay está activo."
                if modo_replay_activo
                else (
                    "Sincroniza automáticamente al cierre de cada vela de 5m (:00, :05, :10...) más el margen post-cierre.\n\n"
                    "Mientras está activo, el botón **🔄 Actualizar Datos Ahora** se oculta porque los datos se "
                    "actualizan solos. Desactívalo para volver a mostrar el botón y actualizar manualmente."
                )
            ),
        )

        if "toggle_auto_guardar_config" not in st.session_state:
            st.session_state["toggle_auto_guardar_config"] = bool(
                cfg.get("auto_guardar_config", False)
            )
        auto_guardar_config = st.toggle(
            "💾 Guardar configuración automáticamente",
            key="toggle_auto_guardar_config",
            help=(
                "Guarda tu configuración en cuanto cambias cualquier ajuste, igual que el botón "
                "**💾 Guardar Configuración** pero sin tener que pulsarlo y sin mensaje de confirmación.\n\n"
                "Mientras está activo, el botón **💾 Guardar Configuración** se oculta. "
                "Desactívalo para volver a mostrarlo o si prefieres probar cambios sin que queden guardados."
            ),
        )

        if "toggle_solo_velas_cerradas" not in st.session_state:
            st.session_state["toggle_solo_velas_cerradas"] = bool(
                cfg.get("solo_velas_cerradas", True)
            )
        solo_velas_cerradas = st.toggle(
            "🕯️ Solo velas cerradas",
            key="toggle_solo_velas_cerradas",
            help=(
                "Evalúa solo velas cerradas en 5m, 15m, 1h y 4h: descarta la vela aún en formación para evitar "
                "volumen parcial (RVOL bajo) y repintado. El veredicto (y sus avisos) solo cambia al cerrar cada "
                "vela del marco: en 15m cada 15 minutos, en 1h cada hora, en 4h a las 13:30 y 16:00."
            ),
        )

        if "num_sync_buffer_seg" not in st.session_state:
            st.session_state["num_sync_buffer_seg"] = int(
                cfg.get("sync_buffer_seg", 15)
            )
        sync_buffer_seg = int(
            st.number_input(
                "⏱️ Margen post-cierre (seg)",
                min_value=5,
                max_value=60,
                step=5,
                key="num_sync_buffer_seg",
                disabled=(not auto_refresh) or modo_replay_activo,
                help=(
                    "Segundos de espera tras cada cierre de vela 5m (:00, :05, :10...) antes de descargar de Yahoo Finance. "
                    "Si Yahoo tarda más, el sistema reintenta automáticamente."
                ),
            )
        )

        if "toggle_horario_extendido" not in st.session_state:
            st.session_state["toggle_horario_extendido"] = bool(
                cfg.get("horario_extendido", False)
            )
        horario_extendido = st.toggle(
            "🌙 Incluir Horario Extendido (Pre / Post)",
            key="toggle_horario_extendido",
            on_change=_al_cambiar_horario_extendido,
            help="Activa datos de pre-mercado y post-mercado (04:00–20:00 NY) en lugar de solo sesión regular (09:30–15:59 NY).",
        )

        if KEY_TOGGLE_CACHE_PRECARGADA not in st.session_state:
            st.session_state[KEY_TOGGLE_CACHE_PRECARGADA] = bool(
                cfg.get("cache_precargada", False)
            )

        def _al_cambiar_cache_precargada() -> None:
            reiniciar_precarga_cache()

        cache_precargada = st.toggle(
            "📋 Tickers precargados (caché)",
            key=KEY_TOGGLE_CACHE_PRECARGADA,
            on_change=_al_cambiar_cache_precargada,
            help=(
                "Los campos de tickers con botón 📋 vienen rellenos por defecto con los tickers "
                "de la memoria caché. Puedes editarlos después; se vuelven a rellenar cuando "
                "guardas una caché nueva."
            ),
        )

        opciones_periodo = ["5d", "10d", "1mo", "60d"]
        if "select_periodo_historial" not in st.session_state:
            per_init = str(cfg.get("periodo", "10d")).strip()
            st.session_state["select_periodo_historial"] = (
                per_init if per_init in opciones_periodo else "10d"
            )
        periodo = st.selectbox(
            "Historial Intradía (5m)",
            options=opciones_periodo,
            key="select_periodo_historial",
        )

    tickers_actuales = list(st.session_state.get("tickers_intradia", []))
    sin_datos_actuales = [
        t for t in st.session_state.get("tickers_sin_datos", []) if t in tickers_actuales
    ]
    with expander_persistente(
        "📡 Activos en Radar", key="exp_sb_radar", short_id="rad", sidebar=True
    ):
        c_inp, c_add = st.columns([3.2, 1], vertical_alignment="bottom")
        c_inp.text_input(
            "Agregar tickers",
            placeholder="Ej: COIN, PLTR, SMCI",
            key="input_nuevo_ticker",
            on_change=IntradayStateManager.procesar_enter_ticker,
        )
        c_add.button(
            "➕",
            key="btn_agregar_ticker",
            help="Validar y agregar ticker(s)",
            use_container_width=True,
            on_click=IntradayStateManager.procesar_enter_ticker,
        )

        slot_feedback = st.empty()
        feedback = st.session_state.get("ticker_feedback")
        if isinstance(feedback, (tuple, list)) and len(feedback) == 2:
            nivel_fb, msg_fb = feedback
            if nivel_fb == "success":
                slot_feedback.success(msg_fb)
            elif nivel_fb == "warning":
                slot_feedback.warning(msg_fb)
            else:
                slot_feedback.info(msg_fb)
        else:
            slot_feedback.empty()

        slot_sin_datos = st.empty()
        if sin_datos_actuales:
            with slot_sin_datos.container():
                st.warning(
                    f"⚠️ Sin datos recientes en descarga: **{', '.join(sin_datos_actuales)}**"
                )
                st.button(
                    f"🧹 Quitar sin datos ({', '.join(sin_datos_actuales)})",
                    key="btn_quitar_tickers_sin_datos",
                    use_container_width=True,
                    on_click=IntradayStateManager.quitar_tickers_sin_datos,
                )
        else:
            slot_sin_datos.empty()

        pila_borrados = list(st.session_state.get("historial_borrados_tickers", []))
        borrados_recientes = [
            tk
            for tk, _ in (pila_borrados[-1] if pila_borrados else [])
            if tk and tk not in tickers_actuales
        ]
        etq_desh = (
            "↩️ Deshacer"
            if not borrados_recientes
            else (
                f"↩️ {borrados_recientes[0]}"
                if len(borrados_recientes) == 1
                else f"↩️ Restaurar ({len(borrados_recientes)})"
            )
        )
        c_ord, c_desh = st.columns(2)
        c_ord.button(
            "🔤 A–Z",
            key="btn_ordenar_tickers_az",
            help="Ordenar activos alfabéticamente",
            disabled=len(tickers_actuales) <= 1,
            use_container_width=True,
            on_click=IntradayStateManager.ordenar_tickers_alfabeticamente,
        )
        c_desh.button(
            etq_desh,
            key="btn_deshacer_borrado_ticker",
            help=(
                f"Restaurar {', '.join(borrados_recientes)}"
                if borrados_recientes
                else "Sin borrados recientes para deshacer"
            ),
            disabled=not borrados_recientes,
            use_container_width=True,
            on_click=IntradayStateManager.deshacer_ultimo_borrado_ticker,
        )

        opciones_radar = list(
            dict.fromkeys(
                list(st.session_state.get("opciones_tickers", []))
                + list(st.session_state.get("tickers_intradia", []))
            )
        )
        st.session_state["opciones_tickers"] = opciones_radar
        opciones_set = set(opciones_radar)
        if "radar_tickers_multiselect" not in st.session_state:
            st.session_state["radar_tickers_multiselect"] = list(
                st.session_state.get("tickers_intradia", [])
            )
        else:
            sel_prev = list(st.session_state["radar_tickers_multiselect"])
            if any(t not in opciones_set for t in sel_prev):
                st.session_state["radar_tickers_multiselect"] = [
                    t for t in sel_prev if t in opciones_set
                ]

        tickers_sel = list(
            st.multiselect(
                "Activos en radar",
                options=opciones_radar,
                key="radar_tickers_multiselect",
                on_change=IntradayStateManager.sincronizar_borrado_etiquetas,
                label_visibility="collapsed",
                placeholder="Sin activos en el radar...",
            )
        )
        st.caption(
            f"Activos: **{len(tickers_sel)}** · Pulsa × en una etiqueta para quitarla."
        )

    return {
        "marco": marco_global,
        "estilo_marco": estilo_actual,
        "auto_refresh": auto_refresh,
        "auto_guardar_config": bool(auto_guardar_config),
        "solo_velas_cerradas": bool(solo_velas_cerradas),
        "sync_buffer_seg": int(sync_buffer_seg),
        "horario_extendido": bool(horario_extendido),
        "cache_precargada": bool(cache_precargada),
        "periodo": periodo,
        "tickers": tickers_sel,
    }


# Casillas de 👁️ Vistas: clave del widget → valor por defecto. Cada una tiene una copia
# 'mem_<clave>' fuera del widget: si una ejecución falla antes de dibujar este menú, Streamlit
# borra el valor de las casillas, y sin la copia volverían desmarcadas y se guardarían así.
VISTAS_CASILLAS: dict[str, bool] = {
    "vista_col_ticker": True,
    "vista_col_contexto": True,
    "vista_col_mtf": True,
    "vista_col_estructura": True,
    "vista_col_gestion_riesgo": True,
    "vista_col_volumen": True,
    "vista_col_veredicto": True,
    "vista_col_metricas": True,
    "vista_ocultar_cuadro_ejecucion": False,
    "vista_ocultar_favoritos": False,
}


def _restaurar_casillas_vistas() -> None:
    for clave, defecto in VISTAS_CASILLAS.items():
        if clave not in st.session_state:
            st.session_state[clave] = bool(st.session_state.get(f"mem_{clave}", defecto))


def _guardar_copia_casillas_vistas() -> None:
    for clave in VISTAS_CASILLAS:
        if clave in st.session_state:
            st.session_state[f"mem_{clave}"] = bool(st.session_state[clave])


def encender_todas_las_vistas() -> None:
    """Callback: marca todas las columnas de 👁️ Vistas (no toca las casillas de 'Ocultar …')."""
    for clave, defecto in VISTAS_CASILLAS.items():
        if defecto:
            st.session_state[clave] = True
            st.session_state[f"mem_{clave}"] = True
    # El botón vive dentro del fragmento principal: recargar toda la app para que la barra
    # lateral muestre las casillas marcadas y el autoguardado las guarde.
    st.session_state["_historial_requiere_rerun_app"] = True


def render_aviso_sin_vistas(key: str) -> None:
    """Aviso cuando no hay ninguna columna marcada en 👁️ Vistas, con un botón para marcarlas todas."""
    st.info(
        "Todavía no se han añadido vistas: no hay ninguna columna marcada en 👁️ Vistas "
        "(barra lateral), así que la tabla no tiene nada que mostrar."
    )
    st.button(
        "👁️ Mostrar todas las columnas",
        key=key,
        on_click=encender_todas_las_vistas,
        help="Marca todas las columnas en 👁️ Vistas. Luego puedes desmarcar las que no quieras.",
    )


def render_vistas(
    gestion_riesgo_activa: bool = True,
    contexto_macro_activo: bool = True,
) -> dict:
    _restaurar_casillas_vistas()
    with expander_persistente(
        "👁️ Vistas", key="exp_sb_vistas", short_id="vis", sidebar=True
    ):
        vista_ticker = st.checkbox(
            "Ticker",
            key="vista_col_ticker",
            help="Muestra el símbolo del activo (Ticker).",
        )
        if "vista_col_contexto" not in st.session_state:
            st.session_state["vista_col_contexto"] = bool(
                st.session_state.get("mem_vista_col_contexto", True)
            )
        vista_contexto_ui = st.checkbox(
            "Contexto",
            key="vista_col_contexto",
            disabled=not contexto_macro_activo,
            help=(
                "Muestra el multiplicador de Contexto Macro y Eventos (Contexto)."
                if contexto_macro_activo
                else "Muestra el multiplicador de Contexto Macro y Eventos. Activa primero 'Activar contexto macro' en 🌐 Contexto Macro y Eventos."
            ),
        )
        st.session_state["mem_vista_col_contexto"] = bool(vista_contexto_ui)
        vista_contexto = bool(vista_contexto_ui) if contexto_macro_activo else False
        vista_mtf = st.checkbox(
            "MTF",
            key="vista_col_mtf",
            help="Muestra la alineación Multi-Timeframe: MTF Corto y MTF Largo.",
        )
        vista_estructura = st.checkbox(
            "Estructura",
            key="vista_col_estructura",
            help="Muestra Régimen, Setup, Dist. VWAP, Espacio e Impulso.",
        )
        if "vista_col_gestion_riesgo" not in st.session_state:
            st.session_state["vista_col_gestion_riesgo"] = bool(
                st.session_state.get("mem_vista_col_gestion_riesgo", True)
            )
        vista_gestion_riesgo_ui = st.checkbox(
            "Gestión de riesgo",
            key="vista_col_gestion_riesgo",
            disabled=not gestion_riesgo_activa,
            help=(
                "Muestra Acciones, Inversión $, SL, TP y Riesgo $."
                if gestion_riesgo_activa
                else "Muestra Acciones, Inversión $, SL, TP y Riesgo $. Activa primero 'Activar gestión de riesgo' en 💼 Gestión de Riesgo."
            ),
        )
        st.session_state["mem_vista_col_gestion_riesgo"] = bool(vista_gestion_riesgo_ui)
        vista_gestion_riesgo = (
            bool(vista_gestion_riesgo_ui) if gestion_riesgo_activa else False
        )
        vista_volumen = st.checkbox(
            "Volumen y Volatilidad",
            key="vista_col_volumen",
            help="Muestra RVOL, Rango_ORB_% y ATR ($).",
        )
        vista_veredicto = st.checkbox(
            "Veredicto",
            key="vista_col_veredicto",
            help=(
                "Muestra Confluencia, Prob. Éxito (se calibra en 5️⃣ Señales y Calibración → "
                "Calibrar con velas actuales) y Veredicto final."
            ),
        )
        vista_metricas = st.checkbox(
            "Métricas",
            key="vista_col_metricas",
            help="Muestra el desglose del puntaje: Est_Neto, Ind_Neto, Flujo_Inst y Sesgo.",
        )
        ocultar_cuadro_ejecucion = st.checkbox(
            "Ocultar Cuadro Detallado de Ejecución y Sizing",
            key="vista_ocultar_cuadro_ejecucion",
            help="Oculta la tabla completa de ejecución y sizing en 1️⃣ Radar y Decisión.",
        )
        ocultar_favoritos = st.checkbox(
            "Ocultar Sección de Favoritos",
            key="vista_ocultar_favoritos",
            help="Oculta el selector y la tabla rápida de Favoritos en 1️⃣ Radar y Decisión.",
        )

        vistas_sel = {
            "ticker": vista_ticker,
            "contexto": vista_contexto,
            "mtf": vista_mtf,
            "estructura": vista_estructura,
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

    _guardar_copia_casillas_vistas()
    return vistas_sel