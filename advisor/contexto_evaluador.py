from datetime import datetime
import numpy as np
import pandas as pd

from nucleo import pares
from nucleo.eventos_macro import (
    PARA_TODOS,
    cuenta_ese_dia,
    en_pausa_por_noticia,
    momento,
    separar_activos,
    solo_informa,
    ventana_de,
)


class ContextoMercadoMixin:
    """Evalúa filtro 1D, alineación MTF, multiplicadores de entorno y eventos macro."""

    MARCOS_SUPERIORES_POR_MARCO = {
        "5m": ["15m", "1h"],
        "15m": ["1h", "4h"],
        "1h": ["4h", "1D"],
        "4h": ["1D", "1W"],
        "1D": ["1W"],
        "1W": ["1W"],
    }

    PESO_MARCO_MTF = {
        "5m": 1.00,
        "15m": 1.25,
        "1h": 1.50,
        "4h": 1.75,
        "1D": 2.00,
        "1W": 2.50,
    }

    # Multiplicador conjunto defensivo (Régimen × Setup) aplicado sobre Score_Base y Sesgo.
    # Respeta la excepción de TTM Squeeze en LATERAL (las compresiones nacen en rango lateral).
    MATRIZ_MULT_ESTRUCTURA: dict[str, dict[str, float]] = {
        "TENDENCIA": {
            "PULLBACK": 1.05,
            "SQUEEZE": 1.05,
            "RUPTURA": 1.05,
            "TENDENCIA": 1.00,
            "-": 0.95,
        },
        "TRANSICIÓN": {
            "PULLBACK": 0.95,
            "SQUEEZE": 0.95,
            "RUPTURA": 0.92,
            "TENDENCIA": 0.90,
            "-": 0.85,
        },
        "LATERAL": {
            "PULLBACK": 0.75,
            "SQUEEZE": 0.95,
            "RUPTURA": 0.70,
            "TENDENCIA": 0.70,
            "-": 0.70,
        },
    }

    # Cuando solo está activo el modulador de Régimen (sin Setup)
    MATRIZ_MULT_REGIMEN: dict[str, float] = {
        "TENDENCIA": 1.00,
        "TRANSICIÓN": 0.90,
        "LATERAL": 0.70,
    }

    # Cuando solo está activo el modulador de Setup (sin Régimen)
    MATRIZ_MULT_SETUP: dict[str, float] = {
        "PULLBACK": 1.05,
        "SQUEEZE": 1.05,
        "RUPTURA": 1.05,
        "TENDENCIA": 1.00,
        "-": 0.95,
    }

    @classmethod
    def marcos_superiores_para(cls, marco: str) -> list[str]:
        return list(cls.MARCOS_SUPERIORES_POR_MARCO.get(str(marco or "5m"), ["15m", "1h"]))

    @classmethod
    def _direccion_clara_1d(cls, df_1d: pd.DataFrame | None) -> int:
        """Devuelve 1 si hay tendencia alcista clara en 1D, -1 si bajista clara, o 0 si es neutral/lateral."""
        if df_1d is None or df_1d.empty or len(df_1d) < 5:
            return 0
        cols_requeridas = {"Open", "High", "Low", "Close", "Volume"}
        if not cols_requeridas.issubset(df_1d.columns):
            return 0

        tiene_st = "ST_Dir" in df_1d.columns or "SuperTrend_Dir" in df_1d.columns
        if {"Close", "VWAP", "EMA_9", "EMA_21"}.issubset(df_1d.columns) and tiene_st:
            return cls._dir_marco(df_1d)

        # Fallback ligero si llega un DataFrame 1D sin indicadores precalculados
        data = df_1d.copy()
        close = pd.to_numeric(data["Close"], errors="coerce").astype(float)
        high = pd.to_numeric(data["High"], errors="coerce").astype(float)
        low = pd.to_numeric(data["Low"], errors="coerce").astype(float)
        vol = pd.to_numeric(data["Volume"], errors="coerce").fillna(0.0).astype(float)

        data["EMA_9"] = close.ewm(span=9, adjust=False).mean()
        data["EMA_21"] = close.ewm(span=21, adjust=False).mean()
        tp = (high + low + close) / 3.0
        vol_roll = vol.rolling(20, min_periods=1).sum().replace(0, np.nan)
        data["VWAP"] = ((tp * vol).rolling(20, min_periods=1).sum() / vol_roll).fillna(close)

        prev_c = close.shift(1)
        tr = pd.concat(
            [(high - low), (high - prev_c).abs(), (low - prev_c).abs()], axis=1
        ).max(axis=1)
        atr = tr.ewm(alpha=1 / 14, min_periods=1, adjust=False).mean().bfill().ffill()
        hl2 = (high + low) / 2.0
        ub = (hl2 + 3.0 * atr).to_numpy(dtype=float)
        lb = (hl2 - 3.0 * atr).to_numpy(dtype=float)
        c_arr = close.to_numpy(dtype=float)
        n = len(c_arr)
        f_ub = ub.copy()
        f_lb = lb.copy()
        st_dir = np.ones(n, dtype=int)
        for i in range(1, n):
            f_ub[i] = ub[i] if (ub[i] < f_ub[i - 1] or c_arr[i - 1] > f_ub[i - 1]) else f_ub[i - 1]
            f_lb[i] = lb[i] if (lb[i] > f_lb[i - 1] or c_arr[i - 1] < f_lb[i - 1]) else f_lb[i - 1]
            if st_dir[i - 1] == 1:
                st_dir[i] = -1 if c_arr[i] < f_lb[i] else 1
            else:
                st_dir[i] = 1 if c_arr[i] > f_ub[i] else -1
        data["ST_Dir"] = st_dir
        return cls._dir_marco(data)

    def evaluar_filtro_1d(self, df_1d: pd.DataFrame | None) -> dict:
        dir_1d = self._direccion_clara_1d(df_1d)
        bloquear_venta = False
        bloquear_compra = False
        motivo_bloqueo = ""

        if self.busqueda_direccional_1d:
            if self.modo_busqueda_1d == "Solo compras":
                bloquear_venta = True
                if dir_1d != 1:
                    bloquear_compra = True
                    motivo_bloqueo = "Bloqueo 1D (Solo compras): 1D no es alcista claro"
                else:
                    motivo_bloqueo = "Filtro 1D (Solo compras): solo se permiten compras"
            elif self.modo_busqueda_1d == "Solo ventas":
                bloquear_compra = True
                if dir_1d != -1:
                    bloquear_venta = True
                    motivo_bloqueo = "Bloqueo 1D (Solo ventas): 1D no es bajista claro"
                else:
                    motivo_bloqueo = "Filtro 1D (Solo ventas): solo se permiten ventas"
            elif self.modo_busqueda_1d == "A favor de 1D":
                if dir_1d == 1:
                    bloquear_venta = True
                    motivo_bloqueo = "Filtro 1D (A favor de 1D): 1D alcista, solo compras"
                elif dir_1d == -1:
                    bloquear_compra = True
                    motivo_bloqueo = "Filtro 1D (A favor de 1D): 1D bajista, solo ventas"
                else:
                    bloquear_compra = True
                    bloquear_venta = True
                    motivo_bloqueo = "Bloqueo 1D (A favor de 1D): 1D sin tendencia clara"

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

        if senal_norm in ("VENTA", "VENTA DESACELERANDO", "SHORT", "SELL") and estado["bloquear_venta"]:
            return "NEUTRAL", estado
        if senal_norm in ("COMPRA", "COMPRA DESACELERANDO", "LONG", "BUY") and estado["bloquear_compra"]:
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
        score_base: float,
        factor_mtf: float,
        mult_macro: float,
        factor_estructura: float = 1.0,
        factor_entrada: float = 1.0,
    ) -> str:
        """Porcentaje de variación del entorno (MTF × Macro × Estructura × Entrada) antes del clip en [-10, +10]."""
        base = float(score_base or 0.0)
        if abs(base) <= 1e-9:
            return "0.0%"
        factor_conjunto = (
            float(factor_mtf or 1.0)
            * float(mult_macro or 1.0)
            * float(factor_estructura or 1.0)
            * float(factor_entrada or 1.0)
        )
        pct = (factor_conjunto - 1.0) * 100.0
        if abs(pct) < 1e-9:
            return "0.0%"
        return f"{pct:+.1f}%"

    @classmethod
    def _calcular_multiplicador_estructura(
        cls,
        score_base: float,
        regimen: str,
        setup: str,
        est_neto: int | float = 0,
        e4_sqz: str | int = "NEUTRAL",
        usar_regimen: bool = True,
        usar_setup: bool = True,
    ) -> float:
        """
        Calcula el multiplicador de Estructura según los checks activos (`usar_regimen` y `usar_setup`):
        - Ambos activos: usa la matriz conjunta `MATRIZ_MULT_ESTRUCTURA[Régimen][Setup]`.
        - Solo Régimen: usa `MATRIZ_MULT_REGIMEN` (respetando la excepción `0.95` de Squeeze alineado en LATERAL).
        - Solo Setup: usa `MATRIZ_MULT_SETUP` (calidad de gatillo con régimen neutro).
        - Ninguno activo o `score_base == 0`: devuelve `1.00`.
        """
        if not usar_regimen and not usar_setup:
            return 1.0

        base = float(score_base or 0.0)
        if abs(base) <= 1e-9:
            return 1.0

        dir_score = 1 if base > 0 else -1

        reg_raw = str(regimen or "TRANSICIÓN").strip().upper()
        if reg_raw == "TRANSICION":
            reg_norm = "TRANSICIÓN"
        elif reg_raw in cls.MATRIZ_MULT_ESTRUCTURA:
            reg_norm = reg_raw
        else:
            reg_norm = "TRANSICIÓN"

        setup_norm = str(setup or "-").strip().upper()
        if setup_norm not in ("PULLBACK", "SQUEEZE", "RUPTURA", "TENDENCIA", "-"):
            setup_norm = "-"

        if isinstance(e4_sqz, (int, float, np.integer, np.floating)):
            e4_dir = 1 if e4_sqz > 0 else (-1 if e4_sqz < 0 else 0)
        else:
            e4_txt = str(e4_sqz or "NEUTRAL").strip().upper()
            e4_dir = 1 if e4_txt == "LONG" else (-1 if e4_txt == "SHORT" else 0)

        if usar_regimen and not usar_setup:
            if reg_norm == "LATERAL" and e4_dir == dir_score:
                mult = 0.95
            else:
                mult = float(cls.MATRIZ_MULT_REGIMEN.get(reg_norm, 0.90))
            return round(float(np.clip(mult, 0.50, 1.15)), 2)

        est_val = float(est_neto or 0.0)
        if est_val * dir_score < 0.0:
            setup_efectivo = "-"
        elif est_val == 0.0:
            setup_efectivo = "SQUEEZE" if e4_dir == dir_score else "-"
        else:
            setup_efectivo = setup_norm

        if usar_setup and not usar_regimen:
            if setup_efectivo == "SQUEEZE" and e4_dir != dir_score:
                setup_efectivo = "-"
            mult = float(cls.MATRIZ_MULT_SETUP.get(setup_efectivo, 0.95))
            return round(float(np.clip(mult, 0.50, 1.15)), 2)

        if reg_norm == "LATERAL":
            if e4_dir == dir_score:
                setup_efectivo = "SQUEEZE"
            elif setup_efectivo == "SQUEEZE" and e4_dir != dir_score:
                setup_efectivo = "-"
        elif setup_efectivo == "SQUEEZE" and e4_dir != dir_score:
            setup_efectivo = "-"

        fila_reg = cls.MATRIZ_MULT_ESTRUCTURA[reg_norm]
        mult = float(fila_reg.get(setup_efectivo, fila_reg["-"]))
        return round(float(np.clip(mult, 0.50, 1.15)), 2)

    @staticmethod
    def _calcular_multiplicador_rvol(
        score_base: float,
        rvol: float,
        setup: str = "-",
        marco: str = "5m",
    ) -> float:
        """
        Modulador continuo por RVOL por franja horaria:
        - Normal [1.00, 1.30]: 1.00x
        - Alto (1.30 -> 2.20+): rampa lineal 1.00x -> 1.08x
        - Bajo (< 1.00): rampa hasta 0.85x en RUPTURA/SQUEEZE o 0.92x en PULLBACK/TENDENCIA.
        - En 1D/1W no penaliza volumen parcial de vela abierta (< 1.00 -> 1.00x), solo bonifica > 1.30.
        """
        base = float(score_base or 0.0)
        if abs(base) <= 1e-9:
            return 1.0
        try:
            rv = float(rvol)
        except (TypeError, ValueError):
            return 1.0
        if not np.isfinite(rv) or rv < 0.0:
            return 1.0

        es_diario_o_semanal = str(marco or "5m").strip() in ("1D", "1W")
        if rv >= 2.20:
            mult = 1.08
        elif rv > 1.30:
            mult = 1.00 + 0.08 * ((rv - 1.30) / (2.20 - 1.30))
        elif rv >= 1.00 or es_diario_o_semanal:
            mult = 1.00
        else:
            setup_norm = str(setup or "-").strip().upper()
            piso = 0.85 if setup_norm in ("RUPTURA", "SQUEEZE") else 0.92
            if rv <= 0.70:
                mult = piso
            else:
                mult = piso + (1.00 - piso) * ((rv - 0.70) / (1.00 - 0.70))

        return round(float(np.clip(mult, 0.85, 1.08)), 2)

    @staticmethod
    def _calcular_multiplicador_extension(
        score_base: float,
        ext_vwap_atr: float,
        max_ext_vwap_atr: float = 2.50,
        ext_vwap_sigma: float = 0.0,
        vwap_std: float = 0.0,
    ) -> float:
        """
        Curva progresiva anti-chasing sobre extensión a favor respecto al VWAP:
        - <= 60% del límite (ej. <= 1.50 ATR): 1.00x
        - Entre 60% y 100% del límite (1.50 -> 2.50 ATR): rampa lineal 1.00x -> 0.85x
        - >= límite o sigma extremo (> 2.2σ con > 1.5 ATR): 0.80x
        """
        base = float(score_base or 0.0)
        if abs(base) <= 1e-9:
            return 1.0

        dir_score = 1 if base > 0 else -1
        ext_a_favor = dir_score * float(ext_vwap_atr or 0.0)
        sig_a_favor = dir_score * float(ext_vwap_sigma or 0.0)
        limite = max(0.5, float(max_ext_vwap_atr or 2.50))
        inicio = 0.60 * limite

        if ext_a_favor <= inicio:
            return 1.00
        if float(vwap_std or 0.0) > 0.0 and sig_a_favor > 2.2 and ext_a_favor > 1.5:
            return 0.80
        if ext_a_favor >= limite:
            return 0.80

        frac = (ext_a_favor - inicio) / max(1e-9, limite - inicio)
        mult = 1.00 - 0.15 * frac
        return round(float(np.clip(mult, 0.80, 1.00)), 2)

    @staticmethod
    def _calcular_multiplicador_espacio(
        score_base: float,
        espacio_info: dict | None,
        gestion_riesgo_activa: bool = True,
        espacio_min_tp_pct: float = 50.0,
        espacio_min_atr: float = 1.50,
        espacio_libre_atr: float = 3.0,
    ) -> float:
        """
        Penalización progresiva por cercanía a un nivel clave delante del precio.
        Se adapta automáticamente según Gestión de Riesgo:
        - Activa: usa `room_pct_tp` (% libre hacia el TP; 100%+=1.00, umbral=0.88, 0%=0.80).
        - Desactivada: usa `room_atr` (múltiplos de ATR; libre=1.00, umbral=0.88, 0 ATR=0.80).
        """
        base = float(score_base or 0.0)
        if abs(base) <= 1e-9 or not isinstance(espacio_info, dict):
            return 1.0

        if gestion_riesgo_activa or (
            espacio_info.get("room_pct_tp") is not None
            and np.isfinite(float(espacio_info.get("room_pct_tp")))
        ):
            val = espacio_info.get("room_pct_tp")
            if val is None or not np.isfinite(float(val)):
                return 1.0
            room = max(0.0, float(val))
            umbral_min = float(np.clip(espacio_min_tp_pct, 10.0, 95.0))
            umbral_libre = 100.0
        else:
            val = espacio_info.get("room_atr")
            if val is None or not np.isfinite(float(val)):
                return 1.0
            room = max(0.0, float(val))
            umbral_min = max(0.25, float(espacio_min_atr))
            umbral_libre = max(float(espacio_libre_atr), umbral_min * 1.5, 3.0)

        if room >= umbral_libre:
            return 1.00
        if room >= umbral_min:
            frac = (room - umbral_min) / max(1e-9, umbral_libre - umbral_min)
            mult = 0.88 + 0.12 * frac
        else:
            frac = room / max(1e-9, umbral_min)
            mult = 0.80 + 0.08 * frac

        return round(float(np.clip(mult, 0.80, 1.00)), 2)

    @staticmethod
    def _combinar_multiplicador_entrada(
        mult_rvol: float = 1.0,
        mult_ext: float = 1.0,
        mult_espacio: float = 1.0,
    ) -> float:
        """Combina RVOL × Extensión × Espacio con piso 0.65 y techo 1.08 para evitar colapso o inflación."""
        raw = float(mult_rvol or 1.0) * float(mult_ext or 1.0) * float(mult_espacio or 1.0)
        return round(float(np.clip(raw, 0.65, 1.08)), 2)

    @staticmethod
    def _metricas_orb_5m(df_5m: pd.DataFrame) -> tuple[float | None, float | None, float]:
        if df_5m is None or df_5m.empty:
            return None, None, 0.0
        if len(df_5m) > 600 and isinstance(df_5m.index, pd.DatetimeIndex) and df_5m.index.is_monotonic_increasing:
            # Solo cuenta el último día: basta con la cola (un día de 5m, con pre y post, son 192 velas).
            df_5m = df_5m.iloc[-600:]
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
        apertura_orb = float(orb_df["Open"].iloc[0])
        rango_pct = (
            ((orb_h - orb_l) / apertura_orb * 100.0) if apertura_orb > 0 else 0.0
        )
        return orb_h, orb_l, rango_pct

    @staticmethod
    def extraer_niveles_clave(
        datos_ticker: dict[str, pd.DataFrame | None] | None,
        marco: str = "5m",
        ticker: str = "",
    ) -> dict[str, float]:
        """Extrae niveles institucionales clave: PDH/PDL/PDC (+PMH/PML) en intradía, PWH/PWL o QH/QL en swing."""
        if not isinstance(datos_ticker, dict):
            return {}

        niveles: dict[str, float] = {}
        clase = pares.clase(ticker)
        dec = 12 if clase else 4
        marco_str = str(marco or "5m")
        es_swing = marco_str in ("4h", "1D", "1W")

        df_m = datos_ticker.get(marco_str)
        df_5m = datos_ticker.get("5m")
        df_1d = datos_ticker.get("1D")
        df_1w = datos_ticker.get("1W")

        df_ref = df_5m if (isinstance(df_5m, pd.DataFrame) and not df_5m.empty) else df_m
        fecha_actual = None
        if isinstance(df_ref, pd.DataFrame) and not df_ref.empty:
            if "Fecha" in df_ref.columns:
                fecha_actual = df_ref["Fecha"].max()
            elif isinstance(df_ref.index, pd.DatetimeIndex):
                fecha_actual = df_ref.index[-1].date()

        if not es_swing:
            # Día anterior desde 1D (strictly < fecha_actual) o respaldo desde 5m
            prev_encontrado = False
            if isinstance(df_1d, pd.DataFrame) and not df_1d.empty:
                fechas_1d = (
                    df_1d["Fecha"]
                    if "Fecha" in df_1d.columns
                    else pd.Series(df_1d.index.date, index=df_1d.index)
                )
                df_prev = (
                    df_1d[fechas_1d < fecha_actual]
                    if fecha_actual is not None
                    else df_1d.iloc[:-1]
                )
                if not df_prev.empty:
                    ultima_prev = df_prev.iloc[-1]
                    for clave, col in (
                        ("Máx. ayer", "High"),
                        ("Mín. ayer", "Low"),
                        ("Cierre ayer", "Close"),
                    ):
                        val = float(ultima_prev[col])
                        if np.isfinite(val) and val > 0:
                            niveles[clave] = round(val, dec)
                    prev_encontrado = True

            if not prev_encontrado and isinstance(df_5m, pd.DataFrame) and not df_5m.empty and fecha_actual is not None:
                fechas_5m = (
                    df_5m["Fecha"]
                    if "Fecha" in df_5m.columns
                    else pd.Series(df_5m.index.date, index=df_5m.index)
                )
                fechas_prev = fechas_5m[fechas_5m < fecha_actual]
                if not fechas_prev.empty:
                    prev_5m = df_5m[fechas_5m == fechas_prev.max()]
                    if not prev_5m.empty:
                        niveles["Máx. ayer"] = round(float(prev_5m["High"].max()), dec)
                        niveles["Mín. ayer"] = round(float(prev_5m["Low"].min()), dec)
                        niveles["Cierre ayer"] = round(float(prev_5m["Close"].iloc[-1]), dec)

            # Pre-Market High / Low si hay velas entre 04:00 y 09:29 NY del día actual
            if (
                not clase
                and isinstance(df_5m, pd.DataFrame)
                and not df_5m.empty
                and isinstance(df_5m.index, pd.DatetimeIndex)
                and fecha_actual is not None
            ):
                fechas_5m = (
                    df_5m["Fecha"]
                    if "Fecha" in df_5m.columns
                    else pd.Series(df_5m.index.date, index=df_5m.index)
                )
                hoy_5m = df_5m[fechas_5m == fecha_actual]
                pm_df = hoy_5m.between_time("04:00", "09:29")
                if not pm_df.empty:
                    pmh = float(pm_df["High"].max())
                    pml = float(pm_df["Low"].min())
                    if np.isfinite(pmh) and pmh > 0:
                        niveles["Máx. Pre"] = round(pmh, dec)
                    if np.isfinite(pml) and pml > 0:
                        niveles["Mín. Pre"] = round(pml, dec)
        elif marco_str in ("4h", "1D"):
            if isinstance(df_1w, pd.DataFrame) and not df_1w.empty and len(df_1w) >= 2:
                prev_w = df_1w.iloc[-2]
                if fecha_actual is not None and isinstance(df_1w.index, pd.DatetimeIndex):
                    sem_actual = fecha_actual.isocalendar()[:2]
                    sem_ultima = df_1w.index[-1].date().isocalendar()[:2]
                    if sem_ultima < sem_actual:
                        prev_w = df_1w.iloc[-1]
                pwh = float(prev_w["High"])
                pwl = float(prev_w["Low"])
                if np.isfinite(pwh) and pwh > 0:
                    niveles["Máx. semana"] = round(pwh, dec)
                if np.isfinite(pwl) and pwl > 0:
                    niveles["Mín. semana"] = round(pwl, dec)
        else:
            # Marco 1W: máximo y mínimo de las últimas 12 semanas previas (trimestre)
            if isinstance(df_1w, pd.DataFrame) and len(df_1w) >= 2:
                ventana = df_1w.iloc[max(0, len(df_1w) - 13) : -1]
                if not ventana.empty:
                    qh = float(ventana["High"].max())
                    ql = float(ventana["Low"].min())
                    if np.isfinite(qh) and qh > 0:
                        niveles["Máx. 12 sem."] = round(qh, dec)
                    if np.isfinite(ql) and ql > 0:
                        niveles["Mín. 12 sem."] = round(ql, dec)

        return niveles

    @staticmethod
    def evaluar_espacio_niveles(
        precio: float,
        direccion: str | None,
        stop_dist: float,
        niveles: dict[str, float] | None,
        ratio_rr: float = 2.0,
        modo_atr: bool = False,
        atr: float = 0.0,
        espacio_min_atr: float = 1.5,
        espacio_libre_atr: float = 3.0,
        espacio_min_tp_pct: float = 50.0,
        ticker: str = "",
    ) -> dict:
        """Evalúa el espacio libre hasta el obstáculo clave más cercano en múltiplos de R (o ATR en modo legacy)."""
        if direccion not in ("COMPRA", "VENTA") or precio <= 0.0:
            return {
                "obstaculo": "",
                "nivel_precio": None,
                "room_r": None,
                "room_pct_tp": None,
                "room_atr": None,
                "texto_espacio": "-",
            }

        if not niveles:
            return {
                "obstaculo": "",
                "nivel_precio": None,
                "room_r": None,
                "room_pct_tp": None,
                "room_atr": None,
                "texto_espacio": "-",
            }

        if not modo_atr and stop_dist <= 1e-9:
            return {
                "obstaculo": "",
                "nivel_precio": None,
                "room_r": None,
                "room_pct_tp": None,
                "room_atr": None,
                "texto_espacio": "Libre",
            }

        candidatos: list[tuple[float, str, float]] = []
        if direccion == "COMPRA":
            for nombre, val in niveles.items():
                if val > precio:
                    candidatos.append((val - precio, nombre, val))
        else:
            for nombre, val in niveles.items():
                if 0.0 < val < precio:
                    candidatos.append((precio - val, nombre, val))

        if not candidatos:
            return {
                "obstaculo": "",
                "nivel_precio": None,
                "room_r": None,
                "room_pct_tp": None,
                "room_atr": None,
                "stop_dist": None if modo_atr else pares.exacto(stop_dist, ticker),
                "texto_espacio": "Libre",
            }

        dist_min, nombre_obs, precio_obs = min(candidatos, key=lambda x: x[0])

        if modo_atr:
            atr_val = float(atr) if (atr is not None and np.isfinite(atr) and float(atr) > 1e-9) else (precio * 0.002)
            room_atr = dist_min / atr_val
            min_atr = max(0.25, float(espacio_min_atr))
            umbral_libre = max(float(espacio_libre_atr), min_atr * 1.5, 3.0)
            if room_atr >= umbral_libre:
                texto = "Libre"
            elif room_atr < min_atr:
                texto = f"Cerca: {room_atr:.1f} ATR ({nombre_obs})"
            else:
                texto = f"{room_atr:.1f} ATR ({nombre_obs})"
            return {
                "obstaculo": nombre_obs,
                "nivel_precio": round(float(precio_obs), pares.decimales(precio_obs, ticker)),
                "room_r": None,
                "room_pct_tp": None,
                "room_atr": round(float(room_atr), 2),
                "dist_usd": pares.exacto(dist_min, ticker),
                "texto_espacio": texto,
            }

        room_r = dist_min / stop_dist
        rr_obj = max(0.5, float(ratio_rr))
        room_pct_tp = (room_r / rr_obj) * 100.0
        umbral_min_pct = float(np.clip(espacio_min_tp_pct, 10.0, 95.0))
        umbral_min_r = rr_obj * (umbral_min_pct / 100.0)
        room_atr_opt = (
            round(float(dist_min / float(atr)), 2)
            if (atr is not None and np.isfinite(atr) and float(atr) > 1e-9)
            else None
        )

        if room_pct_tp >= 100.0:
            texto = "Libre"
        elif room_r < umbral_min_r:
            texto = f"Cerca: {room_r:.3f}R ({nombre_obs})"
        else:
            texto = f"{room_r:.3f}R ({nombre_obs})"

        return {
            "obstaculo": nombre_obs,
            "nivel_precio": round(float(precio_obs), pares.decimales(precio_obs, ticker)),
            "room_r": round(float(room_r), 2),
            "room_pct_tp": round(float(room_pct_tp), 1),
            "room_atr": room_atr_opt,
            "dist_usd": pares.exacto(dist_min, ticker),
            "stop_dist": pares.exacto(stop_dist, ticker),
            "texto_espacio": texto,
        }

    @staticmethod
    def _dir_marco(df_marco: pd.DataFrame | None) -> int:
        """Dirección de un marco por consenso 2 de 3 (EMA 9/21, Close vs VWAP, SuperTrend), anulando chop lateral extremo."""
        if df_marco is None or df_marco.empty:
            return 0
        ultima = df_marco.iloc[-1]

        col_st = (
            "ST_Dir"
            if ("ST_Dir" in ultima.index and not pd.isna(ultima["ST_Dir"]))
            else (
                "SuperTrend_Dir"
                if ("SuperTrend_Dir" in ultima.index and not pd.isna(ultima["SuperTrend_Dir"]))
                else None
            )
        )
        for col in ("Close", "VWAP", "EMA_9", "EMA_21"):
            if col not in ultima.index or pd.isna(ultima[col]):
                return 0
        if col_st is None:
            return 0

        # Si el marco está en régimen lateral extremo (CHOP >= 61.8 y ADX < 18), se considera neutral
        chop_val = ultima["CHOP_14"] if "CHOP_14" in ultima.index else np.nan
        col_adx = "ADX" if "ADX" in ultima.index else ("ADX_14" if "ADX_14" in ultima.index else None)
        adx_val = ultima[col_adx] if col_adx is not None else np.nan
        if pd.notna(chop_val) and pd.notna(adx_val):
            try:
                if float(chop_val) >= 61.8 and float(adx_val) < 18.0:
                    return 0
            except (TypeError, ValueError):
                pass

        cierre = float(ultima["Close"])
        vwap = float(ultima["VWAP"])
        ema9 = float(ultima["EMA_9"])
        ema21 = float(ultima["EMA_21"])
        st_dir = int(ultima[col_st])

        v_vwap = 1 if cierre > vwap else (-1 if cierre < vwap else 0)
        v_ema = 1 if ema9 > ema21 else (-1 if ema9 < ema21 else 0)
        v_st = 1 if st_dir == 1 else (-1 if st_dir == -1 else 0)

        votos_long = int(v_vwap == 1) + int(v_ema == 1) + int(v_st == 1)
        votos_short = int(v_vwap == -1) + int(v_ema == -1) + int(v_st == -1)

        if votos_long >= 2 and votos_short <= 1:
            return 1
        if votos_short >= 2 and votos_long <= 1:
            return -1
        return 0

    @classmethod
    def _formatear_resumen_mtf(
        cls,
        coincidencias_long: int,
        coincidencias_short: int,
        total_m: int,
    ) -> tuple[str, int]:
        if total_m <= 0:
            return "-", 0
        if coincidencias_long == 0 and coincidencias_short == 0:
            return f"0/{total_m} NEUTRAL", 0
        if coincidencias_long > coincidencias_short:
            return f"{coincidencias_long}/{total_m} LONG", 1
        if coincidencias_short > coincidencias_long:
            return f"{coincidencias_short}/{total_m} SHORT", -1
        return f"{coincidencias_long}L/{coincidencias_short}S MIXTO", 0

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
        texto, _ = cls._formatear_resumen_mtf(
            coincidencias_long, coincidencias_short, total_m
        )
        return texto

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
        pesos_sel = [self.PESO_MARCO_MTF.get(m, 1.0) for m in activos]

        coincidencias_long = sum(1 for d in dirs_sel if d == 1)
        coincidencias_short = sum(1 for d in dirs_sel if d == -1)

        if total_m == 0:
            texto = "-"
            dir_dominante = 0
            acuerdo_long = False
            acuerdo_short = False
        else:
            texto, dir_dominante = self._formatear_resumen_mtf(
                coincidencias_long, coincidencias_short, total_m
            )

            if self.consenso_mtf_estricto:
                acuerdo_long = (coincidencias_long == total_m) and (
                    coincidencias_short == 0
                )
                acuerdo_short = (coincidencias_short == total_m) and (
                    coincidencias_long == 0
                )
            else:
                peso_total = sum(pesos_sel)
                peso_long = sum(w for d, w in zip(dirs_sel, pesos_sel) if d == 1)
                peso_short = sum(w for d, w in zip(dirs_sel, pesos_sel) if d == -1)
                acuerdo_long = (
                    (peso_long > peso_total * 0.5)
                    and (peso_long > peso_short)
                    and (coincidencias_long > coincidencias_short)
                )
                acuerdo_short = (
                    (peso_short > peso_total * 0.5)
                    and (peso_short > peso_long)
                    and (coincidencias_short > coincidencias_long)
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

    @classmethod
    def _calcular_multiplicador_mtf(
        cls,
        score_base: float,
        dirs_mtf: tuple[int, ...],
        marcos_mtf: list[str] | tuple[str, ...] | None = None,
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
        if marcos_mtf is not None and len(marcos_mtf) == len(dirs_mtf):
            pesos = [cls.PESO_MARCO_MTF.get(m, 1.0) for m in marcos_mtf]
        else:
            pesos = [1.0] * len(dirs_mtf)

        peso_total = max(1e-9, float(sum(pesos)))
        a_favor = sum(1 for d in dirs_mtf if d == dir_score)
        en_contra = sum(1 for d in dirs_mtf if d == -dir_score)
        peso_favor = sum(w for d, w in zip(dirs_mtf, pesos) if d == dir_score)
        peso_contra = sum(w for d, w in zip(dirs_mtf, pesos) if d == -dir_score)

        if a_favor == total_m and en_contra == 0:
            mult = 1.20
        elif peso_favor > 0.0 and en_contra == 0:
            mult = 1.0 + 0.15 * (peso_favor / peso_total)
        elif peso_contra > peso_favor:
            mult = 1.0 - 0.35 * (peso_contra / peso_total)
        elif peso_contra > 0.0:
            mult = 1.0 - 0.20 * (peso_contra / peso_total)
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
        return set(separar_activos(raw))

    def _pausa_activa_para_ticker(self, ticker: str) -> bool:
        if not self.pausa_inmediata_noticia:
            return False
        return en_pausa_por_noticia(ticker, self.alcance_pausa_noticia, self.tickers_pausa_noticia)

    def _multiplicador_por_impacto(self, impacto: str) -> float:
        base = float(np.clip(self.mult_evento_macro, 0.20, 1.25))
        imp = str(impacto).strip().upper()
        if imp == "ALTO":
            factor = base
        elif imp == "MEDIO":
            factor = 1.0 + (base - 1.0) * 0.5
        elif imp == "BAJO":
            factor = 1.0 + (base - 1.0) * 0.25
        else:
            factor = 1.0
        return round(float(np.clip(factor, 0.20, 1.25)), 2)

    @staticmethod
    def _es_booleano_verdadero(valor) -> bool:
        if isinstance(valor, str):
            return valor.strip().lower() in ("true", "1", "yes", "si", "sí")
        if valor is None or pd.isna(valor):
            return False
        return bool(valor)

    def _en_ventana_evento_macro(
        self, hora_ny_str: str, ticker: str, fecha_ny: str | None = None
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
        fecha_ref = fecha_ny or momento().date().isoformat()
        prioridad_impacto = {"ALTO": 3, "MEDIO": 2, "BAJO": 1}
        mejor_coincidencia: tuple[int, float, str, float] | None = None

        for ev in registros:
            if not isinstance(ev, dict):
                continue
            if not self._es_booleano_verdadero(ev.get("activo", False)):
                continue
            if not cuenta_ese_dia(ev, fecha_ref) or solo_informa(ev):
                continue

            impacto = str(ev.get("impacto", "ALTO")).strip().upper()
            if impacto not in prioridad_impacto:
                continue

            activos_ev = self._extraer_activos_evento(ev)
            if not activos_ev:
                continue
            if not activos_ev & (PARA_TODOS | {tk_up}):
                continue

            nombre = str(ev.get("evento", "Evento Macro")).strip() or "Evento Macro"
            mult_ev = self._multiplicador_por_impacto(impacto)
            prio = prioridad_impacto[impacto]

            if self._es_booleano_verdadero(ev.get("todo_el_dia", False)):
                etiqueta = f"{nombre} ({impacto}, TODO EL DÍA)"
                candidato = (prio, -mult_ev, etiqueta, mult_ev)
                if mejor_coincidencia is None or candidato[:2] > mejor_coincidencia[:2]:
                    mejor_coincidencia = candidato
                continue

            if min_actual is None:
                continue

            min_ev = self._parsear_minutos_hora(str(ev.get("hora_ny", "")))
            if min_ev is None:
                continue

            if abs(min_actual - min_ev) <= ventana_de(impacto, self.ventana_macro_min):
                etiqueta = f"{nombre} ({impacto})"
                candidato = (prio, -mult_ev, etiqueta, mult_ev)
                if mejor_coincidencia is None or candidato[:2] > mejor_coincidencia[:2]:
                    mejor_coincidencia = candidato

        if mejor_coincidencia is not None:
            return True, mejor_coincidencia[2], mejor_coincidencia[3]

        return False, "", 1.0

    @classmethod
    def evaluar_aviso_macro_banner(
        cls,
        contexto_macro_activo: bool,
        pausa_inmediata_noticia: bool,
        alcance_pausa_noticia: str,
        tickers_pausa_noticia: str,
        eventos_macro: list[dict] | pd.DataFrame | None,
        ventana_macro_min: int,
        hora_ref_hhmm: str,
        modo_macro: str = "NORMAL",
        bloquear_evento_macro: bool = False,
        minutos_aviso_previo: int = 30,
        fecha_ref: str | None = None,
    ) -> str:
        """Genera un aviso compacto para el tablero si hay pausa activa o eventos en curso, próximos (<=30 min) o de
        todo el día. Salen todos: uno de todo el día no tapa al que está a punto de salir."""
        if not contexto_macro_activo:
            return ""

        if pausa_inmediata_noticia:
            tks = str(tickers_pausa_noticia or "").strip()
            if str(alcance_pausa_noticia).strip() != "Solo activos indicados":
                return "⛔ **Pausa por noticia activa:** señales detenidas para todos los activos."
            if tks:
                return f"⛔ **Pausa por noticia activa** para `{tks}`."

        registros: list[dict] = []
        if isinstance(eventos_macro, pd.DataFrame) and not eventos_macro.empty:
            registros = eventos_macro.to_dict(orient="records")
        elif isinstance(eventos_macro, list):
            registros = list(eventos_macro)

        min_actual = cls._parsear_minutos_hora(str(hora_ref_hhmm or ""))
        prio_imp = {"ALTO": 3, "MEDIO": 2, "BAJO": 1}
        en_curso: list[tuple[int, str]] = []
        proximos: dict[int, list[tuple[int, str]]] = {}  # por minutos que faltan
        todo_dia: list[tuple[int, str]] = []

        for ev in registros:
            if not isinstance(ev, dict):
                continue
            if not cls._es_booleano_verdadero(ev.get("activo", False)):
                continue
            if not cuenta_ese_dia(ev, fecha_ref or momento().date().isoformat()) or solo_informa(ev):
                continue
            impacto = str(ev.get("impacto", "ALTO")).strip().upper()
            if impacto not in prio_imp:
                impacto = "ALTO"
            prio = prio_imp[impacto]
            nombre = str(ev.get("evento", "Evento Macro")).strip() or "Evento Macro"
            activos_txt = str(ev.get("activos", "TODOS")).strip().upper() or "TODOS"
            alcance_etq = "" if activos_txt in ("TODOS", "ALL") else f" · {activos_txt}"
            pausa_etq = " · señales pausadas" if bloquear_evento_macro else ""

            if cls._es_booleano_verdadero(ev.get("todo_el_dia", False)):
                todo_dia.append((-prio, f"{nombre} ({impacto}{alcance_etq}{pausa_etq})"))
                continue

            if min_actual is None:
                continue
            hora_ev = str(ev.get("hora_ny", "")).strip()
            min_ev = cls._parsear_minutos_hora(hora_ev)
            if min_ev is None:
                continue

            vent = ventana_de(impacto, ventana_macro_min)
            diff = min_ev - min_actual
            if -vent <= diff <= 0:
                en_curso.append((-prio, f"{nombre} ({hora_ev} NY · {impacto}{alcance_etq}{pausa_etq})"))
            elif 0 < diff <= max(vent, int(minutos_aviso_previo)):
                # Aún no ha salido, pero dentro de su ventana ya frena las señales.
                pausa_pr = pausa_etq if diff <= vent else ""
                proximos.setdefault(diff, []).append((-prio, f"{nombre} ({hora_ev} NY · {impacto}{alcance_etq}{pausa_pr})"))

        def _juntos(evs: list[tuple[int, str]]) -> str:
            return " y ".join(t for _, t in sorted(evs, key=lambda x: x[0]))

        avisos = [f"⏰ **Evento macro en curso:** {_juntos(en_curso)}."] if en_curso else []
        avisos += [f"⏰ **Evento próximo en {d} min:** {_juntos(evs)}." for d, evs in sorted(proximos.items())]
        if todo_dia:
            avisos.append(f"⏰ **Evento macro todo el día:** {_juntos(todo_dia)}.")
        if avisos:
            return " ".join(avisos)
        if str(modo_macro).strip().upper() == "EVENTO_PROXIMO" and bloquear_evento_macro:
            return "⏰ **Modo evento próximo activo:** señales pausadas por noticia o dato."
        return ""

    def _calcular_multiplicador_macro(
        self,
        score_base: float,
        hora_ny_str: str,
        ticker: str,
        fecha_ny: str | None = None,
    ) -> tuple[float, bool, str]:
        if not getattr(self, "contexto_macro_activo", True):
            return 1.0, False, "DESACTIVADO"

        pausa_tk = self._pausa_activa_para_ticker(ticker)
        en_ventana, detalle_ev, mult_ev = self._en_ventana_evento_macro(
            hora_ny_str, ticker, fecha_ny
        )

        mult_entorno = self._multiplicador_entorno(score_base)

        def _con_entorno(mult: float) -> float:
            # Un evento que frena nunca deja la señal más fuerte de lo que ya la dejaba la escena; en 1.00 no cambia nada.
            return mult_entorno if mult == 1.0 else (min(mult, mult_entorno) if mult < 1.0 else mult)

        if pausa_tk:
            return (
                _con_entorno(round(float(np.clip(self.mult_evento_macro, 0.20, 1.25)), 2)),
                True,
                "PAUSA NOTICIA",
            )

        if en_ventana:
            return _con_entorno(mult_ev), True, detalle_ev

        return mult_entorno, False, self.modo_macro

    def _multiplicador_entorno(self, score_base: float) -> float:
        """Multiplicador de la escena (entorno y dirección) para una señal con esa confluencia."""
        if score_base > 0:
            dir_score = 1
        elif score_base < 0:
            dir_score = -1
        else:
            return 1.0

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

        return round(float(np.clip(mult, 0.20, 1.25)), 2)