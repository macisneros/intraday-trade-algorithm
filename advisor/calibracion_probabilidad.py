from __future__ import annotations

import math
import numpy as np
import pandas as pd
from advisor.desaceleracion import _construir_series_historicas
from signal_history import SignalHistoryManager


BINS_CONFLUENCIA_DEFAULT: tuple[tuple[float, float, str], ...] = (
    (0.0, 4.5, "<4.5"),
    (4.5, 5.5, "4.5–5.5"),
    (5.5, 6.5, "5.5–6.5"),
    (6.5, 7.5, "6.5–7.5"),
    (7.5, 8.5, "7.5–8.5"),
    (8.5, 100.0, "8.5+"),
)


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


class CalibradorProbabilidad:
    """
    Convierte el score de Confluencia en una probabilidad empírica calibrada de alcanzar +1R
    antes de -1R, usando suavizado Beta-Binomial + regresión isotónica (PAVA) + IC de Wilson.
    """

    MIN_MUESTRAS_DEFAULT = 20
    ALPHA_PRIOR = 4.0

    @classmethod
    def entrenar_desde_df(
        cls,
        df_senales: pd.DataFrame | None,
        *,
        marco: str | None = None,
        min_muestras: int = MIN_MUESTRAS_DEFAULT,
        fuente: str = "Historial grabado",
    ) -> dict:
        if not isinstance(df_senales, pd.DataFrame) or df_senales.empty:
            return {
                "suficiente": False,
                "n_total": 0,
                "exitos_total": 0,
                "tasa_base_pct": None,
                "marco": marco or "Todos",
                "fuente": fuente,
                "config_mezcladas": False,
                "min_muestras": int(min_muestras),
                "bins": [],
            }

        df = df_senales.copy()
        if marco and "marco" in df.columns:
            df = df[df["marco"].astype(str).str.strip() == str(marco).strip()]

        if "exito_1r" not in df.columns or "confluencia" not in df.columns:
            return {
                "suficiente": False,
                "n_total": 0,
                "exitos_total": 0,
                "tasa_base_pct": None,
                "marco": marco or "Todos",
                "fuente": fuente,
                "config_mezcladas": False,
                "min_muestras": int(min_muestras),
                "bins": [],
            }

        df["_y"] = pd.to_numeric(df["exito_1r"], errors="coerce")
        df["_abs_s"] = pd.to_numeric(df["confluencia"], errors="coerce").abs()
        df = df[df["_y"].isin([0.0, 1.0]) & df["_abs_s"].notna()].copy()

        n_total = int(len(df))
        if n_total == 0:
            return {
                "suficiente": False,
                "n_total": 0,
                "exitos_total": 0,
                "tasa_base_pct": None,
                "marco": marco or "Todos",
                "fuente": fuente,
                "config_mezcladas": False,
                "min_muestras": int(min_muestras),
                "bins": [],
            }

        exitos_total = int(df["_y"].sum())
        tasa_base = exitos_total / float(n_total)
        tasa_base_pct = round(tasa_base * 100.0, 1)

        configs_distintas = 0
        if "ajustes_avanzados" in df.columns:
            vals_cfg = [
                str(v).strip()
                for v in df["ajustes_avanzados"].dropna().unique()
                if str(v).strip()
            ]
            configs_distintas = len(vals_cfg)

        bins_raw: list[dict] = []
        for lo, hi, etq in BINS_CONFLUENCIA_DEFAULT:
            sub = df[(df["_abs_s"] >= lo) & (df["_abs_s"] < hi)]
            n_b = int(len(sub))
            if n_b == 0:
                continue
            k_b = int(sub["_y"].sum())
            score_medio = float(sub["_abs_s"].mean())
            prob_emp = k_b / float(n_b)
            # Suavizado Beta-Binomial hacia la tasa base global para evitar extremos con pocos datos
            prob_suav = (k_b + cls.ALPHA_PRIOR * tasa_base) / (n_b + cls.ALPHA_PRIOR)
            ic_lo, ic_hi = intervalo_wilson(k_b, n_b)
            bins_raw.append(
                {
                    "rango": etq,
                    "lo": float(lo),
                    "hi": float(hi),
                    "score_medio": round(score_medio, 2),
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
            "suficiente": bool(n_total >= int(min_muestras) and len(bins_raw) > 0),
            "n_total": n_total,
            "exitos_total": exitos_total,
            "tasa_base_pct": tasa_base_pct,
            "marco": marco or "Todos",
            "fuente": fuente,
            "config_mezcladas": bool(configs_distintas > 1),
            "min_muestras": int(min_muestras),
            "bins": bins_raw,
        }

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
        bins = modelo.get("bins") or []
        if not modelo.get("suficiente") or not bins:
            return {
                "prob_pct": None,
                "etiqueta": f"n/d (N={n_tot})",
                "detalle": (
                    f"Muestra insuficiente ({n_tot}/{min_m} señales resueltas a +1R/-1R). "
                    "Graba señales o ejecuta la calibración histórica en 4️⃣ Historial de Señales."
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
                f"Prob. calibrada de +1R: {prob_rnd:.0f}% · Rango {bin_match['rango']} "
                f"(N={n_b} en rango, IC 95%: {ic_lo:.0f}%–{ic_hi:.0f}% · Total N={n_tot} · {fuente})."
            ),
            "n_bucket": n_b,
            "n_total": n_tot,
            "ic_inf_pct": ic_lo,
            "ic_sup_pct": ic_hi,
        }

    @classmethod
    def generar_muestra_historica_desde_mtf(
        cls,
        advisor,
        datos_mtf: dict | None,
        *,
        marco: str = "5m",
        max_velas: int = 180,
        mult_atr_sl: float = 1.50,
    ) -> pd.DataFrame:
        """
        Genera una muestra histórica de señales resueltas (+1R antes de -1R) sobre las velas
        descargadas usando el motor vectorizado real, muestreando solo el inicio de cada onda
        de señal (evita duplicados correlacionados en velas consecutivas).
        """
        if advisor is None or not isinstance(datos_mtf, dict) or not datos_mtf:
            return pd.DataFrame(columns=["ticker", "marco", "confluencia", "exito_1r", "mfe_r_final", "mae_r_final"])

        es_swing = str(marco) in getattr(advisor, "MARCOS_SWING", {"4h", "1D", "1W"})
        umbral = float(getattr(advisor, "umbral_veredicto", 4.5))
        df_spy_all = datos_mtf.get("SPY", {})
        df_spy = df_spy_all.get(marco) if isinstance(df_spy_all, dict) else None

        filas: list[dict] = []
        for tk, info in datos_mtf.items():
            if not isinstance(info, dict):
                continue
            df_m = info.get(marco)
            if not isinstance(df_m, pd.DataFrame) or len(df_m) < 40:
                continue
            try:
                series = _construir_series_historicas(
                    advisor=advisor,
                    ticker=str(tk),
                    marco=str(marco),
                    df_m=df_m,
                    dfs_prep=info,
                    df_spy=df_spy,
                    es_swing=es_swing,
                    max_velas=max_velas,
                )
            except Exception:
                continue

            scores = series.get("score_total")
            if scores is None or len(scores) < 10:
                continue
            n_s = len(scores)
            df_win = df_m.iloc[-n_s:].copy()
            closes = pd.to_numeric(df_win["Close"], errors="coerce").to_numpy(dtype=float)
            atr_col = "ATR" if "ATR" in df_win.columns else ("ATR_14" if "ATR_14" in df_win.columns else None)
            atrs = (
                pd.to_numeric(df_win[atr_col], errors="coerce").to_numpy(dtype=float)
                if atr_col
                else np.full(n_s, np.nan)
            )

            dir_prev = 0
            # Dejar al menos 3 velas posteriores para poder evaluar +1R / -1R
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
                        r_unit = max(p_ent * 0.002, float(mult_atr_sl) * atr_i)
                        post_df = df_win.iloc[i + 1 :]
                        res_1r = SignalHistoryManager.evaluar_resultado_1r_en_velas(
                            direccion="COMPRA" if dir_cur == 1 else "VENTA",
                            precio_senal=p_ent,
                            r_unit=r_unit,
                            post_df=post_df,
                        )
                        if res_1r["resuelta"] and res_1r["exito_1r"] in (0, 1):
                            filas.append(
                                {
                                    "ticker": str(tk).upper(),
                                    "marco": str(marco),
                                    "confluencia": round(sc, 2),
                                    "exito_1r": int(res_1r["exito_1r"]),
                                    "mfe_r_final": res_1r["mfe_r"],
                                    "mae_r_final": res_1r["mae_r"],
                                }
                            )
                dir_prev = dir_cur

        return pd.DataFrame(filas)
