import re
import time
import numpy as np
import pandas as pd
import streamlit as st
from market_data import YFinanceMultiTimeframeHandler
from intraday_advisor import MultiTimeframeIntradayAdvisor


_REGEX_TICKER_VALIDO = re.compile(r"^[A-Z0-9^][A-Z0-9.\-^=]{0,11}$")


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


@st.cache_data(ttl=290, show_spinner="Descargando velas...")
def cargar_datos_cacheados(
    tickers_tuple: tuple[str, ...],
    periodo: str,
    bloque_5m: int,
    horario_extendido: bool,
):
    """bloque_5m cambia automáticamente cada 300 segundos para obligar a yfinance a descargar velas nuevas."""
    provider = YFinanceMultiTimeframeHandler()
    datos = provider.descargar_watchlist_mtf(
        list(tickers_tuple),
        periodo=periodo,
        incluir_extendido=horario_extendido,
    )
    return MarketDataService.recortar_sesion_regular_mtf(
        datos, incluir_extendido=horario_extendido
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
        cache_tks = st.session_state.get("_mtf_cache_por_ticker")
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
    def obtener_datos_mtf(cls, params: dict) -> tuple[dict, str]:
        tickers_sel = params["tickers"]
        auto_activo = params.get("auto_refresh", True)
        horario_extendido = bool(params.get("horario_extendido", False))

        prev_ext = st.session_state.get("_prev_horario_extendido", horario_extendido)
        forzar_por_toggle = bool(st.session_state.pop("_forzar_recarga_horario_ext", False))
        if horario_extendido != prev_ext or forzar_por_toggle:
            st.cache_data.clear()
            st.session_state.pop("_mtf_cache_por_ticker", None)
        st.session_state["_prev_horario_extendido"] = horario_extendido

        forzar_manual = bool(st.session_state.pop("_forzar_recarga_manual", False))
        if forzar_manual or params.get("forzar_recarga", False):
            params["forzar_recarga"] = False
            st.cache_data.clear()
            st.session_state.pop("_mtf_cache_por_ticker", None)

        bloque_5m = int(time.time() // 300) if auto_activo else 0
        tickers_tuple = tuple(
            sorted({str(t).strip().upper() for t in tickers_sel if str(t).strip()})
        )
        meta_actual = (str(params["periodo"]), bloque_5m, horario_extendido)
        cache_tks = st.session_state.get("_mtf_cache_por_ticker")
        if isinstance(cache_tks, dict) and cache_tks.get("meta") == meta_actual:
            cache_data = dict(cache_tks.get("data", {}))
            fallidos_prev = set(cache_tks.get("fallidos", set()))
        else:
            cache_data = {}
            fallidos_prev = set()

        requeridos = list(dict.fromkeys(list(tickers_tuple) + ["SPY"]))
        faltantes = tuple(
            sorted(t for t in requeridos if t not in cache_data and t not in fallidos_prev)
        )
        if faltantes:
            nuevos_datos = cargar_datos_cacheados(
                tickers_tuple=faltantes,
                periodo=params["periodo"],
                bloque_5m=bloque_5m,
                horario_extendido=horario_extendido,
            )
            if isinstance(nuevos_datos, dict):
                for tk_n, marcos_n in nuevos_datos.items():
                    if marcos_n:
                        cache_data[tk_n] = marcos_n
            for tk_f in faltantes:
                if tk_f not in cache_data or not cache_data[tk_f]:
                    fallidos_prev.add(tk_f)
            st.session_state["_mtf_cache_por_ticker"] = {
                "meta": meta_actual,
                "data": cache_data,
                "fallidos": fallidos_prev,
            }

        datos_mtf = {
            t: cache_data[t]
            for t in requeridos
            if t in cache_data and cache_data[t]
        }

        marco_activo = params["marco"]
        if (
            isinstance(datos_mtf, dict)
            and "SPY" in datos_mtf
            and marco_activo in datos_mtf["SPY"]
            and not datos_mtf["SPY"][marco_activo].empty
        ):
            idx_spy = datos_mtf["SPY"][marco_activo].index[-1]
            ultima_vela_spy = (
                idx_spy.strftime("%Y-%m-%d")
                if marco_activo in ("1D", "1W")
                else idx_spy.strftime("%H:%M NY")
            )
        else:
            ultima_vela_spy = "-"

        return datos_mtf, ultima_vela_spy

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
        )

        cuadro_ind, cuadro_est = advisor.generar_tableros(
            datos_mtf, params["tickers"], marco=params["marco"]
        )

        return advisor, cuadro_ind, cuadro_est