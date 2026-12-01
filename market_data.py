import numpy as np
import pandas as pd
import yfinance as yf


class YFinanceMultiTimeframeHandler:
    """Descarga velas de 5m desde yfinance, remuestrea a 15m/1h y calcula indicadores MTF."""

    def __init__(
        self,
        tickers: list[str] | None = None,
        period: str = "5d",
        incluir_extendido: bool = False,
    ):
        self.tickers = tickers or []
        self.period = period
        self.incluir_extendido = incluir_extendido

    def obtener_datos_mtf(
        self, incluir_extendido: bool | None = None
    ) -> dict[str, dict[str, pd.DataFrame]]:
        ext = self.incluir_extendido if incluir_extendido is None else incluir_extendido
        return self.descargar_watchlist_mtf(
            self.tickers,
            periodo=self.period,
            incluir_extendido=ext,
        )

    def descargar_watchlist_mtf(
        self,
        watchlist: list[str],
        periodo: str = "5d",
        incluir_extendido: bool = False,
    ) -> dict[str, dict[str, pd.DataFrame]]:
        tickers_req = list(dict.fromkeys(watchlist + ["SPY"]))
        datos_mtf: dict[str, dict[str, pd.DataFrame]] = {}

        # Normalizamos periodos a valores estándar soportados por yfinance 5m
        periodo_yf = periodo if periodo in ("5d", "1mo", "60d") else "5d"
        usar_prepost = bool(incluir_extendido)

        raw = pd.DataFrame()
        try:
            raw = yf.download(
                tickers=tickers_req,
                period=periodo_yf,
                interval="5m",
                group_by="ticker",
                auto_adjust=True,
                prepost=usar_prepost,
                progress=False,
                threads=False,
            )
        except Exception:
            raw = pd.DataFrame()

        for ticker in tickers_req:
            df_5m = self._extraer_df_ticker(raw, ticker, len(tickers_req) == 1)

            # Respaldo individual si la descarga en lote falló para este ticker
            if df_5m.empty:
                try:
                    df_5m = yf.Ticker(ticker).history(
                        period=periodo_yf,
                        interval="5m",
                        auto_adjust=True,
                        prepost=usar_prepost,
                    )
                except Exception:
                    continue

            if df_5m is None or df_5m.empty:
                continue

            cols_req = ["Open", "High", "Low", "Close", "Volume"]
            if not all(c in df_5m.columns for c in cols_req):
                continue

            df_5m = df_5m[cols_req].dropna().copy()
            if df_5m.empty:
                continue

            if df_5m.index.tz is None:
                df_5m.index = df_5m.index.tz_localize("UTC").tz_convert("America/New_York")
            else:
                df_5m.index = df_5m.index.tz_convert("America/New_York")

            if usar_prepost:
                df_5m = df_5m.between_time("04:00", "20:00").copy()
            else:
                df_5m = df_5m.between_time("09:30", "15:59").copy()

            min_velas = 15 if usar_prepost else 25
            if len(df_5m) < min_velas:
                continue

            df_15m = self._remuestrear(df_5m, "15min")
            df_1h = self._remuestrear(df_5m, "60min")

            datos_mtf[ticker] = {
                "5m": self._calcular_indicadores(df_5m, ventana_rvol=78),
                "15m": self._calcular_indicadores(df_15m, ventana_rvol=20),
                "1h": self._calcular_indicadores(df_1h, ventana_rvol=20),
            }

        return datos_mtf

    @staticmethod
    def _extraer_df_ticker(raw: pd.DataFrame, ticker: str, unico: bool) -> pd.DataFrame:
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
    def _remuestrear(df: pd.DataFrame, regla: str) -> pd.DataFrame:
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
    def _calcular_indicadores(df: pd.DataFrame, ventana_rvol: int = 20) -> pd.DataFrame:
        d = df.copy()
        d["Fecha"] = d.index.date

        # VWAP Intradía reiniciado por sesión
        tp = (d["High"] + d["Low"] + d["Close"]) / 3.0
        pv = tp * d["Volume"]
        cum_pv = pv.groupby(d["Fecha"]).cumsum()
        cum_vol = d["Volume"].groupby(d["Fecha"]).cumsum().replace(0, np.nan)
        d["VWAP"] = (cum_pv / cum_vol).fillna(d["Close"])

        # EMAs rápidas
        d["EMA_9"] = d["Close"].ewm(span=9, adjust=False).mean()
        d["EMA_21"] = d["Close"].ewm(span=21, adjust=False).mean()

        # ATR (14)
        prev_close = d["Close"].shift(1)
        tr = pd.concat(
            [
                d["High"] - d["Low"],
                (d["High"] - prev_close).abs(),
                (d["Low"] - prev_close).abs(),
            ],
            axis=1,
        ).max(axis=1)
        d["ATR_14"] = tr.ewm(alpha=1 / 14, adjust=False).mean()

        # RSI (14)
        delta = d["Close"].diff()
        gain = delta.clip(lower=0).ewm(alpha=1 / 14, adjust=False).mean()
        loss = (-delta.clip(upper=0)).ewm(alpha=1 / 14, adjust=False).mean().replace(0, np.nan)
        rs = gain / loss
        d["RSI_14"] = (100 - (100 / (1 + rs))).fillna(50.0)

        # Bollinger Bands %B (20, 2)
        sma20 = d["Close"].rolling(20, min_periods=5).mean()
        std20 = d["Close"].rolling(20, min_periods=5).std().replace(0, np.nan)
        bb_upper = sma20 + 2 * std20
        bb_lower = sma20 - 2 * std20
        d["BB_PctB"] = ((d["Close"] - bb_lower) / (bb_upper - bb_lower)).fillna(0.5)

        # Keltner Channels & TTM Squeeze
        kc_mid = d["Close"].ewm(span=20, adjust=False).mean()
        kc_upper = kc_mid + 1.5 * d["ATR_14"]
        kc_lower = kc_mid - 1.5 * d["ATR_14"]
        d["Squeeze_On"] = (bb_lower > kc_lower) & (bb_upper < kc_upper)

        highest_20 = d["High"].rolling(20, min_periods=5).max()
        lowest_20 = d["Low"].rolling(20, min_periods=5).min()
        donchian_mid = (highest_20 + lowest_20) / 2.0
        d["Squeeze_Mom"] = (d["Close"] - (donchian_mid + kc_mid) / 2.0).fillna(0.0)

        # ADX (14) y DI+/DI-
        up_move = d["High"].diff()
        down_move = -d["Low"].diff()
        plus_dm = np.where((up_move > down_move) & (up_move > 0), up_move, 0.0)
        minus_dm = np.where((down_move > up_move) & (down_move > 0), down_move, 0.0)
        atr_safe = d["ATR_14"].replace(0, np.nan)
        d["Plus_DI"] = (100 * pd.Series(plus_dm, index=d.index).ewm(alpha=1 / 14, adjust=False).mean() / atr_safe).fillna(0.0)
        d["Minus_DI"] = (100 * pd.Series(minus_dm, index=d.index).ewm(alpha=1 / 14, adjust=False).mean() / atr_safe).fillna(0.0)
        dx = (100 * (d["Plus_DI"] - d["Minus_DI"]).abs() / (d["Plus_DI"] + d["Minus_DI"]).replace(0, np.nan)).fillna(0.0)
        d["ADX_14"] = dx.ewm(alpha=1 / 14, adjust=False).mean()

        # Chaikin Money Flow (CMF 20)
        hl_range = (d["High"] - d["Low"]).replace(0, np.nan)
        mfm = ((d["Close"] - d["Low"]) - (d["High"] - d["Close"])) / hl_range
        mfv = mfm.fillna(0.0) * d["Volume"]
        vol_sum20 = d["Volume"].rolling(20, min_periods=5).sum().replace(0, np.nan)
        d["CMF_20"] = (mfv.rolling(20, min_periods=5).sum() / vol_sum20).fillna(0.0)

        # RVOL
        vol_prom = d["Volume"].rolling(ventana_rvol, min_periods=5).mean().replace(0, np.nan)
        d["RVOL"] = (d["Volume"] / vol_prom).fillna(1.0)

        # SuperTrend (10, 3.0)
        hl2 = (d["High"] + d["Low"]) / 2.0
        atr10 = tr.ewm(alpha=1 / 10, adjust=False).mean()
        upper_band = hl2 + 3.0 * atr10
        lower_band = hl2 - 3.0 * atr10

        st = np.zeros(len(d))
        st_dir = np.ones(len(d), dtype=int)
        close_vals = d["Close"].to_numpy(copy=True)
        ub_vals = upper_band.to_numpy(copy=True)
        lb_vals = lower_band.to_numpy(copy=True)

        st[0] = lb_vals[0]
        for i in range(1, len(d)):
            if close_vals[i] > ub_vals[i - 1]:
                st_dir[i] = 1
            elif close_vals[i] < lb_vals[i - 1]:
                st_dir[i] = -1
            else:
                st_dir[i] = st_dir[i - 1]
                if st_dir[i] == 1 and lb_vals[i] < lb_vals[i - 1]:
                    lb_vals[i] = lb_vals[i - 1]
                if st_dir[i] == -1 and ub_vals[i] > ub_vals[i - 1]:
                    ub_vals[i] = ub_vals[i - 1]
            st[i] = lb_vals[i] if st_dir[i] == 1 else ub_vals[i]

        d["SuperTrend"] = st
        d["SuperTrend_Dir"] = st_dir

        return d