"""🧪 Laboratorio de filtros (pestaña 5️⃣), sin Streamlit.

Responde «¿qué habría pasado si solo hubiera tomado las señales que cumplen estos filtros?» sobre la
misma muestra que usa la 🎯 Probabilidad Calibrada: señales grabadas y/o señales simuladas sobre las
velas descargadas, ya resueltas a `+kR` antes que a `-1R` (cada una gana `+k R` o pierde `-1 R`).

Los filtros son los factores que comparten ambas fuentes (dirección, Confluencia, Prob. estimada, activo
y los tramos de Régimen, VWAP, Hora, RVOL y SPY de `advisor/factores_probabilidad.py`). No guarda nada.
"""
from __future__ import annotations

import math

import numpy as np
import pandas as pd

from advisor import factores_probabilidad as fp
from advisor.calibracion_probabilidad import CalibradorProbabilidad

FACTORES = fp.FACTORES

# Nombre legible de cada tramo, relativo a la dirección de la señal.
NOMBRES_TRAMO: dict[str, dict[str, str]] = {
    "regimen": {
        "tendencia_favor": "Tendencia a favor",
        "tendencia_contra": "Tendencia en contra",
        "transicion": "Transición",
        "lateral": "Lateral",
    },
    "vwap": {
        "a_favor": "Lejos del VWAP a favor (barato al comprar / caro al vender)",
        "neutral": "Cerca del VWAP",
        "en_contra": "Estirado en contra (caro al comprar / barato al vender)",
    },
    "hora": {
        "apertura": "Apertura (09:30–10:30)",
        "media": "Media sesión (10:30–14:00)",
        "cierre": "Última hora (14:00–16:00)",
        "fuera": "Fuera de horario",
    },
    "rvol": {
        "bajo": f"RVOL bajo (< {fp.RVOL_BAJO:g})",
        "normal": f"RVOL normal ({fp.RVOL_BAJO:g}–{fp.RVOL_ALTO:g})",
        "alto": f"RVOL alto (≥ {fp.RVOL_ALTO:g})",
    },
    "spy": {
        "a_favor": "SPY a favor",
        "neutral": "SPY neutral",
        "en_contra": "SPY en contra",
    },
}

FUENTES = ("combinado", "historial", "velas")
MIN_MUESTRA_FIABLE = 30
_SIN_DATO = "sin_dato"


def _a_float(val, defecto: float = 0.0) -> float:
    try:
        f = float(val)
    except (TypeError, ValueError):
        return defecto
    return f if math.isfinite(f) else defecto


def normalizar_filtros(filtros: dict | None) -> dict:
    """Filtros con valores válidos. Lista vacía de tramos o activos = sin filtrar por ese factor."""
    f = dict(filtros or {})
    direccion = str(f.get("direccion") or "Ambas").strip().upper()
    direccion = direccion if direccion in ("COMPRA", "VENTA") else "AMBAS"
    tramos_in = f.get("tramos") if isinstance(f.get("tramos"), dict) else {}
    tramos: dict[str, list[str]] = {}
    for factor in FACTORES:
        validos = set(fp.TRAMOS.get(factor, ()))
        sel = tramos_in.get(factor) or []
        tramos[factor] = [str(t) for t in sel if str(t) in validos] if isinstance(sel, (list, tuple)) else []
    activos_in = f.get("activos") or []
    activos = (
        sorted({str(a).strip().upper() for a in activos_in if str(a).strip()})
        if isinstance(activos_in, (list, tuple))
        else []
    )
    return {
        "direccion": direccion,
        "conf_min": max(0.0, min(10.0, _a_float(f.get("conf_min"), 0.0))),
        "prob_min": max(0.0, min(99.0, _a_float(f.get("prob_min"), 0.0))),
        "activos": activos,
        "tramos": tramos,
    }


def _orden_temporal(df: pd.DataFrame) -> pd.Series:
    """Instante de cada señal (para rachas y caídas): `_ts` de la muestra de velas o fecha + hora grabadas."""
    ts = pd.Series(pd.NaT, index=df.index, dtype="datetime64[ns, UTC]")
    if "_ts" in df.columns:
        ts = pd.to_datetime(df["_ts"], errors="coerce", utc=True)
    if "fecha_ny" in df.columns:
        hora = df["hora_ny"].fillna("00:00").astype(str) if "hora_ny" in df.columns else "00:00"
        ts_h = pd.to_datetime(df["fecha_ny"].astype(str) + " " + hora, errors="coerce")
        try:
            ts_h = ts_h.dt.tz_localize("America/New_York", ambiguous="NaT", nonexistent="NaT").dt.tz_convert("UTC")
        except (TypeError, AttributeError):
            ts_h = pd.to_datetime(ts_h, errors="coerce", utc=True)
        ts = ts.fillna(ts_h)
    return ts


def preparar_muestra(df: pd.DataFrame | None) -> pd.DataFrame:
    """Solo señales resueltas (+kR o -1R) con dirección, |Confluencia|, tramos de cada factor y orden temporal."""
    if not isinstance(df, pd.DataFrame) or df.empty or "exito_1r" not in df.columns:
        return pd.DataFrame()
    out = df.copy()
    out["_exito"] = pd.to_numeric(out["exito_1r"].astype(str).str.strip(), errors="coerce")
    out = out[out["_exito"].isin([0, 1])].copy()
    if out.empty:
        return out
    out["_exito"] = out["_exito"].astype(int)
    out["_dir"] = [fp._direccion(v) for v in out.get("veredicto", pd.Series("", index=out.index))]
    out = out[out["_dir"] != 0].copy()
    if out.empty:
        return out
    out["_conf"] = pd.to_numeric(out.get("confluencia"), errors="coerce").abs()
    out["_ticker"] = out.get("ticker", pd.Series("", index=out.index)).fillna("").astype(str).str.strip().str.upper()
    valores = {c: (out[c].tolist() if c in out.columns else [None] * len(out)) for c in fp.COLUMNAS_VALORES}
    for factor in FACTORES:
        out[f"_t_{factor}"] = [
            fp.tramo_factor(factor, int(d), {c: valores[c][k] for c in fp.COLUMNAS_VALORES}) or _SIN_DATO
            for k, d in enumerate(out["_dir"].tolist())
        ]
    out["_orden"] = _orden_temporal(out)
    return out.sort_values("_orden", kind="stable", na_position="first").reset_index(drop=True)


def anadir_probabilidad(df: pd.DataFrame, objetivo_r: float) -> pd.DataFrame:
    """Prob. estimada (curva calibrada de esta misma muestra, por dirección) de cada señal, en `_prob`."""
    if df.empty:
        df["_prob"] = pd.Series(dtype=float)
        return df
    df = df.copy()
    base = df.assign(exito_1r=df["_exito"])
    modelo_amb = CalibradorProbabilidad.entrenar_desde_df(
        base, objetivo_r=objetivo_r, por_activo=False, por_direccion=False, ajuste_factores=False
    )
    modelos: dict[int, dict] = {}
    for d in (1, -1):
        m_d = CalibradorProbabilidad.entrenar_desde_df(
            base[base["_dir"] == d], objetivo_r=objetivo_r, por_activo=False, por_direccion=False, ajuste_factores=False
        )
        modelos[d] = m_d if m_d.get("suficiente") else modelo_amb
    probs = []
    for d, conf in zip(df["_dir"].tolist(), df["_conf"].tolist()):
        p = CalibradorProbabilidad.predecir_probabilidad(modelos.get(int(d), modelo_amb), conf).get("prob_pct")
        probs.append(float(p) if p is not None else np.nan)
    df["_prob"] = probs
    return df


def _wilson(k: int, n: int, z: float = 1.96) -> tuple[float, float]:
    if n <= 0:
        return 0.0, 0.0
    p = k / n
    den = 1 + z * z / n
    centro = (p + z * z / (2 * n)) / den
    margen = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / den
    return max(0.0, centro - margen) * 100.0, min(1.0, centro + margen) * 100.0


def estadisticas(df: pd.DataFrame, objetivo_r: float) -> dict:
    """Operaciones, % de acierto (IC 95%), expectativa y total en R, peor racha, máxima caída y factor de beneficio."""
    k_r = float(objetivo_r)
    n = int(len(df))
    if n == 0:
        return {
            "n": 0, "ganadas": 0, "perdidas": 0, "pct_acierto": None, "ic_inf": None, "ic_sup": None,
            "exp_r": None, "total_r": 0.0, "peor_racha": 0, "max_caida_r": 0.0, "factor_beneficio": None,
        }
    exitos = df["_exito"].astype(int).to_numpy()
    ganadas = int(exitos.sum())
    perdidas = n - ganadas
    r_ops = np.where(exitos == 1, k_r, -1.0)
    acumulado = np.cumsum(r_ops)
    pico = np.maximum.accumulate(np.concatenate([[0.0], acumulado]))[1:]
    max_caida = float(np.max(pico - acumulado)) if n else 0.0
    peor, actual = 0, 0
    for e in exitos:
        actual = actual + 1 if e == 0 else 0
        peor = max(peor, actual)
    ic_inf, ic_sup = _wilson(ganadas, n)
    return {
        "n": n,
        "ganadas": ganadas,
        "perdidas": perdidas,
        "pct_acierto": round(ganadas / n * 100.0, 1),
        "ic_inf": round(ic_inf, 1),
        "ic_sup": round(ic_sup, 1),
        "exp_r": round(float(r_ops.mean()), 3),
        "total_r": round(float(r_ops.sum()), 2),
        "peor_racha": int(peor),
        "max_caida_r": round(max_caida, 2),
        "factor_beneficio": round(ganadas * k_r / perdidas, 2) if perdidas > 0 else None,
    }


def _mascara(df: pd.DataFrame, filtros: dict, *, excepto: str | None = None) -> pd.Series:
    m = pd.Series(True, index=df.index)
    if df.empty:
        return m
    if filtros["direccion"] == "COMPRA":
        m &= df["_dir"] == 1
    elif filtros["direccion"] == "VENTA":
        m &= df["_dir"] == -1
    if filtros["conf_min"] > 0:
        m &= df["_conf"].fillna(0.0) >= filtros["conf_min"]
    if filtros["prob_min"] > 0 and "_prob" in df.columns:
        m &= df["_prob"].fillna(0.0) >= filtros["prob_min"]
    if filtros["activos"]:
        m &= df["_ticker"].isin(filtros["activos"])
    for factor, sel in filtros["tramos"].items():
        if sel and factor != excepto:
            m &= df[f"_t_{factor}"].isin(sel)
    return m


def analizar(df_muestra: pd.DataFrame | None, filtros: dict | None, objetivo_r: float) -> dict:
    """Compara «todas las señales» con «solo las que cumplen los filtros» y desglosa cada factor por tramo.

    El desglose de un factor aplica todos los filtros salvo el de ese mismo factor, para ver qué tramos
    convendría incluir o quitar."""
    filtros_n = normalizar_filtros(filtros)
    df = preparar_muestra(df_muestra)
    df = anadir_probabilidad(df, objetivo_r)
    m = _mascara(df, filtros_n)
    filtrado = df[m]
    k_r = float(objetivo_r)
    desglose: dict[str, list[dict]] = {}
    for factor in FACTORES:
        sub = df[_mascara(df, filtros_n, excepto=factor)] if not df.empty else df
        filas = []
        for tramo in (*fp.TRAMOS[factor], _SIN_DATO):
            grupo = sub[sub[f"_t_{factor}"] == tramo] if not sub.empty else sub
            if grupo.empty:
                continue
            est = estadisticas(grupo, k_r)
            filas.append(
                {
                    "tramo": tramo,
                    "nombre": NOMBRES_TRAMO[factor].get(tramo, "Sin dato"),
                    "incluido": (not filtros_n["tramos"][factor]) or tramo in filtros_n["tramos"][factor],
                    "n": est["n"],
                    "pct_acierto": est["pct_acierto"],
                    "exp_r": est["exp_r"],
                    "total_r": est["total_r"],
                }
            )
        desglose[factor] = filas
    conteo_activos = df["_ticker"].value_counts().to_dict() if not df.empty else {}
    hay_filtros = bool(
        filtros_n["direccion"] != "AMBAS"
        or filtros_n["conf_min"] > 0
        or filtros_n["prob_min"] > 0
        or filtros_n["activos"]
        or any(filtros_n["tramos"].values())
    )
    est_todas = estadisticas(df, k_r)
    est_filtradas = estadisticas(filtrado, k_r)
    return {
        "objetivo_r": k_r,
        "equilibrio_pct": round(100.0 / (1.0 + k_r), 1),
        "filtros": filtros_n,
        "hay_filtros": hay_filtros,
        "todas": est_todas,
        "filtradas": est_filtradas,
        "conclusion": conclusion(est_todas, est_filtradas, hay_filtros),
        "desglose": desglose,
        "nombres_factor": dict(fp.NOMBRES_FACTOR),
        "nombres_tramo": NOMBRES_TRAMO,
        "activos": [{"ticker": t, "n": int(c)} for t, c in sorted(conteo_activos.items())],
    }


def conclusion(todas: dict, filtradas: dict, hay_filtros: bool) -> str:
    """Lectura en una frase de la comparación (sin recomendar más allá de lo que dicen los números)."""
    if todas["n"] == 0:
        return "Aún no hay señales resueltas en esta muestra."
    if not hay_filtros:
        return "Elige filtros para compararlos con tomar todas las señales."
    if filtradas["n"] == 0:
        return "Ninguna señal cumple estos filtros: prueba con filtros menos estrictos."
    aviso = (
        f" Ojo: solo {filtradas['n']} operaciones, la diferencia puede ser suerte."
        if filtradas["n"] < MIN_MUESTRA_FIABLE
        else ""
    )
    d_exp = (filtradas["exp_r"] or 0.0) - (todas["exp_r"] or 0.0)
    if abs(d_exp) < 0.02:
        return "Con estos filtros el resultado por operación es prácticamente el mismo." + aviso
    if d_exp > 0:
        return (
            f"Con estos filtros ganas {d_exp:+.2f} R más por operación "
            f"({filtradas['n']} de {todas['n']} operaciones)." + aviso
        )
    return f"Con estos filtros ganas {abs(d_exp):.2f} R menos por operación: empeoran el resultado." + aviso
