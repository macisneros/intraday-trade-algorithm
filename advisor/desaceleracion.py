from __future__ import annotations

import numpy as np
import pandas as pd
from nucleo import pares
from stop_loss_calculator import calcular_distancia_stop_loss


ESTADO_NEUTRAL = "NEUTRAL"
ESTADO_COMPRA = "COMPRA"
ESTADO_COMPRA_DESAC = "COMPRA DESACELERANDO"
ESTADO_VENTA = "VENTA"
ESTADO_VENTA_DESAC = "VENTA DESACELERANDO"

# Veredicto neutral cuando el régimen es lateral (opcional). Cuenta como neutral en todas partes.
VEREDICTO_NEUTRAL_LATERAL = "ESPERAR / NEUTRAL (LATERAL)"
VEREDICTOS_NEUTRALES = ("ESPERAR / NEUTRAL", "NEUTRAL", VEREDICTO_NEUTRAL_LATERAL)

SENSIBILIDADES_DESACELERACION = ("Sensible", "Balanceada", "Alta precisión")

PRESETS_DESACELERACION: dict[str, dict] = {
    "Sensible": {
        "umbral_decel": 0.46,
        "min_senales": 2,
        "confirm_2bar": False,
        "bull_flag_boost": 0.10,
        "piso_salida": 2.0,
        "umbral_confluencia_debil": 3.0,
        "umbral_extremo_inmediato": 0.75,
        "min_velas_en_tendencia": 2,
    },
    "Balanceada": {
        "umbral_decel": 0.52,
        "min_senales": 2,
        "confirm_2bar": True,
        "bull_flag_boost": 0.14,
        "piso_salida": 2.0,
        "umbral_confluencia_debil": 3.0,
        "umbral_extremo_inmediato": 0.78,
        "min_velas_en_tendencia": 2,
    },
    "Alta precisión": {
        "umbral_decel": 0.56,
        "min_senales": 3,
        "confirm_2bar": True,
        "bull_flag_boost": 0.18,
        "piso_salida": 2.0,
        "umbral_confluencia_debil": 2.5,
        "umbral_extremo_inmediato": 0.80,
        "min_velas_en_tendencia": 2,
    },
}

# Duración aproximada de cada marco (ns) para alinear marcos superiores sin mirar el futuro.
_DURACION_MARCO_NS: dict[str, int] = {
    "5m": 5 * 60 * 10**9,
    "15m": 15 * 60 * 10**9,
    "1h": 60 * 60 * 10**9,
    "4h": 4 * 60 * 60 * 10**9,
    "1D": 24 * 60 * 60 * 10**9,
    "1W": 7 * 24 * 60 * 60 * 10**9,
}

MARCO_MAS_RAPIDO: dict[str, str] = {
    "15m": "5m",
    "1h": "15m",
    "4h": "1h",
    "1D": "1h",
    "1W": "1D",
}

MARCOS_REINICIO_SESION = {"5m", "15m"}


def normalizar_sensibilidad_desaceleracion(valor: str | None) -> str:
    txt = str(valor or "Balanceada").strip()
    if txt in PRESETS_DESACELERACION:
        return txt
    txt_low = txt.lower()
    if txt_low in ("sensible", "rapida", "rápida"):
        return "Sensible"
    if txt_low in ("alta precisión", "alta precision", "precisa", "estricta"):
        return "Alta precisión"
    return "Balanceada"


def asegurar_di(df: pd.DataFrame) -> pd.DataFrame:
    """Garantiza que Plus_DI y Minus_DI existan en el DataFrame."""
    if (
        "Plus_DI" in df.columns
        and "Minus_DI" in df.columns
        and not df["Plus_DI"].isna().all()
        and not df["Minus_DI"].isna().all()
    ):
        return df

    data = df.copy()
    high = data["High"].astype(float)
    low = data["Low"].astype(float)
    close = data["Close"].astype(float)
    prev_close = close.shift(1)
    tr = pd.concat(
        [(high - low), (high - prev_close).abs(), (low - prev_close).abs()],
        axis=1,
    ).max(axis=1)
    atr14 = tr.ewm(alpha=1 / 14, min_periods=2, adjust=False).mean().bfill()
    atr_safe = atr14.replace(0, np.nan)

    up_move = high.diff()
    down_move = -low.diff()
    plus_dm = np.where((up_move > down_move) & (up_move > 0), up_move, 0.0)
    minus_dm = np.where((down_move > up_move) & (down_move > 0), down_move, 0.0)

    data["Plus_DI"] = (
        100.0
        * pd.Series(plus_dm, index=data.index).ewm(alpha=1 / 14, adjust=False).mean()
        / atr_safe
    ).fillna(0.0)
    data["Minus_DI"] = (
        100.0
        * pd.Series(minus_dm, index=data.index).ewm(alpha=1 / 14, adjust=False).mean()
        / atr_safe
    ).fillna(0.0)
    return data


def _direccion_marco_vectorizada(dm: pd.DataFrame) -> np.ndarray:
    """Versión vectorizada de ContextoMercadoMixin._dir_marco (consenso 2 de 3 + anulación CHOP lateral)."""
    n_dm = len(dm)
    if n_dm == 0:
        return np.zeros(0, dtype=int)

    col_st = (
        "ST_Dir"
        if "ST_Dir" in dm.columns
        else ("SuperTrend_Dir" if "SuperTrend_Dir" in dm.columns else None)
    )
    if col_st is None or not {"Close", "VWAP", "EMA_9", "EMA_21"}.issubset(dm.columns):
        return np.zeros(n_dm, dtype=int)

    c = pd.to_numeric(dm["Close"], errors="coerce").to_numpy(dtype=float)
    vw = pd.to_numeric(dm["VWAP"], errors="coerce").to_numpy(dtype=float)
    e9 = pd.to_numeric(dm["EMA_9"], errors="coerce").to_numpy(dtype=float)
    e21 = pd.to_numeric(dm["EMA_21"], errors="coerce").to_numpy(dtype=float)
    st = pd.to_numeric(dm[col_st], errors="coerce").fillna(0).to_numpy(dtype=float)

    valido = np.isfinite(c) & np.isfinite(vw) & np.isfinite(e9) & np.isfinite(e21)

    v_vwap = np.where(c > vw, 1, np.where(c < vw, -1, 0))
    v_ema = np.where(e9 > e21, 1, np.where(e9 < e21, -1, 0))
    v_st = np.where(st == 1, 1, np.where(st == -1, -1, 0))

    votos_long = (v_vwap == 1).astype(int) + (v_ema == 1).astype(int) + (v_st == 1).astype(int)
    votos_short = (v_vwap == -1).astype(int) + (v_ema == -1).astype(int) + (v_st == -1).astype(int)

    dir_s = np.where(
        valido & (votos_long >= 2) & (votos_short <= 1),
        1,
        np.where(valido & (votos_short >= 2) & (votos_long <= 1), -1, 0),
    )

    col_adx = "ADX" if "ADX" in dm.columns else ("ADX_14" if "ADX_14" in dm.columns else None)
    if "CHOP_14" in dm.columns and col_adx is not None:
        chop = pd.to_numeric(dm["CHOP_14"], errors="coerce").to_numpy(dtype=float)
        adx = pd.to_numeric(dm[col_adx], errors="coerce").to_numpy(dtype=float)
        lateral_extremo = np.isfinite(chop) & np.isfinite(adx) & (chop >= 61.8) & (adx < 18.0)
        dir_s = np.where(lateral_extremo, 0, dir_s)

    return dir_s.astype(int)


# --- Absorción por volumen -------------------------------------------------------------
# Variante B del barrido (5m, 60 días, 12 activos, RVOL de la app a 20 sesiones): los avisos de
# Frenando que añade aciertan ~64% (60% y 70% en cada mitad) frente al 49% del resto.
# En bajadas no funcionó (por eso ventas apagado).
# Backtest por marco: en 5m mejora (64% en sus avisos); en 15m empeora (33%, 9 casos);
# en 1h/4h no hay datos suficientes y en 1D/1W no cambió ningún aviso. Por eso solo 5m.
# Velas durante las que se avisa un quiebre brusco de Impulso (pestaña 4), sea cual sea el marco.
QUIEBRES_VENTANA_VELAS = 30
DESAC_VELAS_CONTINUIDAD = 3   # Avisos de desaceleración: si vuelve a desacelerar en ≤ 3 velas, es el mismo aviso

ABSORCION_MARCOS = {"5m"}
ABSORCION_VENTANA = 5
ABSORCION_CUERPO_MAX_ATR = 0.40
ABSORCION_FUERTE = (3, 1.5)    # (velas con punto en la ventana, RVOL mínimo)
ABSORCION_MODERADA = None      # Nivel moderado desactivado (no se validó en la variante B)
ABSORCION_PESO = 0.20          # Se suma al score de desaceleración (no diluye los demás componentes)
NIVEL_ABSORCION_FUERTE = 2
NIVEL_ABSORCION_MODERADA = 1

# Vela opuesta grande: en tendencia, una vela en contra cuyo cuerpo iguala a las velas grandes a favor
# (media de las 3 mayores de las últimas 20) marca pérdida de fuerza. Validado solo en 5m.
VELA_OPUESTA_MARCOS = {"5m"}
VELA_OPUESTA_VENTANA = 20
VELA_OPUESTA_TOP = 3
VELA_OPUESTA_RATIO_MIN = 0.80   # >= 80% del tamaño de referencia: componente 0.60
VELA_OPUESTA_RATIO_FUERTE = 1.20  # >= 120%: componente 1.0
VELA_OPUESTA_PESO = 0.20        # Se suma al score de desaceleración (no diluye los demás componentes)

# Estructura rota (CHoCH): en alcista el cierre rompe el último mínimo más alto (en bajista, el último
# máximo más bajo). No cambia CUÁNDO salta el aviso de desaceleración: solo se añade como motivo.
# En 5m, los avisos con estructura rota fallaron ~26-28% (la tendencia hizo extremo nuevo en 12 velas)
# frente al ~46% del resto. Un pivote se confirma con 2 velas a cada lado (sin mirar el futuro).
ESTRUCTURA_MARCOS = {"5m"}
ESTRUCTURA_PIVOTE = 2
ESTRUCTURA_VELAS_RECIENTE = 3   # la rotura cuenta en su vela y las 3 siguientes


def _series_absorcion(estrategias, indicadores, close, open_, atr, rvol, fechas):
    """
    Devuelve dos arrays int (largos, cortos) con el nivel de absorción por vela:
    0 = sin absorción, 1 = moderada, 2 = fuerte.
    Una vela "suma punto" si los votos están de un lado (>=1 estrategia a favor y ninguna en contra,
    >=2 indicadores a favor y más a favor que en contra), su cuerpo es <= 0.40 ATR y su RVOL
    (vs. la misma hora en sesiones previas) es >= 1.5. Fuerte = 3 puntos en las últimas 5 velas
    de la misma sesión.
    """
    n = len(close)
    est = np.vstack(estrategias) if len(estrategias) else np.zeros((1, n))
    ind = np.vstack(indicadores) if len(indicadores) else np.zeros((1, n))
    el, es = (est == 1).sum(axis=0), (est == -1).sum(axis=0)
    ia, ib = (ind == 1).sum(axis=0), (ind == -1).sum(axis=0)
    cuerpo = np.abs(close - open_) / np.maximum(atr, 1e-9)
    rv = np.nan_to_num(np.asarray(rvol, dtype=float), nan=0.0)
    chico = cuerpo <= ABSORCION_CUERPO_MAX_ATR
    base_l = (es == 0) & (el >= 1) & (ia >= 2) & (ia > ib) & chico
    base_s = (el == 0) & (es >= 1) & (ib >= 2) & (ib > ia) & chico

    def _nivel(base):
        out = np.zeros(n, dtype=int)
        pf, vf = ABSORCION_FUERTE
        pm, vm = ABSORCION_MODERADA if ABSORCION_MODERADA else (10**6, np.inf)
        pt_f = base & (rv >= vf)
        pt_m = base & (rv >= vm)
        for i in range(n):
            j0 = max(0, i - ABSORCION_VENTANA + 1)
            while j0 < i and fechas[j0] != fechas[i]:
                j0 += 1
            if pt_f[j0 : i + 1].sum() >= pf:
                out[i] = NIVEL_ABSORCION_FUERTE
            elif pt_m[j0 : i + 1].sum() >= pm:
                out[i] = NIVEL_ABSORCION_MODERADA
        return out

    return _nivel(base_l), _nivel(base_s)


# --- Pausa sana por volumen bajo -------------------------------------------------------
# Los 4 indicadores a favor, como mucho 1 estrategia a favor y el precio retrocede >= 0.3 ATR en
# 3 velas con volumen bajo (RVOL medio < 1.0). En 5m (60 días) el precio rebotó a favor ~54-60%
# y los Frenando que coincidían con esto solo acertaban 40%: se bloquea el paso a DESACELERANDO.
PAUSA_SANA_MARCOS = {"5m"}
PAUSA_SANA_VELAS = 3
PAUSA_SANA_RETROCESO_ATR = 0.30
PAUSA_SANA_RVOL_MAX = 1.0
PAUSA_SANA_MAX_ESTRATEGIAS = 1
PAUSA_SANA_BLOQUEA_UMBRAL = False  # True: también ignora 'Pasar a DESACELERANDO si la Confluencia baja del umbral'


def _series_pausa_sana(estrategias, indicadores, close, atr, rvol, fechas):
    """Devuelve dos arrays bool (largos, cortos): True si la vela es una pausa sana con volumen bajo."""
    n = len(close)
    est, ind = np.vstack(estrategias), np.vstack(indicadores)
    el, es = (est == 1).sum(axis=0), (est == -1).sum(axis=0)
    ia, ib = (ind == 1).sum(axis=0), (ind == -1).sum(axis=0)
    n_ind = ind.shape[0]
    rv = np.nan_to_num(np.asarray(rvol, dtype=float), nan=1.0)
    N = PAUSA_SANA_VELAS
    out_l = np.zeros(n, dtype=bool)
    out_s = np.zeros(n, dtype=bool)
    for i in range(N, n):
        if fechas[i - N] != fechas[i]:
            continue
        if rv[i - N + 1 : i + 1].mean() >= PAUSA_SANA_RVOL_MAX:
            continue
        mov = (close[i] - close[i - N]) / max(float(atr[i]), 1e-9)
        if mov <= -PAUSA_SANA_RETROCESO_ATR and ia[i] == n_ind and el[i] <= PAUSA_SANA_MAX_ESTRATEGIAS:
            out_l[i] = True
        if mov >= PAUSA_SANA_RETROCESO_ATR and ib[i] == n_ind and es[i] <= PAUSA_SANA_MAX_ESTRATEGIAS:
            out_s[i] = True
    return out_l, out_s


def _es_pausa_sana(series: dict, k: int, direccion: int) -> bool:
    arr = series.get("pausa_sana_l") if direccion == 1 else series.get("pausa_sana_s")
    if arr is None or k < 0 or k >= len(arr):
        return False
    return bool(arr[k])


def _nivel_absorcion(series: dict, k: int, direccion: int) -> int:
    arr = series.get("absorcion_l") if direccion == 1 else series.get("absorcion_s")
    if arr is None or k < 0 or k >= len(arr):
        return 0
    return int(arr[k])


def _construir_series_historicas(
    advisor,
    ticker: str,
    marco: str,
    df_m: pd.DataFrame,
    dfs_prep: dict[str, pd.DataFrame | None],
    df_spy: pd.DataFrame | None,
    es_swing: bool,
    max_velas: int = 90,
    solo_marcos_cerrados: bool = False,
) -> dict:
    """
    Construye arrays vectorizados del histórico reciente replicando las reglas de day_trading_bug_fix.

    Con `solo_marcos_cerrados=True` (muestras de calibración), cada vela solo ve las velas de marcos
    superiores que ya habían CERRADO al cierre de esa vela. Sin esto, una vela de 10:05 usaría la vela
    de 1h de 10:00 (que cierra a las 11:00) o la vela diaria de hoy completa: información del futuro.
    """
    if hasattr(advisor, "para"):
        advisor = advisor.para(ticker)
    # Dejamos 25 velas extra para ventanas rolling (BB_Width median 20, canales 20, etc.)
    n_total = len(df_m)
    recorte_inicio = max(0, n_total - (max_velas + 25))
    df_win = asegurar_di(df_m.iloc[recorte_inicio:].copy())
    n = len(df_win)

    if advisor.exigir_alineacion_mtf:
        mtf_modo = getattr(advisor, "mtf_modo_seleccion", "Automático")
        marcos_raw = (
            advisor.marcos_superiores_para(marco)
            if mtf_modo == "Automático"
            else advisor.marcos_consenso_mtf
        )
        activos = advisor._normalizar_marcos_consenso(marcos_raw)
    else:
        activos = list(advisor.MARCOS_VALIDOS)

    fast_m = MARCO_MAS_RAPIDO.get(marco)
    marcos_necesarios = set(activos)
    if fast_m:
        marcos_necesarios.add(fast_m)
    if getattr(advisor, "busqueda_direccional_1d", False):
        marcos_necesarios.add("1D")

    dirs_por_marco: dict[str, np.ndarray] = {}
    idx_win_ns = (
        df_win.index.asi8
        if isinstance(df_win.index, pd.DatetimeIndex)
        else np.arange(n, dtype=np.int64)
    )

    for m in marcos_necesarios:
        dm = dfs_prep.get(m)
        if dm is None or dm.empty:
            dirs_por_marco[m] = np.zeros(n, dtype=int)
            continue
        dir_s = _direccion_marco_vectorizada(dm)
        if isinstance(dm.index, pd.DatetimeIndex) and isinstance(
            df_win.index, pd.DatetimeIndex
        ):
            idx_consulta = idx_win_ns
            dur_m = _DURACION_MARCO_NS.get(m)
            dur_base = _DURACION_MARCO_NS.get(marco)
            if solo_marcos_cerrados and dur_m and dur_base and dur_m > dur_base:
                # Vela superior válida: inicio + duración <= cierre de la vela actual.
                idx_consulta = idx_win_ns + dur_base - dur_m
            pos = np.searchsorted(dm.index.asi8, idx_consulta, side="right") - 1
            dirs_por_marco[m] = np.where(pos >= 0, dir_s[np.maximum(pos, 0)], 0)
        elif len(dm) == n_total:
            dirs_por_marco[m] = dir_s[recorte_inicio:]
        else:
            dirs_por_marco[m] = np.full(n, int(dir_s[-1]), dtype=int)

    dirs_mat = (
        np.column_stack([dirs_por_marco[m] for m in activos])
        if activos
        else np.zeros((n, 0), dtype=int)
    )
    pesos_mtf_activos = [
        float(getattr(advisor, "PESO_MARCO_MTF", {}).get(m, 1.0)) for m in activos
    ]
    peso_mtf_total = float(sum(pesos_mtf_activos))

    fast_dir = (
        dirs_por_marco[fast_m]
        if (
            fast_m
            and dfs_prep.get(fast_m) is not None
            and not dfs_prep[fast_m].empty
        )
        else None
    )
    dir_1d_arr = dirs_por_marco.get("1D", np.zeros(n, dtype=int))

    # ORB diario y RVOL 5m para intradía
    df_5m = dfs_prep.get("5m")
    if df_5m is None or df_5m.empty:
        df_5m = df_m

    fechas_m = (
        df_win["Fecha"]
        if "Fecha" in df_win.columns
        else (
            pd.Series(df_win.index.date, index=df_win.index)
            if isinstance(df_win.index, pd.DatetimeIndex)
            else pd.Series(np.zeros(n, dtype=int), index=df_win.index)
        )
    )

    orb_map: dict = {}
    if not es_swing and isinstance(df_5m.index, pd.DatetimeIndex):
        fechas_5m = (
            df_5m["Fecha"]
            if "Fecha" in df_5m.columns
            else pd.Series(df_5m.index.date, index=df_5m.index)
        )
        # Solo hace falta el ORB de los días de la ventana (no de todo el histórico de 5m).
        en_ventana = fechas_5m.isin(set(pd.unique(fechas_m))).to_numpy()
        df_5m_orb = df_5m[en_ventana]
        for d_val, grp in df_5m_orb.groupby(fechas_5m[en_ventana]):
            orb_df = grp.between_time("09:30", "09:44")
            if not orb_df.empty and not grp.empty:
                oh = float(orb_df["High"].max())
                ol = float(orb_df["Low"].min())
                ap = float(orb_df["Open"].iloc[0])
                rp = ((oh - ol) / ap * 100.0) if ap > 0 else 0.0
                orb_map[d_val] = (oh, ol, rp)

    close = df_win["Close"].to_numpy(dtype=float)
    open_ = df_win["Open"].to_numpy(dtype=float)
    high = df_win["High"].to_numpy(dtype=float)
    low = df_win["Low"].to_numpy(dtype=float)
    vwap = df_win["VWAP"].to_numpy(dtype=float)
    ema9 = df_win["EMA_9"].to_numpy(dtype=float)
    ema21 = df_win["EMA_21"].to_numpy(dtype=float)
    atr = np.maximum(df_win["ATR"].to_numpy(dtype=float), 1e-12)
    atr14 = (
        np.maximum(df_win["ATR_14"].to_numpy(dtype=float), 1e-12)
        if "ATR_14" in df_win.columns
        else atr
    )
    st_dir = df_win["ST_Dir"].to_numpy(dtype=int)
    rsi = df_win["RSI"].to_numpy(dtype=float)
    adx = df_win["ADX"].to_numpy(dtype=float)
    pdi = df_win["Plus_DI"].to_numpy(dtype=float)
    mdi = df_win["Minus_DI"].to_numpy(dtype=float)
    cmf = df_win["CMF"].to_numpy(dtype=float)
    sqz = df_win["Squeeze_Mom"].to_numpy(dtype=float)
    sqz_on = (
        df_win["Squeeze_On"].fillna(False).to_numpy(dtype=bool)
        if "Squeeze_On" in df_win.columns
        else np.zeros(n, dtype=bool)
    )
    bb_pct = df_win["BB_PctB"].to_numpy(dtype=float)
    bbw = df_win["BB_Width"].to_numpy(dtype=float)
    bbw_med = (
        df_win["BB_Width"].rolling(20, min_periods=1).median().to_numpy(dtype=float)
    )
    rvol_m = df_win["RVOL_Vela"].to_numpy(dtype=float)

    ext_atr = (
        df_win["Ext_VWAP_ATR"].fillna(0.0).to_numpy(dtype=float)
        if "Ext_VWAP_ATR" in df_win.columns
        else ((close - vwap) / atr14)
    )
    ext_sigma = (
        df_win["Ext_VWAP_Sigma"].fillna(0.0).to_numpy(dtype=float)
        if "Ext_VWAP_Sigma" in df_win.columns
        else np.zeros(n, dtype=float)
    )
    vwap_std = (
        df_win["VWAP_Std"].fillna(0.0).to_numpy(dtype=float)
        if "VWAP_Std" in df_win.columns
        else np.zeros(n, dtype=float)
    )
    chop14 = (
        df_win["CHOP_14"].fillna(50.0).to_numpy(dtype=float)
        if "CHOP_14" in df_win.columns
        else np.full(n, 50.0, dtype=float)
    )
    er10 = (
        df_win["ER_10"].fillna(0.5).to_numpy(dtype=float)
        if "ER_10" in df_win.columns
        else np.full(n, 0.5, dtype=float)
    )

    if (
        not es_swing
        and df_5m is not None
        and not df_5m.empty
        and "RVOL_Vela" in df_5m.columns
        and isinstance(df_5m.index, pd.DatetimeIndex)
        and isinstance(df_win.index, pd.DatetimeIndex)
    ):
        pos_5m = np.searchsorted(df_5m.index.asi8, idx_win_ns, side="right") - 1
        rvol_5m_arr = df_5m["RVOL_Vela"].to_numpy(dtype=float)
        rvol_vela = np.where(pos_5m >= 0, rvol_5m_arr[np.maximum(pos_5m, 0)], rvol_m)
    else:
        rvol_vela = rvol_m

    # Anatomía de vela (calidad de cierre y mechas)
    rango_v = high - low
    rango_ok = rango_v > 1e-9
    rango_safe = np.where(rango_ok, rango_v, 1.0)
    pos_cierre = np.where(rango_ok, np.clip((close - low) / rango_safe, 0.0, 1.0), 0.5)
    ratio_cuerpo = np.where(
        rango_ok, np.clip(np.abs(close - open_) / rango_safe, 0.0, 1.0), 0.0
    )
    mecha_sup_pct = np.where(
        rango_ok, np.clip((high - np.maximum(open_, close)) / rango_safe, 0.0, 1.0), 0.0
    )
    mecha_inf_pct = np.where(
        rango_ok, np.clip((np.minimum(open_, close) - low) / rango_safe, 0.0, 1.0), 0.0
    )

    exigir_calidad_vela = bool(getattr(advisor, "filtro_calidad_vela", True))
    vela_long_ok = (not exigir_calidad_vela) | (
        (pos_cierre >= 0.45) & (mecha_sup_pct <= 0.52)
    )
    vela_short_ok = (not exigir_calidad_vela) | (
        (pos_cierre <= 0.55) & (mecha_inf_pct <= 0.52)
    )
    cuerpo_ok = (not exigir_calidad_vela) | (ratio_cuerpo >= 0.20)

    # Retorno y Alpha_% vs SPY
    if es_swing:
        ret_tk = pd.Series(close).pct_change().fillna(0.0).to_numpy(dtype=float)
        if df_spy is not None and not df_spy.empty and isinstance(df_win.index, pd.DatetimeIndex):
            spy_c = df_spy["Close"].reindex(df_win.index, method="ffill").to_numpy(dtype=float)
            ret_spy = pd.Series(spy_c).pct_change().fillna(0.0).to_numpy(dtype=float)
        else:
            ret_spy = np.zeros(n, dtype=float)
    else:
        ap_dia_tk = df_win.groupby(fechas_m)["Open"].transform("first").to_numpy(dtype=float)
        ret_tk = np.where(ap_dia_tk > 0, (close / ap_dia_tk) - 1.0, 0.0)
        if df_spy is not None and not df_spy.empty and isinstance(df_win.index, pd.DatetimeIndex):
            spy_f = (
                df_spy["Fecha"]
                if "Fecha" in df_spy.columns
                else pd.Series(df_spy.index.date, index=df_spy.index)
            )
            ap_spy = df_spy.groupby(spy_f)["Open"].transform("first")
            ret_spy_s = np.where(ap_spy > 0, (df_spy["Close"] / ap_spy) - 1.0, 0.0)
            ret_spy = (
                pd.Series(ret_spy_s, index=df_spy.index)
                .reindex(df_win.index, method="ffill")
                .fillna(0.0)
                .to_numpy(dtype=float)
            )
        else:
            ret_spy = np.zeros(n, dtype=float)

    alpha_pct = np.round(
        (ret_tk * 100.0) if ticker == "SPY" or pares.clase(ticker) else ((ret_tk - ret_spy) * 100.0), 2
    )

    # Estrategias E1..E6 vectorizadas (consistentes con IndicadoresEstrategiasMixin._evaluar_estrategias)
    umbral_ruptura_ok = (not advisor.filtros_combustible_activos) | (
        rvol_vela >= advisor.rvol_min_ruptura
    )
    e1 = np.zeros(n, dtype=int)
    orb_rango_arr = np.zeros(n, dtype=float)
    has_orb_arr = np.zeros(n, dtype=bool)
    if es_swing:
        hi_s = df_win["High"].shift(1).rolling(20, min_periods=1).max().to_numpy(dtype=float)
        lo_s = df_win["Low"].shift(1).rolling(20, min_periods=1).min().to_numpy(dtype=float)
        e1 = np.where(
            umbral_ruptura_ok & (close > hi_s) & vela_long_ok,
            1,
            np.where(umbral_ruptura_ok & (close < lo_s) & vela_short_ok, -1, 0),
        )
    else:
        for i, d_val in enumerate(fechas_m):
            if d_val in orb_map:
                oh, ol, rp = orb_map[d_val]
                orb_rango_arr[i] = rp
                has_orb_arr[i] = True
                orb_ok = (not advisor.filtros_combustible_activos) or (
                    rp >= advisor.rango_orb_min_pct
                )
                if orb_ok and umbral_ruptura_ok[i]:
                    if close[i] > oh and vela_long_ok[i]:
                        e1[i] = 1
                    elif close[i] < ol and vela_short_ok[i]:
                        e1[i] = -1

    e2 = np.where(
        (close > vwap) & (close >= open_) & (ema9 >= ema21),
        1,
        np.where((close < vwap) & (close <= open_) & (ema9 <= ema21), -1, 0),
    )
    e3 = np.where(
        (st_dir == 1) & (close > vwap),
        1,
        np.where((st_dir == -1) & (close < vwap), -1, 0),
    )

    bbw_prev = np.roll(bbw, 1)
    bbw_prev[0] = bbw[0]
    sqz_prev = np.roll(sqz, 1)
    sqz_prev[0] = sqz[0]
    sqz_reciente = (
        pd.Series(sqz_on.astype(int))
        .shift(1)
        .rolling(5, min_periods=1)
        .max()
        .fillna(0)
        .to_numpy(dtype=float)
        > 0.0
    )
    squeeze_liberado = sqz_reciente & (~sqz_on)
    expansion_vol = (sqz_reciente | (bbw_prev <= bbw_med)) & (bbw > bbw_prev * 1.05)
    e4_base = (squeeze_liberado | expansion_vol) & umbral_ruptura_ok
    e4 = np.where(
        e4_base & (sqz > 0.0) & (sqz > sqz_prev) & vela_long_ok,
        1,
        np.where(e4_base & (sqz < 0.0) & (sqz < sqz_prev) & vela_short_ok, -1, 0),
    )

    c_prev = np.roll(close, 1)
    c_prev[0] = close[0]
    o_prev = np.roll(open_, 1)
    o_prev[0] = open_[0]
    l_prev = np.roll(low, 1)
    l_prev[0] = low[0]
    h_prev = np.roll(high, 1)
    h_prev[0] = high[0]

    e5 = np.where(
        umbral_ruptura_ok & cuerpo_ok & (close > open_) & (close > c_prev) & vela_long_ok,
        1,
        np.where(
            umbral_ruptura_ok & cuerpo_ok & (close < open_) & (close < c_prev) & vela_short_ok,
            -1,
            0,
        ),
    )

    # E6_PB: Setup de Pullback saludable a VWAP / EMA_9 / EMA_21
    rvol_pb_ok = (not advisor.filtros_combustible_activos) | (
        rvol_vela >= advisor.rvol_min_senal
    )
    zona_top = np.maximum(np.maximum(vwap, ema9), ema21)
    zona_bot = np.minimum(np.minimum(vwap, ema9), ema21)
    low_rec = np.minimum(low, l_prev)
    high_rec = np.maximum(high, h_prev)
    toco_soporte = (low_rec >= (zona_bot - 0.50 * atr14)) & (
        low_rec <= (zona_top + 0.35 * atr14)
    )
    hubo_ret_long = (
        (c_prev < o_prev)
        | (low <= ema9 + 0.25 * atr14)
        | (low <= vwap + 0.25 * atr14)
    )
    pb_long = (
        (atr14 > 0.0)
        & rvol_pb_ok
        & (ema9 > ema21)
        & (st_dir == 1)
        & (close > vwap)
        & (close > open_)
        & (close > np.maximum(vwap, ema9))
        & (ext_atr >= 0.0)
        & (ext_atr <= 1.80)
        & (pos_cierre >= 0.60)
        & (mecha_sup_pct <= 0.35)
        & toco_soporte
        & hubo_ret_long
    )
    toco_resist = (high_rec >= (zona_bot - 0.35 * atr14)) & (
        high_rec <= (zona_top + 0.50 * atr14)
    )
    hubo_ret_short = (
        (c_prev > o_prev)
        | (high >= ema9 - 0.25 * atr14)
        | (high >= vwap - 0.25 * atr14)
    )
    pb_short = (
        (atr14 > 0.0)
        & rvol_pb_ok
        & (ema9 < ema21)
        & (st_dir == -1)
        & (close < vwap)
        & (close < open_)
        & (close < np.minimum(vwap, ema9))
        & (ext_atr >= -1.80)
        & (ext_atr <= 0.0)
        & (pos_cierre <= 0.40)
        & (mecha_inf_pct <= 0.35)
        & toco_resist
        & hubo_ret_short
    )
    e6 = np.where(pb_long, 1, np.where(pb_short, -1, 0))
    est_neto = e1 + e2 + e3 + e4 + e5 + e6

    # Indicadores I1..I4
    i1 = np.where(ema9 > ema21, 1, np.where(ema9 < ema21, -1, 0))
    adx_prev = np.roll(adx, 1)
    adx_prev[0] = adx[0]
    adx_fuerte = (adx >= 25.0) | ((adx >= 20.0) & (adx > adx_prev))
    i2 = np.where(
        adx_fuerte & ((pdi - mdi) >= 2.0),
        1,
        np.where(adx_fuerte & ((mdi - pdi) >= 2.0), -1, 0),
    )
    i3 = np.where(rsi > 55.0, 1, np.where(rsi < 45.0, -1, 0))
    i4 = np.where(bb_pct > 0.6, 1, np.where(bb_pct < 0.4, -1, 0))
    ind_neto = i1 + i2 + i3 + i4

    # Absorción por volumen (esfuerzo sin resultado): votos todos de un lado, cuerpo pequeño y RVOL alto.
    absorcion_l = absorcion_s = None
    if bool(getattr(advisor, "absorcion_impulso_activa", False)) and marco in ABSORCION_MARCOS:
        # RVOL de la propia vela del marco (misma hora en sesiones previas; en 1D/1W, velas previas).
        # La ventana de 5 velas solo se corta por sesión en marcos intradía cortos (5m/15m).
        fechas_abs = (
            fechas_m.to_numpy()
            if marco in MARCOS_REINICIO_SESION
            else np.zeros(n, dtype=int)
        )
        absorcion_l, absorcion_s = _series_absorcion(
            (e1, e2, e3, e4, e5, e6), (i1, i2, i3, i4), close, open_, atr, rvol_m,
            fechas_abs,
        )
        if not bool(getattr(advisor, "absorcion_en_ventas", False)):
            absorcion_s = None

    pausa_sana_l = pausa_sana_s = None
    if bool(getattr(advisor, "pausa_sana_impulso_activa", False)) and marco in PAUSA_SANA_MARCOS:
        pausa_sana_l, pausa_sana_s = _series_pausa_sana(
            (e1, e2, e3, e4, e5, e6), (i1, i2, i3, i4), close, atr, rvol_m, fechas_m.to_numpy()
        )
        pausa_sana_s = None  # Solo validada en compras

    w_est, w_ind, w_flujo = advisor._obtener_pesos_efectivos()
    est_ap = np.round(w_est * np.clip((est_neto / 5.0) * 10.0, -10.0, 10.0), 2)
    ind_ap = np.round(w_ind * np.clip((ind_neto / 4.0) * 10.0, -10.0, 10.0), 2)
    flujo_cont = 0.60 * np.clip(cmf / 0.12, -1.0, 1.0) + 0.40 * np.clip(
        alpha_pct / 0.60, -1.0, 1.0
    )
    flujo_ap = np.round(w_flujo * (flujo_cont * 10.0), 2)
    score_base = np.round(np.clip(est_ap + ind_ap + flujo_ap, -10.0, 10.0), 2)

    total_m = dirs_mat.shape[1]
    score_total = np.zeros(n, dtype=float)
    raw_buy_ok = np.zeros(n, dtype=bool)
    raw_sell_ok = np.zeros(n, dtype=bool)

    min_velas_est = 4 if es_swing else 12
    contexto_macro_on = bool(getattr(advisor, "contexto_macro_activo", True))
    anti_chasing_on = bool(getattr(advisor, "filtro_anti_chasing", True))
    max_ext_atr = float(getattr(advisor, "max_ext_vwap_atr", 2.50))
    filtro_chop_on = bool(getattr(advisor, "filtro_regimen_chop", True))
    usar_reg_mod = bool(
        getattr(
            advisor,
            "mod_confluencia_regimen",
            getattr(advisor, "mult_estructura_activo", True),
        )
    )
    usar_setup_mod = bool(
        getattr(
            advisor,
            "mod_confluencia_setup",
            getattr(advisor, "mult_estructura_activo", True),
        )
    )
    usar_rvol_mod = bool(getattr(advisor, "mod_confluencia_rvol", True))
    usar_ext_esp_mod = bool(getattr(advisor, "mod_confluencia_ext_espacio", True))
    gestion_riesgo_on = bool(getattr(advisor, "gestion_riesgo_activa", True))
    espacio_min_tp_pct = float(getattr(advisor, "espacio_min_tp_pct", 50.0))
    espacio_min_atr = float(getattr(advisor, "espacio_min_atr", 1.50))
    niveles_clave_actual = (
        advisor.extraer_niveles_clave(dfs_prep, marco, ticker=ticker) if usar_ext_esp_mod else {}
    )
    fechas_arr = fechas_m.to_numpy()
    ultima_fecha_niv = fechas_arr[-1] if n > 0 else None
    busq_1d_on = bool(getattr(advisor, "busqueda_direccional_1d", False))
    modo_1d = str(getattr(advisor, "modo_busqueda_1d", "Solo compras"))

    es_lateral_arr = (chop14 >= 61.8) | (
        (chop14 >= 55.0) & (adx < 18.0) & (er10 < 0.25)
    )
    es_tendencia_arr = (~es_lateral_arr) & (
        ((chop14 <= 45.0) & (adx >= 20.0)) | ((adx >= 25.0) & (er10 >= 0.35))
    )

    for i in range(n):
        if (recorte_inicio + i + 1) < min_velas_est:
            continue
        sb = float(score_base[i])
        dirs = tuple(int(x) for x in dirs_mat[i])
        mult_mtf = (
            advisor._calcular_multiplicador_mtf(sb, dirs, marcos_mtf=activos)
            if advisor.exigir_alineacion_mtf
            else 1.0
        )
        fecha_ref = df_win.index[i].strftime("%Y-%m-%d") if isinstance(df_win.index, pd.DatetimeIndex) else None
        if i == n - 1 and getattr(advisor, "hora_ref_macro", None):
            hora_ref = str(advisor.hora_ref_macro)
            fecha_ref = getattr(advisor, "fecha_ref_macro", None)
        elif marco == "4h" and isinstance(df_win.index, pd.DatetimeIndex):
            hora_ref = df_win.index[i].strftime("%H:%M")
        elif es_swing or not isinstance(df_win.index, pd.DatetimeIndex):
            hora_ref = "09:30"
        else:
            hora_ref = df_win.index[i].strftime("%H:%M")

        mult_macro, en_ventana_macro, _ = advisor._calcular_multiplicador_macro(
            score_base=sb,
            hora_ny_str=hora_ref,
            ticker=ticker,
            fecha_ny=fecha_ref,
        )
        if es_lateral_arr[i]:
            reg_i = "LATERAL"
        elif es_tendencia_arr[i]:
            reg_i = "TENDENCIA"
        else:
            reg_i = "TRANSICIÓN"

        en_i = int(est_neto[i])
        e6_i = int(e6[i])
        e4_i = int(e4[i])
        e1_i = int(e1[i])
        if e6_i != 0 and (en_i * e6_i >= 0):
            setup_i = "PULLBACK"
        elif e4_i != 0 and (en_i * e4_i >= 0):
            setup_i = "SQUEEZE"
        elif e1_i != 0 and (en_i * e1_i >= 0):
            setup_i = "RUPTURA"
        elif en_i != 0:
            setup_i = "TENDENCIA"
        else:
            setup_i = "-"

        factor_est_i = advisor._calcular_multiplicador_estructura(
            score_base=sb,
            regimen=reg_i,
            setup=setup_i,
            est_neto=en_i,
            e4_sqz=e4_i,
            usar_regimen=usar_reg_mod,
            usar_setup=usar_setup_mod,
        )
        mult_rvol_i = (
            advisor._calcular_multiplicador_rvol(
                score_base=sb,
                rvol=float(rvol_vela[i]),
                setup=setup_i,
                marco=marco,
            )
            if usar_rvol_mod
            else 1.0
        )
        mult_ext_i = (
            advisor._calcular_multiplicador_extension(
                score_base=sb,
                ext_vwap_atr=float(ext_atr[i]),
                max_ext_vwap_atr=max_ext_atr,
                ext_vwap_sigma=float(ext_sigma[i]),
                vwap_std=float(vwap_std[i]),
            )
            if usar_ext_esp_mod
            else 1.0
        )
        mult_esp_i = 1.0
        misma_ventana_niv = False
        if niveles_clave_actual and ultima_fecha_niv is not None:
            if not es_swing:
                misma_ventana_niv = fechas_arr[i] == ultima_fecha_niv
            elif marco in ("4h", "1D") and hasattr(fechas_arr[i], "isocalendar") and hasattr(ultima_fecha_niv, "isocalendar"):
                misma_ventana_niv = fechas_arr[i].isocalendar()[:2] == ultima_fecha_niv.isocalendar()[:2]
            else:
                misma_ventana_niv = i == (n - 1)

        if (
            usar_ext_esp_mod
            and niveles_clave_actual
            and abs(sb) > 1e-9
            and misma_ventana_niv
        ):
            dir_i = "COMPRA" if sb > 0 else "VENTA"
            orb_d = orb_map.get(fechas_arr[i])
            oh_i = orb_d[0] if orb_d is not None else None
            ol_i = orb_d[1] if orb_d is not None else None
            if hasattr(advisor, "_calcular_1r_y_objetivo_espacio"):
                stop_dist_i, rr_obj_i = advisor._calcular_1r_y_objetivo_espacio(
                    precio=float(close[i]),
                    atr=float(atr[i]),
                    direccion=dir_i,
                    df_marco=df_win.iloc[: i + 1],
                    orb_high=oh_i,
                    orb_low=ol_i,
                )
            else:
                stop_dist_i = calcular_distancia_stop_loss(
                    precio=float(close[i]),
                    atr=float(atr[i]),
                    veredicto=dir_i,
                    df_marco=df_win.iloc[: i + 1],
                    orb_high=oh_i,
                    orb_low=ol_i,
                    metodo_sl=advisor.metodo_sl if gestion_riesgo_on else "ATR + Piso mínimo",
                    mult_atr_sl=advisor.mult_atr_sl if gestion_riesgo_on else 1.50,
                    piso_sl_pct=advisor.piso_sl_pct if gestion_riesgo_on else 0.20,
                    tipo_piso_sl=advisor.tipo_piso_sl if gestion_riesgo_on else "%",
                    sl_pct_fijo=advisor.sl_pct_fijo if gestion_riesgo_on else 0.50,
                    lookback_estructura_sl=advisor.lookback_estructura_sl if gestion_riesgo_on else 20,
                    mult_rango_sl=advisor.mult_rango_sl if gestion_riesgo_on else 1.00,
                    delta_sl_valor=advisor.delta_sl_valor if gestion_riesgo_on else 0.10,
                    tipo_delta_sl=advisor.tipo_delta_sl if gestion_riesgo_on else "%",
                    delta_sl_pct=advisor.delta_sl_pct if gestion_riesgo_on else 0.10,
                )
                rr_obj_i = float(
                    advisor.ratio_rr
                    if gestion_riesgo_on
                    else getattr(advisor, "objetivo_r_calibracion", 1.0)
                )
            esp_info_i = advisor.evaluar_espacio_niveles(
                precio=float(close[i]),
                direccion=dir_i,
                stop_dist=stop_dist_i,
                niveles=niveles_clave_actual,
                ratio_rr=rr_obj_i,
                modo_atr=False,
                atr=float(atr[i]),
                espacio_min_tp_pct=espacio_min_tp_pct,
                ticker=ticker,
            )
            mult_esp_i = advisor._calcular_multiplicador_espacio(
                score_base=sb,
                espacio_info=esp_info_i,
                gestion_riesgo_activa=gestion_riesgo_on,
                espacio_min_tp_pct=espacio_min_tp_pct,
                espacio_min_atr=espacio_min_atr,
            )

        factor_ent_i = advisor._combinar_multiplicador_entrada(
            mult_rvol=mult_rvol_i,
            mult_ext=mult_ext_i,
            mult_espacio=mult_esp_i,
        )
        st_val = round(
            float(
                np.clip(
                    sb * mult_mtf * mult_macro * factor_est_i * factor_ent_i,
                    -10.0,
                    10.0,
                )
            ),
            2,
        )
        score_total[i] = st_val

        ac_l, ac_s = True, True
        if advisor.exigir_alineacion_mtf and total_m > 0:
            cl = sum(1 for d in dirs if d == 1)
            cs = sum(1 for d in dirs if d == -1)
            if advisor.consenso_mtf_estricto:
                ac_l = (cl == total_m) and (cs == 0)
                ac_s = (cs == total_m) and (cl == 0)
            else:
                peso_l = sum(
                    w for d, w in zip(dirs, pesos_mtf_activos) if d == 1
                )
                peso_s = sum(
                    w for d, w in zip(dirs, pesos_mtf_activos) if d == -1
                )
                ac_l = (
                    (peso_l > peso_mtf_total * 0.5)
                    and (peso_l > peso_s)
                    and (cl > cs)
                )
                ac_s = (
                    (peso_s > peso_mtf_total * 0.5)
                    and (peso_s > peso_l)
                    and (cs > cl)
                )

        if advisor.filtros_combustible_activos:
            rvol_insuf = float(rvol_vela[i]) < advisor.rvol_min_senal
            orb_est = (
                (not es_swing)
                and bool(has_orb_arr[i])
                and (float(orb_rango_arr[i]) < advisor.rango_orb_min_pct)
            )
            falta_comb = rvol_insuf or orb_est
        else:
            falta_comb = False

        bloq_macro = contexto_macro_on and (
            (
                advisor.pausa_inmediata_noticia
                and advisor._pausa_activa_para_ticker(ticker)
            )
            or (
                advisor.bloquear_evento_macro
                and (en_ventana_macro or advisor.modo_macro == "EVENTO_PROXIMO")
            )
        )

        bloq_1d_l, bloq_1d_s = False, False
        if busq_1d_on:
            d1 = int(dir_1d_arr[i])
            if modo_1d == "Solo compras":
                bloq_1d_s = True
                if d1 != 1:
                    bloq_1d_l = True
            elif modo_1d == "Solo ventas":
                bloq_1d_l = True
                if d1 != -1:
                    bloq_1d_s = True
            elif modo_1d == "A favor de 1D":
                if d1 == 1:
                    bloq_1d_s = True
                elif d1 == -1:
                    bloq_1d_l = True
                else:
                    bloq_1d_l = True
                    bloq_1d_s = True

        ext_l, ext_s = False, False
        if anti_chasing_on:
            ea = float(ext_atr[i])
            es_sig = float(ext_sigma[i])
            vstd = float(vwap_std[i])
            ext_l = (ea > max_ext_atr) or (vstd > 0.0 and es_sig > 2.2 and ea > 1.5)
            ext_s = (ea < -max_ext_atr) or (vstd > 0.0 and es_sig < -2.2 and ea < -1.5)

        chop_l = filtro_chop_on and bool(es_lateral_arr[i]) and (int(e4[i]) != 1)
        chop_s = filtro_chop_on and bool(es_lateral_arr[i]) and (int(e4[i]) != -1)

        vela_bloq_l = exigir_calidad_vela and (
            (float(mecha_sup_pct[i]) * 100.0 > 55.0)
            or (float(pos_cierre[i]) * 100.0 < 35.0)
        )
        vela_bloq_s = exigir_calidad_vela and (
            (float(mecha_inf_pct[i]) * 100.0 > 55.0)
            or (float(pos_cierre[i]) * 100.0 > 65.0)
        )

        raw_buy_ok[i] = (
            (st_val >= advisor.umbral_veredicto)
            and ac_l
            and (not falta_comb)
            and (not bloq_macro)
            and (not bloq_1d_l)
            and (not ext_l)
            and (not chop_l)
            and (not vela_bloq_l)
        )
        raw_sell_ok[i] = (
            (st_val <= -advisor.umbral_veredicto)
            and ac_s
            and (not falta_comb)
            and (not bloq_macro)
            and (not bloq_1d_s)
            and (not ext_s)
            and (not chop_s)
            and (not vela_bloq_s)
        )

    return {
        "n": n,
        "marco": marco,
        "es_swing": es_swing,
        "close": close,
        "open": open_,
        "high": high,
        "low": low,
        "vwap": vwap,
        "ema9": ema9,
        "ema21": ema21,
        "atr": atr,
        "st_dir": st_dir,
        "rsi": rsi,
        "adx": adx,
        "pdi": pdi,
        "mdi": mdi,
        "cmf": cmf,
        "sqz": sqz,
        "score_total": score_total,
        "raw_buy_ok": raw_buy_ok,
        "raw_sell_ok": raw_sell_ok,
        "fast_dir": fast_dir,
        "fechas": fechas_m.to_numpy(),
        "absorcion_l": absorcion_l,
        "absorcion_s": absorcion_s,
        "pausa_sana_l": pausa_sana_l,
        "pausa_sana_s": pausa_sana_s,
    }


def _componente_vela_opuesta(series: dict, k: int, direccion: int) -> float:
    """0.60 si la vela `k` va en contra de `direccion` con cuerpo >= 80% de la media de las 3 velas
    a favor más grandes de las 20 anteriores; 1.0 si llega al 120%; 0.0 en otro caso."""
    if series.get("marco") not in VELA_OPUESTA_MARCOS or series.get("open") is None:
        return 0.0
    if k < VELA_OPUESTA_VENTANA:
        return 0.0
    cuerpo = series["close"] - series["open"]
    previas = direccion * cuerpo[k - VELA_OPUESTA_VENTANA : k]
    a_favor = np.sort(previas[previas > 0])[::-1]
    if len(a_favor) < VELA_OPUESTA_TOP:
        return 0.0
    referencia = float(a_favor[:VELA_OPUESTA_TOP].mean())
    if not np.isfinite(referencia) or referencia <= 0.0:
        return 0.0
    ratio = float(-direccion * cuerpo[k]) / referencia
    if ratio >= VELA_OPUESTA_RATIO_FUERTE:
        return 1.0
    if ratio >= VELA_OPUESTA_RATIO_MIN:
        return 0.60
    return 0.0


def _series_estructura_rota(series: dict) -> tuple[np.ndarray, ...] | None:
    """Por vela: (rotura_alcista, rotura_bajista, rota_alcista, rota_bajista).

    rotura_*: el cierre cruza en esa vela el último pivote a favor de la tendencia (mínimo más alto en
    alcista / máximo más bajo en bajista). rota_*: el cierre sigue al otro lado de ese nivel.
    Solo usa pivotes ya confirmados (ESTRUCTURA_PIVOTE velas a cada lado) y de la misma sesión."""
    if series.get("marco") not in ESTRUCTURA_MARCOS:
        return None
    if "_estructura" in series:
        return series["_estructura"]
    h, l, c, f = series["high"], series["low"], series["close"], series["fechas"]
    n = len(c)
    pv = ESTRUCTURA_PIVOTE
    piv_h = np.zeros(n, dtype=bool)
    piv_l = np.zeros(n, dtype=bool)
    for j in range(pv, n - pv):
        if f[j - pv] != f[j] or f[j + pv] != f[j]:
            continue
        if h[j] == h[j - pv : j + pv + 1].max() and h[j] > h[j - pv : j].max():
            piv_h[j] = True
        if l[j] == l[j - pv : j + pv + 1].min() and l[j] < l[j - pv : j].min():
            piv_l[j] = True
    rotura_l = np.zeros(n, dtype=bool)
    rotura_s = np.zeros(n, dtype=bool)
    rota_l = np.zeros(n, dtype=bool)
    rota_s = np.zeros(n, dtype=bool)
    minimos: list[float] = []
    maximos: list[float] = []
    for k in range(n):
        if k > 0 and f[k] != f[k - 1]:
            minimos, maximos = [], []
        j = k - pv - 1  # pivote que queda confirmado al llegar a la vela k
        if j >= 0 and f[j] == f[k]:
            if piv_l[j]:
                minimos.append(float(l[j]))
            if piv_h[j]:
                maximos.append(float(h[j]))
        if len(minimos) >= 2 and minimos[-1] > minimos[-2]:
            nivel = minimos[-1]
            rota_l[k] = c[k] < nivel
            rotura_l[k] = bool(rota_l[k] and k > 0 and c[k - 1] >= nivel)
        if len(maximos) >= 2 and maximos[-1] < maximos[-2]:
            nivel = maximos[-1]
            rota_s[k] = c[k] > nivel
            rotura_s[k] = bool(rota_s[k] and k > 0 and c[k - 1] <= nivel)
    series["_estructura"] = (rotura_l, rotura_s, rota_l, rota_s)
    return series["_estructura"]


def estructura_rota_en_vela(series: dict, k: int, direccion: int) -> bool:
    """True si en la vela `k` la estructura de la tendencia `direccion` está rota (o se rompió hace
    como mucho ESTRUCTURA_VELAS_RECIENTE velas)."""
    if direccion not in (1, -1) or k < 0:
        return False
    est = _series_estructura_rota(series)
    if est is None or k >= len(est[0]):
        return False
    rotura, rota = (est[0], est[2]) if direccion == 1 else (est[1], est[3])
    return bool(rota[k] or rotura[max(0, k - ESTRUCTURA_VELAS_RECIENTE) : k + 1].any())


def calcular_metricas_desaceleracion_vela(
    series: dict, k: int, direccion: int
) -> dict:
    """
    Calcula el score ponderado de desaceleración [0.0, 1.0] en la vela `k` para la
    dirección `direccion` (+1 compra, -1 venta), combinando 6 componentes ortogonales
    inmunes al volumen parcial de una vela abierta.
    """
    if k < 6 or direccion not in (1, -1):
        return {
            "score": 0.0,
            "senales_activas": 0,
            "motivos": [],
            "carril_sano": False,
            "componentes": {},
        }

    d = int(direccion)
    atr_k = float(series["atr"][k])

    # 1. Pérdida de impulso en Squeeze_Mom desde pico reciente (peso 0.25)
    sqz_w = d * series["sqz"][k - 5 : k + 1]
    sqz_pk = float(np.max(sqz_w[:-1]))
    c_sqz = 0.0
    if sqz_w[-1] <= 0.0:
        c_sqz = 1.0
    elif sqz_pk > 0.0:
        drop_sqz = (sqz_pk - sqz_w[-1]) / sqz_pk
        fall2_sqz = (sqz_w[-1] < sqz_w[-2]) and (sqz_w[-2] < sqz_w[-3])
        if fall2_sqz and drop_sqz >= 0.25:
            c_sqz = float(np.clip(0.60 + (drop_sqz - 0.25) / 0.30 * 0.40, 0.60, 1.0))
        elif (sqz_w[-1] < sqz_w[-2]) and drop_sqz >= 0.45:
            c_sqz = 0.60

    # 2. Velocidad de EMA_9 (2da derivada), ruptura de EMA_9 y compresión EMA_9-EMA_21 (peso 0.27)
    e9_w = series["ema9"][k - 5 : k + 1]
    vel_e9 = d * np.diff(e9_w) / series["atr"][k - 4 : k + 1]
    vel_pk = float(np.max(vel_e9[:-1]))
    vel_fading = (vel_e9[-1] <= 0.0) or (
        vel_pk > 0.08 and vel_e9[-1] < vel_pk * 0.35 and vel_e9[-1] < vel_e9[-2]
    )
    dist_e9 = d * (series["close"][k] - series["ema9"][k]) / atr_k
    lost_e9 = dist_e9 < -0.10
    deep_e9 = dist_e9 < -0.45

    sp = (
        d
        * (series["ema9"][k - 5 : k + 1] - series["ema21"][k - 5 : k + 1])
        / series["atr"][k - 5 : k + 1]
    )
    sp_pk = float(np.max(sp[:-1]))
    sp_drop = ((sp_pk - sp[-1]) / sp_pk) if sp_pk > 0.08 else 0.0
    sp_comp2 = (sp[-1] < sp[-2]) and (sp[-2] < sp[-3]) and (sp_drop >= 0.15)

    c_ema = 0.0
    if deep_e9 or (lost_e9 and (sp_comp2 or vel_fading)):
        c_ema = 1.0
    elif lost_e9 or (sp_comp2 and vel_fading):
        c_ema = 0.70
    elif sp_comp2 and sp_drop >= 0.25:
        c_ema = 0.55

    # 3. Estancamiento de precio / retroceso normalizado por ATR + divergencia (peso 0.16)
    if d == 1:
        ext_arr = series["high"][k - 5 : k + 1]
        pk_idx = int(np.argmax(ext_arr))
        ret_atr = (float(np.max(ext_arr)) - series["close"][k]) / atr_k
    else:
        ext_arr = series["low"][k - 5 : k + 1]
        pk_idx = int(np.argmin(ext_arr))
        ret_atr = (series["close"][k] - float(np.min(ext_arr))) / atr_k
    bsp = 5 - pk_idx

    rsi_w = d * (series["rsi"][k - 5 : k + 1] - 50.0)
    rsi_pk_idx = int(np.argmax(rsi_w[:-1]))
    has_div = (
        bsp <= 2
        and rsi_pk_idx < pk_idx
        and (rsi_w[rsi_pk_idx] - rsi_w[-1]) >= 4.0
        and sqz_pk > 0.0
        and sqz_w[-1] < sqz_pk * 0.80
    )
    c_price = 0.0
    if (bsp >= 2 and ret_atr >= 1.25) or (has_div and ret_atr >= 0.70):
        c_price = 1.0
    elif bsp >= 3 and ret_atr >= 0.85:
        c_price = 0.60

    # 4. Giro de ADX y cierre de brecha Plus_DI / Minus_DI (peso 0.12)
    adx_w = series["adx"][k - 5 : k + 1]
    adx_pk = float(np.max(adx_w[:-1]))
    di_w = d * (series["pdi"][k - 5 : k + 1] - series["mdi"][k - 5 : k + 1])
    di_pk = float(np.max(di_w[:-1]))
    adx_roll = (
        adx_pk >= 22.0
        and adx_w[-1] < adx_w[-2]
        and adx_w[-2] <= adx_w[-3]
        and (adx_pk - adx_w[-1]) >= 1.0
    )
    di_drop = ((di_pk - di_w[-1]) / di_pk) if di_pk >= 10.0 else 0.0
    di_close = (di_w[-1] < di_w[-2]) and (di_w[-2] <= di_w[-3]) and (di_drop >= 0.22)
    c_adx = 1.0 if (adx_roll and di_close) else (0.65 if (adx_roll or di_close) else 0.0)

    # 5. Enfriamiento de RSI y drenaje de flujo CMF (peso 0.10)
    rsi_pk = float(np.max(rsi_w[:-1]))
    rsi_cool = (
        rsi_w[-1] < rsi_w[-2]
        and rsi_w[-2] < rsi_w[-3]
        and (rsi_pk - rsi_w[-1]) >= 5.0
    )
    cmf_w = d * series["cmf"][k - 5 : k + 1]
    cmf_pk = float(np.max(cmf_w[:-1]))
    cmf_drain = (
        cmf_w[-1] < cmf_w[-2]
        and cmf_w[-2] < cmf_w[-3]
        and (
            cmf_w[-1] <= 0.0
            or (cmf_pk > 0.05 and (cmf_pk - cmf_w[-1]) / cmf_pk >= 0.25)
        )
    )
    c_osc = 1.0 if (rsi_cool and cmf_drain) else (0.55 if (rsi_cool or cmf_drain) else 0.0)

    # 6. Pérdida temprana en el marco temporal más rápido (peso 0.10 si existe)
    ws = [0.25, 0.27, 0.16, 0.12, 0.10]
    cs = [c_sqz, c_ema, c_price, c_adx, c_osc]
    names = ["SQZ↓", "EMA9↓", "Precio↓", "ADX↓", "RSI/CMF↓"]

    if series.get("fast_dir") is not None:
        fd = int(series["fast_dir"][k])
        c_mtf = 1.0 if fd == -d else (0.55 if fd == 0 else 0.0)
        ws.append(0.10)
        cs.append(c_mtf)
        names.append("MTF↓")
    else:
        tw = sum(ws)
        ws = [w / tw for w in ws]

    score = sum(w * c for w, c in zip(ws, cs))
    # 7. Absorción por volumen: suma al score sin diluir los demás componentes
    nivel_abs = _nivel_absorcion(series, k, d)
    if nivel_abs > 0:
        c_abs = 1.0 if nivel_abs >= NIVEL_ABSORCION_FUERTE else 0.60
        score += ABSORCION_PESO * c_abs
        cs.append(c_abs)
        names.append("Absorción")
    # 8. Vela opuesta grande (solo 5m): suma al score sin diluir los demás componentes
    c_op = _componente_vela_opuesta(series, k, d)
    if c_op > 0:
        score += VELA_OPUESTA_PESO * c_op
        cs.append(c_op)
        names.append("Vela opuesta")
    score = float(np.clip(score, 0.0, 1.0))
    motivos = [nm for nm, c in zip(names, cs) if c >= 0.50]

    # Protección contra pausas sanas (bull/bear flags): precio aún firme tras EMA_9 ascendente y SQZ a favor
    carril_sano = bool((dist_e9 > 0.15) and (vel_e9[-1] > 0.05) and (sqz_w[-1] > 0.0))

    return {
        "score": score,
        "senales_activas": len(motivos),
        "motivos": motivos,
        "carril_sano": carril_sano,
        "componentes": {nm: round(float(c), 2) for nm, c in zip(names, cs)},
    }


def _partes_quiebre_estructural(
    series: dict, k: int, direccion: int, piso_salida: float
) -> tuple[bool, bool]:
    """Devuelve (quiebre_tecnico, quiebre_vwap).

    quiebre_tecnico: SuperTrend en contra o EMA9 cruzada contra EMA21 (puede exigir confirmación).
    quiebre_vwap: precio 0.25 ATR al otro lado del VWAP con Confluencia agotada (siempre inmediato)."""
    d = int(direccion)
    st_broken = int(series["st_dir"][k]) == -d
    ema_cross = (d * (float(series["ema9"][k]) - float(series["ema21"][k]))) < 0.0
    score_dir = d * float(series["score_total"][k])
    vwap_broken = (
        d * (float(series["close"][k]) - float(series["vwap"][k]))
    ) < (-0.25 * float(series["atr"][k]))
    return bool(st_broken or ema_cross), bool(vwap_broken and score_dir <= float(piso_salida))


def _es_quiebre_estructural(
    series: dict, k: int, direccion: int, piso_salida: float
) -> bool:
    """Detecta si la tendencia se rompió estructuralmente (salto directo a NEUTRAL)."""
    tecnico, vwap = _partes_quiebre_estructural(series, k, direccion, piso_salida)
    return bool(tecnico or vwap)


def estado_senal_simple(
    series: dict,
    ultimo_buy_ok: bool,
    ultimo_sell_ok: bool,
    velas_entrada: int,
    velas_salida: int,
    reset_por_sesion: bool,
    umbral_mantener: float | None = None,
    ultimo_score: float | None = None,
    devolver_historial: bool = False,
):
    """Dirección vigente (1 compra, -1 venta, 0 neutral) sin la máquina de DESACELERANDO.

    Entra cuando la señal se cumple `velas_entrada` velas cerradas seguidas y se mantiene hasta que
    falla `velas_salida` velas seguidas o aparece la señal contraria. Con `umbral_mantener`
    (histéresis), la señal se sostiene mientras la Confluencia a favor sea >= ese nivel, aunque la
    vela ya no cumpla la señal de entrada. Con 1, 1 y sin histéresis equivale a evaluar solo la
    última vela (comportamiento de siempre)."""
    buy = [bool(v) for v in series.get("raw_buy_ok", [])]
    sell = [bool(v) for v in series.get("raw_sell_ok", [])]
    n = min(len(buy), len(sell))
    if n == 0:
        est0 = 1 if ultimo_buy_ok else (-1 if ultimo_sell_ok else 0)
        return [est0] if devolver_historial else est0
    buy, sell = buy[:n], sell[:n]
    buy[-1], sell[-1] = bool(ultimo_buy_ok), bool(ultimo_sell_ok)
    scores = None
    if umbral_mantener is not None:
        scores = [float(v) for v in list(series.get("score_total", []))[:n]]
        if len(scores) < n:
            scores = None
        elif ultimo_score is not None:
            scores[-1] = float(ultimo_score)
    fechas = series.get("fechas")
    historial: list[int] = []
    estado, fallos, racha_b, racha_s = 0, 0, 0, 0
    for i in range(n):
        if reset_por_sesion and fechas is not None and i > 0 and fechas[i] != fechas[i - 1]:
            estado, fallos, racha_b, racha_s = 0, 0, 0, 0
        racha_b = racha_b + 1 if buy[i] else 0
        racha_s = racha_s + 1 if sell[i] else 0
        if estado == 0:
            if racha_b >= velas_entrada:
                estado = 1
            elif racha_s >= velas_entrada:
                estado = -1
            fallos = 0
            historial.append(estado)
            continue
        racha_opp = racha_s if estado == 1 else racha_b
        sigue = buy[i] if estado == 1 else sell[i]
        if scores is not None:
            sc = scores[i]
            sigue = bool(sigue or (np.isfinite(sc) and estado * sc >= float(umbral_mantener) - 1e-9))
        if racha_opp >= velas_entrada:
            estado, fallos = -estado, 0
        elif racha_opp > 0:
            # Señal contraria aún sin confirmar: se sale de la dirección actual y espera.
            estado, fallos = 0, 0
        elif sigue:
            fallos = 0
        else:
            fallos += 1
            if fallos >= velas_salida:
                estado, fallos = 0, 0
        historial.append(estado)
    return historial if devolver_historial else estado


def _velas_confirmacion(activa, velas) -> int:
    """Velas seguidas exigidas: 1 (sin confirmación) o de 2 a 5."""
    if not bool(activa):
        return 1
    try:
        return int(np.clip(int(velas), 2, 5))
    except (TypeError, ValueError):
        return 2


def evaluar_maquina_estados_tendencia(
    advisor,
    ticker: str,
    marco: str,
    df_m: pd.DataFrame,
    dfs_prep: dict[str, pd.DataFrame | None],
    df_spy: pd.DataFrame | None,
    es_swing: bool,
    ultimo_score_total: float,
    ultimo_buy_ok: bool,
    ultimo_sell_ok: bool,
    sensibilidad: str = "Balanceada",
    max_velas: int = 90,
    salida_personalizada_activa: bool | None = None,
    salida_por_confluencia: bool | None = None,
    umbral_confluencia_salida: float | None = None,
    salida_por_impulso: bool | None = None,
    umbral_impulso_salida: float | None = None,
    desac_al_bajar_umbral: bool | None = None,
    umbral_confluencia_bajar: float | None = None,
) -> dict:
    """
    Evalúa la máquina de estados determinista sobre el histórico reciente de `df_m`:
      NEUTRAL -> COMPRA -> COMPRA DESACELERANDO -> NEUTRAL
      NEUTRAL -> VENTA  -> VENTA DESACELERANDO  -> NEUTRAL
    Admite re-aceleración (DESACELERANDO -> COMPRA/VENTA), quiebre/reversión brusca
    directa (COMPRA/VENTA -> NEUTRAL o señal opuesta) y cierre automático opcional
    de DESACELERANDO por nivel de Confluencia y/o % de frenado de Impulso (lógica O).
    Invariante estricto: nunca se entra a DESACELERANDO desde NEUTRAL.
    """
    sens_norm = normalizar_sensibilidad_desaceleracion(sensibilidad)
    cfg_p = PRESETS_DESACELERACION[sens_norm]

    bajar_umbral_on = (
        bool(getattr(advisor, "desac_al_bajar_umbral", False))
        if desac_al_bajar_umbral is None
        else bool(desac_al_bajar_umbral)
    )
    umb_bajar = float(
        np.clip(
            float(
                getattr(advisor, "desac_umbral_bajar", getattr(advisor, "umbral_veredicto", 7.0))
                if umbral_confluencia_bajar is None
                else umbral_confluencia_bajar
            ),
            2.0,
            9.5,
        )
    )

    sal_pers_on = (
        bool(getattr(advisor, "desac_salida_personalizada_activa", False))
        if salida_personalizada_activa is None
        else bool(salida_personalizada_activa)
    )
    sal_conf_on = (
        bool(getattr(advisor, "desac_salida_por_confluencia", True))
        if salida_por_confluencia is None
        else bool(salida_por_confluencia)
    )
    sal_conf_umbral = float(
        np.clip(
            float(
                getattr(advisor, "desac_umbral_confluencia_salida", 2.0)
                if umbral_confluencia_salida is None
                else umbral_confluencia_salida
            ),
            0.0,
            10.0,
        )
    )
    sal_imp_on = (
        bool(getattr(advisor, "desac_salida_por_impulso", True))
        if salida_por_impulso is None
        else bool(salida_por_impulso)
    )
    sal_imp_umbral = float(
        np.clip(
            float(
                getattr(advisor, "desac_umbral_impulso_salida", 20.0)
                if umbral_impulso_salida is None
                else umbral_impulso_salida
            ),
            0.0,
            100.0,
        )
    )

    def _cumple_cierre_desacelerando(sc_dir: float, sc_decel: float) -> bool:
        if not sal_pers_on or (not sal_conf_on and not sal_imp_on):
            return False
        por_conf = sal_conf_on and (sc_dir <= sal_conf_umbral + 1e-9)
        decel_pct_i = round(float(sc_decel) * 100.0, 0)
        impulso_pct_i = max(0.0, min(100.0, 100.0 - decel_pct_i))
        por_imp = sal_imp_on and (impulso_pct_i <= sal_imp_umbral + 1e-9)
        return bool(por_conf or por_imp)

    series = _construir_series_historicas(
        advisor=advisor,
        ticker=ticker,
        marco=marco,
        df_m=df_m,
        dfs_prep=dfs_prep,
        df_spy=df_spy,
        es_swing=es_swing,
        max_velas=max_velas,
    )
    n = series["n"]
    if n == 0:
        return {
            "estado_actual": ESTADO_NEUTRAL,
            "estado_previo": ESTADO_NEUTRAL,
            "desaceleracion_pct": 0.0,
            "impulso_pct": 100.0,
            "senales_desaceleracion": 0,
            "motivos_desaceleracion": "",
            "estado_impulso": "-",
            "quiebre_brusco": False,
            "quiebres_recientes": [],
            "desac_recientes": [],
            "serie_confluencia": [],
            "historial_estados": [],
        }

    # Sincronizar última vela con el cálculo exacto de _evaluar_fila_ticker
    series["score_total"][-1] = float(ultimo_score_total)
    series["raw_buy_ok"][-1] = bool(ultimo_buy_ok)
    series["raw_sell_ok"][-1] = bool(ultimo_sell_ok)

    reset_por_sesion = marco in MARCOS_REINICIO_SESION

    # Confirmación por velas (opcional). Con 1 vela el comportamiento es el de siempre.
    n_conf_entrada = _velas_confirmacion(
        getattr(advisor, "confirmacion_entrada_activa", False),
        getattr(advisor, "confirmacion_entrada_velas", 2),
    )
    n_conf_quiebre = _velas_confirmacion(
        getattr(advisor, "confirmacion_quiebre_activa", False),
        getattr(advisor, "confirmacion_quiebre_velas", 2),
    )
    # Velas cerradas seguidas con señal de compra / venta (se reinicia al cambiar de sesión).
    racha_buy = [0] * n
    racha_sell = [0] * n
    for i in range(n):
        corte = i == 0 or (
            reset_por_sesion and series["fechas"][i] != series["fechas"][i - 1]
        )
        prev_b = 0 if corte else racha_buy[i - 1]
        prev_s = 0 if corte else racha_sell[i - 1]
        racha_buy[i] = prev_b + 1 if bool(series["raw_buy_ok"][i]) else 0
        racha_sell[i] = prev_s + 1 if bool(series["raw_sell_ok"][i]) else 0

    estados: list[str] = [ESTADO_NEUTRAL] * n
    estado = ESTADO_NEUTRAL
    vela_entrada = -1
    velas_quiebre = 0
    velas_bajo_umbral = 0
    velas_confluencia_debil = 0
    umbral_debil = min(
        float(cfg_p["umbral_confluencia_debil"]),
        max(float(cfg_p["piso_salida"]) + 0.5, float(advisor.umbral_veredicto) * 0.55),
    )
    ultima_metrica = {
        "score": 0.0,
        "senales_activas": 0,
        "motivos": [],
        "carril_sano": False,
        "componentes": {},
    }

    for i in range(n):
        if (
            reset_por_sesion
            and i > 0
            and series["fechas"][i] != series["fechas"][i - 1]
        ):
            estado = ESTADO_NEUTRAL
            vela_entrada = -1
            velas_bajo_umbral = 0
            velas_confluencia_debil = 0
            velas_quiebre = 0

        buy_ok = bool(series["raw_buy_ok"][i])
        sell_ok = bool(series["raw_sell_ok"][i])
        cerro_auto_vela = False

        if estado == ESTADO_NEUTRAL:
            velas_bajo_umbral = 0
            velas_confluencia_debil = 0
            velas_quiebre = 0
            if buy_ok and racha_buy[i] >= n_conf_entrada:
                estado = ESTADO_COMPRA
                vela_entrada = i
                ultima_metrica = calcular_metricas_desaceleracion_vela(series, i, 1)
            elif sell_ok and racha_sell[i] >= n_conf_entrada:
                estado = ESTADO_VENTA
                vela_entrada = i
                ultima_metrica = calcular_metricas_desaceleracion_vela(series, i, -1)
            else:
                dir_ref = (
                    1
                    if series["score_total"][i] > 0
                    else (-1 if series["score_total"][i] < 0 else 0)
                )
                if i == n - 1 and dir_ref != 0:
                    ultima_metrica = calcular_metricas_desaceleracion_vela(
                        series, i, dir_ref
                    )
                else:
                    ultima_metrica = {
                        "score": 0.0,
                        "senales_activas": 0,
                        "motivos": [],
                        "carril_sano": False,
                        "componentes": {},
                    }
        else:
            d = 1 if estado in (ESTADO_COMPRA, ESTADO_COMPRA_DESAC) else -1
            opp_ok = sell_ok if d == 1 else buy_ok
            same_ok = buy_ok if d == 1 else sell_ok
            score_dir = d * float(series["score_total"][i])
            ultima_metrica = calcular_metricas_desaceleracion_vela(series, i, d)

            racha_opp = racha_sell[i] if d == 1 else racha_buy[i]
            quiebre_tecnico, quiebre_vwap = _partes_quiebre_estructural(
                series, i, d, cfg_p["piso_salida"]
            )
            velas_quiebre = velas_quiebre + 1 if quiebre_tecnico else 0

            if opp_ok and racha_opp >= n_conf_entrada:
                estado = ESTADO_VENTA if d == 1 else ESTADO_COMPRA
                vela_entrada = i
                velas_bajo_umbral = 0
                velas_confluencia_debil = 0
                velas_quiebre = 0
                ultima_metrica = calcular_metricas_desaceleracion_vela(series, i, -d)
            elif (
                opp_ok
                or quiebre_vwap
                or (quiebre_tecnico and velas_quiebre >= n_conf_quiebre)
            ):
                # Señal contraria aún sin confirmar: se sale de la dirección actual y espera.
                estado = ESTADO_NEUTRAL
                vela_entrada = -1
                velas_bajo_umbral = 0
                velas_confluencia_debil = 0
                velas_quiebre = 0
            else:
                sc = float(ultima_metrica["score"])
                cnt = int(ultima_metrica["senales_activas"])
                umbral_eff = cfg_p["umbral_decel"] + (
                    cfg_p["bull_flag_boost"] if ultima_metrica["carril_sano"] else 0.0
                )
                suficientes_velas = (i - vela_entrada) >= cfg_p["min_velas_en_tendencia"]
                is_decel_mom = (
                    suficientes_velas
                    and (sc >= umbral_eff)
                    and (cnt >= cfg_p["min_senales"])
                )
                if (
                    is_decel_mom
                    and cfg_p["confirm_2bar"]
                    and sc < cfg_p["umbral_extremo_inmediato"]
                ):
                    m_prev = calcular_metricas_desaceleracion_vela(series, i - 1, d)
                    is_decel_mom = (
                        float(m_prev["score"]) >= cfg_p["umbral_decel"] * 0.65
                        and int(m_prev["senales_activas"]) >= max(1, cfg_p["min_senales"] - 1)
                    )

                if same_ok:
                    velas_bajo_umbral = 0
                else:
                    velas_bajo_umbral += 1

                if score_dir < umbral_debil:
                    velas_confluencia_debil += 1
                else:
                    velas_confluencia_debil = 0

                # Debilitamiento sostenido de confluencia: 3+ velas seguidas con score < umbral_debil
                # (evita mantener COMPRA/VENTA indefinidamente con confluencia agotada sin falsos positivos en 1-2 velas).
                perdida_confluencia = (
                    suficientes_velas
                    and (velas_confluencia_debil >= 3)
                    and (not ultima_metrica["carril_sano"])
                )
                bajo_umbral_veredicto = bool(
                    bajar_umbral_on
                    and (score_dir < umb_bajar - 1e-9)
                )
                absorcion_fuerte = (
                    _nivel_absorcion(series, i, d) >= NIVEL_ABSORCION_FUERTE
                )
                is_decel = (
                    is_decel_mom
                    or perdida_confluencia
                    or bajo_umbral_veredicto
                    or absorcion_fuerte
                )
                # Pausa sana (retroceso con volumen bajo y los 4 indicadores a favor): no frenar por
                # momentum ni por confluencia débil. Las reglas explícitas del usuario (bajar del umbral)
                # y la absorción fuerte siguen mandando.
                if is_decel and _es_pausa_sana(series, i, d):
                    is_decel = (
                        bajo_umbral_veredicto and not PAUSA_SANA_BLOQUEA_UMBRAL
                    ) or absorcion_fuerte

                sqz_acelera = (
                    i > 0
                    and (d * float(series["sqz"][i]) > d * float(series["sqz"][i - 1]))
                    and (d * float(series["sqz"][i]) > 0.0)
                )
                sobre_ema9 = (
                    d * (float(series["close"][i]) - float(series["ema9"][i]))
                ) > 0.0
                if bajar_umbral_on:
                    is_reaccel = (
                        same_ok
                        and (not is_decel_mom)
                        and (score_dir >= umb_bajar - 1e-9)
                    )
                else:
                    is_reaccel = (
                        same_ok
                        and (sc < cfg_p["umbral_decel"] * 0.55)
                        and sobre_ema9
                        and sqz_acelera
                    )

                if absorcion_fuerte:
                    is_reaccel = False

                if estado in (ESTADO_COMPRA, ESTADO_VENTA):
                    if is_decel:
                        estado = ESTADO_COMPRA_DESAC if d == 1 else ESTADO_VENTA_DESAC
                        velas_bajo_umbral = 0
                        velas_confluencia_debil = 0
                else:
                    if is_reaccel:
                        estado = ESTADO_COMPRA if d == 1 else ESTADO_VENTA
                        velas_bajo_umbral = 0
                        velas_confluencia_debil = 0

                if estado in (ESTADO_COMPRA_DESAC, ESTADO_VENTA_DESAC):
                    cerro_auto_vela = _cumple_cierre_desacelerando(score_dir, sc)

        estados[i] = ESTADO_NEUTRAL if cerro_auto_vela else estado

    estado_actual = estados[-1]
    estado_previo = estados[-2] if n >= 2 else ESTADO_NEUTRAL

    # Quiebres bruscos (COMPRA/VENTA -> NEUTRAL directo) en las últimas QUIEBRES_VENTANA_VELAS velas,
    # con su hora. El reinicio por cambio de sesión no cuenta como quiebre.
    quiebres_recientes: list[dict] = []
    idx_m = df_m.index[-n:] if len(df_m) >= n else None
    for k in range(max(1, n - QUIEBRES_VENTANA_VELAS), n):
        if not (
            estados[k - 1] in (ESTADO_COMPRA, ESTADO_VENTA)
            and estados[k] == ESTADO_NEUTRAL
        ):
            continue
        if reset_por_sesion and series["fechas"][k] != series["fechas"][k - 1]:
            continue
        ts_k = idx_m[k] if idx_m is not None else None
        quiebres_recientes.append(
            {
                "hora": ts_k,
                "desde": estados[k - 1],
                "velas_atras": int(n - 1 - k),
            }
        )
    # Tramos de COMPRA/VENTA DESACELERANDO que empezaron en las últimas QUIEBRES_VENTANA_VELAS velas
    # (aviso en la pestaña 4): inicio, última vela del tramo, si sigue activo y precio al empezar.
    desac_recientes: list[dict] = []

    def _estructura_en_tramo(ini: int, fin: int, est_k: str) -> bool:
        d_t = 1 if est_k == ESTADO_COMPRA_DESAC else -1
        return any(estructura_rota_en_vela(series, j, d_t) for j in range(ini, fin + 1))

    cierres_m = df_m["Close"].to_numpy(dtype=float)[-n:] if "Close" in df_m.columns else None
    k = max(1, n - QUIEBRES_VENTANA_VELAS)
    while k < n:
        est_k = estados[k]
        if est_k in (ESTADO_COMPRA_DESAC, ESTADO_VENTA_DESAC) and estados[k - 1] != est_k:
            fin = k
            while fin + 1 < n and estados[fin + 1] == est_k:
                fin += 1
            ult = desac_recientes[-1] if desac_recientes else None
            if (
                ult is not None
                and ult["estado"] == est_k
                and k - ult["_k_fin"] <= DESAC_VELAS_CONTINUIDAD + 1
                and not (reset_por_sesion and series["fechas"][k] != series["fechas"][ult["_k_fin"]])
            ):
                # Vuelve a desacelerar al poco de salir (≤ 3 velas, misma sesión): es el mismo aviso.
                ult["_k_fin"] = fin
                if idx_m is not None:
                    ult["fin"] = idx_m[fin]
                ult["activa"] = fin == n - 1
                ult["estructura"] = bool(ult.get("estructura")) or _estructura_en_tramo(k, fin, est_k)
            elif idx_m is not None:
                desac_recientes.append(
                    {
                        "inicio": idx_m[k],
                        "fin": idx_m[fin],
                        "estado": est_k,
                        "activa": fin == n - 1,
                        "precio": float(cierres_m[k]) if cierres_m is not None else None,
                        "estructura": _estructura_en_tramo(k, fin, est_k),
                        "_k_fin": fin,
                    }
                )
            k = fin + 1
            continue
        k += 1
    for e in desac_recientes:
        e.pop("_k_fin", None)

    quiebre_brusco = bool(
        estado_previo in (ESTADO_COMPRA, ESTADO_VENTA)
        and estado_actual == ESTADO_NEUTRAL
    )

    decel_pct = round(float(ultima_metrica["score"]) * 100.0, 0)
    impulso_pct = max(0.0, min(100.0, 100.0 - decel_pct))
    motivos_lista = list(ultima_metrica["motivos"])
    if estado_actual in (ESTADO_COMPRA_DESAC, ESTADO_VENTA_DESAC):
        d_fin = 1 if estado_actual == ESTADO_COMPRA_DESAC else -1
        score_dir_fin = d_fin * float(series["score_total"][-1])
        if bajar_umbral_on and (score_dir_fin < umb_bajar - 1e-9):
            motivos_lista.insert(
                0,
                f"Confluencia {score_dir_fin:.2f} < {umb_bajar:g}",
            )
        elif not motivos_lista:
            motivos_lista = ["Score↓"]
        if estructura_rota_en_vela(series, n - 1, d_fin):
            motivos_lista.append("Estructura rota")
    motivos_txt = " · ".join(motivos_lista)

    if estado_actual in (ESTADO_COMPRA_DESAC, ESTADO_VENTA_DESAC):
        detalle = f" ({motivos_txt})" if motivos_txt else ""
        estado_impulso = f"{int(impulso_pct)}% · Frenando{detalle}"
    elif estado_actual in (ESTADO_COMPRA, ESTADO_VENTA) and _es_pausa_sana(
        series, n - 1, 1 if estado_actual == ESTADO_COMPRA else -1
    ):
        estado_impulso = f"{int(impulso_pct)}% · Pausa sana (vol. bajo)"
    elif estado_actual in (ESTADO_COMPRA, ESTADO_VENTA):
        if decel_pct >= 50.0:
            estado_impulso = f"{int(impulso_pct)}% · Enfriando"
        elif decel_pct >= 30.0:
            estado_impulso = f"{int(impulso_pct)}% · Estable"
        else:
            estado_impulso = "Acelerando"
    elif quiebre_brusco:
        estado_impulso = "Quiebre brusco"
    else:
        estado_impulso = "-"

    return {
        "estado_actual": estado_actual,
        "estado_previo": estado_previo,
        "desaceleracion_pct": decel_pct,
        "impulso_pct": impulso_pct,
        "senales_desaceleracion": int(ultima_metrica["senales_activas"]),
        "motivos_desaceleracion": motivos_txt,
        "estado_impulso": estado_impulso,
        "quiebre_brusco": quiebre_brusco,
        "quiebres_recientes": quiebres_recientes,
        "desac_recientes": desac_recientes,
        # Confluencia de cada vela (la última igualada a la de la tabla), para su EMA.
        "serie_confluencia": [float(v) for v in series["score_total"]],
        "historial_estados": estados,
    }
