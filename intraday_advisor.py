from datetime import datetime
import numpy as np
import pandas as pd
import config


class MultiTimeframeIntradayAdvisor:
    """Evalúa confluencia técnica bidireccional ponderada (rango estrictamente [-10.0, +10.0])."""

    MARCOS_INTRADIA = ("5m", "15m", "1h")
    MARCOS_SWING = ("4h", "1D", "1W")
    MARCOS_VALIDOS = ("5m", "15m", "1h", "4h", "1D", "1W")
    MODOS_BUSQUEDA_1D_VALIDOS = ("Solo compras", "Solo ventas")

    def __init__(
            self,
            capital: float = 25000.0,
            riesgo_pct: float = 0.01,
            ratio_rr: float = 2.0,
            umbral_veredicto: float = 7.00,
            filtros_combustible_activos: bool = False,
            rvol_min_senal: float = getattr(config, "RVOL_MIN_SENAL", 1.10),
            rvol_min_ruptura: float = getattr(config, "RVOL_MIN_RUPTURA", 1.25),
            rango_orb_min_pct: float = getattr(config, "RANGO_ORB_MIN_PCT", 0.25),
            exigir_alineacion_mtf: bool = getattr(config, "EXIGIR_ALINEACION_MTF", True),
            marcos_consenso_mtf: list[str] | tuple[str, ...] | None = getattr(
                config, "MARCOS_CONSENSO_MTF", ["5m", "15m", "1h"]
            ),
            busqueda_direccional_1d: bool = getattr(config, "BUSQUEDA_DIRECCIONAL_1D", False),
            modo_busqueda_1d: str = getattr(config, "MODO_BUSQUEDA_1D", "Solo compras"),
            consenso_mtf_estricto: bool = getattr(config, "CONSENSO_MTF_ESTRICTO", True),
            ponderacion_personalizada_activa: bool = getattr(config, "PONDERACION_PERSONALIZADA_ACTIVA", False),
            peso_estrategias: float = getattr(config, "PESO_ESTRATEGIAS", 0.50),
            peso_indicadores: float = getattr(config, "PESO_INDICADORES", 0.30),
            peso_flujo: float = getattr(config, "PESO_FLUJO", 0.20),
            modo_macro: str = getattr(config, "MODO_MACRO", "NORMAL"),
            sesgo_macro: str = getattr(config, "SESGO_MACRO", "NEUTRAL"),
            bloquear_evento_macro: bool = getattr(config, "BLOQUEAR_EVENTO_MACRO", False),
            ventana_macro_min: int = getattr(config, "VENTANA_MACRO_MIN", 15),
            mult_evento_macro: float = getattr(config, "MULT_EVENTO_MACRO", 0.65),
            eventos_macro: list[dict] | pd.DataFrame | None = None,
            pausa_inmediata_noticia: bool = False,
            alcance_pausa_noticia: str = "Todos los activos",
            tickers_pausa_noticia: str = "",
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
        self.marcos_consenso_mtf = self._normalizar_marcos_consenso(marcos_consenso_mtf)
        self.consenso_mtf_estricto = bool(consenso_mtf_estricto)
        self.ponderacion_personalizada_activa = bool(ponderacion_personalizada_activa)
        self.peso_estrategias = float(peso_estrategias)
        self.peso_indicadores = float(peso_indicadores)
        self.peso_flujo = float(peso_flujo)
        self.modo_macro = str(modo_macro).strip().upper()
        self.sesgo_macro = str(sesgo_macro).strip().upper()
        self.bloquear_evento_macro = bool(bloquear_evento_macro)
        self.ventana_macro_min = max(1, int(ventana_macro_min))
        self.mult_evento_macro = float(np.clip(mult_evento_macro, 0.25, 1.25))
        self.eventos_macro = eventos_macro
        self.pausa_inmediata_noticia = bool(pausa_inmediata_noticia)
        self.alcance_pausa_noticia = str(alcance_pausa_noticia).strip()
        self.tickers_pausa_noticia = str(tickers_pausa_noticia).strip().upper()
        self.busqueda_direccional_1d = bool(busqueda_direccional_1d)
        modo_limpio = str(modo_busqueda_1d).strip()
        self.modo_busqueda_1d = (
            modo_limpio if modo_limpio in self.MODOS_BUSQUEDA_1D_VALIDOS else "Solo compras"
        )

    @classmethod
    def estilo_de_marco(cls, marco: str) -> str:
        return "Swing Trading" if str(marco) in cls.MARCOS_SWING else "Day Trading"

    @classmethod
    def _normalizar_marcos_consenso(
            cls, marcos: list[str] | tuple[str, ...] | None
    ) -> list[str]:
        if marcos is None:
            return list(cls.MARCOS_INTRADIA)
        return [m for m in cls.MARCOS_VALIDOS if m in set(marcos)]

    def _obtener_pesos_efectivos(self) -> tuple[float, float, float]:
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
    def _direccion_clara_1d(df_1d: pd.DataFrame | None) -> int:
        """Devuelve 1 si hay tendencia alcista clara en 1D, -1 si bajista clara, o 0 si no la hay."""
        if df_1d is None or df_1d.empty or len(df_1d) < 5:
            return 0
        cols_requeridas = {"Open", "High", "Low", "Close", "Volume"}
        if not cols_requeridas.issubset(df_1d.columns):
            return 0

        data = df_1d.copy()
        close = data["Close"].astype(float)
        ema9 = close.ewm(span=9, adjust=False).mean()
        ema21 = close.ewm(span=21, adjust=False).mean()

        c_last = float(close.iloc[-1])
        e9_last = float(ema9.iloc[-1])
        e21_last = float(ema21.iloc[-1])

        if c_last > e21_last and e9_last > e21_last:
            return 1
        if c_last < e21_last and e9_last < e21_last:
            return -1
        return 0

    def evaluar_filtro_1d(self, df_1d: pd.DataFrame | None) -> dict:
        dir_1d = self._direccion_clara_1d(df_1d)
        bloquear_venta = False
        bloquear_compra = False
        motivo_bloqueo = ""

        if self.busqueda_direccional_1d:
            if self.modo_busqueda_1d == "Solo compras" and dir_1d != 1:
                bloquear_venta = True
                bloquear_compra = True
                motivo_bloqueo = "Bloqueo 1D (Solo compras): 1D no es alcista claro"
            elif self.modo_busqueda_1d == "Solo ventas" and dir_1d != -1:
                bloquear_compra = True
                bloquear_venta = True
                motivo_bloqueo = "Bloqueo 1D (Solo ventas): 1D no es bajista claro"

        return {
            "dir_1d": dir_1d,
            "bloquear_compra": bloquear_compra,
            "bloquear_venta": bloquear_venta,
            "motivo_bloqueo_1d": motivo_bloqueo,
        }

    def aplicar_filtro_1d_a_senal(self, senal: str, df_1d: pd.DataFrame | None) -> tuple[str, dict]:
        """
        Si corresponde según el ajuste y la dirección 1D, anula la señal ('NEUTRAL' / 'ESPERA')
        y devuelve también el detalle del filtro.
        """
        estado = self.evaluar_filtro_1d(df_1d)
        senal_norm = str(senal).strip().upper()

        if senal_norm in ("VENTA", "SHORT", "SELL") and estado["bloquear_venta"]:
            return "NEUTRAL", estado
        if senal_norm in ("COMPRA", "LONG", "BUY") and estado["bloquear_compra"]:
            return "NEUTRAL", estado

        return senal, estado

    @staticmethod
    def construir_desglose_bloques(est_val: float, ind_val: float, flujo_val: float) -> dict:
        """Calcula porcentajes (suma 100%) y una sola columna compacta con los 3 porcentajes."""
        e = float(est_val)
        i = float(ind_val)
        f = float(flujo_val)

        total_abs = abs(e) + abs(i) + abs(f)
        if total_abs <= 1e-9:
            p_est = p_ind = p_flujo = 0.0
        else:
            p_est = (abs(e) / total_abs) * 100.0
            p_ind = (abs(i) / total_abs) * 100.0
            p_flujo = (abs(f) / total_abs) * 100.0

        resumen = f"Est: {p_est:.1f}% | Ind: {p_ind:.1f}% | Flujo: {p_flujo:.1f}%"

        return {
            "pct_estrategias": round(p_est, 1),
            "pct_indicadores": round(p_ind, 1),
            "pct_flujo": round(p_flujo, 1),
            "desglose_texto": resumen,
        }

    @staticmethod
    def _calcular_pct_sesgo_sin_tope(score_base: float, factor_mtf: float, mult_macro: float) -> str:
        """Porcentaje de variación del entorno (MTF + Contexto) antes del clip en [-10, +10]."""
        base = float(score_base or 0.0)
        if abs(base) <= 1e-9:
            return "0.0%"
        factor_conjunto = float(factor_mtf or 1.0) * float(mult_macro or 1.0)
        pct = (factor_conjunto - 1.0) * 100.0
        if abs(pct) < 1e-9:
            return "0.0%"
        return f"{pct:+.1f}%"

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
                gain = delta.clip(lower=0.0).ewm(alpha=1 / 14, min_periods=3, adjust=False).mean()
                loss = (-delta.clip(upper=0.0)).ewm(alpha=1 / 14, min_periods=3, adjust=False).mean()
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

        if "ADX" not in data.columns or data["ADX"].isna().all():
            if "ADX_14" in data.columns and not data["ADX_14"].isna().all():
                data["ADX"] = data["ADX_14"].astype(float)
            else:
                up_move = high.diff()
                down_move = -low.diff()
                plus_dm = np.where((up_move > down_move) & (up_move > 0), up_move, 0.0)
                minus_dm = np.where((down_move > up_move) & (down_move > 0), down_move, 0.0)
                plus_di = 100.0 * pd.Series(plus_dm, index=data.index).ewm(alpha=1 / 14,
                                                                           adjust=False).mean() / atr14.replace(0,
                                                                                                                np.nan)
                minus_di = 100.0 * pd.Series(minus_dm, index=data.index).ewm(alpha=1 / 14,
                                                                             adjust=False).mean() / atr14.replace(0,
                                                                                                                  np.nan)
                dx = (100.0 * (plus_di - minus_di).abs() / (plus_di + minus_di).replace(0, np.nan)).fillna(0.0)
                data["ADX"] = dx.ewm(alpha=1 / 14, adjust=False).mean().fillna(20.0)

        if "CMF" not in data.columns or data["CMF"].isna().all():
            if "CMF_20" in data.columns and not data["CMF_20"].isna().all():
                data["CMF"] = data["CMF_20"].astype(float)
            else:
                rango = (high - low).replace(0, np.nan)
                mf_mult = ((close - low) - (high - close)) / rango
                mf_vol = mf_mult.fillna(0.0) * vol
                data["CMF"] = (mf_vol.rolling(20, min_periods=2).sum() / vol.rolling(20, min_periods=2).sum().replace(0,
                                                                                                                      np.nan)).fillna(
                    0.0)

        sma20 = close.rolling(20, min_periods=3).mean()
        std20 = close.rolling(20, min_periods=3).std().fillna(0.0)
        bb_u = sma20 + 2.0 * std20
        bb_l = sma20 - 2.0 * std20
        if "BB_PctB" not in data.columns or data["BB_PctB"].isna().all():
            data["BB_PctB"] = ((close - bb_l) / (bb_u - bb_l).replace(0, np.nan)).fillna(0.5)
        data["BB_Width"] = ((bb_u - bb_l) / sma20.replace(0, np.nan)).fillna(0.0)

        if "Squeeze_Mom" not in data.columns or data["Squeeze_Mom"].isna().all():
            kc_mid = close.ewm(span=20, adjust=False).mean()
            highest_20 = high.rolling(20, min_periods=3).max()
            lowest_20 = low.rolling(20, min_periods=3).min()
            donchian_mid = (highest_20 + lowest_20) / 2.0
            data["Squeeze_Mom"] = (close - (donchian_mid + kc_mid) / 2.0).fillna(0.0)

        if "RVOL" not in data.columns or data["RVOL"].isna().all():
            data["RVOL"] = (vol / vol.rolling(20, min_periods=2).mean().replace(0, np.nan)).fillna(1.0)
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

    @staticmethod
    def _metricas_orb_5m(df_5m: pd.DataFrame) -> tuple[float | None, float | None, float]:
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
        if df_marco is None or df_marco.empty:
            return 0
        ultima = df_marco.iloc[-1]
        for col in ("Close", "VWAP", "EMA_9", "EMA_21", "ST_Dir"):
            if col not in ultima.index or pd.isna(ultima[col]):
                return 0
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

    @classmethod
    def _resumen_grupo_mtf(
            cls,
            dirs_por_marco: dict[str, int],
            marcos_grupo_habilitados: list[str],
    ) -> str:
        total_m = len(marcos_grupo_habilitados)
        if total_m == 0:
            return "-"
        dirs_sel = [dirs_por_marco.get(m, 0) for m in marcos_grupo_habilitados]
        coincidencias_long = sum(1 for d in dirs_sel if d == 1)
        coincidencias_short = sum(1 for d in dirs_sel if d == -1)

        if coincidencias_long > coincidencias_short and coincidencias_long > 0:
            return f"{coincidencias_long}/{total_m} LONG"
        if coincidencias_short > coincidencias_long and coincidencias_short > 0:
            return f"{coincidencias_short}/{total_m} SHORT"
        return f"0/{total_m} MIXTO"

    def _evaluar_alineacion_mtf(
            self,
            dfs_por_marco: dict[str, pd.DataFrame | None],
            marcos_elegidos: list[str] | None = None,
    ) -> dict:
        dirs_por_marco = {m: self._dir_marco(dfs_por_marco.get(m)) for m in self.MARCOS_VALIDOS}
        activos = self._normalizar_marcos_consenso(
            marcos_elegidos if marcos_elegidos is not None else self.marcos_consenso_mtf
        )

        corto_habilitados = [m for m in self.MARCOS_INTRADIA if m in activos]
        largo_habilitados = [m for m in self.MARCOS_SWING if m in activos]

        mtf_corto = self._resumen_grupo_mtf(dirs_por_marco, corto_habilitados)
        mtf_largo = self._resumen_grupo_mtf(dirs_por_marco, largo_habilitados)

        total_m = len(activos)
        dirs_sel = [dirs_por_marco[m] for m in activos]

        coincidencias_long = sum(1 for d in dirs_sel if d == 1)
        coincidencias_short = sum(1 for d in dirs_sel if d == -1)

        if total_m == 0:
            texto = "-"
            dir_dominante = 0
            acuerdo_long = False
            acuerdo_short = False
        else:
            if coincidencias_long > coincidencias_short and coincidencias_long > 0:
                texto = f"{coincidencias_long}/{total_m} LONG"
                dir_dominante = 1
            elif coincidencias_short > coincidencias_long and coincidencias_short > 0:
                texto = f"{coincidencias_short}/{total_m} SHORT"
                dir_dominante = -1
            else:
                texto = f"0/{total_m} MIXTO"
                dir_dominante = 0

            if self.consenso_mtf_estricto:
                acuerdo_long = (coincidencias_long == total_m) and (coincidencias_short == 0)
                acuerdo_short = (coincidencias_short == total_m) and (coincidencias_long == 0)
            else:
                min_mayoria = (total_m // 2) + 1
                acuerdo_long = (coincidencias_long >= min_mayoria) and (coincidencias_long > coincidencias_short)
                acuerdo_short = (coincidencias_short >= min_mayoria) and (coincidencias_short > coincidencias_long)

        return {
            "Alineacion_MTF": texto,
            "MTF_Corto": mtf_corto,
            "MTF_Largo": mtf_largo,
            "Marcos_MTF": activos,
            "Dirs_MTF_Map": dirs_por_marco,
            "Dirs_MTF": tuple(dirs_sel),
            "Dir_MTF": dir_dominante,
            "Acuerdo_Long": acuerdo_long,
            "Acuerdo_Short": acuerdo_short,
        }

    @staticmethod
    def _calcular_multiplicador_mtf(score_base: float, dirs_mtf: tuple[int, ...]) -> float:
        if not dirs_mtf:
            return 1.0
        if score_base > 0:
            dir_score = 1
        elif score_base < 0:
            dir_score = -1
        else:
            return 1.0

        total_m = max(1, len(dirs_mtf))
        a_favor = sum(1 for d in dirs_mtf if d == dir_score)
        en_contra = sum(1 for d in dirs_mtf if d == -dir_score)

        if a_favor == total_m and en_contra == 0:
            mult = 1.20
        elif a_favor > en_contra and en_contra == 0:
            mult = 1.10
        elif en_contra > a_favor:
            mult = 0.65
        elif en_contra > 0:
            mult = 0.85
        else:
            mult = 1.0

        return round(float(np.clip(mult, 0.65, 1.20)), 2)

    @staticmethod
    def _parsear_minutos_hora(hora_str: str) -> int | None:
        if not hora_str or not isinstance(hora_str, str):
            return None
        txt = hora_str.strip()
        for fmt in ("%H:%M", "%H:%M:%S"):
            try:
                dt = datetime.strptime(txt, fmt)
                return dt.hour * 60 + dt.minute
            except ValueError:
                continue
        return None

    @staticmethod
    def _extraer_activos_evento(ev: dict) -> set[str]:
        raw = ev.get("activos")
        if raw is None or pd.isna(raw) or str(raw).strip() == "":
            raw = ev.get("mercado", "")
        if raw is None or pd.isna(raw):
            return set()
        tokens = [
            t.strip().upper()
            for t in str(raw).replace(";", ",").split(",")
            if t.strip()
        ]
        return set(tokens)

    def _pausa_activa_para_ticker(self, ticker: str) -> bool:
        if not self.pausa_inmediata_noticia:
            return False
        if self.alcance_pausa_noticia == "Todos los activos" or self.tickers_pausa_noticia in ("", "TODOS", "ALL"):
            return True
        objetivos = {
            t.strip().upper()
            for t in self.tickers_pausa_noticia.replace(";", ",").split(",")
            if t.strip()
        }
        return ticker.strip().upper() in objetivos

    def _multiplicador_por_impacto(self, impacto: str) -> float:
        base = float(np.clip(self.mult_evento_macro, 0.25, 1.25))
        imp = str(impacto).strip().upper()
        if imp == "ALTO":
            factor = base
        elif imp == "MEDIO":
            factor = 1.0 + (base - 1.0) * 0.5
        elif imp == "BAJO":
            factor = 1.0 + (base - 1.0) * 0.25
        else:
            factor = 1.0
        return round(float(np.clip(factor, 0.25, 1.25)), 2)

    @staticmethod
    def _es_booleano_verdadero(valor) -> bool:
        if isinstance(valor, str):
            return valor.strip().lower() in ("true", "1", "yes", "si", "sí")
        if valor is None or pd.isna(valor):
            return False
        return bool(valor)

    def _en_ventana_evento_macro(self, hora_ny_str: str, ticker: str) -> tuple[bool, str, float]:
        if self.eventos_macro is None:
            return False, "", 1.0

        if isinstance(self.eventos_macro, pd.DataFrame):
            if self.eventos_macro.empty:
                return False, "", 1.0
            registros = self.eventos_macro.to_dict(orient="records")
        else:
            registros = list(self.eventos_macro)

        min_actual = self._parsear_minutos_hora(hora_ny_str)
        tk_up = ticker.strip().upper()

        for ev in registros:
            if not isinstance(ev, dict):
                continue
            if not self._es_booleano_verdadero(ev.get("activo", False)):
                continue

            impacto = str(ev.get("impacto", "ALTO")).strip().upper()
            if impacto not in ("ALTO", "MEDIO", "BAJO"):
                continue

            activos_ev = self._extraer_activos_evento(ev)
            if not activos_ev:
                continue
            if "TODOS" not in activos_ev and "ALL" not in activos_ev and tk_up not in activos_ev:
                continue

            nombre = str(ev.get("evento", "Evento Macro")).strip() or "Evento Macro"
            mult_ev = self._multiplicador_por_impacto(impacto)

            if self._es_booleano_verdadero(ev.get("todo_el_dia", False)):
                return True, f"{nombre} ({impacto}, TODO EL DÍA)", mult_ev

            if min_actual is None:
                continue

            min_ev = self._parsear_minutos_hora(str(ev.get("hora_ny", "")))
            if min_ev is None:
                continue

            if impacto == "ALTO":
                ventana = self.ventana_macro_min
            elif impacto == "MEDIO":
                ventana = max(5, self.ventana_macro_min // 2)
            else:
                ventana = max(5, self.ventana_macro_min // 3)

            if abs(min_actual - min_ev) <= ventana:
                return True, f"{nombre} ({impacto})", mult_ev

        return False, "", 1.0

    def _calcular_multiplicador_macro(
            self,
            score_base: float,
            hora_ny_str: str,
            ticker: str,
    ) -> tuple[float, bool, str]:
        pausa_tk = self._pausa_activa_para_ticker(ticker)
        en_ventana, detalle_ev, mult_ev = self._en_ventana_evento_macro(hora_ny_str, ticker)

        if pausa_tk:
            return round(float(np.clip(self.mult_evento_macro, 0.25, 1.25)), 2), True, "PAUSA NOTICIA"

        if en_ventana:
            return mult_ev, True, detalle_ev

        if score_base > 0:
            dir_score = 1
        elif score_base < 0:
            dir_score = -1
        else:
            return 1.0, False, self.modo_macro

        sesgo_map = {"ALCISTA": 1, "LONG": 1, "BAJISTA": -1, "SHORT": -1}
        dir_sesgo = sesgo_map.get(self.sesgo_macro, 0)

        if self.modo_macro == "EVENTO_PROXIMO":
            mult = self.mult_evento_macro
        elif self.modo_macro == "RIESGO_ON":
            if dir_sesgo == dir_score and dir_sesgo != 0:
                mult = 1.10
            elif dir_sesgo == -dir_score and dir_sesgo != 0:
                mult = 0.85
            else:
                mult = 1.00
        elif self.modo_macro == "RIESGO_OFF":
            if dir_sesgo == -dir_score and dir_sesgo != 0:
                mult = 0.65
            elif dir_sesgo == dir_score and dir_sesgo != 0:
                mult = 0.90
            else:
                mult = 0.80
        else:
            if dir_sesgo == dir_score and dir_sesgo != 0:
                mult = 1.05
            elif dir_sesgo == -dir_score and dir_sesgo != 0:
                mult = 0.90
            else:
                mult = 1.00

        return round(float(np.clip(mult, 0.25, 1.25)), 2), False, self.modo_macro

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
            if (not es_swing and df_5m is not None and not df_5m.empty and "RVOL_Vela" in df_5m.columns)
            else float(ultima["RVOL_Vela"])
        )

        umbral_ruptura_ok = (not self.filtros_combustible_activos) or (rvol_vela >= self.rvol_min_ruptura)

        if es_swing:
            ventana_canal = min(20, len(df_marco) - 1)
            max_canal = float(df_marco["High"].iloc[-ventana_canal - 1: -1].max()) if ventana_canal > 0 else float(
                previa["High"])
            min_canal = float(df_marco["Low"].iloc[-ventana_canal - 1: -1].min()) if ventana_canal > 0 else float(
                previa["Low"])
            e1_ruptura = 0
            if umbral_ruptura_ok:
                if cierre > max_canal:
                    e1_ruptura = 1
                elif cierre < min_canal:
                    e1_ruptura = -1
        else:
            orb_ok = (orb_high is not None and orb_low is not None) and (
                    (not self.filtros_combustible_activos) or (rango_orb_pct >= self.rango_orb_min_pct)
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
        if (float(previa["BB_Width"]) <= bbw_med or bbw > float(previa["BB_Width"])) and umbral_ruptura_ok:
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
    def _evaluar_indicadores(cls, df_marco: pd.DataFrame, es_swing: bool = False) -> dict:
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
        etiqueta_tiempo = ultima.name.strftime("%Y-%m-%d") if es_swing else ultima.name.strftime("%H:%M")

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

        fechas = df_marco["Fecha"] if "Fecha" in df_marco.columns else pd.Series(df_marco.index.date,
                                                                                 index=df_marco.index)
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

        es_swing = self.estilo_de_marco(marco) == "Swing Trading"
        min_velas_marco = 4 if marco == "4h" else (3 if marco == "1W" else 10)

        num_est = 5.0
        num_ind = 4.0
        w_est, w_ind, w_flujo = self._obtener_pesos_efectivos()
        lista_tickers = tickers if tickers is not None else [k for k in datos_mtf.keys() if k != "SPY"]
        ret_spy = (
            self._retorno_sesion_hoy(datos_mtf["SPY"][marco], es_swing=es_swing)
            if ("SPY" in datos_mtf and marco in datos_mtf["SPY"] and not datos_mtf["SPY"][marco].empty)
            else 0.0
        )

        for ticker in lista_tickers:
            if ticker not in datos_mtf or marco not in datos_mtf[ticker]:
                continue

            df_raw = datos_mtf[ticker][marco]
            if df_raw is None or df_raw.empty or len(df_raw) < min_velas_marco:
                continue

            df_m = self._asegurar_indicadores(df_raw)
            dfs_prep: dict[str, pd.DataFrame | None] = {}
            for m in self.MARCOS_VALIDOS:
                if m in datos_mtf[ticker] and datos_mtf[ticker][m] is not None and not datos_mtf[ticker][m].empty:
                    dfs_prep[m] = self._asegurar_indicadores(datos_mtf[ticker][m])
                else:
                    dfs_prep[m] = None

            df_5m = dfs_prep.get("5m") if dfs_prep.get("5m") is not None else df_m
            orb_h, orb_l, rango_orb_pct = self._metricas_orb_5m(df_5m)

            marcos_a_evaluar = (
                self.marcos_consenso_mtf if self.exigir_alineacion_mtf else list(self.MARCOS_VALIDOS)
            )
            mtf_info = self._evaluar_alineacion_mtf(dfs_prep, marcos_a_evaluar)

            ret_tk = self._retorno_sesion_hoy(df_m, es_swing=es_swing)
            alpha_pct = round((ret_tk * 100) if ticker == "SPY" else ((ret_tk - ret_spy) * 100), 2)

            ind = self._evaluar_indicadores(df_m, es_swing=es_swing)
            if not ind:
                continue
            est = self._evaluar_estrategias(df_m, df_5m, orb_h, orb_l, rango_orb_pct, es_swing=es_swing)

            est_escala_10 = float(np.clip((est["Est_Neto"] / num_est) * 10.0, -10.0, 10.0))
            ind_escala_10 = float(np.clip((ind["Ind_Neto"] / num_ind) * 10.0, -10.0, 10.0))

            comp_cmf = float(np.clip(ind["CMF_Val"] / 0.12, -1.0, 1.0))
            comp_alp = float(np.clip(alpha_pct / 0.60, -1.0, 1.0))
            flujo_continuo = 0.60 * comp_cmf + 0.40 * comp_alp
            flujo_inst = 1 if flujo_continuo >= 0.25 else (-1 if flujo_continuo <= -0.25 else 0)

            est_aporte = round(w_est * est_escala_10, 2)
            ind_aporte = round(w_ind * ind_escala_10, 2)
            flujo_aporte = round(w_flujo * (flujo_continuo * 10.0), 2)

            desglose_info = self.construir_desglose_bloques(est_aporte, ind_aporte, flujo_aporte)

            score_ponderado = est_aporte + ind_aporte + flujo_aporte
            score_base = round(float(np.clip(score_ponderado, -10.0, 10.0)), 2)
            mult_mtf = self._calcular_multiplicador_mtf(score_base, mtf_info["Dirs_MTF"])
            factor_mtf = mult_mtf if self.exigir_alineacion_mtf else 1.0

            hora_ref = "09:30" if es_swing else ind["Hora_NY"]
            mult_macro, en_ventana_macro, etiqueta_macro = self._calcular_multiplicador_macro(
                score_base=score_base,
                hora_ny_str=hora_ref,
                ticker=ticker,
            )
            sesgo_pct = self._calcular_pct_sesgo_sin_tope(score_base, factor_mtf, mult_macro)
            score_total = round(float(np.clip(score_base * factor_mtf * mult_macro, -10.0, 10.0)), 2)

            rvol_actual = (
                float(ind["RVOL"])
                if es_swing
                else (float(df_5m["RVOL_Vela"].iloc[-1]) if "RVOL_Vela" in df_5m.columns else float(ind["RVOL"]))
            )

            if self.filtros_combustible_activos and not es_swing:
                rvol_insuficiente = rvol_actual < self.rvol_min_senal
                orb_estrecho = (orb_h is not None) and (rango_orb_pct < self.rango_orb_min_pct)
                falta_combustible = rvol_insuficiente or orb_estrecho
            elif self.filtros_combustible_activos and es_swing:
                falta_combustible = rvol_actual < self.rvol_min_senal
            else:
                falta_combustible = False

            precio = float(df_m["Close"].iloc[-1])
            atr = float(df_m["ATR"].iloc[-1])
            riesgo_usd = self.capital * self.riesgo_pct
            stop_mult = 2.0 if es_swing else 1.5
            min_stop_pct = 0.015 if es_swing else 0.002
            stop_dist = max(atr * stop_mult, precio * min_stop_pct)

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

            bloqueo_macro_activo = candidato in ("COMPRA", "VENTA") and (
                    (self.pausa_inmediata_noticia and self._pausa_activa_para_ticker(ticker))
                    or (
                            self.bloquear_evento_macro
                            and (en_ventana_macro or self.modo_macro == "EVENTO_PROXIMO")
                    )
            )

            if candidato in ("COMPRA", "VENTA") and not falta_combustible and acuerdo_ok and not bloqueo_macro_activo:
                veredicto = candidato
                acciones = int(riesgo_usd // stop_dist) if stop_dist > 0 else 0
                if candidato == "COMPRA":
                    sl = round(precio - stop_dist, 2)
                    tp = round(precio + stop_dist * self.ratio_rr, 2)
                else:
                    sl = round(precio + stop_dist, 2)
                    tp = round(precio - stop_dist * self.ratio_rr, 2)
            else:
                if candidato in ("COMPRA", "VENTA") and bloqueo_macro_activo:
                    veredicto = "ESPERAR (EVENTO MACRO)"
                elif candidato in ("COMPRA", "VENTA") and falta_combustible:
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
                "MTF_Corto": mtf_info["MTF_Corto"],
                "MTF_Largo": mtf_info["MTF_Largo"],
                **ind,
                "Alpha_%": alpha_pct,
            })

            filas_est.append({
                "Ticker": ticker,
                "Marco": marco,
                "Alineacion_MTF": mtf_info["Alineacion_MTF"],
                "MTF_Corto": mtf_info["MTF_Corto"],
                "MTF_Largo": mtf_info["MTF_Largo"],
                "Mult_MTF": mult_mtf,
                "Contexto_Macro": etiqueta_macro,
                "Mult_Macro": mult_macro,
                "RVOL": round(rvol_actual, 2),
                "Rango_ORB_%": round(rango_orb_pct, 2),
                **est,
                "Ind_Neto": ind["Ind_Neto"],
                "Flujo_Inst": flujo_inst,
                "Est_Aporte": est_aporte,
                "Ind_Aporte": ind_aporte,
                "Flujo_Aporte": flujo_aporte,
                "Pct_Est": desglose_info["pct_estrategias"],
                "Pct_Ind": desglose_info["pct_indicadores"],
                "Pct_Flujo": desglose_info["pct_flujo"],
                "Desglose_Base": desglose_info["desglose_texto"],
                "Score_Base": score_base,
                "Score_Total": score_total,
                "Sesgo": sesgo_pct,
                "Acciones": acciones,
                "SL": sl,
                "TP": tp,
                "Veredicto": veredicto,
            })

        return pd.DataFrame(filas_ind), pd.DataFrame(filas_est)