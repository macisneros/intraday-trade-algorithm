import numpy as np
import streamlit as st

import config
from ui.ticker_cache import precargar_campo_cache, render_boton_cargar_cache
from positions_manager import PositionManager
from stop_loss_calculator import METODOS_SL_VALIDOS, normalizar_metodo_sl
from ui.sidebar_helpers import (
    ALIAS_ESCENAS_MACRO,
    ESCENAS_MACRO,
    ETIQUETAS_MODO_MACRO,
    ETIQUETAS_SESGO_MACRO,
    ahora_ny_str,
    escena_desde_cfg,
    expander_persistente,
    normalizar_df_eventos,
    normalizar_subconjuntos_hm,
    restablecer_estado_macro_normal,
)

METODOS_SL_DISPONIBLES = list(METODOS_SL_VALIDOS)
UMBRAL_CONFLUENCIA_DEFAULT = 7.0
_SIDEBAR_RIESGO_REV = 4


def _normalizar_ratio_rr(raw_rr, default: float = 2.0) -> float:
    """Ajusta Ratio R:R a incrementos de 0.5 dentro del rango [0.5, 10.0]."""
    try:
        val = float(raw_rr)
    except (TypeError, ValueError):
        val = float(default)
    if np.isnan(val) or np.isinf(val):
        val = float(default)
    val = float(np.clip(val, 0.5, 10.0))
    return round(round(val * 2.0) / 2.0, 1)


def _normalizar_riesgo_pct_ui(raw_riesgo, permitir_decimal: bool = True) -> float:
    """Convierte riesgo_pct a escala UI en porcentaje [0.1, 15.0] sin multiplicar 0.1% por 100."""
    try:
        val = float(raw_riesgo)
    except (TypeError, ValueError):
        val = 0.5
    if np.isnan(val) or np.isinf(val):
        val = 0.5
    valor_pct = (val * 100.0) if (permitir_decimal and val < 0.1) else val
    return round(float(np.clip(valor_pct, 0.1, 15.0)), 2)


def _asegurar_estado_slider(key: str, default_val: float) -> None:
    if key not in st.session_state:
        st.session_state[key] = default_val


def _render_piso_sl_con_tipo(cfg: dict, disabled: bool = False) -> tuple[float, str]:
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
    etiqueta_piso = (
        "Piso Mínimo SL ($)"
        if st.session_state.get("tipo_piso_sl", "%") == "$"
        else "Piso Mínimo SL (%)"
    )
    with col_piso_num:
        piso_valor = float(
            st.number_input(
                etiqueta_piso,
                min_value=0.0,
                max_value=10000.0,
                step=0.05 if st.session_state.get("tipo_piso_sl", "%") == "%" else 0.10,
                format="%.2f",
                key="piso_sl_pct_input",
                disabled=disabled,
                help="Piso mínimo aplicado a la distancia del Stop Loss en porcentaje (%) o monto fijo ($).",
            )
        )
    with col_piso_tipo:
        tipo_piso = str(
            st.selectbox(
                "Tipo",
                options=["%", "$"],
                key="tipo_piso_sl",
                disabled=disabled,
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
    with expander_persistente(
        "💼 Gestión de Riesgo", key="exp_sb_riesgo", short_id="rsk", sidebar=True
    ):
        if "chk_gestion_riesgo_activa" not in st.session_state:
            st.session_state["chk_gestion_riesgo_activa"] = bool(
                cfg.get("gestion_riesgo_activa", True)
            )
        gestion_riesgo_activa = bool(
            st.checkbox(
                "Activar gestión de riesgo",
                key="chk_gestion_riesgo_activa",
                help=(
                    "Si está desactivado, la plataforma funciona solo para análisis técnico: "
                    "no calcula Acciones/Inversión/SL/TP, no cancela señales por capital y deshabilita su vista."
                ),
            )
        )
        deshab = not gestion_riesgo_activa
        cfg["gestion_riesgo_activa"] = gestion_riesgo_activa

        if "num_capital_cuenta" not in st.session_state:
            st.session_state["num_capital_cuenta"] = float(cfg.get("capital", 25000.0))
        capital = st.number_input(
            "Capital de Cuenta ($)",
            min_value=500.0,
            max_value=5_000_000.0,
            step=500.0,
            disabled=deshab,
            key="num_capital_cuenta",
        )

        if "slider_riesgo_pct" not in st.session_state:
            st.session_state["slider_riesgo_pct"] = _normalizar_riesgo_pct_ui(
                cfg.get("riesgo_pct", 0.5),
                permitir_decimal=True,
            )
        else:
            st.session_state["slider_riesgo_pct"] = _normalizar_riesgo_pct_ui(
                st.session_state["slider_riesgo_pct"],
                permitir_decimal=False,
            )

        riesgo_pct_ui = st.slider(
            "Riesgo Máximo por Operación (%)",
            min_value=0.1,
            max_value=15.0,
            step=0.1,
            disabled=deshab,
            key="slider_riesgo_pct",
        )
        riesgo_pct = float(riesgo_pct_ui) / 100.0
        if gestion_riesgo_activa and riesgo_pct_ui > 2.0:
            st.warning(
                "⚠️ Arriesgar más de 2% por operación puede reducir rápido tu cuenta en una racha negativa."
            )

        cfg["capital"] = float(capital)
        cfg["riesgo_pct"] = float(riesgo_pct_ui)

        if "num_ratio_rr" not in st.session_state:
            st.session_state["num_ratio_rr"] = _normalizar_ratio_rr(cfg.get("ratio_rr", 2.0))
        else:
            st.session_state["num_ratio_rr"] = _normalizar_ratio_rr(st.session_state["num_ratio_rr"])
        ratio_rr = st.number_input(
            "Ratio Riesgo / Beneficio (R:R)",
            min_value=0.5,
            max_value=10.0,
            step=0.5,
            format="%.1f",
            disabled=deshab,
            key="num_ratio_rr",
            help="Define el objetivo en múltiplos de R (de 0.5 a 10.0 en pasos de 0.5). También determina el objetivo +R de la Probabilidad de Éxito.",
        )
        cfg["ratio_rr"] = float(ratio_rr)

        if "slider_exposicion_max_pct" not in st.session_state:
            exp_init = float(
                st.session_state.get(
                    "mem_exposicion_max_pct",
                    cfg.get("exposicion_max_pct", 50.0),
                )
            )
            st.session_state["slider_exposicion_max_pct"] = float(
                np.clip(exp_init, 10.0, 100.0)
            )
        else:
            try:
                st.session_state["slider_exposicion_max_pct"] = float(
                    np.clip(
                        float(st.session_state["slider_exposicion_max_pct"]),
                        10.0,
                        100.0,
                    )
                )
            except (TypeError, ValueError):
                st.session_state["slider_exposicion_max_pct"] = 50.0

        exposicion_max_pct = float(
            st.slider(
                "Exposición Máx. por Operación (%)",
                min_value=10.0,
                max_value=100.0,
                step=5.0,
                disabled=deshab,
                key="slider_exposicion_max_pct",
                help=(
                    "Porcentaje máximo de tu efectivo que puedes invertir en una sola operación (10% a 100%)."
                ),
            )
        )
        st.session_state["mem_exposicion_max_pct"] = exposicion_max_pct
        cfg["exposicion_max_pct"] = exposicion_max_pct
        st.session_state["cfg_inicial"] = cfg

        if gestion_riesgo_activa:
            riesgo_usd_est = float(capital) * float(riesgo_pct)
            objetivo_usd_est = riesgo_usd_est * float(ratio_rr)
            tope_inv_usd = float(capital) * (float(exposicion_max_pct) / 100.0)
            st.caption(
                f"Riesgo: **\\${riesgo_usd_est:,.2f}** · "
                f"Objetivo ({float(ratio_rr):.1f}x): **\\${objetivo_usd_est:,.2f}** · "
                f"Tope/op: **\\${tope_inv_usd:,.0f}**"
            )
            cap_live = PositionManager.calcular_capital_disponible(
                PositionManager.cargar_posiciones(),
                capital_cuenta=float(capital),
            )
            cap_disp_live = float(cap_live["capital_disponible"])
            cap_inv_live = float(cap_live["capital_invertido"])
            n_ab_live = int(cap_live["n_abiertas"])
            st.caption(
                f"💰 Disponible: **\\${cap_disp_live:,.2f}** ({cap_live['pct_disponible']:.1f}%) · "
                f"Invertido: **\\${cap_inv_live:,.2f}** ({n_ab_live} pos.)"
            )
            st.progress(min(1.0, max(0.0, float(cap_live["pct_invertido"]) / 100.0)))
            if float(cap_live["deficit_capital"]) > 0.01:
                st.error(
                    f"🚨 Capital invertido (\\${cap_inv_live:,.2f}) supera tu Capital de Cuenta "
                    f"(\\${float(capital):,.2f}) por \\${float(cap_live['deficit_capital']):,.2f}."
                )
            elif cap_disp_live <= 0.01 and n_ab_live > 0:
                st.warning("⛔ Sin capital disponible para abrir nuevas operaciones.")
            elif cap_disp_live < tope_inv_usd:
                st.caption(
                    f"Tope efectivo próxima op.: **\\${cap_disp_live:,.2f}** (limitado por disponible)"
                )
            if riesgo_pct_ui >= exposicion_max_pct:
                st.warning(
                    "⚠️ Tu riesgo máximo es mayor o igual que tu exposición máxima por operación; "
                    "el tamaño de la posición quedará limitado por el tope de inversión."
                )
        else:
            st.caption("⏸️ Gestión de riesgo desactivada (solo análisis técnico).")

        if "chk_acciones_fraccionadas" not in st.session_state:
            st.session_state["chk_acciones_fraccionadas"] = bool(
                st.session_state.get(
                    "mem_acciones_fraccionadas",
                    cfg.get("permitir_fraccionadas", False),
                )
            )
        permitir_fraccionadas = bool(
            st.checkbox(
                "Permitir acciones fraccionadas",
                disabled=deshab,
                key="chk_acciones_fraccionadas",
                help=(
                    "Calcula cantidades decimales de acciones (2 decimales si ≥ 1 acción, 4 si < 1) "
                    "para aprovechar al máximo tu riesgo o tope de inversión."
                ),
            )
        )
        st.session_state["mem_acciones_fraccionadas"] = permitir_fraccionadas
        cfg["permitir_fraccionadas"] = permitir_fraccionadas
        st.session_state["cfg_inicial"] = cfg

        st.divider()

        metodo_init = normalizar_metodo_sl(
            st.session_state.get("mem_metodo_sl", cfg.get("metodo_sl", "ATR + Piso mínimo"))
        )
        if "metodo_sl_select" not in st.session_state:
            st.session_state["metodo_sl_select"] = metodo_init
        else:
            st.session_state["metodo_sl_select"] = normalizar_metodo_sl(
                st.session_state["metodo_sl_select"]
            )

        metodo_sl = st.selectbox(
            "Método de Stop Loss",
            options=METODOS_SL_DISPONIBLES,
            disabled=deshab,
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
        if "slider_lookback_estructura_sl" not in st.session_state:
            st.session_state["slider_lookback_estructura_sl"] = int(
                np.clip(
                    int(
                        round(
                            float(
                                st.session_state.get(
                                    "mem_lookback_estructura_sl",
                                    cfg.get("lookback_estructura_sl", 20),
                                )
                            )
                        )
                    ),
                    5,
                    100,
                )
            )
        else:
            try:
                st.session_state["slider_lookback_estructura_sl"] = int(
                    np.clip(
                        int(round(float(st.session_state["slider_lookback_estructura_sl"]))),
                        5,
                        100,
                    )
                )
            except (TypeError, ValueError):
                st.session_state["slider_lookback_estructura_sl"] = 20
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

        if metodo_sl == "ATR + Piso mínimo":
            mult_atr_sl = st.slider(
                "Multiplicador ATR (SL)",
                min_value=0.25,
                max_value=6.00,
                step=0.05,
                disabled=deshab,
                key="slider_mult_atr_sl",
            )
            piso_sl_pct, tipo_piso_sl = _render_piso_sl_con_tipo(cfg, disabled=deshab)
        elif metodo_sl == "Porcentaje fijo del precio":
            sl_pct_fijo = st.slider(
                "Distancia Fija SL (%)",
                min_value=0.05,
                max_value=10.00,
                step=0.05,
                disabled=deshab,
                key="slider_sl_pct_fijo",
            )
        elif metodo_sl in ("Estructura reciente", "Rango de velas / canal"):
            lookback_val = st.slider(
                "Velas de Referencia (Lookback)",
                min_value=5,
                max_value=100,
                step=1,
                disabled=deshab,
                key="slider_lookback_estructura_sl",
            )
            lookback_estructura_sl = int(round(float(lookback_val)))
            if metodo_sl == "Rango de velas / canal":
                mult_rango_sl = st.slider(
                    "Multiplicador de Rango",
                    min_value=0.25,
                    max_value=4.00,
                    step=0.05,
                    disabled=deshab,
                    key="slider_mult_rango_sl",
                )
            piso_sl_pct, tipo_piso_sl = _render_piso_sl_con_tipo(cfg, disabled=deshab)
        elif metodo_sl == "Rango ORB":
            mult_rango_sl = st.slider(
                "Multiplicador Rango ORB",
                min_value=0.25,
                max_value=4.00,
                step=0.05,
                disabled=deshab,
                key="slider_mult_rango_sl",
            )
            piso_sl_pct, tipo_piso_sl = _render_piso_sl_con_tipo(cfg, disabled=deshab)
        elif metodo_sl == "Bandas de volatilidad":
            piso_sl_pct, tipo_piso_sl = _render_piso_sl_con_tipo(cfg, disabled=deshab)

        col_delta_num, col_delta_tipo = st.columns([3, 1])
        with col_delta_num:
            delta_sl_valor = st.number_input(
                "Delta de Seguridad SL",
                min_value=0.0,
                max_value=10000.0,
                step=0.05 if st.session_state.get("tipo_delta_sl", "%") == "%" else 0.10,
                format="%.2f",
                disabled=deshab,
                key="delta_sl_valor",
                help="Margen extra sumado a la distancia base del Stop Loss, en porcentaje (%) o monto fijo ($).",
            )
        with col_delta_tipo:
            tipo_delta_sl = st.selectbox(
                "Tipo",
                options=["%", "$"],
                disabled=deshab,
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

        st.divider()
        st.markdown("**🛑 Límite de Pérdida Diaria**")
        if "chk_limite_perdida_diaria" not in st.session_state:
            st.session_state["chk_limite_perdida_diaria"] = bool(
                cfg.get("limite_perdida_diaria_activo", False)
            )
        limite_diario_activo = bool(
            st.checkbox(
                "Activar freno de pérdida diaria",
                key="chk_limite_perdida_diaria",
                disabled=deshab,
                help=(
                    "Muestra un aviso global y exige confirmación obligatoria antes de registrar "
                    "nuevas posiciones si alcanzas tu tope de pérdida diaria o racha de pérdidas hoy."
                ),
            )
        )
        deshab_lim = deshab or not limite_diario_activo
        if "sel_limite_perdida_diaria_tipo" not in st.session_state:
            t_lim_init = str(cfg.get("limite_perdida_diaria_tipo", "%"))
            st.session_state["sel_limite_perdida_diaria_tipo"] = (
                t_lim_init if t_lim_init in ("%", "$") else "%"
            )
        if "num_limite_perdida_diaria_valor" not in st.session_state:
            st.session_state["num_limite_perdida_diaria_valor"] = max(
                0.1, float(cfg.get("limite_perdida_diaria_valor", 2.0))
            )
        if "num_limite_perdidas_seguidas" not in st.session_state:
            st.session_state["num_limite_perdidas_seguidas"] = max(
                0, int(cfg.get("limite_perdidas_seguidas", 0))
            )
        if "chk_limite_perdida_incluir_flotante" not in st.session_state:
            st.session_state["chk_limite_perdida_incluir_flotante"] = bool(
                cfg.get("limite_perdida_incluir_flotante", True)
            )

        col_lim_val, col_lim_tipo = st.columns([3, 1])
        with col_lim_val:
            lim_valor = float(
                st.number_input(
                    "Tope diario de pérdida",
                    min_value=0.1,
                    max_value=1_000_000.0,
                    step=0.5 if st.session_state.get("sel_limite_perdida_diaria_tipo", "%") == "%" else 50.0,
                    format="%.2f",
                    disabled=deshab_lim,
                    key="num_limite_perdida_diaria_valor",
                )
            )
        with col_lim_tipo:
            lim_tipo = str(
                st.selectbox(
                    "Unidad",
                    options=["%", "$"],
                    disabled=deshab_lim,
                    key="sel_limite_perdida_diaria_tipo",
                )
            )
        lim_seguidas = int(
            st.number_input(
                "Máx. pérdidas seguidas hoy (0 = sin tope)",
                min_value=0,
                max_value=20,
                step=1,
                disabled=deshab_lim,
                key="num_limite_perdidas_seguidas",
                help="Si encadenas este número de operaciones perdedoras en el día NY, activa el freno.",
            )
        )
        lim_flotante = bool(
            st.checkbox(
                "Incluir PnL flotante de posiciones abiertas",
                disabled=deshab_lim,
                key="chk_limite_perdida_incluir_flotante",
                help="Si está marcado, suma tu pérdida no realizada actual a las pérdidas cerradas de hoy.",
            )
        )
        if not deshab_lim:
            lim_usd_prev = lim_valor if lim_tipo == "$" else float(capital) * (lim_valor / 100.0)
            st.caption(f"Freno diario efectivo: **\\${lim_usd_prev:,.2f}**")

        cfg["limite_perdida_diaria_activo"] = limite_diario_activo
        cfg["limite_perdida_diaria_tipo"] = lim_tipo
        cfg["limite_perdida_diaria_valor"] = lim_valor
        cfg["limite_perdidas_seguidas"] = lim_seguidas
        cfg["limite_perdida_incluir_flotante"] = lim_flotante

    return {
        "gestion_riesgo_activa": gestion_riesgo_activa,
        "capital": capital,
        "riesgo_pct": riesgo_pct,
        "riesgo_pct_ui": float(riesgo_pct_ui),
        "ratio_rr": ratio_rr,
        "exposicion_max_pct": float(exposicion_max_pct),
        "permitir_fraccionadas": bool(permitir_fraccionadas),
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
        "limite_perdida_diaria_activo": limite_diario_activo,
        "limite_perdida_diaria_tipo": lim_tipo,
        "limite_perdida_diaria_valor": lim_valor,
        "limite_perdidas_seguidas": lim_seguidas,
        "limite_perdida_incluir_flotante": lim_flotante,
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


def render_contexto_macro(
    cfg: dict,
    activos_disponibles: list[str] | None = None,
) -> dict:
    with expander_persistente(
        "🌐 Contexto Macro y Eventos", key="exp_sb_macro", short_id="mac", sidebar=True
    ):
        if "chk_contexto_macro_activo" not in st.session_state:
            st.session_state["chk_contexto_macro_activo"] = bool(
                cfg.get("contexto_macro_activo", True)
            )
        contexto_macro_activo = bool(
            st.checkbox(
                "Activar contexto macro",
                key="chk_contexto_macro_activo",
                help=(
                    "Si está desactivado, el contexto macro y las pausas no modifican ningún puntaje "
                    "(multiplicador fijo en 1.00) y se deshabilita la vista Contexto."
                ),
            )
        )
        deshab_macro = not contexto_macro_activo
        cfg["contexto_macro_activo"] = contexto_macro_activo

        escena_inicial = escena_desde_cfg(cfg)
        if "macro_escena_select" not in st.session_state:
            st.session_state["macro_escena_select"] = escena_inicial
        else:
            esc_actual_raw = str(st.session_state["macro_escena_select"]).strip()
            esc_norm = ALIAS_ESCENAS_MACRO.get(esc_actual_raw, esc_actual_raw)
            st.session_state["macro_escena_select"] = (
                esc_norm if esc_norm in ESCENAS_MACRO else "Día normal"
            )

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

        escena_sel = st.selectbox(
            "Escena del mercado",
            options=list(ESCENAS_MACRO.keys()),
            key="macro_escena_select",
            disabled=deshab_macro,
            on_change=_sincronizar_escena_macro,
            help="Elige una situación habitual o 'Personalizado' para ajustar entorno y dirección manualmente.",
        )

        if escena_sel == "Personalizado":
            modo_macro = st.selectbox(
                "Entorno del día",
                options=["NORMAL", "RIESGO_ON", "RIESGO_OFF", "EVENTO_PROXIMO"],
                format_func=lambda v: ETIQUETAS_MODO_MACRO.get(v, v),
                key="macro_modo_select",
                disabled=deshab_macro,
                help="Normal: sin ajuste extra | Apetito de riesgo / Cautela: modula el peso macro | Evento próximo: cerca de un dato o noticia.",
            )
            sesgo_macro = st.selectbox(
                "Dirección macro preferida",
                options=["NEUTRAL", "ALCISTA", "BAJISTA"],
                format_func=lambda v: ETIQUETAS_SESGO_MACRO.get(v, v),
                key="macro_sesgo_select",
                disabled=deshab_macro,
                help="Favorece compras (Alcista), ventas (Bajista) o sin preferencia (Neutral).",
            )
        else:
            modo_esc, sesgo_esc, _ = ESCENAS_MACRO[escena_sel]
            modo_macro = str(modo_esc or "NORMAL")
            sesgo_macro = str(sesgo_esc or "NEUTRAL")
            st.session_state["macro_modo_select"] = modo_macro
            st.session_state["macro_sesgo_select"] = sesgo_macro

        if deshab_macro:
            st.caption("⏸️ Contexto macro desactivado (multiplicador fijo en 1.00).")

        st.markdown("**Aviso rápido de noticia**")
        pausa_inmediata_noticia = st.checkbox(
            "Pausar señales ahora por noticia",
            key="macro_pausa_chk",
            disabled=deshab_macro,
            help="Actívalo si sale una noticia repentina y quieres frenar señales al instante.",
        )
        if "macro_alcance_pausa_select" not in st.session_state:
            alc_init = str(cfg.get("alcance_pausa_noticia", "Todos los activos")).strip()
            st.session_state["macro_alcance_pausa_select"] = (
                alc_init
                if alc_init in ("Todos los activos", "Solo activos indicados")
                else "Todos los activos"
            )
        alcance_pausa_noticia = st.selectbox(
            "¿A quién afecta esta pausa?",
            options=["Todos los activos", "Solo activos indicados"],
            key="macro_alcance_pausa_select",
            disabled=deshab_macro or not pausa_inmediata_noticia,
            help="Elige si frena todo el panel o solo los tickers seleccionados.",
        )

        raw_tks_guardados = str(
            st.session_state.get(
                "mem_tickers_pausa_noticia", cfg.get("tickers_pausa_noticia", "")
            )
        ).strip()
        lista_tks_guardados = list(
            dict.fromkeys(
                t.strip().upper()
                for t in raw_tks_guardados.replace(";", ",").split(",")
                if t.strip()
            )
        )
        if pausa_inmediata_noticia and alcance_pausa_noticia == "Solo activos indicados":
            opciones_pausa = list(
                dict.fromkeys(
                    [str(t).strip().upper() for t in (activos_disponibles or []) if str(t).strip()]
                    + lista_tks_guardados
                )
            )
            if "macro_tickers_pausa_sel" not in st.session_state:
                st.session_state["macro_tickers_pausa_sel"] = list(lista_tks_guardados)
            else:
                st.session_state["macro_tickers_pausa_sel"] = [
                    t for t in st.session_state["macro_tickers_pausa_sel"] if t in opciones_pausa
                ]
            precargar_campo_cache(
                "macro_tickers_pausa_sel",
                opciones=opciones_pausa,
                disabled=deshab_macro,
            )
            cm_p1, cm_p2 = st.columns([3.4, 0.75], vertical_alignment="bottom")
            sel_pausa = cm_p1.multiselect(
                "Activos pausados por noticia",
                options=opciones_pausa,
                key="macro_tickers_pausa_sel",
                disabled=deshab_macro,
                placeholder="Selecciona uno o más tickers...",
            )
            render_boton_cargar_cache(
                cm_p2,
                key="btn_cache_load_macro_pausa",
                destino_widget_key="macro_tickers_pausa_sel",
                modo="multiselect",
                opciones=opciones_pausa,
                disabled=deshab_macro,
            )
            tickers_pausa_noticia = ", ".join(sel_pausa)
            st.session_state["mem_tickers_pausa_noticia"] = tickers_pausa_noticia
        else:
            tickers_pausa_noticia = raw_tks_guardados

        st.markdown("**Horario de datos y noticias programadas**")
        bloquear_evento_macro = st.checkbox(
            "Pausar señales cerca de eventos programados",
            key="macro_bloqueo_chk",
            disabled=deshab_macro,
        )

        hora_ref_txt = ahora_ny_str()
        if st.session_state.get("toggle_modo_replay") and st.session_state.get("replay_ts_iso"):
            try:
                import pandas as pd

                ts_rep = pd.Timestamp(st.session_state["replay_ts_iso"]).tz_convert("America/New_York")
                hora_ref_txt = f"{ts_rep.strftime('%Y-%m-%d %H:%M NY')} (Replay)"
            except Exception:
                pass
        st.caption(f"Hora de referencia (NY): {hora_ref_txt}")

        df_eventos_init = normalizar_df_eventos(cfg.get("eventos_macro"))
        eventos_editados = st.data_editor(
            df_eventos_init,
            num_rows="dynamic",
            width="stretch",
            hide_index=True,
            disabled=deshab_macro,
            column_order=["activo", "hora_ny", "evento", "impacto", "activos", "todo_el_dia"],
            column_config={
                "activo": st.column_config.CheckboxColumn("Activa", width="small"),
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
            },
            key=f"editor_eventos_macro_df_{int(st.session_state.get('_macro_eventos_editor_ver', 0))}",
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

        hay_eventos_o_modo = (activas_cnt > 0) or (modo_macro == "EVENTO_PROXIMO")
        hay_reduccion_activa = hay_eventos_o_modo or pausa_inmediata_noticia

        if "slider_ventana_macro_min" not in st.session_state:
            st.session_state["slider_ventana_macro_min"] = int(
                np.clip(int(cfg.get("ventana_macro_min", 15)), 5, 60)
            )
        ventana_macro_min = st.slider(
            "Minutos antes y después del evento",
            min_value=5,
            max_value=60,
            step=5,
            key="slider_ventana_macro_min",
            disabled=deshab_macro or not hay_eventos_o_modo,
        )
        if "slider_mult_evento_macro" not in st.session_state:
            st.session_state["slider_mult_evento_macro"] = float(
                np.clip(float(cfg.get("mult_evento_macro", 0.65)), 0.20, 1.20)
            )
        mult_evento_macro = st.slider(
            "Fuerza de señal durante evento",
            min_value=0.20,
            max_value=1.20,
            step=0.05,
            key="slider_mult_evento_macro",
            disabled=deshab_macro or not hay_reduccion_activa,
            help="0.20 = muy cauteloso, 1.00 = normal, 1.20 = refuerza la confluencia.",
        )

        st.button(
            "🔄 Restablecer Normal",
            use_container_width=True,
            key="btn_reset_macro_normal",
            disabled=deshab_macro,
            on_click=restablecer_estado_macro_normal,
            help="Vuelve a 'Día normal' y desactiva la pausa inmediata y el bloqueo de eventos.",
        )

    return {
        "contexto_macro_activo": contexto_macro_activo,
        "escena_macro": escena_sel,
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


def render_ajustes_avanzados(
    cfg: dict,
    activos_disponibles: list[str] | None = None,
    gestion_riesgo_activa: bool = True,
    marco_activo: str = "5m",
) -> dict:
    modo_hm_actual = str(
        st.session_state.get(
            "filtro_filas_modo",
            cfg.get("filtro_filas_modo", "Todos los activos"),
        )
    ).strip()
    esp_hm_actual = list(
        st.session_state.get(
            "filtro_filas_especificos",
            cfg.get("filtro_filas_especificos", []),
        )
        or []
    )
    subs_hm_actual = normalizar_subconjuntos_hm(
        st.session_state.get(
            "hm_subconjuntos_estados",
            cfg.get("hm_subconjuntos_estados", []),
        )
    )
    activo_hm_actual = bool(subs_hm_actual) if "hm_subconjuntos_estados" in st.session_state else bool(
        cfg.get("hm_filtro_estados_activo", False) and subs_hm_actual
    )
    filtro_filas_info = {
        "filtro_filas_modo": modo_hm_actual,
        "filtro_filas_especificos": esp_hm_actual,
        "filtro_filas": {"modo": modo_hm_actual, "tickers": esp_hm_actual},
    }
    filtro_estados_info = {
        "activo": activo_hm_actual,
        "hm_filtro_estados_activo": activo_hm_actual,
        "long_alcista": bool(st.session_state.get("hm_chk_long_alcista", cfg.get("hm_chk_long_alcista", True))),
        "neutral": bool(st.session_state.get("hm_chk_neutral", cfg.get("hm_chk_neutral", True))),
        "short_bajista": bool(st.session_state.get("hm_chk_short_bajista", cfg.get("hm_chk_short_bajista", True))),
        "subconjuntos": subs_hm_actual,
        "hm_subconjuntos_estados": subs_hm_actual,
        "hm_orden_metricas": str(
            st.session_state.get(
                "hm_orden_metricas",
                cfg.get("hm_orden_metricas", "Sin ordenamiento"),
            )
            or "Sin ordenamiento"
        ),
    }

    with expander_persistente(
        "🔧 Ajustes Avanzados", key="exp_sb_avanzados", short_id="adv", sidebar=True
    ):
        st.markdown("**Umbral de Confluencia**")
        if "chk_umbral_confluencia" not in st.session_state:
            st.session_state["chk_umbral_confluencia"] = bool(
                st.session_state.get(
                    "mem_chk_umbral_confluencia",
                    cfg.get(
                        "usar_umbral_personalizado",
                        cfg.get("umbral_confluencia_habilitado", False),
                    ),
                )
            )
        usar_umbral_personalizado = st.checkbox(
            "Personalizar umbral de confluencia",
            key="chk_umbral_confluencia",
            help="Si está desactivado, el slider conserva su posición visual pero el cálculo usa internamente 7.0.",
        )
        _umb_fallback = float(
            np.clip(
                float(
                    st.session_state.get(
                        "mem_umbral_veredicto",
                        cfg.get("umbral_veredicto", UMBRAL_CONFLUENCIA_DEFAULT),
                    )
                ),
                2.0,
                10.0,
            )
        )
        _asegurar_estado_slider(
            "slider_umbral_confluencia",
            _umb_fallback,
        )

        valor_slider_umbral = st.slider(
            "Umbral confluencia para Señal (±)",
            min_value=2.0,
            max_value=10.0,
            step=0.25,
            disabled=not usar_umbral_personalizado,
            key="slider_umbral_confluencia",
        )
        st.session_state["mem_chk_umbral_confluencia"] = bool(usar_umbral_personalizado)
        st.session_state["mem_umbral_veredicto"] = float(valor_slider_umbral)
        umbral_veredicto = (
            float(valor_slider_umbral)
            if usar_umbral_personalizado
            else UMBRAL_CONFLUENCIA_DEFAULT
        )
        if usar_umbral_personalizado:
            st.caption(f"Umbral activo: **±{umbral_veredicto:g}** (personalizado).")
        else:
            st.caption(
                f"Umbral activo: **±{UMBRAL_CONFLUENCIA_DEFAULT:g}** (estándar; slider desactivado)."
            )

        st.divider()

        st.markdown("**Combustible y Ruptura (RVOL / ORB)**")
        if "chk_filtros_combustible" not in st.session_state:
            st.session_state["chk_filtros_combustible"] = bool(
                cfg.get("filtros_combustible_activos", False)
            )
        filtros_combustible_activos = st.checkbox(
            "Activar filtros de combustible y ruptura",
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

        st.divider()

        st.markdown("**Mercado lateral y anti-chasing**")
        if "chk_filtro_anti_chasing" not in st.session_state:
            st.session_state["chk_filtro_anti_chasing"] = bool(
                cfg.get("filtro_anti_chasing", True)
            )
        if "chk_filtro_regimen_chop" not in st.session_state:
            st.session_state["chk_filtro_regimen_chop"] = bool(
                cfg.get("filtro_regimen_chop", True)
            )
        if "chk_chasing_chop_activo" not in st.session_state:
            st.session_state["chk_chasing_chop_activo"] = bool(
                cfg.get(
                    "chasing_chop_activo",
                    st.session_state["chk_filtro_anti_chasing"]
                    or st.session_state["chk_filtro_regimen_chop"],
                )
            )
        chasing_chop_activo = st.checkbox(
            "Activar mercado lateral y anti-chasing",
            key="chk_chasing_chop_activo",
            help="Habilita o deshabilita en bloque el bloqueo de rupturas en mercado lateral (CHOP) y el filtro anti-chasing (extensión VWAP).",
        )
        chop_sel = st.checkbox(
            "Bloquear rupturas en mercado lateral",
            key="chk_filtro_regimen_chop",
            disabled=not chasing_chop_activo,
            help="Evita falsas rupturas cuando el Choppiness Index indica mercado lateral (permite liberaciones reales de TTM Squeeze).",
        )
        anti_chasing_sel = st.checkbox(
            "Activar filtro anti-chasing (extensión VWAP)",
            key="chk_filtro_anti_chasing",
            disabled=not chasing_chop_activo,
            help="Evita entrar tarde marcando ESPERAR (EXTENDIDO) cuando el precio se aleja demasiado del VWAP.",
        )
        _asegurar_estado_slider(
            "slider_max_ext_vwap_atr",
            float(cfg.get("max_ext_vwap_atr", 2.50)),
        )
        max_ext_vwap_atr = st.slider(
            "Máx. extensión sobre VWAP (× ATR)",
            min_value=1.0,
            max_value=5.0,
            step=0.25,
            disabled=not (chasing_chop_activo and anti_chasing_sel),
            key="slider_max_ext_vwap_atr",
        )
        if "chk_etiqueta_neutral_lateral" not in st.session_state:
            st.session_state["chk_etiqueta_neutral_lateral"] = bool(
                st.session_state.get(
                    "mem_etiqueta_neutral_lateral", cfg.get("etiqueta_neutral_lateral", False)
                )
            )
        etiqueta_lateral_sel = st.checkbox(
            "Marcar NEUTRAL en mercado lateral",
            key="chk_etiqueta_neutral_lateral",
            disabled=not chasing_chop_activo,
            help=(
                "Cuando no hay señal y el régimen es LATERAL (CHOP alto / ADX bajo), el veredicto muestra "
                "'ESPERAR / NEUTRAL (LATERAL)': la falta de dirección viene del mercado. Cuenta como NEUTRAL "
                "en posiciones y alertas."
            ),
        )
        st.session_state["mem_etiqueta_neutral_lateral"] = bool(etiqueta_lateral_sel)
        etiqueta_neutral_lateral = bool(chasing_chop_activo and etiqueta_lateral_sel)
        filtro_regimen_chop = bool(chasing_chop_activo and chop_sel)
        filtro_anti_chasing = bool(chasing_chop_activo and anti_chasing_sel)

        st.divider()

        st.markdown("**Moduladores de Confluencia (y Sesgo)**")
        if "chk_mod_confluencia_regimen" not in st.session_state:
            st.session_state["chk_mod_confluencia_regimen"] = bool(
                cfg.get(
                    "mod_confluencia_regimen",
                    cfg.get("mult_estructura_activo", True),
                )
            )
        if "chk_mod_confluencia_setup" not in st.session_state:
            st.session_state["chk_mod_confluencia_setup"] = bool(
                cfg.get(
                    "mod_confluencia_setup",
                    cfg.get("mult_estructura_activo", True),
                )
            )
        if "chk_mod_confluencia_rvol" not in st.session_state:
            st.session_state["chk_mod_confluencia_rvol"] = bool(
                cfg.get("mod_confluencia_rvol", True)
            )
        if "chk_mod_confluencia_ext_espacio" not in st.session_state:
            st.session_state["chk_mod_confluencia_ext_espacio"] = bool(
                cfg.get("mod_confluencia_ext_espacio", True)
            )
        if "chk_moduladores_confluencia_activos" not in st.session_state:
            st.session_state["chk_moduladores_confluencia_activos"] = bool(
                cfg.get(
                    "moduladores_confluencia_activos",
                    st.session_state["chk_mod_confluencia_regimen"]
                    or st.session_state["chk_mod_confluencia_setup"]
                    or st.session_state["chk_mod_confluencia_rvol"]
                    or st.session_state["chk_mod_confluencia_ext_espacio"],
                )
            )

        moduladores_confluencia_activos = st.checkbox(
            "Activar moduladores de Confluencia",
            key="chk_moduladores_confluencia_activos",
            help="Habilita o deshabilita en bloque los 4 moduladores que ajustan Confluencia y Sesgo.",
        )

        cm1, cm2 = st.columns([0.95, 1.05])
        mod_reg_sel = cm1.checkbox(
            "Régimen",
            key="chk_mod_confluencia_regimen",
            disabled=not moduladores_confluencia_activos,
            help=(
                "Modula Confluencia y Sesgo según Régimen (TENDENCIA / TRANSICIÓN / LATERAL). "
                "Junto con Setup aplica la matriz conjunta y respeta la excepción de Squeeze en lateral."
            ),
        )
        mod_setup_sel = cm2.checkbox(
            "Setup",
            key="chk_mod_confluencia_setup",
            disabled=not moduladores_confluencia_activos,
            help=(
                "Modula Confluencia y Sesgo según calidad del Setup (PULLBACK / SQUEEZE / RUPTURA vs TENDENCIA). "
                "Junto con Régimen aplica la matriz conjunta."
            ),
        )
        cm3, cm4 = st.columns([0.85, 1.15])
        mod_rvol_sel = cm3.checkbox(
            "RVOL",
            key="chk_mod_confluencia_rvol",
            disabled=not moduladores_confluencia_activos,
            help=(
                "Modula por volumen relativo por franja horaria (0.85×–1.08×; en 1D/1W no penaliza "
                "volumen parcial de vela abierta)."
            ),
        )
        mod_ext_esp_sel = cm4.checkbox(
            "Ext. + Espacio",
            key="chk_mod_confluencia_ext_espacio",
            disabled=not moduladores_confluencia_activos,
            help=(
                "Penalización progresiva por extensión sobre VWAP (Dist. VWAP) y cercanía a niveles clave: "
                "usa % del TP cuando Gestión de Riesgo está activa o múltiplos de ATR cuando está desactivada."
            ),
        )
        mod_confluencia_regimen = bool(moduladores_confluencia_activos and mod_reg_sel)
        mod_confluencia_setup = bool(moduladores_confluencia_activos and mod_setup_sel)
        mod_confluencia_rvol = bool(moduladores_confluencia_activos and mod_rvol_sel)
        mod_confluencia_ext_espacio = bool(
            moduladores_confluencia_activos and mod_ext_esp_sel
        )
        mult_estructura_activo = bool(mod_confluencia_regimen or mod_confluencia_setup)
        if not moduladores_confluencia_activos:
            st.caption("Moduladores desactivados (sin ajuste extra sobre Confluencia ni Sesgo).")
        elif mod_confluencia_ext_espacio:
            modo_esp_txt = "% del TP (riesgo activo)" if gestion_riesgo_activa else "múltiplos de ATR (riesgo inactivo)"
            st.caption(f"Espacio en Confluencia: **{modo_esp_txt}**.")
        elif not (
            mod_confluencia_regimen
            or mod_confluencia_setup
            or mod_confluencia_rvol
            or mod_confluencia_ext_espacio
        ):
            st.caption("Marca al menos un modulador para ajustar Confluencia y Sesgo.")

        st.divider()

        st.markdown("**Espacio a niveles clave y calidad de vela**")
        if "chk_filtro_calidad_vela" not in st.session_state:
            st.session_state["chk_filtro_calidad_vela"] = bool(
                cfg.get("filtro_calidad_vela", True)
            )
        if "chk_filtro_espacio_niveles" not in st.session_state:
            st.session_state["chk_filtro_espacio_niveles"] = bool(
                cfg.get("filtro_espacio_niveles", True)
            )
        if "chk_espacio_solo_veredicto" not in st.session_state:
            st.session_state["chk_espacio_solo_veredicto"] = bool(
                cfg.get("espacio_solo_con_veredicto", False)
            )
        if "chk_espacio_niveles_activo" not in st.session_state:
            st.session_state["chk_espacio_niveles_activo"] = bool(
                cfg.get(
                    "espacio_niveles_activo",
                    st.session_state["chk_filtro_calidad_vela"]
                    or st.session_state["chk_filtro_espacio_niveles"]
                    or st.session_state["chk_espacio_solo_veredicto"],
                )
            )
        espacio_niveles_activo = st.checkbox(
            "Activar espacio a niveles clave y calidad de vela",
            key="chk_espacio_niveles_activo",
            help="Habilita o deshabilita en bloque el filtro de espacio a niveles clave y el filtro de calidad de vela (anti-rechazo).",
        )
        espacio_niveles_sel = st.checkbox(
            "Exigir espacio libre a niveles clave",
            key="chk_filtro_espacio_niveles",
            disabled=not espacio_niveles_activo,
            help="Evita entrar justo contra un techo o piso clave (máximo, mínimo o cierre de ayer, pre-market o semana anterior) antes de alcanzar tu objetivo.",
        )
        filtro_espacio_niveles = bool(espacio_niveles_activo and espacio_niveles_sel)
        _asegurar_estado_slider(
            "slider_espacio_min_tp_pct",
            float(
                np.clip(
                    float(
                        st.session_state.get(
                            "mem_espacio_min_tp_pct",
                            cfg.get("espacio_min_tp_pct", 50.0),
                        )
                    ),
                    20.0,
                    95.0,
                )
            ),
        )
        _etq_slider_esp = (
            "Espacio mínimo libre hacia el TP (%)"
            if gestion_riesgo_activa
            else "Espacio mínimo libre hacia +R (%)"
        )
        _help_slider_esp = (
            "Porcentaje mínimo libre hacia tu Take Profit (+R = Ratio R:R, con 1R = Stop Loss de Gestión de Riesgo) antes del próximo nivel clave."
            if gestion_riesgo_activa
            else "Porcentaje mínimo libre hacia el objetivo +R de 5️⃣ Señales y Calibración (con 1R calculado mediante ATR + Piso mínimo) antes del próximo nivel clave."
        )
        espacio_min_tp_pct = st.slider(
            _etq_slider_esp,
            min_value=20.0,
            max_value=95.0,
            step=5.0,
            disabled=not filtro_espacio_niveles,
            key="slider_espacio_min_tp_pct",
            help=_help_slider_esp,
        )
        st.session_state["mem_espacio_min_tp_pct"] = float(espacio_min_tp_pct)
        espacio_min_atr = float(
            st.session_state.get(
                "mem_espacio_min_atr", cfg.get("espacio_min_atr", 1.50)
            )
        )

        if "chk_espacio_incluir_orb" not in st.session_state:
            st.session_state["chk_espacio_incluir_orb"] = bool(
                cfg.get("espacio_incluir_orb", True)
            )
        espacio_incluir_orb_sel = st.checkbox(
            "Incluir ORB High/Low como obstáculos",
            key="chk_espacio_incluir_orb",
            disabled=not espacio_niveles_activo,
            help=(
                "El ORB High (para compras) y el ORB Low (para ventas) cuentan como techo/piso en el "
                "**Espacio**, igual que los niveles de ayer y del pre-market: afecta al texto, al bloqueo "
                "'ESPERAR (CERCA ORB …)' y al multiplicador de Espacio. Solo existe tras el rango inicial "
                "(09:30–09:44). La calibración por ajustes separa las señales grabadas con y sin esta opción."
            ),
        )
        espacio_incluir_orb = bool(espacio_niveles_activo and espacio_incluir_orb_sel)

        espacio_solo_veredicto_sel = st.checkbox(
            "Solo calcular Espacio cuando hay veredicto",
            key="chk_espacio_solo_veredicto",
            disabled=not espacio_niveles_activo,
            help="Si está activado, Espacio muestra '-' en filas ESPERAR / NEUTRAL y solo se calcula cuando hay señal o aviso específico.",
        )
        espacio_solo_con_veredicto = bool(
            espacio_niveles_activo and espacio_solo_veredicto_sel
        )
        calidad_vela_sel = st.checkbox(
            "Exigir calidad de vela",
            key="chk_filtro_calidad_vela",
            disabled=not espacio_niveles_activo,
            help="Filtra rupturas y señales contra velas con mecha de rechazo dominante o cierre débil.",
        )
        filtro_calidad_vela = bool(espacio_niveles_activo and calidad_vela_sel)

        st.divider()

        st.markdown("**Alineación Multi-Timeframe (MTF)**")
        if "chk_exigir_mtf" not in st.session_state:
            st.session_state["chk_exigir_mtf"] = bool(
                cfg.get("exigir_alineacion_mtf", False)
            )
        exigir_alineacion_mtf = st.checkbox(
            "Exigir alineación MTF en señales",
            key="chk_exigir_mtf",
            help="Valida que los marcos seleccionados acompañen la señal (2 de 3 entre EMA 9/21, VWAP y SuperTrend, sin chop lateral extremo) y marca ESPERAR (CONTRA MTF) si discrepan.",
        )

        if "mtf_modo_seleccion_radio" not in st.session_state:
            modo_mtf_cfg = str(cfg.get("mtf_modo_seleccion", "Automático")).strip()
            st.session_state["mtf_modo_seleccion_radio"] = (
                modo_mtf_cfg if modo_mtf_cfg in ("Automático", "Manual") else "Automático"
            )
        mtf_modo_seleccion = st.radio(
            "Marcos para el consenso",
            options=["Automático", "Manual"],
            horizontal=True,
            disabled=not exigir_alineacion_mtf,
            key="mtf_modo_seleccion_radio",
            help="Automático usa siempre los marcos superiores al marco activo (5m → 15m/1h, 15m → 1h/4h, 1h → 4h/1D, 4h → 1D/1W, 1D → 1W). Manual te deja elegir libremente.",
        )

        marcos_cfg = list(
            st.session_state.get(
                "mem_marcos_consenso_mtf",
                cfg.get("marcos_consenso_mtf", ["5m", "15m", "1h"]),
            )
        )
        todos_marcos_mtf = ["5m", "15m", "1h", "4h", "1D", "1W"]
        if mtf_modo_seleccion == "Manual":
            for m in todos_marcos_mtf:
                chk_key = f"mtf_chk_{m}"
                if chk_key not in st.session_state:
                    st.session_state[chk_key] = m in marcos_cfg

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
            st.session_state["mem_marcos_consenso_mtf"] = list(marcos_consenso_mtf)
        else:
            from advisor.contexto_evaluador import ContextoMercadoMixin

            marcos_auto = ContextoMercadoMixin.marcos_superiores_para(marco_activo)
            st.caption(
                f"Marcos superiores para **{marco_activo}**: {', '.join(marcos_auto)}"
            )
            marcos_consenso_mtf = list(marcos_cfg)

        if "mtf_regla_consenso_radio" not in st.session_state:
            st.session_state["mtf_regla_consenso_radio"] = (
                "100% alineados"
                if bool(cfg.get("consenso_mtf_estricto", True))
                else "Mayoría (>50%)"
            )
        consenso_mtf_estricto = (
            st.radio(
                "Regla de consenso:",
                options=["100% alineados", "Mayoría (>50%)"],
                horizontal=True,
                disabled=not exigir_alineacion_mtf,
                key="mtf_regla_consenso_radio",
            )
            == "100% alineados"
        )

        st.divider()

        st.markdown("**Ponderación de Confluencia (Score Total)**")
        if "chk_ponderacion_score" not in st.session_state:
            st.session_state["chk_ponderacion_score"] = bool(
                cfg.get("ponderacion_personalizada_activa", False)
            )
        ponderacion_personalizada_activa = st.checkbox(
            "Activar ponderación personalizada de Estrategias / Indicadores / Flujo",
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

        st.divider()

        st.markdown("**Búsqueda direccional en 1D**")
        if "busqueda_direccional_1d_cb" not in st.session_state:
            st.session_state["busqueda_direccional_1d_cb"] = bool(
                cfg.get("busqueda_direccional_1d", False)
            )
        busqueda_direccional_1d = st.checkbox(
            "Búsqueda direccional en 1D",
            key="busqueda_direccional_1d_cb",
            help="Permite solo compras o solo ventas cuando el gráfico diario (1D) confirma esa dirección (mismo criterio que MTF: 2 de 3 entre EMA 9/21, Ref Vol 20 y SuperTrend, sin chop lateral extremo).",
        )
        modos_1d_validos = ("Solo compras", "Solo ventas", "A favor de 1D")
        if "modo_busqueda_1d_radio" not in st.session_state:
            modo_1d_cfg = str(cfg.get("modo_busqueda_1d", "Solo compras")).strip()
            st.session_state["modo_busqueda_1d_radio"] = (
                modo_1d_cfg if modo_1d_cfg in modos_1d_validos else "Solo compras"
            )
        modo_busqueda_1d = st.radio(
            "Dirección permitida en 1D",
            options=list(modos_1d_validos),
            disabled=not busqueda_direccional_1d,
            key="modo_busqueda_1d_radio",
            horizontal=True,
            help="Solo compras / Solo ventas fija un lado para toda la lista; A favor de 1D adapta el lado automáticamente según la tendencia diaria de cada activo.",
        )

        st.divider()

        st.markdown("**Agotamiento de Tendencia (Salidas)**")
        # La maestra agrupa DESACELERANDO y la divergencia (esta última solo se muestra en 5m).
        _div_visible = str(marco_activo) in tuple(getattr(config, "DIVERGENCIA_MARCOS_VISIBLES", ("5m",)))
        if "mem_deteccion_agotamiento_activa" not in st.session_state:
            st.session_state["mem_deteccion_agotamiento_activa"] = bool(
                cfg.get("deteccion_agotamiento_activa", True)
            )
        if "mem_deteccion_desaceleracion" not in st.session_state:
            st.session_state["mem_deteccion_desaceleracion"] = bool(
                st.session_state.get(
                    "chk_deteccion_desaceleracion", cfg.get("deteccion_desaceleracion_activa", True)
                )
            )
        if "chk_deteccion_agotamiento_activa" not in st.session_state:
            st.session_state["chk_deteccion_agotamiento_activa"] = bool(
                st.session_state["mem_deteccion_agotamiento_activa"]
            )
        st.session_state["mem_deteccion_agotamiento_activa"] = bool(
            st.checkbox(
                "Activar detección de agotamiento",
                key="chk_deteccion_agotamiento_activa",
                help=(
                    "Habilita o deshabilita en bloque el estado intermedio DESACELERANDO y la detección de "
                    "posible divergencia (giro, solo 5m). Al apagarla se conservan tus casillas de abajo."
                ),
            )
        )
        _agot_on = bool(st.session_state["mem_deteccion_agotamiento_activa"])
        if "chk_deteccion_desaceleracion" not in st.session_state:
            st.session_state["chk_deteccion_desaceleracion"] = bool(
                st.session_state["mem_deteccion_desaceleracion"]
            )
        st.session_state["mem_deteccion_desaceleracion"] = bool(
            st.checkbox(
                "Activar estado intermedio DESACELERANDO",
                key="chk_deteccion_desaceleracion",
                disabled=not _agot_on,
                help=(
                    "Sigue el ciclo NEUTRAL → COMPRA/VENTA → DESACELERANDO → NEUTRAL para avisar pérdida real "
                    "de impulso antes del giro y filtrar falsos positivos."
                ),
            )
        )
        deteccion_agotamiento_activa = bool(_agot_on)
        # Elección del usuario (se guarda) y valor efectivo (lo que usan la app y el motor).
        deteccion_desaceleracion_guardado = bool(st.session_state["mem_deteccion_desaceleracion"])
        deteccion_desaceleracion_activa = bool(_agot_on and deteccion_desaceleracion_guardado)
        sens_opciones = ["Sensible", "Balanceada", "Alta precisión"]
        if "radio_sensibilidad_desaceleracion" not in st.session_state:
            sens_cfg = str(
                cfg.get("sensibilidad_desaceleracion", "Balanceada")
            ).strip()
            st.session_state["radio_sensibilidad_desaceleracion"] = (
                sens_cfg if sens_cfg in sens_opciones else "Balanceada"
            )
        sensibilidad_desaceleracion = st.radio(
            "Precisión del detector de salida",
            options=sens_opciones,
            disabled=not deteccion_desaceleracion_activa,
            key="radio_sensibilidad_desaceleracion",
            horizontal=True,
            help="Sensible: avisa antes sin confirmación de 2 velas. Balanceada: confirmación de 2 velas y filtro contra pausas sanas (recomendada). Alta precisión: exige 3+ señales simultáneas.",
        )

        # Pausa sana: igual que la absorción, solo existe en 5m (copia _pref_ para no perder la elección).
        if "_pref_pausa_sana_impulso_activa" not in st.session_state:
            st.session_state["_pref_pausa_sana_impulso_activa"] = bool(
                st.session_state.get(
                    "mem_pausa_sana_impulso_activa", cfg.get("pausa_sana_impulso_activa", True)
                )
            )
        # La absorción solo existe en 5m: la casilla se muestra solo en ese marco. La elección vive en
        # una copia (_pref_) que solo cambia al pulsar la casilla, así no se pierde al ocultarla en
        # otros marcos ni al volver a 5m.
        if "_pref_absorcion_impulso_activa" not in st.session_state:
            st.session_state["_pref_absorcion_impulso_activa"] = bool(
                st.session_state.get(
                    "mem_absorcion_impulso_activa", cfg.get("absorcion_impulso_activa", True)
                )
            )
        if str(marco_activo) == "5m":
            if "chk_absorcion_impulso_activa" not in st.session_state:
                st.session_state["chk_absorcion_impulso_activa"] = bool(
                    st.session_state["_pref_absorcion_impulso_activa"]
                )

            def _guardar_pref_absorcion() -> None:
                st.session_state["_pref_absorcion_impulso_activa"] = bool(
                    st.session_state.get("chk_absorcion_impulso_activa", True)
                )

            st.checkbox(
                "Detectar absorción por volumen (5m)",
                key="chk_absorcion_impulso_activa",
                disabled=not deteccion_desaceleracion_activa,
                on_change=_guardar_pref_absorcion,
                help=(
                    "Absorción = mucho esfuerzo sin resultado: velas pequeñas (cuerpo ≤ 0.40 ATR) con volumen alto "
                    "para esa hora (RVOL ≥ 1.5×) mientras estrategias e indicadores siguen votando a favor. "
                    "Si ocurre en 3 de las últimas 5 velas, pasa directo a DESACELERANDO y suma al % de "
                    "desaceleración. Aplica a COMPRA y a VENTA. Aparece como motivo 'Absorción' en Impulso. "
                    "Solo en 5m: en 15m empeoró el acierto y en 1h, 4h, 1D y 1W no aportó en el backtest."
                ),
            )
        absorcion_impulso_activa = bool(st.session_state["_pref_absorcion_impulso_activa"])
        # Una sola casilla para compra y venta.
        absorcion_en_ventas = bool(absorcion_impulso_activa)
        st.session_state["mem_absorcion_impulso_activa"] = bool(absorcion_impulso_activa)
        if str(marco_activo) == "5m":
            if "chk_pausa_sana_impulso_activa" not in st.session_state:
                st.session_state["chk_pausa_sana_impulso_activa"] = bool(
                    st.session_state["_pref_pausa_sana_impulso_activa"]
                )

            def _guardar_pref_pausa_sana() -> None:
                st.session_state["_pref_pausa_sana_impulso_activa"] = bool(
                    st.session_state.get("chk_pausa_sana_impulso_activa", True)
                )

            st.checkbox(
                "Detectar pausa sana por volumen bajo (5m)",
                key="chk_pausa_sana_impulso_activa",
                on_change=_guardar_pref_pausa_sana,
                disabled=not deteccion_desaceleracion_activa,
                help=(
                    "Pausa sana = el precio retrocede (≥ 0.3 ATR en 3 velas) con volumen bajo para esa hora "
                    "(RVOL medio < 1.0×) mientras los 4 indicadores siguen a favor y como mucho 1 estrategia acompaña. "
                    "En ese caso COMPRA no pasa a DESACELERANDO por momentum o confluencia débil, y en Impulso "
                    "aparece 'Pausa sana (vol. bajo)'. La regla de bajar del umbral y la absorción fuerte siguen mandando. "
                    "Solo en 5m y en compras (validada con backtest)."
                ),
            )
        pausa_sana_impulso_activa = bool(st.session_state["_pref_pausa_sana_impulso_activa"])
        st.session_state["mem_absorcion_en_ventas"] = bool(absorcion_en_ventas)
        st.session_state["mem_pausa_sana_impulso_activa"] = bool(pausa_sana_impulso_activa)
        if "chk_desac_al_bajar_umbral" not in st.session_state:
            st.session_state["chk_desac_al_bajar_umbral"] = bool(
                st.session_state.get(
                    "mem_desac_al_bajar_umbral",
                    cfg.get("desac_al_bajar_umbral", False),
                )
            )
        desac_al_bajar_umbral = st.checkbox(
            "Pasar a DESACELERANDO si la Confluencia baja del umbral",
            key="chk_desac_al_bajar_umbral",
            disabled=not deteccion_desaceleracion_activa,
            help=(
                "Ayuda a evitar mantener COMPRA o VENTA cuando la confluencia cae por debajo del nivel "
                "que elijas en el slider inferior. Si un activo entró en COMPRA/VENTA y su Confluencia "
                "baja de ese umbral, pasará de inmediato a COMPRA/VENTA DESACELERANDO (mostrando el motivo "
                "en Impulso). Solo cierra a NEUTRAL por quiebre estructural o con Cierre automático."
            ),
        )
        st.session_state["mem_desac_al_bajar_umbral"] = bool(desac_al_bajar_umbral)
        _umb_bajar_fallback = float(
            np.clip(
                float(
                    st.session_state.get(
                        "mem_desac_umbral_bajar",
                        cfg.get("desac_umbral_bajar", 7.0),
                    )
                ),
                2.0,
                9.5,
            )
        )
        # El slider solo se muestra con la casilla marcada. Oculto, el valor sigue guardado en mem_
        # (Streamlit borra el estado de los widgets que no se dibujan) y se recupera al volver a marcarla.
        if desac_al_bajar_umbral:
            _asegurar_estado_slider("slider_desac_umbral_bajar", _umb_bajar_fallback)
            if float(st.session_state["slider_desac_umbral_bajar"]) < 2.0 or float(st.session_state["slider_desac_umbral_bajar"]) > 9.5:
                st.session_state["slider_desac_umbral_bajar"] = float(
                    np.clip(float(st.session_state["slider_desac_umbral_bajar"]), 2.0, 9.5)
                )
            desac_umbral_bajar = float(
                st.slider(
                    "Pasar a DESACELERANDO si Confluencia <",
                    min_value=2.0,
                    max_value=9.5,
                    step=0.25,
                    disabled=not deteccion_desaceleracion_activa,
                    key="slider_desac_umbral_bajar",
                    help="Nivel mínimo de Confluencia a favor para sostener COMPRA o VENTA. Puede ser mayor que el umbral de entrada.",
                )
            )
        else:
            st.session_state.pop("slider_desac_umbral_bajar", None)
            desac_umbral_bajar = float(_umb_bajar_fallback)
        st.session_state["mem_desac_umbral_bajar"] = float(desac_umbral_bajar)


        if "chk_desac_salida_activa" not in st.session_state:
            st.session_state["chk_desac_salida_activa"] = bool(
                cfg.get("desac_salida_personalizada_activa", False)
            )
        desac_salida_personalizada_activa = st.checkbox(
            "Cierre automático de DESACELERANDO",
            key="chk_desac_salida_activa",
            disabled=not deteccion_desaceleracion_activa,
            help=(
                "Extensión opcional: cierra COMPRA/VENTA DESACELERANDO hacia ESPERAR / NEUTRAL "
                "al cumplirse el nivel de Confluencia, el % de Impulso restante o la primera condición que se cumpla."
            ),
        )

        mem_por_conf = bool(
            st.session_state.get(
                "mem_desac_salida_por_confluencia",
                cfg.get("desac_salida_por_confluencia", True),
            )
        )
        mem_umb_conf = float(
            np.clip(
                float(
                    st.session_state.get(
                        "mem_desac_umbral_confluencia_salida",
                        cfg.get("desac_umbral_confluencia_salida", 2.0),
                    )
                ),
                0.0,
                10.0,
            )
        )
        mem_por_imp = bool(
            st.session_state.get(
                "mem_desac_salida_por_impulso",
                cfg.get("desac_salida_por_impulso", True),
            )
        )
        raw_umb_imp = float(
            st.session_state.get(
                "mem_desac_umbral_impulso_salida",
                cfg.get("desac_umbral_impulso_salida", 20.0),
            )
        )
        mem_umb_imp = int(round(float(np.clip(raw_umb_imp, 0.0, 100.0))))

        if deteccion_desaceleracion_activa and desac_salida_personalizada_activa:
            if "chk_desac_salida_por_confluencia" not in st.session_state:
                st.session_state["chk_desac_salida_por_confluencia"] = mem_por_conf
            desac_salida_por_confluencia = st.checkbox(
                "Por nivel de confluencia",
                key="chk_desac_salida_por_confluencia",
                help="Cierra DESACELERANDO cuando la Confluencia a favor de la tendencia cae igual o por debajo de este nivel.",
            )
            _asegurar_estado_slider(
                "slider_desac_umbral_confluencia_salida",
                mem_umb_conf,
            )
            desac_umbral_confluencia_salida = float(
                st.slider(
                    "Cerrar si Confluencia ≤",
                    min_value=0.0,
                    max_value=10.0,
                    step=0.25,
                    disabled=not desac_salida_por_confluencia,
                    key="slider_desac_umbral_confluencia_salida",
                )
            )

            if "chk_desac_salida_por_impulso" not in st.session_state:
                st.session_state["chk_desac_salida_por_impulso"] = mem_por_imp
            desac_salida_por_impulso = st.checkbox(
                "Por % de impulso restante",
                key="chk_desac_salida_por_impulso",
                help="Cierra DESACELERANDO cuando el porcentaje de Impulso restante cae igual o por debajo de este umbral (0% = frenado total, 100% = impulso máximo).",
            )
            if "slider_desac_umbral_impulso_salida" not in st.session_state:
                st.session_state["slider_desac_umbral_impulso_salida"] = mem_umb_imp
            else:
                val_imp_ss = float(st.session_state["slider_desac_umbral_impulso_salida"])
                if val_imp_ss < 0.0 or val_imp_ss > 100.0:
                    st.session_state["slider_desac_umbral_impulso_salida"] = int(
                        round(float(np.clip(val_imp_ss, 0.0, 100.0)))
                    )
            desac_umbral_impulso_salida = float(
                st.slider(
                    "Cerrar si Impulso ≤ (%)",
                    min_value=0,
                    max_value=100,
                    step=1,
                    disabled=not desac_salida_por_impulso,
                    key="slider_desac_umbral_impulso_salida",
                )
            )

            st.session_state["mem_desac_salida_por_confluencia"] = bool(
                desac_salida_por_confluencia
            )
            st.session_state["mem_desac_umbral_confluencia_salida"] = float(
                desac_umbral_confluencia_salida
            )
            st.session_state["mem_desac_salida_por_impulso"] = bool(
                desac_salida_por_impulso
            )
            st.session_state["mem_desac_umbral_impulso_salida"] = float(
                desac_umbral_impulso_salida
            )

            if desac_salida_por_confluencia and desac_salida_por_impulso:
                st.caption(
                    f"Cierra DESACELERANDO al cumplirse **la primera**: "
                    f"Confluencia ≤ **{desac_umbral_confluencia_salida:g}** **o** Impulso ≤ **{int(round(desac_umbral_impulso_salida))}%**."
                )
            elif desac_salida_por_confluencia:
                st.caption(
                    f"Cierra DESACELERANDO si **Confluencia ≤ {desac_umbral_confluencia_salida:g}**."
                )
            elif desac_salida_por_impulso:
                st.caption(
                    f"Cierra DESACELERANDO si **Impulso ≤ {int(round(desac_umbral_impulso_salida))}%**."
                )
            else:
                st.caption(
                    "Marca al menos una condición (Confluencia o Impulso) para activar el cierre automático."
                )
        else:
            desac_salida_por_confluencia = mem_por_conf
            desac_umbral_confluencia_salida = mem_umb_conf
            desac_salida_por_impulso = mem_por_imp
            desac_umbral_impulso_salida = float(mem_umb_imp)

        # La divergencia solo existe en 5m: la casilla se muestra solo en ese marco. La elección vive en
        # mem_ (Streamlit borra el estado de los widgets que no se dibujan), así no se pierde al cambiar
        # de marco y reaparece como estaba al volver a 5m.
        if "mem_deteccion_divergencia_activa" not in st.session_state:
            st.session_state["mem_deteccion_divergencia_activa"] = bool(
                cfg.get("deteccion_divergencia_activa", True)
            )
        if _div_visible:
            def _guardar_pref_divergencia() -> None:
                st.session_state["mem_deteccion_divergencia_activa"] = bool(
                    st.session_state.get("chk_deteccion_divergencia_activa", True)
                )

            # mem_ manda: al reaparecer la casilla (vuelta a 5m) el navegador puede reenviar el último valor
            # que tuvo, que no refleja cambios hechos mientras estaba oculta (p. ej. aplicar un Chunckie).
            st.session_state["chk_deteccion_divergencia_activa"] = bool(
                st.session_state["mem_deteccion_divergencia_activa"]
            )
            st.checkbox(
                "Detectar posible divergencia (giro, 5m)",
                key="chk_deteccion_divergencia_activa",
                disabled=not _agot_on,
                on_change=_guardar_pref_divergencia,
                help=(
                    "Muestra la columna Divergencia (pestañas 1 y 4), los avisos 🔀 de la pestaña 4 y habilita "
                    "su notificación en 🔔 Notificaciones. Independiente del estado DESACELERANDO. Solo en 5m."
                ),
            )
        deteccion_divergencia_guardado = bool(st.session_state["mem_deteccion_divergencia_activa"])
        deteccion_divergencia_activa = bool(_agot_on and deteccion_divergencia_guardado)

        st.divider()

        st.markdown("**Confirmación de señales (anti-parpadeo)**")
        st.caption(
            "Evita entradas de una sola vela y salidas a NEUTRAL por una vela suelta. "
            "Funciona con o sin el estado intermedio DESACELERANDO."
        )
        if "chk_confirmacion_senales_activa" not in st.session_state:
            st.session_state["chk_confirmacion_senales_activa"] = bool(
                st.session_state.get(
                    "mem_confirmacion_senales_activa",
                    cfg.get(
                        "confirmacion_senales_activa",
                        bool(cfg.get("confirmacion_entrada_activa", False))
                        or bool(cfg.get("confirmacion_quiebre_activa", False)),
                    ),
                )
            )
        confirmacion_senales_activa = st.checkbox(
            "Activar confirmación de señales",
            key="chk_confirmacion_senales_activa",
            help="Habilita o deshabilita en bloque la confirmación de entrada y de quiebre por varias velas.",
        )
        st.session_state["mem_confirmacion_senales_activa"] = bool(confirmacion_senales_activa)
        _conf_on = bool(confirmacion_senales_activa)
        _conf_quiebre_on = bool(confirmacion_senales_activa)
        def _casilla_confirmacion(clave: str) -> None:
            if f"chk_{clave}" not in st.session_state:
                st.session_state[f"chk_{clave}"] = bool(
                    st.session_state.get(f"mem_{clave}", cfg.get(clave, False))
                )

        def _slider_confirmacion(clave: str) -> None:
            if f"slider_{clave}" not in st.session_state:
                st.session_state[f"slider_{clave}"] = int(
                    np.clip(int(st.session_state.get(f"mem_{clave}", cfg.get(clave, 2))), 2, 5)
                )

        _casilla_confirmacion("confirmacion_entrada_activa")
        confirmacion_entrada_activa = st.checkbox(
            "Confirmar entrada con varias velas",
            key="chk_confirmacion_entrada_activa",
            disabled=not _conf_on,
            help=(
                "Solo pasa de NEUTRAL a COMPRA o VENTA cuando la señal se cumple en varias velas cerradas "
                "seguidas. Quita las entradas de una sola vela en días sin dirección, a cambio de entrar "
                "más tarde (cada vela extra son 5 min en 5m, 15 min en 15m y 1 h en 1h). Una señal "
                "contraria aún sin confirmar saca a NEUTRAL hasta que se confirme."
            ),
        )
        st.session_state["mem_confirmacion_entrada_activa"] = bool(confirmacion_entrada_activa)
        _slider_confirmacion("confirmacion_entrada_velas")
        confirmacion_entrada_velas = int(
            st.slider(
                "Velas para confirmar la entrada",
                min_value=2,
                max_value=5,
                step=1,
                key="slider_confirmacion_entrada_velas",
                disabled=not (_conf_on and confirmacion_entrada_activa),
                help="2 es lo recomendado en 5m. Con 4 o 5 la señal llega tan tarde que suele perderse buena parte del movimiento.",
            )
        )
        st.session_state["mem_confirmacion_entrada_velas"] = int(confirmacion_entrada_velas)

        _casilla_confirmacion("confirmacion_quiebre_activa")
        confirmacion_quiebre_activa = st.checkbox(
            "Confirmar salida con varias velas",
            key="chk_confirmacion_quiebre_activa",
            disabled=not _conf_quiebre_on,
            help=(
                "Evita que COMPRA/VENTA caiga a NEUTRAL por una sola vela. Con DESACELERANDO activo: el cruce "
                "EMA9/EMA21 en contra o el giro del SuperTrend tiene que mantenerse varias velas seguidas "
                "(la señal contraria y la ruptura del VWAP con la Confluencia agotada siguen siendo inmediatas). "
                "Sin DESACELERANDO: la señal se mantiene hasta que deja de cumplirse varias velas seguidas; "
                "una señal contraria la saca a NEUTRAL de inmediato."
            ),
        )
        st.session_state["mem_confirmacion_quiebre_activa"] = bool(confirmacion_quiebre_activa)
        _slider_confirmacion("confirmacion_quiebre_velas")
        confirmacion_quiebre_velas = int(
            st.slider(
                "Velas para confirmar la salida",
                min_value=2,
                max_value=5,
                step=1,
                key="slider_confirmacion_quiebre_velas",
                disabled=not (_conf_quiebre_on and confirmacion_quiebre_activa),
                help="2 o 3 recomendado. Con 4 o 5 puedes seguir en COMPRA/VENTA mucho después de que la tendencia se rompió.",
            )
        )
        st.session_state["mem_confirmacion_quiebre_velas"] = int(confirmacion_quiebre_velas)

        # Histéresis (solo sin DESACELERANDO; con él ya existe "Pasar a DESACELERANDO si Confluencia <").
        _hist_on = bool(confirmacion_senales_activa and not deteccion_desaceleracion_activa)
        _casilla_confirmacion("histeresis_activa")
        histeresis_activa = st.checkbox(
            "Mantener señal mientras la Confluencia sea ≥",
            key="chk_histeresis_activa",
            disabled=not _hist_on,
            help=(
                "Histéresis: se entra con el umbral de Confluencia de siempre, pero una vez en COMPRA/VENTA "
                "la señal se mantiene mientras la Confluencia a favor no baje del nivel del slider, aunque "
                "la vela ya no cumpla los filtros de entrada. Sale a NEUTRAL al bajar de ese nivel (o tras "
                "las velas de 'Confirmar salida'), con señal contraria o si lo bloquea el filtro 1D o macro. "
                "Solo sin DESACELERANDO: con él activo usa 'Pasar a DESACELERANDO si Confluencia <'."
            ),
        )
        st.session_state["mem_histeresis_activa"] = bool(histeresis_activa)
        _asegurar_estado_slider(
            "slider_histeresis_umbral_mantener",
            float(
                np.clip(
                    float(
                        st.session_state.get(
                            "mem_histeresis_umbral_mantener",
                            cfg.get("histeresis_umbral_mantener", 4.0),
                        )
                    ),
                    1.0,
                    9.5,
                )
            ),
        )
        histeresis_umbral_mantener = float(
            st.slider(
                "Confluencia mínima para mantener la señal",
                min_value=1.0,
                max_value=9.5,
                step=0.25,
                key="slider_histeresis_umbral_mantener",
                disabled=not (_hist_on and histeresis_activa),
                help=(
                    "Debe ser menor que tu umbral de entrada; si es mayor o igual, se usa el de entrada "
                    "(no tendría efecto). Cuanto más bajo, más aguanta la señal."
                ),
            )
        )
        st.session_state["mem_histeresis_umbral_mantener"] = float(histeresis_umbral_mantener)
        if deteccion_desaceleracion_activa:
            st.caption(
                "La histéresis no aplica con DESACELERANDO activo: su equivalente es "
                "'Pasar a DESACELERANDO si Confluencia <'."
            )


    return {
        **filtro_filas_info,
        **filtro_estados_info,
        "usar_umbral_personalizado": usar_umbral_personalizado,
        "umbral_confluencia_habilitado": usar_umbral_personalizado,
        "umbral_veredicto": umbral_veredicto,
        "umbral_slider_guardado": float(valor_slider_umbral),
        "filtros_combustible_activos": filtros_combustible_activos,
        "rvol_min_senal": rvol_min_senal,
        "rvol_min_ruptura": rvol_min_ruptura,
        "rango_orb_min_pct": rango_orb_min_pct,
        "chasing_chop_activo": bool(chasing_chop_activo),
        "filtro_anti_chasing": filtro_anti_chasing,
        "filtro_anti_chasing_guardado": bool(anti_chasing_sel),
        "max_ext_vwap_atr": float(max_ext_vwap_atr),
        "filtro_regimen_chop": filtro_regimen_chop,
        "filtro_regimen_chop_guardado": bool(chop_sel),
        "moduladores_confluencia_activos": bool(moduladores_confluencia_activos),
        "mod_confluencia_regimen": mod_confluencia_regimen,
        "mod_confluencia_setup": mod_confluencia_setup,
        "mod_confluencia_rvol": mod_confluencia_rvol,
        "mod_confluencia_ext_espacio": mod_confluencia_ext_espacio,
        "mod_confluencia_regimen_guardado": bool(mod_reg_sel),
        "mod_confluencia_setup_guardado": bool(mod_setup_sel),
        "mod_confluencia_rvol_guardado": bool(mod_rvol_sel),
        "mod_confluencia_ext_espacio_guardado": bool(mod_ext_esp_sel),
        "mult_estructura_activo": mult_estructura_activo,
        "filtro_calidad_vela": filtro_calidad_vela,
        "filtro_calidad_vela_guardado": bool(calidad_vela_sel),
        "espacio_niveles_activo": bool(espacio_niveles_activo),
        "filtro_espacio_niveles": filtro_espacio_niveles,
        "filtro_espacio_niveles_guardado": bool(espacio_niveles_sel),
        "espacio_min_tp_pct": float(espacio_min_tp_pct),
        "espacio_min_atr": float(espacio_min_atr),
        "espacio_solo_con_veredicto": bool(espacio_solo_con_veredicto),
        "espacio_solo_con_veredicto_guardado": bool(espacio_solo_veredicto_sel),
        "espacio_incluir_orb": bool(espacio_incluir_orb),
        "espacio_incluir_orb_guardado": bool(espacio_incluir_orb_sel),
        "exigir_alineacion_mtf": exigir_alineacion_mtf,
        "mtf_modo_seleccion": mtf_modo_seleccion,
        "marcos_consenso_mtf": marcos_consenso_mtf,
        "consenso_mtf_estricto": consenso_mtf_estricto,
        "ponderacion_personalizada_activa": ponderacion_personalizada_activa,
        "peso_estrategias": peso_estrategias,
        "peso_indicadores": peso_indicadores,
        "peso_flujo": peso_flujo,
        "busqueda_direccional_1d": busqueda_direccional_1d,
        "modo_busqueda_1d": modo_busqueda_1d,
        "deteccion_agotamiento_activa": bool(deteccion_agotamiento_activa),
        "deteccion_desaceleracion_activa": bool(deteccion_desaceleracion_activa),
        "deteccion_desaceleracion_activa_guardado": bool(deteccion_desaceleracion_guardado),
        "deteccion_divergencia_activa": bool(deteccion_divergencia_activa),
        "deteccion_divergencia_activa_guardado": bool(deteccion_divergencia_guardado),
        "sensibilidad_desaceleracion": sensibilidad_desaceleracion,
        "desac_al_bajar_umbral": bool(desac_al_bajar_umbral),
        "absorcion_impulso_activa": bool(absorcion_impulso_activa),
        "absorcion_en_ventas": bool(absorcion_en_ventas),
        "pausa_sana_impulso_activa": bool(pausa_sana_impulso_activa),
        "desac_umbral_bajar": float(desac_umbral_bajar),
        "confirmacion_senales_activa": bool(confirmacion_senales_activa),
        "confirmacion_entrada_activa": bool(confirmacion_senales_activa and confirmacion_entrada_activa),
        "confirmacion_entrada_activa_guardado": bool(confirmacion_entrada_activa),
        "confirmacion_entrada_velas": int(confirmacion_entrada_velas),
        "confirmacion_quiebre_activa": bool(confirmacion_senales_activa and confirmacion_quiebre_activa),
        "confirmacion_quiebre_activa_guardado": bool(confirmacion_quiebre_activa),
        "histeresis_activa": bool(confirmacion_senales_activa and histeresis_activa),
        "histeresis_activa_guardado": bool(histeresis_activa),
        "histeresis_umbral_mantener": float(histeresis_umbral_mantener),
        "confirmacion_quiebre_velas": int(confirmacion_quiebre_velas),
        "etiqueta_neutral_lateral": bool(etiqueta_neutral_lateral),
        "etiqueta_neutral_lateral_guardado": bool(etiqueta_lateral_sel),
        "desac_salida_personalizada_activa": bool(desac_salida_personalizada_activa),
        "desac_salida_por_confluencia": bool(desac_salida_por_confluencia),
        "desac_umbral_confluencia_salida": float(desac_umbral_confluencia_salida),
        "desac_salida_por_impulso": bool(desac_salida_por_impulso),
        "desac_umbral_impulso_salida": float(desac_umbral_impulso_salida),
    }