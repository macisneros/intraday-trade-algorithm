import time
import numpy as np
import pandas as pd
import streamlit as st
from market_data import YFinanceMultiTimeframeHandler
from intraday_advisor import MultiTimeframeIntradayAdvisor


@st.cache_data(ttl=290, show_spinner="Descargando velas...")
def cargar_datos_cacheados(
    tickers_tuple: tuple[str, ...],
    periodo: str,
    bloque_5m: int,
    horario_extendido: bool,
):
    """bloque_5m cambia automáticamente cada 300 segundos para obligar a yfinance a descargar velas nuevas."""
    provider = YFinanceMultiTimeframeHandler()
    return provider.descargar_watchlist_mtf(
        list(tickers_tuple),
        periodo=periodo,
        incluir_extendido=horario_extendido,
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
                        d = d.between_time("09:30", "15:59").copy()
                        if not d.empty:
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
        st.session_state["_prev_horario_extendido"] = horario_extendido

        if params.get("forzar_recarga", False):
            st.cache_data.clear()

        bloque_5m = int(time.time() // 300) if auto_activo else 0
        tickers_tuple = tuple(
            sorted({str(t).strip().upper() for t in tickers_sel if str(t).strip()})
        )

        datos_mtf = cargar_datos_cacheados(
            tickers_tuple=tickers_tuple,
            periodo=params["periodo"],
            bloque_5m=bloque_5m,
            horario_extendido=horario_extendido,
        )
        datos_mtf = cls.recortar_sesion_regular_mtf(
            datos_mtf, incluir_extendido=horario_extendido
        )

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
                tk, period="3mo", interval="1d", progress=False, auto_adjust=False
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
            umbral_veredicto=params["umbral_veredicto"],
            filtros_combustible_activos=params.get("filtros_combustible_activos", False),
            rvol_min_senal=params["rvol_min_senal"],
            rvol_min_ruptura=params["rvol_min_ruptura"],
            rango_orb_min_pct=params["rango_orb_min_pct"],
            exigir_alineacion_mtf=params["exigir_alineacion_mtf"],
            marcos_consenso_mtf=params.get("marcos_consenso_mtf", ["5m", "15m", "1h"]),
            consenso_mtf_estricto=params.get("consenso_mtf_estricto", True),
            ponderacion_personalizada_activa=ponderacion_activa,
            peso_estrategias=peso_est,
            peso_indicadores=peso_ind,
            peso_flujo=peso_flujo,
            modo_macro=params.get("modo_macro", "NORMAL"),
            sesgo_macro=params.get("sesgo_macro", "NEUTRAL"),
            bloquear_evento_macro=params.get("bloquear_evento_macro", False),
            ventana_macro_min=params.get("ventana_macro_min", 15),
            mult_evento_macro=params.get("mult_evento_macro", 0.65),
            eventos_macro=params.get("eventos_macro"),
            pausa_inmediata_noticia=params.get("pausa_inmediata_noticia", False),
            alcance_pausa_noticia=params.get("alcance_pausa_noticia", "Todos los activos"),
            tickers_pausa_noticia=params.get("tickers_pausa_noticia", ""),
            busqueda_direccional_1d=busqueda_1d_activa,
            modo_busqueda_1d=modo_1d_sel,
            metodo_sl=params.get("metodo_sl", "ATR + Piso %"),
            mult_atr_sl=params.get("mult_atr_sl", 1.50),
            piso_sl_pct=params.get("piso_sl_pct", 0.20),
            sl_pct_fijo=params.get("sl_pct_fijo", 0.50),
            lookback_estructura_sl=params.get("lookback_estructura_sl", 20),
            mult_rango_sl=params.get("mult_rango_sl", 1.00),
            delta_sl_pct=params.get("delta_sl_pct", 0.10),
        )

        cuadro_ind, cuadro_est = advisor.generar_tableros(
            datos_mtf, params["tickers"], marco=params["marco"]
        )

        if (
            not cuadro_est.empty
            and "Ticker" in cuadro_est.columns
            and "Veredicto" in cuadro_est.columns
        ):
            for idx, fila in cuadro_est.iterrows():
                ticker_act = fila["Ticker"]
                ver_actual = str(fila["Veredicto"]).strip().upper()
                df_1d = cls.obtener_df_1d(datos_mtf, ticker_act)

                senal_filtrada = fila["Veredicto"]
                if hasattr(advisor, "aplicar_filtro_1d_a_senal"):
                    senal_filtrada, _ = advisor.aplicar_filtro_1d_a_senal(
                        fila["Veredicto"], df_1d
                    )

                dir_1d_actual = advisor._direccion_clara_1d(df_1d)
                if busqueda_1d_activa:
                    if modo_1d_sel == "Solo compras":
                        if ver_actual in ("VENTA", "SHORT", "SELL") or (
                            ver_actual in ("COMPRA", "LONG", "BUY")
                            and dir_1d_actual != 1
                        ):
                            senal_filtrada = "NEUTRAL"
                    elif modo_1d_sel == "Solo ventas":
                        if ver_actual in ("COMPRA", "LONG", "BUY") or (
                            ver_actual in ("VENTA", "SHORT", "SELL")
                            and dir_1d_actual != -1
                        ):
                            senal_filtrada = "NEUTRAL"

                if str(senal_filtrada) != str(fila["Veredicto"]):
                    cuadro_est.at[idx, "Veredicto"] = senal_filtrada
                    if "Acciones" in cuadro_est.columns:
                        cuadro_est.at[idx, "Acciones"] = 0
                    if "SL" in cuadro_est.columns:
                        cuadro_est.at[idx, "SL"] = np.nan
                    if "TP" in cuadro_est.columns:
                        cuadro_est.at[idx, "TP"] = np.nan

        return advisor, cuadro_ind, cuadro_est