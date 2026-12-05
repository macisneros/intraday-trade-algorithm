import numpy as np
import pandas as pd
import config
from stop_loss_calculator import calcular_ejecucion_trade
from advisor.contexto_evaluador import ContextoMercadoMixin
from advisor.indicadores_estrategias import IndicadoresEstrategiasMixin


class MultiTimeframeIntradayAdvisor(
    ContextoMercadoMixin, IndicadoresEstrategiasMixin
):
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
        busqueda_direccional_1d: bool = getattr(
            config, "BUSQUEDA_DIRECCIONAL_1D", False
        ),
        modo_busqueda_1d: str = getattr(config, "MODO_BUSQUEDA_1D", "Solo compras"),
        consenso_mtf_estricto: bool = getattr(config, "CONSENSO_MTF_ESTRICTO", True),
        ponderacion_personalizada_activa: bool = getattr(
            config, "PONDERACION_PERSONALIZADA_ACTIVA", False
        ),
        peso_estrategias: float = getattr(config, "PESO_ESTRATEGIAS", 0.50),
        peso_indicadores: float = getattr(config, "PESO_INDICADORES", 0.30),
        peso_flujo: float = getattr(config, "PESO_FLUJO", 0.20),
        modo_macro: str = getattr(config, "MODO_MACRO", "NORMAL"),
        sesgo_macro: str = getattr(config, "SESGO_MACRO", "NEUTRAL"),
        bloquear_evento_macro: bool = getattr(
            config, "BLOQUEAR_EVENTO_MACRO", False
        ),
        ventana_macro_min: int = getattr(config, "VENTANA_MACRO_MIN", 15),
        mult_evento_macro: float = getattr(config, "MULT_EVENTO_MACRO", 0.65),
        eventos_macro: list[dict] | pd.DataFrame | None = None,
        pausa_inmediata_noticia: bool = False,
        alcance_pausa_noticia: str = "Todos los activos",
        tickers_pausa_noticia: str = "",
        metodo_sl: str = getattr(config, "METODO_SL", "ATR + Piso %"),
        mult_atr_sl: float = getattr(config, "MULT_ATR_SL", 1.50),
        piso_sl_pct: float = getattr(config, "PISO_SL_PCT", 0.20),
        sl_pct_fijo: float = getattr(config, "SL_PCT_FIJO", 0.50),
        lookback_estructura_sl: int = getattr(
            config, "LOOKBACK_ESTRUCTURA_SL", 20
        ),
        mult_rango_sl: float = getattr(config, "MULT_RANGO_SL", 1.00),
        delta_sl_pct: float = getattr(config, "DELTA_SL_PCT", 0.10),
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
        self.marcos_consenso_mtf = self._normalizar_marcos_consenso(
            marcos_consenso_mtf
        )
        self.consenso_mtf_estricto = bool(consenso_mtf_estricto)
        self.ponderacion_personalizada_activa = bool(
            ponderacion_personalizada_activa
        )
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
            modo_limpio
            if modo_limpio in self.MODOS_BUSQUEDA_1D_VALIDOS
            else "Solo compras"
        )
        self.metodo_sl = str(metodo_sl or "ATR + Piso %").strip()
        self.mult_atr_sl = float(mult_atr_sl)
        self.piso_sl_pct = float(piso_sl_pct)
        self.sl_pct_fijo = float(sl_pct_fijo)
        self.lookback_estructura_sl = int(lookback_estructura_sl)
        self.mult_rango_sl = float(mult_rango_sl)
        self.delta_sl_pct = float(delta_sl_pct)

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

    def _extraer_atr(self, df_m: pd.DataFrame) -> float:
        for col_candidata in ("ATR", "ATR_14"):
            if col_candidata in df_m.columns:
                s_atr = pd.to_numeric(df_m[col_candidata], errors="coerce").dropna()
                if not s_atr.empty and float(s_atr.iloc[-1]) > 0.0:
                    return float(s_atr.iloc[-1])

        if len(df_m) >= 2 and {"High", "Low", "Close"}.issubset(df_m.columns):
            h_s = pd.to_numeric(df_m["High"], errors="coerce")
            l_s = pd.to_numeric(df_m["Low"], errors="coerce")
            c_prev = pd.to_numeric(df_m["Close"], errors="coerce").shift(1)
            tr_fb = pd.concat(
                [(h_s - l_s), (h_s - c_prev).abs(), (l_s - c_prev).abs()],
                axis=1,
            ).max(axis=1)
            atr_fb = (
                tr_fb.ewm(alpha=1 / 14, min_periods=1, adjust=False)
                .mean()
                .bfill()
                .ffill()
                .dropna()
            )
            if not atr_fb.empty:
                return float(atr_fb.iloc[-1])

        col_atr = (
            "ATR"
            if "ATR" in df_m.columns
            else ("ATR_14" if "ATR_14" in df_m.columns else None)
        )
        if col_atr is not None:
            serie_atr = pd.to_numeric(df_m[col_atr], errors="coerce").dropna()
            return float(serie_atr.iloc[-1]) if not serie_atr.empty else 0.0
        return 0.0

    def _evaluar_fila_ticker(
        self,
        ticker: str,
        datos_mtf: dict,
        marco: str,
        es_swing: bool,
        min_velas_marco: int,
        w_est: float,
        w_ind: float,
        w_flujo: float,
        ret_spy: float,
    ) -> tuple[dict | None, dict | None]:
        if ticker not in datos_mtf or marco not in datos_mtf[ticker]:
            return None, None

        df_raw = datos_mtf[ticker][marco]
        if df_raw is None or df_raw.empty or len(df_raw) < min_velas_marco:
            return None, None

        df_m = self._asegurar_indicadores(df_raw)
        dfs_prep: dict[str, pd.DataFrame | None] = {}
        for m in self.MARCOS_VALIDOS:
            if (
                m in datos_mtf[ticker]
                and datos_mtf[ticker][m] is not None
                and not datos_mtf[ticker][m].empty
            ):
                dfs_prep[m] = self._asegurar_indicadores(datos_mtf[ticker][m])
            else:
                dfs_prep[m] = None

        df_5m = dfs_prep.get("5m") if dfs_prep.get("5m") is not None else df_m
        orb_h, orb_l, rango_orb_pct = self._metricas_orb_5m(df_5m)

        marcos_a_evaluar = (
            self.marcos_consenso_mtf
            if self.exigir_alineacion_mtf
            else list(self.MARCOS_VALIDOS)
        )
        mtf_info = self._evaluar_alineacion_mtf(dfs_prep, marcos_a_evaluar)

        ret_tk = self._retorno_sesion_hoy(df_m, es_swing=es_swing)
        alpha_pct = round(
            (ret_tk * 100) if ticker == "SPY" else ((ret_tk - ret_spy) * 100), 2
        )

        ind = self._evaluar_indicadores(df_m, es_swing=es_swing)
        if not ind:
            return None, None
        est = self._evaluar_estrategias(
            df_m, df_5m, orb_h, orb_l, rango_orb_pct, es_swing=es_swing
        )

        est_escala_10 = float(np.clip((est["Est_Neto"] / 5.0) * 10.0, -10.0, 10.0))
        ind_escala_10 = float(np.clip((ind["Ind_Neto"] / 4.0) * 10.0, -10.0, 10.0))

        comp_cmf = float(np.clip(ind["CMF_Val"] / 0.12, -1.0, 1.0))
        comp_alp = float(np.clip(alpha_pct / 0.60, -1.0, 1.0))
        flujo_continuo = 0.60 * comp_cmf + 0.40 * comp_alp
        flujo_inst = (
            1 if flujo_continuo >= 0.25 else (-1 if flujo_continuo <= -0.25 else 0)
        )

        est_aporte = round(w_est * est_escala_10, 2)
        ind_aporte = round(w_ind * ind_escala_10, 2)
        flujo_aporte = round(w_flujo * (flujo_continuo * 10.0), 2)

        desglose_info = self.construir_desglose_bloques(
            est_aporte, ind_aporte, flujo_aporte
        )

        score_ponderado = est_aporte + ind_aporte + flujo_aporte
        score_base = round(float(np.clip(score_ponderado, -10.0, 10.0)), 2)
        mult_mtf = self._calcular_multiplicador_mtf(score_base, mtf_info["Dirs_MTF"])
        factor_mtf = mult_mtf if self.exigir_alineacion_mtf else 1.0

        hora_ref = "09:30" if es_swing else ind["Hora_NY"]
        mult_macro, en_ventana_macro, etiqueta_macro = (
            self._calcular_multiplicador_macro(
                score_base=score_base,
                hora_ny_str=hora_ref,
                ticker=ticker,
            )
        )
        sesgo_pct = self._calcular_pct_sesgo_sin_tope(
            score_base, factor_mtf, mult_macro
        )
        score_total = round(
            float(np.clip(score_base * factor_mtf * mult_macro, -10.0, 10.0)), 2
        )

        rvol_actual = (
            float(ind["RVOL"])
            if es_swing
            else (
                float(df_5m["RVOL_Vela"].iloc[-1])
                if "RVOL_Vela" in df_5m.columns
                else float(ind["RVOL"])
            )
        )

        if self.filtros_combustible_activos and not es_swing:
            rvol_insuficiente = rvol_actual < self.rvol_min_senal
            orb_estrecho = (orb_h is not None) and (
                rango_orb_pct < self.rango_orb_min_pct
            )
            falta_combustible = rvol_insuficiente or orb_estrecho
        elif self.filtros_combustible_activos and es_swing:
            falta_combustible = rvol_actual < self.rvol_min_senal
        else:
            falta_combustible = False

        serie_close = pd.to_numeric(df_m["Close"], errors="coerce").dropna()
        precio = float(serie_close.iloc[-1]) if not serie_close.empty else 0.0
        atr = self._extraer_atr(df_m)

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
            (
                self.pausa_inmediata_noticia
                and self._pausa_activa_para_ticker(ticker)
            )
            or (
                self.bloquear_evento_macro
                and (en_ventana_macro or self.modo_macro == "EVENTO_PROXIMO")
            )
        )

        if (
            candidato in ("COMPRA", "VENTA")
            and not falta_combustible
            and acuerdo_ok
            and not bloqueo_macro_activo
        ):
            ejec = calcular_ejecucion_trade(
                precio=precio,
                atr=atr,
                veredicto=candidato,
                capital=self.capital,
                riesgo_pct=self.riesgo_pct,
                ratio_rr=self.ratio_rr,
                df_marco=df_m,
                orb_high=orb_h,
                orb_low=orb_l,
                metodo_sl=self.metodo_sl,
                mult_atr_sl=self.mult_atr_sl,
                piso_sl_pct=self.piso_sl_pct,
                tipo_piso_sl=getattr(self, "tipo_piso_sl", "%"),
                sl_pct_fijo=self.sl_pct_fijo,
                lookback_estructura_sl=self.lookback_estructura_sl,
                mult_rango_sl=self.mult_rango_sl,
                delta_sl_valor=getattr(self, "delta_sl_valor", self.delta_sl_pct),
                tipo_delta_sl=getattr(self, "tipo_delta_sl", "%"),
                delta_sl_pct=self.delta_sl_pct,
            )
            if ejec["accionable"]:
                veredicto = candidato
                acciones = int(ejec["acciones"])
                sl = ejec["sl"]
                tp = ejec["tp"]
            else:
                veredicto = "ESPERAR / NEUTRAL"
                acciones = 0
                sl = np.nan
                tp = np.nan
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

        fila_ind = {
            "Ticker": ticker,
            "Marco": marco,
            "Alineacion_MTF": mtf_info["Alineacion_MTF"],
            "MTF_Corto": mtf_info["MTF_Corto"],
            "MTF_Largo": mtf_info["MTF_Largo"],
            **ind,
            "Alpha_%": alpha_pct,
        }

        fila_est = {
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
            "Acciones": int(acciones),
            "SL": sl,
            "TP": tp,
            "Veredicto": veredicto,
        }

        return fila_ind, fila_est

    def generar_tableros(
        self,
        datos_mtf: dict,
        tickers: list[str] | None = None,
        marco: str = "5m",
    ) -> tuple[pd.DataFrame, pd.DataFrame]:
        filas_ind = []
        filas_est = []

        es_swing = self.estilo_de_marco(marco) == "Swing Trading"
        min_velas_marco = 4 if marco == "4h" else (3 if marco == "1W" else 10)

        w_est, w_ind, w_flujo = self._obtener_pesos_efectivos()
        lista_tickers = (
            tickers
            if tickers is not None
            else [k for k in datos_mtf.keys() if k != "SPY"]
        )
        ret_spy = (
            self._retorno_sesion_hoy(datos_mtf["SPY"][marco], es_swing=es_swing)
            if (
                "SPY" in datos_mtf
                and marco in datos_mtf["SPY"]
                and not datos_mtf["SPY"][marco].empty
            )
            else 0.0
        )

        for ticker in lista_tickers:
            fila_ind, fila_est = self._evaluar_fila_ticker(
                ticker=ticker,
                datos_mtf=datos_mtf,
                marco=marco,
                es_swing=es_swing,
                min_velas_marco=min_velas_marco,
                w_est=w_est,
                w_ind=w_ind,
                w_flujo=w_flujo,
                ret_spy=ret_spy,
            )
            if fila_ind is not None and fila_est is not None:
                filas_ind.append(fila_ind)
                filas_est.append(fila_est)

        df_ind = pd.DataFrame(filas_ind)
        df_est = pd.DataFrame(filas_est)
        if not df_est.empty and "Acciones" in df_est.columns:
            df_est["Acciones"] = (
                pd.to_numeric(df_est["Acciones"], errors="coerce")
                .fillna(0)
                .astype("Int64")
            )
        return df_ind, df_est