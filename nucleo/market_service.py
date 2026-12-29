"""Servicio de datos de mercado, recorte de sesión regular, paquete del motor y evaluación de señales.

Este módulo NO importa streamlit ni ui/.
"""
from __future__ import annotations

from collections.abc import Callable
from datetime import datetime
import re
import sys as _sys
import threading as _threading
import time
import numpy as np
import pandas as pd
import config
from market_data import YFinanceMultiTimeframeHandler
from intraday_advisor import MultiTimeframeIntradayAdvisor
from advisor.calibracion_probabilidad import (
    normalizar_multiplo_r,
    resolver_config_r_calibracion,
)
from nucleo import pares
from sync_scheduler import TZ_NY


_REGEX_TICKER_VALIDO = re.compile(r"^[A-Z0-9^][A-Z0-9.\-^=]{0,11}$")
_TTL_DIARIO_DEFAULT = int(getattr(config, "TTL_HISTORICO_DIARIO_SEG", 1800))
_MARKET_SERVICE_REV = 3

# --- Descarga intradía en segundo plano (stale-while-revalidate) ---
# Al cerrar una vela, la nueva descarga corre en un hilo mientras la UI sigue mostrando los
# datos del bloque anterior; cuando termina, el reloj de sincronización refresca la app.
_DESCARGAS_FONDO = getattr(_sys, "_warren_descargas_intradia_fondo", None)
if _DESCARGAS_FONDO is None:
    _DESCARGAS_FONDO = {"lock": _threading.Lock(), "trabajos": {}}
    setattr(_sys, "_warren_descargas_intradia_fondo", _DESCARGAS_FONDO)


def _iniciar_descarga_intradia_fondo(
    clave: tuple,
    tickers: tuple,
    periodo: str,
    horario_extendido: bool,
    solo_velas_cerradas: bool,
) -> None:
    with _DESCARGAS_FONDO["lock"]:
        trabajos = _DESCARGAS_FONDO["trabajos"]
        # Limpieza de trabajos viejos (más de 15 min)
        ahora = time.time()
        for k in [k for k, v in trabajos.items() if ahora - float(v.get("inicio", ahora)) > 900]:
            trabajos.pop(k, None)
        if clave in trabajos:
            return
        trabajos[clave] = {"estado": "en_curso", "inicio": ahora}

    def _worker():
        try:
            provider = YFinanceMultiTimeframeHandler()
            datos = provider.descargar_intradia_mtf(
                list(tickers),
                periodo=periodo,
                incluir_extendido=horario_extendido,
                solo_velas_cerradas=solo_velas_cerradas,
                ahora_ny=datetime.now(TZ_NY),
                usar_threads=True,
                incluir_spy=False,
            )
            res = {"estado": "listo", "data": datos if isinstance(datos, dict) else {}, "ts": time.time()}
        except Exception as exc:  # pragma: no cover - se cae a la descarga normal
            res = {"estado": "error", "error": str(exc), "ts": time.time()}
        with _DESCARGAS_FONDO["lock"]:
            if clave in _DESCARGAS_FONDO["trabajos"]:
                _DESCARGAS_FONDO["trabajos"][clave].update(res)

    _threading.Thread(target=_worker, daemon=True, name="warren-descarga-intradia").start()


# ---------------------------------------------------------------- velas publicadas por el motor
_MOTOR_ESPERA_MAX_SEG = 90.0  # tras el cierre de vela, cuánto se espera al motor antes de descargar uno mismo

_CACHE_PAQUETE_MOTOR = getattr(_sys, "_warren_cache_paquete_motor", None)
if _CACHE_PAQUETE_MOTOR is None:
    _CACHE_PAQUETE_MOTOR = {"lock": _threading.Lock(), "id": None, "paquete": None}
    setattr(_sys, "_warren_cache_paquete_motor", _CACHE_PAQUETE_MOTOR)


def _motor_estado_mod():
    try:
        from nucleo import motor_estado

        return motor_estado
    except Exception:
        return None


def _paquete_motor(id_paquete: str) -> dict | None:
    """Carga (una vez por proceso) el paquete de velas + Cuadro que publicó el motor."""
    with _CACHE_PAQUETE_MOTOR["lock"]:
        if _CACHE_PAQUETE_MOTOR["id"] == id_paquete:
            return _CACHE_PAQUETE_MOTOR["paquete"]
    me = _motor_estado_mod()
    paquete = me.leer_datos_vivo(id_paquete) if me is not None else None
    if isinstance(paquete, dict):
        with _CACHE_PAQUETE_MOTOR["lock"]:
            _CACHE_PAQUETE_MOTOR["id"] = id_paquete
            _CACHE_PAQUETE_MOTOR["paquete"] = paquete
    return paquete


def _datos_motor_para(
    slot_sync: int,
    config_desc: list,
    requeridos: list,
    ahora_epoch: float,
    intervalo_seg: int,
    buffer_seg: int,
) -> tuple[dict | None, bool]:
    """
    (paquete, esperar): `paquete` si el motor ya publicó las velas de este bloque con la misma
    configuración y todos los activos requeridos; `esperar` si el motor está activo y aún las descarga.
    """
    me = _motor_estado_mod()
    if me is None:
        return None, False
    try:
        # Si el motor está encendido pero sus ciclos fallan o están colgados, no se le espera.
        if not me.motor_sano():
            return None, False
        meta = me.leer_meta_datos_vivo()
    except Exception:
        return None, False
    if not isinstance(meta, dict):
        return None, False
    if list(meta.get("config") or []) != list(config_desc):
        return None, False
    if not set(requeridos) <= set(meta.get("tickers") or []):
        return None, False
    slot_meta = int(meta.get("slot") or 0)
    if slot_meta == int(slot_sync):
        paquete = _paquete_motor(str(meta.get("id")))
        return (paquete, False) if isinstance(paquete, dict) else (None, False)
    if slot_meta < int(slot_sync):
        inicio_bloque = int(slot_sync) * int(intervalo_seg) + int(buffer_seg)
        return None, (ahora_epoch - inicio_bloque) < _MOTOR_ESPERA_MAX_SEG
    return None, False


def cuadros_motor_si_coinciden(motor_datos_id, firma_eval: str, estado_ui_actual: dict):
    """
    Cuadro ya evaluado por el motor, solo si se evaluó con exactamente las mismas velas, la misma
    configuración de evaluación y los mismos ajustes de la sesión. Si no, None (se evalúa aquí).
    """
    if not motor_datos_id:
        return None
    paquete = _paquete_motor(str(motor_datos_id))
    if not isinstance(paquete, dict) or not paquete.get("cuadros"):
        return None
    if paquete.get("firma_eval") != firma_eval:
        return None
    if dict(paquete.get("estado_ui") or {}) != dict(estado_ui_actual or {}):
        return None
    advisor, cuadro_ind, cuadro_est = paquete["cuadros"]
    if not isinstance(cuadro_est, pd.DataFrame) or not isinstance(cuadro_ind, pd.DataFrame):
        return None
    return advisor, cuadro_ind.copy(), cuadro_est.copy()


def estado_descarga_intradia_fondo(clave) -> str | None:
    """'en_curso', 'listo', 'error' o None si no existe."""
    if clave is None:
        return None
    if isinstance(clave, tuple) and clave[:1] == ("motor",):
        # Esperando las velas del motor: 'listo' cuando las publica (o se acaba la espera)
        _, slot_c, config_c, req_c, buffer_c = clave
        intervalo = int(getattr(config, "SYNC_INTERVALO_SEG", 300))
        paquete, esperar = _datos_motor_para(
            slot_c, list(config_c), list(req_c), time.time(), intervalo, int(buffer_c)
        )
        return "en_curso" if (paquete is None and esperar) else "listo"
    with _DESCARGAS_FONDO["lock"]:
        t = _DESCARGAS_FONDO["trabajos"].get(clave)
        return None if t is None else str(t.get("estado"))


def _tomar_descarga_intradia_fondo(clave: tuple) -> dict | None:
    with _DESCARGAS_FONDO["lock"]:
        t = _DESCARGAS_FONDO["trabajos"].get(clave)
        if t is None or t.get("estado") == "en_curso":
            return None
        _DESCARGAS_FONDO["trabajos"].pop(clave, None)
        return dict(t)


def _descargar_diario_ref_yf_puro(ticker_norm: str) -> pd.DataFrame:
    """Descarga velas 1D para validar precios de referencia de tickers fuera del radar."""
    try:
        import yfinance as yf

        from nucleo import contado

        hist = contado.ajustar(ticker_norm, yf.Ticker(pares.yahoo(ticker_norm)).history(
            period="5y", interval="1d", auto_adjust=True
        ))
        if not isinstance(hist, pd.DataFrame) or hist.empty:
            return pd.DataFrame()
        cols = [c for c in ("Open", "High", "Low", "Close") if c in hist.columns]
        if "Close" not in cols:
            return pd.DataFrame()
        return hist[cols].dropna(subset=["Close"])
    except Exception:
        return pd.DataFrame()


def _verificar_ticker_en_yf_puro(ticker_norm: str) -> bool:
    """Comprueba rápidamente en Yahoo Finance si un ticker tiene velas recientes válidas."""
    try:
        import yfinance as yf

        hist = yf.Ticker(pares.yahoo(ticker_norm)).history(
            period="5d", interval="1d", auto_adjust=True
        )
        if not isinstance(hist, pd.DataFrame) or hist.empty or "Close" not in hist.columns:
            return False
        s_close = pd.to_numeric(hist["Close"], errors="coerce").dropna()
        return bool(not s_close.empty and (s_close > 0.0).any())
    except Exception:
        return False


class MarketDataService:
    """Gestiona recorte de sesión regular, respaldo 1D y evaluación de señales (sin Streamlit)."""

    MARCOS_INTRADIA_RECORTABLES = {"5m", "15m", "1h", "4h"}
    CONFIG_INDICADORES_MARCO = {
        "5m": (78, True),
        "15m": (20, True),
        "1h": (20, True),
        "4h": (20, False),
    }

    @classmethod
    def validar_ticker(
        cls,
        ticker: str,
        session_state: dict | None = None,
        verificar_yf_fn=None,
    ) -> tuple[bool, str]:
        """Valida formato y existencia de datos recientes de un ticker antes de sumarlo al radar."""
        tk = str(ticker or "").strip().upper()
        if not tk or not _REGEX_TICKER_VALIDO.match(tk):
            return False, "formato inválido"

        ss = session_state if session_state is not None else {}
        datos_raw = ss.get("ultimo_datos_mtf_raw") if hasattr(ss, "get") else None
        if isinstance(datos_raw, dict) and tk in datos_raw and datos_raw[tk]:
            return True, "ok"
        for cache_key in ("_mtf_intradia_cache", "_mtf_cache_por_ticker"):
            cache_tks = ss.get(cache_key) if hasattr(ss, "get") else None
            if isinstance(cache_tks, dict):
                data_tks = cache_tks.get("data")
                if isinstance(data_tks, dict) and tk in data_tks and data_tks[tk]:
                    return True, "ok"

        fn_verif = verificar_yf_fn or _verificar_ticker_en_yf_puro
        if fn_verif(tk):
            return True, "ok"
        return False, "sin datos recientes"

    @classmethod
    def obtener_referencia_precio_fecha(
        cls,
        ticker: str,
        fecha_o_ts=None,
        datos_mtf_raw: dict | None = None,
        verificar_yf_fn=None,
        descargar_diario_fn=None,
    ) -> dict | None:
        """
        Devuelve {'precio_ref', 'low', 'high', 'fecha'} para cualquier ticker (en radar o fuera de radar)
        en la fecha/hora NY indicada, para validar que el precio de entrada sea coherente con el mercado.
        """
        tk = str(ticker or "").strip().upper()
        if not tk or not _REGEX_TICKER_VALIDO.match(tk):
            return None

        ts_ny = None
        if fecha_o_ts is not None:
            try:
                ts_tmp = pd.Timestamp(fecha_o_ts)
                if not pd.isna(ts_tmp):
                    ts_ny = (
                        ts_tmp.tz_localize("America/New_York")
                        if ts_tmp.tzinfo is None
                        else ts_tmp.tz_convert("America/New_York")
                    )
            except Exception:
                ts_ny = None

        def _extraer_de_df(df: pd.DataFrame, es_diario: bool) -> dict | None:
            if not isinstance(df, pd.DataFrame) or df.empty or "Close" not in df.columns:
                return None
            idx = df.index
            if not isinstance(idx, pd.DatetimeIndex):
                return None
            if idx.tz is None:
                idx_ny = (
                    idx.tz_localize("America/New_York")
                    if es_diario
                    else idx.tz_localize("UTC").tz_convert("America/New_York")
                )
            else:
                idx_ny = idx.tz_convert("America/New_York")

            closes = pd.to_numeric(df["Close"], errors="coerce")
            valid = closes.notna() & (closes > 0.0)
            if not valid.any():
                return None
            df_v = df.loc[valid]
            idx_v = idx_ny[valid.to_numpy()]

            if ts_ny is None:
                pos = len(df_v) - 1
            elif es_diario:
                fechas_v = pd.Index(idx_v.date)
                f_obj = ts_ny.date()
                if f_obj in fechas_v:
                    pos = int(fechas_v.get_loc(f_obj))
                    if isinstance(pos, slice):
                        pos = pos.stop - 1
                    elif isinstance(pos, np.ndarray):
                        pos = int(np.where(pos)[0][-1])
                else:
                    if (fechas_v[0] - f_obj).days > 10:
                        return None
                    pos = int(fechas_v.searchsorted(f_obj, side="right")) - 1
                    pos = max(0, min(pos, len(df_v) - 1))
            else:
                if not (idx_v[0] <= ts_ny <= idx_v[-1]):
                    return None
                pos = int(idx_v.searchsorted(ts_ny, side="right")) - 1
                pos = max(0, min(pos, len(df_v) - 1))

            fila = df_v.iloc[pos]
            px = float(fila["Close"])
            if not np.isfinite(px) or px <= 0.0:
                return None
            def _redondo(v: float) -> float:
                return pares.redondear(v, tk) if pares.clase(tk) else round(v, 2 if v >= 1.0 else 4)

            low_v = pd.to_numeric(fila.get("Low"), errors="coerce") if "Low" in df_v.columns else np.nan
            high_v = pd.to_numeric(fila.get("High"), errors="coerce") if "High" in df_v.columns else np.nan
            return {
                "precio_ref": _redondo(px),
                "low": _redondo(float(low_v))
                if np.isfinite(low_v) and float(low_v) > 0.0
                else None,
                "high": _redondo(float(high_v))
                if np.isfinite(high_v) and float(high_v) > 0.0
                else None,
                "fecha": idx_v[pos].strftime("%Y-%m-%d"),
            }

        info_tk = datos_mtf_raw.get(tk) if isinstance(datos_mtf_raw, dict) else None
        if isinstance(info_tk, dict):
            ref_intra = None
            for m_i in ("5m", "15m", "1h", "4h"):
                ref_intra = _extraer_de_df(info_tk.get(m_i), es_diario=False)
                if ref_intra is not None:
                    break
            ref_1d = _extraer_de_df(info_tk.get("1D"), es_diario=True)
            if ref_intra is not None:
                if ref_1d is not None and ref_1d["fecha"] == ref_intra["fecha"]:
                    ref_intra["low"] = ref_1d["low"]
                    ref_intra["high"] = ref_1d["high"]
                return ref_intra
            if ref_1d is not None:
                return ref_1d

        fn_verif = verificar_yf_fn or _verificar_ticker_en_yf_puro
        fn_diario = descargar_diario_fn or _descargar_diario_ref_yf_puro
        if not fn_verif(tk):
            return None
        df_yf = fn_diario(tk)
        if not df_yf.empty:
            return _extraer_de_df(df_yf, es_diario=True)
        return None

    @classmethod
    def recortar_sesion_regular_mtf(
        cls,
        datos_mtf: dict[str, dict[str, pd.DataFrame]],
        incluir_extendido: bool,
    ) -> dict[str, dict[str, pd.DataFrame]]:
        if incluir_extendido or not isinstance(datos_mtf, dict):
            return datos_mtf

        salida: dict[str, dict[str, pd.DataFrame]] = {}
        for ticker, marcos in datos_mtf.items():
            if not isinstance(marcos, dict) or pares.clase(ticker):
                salida[ticker] = marcos
                continue
            nuevos: dict[str, pd.DataFrame] = {}
            for tf, df in marcos.items():
                if (
                    tf in cls.MARCOS_INTRADIA_RECORTABLES
                    and isinstance(df, pd.DataFrame)
                    and not df.empty
                ):
                    d = df.copy()
                    if isinstance(d.index, pd.DatetimeIndex):
                        if d.index.tz is None:
                            d.index = d.index.tz_localize("UTC").tz_convert(
                                "America/New_York"
                            )
                        else:
                            d.index = d.index.tz_convert("America/New_York")
                        n_antes = len(d)
                        d = d.between_time("09:30", "15:59").copy()
                        if not d.empty and (
                            len(d) != n_antes
                            or "VWAP" not in d.columns
                            or "SuperTrend" not in d.columns
                        ):
                            d["Fecha"] = d.index.date
                            ventana_rvol, reiniciar_vwap = cls.CONFIG_INDICADORES_MARCO.get(
                                tf, (20, True)
                            )
                            d = YFinanceMultiTimeframeHandler._calcular_indicadores(
                                d,
                                ventana_rvol=ventana_rvol,
                                reiniciar_vwap_diario=reiniciar_vwap,
                            )
                    nuevos[tf] = d
                else:
                    nuevos[tf] = df
            salida[ticker] = nuevos

        return salida

    @staticmethod
    def obtener_df_1d(datos_mtf: dict, ticker: str) -> pd.DataFrame | None:
        """Obtiene el DataFrame diario (1D) del ticker desde datos_mtf o lo descarga de yfinance."""
        tk = str(ticker or "").strip().upper()
        info_ticker = datos_mtf.get(tk) if isinstance(datos_mtf, dict) else None
        if isinstance(info_ticker, dict):
            for clave in ("1D", "1d", "D", "daily"):
                df_d = info_ticker.get(clave)
                if isinstance(df_d, pd.DataFrame) and not df_d.empty:
                    return df_d

        try:
            import yfinance as yf

            df_yf = yf.download(
                pares.yahoo(tk), period="3mo", interval="1d", progress=False, auto_adjust=True
            )
            if isinstance(df_yf, pd.DataFrame) and not df_yf.empty:
                if isinstance(df_yf.columns, pd.MultiIndex):
                    df_yf.columns = df_yf.columns.get_level_values(0)
                cols_ok = {"Open", "High", "Low", "Close", "Volume"}
                from nucleo import contado

                df_yf = contado.ajustar(tk, df_yf)
                if cols_ok.issubset(df_yf.columns):
                    return df_yf[["Open", "High", "Low", "Close", "Volume"]].dropna(
                        how="all"
                    )
        except Exception:
            pass

        return None

    @classmethod
    def construir_advisor_y_tableros(
        cls,
        params: dict,
        datos_mtf: dict,
        estado_ui: dict | None = None,
    ) -> tuple[MultiTimeframeIntradayAdvisor, pd.DataFrame, pd.DataFrame]:
        advisor = cls.construir_advisor(params, estado_ui, datos_mtf=datos_mtf)
        cuadro_ind, cuadro_est = advisor.generar_tableros(
            datos_mtf, params["tickers"], marco=params["marco"]
        )

        return advisor, cuadro_ind, cuadro_est

    @classmethod
    def construir_advisor(
        cls,
        params: dict,
        estado_ui: dict | None = None,
        datos_mtf: dict | None = None,
    ) -> MultiTimeframeIntradayAdvisor:
        """Evaluador configurado con `params` y `estado_ui` (sin evaluar todavía ningún activo).

        Con la escena «Automático» de Contexto Macro, el entorno y la dirección salen del régimen detectado en
        `datos_mtf` (o del último detectado si no se pasan velas)."""
        from nucleo import macro_automatico

        params = macro_automatico.aplicar(params, datos_mtf)
        ss = {} if estado_ui is None else estado_ui
        ponderacion_activa = bool(
            ss.get(
                "chk_ponderacion_score",
                params.get("ponderacion_personalizada_activa", False),
            )
        )
        peso_est = float(
            ss.get("slider_peso_est", params.get("peso_estrategias", 0.50))
        )
        peso_ind = float(
            ss.get("slider_peso_ind", params.get("peso_indicadores", 0.30))
        )
        peso_flujo = float(
            ss.get("slider_peso_flujo", params.get("peso_flujo", 0.20))
        )

        busqueda_1d_activa = bool(
            ss.get(
                "busqueda_direccional_1d_cb",
                params.get("busqueda_direccional_1d", False),
            )
        )
        modo_1d_sel = str(
            ss.get(
                "modo_busqueda_1d_radio",
                params.get("modo_busqueda_1d", "Solo compras"),
            )
        )
        cfg_r_base = resolver_config_r_calibracion(params)
        sig_rr_base = cfg_r_base["sig_sync_rr"]
        if not cfg_r_base["gestion_riesgo_activa"]:
            _mem_r_off = normalizar_multiplo_r(
                ss.get(
                    "mem_calibracion_objetivo_r",
                    params.get("objetivo_r_calibracion", 1.0),
                ),
                default=1.0,
            )
            if (
                "calibracion_objetivo_r" not in ss
                or ss.get("_cal_sync_rr_base_sig") != sig_rr_base
            ):
                objetivo_r_cal = float(_mem_r_off)
                ss["calibracion_objetivo_r"] = float(objetivo_r_cal)
                ss["_cal_sync_rr_base_sig"] = sig_rr_base
            else:
                objetivo_r_cal = normalizar_multiplo_r(
                    ss.get("calibracion_objetivo_r", _mem_r_off),
                    default=_mem_r_off,
                )
            ss["mem_calibracion_objetivo_r"] = float(objetivo_r_cal)
        else:
            objetivo_r_cal = normalizar_multiplo_r(
                ss.get(
                    "mem_calibracion_objetivo_r",
                    params.get("objetivo_r_calibracion", 1.0),
                ),
                default=1.0,
            )

        hora_ref_macro = datetime.now(TZ_NY).strftime("%H:%M")
        if bool(params.get("modo_replay", False)) and params.get("replay_ts_iso"):
            try:
                hora_ref_macro = (
                    pd.Timestamp(params["replay_ts_iso"])
                    .tz_convert(TZ_NY)
                    .strftime("%H:%M")
                )
            except Exception:
                pass

        from nucleo.eventos_macro import momento

        advisor = MultiTimeframeIntradayAdvisor(
            capital=params["capital"],
            riesgo_pct=params["riesgo_pct"],
            ratio_rr=params["ratio_rr"],
            exposicion_max_pct=params.get("exposicion_max_pct", 50.0),
            permitir_fraccionadas=params.get("permitir_fraccionadas", False),
            apalancamiento=pares.APALANCAMIENTO,
            gestion_riesgo_activa=params.get("gestion_riesgo_activa", True),
            umbral_veredicto=params["umbral_veredicto"],
            filtros_combustible_activos=params.get("filtros_combustible_activos", False),
            rvol_min_senal=params["rvol_min_senal"],
            rvol_min_ruptura=params["rvol_min_ruptura"],
            rango_orb_min_pct=params["rango_orb_min_pct"],
            exigir_alineacion_mtf=params["exigir_alineacion_mtf"],
            mtf_modo_seleccion=params.get("mtf_modo_seleccion", "Automático"),
            marcos_consenso_mtf=params.get("marcos_consenso_mtf", ["5m", "15m", "1h"]),
            consenso_mtf_estricto=params.get("consenso_mtf_estricto", True),
            ponderacion_personalizada_activa=ponderacion_activa,
            peso_estrategias=peso_est,
            peso_indicadores=peso_ind,
            peso_flujo=peso_flujo,
            modo_macro=params.get("modo_macro", "NORMAL"),
            sesgo_macro=params.get("sesgo_macro", "NEUTRAL"),
            contexto_macro_activo=params.get("contexto_macro_activo", True),
            bloquear_evento_macro=params.get("bloquear_evento_macro", False),
            ventana_macro_min=params.get("ventana_macro_min", 15),
            mult_evento_macro=params.get("mult_evento_macro", 0.65),
            eventos_macro=params.get("eventos_macro"),
            pausa_inmediata_noticia=params.get("pausa_inmediata_noticia", False),
            alcance_pausa_noticia=params.get("alcance_pausa_noticia", "Todos los activos"),
            tickers_pausa_noticia=params.get("tickers_pausa_noticia", ""),
            hora_ref_macro=hora_ref_macro,
            fecha_ref_macro=momento(params).date().isoformat(),
            busqueda_direccional_1d=busqueda_1d_activa,
            modo_busqueda_1d=modo_1d_sel,
            metodo_sl=params.get("metodo_sl", "ATR + Piso mínimo"),
            mult_atr_sl=params.get("mult_atr_sl", 1.50),
            piso_sl_pct=params.get("piso_sl_valor", params.get("piso_sl_pct", 0.20)),
            tipo_piso_sl=params.get("tipo_piso_sl", "%"),
            sl_pct_fijo=params.get("sl_pct_fijo", 0.50),
            lookback_estructura_sl=params.get("lookback_estructura_sl", 20),
            mult_rango_sl=params.get("mult_rango_sl", 1.00),
            delta_sl_valor=params.get("delta_sl_valor", params.get("delta_sl_pct", 0.10)),
            tipo_delta_sl=params.get("tipo_delta_sl", "%"),
            delta_sl_pct=params.get("delta_sl_pct", 0.10),
            filtro_anti_chasing=params.get("filtro_anti_chasing", True),
            max_ext_vwap_atr=params.get("max_ext_vwap_atr", 2.50),
            filtro_regimen_chop=params.get("filtro_regimen_chop", True),
            mod_confluencia_regimen=params.get(
                "mod_confluencia_regimen", params.get("mult_estructura_activo", True)
            ),
            mod_confluencia_setup=params.get(
                "mod_confluencia_setup", params.get("mult_estructura_activo", True)
            ),
            mod_confluencia_rvol=params.get("mod_confluencia_rvol", True),
            mod_confluencia_ext_espacio=params.get("mod_confluencia_ext_espacio", True),
            filtro_calidad_vela=params.get("filtro_calidad_vela", True),
            filtro_espacio_niveles=params.get("filtro_espacio_niveles", True),
            espacio_min_tp_pct=params.get("espacio_min_tp_pct", 50.0),
            espacio_min_atr=params.get("espacio_min_atr", 1.50),
            objetivo_r_calibracion=objetivo_r_cal,
            sl_cfg_calibracion=cfg_r_base["sl_cfg"] if not cfg_r_base["gestion_riesgo_activa"] else None,
            espacio_solo_con_veredicto=params.get("espacio_solo_con_veredicto", False),
            espacio_incluir_orb=params.get("espacio_incluir_orb", True),
            deteccion_desaceleracion_activa=params.get(
                "deteccion_desaceleracion_activa", True
            ),
            sensibilidad_desaceleracion=params.get(
                "sensibilidad_desaceleracion", "Balanceada"
            ),
            desac_al_bajar_umbral=params.get("desac_al_bajar_umbral", False),
            absorcion_impulso_activa=params.get(
                "absorcion_impulso_activa", getattr(config, "ABSORCION_IMPULSO_ACTIVA", True)
            ),
            absorcion_en_ventas=params.get(
                "absorcion_en_ventas", getattr(config, "ABSORCION_EN_VENTAS", False)
            ),
            pausa_sana_impulso_activa=params.get(
                "pausa_sana_impulso_activa", getattr(config, "PAUSA_SANA_IMPULSO_ACTIVA", True)
            ),
            desac_umbral_bajar=params.get("desac_umbral_bajar", 7.0),
            confirmacion_entrada_activa=params.get(
                "confirmacion_entrada_activa", getattr(config, "CONFIRMACION_ENTRADA_ACTIVA", False)
            ),
            confirmacion_entrada_velas=params.get(
                "confirmacion_entrada_velas", getattr(config, "CONFIRMACION_ENTRADA_VELAS", 2)
            ),
            confirmacion_quiebre_activa=params.get(
                "confirmacion_quiebre_activa", getattr(config, "CONFIRMACION_QUIEBRE_ACTIVA", False)
            ),
            confirmacion_quiebre_velas=params.get(
                "confirmacion_quiebre_velas", getattr(config, "CONFIRMACION_QUIEBRE_VELAS", 2)
            ),
            histeresis_activa=params.get(
                "histeresis_activa", getattr(config, "HISTERESIS_ACTIVA", False)
            ),
            histeresis_umbral_mantener=params.get(
                "histeresis_umbral_mantener", getattr(config, "HISTERESIS_UMBRAL_MANTENER", 4.0)
            ),
            etiqueta_neutral_lateral=params.get(
                "etiqueta_neutral_lateral", getattr(config, "ETIQUETA_NEUTRAL_LATERAL", False)
            ),
            ignorar_saltos_indicadores=params.get(
                "ignorar_saltos_indicadores", getattr(config, "IGNORAR_SALTOS_INDICADORES", False)
            ),
            desac_salida_personalizada_activa=params.get(
                "desac_salida_personalizada_activa", False
            ),
            desac_salida_por_confluencia=params.get(
                "desac_salida_por_confluencia", True
            ),
            desac_umbral_confluencia_salida=params.get(
                "desac_umbral_confluencia_salida", 2.0
            ),
            desac_salida_por_impulso=params.get("desac_salida_por_impulso", True),
            desac_umbral_impulso_salida=params.get(
                "desac_umbral_impulso_salida", 20.0
            ),
        )

        return advisor

    @classmethod
    def evaluar_motor_para_posiciones(
        cls,
        *,
        advisor: MultiTimeframeIntradayAdvisor,
        posiciones: list[dict] | None,
        datos_mtf_raw: dict | None,
        cuadro_est_activo: pd.DataFrame | None = None,
        marco_activo: str | None = None,
        pares_extra: list[tuple[str, str]] | None = None,
        asesor_de_marco: Callable[[str], MultiTimeframeIntradayAdvisor | None] | None = None,
    ) -> dict[tuple[str, str], dict]:
        """
        Evalúa el motor Warren en el marco propio de cada posición abierta (y pares extra opcionales).
        Reutiliza filas de `cuadro_est_activo` cuando el ticker y marco coinciden; solo calcula
        bajo demanda marcos distintos o tickers fuera del radar actual.

        `advisor` lleva los ajustes del marco a la vista; los de otro marco los da `asesor_de_marco` (None si aún no
        tiene ajustes propios: se usan los del marco a la vista).
        """
        salida: dict[tuple[str, str], dict] = {}
        if not isinstance(datos_mtf_raw, dict):
            return salida

        marco_act = str(marco_activo or "").strip()
        mapa_activo: dict[str, dict] = {}
        if (
            isinstance(cuadro_est_activo, pd.DataFrame)
            and not cuadro_est_activo.empty
            and "Ticker" in cuadro_est_activo.columns
        ):
            for _, fila in cuadro_est_activo.iterrows():
                tk_f = str(fila.get("Ticker", "")).strip().upper()
                if tk_f:
                    mapa_activo[tk_f] = fila.to_dict()

        pares_req: list[tuple[str, str]] = []
        for p in posiciones or []:
            if not isinstance(p, dict) or str(p.get("estado", "")).upper() != "ABIERTA":
                continue
            tk_p = str(p.get("ticker", "")).strip().upper()
            m_p = str(p.get("marco", "5m") or "5m").strip() or "5m"
            if tk_p:
                pares_req.append((tk_p, m_p))
                cond_p = p.get("condiciones_cierre")
                if isinstance(cond_p, dict) and cond_p.get("activa"):
                    m_cond = str(cond_p.get("marco_eval", "") or "").strip()
                    if m_cond:
                        pares_req.append((tk_p, m_cond))
        for par in pares_extra or []:
            if isinstance(par, (tuple, list)) and len(par) == 2:
                tk_e = str(par[0] or "").strip().upper()
                m_e = str(par[1] or "5m").strip() or "5m"
                if tk_e:
                    pares_req.append((tk_e, m_e))

        faltantes_por_marco: dict[str, list[str]] = {}
        for tk_p, m_p in dict.fromkeys(pares_req):
            if m_p == marco_act and tk_p in mapa_activo:
                salida[(tk_p, m_p)] = mapa_activo[tk_p]
            elif tk_p in datos_mtf_raw:
                faltantes_por_marco.setdefault(m_p, []).append(tk_p)

        for m_p, tks_m in faltantes_por_marco.items():
            try:
                asesor = asesor_de_marco(m_p) if asesor_de_marco is not None and m_p != marco_act else None
                _, df_est_m = (asesor or advisor).generar_tableros(datos_mtf_raw, tks_m, marco=m_p)
                if (
                    isinstance(df_est_m, pd.DataFrame)
                    and not df_est_m.empty
                    and "Ticker" in df_est_m.columns
                ):
                    for _, fila in df_est_m.iterrows():
                        tk_f = str(fila.get("Ticker", "")).strip().upper()
                        if tk_f:
                            salida[(tk_f, m_p)] = fila.to_dict()
            except Exception:
                continue

        return salida
