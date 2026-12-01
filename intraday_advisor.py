import numpy as np
import pandas as pd
import config


class MultiTimeframeIntradayAdvisor:
    """Evalúa confluencia técnica bidireccional ponderada (rango estrictamente [-8.0, +8.0])."""

    def __init__(
        self,
        capital: float = 25000.0,
        riesgo_pct: float = 0.01,
        ratio_rr: float = 2.0,
        umbral_veredicto: float = 5.60,
        filtros_combustible_activos: bool = False,
        rvol_min_senal: float = getattr(config, "RVOL_MIN_SENAL", 1.10),
        rvol_min_ruptura: float = getattr(config, "RVOL_MIN_RUPTURA", 1.25),
        rango_orb_min_pct: float = getattr(config, "RANGO_ORB_MIN_PCT", 0.25),
        exigir_alineacion_mtf: bool = getattr(config, "EXIGIR_ALINEACION_MTF", True),
        ponderacion_personalizada_activa: bool = getattr(config, "PONDERACION_PERSONALIZADA_ACTIVA", False),
        peso_estrategias: float = getattr(config, "PESO_ESTRATEGIAS", 0.50),
        peso_indicadores: float = getattr(config, "PESO_INDICADORES", 0.30),
        peso_flujo: float = getattr(config, "PESO_FLUJO", 0.20),
    ):
        self.capital = float(capital)
        self.riesgo_pct = float(riesgo_pct)
        self.ratio_rr = float(ratio_rr)
        self.umbral_veredicto = float(umbral_veredicto)
        self.filtros_combustible_activos = bool(filtros_combustible_activos)
        self.rvol_min_senal = float(rvol_min_senal)
        self.rvol_min_ruptura = float(rvol_min_ruptura)
        self.rango_orb_min_pct = float(rango_orb_min_pct)
        self.exigir_alineacion_mtf = bool(exigir_alineacion_mtf)
        self.ponderacion_personalizada_activa = bool(ponderacion_personalizada_activa)
        self.peso_estrategias = float(peso_estrategias)
        self.peso_indicadores = float(peso_indicadores)
        self.peso_flujo = float(peso_flujo)

    def _obtener_pesos_efectivos(self) -> tuple[float, float, float]:
        """Devuelve (w_est, w_ind, w_flujo) normalizados; usa 0.50 / 0.30 / 0.20 si está desactivado."""
        if not self.ponderacion_personalizada_activa:
            return 0.50, 0.30, 0.20

        w_est = max(0.0, self.peso_estrategias)
        w_ind = max(0.0, self.peso_indicadores)
        w_flujo = max(0.0, self.peso_flujo)
        suma = w_est + w_ind + w_flujo

        if suma <= 0.0:
            return 0.50, 0.30, 0.20

        return w_est / suma, w_ind / suma, w_flujo / suma

    @staticmethod
    def _etiqueta_estrategia(voto: int) -> str:
        return "LONG" if voto > 0 else ("SHORT" if voto < 0 else "NEUTRAL")

    @staticmethod
    def _etiqueta_indicador(voto: int) -> str:
        return "ALCISTA" if voto > 0 else ("BAJISTA" if voto < 0 else "NEUTRAL")

    @staticmethod
    def _asegurar_indicadores(df: pd.DataFrame) -> pd.DataFrame:
        """Garantiza que todas las columnas técnicas existan y estén calculadas."""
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
                gain = delta.clip(lower=0.0).ewm(alpha=1 / 14, min_periods=14, adjust=False).mean()
                loss = (-delta.clip(upper=0.0)).ewm(alpha=1 / 14, min_periods=14, adjust=False).mean()
                rs = gain / loss.replace(0, np.nan)
                data["RSI"] = (100.0 - (100.0 / (1.0 + rs))).fillna(50.0)

        prev_close = close.shift(1)
        tr = pd.concat(
            [(high - low), (high - prev_close).abs(), (low - prev_close).abs()],
            axis=1,
        ).max(axis=1)
        atr14 = tr.ewm(alpha=1 / 14, min_periods=14, adjust=False).mean().bfill()
        if "ATR" not in data.columns or data["ATR"].isna().all():
            if "ATR_14" in data.columns and not data["ATR_14"].isna().all():
                data["ATR"] = data["ATR_14"].astype(float)
            else:
                data["ATR"] = atr14

        if "ADX" not in data.columns or data["ADX"].isna().all():
            if "ADX_14" in data.columns and not data["ADX_14"].isna().all():
                data["ADX"] = data["ADX_14"].astype(float)
            else:
                up_move = high.diff()
                down_move = -low.diff()
                plus_dm = np.where((up_move > down_move) & (up_move > 0), up_move, 0.0)
                minus_dm = np.where((down_move > up_move) & (down_move > 0), down_move, 0.0)
                plus_di = 100.0 * pd.Series(plus_dm, index=data.index).ewm(alpha=1 / 14, adjust=False).mean() / atr14.replace(0, np.nan)
                minus_di = 100.0 * pd.Series(minus_dm, index=data.index).ewm(alpha=1 / 14, adjust=False).mean() / atr14.replace(0, np.nan)
                dx = (100.0 * (plus_di - minus_di).abs() / (plus_di + minus_di).replace(0, np.nan)).fillna(0.0)
                data["ADX"] = dx.ewm(alpha=1 / 14, adjust=False).mean().fillna(20.0)

        if "CMF" not in data.columns or data["CMF"].isna().all():
            if "CMF_20" in data.columns and not data["CMF_20"].isna().all():
                data["CMF"] = data["CMF_20"].astype(float)
            else:
                rango = (high - low).replace(0, np.nan)
                mf_mult = ((close - low) - (high - close)) / rango
                mf_vol = mf_mult.fillna(0.0) * vol
                data["CMF"] = (mf_vol.rolling(20, min_periods=5).sum() / vol.rolling(20, min_periods=5).sum().replace(0, np.nan)).fillna(0.0)

        sma20 = close.rolling(20, min_periods=5).mean()
        std20 = close.rolling(20, min_periods=5).std().fillna(0.0)
        bb_u = sma20 + 2.0 * std20
        bb_l = sma20 - 2.0 * std20
        if "BB_PctB" not in data.columns or data["BB_PctB"].isna().all():
            data["BB_PctB"] = ((close - bb_l) / (bb_u - bb_l).replace(0, np.nan)).fillna(0.5)
        data["BB_Width"] = ((bb_u - bb_l) / sma20.replace(0, np.nan)).fillna(0.0)

        if "Squeeze_Mom" not in data.columns or data["Squeeze_Mom"].isna().all():
            kc_mid = close.ewm(span=20, adjust=False).mean()
            highest_20 = high.rolling(20, min_periods=5).max()
            lowest_20 = low.rolling(20, min_periods=5).min()
            donchian_mid = (highest_20 + lowest_20) / 2.0
            data["Squeeze_Mom"] = (close - (donchian_mid + kc_mid) / 2.0).fillna(0.0)

        if "RVOL" not in data.columns or data["RVOL"].isna().all():
            data["RVOL"] = (vol / vol.rolling(20, min_periods=5).mean().replace(0, np.nan)).fillna(1.0)
        data["RVOL_Vela"] = data["RVOL"].astype(float)

        if "ST_Dir" not in data.columns:
            if "SuperTrend_Dir" in data.columns:
                data["ST_Dir"] = data["SuperTrend_Dir"].astype(int)
            else:
                atr10 = tr.ewm(alpha=1 / 10, min_periods=10, adjust=False).mean().bfill()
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

    @staticmethod
    def _metricas_orb_5m(df_5m: pd.DataFrame) -> tuple[float | None, float | None, float]:
        """Retorna (orb_high, orb_low, rango_orb_pct) de la última sesión en 5m."""
        if df_5m is None or df_5m.empty:
            return None, None, 0.0
        fechas_5m = df_5m["Fecha"] if "Fecha" in df_5m.columns else pd.Series(df_5m.index.date, index=df_5m.index)
        ultima_fecha = fechas_5m.max()
        hoy_5m = df_5m[fechas_5m == ultima_fecha]
        orb_df = hoy_5m.between_time("09:30", "09:44")
        if orb_df.empty or hoy_5m.empty:
            return None, None, 0.0
        orb_h = float(orb_df["High"].max())
        orb_l = float(orb_df["Low"].min())
        apertura_dia = float(hoy_5m["Open"].iloc[0])
        rango_pct = ((orb_h - orb_l) / apertura_dia * 100.0) if apertura_dia > 0 else 0.0
        return orb_h, orb_l, rango_pct

    @staticmethod
    def _dir_marco(df_marco: pd.DataFrame | None) -> int:
        """Devuelve +1 (alcista), -1 (bajista) o 0 (sin señal clara) para un marco."""
        if df_marco is None or df_marco.empty:
            return 0
        ultima = df_marco.iloc[-1]
        cierre = float(ultima["Close"])
        vwap = float(ultima["VWAP"])
        ema9 = float(ultima["EMA_9"])
        ema21 = float(ultima["EMA_21"])
        st_dir = int(ultima["ST_Dir"])

        if cierre > vwap and ema9 >= ema21 and st_dir == 1:
            return 1
        if cierre < vwap and ema9 <= ema21 and st_dir == -1:
            return -1
        return 0

    def _evaluar_alineacion_mtf(
        self,
        df_5m: pd.DataFrame,
        df_15m: pd.DataFrame | None,
        df_1h: pd.DataFrame | None,
    ) -> dict:
        d5 = self._dir_marco(df_5m)
        d15 = self._dir_marco(df_15m)
        d1h = self._dir_marco(df_1h)

        coincidencias_long = sum(1 for d in (d5, d15, d1h) if d == 1)
        coincidencias_short = sum(1 for d in (d5, d15, d1h) if d == -1)

        if coincidencias_long >= coincidencias_short and coincidencias_long > 0:
            texto = f"{coincidencias_long}/3 LONG"
            dir_dominante = 1
        elif coincidencias_short > coincidencias_long and coincidencias_short > 0:
            texto = f"{coincidencias_short}/3 SHORT"
            dir_dominante = -1
        else:
            texto = "0/3 MIXTO"
            dir_dominante = 0

        acuerdo_marcos_altos_long = (d15 >= 0 and d1h >= 0) and (d15 == 1 or d1h == 1)
        acuerdo_marcos_altos_short = (d15 <= 0 and d1h <= 0) and (d15 == -1 or d1h == -1)

        return {
            "Alineacion_MTF": texto,
            "Dirs_MTF": (d5, d15, d1h),
            "Dir_MTF": dir_dominante,
            "Acuerdo_Long": acuerdo_marcos_altos_long,
            "Acuerdo_Short": acuerdo_marcos_altos_short,
        }

    @staticmethod
    def _calcular_multiplicador_mtf(score_base: float, dirs_mtf: tuple[int, int, int]) -> float:
        """Calcula multiplicador acotado [0.65, 1.20] según coherencia con la dirección del score."""
        if score_base > 0:
            dir_score = 1
        elif score_base < 0:
            dir_score = -1
        else:
            return 1.0

        a_favor = sum(1 for d in dirs_mtf if d == dir_score)
        en_contra = sum(1 for d in dirs_mtf if d == -dir_score)

        if a_favor == 3:
            mult = 1.20
        elif a_favor == 2 and en_contra == 0:
            mult = 1.10
        elif en_contra >= 2:
            mult = 0.65
        elif en_contra == 1:
            mult = 0.85
        else:
            mult = 1.0

        return round(float(np.clip(mult, 0.65, 1.20)), 2)

    def _evaluar_estrategias(
        self,
        df_marco: pd.DataFrame,
        df_5m: pd.DataFrame,
        alpha_pct: float,
        orb_high: float | None,
        orb_low: float | None,
        rango_orb_pct: float,
    ) -> dict:
        cols_est = ("E1_ORB", "E2_VWAP", "E3_ST", "E4_SQZ", "E5_ADX", "E6_CMF", "E7_VOL", "E8_RS")
        if df_marco is None or len(df_marco) < 25:
            return {**{k: "NEUTRAL" for k in cols_est}, "Est_Neto": 0}

        ultima = df_marco.iloc[-1]
        previa = df_marco.iloc[-2]
        apertura = float(ultima["Open"])
        cierre = float(ultima["Close"])
        vwap = float(ultima["VWAP"])
        ema9 = float(ultima["EMA_9"])
        ema21 = float(ultima["EMA_21"])
        st_dir = int(ultima["ST_Dir"])
        adx = float(ultima["ADX"])
        adx_prev = float(previa["ADX"])
        rsi = float(ultima["RSI"])
        cmf = float(ultima["CMF"])
        bb_pct = float(ultima["BB_PctB"])
        bbw = float(ultima["BB_Width"])
        bbw_med = float(df_marco["BB_Width"].tail(20).median())
        rvol_vela = (
            float(df_5m["RVOL_Vela"].iloc[-1])
            if (df_5m is not None and not df_5m.empty and "RVOL_Vela" in df_5m.columns)
            else float(ultima["RVOL_Vela"])
        )

        e2_vwap = 0
        if cierre > vwap and cierre >= apertura and ema9 > ema21:
            e2_vwap = 1
        elif cierre < vwap and cierre <= apertura and ema9 < ema21:
            e2_vwap = -1

        e3_st = 0
        if st_dir == 1 and cierre > ema9 and ema9 > ema21:
            e3_st = 1
        elif st_dir == -1 and cierre < ema9 and ema9 < ema21:
            e3_st = -1

        e5_adx = 0
        if adx > 20 and adx > adx_prev:
            e5_adx = 1 if (cierre > ema21 and ema9 > ema21) else (-1 if (cierre < ema21 and ema9 < ema21) else 0)

        e6_cmf = 1 if (cmf > 0.06 and cierre > float(previa["Close"])) else (
            -1 if (cmf < -0.06 and cierre < float(previa["Close"])) else 0
        )

        e8_rs = 1 if (alpha_pct > 0.25 and cierre > vwap) else (-1 if (alpha_pct < -0.25 and cierre < vwap) else 0)

        umbral_ruptura_ok = (not self.filtros_combustible_activos) or (rvol_vela >= self.rvol_min_ruptura)
        orb_ok = (orb_high is not None and orb_low is not None) and (
            (not self.filtros_combustible_activos) or (rango_orb_pct >= self.rango_orb_min_pct)
        )

        e1_orb = 0
        if orb_ok and umbral_ruptura_ok:
            if cierre > orb_high:
                e1_orb = 1
            elif cierre < orb_low:
                e1_orb = -1

        e4_sqz = 0
        if (float(previa["BB_Width"]) <= bbw_med or bbw > float(previa["BB_Width"])) and umbral_ruptura_ok:
            if bb_pct > 0.80 and rsi > 55:
                e4_sqz = 1
            elif bb_pct < 0.20 and rsi < 45:
                e4_sqz = -1

        e7_vol = 0
        if umbral_ruptura_ok:
            if cierre > apertura and cierre > float(previa["Close"]):
                e7_vol = 1
            elif cierre < apertura and cierre < float(previa["Close"]):
                e7_vol = -1

        est_neto = e1_orb + e2_vwap + e3_st + e4_sqz + e5_adx + e6_cmf + e7_vol + e8_rs
        return {
            "E1_ORB": self._etiqueta_estrategia(e1_orb),
            "E2_VWAP": self._etiqueta_estrategia(e2_vwap),
            "E3_ST": self._etiqueta_estrategia(e3_st),
            "E4_SQZ": self._etiqueta_estrategia(e4_sqz),
            "E5_ADX": self._etiqueta_estrategia(e5_adx),
            "E6_CMF": self._etiqueta_estrategia(e6_cmf),
            "E7_VOL": self._etiqueta_estrategia(e7_vol),
            "E8_RS": self._etiqueta_estrategia(e8_rs),
            "Est_Neto": est_neto,
        }

    @classmethod
    def _evaluar_indicadores(cls, df_marco: pd.DataFrame, alpha_pct: float) -> dict:
        if df_marco is None or len(df_marco) < 20:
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

        i1_vwap = 1 if cierre > vwap else -1
        i2_ema = 1 if ema9 > ema21 else -1
        i3_st = 1 if st_dir == 1 else -1
        i4_adx = (1 if ema9 > ema21 else -1) if adx > 20 else 0
        i5_cmf = 1 if cmf > 0.05 else (-1 if cmf < -0.05 else 0)
        i6_rsi = 1 if rsi > 55 else (-1 if rsi < 45 else 0)
        i7_bb = 1 if bb_pct > 0.6 else (-1 if bb_pct < 0.4 else 0)
        i8_alp = 1 if alpha_pct > 0.25 else (-1 if alpha_pct < -0.25 else 0)

        ind_neto = i1_vwap + i2_ema + i3_st + i4_adx + i5_cmf + i6_rsi + i7_bb + i8_alp

        return {
            "Hora_NY": ultima.name.strftime("%H:%M"),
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
            "I1_VWAP": cls._etiqueta_indicador(i1_vwap),
            "I2_EMA": cls._etiqueta_indicador(i2_ema),
            "I3_ST": cls._etiqueta_indicador(i3_st),
            "I4_ADX": cls._etiqueta_indicador(i4_adx),
            "I5_CMF": cls._etiqueta_indicador(i5_cmf),
            "I6_RSI": cls._etiqueta_indicador(i6_rsi),
            "I7_BB": cls._etiqueta_indicador(i7_bb),
            "I8_ALP": cls._etiqueta_indicador(i8_alp),
            "Ind_Neto": ind_neto,
        }

    @staticmethod
    def _retorno_sesion_hoy(df_marco: pd.DataFrame) -> float:
        if df_marco is None or df_marco.empty:
            return 0.0
        fechas = df_marco["Fecha"] if "Fecha" in df_marco.columns else pd.Series(df_marco.index.date, index=df_marco.index)
        hoy = df_marco[fechas == fechas.max()]
        if len(hoy) < 1:
            return 0.0
        precio_apertura = float(hoy["Open"].iloc[0])
        precio_actual = float(hoy["Close"].iloc[-1])
        return ((precio_actual / precio_apertura) - 1.0) if precio_apertura > 0 else 0.0

    def generar_tableros(
        self, datos_mtf: dict, tickers: list[str] | None = None, marco: str = "5m"
    ) -> tuple[pd.DataFrame, pd.DataFrame]:
        filas_ind = []
        filas_est = []

        w_est, w_ind, w_flujo = self._obtener_pesos_efectivos()
        lista_tickers = tickers if tickers is not None else [k for k in datos_mtf.keys() if k != "SPY"]
        ret_spy = self._retorno_sesion_hoy(datos_mtf["SPY"][marco]) if ("SPY" in datos_mtf and marco in datos_mtf["SPY"]) else 0.0

        for ticker in lista_tickers:
            if ticker not in datos_mtf or marco not in datos_mtf[ticker]:
                continue

            df_raw = datos_mtf[ticker][marco]
            if df_raw.empty or len(df_raw) < 20:
                continue

            df_m = self._asegurar_indicadores(df_raw)
            df_5m = self._asegurar_indicadores(datos_mtf[ticker]["5m"]) if "5m" in datos_mtf[ticker] else df_m
            df_15m = self._asegurar_indicadores(datos_mtf[ticker]["15m"]) if ("15m" in datos_mtf[ticker] and not datos_mtf[ticker]["15m"].empty) else None
            df_1h = self._asegurar_indicadores(datos_mtf[ticker]["1h"]) if ("1h" in datos_mtf[ticker] and not datos_mtf[ticker]["1h"].empty) else None

            orb_h, orb_l, rango_orb_pct = self._metricas_orb_5m(df_5m)
            mtf_info = self._evaluar_alineacion_mtf(df_5m, df_15m, df_1h)

            ret_tk = self._retorno_sesion_hoy(df_m)
            alpha_pct = round((ret_tk * 100) if ticker == "SPY" else ((ret_tk - ret_spy) * 100), 2)

            ind = self._evaluar_indicadores(df_m, alpha_pct)
            est = self._evaluar_estrategias(df_m, df_5m, alpha_pct, orb_h, orb_l, rango_orb_pct)

            comp_cmf = float(np.clip(ind["CMF_Val"] / 0.12, -1.0, 1.0))
            comp_alp = float(np.clip(alpha_pct / 0.60, -1.0, 1.0))
            flujo_continuo = 0.60 * comp_cmf + 0.40 * comp_alp
            flujo_inst = 1 if flujo_continuo >= 0.25 else (-1 if flujo_continuo <= -0.25 else 0)

            score_ponderado = (
                (w_est * est["Est_Neto"])
                + (w_ind * ind["Ind_Neto"])
                + (w_flujo * (flujo_continuo * 8.0))
            )
            score_base = round(float(np.clip(score_ponderado, -8.0, 8.0)), 2)
            mult_mtf = self._calcular_multiplicador_mtf(score_base, mtf_info["Dirs_MTF"])
            factor_mtf = mult_mtf if self.exigir_alineacion_mtf else 1.0
            score_total = round(float(np.clip(score_base * factor_mtf, -8.0, 8.0)), 2)

            rvol_actual = float(df_5m["RVOL_Vela"].iloc[-1]) if "RVOL_Vela" in df_5m.columns else float(ind["RVOL"])

            if self.filtros_combustible_activos:
                rvol_insuficiente = rvol_actual < self.rvol_min_senal
                orb_estrecho = (orb_h is not None) and (rango_orb_pct < self.rango_orb_min_pct)
                falta_combustible = rvol_insuficiente or orb_estrecho
            else:
                falta_combustible = False

            precio = float(df_m["Close"].iloc[-1])
            atr = float(df_m["ATR"].iloc[-1])
            riesgo_usd = self.capital * self.riesgo_pct
            stop_dist = max(atr * 1.5, precio * 0.002)

            candidato = None
            if score_total >= self.umbral_veredicto:
                candidato = "COMPRA"
            elif score_total <= -self.umbral_veredicto:
                candidato = "VENTA"

            acuerdo_ok = True
            if self.exigir_alineacion_mtf:
                if candidato == "COMPRA":
                    acuerdo_ok = mtf_info["Acuerdo_Long"]
                elif candidato == "VENTA":
                    acuerdo_ok = mtf_info["Acuerdo_Short"]

            if candidato in ("COMPRA", "VENTA") and not falta_combustible and acuerdo_ok:
                veredicto = candidato
                acciones = int(riesgo_usd // stop_dist)
                if candidato == "COMPRA":
                    sl = round(precio - stop_dist, 2)
                    tp = round(precio + stop_dist * self.ratio_rr, 2)
                else:
                    sl = round(precio + stop_dist, 2)
                    tp = round(precio - stop_dist * self.ratio_rr, 2)
            else:
                if candidato in ("COMPRA", "VENTA") and falta_combustible:
                    veredicto = "ESPERAR (SIN RVOL/ORB)"
                elif candidato in ("COMPRA", "VENTA") and not acuerdo_ok:
                    veredicto = "ESPERAR (CONTRA MTF)"
                else:
                    veredicto = "ESPERAR / NEUTRAL"
                acciones = 0
                sl = np.nan
                tp = np.nan

            filas_ind.append({
                "Ticker": ticker,
                "Marco": marco,
                "Alineacion_MTF": mtf_info["Alineacion_MTF"],
                **ind,
                "Alpha_%": alpha_pct,
            })

            filas_est.append({
                "Ticker": ticker,
                "Marco": marco,
                "Alineacion_MTF": mtf_info["Alineacion_MTF"],
                "Mult_MTF": mult_mtf,
                "RVOL": round(rvol_actual, 2),
                "Rango_ORB_%": round(rango_orb_pct, 2),
                **est,
                "Ind_Neto": ind["Ind_Neto"],
                "Flujo_Inst": flujo_inst,
                "Score_Base": score_base,
                "Score_Total": score_total,
                "Acciones": acciones,
                "SL": sl,
                "TP": tp,
                "Veredicto": veredicto,
            })

        return pd.DataFrame(filas_ind), pd.DataFrame(filas_est)