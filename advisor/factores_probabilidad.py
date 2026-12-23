"""Ajuste de Prob. Éxito por factores de contexto (sin Streamlit).

La probabilidad base (Confluencia → probabilidad calibrada por activo y dirección) no cambia: aquí solo
se calcula un ajuste encima, a partir de factores que la Confluencia no mira o mira de otra forma:

- ``vwap``: ubicación respecto al VWAP (barato / neutral / caro, relativo a la dirección).
- ``hora``: momento de la sesión en que cierra la vela (apertura / media sesión / última hora).
- ``regimen``: tendencia a favor / en contra, transición o lateral (CHOP, ADX, ER y ±DI).
- ``rvol``: volumen relativo de la vela (bajo / normal / alto).
- ``spy``: el mercado (SPY respecto a su VWAP) a favor / neutral / en contra.

Fases:
1. Diagnóstico: por factor y tramo, acierto real frente a lo que predice la probabilidad base.
2. Modelo combinado: regresión logística regularizada con la probabilidad base como punto de partida
   fijo (offset). Por dirección con todos los activos (general) y por activo encogido hacia el general.
3. Validación: se entrena con las señales más antiguas y se mide con las más recientes (Brier score).
   Si el ajuste no mejora fuera de la muestra, no se aplica.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

# ── Factores y tramos ────────────────────────────────────────────────────────────────────────────
FACTORES: tuple[str, ...] = ("vwap", "hora", "regimen", "rvol", "spy")

NOMBRES_FACTOR: dict[str, str] = {
    "vwap": "Ubicación respecto al VWAP",
    "hora": "Hora de la sesión",
    "regimen": "Régimen",
    "rvol": "Volumen relativo (RVOL)",
    "spy": "Mercado (SPY)",
}

# Orden de los tramos de cada factor; el de referencia (sin efecto en el modelo) va primero.
TRAMOS: dict[str, tuple[str, ...]] = {
    "vwap": ("neutral", "a_favor", "en_contra"),
    "hora": ("media", "apertura", "cierre", "fuera"),
    "regimen": ("transicion", "tendencia_favor", "tendencia_contra", "lateral"),
    "rvol": ("normal", "bajo", "alto"),
    "spy": ("neutral", "a_favor", "en_contra"),
}

# Etiquetas cortas para la Prob. Éxito (según la dirección cuando hace falta).
ETIQUETAS_TRAMO: dict[str, str] = {
    "hora:apertura": "apertura",
    "hora:media": "media sesión",
    "hora:cierre": "última hora",
    "hora:fuera": "fuera de horario",
    "regimen:tendencia_favor": "tendencia a favor",
    "regimen:tendencia_contra": "tendencia en contra",
    "regimen:transicion": "transición",
    "regimen:lateral": "lateral",
    "rvol:bajo": "RVOL bajo",
    "rvol:normal": "RVOL normal",
    "rvol:alto": "RVOL alto",
    "spy:a_favor": "SPY a favor",
    "spy:neutral": "SPY neutral",
    "spy:en_contra": "SPY en contra",
    "vwap:neutral": "cerca del VWAP",
}

UMBRAL_VWAP_ATR = 1.0
UMBRAL_SPY_ATR = 0.30
RVOL_BAJO = 1.0
RVOL_ALTO = 2.0
HORA_FIN_APERTURA = 10 * 60 + 30
HORA_INICIO_CIERRE = 14 * 60
HORA_APERTURA = 9 * 60 + 30
HORA_FIN_SESION = 16 * 60
MARCOS_CON_HORA = ("5m", "15m", "1h")
_MINUTOS_MARCO: dict[str, int] = {"5m": 5, "15m": 15, "1h": 60, "4h": 240, "1D": 1440, "1W": 10080}

# Modelo combinado
LAMBDA_GENERAL = 8.0  # regularización hacia 0 del modelo general (por dirección)
LAMBDA_ACTIVO = 25.0  # regularización del modelo de cada activo hacia el general
MIN_MUESTRAS_MODELO = 60  # señales mínimas por dirección para ajustar el modelo general
MIN_MUESTRAS_VALIDACION = 40  # señales mínimas en el tramo de validación
FRACCION_VALIDACION = 0.30
TOPE_AJUSTE_PTS = 10.0
MIN_MUESTRAS_TRAMO_DIAG = 15


def _direccion(veredicto) -> int:
    v = str(veredicto or "").strip().upper()
    if v.startswith("COMPRA"):
        return 1
    if v.startswith("VENTA"):
        return -1
    return 0


def _flt(val) -> float:
    try:
        f = float(val)
    except (TypeError, ValueError):
        return float("nan")
    return f if np.isfinite(f) else float("nan")


# ── Valores crudos (no dependen de la dirección) ─────────────────────────────────────────────────
def _indice_ny(df: pd.DataFrame, marco: str) -> pd.DatetimeIndex | None:
    if not isinstance(df, pd.DataFrame) or df.empty or not isinstance(df.index, pd.DatetimeIndex):
        return None
    idx = df.index
    if idx.tz is None:
        if str(marco) in ("1D", "1W"):
            return idx.tz_localize("America/New_York")
        return idx.tz_localize("UTC").tz_convert("America/New_York")
    return idx.tz_convert("America/New_York")


class _BuscadorVelas:
    """Busca la última vela con hora ≤ ts en cada DataFrame (índices NY cacheados)."""

    def __init__(self) -> None:
        self._cache: dict[int, pd.DatetimeIndex | None] = {}

    def fila(self, df, marco: str, ts) -> pd.Series | None:
        if not isinstance(df, pd.DataFrame) or df.empty:
            return None
        if ts is None:
            return df.iloc[-1]
        clave = id(df)
        if clave not in self._cache:
            self._cache[clave] = _indice_ny(df, marco)
        idx = self._cache[clave]
        if idx is None:
            return None
        pos = int(idx.searchsorted(ts, side="right")) - 1
        if pos < 0:
            return None
        return df.iloc[pos]


def _ext_vwap_atr(fila: pd.Series | None) -> float:
    if fila is None:
        return float("nan")
    if "Ext_VWAP_ATR" in fila.index:
        v = _flt(fila.get("Ext_VWAP_ATR"))
        if np.isfinite(v):
            return v
    atr = _flt(fila.get("ATR", fila.get("ATR_14")))
    if np.isfinite(atr) and atr > 0.0:
        return (_flt(fila.get("Close")) - _flt(fila.get("VWAP"))) / atr
    return float("nan")


def _regimen_fila(fila: pd.Series | None) -> tuple[str | None, int]:
    """Misma clasificación que la columna Régimen (CHOP_14, ADX, ER_10) y ±DI para la dirección."""
    if fila is None:
        return None, 0
    adx = _flt(fila.get("ADX", fila.get("ADX_14")))
    if not np.isfinite(adx):
        return None, 0
    chop = _flt(fila.get("CHOP_14"))
    er = _flt(fila.get("ER_10"))
    chop = 50.0 if not np.isfinite(chop) else chop
    er = 0.5 if not np.isfinite(er) else er
    if chop >= 61.8 or (chop >= 55.0 and adx < 18.0 and er < 0.25):
        reg = "LATERAL"
    elif (chop <= 45.0 and adx >= 20.0) or (adx >= 25.0 and er >= 0.35):
        reg = "TENDENCIA"
    else:
        reg = "TRANSICIÓN"
    pdi, mdi = _flt(fila.get("Plus_DI")), _flt(fila.get("Minus_DI"))
    dir_t = 0
    if np.isfinite(pdi) and np.isfinite(mdi):
        dir_t = 1 if pdi > mdi else (-1 if mdi > pdi else 0)
    return reg, dir_t


def _rvol_fila(fila: pd.Series | None) -> float:
    if fila is None:
        return float("nan")
    for col in ("RVOL_Vela", "RVOL"):
        if col in fila.index:
            v = _flt(fila.get(col))
            if np.isfinite(v):
                return v
    return float("nan")


def valores_factores(
    datos_mtf: dict | None,
    ticker: str,
    marco: str,
    ts=None,
    *,
    df_m: pd.DataFrame | None = None,
    idx_fila: int | None = None,
    buscador: _BuscadorVelas | None = None,
) -> dict:
    """Valores crudos de los factores en la vela de la señal (o en la última vela si `ts` es None).

    `df_m` + `idx_fila` permiten leer la fila directamente (muestra de velas); si no, se busca en
    `datos_mtf[ticker][marco]` la última vela con hora ≤ `ts`. Mismo cálculo en vivo y en el histórico.
    """
    buscador = buscador or _BuscadorVelas()
    info = datos_mtf.get(str(ticker).upper()) if isinstance(datos_mtf, dict) else None
    info = info if isinstance(info, dict) else {}
    marco = str(marco)
    if df_m is not None and idx_fila is not None and 0 <= idx_fila < len(df_m):
        fila = df_m.iloc[idx_fila]
        if ts is None:
            idx_ny = buscador._cache.get(id(df_m))
            if idx_ny is None:
                idx_ny = _indice_ny(df_m, marco)
                buscador._cache[id(df_m)] = idx_ny
            ts = idx_ny[idx_fila] if idx_ny is not None else None
    else:
        df_m = info.get(marco)
        fila = buscador.fila(df_m, marco, ts)
        if ts is None and fila is not None and isinstance(df_m, pd.DataFrame):
            idx_ny = _indice_ny(df_m, marco)
            ts = idx_ny[-1] if idx_ny is not None and len(idx_ny) else None

    reg, dir_t = _regimen_fila(fila)
    out = {
        "ext_atr": _ext_vwap_atr(fila),
        "regimen": reg,
        "dir_tend": dir_t,
        "rvol": float("nan"),
        "hora_min": float("nan"),
        "spy_ext": float("nan"),
    }
    # Vela de la señal en hora NY: la hora de cierre decide el tramo de la sesión.
    ts_ny = None
    if ts is not None:
        try:
            ts_ny = pd.Timestamp(ts)
            ts_ny = ts_ny.tz_localize("America/New_York") if ts_ny.tzinfo is None else ts_ny.tz_convert("America/New_York")
        except Exception:
            ts_ny = None
    if ts_ny is not None and marco in MARCOS_CON_HORA:
        cierre = ts_ny + pd.Timedelta(_MINUTOS_MARCO.get(marco, 5), unit="m")
        out["hora_min"] = float(cierre.hour * 60 + cierre.minute)
    # RVOL: en intradía, el de la vela de 5m más reciente (como la columna RVOL del Cuadro).
    if marco in ("1D", "1W") or ts_ny is None:
        out["rvol"] = _rvol_fila(fila)
    else:
        cierre = ts_ny + pd.Timedelta(_MINUTOS_MARCO.get(marco, 5) - 5, unit="m")
        fila_5m = buscador.fila(info.get("5m"), "5m", cierre) if info.get("5m") is not None else None
        out["rvol"] = _rvol_fila(fila_5m) if fila_5m is not None else _rvol_fila(fila)
    if str(ticker).upper() != "SPY" and isinstance(datos_mtf, dict):
        info_spy = datos_mtf.get("SPY")
        if isinstance(info_spy, dict):
            out["spy_ext"] = _ext_vwap_atr(buscador.fila(info_spy.get(marco), marco, ts_ny))
    return out


# ── Tramos (dependen de la dirección de la señal) ────────────────────────────────────────────────
def tramo_factor(factor: str, direccion: int, valores: dict) -> str | None:
    """Tramo del factor para una señal de dirección +1 (compra) / −1 (venta). None si falta el dato."""
    if direccion not in (1, -1) or not isinstance(valores, dict):
        return None
    if factor == "vwap":
        e = _flt(valores.get("ext_atr"))
        if not np.isfinite(e):
            return None
        pos = -e * direccion
        if pos >= UMBRAL_VWAP_ATR:
            return "a_favor"
        if pos <= -UMBRAL_VWAP_ATR:
            return "en_contra"
        return "neutral"
    if factor == "hora":
        h = _flt(valores.get("hora_min"))
        if not np.isfinite(h):
            return None
        if h <= HORA_APERTURA or h > HORA_FIN_SESION:
            return "fuera"
        if h <= HORA_FIN_APERTURA:
            return "apertura"
        if h <= HORA_INICIO_CIERRE:
            return "media"
        return "cierre"
    if factor == "regimen":
        reg = str(valores.get("regimen") or "").upper()
        if not reg:
            return None
        if reg.startswith("LATERAL"):
            return "lateral"
        if reg.startswith("TENDENCIA"):
            d = int(valores.get("dir_tend") or 0)
            if d == direccion:
                return "tendencia_favor"
            if d == -direccion:
                return "tendencia_contra"
            return "transicion"
        return "transicion"
    if factor == "rvol":
        r = _flt(valores.get("rvol"))
        if not np.isfinite(r):
            return None
        if r < RVOL_BAJO:
            return "bajo"
        if r >= RVOL_ALTO:
            return "alto"
        return "normal"
    if factor == "spy":
        s = _flt(valores.get("spy_ext"))
        if not np.isfinite(s):
            return None
        pos = s * direccion
        if pos >= UMBRAL_SPY_ATR:
            return "a_favor"
        if pos <= -UMBRAL_SPY_ATR:
            return "en_contra"
        return "neutral"
    return None


def etiqueta_tramo(factor: str, tramo: str, direccion: int) -> str:
    if factor == "vwap" and tramo in ("a_favor", "en_contra"):
        barato = (tramo == "a_favor") == (direccion == 1)
        return "barato" if barato else "caro"
    return ETIQUETAS_TRAMO.get(f"{factor}:{tramo}", tramo)


COLUMNAS_VALORES = ("ext_atr", "hora_min", "regimen", "dir_tend", "rvol", "spy_ext")


def _tramos_df(df: pd.DataFrame) -> pd.DataFrame:
    """Columnas `t_<factor>` con el tramo de cada señal (según su dirección)."""
    dirs = [_direccion(v) for v in df["veredicto"]] if "veredicto" in df.columns else [0] * len(df)
    cols = {c: (df[c].tolist() if c in df.columns else [None] * len(df)) for c in COLUMNAS_VALORES}
    out = pd.DataFrame(index=df.index)
    for f in FACTORES:
        out[f"t_{f}"] = [
            tramo_factor(f, d, {c: cols[c][k] for c in COLUMNAS_VALORES}) for k, d in enumerate(dirs)
        ]
    out["_dir"] = dirs
    return out


# ── Fase 1: diagnóstico por factor ───────────────────────────────────────────────────────────────
def _wilson(k: int, n: int, z: float = 1.96) -> tuple[float, float]:
    if n <= 0:
        return 0.0, 0.0
    p = k / float(n)
    den = 1.0 + z * z / n
    centro = (p + z * z / (2.0 * n)) / den
    margen = (z * np.sqrt(p * (1.0 - p) / n + z * z / (4.0 * n * n))) / den
    return round(max(0.0, centro - margen) * 100.0, 1), round(min(1.0, centro + margen) * 100.0, 1)


def diagnostico_factores(df: pd.DataFrame, pred_base: np.ndarray) -> dict:
    """Por factor y tramo: N, aciertos, % real, % predicho por la base y diferencia (puntos)."""
    if not isinstance(df, pd.DataFrame) or df.empty or "_y" not in df.columns:
        return {}
    tr = _tramos_df(df)
    return diagnostico_de_tramos(
        {f: tr[f"t_{f}"].to_numpy(dtype=object) for f in FACTORES},
        df["_y"].to_numpy(dtype=float),
        np.asarray(pred_base, dtype=float),
    )


def diagnostico_de_tramos(tramos: dict[str, np.ndarray], y: np.ndarray, pred: np.ndarray) -> dict:
    """Lo mismo que `diagnostico_factores` con el tramo de cada señal ya calculado."""
    out: dict[str, list[dict]] = {}
    for f in FACTORES:
        filas: list[dict] = []
        col = tramos[f]
        for t in TRAMOS[f]:
            m = col == t
            n_t = int(m.sum())
            if n_t == 0:
                continue
            k_t = int(y[m].sum())
            tasa = k_t / float(n_t)
            p_t = pred[m]
            finitas = np.isfinite(p_t)
            p_m = float(p_t.mean()) if finitas.all() else (float(np.nanmean(p_t)) if finitas.any() else float("nan"))
            ic_lo, ic_hi = _wilson(k_t, n_t)
            filas.append(
                {
                    "tramo": t,
                    "n": n_t,
                    "exitos": k_t,
                    "tasa_pct": round(tasa * 100.0, 1),
                    "pred_media_pct": round(p_m * 100.0, 1) if np.isfinite(p_m) else None,
                    "diferencia_pct": round((tasa - p_m) * 100.0, 1) if np.isfinite(p_m) else None,
                    "ic_inf_pct": ic_lo,
                    "ic_sup_pct": ic_hi,
                    "muestra_suficiente": n_t >= MIN_MUESTRAS_TRAMO_DIAG,
                }
            )
        if filas:
            out[f] = filas
    return out


# ── Fase 2: modelo combinado (regresión logística con offset) ────────────────────────────────────
def nombres_variables() -> list[str]:
    """Una variable por tramo que no es el de referencia (el primero de cada factor)."""
    return [f"{f}:{t}" for f in FACTORES for t in TRAMOS[f][1:]]


def _matriz(tramos: pd.DataFrame) -> np.ndarray:
    vars_ = nombres_variables()
    X = np.zeros((len(tramos), len(vars_)), dtype=float)
    pos = {v: j for j, v in enumerate(vars_)}
    for f in FACTORES:
        col = tramos[f"t_{f}"].to_numpy(dtype=object)
        for i, t in enumerate(col):
            j = pos.get(f"{f}:{t}")
            if j is not None:
                X[i, j] = 1.0
    return X


def _logit(p: np.ndarray) -> np.ndarray:
    p = np.clip(np.asarray(p, dtype=float), 0.01, 0.99)
    return np.log(p / (1.0 - p))


def _sigmoide(z: np.ndarray) -> np.ndarray:
    return 1.0 / (1.0 + np.exp(-np.clip(z, -30.0, 30.0)))


def ajustar_logistica(
    X: np.ndarray, y: np.ndarray, offset: np.ndarray, *, lam: float, prior: np.ndarray | None = None, iters: int = 25
) -> np.ndarray:
    """Newton-Raphson de y ~ sigmoide(offset + X·β) con penalización lam·‖β − prior‖²."""
    k = X.shape[1]
    beta0 = np.zeros(k) if prior is None else np.asarray(prior, dtype=float).copy()
    beta = beta0.copy()
    if X.shape[0] == 0:
        return beta
    for _ in range(iters):
        p = _sigmoide(offset + X @ beta)
        w = p * (1.0 - p)
        grad = X.T @ (y - p) - 2.0 * lam * (beta - beta0)
        hess = (X * w[:, None]).T @ X + 2.0 * lam * np.eye(k)
        try:
            paso = np.linalg.solve(hess, grad)
        except np.linalg.LinAlgError:
            break
        beta = beta + paso
        if float(np.max(np.abs(paso))) < 1e-6:
            break
    return beta


def _brier(y: np.ndarray, p: np.ndarray) -> float:
    return float(np.mean((np.asarray(p, dtype=float) - np.asarray(y, dtype=float)) ** 2)) if len(y) else float("nan")


def entrenar_ajuste_factores(df: pd.DataFrame, pred_base: np.ndarray) -> dict:
    """Modelo general por dirección + modelo por activo encogido hacia el general, con validación
    temporal (Fase 3). `df` necesita `_y`, `veredicto`, `ticker`, las columnas de valores y `_ts`."""
    vars_ = nombres_variables()
    res: dict = {"variables": vars_, "por_direccion": {}}
    if not isinstance(df, pd.DataFrame) or df.empty:
        return res
    pred = np.asarray(pred_base, dtype=float)
    ok = np.isfinite(pred)
    tr = _tramos_df(df)
    X_all = _matriz(tr)
    y_all = df["_y"].to_numpy(dtype=float)
    dirs = tr["_dir"].to_numpy(dtype=int)
    tickers = df["ticker"].astype(str).str.strip().str.upper().to_numpy() if "ticker" in df.columns else np.array([""] * len(df))
    ts = pd.to_datetime(df["_ts"], errors="coerce", utc=True) if "_ts" in df.columns else pd.Series(pd.NaT, index=df.index)
    sin_ts = np.iinfo(np.int64).min
    ts_ns = np.array([t.value if pd.notna(t) else sin_ts for t in ts], dtype=np.int64)

    for d, nombre_d in ((1, "COMPRA"), (-1, "VENTA")):
        m = (dirs == d) & ok
        n_d = int(m.sum())
        info_d: dict = {"n": n_d, "valido": False, "motivo": ""}
        if n_d < MIN_MUESTRAS_MODELO:
            info_d["motivo"] = f"Muestra insuficiente ({n_d}/{MIN_MUESTRAS_MODELO} señales)."
            res["por_direccion"][nombre_d] = info_d
            continue
        X, y, off = X_all[m], y_all[m], _logit(pred[m])
        tk_d = tickers[m]

        # Fase 3: validación temporal (las más antiguas entrenan, las más recientes miden).
        ts_d = ts_ns[m]
        con_ts = ts_d != sin_ts
        orden = np.argsort(ts_d, kind="stable")
        n_val = int(round(n_d * FRACCION_VALIDACION))
        val = np.zeros(n_d, dtype=bool)
        if n_val >= MIN_MUESTRAS_VALIDACION and int(con_ts.sum()) >= n_val:
            val[orden[-n_val:]] = True
        if val.any():
            ent = ~val
            beta_ent = ajustar_logistica(X[ent], y[ent], off[ent], lam=LAMBDA_GENERAL)
            p_base_val = _sigmoide(off[val])
            p_adj_val = _limitar(p_base_val, _sigmoide(off[val] + X[val] @ beta_ent))
            brier_base = _brier(y[val], p_base_val)
            brier_adj = _brier(y[val], p_adj_val)
            info_d.update(
                {
                    "n_entrenamiento": int(ent.sum()),
                    "n_validacion": int(val.sum()),
                    "brier_base": round(brier_base, 4),
                    "brier_ajustado": round(brier_adj, 4),
                    "mejora_pct": round((brier_base - brier_adj) / brier_base * 100.0, 2) if brier_base > 0 else 0.0,
                }
            )
            info_d["valido"] = bool(brier_adj < brier_base)
            info_d["motivo"] = (
                "Mejora la predicción en las señales más recientes."
                if info_d["valido"]
                else "No mejora la predicción en las señales más recientes: no se aplica."
            )
        else:
            info_d["motivo"] = (
                f"Faltan señales para validar ({n_val}/{MIN_MUESTRAS_VALIDACION} en el tramo reciente)."
            )

        # Modelo final con todas las señales de la dirección y, por activo, encogido hacia el general.
        beta_g = ajustar_logistica(X, y, off, lam=LAMBDA_GENERAL)
        info_d["coef_general"] = {v: round(float(b), 4) for v, b in zip(vars_, beta_g)}
        por_tk: dict[str, dict] = {}
        for tk in sorted(set(tk_d)):
            if not tk:
                continue
            mt = tk_d == tk
            beta_t = ajustar_logistica(X[mt], y[mt], off[mt], lam=LAMBDA_ACTIVO, prior=beta_g)
            por_tk[tk] = {"n": int(mt.sum()), "coef": {v: round(float(b), 4) for v, b in zip(vars_, beta_t)}}
        info_d["por_ticker"] = por_tk
        res["por_direccion"][nombre_d] = info_d
    return res


def _limitar(p_base: np.ndarray, p_adj: np.ndarray) -> np.ndarray:
    tope = TOPE_AJUSTE_PTS / 100.0
    return np.clip(p_adj, p_base - tope, p_base + tope)


def ajuste_para_senal(ajuste: dict | None, ticker: str, score, prob_base_pct: float, valores: dict) -> dict | None:
    """Ajuste (puntos %) de Prob. Éxito para una señal, o None si no aplica. La dirección sale del
    signo de la Confluencia (|Confluencia| ≤ 1.5 → sin dirección clara → sin ajuste)."""
    if not isinstance(ajuste, dict) or not isinstance(valores, dict):
        return None
    try:
        sc = float(score)
    except (TypeError, ValueError):
        return None
    if not np.isfinite(sc) or abs(sc) <= 1.5:
        return None
    d = 1 if sc > 0 else -1
    info_d = (ajuste.get("por_direccion") or {}).get("COMPRA" if d == 1 else "VENTA")
    if not isinstance(info_d, dict) or not info_d.get("valido"):
        return None
    coef = ((info_d.get("por_ticker") or {}).get(str(ticker).upper()) or {}).get("coef") or info_d.get("coef_general")
    if not isinstance(coef, dict):
        return None
    contrib: list[tuple[float, str, str]] = []
    z = 0.0
    for f in FACTORES:
        t = tramo_factor(f, d, valores)
        if t is None:
            continue
        b = float(coef.get(f"{f}:{t}", 0.0) or 0.0)
        z += b
        if b != 0.0:
            contrib.append((b, f, t))
    p0 = float(np.clip(prob_base_pct / 100.0, 0.01, 0.99))
    p1 = float(_limitar(np.array([p0]), _sigmoide(np.array([_logit(np.array([p0]))[0] + z])))[0])
    puntos = int(round((p1 - p0) * 100.0))
    if puntos == 0:
        return None
    # Los 2 factores que más empujan en el sentido del ajuste.
    signo = 1.0 if puntos > 0 else -1.0
    principales = sorted((c for c in contrib if c[0] * signo > 0), key=lambda c: -abs(c[0]))[:2]
    return {
        "puntos": puntos,
        "factores": [etiqueta_tramo(f, t, d) for _, f, t in principales],
    }
