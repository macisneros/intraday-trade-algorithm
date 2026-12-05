import numpy as np
import streamlit as st
from ui.sidebar_helpers import (
    ESCENAS_MACRO,
    ahora_ny_str,
    escena_desde_cfg,
    normalizar_df_eventos,
    render_controles_filtro_estados_heatmaps,
    render_controles_filtro_filas_tablas,
    restablecer_estado_macro_normal,
)

METODOS_SL_DISPONIBLES = [
    "ATR + Piso %",
    "Porcentaje fijo del precio",
    "Estructura reciente",
    "Rango ORB",
    "Bandas de volatilidad",
    "Rango de velas / canal",
]
UMBRAL_CONFLUENCIA_DEFAULT = 7.0


def _normalizar_riesgo_pct_ui(raw_riesgo) -> float:
    """Convierte riesgo_pct a escala UI en porcentaje [0.1, 15.0]."""
    try:
        val = float(raw_riesgo)
    except (TypeError, ValueError):
        val = 0.5
    if np.isnan(val) or np.isinf(val):
        val = 0.5
    valor_pct = val * 100.0 if val <= 0.15 else val
    return round(float(np.clip(valor_pct, 0.1, 15.0)), 2)


def _asegurar_estado_slider(key: str, default_val: float) -> None:
    if key not in st.session_state:
        st.session_state[key] = default_val


def _render_piso_sl_con_tipo(cfg: dict) -> tuple[float, str]:
    """Renderiza Piso Mínimo SL como entrada numérica junto a su selector de tipo (% / $)."""
    tipo_init = str(
        st.session_state.get("mem_tipo_piso_sl", cfg.get("tipo_piso_sl", "%"))
    ).strip()
    if tipo_init not in ("%", "$"):
        tipo_init = "%"
    if "tipo_piso_sl" not in st.session_state:
        st.session_state["tipo_piso_sl"] = tipo_init

    piso_init = float(
        st.session_state.get(
            "mem_piso_sl_valor",
            st.session_state.get(
                "mem_piso_sl_pct",
                cfg.get("piso_sl_valor", cfg.get("piso_sl_pct", 0.20)),
            ),
        )
    )
    if "piso_sl_pct_input" not in st.session_state:
        st.session_state["piso_sl_pct_input"] = max(0.0, piso_init)

    col_piso_num, col_piso_tipo = st.columns([3, 1])
    with col_piso_num:
        piso_valor = float(
            st.number_input(
                "Piso Mínimo SL (%)",
                min_value=0.0,
                max_value=10000.0,
                step=0.05 if st.session_state.get("tipo_piso_sl", "%") == "%" else 0.10,
                format="%.2f",
                key="piso_sl_pct_input",
                help="Piso mínimo aplicado a la distancia del Stop Loss en porcentaje (%) o monto fijo ($).",
            )
        )
    with col_piso_tipo:
        tipo_piso = str(
            st.selectbox(
                "Tipo",
                options=["%", "$"],
                key="tipo_piso_sl",
                label_visibility="visible",
            )
        )

    st.session_state["slider_piso_sl_pct"] = piso_valor
    return piso_valor, tipo_piso


def _sincronizar_memoria_sl(
    cfg: dict,
    metodo_sl: str,
    mult_atr_sl: float,
    piso_sl_pct: float,
    tipo_piso_sl: str,
    sl_pct_fijo: float,
    lookback_estructura_sl: int,
    mult_rango_sl: float,
    delta_sl_valor: float,
    tipo_delta_sl: str,
) -> None:
    """Mantiene en memoria todos los parámetros SL sin sobreescribir el estado visual de los controles."""
    piso_val_actual = float(
        st.session_state.get("piso_sl_pct_input", st.session_state.get("slider_piso_sl_pct", piso_sl_pct))
    )
    tipo_piso_actual = str(st.session_state.get("tipo_piso_sl", tipo_piso_sl))
    if tipo_piso_actual not in ("%", "$"):
        tipo_piso_actual = "%"

    st.session_state["mem_metodo_sl"] = metodo_sl
    st.session_state["mem_mult_atr_sl"] = float(st.session_state.get("slider_mult_atr_sl", mult_atr_sl))
    st.session_state["mem_piso_sl_pct"] = piso_val_actual
    st.session_state["mem_piso_sl_valor"] = piso_val_actual
    st.session_state["mem_tipo_piso_sl"] = tipo_piso_actual
    st.session_state["mem_sl_pct_fijo"] = float(st.session_state.get("slider_sl_pct_fijo", sl_pct_fijo))
    st.session_state["mem_lookback_estructura_sl"] = int(
        round(float(st.session_state.get("slider_lookback_estructura_sl", lookback_estructura_sl)))
    )
    st.session_state["mem_mult_rango_sl"] = float(st.session_state.get("slider_mult_rango_sl", mult_rango_sl))
    st.session_state["mem_delta_sl_valor"] = float(st.session_state.get("delta_sl_valor", delta_sl_valor))
    st.session_state["mem_tipo_delta_sl"] = str(st.session_state.get("tipo_delta_sl", tipo_delta_sl))
    st.session_state["mem_delta_sl_pct"] = (
        float(delta_sl_valor) if str(tipo_delta_sl) == "%" else 0.0
    )

    cfg["metodo_sl"] = metodo_sl
    cfg["mult_atr_sl"] = float(mult_atr_sl)
    cfg["piso_sl_pct"] = piso_val_actual
    cfg["piso_sl_valor"] = piso_val_actual
    cfg["tipo_piso_sl"] = tipo_piso_actual
    cfg["sl_pct_fijo"] = float(sl_pct_fijo)
    cfg["lookback_estructura_sl"] = int(lookback_estructura_sl)
    cfg["mult_rango_sl"] = float(mult_rango_sl)
    cfg["delta_sl_valor"] = float(delta_sl_valor)
    cfg["tipo_delta_sl"] = str(tipo_delta_sl)
    cfg["delta_sl_pct"] = float(delta_sl_valor) if str(tipo_delta_sl) == "%" else 0.0
    st.session_state["cfg_inicial"] = cfg


def render_gestion_riesgo(cfg: dict) -> dict:
    with st.sidebar.expander("💼 Gestión de Riesgo", expanded=False):
        capital = st.number_input(
            "Capital de Cuenta ($)",
            min_value=500.0,
            max_value=5_000_000.0,
            value=float(cfg.get("capital", 25000.0)),
            step=500.0,
        )

        if "slider_riesgo_pct" not in st.session_state:
            st.session_state["slider_riesgo_pct"] = _normalizar_riesgo_pct_ui(
                cfg.get("riesgo_pct", 0.5)
            )
        else:
            st.session_state["slider_riesgo_pct"] = _normalizar_riesgo_pct_ui(
                st.session_state["slider_riesgo_pct"]
            )

        riesgo_pct_ui = st.slider(
            "Riesgo Máximo por Operación (%)",
            min_value=0.1,
            max_value=15.0,
            step=0.1,
            key="slider_riesgo_pct",
        )
        riesgo_pct = float(riesgo_pct_ui) / 100.0

        cfg["riesgo_pct"] = riesgo_pct
        st.session_state["cfg_inicial"] = cfg

        ratio_rr = st.number_input(
            "Ratio Riesgo / Beneficio (R:R)",
            min_value=0.5,
            max_value=10.0,
            value=float(cfg.get("ratio_rr", 2.0)),
            step=0.1,
        )

        st.divider()

        metodo_init = str(
            st.session_state.get("mem_metodo_sl", cfg.get("metodo_sl", "ATR + Piso %"))
        ).strip()
        if metodo_init not in METODOS_SL_DISPONIBLES:
            metodo_init = "ATR + Piso %"
        if "metodo_sl_select" not in st.session_state:
            st.session_state["metodo_sl_select"] = metodo_init

        metodo_sl = st.selectbox(
            "Método de Stop Loss",
            options=METODOS_SL_DISPONIBLES,
            key="metodo_sl_select",
            help="Fórmula única aplicada a cualquier marco temporal sin distinguir intradía o swing.",
        )

        _asegurar_estado_slider(
            "slider_mult_atr_sl",
            float(st.session_state.get("mem_mult_atr_sl", cfg.get("mult_atr_sl", 1.50))),
        )
        _asegurar_estado_slider(
            "slider_piso_sl_pct",
            float(st.session_state.get("mem_piso_sl_pct", cfg.get("piso_sl_pct", 0.20))),
        )
        _asegurar_estado_slider(
            "slider_sl_pct_fijo",
            float(st.session_state.get("mem_sl_pct_fijo", cfg.get("sl_pct_fijo", 0.50))),
        )
        _asegurar_estado_slider(
            "slider_lookback_estructura_sl",
            float(
                np.clip(
                    int(
                        st.session_state.get(
                            "mem_lookback_estructura_sl",
                            cfg.get("lookback_estructura_sl", 20),
                        )
                    ),
                    5,
                    100,
                )
            ),
        )
        _asegurar_estado_slider(
            "slider_mult_rango_sl",
            float(st.session_state.get("mem_mult_rango_sl", cfg.get("mult_rango_sl", 1.00))),
        )

        tipo_delta_init = str(
            st.session_state.get("mem_tipo_delta_sl", cfg.get("tipo_delta_sl", "%"))
        ).strip()
        if tipo_delta_init not in ("%", "$"):
            tipo_delta_init = "%"
        if "tipo_delta_sl" not in st.session_state:
            st.session_state["tipo_delta_sl"] = tipo_delta_init

        delta_val_init = float(
            st.session_state.get(
                "mem_delta_sl_valor",
                cfg.get("delta_sl_valor", cfg.get("delta_sl_pct", 0.10)),
            )
        )
        if "delta_sl_valor" not in st.session_state:
            st.session_state["delta_sl_valor"] = max(0.0, delta_val_init)

        if "slider_mult_atr_sl" in st.session_state:
            try:
                st.session_state["slider_mult_atr_sl"] = float(
                    np.clip(float(st.session_state["slider_mult_atr_sl"]), 0.25, 6.00)
                )
            except (TypeError, ValueError):
                st.session_state["slider_mult_atr_sl"] = 1.50

        mult_atr_sl = float(st.session_state["slider_mult_atr_sl"])
        piso_sl_pct = float(
            st.session_state.get("piso_sl_pct_input", st.session_state["slider_piso_sl_pct"])
        )
        tipo_piso_sl = str(st.session_state.get("mem_tipo_piso_sl", cfg.get("tipo_piso_sl", "%")))
        if tipo_piso_sl not in ("%", "$"):
            tipo_piso_sl = "%"
        sl_pct_fijo = float(st.session_state["slider_sl_pct_fijo"])
        lookback_estructura_sl = int(
            round(float(np.clip(st.session_state["slider_lookback_estructura_sl"], 5, 100)))
        )
        mult_rango_sl = float(st.session_state["slider_mult_rango_sl"])

        if metodo_sl == "ATR + Piso %":
            mult_atr_sl = st.slider(
                "Multiplicador ATR (SL)",
                min_value=0.25,
                max_value=6.00,
                step=0.05,
                key="slider_mult_atr_sl",
            )
            piso_sl_pct, tipo_piso_sl = _render_piso_sl_con_tipo(cfg)
        elif metodo_sl == "Porcentaje fijo del precio":
            sl_pct_fijo = st.slider(
                "Distancia Fija SL (%)",
                min_value=0.05,
                max_value=10.00,
                step=0.05,
                key="slider_sl_pct_fijo",
            )
        elif metodo_sl in ("Estructura reciente", "Rango de velas / canal"):
            lookback_val = st.slider(
                "Velas de Referencia (Lookback)",
                min_value=5,
                max_value=100,
                step=1,
                key="slider_lookback_estructura_sl",
            )
            lookback_estructura_sl = int(round(float(lookback_val)))
            if metodo_sl == "Rango de velas / canal":
                mult_rango_sl = st.slider(
                    "Multiplicador de Rango",
                    min_value=0.25,
                    max_value=4.00,
                    step=0.05,
                    key="slider_mult_rango_sl",
                )
            else:
                piso_sl_pct, tipo_piso_sl = _render_piso_sl_con_tipo(cfg)
        elif metodo_sl == "Rango ORB":
            mult_rango_sl = st.slider(
                "Multiplicador Rango ORB",
                min_value=0.25,
                max_value=4.00,
                step=0.05,
                key="slider_mult_rango_sl",
            )
            piso_sl_pct, tipo_piso_sl = _render_piso_sl_con_tipo(cfg)
        elif metodo_sl == "Bandas de volatilidad":
            piso_sl_pct, tipo_piso_sl = _render_piso_sl_con_tipo(cfg)

        col_delta_num, col_delta_tipo = st.columns([3, 1])
        with col_delta_num:
            delta_sl_valor = st.number_input(
                "Delta de Seguridad SL",
                min_value=0.0,
                max_value=10000.0,
                step=0.05 if st.session_state.get("tipo_delta_sl", "%") == "%" else 0.10,
                format="%.2f",
                key="delta_sl_valor",
                help="Margen extra sumado a la distancia base del Stop Loss, en porcentaje (%) o monto fijo ($).",
            )
        with col_delta_tipo:
            tipo_delta_sl = st.selectbox(
                "Tipo",
                options=["%", "$"],
                key="tipo_delta_sl",
                label_visibility="visible",
            )

        delta_sl_pct = float(delta_sl_valor) if str(tipo_delta_sl) == "%" else 0.0

        _sincronizar_memoria_sl(
            cfg=cfg,
            metodo_sl=metodo_sl,
            mult_atr_sl=float(mult_atr_sl),
            piso_sl_pct=float(piso_sl_pct),
            tipo_piso_sl=str(tipo_piso_sl),
            sl_pct_fijo=float(sl_pct_fijo),
            lookback_estructura_sl=int(lookback_estructura_sl),
            mult_rango_sl=float(mult_rango_sl),
            delta_sl_valor=float(delta_sl_valor),
            tipo_delta_sl=str(tipo_delta_sl),
        )

    return {
        "capital": capital,
        "riesgo_pct": riesgo_pct,
        "ratio_rr": ratio_rr,
        "metodo_sl": metodo_sl,
        "mult_atr_sl": float(mult_atr_sl),
        "piso_sl_pct": float(piso_sl_pct),
        "piso_sl_valor": float(piso_sl_pct),
        "tipo_piso_sl": str(tipo_piso_sl),
        "sl_pct_fijo": float(sl_pct_fijo),
        "lookback_estructura_sl": int(lookback_estructura_sl),
        "mult_rango_sl": float(mult_rango_sl),
        "delta_sl_valor": float(delta_sl_valor),
        "tipo_delta_sl": str(tipo_delta_sl),
        "delta_sl_pct": float(delta_sl_pct),
    }


def _sincronizar_escena_macro() -> None:
    escena = st.session_state.get("macro_escena_select", "Día normal")
    if escena in ESCENAS_MACRO and escena != "Personalizado":
        modo, sesgo, bloqueo = ESCENAS_MACRO[escena]
        st.session_state["macro_modo_select"] = modo
        st.session_state["macro_sesgo_select"] = sesgo
        st.session_state["macro_bloqueo_chk"] = bloqueo
        if escena == "Día normal":
            st.session_state["macro_pausa_chk"] = False


def _marcar_escena_personalizada() -> None:
    modo = st.session_state.get("macro_modo_select", "NORMAL")
    sesgo = st.session_state.get("macro_sesgo_select", "NEUTRAL")
    bloqueo = bool(st.session_state.get("macro_bloqueo_chk", False))
    pausa = bool(st.session_state.get("macro_pausa_chk", False))

    if modo == "NORMAL" and sesgo == "NEUTRAL" and not bloqueo and not pausa:
        st.session_state["macro_escena_select"] = "Día normal"
    elif modo == "RIESGO_ON" and sesgo == "ALCISTA" and not bloqueo:
        st.session_state["macro_escena_select"] = "Mercado alcista (a favor de compras)"
    elif modo == "RIESGO_OFF" and sesgo == "BAJISTA" and not bloqueo:
        st.session_state["macro_escena_select"] = "Mercado defensivo / cautela"
    elif modo == "EVENTO_PROXIMO" and bloqueo:
        st.session_state["macro_escena_select"] = "Pausa por noticia / dato"
    else:
        st.session_state["macro_escena_select"] = "Personalizado"


def render_contexto_macro(cfg: dict) -> dict:
    with st.sidebar.expander("🌐 Contexto Macro y Eventos", expanded=False):
        escena_inicial = escena_desde_cfg(cfg)
        if "macro_escena_select" not in st.session_state:
            st.session_state["macro_escena_select"] = escena_inicial

        modo_init = str(cfg.get("modo_macro", "NORMAL")).upper()
        if modo_init not in ("NORMAL", "RIESGO_ON", "RIESGO_OFF", "EVENTO_PROXIMO"):
            modo_init = "NORMAL"
        if "macro_modo_select" not in st.session_state:
            st.session_state["macro_modo_select"] = modo_init

        sesgo_init = str(cfg.get("sesgo_macro", "NEUTRAL")).upper()
        if sesgo_init not in ("NEUTRAL", "ALCISTA", "BAJISTA"):
            sesgo_init = "NEUTRAL"
        if "macro_sesgo_select" not in st.session_state:
            st.session_state["macro_sesgo_select"] = sesgo_init

        if "macro_pausa_chk" not in st.session_state:
            st.session_state["macro_pausa_chk"] = bool(
                cfg.get("pausa_inmediata_noticia", False)
            )
        if "macro_bloqueo_chk" not in st.session_state:
            st.session_state["macro_bloqueo_chk"] = bool(
                cfg.get("bloquear_evento_macro", False)
            )

        st.selectbox(
            "Escena del mercado (rápida)",
            options=list(ESCENAS_MACRO.keys()),
            key="macro_escena_select",
            on_change=_sincronizar_escena_macro,
            help="Elige una situación habitual o 'Personalizado' para ajustar cada campo.",
        )

        modo_macro = st.selectbox(
            "Entorno del día",
            options=["NORMAL", "RIESGO_ON", "RIESGO_OFF", "EVENTO_PROXIMO"],
            key="macro_modo_select",
            on_change=_marcar_escena_personalizada,
            help="NORMAL: sin ajuste extra | RIESGO_ON/OFF: apetito de riesgo del mercado | EVENTO_PROXIMO: cerca de un dato o noticia.",
        )
        sesgo_macro = st.selectbox(
            "Dirección macro preferida",
            options=["NEUTRAL", "ALCISTA", "BAJISTA"],
            key="macro_sesgo_select",
            on_change=_marcar_escena_personalizada,
            help="Favorece compras (ALCISTA), ventas (BAJISTA) o sin preferencia (NEUTRAL).",
        )

        st.markdown("**Aviso rápido de noticia**")
        pausa_inmediata_noticia = st.checkbox(
            "Pausar señales ahora por noticia",
            key="macro_pausa_chk",
            on_change=_marcar_escena_personalizada,
            help="Actívalo si sale una noticia repentina y quieres frenar señales al instante.",
        )
        alcance_pausa_noticia = st.selectbox(
            "¿A quién afecta esta pausa?",
            options=["Todos los activos", "Solo activos indicados"],
            index=0
            if cfg.get("alcance_pausa_noticia", "Todos los activos") == "Todos los activos"
            else 1,
            help="Elige si frena todo el panel o solo los tickers que escribas abajo.",
        )
        tickers_pausa_noticia = st.text_input(
            "Activos pausados por noticia",
            value=str(cfg.get("tickers_pausa_noticia", "")),
            placeholder="Ej: SPY, QQQ, NVDA, AAPL",
            help="Escribe los símbolos separados por coma (se usa si eliges 'Solo activos indicados').",
        )

        st.markdown("**Horario de datos y noticias programadas**")
        bloquear_evento_macro = st.checkbox(
            "Pausar señales cerca de eventos programados",
            key="macro_bloqueo_chk",
            on_change=_marcar_escena_personalizada,
        )
        ventana_macro_min = st.slider(
            "Minutos antes y después del evento",
            min_value=5,
            max_value=60,
            value=int(cfg.get("ventana_macro_min", 15)),
            step=5,
        )
        mult_evento_macro = st.slider(
            "Fuerza de señal durante evento (0.2 = muy cauteloso, 1.0 = normal)",
            min_value=0.20,
            max_value=1.00,
            value=float(cfg.get("mult_evento_macro", 0.65)),
            step=0.05,
        )

        st.caption(f"Hora actual de referencia (NY): {ahora_ny_str()}")
        df_eventos_init = normalizar_df_eventos(cfg.get("eventos_macro"))
        eventos_editados = st.data_editor(
            df_eventos_init,
            num_rows="dynamic",
            width="stretch",
            hide_index=True,
            column_config={
                "hora_ny": st.column_config.TextColumn("Hora NY", width="small"),
                "evento": st.column_config.TextColumn("Evento", width="medium"),
                "impacto": st.column_config.SelectboxColumn(
                    "Impacto",
                    options=["ALTO", "MEDIO", "BAJO"],
                    width="small",
                ),
                "activos": st.column_config.TextColumn(
                    "Activos",
                    help="Usa TODOS o tickers separados por coma (ej: SPY, QQQ, AAPL).",
                    width="medium",
                ),
                "todo_el_dia": st.column_config.CheckboxColumn("Todo el día", width="small"),
                "activo": st.column_config.CheckboxColumn("Activa", width="small"),
            },
            key="editor_eventos_macro_df",
        )
        eventos_limpios_df = normalizar_df_eventos(eventos_editados)
        eventos_macro_lista = eventos_limpios_df.to_dict(orient="records")
        activas_cnt = int(eventos_limpios_df["activo"].sum()) if not eventos_limpios_df.empty else 0
        todo_dia_cnt = (
            int((eventos_limpios_df["activo"] & eventos_limpios_df["todo_el_dia"]).sum())
            if not eventos_limpios_df.empty
            else 0
        )
        st.caption(
            f"Activas: {activas_cnt} (todo el día: {todo_dia_cnt}). Guarda con 💾 Guardar."
        )

        st.caption(
            "Vuelve a 'Día normal' y desactiva pausa inmediata y bloqueo de evento."
        )
        st.button(
            "🔄 Restablecer Normal",
            use_container_width=True,
            key="btn_reset_macro_normal",
            on_click=restablecer_estado_macro_normal,
        )

    return {
        "escena_macro": st.session_state.get("macro_escena_select", escena_inicial),
        "modo_macro": modo_macro,
        "sesgo_macro": sesgo_macro,
        "pausa_inmediata_noticia": pausa_inmediata_noticia,
        "alcance_pausa_noticia": alcance_pausa_noticia,
        "tickers_pausa_noticia": tickers_pausa_noticia,
        "bloquear_evento_macro": bloquear_evento_macro,
        "ventana_macro_min": ventana_macro_min,
        "mult_evento_macro": mult_evento_macro,
        "eventos_macro": eventos_macro_lista,
    }


def render_ajustes_avanzados(cfg: dict, activos_disponibles: list[str] | None = None) -> dict:
    with st.sidebar.expander("🔧 Ajustes Avanzados", expanded=False):
        filtro_filas_info = render_controles_filtro_filas_tablas(
            activos_disponibles=activos_disponibles or [],
            cfg=cfg,
        )
        filtro_estados_info = render_controles_filtro_estados_heatmaps(cfg=cfg)

        st.divider()

        usar_umbral_personalizado = st.checkbox(
            "Personalizar umbral de confluencia",
            value=bool(cfg.get("usar_umbral_personalizado", False)),
            key="chk_umbral_confluencia",
            help="Si está desactivado, el slider conserva su posición visual pero el cálculo usa internamente 7.0.",
        )
        _asegurar_estado_slider(
            "slider_umbral_confluencia",
            float(cfg.get("umbral_veredicto", UMBRAL_CONFLUENCIA_DEFAULT)),
        )

        valor_slider_umbral = st.slider(
            "Umbral confluencia para Señal (±)",
            min_value=2.0,
            max_value=10.0,
            step=0.25,
            disabled=not usar_umbral_personalizado,
            key="slider_umbral_confluencia",
        )
        umbral_veredicto = (
            float(valor_slider_umbral)
            if usar_umbral_personalizado
            else UMBRAL_CONFLUENCIA_DEFAULT
        )

        filtros_combustible_activos = st.checkbox(
            "Activar filtros de combustible y ruptura",
            value=bool(cfg.get("filtros_combustible_activos", False)),
            key="chk_filtros_combustible",
            help="Si está desactivado, no bloquea señales por RVOL o rango ORB mínimos.",
        )
        _asegurar_estado_slider("slider_rvol_min_senal", float(cfg.get("rvol_min_senal", 0.5)))
        rvol_min_senal = st.slider(
            "RVOL Mínimo para Señal",
            min_value=0.5,
            max_value=3.0,
            step=0.05,
            disabled=not filtros_combustible_activos,
            key="slider_rvol_min_senal",
        )
        _asegurar_estado_slider("slider_rvol_min_ruptura", float(cfg.get("rvol_min_ruptura", 0.8)))
        rvol_min_ruptura = st.slider(
            "RVOL Mínimo para Ruptura",
            min_value=0.8,
            max_value=4.0,
            step=0.1,
            disabled=not filtros_combustible_activos,
            key="slider_rvol_min_ruptura",
        )
        _asegurar_estado_slider("slider_rango_orb_min", float(cfg.get("rango_orb_min_pct", 0.05)))
        rango_orb_min_pct = st.slider(
            "Rango ORB Mínimo (%)",
            min_value=0.05,
            max_value=1.5,
            step=0.05,
            disabled=not filtros_combustible_activos,
            key="slider_rango_orb_min",
        )

        exigir_alineacion_mtf = st.checkbox(
            "Exigir alineación MTF en señales",
            value=bool(cfg.get("exigir_alineacion_mtf", False)),
            key="chk_exigir_mtf",
        )

        marcos_cfg = cfg.get("marcos_consenso_mtf", ["5m", "15m", "1h", "4h", "1D", "1W"])
        todos_marcos_mtf = ["5m", "15m", "1h", "4h", "1D", "1W"]
        for m in todos_marcos_mtf:
            chk_key = f"mtf_chk_{m}"
            if chk_key not in st.session_state:
                st.session_state[chk_key] = m in marcos_cfg

        st.caption("Marcos para el consenso:")
        c1, c2, c3 = st.columns(3)
        m_5m = c1.checkbox("5m", disabled=not exigir_alineacion_mtf, key="mtf_chk_5m")
        m_15m = c2.checkbox("15m", disabled=not exigir_alineacion_mtf, key="mtf_chk_15m")
        m_1h = c3.checkbox("1h", disabled=not exigir_alineacion_mtf, key="mtf_chk_1h")

        c4, c5, c6 = st.columns(3)
        m_4h = c4.checkbox("4h", disabled=not exigir_alineacion_mtf, key="mtf_chk_4h")
        m_1d = c5.checkbox("1D", disabled=not exigir_alineacion_mtf, key="mtf_chk_1D")
        m_1w = c6.checkbox("1W", disabled=not exigir_alineacion_mtf, key="mtf_chk_1W")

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
                key="mtf_regla_consenso_radio",
            )
            == "100% alineados"
        )

        st.markdown("**Ponderación de Confluencia (Score Total)**")
        ponderacion_personalizada_activa = st.checkbox(
            "Activar ponderación personalizada de Estrategias / Indicadores / Flujo",
            value=bool(cfg.get("ponderacion_personalizada_activa", False)),
            key="chk_ponderacion_score",
            help="Si está desactivado, se usa la ponderación estándar del sistema (50% Estrategias, 30% Indicadores, 20% Flujo).",
        )
        _asegurar_estado_slider("slider_peso_est", float(cfg.get("peso_estrategias", 0.50)))
        peso_estrategias = st.slider(
            "Peso Estrategias",
            min_value=0.0,
            max_value=1.0,
            step=0.05,
            disabled=not ponderacion_personalizada_activa,
            key="slider_peso_est",
        )
        _asegurar_estado_slider("slider_peso_ind", float(cfg.get("peso_indicadores", 0.30)))
        peso_indicadores = st.slider(
            "Peso Indicadores",
            min_value=0.0,
            max_value=1.0,
            step=0.05,
            disabled=not ponderacion_personalizada_activa,
            key="slider_peso_ind",
        )
        _asegurar_estado_slider("slider_peso_flujo", float(cfg.get("peso_flujo", 0.20)))
        peso_flujo = st.slider(
            "Peso Flujo Institucional",
            min_value=0.0,
            max_value=1.0,
            step=0.05,
            disabled=not ponderacion_personalizada_activa,
            key="slider_peso_flujo",
        )
        suma_pesos = peso_estrategias + peso_indicadores + peso_flujo
        if ponderacion_personalizada_activa:
            if abs(suma_pesos - 1.0) > 1e-6:
                st.caption(
                    f"Suma actual de pesos: {suma_pesos:.2f} (se normalizarán automáticamente a 1.00)."
                )
            else:
                st.caption("Suma actual de pesos: 1.00 ✅")

        st.markdown("**Búsqueda direccional en 1D**")
        busqueda_direccional_1d = st.checkbox(
            "Búsqueda direccional en 1D",
            value=bool(cfg.get("busqueda_direccional_1d", False)),
            key="busqueda_direccional_1d_cb",
            help="Filtra las señales para operar solo a favor de la dirección clara de la vela diaria (1D).",
        )
        modo_busqueda_1d = st.radio(
            "Dirección permitida en 1D",
            options=["Solo compras", "Solo ventas"],
            index=0 if cfg.get("modo_busqueda_1d", "Solo compras") == "Solo compras" else 1,
            disabled=not busqueda_direccional_1d,
            key="modo_busqueda_1d_radio",
            horizontal=True,
        )

    return {
        **filtro_filas_info,
        **filtro_estados_info,
        "usar_umbral_personalizado": usar_umbral_personalizado,
        "umbral_veredicto": umbral_veredicto,
        "filtros_combustible_activos": filtros_combustible_activos,
        "rvol_min_senal": rvol_min_senal,
        "rvol_min_ruptura": rvol_min_ruptura,
        "rango_orb_min_pct": rango_orb_min_pct,
        "exigir_alineacion_mtf": exigir_alineacion_mtf,
        "marcos_consenso_mtf": marcos_consenso_mtf,
        "consenso_mtf_estricto": consenso_mtf_estricto,
        "ponderacion_personalizada_activa": ponderacion_personalizada_activa,
        "peso_estrategias": peso_estrategias,
        "peso_indicadores": peso_indicadores,
        "peso_flujo": peso_flujo,
        "busqueda_direccional_1d": busqueda_direccional_1d,
        "modo_busqueda_1d": modo_busqueda_1d,
    }