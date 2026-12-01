import pandas as pd
import numpy as np


class MultiTimeframeIntradayAdvisor:
    """Evalúa confluencia técnica bidireccional ponderada (rango estrictamente [-8.0, +8.0])."""

    def __init__(
        self,
        capital: float = 25000.0,
        riesgo_pct: float = 0.01,
        ratio_rr: float = 2.0,
        umbral_veredicto: float = 5.60,
    ):
        self.capital = capital
        self.riesgo_pct = riesgo_pct
        self.ratio_rr = ratio_rr
        self.umbral_veredicto = umbral_veredicto

    @staticmethod
    def _etiqueta_estrategia(voto: int) -> str:
        return "LONG" if voto > 0 else ("SHORT" if voto < 0 else "NEUTRAL")

    @staticmethod
    def _etiqueta_indicador(voto: int) -> str:
        return "ALCISTA" if voto > 0 else ("BAJISTA" if voto < 0 else "NEUTRAL")

    @staticmethod
    def _asegurar_indicadores(df: pd.DataFrame) -> pd.DataFrame:
        """Garantiza que todas las columnas técnicas existan y estén calculadas con fórmulas estándar."""
        data = df.copy()
        close = data["Close"].astype(float)
        high = data["High"].astype(float)
        low = data["Low"].astype(float)
        vol = data["Volume"].astype(float)

        # EMAs 9 y 21
        if "EMA_9" not in data.columns or data["EMA_9"].isna().all():
            data["EMA_9"] = close.ewm(span=9, adjust=False).mean()
        if "EMA_21" not in data.columns or data["EMA_21"].isna().all():
            data["EMA_21"] = close.ewm(span=21, adjust=False).mean()

        # VWAP intradía (reiniciado por día)
        if "VWAP" not in data.columns or data["VWAP"].isna().all():
            tp = (high + low + close) / 3.0
            fechas = data["Fecha"] if "Fecha" in data.columns else data.index.date
            pv = (tp * vol).groupby(fechas).cumsum()
            vv = vol.groupby(fechas).cumsum().replace(0, np.nan)
            data["VWAP"] = (pv / vv).fillna(close)

        # RSI (14) suavizado de Wilder
        if "RSI" not in data.columns or data["RSI"].isna().all():
            delta = close.diff()
            gain = delta.clip(lower=0.0).ewm(alpha=1 / 14, min_periods=14, adjust=False).mean()
            loss = (-delta.clip(upper=0.0)).ewm(alpha=1 / 14, min_periods=14, adjust=False).mean()
            rs = gain / loss.replace(0, np.nan)
            data["RSI"] = (100.0 - (100.0 / (1.0 + rs))).fillna(50.0)

        # ATR (14)
        prev_close = close.shift(1)
        tr = pd.concat(
            [(high - low), (high - prev_close).abs(), (low - prev_close).abs()],
            axis=1,
        ).max(axis=1)
        atr14 = tr.ewm(alpha=1 / 14, min_periods=14, adjust=False).mean().bfill()
        if "ATR" not in data.columns or data["ATR"].isna().all():
            data["ATR"] = atr14

        # ADX (14) de Wilder
        if "ADX" not in data.columns or data["ADX"].isna().all():
            up_move = high.diff()
            down_move = -low.diff()
            plus_dm = np.where((up_move > down_move) & (up_move > 0), up_move, 0.0)
            minus_dm = np.where((down_move > up_move) & (down_move > 0), down_move, 0.0)
            plus_di = 100.0 * pd.Series(plus_dm, index=data.index).ewm(alpha=1 / 14, adjust=False).mean() / atr14.replace(0, np.nan)
            minus_di = 100.0 * pd.Series(minus_dm, index=data.index).ewm(alpha=1 / 14, adjust=False).mean() / atr14.replace(0, np.nan)
            dx = (100.0 * (plus_di - minus_di).abs() / (plus_di + minus_di).replace(0, np.nan)).fillna(0.0)
            data["ADX"] = dx.ewm(alpha=1 / 14, adjust=False).mean().fillna(20.0)

        # CMF (20) - Chaikin Money Flow
        if "CMF" not in data.columns or data["CMF"].isna().all():
            rango = (high - low).replace(0, np.nan)
            mf_mult = ((close - low) - (high - close)) / rango
            mf_vol = mf_mult.fillna(0.0) * vol
            data["CMF"] = (mf_vol.rolling(20, min_periods=5).sum() / vol.rolling(20, min_periods=5).sum().replace(0, np.nan)).fillna(0.0)

        # Bollinger Bands (20, 2) -> %B y Ancho de Banda (BBW)
        sma20 = close.rolling(20, min_periods=5).mean()
        std20 = close.rolling(20, min_periods=5).std().fillna(0.0)
        bb_u = sma20 + 2.0 * std20
        bb_l = sma20 - 2.0 * std20
        if "BB_PctB" not in data.columns or data["BB_PctB"].isna().all():
            data["BB_PctB"] = ((close - bb_l) / (bb_u - bb_l).replace(0, np.nan)).fillna(0.5)
        data["BB_Width"] = ((bb_u - bb_l) / sma20.replace(0, np.nan)).fillna(0.0)

        # Volumen Relativo de la vela (RVOL_Vela)
        data["RVOL_Vela"] = (vol / vol.rolling(20, min_periods=5).mean().replace(0, np.nan)).fillna(1.0)

        # SuperTrend (10, 3.0)
        if "ST_Dir" not in data.columns or data["ST_Dir"].isna().all():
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

    @classmethod
    def _evaluar_estrategias(cls, df_marco: pd.DataFrame, df_5m: pd.DataFrame, alpha_pct: float) -> dict:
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
        rvol_vela = float(ultima["RVOL_Vela"])

        # E1_ORB: Ruptura confirmada del rango de apertura (09:30 - 09:44 NY)
        e1_orb = 0
        if df_5m is not None and not df_5m.empty:
            fechas_5m = df_5m["Fecha"] if "Fecha" in df_5m.columns else pd.Series(df_5m.index.date, index=df_5m.index)
            ultima_fecha = fechas_5m.max()
            orb_df = df_5m[fechas_5m == ultima_fecha].between_time("09:30", "09:44")
            if not orb_df.empty:
                orb_h = float(orb_df["High"].max())
                orb_l = float(orb_df["Low"].min())
                if cierre > orb_h:
                    e1_orb = 1
                elif cierre < orb_l:
                    e1_orb = -1

        # E2_VWAP: Aceptación institucional sobre/bajo VWAP con vela direccional
        e2_vwap = 0
        if cierre > vwap and cierre >= apertura and ema9 > ema21:
            e2_vwap = 1
        elif cierre < vwap and cierre <= apertura and ema9 < ema21:
            e2_vwap = -1

        # E3_ST: Continuación / Pullback en tendencia SuperTrend alineada con EMA9
        e3_st = 0
        if st_dir == 1 and cierre > ema9 and ema9 > ema21:
            e3_st = 1
        elif st_dir == -1 and cierre < ema9 and ema9 < ema21:
            e3_st = -1

        # E4_SQZ: Ruptura de compresión Bollinger con impulso RSI
        e4_sqz = 0
        if float(previa["BB_Width"]) <= bbw_med or bbw > float(previa["BB_Width"]):
            if bb_pct > 0.80 and rsi > 55:
                e4_sqz = 1
            elif bb_pct < 0.20 and rsi < 45:
                e4_sqz = -1

        # E5_ADX: Aceleración de fuerza direccional (ADX > 20 y subiendo)
        e5_adx = 0
        if adx > 20 and adx > adx_prev:
            e5_adx = 1 if (cierre > ema21 and ema9 > ema21) else (-1 if (cierre < ema21 and ema9 < ema21) else 0)

        # E6_CMF: Acumulación / Distribución institucional con ruptura de cierre previo
        e6_cmf = 1 if (cmf > 0.06 and cierre > float(previa["Close"])) else (
            -1 if (cmf < -0.06 and cierre < float(previa["Close"])) else 0
        )

        # E7_VOL: Expansión de volumen intradía (>1.25x media) con cuerpo direccional
        e7_vol = 0
        if rvol_vela >= 1.25:
            if cierre > apertura and cierre > float(previa["Close"]):
                e7_vol = 1
            elif cierre < apertura and cierre < float(previa["Close"]):
                e7_vol = -1

        # E8_RS: Liderazgo o debilidad relativa sostenida
        e8_rs = 1 if (alpha_pct > 0.25 and cierre > vwap) else (-1 if (alpha_pct < -0.25 and cierre < vwap) else 0)

        est_neto = e1_orb + e2_vwap + e3_st + e4_sqz + e5_adx + e6_cmf + e7_vol + e8_rs
        return {
            "E1_ORB": cls._etiqueta_estrategia(e1_orb),
            "E2_VWAP": cls._etiqueta_estrategia(e2_vwap),
            "E3_ST": cls._etiqueta_estrategia(e3_st),
            "E4_SQZ": cls._etiqueta_estrategia(e4_sqz),
            "E5_ADX": cls._etiqueta_estrategia(e5_adx),
            "E6_CMF": cls._etiqueta_estrategia(e6_cmf),
            "E7_VOL": cls._etiqueta_estrategia(e7_vol),
            "E8_RS": cls._etiqueta_estrategia(e8_rs),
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
        """Calcula el cambio porcentual solo desde la apertura de la sesión de hoy."""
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
        self, datos_mtf: dict, tickers: list[str], marco: str = "5m"
    ) -> tuple[pd.DataFrame, pd.DataFrame]:
        filas_ind = []
        filas_est = []

        ret_spy = self._retorno_sesion_hoy(datos_mtf["SPY"][marco]) if ("SPY" in datos_mtf and marco in datos_mtf["SPY"]) else 0.0

        for ticker in tickers:
            if ticker not in datos_mtf or marco not in datos_mtf[ticker]:
                continue

            df_raw = datos_mtf[ticker][marco]
            if df_raw.empty or len(df_raw) < 20:
                continue

            df_m = self._asegurar_indicadores(df_raw)
            df_5m = self._asegurar_indicadores(datos_mtf[ticker]["5m"]) if "5m" in datos_mtf[ticker] else df_m

            ret_tk = self._retorno_sesion_hoy(df_m)
            # Para SPY mide su propio rendimiento intradía; para el resto mide Alpha vs SPY
            alpha_pct = round((ret_tk * 100) if ticker == "SPY" else ((ret_tk - ret_spy) * 100), 2)

            ind = self._evaluar_indicadores(df_m, alpha_pct)
            est = self._evaluar_estrategias(df_m, df_5m, alpha_pct)

            # Flujo institucional discreto {-1, 0, +1} para tabla y continuo [-1, +1] para evitar saltos bruscos
            comp_cmf = float(np.clip(ind["CMF_Val"] / 0.12, -1.0, 1.0))
            comp_alp = float(np.clip(alpha_pct / 0.60, -1.0, 1.0))
            flujo_continuo = 0.60 * comp_cmf + 0.40 * comp_alp

            flujo_inst = 1 if flujo_continuo >= 0.25 else (-1 if flujo_continuo <= -0.25 else 0)

            # Promedio ponderado suavizado estrictamente en [-8.00, +8.00]:
            # 50% Estrategias + 30% Indicadores + 20% Flujo Institucional
            score_ponderado = (
                (0.50 * est["Est_Neto"])
                + (0.30 * ind["Ind_Neto"])
                + (0.20 * (flujo_continuo * 8.0))
            )
            score_total = round(float(np.clip(score_ponderado, -8.0, 8.0)), 2)

            precio = float(df_m["Close"].iloc[-1])
            atr = float(df_m["ATR"].iloc[-1])
            riesgo_usd = self.capital * self.riesgo_pct
            stop_dist = max(atr * 1.5, precio * 0.002)

            # Clasificación estricta en 3 estados usando el umbral parametrizado desde la UI
            if score_total >= self.umbral_veredicto:
                veredicto = "COMPRA"
                acciones = int(riesgo_usd // stop_dist)
                sl = round(precio - stop_dist, 2)
                tp = round(precio + stop_dist * self.ratio_rr, 2)
            elif score_total <= -self.umbral_veredicto:
                veredicto = "VENTA"
                acciones = int(riesgo_usd // stop_dist)
                sl = round(precio + stop_dist, 2)
                tp = round(precio - stop_dist * self.ratio_rr, 2)
            else:
                veredicto = "ESPERAR / NEUTRAL"
                acciones = 0
                sl = np.nan
                tp = np.nan

            filas_ind.append({
                "Ticker": ticker,
                "Marco": marco,
                **ind,
                "Alpha_%": alpha_pct,
            })

            filas_est.append({
                "Ticker": ticker,
                "Marco": marco,
                **est,
                "Ind_Neto": ind["Ind_Neto"],
                "Flujo_Inst": flujo_inst,
                "Score_Total": score_total,
                "Acciones": acciones,
                "SL": sl,
                "TP": tp,
                "Veredicto": veredicto,
            })

        return pd.DataFrame(filas_ind), pd.DataFrame(filas_est)