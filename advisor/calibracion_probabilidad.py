from __future__ import annotations

import math
import numpy as np
import pandas as pd
from advisor.desaceleracion import _construir_series_historicas
from advisor import factores_probabilidad as fp
import config
from nucleo import pares
from signal_history import SignalHistoryManager
from stop_loss_calculator import (
    calcular_distancia_stop_loss,
    normalizar_direccion_veredicto,
    normalizar_metodo_sl,
)


_CALIBRACION_REV = 7


def normalizar_multiplo_r(valor, default: float = 1.0) -> float:
    """Normaliza un múltiplo de R al paso de 0.5 dentro del rango [0.5, 10.0]."""
    try:
        v = float(valor)
    except (TypeError, ValueError):
        v = float(default)
    if not np.isfinite(v):
        v = float(default)
    v = float(np.clip(v, 0.5, 10.0))
    return round(round(v * 2.0) / 2.0, 1)


def formatear_etiqueta_r(objetivo_r: float | None) -> str:
    """Formatea un múltiplo de R limpio: 1.0 -> '+1R', 1.5 -> '+1.5R', 2.0 -> '+2R'."""
    r_n = normalizar_multiplo_r(objetivo_r, default=1.0)
    return f"+{int(round(r_n))}R" if abs(r_n - round(r_n)) < 1e-6 else f"+{r_n:.1f}R"


_ETIQUETAS_METODO_SL_CORTO: dict[str, str] = {
    "ATR + Piso mínimo": "ATR + Piso",
    "Porcentaje fijo del precio": "% Fijo",
    "Estructura reciente": "Estructura",
    "Rango ORB": "ORB",
    "Bandas de volatilidad": "Bandas",
    "Rango de velas / canal": "Canal",
}


def formatear_metodo_sl_corto(metodo_sl: str | None) -> str:
    """Devuelve una etiqueta compacta del método de Stop Loss (1R) para cabeceras de tabla."""
    m_norm = normalizar_metodo_sl(metodo_sl)
    return _ETIQUETAS_METODO_SL_CORTO.get(m_norm, m_norm)


def normalizar_sl_cfg_calibracion(raw: dict | None = None) -> dict:
    """Normaliza la configuración de 1R (Stop Loss) usada cuando Gestión de Riesgo está desactivada."""
    src = raw if isinstance(raw, dict) else {}

    def _flt(val, default: float, lo: float, hi: float) -> float:
        try:
            v = float(val)
            if not np.isfinite(v):
                v = float(default)
        except (TypeError, ValueError):
            v = float(default)
        return float(np.clip(v, lo, hi))

    def _int(val, default: int, lo: int, hi: int) -> int:
        try:
            v = int(round(float(val)))
        except (TypeError, ValueError):
            v = int(default)
        return int(np.clip(v, lo, hi))

    tipo_piso = str(src.get("tipo_piso_sl", getattr(config, "TIPO_PISO_SL", "%"))).strip()
    if tipo_piso not in ("%", "$"):
        tipo_piso = "%"

    tipo_delta = str(src.get("tipo_delta_sl", getattr(config, "TIPO_DELTA_SL", "%"))).strip()
    if tipo_delta not in ("%", "$"):
        tipo_delta = "%"

    delta_val = _flt(
        src.get("delta_sl_valor", src.get("delta_sl_pct", getattr(config, "DELTA_SL_PCT", 0.10))),
        float(getattr(config, "DELTA_SL_PCT", 0.10)),
        0.0,
        10000.0,
    )
    return {
        "metodo_sl": normalizar_metodo_sl(src.get("metodo_sl", "ATR + Piso mínimo")),
        "mult_atr_sl": _flt(
            src.get("mult_atr_sl", getattr(config, "MULT_ATR_SL", 1.50)),
            float(getattr(config, "MULT_ATR_SL", 1.50)),
            0.25,
            6.00,
        ),
        "piso_sl_pct": _flt(
            src.get("piso_sl_valor", src.get("piso_sl_pct", getattr(config, "PISO_SL_PCT", 0.20))),
            float(getattr(config, "PISO_SL_PCT", 0.20)),
            0.0,
            10000.0,
        ),
        "tipo_piso_sl": tipo_piso,
        "sl_pct_fijo": _flt(
            src.get("sl_pct_fijo", getattr(config, "SL_PCT_FIJO", 0.50)),
            float(getattr(config, "SL_PCT_FIJO", 0.50)),
            0.05,
            10.00,
        ),
        "lookback_estructura_sl": _int(
            src.get("lookback_estructura_sl", getattr(config, "LOOKBACK_ESTRUCTURA_SL", 20)),
            int(getattr(config, "LOOKBACK_ESTRUCTURA_SL", 20)),
            5,
            100,
        ),
        "mult_rango_sl": _flt(
            src.get("mult_rango_sl", getattr(config, "MULT_RANGO_SL", 1.00)),
            float(getattr(config, "MULT_RANGO_SL", 1.00)),
            0.25,
            4.00,
        ),
        "delta_sl_valor": delta_val,
        "tipo_delta_sl": tipo_delta,
        "delta_sl_pct": float(delta_val) if tipo_delta == "%" else 0.0,
    }


def resolver_config_r_calibracion(
    params: dict | None,
    *,
    objetivo_r_override: float | None = None,
) -> dict:
    """
    Resuelve el objetivo `+R` y la configuración de Stop Loss (`1R`) usada para calibrar:
    - Con Gestión de Riesgo ACTIVA: `+R` = `ratio_rr` (paso 0.5) y `1R` = método SL seleccionado.
    - Con Gestión de Riesgo DESACTIVADA: `+R` = `objetivo_r_calibracion` (de la pestaña 5, por defecto `1.0R`)
      y `1R` = `sl_cfg_calibracion` configurado en la pestaña 5 (por defecto `ATR + Piso mínimo`).
    """
    p = params if isinstance(params, dict) else {}
    gestion_activa = bool(p.get("gestion_riesgo_activa", True))

    if gestion_activa:
        obj_r_base = normalizar_multiplo_r(p.get("ratio_rr", 2.0), default=2.0)
        sig_sync_rr = (True, float(obj_r_base))
        sl_cfg = {
            "metodo_sl": normalizar_metodo_sl(p.get("metodo_sl", "ATR + Piso mínimo")),
            "mult_atr_sl": float(p.get("mult_atr_sl", getattr(config, "MULT_ATR_SL", 1.50))),
            "piso_sl_pct": float(p.get("piso_sl_valor", p.get("piso_sl_pct", getattr(config, "PISO_SL_PCT", 0.20)))),
            "tipo_piso_sl": str(p.get("tipo_piso_sl", getattr(config, "TIPO_PISO_SL", "%"))),
            "sl_pct_fijo": float(p.get("sl_pct_fijo", getattr(config, "SL_PCT_FIJO", 0.50))),
            "lookback_estructura_sl": int(p.get("lookback_estructura_sl", getattr(config, "LOOKBACK_ESTRUCTURA_SL", 20))),
            "mult_rango_sl": float(p.get("mult_rango_sl", getattr(config, "MULT_RANGO_SL", 1.00))),
            "delta_sl_valor": float(p.get("delta_sl_valor", p.get("delta_sl_pct", getattr(config, "DELTA_SL_PCT", 0.10)))),
            "tipo_delta_sl": str(p.get("tipo_delta_sl", getattr(config, "TIPO_DELTA_SL", "%"))),
            "delta_sl_pct": float(p.get("delta_sl_pct", getattr(config, "DELTA_SL_PCT", 0.10))),
        }
    else:
        obj_r_base = normalizar_multiplo_r(
            p.get("objetivo_r_calibracion", 1.0), default=1.0
        )
        sig_sync_rr = (False, 1.0)
        sl_cfg = normalizar_sl_cfg_calibracion(p.get("sl_cfg_calibracion"))

    obj_r_eff = (
        normalizar_multiplo_r(objetivo_r_override, default=obj_r_base)
        if objetivo_r_override is not None
        else obj_r_base
    )
    firma = (
        bool(gestion_activa),
        float(obj_r_eff),
        str(sl_cfg["metodo_sl"]),
        round(float(sl_cfg["mult_atr_sl"]), 4),
        round(float(sl_cfg["piso_sl_pct"]), 4),
        str(sl_cfg["tipo_piso_sl"]),
        round(float(sl_cfg["sl_pct_fijo"]), 4),
        int(sl_cfg["lookback_estructura_sl"]),
        round(float(sl_cfg["mult_rango_sl"]), 4),
        round(float(sl_cfg["delta_sl_valor"]), 4),
        str(sl_cfg["tipo_delta_sl"]),
    )
    return {
        "gestion_riesgo_activa": gestion_activa,
        "objetivo_r": obj_r_eff,
        "objetivo_r_base": obj_r_base,
        "sig_sync_rr": sig_sync_rr,
        "etiqueta_r": formatear_etiqueta_r(obj_r_eff),
        "sl_cfg": sl_cfg,
        "metodo_sl": str(sl_cfg["metodo_sl"]),
        "firma": firma,
    }


BINS_CONFLUENCIA_DEFAULT: tuple[tuple[float, float, str], ...] = (
    (0.0, 4.5, "<4.5"),
    (4.5, 5.5, "4.5–5.5"),
    (5.5, 6.5, "5.5–6.5"),
    (6.5, 7.5, "6.5–7.5"),
    (7.5, 8.5, "7.5–8.5"),
    (8.5, 100.0, "8.5+"),
)


# Probabilidad base interpolada por |Confluencia| (la usa el ajuste por factores de contexto).
def _prob_desde_bins(bins: list[dict], abs_scores: np.ndarray) -> np.ndarray:
    """Probabilidad calibrada (0–1) interpolada por |Confluencia|, igual que `predecir_probabilidad`."""
    xs = np.array([float(b["score_medio"]) for b in bins], dtype=float)
    ys = np.array([float(b["prob_calibrada_pct"]) for b in bins], dtype=float)
    return np.clip(np.interp(abs_scores, xs, ys), 1.0, 99.0) / 100.0


def intervalo_wilson(exitos: int, n: int, z: float = 1.96) -> tuple[float, float]:
    """Intervalo de confianza de Wilson (en %) para una proporción binomial."""
    if n <= 0:
        return 0.0, 100.0
    p = max(0.0, min(1.0, float(exitos) / float(n)))
    z2 = z * z
    denom = 1.0 + z2 / n
    centro = (p + z2 / (2.0 * n)) / denom
    margen = (z / denom) * math.sqrt((p * (1.0 - p) + z2 / (4.0 * n)) / n)
    lo = max(0.0, centro - margen) * 100.0
    hi = min(1.0, centro + margen) * 100.0
    return round(lo, 1), round(hi, 1)


def regresion_isotonica_pava(
    valores: list[float],
    pesos: list[float] | None = None,
) -> list[float]:
    """
    Pool Adjacent Violators Algorithm (PAVA) no decreciente.
    Garantiza que la probabilidad calibrada sea monótona respecto a |Confluencia|.
    """
    if not valores:
        return []
    w_arr = [1.0] * len(valores) if pesos is None else [max(1e-6, float(w)) for w in pesos]
    bloques: list[list[float]] = []  # [suma_ponderada, peso_total, conteo]
    for y_v, w_v in zip(valores, w_arr):
        bloques.append([float(y_v) * w_v, w_v, 1])
        while len(bloques) >= 2:
            prom_prev = bloques[-2][0] / bloques[-2][1]
            prom_curr = bloques[-1][0] / bloques[-1][1]
            if prom_prev > prom_curr:
                b_curr = bloques.pop()
                bloques[-1][0] += b_curr[0]
                bloques[-1][1] += b_curr[1]
                bloques[-1][2] += b_curr[2]
            else:
                break
    salida: list[float] = []
    for s_p, w_t, cnt in bloques:
        prom = s_p / w_t
        salida.extend([prom] * int(cnt))
    return salida


_MINUTOS_MARCO: dict[str, int] = {"5m": 5, "15m": 15, "1h": 60, "4h": 240, "1D": 1440, "1W": 10080}


class _SenalesEntreno:
    """Señales para entrenar ya convertidas, para que cada sub-modelo solo tenga que elegir las suyas."""

    def __init__(self, df: pd.DataFrame | None, marco: str | None):
        self._df = df if isinstance(df, pd.DataFrame) and not df.empty else None
        self.direccion = self.ajustes = self._tickers = self._tramos = None
        self.y = self.abs_s = np.empty(0)
        self._valida = np.zeros(0, dtype=bool)
        if self._df is None:
            return
        if "veredicto" in df.columns:
            self.direccion = np.array([normalizar_direccion_veredicto(v) for v in df["veredicto"]], dtype=object)
        if "ticker" in df.columns:
            self._tickers = df["ticker"].astype(str).str.strip().str.upper().to_numpy(dtype=object)
        self._valida = np.zeros(len(df), dtype=bool)
        if "exito_1r" not in df.columns or "confluencia" not in df.columns:
            return
        self.y = pd.to_numeric(df["exito_1r"], errors="coerce").to_numpy(dtype=float, na_value=np.nan)
        self.abs_s = np.abs(pd.to_numeric(df["confluencia"], errors="coerce").to_numpy(dtype=float, na_value=np.nan))
        self._valida = np.isin(self.y, [0.0, 1.0]) & ~np.isnan(self.abs_s)
        if marco and "marco" in df.columns:
            self._valida &= (df["marco"].astype(str).str.strip() == str(marco).strip()).to_numpy(dtype=bool)
        if "ajustes_avanzados" in df.columns:
            self.ajustes = df["ajustes_avanzados"].to_numpy(dtype=object)

    def validas(self, elegidas: np.ndarray | None) -> np.ndarray:
        """Posiciones de las señales resueltas y con confluencia entre las `elegidas` (None = todas)."""
        return np.flatnonzero(self._valida if elegidas is None else (self._valida & elegidas))

    def por_ticker(self, elegidas: np.ndarray | None):
        """(activo, máscara de sus señales) de cada activo con alguna señal entre las `elegidas`."""
        if self._tickers is None:
            return
        tks = self._tickers if elegidas is None else self._tickers[elegidas]
        for tk in sorted({t for t in tks if t}):
            de_tk = self._tickers == tk
            yield tk, (de_tk if elegidas is None else (de_tk & elegidas))

    def tramos(self) -> dict[str, np.ndarray]:
        """Tramo de cada factor en cada señal (se calculan la primera vez que hacen falta)."""
        if self._tramos is None:
            tr = fp._tramos_df(self._df)
            self._tramos = {f: tr[f"t_{f}"].to_numpy(dtype=object) for f in fp.FACTORES}
        return self._tramos


class CalibradorProbabilidad:
    """
    Convierte el score de Confluencia en una probabilidad empírica calibrada de alcanzar +1R
    antes de -1R, usando suavizado Beta-Binomial + regresión isotónica (PAVA) + IC de Wilson.
    """

    MIN_MUESTRAS_DEFAULT = 20
    # Con |Confluencia| ≤ este valor la dirección no es clara: Prob. Éxito usa la muestra de Ambos.
    ZONA_AMBOS_CONFLUENCIA = 1.5
    ALPHA_PRIOR = 4.0

    @classmethod
    def entrenar_desde_df(
        cls,
        df_senales: pd.DataFrame | None,
        *,
        marco: str | None = None,
        min_muestras: int = MIN_MUESTRAS_DEFAULT,
        fuente: str = "Historial grabado",
        objetivo_r: float = 1.0,
        metodo_sl: str = "ATR + Piso mínimo",
        por_activo: bool = False,
        por_direccion: bool = True,
        ajuste_factores: bool = True,
    ) -> dict:
        """Modelo de Prob. Éxito. Con `por_activo`, además un sub-modelo por activo (+R, método de R, Ajustes
        Avanzados y Activo) y, con `por_direccion`, otro por dirección del veredicto (COMPRA / VENTA), cada uno con
        sus sub-modelos por activo. Las señales se preparan una sola vez y cada sub-modelo toma las suyas."""
        base = _SenalesEntreno(df_senales, marco)
        fijo = {
            "marco": marco or "Todos",
            "fuente": fuente,
            "objetivo_r": normalizar_multiplo_r(objetivo_r, default=1.0),
            "metodo_sl": str(metodo_sl),
            "min_muestras": int(min_muestras),
        }

        def con_activos(elegidas: np.ndarray | None = None) -> dict:
            modelo_g = cls._modelo_base(base, elegidas, fijo)
            por_ticker: dict[str, dict] = {}
            for tk, de_tk in base.por_ticker(elegidas):
                m_tk = cls._modelo_base(base, de_tk, fijo)
                m_tk["activo"] = tk
                por_ticker[tk] = m_tk
            modelo_g["por_ticker"] = por_ticker
            return modelo_g

        if not por_activo:
            return cls._modelo_base(base, None, fijo)
        modelo_amb = con_activos()
        if not por_direccion:
            return modelo_amb
        por_dir: dict[str, dict] = {}
        if base.direccion is not None:
            for d in ("COMPRA", "VENTA"):
                m_d = con_activos(base.direccion == d)
                m_d["direccion"] = d
                por_dir[d] = m_d
        modelo_amb["por_direccion"] = por_dir
        # Fases 2 y 3: ajuste combinado por factores sobre la probabilidad base de cada activo y dirección.
        ajuste = cls._entrenar_ajuste_factores(df_senales, modelo_amb, marco=marco)
        modelo_amb["ajuste_factores_info"] = ajuste
        if ajuste_factores:
            modelo_amb["ajuste_factores"] = ajuste
            for m_d in por_dir.values():
                m_d["ajuste_factores"] = ajuste
                for m_tk in (m_d.get("por_ticker") or {}).values():
                    m_tk["ajuste_factores"] = ajuste
        return modelo_amb

    @classmethod
    def _modelo_base(cls, base: "_SenalesEntreno", elegidas: np.ndarray | None, fijo: dict) -> dict:
        """Modelo de las señales `elegidas` (máscara sobre todas las filas; None = todas), sin sub-modelos."""
        idx = base.validas(elegidas)
        n_total = int(len(idx))
        if n_total == 0:
            return {
                "suficiente": False,
                "n_total": 0,
                "exitos_total": 0,
                "tasa_base_pct": None,
                "marco": fijo["marco"],
                "fuente": fijo["fuente"],
                "objetivo_r": fijo["objetivo_r"],
                "metodo_sl": fijo["metodo_sl"],
                "config_mezcladas": False,
                "min_muestras": fijo["min_muestras"],
                "bins": [],
            }

        y, abs_s = base.y[idx], base.abs_s[idx]
        exitos_total = int(y.sum())
        tasa_base = exitos_total / float(n_total)
        configs_distintas = 0
        if base.ajustes is not None:
            configs_distintas = sum(1 for v in pd.unique(base.ajustes[idx]) if pd.notna(v) and str(v).strip())

        bins_raw: list[dict] = []
        for lo, hi, etq in BINS_CONFLUENCIA_DEFAULT:
            m = (abs_s >= lo) & (abs_s < hi)
            n_b = int(m.sum())
            if n_b == 0:
                continue
            k_b = int(y[m].sum())
            prob_emp = k_b / float(n_b)
            # Suavizado Beta-Binomial hacia la tasa base global para evitar extremos con pocos datos
            prob_suav = (k_b + cls.ALPHA_PRIOR * tasa_base) / (n_b + cls.ALPHA_PRIOR)
            ic_lo, ic_hi = intervalo_wilson(k_b, n_b)
            bins_raw.append(
                {
                    "rango": etq,
                    "lo": float(lo),
                    "hi": float(hi),
                    "score_medio": round(float(abs_s[m].mean()), 2),
                    "n": n_b,
                    "exitos": k_b,
                    "prob_emp_pct": round(prob_emp * 100.0, 1),
                    "prob_suav_raw": prob_suav,
                    "ic_inf_pct": ic_lo,
                    "ic_sup_pct": ic_hi,
                }
            )

        if bins_raw:
            iso_vals = regresion_isotonica_pava(
                [b["prob_suav_raw"] for b in bins_raw],
                [float(b["n"]) for b in bins_raw],
            )
            for b, p_iso in zip(bins_raw, iso_vals):
                b["prob_calibrada_pct"] = round(max(1.0, min(99.0, p_iso * 100.0)), 1)
                b.pop("prob_suav_raw", None)

        return {
            "suficiente": bool(n_total >= fijo["min_muestras"] and len(bins_raw) > 0),
            "n_total": n_total,
            "exitos_total": exitos_total,
            "tasa_base_pct": round(tasa_base * 100.0, 1),
            "marco": fijo["marco"],
            "fuente": fijo["fuente"],
            "objetivo_r": fijo["objetivo_r"],
            "metodo_sl": fijo["metodo_sl"],
            "config_mezcladas": bool(configs_distintas > 1),
            "min_muestras": fijo["min_muestras"],
            "bins": bins_raw,
            # Fase 1: acierto real frente a la base por factor y tramo (tabla de 5️⃣ Calibración).
            "diagnostico_factores": (
                fp.diagnostico_de_tramos(
                    {f: col[idx] for f, col in base.tramos().items()}, y, _prob_desde_bins(bins_raw, abs_s)
                )
                if bins_raw
                else {}
            ),
        }

    @staticmethod
    def modelo_para_activo(modelo: dict | None, ticker: str | None) -> dict | None:
        """
        Devuelve el sub-modelo del activo cuando el modelo se entrenó por activo.
        Si el activo no tiene señales, devuelve un modelo vacío (muestra 0) — nunca el global.
        """
        if not isinstance(modelo, dict) or not isinstance(modelo.get("por_ticker"), dict):
            return modelo
        tk = str(ticker or "").strip().upper()
        sub_m = modelo["por_ticker"].get(tk)
        if isinstance(sub_m, dict):
            return sub_m
        return {
            "suficiente": False,
            "n_total": 0,
            "exitos_total": 0,
            "tasa_base_pct": None,
            "marco": modelo.get("marco", "Todos"),
            "fuente": modelo.get("fuente", ""),
            "objetivo_r": modelo.get("objetivo_r", 1.0),
            "metodo_sl": modelo.get("metodo_sl", ""),
            "config_mezcladas": False,
            "min_muestras": int(modelo.get("min_muestras", CalibradorProbabilidad.MIN_MUESTRAS_DEFAULT)),
            "bins": [],
            "activo": tk,
        }

    @staticmethod
    def modelo_para_direccion(modelo: dict | None, direccion: str | None) -> dict | None:
        """
        Devuelve el modelo de la dirección ('COMPRA' / 'VENTA') si se entrenó por dirección.
        Con 'Ambos' (o sin dirección) devuelve el combinado. Si la dirección no tiene señales,
        devuelve un modelo vacío (muestra 0), nunca el combinado.
        """
        if not isinstance(modelo, dict):
            return modelo
        d = normalizar_direccion_veredicto(direccion)
        if d is None or not isinstance(modelo.get("por_direccion"), dict):
            return modelo
        sub_d = modelo["por_direccion"].get(d)
        if isinstance(sub_d, dict):
            return sub_d
        return {
            "suficiente": False,
            "n_total": 0,
            "exitos_total": 0,
            "tasa_base_pct": None,
            "marco": modelo.get("marco", "Todos"),
            "fuente": modelo.get("fuente", ""),
            "objetivo_r": modelo.get("objetivo_r", 1.0),
            "metodo_sl": modelo.get("metodo_sl", ""),
            "config_mezcladas": False,
            "min_muestras": int(modelo.get("min_muestras", CalibradorProbabilidad.MIN_MUESTRAS_DEFAULT)),
            "bins": [],
            "por_ticker": {},
            "direccion": d,
        }

    @staticmethod
    def direccion_de_senal(veredicto, score=None) -> str | None:
        """
        Dirección con la que se busca la probabilidad: la del veredicto (COMPRA/VENTA, incluidas las
        variantes 'DESACELERANDO' o 'SIN CAPITAL'). Si el veredicto no es compra ni venta (neutral),
        devuelve None → se usa el modelo combinado de Ambos. `score` se conserva por compatibilidad.
        """
        d = normalizar_direccion_veredicto(veredicto)
        if d is not None:
            return d
        v = str(veredicto or "").strip().upper()
        if v.startswith("COMPRA"):
            return "COMPRA"
        if v.startswith("VENTA"):
            return "VENTA"
        return None

    @staticmethod
    def modelo_para_senal(modelo: dict | None, ticker: str | None, veredicto=None, score=None) -> dict | None:
        """
        Modelo de la dirección y, dentro de él, el del activo. La dirección se toma del SIGNO de la
        confluencia (> +1.5 → COMPRA, < -1.5 → VENTA; entre -1.5 y +1.5, ambos inclusive → Ambos);
        solo si no hay confluencia se usa el veredicto.
        """
        direccion = None
        try:
            sc = float(score)
            if np.isfinite(sc):
                lim = CalibradorProbabilidad.ZONA_AMBOS_CONFLUENCIA
                direccion = "COMPRA" if sc > lim else ("VENTA" if sc < -lim else None)
            else:
                direccion = CalibradorProbabilidad.direccion_de_senal(veredicto)
        except (TypeError, ValueError):
            direccion = CalibradorProbabilidad.direccion_de_senal(veredicto)
        return CalibradorProbabilidad.modelo_para_activo(
            CalibradorProbabilidad.modelo_para_direccion(modelo, direccion), ticker
        )

    @staticmethod
    def predecir_probabilidad(modelo: dict | None, score: float | None) -> dict:
        """Devuelve la probabilidad calibrada de +1R para un valor de Confluencia dado."""
        if score is None or not np.isfinite(float(score)):
            return {
                "prob_pct": None,
                "etiqueta": "-",
                "detalle": "Sin puntaje de confluencia.",
                "n_bucket": 0,
                "n_total": 0,
                "ic_inf_pct": None,
                "ic_sup_pct": None,
            }

        if not isinstance(modelo, dict):
            return {
                "prob_pct": None,
                "etiqueta": "n/d",
                "detalle": "Sin modelo de calibración cargado.",
                "n_bucket": 0,
                "n_total": 0,
                "ic_inf_pct": None,
                "ic_sup_pct": None,
            }

        n_tot = int(modelo.get("n_total", 0))
        min_m = int(modelo.get("min_muestras", CalibradorProbabilidad.MIN_MUESTRAS_DEFAULT))
        etq_r = formatear_etiqueta_r(modelo.get("objetivo_r", 1.0))
        bins = modelo.get("bins") or []
        if not modelo.get("suficiente") or not bins:
            return {
                "prob_pct": None,
                "etiqueta": f"n/d (N={n_tot})",
                "detalle": (
                    f"Muestra insuficiente ({n_tot}/{min_m} señales resueltas a {etq_r}/-1R). "
                    "Graba señales o ejecuta la calibración histórica en Señales y Calibración."
                ),
                "n_bucket": 0,
                "n_total": n_tot,
                "ic_inf_pct": None,
                "ic_sup_pct": None,
            }

        abs_s = abs(float(score))
        xs = np.array([float(b["score_medio"]) for b in bins], dtype=float)
        ys = np.array([float(b["prob_calibrada_pct"]) for b in bins], dtype=float)
        prob_interp = float(np.interp(abs_s, xs, ys))
        prob_rnd = round(max(1.0, min(99.0, prob_interp)), 0)

        bin_match = next(
            (b for b in bins if float(b["lo"]) <= abs_s < float(b["hi"])),
            bins[-1] if abs_s >= float(bins[-1]["lo"]) else bins[0],
        )
        n_b = int(bin_match["n"])
        ic_lo = float(bin_match["ic_inf_pct"])
        ic_hi = float(bin_match["ic_sup_pct"])
        fuente = str(modelo.get("fuente", "Historial"))
        return {
            "prob_pct": float(prob_rnd),
            "etiqueta": f"{prob_rnd:.0f}% (N={n_b})",
            "detalle": (
                f"Prob. calibrada de {etq_r}: {prob_rnd:.0f}% · Rango {bin_match['rango']} "
                f"(N={n_b} en rango, IC 95%: {ic_lo:.0f}%–{ic_hi:.0f}% · Total N={n_tot} · {fuente})."
            ),
            "n_bucket": n_b,
            "n_total": n_tot,
            "ic_inf_pct": ic_lo,
            "ic_sup_pct": ic_hi,
        }

    @classmethod
    def _entrenar_ajuste_factores(cls, df_senales, modelo: dict, *, marco: str | None) -> dict:
        """Prepara las señales (probabilidad base de su activo y dirección) y entrena el ajuste."""
        try:
            if not isinstance(df_senales, pd.DataFrame) or df_senales.empty:
                return {}
            df = df_senales.copy()
            if marco and "marco" in df.columns:
                df = df[df["marco"].astype(str).str.strip() == str(marco).strip()]
            if "exito_1r" not in df.columns or "confluencia" not in df.columns or "veredicto" not in df.columns:
                return {}
            df["_y"] = pd.to_numeric(df["exito_1r"], errors="coerce")
            df["_s"] = pd.to_numeric(df["confluencia"], errors="coerce")
            df = df[df["_y"].isin([0.0, 1.0]) & df["_s"].notna()].copy()
            if df.empty:
                return {}
            if "_ts" not in df.columns and "vela_ts" in df.columns:
                df["_ts"] = df["vela_ts"]
            pred = np.full(len(df), np.nan)
            for k, (tk, ver, sc) in enumerate(zip(df.get("ticker", pd.Series([""] * len(df))), df["veredicto"], df["_s"])):
                d = normalizar_direccion_veredicto(ver)
                if d not in ("COMPRA", "VENTA"):
                    continue
                sub = cls.modelo_para_activo(cls.modelo_para_direccion(modelo, d), tk)
                bins = (sub or {}).get("bins") or []
                if bins:
                    pred[k] = float(_prob_desde_bins(bins, np.array([abs(float(sc))]))[0])
            return fp.entrenar_ajuste_factores(df, pred)
        except Exception:
            return {}

    @staticmethod
    def ajuste_factores_para_senal(modelo: dict | None, ticker, score, prob_base_pct: float, valores: dict | None) -> dict | None:
        """Ajuste de Prob. Éxito por factores para el sub-modelo (activo + dirección) de la señal."""
        if not isinstance(modelo, dict) or not isinstance(valores, dict):
            return None
        return fp.ajuste_para_senal(modelo.get("ajuste_factores"), str(ticker or ""), score, prob_base_pct, valores)

    @classmethod
    def generar_muestra_historica_desde_mtf(
        cls,
        advisor,
        datos_mtf: dict | None,
        *,
        marco: str = "5m",
        max_velas: int = 180,
        mult_atr_sl: float = 1.50,
        objetivo_r: float = 1.0,
        sl_cfg: dict | None = None,
        solo_activo: str | None = None,
        preparadas: dict | None = None,
    ) -> pd.DataFrame:
        """
        Genera una muestra histórica de señales resueltas (+kR antes de -1R) sobre las velas
        descargadas usando el motor vectorizado real y el método de SL configurado para 1R.
        Con `solo_activo`, solo las de ese activo (cada uno es independiente: solo comparten SPY).
        `preparadas` guarda las velas con sus indicadores entre llamadas con las mismas velas (de los ajustes solo
        dependen de «Ignorar saltos», que va en su clave); quien la pasa la vacía al cambiar las velas.
        """
        if advisor is None or not isinstance(datos_mtf, dict) or not datos_mtf:
            return pd.DataFrame(columns=["ticker", "marco", "confluencia", "exito_1r", "mfe_r_final", "mae_r_final"])

        obj_r_norm = normalizar_multiplo_r(objetivo_r, default=1.0)
        cfg_sl = dict(sl_cfg) if isinstance(sl_cfg, dict) else {}
        metodo_sl = normalizar_metodo_sl(cfg_sl.get("metodo_sl", "ATR + Piso mínimo"))
        mult_atr_eff = float(cfg_sl.get("mult_atr_sl", mult_atr_sl))
        piso_sl_pct = float(cfg_sl.get("piso_sl_pct", getattr(config, "PISO_SL_PCT", 0.20)))
        tipo_piso_sl = str(cfg_sl.get("tipo_piso_sl", getattr(config, "TIPO_PISO_SL", "%")))
        sl_pct_fijo = float(cfg_sl.get("sl_pct_fijo", getattr(config, "SL_PCT_FIJO", 0.50)))
        lookback_sl = int(cfg_sl.get("lookback_estructura_sl", getattr(config, "LOOKBACK_ESTRUCTURA_SL", 20)))
        mult_rango_sl = float(cfg_sl.get("mult_rango_sl", getattr(config, "MULT_RANGO_SL", 1.00)))
        delta_sl_val = cfg_sl.get("delta_sl_valor", cfg_sl.get("delta_sl_pct", getattr(config, "DELTA_SL_PCT", 0.10)))
        tipo_delta_sl = str(cfg_sl.get("tipo_delta_sl", getattr(config, "TIPO_DELTA_SL", "%")))
        delta_sl_pct = float(cfg_sl.get("delta_sl_pct", getattr(config, "DELTA_SL_PCT", 0.10)))

        es_swing = str(marco) in getattr(advisor, "MARCOS_SWING", {"4h", "1D", "1W"})
        umbral = float(getattr(advisor, "umbral_veredicto", 4.5))
        df_spy_all = datos_mtf.get("SPY", {})
        df_spy = df_spy_all.get(marco) if isinstance(df_spy_all, dict) else None

        filas: list[dict] = []
        errores: dict[str, str] = {}
        asegurar = getattr(advisor, "_asegurar_indicadores", None)
        for tk, info in datos_mtf.items():
            if not isinstance(info, dict) or (solo_activo is not None and tk != solo_activo):
                continue
            df_raw = info.get(marco)
            if not isinstance(df_raw, pd.DataFrame) or len(df_raw) < 40:
                continue
            try:
                # Igual que en vivo: el motor necesita las columnas de indicadores (ST_Dir, ATR, RVOL...)
                if callable(asegurar):
                    dfs_prep = {}
                    for m_k, df_k in info.items():
                        if not isinstance(df_k, pd.DataFrame) or df_k.empty:
                            dfs_prep[m_k] = None
                        elif preparadas is None:
                            dfs_prep[m_k] = asegurar(df_k)
                        else:
                            clave_p = (tk, m_k, bool(getattr(advisor, "ignorar_saltos_indicadores", False)))
                            if clave_p not in preparadas:
                                preparadas[clave_p] = asegurar(df_k)
                            dfs_prep[m_k] = preparadas[clave_p]
                    df_m = dfs_prep[marco]
                else:
                    df_m = df_raw
                    dfs_prep = info
                series = _construir_series_historicas(
                    advisor=advisor,
                    ticker=str(tk),
                    marco=str(marco),
                    df_m=df_m,
                    dfs_prep=dfs_prep,
                    df_spy=df_spy,
                    es_swing=es_swing,
                    max_velas=max_velas,
                    solo_marcos_cerrados=True,
                )
            except Exception as exc:
                errores[str(tk)] = f"{type(exc).__name__}: {exc}"
                continue

            scores = series.get("score_total")
            if scores is None or len(scores) < 10:
                continue
            n_s = len(scores)
            df_win = df_m.iloc[-n_s:].copy()
            closes = pd.to_numeric(df_win["Close"], errors="coerce").to_numpy(dtype=float)
            atr_col = "ATR" if "ATR" in df_win.columns else ("ATR_14" if "ATR_14" in df_win.columns else None)
            buscador_f = fp._BuscadorVelas()
            atrs = (
                pd.to_numeric(df_win[atr_col], errors="coerce").to_numpy(dtype=float)
                if atr_col
                else np.full(n_s, np.nan)
            )
            df_5m_tk = info.get("5m")
            orb_por_fecha: dict = {}
            if metodo_sl == "Rango ORB" and isinstance(df_5m_tk, pd.DataFrame) and not df_5m_tk.empty:
                try:
                    orb_all = df_5m_tk.between_time("09:30", "09:44")
                    for fecha_d, grp_d in orb_all.groupby(orb_all.index.date):
                        orb_por_fecha[fecha_d] = (float(grp_d["High"].max()), float(grp_d["Low"].min()))
                except Exception:
                    pass

            dir_prev = 0
            # Dejar al menos 3 velas posteriores para poder evaluar +kR / -1R
            for i in range(max(0, n_s - max_velas), n_s - 3):
                sc = float(scores[i])
                if not np.isfinite(sc):
                    dir_prev = 0
                    continue
                if sc >= umbral:
                    dir_cur = 1
                elif sc <= -umbral:
                    dir_cur = -1
                else:
                    dir_cur = 0

                if dir_cur != 0 and dir_cur != dir_prev:
                    p_ent = float(closes[i])
                    if np.isfinite(p_ent) and p_ent > 0.0:
                        atr_i = float(atrs[i]) if np.isfinite(atrs[i]) and atrs[i] > 0.0 else (p_ent * 0.004)
                        dir_str = "COMPRA" if dir_cur == 1 else "VENTA"
                        orb_h_i, orb_l_i = None, None
                        if metodo_sl == "Rango ORB" and orb_por_fecha:
                            try:
                                ts_i = df_win.index[i]
                                f_i = ts_i.date()
                                # Solo si el ORB (09:30–09:45) ya había cerrado al cierre de esta vela.
                                cierre_i = ts_i + pd.Timedelta(_MINUTOS_MARCO.get(str(marco), 5), unit="m")
                                orb_cerrado = (cierre_i.hour, cierre_i.minute) >= (9, 45) or cierre_i.date() > f_i
                                if f_i in orb_por_fecha and orb_cerrado:
                                    orb_h_i, orb_l_i = orb_por_fecha[f_i]
                            except Exception:
                                pass
                        df_slice_sl = (
                            df_win.iloc[max(0, i - max(lookback_sl, 25)) : i + 1]
                            if metodo_sl not in ("ATR + Piso mínimo", "Porcentaje fijo del precio")
                            else None
                        )
                        try:
                            r_unit = float(
                                calcular_distancia_stop_loss(
                                    precio=p_ent,
                                    atr=atr_i,
                                    veredicto=dir_str,
                                    df_marco=df_slice_sl,
                                    orb_high=orb_h_i,
                                    orb_low=orb_l_i,
                                    metodo_sl=metodo_sl,
                                    mult_atr_sl=mult_atr_eff,
                                    sl_pct_fijo=sl_pct_fijo,
                                    lookback_estructura_sl=lookback_sl,
                                    mult_rango_sl=mult_rango_sl,
                                    **pares.sin_montos_fijos({
                                        "piso_sl_pct": piso_sl_pct, "tipo_piso_sl": tipo_piso_sl,
                                        "delta_sl_valor": delta_sl_val, "tipo_delta_sl": tipo_delta_sl, "delta_sl_pct": delta_sl_pct,
                                    }, str(tk)),
                                )
                            )
                        except Exception:
                            r_unit = max(p_ent * 0.002, mult_atr_eff * atr_i)
                        if not np.isfinite(r_unit) or r_unit <= 1e-12:
                            r_unit = max(p_ent * 0.002, mult_atr_eff * atr_i)
                        post_df = df_win.iloc[i + 1 :]
                        res_1r = SignalHistoryManager.evaluar_resultado_1r_en_velas(
                            direccion=dir_str,
                            precio_senal=p_ent,
                            r_unit=r_unit,
                            post_df=post_df,
                            objetivo_r=obj_r_norm,
                        )
                        if res_1r["resuelta"] and res_1r["exito_1r"] in (0, 1):
                            filas.append(
                                {
                                    "ticker": str(tk).upper(),
                                    "marco": str(marco),
                                    "veredicto": dir_str,
                                    "confluencia": round(sc, 2),
                                    "exito_1r": int(res_1r["exito_1r"]),
                                    "mfe_r_final": res_1r["mfe_r"],
                                    "mae_r_final": res_1r["mae_r"],
                                    "_ts": str(df_win.index[i]),
                                    **fp.valores_factores(
                                        datos_mtf, str(tk), str(marco), df_m=df_win, idx_fila=i, buscador=buscador_f
                                    ),
                                }
                            )
                dir_prev = dir_cur

        out = pd.DataFrame(
            filas,
            columns=[
                "ticker", "marco", "veredicto", "confluencia", "exito_1r", "mfe_r_final", "mae_r_final", "_ts",
                *fp.COLUMNAS_VALORES,
            ],
        )
        out.attrs["errores"] = errores
        return out
