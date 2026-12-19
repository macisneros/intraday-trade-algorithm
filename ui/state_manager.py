import copy
import json
import os
import numpy as np
import pandas as pd
import streamlit as st
import config
from positions_manager import CONDICIONES_CIERRE_DEFAULT, normalizar_condiciones_cierre
from escritura_atomica import escribir_texto_atomico
from stop_loss_calculator import METODOS_SL_VALIDOS as _METODOS_SL_VALIDOS, normalizar_metodo_sl
from ui import alcances_avisos, movimientos_fuertes
from ui.presets_manager import ORDEN_SECCIONES_PRESET, SECCIONES_PRESET, PresetManager
from ui.sidebar_helpers import (
    OPCIONES_ORDEN_HEATMAPS,
    escena_desde_cfg,
    normalizar_subconjuntos_hm,
)
from ui.table_controls import (
    SEC_ID_A_TABLA_KEY,
    TABLAS_CON_MENU,
    aplicar_estado_menu_tabla,
    leer_estado_menu_tabla,
    normalizar_estado_menu_tabla,
)


class IntradayStateManager:
    """Gestiona el estado de sesión y persistencia en CSV de la configuración del usuario."""

    MARCOS_VALIDOS = ["5m", "15m", "1h", "4h", "1D", "1W"]
    ALCANCES_NTFY_VALIDOS = ["General", "Solo favoritos", "Activos específicos"]
    TIPOS_SENAL_NTFY_VALIDOS = ["Ambas", "Solo COMPRA", "Solo VENTA"]
    CONDICIONES_ALERTA_VALIDAS = [">=", "<="]
    MODOS_FILTRO_FILAS_VALIDOS = ["Todos los activos", "Solo favoritos", "Activos en específico"]
    METODOS_SL_VALIDOS = list(_METODOS_SL_VALIDOS)
    SENSIBILIDADES_DESACELERACION_VALIDAS = ["Sensible", "Balanceada", "Alta precisión"]
    PREMARKET_UNIVERSOS_VALIDOS = [
        "Radar + Líderes líquidos (~35)",
        "Solo Radar actual",
        "Solo favoritos",
    ]
    PREMARKET_DIRS_VALIDAS = ["Todos", "Gap Up (+)", "Gap Down (-)"]

    @classmethod
    def _ruta_csv(cls) -> str:
        env_ruta = os.environ.get("TRADING_CONFIG_CSV", "").strip()
        if env_ruta:
            return os.path.abspath(env_ruta)

        ruta_cfg = getattr(config, "ARCHIVO_CONFIG_CSV", "")
        if ruta_cfg:
            if os.path.isabs(ruta_cfg):
                return os.path.abspath(ruta_cfg)
            base_dir = os.path.dirname(os.path.abspath(__file__))
            if os.path.basename(base_dir) == "ui":
                base_dir = os.path.dirname(base_dir)
            return os.path.abspath(os.path.join(base_dir, ruta_cfg))

        base_dir = os.path.dirname(os.path.abspath(__file__))
        if os.path.basename(base_dir) == "ui":
            base_dir = os.path.dirname(base_dir)
        return os.path.abspath(os.path.join(base_dir, "user_config.csv"))

    @staticmethod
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

    @staticmethod
    def _parsear_float(raw_val, default: float = 0.0) -> float:
        if raw_val is None or (isinstance(raw_val, float) and pd.isna(raw_val)):
            return float(default)
        try:
            val = float(raw_val)
            return float(default) if pd.isna(val) else val
        except (TypeError, ValueError):
            return float(default)

    @staticmethod
    def _parsear_int(raw_val, default: int = 0) -> int:
        if raw_val is None or (isinstance(raw_val, float) and pd.isna(raw_val)):
            return int(default)
        try:
            val = float(raw_val)
            return int(default) if pd.isna(val) else int(val)
        except (TypeError, ValueError):
            return int(default)

    @staticmethod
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

    @classmethod
    def _parsear_reglas_ntfy_tickers(cls, raw_val) -> dict[str, str]:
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
            if tk and regla in cls.TIPOS_SENAL_NTFY_VALIDOS:
                limpio[tk] = regla
        return limpio

    @classmethod
    def _parsear_lista_alertas(cls, raw_val) -> list[dict]:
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
            if cond not in cls.CONDICIONES_ALERTA_VALIDAS:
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

    @classmethod
    def _parsear_marcos_consenso(cls, raw_val) -> list[str]:
        validos = cls.MARCOS_VALIDOS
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

    @staticmethod
    def _a_porcentaje_riesgo_ui(raw_val, default_pct: float = 0.5) -> float:
        try:
            val = float(raw_val)
        except (TypeError, ValueError):
            val = default_pct
        if np.isnan(val) or np.isinf(val):
            val = default_pct
        pct = val * 100.0 if val < 0.1 else val
        return round(float(np.clip(pct, 0.1, 15.0)), 2)

    @staticmethod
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
            "vistas": {
                "ticker": True,
                "contexto": True,
                "mtf": True,
                "estructura": True,
                "gestion_riesgo": True,
                "volumen": True,
                "veredicto": True,
                "metricas": True,
                "ocultar_cuadro_ejecucion": False,
                "ocultar_favoritos": False,
            },
            "gestion_riesgo_activa": bool(getattr(config, "GESTION_RIESGO_ACTIVA", True)),
            "capital": float(config.CAPITAL_CUENTA),
            "riesgo_pct": float(riesgo_def_pct),
            "ratio_rr": float(config.RATIO_BENEFICIO_RIESGO),
            "exposicion_max_pct": float(getattr(config, "EXPOSICION_MAX_TRADE_PCT", 50.0)),
            "permitir_fraccionadas": bool(getattr(config, "PERMITIR_ACCIONES_FRACCIONADAS", False)),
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
            "grabar_retro_alcance": "Todos los activos",
            "grabar_retro_tickers": [],
            "grabar_direccion": "Ambos",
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

    @classmethod
    def cargar_configuracion(cls) -> dict:
        cfg = cls._valores_por_defecto()
        ruta_csv = cls._ruta_csv()

        if not os.path.exists(ruta_csv):
            return cfg

        try:
            df = pd.read_csv(ruta_csv, dtype=str, keep_default_na=False)
            if df.empty or "parametro" not in df.columns or "valor" not in df.columns:
                return cfg

            mapa = {
                str(k).strip(): str(v).strip()
                for k, v in zip(df["parametro"], df["valor"])
                if str(k).strip()
            }

            if "config_por_marco" in mapa:
                try:
                    from ui import config_por_marco

                    cfg["config_por_marco"] = config_por_marco.normalizar(json.loads(mapa["config_por_marco"]))
                except (ValueError, TypeError):
                    pass
            if "eval_por_marco" in mapa:
                try:
                    from ui import config_por_marco

                    cfg["eval_por_marco"] = config_por_marco.normalizar_eval(json.loads(mapa["eval_por_marco"]))
                except (ValueError, TypeError):
                    pass
            if "ntfy_por_marco" in mapa:
                try:
                    from ui import config_por_marco

                    cfg["ntfy_por_marco"] = config_por_marco.normalizar_ntfy(json.loads(mapa["ntfy_por_marco"]))
                except (ValueError, TypeError):
                    pass
            if "ntfy_marcos_vigilados" in mapa:
                cfg["ntfy_marcos_vigilados"] = [
                    m for m in (x.strip() for x in str(mapa["ntfy_marcos_vigilados"]).split(",")) if m in cls.MARCOS_VALIDOS
                ]
            if "marco" in mapa and mapa["marco"] in cls.MARCOS_VALIDOS:
                cfg["marco"] = mapa["marco"]
            if "auto_refresh" in mapa:
                cfg["auto_refresh"] = cls._parsear_bool(mapa["auto_refresh"], cfg["auto_refresh"])
            if "auto_guardar_config" in mapa:
                cfg["auto_guardar_config"] = cls._parsear_bool(
                    mapa["auto_guardar_config"], cfg["auto_guardar_config"]
                )
            if "cache_precargada" in mapa:
                cfg["cache_precargada"] = cls._parsear_bool(
                    mapa["cache_precargada"], cfg["cache_precargada"]
                )
            if "solo_velas_cerradas" in mapa:
                cfg["solo_velas_cerradas"] = cls._parsear_bool(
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
                cfg["horario_extendido"] = cls._parsear_bool(mapa["horario_extendido"], cfg["horario_extendido"])
            if "tickers" in mapa:
                cfg["tickers"] = cls._parsear_lista_tickers(mapa["tickers"])
            if "favoritos_ejecucion" in mapa:
                cfg["favoritos_ejecucion"] = cls._parsear_lista_tickers(mapa["favoritos_ejecucion"])
            elif "favoritos" in mapa:
                cfg["favoritos_ejecucion"] = cls._parsear_lista_tickers(mapa["favoritos"])
            if "filtro_filas_modo" in mapa and mapa["filtro_filas_modo"] in cls.MODOS_FILTRO_FILAS_VALIDOS:
                cfg["filtro_filas_modo"] = mapa["filtro_filas_modo"]
            if "filtro_filas_especificos" in mapa:
                cfg["filtro_filas_especificos"] = cls._parsear_lista_tickers(mapa["filtro_filas_especificos"])
            if "hm_filtro_estados_activo" in mapa:
                cfg["hm_filtro_estados_activo"] = cls._parsear_bool(
                    mapa["hm_filtro_estados_activo"], cfg["hm_filtro_estados_activo"]
                )
            if "hm_chk_long_alcista" in mapa:
                cfg["hm_chk_long_alcista"] = cls._parsear_bool(
                    mapa["hm_chk_long_alcista"], cfg["hm_chk_long_alcista"]
                )
            if "hm_chk_neutral" in mapa:
                cfg["hm_chk_neutral"] = cls._parsear_bool(
                    mapa["hm_chk_neutral"], cfg["hm_chk_neutral"]
                )
            if "hm_chk_short_bajista" in mapa:
                cfg["hm_chk_short_bajista"] = cls._parsear_bool(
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
            if "vistas" in mapa and mapa["vistas"]:
                parsed_vistas = json.loads(mapa["vistas"])
                if isinstance(parsed_vistas, dict):
                    cfg["vistas"] = {**cfg["vistas"], **parsed_vistas}
            if "ocultar_favoritos" in mapa:
                cfg["vistas"]["ocultar_favoritos"] = cls._parsear_bool(
                    mapa["ocultar_favoritos"], cfg["vistas"].get("ocultar_favoritos", False)
                )
            if "gestion_riesgo_activa" in mapa:
                cfg["gestion_riesgo_activa"] = cls._parsear_bool(
                    mapa["gestion_riesgo_activa"], cfg["gestion_riesgo_activa"]
                )
            if "capital" in mapa and mapa["capital"]:
                cfg["capital"] = float(mapa["capital"])
            if "riesgo_pct" in mapa and mapa["riesgo_pct"]:
                cfg["riesgo_pct"] = cls._a_porcentaje_riesgo_ui(mapa["riesgo_pct"], cfg["riesgo_pct"])
            if "ratio_rr" in mapa and mapa["ratio_rr"]:
                rr_raw = float(np.clip(float(mapa["ratio_rr"]), 0.5, 10.0))
                cfg["ratio_rr"] = round(round(rr_raw * 2.0) / 2.0, 1)
            if "exposicion_max_pct" in mapa and mapa["exposicion_max_pct"]:
                cfg["exposicion_max_pct"] = float(
                    np.clip(float(mapa["exposicion_max_pct"]), 10.0, 100.0)
                )
            if "permitir_fraccionadas" in mapa:
                cfg["permitir_fraccionadas"] = cls._parsear_bool(
                    mapa["permitir_fraccionadas"], cfg["permitir_fraccionadas"]
                )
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
                cfg["limite_perdida_diaria_activo"] = cls._parsear_bool(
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
            if "limite_perdida_incluir_flotante" in mapa:
                cfg["limite_perdida_incluir_flotante"] = cls._parsear_bool(
                    mapa["limite_perdida_incluir_flotante"], True
                )
            if "usar_umbral_personalizado" in mapa:
                umbral_hab = cls._parsear_bool(
                    mapa["usar_umbral_personalizado"], cfg["usar_umbral_personalizado"]
                )
                cfg["usar_umbral_personalizado"] = umbral_hab
                cfg["umbral_confluencia_habilitado"] = umbral_hab
            elif "umbral_confluencia_habilitado" in mapa:
                umbral_hab = cls._parsear_bool(
                    mapa["umbral_confluencia_habilitado"], cfg["umbral_confluencia_habilitado"]
                )
                cfg["usar_umbral_personalizado"] = umbral_hab
                cfg["umbral_confluencia_habilitado"] = umbral_hab
            if "umbral_veredicto" in mapa and mapa["umbral_veredicto"]:
                cfg["umbral_veredicto"] = float(mapa["umbral_veredicto"])
            if "periodo" in mapa and mapa["periodo"] in ("5d", "10d", "1mo", "60d"):
                cfg["periodo"] = mapa["periodo"]
            if "filtros_combustible_activos" in mapa:
                cfg["filtros_combustible_activos"] = cls._parsear_bool(
                    mapa["filtros_combustible_activos"], cfg["filtros_combustible_activos"]
                )
            if "rvol_min_senal" in mapa and mapa["rvol_min_senal"]:
                cfg["rvol_min_senal"] = float(mapa["rvol_min_senal"])
            if "rvol_min_ruptura" in mapa and mapa["rvol_min_ruptura"]:
                cfg["rvol_min_ruptura"] = float(mapa["rvol_min_ruptura"])
            if "rango_orb_min_pct" in mapa and mapa["rango_orb_min_pct"]:
                cfg["rango_orb_min_pct"] = float(mapa["rango_orb_min_pct"])
            if "filtro_anti_chasing" in mapa:
                cfg["filtro_anti_chasing"] = cls._parsear_bool(
                    mapa["filtro_anti_chasing"], cfg["filtro_anti_chasing"]
                )
            if "max_ext_vwap_atr" in mapa and mapa["max_ext_vwap_atr"]:
                cfg["max_ext_vwap_atr"] = float(
                    np.clip(float(mapa["max_ext_vwap_atr"]), 1.0, 5.0)
                )
            if "filtro_regimen_chop" in mapa:
                cfg["filtro_regimen_chop"] = cls._parsear_bool(
                    mapa["filtro_regimen_chop"], cfg["filtro_regimen_chop"]
                )
            if "chasing_chop_activo" in mapa:
                cfg["chasing_chop_activo"] = cls._parsear_bool(
                    mapa["chasing_chop_activo"], cfg["chasing_chop_activo"]
                )
            else:
                cfg["chasing_chop_activo"] = bool(
                    cfg["filtro_anti_chasing"] or cfg["filtro_regimen_chop"]
                )
            if "mult_estructura_activo" in mapa:
                mult_est_leg = cls._parsear_bool(
                    mapa["mult_estructura_activo"], cfg["mult_estructura_activo"]
                )
                cfg["mult_estructura_activo"] = mult_est_leg
                if "mod_confluencia_regimen" not in mapa:
                    cfg["mod_confluencia_regimen"] = mult_est_leg
                if "mod_confluencia_setup" not in mapa:
                    cfg["mod_confluencia_setup"] = mult_est_leg
            if "mod_confluencia_regimen" in mapa:
                cfg["mod_confluencia_regimen"] = cls._parsear_bool(
                    mapa["mod_confluencia_regimen"], cfg["mod_confluencia_regimen"]
                )
            if "mod_confluencia_setup" in mapa:
                cfg["mod_confluencia_setup"] = cls._parsear_bool(
                    mapa["mod_confluencia_setup"], cfg["mod_confluencia_setup"]
                )
            if "mod_confluencia_rvol" in mapa:
                cfg["mod_confluencia_rvol"] = cls._parsear_bool(
                    mapa["mod_confluencia_rvol"], cfg["mod_confluencia_rvol"]
                )
            if "mod_confluencia_ext_espacio" in mapa:
                cfg["mod_confluencia_ext_espacio"] = cls._parsear_bool(
                    mapa["mod_confluencia_ext_espacio"], cfg["mod_confluencia_ext_espacio"]
                )
            if "moduladores_confluencia_activos" in mapa:
                cfg["moduladores_confluencia_activos"] = cls._parsear_bool(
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
                cfg["filtro_calidad_vela"] = cls._parsear_bool(
                    mapa["filtro_calidad_vela"], cfg["filtro_calidad_vela"]
                )
            if "filtro_espacio_niveles" in mapa:
                cfg["filtro_espacio_niveles"] = cls._parsear_bool(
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
            if "sl_cfg_calibracion" in mapa and mapa["sl_cfg_calibracion"]:
                try:
                    _parsed_sl_cal = json.loads(str(mapa["sl_cfg_calibracion"]))
                    if isinstance(_parsed_sl_cal, dict):
                        cfg["sl_cfg_calibracion"] = _parsed_sl_cal
                except (TypeError, ValueError):
                    pass
            if "espacio_solo_con_veredicto" in mapa:
                cfg["espacio_solo_con_veredicto"] = cls._parsear_bool(
                    mapa["espacio_solo_con_veredicto"], cfg["espacio_solo_con_veredicto"]
                )
            if "espacio_incluir_orb" in mapa:
                cfg["espacio_incluir_orb"] = cls._parsear_bool(
                    mapa["espacio_incluir_orb"], cfg["espacio_incluir_orb"]
                )
            if "espacio_niveles_activo" in mapa:
                cfg["espacio_niveles_activo"] = cls._parsear_bool(
                    mapa["espacio_niveles_activo"], cfg["espacio_niveles_activo"]
                )
            else:
                cfg["espacio_niveles_activo"] = bool(
                    cfg["filtro_calidad_vela"]
                    or cfg["filtro_espacio_niveles"]
                    or cfg["espacio_solo_con_veredicto"]
                )
            if "ponderacion_personalizada_activa" in mapa:
                cfg["ponderacion_personalizada_activa"] = cls._parsear_bool(
                    mapa["ponderacion_personalizada_activa"], cfg["ponderacion_personalizada_activa"]
                )
            if "peso_estrategias" in mapa and mapa["peso_estrategias"]:
                cfg["peso_estrategias"] = float(mapa["peso_estrategias"])
            if "peso_indicadores" in mapa and mapa["peso_indicadores"]:
                cfg["peso_indicadores"] = float(mapa["peso_indicadores"])
            if "peso_flujo" in mapa and mapa["peso_flujo"]:
                cfg["peso_flujo"] = float(mapa["peso_flujo"])
            if "exigir_alineacion_mtf" in mapa:
                cfg["exigir_alineacion_mtf"] = cls._parsear_bool(
                    mapa["exigir_alineacion_mtf"], cfg["exigir_alineacion_mtf"]
                )
            if "mtf_modo_seleccion" in mapa and mapa["mtf_modo_seleccion"] in ("Automático", "Manual"):
                cfg["mtf_modo_seleccion"] = mapa["mtf_modo_seleccion"]
            if "marcos_consenso_mtf" in mapa:
                cfg["marcos_consenso_mtf"] = cls._parsear_marcos_consenso(mapa["marcos_consenso_mtf"])
            if "consenso_mtf_estricto" in mapa:
                cfg["consenso_mtf_estricto"] = cls._parsear_bool(
                    mapa["consenso_mtf_estricto"], cfg["consenso_mtf_estricto"]
                )
            if "ntfy_activo" in mapa:
                cfg["ntfy_activo"] = cls._parsear_bool(mapa["ntfy_activo"], cfg["ntfy_activo"])
            if "ntfy_alertar_desaceleracion" in mapa:
                cfg["ntfy_alertar_desaceleracion"] = cls._parsear_bool(
                    mapa["ntfy_alertar_desaceleracion"],
                    cfg["ntfy_alertar_desaceleracion"],
                )
            for clave_aviso in ("ntfy_aviso_divergencia", "ntfy_alertar_senales"):
                if clave_aviso in mapa:
                    cfg[clave_aviso] = cls._parsear_bool(mapa[clave_aviso], cfg.get(clave_aviso, False))
            if "ntfy_alertar_posiciones" in mapa:
                cfg["ntfy_alertar_posiciones"] = cls._parsear_bool(
                    mapa["ntfy_alertar_posiciones"],
                    cfg["ntfy_alertar_posiciones"],
                )
            if "ntfy_alertas_precio" in mapa:
                cfg["ntfy_alertas_precio"] = cls._parsear_bool(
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
                    cfg[_k_bn] = cls._parsear_bool(mapa[_k_bn], cfg[_k_bn])
            if "ntfy_tema" in mapa:
                cfg["ntfy_tema"] = mapa["ntfy_tema"]
            if "ntfy_alcance" in mapa and mapa["ntfy_alcance"] in cls.ALCANCES_NTFY_VALIDOS:
                cfg["ntfy_alcance"] = mapa["ntfy_alcance"]
            if "ntfy_solo_favoritos" in mapa:
                cfg["ntfy_solo_favoritos"] = cls._parsear_bool(
                    mapa["ntfy_solo_favoritos"], cfg["ntfy_solo_favoritos"]
                )
            if "ntfy_tipo_senal" in mapa and mapa["ntfy_tipo_senal"] in cls.TIPOS_SENAL_NTFY_VALIDOS:
                cfg["ntfy_tipo_senal"] = mapa["ntfy_tipo_senal"]
            if "ntfy_tickers_especificos" in mapa:
                cfg["ntfy_tickers_especificos"] = cls._parsear_lista_tickers(
                    mapa["ntfy_tickers_especificos"]
                )
            if "ntfy_reglas_tickers" in mapa:
                cfg["ntfy_reglas_tickers"] = cls._parsear_reglas_ntfy_tickers(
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
                cfg["condiciones_cierre_default"] = cls._parsear_condiciones_cierre_default(
                    mapa["condiciones_cierre_default"]
                )
            if (
                "premarket_universo_modo" in mapa
                and mapa["premarket_universo_modo"] in cls.PREMARKET_UNIVERSOS_VALIDOS
            ):
                cfg["premarket_universo_modo"] = mapa["premarket_universo_modo"]
            if "premarket_tickers_extra" in mapa:
                cfg["premarket_tickers_extra"] = str(mapa["premarket_tickers_extra"]).strip()
            if (
                "premarket_filtro_dir" in mapa
                and mapa["premarket_filtro_dir"] in cls.PREMARKET_DIRS_VALIDAS
            ):
                cfg["premarket_filtro_dir"] = mapa["premarket_filtro_dir"]
            if "premarket_filtro_gap_min" in mapa:
                cfg["premarket_filtro_gap_min"] = float(
                    np.clip(
                        cls._parsear_float(mapa["premarket_filtro_gap_min"], 0.0),
                        0.0,
                        50.0,
                    )
                )
            if "premarket_filtro_vol_min" in mapa:
                cfg["premarket_filtro_vol_min"] = int(
                    np.clip(
                        cls._parsear_int(mapa["premarket_filtro_vol_min"], 0),
                        0,
                        50_000_000,
                    )
                )
            if "premarket_solo_recomendados" in mapa:
                cfg["premarket_solo_recomendados"] = cls._parsear_bool(
                    mapa["premarket_solo_recomendados"], False
                )
            if "alertas_precio_activas" in mapa:
                cfg["alertas_precio_activas"] = cls._parsear_lista_alertas(
                    mapa["alertas_precio_activas"]
                )
            if "alertas_precio_disparadas" in mapa:
                cfg["alertas_precio_disparadas"] = cls._parsear_lista_alertas(
                    mapa["alertas_precio_disparadas"]
                )
            if "grabar_senales" in mapa:
                cfg["grabar_senales"] = cls._parsear_bool(
                    mapa["grabar_senales"], cfg["grabar_senales"]
                )
            for _k_alc in ("grabar_vivo_alcance", "grabar_retro_alcance"):
                if _k_alc in mapa and str(mapa[_k_alc]).strip() in (
                    "Todos los activos",
                    "Favoritos",
                    "Activos específicos",
                ):
                    cfg[_k_alc] = str(mapa[_k_alc]).strip()
            if "grabar_direccion" in mapa and str(mapa["grabar_direccion"]).strip() in (
                "Ambos",
                "Compras",
                "Ventas",
            ):
                cfg["grabar_direccion"] = str(mapa["grabar_direccion"]).strip()
            for _k_tks in ("grabar_vivo_tickers", "grabar_retro_tickers"):
                if _k_tks in mapa:
                    cfg[_k_tks] = cls._parsear_lista_tickers(mapa[_k_tks])
            # El Modo Replay nunca se restaura al iniciar: la app arranca siempre en vivo. Cualquier
            # pestaña puede haber guardado `modo_replay=True` (el autoguardado escribe la config completa)
            # y eso dejaba la app en Replay tras reiniciarla. Se conserva el último instante
            # guardado (`replay_ts_iso`) para que, al activar Replay a mano, vuelva a ese punto.
            cfg["modo_replay"] = False
            if "replay_ts_iso" in mapa:
                cfg["replay_ts_iso"] = str(mapa["replay_ts_iso"]).strip()
            if "replay_operaciones_ficticias" in mapa:
                cfg["replay_operaciones_ficticias"] = cls._parsear_bool(
                    mapa["replay_operaciones_ficticias"],
                    cfg["replay_operaciones_ficticias"],
                )
            if "contexto_macro_activo" in mapa:
                cfg["contexto_macro_activo"] = cls._parsear_bool(
                    mapa["contexto_macro_activo"], cfg["contexto_macro_activo"]
                )
            if "escena_macro" in mapa and mapa["escena_macro"]:
                cfg["escena_macro"] = mapa["escena_macro"]
            if "modo_macro" in mapa and mapa["modo_macro"].upper() in ("NORMAL", "EVENTO_PROXIMO", "RIESGO_ON", "RIESGO_OFF"):
                cfg["modo_macro"] = mapa["modo_macro"].upper()
            if "sesgo_macro" in mapa and mapa["sesgo_macro"].upper() in ("NEUTRAL", "ALCISTA", "BAJISTA"):
                cfg["sesgo_macro"] = mapa["sesgo_macro"].upper()
            if "pausa_inmediata_noticia" in mapa:
                cfg["pausa_inmediata_noticia"] = cls._parsear_bool(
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
                cfg["bloquear_evento_macro"] = cls._parsear_bool(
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
                    cfg[_k_agot] = cls._parsear_bool(mapa[_k_agot], cfg[_k_agot])
            if "sensibilidad_desaceleracion" in mapa:
                sens_csv = str(mapa["sensibilidad_desaceleracion"]).strip()
                if sens_csv in cls.SENSIBILIDADES_DESACELERACION_VALIDAS:
                    cfg["sensibilidad_desaceleracion"] = sens_csv
            for _k_abs in ("absorcion_impulso_activa", "absorcion_en_ventas", "pausa_sana_impulso_activa"):
                if _k_abs in mapa:
                    cfg[_k_abs] = cls._parsear_bool(mapa[_k_abs], cfg[_k_abs])
            if "desac_al_bajar_umbral" in mapa:
                cfg["desac_al_bajar_umbral"] = cls._parsear_bool(
                    mapa["desac_al_bajar_umbral"],
                    cfg["desac_al_bajar_umbral"],
                )
            if "desac_umbral_bajar" in mapa and mapa["desac_umbral_bajar"]:
                cfg["desac_umbral_bajar"] = float(
                    np.clip(float(mapa["desac_umbral_bajar"]), 2.0, 9.5)
                )
            for _k_conf in ("confirmacion_entrada_activa", "confirmacion_quiebre_activa", "etiqueta_neutral_lateral", "histeresis_activa"):
                if _k_conf in mapa:
                    cfg[_k_conf] = cls._parsear_bool(mapa[_k_conf], cfg[_k_conf])
            if "histeresis_umbral_mantener" in mapa and str(mapa["histeresis_umbral_mantener"]).strip():
                try:
                    cfg["histeresis_umbral_mantener"] = float(
                        np.clip(float(mapa["histeresis_umbral_mantener"]), 1.0, 9.5)
                    )
                except (TypeError, ValueError):
                    pass
            if "confirmacion_senales_activa" in mapa:
                cfg["confirmacion_senales_activa"] = cls._parsear_bool(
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
                cfg["desac_salida_personalizada_activa"] = cls._parsear_bool(
                    mapa["desac_salida_personalizada_activa"],
                    cfg["desac_salida_personalizada_activa"],
                )
            if "desac_salida_por_confluencia" in mapa:
                cfg["desac_salida_por_confluencia"] = cls._parsear_bool(
                    mapa["desac_salida_por_confluencia"],
                    cfg["desac_salida_por_confluencia"],
                )
            if "desac_umbral_confluencia_salida" in mapa and mapa["desac_umbral_confluencia_salida"]:
                cfg["desac_umbral_confluencia_salida"] = float(
                    np.clip(float(mapa["desac_umbral_confluencia_salida"]), 0.0, 10.0)
                )
            if "desac_salida_por_impulso" in mapa:
                cfg["desac_salida_por_impulso"] = cls._parsear_bool(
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
        except Exception:
            return cls._valores_por_defecto()

        return cfg

    @classmethod
    def guardar_claves(cls, cambios: dict) -> str:
        """Guarda solo estas claves sobre la configuración del archivo: los demás cambios de la sesión que
        aún no se guardaron (sin pulsar «Guardar») no se escriben."""
        cfg = cls.cargar_configuracion()
        cfg.update(copy.deepcopy(cambios))
        ruta = cls.guardar_configuracion(cfg)
        inicial = st.session_state.get("cfg_inicial")
        if isinstance(inicial, dict):
            inicial.update(copy.deepcopy(cambios))
        return ruta

    @classmethod
    def guardar_configuracion(cls, params: dict) -> str:
        ruta_csv = cls._ruta_csv()
        carpeta = os.path.dirname(ruta_csv)
        if carpeta:
            os.makedirs(carpeta, exist_ok=True)
        filas = cls.filas_configuracion(params)
        escribir_texto_atomico(ruta_csv, pd.DataFrame(filas).to_csv(index=False))
        return ruta_csv

    @classmethod
    def filas_configuracion(cls, params: dict, efectos: bool = True) -> list[dict]:
        """Filas (parametro, valor) que se escriben en el archivo de configuración. Con `efectos=False` no
        toca la sesión: sirve para comparar lo que se guardaría con lo guardado (aviso de cambios)."""
        if "riesgo_pct_ui" in params and params["riesgo_pct_ui"] is not None:
            riesgo_pct_guardar = round(
                float(np.clip(float(params["riesgo_pct_ui"]), 0.1, 15.0)), 4
            )
        else:
            riesgo_raw = float(params["riesgo_pct"])
            if "slider_riesgo_pct" in st.session_state and riesgo_raw <= 0.15:
                riesgo_pct_guardar = round(
                    float(np.clip(float(st.session_state["slider_riesgo_pct"]), 0.1, 15.0)),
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
                        st.session_state.get(
                            "slider_exposicion_max_pct",
                            st.session_state.get("mem_exposicion_max_pct", 50.0),
                        ),
                    )
                ),
                10.0,
                100.0,
            )
        )
        permitir_frac_val = cls._parsear_bool(
            params.get(
                "permitir_fraccionadas",
                st.session_state.get(
                    "chk_acciones_fraccionadas",
                    st.session_state.get("mem_acciones_fraccionadas", False),
                ),
            ),
            False,
        )

        metodo_sl_val = normalizar_metodo_sl(
            params.get("metodo_sl", st.session_state.get("metodo_sl_select", "ATR + Piso mínimo"))
        )

        mult_atr_sl_val = float(
            params.get("mult_atr_sl", st.session_state.get("slider_mult_atr_sl", 1.50))
        )
        piso_sl_pct_val = float(
            params.get(
                "piso_sl_valor",
                params.get(
                    "piso_sl_pct",
                    st.session_state.get(
                        "piso_sl_pct_input",
                        st.session_state.get("slider_piso_sl_pct", 0.20),
                    ),
                ),
            )
        )
        tipo_piso_sl_val = str(
            params.get(
                "tipo_piso_sl",
                st.session_state.get(
                    "tipo_piso_sl", st.session_state.get("mem_tipo_piso_sl", "%")
                ),
            )
        ).strip()
        if tipo_piso_sl_val not in ("%", "$"):
            tipo_piso_sl_val = "%"

        sl_pct_fijo_val = float(
            params.get("sl_pct_fijo", st.session_state.get("slider_sl_pct_fijo", 0.50))
        )
        lookback_sl_val = int(
            round(
                float(
                    params.get(
                        "lookback_estructura_sl",
                        st.session_state.get("slider_lookback_estructura_sl", 20),
                    )
                )
            )
        )
        mult_rango_sl_val = float(
            params.get("mult_rango_sl", st.session_state.get("slider_mult_rango_sl", 1.00))
        )
        tipo_delta_sl_val = str(
            params.get(
                "tipo_delta_sl",
                st.session_state.get(
                    "tipo_delta_sl", st.session_state.get("mem_tipo_delta_sl", "%")
                ),
            )
        ).strip()
        if tipo_delta_sl_val not in ("%", "$"):
            tipo_delta_sl_val = "%"

        delta_sl_valor_val = float(
            params.get(
                "delta_sl_valor",
                st.session_state.get(
                    "delta_sl_valor",
                    params.get("delta_sl_pct", st.session_state.get("mem_delta_sl_valor", 0.10)),
                ),
            )
        )
        delta_sl_pct_val = (
            delta_sl_valor_val if tipo_delta_sl_val == "%" else 0.0
        )

        if efectos:
            # Actualiza memoria secundaria en sesión y cfg sin tocar keys de widgets ya instanciados
            st.session_state["mem_exposicion_max_pct"] = exposicion_max_pct_val
            st.session_state["mem_acciones_fraccionadas"] = permitir_frac_val
            st.session_state["mem_metodo_sl"] = metodo_sl_val
            st.session_state["mem_mult_atr_sl"] = mult_atr_sl_val
            st.session_state["mem_piso_sl_pct"] = piso_sl_pct_val
            st.session_state["mem_piso_sl_valor"] = piso_sl_pct_val
            st.session_state["mem_tipo_piso_sl"] = tipo_piso_sl_val
            st.session_state["mem_sl_pct_fijo"] = sl_pct_fijo_val
            st.session_state["mem_lookback_estructura_sl"] = lookback_sl_val
            st.session_state["mem_mult_rango_sl"] = mult_rango_sl_val
            st.session_state["mem_delta_sl_valor"] = delta_sl_valor_val
            st.session_state["mem_tipo_delta_sl"] = tipo_delta_sl_val
            st.session_state["mem_delta_sl_pct"] = delta_sl_pct_val

            cfg_mem = st.session_state.get("cfg_inicial")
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

        vistas_raw = params.get("vistas", {})
        vistas_dict = dict(vistas_raw) if isinstance(vistas_raw, dict) else {}
        ocultar_fav = bool(vistas_dict.get("ocultar_favoritos", False))
        vistas_dict["ocultar_favoritos"] = ocultar_fav
        vistas_json = json.dumps(vistas_dict, ensure_ascii=False)

        marcos_mtf = cls._parsear_marcos_consenso(
            params.get("marcos_consenso_mtf", ["5m", "15m", "1h"])
        )

        favoritos_raw = params.get("favoritos_ejecucion")
        if favoritos_raw is None:
            favoritos_raw = st.session_state.get("favoritos_ejecucion", [])
        favoritos_guardar = cls._parsear_lista_tickers(favoritos_raw)

        filtro_modo_raw = params.get("filtro_filas_modo")
        if filtro_modo_raw is None and isinstance(params.get("filtro_filas"), dict):
            filtro_modo_raw = params["filtro_filas"].get("modo")
        if filtro_modo_raw is None:
            filtro_modo_raw = st.session_state.get("filtro_filas_modo", "Todos los activos")
        filtro_modo_guardar = str(filtro_modo_raw).strip()
        if filtro_modo_guardar not in cls.MODOS_FILTRO_FILAS_VALIDOS:
            filtro_modo_guardar = "Todos los activos"

        filtro_esp_raw = params.get("filtro_filas_especificos")
        if filtro_esp_raw is None and isinstance(params.get("filtro_filas"), dict):
            filtro_esp_raw = params["filtro_filas"].get("tickers")
        if filtro_esp_raw is None:
            filtro_esp_raw = st.session_state.get("filtro_filas_especificos", [])
        filtro_esp_guardar = cls._parsear_lista_tickers(filtro_esp_raw)

        hm_activo_guardar = cls._parsear_bool(
            params.get(
                "hm_filtro_estados_activo",
                st.session_state.get("hm_filtro_estados_activo", False),
            ),
            False,
        )
        hm_long_guardar = cls._parsear_bool(
            params.get(
                "hm_chk_long_alcista",
                st.session_state.get("hm_chk_long_alcista", True),
            ),
            True,
        )
        hm_neutral_guardar = cls._parsear_bool(
            params.get(
                "hm_chk_neutral",
                st.session_state.get("hm_chk_neutral", True),
            ),
            True,
        )
        hm_short_guardar = cls._parsear_bool(
            params.get(
                "hm_chk_short_bajista",
                st.session_state.get("hm_chk_short_bajista", True),
            ),
            True,
        )
        hm_subconjuntos_raw = params.get(
            "hm_subconjuntos_estados",
            params.get("subconjuntos", st.session_state.get("hm_subconjuntos_estados", [])),
        )
        hm_subconjuntos_guardar = normalizar_subconjuntos_hm(hm_subconjuntos_raw)

        ntfy_reglas_raw = params.get("ntfy_reglas_tickers")
        if ntfy_reglas_raw is None:
            ntfy_reglas_raw = st.session_state.get("ntfy_reglas_tickers", {})
        ntfy_reglas_guardar = cls._parsear_reglas_ntfy_tickers(ntfy_reglas_raw)

        cond_pos_raw = params.get("condiciones_cierre_default")
        if cond_pos_raw is None:
            cond_pos_raw = st.session_state.get("condiciones_cierre_default", CONDICIONES_CIERRE_DEFAULT)
        cond_pos_guardar = cls._parsear_condiciones_cierre_default(cond_pos_raw)

        ntfy_tickers_raw = params.get("ntfy_tickers_especificos")
        if ntfy_tickers_raw is None:
            ntfy_tickers_raw = list(ntfy_reglas_guardar.keys())
        ntfy_tickers_guardar = cls._parsear_lista_tickers(ntfy_tickers_raw)
        if not ntfy_tickers_guardar and ntfy_reglas_guardar:
            ntfy_tickers_guardar = list(ntfy_reglas_guardar.keys())

        alertas_activas_raw = params.get("alertas_precio_activas")
        if alertas_activas_raw is None:
            alertas_activas_raw = st.session_state.get("alertas_precio_activas", [])
        alertas_activas_guardar = cls._parsear_lista_alertas(alertas_activas_raw)

        alertas_disparadas_raw = params.get("alertas_precio_disparadas")
        if alertas_disparadas_raw is None:
            alertas_disparadas_raw = st.session_state.get("alertas_precio_disparadas", [])
        alertas_disparadas_guardar = cls._parsear_lista_alertas(alertas_disparadas_raw)

        mov_guardar = movimientos_fuertes.normalizar_config(
            {
                k: params.get(k, st.session_state.get(k))
                for k in movimientos_fuertes.CLAVES_CFG
                if k in params or k in st.session_state
            }
        )

        alcances_guardar = alcances_avisos.normalizar_config(
            {
                **params,
                **{
                    k: params.get(k, st.session_state.get(k))
                    for k in alcances_avisos.CLAVES_CFG
                    if k in params or k in st.session_state
                },
            }
        )

        ntfy_alcance_val = str(params.get("ntfy_alcance", "General")).strip()
        if ntfy_alcance_val not in cls.ALCANCES_NTFY_VALIDOS:
            ntfy_alcance_val = "Solo favoritos" if bool(params.get("ntfy_solo_favoritos", False)) else "General"

        ntfy_tipo_senal_val = str(params.get("ntfy_tipo_senal", "Ambas")).strip()
        if ntfy_tipo_senal_val not in cls.TIPOS_SENAL_NTFY_VALIDOS:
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
                            st.session_state.get("toggle_auto_guardar_config", False),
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
                            st.session_state.get("toggle_cache_precargada", False),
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
                            st.session_state.get(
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
                                    st.session_state.get(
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
                        st.session_state.get("hm_orden_metricas", "Sin ordenamiento"),
                    )
                    or "Sin ordenamiento"
                ),
            },
            *[
                {
                    "parametro": _meta_tc["clave_cfg"],
                    "valor": json.dumps(
                        leer_estado_menu_tabla(
                            _tkey_tc,
                            session_state=st.session_state,
                            fallback=params.get(_meta_tc["clave_cfg"]),
                        ),
                        ensure_ascii=False,
                    ),
                }
                for _tkey_tc, _meta_tc in TABLAS_CON_MENU.items()
            ],
            {"parametro": "vistas", "valor": vistas_json},
            {"parametro": "ocultar_favoritos", "valor": str(ocultar_fav)},
            {
                "parametro": "gestion_riesgo_activa",
                "valor": str(
                    bool(
                        params.get(
                            "gestion_riesgo_activa",
                            st.session_state.get("chk_gestion_riesgo_activa", True),
                        )
                    )
                ),
            },
            {"parametro": "capital", "valor": str(float(params["capital"]))},
            {"parametro": "riesgo_pct", "valor": str(riesgo_pct_guardar)},
            {"parametro": "ratio_rr", "valor": str(float(params["ratio_rr"]))},
            {"parametro": "exposicion_max_pct", "valor": str(exposicion_max_pct_val)},
            {"parametro": "permitir_fraccionadas", "valor": str(permitir_frac_val)},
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
                            st.session_state.get("chk_limite_perdida_diaria", False),
                        )
                    )
                ),
            },
            {
                "parametro": "limite_perdida_diaria_tipo",
                "valor": str(
                    params.get(
                        "limite_perdida_diaria_tipo",
                        st.session_state.get("sel_limite_perdida_diaria_tipo", "%"),
                    )
                ),
            },
            {
                "parametro": "limite_perdida_diaria_valor",
                "valor": str(
                    float(
                        params.get(
                            "limite_perdida_diaria_valor",
                            st.session_state.get("num_limite_perdida_diaria_valor", 2.0),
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
                            st.session_state.get("num_limite_perdidas_seguidas", 0),
                        )
                    )
                ),
            },
            {
                "parametro": "limite_perdida_incluir_flotante",
                "valor": str(
                    bool(
                        params.get(
                            "limite_perdida_incluir_flotante",
                            st.session_state.get("chk_limite_perdida_incluir_flotante", True),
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
                        st.session_state.get(
                            "mem_calibracion_objetivo_r",
                            params.get("objetivo_r_calibracion", 1.0),
                        )
                    )
                ),
            },
            {
                "parametro": "sl_cfg_calibracion",
                "valor": json.dumps(
                    st.session_state.get(
                        "mem_sl_cfg_calibracion",
                        params.get("sl_cfg_calibracion"),
                    ),
                    ensure_ascii=False,
                    sort_keys=True,
                )
                if isinstance(
                    st.session_state.get(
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
                "parametro": "ntfy_alertar_desaceleracion",
                "valor": str(
                    bool(
                        params.get(
                            "ntfy_alertar_desaceleracion",
                            st.session_state.get("ntfy_alertar_desaceleracion", True),
                        )
                    )
                ),
            },
            *[
                {
                    "parametro": clave_aviso,
                    "valor": str(
                        bool(params.get(clave_aviso, st.session_state.get(clave_aviso, False)))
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
                            st.session_state.get("ntfy_alertar_posiciones", True),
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
                            st.session_state.get("mem_deteccion_agotamiento_activa", True),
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
                                st.session_state.get("mem_deteccion_desaceleracion", True),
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
                                st.session_state.get("chk_deteccion_divergencia_activa", True),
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
                        st.session_state.get(
                            "radio_sensibilidad_desaceleracion", "Balanceada"
                        ),
                    )
                ),
            },
            *[
                {
                    "parametro": _k_abs,
                    "valor": str(bool(params.get(_k_abs, st.session_state.get(f"chk_{_k_abs}", st.session_state.get(f"mem_{_k_abs}", _def_abs))))),
                }
                for _k_abs, _def_abs in (("absorcion_impulso_activa", True), ("absorcion_en_ventas", False), ("pausa_sana_impulso_activa", True))
            ],
            {
                "parametro": "desac_al_bajar_umbral",
                "valor": str(
                    bool(
                        params.get(
                            "desac_al_bajar_umbral",
                            st.session_state.get(
                                "chk_desac_al_bajar_umbral",
                                st.session_state.get("mem_desac_al_bajar_umbral", False),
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
                                    st.session_state.get(
                                        "slider_desac_umbral_bajar",
                                        st.session_state.get("mem_desac_umbral_bajar", 7.0),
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
                    "valor": str(bool(params.get(f"{_k_conf}_guardado", params.get(_k_conf, st.session_state.get(f"chk_{_k_conf}", st.session_state.get(f"mem_{_k_conf}", False)))))),
                }
                for _k_conf in ("confirmacion_senales_activa", "confirmacion_entrada_activa", "confirmacion_quiebre_activa", "etiqueta_neutral_lateral", "histeresis_activa")
            ],
            {
                "parametro": "histeresis_umbral_mantener",
                "valor": str(
                    float(
                        np.clip(
                            float(
                                params.get(
                                    "histeresis_umbral_mantener",
                                    st.session_state.get("mem_histeresis_umbral_mantener", 4.0),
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
                    "valor": str(int(np.clip(int(params.get(_k_conf, st.session_state.get(f"slider_{_k_conf}", st.session_state.get(f"mem_{_k_conf}", 2)))), 2, 5))),
                }
                for _k_conf in ("confirmacion_entrada_velas", "confirmacion_quiebre_velas")
            ],
            {
                "parametro": "desac_salida_personalizada_activa",
                "valor": str(
                    bool(
                        params.get(
                            "desac_salida_personalizada_activa",
                            st.session_state.get("chk_desac_salida_activa", False),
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
                            st.session_state.get("mem_desac_salida_por_confluencia", True),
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
                            st.session_state.get("mem_desac_umbral_confluencia_salida", 2.0),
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
                            st.session_state.get("mem_desac_salida_por_impulso", True),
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
                            st.session_state.get("mem_desac_umbral_impulso_salida", 20.0),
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
                            st.session_state.get("ntfy_alertas_precio", True),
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
                            st.session_state.get("ntfy_movil_senales", True),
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
                            st.session_state.get("ntfy_movil_alertas", True),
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
                            st.session_state.get("browser_notif_senales", False),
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
                            st.session_state.get(
                                "_mem_browser_sonido_senales",
                                st.session_state.get("browser_sonido_senales", True),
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
                            st.session_state.get("browser_notif_alertas", False),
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
                            st.session_state.get(
                                "_mem_browser_sonido_alertas",
                                st.session_state.get("browser_sonido_alertas", True),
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
                    bool(params.get("ntfy_alertar_senales", st.session_state.get("ntfy_alertar_senales", True)))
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
                            st.session_state.get(
                                "premarket_universo_modo",
                                st.session_state.get(
                                    "_mem_premarket_universo_modo",
                                    "Radar + Líderes líquidos (~35)",
                                ),
                            ),
                        )
                    ).strip()
                    if str(
                        params.get(
                            "premarket_universo_modo",
                            st.session_state.get(
                                "premarket_universo_modo",
                                st.session_state.get(
                                    "_mem_premarket_universo_modo",
                                    "Radar + Líderes líquidos (~35)",
                                ),
                            ),
                        )
                    ).strip()
                    in cls.PREMARKET_UNIVERSOS_VALIDOS
                    else "Radar + Líderes líquidos (~35)"
                ),
            },
            {
                "parametro": "premarket_tickers_extra",
                "valor": str(
                    params.get(
                        "premarket_tickers_extra",
                        st.session_state.get(
                            "premarket_tickers_extra",
                            st.session_state.get("_mem_premarket_tickers_extra", ""),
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
                            st.session_state.get(
                                "premarket_filtro_dir",
                                st.session_state.get("_mem_premarket_filtro_dir", "Todos"),
                            ),
                        )
                    ).strip()
                    if str(
                        params.get(
                            "premarket_filtro_dir",
                            st.session_state.get(
                                "premarket_filtro_dir",
                                st.session_state.get("_mem_premarket_filtro_dir", "Todos"),
                            ),
                        )
                    ).strip()
                    in cls.PREMARKET_DIRS_VALIDAS
                    else "Todos"
                ),
            },
            {
                "parametro": "premarket_filtro_gap_min",
                "valor": str(
                    float(
                        np.clip(
                            cls._parsear_float(
                                params.get(
                                    "premarket_filtro_gap_min",
                                    st.session_state.get(
                                        "premarket_filtro_gap_min",
                                        st.session_state.get(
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
                            cls._parsear_int(
                                params.get(
                                    "premarket_filtro_vol_min",
                                    st.session_state.get(
                                        "premarket_filtro_vol_min",
                                        st.session_state.get(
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
                            st.session_state.get(
                                "premarket_solo_recomendados",
                                st.session_state.get(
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
                            st.session_state.get("toggle_grabar_senales", False),
                        )
                    )
                ),
            },
            {
                "parametro": "grabar_vivo_alcance",
                "valor": str(
                    params.get(
                        "grabar_vivo_alcance",
                        st.session_state.get("_mem_grabar_vivo_alcance", "Todos los activos"),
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
                                st.session_state.get("_mem_grabar_vivo_tickers", []),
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
                        st.session_state.get("_mem_grabar_retro_alcance", "Todos los activos"),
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
                                st.session_state.get("_mem_grabar_retro_tickers", []),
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
                        st.session_state.get("_mem_grabar_direccion", "Ambos"),
                    )
                    or "Ambos"
                ),
            },
            {
                "parametro": "modo_replay",
                "valor": str(
                    bool(
                        params.get(
                            "modo_replay",
                            st.session_state.get("toggle_modo_replay", False),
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
                            st.session_state.get("replay_ts_iso", ""),
                        )
                        or ""
                    ).strip()
                    if bool(
                        params.get(
                            "modo_replay",
                            st.session_state.get("toggle_modo_replay", False),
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
                            st.session_state.get(
                                "chk_replay_operaciones_ficticias",
                                st.session_state.get(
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
                            st.session_state.get("chk_contexto_macro_activo", True),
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

    @classmethod
    def _sincronizar_secciones_a_session_state(
        cls,
        cfg: dict,
        secciones: list[str] | tuple[str, ...] | set[str] | None = None,
        *,
        desde_chunckie: bool = False,
    ) -> list[str]:
        """Sincroniza en st.session_state únicamente las secciones indicadas (o todas si secciones es None)."""
        es_completo = secciones is None
        secs = (
            list(ORDEN_SECCIONES_PRESET)
            if es_completo
            else PresetManager.normalizar_secciones(list(secciones))
        )
        sec_set = set(secs)
        st.session_state["cfg_inicial"] = cfg

        if "config" in sec_set:
            marco_cfg = str(cfg.get("marco", "5m")).strip()
            st.session_state["radio_marco_global"] = (
                marco_cfg if marco_cfg in cls.MARCOS_VALIDOS else "5m"
            )
            st.session_state["toggle_auto_refresh"] = bool(cfg.get("auto_refresh", True))
            st.session_state["toggle_auto_guardar_config"] = bool(cfg.get("auto_guardar_config", False))
            st.session_state["toggle_cache_precargada"] = bool(cfg.get("cache_precargada", False))
            st.session_state["toggle_solo_velas_cerradas"] = bool(
                cfg.get(
                    "solo_velas_cerradas",
                    getattr(config, "EVALUAR_SOLO_VELAS_CERRADAS", True),
                )
            )
            st.session_state["num_sync_buffer_seg"] = int(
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
            st.session_state["toggle_horario_extendido"] = bool(
                cfg.get("horario_extendido", False)
            )
            per_cfg = str(cfg.get("periodo", "10d")).strip()
            st.session_state["select_periodo_historial"] = (
                per_cfg if per_cfg in ("5d", "10d", "1mo", "60d") else "10d"
            )

        if "riesgo" in sec_set:
            st.session_state["chk_gestion_riesgo_activa"] = bool(
                cfg.get("gestion_riesgo_activa", True)
            )
            st.session_state["num_capital_cuenta"] = float(cfg.get("capital", 25000.0))
            rr_sync = float(np.clip(float(cfg.get("ratio_rr", 2.0)), 0.5, 10.0))
            st.session_state["num_ratio_rr"] = round(round(rr_sync * 2.0) / 2.0, 1)
            st.session_state["slider_riesgo_pct"] = cls._a_porcentaje_riesgo_ui(
                cfg.get("riesgo_pct", 0.5)
            )
            exposicion_cfg = float(
                np.clip(float(cfg.get("exposicion_max_pct", 50.0)), 10.0, 100.0)
            )
            st.session_state["slider_exposicion_max_pct"] = exposicion_cfg
            st.session_state["mem_exposicion_max_pct"] = exposicion_cfg
            permitir_frac_cfg = bool(cfg.get("permitir_fraccionadas", False))
            st.session_state["chk_acciones_fraccionadas"] = permitir_frac_cfg
            st.session_state["mem_acciones_fraccionadas"] = permitir_frac_cfg

            metodo_cfg = normalizar_metodo_sl(cfg.get("metodo_sl", "ATR + Piso mínimo"))
            piso_cfg = float(cfg.get("piso_sl_valor", cfg.get("piso_sl_pct", 0.20)))
            tipo_piso_cfg = str(cfg.get("tipo_piso_sl", "%")).strip()
            if tipo_piso_cfg not in ("%", "$"):
                tipo_piso_cfg = "%"
            delta_cfg = float(cfg.get("delta_sl_valor", cfg.get("delta_sl_pct", 0.10)))
            tipo_delta_cfg = str(cfg.get("tipo_delta_sl", "%")).strip()
            if tipo_delta_cfg not in ("%", "$"):
                tipo_delta_cfg = "%"

            st.session_state["metodo_sl_select"] = metodo_cfg
            st.session_state["slider_mult_atr_sl"] = float(cfg.get("mult_atr_sl", 1.50))
            st.session_state["slider_piso_sl_pct"] = piso_cfg
            st.session_state["piso_sl_pct_input"] = max(0.0, piso_cfg)
            st.session_state["tipo_piso_sl"] = tipo_piso_cfg
            st.session_state["slider_sl_pct_fijo"] = float(cfg.get("sl_pct_fijo", 0.50))
            st.session_state["slider_lookback_estructura_sl"] = int(
                np.clip(int(cfg.get("lookback_estructura_sl", 20)), 5, 100)
            )
            st.session_state["slider_mult_rango_sl"] = float(cfg.get("mult_rango_sl", 1.00))
            st.session_state["delta_sl_valor"] = max(0.0, delta_cfg)
            st.session_state["tipo_delta_sl"] = tipo_delta_cfg

            st.session_state["mem_metodo_sl"] = metodo_cfg
            st.session_state["mem_mult_atr_sl"] = float(cfg.get("mult_atr_sl", 1.50))
            st.session_state["mem_piso_sl_pct"] = piso_cfg
            st.session_state["mem_piso_sl_valor"] = piso_cfg
            st.session_state["mem_tipo_piso_sl"] = tipo_piso_cfg
            st.session_state["mem_sl_pct_fijo"] = float(cfg.get("sl_pct_fijo", 0.50))
            st.session_state["mem_lookback_estructura_sl"] = st.session_state["slider_lookback_estructura_sl"]
            st.session_state["mem_mult_rango_sl"] = float(cfg.get("mult_rango_sl", 1.00))
            st.session_state["mem_delta_sl_valor"] = max(0.0, delta_cfg)
            st.session_state["mem_tipo_delta_sl"] = tipo_delta_cfg
            st.session_state["mem_delta_sl_pct"] = delta_cfg if tipo_delta_cfg == "%" else 0.0
            st.session_state["chk_limite_perdida_diaria"] = bool(
                cfg.get("limite_perdida_diaria_activo", False)
            )
            tipo_lim_d = str(cfg.get("limite_perdida_diaria_tipo", "%"))
            if tipo_lim_d not in ("%", "$"):
                tipo_lim_d = "%"
            st.session_state["sel_limite_perdida_diaria_tipo"] = tipo_lim_d
            st.session_state["num_limite_perdida_diaria_valor"] = max(
                0.1, float(cfg.get("limite_perdida_diaria_valor", 2.0))
            )
            st.session_state["num_limite_perdidas_seguidas"] = max(
                0, int(cfg.get("limite_perdidas_seguidas", 0))
            )
            st.session_state["chk_limite_perdida_incluir_flotante"] = bool(
                cfg.get("limite_perdida_incluir_flotante", True)
            )

        if "radar" in sec_set:
            tks_radar = cls._parsear_lista_tickers(cfg.get("tickers", [])) or list(config.WATCHLIST)
            st.session_state["tickers_intradia"] = list(tks_radar)
            st.session_state["opciones_tickers"] = list(tks_radar)
            st.session_state["radar_tickers_multiselect"] = list(tks_radar)
            st.session_state["historial_borrados_tickers"] = []
            st.session_state["ultimos_tickers_borrados"] = []
            st.session_state["ultimo_ticker_borrado"] = ""
            st.session_state["input_nuevo_ticker"] = ""
            for cache_key in ("_mtf_intradia_cache", "_mtf_diario_cache"):
                cache_obj = st.session_state.get(cache_key)
                if isinstance(cache_obj, dict) and isinstance(cache_obj.get("fallidos"), set):
                    cache_obj["fallidos"].difference_update(tks_radar)

            favoritos_cargados = cls._parsear_lista_tickers(cfg.get("favoritos_ejecucion", []))
            st.session_state["favoritos_ejecucion"] = list(favoritos_cargados)
            st.session_state["multiselect_favoritos_ejecucion"] = list(favoritos_cargados)

        if "filtros_hm" in sec_set:
            modo_filtro_cfg = str(cfg.get("filtro_filas_modo", "Todos los activos")).strip()
            if modo_filtro_cfg not in cls.MODOS_FILTRO_FILAS_VALIDOS:
                modo_filtro_cfg = "Todos los activos"
            st.session_state["filtro_filas_modo"] = modo_filtro_cfg
            st.session_state["filtro_filas_especificos"] = cls._parsear_lista_tickers(
                cfg.get("filtro_filas_especificos", [])
            )

            activo_hm_cfg = bool(cfg.get("hm_filtro_estados_activo", False))
            st.session_state["hm_chk_long_alcista"] = bool(
                cfg.get("hm_chk_long_alcista", True)
            )
            st.session_state["hm_chk_neutral"] = bool(
                cfg.get("hm_chk_neutral", True)
            )
            st.session_state["hm_chk_short_bajista"] = bool(
                cfg.get("hm_chk_short_bajista", True)
            )
            sub_cargados = normalizar_subconjuntos_hm(cfg.get("hm_subconjuntos_estados", []))
            if not activo_hm_cfg and "hm_filtro_estados_activo" in cfg:
                sub_cargados = []
            elif activo_hm_cfg and not sub_cargados:
                from ui.sidebar_helpers import normalizar_subconjunto_estados

                sub_ini = normalizar_subconjunto_estados(
                    long_alcista=bool(cfg.get("hm_chk_long_alcista", True)),
                    neutral=bool(cfg.get("hm_chk_neutral", True)),
                    short_bajista=bool(cfg.get("hm_chk_short_bajista", True)),
                )
                if sub_ini:
                    sub_cargados = [sub_ini]
            st.session_state["hm_subconjuntos_estados"] = sub_cargados
            st.session_state["hm_filtro_estados_activo"] = bool(sub_cargados)
            ord_hm_cfg = str(cfg.get("hm_orden_metricas", "Sin ordenamiento") or "Sin ordenamiento").strip()
            if ord_hm_cfg not in OPCIONES_ORDEN_HEATMAPS:
                ord_hm_cfg = "Sin ordenamiento"
            st.session_state["hm_orden_metricas"] = ord_hm_cfg
            st.session_state["hm_sub_borrador"] = []
            st.session_state["hm_aviso_subconjunto"] = ""
            st.session_state["pag_num_hm_tab1"] = 1
            st.session_state.pop("_hm_filtro_estados_cache", None)
            st.session_state.pop("_hm_ultima_seleccion_estados", None)

        if "vistas" in sec_set:
            vistas = cfg.get("vistas", {}) if isinstance(cfg.get("vistas"), dict) else {}
            st.session_state["vista_col_ticker"] = bool(vistas.get("ticker", True))
            st.session_state["vista_col_contexto"] = bool(vistas.get("contexto", True))
            st.session_state["mem_vista_col_contexto"] = bool(vistas.get("contexto", True))
            st.session_state["vista_col_mtf"] = bool(vistas.get("mtf", True))
            st.session_state["vista_col_estructura"] = bool(vistas.get("estructura", True))
            st.session_state["vista_col_gestion_riesgo"] = bool(vistas.get("gestion_riesgo", True))
            st.session_state["mem_vista_col_gestion_riesgo"] = bool(vistas.get("gestion_riesgo", True))
            st.session_state["vista_col_volumen"] = bool(vistas.get("volumen", True))
            st.session_state["vista_col_veredicto"] = bool(vistas.get("veredicto", True))
            st.session_state["vista_col_metricas"] = bool(vistas.get("metricas", True))
            st.session_state["vista_ocultar_cuadro_ejecucion"] = bool(
                vistas.get("ocultar_cuadro_ejecucion", False)
            )
            ocultar_fav_val = bool(vistas.get("ocultar_favoritos", False))
            st.session_state["vista_ocultar_favoritos"] = ocultar_fav_val
            st.session_state["_prev_vista_ocultar_favoritos"] = ocultar_fav_val
            # Copias fuera del widget (ver VISTAS_CASILLAS en ui/sidebar_general.py)
            for _k_vista in (
                "vista_col_ticker", "vista_col_contexto", "vista_col_mtf", "vista_col_estructura",
                "vista_col_gestion_riesgo", "vista_col_volumen", "vista_col_veredicto",
                "vista_col_metricas", "vista_ocultar_cuadro_ejecucion", "vista_ocultar_favoritos",
            ):
                st.session_state[f"mem_{_k_vista}"] = bool(st.session_state[_k_vista])

        if "macro" in sec_set:
            st.session_state["chk_contexto_macro_activo"] = bool(
                cfg.get("contexto_macro_activo", True)
            )
            st.session_state["macro_escena_select"] = escena_desde_cfg(cfg)
            st.session_state["mem_tickers_pausa_noticia"] = str(cfg.get("tickers_pausa_noticia", ""))
            tks_pausa = cls._parsear_lista_tickers(cfg.get("tickers_pausa_noticia", ""))
            st.session_state["macro_tickers_pausa_sel"] = list(tks_pausa)
            st.session_state["macro_modo_select"] = str(cfg.get("modo_macro", "NORMAL")).upper()
            st.session_state["macro_sesgo_select"] = str(cfg.get("sesgo_macro", "NEUTRAL")).upper()
            st.session_state["macro_pausa_chk"] = bool(cfg.get("pausa_inmediata_noticia", False))
            alc_pausa = str(cfg.get("alcance_pausa_noticia", "Todos los activos")).strip()
            st.session_state["macro_alcance_pausa_select"] = (
                alc_pausa
                if alc_pausa in ("Todos los activos", "Solo activos indicados")
                else "Todos los activos"
            )
            st.session_state["macro_bloqueo_chk"] = bool(cfg.get("bloquear_evento_macro", False))
            st.session_state["slider_ventana_macro_min"] = int(
                np.clip(int(cfg.get("ventana_macro_min", 15)), 5, 60)
            )
            st.session_state["slider_mult_evento_macro"] = float(
                np.clip(float(cfg.get("mult_evento_macro", 0.65)), 0.20, 1.00)
            )
            st.session_state["_macro_eventos_editor_ver"] = (
                int(st.session_state.get("_macro_eventos_editor_ver", 0)) + 1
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
            st.session_state["chk_umbral_confluencia"] = chk_umb_init
            st.session_state["mem_chk_umbral_confluencia"] = chk_umb_init
            st.session_state["slider_umbral_confluencia"] = umb_init
            st.session_state["mem_umbral_veredicto"] = umb_init

        if "combustible" in sec_set:
            st.session_state["chk_filtros_combustible"] = bool(
                cfg.get("filtros_combustible_activos", False)
            )
            st.session_state["slider_rvol_min_senal"] = float(
                np.clip(float(cfg.get("rvol_min_senal", 1.10)), 0.5, 3.0)
            )
            st.session_state["slider_rvol_min_ruptura"] = float(
                np.clip(float(cfg.get("rvol_min_ruptura", 1.25)), 0.8, 4.0)
            )
            st.session_state["slider_rango_orb_min"] = float(
                np.clip(float(cfg.get("rango_orb_min_pct", 0.25)), 0.05, 1.5)
            )

        if "chasing_chop" in sec_set:
            ac_init = bool(cfg.get("filtro_anti_chasing", True))
            chop_init = bool(cfg.get("filtro_regimen_chop", True))
            st.session_state["chk_chasing_chop_activo"] = bool(
                cfg.get("chasing_chop_activo", ac_init or chop_init)
            )
            st.session_state["chk_filtro_anti_chasing"] = ac_init
            st.session_state["slider_max_ext_vwap_atr"] = float(
                np.clip(float(cfg.get("max_ext_vwap_atr", 2.50)), 1.0, 5.0)
            )
            st.session_state["chk_filtro_regimen_chop"] = chop_init
            _v_lat = bool(cfg.get("etiqueta_neutral_lateral", False))
            st.session_state["chk_etiqueta_neutral_lateral"] = _v_lat
            st.session_state["mem_etiqueta_neutral_lateral"] = _v_lat

        if "confirmacion" in sec_set:
            _umb_h = float(np.clip(float(cfg.get("histeresis_umbral_mantener", 4.0)), 1.0, 9.5))
            st.session_state["slider_histeresis_umbral_mantener"] = _umb_h
            st.session_state["mem_histeresis_umbral_mantener"] = _umb_h
            for _k_conf in ("confirmacion_senales_activa", "confirmacion_entrada_activa", "confirmacion_quiebre_activa", "histeresis_activa"):
                _v_conf = bool(cfg.get(_k_conf, False))
                st.session_state[f"chk_{_k_conf}"] = _v_conf
                st.session_state[f"mem_{_k_conf}"] = _v_conf
            for _k_conf in ("confirmacion_entrada_velas", "confirmacion_quiebre_velas"):
                _n_conf = int(np.clip(int(cfg.get(_k_conf, 2)), 2, 5))
                st.session_state[f"slider_{_k_conf}"] = _n_conf
                st.session_state[f"mem_{_k_conf}"] = _n_conf

        if "moduladores" in sec_set:
            mod_reg_init = bool(
                cfg.get("mod_confluencia_regimen", cfg.get("mult_estructura_activo", True))
            )
            mod_setup_init = bool(
                cfg.get("mod_confluencia_setup", cfg.get("mult_estructura_activo", True))
            )
            mod_rvol_init = bool(cfg.get("mod_confluencia_rvol", True))
            mod_ext_esp_init = bool(cfg.get("mod_confluencia_ext_espacio", True))
            st.session_state["chk_moduladores_confluencia_activos"] = bool(
                cfg.get(
                    "moduladores_confluencia_activos",
                    mod_reg_init or mod_setup_init or mod_rvol_init or mod_ext_esp_init,
                )
            )
            st.session_state["chk_mod_confluencia_regimen"] = mod_reg_init
            st.session_state["chk_mod_confluencia_setup"] = mod_setup_init
            st.session_state["chk_mod_confluencia_rvol"] = mod_rvol_init
            st.session_state["chk_mod_confluencia_ext_espacio"] = mod_ext_esp_init

        if "vela_espacio" in sec_set:
            cal_vela_init = bool(cfg.get("filtro_calidad_vela", True))
            esp_niv_init = bool(cfg.get("filtro_espacio_niveles", True))
            esp_ver_init = bool(cfg.get("espacio_solo_con_veredicto", False))
            st.session_state["chk_espacio_niveles_activo"] = bool(
                cfg.get("espacio_niveles_activo", cal_vela_init or esp_niv_init or esp_ver_init)
            )
            st.session_state["chk_filtro_calidad_vela"] = cal_vela_init
            st.session_state["chk_filtro_espacio_niveles"] = esp_niv_init
            st.session_state["chk_espacio_incluir_orb"] = bool(cfg.get("espacio_incluir_orb", True))
            esp_tp_val = float(np.clip(float(cfg.get("espacio_min_tp_pct", 50.0)), 20.0, 95.0))
            st.session_state["slider_espacio_min_tp_pct"] = esp_tp_val
            st.session_state["mem_espacio_min_tp_pct"] = esp_tp_val
            esp_atr_val = float(np.clip(float(cfg.get("espacio_min_atr", 1.50)), 0.50, 3.00))
            st.session_state["slider_espacio_min_atr"] = esp_atr_val
            st.session_state["mem_espacio_min_atr"] = esp_atr_val
            st.session_state["chk_espacio_solo_veredicto"] = esp_ver_init

        if "ponderacion" in sec_set:
            st.session_state["chk_ponderacion_score"] = bool(
                cfg.get("ponderacion_personalizada_activa", False)
            )
            st.session_state["slider_peso_est"] = float(
                np.clip(float(cfg.get("peso_estrategias", 0.50)), 0.0, 1.0)
            )
            st.session_state["slider_peso_ind"] = float(
                np.clip(float(cfg.get("peso_indicadores", 0.30)), 0.0, 1.0)
            )
            st.session_state["slider_peso_flujo"] = float(
                np.clip(float(cfg.get("peso_flujo", 0.20)), 0.0, 1.0)
            )

        if "busqueda_1d" in sec_set:
            st.session_state["busqueda_direccional_1d_cb"] = bool(
                cfg.get("busqueda_direccional_1d", False)
            )
            modo_cfg = str(cfg.get("modo_busqueda_1d", "Solo compras")).strip()
            st.session_state["modo_busqueda_1d_radio"] = (
                modo_cfg
                if modo_cfg in ("Solo compras", "Solo ventas", "A favor de 1D")
                else "Solo compras"
            )

        if "desaceleracion" in sec_set:
            st.session_state["chk_deteccion_desaceleracion"] = bool(
                cfg.get("deteccion_desaceleracion_activa", True)
            )
            st.session_state["mem_deteccion_desaceleracion"] = bool(
                cfg.get("deteccion_desaceleracion_activa", True)
            )
            for _k_agot in ("deteccion_agotamiento_activa", "deteccion_divergencia_activa"):
                _v_agot = bool(cfg.get(_k_agot, True))
                st.session_state[f"chk_{_k_agot}"] = _v_agot
                st.session_state[f"mem_{_k_agot}"] = _v_agot
            sens_cfg = str(cfg.get("sensibilidad_desaceleracion", "Balanceada")).strip()
            st.session_state["radio_sensibilidad_desaceleracion"] = (
                sens_cfg
                if sens_cfg in cls.SENSIBILIDADES_DESACELERACION_VALIDAS
                else "Balanceada"
            )
            bajar_umb_init = bool(cfg.get("desac_al_bajar_umbral", False))
            umb_bajar_val_init = float(
                np.clip(float(cfg.get("desac_umbral_bajar", 7.0)), 2.0, 9.5)
            )
            st.session_state["chk_desac_al_bajar_umbral"] = bajar_umb_init
            for _k_abs, _def_abs in (("absorcion_impulso_activa", True), ("absorcion_en_ventas", False), ("pausa_sana_impulso_activa", True)):
                _v_abs = bool(cfg.get(_k_abs, _def_abs))
                st.session_state[f"chk_{_k_abs}"] = _v_abs
                st.session_state[f"mem_{_k_abs}"] = _v_abs
                if _k_abs in ("absorcion_impulso_activa", "pausa_sana_impulso_activa"):
                    # Copia que usa la casilla (oculta fuera de 5m): mantenerla en sincronía.
                    st.session_state[f"_pref_{_k_abs}"] = _v_abs
            st.session_state["mem_desac_al_bajar_umbral"] = bajar_umb_init
            st.session_state["slider_desac_umbral_bajar"] = umb_bajar_val_init
            st.session_state["mem_desac_umbral_bajar"] = umb_bajar_val_init
            st.session_state["chk_desac_salida_activa"] = bool(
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
            st.session_state["chk_desac_salida_por_confluencia"] = por_conf_init
            st.session_state["mem_desac_salida_por_confluencia"] = por_conf_init
            st.session_state["slider_desac_umbral_confluencia_salida"] = umb_conf_init
            st.session_state["mem_desac_umbral_confluencia_salida"] = umb_conf_init
            st.session_state["chk_desac_salida_por_impulso"] = por_imp_init
            st.session_state["mem_desac_salida_por_impulso"] = por_imp_init
            st.session_state["slider_desac_umbral_impulso_salida"] = umb_imp_init
            st.session_state["mem_desac_umbral_impulso_salida"] = float(umb_imp_init)

        if "mtf" in sec_set:
            exigir_mtf = bool(cfg.get("exigir_alineacion_mtf", True))
            st.session_state["chk_exigir_mtf"] = exigir_mtf
            modo_mtf_cfg = str(cfg.get("mtf_modo_seleccion", "Automático")).strip()
            st.session_state["mtf_modo_seleccion_radio"] = (
                modo_mtf_cfg if modo_mtf_cfg in ("Automático", "Manual") else "Automático"
            )
            st.session_state["mtf_regla_consenso_radio"] = (
                "100% alineados"
                if bool(cfg.get("consenso_mtf_estricto", True))
                else "Mayoría (>50%)"
            )
            marcos_mtf = cls._parsear_marcos_consenso(
                cfg.get("marcos_consenso_mtf", ["5m", "15m", "1h"])
            )
            st.session_state["mem_marcos_consenso_mtf"] = list(marcos_mtf)
            for m in cls.MARCOS_VALIDOS:
                st.session_state[f"mtf_chk_{m}"] = m in marcos_mtf

        if "ntfy" in sec_set:
            st.session_state["ntfy_activo"] = bool(cfg.get("ntfy_activo", True))
            st.session_state["ntfy_alertar_senales"] = bool(cfg.get("ntfy_alertar_senales", True))
            st.session_state["ntfy_alertar_desaceleracion"] = bool(
                cfg.get("ntfy_alertar_desaceleracion", True)
            )
            st.session_state["ntfy_alertar_posiciones"] = bool(
                cfg.get("ntfy_alertar_posiciones", True)
            )
            st.session_state["ntfy_aviso_divergencia"] = bool(cfg.get("ntfy_aviso_divergencia", False))
            st.session_state["_pref_ntfy_aviso_divergencia"] = bool(cfg.get("ntfy_aviso_divergencia", False))
            st.session_state["ntfy_movil_senales"] = bool(cfg.get("ntfy_movil_senales", True))
            st.session_state["browser_notif_senales"] = bool(
                cfg.get("browser_notif_senales", False)
            )
            bs_s = bool(cfg.get("browser_sonido_senales", True))
            st.session_state["browser_sonido_senales"] = bs_s
            st.session_state["_mem_browser_sonido_senales"] = bs_s
            st.session_state["ntfy_tema"] = str(cfg.get("ntfy_tema", ""))
            alcance_cfg = str(cfg.get("ntfy_alcance", "General")).strip()
            if alcance_cfg not in cls.ALCANCES_NTFY_VALIDOS:
                alcance_cfg = (
                    "Solo favoritos" if bool(cfg.get("ntfy_solo_favoritos", False)) else "General"
                )
            st.session_state["ntfy_alcance_radio"] = alcance_cfg

            tipo_senal_cfg = str(cfg.get("ntfy_tipo_senal", "Ambas")).strip()
            st.session_state["ntfy_tipo_senal_radio"] = (
                tipo_senal_cfg if tipo_senal_cfg in cls.TIPOS_SENAL_NTFY_VALIDOS else "Ambas"
            )

            reglas_cargadas = cls._parsear_reglas_ntfy_tickers(cfg.get("ntfy_reglas_tickers", {}))
            tickers_esp_cargados = cls._parsear_lista_tickers(cfg.get("ntfy_tickers_especificos", []))
            if not tickers_esp_cargados and reglas_cargadas:
                tickers_esp_cargados = list(reglas_cargadas.keys())

            reglas_sincronizadas = {
                tk: reglas_cargadas.get(tk, "Ambas") for tk in tickers_esp_cargados
            }
            st.session_state["ntfy_tickers_especificos"] = list(tickers_esp_cargados)
            st.session_state["ntfy_reglas_tickers"] = reglas_sincronizadas
            st.session_state["ntfy_solo_compra_tickers"] = [
                tk for tk in tickers_esp_cargados if reglas_sincronizadas.get(tk) == "Solo COMPRA"
            ]
            st.session_state["ntfy_solo_venta_tickers"] = [
                tk for tk in tickers_esp_cargados if reglas_sincronizadas.get(tk) == "Solo VENTA"
            ]
            st.session_state["ntfy_ambas_tickers"] = [
                tk for tk in tickers_esp_cargados if reglas_sincronizadas.get(tk) == "Ambas"
            ]
            st.session_state["ntfy_aviso_duplicado"] = ""
            st.session_state["_ntfy_compra_sel"] = list(st.session_state["ntfy_solo_compra_tickers"])
            st.session_state["_ntfy_venta_sel"] = list(st.session_state["ntfy_solo_venta_tickers"])
            st.session_state["_ntfy_ambas_sel"] = list(st.session_state["ntfy_ambas_tickers"])
            st.session_state.update(alcances_avisos.normalizar_config(cfg))
            st.session_state.update(movimientos_fuertes.normalizar_config(cfg))

        if "alertas" in sec_set:
            st.session_state["ntfy_alertas_precio"] = bool(
                cfg.get("ntfy_alertas_precio", True)
            )
            st.session_state["ntfy_movil_alertas"] = bool(
                cfg.get("ntfy_movil_alertas", True)
            )
            st.session_state["browser_notif_alertas"] = bool(
                cfg.get("browser_notif_alertas", False)
            )
            bs_a = bool(cfg.get("browser_sonido_alertas", True))
            st.session_state["browser_sonido_alertas"] = bs_a
            st.session_state["_mem_browser_sonido_alertas"] = bs_a
            if "alertas_precio_activas" in cfg:
                alertas_norm = cls._parsear_lista_alertas(
                    cfg.get("alertas_precio_activas", [])
                )
                st.session_state["alertas_precio_activas"] = alertas_norm
                ids_act = {a["id"] for a in alertas_norm}
                st.session_state["alertas_pausadas_ids"] = [
                    aid
                    for aid in st.session_state.get("alertas_pausadas_ids", [])
                    if aid in ids_act
                ]
            st.session_state["alerta_editando_id"] = None
            st.session_state["alerta_editando_estado"] = None
            st.session_state["alerta_pausa_previa_edicion"] = None

        if "condiciones_pos" in secs:
            st.session_state["condiciones_cierre_default"] = cls._parsear_condiciones_cierre_default(
                cfg.get("condiciones_cierre_default", CONDICIONES_CIERRE_DEFAULT)
            )
            st.session_state["_pos_cond_tpl_ver"] = (
                int(st.session_state.get("_pos_cond_tpl_ver", 0)) + 1
            )
            if desde_chunckie:
                st.session_state["_pos_cond_chunckie_ver"] = (
                    int(st.session_state.get("_pos_cond_chunckie_ver", 0)) + 1
                )
            for _k_ed in (
                "_pos_cond_editor_activo_pref",
                "_pos_cond_editor_activo_val",
                "_pos_cond_editor_activo_ver",
            ):
                st.session_state.pop(_k_ed, None)

        if "premarket" in secs:
            pm_uni = str(
                cfg.get("premarket_universo_modo", "Radar + Líderes líquidos (~35)")
            ).strip()
            if pm_uni not in cls.PREMARKET_UNIVERSOS_VALIDOS:
                pm_uni = "Radar + Líderes líquidos (~35)"
            pm_ext = str(cfg.get("premarket_tickers_extra", "") or "").strip()
            pm_dir = str(cfg.get("premarket_filtro_dir", "Todos")).strip()
            if pm_dir not in cls.PREMARKET_DIRS_VALIDAS:
                pm_dir = "Todos"
            pm_gap = float(
                np.clip(
                    cls._parsear_float(cfg.get("premarket_filtro_gap_min", 0.0), 0.0),
                    0.0,
                    50.0,
                )
            )
            pm_vol = int(
                np.clip(
                    cls._parsear_int(cfg.get("premarket_filtro_vol_min", 0), 0),
                    0,
                    50_000_000,
                )
            )
            pm_rec = bool(cfg.get("premarket_solo_recomendados", False))

            st.session_state["premarket_universo_modo"] = pm_uni
            st.session_state["_mem_premarket_universo_modo"] = pm_uni
            st.session_state["premarket_tickers_extra"] = pm_ext
            st.session_state["_mem_premarket_tickers_extra"] = pm_ext
            st.session_state["premarket_filtro_dir"] = pm_dir
            st.session_state["_mem_premarket_filtro_dir"] = pm_dir
            st.session_state["premarket_filtro_gap_min"] = pm_gap
            st.session_state["_mem_premarket_filtro_gap_min"] = pm_gap
            st.session_state["premarket_filtro_vol_min"] = pm_vol
            st.session_state["_mem_premarket_filtro_vol_min"] = pm_vol
            st.session_state["premarket_solo_recomendados"] = pm_rec
            st.session_state["_mem_premarket_solo_recomendados"] = pm_rec
            st.session_state.pop("_premarket_invalidos", None)
            st.session_state.pop("_premarket_ya_incluidos", None)
            st.session_state.pop("_premarket_sin_velas_extra", None)
            if (
                st.session_state.get("_premarket_scan_universo") is not None
                and st.session_state.get("_premarket_scan_universo") != pm_uni
            ):
                st.session_state.pop("_premarket_scan_df", None)
                st.session_state.pop("_premarket_scan_ts", None)
                st.session_state.pop("_premarket_scan_universo", None)

        for _sec_tc, _tkey_tc in SEC_ID_A_TABLA_KEY.items():
            if _sec_tc in sec_set:
                _k_tc = TABLAS_CON_MENU[_tkey_tc]["clave_cfg"]
                aplicar_estado_menu_tabla(
                    _tkey_tc,
                    cfg.get(_k_tc, {"ord": [], "flt": []}),
                    session_state=st.session_state,
                )

        if es_completo:
            st.session_state["alertas_precio_activas"] = cls._parsear_lista_alertas(
                cfg.get("alertas_precio_activas", [])
            )
            st.session_state["alertas_precio_disparadas"] = cls._parsear_lista_alertas(
                cfg.get("alertas_precio_disparadas", [])
            )
            st.session_state["alerta_editando_id"] = None
            st.session_state["toggle_grabar_senales"] = bool(cfg.get("grabar_senales", False))
            alc_vivo_cfg = str(cfg.get("grabar_vivo_alcance", "Todos los activos") or "Todos los activos")
            tks_vivo_cfg = [
                str(t).strip().upper()
                for t in (cfg.get("grabar_vivo_tickers") or [])
                if str(t).strip()
            ]
            st.session_state["_mem_grabar_vivo_alcance"] = alc_vivo_cfg
            st.session_state["radio_grabar_vivo_alcance"] = alc_vivo_cfg
            st.session_state["_mem_grabar_vivo_tickers"] = list(tks_vivo_cfg)
            st.session_state["ms_grabar_vivo_tickers"] = list(tks_vivo_cfg)
            alc_retro_cfg = str(cfg.get("grabar_retro_alcance", "Todos los activos") or "Todos los activos")
            tks_retro_cfg = [
                str(t).strip().upper()
                for t in (cfg.get("grabar_retro_tickers") or [])
                if str(t).strip()
            ]
            st.session_state["_mem_grabar_retro_alcance"] = alc_retro_cfg
            st.session_state["radio_grabar_retro_alcance"] = alc_retro_cfg
            st.session_state["_mem_grabar_retro_tickers"] = list(tks_retro_cfg)
            st.session_state["ms_grabar_retro_tickers"] = list(tks_retro_cfg)
            dir_cfg = str(cfg.get("grabar_direccion", "Ambos") or "Ambos")
            if dir_cfg not in ("Ambos", "Compras", "Ventas"):
                dir_cfg = "Ambos"
            st.session_state["_mem_grabar_direccion"] = dir_cfg
            st.session_state["radio_grabar_direccion"] = dir_cfg
            st.session_state["toggle_modo_replay"] = bool(cfg.get("modo_replay", False))
            fict_cfg = bool(cfg.get("replay_operaciones_ficticias", False))
            st.session_state["chk_replay_operaciones_ficticias"] = fict_cfg
            st.session_state["_mem_replay_operaciones_ficticias"] = fict_cfg
            replay_iso_cfg = str(cfg.get("replay_ts_iso", "") or "").strip()
            if replay_iso_cfg:
                st.session_state["replay_ts_iso"] = replay_iso_cfg
            else:
                st.session_state.pop("replay_ts_iso", None)

        return secs

    @staticmethod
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

    @staticmethod
    def _leer_condiciones_desde_prefijo(pref: str, base: dict) -> dict | None:
        if not pref or f"{pref}_activa" not in st.session_state:
            return None
        activa_v = bool(st.session_state.get(f"{pref}_activa", base["activa"]))
        if not activa_v:
            res_off = dict(base)
            res_off["activa"] = False
            return normalizar_condiciones_cierre(res_off)
        log_raw = str(st.session_state.get(f"{pref}_logica", "") or "")
        log_v = (
            "Y"
            if log_raw.startswith("Y")
            else ("O" if log_raw else base["logica"])
        )
        return normalizar_condiciones_cierre(
            {
                "activa": True,
                "marco_eval": st.session_state.get(f"{pref}_marco", base["marco_eval"]),
                "accion": "confirmar",
                "logica": log_v,
                "en_desacelerando": bool(
                    st.session_state.get(f"{pref}_desac", base["en_desacelerando"])
                ),
                "en_neutral": bool(
                    st.session_state.get(f"{pref}_neutral", base["en_neutral"])
                ),
                "en_senal_contraria": bool(
                    st.session_state.get(f"{pref}_contraria", base["en_senal_contraria"])
                ),
                "en_quiebre_brusco": bool(
                    st.session_state.get(f"{pref}_quiebre", base["en_quiebre_brusco"])
                ),
                "usar_confluencia_min": bool(
                    st.session_state.get(f"{pref}_use_conf", base["usar_confluencia_min"])
                ),
                "confluencia_min": float(
                    st.session_state.get(f"{pref}_conf_min", base["confluencia_min"])
                ),
                "usar_impulso_min": bool(
                    st.session_state.get(f"{pref}_use_imp", base["usar_impulso_min"])
                ),
                "impulso_min": float(
                    st.session_state.get(f"{pref}_imp_min", base["impulso_min"])
                ),
                "solo_en_ganancia": bool(
                    st.session_state.get(f"{pref}_solo_gan", base["solo_en_ganancia"])
                ),
            }
        )

    @staticmethod
    def registrar_edicion_viva_condiciones(
        prefijo: str,
        cond: dict,
        tpl_ver: int,
        *,
        forzar_sync: bool = False,
    ) -> bool:
        """Registra el último editor de condiciones modificado (Nueva Posición o Posición Abierta)."""
        cond_norm = normalizar_condiciones_cierre(cond)
        k_prev = f"_cond_prev_{prefijo}"
        if forzar_sync or k_prev not in st.session_state:
            st.session_state[k_prev] = dict(cond_norm)
            return False
        if st.session_state.get(k_prev) != cond_norm:
            st.session_state[k_prev] = dict(cond_norm)
            st.session_state["_pos_cond_editor_activo_pref"] = str(prefijo)
            st.session_state["_pos_cond_editor_activo_val"] = dict(cond_norm)
            st.session_state["_pos_cond_editor_activo_ver"] = int(tpl_ver)
            return True
        return False

    @classmethod
    def leer_condiciones_cierre_vivas(
        cls,
        fallback: dict | None = None,
    ) -> dict:
        """
        Lee las condiciones de cierre vivas del último editor modificado en 6️⃣ Posiciones
        (Nueva Posición manual/radar o Gestionar Posición Abierta) si coincide con la versión
        vigente de plantilla; en caso contrario devuelve la plantilla guardada.
        """
        base = cls._parsear_condiciones_cierre_default(
            st.session_state.get("condiciones_cierre_default", fallback)
        )
        tpl_ver = int(st.session_state.get("_pos_cond_tpl_ver", 0))

        # 1) Prioridad al último editor modificado explícitamente por el usuario (incluye Gestionar Posición Abierta)
        if st.session_state.get("_pos_cond_editor_activo_ver") == tpl_ver:
            ed_pref = str(st.session_state.get("_pos_cond_editor_activo_pref") or "")
            if ed_pref:
                leido_ed = cls._leer_condiciones_desde_prefijo(ed_pref, base)
                if leido_ed is not None:
                    return leido_ed
            ed_snap = st.session_state.get("_pos_cond_editor_activo_val")
            if isinstance(ed_snap, dict):
                return normalizar_condiciones_cierre(ed_snap)

        # 2) Respaldo directo en el editor de Nueva Posición (manual o radar) sincronizado
        modo_alta = str(st.session_state.get("pos_modo_alta_radio", "") or "")
        pref = None
        sincronizado = False
        if modo_alta == "Entrada manual (ticker y fecha/hora)" or (
            not modo_alta and "pos_man_cond_activa" in st.session_state
        ):
            if "pos_man_cond_activa" in st.session_state:
                pref = "pos_man_cond"
                sincronizado = st.session_state.get("_pos_man_tpl_ver") == tpl_ver
        else:
            tk_rad = str(st.session_state.get("pos_alta_radar_ticker", "") or "").strip().upper()
            if tk_rad and f"pos_rad_cond_{tk_rad}_activa" in st.session_state:
                pref = f"pos_rad_cond_{tk_rad}"
                sincronizado = st.session_state.get(f"_pos_rad_tpl_ver_{tk_rad}") == tpl_ver
            elif "pos_man_cond_activa" in st.session_state:
                pref = "pos_man_cond"
                sincronizado = st.session_state.get("_pos_man_tpl_ver") == tpl_ver

        if pref and sincronizado:
            leido = cls._leer_condiciones_desde_prefijo(pref, base)
            if leido is not None:
                return leido
        return base

    @classmethod
    def guardar_plantilla_condiciones_cierre(
        cls,
        condiciones: dict,
        params_base: dict | None = None,
    ) -> dict:
        """Guarda las condiciones de cierre por defecto en sesión y en el archivo CSV de configuración."""
        cond_norm = normalizar_condiciones_cierre(condiciones)
        st.session_state["condiciones_cierre_default"] = dict(cond_norm)
        st.session_state["_pos_cond_tpl_ver"] = (
            int(st.session_state.get("_pos_cond_tpl_ver", 0)) + 1
        )
        for _k_ed in (
            "_pos_cond_editor_activo_pref",
            "_pos_cond_editor_activo_val",
            "_pos_cond_editor_activo_ver",
        ):
            st.session_state.pop(_k_ed, None)
        # Solo esta clave: no escribe ajustes de la sesión que aún no se guardaron (`params_base` ya no se usa).
        cls.guardar_claves({"condiciones_cierre_default": dict(cond_norm)})
        return cond_norm

    @classmethod
    def aplicar_config_a_session_state(cls, cfg: dict) -> None:
        """Sincroniza st.session_state de forma explícita con la configuración cargada."""
        cls._sincronizar_secciones_a_session_state(cfg, secciones=None)

    @classmethod
    def aplicar_parche_a_session_state(
        cls,
        parche: dict,
        secciones: list[str] | tuple[str, ...] | None = None,
        *,
        desde_chunckie: bool = False,
    ) -> list[str]:
        """Aplica un parche parcial al sidebar modificando únicamente las secciones incluidas."""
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

        cfg_actual = copy.deepcopy(
            st.session_state.get("cfg_inicial") or cls._valores_por_defecto()
        )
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
                    and clave in st.session_state
                ):
                    # Chunckie anterior a estas opciones: se conserva lo que el usuario tiene ahora.
                    cfg_actual[clave] = copy.deepcopy(st.session_state[clave])

        return cls._sincronizar_secciones_a_session_state(
            cfg_actual, secciones=secs_detectadas, desde_chunckie=desde_chunckie
        )

    @classmethod
    def restablecer_configuracion_por_defecto(cls) -> dict:
        """Restaura toda la configuración del sidebar a sus valores iniciales de fábrica."""
        defaults = cls._valores_por_defecto()
        cls.aplicar_config_a_session_state(defaults)
        st.session_state.pop("_replay_snapshot_cache", None)
        st.session_state["ticker_feedback"] = None
        return defaults

    @classmethod
    def inicializar(cls) -> None:
        if "config_cargada" not in st.session_state:
            cfg = cls.cargar_configuracion()
            cls.aplicar_config_a_session_state(cfg)
            st.session_state["pills_version"] = 0
            st.session_state["config_cargada"] = True

    @staticmethod
    def procesar_enter_ticker(validador=None) -> None:
        texto_entrada = str(st.session_state.get("input_nuevo_ticker", "") or "")
        if not texto_entrada.strip():
            return

        if validador is None:
            from ui.market_service import MarketDataService

            validador = MarketDataService.validar_ticker

        tokens_raw = (
            texto_entrada.replace(";", ",").replace("\n", ",").replace(" ", ",").split(",")
        )
        nuevos = list(dict.fromkeys(t.strip().upper() for t in tokens_raw if t.strip()))

        agregados: list[str] = []
        duplicados: list[str] = []
        invalidos: list[str] = []
        convertidos: list[tuple[str, str]] = []

        actuales_act = list(st.session_state.get("tickers_intradia", []))
        actuales_opc = list(st.session_state.get("opciones_tickers", []))

        for t in nuevos:
            if t in actuales_act:
                duplicados.append(t)
                continue
            ok, _ = validador(t)
            if not ok and "." in t:
                # Acciones de clase: Yahoo las escribe con guion (BRK.B → BRK-B). El punto se prueba
                # primero porque Yahoo lo usa para la bolsa de origen (SHOP.TO, VOD.L).
                alt = t.replace(".", "-")
                if alt in actuales_act:
                    duplicados.append(alt)
                    continue
                ok, _ = validador(alt)
                if ok:
                    convertidos.append((t, alt))
                    t = alt
            if not ok:
                invalidos.append(t)
                continue
            if t not in actuales_opc:
                actuales_opc.append(t)
            if t not in actuales_act:
                actuales_act.append(t)
            agregados.append(t)

        if agregados:
            st.session_state["opciones_tickers"] = actuales_opc
            st.session_state["tickers_intradia"] = actuales_act
            st.session_state["radar_tickers_multiselect"] = list(actuales_act)
            sin_datos = [
                x for x in st.session_state.get("tickers_sin_datos", []) if x not in agregados
            ]
            st.session_state["tickers_sin_datos"] = sin_datos
            for cache_key in ("_mtf_intradia_cache", "_mtf_diario_cache"):
                cache_obj = st.session_state.get(cache_key)
                if isinstance(cache_obj, dict) and isinstance(cache_obj.get("fallidos"), set):
                    cache_obj["fallidos"].difference_update(agregados)
            pila_prev = list(st.session_state.get("historial_borrados_tickers", []))
            pila_limpia = []
            for lote in pila_prev:
                lote_f = [(tk, idx) for tk, idx in lote if tk not in agregados]
                if lote_f:
                    pila_limpia.append(lote_f)
            st.session_state["historial_borrados_tickers"] = pila_limpia
            top_tks = [tk for tk, _ in pila_limpia[-1]] if pila_limpia else []
            st.session_state["ultimos_tickers_borrados"] = top_tks
            st.session_state["ultimo_ticker_borrado"] = top_tks[-1] if top_tks else ""

        partes_msg: list[str] = []
        if agregados:
            partes_msg.append(f"✅ Agregado: **{', '.join(agregados)}**")
        if convertidos:
            partes_msg.append(
                "ℹ️ En Yahoo Finance se escribe con guion: "
                + ", ".join(f"{a} → **{b}**" for a, b in convertidos)
            )
        if duplicados:
            partes_msg.append(f"ℹ️ Ya en radar: **{', '.join(duplicados)}**")
        if invalidos:
            suf = " (no se agregó)" if len(invalidos) == 1 else " (no se agregaron)"
            partes_msg.append(f"⚠️ Sin datos o inválido: **{', '.join(invalidos)}**{suf}")

        if partes_msg:
            nivel = "warning" if invalidos else ("success" if agregados else "info")
            st.session_state["ticker_feedback"] = (nivel, " · ".join(partes_msg))

        st.session_state["input_nuevo_ticker"] = ""

    @staticmethod
    def sincronizar_borrado_etiquetas() -> None:
        seleccionados = list(st.session_state.get("radar_tickers_multiselect", []))
        actuales = list(st.session_state.get("opciones_tickers", []))
        eliminados_con_pos = [
            (t, idx) for idx, t in enumerate(actuales) if t not in seleccionados
        ]
        eliminados = [t for t, _ in eliminados_con_pos]

        st.session_state["tickers_intradia"] = seleccionados
        st.session_state["opciones_tickers"] = list(seleccionados)
        if eliminados:
            pila = list(st.session_state.get("historial_borrados_tickers", []))
            pila.append(eliminados_con_pos)
            st.session_state["historial_borrados_tickers"] = pila[-20:]
            st.session_state["ultimos_tickers_borrados"] = list(eliminados)
            st.session_state["ultimo_ticker_borrado"] = eliminados[-1]
            st.session_state["ticker_feedback"] = (
                "info",
                f"Quitado: **{', '.join(eliminados)}**",
            )
            sin_datos = [
                x for x in st.session_state.get("tickers_sin_datos", []) if x in seleccionados
            ]
            st.session_state["tickers_sin_datos"] = sin_datos

    @staticmethod
    def ordenar_tickers_alfabeticamente() -> None:
        actuales = sorted(
            dict.fromkeys(
                str(t).strip().upper()
                for t in st.session_state.get("tickers_intradia", [])
                if str(t).strip()
            )
        )
        st.session_state["tickers_intradia"] = actuales
        st.session_state["opciones_tickers"] = list(actuales)
        st.session_state["radar_tickers_multiselect"] = list(actuales)
        st.session_state["ticker_feedback"] = ("info", "🔤 Lista ordenada de A a Z.")

    @staticmethod
    def deshacer_ultimo_borrado_ticker() -> None:
        pila = list(st.session_state.get("historial_borrados_tickers", []))
        if not pila:
            borrados_leg = [
                str(t).strip().upper()
                for t in st.session_state.get("ultimos_tickers_borrados", [])
                if str(t).strip()
            ]
            if not borrados_leg:
                tk_leg = str(st.session_state.get("ultimo_ticker_borrado", "") or "").strip().upper()
                if tk_leg:
                    borrados_leg = [tk_leg]
            if not borrados_leg:
                return
            lote = [(tk, 9999) for tk in borrados_leg]
        else:
            lote = pila.pop()
            st.session_state["historial_borrados_tickers"] = pila

        actuales = list(st.session_state.get("tickers_intradia", []))
        estaba_ordenado_az = len(actuales) >= 2 and actuales == sorted(actuales)
        restaurados: list[str] = []

        for tk, idx_orig in lote:
            tk_u = str(tk).strip().upper()
            if not tk_u or tk_u in actuales:
                continue
            pos = max(0, min(int(idx_orig), len(actuales)))
            actuales.insert(pos, tk_u)
            restaurados.append(tk_u)

        if estaba_ordenado_az and restaurados:
            actuales = sorted(actuales)

        st.session_state["tickers_intradia"] = actuales
        st.session_state["opciones_tickers"] = list(actuales)
        st.session_state["radar_tickers_multiselect"] = list(actuales)
        top_tks = [tk for tk, _ in pila[-1]] if pila else []
        st.session_state["ultimos_tickers_borrados"] = top_tks
        st.session_state["ultimo_ticker_borrado"] = top_tks[-1] if top_tks else ""
        if restaurados:
            for cache_key in ("_mtf_intradia_cache", "_mtf_diario_cache"):
                cache_obj = st.session_state.get(cache_key)
                if isinstance(cache_obj, dict) and isinstance(cache_obj.get("fallidos"), set):
                    cache_obj["fallidos"].difference_update(restaurados)
            st.session_state["ticker_feedback"] = (
                "success",
                f"↩️ Restaurado: **{', '.join(restaurados)}**",
            )

    @staticmethod
    def quitar_tickers_sin_datos() -> None:
        sin_datos = list(st.session_state.get("tickers_sin_datos", []))
        if not sin_datos:
            return
        sin_set = set(sin_datos)
        nuevos_act = [t for t in st.session_state.get("tickers_intradia", []) if t not in sin_set]
        st.session_state["tickers_intradia"] = nuevos_act
        st.session_state["opciones_tickers"] = list(nuevos_act)
        st.session_state["radar_tickers_multiselect"] = list(nuevos_act)
        st.session_state["tickers_sin_datos"] = []
        st.session_state["ticker_feedback"] = (
            "info",
            f"🧹 Quitados sin datos: **{', '.join(sin_datos)}**",
        )
