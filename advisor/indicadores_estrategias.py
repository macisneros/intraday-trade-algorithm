import numpy as np
import pandas as pd


class IndicadoresEstrategiasMixin:
    """Calcula indicadores técnicos y evalúa estrategias e indicadores por marco."""

    @staticmethod
    def _etiqueta_estrategia(voto: int) -> str:
        return "LONG" if voto > 0 else ("SHORT" if voto < 0 else "NEUTRAL")

    @staticmethod
    def _etiqueta_indicador(voto: int) -> str:
        return "ALCISTA" if voto > 0 else ("BAJISTA" if voto < 0 else "NEUTRAL")

    @staticmethod
    def _asegurar_indicadores(df: pd.DataFrame) -> pd.DataFrame:
        data = df.copy()
        close = data["Close"].astype(float)
        high = data["High"].astype(float)
        low = data["Low"].astype(float)
        vol = data["Volume"].astype(float)

        if "EMA_9" not in data.columns or data["EMA_9"].isna().all():
            data["EMA_9"] = close.ewm(span=9, adjust=False).mean()
        if "EMA_21" not in data.columns or data["EMA_21"].isna().all():
            data["EMA_21"] = close.ewm(span=21, adjust=False).mean()

        if "VWAP" not in data.columns or data["VWAP"].isna().all():
            tp = (high + low + close) / 3.0
            fechas = data["Fecha"] if "Fecha" in data.columns else data.index.date
            pv = (tp * vol).groupby(fechas).cumsum()
            vv = vol.groupby(fechas).cumsum().replace(0, np.nan)
            data["VWAP"] = (pv / vv).fillna(close)

        if "RSI" not in data.columns or data["RSI"].isna().all():
            if "RSI_14" in data.columns and not data["RSI_14"].isna().all():
                data["RSI"] = data["RSI_14"].astype(float)
            else:
                delta = close.diff()
                gain = (
                    delta.clip(lower=0.0)
                    .ewm(alpha=1 / 14, min_periods=3, adjust=False)
                    .mean()
                )
                loss = (
                    (-delta.clip(upper=0.0))
                    .ewm(alpha=1 / 14, min_periods=3, adjust=False)
                    .mean()
                )
                rs = gain / loss.replace(0, np.nan)
                data["RSI"] = (100.0 - (100.0 / (1.0 + rs))).fillna(50.0)

        prev_close = close.shift(1)
        tr = pd.concat(
            [(high - low), (high - prev_close).abs(), (low - prev_close).abs()],
            axis=1,
        ).max(axis=1)
        atr14 = tr.ewm(alpha=1 / 14, min_periods=2, adjust=False).mean().bfill()
        if "ATR" not in data.columns or data["ATR"].isna().all():
            if "ATR_14" in data.columns and not data["ATR_14"].isna().all():
                data["ATR"] = data["ATR_14"].astype(float)
            else:
                data["ATR"] = atr14
        if "ATR_14" not in data.columns or data["ATR_14"].isna().all():
            data["ATR_14"] = data["ATR"].astype(float)

        if "ADX" not in data.columns or data["ADX"].isna().all():
            if "ADX_14" in data.columns and not data["ADX_14"].isna().all():
                data["ADX"] = data["ADX_14"].astype(float)
            else:
                up_move = high.diff()
                down_move = -low.diff()
                plus_dm = np.where((up_move > down_move) & (up_move > 0), up_move, 0.0)
                minus_dm = np.where(
                    (down_move > up_move) & (down_move > 0), down_move, 0.0
                )
                plus_di = (
                    100.0
                    * pd.Series(plus_dm, index=data.index)
                    .ewm(alpha=1 / 14, adjust=False)
                    .mean()
                    / atr14.replace(0, np.nan)
                )
                minus_di = (
                    100.0
                    * pd.Series(minus_dm, index=data.index)
                    .ewm(alpha=1 / 14, adjust=False)
                    .mean()
                    / atr14.replace(0, np.nan)
                )
                dx = (
                    100.0
                    * (plus_di - minus_di).abs()
                    / (plus_di + minus_di).replace(0, np.nan)
                ).fillna(0.0)
                data["ADX"] = dx.ewm(alpha=1 / 14, adjust=False).mean().fillna(20.0)

        if "CMF" not in data.columns or data["CMF"].isna().all():
            if "CMF_20" in data.columns and not data["CMF_20"].isna().all():
                data["CMF"] = data["CMF_20"].astype(float)
            else:
                rango = (high - low).replace(0, np.nan)
                mf_mult = ((close - low) - (high - close)) / rango
                mf_vol = mf_mult.fillna(0.0) * vol
                data["CMF"] = (
                    mf_vol.rolling(20, min_periods=2).sum()
                    / vol.rolling(20, min_periods=2).sum().replace(0, np.nan)
                ).fillna(0.0)

        sma20 = close.rolling(20, min_periods=3).mean()
        std20 = close.rolling(20, min_periods=3).std().fillna(0.0)
        bb_u = sma20 + 2.0 * std20
        bb_l = sma20 - 2.0 * std20
        if "BB_PctB" not in data.columns or data["BB_PctB"].isna().all():
            data["BB_PctB"] = (
                (close - bb_l) / (bb_u - bb_l).replace(0, np.nan)
            ).fillna(0.5)
        data["BB_Width"] = ((bb_u - bb_l) / sma20.replace(0, np.nan)).fillna(0.0)

        if "Squeeze_Mom" not in data.columns or data["Squeeze_Mom"].isna().all():
            kc_mid = close.ewm(span=20, adjust=False).mean()
            highest_20 = high.rolling(20, min_periods=3).max()
            lowest_20 = low.rolling(20, min_periods=3).min()
            donchian_mid = (highest_20 + lowest_20) / 2.0
            data["Squeeze_Mom"] = (close - (donchian_mid + kc_mid) / 2.0).fillna(0.0)

        if "RVOL" not in data.columns or data["RVOL"].isna().all():
            data["RVOL"] = (
                vol / vol.rolling(20, min_periods=2).mean().replace(0, np.nan)
            ).fillna(1.0)
        data["RVOL_Vela"] = data["RVOL"].astype(float)

        if "ST_Dir" not in data.columns:
            if "SuperTrend_Dir" in data.columns:
                data["ST_Dir"] = data["SuperTrend_Dir"].astype(int)
            else:
                atr10 = tr.ewm(alpha=1 / 10, min_periods=2, adjust=False).mean().bfill()
                hl2 = (high + low) / 2.0
                upper = (hl2 + 3.0 * atr10).to_numpy(copy=True)
                lower = (hl2 - 3.0 * atr10).to_numpy(copy=True)
                c_arr = close.to_numpy()
                st_dir = np.ones(len(data), dtype=int)
                for i in range(1, len(data)):
                    if lower[i] < lower[i - 1] and c_arr[i - 1] >= lower[i - 1]:
                        lower[i] = lower[i - 1]
                    if upper[i] > upper[i - 1] and c_arr[i - 1] <= upper[i - 1]:
                        upper[i] = upper[i - 1]
                    if st_dir[i - 1] == 1:
                        st_dir[i] = -1 if c_arr[i] < lower[i] else 1
                    else:
                        st_dir[i] = 1 if c_arr[i] > upper[i] else -1
                data["ST_Dir"] = st_dir

        return data

    def _evaluar_estrategias(
        self,
        df_marco: pd.DataFrame,
        df_5m: pd.DataFrame | None,
        orb_high: float | None,
        orb_low: float | None,
        rango_orb_pct: float,
        es_swing: bool = False,
    ) -> dict:
        cols_est = ("E1_ORB", "E2_VWAP", "E3_ST", "E4_SQZ", "E5_VOL")
        min_velas_est = 4 if es_swing else 12
        if df_marco is None or len(df_marco) < min_velas_est:
            return {**{k: "NEUTRAL" for k in cols_est}, "Est_Neto": 0}

        ultima = df_marco.iloc[-1]
        previa = df_marco.iloc[-2]
        apertura = float(ultima["Open"])
        cierre = float(ultima["Close"])
        cierre_prev = float(previa["Close"])
        vwap = float(ultima["VWAP"])
        ema9 = float(ultima["EMA_9"])
        ema21 = float(ultima["EMA_21"])
        st_dir = int(ultima["ST_Dir"])
        rsi = float(ultima["RSI"])
        bb_pct = float(ultima["BB_PctB"])
        bbw = float(ultima["BB_Width"])
        bbw_med = float(df_marco["BB_Width"].tail(20).median())
        rvol_vela = (
            float(df_5m["RVOL_Vela"].iloc[-1])
            if (
                not es_swing
                and df_5m is not None
                and not df_5m.empty
                and "RVOL_Vela" in df_5m.columns
            )
            else float(ultima["RVOL_Vela"])
        )

        umbral_ruptura_ok = (not self.filtros_combustible_activos) or (
            rvol_vela >= self.rvol_min_ruptura
        )

        if es_swing:
            ventana_canal = min(20, len(df_marco) - 1)
            max_canal = (
                float(df_marco["High"].iloc[-ventana_canal - 1 : -1].max())
                if ventana_canal > 0
                else float(previa["High"])
            )
            min_canal = (
                float(df_marco["Low"].iloc[-ventana_canal - 1 : -1].min())
                if ventana_canal > 0
                else float(previa["Low"])
            )
            e1_ruptura = 0
            if umbral_ruptura_ok:
                if cierre > max_canal:
                    e1_ruptura = 1
                elif cierre < min_canal:
                    e1_ruptura = -1
        else:
            orb_ok = (orb_high is not None and orb_low is not None) and (
                (not self.filtros_combustible_activos)
                or (rango_orb_pct >= self.rango_orb_min_pct)
            )
            e1_ruptura = 0
            if orb_ok and umbral_ruptura_ok:
                if cierre > orb_high:
                    e1_ruptura = 1
                elif cierre < orb_low:
                    e1_ruptura = -1

        e2_tend = 0
        if cierre > vwap and cierre >= apertura and ema9 >= ema21:
            e2_tend = 1
        elif cierre < vwap and cierre <= apertura and ema9 <= ema21:
            e2_tend = -1

        e3_st = 0
        if st_dir == 1 and cierre > vwap:
            e3_st = 1
        elif st_dir == -1 and cierre < vwap:
            e3_st = -1

        e4_sqz = 0
        if (
            float(previa["BB_Width"]) <= bbw_med or bbw > float(previa["BB_Width"])
        ) and umbral_ruptura_ok:
            if bb_pct > 0.80 and rsi > 55:
                e4_sqz = 1
            elif bb_pct < 0.20 and rsi < 45:
                e4_sqz = -1

        e5_vol = 0
        if umbral_ruptura_ok:
            if cierre > apertura and cierre > cierre_prev:
                e5_vol = 1
            elif cierre < apertura and cierre < cierre_prev:
                e5_vol = -1

        est_neto = e1_ruptura + e2_tend + e3_st + e4_sqz + e5_vol
        return {
            "E1_ORB": self._etiqueta_estrategia(e1_ruptura),
            "E2_VWAP": self._etiqueta_estrategia(e2_tend),
            "E3_ST": self._etiqueta_estrategia(e3_st),
            "E4_SQZ": self._etiqueta_estrategia(e4_sqz),
            "E5_VOL": self._etiqueta_estrategia(e5_vol),
            "Est_Neto": est_neto,
        }

    @classmethod
    def _evaluar_indicadores(
        cls, df_marco: pd.DataFrame, es_swing: bool = False
    ) -> dict:
        if df_marco is None or len(df_marco) < 3:
            return {}

        ultima = df_marco.iloc[-1]
        cierre = float(ultima["Close"])
        vwap = float(ultima["VWAP"])
        ema9 = float(ultima["EMA_9"])
        ema21 = float(ultima["EMA_21"])
        st_dir = int(ultima["ST_Dir"])
        rsi = float(ultima["RSI"])
        adx = float(ultima["ADX"])
        cmf = float(ultima["CMF"])
        bb_pct = float(ultima["BB_PctB"])
        rvol_val = float(ultima["RVOL_Vela"])

        i1_ema = 1 if ema9 > ema21 else (-1 if ema9 < ema21 else 0)
        i2_adx = (1 if ema9 > ema21 else -1) if adx > 20 else 0
        i3_rsi = 1 if rsi > 55 else (-1 if rsi < 45 else 0)
        i4_bb = 1 if bb_pct > 0.6 else (-1 if bb_pct < 0.4 else 0)

        ind_neto = i1_ema + i2_adx + i3_rsi + i4_bb
        etiqueta_tiempo = (
            ultima.name.strftime("%Y-%m-%d") if es_swing else ultima.name.strftime("%H:%M")
        )

        return {
            "Hora_NY": etiqueta_tiempo,
            "Precio": round(cierre, 2),
            "Volumen": int(ultima["Volume"]),
            "RVOL": round(rvol_val, 2),
            "VWAP": round(vwap, 2),
            "EMA_9": round(ema9, 2),
            "EMA_21": round(ema21, 2),
            "SuperTrend": "ALCISTA" if st_dir == 1 else "BAJISTA",
            "BB_%B": round(bb_pct, 2),
            "RSI_Val": round(rsi, 1),
            "ADX_Val": round(adx, 1),
            "CMF_Val": round(cmf, 3),
            "I1_EMA": cls._etiqueta_indicador(i1_ema),
            "I2_ADX": cls._etiqueta_indicador(i2_adx),
            "I3_RSI": cls._etiqueta_indicador(i3_rsi),
            "I4_BB": cls._etiqueta_indicador(i4_bb),
            "Ind_Neto": ind_neto,
        }

    @staticmethod
    def _retorno_sesion_hoy(df_marco: pd.DataFrame, es_swing: bool = False) -> float:
        if df_marco is None or df_marco.empty:
            return 0.0
        if es_swing:
            if len(df_marco) < 2:
                return 0.0
            base = float(df_marco["Close"].iloc[-2])
            actual = float(df_marco["Close"].iloc[-1])
            return ((actual / base) - 1.0) if base > 0 else 0.0

        fechas = (
            df_marco["Fecha"]
            if "Fecha" in df_marco.columns
            else pd.Series(df_marco.index.date, index=df_marco.index)
        )
        hoy = df_marco[fechas == fechas.max()]
        if len(hoy) < 1:
            return 0.0
        precio_apertura = float(hoy["Open"].iloc[0])
        precio_actual = float(hoy["Close"].iloc[-1])
        return (
            ((precio_actual / precio_apertura) - 1.0)
            if precio_apertura > 0
            else 0.0
        )