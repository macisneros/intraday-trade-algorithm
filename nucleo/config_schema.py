"""Esquema de configuración, constantes de validación, parsers y valores por defecto.

Este módulo NO importa streamlit.
"""
from __future__ import annotations

import json
import math
import numpy as np
import pandas as pd
import config
from nucleo import alcances_avisos, movimientos_fuertes, pares
from nucleo.esquema_heatmaps_macro import (
    OPCIONES_ORDEN_HEATMAPS,
    normalizar_subconjuntos_hm,
)
from nucleo.esquema_tablas import TABLAS_CON_MENU
from positions_manager import CONDICIONES_CIERRE_DEFAULT, normalizar_condiciones_cierre
from stop_loss_calculator import METODOS_SL_VALIDOS as _METODOS_SL_VALIDOS, normalizar_metodo_sl


MARCOS_VALIDOS = ["5m", "15m", "1h", "4h", "1D", "1W"]
ALCANCES_NTFY_VALIDOS = ["General", "Solo favoritos", "Activos específicos", "Por sector"]
TIPOS_SENAL_NTFY_VALIDOS = ["Ambas", "Solo COMPRA", "Solo VENTA"]
CONDICIONES_ALERTA_VALIDAS = [">=", "<="]
MODOS_FILTRO_FILAS_VALIDOS = ["Todos los activos", "Solo favoritos", "Activos en específico", "Por sector"]
METODOS_SL_VALIDOS = list(_METODOS_SL_VALIDOS)
SENSIBILIDADES_DESACELERACION_VALIDAS = ["Sensible", "Balanceada", "Alta precisión"]
PREMARKET_UNIVERSOS_VALIDOS = [
    "Radar + Líderes líquidos (~35)",
    "Solo Radar actual",
    "Solo favoritos",
]
PREMARKET_DIRS_VALIDAS = ["Todos", "Gap Up (+)", "Gap Down (-)"]


def _parsear_bool(raw_val, default: bool = False) -> bool:
    if isinstance(raw_val, bool):
        return raw_val
    if raw_val is None or (isinstance(raw_val, float) and pd.isna(raw_val)):
        return default
    txt = str(raw_val).strip().lower()
    if txt in ("true", "1", "yes", "si", "sí"):
        return True
    if txt in ("false", "0", "no"):
        return False
    return default


def _parsear_float(raw_val, default: float = 0.0) -> float:
    if raw_val is None or (isinstance(raw_val, float) and pd.isna(raw_val)):
        return float(default)
    try:
        val = float(raw_val)
        return val if math.isfinite(val) else float(default)
    except (TypeError, ValueError):
        return float(default)


def _parsear_int(raw_val, default: int = 0) -> int:
    if raw_val is None or (isinstance(raw_val, float) and pd.isna(raw_val)):
        return int(default)
    try:
        val = float(raw_val)
        return int(val) if math.isfinite(val) else int(default)
    except (TypeError, ValueError):
        return int(default)


def _parsear_lista_tickers(raw_val) -> list[str]:
    if isinstance(raw_val, (list, tuple, set)):
        tokens = [str(t).strip().upper() for t in raw_val if str(t).strip()]
        return list(dict.fromkeys(tokens))
    if isinstance(raw_val, str) and raw_val.strip():
        txt = raw_val.strip()
        try:
            parsed = json.loads(txt)
            if isinstance(parsed, list):
                tokens = [str(t).strip().upper() for t in parsed if str(t).strip()]
                return list(dict.fromkeys(tokens))
        except Exception:
            pass
        tokens = [
            t.strip().upper()
            for t in txt.replace(";", ",").split(",")
            if t.strip()
        ]
        return list(dict.fromkeys(tokens))
    return []


def _parsear_reglas_ntfy_tickers(raw_val) -> dict[str, str]:
    if isinstance(raw_val, dict):
        data = raw_val
    elif isinstance(raw_val, str) and raw_val.strip():
        try:
            parsed = json.loads(raw_val.strip())
            data = parsed if isinstance(parsed, dict) else {}
        except Exception:
            data = {}
    else:
        data = {}

    limpio: dict[str, str] = {}
    for k, v in data.items():
        tk = str(k).strip().upper()
        regla = str(v).strip()
        if tk and regla in TIPOS_SENAL_NTFY_VALIDOS:
            limpio[tk] = regla
    return limpio


def _parsear_lista_alertas(raw_val) -> list[dict]:
    if isinstance(raw_val, list):
        items = raw_val
    elif isinstance(raw_val, str) and raw_val.strip():
        try:
            parsed = json.loads(raw_val.strip())
            items = parsed if isinstance(parsed, list) else []
        except Exception:
            items = []
    else:
        items = []

    limpias: list[dict] = []
    for idx, item in enumerate(items):
        if not isinstance(item, dict):
            continue
        tk = str(item.get("ticker", "")).strip().upper()
        cond = str(item.get("condicion", ">=")).strip()
        if cond not in CONDICIONES_ALERTA_VALIDAS:
            cond = ">="
        try:
            precio_obj = float(item.get("precio_objetivo", 0.0))
        except (TypeError, ValueError):
            continue
        if not tk or precio_obj <= 0:
            continue

        alerta_id = str(item.get("id") or f"alerta_{idx}_{tk}_{cond}_{precio_obj}").strip()
        limpias.append(
            {
                "id": alerta_id,
                "ticker": tk,
                "condicion": cond,
                "precio_objetivo": round(precio_obj, 4),
                "nivel": str(item.get("nivel", "")).strip(),
                "creada_en": str(item.get("creada_en", "")).strip(),
                "disparada_en": str(item.get("disparada_en", "")).strip(),
                "precio_disparo": item.get("precio_disparo"),
            }
        )
    return limpias


def _parsear_marcos_consenso(raw_val) -> list[str]:
    validos = MARCOS_VALIDOS
    if isinstance(raw_val, (list, tuple, set)):
        res = [m for m in validos if m in raw_val]
        return res if res else ["5m", "15m", "1h"]
    if isinstance(raw_val, str) and raw_val.strip():
        txt = raw_val.strip()
        try:
            parsed = json.loads(txt)
            if isinstance(parsed, list):
                res = [m for m in validos if m in parsed]
                if res:
                    return res
        except Exception:
            pass
        tokens = [t.strip() for t in txt.replace(";", ",").split(",") if t.strip()]
        res = [m for m in validos if m in set(tokens)]
        if res:
            return res
    return ["5m", "15m", "1h"]


def _a_porcentaje_riesgo_ui(raw_val, default_pct: float = 0.5) -> float:
    try:
        val = float(raw_val)
    except (TypeError, ValueError):
        val = default_pct
    if np.isnan(val) or np.isinf(val):
        val = default_pct
    pct = val * 100.0 if val < 0.1 else val
    return round(float(np.clip(pct, 0.1, 15.0)), 2)


def _parsear_condiciones_cierre_default(raw) -> dict:
    if isinstance(raw, dict):
        return normalizar_condiciones_cierre(raw)
    if isinstance(raw, str) and raw.strip():
        try:
            data = json.loads(raw)
            if isinstance(data, dict):
                return normalizar_condiciones_cierre(data)
        except Exception:
            pass
    return normalizar_condiciones_cierre(CONDICIONES_CIERRE_DEFAULT)


def _valores_por_defecto() -> dict:
    riesgo_def_pct = round(
        float(np.clip(float(config.RIESGO_POR_TRADE) * 100.0, 0.1, 15.0)), 2
    )
    return {
        "marco": "5m",
        # Ajustes de evaluación y de stop de cada marco (ui/config_por_marco.py): {marco: {clave: valor}}.
        "config_por_marco": {},
        "eval_por_marco": {},
        "ntfy_por_marco": {},
        # Marcos cuyas señales se notifican (el motor evalúa solo estos y el que se está viendo).
        "ntfy_marcos_vigilados": [],
        "auto_refresh": True,
        "auto_guardar_config": False,
        "cache_precargada": False,
        # Interfaz de la app React: «Avanzado» (todo) o «Básico» (vista simplificada; mismos cálculos).
        "modo_interfaz": "Avanzado",
        # Marcos que en modo básico usan los filtros del modo avanzado en vez de un «Estilo».
        "basico_marcos_avanzado": [],
        "solo_velas_cerradas": bool(
            getattr(config, "EVALUAR_SOLO_VELAS_CERRADAS", True)
        ),
        "sync_buffer_seg": int(
            getattr(config, "SYNC_BUFFER_CIERRE_SEG", 15)
        ),
        "horario_extendido": bool(getattr(config, "INCLUIR_HORARIO_EXTENDIDO", False)),
        "tickers": list(config.WATCHLIST),
        "favoritos_ejecucion": [],
        "filtro_filas_modo": "Todos los activos",
        "filtro_filas_sectores": [],
        "filtro_filas_especificos": [],
        "hm_filtro_estados_activo": False,
        "hm_chk_long_alcista": True,
        "hm_chk_neutral": True,
        "hm_chk_short_bajista": True,
        "hm_subconjuntos_estados": [],
        "hm_orden_metricas": "Sin ordenamiento",
        **{
            meta["clave_cfg"]: {"ord": [], "flt": []}
            for meta in TABLAS_CON_MENU.values()
        },
        "radar_vista": {"ocultas": [], "plegadas": []},
        "gestion_riesgo_activa": bool(getattr(config, "GESTION_RIESGO_ACTIVA", True)),
        "capital": float(config.CAPITAL_CUENTA),
        "riesgo_pct": float(riesgo_def_pct),
        "ratio_rr": float(config.RATIO_BENEFICIO_RIESGO),
        "exposicion_max_pct": float(getattr(config, "EXPOSICION_MAX_TRADE_PCT", 50.0)),
        "permitir_fraccionadas": bool(getattr(config, "PERMITIR_ACCIONES_FRACCIONADAS", False)),
        "apalancamiento_divisas": pares.APALANCAMIENTO,
        "metodo_sl": normalizar_metodo_sl(getattr(config, "METODO_SL", "ATR + Piso mínimo")),
        "mult_atr_sl": float(getattr(config, "MULT_ATR_SL", 1.50)),
        "piso_sl_pct": float(getattr(config, "PISO_SL_PCT", 0.20)),
        "piso_sl_valor": float(getattr(config, "PISO_SL_PCT", 0.20)),
        "tipo_piso_sl": str(getattr(config, "TIPO_PISO_SL", "%")),
        "sl_pct_fijo": float(getattr(config, "SL_PCT_FIJO", 0.50)),
        "lookback_estructura_sl": int(getattr(config, "LOOKBACK_ESTRUCTURA_SL", 20)),
        "mult_rango_sl": float(getattr(config, "MULT_RANGO_SL", 1.00)),
        "delta_sl_pct": float(getattr(config, "DELTA_SL_PCT", 0.10)),
        "delta_sl_valor": float(getattr(config, "DELTA_SL_PCT", 0.10)),
        "tipo_delta_sl": str(getattr(config, "TIPO_DELTA_SL", "%")),
        "limite_perdida_diaria_activo": False,
        "limite_perdida_diaria_tipo": "%",
        "limite_perdida_diaria_valor": 2.0,
        "limite_perdidas_seguidas": 0,
        "limite_operaciones_dia": 0,
        "pausa_perdidas_seguidas": 0,
        "pausa_minutos": 30,
        "entrada_por_partes": True,
        "salida_por_partes": True,
        "escalonar_con_probabilidad": True,
        "pct_riesgo_correlacionado": 60,
        "limite_perdida_incluir_flotante": True,
        "usar_umbral_personalizado": False,
        "umbral_confluencia_habilitado": False,
        "umbral_veredicto": float(config.UMBRAL_VEREDICTO),
        "periodo": str(config.PERIODO_HISTORIAL),
        "filtros_combustible_activos": False,
        "busqueda_direccional_1d": bool(getattr(config, "BUSQUEDA_DIRECCIONAL_1D", False)),
        "modo_busqueda_1d": str(getattr(config, "MODO_BUSQUEDA_1D", "Solo compras")),
        "deteccion_agotamiento_activa": True,
        "deteccion_desaceleracion_activa": bool(
            getattr(config, "DETECCION_DESACELERACION_ACTIVA", True)
        ),
        "deteccion_divergencia_activa": True,
        "sensibilidad_desaceleracion": str(
            getattr(config, "SENSIBILIDAD_DESACELERACION", "Balanceada")
        ),
        "desac_al_bajar_umbral": bool(
            getattr(config, "DESAC_AL_BAJAR_UMBRAL", False)
        ),
        "absorcion_impulso_activa": bool(
            getattr(config, "ABSORCION_IMPULSO_ACTIVA", True)
        ),
        "absorcion_en_ventas": bool(
            getattr(config, "ABSORCION_EN_VENTAS", False)
        ),
        "pausa_sana_impulso_activa": bool(
            getattr(config, "PAUSA_SANA_IMPULSO_ACTIVA", True)
        ),
        "desac_umbral_bajar": float(
            getattr(config, "DESAC_UMBRAL_BAJAR", 7.0)
        ),
        "confirmacion_senales_activa": bool(
            getattr(config, "CONFIRMACION_SENALES_ACTIVA", False)
        ),
        "confirmacion_entrada_activa": bool(
            getattr(config, "CONFIRMACION_ENTRADA_ACTIVA", False)
        ),
        "confirmacion_entrada_velas": int(
            getattr(config, "CONFIRMACION_ENTRADA_VELAS", 2)
        ),
        "confirmacion_quiebre_activa": bool(
            getattr(config, "CONFIRMACION_QUIEBRE_ACTIVA", False)
        ),
        "confirmacion_quiebre_velas": int(
            getattr(config, "CONFIRMACION_QUIEBRE_VELAS", 2)
        ),
        "etiqueta_neutral_lateral": bool(
            getattr(config, "ETIQUETA_NEUTRAL_LATERAL", False)
        ),
        "ignorar_saltos_indicadores": bool(
            getattr(config, "IGNORAR_SALTOS_INDICADORES", False)
        ),
        "histeresis_activa": bool(getattr(config, "HISTERESIS_ACTIVA", False)),
        "histeresis_umbral_mantener": float(
            getattr(config, "HISTERESIS_UMBRAL_MANTENER", 4.0)
        ),
        "desac_salida_personalizada_activa": bool(
            getattr(config, "DESAC_SALIDA_PERSONALIZADA_ACTIVA", False)
        ),
        "desac_salida_por_confluencia": bool(
            getattr(config, "DESAC_SALIDA_POR_CONFLUENCIA", True)
        ),
        "desac_umbral_confluencia_salida": float(
            getattr(config, "DESAC_UMBRAL_CONFLUENCIA_SALIDA", 2.0)
        ),
        "desac_salida_por_impulso": bool(
            getattr(config, "DESAC_SALIDA_POR_IMPULSO", True)
        ),
        "desac_umbral_impulso_salida": float(
            getattr(config, "DESAC_UMBRAL_IMPULSO_SALIDA", 20.0)
        ),
        "rvol_min_senal": float(getattr(config, "RVOL_MIN_SENAL", 1.10)),
        "rvol_min_ruptura": float(getattr(config, "RVOL_MIN_RUPTURA", 1.25)),
        "rango_orb_min_pct": float(getattr(config, "RANGO_ORB_MIN_PCT", 0.25)),
        "chasing_chop_activo": bool(
            getattr(config, "FILTRO_ANTI_CHASING", True)
            or getattr(config, "FILTRO_REGIMEN_CHOP", True)
            or getattr(config, "IGNORAR_SALTOS_INDICADORES", False)
        ),
        "filtro_anti_chasing": bool(getattr(config, "FILTRO_ANTI_CHASING", True)),
        "max_ext_vwap_atr": float(getattr(config, "MAX_EXT_VWAP_ATR", 2.50)),
        "filtro_regimen_chop": bool(getattr(config, "FILTRO_REGIMEN_CHOP", True)),
        "moduladores_confluencia_activos": bool(
            getattr(config, "MODULADORES_CONFLUENCIA_ACTIVOS", True)
        ),
        "mod_confluencia_regimen": bool(getattr(config, "MOD_CONFLUENCIA_REGIMEN", True)),
        "mod_confluencia_setup": bool(getattr(config, "MOD_CONFLUENCIA_SETUP", True)),
        "mod_confluencia_rvol": bool(getattr(config, "MOD_CONFLUENCIA_RVOL", True)),
        "mod_confluencia_ext_espacio": bool(getattr(config, "MOD_CONFLUENCIA_EXT_ESPACIO", True)),
        "mult_estructura_activo": bool(getattr(config, "MULT_ESTRUCTURA_ACTIVO", True)),
        "filtro_calidad_vela": bool(getattr(config, "FILTRO_CALIDAD_VELA", True)),
        "espacio_niveles_activo": bool(
            getattr(config, "FILTRO_CALIDAD_VELA", True)
            or getattr(config, "FILTRO_ESPACIO_NIVELES", True)
            or getattr(config, "ESPACIO_SOLO_CON_VEREDICTO", False)
        ),
        "filtro_espacio_niveles": bool(getattr(config, "FILTRO_ESPACIO_NIVELES", True)),
        "espacio_min_tp_pct": float(getattr(config, "ESPACIO_MIN_TP_PCT", 50.0)),
        "espacio_min_atr": float(getattr(config, "ESPACIO_MIN_ATR", 1.50)),
        "objetivo_r_calibracion": 1.0,
        "sl_cfg_calibracion": None,
        "prob_ajuste_factores": True,
        "espacio_solo_con_veredicto": bool(
            getattr(config, "ESPACIO_SOLO_CON_VEREDICTO", False)
        ),
        "espacio_incluir_orb": bool(getattr(config, "ESPACIO_INCLUIR_ORB", True)),
        "ponderacion_personalizada_activa": bool(getattr(config, "PONDERACION_PERSONALIZADA_ACTIVA", False)),
        "peso_estrategias": float(getattr(config, "PESO_ESTRATEGIAS", 0.50)),
        "peso_indicadores": float(getattr(config, "PESO_INDICADORES", 0.30)),
        "peso_flujo": float(getattr(config, "PESO_FLUJO", 0.20)),
        "exigir_alineacion_mtf": bool(getattr(config, "EXIGIR_ALINEACION_MTF", True)),
        "mtf_modo_seleccion": str(getattr(config, "MTF_MODO_SELECCION", "Automático")),
        "marcos_consenso_mtf": list(getattr(config, "MARCOS_CONSENSO_MTF", ["5m", "15m", "1h"])),
        "consenso_mtf_estricto": bool(getattr(config, "CONSENSO_MTF_ESTRICTO", True)),
        "ntfy_activo": True,
        "ntfy_alertar_senales": True,
        "ntfy_alertar_resumen": True,
        "ntfy_alertar_desaceleracion": bool(
            getattr(config, "NTFY_ALERTAR_DESACELERACION", True)
        ),
        "ntfy_alertar_posiciones": bool(
            getattr(config, "NTFY_ALERTAR_POSICIONES", True)
        ),
        "ntfy_alertas_precio": True,
        "ntfy_aviso_divergencia": False,
        "ntfy_movil_senales": True,
        "ntfy_movil_alertas": True,
        "browser_notif_senales": False,
        "browser_sonido_senales": True,
        "browser_notif_alertas": False,
        "browser_sonido_alertas": True,
        "ntfy_tema": str(getattr(config, "NTFY_TOPIC", "")),
        "ntfy_alcance": "General",
        "ntfy_solo_favoritos": False,
        "ntfy_tipo_senal": "Ambas",
        "ntfy_tickers_especificos": [],
        "ntfy_reglas_tickers": {},
        "ntfy_sectores": [],
        **alcances_avisos.normalizar_config(None),
        **movimientos_fuertes.normalizar_config(None),
        "condiciones_cierre_default": dict(CONDICIONES_CIERRE_DEFAULT),
        "premarket_universo_modo": "Radar + Líderes líquidos (~35)",
        "premarket_tickers_extra": "",
        "premarket_filtro_dir": "Todos",
        "premarket_filtro_gap_min": 0.0,
        "premarket_filtro_vol_min": 0,
        "premarket_solo_recomendados": False,
        "alertas_precio_activas": [],
        "alertas_precio_disparadas": [],
        "grabar_senales": bool(getattr(config, "GRABAR_SENALES", False)),
        "grabar_vivo_alcance": "Todos los activos",
        "grabar_vivo_tickers": [],
        "grabar_vivo_sectores": [],
        "grabar_retro_alcance": "Todos los activos",
        "grabar_retro_tickers": [],
        "grabar_retro_sectores": [],
        "grabar_direccion": "Ambos",
        "grabar_retro_direccion": "Ambos",
        "modo_replay": False,
        "replay_ts_iso": "",
        "replay_operaciones_ficticias": False,
        "contexto_macro_activo": bool(getattr(config, "CONTEXTO_MACRO_ACTIVO", True)),
        "escena_macro": "Día normal",
        "modo_macro": str(getattr(config, "MODO_MACRO", "NORMAL")),
        "sesgo_macro": str(getattr(config, "SESGO_MACRO", "NEUTRAL")),
        "pausa_inmediata_noticia": False,
        "alcance_pausa_noticia": "Todos los activos",
        "tickers_pausa_noticia": "",
        "bloquear_evento_macro": bool(getattr(config, "BLOQUEAR_EVENTO_MACRO", False)),
        "ventana_macro_min": int(getattr(config, "VENTANA_MACRO_MIN", 15)),
        "mult_evento_macro": float(getattr(config, "MULT_EVENTO_MACRO", 0.65)),
        "eventos_macro": [
            {"hora_ny": "08:30", "evento": "Dato Macro 08:30", "impacto": "ALTO", "activos": "TODOS", "activo": False},
            {"hora_ny": "10:00", "evento": "Dato Macro 10:00", "impacto": "ALTO", "activos": "TODOS", "activo": False},
        ],
    }

