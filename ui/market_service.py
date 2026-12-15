from datetime import datetime
import re
import time
import numpy as np
import pandas as pd
import streamlit as st
import config
from market_data import YFinanceMultiTimeframeHandler
from intraday_advisor import MultiTimeframeIntradayAdvisor
from advisor.calibracion_probabilidad import (
    normalizar_multiplo_r,
    resolver_config_r_calibracion,
)
from sync_scheduler import (
    TZ_NY,
    calcular_slot_sincronizacion,
    evaluar_frescura_datos,
    proximo_cierre_epoch,
)


_REGEX_TICKER_VALIDO = re.compile(r"^[A-Z0-9^][A-Z0-9.\-^=]{0,11}$")
_TTL_DIARIO_DEFAULT = int(getattr(config, "TTL_HISTORICO_DIARIO_SEG", 1800))
_MARKET_SERVICE_REV = 3

# --- Descarga intradía en segundo plano (stale-while-revalidate) ---
# Al cerrar una vela, la nueva descarga corre en un hilo mientras la UI sigue mostrando los
# datos del bloque anterior; cuando termina, el reloj de sincronización refresca la app.
import sys as _sys
import threading as _threading

_DESCARGAS_FONDO = getattr(_sys, "_warren_descargas_intradia_fondo", None)
if _DESCARGAS_FONDO is None:
    _DESCARGAS_FONDO = {"lock": _threading.Lock(), "trabajos": {}}
    setattr(_sys, "_warren_descargas_intradia_fondo", _DESCARGAS_FONDO)


def _iniciar_descarga_intradia_fondo(clave: tuple, tickers: tuple, periodo: str,
                                     horario_extendido: bool, solo_velas_cerradas: bool) -> None:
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


def _datos_motor_para(slot_sync: int, config_desc: list, requeridos: list, ahora_epoch: float,
                      intervalo_seg: int, buffer_seg: int) -> tuple[dict | None, bool]:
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
        paquete, esperar = _datos_motor_para(slot_c, list(config_c), list(req_c), time.time(), intervalo,
                                             int(buffer_c))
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


@st.cache_data(ttl=1800, show_spinner=False)
def _descargar_diario_ref_yf(ticker_norm: str) -> pd.DataFrame:
    """Descarga y cachea velas 1D para validar precios de referencia de tickers fuera del radar."""
    try:
        import yfinance as yf

        hist = yf.Ticker(ticker_norm).history(
            period="5y", interval="1d", auto_adjust=True
        )
        if not isinstance(hist, pd.DataFrame) or hist.empty:
            return pd.DataFrame()
        cols = [c for c in ("Open", "High", "Low", "Close") if c in hist.columns]
        if "Close" not in cols:
            return pd.DataFrame()
        return hist[cols].dropna(subset=["Close"])
    except Exception:
        return pd.DataFrame()


@st.cache_data(ttl=3600, show_spinner=False)
def _verificar_ticker_en_yf(ticker_norm: str) -> bool:
    """Comprueba rápidamente en Yahoo Finance si un ticker tiene velas recientes válidas."""
    try:
        import yfinance as yf

        hist = yf.Ticker(ticker_norm).history(
            period="5d", interval="1d", auto_adjust=True
        )
        if not isinstance(hist, pd.DataFrame) or hist.empty or "Close" not in hist.columns:
            return False
        s_close = pd.to_numeric(hist["Close"], errors="coerce").dropna()
        return bool(not s_close.empty and (s_close > 0.0).any())
    except Exception:
        return False


# max_entries: cada entrada son ~70 MB de velas; sin límite se acumulaban durante el TTL.
@st.cache_data(ttl=300, max_entries=3, show_spinner="Descargando velas intradía...")
def cargar_intradia_cacheado(
    tickers_tuple: tuple[str, ...],
    periodo: str,
    slot_sync: int,
    horario_extendido: bool,
    solo_velas_cerradas: bool,
    intento_sync: int = 0,
    nonce_manual: int = 0,
) -> tuple[dict[str, dict[str, pd.DataFrame]], float]:
    """Descarga y cachea solo velas intradía (5m -> 15m/1h/4h) alineadas al bloque de cierre."""
    provider = YFinanceMultiTimeframeHandler()
    datos = provider.descargar_intradia_mtf(
        list(tickers_tuple),
        periodo=periodo,
        incluir_extendido=horario_extendido,
        solo_velas_cerradas=solo_velas_cerradas,
        ahora_ny=datetime.now(TZ_NY),
        usar_threads=True,
        incluir_spy=False,
    )
    return datos, time.time()


@st.cache_data(ttl=_TTL_DIARIO_DEFAULT, show_spinner=False)
def cargar_diario_semanal_cacheado(
    tickers_tuple: tuple[str, ...],
    bloque_diario: int,
    nonce_manual: int = 0,
) -> tuple[dict[str, dict[str, pd.DataFrame]], float]:
    """Descarga y cachea por separado velas 1D y 1W con TTL extendido."""
    provider = YFinanceMultiTimeframeHandler()
    datos = provider.descargar_diario_semanal(
        list(tickers_tuple),
        usar_threads=True,
        incluir_spy=False,
    )
    return datos, time.time()


@st.cache_data(ttl=290, max_entries=3, show_spinner="Descargando velas...")
def cargar_datos_cacheados(
    tickers_tuple: tuple[str, ...],
    periodo: str,
    bloque_5m: int,
    horario_extendido: bool,
    solo_velas_cerradas: bool = False,
):
    """Compatibilidad con llamadas directas: descarga MTF completo alineado a bloque_5m."""
    provider = YFinanceMultiTimeframeHandler()
    return provider.descargar_watchlist_mtf(
        list(tickers_tuple),
        periodo=periodo,
        incluir_extendido=horario_extendido,
        solo_velas_cerradas=solo_velas_cerradas,
        ahora_ny=datetime.now(TZ_NY),
        usar_threads=True,
    )


@st.cache_data(ttl=150, show_spinner="Escaneando Pre-Market (04:00–09:29 NY)...")
def cargar_datos_premarket_cacheado(
    tickers_tuple: tuple[str, ...],
    nonce: int = 0,
    periodo_5m: str = "5d",
    periodo_1d: str = "1mo",
) -> dict[str, dict[str, pd.DataFrame]]:
    """Descarga en lote velas 5m (prepost=True) y 1D para el escáner de gappers pre-market."""
    tks = list(dict.fromkeys(str(t).strip().upper() for t in tickers_tuple if str(t).strip()))
    if not tks:
        return {}
    provider = YFinanceMultiTimeframeHandler()
    raw_5m = provider._descargar_lote_yf(
        tks,
        periodo=str(periodo_5m or "5d"),
        intervalo="5m",
        usar_prepost=True,
        usar_threads=True,
    )
    raw_1d = provider._descargar_lote_yf(
        tks,
        periodo=str(periodo_1d or "1mo"),
        intervalo="1d",
        usar_prepost=False,
        usar_threads=True,
    )
    unico = len(tks) == 1
    salida: dict[str, dict[str, pd.DataFrame]] = {}
    for tk in tks:
        df_5m_raw = provider._extraer_df_ticker(raw_5m, tk, unico=unico)
        df_5m = provider._preparar_intradia(df_5m_raw, usar_prepost=True)
        if df_5m.empty:
            continue
        df_1d_raw = provider._extraer_df_ticker(raw_1d, tk, unico=unico)
        df_1d = provider._preparar_diario_o_semanal(df_1d_raw)
        salida[tk] = {"5m": df_5m, "1D": df_1d}
    return salida


class MarketDataService:
    """Gestiona caché, recorte de sesión regular, respaldo 1D y evaluación de señales."""

    MARCOS_INTRADIA_RECORTABLES = {"5m", "15m", "1h", "4h"}
    CONFIG_INDICADORES_MARCO = {
        "5m": (78, True),
        "15m": (20, True),
        "1h": (20, True),
        "4h": (20, False),
    }

    @classmethod
    def validar_ticker(cls, ticker: str) -> tuple[bool, str]:
        """Valida formato y existencia de datos recientes de un ticker antes de sumarlo al radar."""
        tk = str(ticker or "").strip().upper()
        if not tk or not _REGEX_TICKER_VALIDO.match(tk):
            return False, "formato inválido"

        datos_raw = st.session_state.get("ultimo_datos_mtf_raw")
        if isinstance(datos_raw, dict) and tk in datos_raw and datos_raw[tk]:
            return True, "ok"
        for cache_key in ("_mtf_intradia_cache", "_mtf_cache_por_ticker"):
            cache_tks = st.session_state.get(cache_key)
            if isinstance(cache_tks, dict):
                data_tks = cache_tks.get("data")
                if isinstance(data_tks, dict) and tk in data_tks and data_tks[tk]:
                    return True, "ok"

        if _verificar_ticker_en_yf(tk):
            return True, "ok"
        return False, "sin datos recientes"

    @classmethod
    def obtener_referencia_precio_fecha(
        cls,
        ticker: str,
        fecha_o_ts=None,
        datos_mtf_raw: dict | None = None,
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
            low_v = pd.to_numeric(fila.get("Low"), errors="coerce") if "Low" in df_v.columns else np.nan
            high_v = pd.to_numeric(fila.get("High"), errors="coerce") if "High" in df_v.columns else np.nan
            return {
                "precio_ref": round(px, 2 if px >= 1.0 else 4),
                "low": round(float(low_v), 2 if float(low_v) >= 1.0 else 4) if np.isfinite(low_v) and float(low_v) > 0.0 else None,
                "high": round(float(high_v), 2 if float(high_v) >= 1.0 else 4) if np.isfinite(high_v) and float(high_v) > 0.0 else None,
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

        if not _verificar_ticker_en_yf(tk):
            return None
        df_yf = _descargar_diario_ref_yf(tk)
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
            if not isinstance(marcos, dict):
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

    @classmethod
    def obtener_datos_mtf_con_meta(
        cls,
        params: dict,
        extra_tickers: list[str] | tuple[str, ...] | set[str] | None = None,
    ) -> tuple[dict, dict]:
        tickers_sel = params["tickers"]
        auto_activo = bool(params.get("auto_refresh", True))
        modo_replay = bool(params.get("modo_replay", False))
        horario_extendido = bool(params.get("horario_extendido", False))
        solo_velas_cerradas = bool(
            params.get(
                "solo_velas_cerradas",
                getattr(config, "EVALUAR_SOLO_VELAS_CERRADAS", True),
            )
        )
        intervalo_seg = int(getattr(config, "SYNC_INTERVALO_SEG", 300))
        buffer_seg = int(
            params.get(
                "sync_buffer_seg",
                getattr(config, "SYNC_BUFFER_CIERRE_SEG", 15),
            )
        )
        buffer_seg = max(0, min(buffer_seg, max(0, intervalo_seg - 1)))
        reintento_seg = int(getattr(config, "SYNC_REINTENTO_SEG", 15))
        max_reintentos = int(getattr(config, "SYNC_MAX_REINTENTOS", 3))
        ttl_diario_seg = max(60, int(getattr(config, "TTL_HISTORICO_DIARIO_SEG", 1800)))

        ahora_epoch = time.time()
        ahora_ny = datetime.now(TZ_NY)

        prev_ext = st.session_state.get("_prev_horario_extendido", horario_extendido)
        forzar_por_toggle = bool(
            st.session_state.pop("_forzar_recarga_horario_ext", False)
        )
        if horario_extendido != prev_ext or forzar_por_toggle:
            st.session_state.pop("_mtf_intradia_cache", None)
            st.session_state.pop("_mtf_cache_por_ticker", None)
            st.session_state["_sync_reintentos_slot"] = 0
            st.session_state["_sync_proximo_reintento_ts"] = None
        st.session_state["_prev_horario_extendido"] = horario_extendido

        prev_cerradas = st.session_state.get(
            "_prev_solo_velas_cerradas", solo_velas_cerradas
        )
        if solo_velas_cerradas != prev_cerradas:
            st.session_state.pop("_mtf_intradia_cache", None)
            st.session_state.pop("_mtf_cache_por_ticker", None)
            st.session_state["_sync_reintentos_slot"] = 0
            st.session_state["_sync_proximo_reintento_ts"] = None
        st.session_state["_prev_solo_velas_cerradas"] = solo_velas_cerradas

        slot_actual = calcular_slot_sincronizacion(
            ahora_epoch, intervalo_seg=intervalo_seg, buffer_seg=buffer_seg
        )

        forzar_manual = bool(st.session_state.pop("_forzar_recarga_manual", False))
        if forzar_manual or params.get("forzar_recarga", False):
            params["forzar_recarga"] = False
            st.cache_data.clear()
            st.session_state.pop("_mtf_intradia_cache", None)
            st.session_state.pop("_mtf_diario_cache", None)
            st.session_state.pop("_mtf_cache_por_ticker", None)
            st.session_state["_sync_nonce_manual"] = (
                int(st.session_state.get("_sync_nonce_manual", 0)) + 1
            )
            st.session_state["_sync_reintentos_slot"] = 0
            st.session_state["_sync_proximo_reintento_ts"] = None
            st.session_state["_sync_slot_pausado"] = slot_actual
            # Recarga manual: en este bloque se descarga de Yahoo, sin usar las velas del motor
            st.session_state["_sync_forzado_slot"] = slot_actual

        if auto_activo and not modo_replay:
            slot_sync = slot_actual
            st.session_state["_sync_slot_pausado"] = slot_sync
        else:
            slot_sync = int(st.session_state.get("_sync_slot_pausado", slot_actual))
            st.session_state["_sync_slot_pausado"] = slot_sync

        if st.session_state.get("_sync_slot_reintentos_ref") != slot_sync:
            st.session_state["_sync_slot_reintentos_ref"] = slot_sync
            st.session_state["_sync_reintentos_slot"] = 0
            st.session_state["_sync_proximo_reintento_ts"] = None

        forzar_reintento = bool(st.session_state.pop("_sync_forzar_reintento", False))
        if forzar_reintento and auto_activo and not modo_replay:
            siguiente_intento = min(
                max_reintentos,
                int(st.session_state.get("_sync_reintentos_slot", 0)) + 1,
            )
            st.session_state["_sync_reintentos_slot"] = siguiente_intento
            st.session_state["_sync_proximo_reintento_ts"] = None
            st.session_state.pop("_mtf_intradia_cache", None)

        intento_sync = int(st.session_state.get("_sync_reintentos_slot", 0))
        nonce_manual = int(st.session_state.get("_sync_nonce_manual", 0))

        tickers_tuple = tuple(
            sorted({str(t).strip().upper() for t in tickers_sel if str(t).strip()})
        )
        extras_limpios = [
            str(t).strip().upper() for t in (extra_tickers or []) if str(t).strip()
        ]
        requeridos = list(dict.fromkeys(list(tickers_tuple) + extras_limpios + ["SPY"]))

        # Nivel 1: Caché intradía (5m -> 15m/1h/4h) alineado al slot de cierre
        meta_intradia = (
            str(params["periodo"]),
            slot_sync,
            horario_extendido,
            solo_velas_cerradas,
            intento_sync,
            nonce_manual,
        )
        # Nivel 0: velas que el motor en segundo plano ya descargó para este mismo bloque
        #          (misma configuración y todos los activos): se leen del disco en vez de ir a Yahoo.
        config_desc = [str(params["periodo"]), horario_extendido, solo_velas_cerradas]
        bloque_diario_m = int(ahora_epoch // ttl_diario_seg)
        meta_diario_m = (bloque_diario_m, nonce_manual)
        esperar_motor = False
        if (
            auto_activo
            and not modo_replay
            and intento_sync == 0
            and st.session_state.get("_sync_forzado_slot") != slot_sync
        ):
            paquete_m, esperar_motor = _datos_motor_para(
                slot_sync, config_desc, requeridos, ahora_epoch, intervalo_seg, buffer_seg
            )
            if isinstance(paquete_m, dict):
                cache_prev_i = st.session_state.get("_mtf_intradia_cache")
                if not (isinstance(cache_prev_i, dict) and cache_prev_i.get("meta") == meta_intradia):
                    intra_m = {tk: m for tk, m in (paquete_m.get("intra") or {}).items() if m}
                    st.session_state["_mtf_intradia_cache"] = {
                        "meta": meta_intradia,
                        "data": intra_m,
                        "fallidos": {t for t in paquete_m.get("tickers", []) if t not in intra_m},
                        "descargado_en": float(paquete_m.get("descargado_en") or ahora_epoch),
                        "motor_id": paquete_m.get("id"),
                    }
                cache_prev_d = st.session_state.get("_mtf_diario_cache")
                if paquete_m.get("bloque_diario") == bloque_diario_m and not (
                    isinstance(cache_prev_d, dict) and cache_prev_d.get("meta") == meta_diario_m
                ):
                    diario_m = {tk: m for tk, m in (paquete_m.get("diario") or {}).items() if m}
                    st.session_state["_mtf_diario_cache"] = {
                        "meta": meta_diario_m,
                        "data": diario_m,
                        "fallidos": {t for t in paquete_m.get("tickers", []) if t not in diario_m},
                        "motor_id": paquete_m.get("id"),
                    }

        cache_intra = st.session_state.get("_mtf_intradia_cache")
        if isinstance(cache_intra, dict) and cache_intra.get("meta") == meta_intradia:
            intra_data = dict(cache_intra.get("data", {}))
            intra_fallidos = set(cache_intra.get("fallidos", set()))
            descargado_en_epoch = float(cache_intra.get("descargado_en", ahora_epoch))
        else:
            intra_data = {}
            intra_fallidos = set()
            descargado_en_epoch = ahora_epoch

        faltantes_intra = tuple(
            sorted(
                t for t in requeridos if t not in intra_data and t not in intra_fallidos
            )
        )
        # Descarga en segundo plano: si cambió el bloque (nueva vela) y tenemos los datos del
        # bloque anterior para todos los activos, se siguen mostrando mientras llega la descarga.
        descarga_fondo_pendiente = False
        st.session_state.pop("_descarga_fondo_clave", None)
        if (
            faltantes_intra
            and auto_activo
            and not modo_replay
            and isinstance(cache_intra, dict)
            and isinstance(cache_intra.get("meta"), tuple)
            and len(cache_intra["meta"]) == len(meta_intradia)
        ):
            meta_prev = cache_intra["meta"]
            misma_config = (
                meta_prev[0] == meta_intradia[0]
                and meta_prev[2] == meta_intradia[2]
                and meta_prev[3] == meta_intradia[3]
                and meta_prev[5] == meta_intradia[5]
            )
            datos_prev = cache_intra.get("data", {}) or {}
            fallidos_prev = set(cache_intra.get("fallidos", set()))
            cubre_todo = all((t in datos_prev) or (t in fallidos_prev) for t in requeridos)
            if misma_config and cubre_todo and esperar_motor:
                # El motor está descargando esta vela: se muestra el bloque anterior mientras tanto
                # (sin descargar lo mismo dos veces). Si tarda demasiado, se descarga aquí.
                intra_data = dict(datos_prev)
                intra_fallidos = set(fallidos_prev)
                descargado_en_epoch = float(cache_intra.get("descargado_en", ahora_epoch))
                faltantes_intra = ()
                descarga_fondo_pendiente = True
                st.session_state["_descarga_fondo_clave"] = (
                    "motor", int(slot_sync), tuple(config_desc), tuple(sorted(requeridos)), int(buffer_seg)
                )
            elif misma_config and cubre_todo:
                clave_fondo = (tuple(sorted(requeridos)), meta_intradia)
                listo = _tomar_descarga_intradia_fondo(clave_fondo)
                if isinstance(listo, dict) and listo.get("estado") == "listo":
                    nuevos_fondo = listo.get("data", {}) or {}
                    intra_data = {tk: m for tk, m in nuevos_fondo.items() if m}
                    intra_fallidos = {t for t in requeridos if t not in intra_data}
                    descargado_en_epoch = float(listo.get("ts", ahora_epoch))
                    st.session_state["_mtf_intradia_cache"] = {
                        "meta": meta_intradia,
                        "data": intra_data,
                        "fallidos": intra_fallidos,
                        "descargado_en": descargado_en_epoch,
                    }
                    faltantes_intra = ()
                elif listo is None:
                    # En curso (o recién lanzada): mostrar el bloque anterior mientras tanto
                    _iniciar_descarga_intradia_fondo(
                        clave_fondo,
                        tuple(requeridos),
                        str(params["periodo"]),
                        horario_extendido,
                        solo_velas_cerradas,
                    )
                    intra_data = dict(datos_prev)
                    intra_fallidos = set(fallidos_prev)
                    descargado_en_epoch = float(cache_intra.get("descargado_en", ahora_epoch))
                    faltantes_intra = ()
                    descarga_fondo_pendiente = True
                    st.session_state["_descarga_fondo_clave"] = clave_fondo
                # estado "error": se cae a la descarga normal (bloqueante) de abajo
        if faltantes_intra:
            nuevos_intra, ts_descarga_intra = cargar_intradia_cacheado(
                tickers_tuple=faltantes_intra,
                periodo=params["periodo"],
                slot_sync=slot_sync,
                horario_extendido=horario_extendido,
                solo_velas_cerradas=solo_velas_cerradas,
                intento_sync=intento_sync,
                nonce_manual=nonce_manual,
            )
            descargado_en_epoch = float(ts_descarga_intra)
            if isinstance(nuevos_intra, dict):
                for tk_n, marcos_n in nuevos_intra.items():
                    if marcos_n:
                        intra_data[tk_n] = marcos_n
            for tk_f in faltantes_intra:
                if tk_f not in intra_data or not intra_data[tk_f]:
                    intra_fallidos.add(tk_f)
            st.session_state["_mtf_intradia_cache"] = {
                "meta": meta_intradia,
                "data": intra_data,
                "fallidos": intra_fallidos,
                "descargado_en": descargado_en_epoch,
            }

        # Nivel 2: Caché diario/semanal (1D/1W) separado con TTL extendido
        bloque_diario = int(ahora_epoch // ttl_diario_seg)
        meta_diario = (bloque_diario, nonce_manual)
        cache_diario = st.session_state.get("_mtf_diario_cache")
        if isinstance(cache_diario, dict) and cache_diario.get("meta") == meta_diario:
            diario_data = dict(cache_diario.get("data", {}))
            diario_fallidos = set(cache_diario.get("fallidos", set()))
        else:
            diario_data = {}
            diario_fallidos = set()

        def _sin_1d(tk: str) -> bool:
            return "1D" not in (diario_data.get(tk) or {})

        # Un activo que llegó con 1W pero sin 1D (fallo parcial de Yahoo) también cuenta como faltante:
        # sin 1D no hay niveles de ayer/semana/mes ni análisis en 1D.
        faltantes_diario = tuple(
            sorted(t for t in requeridos if _sin_1d(t) and t not in diario_fallidos)
        )
        if faltantes_diario:
            pedir = faltantes_diario
            for _intento in range(2):  # el 2º intento solo con los que siguen sin 1D (otra clave de caché)
                nuevos_diario, _ = cargar_diario_semanal_cacheado(
                    tickers_tuple=pedir,
                    bloque_diario=bloque_diario,
                    nonce_manual=nonce_manual,
                )
                if isinstance(nuevos_diario, dict):
                    for tk_n, marcos_n in nuevos_diario.items():
                        if marcos_n:
                            diario_data[tk_n] = {**(diario_data.get(tk_n) or {}), **marcos_n}
                pedir = tuple(t for t in pedir if _sin_1d(t))
                # Si no faltaba ninguno o faltan todos (la misma petición daría el mismo resultado en caché).
                if not pedir or pedir == faltantes_diario:
                    break
            for tk_f in faltantes_diario:
                if _sin_1d(tk_f):
                    diario_fallidos.add(tk_f)
            st.session_state["_mtf_diario_cache"] = {
                "meta": meta_diario,
                "data": diario_data,
                "fallidos": diario_fallidos,
            }

        datos_mtf: dict[str, dict[str, pd.DataFrame]] = {}
        for tk in requeridos:
            combinado: dict[str, pd.DataFrame] = {}
            if tk in intra_data and isinstance(intra_data[tk], dict):
                combinado.update(intra_data[tk])
            if tk in diario_data and isinstance(diario_data[tk], dict):
                combinado.update(diario_data[tk])
            if combinado:
                datos_mtf[tk] = combinado

        marco_activo = params["marco"]
        frescura = evaluar_frescura_datos(
            datos_mtf=datos_mtf,
            marco_activo=marco_activo,
            ahora_ny=ahora_ny,
            incluir_extendido=horario_extendido,
            buffer_seg=buffer_seg,
        )

        prox_cierre_ts = proximo_cierre_epoch(
            ahora_epoch, intervalo_seg=intervalo_seg, buffer_seg=buffer_seg
        )
        requiere_reintento = (
            auto_activo
            and not modo_replay
            and not descarga_fondo_pendiente
            and (frescura["datos_retrasados"] or not datos_mtf)
            and intento_sync < max_reintentos
        )
        if requiere_reintento:
            prox_reint_actual = st.session_state.get("_sync_proximo_reintento_ts")
            if prox_reint_actual is None or float(prox_reint_actual) <= ahora_epoch:
                candidato_reint = ahora_epoch + reintento_seg
                if candidato_reint < (prox_cierre_ts - 2.0):
                    st.session_state["_sync_proximo_reintento_ts"] = candidato_reint
                else:
                    st.session_state["_sync_proximo_reintento_ts"] = None
        else:
            st.session_state["_sync_proximo_reintento_ts"] = None

        # Velas idénticas a las que usó el motor (permite reutilizar su Cuadro ya evaluado)
        motor_datos_id = None
        c_i = st.session_state.get("_mtf_intradia_cache")
        c_d = st.session_state.get("_mtf_diario_cache")
        if (
            not descarga_fondo_pendiente
            and isinstance(c_i, dict)
            and isinstance(c_d, dict)
            and c_i.get("meta") == meta_intradia
            and c_i.get("motor_id")
            and c_i.get("motor_id") == c_d.get("motor_id")
        ):
            paq_ok = _paquete_motor(str(c_i["motor_id"]))
            if isinstance(paq_ok, dict) and sorted(paq_ok.get("tickers") or []) == sorted(requeridos):
                motor_datos_id = c_i["motor_id"]

        sync_meta = {
            "motor_datos_id": motor_datos_id,
            "ultima_vela_spy": frescura["etiqueta_ultima_vela"],
            "descargado_en_epoch": descargado_en_epoch,
            "slot_sync": slot_sync,
            "intervalo_seg": intervalo_seg,
            "buffer_seg": buffer_seg,
            "intento_sync": intento_sync,
            "max_reintentos": max_reintentos,
            "proximo_reintento_ts": st.session_state.get("_sync_proximo_reintento_ts"),
            "proximo_cierre_ts": prox_cierre_ts,
            "frescura": frescura,
            "solo_velas_cerradas": solo_velas_cerradas,
            "descarga_fondo_pendiente": descarga_fondo_pendiente,
        }
        return datos_mtf, sync_meta

    @classmethod
    def obtener_datos_mtf(cls, params: dict) -> tuple[dict, str]:
        datos_mtf, sync_meta = cls.obtener_datos_mtf_con_meta(params)
        return datos_mtf, str(sync_meta.get("ultima_vela_spy", "-"))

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
                tk, period="3mo", interval="1d", progress=False, auto_adjust=True
            )
            if isinstance(df_yf, pd.DataFrame) and not df_yf.empty:
                if isinstance(df_yf.columns, pd.MultiIndex):
                    df_yf.columns = df_yf.columns.get_level_values(0)
                cols_ok = {"Open", "High", "Low", "Close", "Volume"}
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
        # `estado_ui` permite evaluar fuera del hilo de Streamlit (p. ej. grabación en segundo plano)
        # usando una copia de los valores de la sesión en lugar de st.session_state.
        ss = st.session_state if estado_ui is None else estado_ui
        ponderacion_activa = bool(
            ss.get(
                "chk_ponderacion_score",
                params.get("ponderacion_personalizada_activa", False),
            )
        )
        peso_est = float(
            ss.get(
                "slider_peso_est", params.get("peso_estrategias", 0.50)
            )
        )
        peso_ind = float(
            ss.get(
                "slider_peso_ind", params.get("peso_indicadores", 0.30)
            )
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

        advisor = MultiTimeframeIntradayAdvisor(
            capital=params["capital"],
            riesgo_pct=params["riesgo_pct"],
            ratio_rr=params["ratio_rr"],
            exposicion_max_pct=params.get("exposicion_max_pct", 50.0),
            permitir_fraccionadas=params.get("permitir_fraccionadas", False),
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

        cuadro_ind, cuadro_est = advisor.generar_tableros(
            datos_mtf, params["tickers"], marco=params["marco"]
        )

        return advisor, cuadro_ind, cuadro_est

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
    ) -> dict[tuple[str, str], dict]:
        """
        Evalúa el motor Warren en el marco propio de cada posición abierta (y pares extra opcionales).
        Reutiliza filas de `cuadro_est_activo` cuando el ticker y marco coinciden; solo calcula
        bajo demanda marcos distintos o tickers fuera del radar actual.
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
                _, df_est_m = advisor.generar_tableros(datos_mtf_raw, tks_m, marco=m_p)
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