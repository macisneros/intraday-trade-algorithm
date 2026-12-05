from datetime import datetime
import numpy as np
import pandas as pd


class ContextoMercadoMixin:
    """Evalúa filtro 1D, alineación MTF, multiplicadores de entorno y eventos macro."""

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

    def aplicar_filtro_1d_a_senal(
        self, senal: str, df_1d: pd.DataFrame | None
    ) -> tuple[str, dict]:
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
    def _calcular_pct_sesgo_sin_tope(
        score_base: float, factor_mtf: float, mult_macro: float
    ) -> str:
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
    def _metricas_orb_5m(df_5m: pd.DataFrame) -> tuple[float | None, float | None, float]:
        if df_5m is None or df_5m.empty:
            return None, None, 0.0
        fechas_5m = (
            df_5m["Fecha"]
            if "Fecha" in df_5m.columns
            else pd.Series(df_5m.index.date, index=df_5m.index)
        )
        ultima_fecha = fechas_5m.max()
        hoy_5m = df_5m[fechas_5m == ultima_fecha]
        orb_df = hoy_5m.between_time("09:30", "09:44")
        if orb_df.empty or hoy_5m.empty:
            return None, None, 0.0
        orb_h = float(orb_df["High"].max())
        orb_l = float(orb_df["Low"].min())
        apertura_dia = float(hoy_5m["Open"].iloc[0])
        rango_pct = (
            ((orb_h - orb_l) / apertura_dia * 100.0) if apertura_dia > 0 else 0.0
        )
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
        dirs_por_marco = {
            m: self._dir_marco(dfs_por_marco.get(m)) for m in self.MARCOS_VALIDOS
        }
        activos = self._normalizar_marcos_consenso(
            marcos_elegidos
            if marcos_elegidos is not None
            else self.marcos_consenso_mtf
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
                acuerdo_long = (coincidencias_long == total_m) and (
                    coincidencias_short == 0
                )
                acuerdo_short = (coincidencias_short == total_m) and (
                    coincidencias_long == 0
                )
            else:
                min_mayoria = (total_m // 2) + 1
                acuerdo_long = (coincidencias_long >= min_mayoria) and (
                    coincidencias_long > coincidencias_short
                )
                acuerdo_short = (coincidencias_short >= min_mayoria) and (
                    coincidencias_short > coincidencias_long
                )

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
    def _calcular_multiplicador_mtf(
        score_base: float, dirs_mtf: tuple[int, ...]
    ) -> float:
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
        if (
            self.alcance_pausa_noticia == "Todos los activos"
            or self.tickers_pausa_noticia in ("", "TODOS", "ALL")
        ):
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

    def _en_ventana_evento_macro(
        self, hora_ny_str: str, ticker: str
    ) -> tuple[bool, str, float]:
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
            if (
                "TODOS" not in activos_ev
                and "ALL" not in activos_ev
                and tk_up not in activos_ev
            ):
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
        en_ventana, detalle_ev, mult_ev = self._en_ventana_evento_macro(
            hora_ny_str, ticker
        )

        if pausa_tk:
            return (
                round(float(np.clip(self.mult_evento_macro, 0.25, 1.25)), 2),
                True,
                "PAUSA NOTICIA",
            )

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