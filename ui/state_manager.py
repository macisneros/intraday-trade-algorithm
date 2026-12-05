import json
import os
import numpy as np
import pandas as pd
import streamlit as st
import config
from ui.sidebar_helpers import normalizar_subconjuntos_hm


class IntradayStateManager:
    """Gestiona el estado de sesión y persistencia en CSV de la configuración del usuario."""

    MARCOS_VALIDOS = ["5m", "15m", "1h", "4h", "1D", "1W"]
    ALCANCES_NTFY_VALIDOS = ["General", "Solo favoritos", "Activos específicos"]
    TIPOS_SENAL_NTFY_VALIDOS = ["Ambas", "Solo COMPRA", "Solo VENTA"]
    CONDICIONES_ALERTA_VALIDAS = [">=", "<="]
    MODOS_FILTRO_FILAS_VALIDOS = ["Todos los activos", "Solo favoritos", "Activos en específico"]
    METODOS_SL_VALIDOS = [
        "ATR + Piso %",
        "Porcentaje fijo del precio",
        "Estructura reciente",
        "Rango ORB",
        "Bandas de volatilidad",
        "Rango de velas / canal",
    ]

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
        pct = val * 100.0 if val <= 0.15 else val
        return round(float(np.clip(pct, 0.1, 15.0)), 2)

    @staticmethod
    def _valores_por_defecto() -> dict:
        riesgo_def_pct = round(
            float(np.clip(float(config.RIESGO_POR_TRADE) * 100.0, 0.1, 15.0)), 2
        )
        return {
            "marco": "5m",
            "auto_refresh": True,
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
            "vistas": {
                "ticker": True,
                "contexto": True,
                "mtf": True,
                "gestion_riesgo": True,
                "volumen": True,
                "veredicto": True,
                "metricas": True,
                "ocultar_cuadro_ejecucion": False,
                "ocultar_favoritos": False,
            },
            "capital": float(config.CAPITAL_CUENTA),
            "riesgo_pct": float(riesgo_def_pct),
            "ratio_rr": float(config.RATIO_BENEFICIO_RIESGO),
            "metodo_sl": str(getattr(config, "METODO_SL", "ATR + Piso %")),
            "mult_atr_sl": float(getattr(config, "MULT_ATR_SL", 1.50)),
            "piso_sl_pct": float(getattr(config, "PISO_SL_PCT", 0.20)),
            "sl_pct_fijo": float(getattr(config, "SL_PCT_FIJO", 0.50)),
            "lookback_estructura_sl": int(getattr(config, "LOOKBACK_ESTRUCTURA_SL", 20)),
            "mult_rango_sl": float(getattr(config, "MULT_RANGO_SL", 1.00)),
            "delta_sl_pct": float(getattr(config, "DELTA_SL_PCT", 0.10)),
            "umbral_confluencia_habilitado": False,
            "umbral_veredicto": float(config.UMBRAL_VEREDICTO),
            "periodo": str(config.PERIODO_HISTORIAL),
            "filtros_combustible_activos": False,
            "busqueda_direccional_1d": bool(getattr(config, "BUSQUEDA_DIRECCIONAL_1D", False)),
            "modo_busqueda_1d": str(getattr(config, "MODO_BUSQUEDA_1D", "Solo compras")),
            "rvol_min_senal": float(getattr(config, "RVOL_MIN_SENAL", 1.10)),
            "rvol_min_ruptura": float(getattr(config, "RVOL_MIN_RUPTURA", 1.25)),
            "rango_orb_min_pct": float(getattr(config, "RANGO_ORB_MIN_PCT", 0.25)),
            "ponderacion_personalizada_activa": bool(getattr(config, "PONDERACION_PERSONALIZADA_ACTIVA", False)),
            "peso_estrategias": float(getattr(config, "PESO_ESTRATEGIAS", 0.50)),
            "peso_indicadores": float(getattr(config, "PESO_INDICADORES", 0.30)),
            "peso_flujo": float(getattr(config, "PESO_FLUJO", 0.20)),
            "exigir_alineacion_mtf": bool(getattr(config, "EXIGIR_ALINEACION_MTF", True)),
            "marcos_consenso_mtf": list(getattr(config, "MARCOS_CONSENSO_MTF", ["5m", "15m", "1h"])),
            "consenso_mtf_estricto": bool(getattr(config, "CONSENSO_MTF_ESTRICTO", True)),
            "ntfy_activo": True,
            "ntfy_tema": str(getattr(config, "NTFY_TOPIC", "")),
            "ntfy_alcance": "General",
            "ntfy_solo_favoritos": False,
            "ntfy_tipo_senal": "Ambas",
            "ntfy_tickers_especificos": [],
            "ntfy_reglas_tickers": {},
            "alertas_precio_activas": [],
            "alertas_precio_disparadas": [],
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

            if "marco" in mapa and mapa["marco"] in cls.MARCOS_VALIDOS:
                cfg["marco"] = mapa["marco"]
            if "auto_refresh" in mapa:
                cfg["auto_refresh"] = cls._parsear_bool(mapa["auto_refresh"], cfg["auto_refresh"])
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
            if "vistas" in mapa and mapa["vistas"]:
                parsed_vistas = json.loads(mapa["vistas"])
                if isinstance(parsed_vistas, dict):
                    cfg["vistas"] = {**cfg["vistas"], **parsed_vistas}
            if "ocultar_favoritos" in mapa:
                cfg["vistas"]["ocultar_favoritos"] = cls._parsear_bool(
                    mapa["ocultar_favoritos"], cfg["vistas"].get("ocultar_favoritos", False)
                )
            if "capital" in mapa and mapa["capital"]:
                cfg["capital"] = float(mapa["capital"])
            if "riesgo_pct" in mapa and mapa["riesgo_pct"]:
                cfg["riesgo_pct"] = cls._a_porcentaje_riesgo_ui(mapa["riesgo_pct"], cfg["riesgo_pct"])
            if "ratio_rr" in mapa and mapa["ratio_rr"]:
                cfg["ratio_rr"] = float(mapa["ratio_rr"])
            if "metodo_sl" in mapa and mapa["metodo_sl"] in cls.METODOS_SL_VALIDOS:
                cfg["metodo_sl"] = mapa["metodo_sl"]
            if "mult_atr_sl" in mapa and mapa["mult_atr_sl"]:
                cfg["mult_atr_sl"] = float(mapa["mult_atr_sl"])
            if "piso_sl_pct" in mapa and mapa["piso_sl_pct"]:
                cfg["piso_sl_pct"] = float(mapa["piso_sl_pct"])
            if "sl_pct_fijo" in mapa and mapa["sl_pct_fijo"]:
                cfg["sl_pct_fijo"] = float(mapa["sl_pct_fijo"])
            if "lookback_estructura_sl" in mapa and mapa["lookback_estructura_sl"]:
                cfg["lookback_estructura_sl"] = int(float(mapa["lookback_estructura_sl"]))
            if "mult_rango_sl" in mapa and mapa["mult_rango_sl"]:
                cfg["mult_rango_sl"] = float(mapa["mult_rango_sl"])
            if "delta_sl_pct" in mapa and mapa["delta_sl_pct"]:
                cfg["delta_sl_pct"] = float(mapa["delta_sl_pct"])
            if "umbral_confluencia_habilitado" in mapa:
                cfg["umbral_confluencia_habilitado"] = cls._parsear_bool(
                    mapa["umbral_confluencia_habilitado"], cfg["umbral_confluencia_habilitado"]
                )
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
            if "marcos_consenso_mtf" in mapa:
                cfg["marcos_consenso_mtf"] = cls._parsear_marcos_consenso(mapa["marcos_consenso_mtf"])
            if "consenso_mtf_estricto" in mapa:
                cfg["consenso_mtf_estricto"] = cls._parsear_bool(
                    mapa["consenso_mtf_estricto"], cfg["consenso_mtf_estricto"]
                )
            if "ntfy_activo" in mapa:
                cfg["ntfy_activo"] = cls._parsear_bool(mapa["ntfy_activo"], cfg["ntfy_activo"])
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
            if "alertas_precio_activas" in mapa:
                cfg["alertas_precio_activas"] = cls._parsear_lista_alertas(
                    mapa["alertas_precio_activas"]
                )
            if "alertas_precio_disparadas" in mapa:
                cfg["alertas_precio_disparadas"] = cls._parsear_lista_alertas(
                    mapa["alertas_precio_disparadas"]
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
            if "alcance_pausa_noticia" in mapa and mapa["alcance_pausa_noticia"] in ("Todos los activos", "Tickers específicos"):
                cfg["alcance_pausa_noticia"] = mapa["alcance_pausa_noticia"]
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
                if modo_csv in ("Solo compras", "Solo ventas"):
                    cfg["modo_busqueda_1d"] = modo_csv
            if "eventos_macro" in mapa and mapa["eventos_macro"]:
                parsed_ev = json.loads(mapa["eventos_macro"])
                if isinstance(parsed_ev, list):
                    cfg["eventos_macro"] = parsed_ev
        except Exception:
            return cls._valores_por_defecto()

        return cfg

    @classmethod
    def guardar_configuracion(cls, params: dict) -> str:
        ruta_csv = cls._ruta_csv()
        carpeta = os.path.dirname(ruta_csv)
        if carpeta:
            os.makedirs(carpeta, exist_ok=True)

        riesgo_raw = float(params["riesgo_pct"])
        riesgo_pct_guardar = round(riesgo_raw * 100.0, 4) if riesgo_raw <= 0.15 else round(riesgo_raw, 4)

        metodo_sl_val = str(
            params.get("metodo_sl", st.session_state.get("metodo_sl_select", "ATR + Piso %"))
        ).strip()
        if metodo_sl_val not in cls.METODOS_SL_VALIDOS:
            metodo_sl_val = "ATR + Piso %"

        mult_atr_sl_val = float(
            params.get("mult_atr_sl", st.session_state.get("slider_mult_atr_sl", 1.50))
        )
        piso_sl_pct_val = float(
            params.get("piso_sl_pct", st.session_state.get("slider_piso_sl_pct", 0.20))
        )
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
        delta_sl_pct_val = float(
            params.get("delta_sl_pct", st.session_state.get("slider_delta_sl_pct", 0.10))
        )

        # Actualiza memoria secundaria en sesión y cfg sin tocar keys de widgets ya instanciados
        st.session_state["mem_metodo_sl"] = metodo_sl_val
        st.session_state["mem_mult_atr_sl"] = mult_atr_sl_val
        st.session_state["mem_piso_sl_pct"] = piso_sl_pct_val
        st.session_state["mem_sl_pct_fijo"] = sl_pct_fijo_val
        st.session_state["mem_lookback_estructura_sl"] = lookback_sl_val
        st.session_state["mem_mult_rango_sl"] = mult_rango_sl_val
        st.session_state["mem_delta_sl_pct"] = delta_sl_pct_val

        cfg_mem = st.session_state.get("cfg_inicial")
        if isinstance(cfg_mem, dict):
            cfg_mem.update(
                {
                    "metodo_sl": metodo_sl_val,
                    "mult_atr_sl": mult_atr_sl_val,
                    "piso_sl_pct": piso_sl_pct_val,
                    "sl_pct_fijo": sl_pct_fijo_val,
                    "lookback_estructura_sl": lookback_sl_val,
                    "mult_rango_sl": mult_rango_sl_val,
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
                    if params.get("modo_busqueda_1d") in ("Solo compras", "Solo ventas")
                    else "Solo compras"
                ),
            },
            {"parametro": "marco", "valor": params["marco"]},
            {"parametro": "auto_refresh", "valor": str(bool(params["auto_refresh"]))},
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
            {"parametro": "vistas", "valor": vistas_json},
            {"parametro": "ocultar_favoritos", "valor": str(ocultar_fav)},
            {"parametro": "capital", "valor": str(float(params["capital"]))},
            {"parametro": "riesgo_pct", "valor": str(riesgo_pct_guardar)},
            {"parametro": "ratio_rr", "valor": str(float(params["ratio_rr"]))},
            {"parametro": "metodo_sl", "valor": metodo_sl_val},
            {"parametro": "mult_atr_sl", "valor": str(mult_atr_sl_val)},
            {"parametro": "piso_sl_pct", "valor": str(piso_sl_pct_val)},
            {"parametro": "sl_pct_fijo", "valor": str(sl_pct_fijo_val)},
            {"parametro": "lookback_estructura_sl", "valor": str(lookback_sl_val)},
            {"parametro": "mult_rango_sl", "valor": str(mult_rango_sl_val)},
            {"parametro": "delta_sl_pct", "valor": str(delta_sl_pct_val)},
            {"parametro": "umbral_confluencia_habilitado", "valor": str(bool(params.get("umbral_confluencia_habilitado", False)))},
            {"parametro": "umbral_veredicto", "valor": str(float(params["umbral_veredicto"]))},
            {"parametro": "periodo", "valor": str(params["periodo"])},
            {"parametro": "filtros_combustible_activos", "valor": str(bool(params.get("filtros_combustible_activos", False)))},
            {"parametro": "rvol_min_senal", "valor": str(float(params.get("rvol_min_senal", 1.10)))},
            {"parametro": "rvol_min_ruptura", "valor": str(float(params.get("rvol_min_ruptura", 1.25)))},
            {"parametro": "rango_orb_min_pct", "valor": str(float(params.get("rango_orb_min_pct", 0.25)))},
            {"parametro": "ponderacion_personalizada_activa", "valor": str(bool(params.get("ponderacion_personalizada_activa", False)))},
            {"parametro": "peso_estrategias", "valor": str(float(params.get("peso_estrategias", 0.50)))},
            {"parametro": "peso_indicadores", "valor": str(float(params.get("peso_indicadores", 0.30)))},
            {"parametro": "peso_flujo", "valor": str(float(params.get("peso_flujo", 0.20)))},
            {"parametro": "exigir_alineacion_mtf", "valor": str(bool(params.get("exigir_alineacion_mtf", True)))},
            {"parametro": "marcos_consenso_mtf", "valor": ",".join(marcos_mtf)},
            {"parametro": "consenso_mtf_estricto", "valor": str(bool(params.get("consenso_mtf_estricto", True)))},
            {"parametro": "ntfy_activo", "valor": str(bool(params.get("ntfy_activo", True)))},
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
                "parametro": "alertas_precio_activas",
                "valor": json.dumps(alertas_activas_guardar, ensure_ascii=False),
            },
            {
                "parametro": "alertas_precio_disparadas",
                "valor": json.dumps(alertas_disparadas_guardar, ensure_ascii=False),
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
        pd.DataFrame(filas).to_csv(ruta_csv, index=False)
        return ruta_csv

    @classmethod
    def aplicar_config_a_session_state(cls, cfg: dict) -> None:
        """Sincroniza st.session_state de forma explícita con la configuración cargada."""
        st.session_state["cfg_inicial"] = cfg
        st.session_state["slider_riesgo_pct"] = cls._a_porcentaje_riesgo_ui(
            cfg.get("riesgo_pct", 0.5)
        )

        metodo_cfg = str(cfg.get("metodo_sl", "ATR + Piso %")).strip()
        if metodo_cfg not in cls.METODOS_SL_VALIDOS:
            metodo_cfg = "ATR + Piso %"
        st.session_state["metodo_sl_select"] = metodo_cfg
        st.session_state["slider_mult_atr_sl"] = float(cfg.get("mult_atr_sl", 1.50))
        st.session_state["slider_piso_sl_pct"] = float(cfg.get("piso_sl_pct", 0.20))
        st.session_state["slider_sl_pct_fijo"] = float(cfg.get("sl_pct_fijo", 0.50))
        st.session_state["slider_lookback_estructura_sl"] = int(cfg.get("lookback_estructura_sl", 20))
        st.session_state["slider_mult_rango_sl"] = float(cfg.get("mult_rango_sl", 1.00))
        st.session_state["slider_delta_sl_pct"] = float(cfg.get("delta_sl_pct", 0.10))

        st.session_state["tickers_intradia"] = list(cfg["tickers"])
        st.session_state["opciones_tickers"] = list(cfg["tickers"])
        st.session_state["input_nuevo_ticker"] = ""
        st.session_state["pills_version"] = st.session_state.get("pills_version", 0) + 1

        favoritos_cargados = cls._parsear_lista_tickers(cfg.get("favoritos_ejecucion", []))
        st.session_state["favoritos_ejecucion"] = list(favoritos_cargados)
        st.session_state["multiselect_favoritos_ejecucion"] = list(favoritos_cargados)

        modo_filtro_cfg = str(cfg.get("filtro_filas_modo", "Todos los activos")).strip()
        if modo_filtro_cfg not in cls.MODOS_FILTRO_FILAS_VALIDOS:
            modo_filtro_cfg = "Todos los activos"
        st.session_state["filtro_filas_modo"] = modo_filtro_cfg
        st.session_state["filtro_filas_especificos"] = cls._parsear_lista_tickers(
            cfg.get("filtro_filas_especificos", [])
        )

        st.session_state["hm_filtro_estados_activo"] = bool(
            cfg.get("hm_filtro_estados_activo", False)
        )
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
        if not sub_cargados and bool(cfg.get("hm_filtro_estados_activo", False)):
            from ui.sidebar_helpers import normalizar_subconjunto_estados

            sub_ini = normalizar_subconjunto_estados(
                long_alcista=bool(cfg.get("hm_chk_long_alcista", True)),
                neutral=bool(cfg.get("hm_chk_neutral", True)),
                short_bajista=bool(cfg.get("hm_chk_short_bajista", True)),
            )
            if sub_ini:
                sub_cargados = [sub_ini]
        st.session_state["hm_subconjuntos_estados"] = sub_cargados
        st.session_state["hm_aviso_subconjunto"] = ""

        vistas = cfg.get("vistas", {}) if isinstance(cfg.get("vistas"), dict) else {}
        st.session_state["vista_col_ticker"] = bool(vistas.get("ticker", True))
        st.session_state["vista_col_contexto"] = bool(vistas.get("contexto", True))
        st.session_state["vista_col_mtf"] = bool(vistas.get("mtf", True))
        st.session_state["vista_col_gestion_riesgo"] = bool(vistas.get("gestion_riesgo", True))
        st.session_state["vista_col_volumen"] = bool(vistas.get("volumen", True))
        st.session_state["vista_col_veredicto"] = bool(vistas.get("veredicto", True))
        st.session_state["vista_col_metricas"] = bool(vistas.get("metricas", True))
        st.session_state["vista_ocultar_cuadro_ejecucion"] = bool(vistas.get("ocultar_cuadro_ejecucion", False))
        st.session_state["vista_ocultar_favoritos"] = bool(vistas.get("ocultar_favoritos", False))

        st.session_state["macro_escena_select"] = str(cfg.get("escena_macro", "Día normal"))
        st.session_state["macro_modo_select"] = str(cfg.get("modo_macro", "NORMAL")).upper()
        st.session_state["macro_sesgo_select"] = str(cfg.get("sesgo_macro", "NEUTRAL")).upper()
        st.session_state["macro_pausa_chk"] = bool(cfg.get("pausa_inmediata_noticia", False))
        st.session_state["macro_bloqueo_chk"] = bool(cfg.get("bloquear_evento_macro", False))

        st.session_state["chk_umbral_confluencia"] = bool(cfg.get("umbral_confluencia_habilitado", False))
        st.session_state["slider_umbral_confluencia"] = float(cfg.get("umbral_veredicto", 7.0))

        st.session_state["chk_filtros_combustible"] = bool(cfg.get("filtros_combustible_activos", False))
        st.session_state["slider_rvol_senal"] = float(cfg.get("rvol_min_senal", 1.10))
        st.session_state["slider_rvol_ruptura"] = float(cfg.get("rvol_min_ruptura", 1.25))
        st.session_state["slider_rango_orb_min"] = float(cfg.get("rango_orb_min_pct", 0.25))

        st.session_state["chk_ponderacion_score"] = bool(cfg.get("ponderacion_personalizada_activa", False))
        st.session_state["slider_peso_est"] = float(cfg.get("peso_estrategias", 0.50))
        st.session_state["slider_peso_ind"] = float(cfg.get("peso_indicadores", 0.30))
        st.session_state["slider_peso_flujo"] = float(cfg.get("peso_flujo", 0.20))
        st.session_state["busqueda_direccional_1d_cb"] = bool(cfg.get("busqueda_direccional_1d", False))
        modo_cfg = str(cfg.get("modo_busqueda_1d", "Solo compras")).strip()
        st.session_state["modo_busqueda_1d_radio"] = (
            modo_cfg if modo_cfg in ("Solo compras", "Solo ventas") else "Solo compras"
        )

        exigir_mtf = bool(cfg.get("exigir_alineacion_mtf", True))
        st.session_state["chk_exigir_mtf"] = exigir_mtf
        marcos_mtf = cls._parsear_marcos_consenso(cfg.get("marcos_consenso_mtf", ["5m", "15m", "1h"]))
        for m in cls.MARCOS_VALIDOS:
            st.session_state[f"mtf_chk_{m}"] = m in marcos_mtf

        st.session_state["ntfy_activo"] = bool(cfg.get("ntfy_activo", True))
        st.session_state["ntfy_tema"] = str(cfg.get("ntfy_tema", ""))
        alcance_cfg = str(cfg.get("ntfy_alcance", "General")).strip()
        if alcance_cfg not in cls.ALCANCES_NTFY_VALIDOS:
            alcance_cfg = "Solo favoritos" if bool(cfg.get("ntfy_solo_favoritos", False)) else "General"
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

        st.session_state["alertas_precio_activas"] = cls._parsear_lista_alertas(
            cfg.get("alertas_precio_activas", [])
        )
        st.session_state["alertas_precio_disparadas"] = cls._parsear_lista_alertas(
            cfg.get("alertas_precio_disparadas", [])
        )
        st.session_state["alerta_editando_id"] = None

    @classmethod
    def inicializar(cls) -> None:
        if "config_cargada" not in st.session_state:
            cfg = cls.cargar_configuracion()
            cls.aplicar_config_a_session_state(cfg)
            st.session_state["pills_version"] = 0
            st.session_state["config_cargada"] = True

    @staticmethod
    def procesar_enter_ticker() -> None:
        texto_entrada = st.session_state.get("input_nuevo_ticker", "")
        if not texto_entrada.strip():
            return

        nuevos = [
            t.strip().upper()
            for t in texto_entrada.replace(";", ",").split(",")
            if t.strip()
        ]
        hubo_cambios = False
        for t in nuevos:
            if t not in st.session_state["opciones_tickers"]:
                st.session_state["opciones_tickers"].append(t)
                hubo_cambios = True
            if t not in st.session_state["tickers_intradia"]:
                st.session_state["tickers_intradia"].append(t)
                hubo_cambios = True

        if hubo_cambios:
            st.session_state["pills_version"] += 1

        st.session_state["input_nuevo_ticker"] = ""

    @staticmethod
    def sincronizar_borrado_etiquetas() -> None:
        key_actual = f"tickers_pills_{st.session_state.get('pills_version', 0)}"
        seleccionados = list(st.session_state.get(key_actual, []))
        actuales = list(st.session_state.get("opciones_tickers", []))

        st.session_state["tickers_intradia"] = seleccionados
        if len(seleccionados) < len(actuales):
            st.session_state["opciones_tickers"] = seleccionados
