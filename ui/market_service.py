from datetime import datetime
import re
import time
import numpy as np
import pandas as pd
import streamlit as st
import config
from market_data import YFinanceMultiTimeframeHandler
from intraday_advisor import MultiTimeframeIntradayAdvisor
from sync_scheduler import (
    TZ_NY,
    calcular_slot_sincronizacion,
    evaluar_frescura_datos,
    proximo_cierre_epoch,
)


_REGEX_TICKER_VALIDO = re.compile(r"^[A-Z0-9^][A-Z0-9.\-^=]{0,11}$")
_TTL_DIARIO_DEFAULT = int(getattr(config, "TTL_HISTORICO_DIARIO_SEG", 1800))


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


@st.cache_data(ttl=300, show_spinner="Descargando velas intradía...")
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


@st.cache_data(ttl=290, show_spinner="Descargando velas...")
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
    def obtener_datos_mtf_con_meta(cls, params: dict) -> tuple[dict, dict]:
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
        requeridos = list(dict.fromkeys(list(tickers_tuple) + ["SPY"]))

        # Nivel 1: Caché intradía (5m -> 15m/1h/4h) alineado al slot de cierre
        meta_intradia = (
            str(params["periodo"]),
            slot_sync,
            horario_extendido,
            solo_velas_cerradas,
            intento_sync,
            nonce_manual,
        )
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

        faltantes_diario = tuple(
            sorted(
                t
                for t in requeridos
                if t not in diario_data and t not in diario_fallidos
            )
        )
        if faltantes_diario:
            nuevos_diario, _ = cargar_diario_semanal_cacheado(
                tickers_tuple=faltantes_diario,
                bloque_diario=bloque_diario,
                nonce_manual=nonce_manual,
            )
            if isinstance(nuevos_diario, dict):
                for tk_n, marcos_n in nuevos_diario.items():
                    if marcos_n:
                        diario_data[tk_n] = marcos_n
            for tk_f in faltantes_diario:
                if tk_f not in diario_data or not diario_data[tk_f]:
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

        sync_meta = {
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
    ) -> tuple[MultiTimeframeIntradayAdvisor, pd.DataFrame, pd.DataFrame]:
        ponderacion_activa = bool(
            st.session_state.get(
                "chk_ponderacion_score",
                params.get("ponderacion_personalizada_activa", False),
            )
        )
        peso_est = float(
            st.session_state.get(
                "slider_peso_est", params.get("peso_estrategias", 0.50)
            )
        )
        peso_ind = float(
            st.session_state.get(
                "slider_peso_ind", params.get("peso_indicadores", 0.30)
            )
        )
        peso_flujo = float(
            st.session_state.get("slider_peso_flujo", params.get("peso_flujo", 0.20))
        )

        busqueda_1d_activa = bool(
            st.session_state.get(
                "busqueda_direccional_1d_cb",
                params.get("busqueda_direccional_1d", False),
            )
        )
        modo_1d_sel = str(
            st.session_state.get(
                "modo_busqueda_1d_radio",
                params.get("modo_busqueda_1d", "Solo compras"),
            )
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
            espacio_solo_con_veredicto=params.get("espacio_solo_con_veredicto", False),
            deteccion_desaceleracion_activa=params.get(
                "deteccion_desaceleracion_activa", True
            ),
            sensibilidad_desaceleracion=params.get(
                "sensibilidad_desaceleracion", "Balanceada"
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