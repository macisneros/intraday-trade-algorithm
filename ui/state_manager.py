import os
import pandas as pd
import streamlit as st
import config


class IntradayStateManager:
    """Gestiona el estado de sesión y persistencia en CSV de la configuración del usuario."""

    @staticmethod
    def _valores_por_defecto() -> dict:
        return {
            "marco": "5m",
            "auto_refresh": True,
            "tickers": list(config.WATCHLIST),
            "capital": float(config.CAPITAL_CUENTA),
            "riesgo_pct": float(config.RIESGO_POR_TRADE * 100),  # En % (ej. 0.5)
            "ratio_rr": float(config.RATIO_BENEFICIO_RIESGO),
            "umbral_veredicto": float(config.UMBRAL_VEREDICTO),
            "periodo": str(config.PERIODO_HISTORIAL),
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
        except Exception:
            return cls._valores_por_defecto()

        return cfg

    @staticmethod
    def guardar_configuracion(params: dict) -> None:
        """Guarda los parámetros actuales de la barra lateral en user_config.csv."""
        filas = [
            {"parametro": "marco", "valor": params["marco"]},
            {"parametro": "auto_refresh", "valor": str(bool(params["auto_refresh"]))},
            {"parametro": "tickers", "valor": ",".join(params["tickers"])},
            {"parametro": "capital", "valor": str(float(params["capital"]))},
            {"parametro": "riesgo_pct", "valor": str(round(float(params["riesgo_pct"]) * 100, 4))},
            {"parametro": "ratio_rr", "valor": str(float(params["ratio_rr"]))},
            {"parametro": "umbral_veredicto", "valor": str(float(params["umbral_veredicto"]))},
            {"parametro": "periodo", "valor": str(params["periodo"])},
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