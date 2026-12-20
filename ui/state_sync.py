"""Sincronización de configuración y parches parciales hacia `st.session_state`."""
from __future__ import annotations

import copy
import numpy as np
import streamlit as st
import config
from nucleo import alcances_avisos, movimientos_fuertes
from nucleo.config_persistencia import cargar_configuracion
from nucleo.config_schema import (
    ALCANCES_NTFY_VALIDOS,
    MARCOS_VALIDOS,
    METODOS_SL_VALIDOS,
    MODOS_FILTRO_FILAS_VALIDOS,
    PREMARKET_DIRS_VALIDAS,
    PREMARKET_UNIVERSOS_VALIDOS,
    SENSIBILIDADES_DESACELERACION_VALIDAS,
    TIPOS_SENAL_NTFY_VALIDOS,
    _a_porcentaje_riesgo_ui,
    _parsear_condiciones_cierre_default,
    _parsear_float,
    _parsear_int,
    _parsear_lista_alertas,
    _parsear_lista_tickers,
    _parsear_marcos_consenso,
    _parsear_reglas_ntfy_tickers,
    _valores_por_defecto,
)
from nucleo.esquema_heatmaps_macro import (
    OPCIONES_ORDEN_HEATMAPS,
    escena_desde_cfg,
    normalizar_subconjunto_estados,
    normalizar_subconjuntos_hm,
)
from nucleo.presets_manager import ORDEN_SECCIONES_PRESET, SECCIONES_PRESET, PresetManager
from positions_manager import CONDICIONES_CIERRE_DEFAULT, normalizar_condiciones_cierre
from stop_loss_calculator import normalizar_metodo_sl
from ui.table_controls import (
    SEC_ID_A_TABLA_KEY,
    TABLAS_CON_MENU,
    aplicar_estado_menu_tabla,
    normalizar_estado_menu_tabla,
)


def sincronizar_secciones_a_session_state(
    cfg: dict,
    secciones: list[str] | tuple[str, ...] | set[str] | None = None,
    *,
    desde_chunckie: bool = False,
    session_state=None,
) -> list[str]:
    """Sincroniza en st.session_state únicamente las secciones indicadas (o todas si secciones es None)."""
    ss = session_state if session_state is not None else st.session_state
    es_completo = secciones is None
    secs = (
        list(ORDEN_SECCIONES_PRESET)
        if es_completo
        else PresetManager.normalizar_secciones(list(secciones))
    )
    sec_set = set(secs)
    ss["cfg_inicial"] = cfg

    if "config" in sec_set:
        marco_cfg = str(cfg.get("marco", "5m")).strip()
        ss["radio_marco_global"] = (
            marco_cfg if marco_cfg in MARCOS_VALIDOS else "5m"
        )
        ss["toggle_auto_refresh"] = bool(cfg.get("auto_refresh", True))
        ss["toggle_auto_guardar_config"] = bool(cfg.get("auto_guardar_config", False))
        ss["toggle_cache_precargada"] = bool(cfg.get("cache_precargada", False))
        ss["toggle_solo_velas_cerradas"] = bool(
            cfg.get(
                "solo_velas_cerradas",
                getattr(config, "EVALUAR_SOLO_VELAS_CERRADAS", True),
            )
        )
        ss["num_sync_buffer_seg"] = int(
            np.clip(
                int(
                    cfg.get(
                        "sync_buffer_seg",
                        getattr(config, "SYNC_BUFFER_CIERRE_SEG", 15),
                    )
                ),
                5,
                60,
            )
        )
        ss["toggle_horario_extendido"] = bool(
            cfg.get("horario_extendido", False)
        )
        per_cfg = str(cfg.get("periodo", "10d")).strip()
        ss["select_periodo_historial"] = (
            per_cfg if per_cfg in ("5d", "10d", "1mo", "60d") else "10d"
        )

    if "riesgo" in sec_set:
        ss["chk_gestion_riesgo_activa"] = bool(
            cfg.get("gestion_riesgo_activa", True)
        )
        ss["num_capital_cuenta"] = float(cfg.get("capital", 25000.0))
        rr_sync = float(np.clip(float(cfg.get("ratio_rr", 2.0)), 0.5, 10.0))
        ss["num_ratio_rr"] = round(round(rr_sync * 2.0) / 2.0, 1)
        ss["slider_riesgo_pct"] = _a_porcentaje_riesgo_ui(
            cfg.get("riesgo_pct", 0.5)
        )
        exposicion_cfg = float(
            np.clip(float(cfg.get("exposicion_max_pct", 50.0)), 10.0, 100.0)
        )
        ss["slider_exposicion_max_pct"] = exposicion_cfg
        ss["mem_exposicion_max_pct"] = exposicion_cfg
        permitir_frac_cfg = bool(cfg.get("permitir_fraccionadas", False))
        ss["chk_acciones_fraccionadas"] = permitir_frac_cfg
        ss["mem_acciones_fraccionadas"] = permitir_frac_cfg

        metodo_cfg = normalizar_metodo_sl(cfg.get("metodo_sl", "ATR + Piso mínimo"))
        piso_cfg = float(cfg.get("piso_sl_valor", cfg.get("piso_sl_pct", 0.20)))
        tipo_piso_cfg = str(cfg.get("tipo_piso_sl", "%")).strip()
        if tipo_piso_cfg not in ("%", "$"):
            tipo_piso_cfg = "%"
        delta_cfg = float(cfg.get("delta_sl_valor", cfg.get("delta_sl_pct", 0.10)))
        tipo_delta_cfg = str(cfg.get("tipo_delta_sl", "%")).strip()
        if tipo_delta_cfg not in ("%", "$"):
            tipo_delta_cfg = "%"

        ss["metodo_sl_select"] = metodo_cfg
        ss["slider_mult_atr_sl"] = float(cfg.get("mult_atr_sl", 1.50))
        ss["slider_piso_sl_pct"] = piso_cfg
        ss["piso_sl_pct_input"] = max(0.0, piso_cfg)
        ss["tipo_piso_sl"] = tipo_piso_cfg
        ss["slider_sl_pct_fijo"] = float(cfg.get("sl_pct_fijo", 0.50))
        ss["slider_lookback_estructura_sl"] = int(
            np.clip(int(cfg.get("lookback_estructura_sl", 20)), 5, 100)
        )
        ss["slider_mult_rango_sl"] = float(cfg.get("mult_rango_sl", 1.00))
        ss["delta_sl_valor"] = max(0.0, delta_cfg)
        ss["tipo_delta_sl"] = tipo_delta_cfg

        ss["mem_metodo_sl"] = metodo_cfg
        ss["mem_mult_atr_sl"] = float(cfg.get("mult_atr_sl", 1.50))
        ss["mem_piso_sl_pct"] = piso_cfg
        ss["mem_piso_sl_valor"] = piso_cfg
        ss["mem_tipo_piso_sl"] = tipo_piso_cfg
        ss["mem_sl_pct_fijo"] = float(cfg.get("sl_pct_fijo", 0.50))
        ss["mem_lookback_estructura_sl"] = ss["slider_lookback_estructura_sl"]
        ss["mem_mult_rango_sl"] = float(cfg.get("mult_rango_sl", 1.00))
        ss["mem_delta_sl_valor"] = max(0.0, delta_cfg)
        ss["mem_tipo_delta_sl"] = tipo_delta_cfg
        ss["mem_delta_sl_pct"] = delta_cfg if tipo_delta_cfg == "%" else 0.0
        ss["chk_limite_perdida_diaria"] = bool(
            cfg.get("limite_perdida_diaria_activo", False)
        )
        tipo_lim_d = str(cfg.get("limite_perdida_diaria_tipo", "%"))
        if tipo_lim_d not in ("%", "$"):
            tipo_lim_d = "%"
        ss["sel_limite_perdida_diaria_tipo"] = tipo_lim_d
        ss["num_limite_perdida_diaria_valor"] = max(
            0.1, float(cfg.get("limite_perdida_diaria_valor", 2.0))
        )
        ss["num_limite_perdidas_seguidas"] = max(
            0, int(cfg.get("limite_perdidas_seguidas", 0))
        )
        ss["chk_limite_perdida_incluir_flotante"] = bool(
            cfg.get("limite_perdida_incluir_flotante", True)
        )

    if "radar" in sec_set:
        tks_radar = _parsear_lista_tickers(cfg.get("tickers", [])) or list(config.WATCHLIST)
        ss["tickers_intradia"] = list(tks_radar)
        ss["opciones_tickers"] = list(tks_radar)
        ss["radar_tickers_multiselect"] = list(tks_radar)
        ss["historial_borrados_tickers"] = []
        ss["ultimos_tickers_borrados"] = []
        ss["ultimo_ticker_borrado"] = ""
        ss["input_nuevo_ticker"] = ""
        for cache_key in ("_mtf_intradia_cache", "_mtf_diario_cache"):
            cache_obj = ss.get(cache_key)
            if isinstance(cache_obj, dict) and isinstance(cache_obj.get("fallidos"), set):
                cache_obj["fallidos"].difference_update(tks_radar)

        favoritos_cargados = _parsear_lista_tickers(cfg.get("favoritos_ejecucion", []))
        ss["favoritos_ejecucion"] = list(favoritos_cargados)
        ss["multiselect_favoritos_ejecucion"] = list(favoritos_cargados)

    if "filtros_hm" in sec_set:
        modo_filtro_cfg = str(cfg.get("filtro_filas_modo", "Todos los activos")).strip()
        if modo_filtro_cfg not in MODOS_FILTRO_FILAS_VALIDOS:
            modo_filtro_cfg = "Todos los activos"
        ss["filtro_filas_modo"] = modo_filtro_cfg
        ss["filtro_filas_especificos"] = _parsear_lista_tickers(
            cfg.get("filtro_filas_especificos", [])
        )

        activo_hm_cfg = bool(cfg.get("hm_filtro_estados_activo", False))
        ss["hm_chk_long_alcista"] = bool(
            cfg.get("hm_chk_long_alcista", True)
        )
        ss["hm_chk_neutral"] = bool(
            cfg.get("hm_chk_neutral", True)
        )
        ss["hm_chk_short_bajista"] = bool(
            cfg.get("hm_chk_short_bajista", True)
        )
        sub_cargados = normalizar_subconjuntos_hm(cfg.get("hm_subconjuntos_estados", []))
        if not activo_hm_cfg and "hm_filtro_estados_activo" in cfg:
            sub_cargados = []
        elif activo_hm_cfg and not sub_cargados:
            
            sub_ini = normalizar_subconjunto_estados(
                long_alcista=bool(cfg.get("hm_chk_long_alcista", True)),
                neutral=bool(cfg.get("hm_chk_neutral", True)),
                short_bajista=bool(cfg.get("hm_chk_short_bajista", True)),
            )
            if sub_ini:
                sub_cargados = [sub_ini]
        ss["hm_subconjuntos_estados"] = sub_cargados
        ss["hm_filtro_estados_activo"] = bool(sub_cargados)
        ord_hm_cfg = str(cfg.get("hm_orden_metricas", "Sin ordenamiento") or "Sin ordenamiento").strip()
        if ord_hm_cfg not in OPCIONES_ORDEN_HEATMAPS:
            ord_hm_cfg = "Sin ordenamiento"
        ss["hm_orden_metricas"] = ord_hm_cfg
        ss["hm_sub_borrador"] = []
        ss["hm_aviso_subconjunto"] = ""
        ss["pag_num_hm_tab1"] = 1
        ss.pop("_hm_filtro_estados_cache", None)
        ss.pop("_hm_ultima_seleccion_estados", None)

    if "vistas" in sec_set:
        vistas = cfg.get("vistas", {}) if isinstance(cfg.get("vistas"), dict) else {}
        ss["vista_col_ticker"] = bool(vistas.get("ticker", True))
        ss["vista_col_contexto"] = bool(vistas.get("contexto", True))
        ss["mem_vista_col_contexto"] = bool(vistas.get("contexto", True))
        ss["vista_col_mtf"] = bool(vistas.get("mtf", True))
        ss["vista_col_estructura"] = bool(vistas.get("estructura", True))
        ss["vista_col_gestion_riesgo"] = bool(vistas.get("gestion_riesgo", True))
        ss["mem_vista_col_gestion_riesgo"] = bool(vistas.get("gestion_riesgo", True))
        ss["vista_col_volumen"] = bool(vistas.get("volumen", True))
        ss["vista_col_veredicto"] = bool(vistas.get("veredicto", True))
        ss["vista_col_metricas"] = bool(vistas.get("metricas", True))
        ss["vista_ocultar_cuadro_ejecucion"] = bool(
            vistas.get("ocultar_cuadro_ejecucion", False)
        )
        ocultar_fav_val = bool(vistas.get("ocultar_favoritos", False))
        ss["vista_ocultar_favoritos"] = ocultar_fav_val
        ss["_prev_vista_ocultar_favoritos"] = ocultar_fav_val
        # Copias fuera del widget (ver VISTAS_CASILLAS en ui/sidebar_general.py)
        for _k_vista in (
            "vista_col_ticker", "vista_col_contexto", "vista_col_mtf", "vista_col_estructura",
            "vista_col_gestion_riesgo", "vista_col_volumen", "vista_col_veredicto",
            "vista_col_metricas", "vista_ocultar_cuadro_ejecucion", "vista_ocultar_favoritos",
        ):
            ss[f"mem_{_k_vista}"] = bool(ss[_k_vista])

    if "macro" in sec_set:
        ss["chk_contexto_macro_activo"] = bool(
            cfg.get("contexto_macro_activo", True)
        )
        ss["macro_escena_select"] = escena_desde_cfg(cfg)
        ss["mem_tickers_pausa_noticia"] = str(cfg.get("tickers_pausa_noticia", ""))
        tks_pausa = _parsear_lista_tickers(cfg.get("tickers_pausa_noticia", ""))
        ss["macro_tickers_pausa_sel"] = list(tks_pausa)
        ss["macro_modo_select"] = str(cfg.get("modo_macro", "NORMAL")).upper()
        ss["macro_sesgo_select"] = str(cfg.get("sesgo_macro", "NEUTRAL")).upper()
        ss["macro_pausa_chk"] = bool(cfg.get("pausa_inmediata_noticia", False))
        alc_pausa = str(cfg.get("alcance_pausa_noticia", "Todos los activos")).strip()
        ss["macro_alcance_pausa_select"] = (
            alc_pausa
            if alc_pausa in ("Todos los activos", "Solo activos indicados")
            else "Todos los activos"
        )
        ss["macro_bloqueo_chk"] = bool(cfg.get("bloquear_evento_macro", False))
        ss["slider_ventana_macro_min"] = int(
            np.clip(int(cfg.get("ventana_macro_min", 15)), 5, 60)
        )
        ss["slider_mult_evento_macro"] = float(
            np.clip(float(cfg.get("mult_evento_macro", 0.65)), 0.20, 1.00)
        )
        ss["_macro_eventos_editor_ver"] = (
            int(ss.get("_macro_eventos_editor_ver", 0)) + 1
        )

    if "umbral" in sec_set:
        chk_umb_init = bool(
            cfg.get(
                "usar_umbral_personalizado",
                cfg.get("umbral_confluencia_habilitado", False),
            )
        )
        umb_init = float(
            np.clip(float(cfg.get("umbral_veredicto", 7.0)), 2.0, 10.0)
        )
        ss["chk_umbral_confluencia"] = chk_umb_init
        ss["mem_chk_umbral_confluencia"] = chk_umb_init
        ss["slider_umbral_confluencia"] = umb_init
        ss["mem_umbral_veredicto"] = umb_init

    if "combustible" in sec_set:
        ss["chk_filtros_combustible"] = bool(
            cfg.get("filtros_combustible_activos", False)
        )
        ss["slider_rvol_min_senal"] = float(
            np.clip(float(cfg.get("rvol_min_senal", 1.10)), 0.5, 3.0)
        )
        ss["slider_rvol_min_ruptura"] = float(
            np.clip(float(cfg.get("rvol_min_ruptura", 1.25)), 0.8, 4.0)
        )
        ss["slider_rango_orb_min"] = float(
            np.clip(float(cfg.get("rango_orb_min_pct", 0.25)), 0.05, 1.5)
        )

    if "chasing_chop" in sec_set:
        ac_init = bool(cfg.get("filtro_anti_chasing", True))
        chop_init = bool(cfg.get("filtro_regimen_chop", True))
        ss["chk_chasing_chop_activo"] = bool(
            cfg.get("chasing_chop_activo", ac_init or chop_init)
        )
        ss["chk_filtro_anti_chasing"] = ac_init
        ss["slider_max_ext_vwap_atr"] = float(
            np.clip(float(cfg.get("max_ext_vwap_atr", 2.50)), 1.0, 5.0)
        )
        ss["chk_filtro_regimen_chop"] = chop_init
        _v_lat = bool(cfg.get("etiqueta_neutral_lateral", False))
        ss["chk_etiqueta_neutral_lateral"] = _v_lat
        ss["mem_etiqueta_neutral_lateral"] = _v_lat

    if "confirmacion" in sec_set:
        _umb_h = float(np.clip(float(cfg.get("histeresis_umbral_mantener", 4.0)), 1.0, 9.5))
        ss["slider_histeresis_umbral_mantener"] = _umb_h
        ss["mem_histeresis_umbral_mantener"] = _umb_h
        for _k_conf in ("confirmacion_senales_activa", "confirmacion_entrada_activa", "confirmacion_quiebre_activa", "histeresis_activa"):
            _v_conf = bool(cfg.get(_k_conf, False))
            ss[f"chk_{_k_conf}"] = _v_conf
            ss[f"mem_{_k_conf}"] = _v_conf
        for _k_conf in ("confirmacion_entrada_velas", "confirmacion_quiebre_velas"):
            _n_conf = int(np.clip(int(cfg.get(_k_conf, 2)), 2, 5))
            ss[f"slider_{_k_conf}"] = _n_conf
            ss[f"mem_{_k_conf}"] = _n_conf

    if "moduladores" in sec_set:
        mod_reg_init = bool(
            cfg.get("mod_confluencia_regimen", cfg.get("mult_estructura_activo", True))
        )
        mod_setup_init = bool(
            cfg.get("mod_confluencia_setup", cfg.get("mult_estructura_activo", True))
        )
        mod_rvol_init = bool(cfg.get("mod_confluencia_rvol", True))
        mod_ext_esp_init = bool(cfg.get("mod_confluencia_ext_espacio", True))
        ss["chk_moduladores_confluencia_activos"] = bool(
            cfg.get(
                "moduladores_confluencia_activos",
                mod_reg_init or mod_setup_init or mod_rvol_init or mod_ext_esp_init,
            )
        )
        ss["chk_mod_confluencia_regimen"] = mod_reg_init
        ss["chk_mod_confluencia_setup"] = mod_setup_init
        ss["chk_mod_confluencia_rvol"] = mod_rvol_init
        ss["chk_mod_confluencia_ext_espacio"] = mod_ext_esp_init

    if "vela_espacio" in sec_set:
        cal_vela_init = bool(cfg.get("filtro_calidad_vela", True))
        esp_niv_init = bool(cfg.get("filtro_espacio_niveles", True))
        esp_ver_init = bool(cfg.get("espacio_solo_con_veredicto", False))
        ss["chk_espacio_niveles_activo"] = bool(
            cfg.get("espacio_niveles_activo", cal_vela_init or esp_niv_init or esp_ver_init)
        )
        ss["chk_filtro_calidad_vela"] = cal_vela_init
        ss["chk_filtro_espacio_niveles"] = esp_niv_init
        ss["chk_espacio_incluir_orb"] = bool(cfg.get("espacio_incluir_orb", True))
        esp_tp_val = float(np.clip(float(cfg.get("espacio_min_tp_pct", 50.0)), 20.0, 95.0))
        ss["slider_espacio_min_tp_pct"] = esp_tp_val
        ss["mem_espacio_min_tp_pct"] = esp_tp_val
        esp_atr_val = float(np.clip(float(cfg.get("espacio_min_atr", 1.50)), 0.50, 3.00))
        ss["slider_espacio_min_atr"] = esp_atr_val
        ss["mem_espacio_min_atr"] = esp_atr_val
        ss["chk_espacio_solo_veredicto"] = esp_ver_init

    if "ponderacion" in sec_set:
        ss["chk_ponderacion_score"] = bool(
            cfg.get("ponderacion_personalizada_activa", False)
        )
        ss["slider_peso_est"] = float(
            np.clip(float(cfg.get("peso_estrategias", 0.50)), 0.0, 1.0)
        )
        ss["slider_peso_ind"] = float(
            np.clip(float(cfg.get("peso_indicadores", 0.30)), 0.0, 1.0)
        )
        ss["slider_peso_flujo"] = float(
            np.clip(float(cfg.get("peso_flujo", 0.20)), 0.0, 1.0)
        )

    if "busqueda_1d" in sec_set:
        ss["busqueda_direccional_1d_cb"] = bool(
            cfg.get("busqueda_direccional_1d", False)
        )
        modo_cfg = str(cfg.get("modo_busqueda_1d", "Solo compras")).strip()
        ss["modo_busqueda_1d_radio"] = (
            modo_cfg
            if modo_cfg in ("Solo compras", "Solo ventas", "A favor de 1D")
            else "Solo compras"
        )

    if "desaceleracion" in sec_set:
        ss["chk_deteccion_desaceleracion"] = bool(
            cfg.get("deteccion_desaceleracion_activa", True)
        )
        ss["mem_deteccion_desaceleracion"] = bool(
            cfg.get("deteccion_desaceleracion_activa", True)
        )
        for _k_agot in ("deteccion_agotamiento_activa", "deteccion_divergencia_activa"):
            _v_agot = bool(cfg.get(_k_agot, True))
            ss[f"chk_{_k_agot}"] = _v_agot
            ss[f"mem_{_k_agot}"] = _v_agot
        sens_cfg = str(cfg.get("sensibilidad_desaceleracion", "Balanceada")).strip()
        ss["radio_sensibilidad_desaceleracion"] = (
            sens_cfg
            if sens_cfg in SENSIBILIDADES_DESACELERACION_VALIDAS
            else "Balanceada"
        )
        bajar_umb_init = bool(cfg.get("desac_al_bajar_umbral", False))
        umb_bajar_val_init = float(
            np.clip(float(cfg.get("desac_umbral_bajar", 7.0)), 2.0, 9.5)
        )
        ss["chk_desac_al_bajar_umbral"] = bajar_umb_init
        for _k_abs, _def_abs in (("absorcion_impulso_activa", True), ("absorcion_en_ventas", False), ("pausa_sana_impulso_activa", True)):
            _v_abs = bool(cfg.get(_k_abs, _def_abs))
            ss[f"chk_{_k_abs}"] = _v_abs
            ss[f"mem_{_k_abs}"] = _v_abs
            if _k_abs in ("absorcion_impulso_activa", "pausa_sana_impulso_activa"):
                # Copia que usa la casilla (oculta fuera de 5m): mantenerla en sincronía.
                ss[f"_pref_{_k_abs}"] = _v_abs
        ss["mem_desac_al_bajar_umbral"] = bajar_umb_init
        ss["slider_desac_umbral_bajar"] = umb_bajar_val_init
        ss["mem_desac_umbral_bajar"] = umb_bajar_val_init
        ss["chk_desac_salida_activa"] = bool(
            cfg.get("desac_salida_personalizada_activa", False)
        )
        por_conf_init = bool(cfg.get("desac_salida_por_confluencia", True))
        umb_conf_init = float(
            np.clip(float(cfg.get("desac_umbral_confluencia_salida", 2.0)), 0.0, 10.0)
        )
        por_imp_init = bool(cfg.get("desac_salida_por_impulso", True))
        umb_imp_init = int(
            round(
                float(
                    np.clip(float(cfg.get("desac_umbral_impulso_salida", 20.0)), 0.0, 100.0)
                )
            )
        )
        ss["chk_desac_salida_por_confluencia"] = por_conf_init
        ss["mem_desac_salida_por_confluencia"] = por_conf_init
        ss["slider_desac_umbral_confluencia_salida"] = umb_conf_init
        ss["mem_desac_umbral_confluencia_salida"] = umb_conf_init
        ss["chk_desac_salida_por_impulso"] = por_imp_init
        ss["mem_desac_salida_por_impulso"] = por_imp_init
        ss["slider_desac_umbral_impulso_salida"] = umb_imp_init
        ss["mem_desac_umbral_impulso_salida"] = float(umb_imp_init)

    if "mtf" in sec_set:
        exigir_mtf = bool(cfg.get("exigir_alineacion_mtf", True))
        ss["chk_exigir_mtf"] = exigir_mtf
        modo_mtf_cfg = str(cfg.get("mtf_modo_seleccion", "Automático")).strip()
        ss["mtf_modo_seleccion_radio"] = (
            modo_mtf_cfg if modo_mtf_cfg in ("Automático", "Manual") else "Automático"
        )
        ss["mtf_regla_consenso_radio"] = (
            "100% alineados"
            if bool(cfg.get("consenso_mtf_estricto", True))
            else "Mayoría (>50%)"
        )
        marcos_mtf = _parsear_marcos_consenso(
            cfg.get("marcos_consenso_mtf", ["5m", "15m", "1h"])
        )
        ss["mem_marcos_consenso_mtf"] = list(marcos_mtf)
        for m in MARCOS_VALIDOS:
            ss[f"mtf_chk_{m}"] = m in marcos_mtf

    if "ntfy" in sec_set:
        ss["ntfy_activo"] = bool(cfg.get("ntfy_activo", True))
        ss["ntfy_alertar_senales"] = bool(cfg.get("ntfy_alertar_senales", True))
        ss["ntfy_alertar_desaceleracion"] = bool(
            cfg.get("ntfy_alertar_desaceleracion", True)
        )
        ss["ntfy_alertar_posiciones"] = bool(
            cfg.get("ntfy_alertar_posiciones", True)
        )
        ss["ntfy_aviso_divergencia"] = bool(cfg.get("ntfy_aviso_divergencia", False))
        ss["_pref_ntfy_aviso_divergencia"] = bool(cfg.get("ntfy_aviso_divergencia", False))
        ss["ntfy_movil_senales"] = bool(cfg.get("ntfy_movil_senales", True))
        ss["browser_notif_senales"] = bool(
            cfg.get("browser_notif_senales", False)
        )
        bs_s = bool(cfg.get("browser_sonido_senales", True))
        ss["browser_sonido_senales"] = bs_s
        ss["_mem_browser_sonido_senales"] = bs_s
        ss["ntfy_tema"] = str(cfg.get("ntfy_tema", ""))
        alcance_cfg = str(cfg.get("ntfy_alcance", "General")).strip()
        if alcance_cfg not in ALCANCES_NTFY_VALIDOS:
            alcance_cfg = (
                "Solo favoritos" if bool(cfg.get("ntfy_solo_favoritos", False)) else "General"
            )
        ss["ntfy_alcance_radio"] = alcance_cfg

        tipo_senal_cfg = str(cfg.get("ntfy_tipo_senal", "Ambas")).strip()
        ss["ntfy_tipo_senal_radio"] = (
            tipo_senal_cfg if tipo_senal_cfg in TIPOS_SENAL_NTFY_VALIDOS else "Ambas"
        )

        reglas_cargadas = _parsear_reglas_ntfy_tickers(cfg.get("ntfy_reglas_tickers", {}))
        tickers_esp_cargados = _parsear_lista_tickers(cfg.get("ntfy_tickers_especificos", []))
        if not tickers_esp_cargados and reglas_cargadas:
            tickers_esp_cargados = list(reglas_cargadas.keys())

        reglas_sincronizadas = {
            tk: reglas_cargadas.get(tk, "Ambas") for tk in tickers_esp_cargados
        }
        ss["ntfy_tickers_especificos"] = list(tickers_esp_cargados)
        ss["ntfy_reglas_tickers"] = reglas_sincronizadas
        ss["ntfy_solo_compra_tickers"] = [
            tk for tk in tickers_esp_cargados if reglas_sincronizadas.get(tk) == "Solo COMPRA"
        ]
        ss["ntfy_solo_venta_tickers"] = [
            tk for tk in tickers_esp_cargados if reglas_sincronizadas.get(tk) == "Solo VENTA"
        ]
        ss["ntfy_ambas_tickers"] = [
            tk for tk in tickers_esp_cargados if reglas_sincronizadas.get(tk) == "Ambas"
        ]
        ss["ntfy_aviso_duplicado"] = ""
        ss["_ntfy_compra_sel"] = list(ss["ntfy_solo_compra_tickers"])
        ss["_ntfy_venta_sel"] = list(ss["ntfy_solo_venta_tickers"])
        ss["_ntfy_ambas_sel"] = list(ss["ntfy_ambas_tickers"])
        ss.update(alcances_avisos.normalizar_config(cfg))
        ss.update(movimientos_fuertes.normalizar_config(cfg))

    if "alertas" in sec_set:
        ss["ntfy_alertas_precio"] = bool(
            cfg.get("ntfy_alertas_precio", True)
        )
        ss["ntfy_movil_alertas"] = bool(
            cfg.get("ntfy_movil_alertas", True)
        )
        ss["browser_notif_alertas"] = bool(
            cfg.get("browser_notif_alertas", False)
        )
        bs_a = bool(cfg.get("browser_sonido_alertas", True))
        ss["browser_sonido_alertas"] = bs_a
        ss["_mem_browser_sonido_alertas"] = bs_a
        if "alertas_precio_activas" in cfg:
            alertas_norm = _parsear_lista_alertas(
                cfg.get("alertas_precio_activas", [])
            )
            ss["alertas_precio_activas"] = alertas_norm
            ids_act = {a["id"] for a in alertas_norm}
            ss["alertas_pausadas_ids"] = [
                aid
                for aid in ss.get("alertas_pausadas_ids", [])
                if aid in ids_act
            ]
        ss["alerta_editando_id"] = None
        ss["alerta_editando_estado"] = None
        ss["alerta_pausa_previa_edicion"] = None

    if "condiciones_pos" in secs:
        ss["condiciones_cierre_default"] = _parsear_condiciones_cierre_default(
            cfg.get("condiciones_cierre_default", CONDICIONES_CIERRE_DEFAULT)
        )
        ss["_pos_cond_tpl_ver"] = (
            int(ss.get("_pos_cond_tpl_ver", 0)) + 1
        )
        if desde_chunckie:
            ss["_pos_cond_chunckie_ver"] = (
                int(ss.get("_pos_cond_chunckie_ver", 0)) + 1
            )
        for _k_ed in (
            "_pos_cond_editor_activo_pref",
            "_pos_cond_editor_activo_val",
            "_pos_cond_editor_activo_ver",
        ):
            ss.pop(_k_ed, None)

    if "premarket" in secs:
        pm_uni = str(
            cfg.get("premarket_universo_modo", "Radar + Líderes líquidos (~35)")
        ).strip()
        if pm_uni not in PREMARKET_UNIVERSOS_VALIDOS:
            pm_uni = "Radar + Líderes líquidos (~35)"
        pm_ext = str(cfg.get("premarket_tickers_extra", "") or "").strip()
        pm_dir = str(cfg.get("premarket_filtro_dir", "Todos")).strip()
        if pm_dir not in PREMARKET_DIRS_VALIDAS:
            pm_dir = "Todos"
        pm_gap = float(
            np.clip(
                _parsear_float(cfg.get("premarket_filtro_gap_min", 0.0), 0.0),
                0.0,
                50.0,
            )
        )
        pm_vol = int(
            np.clip(
                _parsear_int(cfg.get("premarket_filtro_vol_min", 0), 0),
                0,
                50_000_000,
            )
        )
        pm_rec = bool(cfg.get("premarket_solo_recomendados", False))

        ss["premarket_universo_modo"] = pm_uni
        ss["_mem_premarket_universo_modo"] = pm_uni
        ss["premarket_tickers_extra"] = pm_ext
        ss["_mem_premarket_tickers_extra"] = pm_ext
        ss["premarket_filtro_dir"] = pm_dir
        ss["_mem_premarket_filtro_dir"] = pm_dir
        ss["premarket_filtro_gap_min"] = pm_gap
        ss["_mem_premarket_filtro_gap_min"] = pm_gap
        ss["premarket_filtro_vol_min"] = pm_vol
        ss["_mem_premarket_filtro_vol_min"] = pm_vol
        ss["premarket_solo_recomendados"] = pm_rec
        ss["_mem_premarket_solo_recomendados"] = pm_rec
        ss.pop("_premarket_invalidos", None)
        ss.pop("_premarket_ya_incluidos", None)
        ss.pop("_premarket_sin_velas_extra", None)
        if (
            ss.get("_premarket_scan_universo") is not None
            and ss.get("_premarket_scan_universo") != pm_uni
        ):
            ss.pop("_premarket_scan_df", None)
            ss.pop("_premarket_scan_ts", None)
            ss.pop("_premarket_scan_universo", None)

    for _sec_tc, _tkey_tc in SEC_ID_A_TABLA_KEY.items():
        if _sec_tc in sec_set:
            _k_tc = TABLAS_CON_MENU[_tkey_tc]["clave_cfg"]
            aplicar_estado_menu_tabla(
                _tkey_tc,
                cfg.get(_k_tc, {"ord": [], "flt": []}),
                session_state=ss,
            )

    if es_completo:
        ss["alertas_precio_activas"] = _parsear_lista_alertas(
            cfg.get("alertas_precio_activas", [])
        )
        ss["alertas_precio_disparadas"] = _parsear_lista_alertas(
            cfg.get("alertas_precio_disparadas", [])
        )
        ss["alerta_editando_id"] = None
        ss["toggle_grabar_senales"] = bool(cfg.get("grabar_senales", False))
        alc_vivo_cfg = str(cfg.get("grabar_vivo_alcance", "Todos los activos") or "Todos los activos")
        tks_vivo_cfg = [
            str(t).strip().upper()
            for t in (cfg.get("grabar_vivo_tickers") or [])
            if str(t).strip()
        ]
        ss["_mem_grabar_vivo_alcance"] = alc_vivo_cfg
        ss["radio_grabar_vivo_alcance"] = alc_vivo_cfg
        ss["_mem_grabar_vivo_tickers"] = list(tks_vivo_cfg)
        ss["ms_grabar_vivo_tickers"] = list(tks_vivo_cfg)
        alc_retro_cfg = str(cfg.get("grabar_retro_alcance", "Todos los activos") or "Todos los activos")
        tks_retro_cfg = [
            str(t).strip().upper()
            for t in (cfg.get("grabar_retro_tickers") or [])
            if str(t).strip()
        ]
        ss["_mem_grabar_retro_alcance"] = alc_retro_cfg
        ss["radio_grabar_retro_alcance"] = alc_retro_cfg
        ss["_mem_grabar_retro_tickers"] = list(tks_retro_cfg)
        ss["ms_grabar_retro_tickers"] = list(tks_retro_cfg)
        dir_cfg = str(cfg.get("grabar_direccion", "Ambos") or "Ambos")
        if dir_cfg not in ("Ambos", "Compras", "Ventas"):
            dir_cfg = "Ambos"
        ss["_mem_grabar_direccion"] = dir_cfg
        ss["radio_grabar_direccion"] = dir_cfg
        ss["toggle_modo_replay"] = bool(cfg.get("modo_replay", False))
        fict_cfg = bool(cfg.get("replay_operaciones_ficticias", False))
        ss["chk_replay_operaciones_ficticias"] = fict_cfg
        ss["_mem_replay_operaciones_ficticias"] = fict_cfg
        replay_iso_cfg = str(cfg.get("replay_ts_iso", "") or "").strip()
        if replay_iso_cfg:
            ss["replay_ts_iso"] = replay_iso_cfg
        else:
            ss.pop("replay_ts_iso", None)

    return secs


def aplicar_config_a_session_state(cfg: dict, *, session_state=None) -> None:
    """Sincroniza st.session_state de forma explícita con la configuración cargada."""
    sincronizar_secciones_a_session_state(cfg, secciones=None, session_state=session_state)


def aplicar_parche_a_session_state(
    parche: dict,
    secciones: list[str] | tuple[str, ...] | None = None,
    *,
    desde_chunckie: bool = False,
    session_state=None,
) -> list[str]:
    """Aplica un parche parcial al sidebar modificando únicamente las secciones incluidas."""
    ss = session_state if session_state is not None else st.session_state
    if not isinstance(parche, dict) or not parche:
        return []

    if secciones is None:
        secs_detectadas = [
            sec
            for sec in ORDEN_SECCIONES_PRESET
            if any(k in parche for k in SECCIONES_PRESET[sec]["claves"])
        ]
    else:
        secs_detectadas = PresetManager.normalizar_secciones(list(secciones))
    if not secs_detectadas:
        return []

    cfg_actual = copy.deepcopy(ss.get("cfg_inicial") or _valores_por_defecto())
    if "ntfy" in secs_detectadas and "ntfy_alcance" in parche:
        # Chunckie anterior a los activos por aviso: su alcance también regía desaceleración y divergencia.
        heredado = alcances_avisos.normalizar_config(parche)
        parche = {
            **{k: v for k, v in heredado.items() if not k.startswith("ntfy_pos_")},
            **parche,
        }
    for sec in secs_detectadas:
        for clave in SECCIONES_PRESET[sec]["claves"]:
            if clave in parche:
                cfg_actual[clave] = copy.deepcopy(parche[clave])
            elif (
                clave
                in (
                    *movimientos_fuertes.CLAVES_CFG,
                    *alcances_avisos.CLAVES_CFG,
                    "ntfy_alertar_senales",
                )
                and clave in ss
            ):
                # Chunckie anterior a estas opciones: se conserva lo que el usuario tiene ahora.
                cfg_actual[clave] = copy.deepcopy(ss[clave])

    return sincronizar_secciones_a_session_state(
        cfg_actual, secciones=secs_detectadas, desde_chunckie=desde_chunckie, session_state=ss
    )


def restablecer_configuracion_por_defecto(*, session_state=None) -> dict:
    """Restaura toda la configuración del sidebar a sus valores iniciales de fábrica."""
    ss = session_state if session_state is not None else st.session_state
    defaults = _valores_por_defecto()
    aplicar_config_a_session_state(defaults, session_state=ss)
    ss.pop("_replay_snapshot_cache", None)
    ss["ticker_feedback"] = None
    return defaults


def inicializar(*, session_state=None) -> None:
    ss = session_state if session_state is not None else st.session_state
    if "config_cargada" not in ss:
        # Marca de ajustes guardados desde la app React, leída ANTES del archivo: si React guarda
        # mientras esta primera ejecución sigue en curso, la barra lateral verá la marca distinta y
        # recargará, en vez de dar por buena la configuración vieja y volver a guardarla encima.
        # (Misma clave que ui/sidebar_presets._SS_ID_CONFIG_EXTERNA.)
        try:
            from nucleo import motor_estado as _motor_estado

            ss["_cfg_externa_id"] = _motor_estado.leer_id_config_externa()
        except Exception:
            pass
        cfg = cargar_configuracion()
        aplicar_config_a_session_state(cfg, session_state=ss)
        ss["pills_version"] = 0
        ss["config_cargada"] = True
