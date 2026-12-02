import json
import os
import pandas as pd
import streamlit as st
import config


class IntradayStateManager:
    """Gestiona el estado de sesión y persistencia en CSV de la configuración del usuario."""

    @staticmethod
    def _parsear_marcos_consenso(raw_val) -> list[str]:
        validos = ["5m", "15m", "1h"]
        if isinstance(raw_val, (list, tuple, set)):
            res = [m for m in validos if m in raw_val]
            return res if res else list(validos)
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
        return list(validos)

    @staticmethod
    def _valores_por_defecto() -> dict:
        return {
            "marco": "5m",
            "auto_refresh": True,
            "horario_extendido": bool(getattr(config, "INCLUIR_HORARIO_EXTENDIDO", False)),
            "tickers": list(config.WATCHLIST),
            "capital": float(config.CAPITAL_CUENTA),
            "riesgo_pct": float(config.RIESGO_POR_TRADE * 100),
            "ratio_rr": float(config.RATIO_BENEFICIO_RIESGO),
            "umbral_veredicto": float(config.UMBRAL_VEREDICTO),
            "periodo": str(config.PERIODO_HISTORIAL),
            "filtros_combustible_activos": False,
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
        """Lee user_config.csv si existe; de lo contrario retorna valores por defecto."""
        cfg = cls._valores_por_defecto()
        ruta_csv = config.ARCHIVO_CONFIG_CSV

        if not os.path.exists(ruta_csv):
            return cfg

        try:
            df = pd.read_csv(ruta_csv)
            if df.empty or "parametro" not in df.columns or "valor" not in df.columns:
                return cfg

            mapa = dict(zip(df["parametro"].astype(str), df["valor"].astype(str)))

            if "marco" in mapa and mapa["marco"] in ("5m", "15m", "1h"):
                cfg["marco"] = mapa["marco"]
            if "auto_refresh" in mapa:
                cfg["auto_refresh"] = mapa["auto_refresh"].strip().lower() == "true"
            if "horario_extendido" in mapa:
                cfg["horario_extendido"] = mapa["horario_extendido"].strip().lower() == "true"
            if "tickers" in mapa:
                raw_tk = mapa["tickers"].strip()
                cfg["tickers"] = [t.strip().upper() for t in raw_tk.split(",") if t.strip()] if raw_tk else []
            if "capital" in mapa:
                cfg["capital"] = float(mapa["capital"])
            if "riesgo_pct" in mapa:
                cfg["riesgo_pct"] = float(mapa["riesgo_pct"])
            if "ratio_rr" in mapa:
                cfg["ratio_rr"] = float(mapa["ratio_rr"])
            if "umbral_veredicto" in mapa:
                cfg["umbral_veredicto"] = float(mapa["umbral_veredicto"])
            if "periodo" in mapa and mapa["periodo"] in ("5d", "10d", "1mo", "60d"):
                cfg["periodo"] = mapa["periodo"]
            if "filtros_combustible_activos" in mapa:
                cfg["filtros_combustible_activos"] = mapa["filtros_combustible_activos"].strip().lower() == "true"
            if "rvol_min_senal" in mapa:
                cfg["rvol_min_senal"] = float(mapa["rvol_min_senal"])
            if "rvol_min_ruptura" in mapa:
                cfg["rvol_min_ruptura"] = float(mapa["rvol_min_ruptura"])
            if "rango_orb_min_pct" in mapa:
                cfg["rango_orb_min_pct"] = float(mapa["rango_orb_min_pct"])
            if "ponderacion_personalizada_activa" in mapa:
                cfg["ponderacion_personalizada_activa"] = mapa["ponderacion_personalizada_activa"].strip().lower() == "true"
            if "peso_estrategias" in mapa:
                cfg["peso_estrategias"] = float(mapa["peso_estrategias"])
            if "peso_indicadores" in mapa:
                cfg["peso_indicadores"] = float(mapa["peso_indicadores"])
            if "peso_flujo" in mapa:
                cfg["peso_flujo"] = float(mapa["peso_flujo"])
            if "exigir_alineacion_mtf" in mapa:
                cfg["exigir_alineacion_mtf"] = mapa["exigir_alineacion_mtf"].strip().lower() == "true"
            if "marcos_consenso_mtf" in mapa:
                cfg["marcos_consenso_mtf"] = cls._parsear_marcos_consenso(mapa["marcos_consenso_mtf"])
            if "consenso_mtf_estricto" in mapa:
                cfg["consenso_mtf_estricto"] = mapa["consenso_mtf_estricto"].strip().lower() == "true"
            if "escena_macro" in mapa and mapa["escena_macro"].strip():
                cfg["escena_macro"] = mapa["escena_macro"].strip()
            if "modo_macro" in mapa and mapa["modo_macro"].strip().upper() in ("NORMAL", "EVENTO_PROXIMO", "RIESGO_ON", "RIESGO_OFF"):
                cfg["modo_macro"] = mapa["modo_macro"].strip().upper()
            if "sesgo_macro" in mapa and mapa["sesgo_macro"].strip().upper() in ("NEUTRAL", "ALCISTA", "BAJISTA"):
                cfg["sesgo_macro"] = mapa["sesgo_macro"].strip().upper()
            if "pausa_inmediata_noticia" in mapa:
                cfg["pausa_inmediata_noticia"] = mapa["pausa_inmediata_noticia"].strip().lower() == "true"
            if "alcance_pausa_noticia" in mapa and mapa["alcance_pausa_noticia"].strip() in ("Todos los activos", "Tickers específicos"):
                cfg["alcance_pausa_noticia"] = mapa["alcance_pausa_noticia"].strip()
            if "tickers_pausa_noticia" in mapa:
                cfg["tickers_pausa_noticia"] = mapa["tickers_pausa_noticia"].strip()
            if "bloquear_evento_macro" in mapa:
                cfg["bloquear_evento_macro"] = mapa["bloquear_evento_macro"].strip().lower() == "true"
            if "ventana_macro_min" in mapa:
                cfg["ventana_macro_min"] = int(float(mapa["ventana_macro_min"]))
            if "mult_evento_macro" in mapa:
                cfg["mult_evento_macro"] = float(mapa["mult_evento_macro"])
            if "eventos_macro" in mapa and mapa["eventos_macro"].strip():
                parsed_ev = json.loads(mapa["eventos_macro"])
                if isinstance(parsed_ev, list):
                    cfg["eventos_macro"] = parsed_ev
        except Exception:
            return cls._valores_por_defecto()

        return cfg

    @classmethod
    def guardar_configuracion(cls, params: dict) -> None:
        """Guarda los parámetros actuales de la barra lateral en user_config.csv."""
        riesgo_raw = float(params["riesgo_pct"])
        riesgo_pct_guardar = round(riesgo_raw * 100, 4) if riesgo_raw <= 1.0 else round(riesgo_raw, 4)

        eventos_df = params.get("eventos_macro")
        if isinstance(eventos_df, pd.DataFrame):
            eventos_json = json.dumps(eventos_df.to_dict(orient="records"), ensure_ascii=False)
        elif isinstance(eventos_df, list):
            eventos_json = json.dumps(eventos_df, ensure_ascii=False)
        else:
            eventos_json = "[]"

        marcos_mtf = cls._parsear_marcos_consenso(
            params.get("marcos_consenso_mtf", ["5m", "15m", "1h"])
        )

        filas = [
            {"parametro": "marco", "valor": params["marco"]},
            {"parametro": "auto_refresh", "valor": str(bool(params["auto_refresh"]))},
            {"parametro": "horario_extendido", "valor": str(bool(params.get("horario_extendido", False)))},
            {"parametro": "tickers", "valor": ",".join(params["tickers"])},
            {"parametro": "capital", "valor": str(float(params["capital"]))},
            {"parametro": "riesgo_pct", "valor": str(riesgo_pct_guardar)},
            {"parametro": "ratio_rr", "valor": str(float(params["ratio_rr"]))},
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
        pd.DataFrame(filas).to_csv(config.ARCHIVO_CONFIG_CSV, index=False)

    @classmethod
    def inicializar(cls) -> None:
        """Inicializa st.session_state una sola vez usando el CSV guardado o los valores por defecto."""
        if "config_cargada" not in st.session_state:
            cfg = cls.cargar_configuracion()
            st.session_state["cfg_inicial"] = cfg
            st.session_state["tickers_intradia"] = list(cfg["tickers"])
            st.session_state["opciones_tickers"] = list(cfg["tickers"])
            st.session_state["input_nuevo_ticker"] = ""
            st.session_state["pills_version"] = 0
            st.session_state["config_cargada"] = True

    @staticmethod
    def procesar_enter_ticker() -> None:
        """Agrega los tickers escritos al presionar Enter, los deja activos y limpia la caja."""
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
        """Elimina por completo cualquier etiqueta desmarcada al hacerle clic."""
        key_actual = f"tickers_pills_{st.session_state.get('pills_version', 0)}"
        seleccionados = list(st.session_state.get(key_actual, []))
        actuales = list(st.session_state.get("opciones_tickers", []))

        st.session_state["tickers_intradia"] = seleccionados
        if len(seleccionados) < len(actuales):
            st.session_state["opciones_tickers"] = seleccionados