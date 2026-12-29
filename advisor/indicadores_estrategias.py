import numpy as np
import pandas as pd

from nucleo import pares


class IndicadoresEstrategiasMixin:
    """Calcula indicadores técnicos y evalúa estrategias e indicadores por marco."""

    @staticmethod
    def _etiqueta_estrategia(voto: int) -> str:
        return "LONG" if voto > 0 else ("SHORT" if voto < 0 else "NEUTRAL")

    @staticmethod
    def _etiqueta_indicador(voto: int) -> str:
        return "ALCISTA" if voto > 0 else ("BAJISTA" if voto < 0 else "NEUTRAL")

    @staticmethod
    def _anatomia_vela(fila: pd.Series) -> dict:
        o = float(fila["Open"])
        h = float(fila["High"])
        l = float(fila["Low"])
        c = float(fila["Close"])
        rango = h - l
        if rango <= 1e-9:
            return {
                "pos_cierre": 0.5,
                "ratio_cuerpo": 0.0,
                "mecha_sup_pct": 0.0,
                "mecha_inf_pct": 0.0,
            }
        return {
            "pos_cierre": float(np.clip((c - l) / rango, 0.0, 1.0)),
            "ratio_cuerpo": float(np.clip(abs(c - o) / rango, 0.0, 1.0)),
            "mecha_sup_pct": float(np.clip((h - max(o, c)) / rango, 0.0, 1.0)),
            "mecha_inf_pct": float(np.clip((min(o, c) - l) / rango, 0.0, 1.0)),
        }

    @staticmethod
    def _clasificar_regimen(chop: float, adx: float, er: float) -> str:
        if chop >= 61.8 or (chop >= 55.0 and adx < 18.0 and er < 0.25):
            return "LATERAL"
        if (chop <= 45.0 and adx >= 20.0) or (adx >= 25.0 and er >= 0.35):
            return "TENDENCIA"
        return "TRANSICIÓN"

    def _asegurar_indicadores(self, df: pd.DataFrame) -> pd.DataFrame:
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

        if "VWAP_Std" not in data.columns or data["VWAP_Std"].isna().all():
            tp = (high + low + close) / 3.0
            fechas = data["Fecha"] if "Fecha" in data.columns else data.index.date
            pv2 = ((tp ** 2) * vol).groupby(fechas).cumsum()
            vv = vol.groupby(fechas).cumsum().replace(0, np.nan)
            var_vwap = ((pv2 / vv) - (data["VWAP"] ** 2)).clip(lower=0.0)
            data["VWAP_Std"] = np.sqrt(var_vwap).fillna(0.0)
        if "VWAP_Upper_2" not in data.columns:
            data["VWAP_Upper_2"] = data["VWAP"] + 2.0 * data["VWAP_Std"]
        if "VWAP_Lower_2" not in data.columns:
            data["VWAP_Lower_2"] = data["VWAP"] - 2.0 * data["VWAP_Std"]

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
                data["RSI"] = pd.Series(rsi_vals, index=data.index).fillna(50.0)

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

        if "Ext_VWAP_ATR" not in data.columns or data["Ext_VWAP_ATR"].isna().all():
            data["Ext_VWAP_ATR"] = (
                (close - data["VWAP"]) / data["ATR_14"].replace(0, np.nan)
            ).fillna(0.0)
        if "Ext_VWAP_Sigma" not in data.columns or data["Ext_VWAP_Sigma"].isna().all():
            data["Ext_VWAP_Sigma"] = (
                (close - data["VWAP"]) / data["VWAP_Std"].replace(0, np.nan)
            ).fillna(0.0)

        falta_di = (
            "Plus_DI" not in data.columns
            or data["Plus_DI"].isna().all()
            or "Minus_DI" not in data.columns
            or data["Minus_DI"].isna().all()
        )
        falta_adx = "ADX" not in data.columns or data["ADX"].isna().all()
        if falta_adx and "ADX_14" in data.columns and not data["ADX_14"].isna().all():
            data["ADX"] = data["ADX_14"].astype(float)
            falta_adx = False

        if falta_adx or falta_di:
            up_move = high.diff()
            down_move = -low.diff()
            plus_dm = np.where((up_move > down_move) & (up_move > 0), up_move, 0.0)
            minus_dm = np.where(
                (down_move > up_move) & (down_move > 0), down_move, 0.0
            )
            atr_di = data["ATR_14"].replace(0, np.nan)
            plus_di = (
                100.0
                * pd.Series(plus_dm, index=data.index)
                .ewm(alpha=1 / 14, adjust=False)
                .mean()
                / atr_di
            ).fillna(0.0)
            minus_di = (
                100.0
                * pd.Series(minus_dm, index=data.index)
                .ewm(alpha=1 / 14, adjust=False)
                .mean()
                / atr_di
            ).fillna(0.0)
            if falta_di:
                data["Plus_DI"] = plus_di
                data["Minus_DI"] = minus_di
            if falta_adx:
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

        kc_mid = close.ewm(span=20, adjust=False).mean()
        if "Squeeze_On" not in data.columns or data["Squeeze_On"].isna().all():
            kc_upper = kc_mid + 1.5 * data["ATR_14"]
            kc_lower = kc_mid - 1.5 * data["ATR_14"]
            data["Squeeze_On"] = (bb_l > kc_lower) & (bb_u < kc_upper)

        if "Squeeze_Mom" not in data.columns or data["Squeeze_Mom"].isna().all():
            highest_20 = high.rolling(20, min_periods=3).max()
            lowest_20 = low.rolling(20, min_periods=3).min()
            donchian_mid = (highest_20 + lowest_20) / 2.0
            data["Squeeze_Mom"] = (close - (donchian_mid + kc_mid) / 2.0).fillna(0.0)

        if "RVOL" not in data.columns or data["RVOL"].isna().all():
            vol_roll = (
                vol.shift(1)
                .rolling(20, min_periods=2)
                .mean()
                .fillna(vol.rolling(20, min_periods=1).mean())
                .replace(0, np.nan)
            )
            if isinstance(data.index, pd.DatetimeIndex) and pd.Index(data.index.date).nunique() >= 2:
                franja = pd.Series(data.index.strftime("%H:%M"), index=data.index)
                vol_tod = (
                    vol.groupby(franja)
                    .transform(lambda s: s.shift(1).rolling(20, min_periods=2).mean())
                    .replace(0, np.nan)
                )
                vol_prom = vol_tod.fillna(vol_roll)
            else:
                vol_prom = vol_roll
            data["RVOL"] = (vol / vol_prom).fillna(1.0)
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

        if "CHOP_14" not in data.columns or data["CHOP_14"].isna().all():
            tr_sum14 = tr.rolling(14, min_periods=5).sum()
            high_14 = high.rolling(14, min_periods=5).max()
            low_14 = low.rolling(14, min_periods=5).min()
            rango_14 = (high_14 - low_14).replace(0, np.nan)
            ratio_chop = (tr_sum14 / rango_14).replace([np.inf, -np.inf], np.nan)
            ratio_chop = ratio_chop.where(ratio_chop > 0, np.nan)
            data["CHOP_14"] = (
                (100.0 * np.log10(ratio_chop) / np.log10(14.0))
                .clip(lower=0.0, upper=100.0)
                .fillna(50.0)
            )

        if "ER_10" not in data.columns or data["ER_10"].isna().all():
            cambio_neto_10 = (close - close.shift(10)).abs()
            volatilidad_10 = close.diff().abs().rolling(10, min_periods=5).sum().replace(0, np.nan)
            data["ER_10"] = (cambio_neto_10 / volatilidad_10).clip(lower=0.0, upper=1.0).fillna(0.5)

        if bool(getattr(self, "ignorar_saltos_indicadores", False)):
            from market_data import YFinanceMultiTimeframeHandler

            data = YFinanceMultiTimeframeHandler.aplicar_indicadores_sin_saltos(data)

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
        cols_est = ("E1_ORB", "E2_VWAP", "E3_ST", "E4_SQZ", "E5_VOL", "E6_PB")
        min_velas_est = 4 if es_swing else 12
        if df_marco is None or len(df_marco) < min_velas_est:
            return {**{k: "NEUTRAL" for k in cols_est}, "Setup": "-", "Est_Neto": 0}

        ultima = df_marco.iloc[-1]
        previa = df_marco.iloc[-2]
        apertura = float(ultima["Open"])
        cierre = float(ultima["Close"])
        cierre_prev = float(previa["Close"])
        open_prev = float(previa["Open"])
        vwap = float(ultima["VWAP"])
        ema9 = float(ultima["EMA_9"])
        ema21 = float(ultima["EMA_21"])
        st_dir = int(ultima["ST_Dir"])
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

        anat = self._anatomia_vela(ultima)
        exigir_calidad_vela = bool(getattr(self, "filtro_calidad_vela", True))
        vela_long_ok = (not exigir_calidad_vela) or (
            anat["pos_cierre"] >= 0.45 and anat["mecha_sup_pct"] <= 0.52
        )
        vela_short_ok = (not exigir_calidad_vela) or (
            anat["pos_cierre"] <= 0.55 and anat["mecha_inf_pct"] <= 0.52
        )
        cuerpo_ok = (not exigir_calidad_vela) or (anat["ratio_cuerpo"] >= 0.20)

        umbral_ruptura_ok = (not self.filtros_combustible_activos) or (
            rvol_vela >= self.rvol_min_ruptura
        )

        # Criptos y divisas no tienen apertura de la bolsa: su ruptura es la del canal también en intradía (`pares.confluencia`).
        if es_swing or getattr(self, "ruptura_por_canal", False):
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
                if cierre > max_canal and vela_long_ok:
                    e1_ruptura = 1
                elif cierre < min_canal and vela_short_ok:
                    e1_ruptura = -1
        else:
            orb_ok = (orb_high is not None and orb_low is not None) and (
                (not self.filtros_combustible_activos)
                or (rango_orb_pct >= self.rango_orb_min_pct)
            )
            e1_ruptura = 0
            if orb_ok and umbral_ruptura_ok:
                if cierre > orb_high and vela_long_ok:
                    e1_ruptura = 1
                elif cierre < orb_low and vela_short_ok:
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

        sqz_actual = bool(ultima.get("Squeeze_On", False))
        sqz_reciente = (
            bool(df_marco["Squeeze_On"].iloc[-6:-1].any())
            if "Squeeze_On" in df_marco.columns
            else False
        )
        mom_actual = float(ultima.get("Squeeze_Mom", 0.0))
        mom_prev = float(previa.get("Squeeze_Mom", 0.0))
        bbw_prev = float(previa["BB_Width"])

        squeeze_liberado = sqz_reciente and (not sqz_actual)
        expansion_vol = (sqz_reciente or bbw_prev <= bbw_med) and (
            bbw > bbw_prev * 1.05
        )

        e4_sqz = 0
        if (squeeze_liberado or expansion_vol) and umbral_ruptura_ok:
            if mom_actual > 0.0 and mom_actual > mom_prev and vela_long_ok:
                e4_sqz = 1
            elif mom_actual < 0.0 and mom_actual < mom_prev and vela_short_ok:
                e4_sqz = -1

        e5_vol = 0
        # Sin volumen real (divisas) no vota: solo repetiría el impulso que ya mira E2.
        if getattr(self, "voto_volumen", True) and umbral_ruptura_ok and cuerpo_ok:
            if cierre > apertura and cierre > cierre_prev and vela_long_ok:
                e5_vol = 1
            elif cierre < apertura and cierre < cierre_prev and vela_short_ok:
                e5_vol = -1

        # E6_PB: Setup de Pullback saludable a VWAP / EMA_9 / EMA_21 con rechazo y recuperación
        atr_val = float(ultima.get("ATR_14", ultima.get("ATR", 0.0)))
        ext_atr = float(ultima.get("Ext_VWAP_ATR", 0.0))
        low_act = float(ultima["Low"])
        high_act = float(ultima["High"])
        low_prev = float(previa["Low"])
        high_prev = float(previa["High"])
        rvol_pb_ok = (not self.filtros_combustible_activos) or (
            rvol_vela >= self.rvol_min_senal
        )
        e6_pb = 0
        if atr_val > 0.0 and rvol_pb_ok:
            zona_top = max(vwap, ema9, ema21)
            zona_bot = min(vwap, ema9, ema21)
            if (
                ema9 > ema21
                and st_dir == 1
                and cierre > vwap
                and cierre > apertura
                and cierre > max(vwap, ema9)
                and 0.0 <= ext_atr <= 1.80
                and anat["pos_cierre"] >= 0.60
                and anat["mecha_sup_pct"] <= 0.35
            ):
                low_reciente = min(low_act, low_prev)
                toco_soporte = (
                    (zona_bot - 0.50 * atr_val)
                    <= low_reciente
                    <= (zona_top + 0.35 * atr_val)
                )
                hubo_retroceso = (
                    (cierre_prev < open_prev)
                    or (low_act <= ema9 + 0.25 * atr_val)
                    or (low_act <= vwap + 0.25 * atr_val)
                )
                if toco_soporte and hubo_retroceso:
                    e6_pb = 1
            elif (
                ema9 < ema21
                and st_dir == -1
                and cierre < vwap
                and cierre < apertura
                and cierre < min(vwap, ema9)
                and -1.80 <= ext_atr <= 0.0
                and anat["pos_cierre"] <= 0.40
                and anat["mecha_inf_pct"] <= 0.35
            ):
                high_reciente = max(high_act, high_prev)
                toco_resist = (
                    (zona_bot - 0.35 * atr_val)
                    <= high_reciente
                    <= (zona_top + 0.50 * atr_val)
                )
                hubo_retroceso = (
                    (cierre_prev > open_prev)
                    or (high_act >= ema9 - 0.25 * atr_val)
                    or (high_act >= vwap - 0.25 * atr_val)
                )
                if toco_resist and hubo_retroceso:
                    e6_pb = -1

        est_neto = e1_ruptura + e2_tend + e3_st + e4_sqz + e5_vol + e6_pb
        if e6_pb != 0 and (est_neto * e6_pb >= 0):
            setup_tipo = "PULLBACK"
        elif e4_sqz != 0 and (est_neto * e4_sqz >= 0):
            setup_tipo = "SQUEEZE"
        elif e1_ruptura != 0 and (est_neto * e1_ruptura >= 0):
            setup_tipo = "RUPTURA"
        elif est_neto != 0:
            setup_tipo = "TENDENCIA"
        else:
            setup_tipo = "-"

        return {
            "E1_ORB": self._etiqueta_estrategia(e1_ruptura),
            "E2_VWAP": self._etiqueta_estrategia(e2_tend),
            "E3_ST": self._etiqueta_estrategia(e3_st),
            "E4_SQZ": self._etiqueta_estrategia(e4_sqz),
            "E5_VOL": self._etiqueta_estrategia(e5_vol),
            "E6_PB": self._etiqueta_estrategia(e6_pb),
            "Setup": setup_tipo,
            "Est_Neto": est_neto,
        }

    @classmethod
    def _evaluar_indicadores(
        cls, df_marco: pd.DataFrame, es_swing: bool = False, ticker: str = ""
    ) -> dict:
        if df_marco is None or len(df_marco) < 3:
            return {}

        clase = pares.clase(ticker)

        def _r(precio: float) -> float:
            return round(precio, 12 if clase else 2)

        ultima = df_marco.iloc[-1]
        previa = df_marco.iloc[-2]
        cierre = float(ultima["Close"])
        vwap = float(ultima["VWAP"])
        ema9 = float(ultima["EMA_9"])
        ema21 = float(ultima["EMA_21"])
        st_dir = int(ultima["ST_Dir"])
        rsi = float(ultima["RSI"])
        adx = float(ultima["ADX"])
        adx_prev = float(previa["ADX"])
        plus_di = float(ultima.get("Plus_DI", 0.0))
        minus_di = float(ultima.get("Minus_DI", 0.0))
        cmf = float(ultima["CMF"])
        bb_pct = float(ultima["BB_PctB"])
        rvol_val = float(ultima["RVOL_Vela"])
        atr_val = float(ultima.get("ATR_14", ultima.get("ATR", 0.0)))
        ext_vwap_atr = float(ultima.get("Ext_VWAP_ATR", 0.0))
        ext_vwap_sigma = float(ultima.get("Ext_VWAP_Sigma", 0.0))
        vwap_std = float(ultima.get("VWAP_Std", 0.0))
        chop_14 = float(ultima.get("CHOP_14", 50.0))
        er_10 = float(ultima.get("ER_10", 0.5))
        regimen = cls._clasificar_regimen(chop_14, adx, er_10)
        anat = cls._anatomia_vela(ultima)

        i1_ema = 1 if ema9 > ema21 else (-1 if ema9 < ema21 else 0)
        adx_fuerte = (adx >= 25.0) or (adx >= 20.0 and adx > adx_prev)
        if adx_fuerte and (plus_di - minus_di) >= 2.0:
            i2_adx = 1
        elif adx_fuerte and (minus_di - plus_di) >= 2.0:
            i2_adx = -1
        else:
            i2_adx = 0
        i3_rsi = 1 if rsi > 55 else (-1 if rsi < 45 else 0)
        i4_bb = 1 if bb_pct > 0.6 else (-1 if bb_pct < 0.4 else 0)

        ind_neto = i1_ema + i2_adx + i3_rsi + i4_bb
        etiqueta_tiempo = (
            ultima.name.strftime("%Y-%m-%d") if es_swing else ultima.name.strftime("%H:%M")
        )

        return {
            "Hora_NY": etiqueta_tiempo,
            "Precio": _r(cierre),
            "Volumen": int(ultima["Volume"]),
            "RVOL": round(rvol_val, 2),
            "VWAP": _r(vwap),
            "EMA_9": _r(ema9),
            "EMA_21": _r(ema21),
            "SuperTrend": "ALCISTA" if st_dir == 1 else "BAJISTA",
            "BB_%B": round(bb_pct, 2),
            "RSI_Val": round(rsi, 1),
            "ADX_Val": round(adx, 1),
            "Plus_DI": round(plus_di, 1),
            "Minus_DI": round(minus_di, 1),
            "CMF_Val": round(cmf, 3),
            "ATR": round(float(ultima.get("ATR", atr_val)), 12 if clase else 4),
            "Ext_ATR": round(ext_vwap_atr, 2),
            "Ext_Sigma": round(ext_vwap_sigma, 2),
            "VWAP_Std": round(vwap_std, 12 if clase else 4),
            "CHOP_14": round(chop_14, 1),
            "ER_10": round(er_10, 2),
            "Regimen": regimen,
            "Cierre_Vela_%": round(anat["pos_cierre"] * 100.0, 1),
            "Mecha_Sup_%": round(anat["mecha_sup_pct"] * 100.0, 1),
            "Mecha_Inf_%": round(anat["mecha_inf_pct"] * 100.0, 1),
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

        # Criptos, divisas y futuros: desde que empieza su propio día (`Dia_Propio`), no a medianoche de NY.
        col = "Dia_Propio" if "Dia_Propio" in df_marco.columns and df_marco["Dia_Propio"].notna().all() else "Fecha"
        fechas = (
            df_marco[col]
            if col in df_marco.columns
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