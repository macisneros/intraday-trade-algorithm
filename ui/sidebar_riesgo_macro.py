import pandas as pd
import streamlit as st
from ui.sidebar_helpers import (
    ESCENAS_MACRO,
    escena_desde_cfg,
    normalizar_df_eventos,
    restablecer_estado_macro_normal,
)


def render_gestion_riesgo(cfg: dict) -> dict:
    with st.sidebar.expander("💰 Gestión de Riesgo", expanded=False):
        capital = st.number_input(
            "Capital de Cuenta ($)",
            min_value=1000.0,
            max_value=5000000.0,
            value=float(cfg["capital"]),
            step=1000.0,
        )
        riesgo_pct = (
            st.slider(
                "Riesgo Máximo por Trade (%)",
                min_value=0.1,
                max_value=3.0,
                value=float(cfg["riesgo_pct"]),
                step=0.1,
            )
            / 100.0
        )
        ratio_rr = st.slider(
            "Ratio Beneficio / Riesgo (Take Profit)",
            min_value=1.0,
            max_value=5.0,
            value=float(cfg["ratio_rr"]),
            step=0.25,
        )

    return {
        "capital": capital,
        "riesgo_pct": riesgo_pct,
        "ratio_rr": ratio_rr,
    }


def render_contexto_macro(cfg: dict) -> dict:
    with st.sidebar.expander("🌐 Contexto Macro y Eventos", expanded=False):
        opciones_escena = list(ESCENAS_MACRO.keys())
        if "macro_escena_select" not in st.session_state:
            escena_def = escena_desde_cfg(cfg)
            st.session_state["macro_escena_select"] = (
                escena_def if escena_def in opciones_escena else "Día normal"
            )

        escena_macro = st.selectbox(
            "Escena del Día",
            options=opciones_escena,
            key="macro_escena_select",
            help="Elige un entorno rápido o 'Personalizado' para ajustar modo, sesgo y multiplicador a mano.",
        )

        modo_preset, sesgo_preset, bloqueo_preset = ESCENAS_MACRO[escena_macro]
        es_personalizado = escena_macro == "Personalizado"

        if es_personalizado:
            opciones_modo_macro = ["NORMAL", "EVENTO_PROXIMO", "RIESGO_ON", "RIESGO_OFF"]
            if "macro_modo_select" not in st.session_state:
                modo_cfg = str(cfg.get("modo_macro", "NORMAL")).upper()
                st.session_state["macro_modo_select"] = (
                    modo_cfg if modo_cfg in opciones_modo_macro else "NORMAL"
                )
            modo_macro = st.selectbox("Modo Macro", options=opciones_modo_macro, key="macro_modo_select")

            opciones_sesgo_macro = ["NEUTRAL", "ALCISTA", "BAJISTA"]
            if "macro_sesgo_select" not in st.session_state:
                sesgo_cfg = str(cfg.get("sesgo_macro", "NEUTRAL")).upper()
                st.session_state["macro_sesgo_select"] = (
                    sesgo_cfg if sesgo_cfg in opciones_sesgo_macro else "NEUTRAL"
                )
            sesgo_macro = st.selectbox("Sesgo Macro", options=opciones_sesgo_macro, key="macro_sesgo_select")
        else:
            modo_macro = modo_preset
            sesgo_macro = sesgo_preset
            st.session_state["macro_modo_select"] = modo_macro
            st.session_state["macro_sesgo_select"] = sesgo_macro

        if "macro_pausa_chk" not in st.session_state:
            st.session_state["macro_pausa_chk"] = bool(cfg.get("pausa_inmediata_noticia", False))

        pausa_inmediata_noticia = st.checkbox(
            "Pausar entradas ahora mismo (por noticia)",
            key="macro_pausa_chk",
            help="Frena señales de COMPRA/VENTA al instante sin tener que crear una fila en la tabla.",
        )

        alcance_pausa_opciones = ["Todos los activos", "Tickers específicos"]
        alcance_cfg = str(cfg.get("alcance_pausa_noticia", "Todos los activos"))
        idx_alcance = alcance_pausa_opciones.index(alcance_cfg) if alcance_cfg in alcance_pausa_opciones else 0

        if pausa_inmediata_noticia:
            alcance_pausa_noticia = st.radio(
                "Aplicar pausa a:",
                options=alcance_pausa_opciones,
                index=idx_alcance,
                horizontal=True,
            )
            if alcance_pausa_noticia == "Tickers específicos":
                tickers_pausa_noticia = st.text_input(
                    "Tickers afectados por noticia",
                    value=str(cfg.get("tickers_pausa_noticia", "")),
                    placeholder="Ej: NVDA, AMD, SMCI",
                )
            else:
                tickers_pausa_noticia = "TODOS"
        else:
            alcance_pausa_noticia = alcance_cfg
            tickers_pausa_noticia = str(cfg.get("tickers_pausa_noticia", ""))

        if "macro_bloqueo_chk" not in st.session_state:
            st.session_state["macro_bloqueo_chk"] = bool(
                bloqueo_preset if not es_personalizado else cfg.get("bloquear_evento_macro", False)
            )
        elif not es_personalizado:
            st.session_state["macro_bloqueo_chk"] = bool(bloqueo_preset)

        bloquear_evento_macro = st.checkbox(
            "Bloquear entradas en ventana de evento",
            key="macro_bloqueo_chk",
            disabled=not es_personalizado and escena_macro != "Pausa por noticia / dato",
            help="Si está activo, convierte COMPRA/VENTA en ESPERAR (EVENTO MACRO) dentro de la ventana del evento.",
        )

        ajustar_mult_manual = es_personalizado or (modo_macro == "EVENTO_PROXIMO")
        mult_evento_macro = st.slider(
            "Multiplicador Evento / Restricción",
            min_value=0.25,
            max_value=1.20,
            value=float(cfg.get("mult_evento_macro", 0.65)),
            step=0.05,
            disabled=not ajustar_mult_manual,
            help="Factor aplicado en ventana de evento o evento próximo (< 1.00 reduce el score).",
        )

        ventana_macro_min = st.number_input(
            "Ventana Crítica Evento (± min)",
            min_value=5,
            max_value=60,
            value=int(cfg.get("ventana_macro_min", 15)),
            step=5,
            help="Minutos antes y después de hora_ny para filas sin 'Todo el día' marcadas como Activa.",
        )

        df_eventos_base = normalizar_df_eventos(cfg.get("eventos_macro", []))
        st.caption(
            "💡 **¿Cómo funciona la tabla?** Solo actúan las filas con **Activa** marcada. "
            "Si **Todo el día** está marcado, aplica durante toda la sesión a los tickers indicados; "
            "si no, actúa dentro de **Ventana Crítica Evento (± min)** alrededor de **Hora NY**."
        )
        st.caption("Usa `TODOS` en **Activos** o escribe tickers separados por coma (ej. `NVDA, AMD`).")

        eventos_editados = st.data_editor(
            df_eventos_base,
            num_rows="dynamic",
            hide_index=True,
            width="stretch",
            column_config={
                "hora_ny": st.column_config.TextColumn("Hora NY", width="small"),
                "evento": st.column_config.TextColumn("Evento", width="medium"),
                "impacto": st.column_config.SelectboxColumn(
                    "Impacto", options=["ALTO", "MEDIO", "BAJO"], required=True, width="small"
                ),
                "activos": st.column_config.TextColumn("Activos", width="medium"),
                "todo_el_dia": st.column_config.CheckboxColumn("Todo el día", default=False, width="small"),
                "activo": st.column_config.CheckboxColumn("Activa", default=False, width="small"),
            },
            key="editor_eventos_macro",
        )

        if isinstance(eventos_editados, pd.DataFrame) and not eventos_editados.empty:
            activas_mask = eventos_editados.get(
                "activo", pd.Series(False, index=eventos_editados.index)
            ).fillna(False).astype(bool)
            todo_dia_mask = eventos_editados.get(
                "todo_el_dia", pd.Series(False, index=eventos_editados.index)
            ).fillna(False).astype(bool)
            filas_activas = int(activas_mask.sum())
            filas_todo_dia = int((activas_mask & todo_dia_mask).sum())
        else:
            filas_activas = 0
            filas_todo_dia = 0

        st.caption(
            f"📌 Activas: **{filas_activas}** (todo el día: **{filas_todo_dia}**). "
            "Guarda con **💾 Guardar Configuración** para conservar cambios."
        )

        st.button(
            "↩️ Restablecer Normal",
            width="stretch",
            help="Vuelve a 'Día normal' y desactiva pausa inmediata y bloqueo de evento.",
            on_click=restablecer_estado_macro_normal,
        )

    return {
        "escena_macro": escena_macro,
        "modo_macro": modo_macro,
        "sesgo_macro": sesgo_macro,
        "pausa_inmediata_noticia": pausa_inmediata_noticia,
        "alcance_pausa_noticia": alcance_pausa_noticia,
        "tickers_pausa_noticia": tickers_pausa_noticia,
        "mult_evento_macro": mult_evento_macro,
        "ventana_macro_min": ventana_macro_min,
        "bloquear_evento_macro": bloquear_evento_macro,
        "eventos_macro": eventos_editados,
    }


def render_ajustes_avanzados(cfg: dict) -> dict:
    with st.sidebar.expander("🔧 Ajustes Avanzados", expanded=False):
        umbral_habilitado = st.checkbox(
            "Personalizar umbral de confluencia",
            key="chk_umbral_confluencia",
            help="Si está desactivado, se usa el umbral por defecto de 7.0.",
        )
        umbral_veredicto = st.slider(
            "Umbral confluencia para Señal (±)",
            min_value=2.0,
            max_value=9.5,
            step=0.1,
            key="slider_umbral_confluencia",
            disabled=not umbral_habilitado,
        )
        if not umbral_habilitado:
            umbral_veredicto = 7.0

        st.divider()

        filtros_combustible_activos = st.checkbox(
            "Activar filtros de combustible y ruptura",
            key="chk_filtros_combustible",
        )
        rvol_min_senal = st.slider(
            "RVOL Mínimo para Señal",
            min_value=0.50,
            max_value=3.00,
            step=0.05,
            key="slider_rvol_senal",
            disabled=not filtros_combustible_activos,
        )
        rvol_min_ruptura = st.slider(
            "RVOL Mínimo para Ruptura",
            min_value=0.80,
            max_value=4.00,
            step=0.05,
            key="slider_rvol_ruptura",
            disabled=not filtros_combustible_activos,
        )
        rango_orb_min_pct = st.slider(
            "Rango ORB Mínimo (%)",
            min_value=0.05,
            max_value=1.50,
            step=0.05,
            key="slider_rango_orb",
            disabled=not filtros_combustible_activos,
        )

        st.divider()

        ponderacion_personalizada_activa = st.checkbox(
            "Personalizar ponderación del Score",
            key="chk_ponderacion_score",
        )
        peso_estrategias = st.slider(
            "Peso Estrategias (Est_Neto)",
            min_value=0.0,
            max_value=1.0,
            step=0.05,
            key="slider_peso_est",
            disabled=not ponderacion_personalizada_activa,
        )
        peso_indicadores = st.slider(
            "Peso Indicadores (Ind_Neto)",
            min_value=0.0,
            max_value=1.0,
            step=0.05,
            key="slider_peso_ind",
            disabled=not ponderacion_personalizada_activa,
        )
        peso_flujo = st.slider(
            "Peso Flujo (CMF + Alpha)",
            min_value=0.0,
            max_value=1.0,
            step=0.05,
            key="slider_peso_flujo",
            disabled=not ponderacion_personalizada_activa,
        )

        st.divider()

        exigir_alineacion_mtf = st.checkbox("Exigir Alineación MTF", key="chk_exigir_mtf")
        st.caption("Marcos para el consenso:")
        c_d1, c_d2, c_d3 = st.columns(3)
        m_5m = c_d1.checkbox("5m", key="mtf_chk_5m", disabled=not exigir_alineacion_mtf)
        m_15m = c_d2.checkbox("15m", key="mtf_chk_15m", disabled=not exigir_alineacion_mtf)
        m_1h = c_d3.checkbox("1h", key="mtf_chk_1h", disabled=not exigir_alineacion_mtf)

        c_s1, c_s2, c_s3 = st.columns(3)
        m_4h = c_s1.checkbox("4h", key="mtf_chk_4h", disabled=not exigir_alineacion_mtf)
        m_1d = c_s2.checkbox("1D", key="mtf_chk_1D", disabled=not exigir_alineacion_mtf)
        m_1w = c_s3.checkbox("1W", key="mtf_chk_1W", disabled=not exigir_alineacion_mtf)

        marcos_consenso_mtf = [
            m
            for m, chk in [
                ("5m", m_5m),
                ("15m", m_15m),
                ("1h", m_1h),
                ("4h", m_4h),
                ("1D", m_1d),
                ("1W", m_1w),
            ]
            if chk
        ]
        consenso_mtf_estricto = (
            st.radio(
                "Regla de consenso:",
                options=["100% alineados", "Mayoría (>50%)"],
                index=0 if bool(cfg.get("consenso_mtf_estricto", True)) else 1,
                horizontal=True,
                disabled=not exigir_alineacion_mtf,
            )
            == "100% alineados"
        )
        cfg["marcos_consenso_mtf"] = list(marcos_consenso_mtf)
        cfg["consenso_mtf_estricto"] = consenso_mtf_estricto

        st.divider()

        if "busqueda_direccional_1d_cb" not in st.session_state:
            st.session_state["busqueda_direccional_1d_cb"] = bool(cfg.get("busqueda_direccional_1d", False))

        busqueda_direccional_1d = st.checkbox("Busqueda de...", key="busqueda_direccional_1d_cb")

        modo_actual = cfg.get("modo_busqueda_1d", "Solo compras")
        if "modo_busqueda_1d_radio" not in st.session_state:
            st.session_state["modo_busqueda_1d_radio"] = (
                modo_actual if modo_actual in ("Solo compras", "Solo ventas") else "Solo compras"
            )

        modo_busqueda_1d = st.radio(
            "Dirección permitida en 1D",
            options=["Solo compras", "Solo ventas"],
            disabled=not busqueda_direccional_1d,
            key="modo_busqueda_1d_radio",
        )

    return {
        "filtros_combustible_activos": filtros_combustible_activos,
        "busqueda_direccional_1d": bool(busqueda_direccional_1d),
        "modo_busqueda_1d": str(modo_busqueda_1d),
        "umbral_confluencia_habilitado": umbral_habilitado,
        "umbral_veredicto": umbral_veredicto,
        "rvol_min_senal": rvol_min_senal,
        "rvol_min_ruptura": rvol_min_ruptura,
        "rango_orb_min_pct": rango_orb_min_pct,
        "ponderacion_personalizada_activa": ponderacion_personalizada_activa,
        "peso_estrategias": peso_estrategias,
        "peso_indicadores": peso_indicadores,
        "peso_flujo": peso_flujo,
        "exigir_alineacion_mtf": exigir_alineacion_mtf,
        "marcos_consenso_mtf": marcos_consenso_mtf,
        "consenso_mtf_estricto": consenso_mtf_estricto,
    }