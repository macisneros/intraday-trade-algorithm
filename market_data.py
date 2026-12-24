from datetime import datetime
import time

import numpy as np
import pandas as pd
import yfinance as yf

from sync_scheduler import filtrar_velas_cerradas_intradia

_MARKET_DATA_REV = 2
# Si Yahoo no devuelve nada: pausa antes de repetir el lote y tope de la descarga uno a uno.
_PAUSA_REINTENTO_S = 2.0
_MAX_SEG_UNO_A_UNO = 15.0


class YFinanceMultiTimeframeHandler:
    """Descarga velas de 5m, 1d y 1wk desde yfinance y construye 15m, 1h, 4h, 1D y 1W."""

    MARCOS_INTRADIA = ("5m", "15m", "1h", "4h")

    def __init__(
        self,
        tickers: list[str] | None = None,
        period: str = "5d",
        incluir_extendido: bool = False,
        solo_velas_cerradas: bool = False,
    ):
        self.tickers = tickers or []
        self.period = period
        self.incluir_extendido = bool(incluir_extendido)
        self.solo_velas_cerradas = bool(solo_velas_cerradas)

    def obtener_datos_mtf(
        self,
        incluir_extendido: bool | None = None,
        solo_velas_cerradas: bool | None = None,
    ) -> dict[str, dict[str, pd.DataFrame]]:
        ext = (
            self.incluir_extendido
            if incluir_extendido is None
            else bool(incluir_extendido)
        )
        cerradas = (
            self.solo_velas_cerradas
            if solo_velas_cerradas is None
            else bool(solo_velas_cerradas)
        )
        return self.descargar_watchlist_mtf(
            self.tickers,
            periodo=self.period,
            incluir_extendido=ext,
            solo_velas_cerradas=cerradas,
        )

    @classmethod
    def recortar_sesion_regular(
        cls,
        datos_mtf: dict[str, dict[str, pd.DataFrame]],
        incluir_extendido: bool = False,
    ) -> dict[str, dict[str, pd.DataFrame]]:
        """Garantiza que al desactivar horario extendido solo queden velas de 09:30 a 15:59 NY."""
        if bool(incluir_extendido) or not isinstance(datos_mtf, dict):
            return datos_mtf

        limpio: dict[str, dict[str, pd.DataFrame]] = {}
        for ticker, marcos in datos_mtf.items():
            if not isinstance(marcos, dict):
                limpio[ticker] = marcos
                continue
            nuevos_marcos: dict[str, pd.DataFrame] = {}
            for tf, df in marcos.items():
                if (
                    tf in cls.MARCOS_INTRADIA
                    and isinstance(df, pd.DataFrame)
                    and not df.empty
                    and isinstance(df.index, pd.DatetimeIndex)
                ):
                    d = df.copy()
                    if d.index.tz is None:
                        d.index = d.index.tz_localize("UTC").tz_convert(
                            "America/New_York"
                        )
                    else:
                        d.index = d.index.tz_convert("America/New_York")
                    n_antes = len(d)
                    d = d.between_time("09:30", "15:59").copy()
                    if not d.empty and (len(d) != n_antes or "VWAP" not in d.columns or "SuperTrend" not in d.columns):
                        d["Fecha"] = d.index.date
                        ventana_rvol = 78 if tf == "5m" else 20
                        reiniciar_vwap = tf in ("5m", "15m", "1h")
                        d = cls._calcular_indicadores(
                            d,
                            ventana_rvol=ventana_rvol,
                            reiniciar_vwap_diario=reiniciar_vwap,
                        )
                    nuevos_marcos[tf] = d
                else:
                    nuevos_marcos[tf] = df
            limpio[ticker] = nuevos_marcos
        return limpio

    @staticmethod
    def _normalizar_tickers_req(
        watchlist: list[str],
        incluir_spy: bool = True,
    ) -> list[str]:
        base = [str(t).strip().upper() for t in (watchlist or []) if str(t).strip()]
        if incluir_spy:
            base.append("SPY")
        return list(dict.fromkeys(base))

    @classmethod
    def _descargar_lote_yf(
        cls,
        tickers_req: list[str],
        periodo: str,
        intervalo: str,
        usar_prepost: bool = False,
        usar_threads: bool = True,
    ) -> pd.DataFrame:
        if not tickers_req:
            return pd.DataFrame()
        kwargs = {
            "period": periodo,
            "interval": intervalo,
            "group_by": "ticker",
            "auto_adjust": True,
            "progress": False,
        }
        if intervalo in ("5m", "15m", "1h"):
            kwargs["prepost"] = bool(usar_prepost)

        if len(tickers_req) == 1:
            return cls._descargar_yf(tickers_req, kwargs)
        if usar_threads:
            for intento in range(2):
                if intento:
                    time.sleep(_PAUSA_REINTENTO_S)
                raw = cls._descargar_yf(tickers_req, kwargs)
                if not raw.empty:
                    return raw
        # Uno a uno y con un tope de tiempo: si Yahoo no responde, cada activo tarda unos 10 s en fallar.
        fin = time.monotonic() + _MAX_SEG_UNO_A_UNO
        partes = []
        for ticker in tickers_req:
            if time.monotonic() >= fin:
                break
            raw = cls._descargar_yf([ticker], kwargs)
            if not raw.empty:
                partes.append(raw if isinstance(raw.columns, pd.MultiIndex) else pd.concat({ticker: raw}, axis=1))
        return pd.concat(partes, axis=1, sort=True) if partes else pd.DataFrame()

    @staticmethod
    def _descargar_yf(tickers: list[str], kwargs: dict) -> pd.DataFrame:
        try:
            raw = yf.download(**{**kwargs, "tickers": tickers}, threads=len(tickers) > 1)
            if isinstance(raw, pd.DataFrame) and not raw.dropna(how="all").empty:
                return raw
        except Exception:
            pass
        return pd.DataFrame()

    def descargar_intradia_mtf(
        self,
        watchlist: list[str],
        periodo: str = "5d",
        incluir_extendido: bool = False,
        solo_velas_cerradas: bool = False,
        ahora_ny: datetime | pd.Timestamp | None = None,
        usar_threads: bool = True,
        incluir_spy: bool = True,
        cache_raw: dict | None = None,
    ) -> dict[str, dict[str, pd.DataFrame]]:
        """Descarga solo velas 5m y construye 5m, 15m, 1h y 4h con indicadores.

        `cache_raw` (opcional): diccionario donde guardar/reutilizar la descarga en bruto, una por horario
        (regular y extendido). Así, volver a un horario ya descargado (o cambiar «solo velas cerradas») no
        descarga otra vez. Quien lo pasa decide cuánto vale (p. ej. un dict nuevo por cada bloque de
        sincronización). Cada horario usa su propia descarga: el resultado es idéntico al de sin caché.
        """
        tickers_req = self._normalizar_tickers_req(watchlist, incluir_spy=incluir_spy)
        if not tickers_req:
            return {}

        datos_intradia: dict[str, dict[str, pd.DataFrame]] = {}
        periodo_norm = str(periodo or "5d").strip().lower()
        recortar_10d = periodo_norm == "10d"
        if recortar_10d:
            periodo_yf = "1mo"
        elif periodo_norm in ("5d", "1mo", "60d"):
            periodo_yf = periodo_norm
        else:
            periodo_yf = "5d"
        usar_prepost = bool(incluir_extendido)

        previa = cache_raw.get(usar_prepost) if isinstance(cache_raw, dict) else None
        if (
            isinstance(previa, dict)
            and previa.get("periodo") == periodo_yf
            and tuple(previa.get("tickers") or ()) == tuple(tickers_req)
            and isinstance(previa.get("raw"), pd.DataFrame)
            and not previa["raw"].empty
        ):
            raw_5m = previa["raw"]
        else:
            raw_5m = self._descargar_lote_yf(
                tickers_req=tickers_req,
                periodo=periodo_yf,
                intervalo="5m",
                usar_prepost=usar_prepost,
                usar_threads=usar_threads,
            )
            if isinstance(cache_raw, dict) and isinstance(raw_5m, pd.DataFrame) and not raw_5m.empty:
                cache_raw[usar_prepost] = {"periodo": periodo_yf, "tickers": tuple(tickers_req), "raw": raw_5m}

        min_velas = 15 if usar_prepost else 25
        for ticker in tickers_req:
            df_5m = self._preparar_intradia(
                self._obtener_df_con_respaldo(
                    raw_5m,
                    ticker,
                    len(tickers_req) == 1,
                    periodo_yf,
                    "5m",
                    usar_prepost,
                ),
                usar_prepost=usar_prepost,
            )
            if recortar_10d and not df_5m.empty:
                fechas_unicas = sorted(pd.Index(df_5m.index.date).unique())
                ultimas_10 = set(fechas_unicas[-10:])
                df_5m = df_5m[pd.Index(df_5m.index.date).isin(ultimas_10)].copy()

            if solo_velas_cerradas and not df_5m.empty:
                df_5m, _ = filtrar_velas_cerradas_intradia(
                    df_5m,
                    marco="5m",
                    ahora_ny=ahora_ny,
                    incluir_extendido=usar_prepost,
                )

            if df_5m.empty or len(df_5m) < min_velas:
                continue

            df_15m = self._remuestrear_intradia(df_5m, "15min")
            df_1h = self._remuestrear_intradia(df_5m, "60min")
            df_4h = self._remuestrear_4h(df_1h)

            if solo_velas_cerradas:
                # La vela de 15m/1h/4h en curso se arma con las 5m ya cerradas y cambia hasta cerrar:
                # se evalúa solo la última vela cerrada del marco (como el Replay), así el veredicto y
                # los avisos no cambian a mitad de vela.
                df_15m, _ = filtrar_velas_cerradas_intradia(
                    df_15m, marco="15m", ahora_ny=ahora_ny, incluir_extendido=usar_prepost
                )
                df_1h, _ = filtrar_velas_cerradas_intradia(
                    df_1h, marco="1h", ahora_ny=ahora_ny, incluir_extendido=usar_prepost
                )
                df_4h, _ = filtrar_velas_cerradas_intradia(
                    df_4h, marco="4h", ahora_ny=ahora_ny, incluir_extendido=usar_prepost
                )

            if not usar_prepost:
                df_5m = df_5m.between_time("09:30", "15:59").copy()
                df_15m = df_15m.between_time("09:30", "15:59").copy()
                df_1h = df_1h.between_time("09:30", "15:59").copy()
                df_4h = df_4h.between_time("09:30", "15:59").copy()

            marcos_ticker: dict[str, pd.DataFrame] = {}
            if not df_5m.empty:
                marcos_ticker["5m"] = self._calcular_indicadores(
                    df_5m, ventana_rvol=78, reiniciar_vwap_diario=True
                )
            if not df_15m.empty:
                marcos_ticker["15m"] = self._calcular_indicadores(
                    df_15m, ventana_rvol=20, reiniciar_vwap_diario=True
                )
            if not df_1h.empty:
                marcos_ticker["1h"] = self._calcular_indicadores(
                    df_1h, ventana_rvol=20, reiniciar_vwap_diario=True
                )
            if not df_4h.empty:
                marcos_ticker["4h"] = self._calcular_indicadores(
                    df_4h, ventana_rvol=20, reiniciar_vwap_diario=False
                )

            if marcos_ticker:
                datos_intradia[ticker] = marcos_ticker

        return datos_intradia

    def descargar_diario_semanal(
        self,
        watchlist: list[str],
        usar_threads: bool = True,
        incluir_spy: bool = True,
    ) -> dict[str, dict[str, pd.DataFrame]]:
        """Descarga solo velas 1D (2y) y 1W (5y) con indicadores para caché separado."""
        tickers_req = self._normalizar_tickers_req(watchlist, incluir_spy=incluir_spy)
        if not tickers_req:
            return {}

        raw_1d = self._descargar_lote_yf(
            tickers_req=tickers_req,
            periodo="2y",
            intervalo="1d",
            usar_prepost=False,
            usar_threads=usar_threads,
        )
        raw_1wk = self._descargar_lote_yf(
            tickers_req=tickers_req,
            periodo="5y",
            intervalo="1wk",
            usar_prepost=False,
            usar_threads=usar_threads,
        )

        datos_diario: dict[str, dict[str, pd.DataFrame]] = {}
        for ticker in tickers_req:
            df_1d_raw = self._preparar_diario_o_semanal(
                self._obtener_df_con_respaldo(
                    raw_1d,
                    ticker,
                    len(tickers_req) == 1,
                    "2y",
                    "1d",
                    False,
                ),
                es_semanal=False,
            )

            df_1wk_raw = self._preparar_diario_o_semanal(
                self._obtener_df_con_respaldo(
                    raw_1wk,
                    ticker,
                    len(tickers_req) == 1,
                    "5y",
                    "1wk",
                    False,
                ),
                es_semanal=True,
            )

            if df_1wk_raw.empty and not df_1d_raw.empty:
                df_1wk_raw = self._remuestrear_semanal_desde_diario(df_1d_raw)

            marcos_ticker: dict[str, pd.DataFrame] = {}
            if not df_1d_raw.empty:
                marcos_ticker["1D"] = self._calcular_indicadores(
                    df_1d_raw, ventana_rvol=20, reiniciar_vwap_diario=False
                )
            if not df_1wk_raw.empty:
                marcos_ticker["1W"] = self._calcular_indicadores(
                    df_1wk_raw, ventana_rvol=12, reiniciar_vwap_diario=False
                )

            if marcos_ticker:
                datos_diario[ticker] = marcos_ticker

        return datos_diario

    def descargar_watchlist_mtf(
        self,
        watchlist: list[str],
        periodo: str = "5d",
        incluir_extendido: bool = False,
        solo_velas_cerradas: bool = False,
        ahora_ny: datetime | pd.Timestamp | None = None,
        usar_threads: bool = True,
    ) -> dict[str, dict[str, pd.DataFrame]]:
        tickers_req = self._normalizar_tickers_req(watchlist, incluir_spy=True)
        datos_intradia = self.descargar_intradia_mtf(
            tickers_req,
            periodo=periodo,
            incluir_extendido=incluir_extendido,
            solo_velas_cerradas=solo_velas_cerradas,
            ahora_ny=ahora_ny,
            usar_threads=usar_threads,
            incluir_spy=False,
        )
        datos_diario = self.descargar_diario_semanal(
            tickers_req,
            usar_threads=usar_threads,
            incluir_spy=False,
        )

        datos_mtf: dict[str, dict[str, pd.DataFrame]] = {}
        for ticker in tickers_req:
            combinado: dict[str, pd.DataFrame] = {}
            combinado.update(datos_intradia.get(ticker, {}))
            combinado.update(datos_diario.get(ticker, {}))
            if combinado:
                datos_mtf[ticker] = combinado
        return datos_mtf

    @classmethod
    def _obtener_df_con_respaldo(
        cls,
        raw: pd.DataFrame,
        ticker: str,
        unico: bool,
        periodo: str,
        intervalo: str,
        usar_prepost: bool,
    ) -> pd.DataFrame:
        df = cls._extraer_df_ticker(raw, ticker, unico)
        # Con varios activos, `_descargar_lote_yf` ya los pidió uno a uno.
        if df.empty and unico:
            try:
                kwargs = {
                    "period": periodo,
                    "interval": intervalo,
                    "auto_adjust": True,
                }
                if intervalo in ("5m", "15m", "1h"):
                    kwargs["prepost"] = bool(usar_prepost)
                df = yf.Ticker(ticker).history(**kwargs)
            except Exception:
                df = pd.DataFrame()
        return df if df is not None else pd.DataFrame()

    @staticmethod
    def _extraer_df_ticker(
        raw: pd.DataFrame, ticker: str, unico: bool
    ) -> pd.DataFrame:
        if raw is None or raw.empty:
            return pd.DataFrame()
        if not isinstance(raw.columns, pd.MultiIndex):
            return raw.copy() if unico else pd.DataFrame()

        lvl0 = raw.columns.get_level_values(0)
        lvl1 = raw.columns.get_level_values(1)

        if ticker in lvl0:
            return raw[ticker].copy()
        if ticker in lvl1:
            return raw.xs(ticker, axis=1, level=1).copy()
        return pd.DataFrame()

    @staticmethod
    def _preparar_intradia(
        df: pd.DataFrame, usar_prepost: bool = False
    ) -> pd.DataFrame:
        cols_req = ["Open", "High", "Low", "Close", "Volume"]
        if df is None or df.empty or not all(c in df.columns for c in cols_req):
            return pd.DataFrame()
        out = df[cols_req].dropna().copy()
        if out.empty:
            return pd.DataFrame()
        idx = pd.to_datetime(out.index)
        if idx.tz is None:
            out.index = idx.tz_localize("UTC").tz_convert("America/New_York")
        else:
            out.index = idx.tz_convert("America/New_York")

        out = out[~out.index.duplicated(keep="last")].sort_index()

        if bool(usar_prepost):
            out = out.between_time("04:00", "20:00").copy()
        else:
            out = out.between_time("09:30", "15:59").copy()
        return out

    @staticmethod
    def _preparar_diario_o_semanal(
        df: pd.DataFrame, es_semanal: bool = False
    ) -> pd.DataFrame:
        cols_req = ["Open", "High", "Low", "Close", "Volume"]
        if df is None or df.empty or not all(c in df.columns for c in cols_req):
            return pd.DataFrame()
        out = df[cols_req].dropna(subset=["Open", "High", "Low", "Close"]).copy()
        if out.empty:
            return pd.DataFrame()
        out["Volume"] = out["Volume"].fillna(0.0)
        idx = pd.to_datetime(out.index)
        if idx.tz is None:
            out.index = idx.tz_localize("America/New_York")
        else:
            out.index = idx.tz_convert("America/New_York")
        out = out[~out.index.duplicated(keep="last")].sort_index()
        return out

    @staticmethod
    def _remuestrear_intradia(df: pd.DataFrame, regla: str) -> pd.DataFrame:
        if df.empty:
            return pd.DataFrame()
        agg = {
            "Open": "first",
            "High": "max",
            "Low": "min",
            "Close": "last",
            "Volume": "sum",
        }
        res = df.resample(regla, origin="start_day", offset="30min").agg(agg)
        return res.dropna(subset=["Open", "High", "Low", "Close"])

    @staticmethod
    def _remuestrear_4h(df_1h: pd.DataFrame) -> pd.DataFrame:
        if df_1h is None or df_1h.empty:
            return pd.DataFrame()
        agg = {
            "Open": "first",
            "High": "max",
            "Low": "min",
            "Close": "last",
            "Volume": "sum",
        }
        # Alinea bloques de 4h con la apertura regular de NY (09:30 y 13:30). Se agrupa con la hora de reloj de NY:
        # con la zona puesta, pandas cuenta bloques de 4h exactas desde el primer día y, tras un cambio de hora,
        # quedaban en 08:30 y 12:30 (la primera se perdía al recortar a la sesión regular).
        zona = df_1h.index.tz
        reloj = df_1h.tz_localize(None) if zona is not None else df_1h
        res = reloj.resample("4h", origin="start_day", offset="9h30min").agg(agg)
        res = res.dropna(subset=["Open", "High", "Low", "Close"])
        return res.tz_localize(zona) if zona is not None else res

    @staticmethod
    def _remuestrear_semanal_desde_diario(df_1d: pd.DataFrame) -> pd.DataFrame:
        if df_1d is None or df_1d.empty:
            return pd.DataFrame()
        agg = {
            "Open": "first",
            "High": "max",
            "Low": "min",
            "Close": "last",
            "Volume": "sum",
        }
        res = df_1d.resample("W-FRI").agg(agg)
        return res.dropna(subset=["Open", "High", "Low", "Close"])

    @staticmethod
    def _calcular_indicadores(
        df: pd.DataFrame,
        ventana_rvol: int = 20,
        reiniciar_vwap_diario: bool = True,
    ) -> pd.DataFrame:
        d = df.copy()
        d["Fecha"] = d.index.date

        tp = (d["High"] + d["Low"] + d["Close"]) / 3.0
        pv = tp * d["Volume"]
        pv2 = (tp ** 2) * d["Volume"]
        if reiniciar_vwap_diario:
            cum_pv = pv.groupby(d["Fecha"]).cumsum()
            cum_pv2 = pv2.groupby(d["Fecha"]).cumsum()
            cum_vol = d["Volume"].groupby(d["Fecha"]).cumsum().replace(0, np.nan)
            d["VWAP"] = (cum_pv / cum_vol).fillna(d["Close"])
            var_vwap = ((cum_pv2 / cum_vol) - (d["VWAP"] ** 2)).clip(lower=0.0)
            d["VWAP_Std"] = np.sqrt(var_vwap).fillna(0.0)
        else:
            vol_roll = (
                d["Volume"].rolling(20, min_periods=1).sum().replace(0, np.nan)
            )
            pv_roll = pv.rolling(20, min_periods=1).sum()
            pv2_roll = pv2.rolling(20, min_periods=1).sum()
            d["VWAP"] = (pv_roll / vol_roll).fillna(d["Close"])
            var_vwap = ((pv2_roll / vol_roll) - (d["VWAP"] ** 2)).clip(lower=0.0)
            d["VWAP_Std"] = np.sqrt(var_vwap).fillna(0.0)

        d["VWAP_Upper_2"] = d["VWAP"] + 2.0 * d["VWAP_Std"]
        d["VWAP_Lower_2"] = d["VWAP"] - 2.0 * d["VWAP_Std"]

        d["EMA_9"] = d["Close"].ewm(span=9, adjust=False).mean()
        d["EMA_21"] = d["Close"].ewm(span=21, adjust=False).mean()

        prev_close = d["Close"].shift(1)
        tr = pd.concat(
            [
                d["High"] - d["Low"],
                (d["High"] - prev_close).abs(),
                (d["Low"] - prev_close).abs(),
            ],
            axis=1,
        ).max(axis=1)
        atr_serie = (
            tr.ewm(alpha=1 / 14, min_periods=1, adjust=False)
            .mean()
            .bfill()
            .ffill()
        )
        d["ATR_14"] = atr_serie
        d["ATR"] = atr_serie
        atr_ext_safe = atr_serie.replace(0, np.nan)
        d["Ext_VWAP_ATR"] = ((d["Close"] - d["VWAP"]) / atr_ext_safe).fillna(0.0)
        vwap_std_safe = d["VWAP_Std"].replace(0, np.nan)
        d["Ext_VWAP_Sigma"] = ((d["Close"] - d["VWAP"]) / vwap_std_safe).fillna(0.0)

        delta = d["Close"].diff()
        gain = delta.clip(lower=0.0).ewm(alpha=1 / 14, adjust=False).mean()
        loss = (-delta.clip(upper=0.0)).ewm(alpha=1 / 14, adjust=False).mean()
        rs = gain / loss.replace(0.0, np.nan)
        rsi_vals = np.where(
            (loss == 0.0) & (gain > 0.0),
            100.0,
            np.where(
                (loss == 0.0) & (gain == 0.0),
                50.0,
                100.0 - (100.0 / (1.0 + rs)),
            ),
        )
        d["RSI_14"] = pd.Series(rsi_vals, index=d.index).fillna(50.0)

        sma20 = d["Close"].rolling(20, min_periods=5).mean()
        std20 = d["Close"].rolling(20, min_periods=5).std().replace(0, np.nan)
        bb_upper = sma20 + 2 * std20
        bb_lower = sma20 - 2 * std20
        d["BB_PctB"] = ((d["Close"] - bb_lower) / (bb_upper - bb_lower)).fillna(0.5)

        kc_mid = d["Close"].ewm(span=20, adjust=False).mean()
        kc_upper = kc_mid + 1.5 * d["ATR_14"]
        kc_lower = kc_mid - 1.5 * d["ATR_14"]
        d["Squeeze_On"] = (bb_lower > kc_lower) & (bb_upper < kc_upper)

        highest_20 = d["High"].rolling(20, min_periods=5).max()
        lowest_20 = d["Low"].rolling(20, min_periods=5).min()
        donchian_mid = (highest_20 + lowest_20) / 2.0
        d["Squeeze_Mom"] = (d["Close"] - (donchian_mid + kc_mid) / 2.0).fillna(0.0)

        up_move = d["High"].diff()
        down_move = -d["Low"].diff()
        plus_dm = np.where((up_move > down_move) & (up_move > 0), up_move, 0.0)
        minus_dm = np.where((down_move > up_move) & (down_move > 0), down_move, 0.0)
        atr_safe = d["ATR_14"].replace(0, np.nan)
        d["Plus_DI"] = (
            100
            * pd.Series(plus_dm, index=d.index)
            .ewm(alpha=1 / 14, adjust=False)
            .mean()
            / atr_safe
        ).fillna(0.0)
        d["Minus_DI"] = (
            100
            * pd.Series(minus_dm, index=d.index)
            .ewm(alpha=1 / 14, adjust=False)
            .mean()
            / atr_safe
        ).fillna(0.0)
        dx = (
            100
            * (d["Plus_DI"] - d["Minus_DI"]).abs()
            / (d["Plus_DI"] + d["Minus_DI"]).replace(0, np.nan)
        ).fillna(0.0)
        d["ADX_14"] = dx.ewm(alpha=1 / 14, adjust=False).mean().fillna(20.0)

        # Régimen de mercado: Choppiness Index (14) y Kaufman Efficiency Ratio (10)
        tr_sum14 = tr.rolling(14, min_periods=5).sum()
        high_14 = d["High"].rolling(14, min_periods=5).max()
        low_14 = d["Low"].rolling(14, min_periods=5).min()
        rango_14 = (high_14 - low_14).replace(0, np.nan)
        ratio_chop = (tr_sum14 / rango_14).replace([np.inf, -np.inf], np.nan)
        ratio_chop = ratio_chop.where(ratio_chop > 0, np.nan)
        d["CHOP_14"] = (
            (100.0 * np.log10(ratio_chop) / np.log10(14.0))
            .clip(lower=0.0, upper=100.0)
            .fillna(50.0)
        )

        cambio_neto_10 = (d["Close"] - d["Close"].shift(10)).abs()
        volatilidad_10 = d["Close"].diff().abs().rolling(10, min_periods=5).sum().replace(0, np.nan)
        d["ER_10"] = (cambio_neto_10 / volatilidad_10).clip(lower=0.0, upper=1.0).fillna(0.5)

        hl_range = (d["High"] - d["Low"]).replace(0, np.nan)
        mfm = ((d["Close"] - d["Low"]) - (d["High"] - d["Close"])) / hl_range
        mfv = mfm.fillna(0.0) * d["Volume"]
        vol_sum20 = d["Volume"].rolling(20, min_periods=5).sum().replace(0, np.nan)
        d["CMF_20"] = (mfv.rolling(20, min_periods=5).sum() / vol_sum20).fillna(0.0)

        vol_prom_roll = (
            d["Volume"]
            .shift(1)
            .rolling(ventana_rvol, min_periods=3)
            .mean()
            .fillna(
                d["Volume"].rolling(ventana_rvol, min_periods=1).mean()
            )
            .replace(0, np.nan)
        )
        if (
            reiniciar_vwap_diario
            and isinstance(d.index, pd.DatetimeIndex)
            and d["Fecha"].nunique() >= 2
        ):
            # Time-of-Day RVOL: compara cada vela con la misma franja HH:MM de sesiones previas
            # Clave numérica HH*60+MM (equivale a la franja "HH:MM") y cálculo vectorizado por grupo
            franja_min = np.asarray(d.index.hour * 60 + d.index.minute)
            vol_pos = pd.Series(d["Volume"].to_numpy(dtype=float), index=pd.RangeIndex(len(d)))
            vol_prev_franja = vol_pos.groupby(franja_min).shift(1)
            prom_pos = (
                vol_prev_franja.groupby(franja_min)
                .rolling(20, min_periods=2)
                .mean()
                .reset_index(level=0, drop=True)
                .sort_index()
            )
            vol_prom_tod = pd.Series(prom_pos.to_numpy(), index=d.index).replace(0, np.nan)
            vol_prom = vol_prom_tod.fillna(vol_prom_roll)
        else:
            vol_prom = vol_prom_roll
        d["RVOL"] = (d["Volume"] / vol_prom).fillna(1.0)

        hl2 = (d["High"] + d["Low"]) / 2.0
        atr10 = tr.ewm(alpha=1 / 10, adjust=False).mean().bfill()
        upper_band = hl2 + 3.0 * atr10
        lower_band = hl2 - 3.0 * atr10

        st = np.zeros(len(d))
        st_dir = np.ones(len(d), dtype=int)
        close_vals = d["Close"].to_numpy(copy=True)
        ub_vals = upper_band.to_numpy(copy=True)
        lb_vals = lower_band.to_numpy(copy=True)

        if len(d) > 0:
            st[0] = lb_vals[0]
            for i in range(1, len(d)):
                if lb_vals[i] < lb_vals[i - 1] and close_vals[i - 1] >= lb_vals[i - 1]:
                    lb_vals[i] = lb_vals[i - 1]
                if ub_vals[i] > ub_vals[i - 1] and close_vals[i - 1] <= ub_vals[i - 1]:
                    ub_vals[i] = ub_vals[i - 1]

                if st_dir[i - 1] == 1:
                    st_dir[i] = -1 if close_vals[i] < lb_vals[i] else 1
                else:
                    st_dir[i] = 1 if close_vals[i] > ub_vals[i] else -1

                st[i] = lb_vals[i] if st_dir[i] == 1 else ub_vals[i]

        d["SuperTrend"] = st
        d["SuperTrend_Dir"] = st_dir

        return d