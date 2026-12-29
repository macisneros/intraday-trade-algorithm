"""Lectura, serialización y escritura atómica de la configuración en CSV.

Este módulo NO importa streamlit: las lecturas/escrituras opcionales de estado de sesión
se inyectan mediante el parámetro `session_state` (un dict cualquiera).
"""
from __future__ import annotations

import copy
import json
import logging
import os
from pathlib import Path
import threading
import time
import numpy as np
import pandas as pd
import config
from escritura_atomica import escribir_texto_atomico
from nucleo import alcance_sector, alcances_avisos, canales_avisos, config_por_marco, movimientos_fuertes, pares
from nucleo.config_schema import (
    ALCANCES_NTFY_VALIDOS,
    CONDICIONES_ALERTA_VALIDAS,
    MARCOS_VALIDOS,
    METODOS_SL_VALIDOS,
    MODOS_FILTRO_FILAS_VALIDOS,
    PREMARKET_DIRS_VALIDAS,
    PREMARKET_UNIVERSOS_VALIDOS,
    SENSIBILIDADES_DESACELERACION_VALIDAS,
    TIPOS_SENAL_NTFY_VALIDOS,
    _a_porcentaje_riesgo_ui,
    _parsear_bool,
    _parsear_condiciones_cierre_default,
    _parsear_float,
    _parsear_int,
    _parsear_lista_alertas,
    _parsear_lista_tickers,
    _parsear_marcos_consenso,
    _parsear_reglas_ntfy_tickers,
    _valores_por_defecto,
)
from nucleo import columnas_radar
from nucleo.esquema_heatmaps_macro import (
    OPCIONES_ORDEN_HEATMAPS,
    escena_desde_cfg,
    menu_desde_filtros_hm,
    normalizar_subconjuntos_hm,
)
from nucleo.esquema_tablas import (
    TABLAS_CON_MENU,
    leer_estado_menu_tabla_desde_dict,
    normalizar_estado_menu_tabla,
)
from positions_manager import CONDICIONES_CIERRE_DEFAULT, normalizar_condiciones_cierre
from stop_loss_calculator import normalizar_metodo_sl


def ruta_csv() -> str:
    env_ruta = os.environ.get("TRADING_CONFIG_CSV", "").strip()
    if env_ruta:
        return str(Path(env_ruta).resolve())

    ruta_cfg = getattr(config, "ARCHIVO_CONFIG_CSV", "")
    base_dir = Path(__file__).resolve().parent.parent
    if ruta_cfg:
        p_cfg = Path(ruta_cfg)
        if p_cfg.is_absolute():
            return str(p_cfg.resolve())
        return str((base_dir / p_cfg).resolve())

    return str((base_dir / "user_config.csv").resolve())


_LOGGER = logging.getLogger(__name__)
_CFG_CACHE_LOCK = threading.Lock()
_CFG_CACHE: dict[str, object] = {"clave": None, "cfg": None}


def configuracion_desde_mapa(mapa: dict[str, str]) -> dict:
    """Configuración completa a partir de los textos `{parametro: valor}` del archivo. Lanza un error si algún valor no se entiende."""
    cfg = _valores_por_defecto()
    if "config_por_marco" in mapa:
        try:
                            cfg["config_por_marco"] = config_por_marco.normalizar(json.loads(mapa["config_por_marco"]))
        except (ValueError, TypeError):
            pass
    if "eval_por_marco" in mapa:
        try:
                            cfg["eval_por_marco"] = config_por_marco.normalizar_eval(json.loads(mapa["eval_por_marco"]))
        except (ValueError, TypeError):
            pass
    if "ntfy_por_marco" in mapa:
        try:
                            cfg["ntfy_por_marco"] = config_por_marco.normalizar_ntfy(json.loads(mapa["ntfy_por_marco"]))
        except (ValueError, TypeError):
            pass
    if "ntfy_marcos_vigilados" in mapa:
        cfg["ntfy_marcos_vigilados"] = [
            m for m in (x.strip() for x in str(mapa["ntfy_marcos_vigilados"]).split(",")) if m in MARCOS_VALIDOS
        ]
    if "marco" in mapa and mapa["marco"] in MARCOS_VALIDOS:
        cfg["marco"] = mapa["marco"]
    if "auto_refresh" in mapa:
        cfg["auto_refresh"] = _parsear_bool(mapa["auto_refresh"], cfg["auto_refresh"])
    if "auto_guardar_config" in mapa:
        cfg["auto_guardar_config"] = _parsear_bool(
            mapa["auto_guardar_config"], cfg["auto_guardar_config"]
        )
    for clave_perfil in ("perfil_avanzado", "perfil_basico"):
        if mapa.get(clave_perfil):
            try:
                perfil = json.loads(mapa[clave_perfil])
                if isinstance(perfil, dict):
                    cfg[clave_perfil] = perfil
            except (ValueError, TypeError):
                pass
    if "basico_marcos_avanzado" in mapa:
        cfg["basico_marcos_avanzado"] = [
            m for m in (x.strip() for x in str(mapa["basico_marcos_avanzado"]).split(",")) if m in MARCOS_VALIDOS
        ]
    if "modo_interfaz" in mapa and str(mapa["modo_interfaz"]).strip() in ("Avanzado", "Básico"):
        cfg["modo_interfaz"] = str(mapa["modo_interfaz"]).strip()
    if "cache_precargada" in mapa:
        cfg["cache_precargada"] = _parsear_bool(
            mapa["cache_precargada"], cfg["cache_precargada"]
        )
    if "solo_velas_cerradas" in mapa:
        cfg["solo_velas_cerradas"] = _parsear_bool(
            mapa["solo_velas_cerradas"], cfg["solo_velas_cerradas"]
        )
    if "sync_buffer_seg" in mapa and mapa["sync_buffer_seg"]:
        try:
            cfg["sync_buffer_seg"] = int(
                np.clip(int(float(mapa["sync_buffer_seg"])), 5, 60)
            )
        except (TypeError, ValueError):
            pass
    if "horario_extendido" in mapa:
        cfg["horario_extendido"] = _parsear_bool(mapa["horario_extendido"], cfg["horario_extendido"])
    if "tickers" in mapa:
        cfg["tickers"] = _parsear_lista_tickers(mapa["tickers"])
    if "favoritos_ejecucion" in mapa:
        cfg["favoritos_ejecucion"] = _parsear_lista_tickers(mapa["favoritos_ejecucion"])
    elif "favoritos" in mapa:
        cfg["favoritos_ejecucion"] = _parsear_lista_tickers(mapa["favoritos"])
    if "filtro_filas_modo" in mapa and mapa["filtro_filas_modo"] in MODOS_FILTRO_FILAS_VALIDOS:
        cfg["filtro_filas_modo"] = mapa["filtro_filas_modo"]
    if "filtro_filas_especificos" in mapa:
        cfg["filtro_filas_especificos"] = _parsear_lista_tickers(mapa["filtro_filas_especificos"])
    # Sectores elegidos en cada alcance «Por sector».
    for _k_sec in alcance_sector.CLAVES_CFG:
        if _k_sec in mapa:
            cfg[_k_sec] = alcance_sector.normalizar(mapa[_k_sec])
    if "hm_filtro_estados_activo" in mapa:
        cfg["hm_filtro_estados_activo"] = _parsear_bool(
            mapa["hm_filtro_estados_activo"], cfg["hm_filtro_estados_activo"]
        )
    if "hm_chk_long_alcista" in mapa:
        cfg["hm_chk_long_alcista"] = _parsear_bool(
            mapa["hm_chk_long_alcista"], cfg["hm_chk_long_alcista"]
        )
    if "hm_chk_neutral" in mapa:
        cfg["hm_chk_neutral"] = _parsear_bool(
            mapa["hm_chk_neutral"], cfg["hm_chk_neutral"]
        )
    if "hm_chk_short_bajista" in mapa:
        cfg["hm_chk_short_bajista"] = _parsear_bool(
            mapa["hm_chk_short_bajista"], cfg["hm_chk_short_bajista"]
        )
    if "hm_subconjuntos_estados" in mapa:
        cfg["hm_subconjuntos_estados"] = normalizar_subconjuntos_hm(
            mapa["hm_subconjuntos_estados"]
        )
    if "hm_orden_metricas" in mapa and str(mapa["hm_orden_metricas"]).strip() in OPCIONES_ORDEN_HEATMAPS:
        cfg["hm_orden_metricas"] = str(mapa["hm_orden_metricas"]).strip()
    for _meta_tc in TABLAS_CON_MENU.values():
        _k_tc = _meta_tc["clave_cfg"]
        if _k_tc in mapa:
            cfg[_k_tc] = normalizar_estado_menu_tabla(mapa[_k_tc])
    if "tc_mapas_calor" not in mapa:
        cfg["tc_mapas_calor"] = menu_desde_filtros_hm(cfg)
    if columnas_radar.CLAVE in mapa:
        cfg[columnas_radar.CLAVE] = columnas_radar.normalizar(mapa[columnas_radar.CLAVE])
    elif mapa.get("vistas"):
        try:
            _vistas_antes = dict(json.loads(mapa["vistas"]))
        except (ValueError, TypeError):
            _vistas_antes = {}
        if "ocultar_favoritos" in mapa:
            _vistas_antes["ocultar_favoritos"] = _parsear_bool(mapa["ocultar_favoritos"], False)
        cfg[columnas_radar.CLAVE] = columnas_radar.desde_vistas(_vistas_antes)
    if "gestion_riesgo_activa" in mapa:
        cfg["gestion_riesgo_activa"] = _parsear_bool(
            mapa["gestion_riesgo_activa"], cfg["gestion_riesgo_activa"]
        )
    if "capital" in mapa and mapa["capital"]:
        cfg["capital"] = _parsear_float(mapa["capital"], cfg["capital"])
    if "riesgo_pct" in mapa and mapa["riesgo_pct"]:
        cfg["riesgo_pct"] = _a_porcentaje_riesgo_ui(mapa["riesgo_pct"], cfg["riesgo_pct"])
    if "ratio_rr" in mapa and mapa["ratio_rr"]:
        rr_raw = float(np.clip(float(mapa["ratio_rr"]), 0.5, 10.0))
        cfg["ratio_rr"] = round(round(rr_raw * 2.0) / 2.0, 1)
    if "exposicion_max_pct" in mapa and mapa["exposicion_max_pct"]:
        cfg["exposicion_max_pct"] = float(
            np.clip(float(mapa["exposicion_max_pct"]), 10.0, 100.0)
        )
    if "permitir_fraccionadas" in mapa:
        cfg["permitir_fraccionadas"] = _parsear_bool(
            mapa["permitir_fraccionadas"], cfg["permitir_fraccionadas"]
        )
    if mapa.get("apalancamiento_divisas"):
        cfg["apalancamiento_divisas"] = float(np.clip(float(mapa["apalancamiento_divisas"]), 1.0, 1000.0))
    if "metodo_sl" in mapa and mapa["metodo_sl"]:
        cfg["metodo_sl"] = normalizar_metodo_sl(mapa["metodo_sl"])
    if "mult_atr_sl" in mapa and mapa["mult_atr_sl"]:
        cfg["mult_atr_sl"] = float(mapa["mult_atr_sl"])
    if "piso_sl_pct" in mapa and mapa["piso_sl_pct"]:
        cfg["piso_sl_pct"] = float(mapa["piso_sl_pct"])
        cfg["piso_sl_valor"] = cfg["piso_sl_pct"]
    if "piso_sl_valor" in mapa and mapa["piso_sl_valor"]:
        cfg["piso_sl_valor"] = float(mapa["piso_sl_valor"])
        cfg["piso_sl_pct"] = cfg["piso_sl_valor"]
    if "tipo_piso_sl" in mapa and mapa["tipo_piso_sl"] in ("%", "$"):
        cfg["tipo_piso_sl"] = mapa["tipo_piso_sl"]
    if "sl_pct_fijo" in mapa and mapa["sl_pct_fijo"]:
        cfg["sl_pct_fijo"] = float(mapa["sl_pct_fijo"])
    if "lookback_estructura_sl" in mapa and mapa["lookback_estructura_sl"]:
        cfg["lookback_estructura_sl"] = int(float(mapa["lookback_estructura_sl"]))
    if "mult_rango_sl" in mapa and mapa["mult_rango_sl"]:
        cfg["mult_rango_sl"] = float(mapa["mult_rango_sl"])
    if "delta_sl_pct" in mapa and mapa["delta_sl_pct"]:
        cfg["delta_sl_pct"] = float(mapa["delta_sl_pct"])
        cfg["delta_sl_valor"] = cfg["delta_sl_pct"]
    if "delta_sl_valor" in mapa and mapa["delta_sl_valor"]:
        cfg["delta_sl_valor"] = float(mapa["delta_sl_valor"])
    if "tipo_delta_sl" in mapa and mapa["tipo_delta_sl"] in ("%", "$"):
        cfg["tipo_delta_sl"] = mapa["tipo_delta_sl"]
    if "limite_perdida_diaria_activo" in mapa:
        cfg["limite_perdida_diaria_activo"] = _parsear_bool(
            mapa["limite_perdida_diaria_activo"], False
        )
    if "limite_perdida_diaria_tipo" in mapa and mapa["limite_perdida_diaria_tipo"] in ("%", "$"):
        cfg["limite_perdida_diaria_tipo"] = mapa["limite_perdida_diaria_tipo"]
    if "limite_perdida_diaria_valor" in mapa and mapa["limite_perdida_diaria_valor"]:
        cfg["limite_perdida_diaria_valor"] = max(
            0.1, float(mapa["limite_perdida_diaria_valor"])
        )
    if "limite_perdidas_seguidas" in mapa and mapa["limite_perdidas_seguidas"]:
        cfg["limite_perdidas_seguidas"] = max(
            0, int(float(mapa["limite_perdidas_seguidas"]))
        )
    for clave_int, minimo_int in (
        ("limite_operaciones_dia", 0),
        ("pausa_perdidas_seguidas", 0),
        ("pausa_minutos", 1),
    ):
        if clave_int in mapa and mapa[clave_int]:
            try:
                cfg[clave_int] = max(minimo_int, int(float(mapa[clave_int])))
            except (TypeError, ValueError):
                pass
    for clave_b in ("entrada_por_partes", "salida_por_partes", "escalonar_con_probabilidad"):
        if clave_b in mapa:
            cfg[clave_b] = _parsear_bool(mapa[clave_b], True)
    if "pct_riesgo_correlacionado" in mapa:
        try:
            cfg["pct_riesgo_correlacionado"] = max(0, min(100, int(float(mapa["pct_riesgo_correlacionado"]))))
        except (TypeError, ValueError):
            pass
    if "limite_perdida_incluir_flotante" in mapa:
        cfg["limite_perdida_incluir_flotante"] = _parsear_bool(
            mapa["limite_perdida_incluir_flotante"], True
        )
    if "usar_umbral_personalizado" in mapa:
        umbral_hab = _parsear_bool(
            mapa["usar_umbral_personalizado"], cfg["usar_umbral_personalizado"]
        )
        cfg["usar_umbral_personalizado"] = umbral_hab
        cfg["umbral_confluencia_habilitado"] = umbral_hab
    elif "umbral_confluencia_habilitado" in mapa:
        umbral_hab = _parsear_bool(
            mapa["umbral_confluencia_habilitado"], cfg["umbral_confluencia_habilitado"]
        )
        cfg["usar_umbral_personalizado"] = umbral_hab
        cfg["umbral_confluencia_habilitado"] = umbral_hab
    if "umbral_veredicto" in mapa and mapa["umbral_veredicto"]:
        cfg["umbral_veredicto"] = float(mapa["umbral_veredicto"])
    if "periodo" in mapa and mapa["periodo"] in ("5d", "10d", "1mo", "60d"):
        cfg["periodo"] = mapa["periodo"]
    if "filtros_combustible_activos" in mapa:
        cfg["filtros_combustible_activos"] = _parsear_bool(
            mapa["filtros_combustible_activos"], cfg["filtros_combustible_activos"]
        )
    if "rvol_min_senal" in mapa and mapa["rvol_min_senal"]:
        cfg["rvol_min_senal"] = float(mapa["rvol_min_senal"])
    if "rvol_min_ruptura" in mapa and mapa["rvol_min_ruptura"]:
        cfg["rvol_min_ruptura"] = float(mapa["rvol_min_ruptura"])
    if "rango_orb_min_pct" in mapa and mapa["rango_orb_min_pct"]:
        cfg["rango_orb_min_pct"] = float(mapa["rango_orb_min_pct"])
    if "filtro_anti_chasing" in mapa:
        cfg["filtro_anti_chasing"] = _parsear_bool(
            mapa["filtro_anti_chasing"], cfg["filtro_anti_chasing"]
        )
    if "max_ext_vwap_atr" in mapa and mapa["max_ext_vwap_atr"]:
        cfg["max_ext_vwap_atr"] = float(
            np.clip(float(mapa["max_ext_vwap_atr"]), 1.0, 5.0)
        )
    if "filtro_regimen_chop" in mapa:
        cfg["filtro_regimen_chop"] = _parsear_bool(
            mapa["filtro_regimen_chop"], cfg["filtro_regimen_chop"]
        )
    if "ignorar_saltos_indicadores" in mapa:
        cfg["ignorar_saltos_indicadores"] = _parsear_bool(
            mapa["ignorar_saltos_indicadores"], cfg["ignorar_saltos_indicadores"]
        )
    if "chasing_chop_activo" in mapa:
        cfg["chasing_chop_activo"] = _parsear_bool(
            mapa["chasing_chop_activo"], cfg["chasing_chop_activo"]
        )
    else:
        cfg["chasing_chop_activo"] = bool(
            cfg["filtro_anti_chasing"]
            or cfg["filtro_regimen_chop"]
            or cfg["ignorar_saltos_indicadores"]
        )
    if "mult_estructura_activo" in mapa:
        mult_est_leg = _parsear_bool(
            mapa["mult_estructura_activo"], cfg["mult_estructura_activo"]
        )
        cfg["mult_estructura_activo"] = mult_est_leg
        if "mod_confluencia_regimen" not in mapa:
            cfg["mod_confluencia_regimen"] = mult_est_leg
        if "mod_confluencia_setup" not in mapa:
            cfg["mod_confluencia_setup"] = mult_est_leg
    if "mod_confluencia_regimen" in mapa:
        cfg["mod_confluencia_regimen"] = _parsear_bool(
            mapa["mod_confluencia_regimen"], cfg["mod_confluencia_regimen"]
        )
    if "mod_confluencia_setup" in mapa:
        cfg["mod_confluencia_setup"] = _parsear_bool(
            mapa["mod_confluencia_setup"], cfg["mod_confluencia_setup"]
        )
    if "mod_confluencia_rvol" in mapa:
        cfg["mod_confluencia_rvol"] = _parsear_bool(
            mapa["mod_confluencia_rvol"], cfg["mod_confluencia_rvol"]
        )
    if "mod_confluencia_ext_espacio" in mapa:
        cfg["mod_confluencia_ext_espacio"] = _parsear_bool(
            mapa["mod_confluencia_ext_espacio"], cfg["mod_confluencia_ext_espacio"]
        )
    if "moduladores_confluencia_activos" in mapa:
        cfg["moduladores_confluencia_activos"] = _parsear_bool(
            mapa["moduladores_confluencia_activos"],
            cfg["moduladores_confluencia_activos"],
        )
    else:
        cfg["moduladores_confluencia_activos"] = bool(
            cfg["mod_confluencia_regimen"]
            or cfg["mod_confluencia_setup"]
            or cfg["mod_confluencia_rvol"]
            or cfg["mod_confluencia_ext_espacio"]
        )
    cfg["mult_estructura_activo"] = bool(
        cfg["moduladores_confluencia_activos"]
        and (cfg["mod_confluencia_regimen"] or cfg["mod_confluencia_setup"])
    )
    if "filtro_calidad_vela" in mapa:
        cfg["filtro_calidad_vela"] = _parsear_bool(
            mapa["filtro_calidad_vela"], cfg["filtro_calidad_vela"]
        )
    if "filtro_espacio_niveles" in mapa:
        cfg["filtro_espacio_niveles"] = _parsear_bool(
            mapa["filtro_espacio_niveles"], cfg["filtro_espacio_niveles"]
        )
    if "espacio_min_tp_pct" in mapa and mapa["espacio_min_tp_pct"]:
        cfg["espacio_min_tp_pct"] = float(
            np.clip(float(mapa["espacio_min_tp_pct"]), 20.0, 95.0)
        )
    if "espacio_min_atr" in mapa and mapa["espacio_min_atr"]:
        cfg["espacio_min_atr"] = float(
            np.clip(float(mapa["espacio_min_atr"]), 0.50, 3.00)
        )
    if "objetivo_r_calibracion" in mapa and mapa["objetivo_r_calibracion"]:
        _obj_r_raw = float(
            np.clip(float(mapa["objetivo_r_calibracion"]), 0.5, 10.0)
        )
        cfg["objetivo_r_calibracion"] = round(round(_obj_r_raw * 2.0) / 2.0, 1)
    if "prob_ajuste_factores" in mapa:
        cfg["prob_ajuste_factores"] = _parsear_bool(
            mapa["prob_ajuste_factores"], cfg.get("prob_ajuste_factores", True)
        )
    if "sl_cfg_calibracion" in mapa and mapa["sl_cfg_calibracion"]:
        try:
            _parsed_sl_cal = json.loads(str(mapa["sl_cfg_calibracion"]))
            if isinstance(_parsed_sl_cal, dict):
                cfg["sl_cfg_calibracion"] = _parsed_sl_cal
        except (TypeError, ValueError):
            pass
    if "espacio_solo_con_veredicto" in mapa:
        cfg["espacio_solo_con_veredicto"] = _parsear_bool(
            mapa["espacio_solo_con_veredicto"], cfg["espacio_solo_con_veredicto"]
        )
    if "espacio_incluir_orb" in mapa:
        cfg["espacio_incluir_orb"] = _parsear_bool(
            mapa["espacio_incluir_orb"], cfg["espacio_incluir_orb"]
        )
    if "espacio_niveles_activo" in mapa:
        cfg["espacio_niveles_activo"] = _parsear_bool(
            mapa["espacio_niveles_activo"], cfg["espacio_niveles_activo"]
        )
    else:
        cfg["espacio_niveles_activo"] = bool(
            cfg["filtro_calidad_vela"]
            or cfg["filtro_espacio_niveles"]
            or cfg["espacio_solo_con_veredicto"]
        )
    if "ponderacion_personalizada_activa" in mapa:
        cfg["ponderacion_personalizada_activa"] = _parsear_bool(
            mapa["ponderacion_personalizada_activa"], cfg["ponderacion_personalizada_activa"]
        )
    if "peso_estrategias" in mapa and mapa["peso_estrategias"]:
        cfg["peso_estrategias"] = float(mapa["peso_estrategias"])
    if "peso_indicadores" in mapa and mapa["peso_indicadores"]:
        cfg["peso_indicadores"] = float(mapa["peso_indicadores"])
    if "peso_flujo" in mapa and mapa["peso_flujo"]:
        cfg["peso_flujo"] = float(mapa["peso_flujo"])
    if "exigir_alineacion_mtf" in mapa:
        cfg["exigir_alineacion_mtf"] = _parsear_bool(
            mapa["exigir_alineacion_mtf"], cfg["exigir_alineacion_mtf"]
        )
    if "mtf_modo_seleccion" in mapa and mapa["mtf_modo_seleccion"] in ("Automático", "Manual"):
        cfg["mtf_modo_seleccion"] = mapa["mtf_modo_seleccion"]
    if "marcos_consenso_mtf" in mapa:
        cfg["marcos_consenso_mtf"] = _parsear_marcos_consenso(mapa["marcos_consenso_mtf"])
    if "consenso_mtf_estricto" in mapa:
        cfg["consenso_mtf_estricto"] = _parsear_bool(
            mapa["consenso_mtf_estricto"], cfg["consenso_mtf_estricto"]
        )
    if "ntfy_activo" in mapa:
        cfg["ntfy_activo"] = _parsear_bool(mapa["ntfy_activo"], cfg["ntfy_activo"])
    if "ntfy_alertar_resumen" in mapa:
        cfg["ntfy_alertar_resumen"] = _parsear_bool(
            mapa["ntfy_alertar_resumen"],
            cfg.get("ntfy_alertar_resumen", True),
        )
    if "ntfy_alertar_desaceleracion" in mapa:
        cfg["ntfy_alertar_desaceleracion"] = _parsear_bool(
            mapa["ntfy_alertar_desaceleracion"],
            cfg["ntfy_alertar_desaceleracion"],
        )
    for clave_aviso in ("ntfy_aviso_divergencia", "ntfy_alertar_senales"):
        if clave_aviso in mapa:
            cfg[clave_aviso] = _parsear_bool(mapa[clave_aviso], cfg.get(clave_aviso, False))
    if "ntfy_alertar_posiciones" in mapa:
        cfg["ntfy_alertar_posiciones"] = _parsear_bool(
            mapa["ntfy_alertar_posiciones"],
            cfg["ntfy_alertar_posiciones"],
        )
    if "ntfy_alertas_precio" in mapa:
        cfg["ntfy_alertas_precio"] = _parsear_bool(
            mapa["ntfy_alertas_precio"], cfg["ntfy_alertas_precio"]
        )
    for _k_bn in (
        "ntfy_movil_senales",
        "ntfy_movil_alertas",
        "browser_notif_senales",
        "browser_sonido_senales",
        "browser_notif_alertas",
        "browser_sonido_alertas",
    ):
        if _k_bn in mapa:
            cfg[_k_bn] = _parsear_bool(mapa[_k_bn], cfg[_k_bn])
    canales_avisos.emparejar(cfg, mapa)
    if "ntfy_tema" in mapa:
        cfg["ntfy_tema"] = mapa["ntfy_tema"]
    if "ntfy_alcance" in mapa and mapa["ntfy_alcance"] in ALCANCES_NTFY_VALIDOS:
        cfg["ntfy_alcance"] = mapa["ntfy_alcance"]
    if "ntfy_solo_favoritos" in mapa:
        cfg["ntfy_solo_favoritos"] = _parsear_bool(
            mapa["ntfy_solo_favoritos"], cfg["ntfy_solo_favoritos"]
        )
    if "ntfy_tipo_senal" in mapa and mapa["ntfy_tipo_senal"] in TIPOS_SENAL_NTFY_VALIDOS:
        cfg["ntfy_tipo_senal"] = mapa["ntfy_tipo_senal"]
    if "ntfy_tickers_especificos" in mapa:
        cfg["ntfy_tickers_especificos"] = _parsear_lista_tickers(
            mapa["ntfy_tickers_especificos"]
        )
    if "ntfy_reglas_tickers" in mapa:
        cfg["ntfy_reglas_tickers"] = _parsear_reglas_ntfy_tickers(
            mapa["ntfy_reglas_tickers"]
        )
    # Un CSV anterior no trae estas claves: heredan lo elegido para las señales (ya leído en cfg).
    cfg.update(
        alcances_avisos.normalizar_config(
            {
                **{k: v for k, v in cfg.items() if k not in alcances_avisos.CLAVES_CFG},
                **{k: mapa[k] for k in alcances_avisos.CLAVES_CFG if k in mapa},
            }
        )
    )
    cfg.update(
        movimientos_fuertes.normalizar_config(
            {k: mapa[k] for k in movimientos_fuertes.CLAVES_CFG if k in mapa}
        )
    )
    if "condiciones_cierre_default" in mapa:
        cfg["condiciones_cierre_default"] = _parsear_condiciones_cierre_default(
            mapa["condiciones_cierre_default"]
        )
    if (
        "premarket_universo_modo" in mapa
        and mapa["premarket_universo_modo"] in PREMARKET_UNIVERSOS_VALIDOS
    ):
        cfg["premarket_universo_modo"] = mapa["premarket_universo_modo"]
    if "premarket_tickers_extra" in mapa:
        cfg["premarket_tickers_extra"] = str(mapa["premarket_tickers_extra"]).strip()
    if (
        "premarket_filtro_dir" in mapa
        and mapa["premarket_filtro_dir"] in PREMARKET_DIRS_VALIDAS
    ):
        cfg["premarket_filtro_dir"] = mapa["premarket_filtro_dir"]
    if "premarket_filtro_gap_min" in mapa:
        cfg["premarket_filtro_gap_min"] = float(
            np.clip(
                _parsear_float(mapa["premarket_filtro_gap_min"], 0.0),
                0.0,
                50.0,
            )
        )
    if "premarket_filtro_vol_min" in mapa:
        cfg["premarket_filtro_vol_min"] = int(
            np.clip(
                _parsear_int(mapa["premarket_filtro_vol_min"], 0),
                0,
                50_000_000,
            )
        )
    if "premarket_solo_recomendados" in mapa:
        cfg["premarket_solo_recomendados"] = _parsear_bool(
            mapa["premarket_solo_recomendados"], False
        )
    if "alertas_precio_activas" in mapa:
        cfg["alertas_precio_activas"] = _parsear_lista_alertas(
            mapa["alertas_precio_activas"]
        )
    if "alertas_precio_disparadas" in mapa:
        cfg["alertas_precio_disparadas"] = _parsear_lista_alertas(
            mapa["alertas_precio_disparadas"]
        )
    if "grabar_senales" in mapa:
        cfg["grabar_senales"] = _parsear_bool(
            mapa["grabar_senales"], cfg["grabar_senales"]
        )
    for _k_alc in ("grabar_vivo_alcance", "grabar_retro_alcance"):
        if _k_alc in mapa and str(mapa[_k_alc]).strip() in (
            "Todos los activos",
            "Favoritos",
            "Activos específicos",
            alcance_sector.POR_SECTOR,
        ):
            cfg[_k_alc] = str(mapa[_k_alc]).strip()
    if "grabar_direccion" in mapa and str(mapa["grabar_direccion"]).strip() in (
        "Ambos",
        "Compras",
        "Ventas",
    ):
        cfg["grabar_direccion"] = str(mapa["grabar_direccion"]).strip()
    # Antes era la misma para las dos grabaciones: la del pasado empieza con la que hubiera.
    _dir_retro = str(mapa.get("grabar_retro_direccion", "")).strip()
    cfg["grabar_retro_direccion"] = (
        _dir_retro if _dir_retro in ("Ambos", "Compras", "Ventas") else cfg["grabar_direccion"]
    )
    for _k_tks in ("grabar_vivo_tickers", "grabar_retro_tickers"):
        if _k_tks in mapa:
            cfg[_k_tks] = _parsear_lista_tickers(mapa[_k_tks])
    # El Modo Replay nunca se restaura al iniciar: la app arranca siempre en vivo. Cualquier
    # pestaña puede haber guardado `modo_replay=True` (el autoguardado escribe la config completa)
    # y eso dejaba la app en Replay tras reiniciarla. Se conserva el último instante
    # guardado (`replay_ts_iso`) para que, al activar Replay a mano, vuelva a ese punto.
    cfg["modo_replay"] = False
    if "replay_ts_iso" in mapa:
        cfg["replay_ts_iso"] = str(mapa["replay_ts_iso"]).strip()
    if "replay_operaciones_ficticias" in mapa:
        cfg["replay_operaciones_ficticias"] = _parsear_bool(
            mapa["replay_operaciones_ficticias"],
            cfg["replay_operaciones_ficticias"],
        )
    if "contexto_macro_activo" in mapa:
        cfg["contexto_macro_activo"] = _parsear_bool(
            mapa["contexto_macro_activo"], cfg["contexto_macro_activo"]
        )
    if "escena_macro" in mapa and mapa["escena_macro"]:
        cfg["escena_macro"] = mapa["escena_macro"]
    if "modo_macro" in mapa and mapa["modo_macro"].upper() in ("NORMAL", "EVENTO_PROXIMO", "RIESGO_ON", "RIESGO_OFF"):
        cfg["modo_macro"] = mapa["modo_macro"].upper()
    if "sesgo_macro" in mapa and mapa["sesgo_macro"].upper() in ("NEUTRAL", "ALCISTA", "BAJISTA"):
        cfg["sesgo_macro"] = mapa["sesgo_macro"].upper()
    if "pausa_inmediata_noticia" in mapa:
        cfg["pausa_inmediata_noticia"] = _parsear_bool(
            mapa["pausa_inmediata_noticia"], cfg["pausa_inmediata_noticia"]
        )
    if "alcance_pausa_noticia" in mapa:
        alcance_csv = str(mapa["alcance_pausa_noticia"]).strip()
        if alcance_csv == "Todos los activos":
            cfg["alcance_pausa_noticia"] = "Todos los activos"
        elif alcance_csv in ("Solo activos indicados", "Tickers específicos"):
            cfg["alcance_pausa_noticia"] = "Solo activos indicados"
    if "tickers_pausa_noticia" in mapa:
        cfg["tickers_pausa_noticia"] = mapa["tickers_pausa_noticia"]
    if "bloquear_evento_macro" in mapa:
        cfg["bloquear_evento_macro"] = _parsear_bool(
            mapa["bloquear_evento_macro"], cfg["bloquear_evento_macro"]
        )
    if "ventana_macro_min" in mapa and mapa["ventana_macro_min"]:
        cfg["ventana_macro_min"] = int(float(mapa["ventana_macro_min"]))
    if "mult_evento_macro" in mapa and mapa["mult_evento_macro"]:
        cfg["mult_evento_macro"] = float(mapa["mult_evento_macro"])
    if "busqueda_direccional_1d" in mapa:
        cfg["busqueda_direccional_1d"] = (
            str(mapa["busqueda_direccional_1d"]).strip().lower() == "true"
        )
    if "modo_busqueda_1d" in mapa:
        modo_csv = str(mapa["modo_busqueda_1d"]).strip()
        if modo_csv in ("Solo compras", "Solo ventas", "A favor de 1D"):
            cfg["modo_busqueda_1d"] = modo_csv
    for _k_agot in (
        "deteccion_agotamiento_activa",
        "deteccion_desaceleracion_activa",
        "deteccion_divergencia_activa",
    ):
        if _k_agot in mapa:
            cfg[_k_agot] = _parsear_bool(mapa[_k_agot], cfg[_k_agot])
    if "sensibilidad_desaceleracion" in mapa:
        sens_csv = str(mapa["sensibilidad_desaceleracion"]).strip()
        if sens_csv in SENSIBILIDADES_DESACELERACION_VALIDAS:
            cfg["sensibilidad_desaceleracion"] = sens_csv
    for _k_abs in ("absorcion_impulso_activa", "absorcion_en_ventas", "pausa_sana_impulso_activa"):
        if _k_abs in mapa:
            cfg[_k_abs] = _parsear_bool(mapa[_k_abs], cfg[_k_abs])
    if "desac_al_bajar_umbral" in mapa:
        cfg["desac_al_bajar_umbral"] = _parsear_bool(
            mapa["desac_al_bajar_umbral"],
            cfg["desac_al_bajar_umbral"],
        )
    if "desac_umbral_bajar" in mapa and mapa["desac_umbral_bajar"]:
        cfg["desac_umbral_bajar"] = float(
            np.clip(float(mapa["desac_umbral_bajar"]), 2.0, 9.5)
        )
    for _k_conf in ("confirmacion_entrada_activa", "confirmacion_quiebre_activa", "etiqueta_neutral_lateral", "histeresis_activa"):
        if _k_conf in mapa:
            cfg[_k_conf] = _parsear_bool(mapa[_k_conf], cfg[_k_conf])
    if "histeresis_umbral_mantener" in mapa and str(mapa["histeresis_umbral_mantener"]).strip():
        try:
            cfg["histeresis_umbral_mantener"] = float(
                np.clip(float(mapa["histeresis_umbral_mantener"]), 1.0, 9.5)
            )
        except (TypeError, ValueError):
            pass
    if "confirmacion_senales_activa" in mapa:
        cfg["confirmacion_senales_activa"] = _parsear_bool(
            mapa["confirmacion_senales_activa"], cfg["confirmacion_senales_activa"]
        )
    else:
        cfg["confirmacion_senales_activa"] = bool(
            cfg["confirmacion_entrada_activa"]
            or cfg["confirmacion_quiebre_activa"]
            or cfg["histeresis_activa"]
        )
    for _k_conf in ("confirmacion_entrada_velas", "confirmacion_quiebre_velas"):
        if _k_conf in mapa and str(mapa[_k_conf]).strip():
            try:
                cfg[_k_conf] = int(np.clip(int(float(mapa[_k_conf])), 2, 5))
            except (TypeError, ValueError):
                pass
    if "desac_salida_personalizada_activa" in mapa:
        cfg["desac_salida_personalizada_activa"] = _parsear_bool(
            mapa["desac_salida_personalizada_activa"],
            cfg["desac_salida_personalizada_activa"],
        )
    if "desac_salida_por_confluencia" in mapa:
        cfg["desac_salida_por_confluencia"] = _parsear_bool(
            mapa["desac_salida_por_confluencia"],
            cfg["desac_salida_por_confluencia"],
        )
    if "desac_umbral_confluencia_salida" in mapa and mapa["desac_umbral_confluencia_salida"]:
        cfg["desac_umbral_confluencia_salida"] = float(
            np.clip(float(mapa["desac_umbral_confluencia_salida"]), 0.0, 10.0)
        )
    if "desac_salida_por_impulso" in mapa:
        cfg["desac_salida_por_impulso"] = _parsear_bool(
            mapa["desac_salida_por_impulso"],
            cfg["desac_salida_por_impulso"],
        )
    if "desac_umbral_impulso_salida" in mapa and mapa["desac_umbral_impulso_salida"]:
        cfg["desac_umbral_impulso_salida"] = float(
            np.clip(float(mapa["desac_umbral_impulso_salida"]), 0.0, 100.0)
        )
    if "eventos_macro" in mapa and mapa["eventos_macro"]:
        parsed_ev = json.loads(mapa["eventos_macro"])
        if isinstance(parsed_ev, list):
            cfg["eventos_macro"] = parsed_ev
    return cfg


def _leer_archivo(archivo_csv: str) -> pd.DataFrame:
    """El archivo tal cual. Si está ocupado un momento (otro proceso lo está cambiando), lo vuelve a intentar."""
    for intento in range(5):
        try:
            return pd.read_csv(archivo_csv, dtype=str, keep_default_na=False, encoding_errors="replace", on_bad_lines="skip")
        except OSError:
            if intento == 4:
                raise
            time.sleep(0.05)
    raise AssertionError


def _sin_valores_danados(mapa: dict[str, str]) -> dict[str, str]:
    """Quita los valores que no se entienden, para que solo ellos vuelvan a su valor por defecto y no todos los ajustes."""
    buenos = {}
    for k, v in mapa.items():
        try:
            configuracion_desde_mapa({k: v})
            buenos[k] = v
        except Exception:
            _LOGGER.warning("El ajuste «%s» guardado no se entiende; se usa su valor por defecto.", k)
    return buenos


def cargar_configuracion() -> dict:
    """Los ajustes guardados. Sin archivo, los de por defecto; si existe y no se puede leer, los últimos leídos o, si no hay,
    un OSError: nunca los de por defecto, que el siguiente guardado escribiría encima de los del usuario."""
    archivo_csv = ruta_csv()
    try:
        st = os.stat(archivo_csv)
    except FileNotFoundError:
        return _valores_por_defecto()
    clave = (archivo_csv, st.st_ino, st.st_mtime_ns, st.st_size)
    with _CFG_CACHE_LOCK:
        if _CFG_CACHE["clave"] == clave and isinstance(_CFG_CACHE["cfg"], dict):
            return copy.deepcopy(_CFG_CACHE["cfg"])

    cfg = _valores_por_defecto()
    try:
        df = _leer_archivo(archivo_csv)
        if df.empty or "parametro" not in df.columns or "valor" not in df.columns:
            return cfg

        mapa = {
            str(k).strip(): str(v).strip()
            for k, v in zip(df["parametro"], df["valor"])
            if str(k).strip()
        }

        try:
            cfg = configuracion_desde_mapa(mapa)
        except Exception:
            cfg = configuracion_desde_mapa(_sin_valores_danados(mapa))
    except OSError:
        with _CFG_CACHE_LOCK:
            previa = _CFG_CACHE["clave"]
            if isinstance(previa, tuple) and previa[0] == archivo_csv and isinstance(_CFG_CACHE["cfg"], dict):
                return copy.deepcopy(_CFG_CACHE["cfg"])
        raise
    except Exception:
        return _valores_por_defecto()

    with _CFG_CACHE_LOCK:
        _CFG_CACHE["clave"] = clave
        _CFG_CACHE["cfg"] = copy.deepcopy(cfg)
    return cfg


def guardar_claves(cambios: dict, *, session_state=None) -> str:
    """Guarda solo estas claves sobre la configuración del archivo: los demás cambios de la sesión que
    aún no se guardaron (sin pulsar «Guardar») no se escriben."""
    cfg = cargar_configuracion()
    cfg.update(copy.deepcopy(cambios))
    ruta = guardar_configuracion(cfg, session_state=session_state)
    if session_state is not None:
        inicial = session_state.get("cfg_inicial")
        if isinstance(inicial, dict):
            inicial.update(copy.deepcopy(cambios))
    return ruta


def guardar_configuracion(params: dict, *, session_state=None) -> str:
    ruta = Path(ruta_csv())
    ruta.parent.mkdir(parents=True, exist_ok=True)
    faltan = [k for k in ("config_por_marco", "eval_por_marco", "ntfy_por_marco") if k not in params]
    if faltan:
        # Sin los ajustes por marco, se conservan los guardados en vez de vaciarlos.
        guardada = cargar_configuracion()
        params = {**params, **{k: guardada[k] for k in faltan if k in guardada}}
    filas = filas_configuracion(params, session_state=session_state)
    escribir_texto_atomico(str(ruta), pd.DataFrame(filas).to_csv(index=False))
    return str(ruta)


def filas_configuracion(params: dict, efectos: bool = True, *, session_state=None) -> list[dict]:
    """Filas (parametro, valor) que se escriben en el archivo de configuración. Con `efectos=False` no
    toca la sesión: sirve para comparar lo que se guardaría con lo guardado (aviso de cambios)."""
    ss = session_state if session_state is not None else {}
    if "riesgo_pct_ui" in params and params["riesgo_pct_ui"] is not None:
        riesgo_pct_guardar = round(
            float(np.clip(float(params["riesgo_pct_ui"]), 0.1, 15.0)), 4
        )
    else:
        riesgo_raw = float(params["riesgo_pct"])
        if "slider_riesgo_pct" in ss and riesgo_raw <= 0.15:
            riesgo_pct_guardar = round(
                float(np.clip(float(ss["slider_riesgo_pct"]), 0.1, 15.0)),
                4,
            )
        elif riesgo_raw < 0.1:
            riesgo_pct_guardar = round(riesgo_raw * 100.0, 4)
        else:
            riesgo_pct_guardar = round(float(np.clip(riesgo_raw, 0.1, 15.0)), 4)

    exposicion_max_pct_val = float(
        np.clip(
            float(
                params.get(
                    "exposicion_max_pct",
                    ss.get(
                        "slider_exposicion_max_pct",
                        ss.get("mem_exposicion_max_pct", 50.0),
                    ),
                )
            ),
            10.0,
            100.0,
        )
    )
    permitir_frac_val = _parsear_bool(
        params.get(
            "permitir_fraccionadas",
            ss.get(
                "chk_acciones_fraccionadas",
                ss.get("mem_acciones_fraccionadas", False),
            ),
        ),
        False,
    )

    metodo_sl_val = normalizar_metodo_sl(
        params.get("metodo_sl", ss.get("metodo_sl_select", "ATR + Piso mínimo"))
    )

    mult_atr_sl_val = float(
        params.get("mult_atr_sl", ss.get("slider_mult_atr_sl", 1.50))
    )
    piso_sl_pct_val = float(
        params.get(
            "piso_sl_valor",
            params.get(
                "piso_sl_pct",
                ss.get(
                    "piso_sl_pct_input",
                    ss.get("slider_piso_sl_pct", 0.20),
                ),
            ),
        )
    )
    tipo_piso_sl_val = str(
        params.get(
            "tipo_piso_sl",
            ss.get(
                "tipo_piso_sl", ss.get("mem_tipo_piso_sl", "%")
            ),
        )
    ).strip()
    if tipo_piso_sl_val not in ("%", "$"):
        tipo_piso_sl_val = "%"

    sl_pct_fijo_val = float(
        params.get("sl_pct_fijo", ss.get("slider_sl_pct_fijo", 0.50))
    )
    lookback_sl_val = int(
        round(
            float(
                params.get(
                    "lookback_estructura_sl",
                    ss.get("slider_lookback_estructura_sl", 20),
                )
            )
        )
    )
    mult_rango_sl_val = float(
        params.get("mult_rango_sl", ss.get("slider_mult_rango_sl", 1.00))
    )
    tipo_delta_sl_val = str(
        params.get(
            "tipo_delta_sl",
            ss.get(
                "tipo_delta_sl", ss.get("mem_tipo_delta_sl", "%")
            ),
        )
    ).strip()
    if tipo_delta_sl_val not in ("%", "$"):
        tipo_delta_sl_val = "%"

    delta_sl_valor_val = float(
        params.get(
            "delta_sl_valor",
            ss.get(
                "delta_sl_valor",
                params.get("delta_sl_pct", ss.get("mem_delta_sl_valor", 0.10)),
            ),
        )
    )
    delta_sl_pct_val = (
        delta_sl_valor_val if tipo_delta_sl_val == "%" else 0.0
    )

    if efectos:
        # Actualiza memoria secundaria en sesión y cfg sin tocar keys de widgets ya instanciados
        ss["mem_exposicion_max_pct"] = exposicion_max_pct_val
        ss["mem_acciones_fraccionadas"] = permitir_frac_val
        ss["mem_metodo_sl"] = metodo_sl_val
        ss["mem_mult_atr_sl"] = mult_atr_sl_val
        ss["mem_piso_sl_pct"] = piso_sl_pct_val
        ss["mem_piso_sl_valor"] = piso_sl_pct_val
        ss["mem_tipo_piso_sl"] = tipo_piso_sl_val
        ss["mem_sl_pct_fijo"] = sl_pct_fijo_val
        ss["mem_lookback_estructura_sl"] = lookback_sl_val
        ss["mem_mult_rango_sl"] = mult_rango_sl_val
        ss["mem_delta_sl_valor"] = delta_sl_valor_val
        ss["mem_tipo_delta_sl"] = tipo_delta_sl_val
        ss["mem_delta_sl_pct"] = delta_sl_pct_val

        cfg_mem = ss.get("cfg_inicial")
        if isinstance(cfg_mem, dict):
            cfg_mem.update(
                {
                    "exposicion_max_pct": exposicion_max_pct_val,
                    "permitir_fraccionadas": permitir_frac_val,
                    "metodo_sl": metodo_sl_val,
                    "mult_atr_sl": mult_atr_sl_val,
                    "piso_sl_pct": piso_sl_pct_val,
                    "piso_sl_valor": piso_sl_pct_val,
                    "tipo_piso_sl": tipo_piso_sl_val,
                    "sl_pct_fijo": sl_pct_fijo_val,
                    "lookback_estructura_sl": lookback_sl_val,
                    "mult_rango_sl": mult_rango_sl_val,
                    "delta_sl_valor": delta_sl_valor_val,
                    "tipo_delta_sl": tipo_delta_sl_val,
                    "delta_sl_pct": delta_sl_pct_val,
                }
            )

    eventos_df = params.get("eventos_macro")
    if isinstance(eventos_df, pd.DataFrame):
        eventos_json = json.dumps(eventos_df.to_dict(orient="records"), ensure_ascii=False)
    elif isinstance(eventos_df, list):
        eventos_json = json.dumps(eventos_df, ensure_ascii=False)
    else:
        eventos_json = "[]"

    marcos_mtf = _parsear_marcos_consenso(
        params.get("marcos_consenso_mtf", ["5m", "15m", "1h"])
    )

    favoritos_raw = params.get("favoritos_ejecucion")
    if favoritos_raw is None:
        favoritos_raw = ss.get("favoritos_ejecucion", [])
    favoritos_guardar = _parsear_lista_tickers(favoritos_raw)

    filtro_modo_raw = params.get("filtro_filas_modo")
    if filtro_modo_raw is None and isinstance(params.get("filtro_filas"), dict):
        filtro_modo_raw = params["filtro_filas"].get("modo")
    if filtro_modo_raw is None:
        filtro_modo_raw = ss.get("filtro_filas_modo", "Todos los activos")
    filtro_modo_guardar = str(filtro_modo_raw).strip()
    if filtro_modo_guardar not in MODOS_FILTRO_FILAS_VALIDOS:
        filtro_modo_guardar = "Todos los activos"

    filtro_esp_raw = params.get("filtro_filas_especificos")
    if filtro_esp_raw is None and isinstance(params.get("filtro_filas"), dict):
        filtro_esp_raw = params["filtro_filas"].get("tickers")
    if filtro_esp_raw is None:
        filtro_esp_raw = ss.get("filtro_filas_especificos", [])
    filtro_esp_guardar = _parsear_lista_tickers(filtro_esp_raw)

    hm_activo_guardar = _parsear_bool(
        params.get(
            "hm_filtro_estados_activo",
            ss.get("hm_filtro_estados_activo", False),
        ),
        False,
    )
    hm_long_guardar = _parsear_bool(
        params.get(
            "hm_chk_long_alcista",
            ss.get("hm_chk_long_alcista", True),
        ),
        True,
    )
    hm_neutral_guardar = _parsear_bool(
        params.get(
            "hm_chk_neutral",
            ss.get("hm_chk_neutral", True),
        ),
        True,
    )
    hm_short_guardar = _parsear_bool(
        params.get(
            "hm_chk_short_bajista",
            ss.get("hm_chk_short_bajista", True),
        ),
        True,
    )
    hm_subconjuntos_raw = params.get(
        "hm_subconjuntos_estados",
        params.get("subconjuntos", ss.get("hm_subconjuntos_estados", [])),
    )
    hm_subconjuntos_guardar = normalizar_subconjuntos_hm(hm_subconjuntos_raw)

    ntfy_reglas_raw = params.get("ntfy_reglas_tickers")
    if ntfy_reglas_raw is None:
        ntfy_reglas_raw = ss.get("ntfy_reglas_tickers", {})
    ntfy_reglas_guardar = _parsear_reglas_ntfy_tickers(ntfy_reglas_raw)

    cond_pos_raw = params.get("condiciones_cierre_default")
    if cond_pos_raw is None:
        cond_pos_raw = ss.get("condiciones_cierre_default", CONDICIONES_CIERRE_DEFAULT)
    cond_pos_guardar = _parsear_condiciones_cierre_default(cond_pos_raw)

    ntfy_tickers_raw = params.get("ntfy_tickers_especificos")
    if ntfy_tickers_raw is None:
        ntfy_tickers_raw = list(ntfy_reglas_guardar.keys())
    ntfy_tickers_guardar = _parsear_lista_tickers(ntfy_tickers_raw)
    if not ntfy_tickers_guardar and ntfy_reglas_guardar:
        ntfy_tickers_guardar = list(ntfy_reglas_guardar.keys())

    alertas_activas_raw = params.get("alertas_precio_activas")
    if alertas_activas_raw is None:
        alertas_activas_raw = ss.get("alertas_precio_activas", [])
    alertas_activas_guardar = _parsear_lista_alertas(alertas_activas_raw)

    alertas_disparadas_raw = params.get("alertas_precio_disparadas")
    if alertas_disparadas_raw is None:
        alertas_disparadas_raw = ss.get("alertas_precio_disparadas", [])
    alertas_disparadas_guardar = _parsear_lista_alertas(alertas_disparadas_raw)

    mov_guardar = movimientos_fuertes.normalizar_config(
        {
            k: params.get(k, ss.get(k))
            for k in movimientos_fuertes.CLAVES_CFG
            if k in params or k in ss
        }
    )

    alcances_guardar = alcances_avisos.normalizar_config(
        {
            **params,
            **{
                k: params.get(k, ss.get(k))
                for k in alcances_avisos.CLAVES_CFG
                if k in params or k in ss
            },
        }
    )

    ntfy_alcance_val = str(params.get("ntfy_alcance", "General")).strip()
    if ntfy_alcance_val not in ALCANCES_NTFY_VALIDOS:
        ntfy_alcance_val = "Solo favoritos" if bool(params.get("ntfy_solo_favoritos", False)) else "General"

    ntfy_tipo_senal_val = str(params.get("ntfy_tipo_senal", "Ambas")).strip()
    if ntfy_tipo_senal_val not in TIPOS_SENAL_NTFY_VALIDOS:
        ntfy_tipo_senal_val = "Ambas"

    filas = [
        {
            "parametro": "busqueda_direccional_1d",
            "valor": str(bool(params.get("busqueda_direccional_1d", False))),
        },
        {
            "parametro": "modo_busqueda_1d",
            "valor": str(
                params.get("modo_busqueda_1d", "Solo compras")
                if params.get("modo_busqueda_1d")
                in ("Solo compras", "Solo ventas", "A favor de 1D")
                else "Solo compras"
            ),
        },
        {"parametro": "marco", "valor": params["marco"]},
        {
            "parametro": "config_por_marco",
            "valor": json.dumps(params.get("config_por_marco") or {}, ensure_ascii=False, default=str),
        },
        {
            "parametro": "eval_por_marco",
            "valor": json.dumps(params.get("eval_por_marco") or {}, ensure_ascii=False, default=str),
        },
        {
            "parametro": "ntfy_por_marco",
            "valor": json.dumps(params.get("ntfy_por_marco") or {}, ensure_ascii=False, default=str),
        },
        {
            "parametro": "ntfy_marcos_vigilados",
            "valor": ",".join(str(m) for m in (params.get("ntfy_marcos_vigilados") or [])),
        },
        {"parametro": "auto_refresh", "valor": str(bool(params["auto_refresh"]))},
        {
            "parametro": "auto_guardar_config",
            "valor": str(
                bool(
                    params.get(
                        "auto_guardar_config",
                        ss.get("toggle_auto_guardar_config", False),
                    )
                )
            ),
        },
        {
            "parametro": "cache_precargada",
            "valor": str(
                bool(
                    params.get(
                        "cache_precargada",
                        ss.get("toggle_cache_precargada", False),
                    )
                )
            ),
        },
        {
            "parametro": "solo_velas_cerradas",
            "valor": str(
                bool(
                    params.get(
                        "solo_velas_cerradas",
                        ss.get(
                            "toggle_solo_velas_cerradas",
                            getattr(config, "EVALUAR_SOLO_VELAS_CERRADAS", True),
                        ),
                    )
                )
            ),
        },
        {
            "parametro": "sync_buffer_seg",
            "valor": str(
                int(
                    np.clip(
                        int(
                            params.get(
                                "sync_buffer_seg",
                                ss.get(
                                    "num_sync_buffer_seg",
                                    getattr(config, "SYNC_BUFFER_CIERRE_SEG", 15),
                                ),
                            )
                        ),
                        5,
                        60,
                    )
                )
            ),
        },
        {"parametro": "horario_extendido", "valor": str(bool(params.get("horario_extendido", False)))},
        {"parametro": "tickers", "valor": ",".join(params["tickers"])},
        {"parametro": "favoritos_ejecucion", "valor": ",".join(favoritos_guardar)},
        {"parametro": "filtro_filas_modo", "valor": filtro_modo_guardar},
        {"parametro": "filtro_filas_especificos", "valor": ",".join(filtro_esp_guardar)},
        *(
            {"parametro": k, "valor": ",".join(alcance_sector.normalizar(params.get(k, ss.get(k))))}
            for k in alcance_sector.CLAVES_CFG
        ),
        {"parametro": "hm_filtro_estados_activo", "valor": str(hm_activo_guardar)},
        {"parametro": "hm_chk_long_alcista", "valor": str(hm_long_guardar)},
        {"parametro": "hm_chk_neutral", "valor": str(hm_neutral_guardar)},
        {"parametro": "hm_chk_short_bajista", "valor": str(hm_short_guardar)},
        {
            "parametro": "hm_subconjuntos_estados",
            "valor": json.dumps(hm_subconjuntos_guardar, ensure_ascii=False),
        },
        {
            "parametro": "hm_orden_metricas",
            "valor": str(
                params.get(
                    "hm_orden_metricas",
                    ss.get("hm_orden_metricas", "Sin ordenamiento"),
                )
                or "Sin ordenamiento"
            ),
        },
        *[
            {
                "parametro": _meta_tc["clave_cfg"],
                "valor": json.dumps(
                    leer_estado_menu_tabla_desde_dict(
                        _tkey_tc,
                        session_state=ss,
                        fallback=params.get(_meta_tc["clave_cfg"]),
                    ),
                    ensure_ascii=False,
                ),
            }
            for _tkey_tc, _meta_tc in TABLAS_CON_MENU.items()
        ],
        {
            "parametro": columnas_radar.CLAVE,
            "valor": json.dumps(columnas_radar.normalizar(params.get(columnas_radar.CLAVE)), ensure_ascii=False),
        },
        {
            "parametro": "gestion_riesgo_activa",
            "valor": str(
                bool(
                    params.get(
                        "gestion_riesgo_activa",
                        ss.get("chk_gestion_riesgo_activa", True),
                    )
                )
            ),
        },
        {"parametro": "capital", "valor": str(float(params["capital"]))},
        {"parametro": "riesgo_pct", "valor": str(riesgo_pct_guardar)},
        {"parametro": "ratio_rr", "valor": str(float(params["ratio_rr"]))},
        {"parametro": "exposicion_max_pct", "valor": str(exposicion_max_pct_val)},
        {"parametro": "permitir_fraccionadas", "valor": str(permitir_frac_val)},
        {"parametro": "apalancamiento_divisas", "valor": str(float(params.get("apalancamiento_divisas") or pares.APALANCAMIENTO))},
        {"parametro": "metodo_sl", "valor": metodo_sl_val},
        {"parametro": "mult_atr_sl", "valor": str(mult_atr_sl_val)},
        {"parametro": "piso_sl_pct", "valor": str(piso_sl_pct_val)},
        {"parametro": "piso_sl_valor", "valor": str(piso_sl_pct_val)},
        {"parametro": "tipo_piso_sl", "valor": tipo_piso_sl_val},
        {"parametro": "sl_pct_fijo", "valor": str(sl_pct_fijo_val)},
        {"parametro": "lookback_estructura_sl", "valor": str(lookback_sl_val)},
        {
            "parametro": "limite_perdida_diaria_activo",
            "valor": str(
                bool(
                    params.get(
                        "limite_perdida_diaria_activo",
                        ss.get("chk_limite_perdida_diaria", False),
                    )
                )
            ),
        },
        {
            "parametro": "limite_perdida_diaria_tipo",
            "valor": str(
                params.get(
                    "limite_perdida_diaria_tipo",
                    ss.get("sel_limite_perdida_diaria_tipo", "%"),
                )
            ),
        },
        {
            "parametro": "limite_perdida_diaria_valor",
            "valor": str(
                float(
                    params.get(
                        "limite_perdida_diaria_valor",
                        ss.get("num_limite_perdida_diaria_valor", 2.0),
                    )
                )
            ),
        },
        {
            "parametro": "limite_perdidas_seguidas",
            "valor": str(
                int(
                    params.get(
                        "limite_perdidas_seguidas",
                        ss.get("num_limite_perdidas_seguidas", 0),
                    )
                )
            ),
        },
        {
            "parametro": "limite_operaciones_dia",
            "valor": str(int(params.get("limite_operaciones_dia", 0) or 0)),
        },
        {
            "parametro": "pausa_perdidas_seguidas",
            "valor": str(int(params.get("pausa_perdidas_seguidas", 0) or 0)),
        },
        {
            "parametro": "pausa_minutos",
            "valor": str(int(params.get("pausa_minutos", 30) or 30)),
        },
        {
            "parametro": "entrada_por_partes",
            "valor": str(bool(params.get("entrada_por_partes", True))),
        },
        {
            "parametro": "salida_por_partes",
            "valor": str(bool(params.get("salida_por_partes", True))),
        },
        {
            "parametro": "escalonar_con_probabilidad",
            "valor": str(bool(params.get("escalonar_con_probabilidad", True))),
        },
        {
            "parametro": "pct_riesgo_correlacionado",
            "valor": str(int(params.get("pct_riesgo_correlacionado", 60) or 0)),
        },
        {
            "parametro": "limite_perdida_incluir_flotante",
            "valor": str(
                bool(
                    params.get(
                        "limite_perdida_incluir_flotante",
                        ss.get("chk_limite_perdida_incluir_flotante", True),
                    )
                )
            ),
        },
        {"parametro": "mult_rango_sl", "valor": str(mult_rango_sl_val)},
        {"parametro": "delta_sl_pct", "valor": str(delta_sl_pct_val)},
        {"parametro": "delta_sl_valor", "valor": str(delta_sl_valor_val)},
        {"parametro": "tipo_delta_sl", "valor": tipo_delta_sl_val},
        {
            "parametro": "usar_umbral_personalizado",
            "valor": str(
                bool(
                    params.get(
                        "usar_umbral_personalizado",
                        params.get("umbral_confluencia_habilitado", False),
                    )
                )
            ),
        },
        {
            "parametro": "umbral_confluencia_habilitado",
            "valor": str(
                bool(
                    params.get(
                        "usar_umbral_personalizado",
                        params.get("umbral_confluencia_habilitado", False),
                    )
                )
            ),
        },
        {
            "parametro": "umbral_veredicto",
            "valor": str(
                float(
                    params.get(
                        "umbral_slider_guardado",
                        params.get("umbral_veredicto", 7.0),
                    )
                )
            ),
        },
        {"parametro": "periodo", "valor": str(params["periodo"])},
        {"parametro": "filtros_combustible_activos", "valor": str(bool(params.get("filtros_combustible_activos", False)))},
        {"parametro": "rvol_min_senal", "valor": str(float(params.get("rvol_min_senal", 1.10)))},
        {"parametro": "rvol_min_ruptura", "valor": str(float(params.get("rvol_min_ruptura", 1.25)))},
        {"parametro": "rango_orb_min_pct", "valor": str(float(params.get("rango_orb_min_pct", 0.25)))},
        {
            "parametro": "chasing_chop_activo",
            "valor": str(bool(params.get("chasing_chop_activo", True))),
        },
        {
            "parametro": "filtro_anti_chasing",
            "valor": str(
                bool(
                    params.get(
                        "filtro_anti_chasing_guardado",
                        params.get("filtro_anti_chasing", True),
                    )
                )
            ),
        },
        {"parametro": "max_ext_vwap_atr", "valor": str(float(params.get("max_ext_vwap_atr", 2.50)))},
        {
            "parametro": "filtro_regimen_chop",
            "valor": str(
                bool(
                    params.get(
                        "filtro_regimen_chop_guardado",
                        params.get("filtro_regimen_chop", True),
                    )
                )
            ),
        },
        {
            "parametro": "moduladores_confluencia_activos",
            "valor": str(
                bool(params.get("moduladores_confluencia_activos", True))
            ),
        },
        {
            "parametro": "mod_confluencia_regimen",
            "valor": str(
                bool(
                    params.get(
                        "mod_confluencia_regimen_guardado",
                        params.get(
                            "mod_confluencia_regimen",
                            params.get("mult_estructura_activo", True),
                        ),
                    )
                )
            ),
        },
        {
            "parametro": "mod_confluencia_setup",
            "valor": str(
                bool(
                    params.get(
                        "mod_confluencia_setup_guardado",
                        params.get(
                            "mod_confluencia_setup",
                            params.get("mult_estructura_activo", True),
                        ),
                    )
                )
            ),
        },
        {
            "parametro": "mod_confluencia_rvol",
            "valor": str(
                bool(
                    params.get(
                        "mod_confluencia_rvol_guardado",
                        params.get("mod_confluencia_rvol", True),
                    )
                )
            ),
        },
        {
            "parametro": "mod_confluencia_ext_espacio",
            "valor": str(
                bool(
                    params.get(
                        "mod_confluencia_ext_espacio_guardado",
                        params.get("mod_confluencia_ext_espacio", True),
                    )
                )
            ),
        },
        {
            "parametro": "mult_estructura_activo",
            "valor": str(
                bool(
                    params.get("moduladores_confluencia_activos", True)
                    and (
                        params.get(
                            "mod_confluencia_regimen",
                            params.get("mult_estructura_activo", True),
                        )
                        or params.get(
                            "mod_confluencia_setup",
                            params.get("mult_estructura_activo", True),
                        )
                    )
                )
            ),
        },
        {
            "parametro": "filtro_calidad_vela",
            "valor": str(
                bool(
                    params.get(
                        "filtro_calidad_vela_guardado",
                        params.get("filtro_calidad_vela", True),
                    )
                )
            ),
        },
        {
            "parametro": "espacio_niveles_activo",
            "valor": str(bool(params.get("espacio_niveles_activo", True))),
        },
        {
            "parametro": "filtro_espacio_niveles",
            "valor": str(
                bool(
                    params.get(
                        "filtro_espacio_niveles_guardado",
                        params.get("filtro_espacio_niveles", True),
                    )
                )
            ),
        },
        {"parametro": "espacio_min_tp_pct", "valor": str(float(params.get("espacio_min_tp_pct", 50.0)))},
        {"parametro": "espacio_min_atr", "valor": str(float(params.get("espacio_min_atr", 1.50)))},
        {
            "parametro": "objetivo_r_calibracion",
            "valor": str(
                float(
                    ss.get(
                        "mem_calibracion_objetivo_r",
                        params.get("objetivo_r_calibracion", 1.0),
                    )
                )
            ),
        },
        {
            "parametro": "modo_interfaz",
            "valor": str(params.get("modo_interfaz", "Avanzado") or "Avanzado"),
        },
        {
            "parametro": "basico_marcos_avanzado",
            "valor": ",".join(str(m) for m in (params.get("basico_marcos_avanzado") or [])),
        },
        # Ajustes de cada modo guardados aparte al cambiar de modo (nucleo/perfiles_modo.py).
        {
            "parametro": "perfil_avanzado",
            "valor": json.dumps(params.get("perfil_avanzado") or {}, ensure_ascii=False, default=str),
        },
        {
            "parametro": "perfil_basico",
            "valor": json.dumps(params.get("perfil_basico") or {}, ensure_ascii=False, default=str),
        },
        {
            "parametro": "prob_ajuste_factores",
            "valor": str(bool(params.get("prob_ajuste_factores", True))),
        },
        {
            "parametro": "sl_cfg_calibracion",
            "valor": json.dumps(
                ss.get(
                    "mem_sl_cfg_calibracion",
                    params.get("sl_cfg_calibracion"),
                ),
                ensure_ascii=False,
                sort_keys=True,
            )
            if isinstance(
                ss.get(
                    "mem_sl_cfg_calibracion",
                    params.get("sl_cfg_calibracion"),
                ),
                dict,
            )
            else "",
        },
        {
            "parametro": "espacio_solo_con_veredicto",
            "valor": str(
                bool(
                    params.get(
                        "espacio_solo_con_veredicto_guardado",
                        params.get("espacio_solo_con_veredicto", False),
                    )
                )
            ),
        },
        {
            "parametro": "espacio_incluir_orb",
            "valor": str(
                bool(
                    params.get(
                        "espacio_incluir_orb_guardado",
                        params.get("espacio_incluir_orb", True),
                    )
                )
            ),
        },
        {"parametro": "ponderacion_personalizada_activa", "valor": str(bool(params.get("ponderacion_personalizada_activa", False)))},
        {"parametro": "peso_estrategias", "valor": str(float(params.get("peso_estrategias", 0.50)))},
        {"parametro": "peso_indicadores", "valor": str(float(params.get("peso_indicadores", 0.30)))},
        {"parametro": "peso_flujo", "valor": str(float(params.get("peso_flujo", 0.20)))},
        {"parametro": "exigir_alineacion_mtf", "valor": str(bool(params.get("exigir_alineacion_mtf", True)))},
        {"parametro": "mtf_modo_seleccion", "valor": str(params.get("mtf_modo_seleccion", "Automático"))},
        {"parametro": "marcos_consenso_mtf", "valor": ",".join(marcos_mtf)},
        {"parametro": "consenso_mtf_estricto", "valor": str(bool(params.get("consenso_mtf_estricto", True)))},
        {"parametro": "ntfy_activo", "valor": str(bool(params.get("ntfy_activo", True)))},
        {
            "parametro": "ntfy_alertar_resumen",
            "valor": str(
                bool(
                    params.get(
                        "ntfy_alertar_resumen",
                        ss.get("ntfy_alertar_resumen", True),
                    )
                )
            ),
        },
        {
            "parametro": "ntfy_alertar_desaceleracion",
            "valor": str(
                bool(
                    params.get(
                        "ntfy_alertar_desaceleracion",
                        ss.get("ntfy_alertar_desaceleracion", True),
                    )
                )
            ),
        },
        *[
            {
                "parametro": clave_aviso,
                "valor": str(
                    bool(params.get(clave_aviso, ss.get(clave_aviso, False)))
                ),
            }
            for clave_aviso in ("ntfy_aviso_divergencia",)
        ],
        {
            "parametro": "ntfy_alertar_posiciones",
            "valor": str(
                bool(
                    params.get(
                        "ntfy_alertar_posiciones",
                        ss.get("ntfy_alertar_posiciones", True),
                    )
                )
            ),
        },
        {
            "parametro": "deteccion_agotamiento_activa",
            "valor": str(
                bool(
                    params.get(
                        "deteccion_agotamiento_activa",
                        ss.get("mem_deteccion_agotamiento_activa", True),
                    )
                )
            ),
        },
        {
            # Se guarda la casilla tal como la dejó el usuario (no el valor efectivo con la maestra).
            "parametro": "deteccion_desaceleracion_activa",
            "valor": str(
                bool(
                    params.get(
                        "deteccion_desaceleracion_activa_guardado",
                        params.get(
                            "deteccion_desaceleracion_activa",
                            ss.get("mem_deteccion_desaceleracion", True),
                        ),
                    )
                )
            ),
        },
        {
            "parametro": "deteccion_divergencia_activa",
            "valor": str(
                bool(
                    params.get(
                        "deteccion_divergencia_activa_guardado",
                        params.get(
                            "deteccion_divergencia_activa",
                            ss.get("chk_deteccion_divergencia_activa", True),
                        ),
                    )
                )
            ),
        },
        {
            "parametro": "sensibilidad_desaceleracion",
            "valor": str(
                params.get(
                    "sensibilidad_desaceleracion",
                    ss.get(
                        "radio_sensibilidad_desaceleracion", "Balanceada"
                    ),
                )
            ),
        },
        *[
            {
                "parametro": _k_abs,
                "valor": str(bool(params.get(_k_abs, ss.get(f"chk_{_k_abs}", ss.get(f"mem_{_k_abs}", _def_abs))))),
            }
            for _k_abs, _def_abs in (("absorcion_impulso_activa", True), ("absorcion_en_ventas", False), ("pausa_sana_impulso_activa", True))
        ],
        {
            "parametro": "desac_al_bajar_umbral",
            "valor": str(
                bool(
                    params.get(
                        "desac_al_bajar_umbral",
                        ss.get(
                            "chk_desac_al_bajar_umbral",
                            ss.get("mem_desac_al_bajar_umbral", False),
                        ),
                    )
                )
            ),
        },
        {
            "parametro": "desac_umbral_bajar",
            "valor": str(
                float(
                    np.clip(
                        float(
                            params.get(
                                "desac_umbral_bajar",
                                ss.get(
                                    "slider_desac_umbral_bajar",
                                    ss.get("mem_desac_umbral_bajar", 7.0),
                                ),
                            )
                        ),
                        2.0,
                        9.5,
                    )
                )
            ),
        },
        *[
            {
                "parametro": _k_conf,
                "valor": str(bool(params.get(f"{_k_conf}_guardado", params.get(_k_conf, ss.get(f"chk_{_k_conf}", ss.get(f"mem_{_k_conf}", False)))))),
            }
            for _k_conf in ("confirmacion_senales_activa", "confirmacion_entrada_activa", "confirmacion_quiebre_activa", "etiqueta_neutral_lateral", "ignorar_saltos_indicadores", "histeresis_activa")
        ],
        {
            "parametro": "histeresis_umbral_mantener",
            "valor": str(
                float(
                    np.clip(
                        float(
                            params.get(
                                "histeresis_umbral_mantener",
                                ss.get("mem_histeresis_umbral_mantener", 4.0),
                            )
                        ),
                        1.0,
                        9.5,
                    )
                )
            ),
        },
        *[
            {
                "parametro": _k_conf,
                "valor": str(int(np.clip(int(params.get(_k_conf, ss.get(f"slider_{_k_conf}", ss.get(f"mem_{_k_conf}", 2)))), 2, 5))),
            }
            for _k_conf in ("confirmacion_entrada_velas", "confirmacion_quiebre_velas")
        ],
        {
            "parametro": "desac_salida_personalizada_activa",
            "valor": str(
                bool(
                    params.get(
                        "desac_salida_personalizada_activa",
                        ss.get("chk_desac_salida_activa", False),
                    )
                )
            ),
        },
        {
            "parametro": "desac_salida_por_confluencia",
            "valor": str(
                bool(
                    params.get(
                        "desac_salida_por_confluencia",
                        ss.get("mem_desac_salida_por_confluencia", True),
                    )
                )
            ),
        },
        {
            "parametro": "desac_umbral_confluencia_salida",
            "valor": str(
                float(
                    params.get(
                        "desac_umbral_confluencia_salida",
                        ss.get("mem_desac_umbral_confluencia_salida", 2.0),
                    )
                )
            ),
        },
        {
            "parametro": "desac_salida_por_impulso",
            "valor": str(
                bool(
                    params.get(
                        "desac_salida_por_impulso",
                        ss.get("mem_desac_salida_por_impulso", True),
                    )
                )
            ),
        },
        {
            "parametro": "desac_umbral_impulso_salida",
            "valor": str(
                float(
                    params.get(
                        "desac_umbral_impulso_salida",
                        ss.get("mem_desac_umbral_impulso_salida", 20.0),
                    )
                )
            ),
        },
        {
            "parametro": "ntfy_alertas_precio",
            "valor": str(
                bool(
                    params.get(
                        "ntfy_alertas_precio",
                        ss.get("ntfy_alertas_precio", True),
                    )
                )
            ),
        },
        {
            "parametro": "ntfy_movil_senales",
            "valor": str(
                bool(
                    params.get(
                        "ntfy_movil_senales",
                        ss.get("ntfy_movil_senales", True),
                    )
                )
            ),
        },
        {
            "parametro": "ntfy_movil_alertas",
            "valor": str(
                bool(
                    params.get(
                        "ntfy_movil_alertas",
                        ss.get("ntfy_movil_alertas", True),
                    )
                )
            ),
        },
        {
            "parametro": "browser_notif_senales",
            "valor": str(
                bool(
                    params.get(
                        "browser_notif_senales",
                        ss.get("browser_notif_senales", False),
                    )
                )
            ),
        },
        {
            "parametro": "browser_sonido_senales",
            "valor": str(
                bool(
                    params.get(
                        "browser_sonido_senales",
                        ss.get(
                            "_mem_browser_sonido_senales",
                            ss.get("browser_sonido_senales", True),
                        ),
                    )
                )
            ),
        },
        {
            "parametro": "browser_notif_alertas",
            "valor": str(
                bool(
                    params.get(
                        "browser_notif_alertas",
                        ss.get("browser_notif_alertas", False),
                    )
                )
            ),
        },
        {
            "parametro": "browser_sonido_alertas",
            "valor": str(
                bool(
                    params.get(
                        "browser_sonido_alertas",
                        ss.get(
                            "_mem_browser_sonido_alertas",
                            ss.get("browser_sonido_alertas", True),
                        ),
                    )
                )
            ),
        },
        {"parametro": "ntfy_tema", "valor": str(params.get("ntfy_tema", "")).strip()},
        {"parametro": "ntfy_alcance", "valor": ntfy_alcance_val},
        {"parametro": "ntfy_solo_favoritos", "valor": str(bool(ntfy_alcance_val == "Solo favoritos"))},
        {"parametro": "ntfy_tipo_senal", "valor": ntfy_tipo_senal_val},
        {"parametro": "ntfy_tickers_especificos", "valor": ",".join(ntfy_tickers_guardar)},
        {
            "parametro": "ntfy_reglas_tickers",
            "valor": json.dumps(ntfy_reglas_guardar, ensure_ascii=False),
        },
        {
            "parametro": "ntfy_alertar_senales",
            "valor": str(
                bool(params.get("ntfy_alertar_senales", ss.get("ntfy_alertar_senales", True)))
            ),
        },
        *(
            {"parametro": k, "valor": ",".join(v) if isinstance(v, list) else str(v)}
            for k, v in alcances_guardar.items()
        ),
        {"parametro": "ntfy_mov_activo", "valor": str(mov_guardar["ntfy_mov_activo"])},
        {"parametro": "ntfy_mov_direccion", "valor": mov_guardar["ntfy_mov_direccion"]},
        {"parametro": "ntfy_mov_marcos", "valor": json.dumps(mov_guardar["ntfy_mov_marcos"])},
        {"parametro": "ntfy_mov_pct", "valor": json.dumps(mov_guardar["ntfy_mov_pct"])},
        {"parametro": "ntfy_mov_alcance", "valor": mov_guardar["ntfy_mov_alcance"]},
        {"parametro": "ntfy_mov_tickers", "valor": ",".join(mov_guardar["ntfy_mov_tickers"])},
        {"parametro": "ntfy_mov_sectores", "valor": ",".join(mov_guardar["ntfy_mov_sectores"])},
        {
            "parametro": "condiciones_cierre_default",
            "valor": json.dumps(cond_pos_guardar, ensure_ascii=False),
        },
        {
            "parametro": "premarket_universo_modo",
            "valor": (
                str(
                    params.get(
                        "premarket_universo_modo",
                        ss.get(
                            "premarket_universo_modo",
                            ss.get(
                                "_mem_premarket_universo_modo",
                                "Radar + Líderes líquidos (~35)",
                            ),
                        ),
                    )
                ).strip()
                if str(
                    params.get(
                        "premarket_universo_modo",
                        ss.get(
                            "premarket_universo_modo",
                            ss.get(
                                "_mem_premarket_universo_modo",
                                "Radar + Líderes líquidos (~35)",
                            ),
                        ),
                    )
                ).strip()
                in PREMARKET_UNIVERSOS_VALIDOS
                else "Radar + Líderes líquidos (~35)"
            ),
        },
        {
            "parametro": "premarket_tickers_extra",
            "valor": str(
                params.get(
                    "premarket_tickers_extra",
                    ss.get(
                        "premarket_tickers_extra",
                        ss.get("_mem_premarket_tickers_extra", ""),
                    ),
                )
                or ""
            ).strip(),
        },
        {
            "parametro": "premarket_filtro_dir",
            "valor": (
                str(
                    params.get(
                        "premarket_filtro_dir",
                        ss.get(
                            "premarket_filtro_dir",
                            ss.get("_mem_premarket_filtro_dir", "Todos"),
                        ),
                    )
                ).strip()
                if str(
                    params.get(
                        "premarket_filtro_dir",
                        ss.get(
                            "premarket_filtro_dir",
                            ss.get("_mem_premarket_filtro_dir", "Todos"),
                        ),
                    )
                ).strip()
                in PREMARKET_DIRS_VALIDAS
                else "Todos"
            ),
        },
        {
            "parametro": "premarket_filtro_gap_min",
            "valor": str(
                float(
                    np.clip(
                        _parsear_float(
                            params.get(
                                "premarket_filtro_gap_min",
                                ss.get(
                                    "premarket_filtro_gap_min",
                                    ss.get(
                                        "_mem_premarket_filtro_gap_min", 0.0
                                    ),
                                ),
                            ),
                            0.0,
                        ),
                        0.0,
                        50.0,
                    )
                )
            ),
        },
        {
            "parametro": "premarket_filtro_vol_min",
            "valor": str(
                int(
                    np.clip(
                        _parsear_int(
                            params.get(
                                "premarket_filtro_vol_min",
                                ss.get(
                                    "premarket_filtro_vol_min",
                                    ss.get(
                                        "_mem_premarket_filtro_vol_min", 0
                                    ),
                                ),
                            ),
                            0,
                        ),
                        0,
                        50_000_000,
                    )
                )
            ),
        },
        {
            "parametro": "premarket_solo_recomendados",
            "valor": str(
                bool(
                    params.get(
                        "premarket_solo_recomendados",
                        ss.get(
                            "premarket_solo_recomendados",
                            ss.get(
                                "_mem_premarket_solo_recomendados", False
                            ),
                        ),
                    )
                )
            ),
        },
        {
            "parametro": "alertas_precio_activas",
            "valor": json.dumps(alertas_activas_guardar, ensure_ascii=False),
        },
        {
            "parametro": "alertas_precio_disparadas",
            "valor": json.dumps(alertas_disparadas_guardar, ensure_ascii=False),
        },
        {
            "parametro": "grabar_senales",
            "valor": str(
                bool(
                    params.get(
                        "grabar_senales",
                        ss.get("toggle_grabar_senales", False),
                    )
                )
            ),
        },
        {
            "parametro": "grabar_vivo_alcance",
            "valor": str(
                params.get(
                    "grabar_vivo_alcance",
                    ss.get("_mem_grabar_vivo_alcance", "Todos los activos"),
                )
                or "Todos los activos"
            ),
        },
        {
            "parametro": "grabar_vivo_tickers",
            "valor": ",".join(
                dict.fromkeys(
                    str(t).strip().upper()
                    for t in (
                        params.get(
                            "grabar_vivo_tickers",
                            ss.get("_mem_grabar_vivo_tickers", []),
                        )
                        or []
                    )
                    if str(t).strip()
                )
            ),
        },
        {
            "parametro": "grabar_retro_alcance",
            "valor": str(
                params.get(
                    "grabar_retro_alcance",
                    ss.get("_mem_grabar_retro_alcance", "Todos los activos"),
                )
                or "Todos los activos"
            ),
        },
        {
            "parametro": "grabar_retro_tickers",
            "valor": ",".join(
                dict.fromkeys(
                    str(t).strip().upper()
                    for t in (
                        params.get(
                            "grabar_retro_tickers",
                            ss.get("_mem_grabar_retro_tickers", []),
                        )
                        or []
                    )
                    if str(t).strip()
                )
            ),
        },
        {
            "parametro": "grabar_direccion",
            "valor": str(
                params.get(
                    "grabar_direccion",
                    ss.get("_mem_grabar_direccion", "Ambos"),
                )
                or "Ambos"
            ),
        },
        {
            "parametro": "grabar_retro_direccion",
            "valor": str(params.get("grabar_retro_direccion", params.get("grabar_direccion")) or "Ambos"),
        },
        {
            "parametro": "modo_replay",
            "valor": str(
                bool(
                    params.get(
                        "modo_replay",
                        ss.get("toggle_modo_replay", False),
                    )
                )
            ),
        },
        {
            "parametro": "replay_ts_iso",
            "valor": (
                str(
                    params.get(
                        "replay_ts_iso",
                        ss.get("replay_ts_iso", ""),
                    )
                    or ""
                ).strip()
                if bool(
                    params.get(
                        "modo_replay",
                        ss.get("toggle_modo_replay", False),
                    )
                )
                else ""
            ),
        },
        {
            "parametro": "replay_operaciones_ficticias",
            "valor": str(
                bool(
                    params.get(
                        "replay_operaciones_ficticias",
                        ss.get(
                            "chk_replay_operaciones_ficticias",
                            ss.get(
                                "_mem_replay_operaciones_ficticias", False
                            ),
                        ),
                    )
                )
            ),
        },
        {
            "parametro": "contexto_macro_activo",
            "valor": str(
                bool(
                    params.get(
                        "contexto_macro_activo",
                        ss.get("chk_contexto_macro_activo", True),
                    )
                )
            ),
        },
        {"parametro": "escena_macro", "valor": str(params.get("escena_macro", "Día normal"))},
        {"parametro": "modo_macro", "valor": str(params.get("modo_macro", "NORMAL"))},
        {"parametro": "sesgo_macro", "valor": str(params.get("sesgo_macro", "NEUTRAL"))},
        {"parametro": "pausa_inmediata_noticia", "valor": str(bool(params.get("pausa_inmediata_noticia", False)))},
        {"parametro": "alcance_pausa_noticia", "valor": str(params.get("alcance_pausa_noticia", "Todos los activos"))},
        {"parametro": "tickers_pausa_noticia", "valor": str(params.get("tickers_pausa_noticia", ""))},
        {"parametro": "bloquear_evento_macro", "valor": str(bool(params.get("bloquear_evento_macro", False)))},
        {"parametro": "ventana_macro_min", "valor": str(int(params.get("ventana_macro_min", 15)))},
        {"parametro": "mult_evento_macro", "valor": str(float(params.get("mult_evento_macro", 0.65)))},
        {"parametro": "eventos_macro", "valor": eventos_json},
    ]
    return filas

