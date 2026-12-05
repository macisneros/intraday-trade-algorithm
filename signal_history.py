from __future__ import annotations

from datetime import datetime
import json
import os
import uuid
from zoneinfo import ZoneInfo
import numpy as np
import pandas as pd
import config
from advisor.contexto_evaluador import ContextoMercadoMixin
from stop_loss_calculator import normalizar_direccion_veredicto


TZ_NY = ZoneInfo("America/New_York")

_ETIQUETAS_MODO_MACRO = {
    "NORMAL": "Normal",
    "RIESGO_ON": "Apetito de riesgo",
    "RIESGO_OFF": "Cautela / Defensivo",
    "EVENTO_PROXIMO": "Evento próximo",
}

_ETIQUETAS_SESGO_MACRO = {
    "NEUTRAL": "Neutral",
    "ALCISTA": "Alcista",
    "BAJISTA": "Bajista",
}

COLUMNAS_HISTORIAL = [
    "id",
    "fecha_ny",
    "hora_ny",
    "vela_ts",
    "ticker",
    "marco",
    "veredicto",
    "precio_senal",
    "confluencia",
    "setup",
    "regimen",
    "espacio",
    "rvol",
    "contexto_macro",
    "ajustes_avanzados",
    "config_snapshot",
    "operada",
    "nota",
]


def _parsear_bool(val, default: bool = False) -> bool:
    if isinstance(val, bool):
        return val
    if val is None or (isinstance(val, float) and pd.isna(val)):
        return default
    txt = str(val).strip().lower()
    if txt in ("true", "1", "yes", "si", "sí"):
        return True
    if txt in ("false", "0", "no"):
        return False
    return default


def _a_float(val, default: float = np.nan) -> float:
    try:
        num = float(val)
        return num if np.isfinite(num) else default
    except (TypeError, ValueError):
        return default


def _normalizar_indice_ny(df: pd.DataFrame, marco: str) -> pd.DatetimeIndex | None:
    if not isinstance(df, pd.DataFrame) or df.empty or not isinstance(df.index, pd.DatetimeIndex):
        return None
    idx = df.index
    if idx.tz is None:
        if str(marco) in ("1D", "1W"):
            return idx.tz_localize("America/New_York")
        return idx.tz_localize("UTC").tz_convert("America/New_York")
    return idx.tz_convert("America/New_York")


class SignalHistoryManager:
    """Gestiona la grabación explícita, persistencia en CSV y evaluación de precio de señales."""

    @classmethod
    def ruta_csv(cls) -> str:
        env_ruta = os.environ.get("TRADING_SIGNALS_CSV", "").strip()
        if env_ruta:
            return os.path.abspath(env_ruta)

        ruta_cfg = getattr(config, "ARCHIVO_HISTORIAL_SENALES_CSV", "")
        if ruta_cfg:
            if os.path.isabs(ruta_cfg):
                return os.path.abspath(ruta_cfg)
            base_dir = os.path.dirname(os.path.abspath(__file__))
            return os.path.abspath(os.path.join(base_dir, ruta_cfg))

        base_dir = os.path.dirname(os.path.abspath(__file__))
        return os.path.abspath(os.path.join(base_dir, "senales_historial.csv"))

    @classmethod
    def df_vacio(cls) -> pd.DataFrame:
        return pd.DataFrame(columns=COLUMNAS_HISTORIAL)

    @classmethod
    def cargar_historial(cls) -> pd.DataFrame:
        ruta = cls.ruta_csv()
        if not os.path.exists(ruta):
            return cls.df_vacio()
        try:
            df = pd.read_csv(ruta, dtype=str, keep_default_na=False)
            if df.empty:
                return cls.df_vacio()
        except Exception:
            return cls.df_vacio()

        for col in COLUMNAS_HISTORIAL:
            if col not in df.columns:
                df[col] = ""

        df = df[COLUMNAS_HISTORIAL].copy()
        df["id"] = [
            str(v).strip() or f"sig_{uuid.uuid4().hex[:8]}"
            for v in df["id"]
        ]
        df["ticker"] = df["ticker"].astype(str).str.strip().str.upper()
        df["marco"] = df["marco"].astype(str).str.strip()
        df["veredicto"] = df["veredicto"].astype(str).str.strip().str.upper()
        df["precio_senal"] = pd.to_numeric(df["precio_senal"], errors="coerce")
        df["confluencia"] = pd.to_numeric(df["confluencia"], errors="coerce")
        df["rvol"] = pd.to_numeric(df["rvol"], errors="coerce")
        df["operada"] = df["operada"].apply(lambda v: _parsear_bool(v, False))
        df["contexto_macro"] = df["contexto_macro"].fillna("").astype(str)
        df["ajustes_avanzados"] = df["ajustes_avanzados"].fillna("").astype(str)
        df["config_snapshot"] = df["config_snapshot"].fillna("").astype(str)
        df["nota"] = df["nota"].astype(str)
        df = df[df["ticker"] != ""].reset_index(drop=True)
        return df

    @classmethod
    def guardar_historial(cls, df: pd.DataFrame) -> str:
        ruta = cls.ruta_csv()
        carpeta = os.path.dirname(ruta)
        if carpeta:
            os.makedirs(carpeta, exist_ok=True)

        salida = cls.df_vacio() if df is None or df.empty else df.copy()
        for col in COLUMNAS_HISTORIAL:
            if col not in salida.columns:
                salida[col] = ""
        salida = salida[COLUMNAS_HISTORIAL].copy()
        if not salida.empty:
            salida["operada"] = salida["operada"].apply(lambda v: bool(_parsear_bool(v, False)))
            salida["nota"] = salida["nota"].fillna("").astype(str)
        salida.to_csv(ruta, index=False)
        return ruta

    @classmethod
    def limpiar_historial(cls) -> None:
        cls.guardar_historial(cls.df_vacio())

    @staticmethod
    def _extraer_precio_y_vela(
        ticker: str,
        marco: str,
        datos_mtf: dict | None,
        cuadro_ind: pd.DataFrame | None,
    ) -> tuple[float, str, str, str]:
        ahora_ny = datetime.now(TZ_NY)
        fecha_def = ahora_ny.strftime("%Y-%m-%d")
        hora_def = ahora_ny.strftime("%H:%M")
        ts_def = ahora_ny.isoformat()

        precio = np.nan
        fecha_ny = fecha_def
        hora_ny = hora_def
        vela_ts = ts_def

        df_m = None
        if isinstance(datos_mtf, dict):
            info_tk = datos_mtf.get(ticker)
            if isinstance(info_tk, dict):
                df_m = info_tk.get(marco)
                if not isinstance(df_m, pd.DataFrame) or df_m.empty:
                    for alt in ("5m", "15m", "1h", "4h", "1D", "1W"):
                        cand = info_tk.get(alt)
                        if isinstance(cand, pd.DataFrame) and not cand.empty:
                            df_m = cand
                            break

        if isinstance(df_m, pd.DataFrame) and not df_m.empty:
            if "Close" in df_m.columns:
                s_close = pd.to_numeric(df_m["Close"], errors="coerce").dropna()
                if not s_close.empty:
                    precio = float(s_close.iloc[-1])
            idx_ny = _normalizar_indice_ny(df_m, marco)
            if idx_ny is not None and len(idx_ny) > 0:
                ts_ult = idx_ny[-1]
                fecha_ny = ts_ult.strftime("%Y-%m-%d")
                hora_ny = hora_def if str(marco) in ("1D", "1W") else ts_ult.strftime("%H:%M")
                vela_ts = ts_ult.isoformat()

        if np.isnan(precio) and isinstance(cuadro_ind, pd.DataFrame) and not cuadro_ind.empty:
            if "Ticker" in cuadro_ind.columns and "Precio" in cuadro_ind.columns:
                sub = cuadro_ind[
                    cuadro_ind["Ticker"].astype(str).str.strip().str.upper() == ticker
                ]
                if not sub.empty:
                    precio = _a_float(sub.iloc[-1]["Precio"], np.nan)

        return precio, fecha_ny, hora_ny, vela_ts

    @classmethod
    def construir_snapshot_config(
        cls,
        params: dict | None,
        marco: str,
        mult_macro: float | None = None,
    ) -> tuple[str, str, str]:
        """Genera (resumen_macro, resumen_avanzados, json_snapshot) sin ningún dato de capital/sizing."""
        if not isinstance(params, dict) or not params:
            return "", "", ""

        marco_str = str(marco or "5m").strip()

        # --- 1. Contexto Macro y Eventos ---
        macro_activo = bool(params.get("contexto_macro_activo", True))
        escena_macro = str(params.get("escena_macro", "Día normal")).strip()
        modo_raw = str(params.get("modo_macro", "NORMAL")).strip().upper()
        sesgo_raw = str(params.get("sesgo_macro", "NEUTRAL")).strip().upper()
        pausa_noticia = bool(params.get("pausa_inmediata_noticia", False))
        alcance_pausa = str(params.get("alcance_pausa_noticia", "Todos los activos")).strip()
        tickers_pausa = str(params.get("tickers_pausa_noticia", "")).strip().upper()
        bloquear_ev = bool(params.get("bloquear_evento_macro", False))
        ventana_min = int(params.get("ventana_macro_min", 15))
        mult_ev = round(float(params.get("mult_evento_macro", 0.65)), 2)

        eventos_raw = params.get("eventos_macro") or []
        eventos_activos: list[dict] = []
        if isinstance(eventos_raw, pd.DataFrame):
            eventos_iter = eventos_raw.to_dict(orient="records")
        elif isinstance(eventos_raw, list):
            eventos_iter = eventos_raw
        else:
            eventos_iter = []
        for ev in eventos_iter:
            if not isinstance(ev, dict):
                continue
            if _parsear_bool(ev.get("activo", False), False):
                eventos_activos.append(
                    {
                        "hora_ny": str(ev.get("hora_ny", "")).strip(),
                        "evento": str(ev.get("evento", "")).strip(),
                        "impacto": str(ev.get("impacto", "ALTO")).strip().upper(),
                        "activos": str(ev.get("activos", "TODOS")).strip().upper(),
                        "todo_el_dia": bool(_parsear_bool(ev.get("todo_el_dia", False), False)),
                    }
                )

        mult_val = _a_float(mult_macro, np.nan)
        mult_json = round(float(mult_val), 2) if np.isfinite(mult_val) else None

        if not macro_activo:
            resumen_macro = "Desactivado"
        else:
            modo_etq = _ETIQUETAS_MODO_MACRO.get(modo_raw, modo_raw)
            sesgo_etq = _ETIQUETAS_SESGO_MACRO.get(sesgo_raw, sesgo_raw)
            partes_m = [f"{modo_etq} / {sesgo_etq}"]
            if mult_json is not None:
                partes_m[0] += f" ({mult_json:.2f}x)"
            if pausa_noticia:
                partes_m.append("Pausa noticia")
            if eventos_activos:
                partes_m.append(f"{len(eventos_activos)} ev.")
            resumen_macro = " · ".join(partes_m)

        # --- 2. Ajustes Avanzados (estrictamente sin campos de capital/sizing) ---
        usar_umbral = bool(params.get("usar_umbral_personalizado", False))
        umbral_ver = round(float(params.get("umbral_veredicto", 7.0)), 2)
        comb_activo = bool(params.get("filtros_combustible_activos", False))
        rvol_sen = round(float(params.get("rvol_min_senal", 1.10)), 2)
        rvol_rup = round(float(params.get("rvol_min_ruptura", 1.25)), 2)
        orb_min = round(float(params.get("rango_orb_min_pct", 0.25)), 2)
        anti_chasing = bool(params.get("filtro_anti_chasing", True))
        max_ext = round(float(params.get("max_ext_vwap_atr", 2.50)), 2)
        filtro_chop = bool(params.get("filtro_regimen_chop", True))
        mod_reg = bool(
            params.get("mod_confluencia_regimen", params.get("mult_estructura_activo", True))
        )
        mod_setup = bool(
            params.get("mod_confluencia_setup", params.get("mult_estructura_activo", True))
        )
        mod_rvol = bool(params.get("mod_confluencia_rvol", True))
        mod_ext_esp = bool(params.get("mod_confluencia_ext_espacio", True))
        mult_est_activo = bool(mod_reg or mod_setup)
        filtro_vela = bool(params.get("filtro_calidad_vela", True))
        filtro_espacio = bool(params.get("filtro_espacio_niveles", True))
        esp_tp_pct = round(float(params.get("espacio_min_tp_pct", 50.0)), 1)
        esp_atr = round(float(params.get("espacio_min_atr", 1.50)), 2)
        esp_solo_ver = bool(params.get("espacio_solo_con_veredicto", False))
        gestion_riesgo_on = bool(params.get("gestion_riesgo_activa", True))

        exigir_mtf = bool(params.get("exigir_alineacion_mtf", True))
        mtf_modo = str(params.get("mtf_modo_seleccion", "Automático")).strip()
        if mtf_modo not in ("Automático", "Manual"):
            mtf_modo = "Automático"
        marcos_manual = list(params.get("marcos_consenso_mtf", ["5m", "15m", "1h"]))
        marcos_efectivos = (
            ContextoMercadoMixin.marcos_superiores_para(marco_str)
            if mtf_modo == "Automático"
            else marcos_manual
        )
        mtf_estricto = bool(params.get("consenso_mtf_estricto", True))

        pond_activo = bool(params.get("ponderacion_personalizada_activa", False))
        w_est = round(float(params.get("peso_estrategias", 0.50)), 2)
        w_ind = round(float(params.get("peso_indicadores", 0.30)), 2)
        w_flujo = round(float(params.get("peso_flujo", 0.20)), 2)

        busq_1d = bool(params.get("busqueda_direccional_1d", False))
        modo_1d = str(params.get("modo_busqueda_1d", "Solo compras")).strip()
        desac_activa = bool(params.get("deteccion_desaceleracion_activa", True))
        sens_desac = str(params.get("sensibilidad_desaceleracion", "Balanceada")).strip()
        desac_sal_on = bool(params.get("desac_salida_personalizada_activa", False))
        desac_sal_conf = bool(params.get("desac_salida_por_confluencia", True))
        desac_umb_conf = round(float(params.get("desac_umbral_confluencia_salida", 2.0)), 2)
        desac_sal_imp = bool(params.get("desac_salida_por_impulso", True))
        desac_umb_imp = round(float(params.get("desac_umbral_impulso_salida", 20.0)), 0)

        partes_av = [f"Umbral: {umbral_ver:g}"]
        if exigir_mtf:
            regla_txt = "100%" if mtf_estricto else "Mayoría"
            modo_corto = "Auto" if mtf_modo == "Automático" else "Manual"
            partes_av.append(
                f"MTF: {modo_corto} ({','.join(marcos_efectivos)} · {regla_txt})"
            )
        else:
            partes_av.append("MTF: Off")

        if busq_1d:
            partes_av.append(f"1D: {modo_1d}")

        filtros_on: list[str] = []
        if comb_activo:
            filtros_on.append(f"Comb(RVOL≥{rvol_sen:g})")
        if anti_chasing:
            filtros_on.append(f"Chasing({max_ext:g})")
        if filtro_chop:
            filtros_on.append("Chop")
        mods_conf: list[str] = []
        if mod_reg:
            mods_conf.append("Rég")
        if mod_setup:
            mods_conf.append("Setup")
        if mod_rvol:
            mods_conf.append("RVOL")
        if mod_ext_esp:
            mods_conf.append("Ext+Esp")
        if mods_conf:
            filtros_on.append(f"Mod({'+'.join(mods_conf)})")
        if filtro_vela:
            filtros_on.append("Vela")
        if filtro_espacio:
            etq_esp = f"{esp_tp_pct:g}%" if gestion_riesgo_on else f"{esp_atr:g} ATR"
            filtros_on.append(f"Espacio({etq_esp})")
        partes_av.append(f"Filtros: {', '.join(filtros_on) if filtros_on else 'Ninguno'}")

        if pond_activo:
            suma_w = w_est + w_ind + w_flujo
            if suma_w > 0:
                pe = int(round((w_est / suma_w) * 100))
                pi = int(round((w_ind / suma_w) * 100))
                pf = max(0, 100 - pe - pi)
                partes_av.append(f"Pesos: {pe}/{pi}/{pf}")

        if desac_activa:
            etq_desac = f"Desac: {sens_desac}"
            if desac_sal_on and (desac_sal_conf or desac_sal_imp):
                conds_sal: list[str] = []
                if desac_sal_conf:
                    conds_sal.append(f"Conf≤{desac_umb_conf:g}")
                if desac_sal_imp:
                    conds_sal.append(f"Imp≤{int(desac_umb_imp)}%")
                etq_desac += f" (Cierre: {' o '.join(conds_sal)})"
            partes_av.append(etq_desac)
        else:
            partes_av.append("Desac: Off")

        resumen_avanzados = " | ".join(partes_av)

        snapshot = {
            "contexto_macro": {
                "activo": macro_activo,
                "escena": escena_macro,
                "modo": modo_raw,
                "sesgo": sesgo_raw,
                "mult_macro": mult_json,
                "pausa_inmediata_noticia": pausa_noticia,
                "alcance_pausa_noticia": alcance_pausa,
                "tickers_pausa_noticia": tickers_pausa,
                "bloquear_evento_macro": bloquear_ev,
                "ventana_macro_min": ventana_min,
                "mult_evento_macro": mult_ev,
                "eventos_activos": eventos_activos,
            },
            "ajustes_avanzados": {
                "usar_umbral_personalizado": usar_umbral,
                "umbral_veredicto": umbral_ver,
                "filtros_combustible_activos": comb_activo,
                "rvol_min_senal": rvol_sen,
                "rvol_min_ruptura": rvol_rup,
                "rango_orb_min_pct": orb_min,
                "filtro_anti_chasing": anti_chasing,
                "max_ext_vwap_atr": max_ext,
                "filtro_regimen_chop": filtro_chop,
                "mod_confluencia_regimen": mod_reg,
                "mod_confluencia_setup": mod_setup,
                "mod_confluencia_rvol": mod_rvol,
                "mod_confluencia_ext_espacio": mod_ext_esp,
                "mult_estructura_activo": mult_est_activo,
                "filtro_calidad_vela": filtro_vela,
                "filtro_espacio_niveles": filtro_espacio,
                "espacio_min_tp_pct": esp_tp_pct,
                "espacio_min_atr": esp_atr,
                "espacio_solo_con_veredicto": esp_solo_ver,
                "exigir_alineacion_mtf": exigir_mtf,
                "mtf_modo_seleccion": mtf_modo,
                "marcos_consenso_mtf": marcos_efectivos,
                "consenso_mtf_estricto": mtf_estricto,
                "ponderacion_personalizada_activa": pond_activo,
                "peso_estrategias": w_est,
                "peso_indicadores": w_ind,
                "peso_flujo": w_flujo,
                "busqueda_direccional_1d": busq_1d,
                "modo_busqueda_1d": modo_1d,
                "deteccion_desaceleracion_activa": desac_activa,
                "sensibilidad_desaceleracion": sens_desac,
                "desac_salida_personalizada_activa": desac_sal_on,
                "desac_salida_por_confluencia": desac_sal_conf,
                "desac_umbral_confluencia_salida": desac_umb_conf,
                "desac_salida_por_impulso": desac_sal_imp,
                "desac_umbral_impulso_salida": desac_umb_imp,
            },
        }
        return resumen_macro, resumen_avanzados, json.dumps(snapshot, ensure_ascii=False)

    @classmethod
    def registrar_senales_desde_cuadro(
        cls,
        cuadro_est: pd.DataFrame | None,
        marco: str,
        datos_mtf: dict | None = None,
        cuadro_ind: pd.DataFrame | None = None,
        grabar_activo: bool = False,
        claves_suprimidas: set[tuple[str, str, str, str]] | None = None,
        params: dict | None = None,
    ) -> int:
        """Graba nuevas señales COMPRA/VENTA (sin datos de capital/sizing) solo si grabar_activo=True."""
        if not grabar_activo:
            return 0
        if cuadro_est is None or cuadro_est.empty:
            return 0
        if "Ticker" not in cuadro_est.columns or "Veredicto" not in cuadro_est.columns:
            return 0

        hist = cls.cargar_historial()
        claves_existentes: set[tuple[str, str, str, str]] = set()
        if isinstance(claves_suprimidas, (set, list, tuple)):
            claves_existentes.update(claves_suprimidas)
        if not hist.empty:
            for _, r in hist.iterrows():
                claves_existentes.add(
                    (
                        str(r["fecha_ny"]).strip(),
                        str(r["marco"]).strip(),
                        str(r["ticker"]).strip().upper(),
                        str(r["veredicto"]).strip().upper(),
                    )
                )

        nuevas_filas: list[dict] = []
        marco_str = str(marco or "5m").strip()

        for _, fila in cuadro_est.iterrows():
            direccion = normalizar_direccion_veredicto(fila.get("Veredicto"))
            if direccion is None:
                continue

            ticker = str(fila.get("Ticker", "")).strip().upper()
            if not ticker:
                continue

            precio_senal, fecha_ny, hora_ny, vela_ts = cls._extraer_precio_y_vela(
                ticker=ticker,
                marco=marco_str,
                datos_mtf=datos_mtf,
                cuadro_ind=cuadro_ind,
            )
            if np.isnan(precio_senal) or precio_senal <= 0.0:
                continue

            clave = (fecha_ny, marco_str, ticker, direccion)
            if clave in claves_existentes:
                continue
            claves_existentes.add(clave)

            confluencia = _a_float(
                fila.get("Score_Total", fila.get("Confluencia", np.nan)), np.nan
            )
            rvol = _a_float(fila.get("RVOL", np.nan), np.nan)
            setup = str(fila.get("Setup", "-") or "-").strip()
            regimen = str(fila.get("Regimen", "-") or "-").strip()
            espacio = str(fila.get("Espacio", "-") or "-").strip()
            mult_macro_fila = _a_float(fila.get("Mult_Macro", np.nan), np.nan)
            ctx_macro_txt, av_txt, cfg_json = cls.construir_snapshot_config(
                params=params,
                marco=marco_str,
                mult_macro=mult_macro_fila if np.isfinite(mult_macro_fila) else None,
            )

            nuevas_filas.append(
                {
                    "id": f"sig_{uuid.uuid4().hex[:8]}",
                    "fecha_ny": fecha_ny,
                    "hora_ny": hora_ny,
                    "vela_ts": vela_ts,
                    "ticker": ticker,
                    "marco": marco_str,
                    "veredicto": direccion,
                    "precio_senal": round(float(precio_senal), 4),
                    "confluencia": round(float(confluencia), 2) if np.isfinite(confluencia) else np.nan,
                    "setup": setup,
                    "regimen": regimen,
                    "espacio": espacio,
                    "rvol": round(float(rvol), 2) if np.isfinite(rvol) else np.nan,
                    "contexto_macro": ctx_macro_txt,
                    "ajustes_avanzados": av_txt,
                    "config_snapshot": cfg_json,
                    "operada": False,
                    "nota": "",
                }
            )

        if not nuevas_filas:
            return 0

        df_nuevas = pd.DataFrame(nuevas_filas, columns=COLUMNAS_HISTORIAL)
        combinado = df_nuevas if hist.empty else pd.concat([hist, df_nuevas], ignore_index=True)
        cls.guardar_historial(combinado)
        return len(nuevas_filas)

    @classmethod
    def evaluar_historial_con_datos(
        cls,
        df_hist: pd.DataFrame | None,
        datos_mtf: dict | None,
    ) -> pd.DataFrame:
        """Agrega seguimiento puro de precio (Precio Actual, Var %, Máx. a favor/en contra, Estado)."""
        if df_hist is None or df_hist.empty:
            return cls.df_vacio()

        out = df_hist.copy().reset_index(drop=True)
        precios_actuales: list[float] = []
        vars_pct: list[float] = []
        max_favor_list: list[float] = []
        max_contra_list: list[float] = []
        estados: list[str] = []

        for _, row in out.iterrows():
            ticker = str(row.get("ticker", "")).strip().upper()
            marco = str(row.get("marco", "5m")).strip()
            direccion = normalizar_direccion_veredicto(row.get("veredicto"))
            p_senal = _a_float(row.get("precio_senal"), np.nan)
            vela_ts_raw = str(row.get("vela_ts", "")).strip()

            precio_act = np.nan
            var_pct = np.nan
            max_fav = np.nan
            max_con = np.nan
            estado = "Sin datos"

            df_eval = None
            marco_eval = marco
            if isinstance(datos_mtf, dict) and isinstance(datos_mtf.get(ticker), dict):
                info_tk = datos_mtf[ticker]
                # Para intradía, usar 5m si está disponible da el máximo/mínimo más preciso tras la señal
                orden_busqueda = (
                    ["5m", marco, "15m", "1h", "4h", "1D", "1W"]
                    if marco in ("5m", "15m", "1h", "4h")
                    else [marco, "1D", "1W", "1h", "5m"]
                )
                for m_cand in orden_busqueda:
                    cand = info_tk.get(m_cand)
                    if isinstance(cand, pd.DataFrame) and not cand.empty:
                        df_eval = cand
                        marco_eval = m_cand
                        break

            if (
                df_eval is not None
                and np.isfinite(p_senal)
                and p_senal > 0.0
                and direccion in ("COMPRA", "VENTA")
                and "Close" in df_eval.columns
            ):
                s_close = pd.to_numeric(df_eval["Close"], errors="coerce").dropna()
                if not s_close.empty:
                    precio_act = float(s_close.iloc[-1])
                    if direccion == "COMPRA":
                        var_pct = ((precio_act - p_senal) / p_senal) * 100.0
                    else:
                        var_pct = ((p_senal - precio_act) / p_senal) * 100.0

                idx_ny = _normalizar_indice_ny(df_eval, marco_eval)
                ts_senal = None
                if vela_ts_raw:
                    try:
                        ts_tmp = pd.Timestamp(vela_ts_raw)
                        if ts_tmp.tzinfo is None:
                            ts_tmp = ts_tmp.tz_localize("America/New_York")
                        else:
                            ts_tmp = ts_tmp.tz_convert("America/New_York")
                        ts_senal = ts_tmp
                    except Exception:
                        ts_senal = None

                post_df = pd.DataFrame()
                if idx_ny is not None and ts_senal is not None:
                    mask_post = idx_ny > ts_senal
                    if mask_post.any():
                        post_df = df_eval.loc[mask_post]

                if post_df.empty:
                    estado = "Reciente"
                    var_pct = np.nan
                else:
                    highs = (
                        pd.to_numeric(post_df["High"], errors="coerce").dropna()
                        if "High" in post_df.columns
                        else pd.Series(dtype=float)
                    )
                    lows = (
                        pd.to_numeric(post_df["Low"], errors="coerce").dropna()
                        if "Low" in post_df.columns
                        else pd.Series(dtype=float)
                    )
                    if not highs.empty and not lows.empty:
                        if direccion == "COMPRA":
                            max_fav = max(0.0, ((float(highs.max()) - p_senal) / p_senal) * 100.0)
                            max_con = max(0.0, ((p_senal - float(lows.min())) / p_senal) * 100.0)
                        else:
                            max_fav = max(0.0, ((p_senal - float(lows.min())) / p_senal) * 100.0)
                            max_con = max(0.0, ((float(highs.max()) - p_senal) / p_senal) * 100.0)

                    if np.isfinite(var_pct):
                        if var_pct > 0.10:
                            estado = "A favor"
                        elif var_pct < -0.10:
                            estado = "En contra"
                        else:
                            estado = "Plano"

            precios_actuales.append(round(precio_act, 2) if np.isfinite(precio_act) else np.nan)
            vars_pct.append(round(var_pct, 2) if np.isfinite(var_pct) else np.nan)
            max_favor_list.append(round(max_fav, 2) if np.isfinite(max_fav) else np.nan)
            max_contra_list.append(round(max_con, 2) if np.isfinite(max_con) else np.nan)
            estados.append(estado)

        out["precio_actual"] = precios_actuales
        out["var_pct"] = vars_pct
        out["max_favor_pct"] = max_favor_list
        out["max_contra_pct"] = max_contra_list
        out["estado"] = estados
        return out
