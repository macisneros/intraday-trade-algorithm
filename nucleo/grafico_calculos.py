"""Cálculos puros de la pestaña «4️⃣ Gráfico y Estructura» (votos, confluencia EMA y avisos cerrables).

Sin Streamlit ni Plotly: usado por `api/rutas/grafico.py` manteniendo paridad exacta con
`ui/charts_view.py` y `ui/tab_escaner_velas_view.py`.
"""
from __future__ import annotations

import math
import re
import threading

import numpy as np
import pandas as pd

import config
from nucleo import ticker_cache_disco

_COLS_EST = ("E1_ORB", "E2_VWAP", "E3_ST", "E4_SQZ", "E5_VOL", "E6_PB")
_COLS_IND = ("I1_EMA", "I2_ADX", "I3_RSI", "I4_BB")
_RE_DIVERGENCIA = re.compile(r"Giro\s*([↑↓])(?:\s*en\s*\$([\d,]+(?:\.\d+)?))?")
_DIAS_ES = ("Lun", "Mar", "Mié", "Jue", "Vie", "Sáb", "Dom")
_QUIEBRES_VENTANA_VELAS = 30
_DIV_VELAS_CONTINUIDAD = 3

# Niveles HTF cerrados en memoria de la sesión API (expiran al cambiar de fecha).
_NIVELES_HTF_CERRADOS: set[str] = set()
_LOCK_AVISOS = threading.Lock()


def _segundos_ny(ts) -> int:
    t = pd.Timestamp(ts)
    if t.tzinfo is not None:
        t = t.tz_convert("America/New_York").tz_localize(None)
    return int(t.tz_localize("UTC").timestamp())


def _num(v) -> float | None:
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f if math.isfinite(f) else None


def _velas_desde(df: pd.DataFrame | None, ts: pd.Timestamp) -> int | None:
    if not isinstance(df, pd.DataFrame) or df.empty or not isinstance(df.index, pd.DatetimeIndex):
        return None
    idx = df.index
    ts_cmp = ts
    if idx.tz is not None and ts_cmp.tzinfo is None:
        ts_cmp = ts_cmp.tz_localize(idx.tz)
    elif idx.tz is None and ts_cmp.tzinfo is not None:
        ts_cmp = ts_cmp.tz_localize(None)
    pos = int(idx.searchsorted(ts_cmp, side="left"))
    if pos >= len(idx):
        return None
    return len(idx) - 1 - pos


def calcular_votos_por_vela(
    advisor,
    df_marco: pd.DataFrame,
    df_5m: pd.DataFrame | None,
    es_swing: bool,
    n_velas: int = 120,
) -> list[dict]:
    """Recalcula, vela a vela, los votos de 6 estrategias + 4 indicadores para las últimas `n_velas`."""
    if not isinstance(df_marco, pd.DataFrame) or df_marco.empty or not isinstance(df_marco.index, pd.DatetimeIndex):
        return []
    df_vis = df_marco.tail(max(5, min(int(n_velas), 250)))
    df_m = advisor._asegurar_indicadores(df_marco)
    df_5 = advisor._asegurar_indicadores(df_5m) if isinstance(df_5m, pd.DataFrame) and not df_5m.empty else None
    idx = df_m.index
    salida: list[dict] = []
    for ts in df_vis.index:
        pos = int(idx.searchsorted(ts, side="right"))
        if pos <= 0:
            continue
        sub_m = df_m.iloc[:pos]
        sub_5 = None
        orb_h, orb_l, rango_orb = None, None, 0.0
        if df_5 is not None:
            corte = idx[pos] if pos < len(idx) else None
            sub_5 = df_5[df_5.index < corte] if corte is not None else df_5
            if not es_swing and not sub_5.empty:
                orb_h, orb_l, rango_orb = advisor._metricas_orb_5m(sub_5)
        try:
            ind = advisor._evaluar_indicadores(sub_m, es_swing=es_swing) or {}
            est = advisor._evaluar_estrategias(sub_m, sub_5, orb_h, orb_l, rango_orb, es_swing=es_swing) or {}
        except Exception:
            continue
        e_long = [c for c in _COLS_EST if est.get(c) == "LONG"]
        e_short = [c for c in _COLS_EST if est.get(c) == "SHORT"]
        i_alc = [c for c in _COLS_IND if ind.get(c) == "ALCISTA"]
        i_baj = [c for c in _COLS_IND if ind.get(c) == "BAJISTA"]
        salida.append(
            {
                "time": _segundos_ny(ts),
                "est_long": len(e_long),
                "est_short": len(e_short),
                "ind_alc": len(i_alc),
                "ind_baj": len(i_baj),
                "alcistas": len(e_long) + len(i_alc),
                "bajistas": len(e_short) + len(i_baj),
                "lst_est_long": ", ".join(e_long) or "—",
                "lst_est_short": ", ".join(e_short) or "—",
                "lst_ind_alc": ", ".join(i_alc) or "—",
                "lst_ind_baj": ", ".join(i_baj) or "—",
            }
        )
    return salida


def calcular_confluencia_por_vela(
    advisor,
    ticker: str,
    marco: str,
    datos_ticker: dict,
    df_spy: pd.DataFrame | None,
    es_swing: bool,
    n_velas: int = 120,
    periodo_ema: int = 9,
    confluencia_actual: float | None = None,
) -> dict:
    """Calcula la Confluencia (Score_Total) por vela y su EMA para las últimas `n_velas`."""
    from advisor.desaceleracion import _construir_series_historicas

    df_raw = datos_ticker.get(marco) if isinstance(datos_ticker, dict) else None
    periodo = max(2, int(periodo_ema or 9))
    umbral = float(getattr(advisor, "umbral_veredicto", float(getattr(config, "UMBRAL_VEREDICTO", 7.0))))
    if advisor is None or not isinstance(df_raw, pd.DataFrame) or df_raw.empty:
        return {"periodo_ema": periodo, "umbral": umbral, "puntos": []}

    df_vis = df_raw.tail(max(5, min(int(n_velas), 300)))
    asegurar = getattr(advisor, "_asegurar_indicadores", None)
    df_m = asegurar(df_raw) if callable(asegurar) else df_raw
    dfs_prep: dict = {}
    for m_k, df_k in datos_ticker.items():
        if isinstance(df_k, pd.DataFrame) and not df_k.empty:
            dfs_prep[m_k] = asegurar(df_k) if callable(asegurar) else df_k
        else:
            dfs_prep[m_k] = None
    dfs_prep[marco] = df_m

    calentamiento = max(30, 3 * periodo)
    max_velas = min(len(df_m), len(df_vis) + calentamiento)
    series = _construir_series_historicas(
        advisor=advisor,
        ticker=str(ticker),
        marco=str(marco),
        df_m=df_m,
        dfs_prep=dfs_prep,
        df_spy=df_spy,
        es_swing=es_swing,
        max_velas=max_velas,
    )
    scores = series.get("score_total")
    if scores is None or len(scores) == 0:
        return {"periodo_ema": periodo, "umbral": umbral, "puntos": []}
    n = len(scores)
    conf = pd.Series(np.asarray(scores, dtype=float), index=df_m.index[-n:])
    if confluencia_actual is not None and math.isfinite(float(confluencia_actual)):
        conf.iloc[-1] = float(confluencia_actual)
    ema = conf.ewm(span=periodo, adjust=False).mean()
    vis_set = set(df_vis.index)
    puntos = []
    for ts, c_v, e_v in zip(conf.index, conf.to_numpy(), ema.to_numpy()):
        if ts not in vis_set:
            continue
        fc, fe = _num(c_v), _num(e_v)
        if fc is None or fe is None:
            continue
        puntos.append({"time": _segundos_ny(ts), "conf": round(fc, 3), "ema": round(fe, 3)})
    return {"periodo_ema": periodo, "umbral": umbral, "puntos": puntos}


def construir_avisos_grafico(
    cuadro_est: pd.DataFrame | None,
    marco: str,
    datos_mtf: dict | None,
    activos_visibles: list[str],
    params: dict | None,
    *,
    es_swing: bool = False,
    niveles_htf_activo: bool = True,
) -> list[dict]:
    """Genera los avisos cerrables (quiebre, divergencia, desaceleración, niveles HTF) para los activos visibles."""
    from advisor.niveles_htf import NIVELES_HTF_MARCOS, niveles_htf_cercanos

    p = params if isinstance(params, dict) else {}
    visibles = [str(t).strip().upper() for t in activos_visibles if str(t).strip()]
    vis_set = set(visibles)
    avisos: list[dict] = []

    desac_on = bool(p.get("deteccion_desaceleracion_activa", False))
    diverg_on = bool(p.get("deteccion_divergencia_activa", True))

    with _LOCK_AVISOS:
        quiebres_cerr = ticker_cache_disco.cargar_quiebres_cerrados_disco()
        diverg_cerr = ticker_cache_disco.cargar_divergencias_cerradas_disco()
        desac_cerr = ticker_cache_disco.cargar_desaceleraciones_cerradas_disco()
        htf_cerr = set(_NIVELES_HTF_CERRADOS)

    # 1) Quiebres de impulso
    if (
        desac_on
        and isinstance(cuadro_est, pd.DataFrame)
        and not cuadro_est.empty
        and {"Ticker", "Quiebres_Impulso"}.issubset(cuadro_est.columns)
    ):
        for tk_raw, texto_raw in zip(cuadro_est["Ticker"], cuadro_est["Quiebres_Impulso"]):
            tk = str(tk_raw or "").strip().upper()
            if tk not in vis_set:
                continue
            texto = str(texto_raw or "").strip()
            if not texto or texto.lower() == "nan":
                continue
            df_av = ((datos_mtf or {}).get(tk) or {}).get(marco)
            for parte in texto.split(";"):
                if "|" not in parte:
                    continue
                hora_txt, desde = parte.split("|", 1)
                clave = f"{tk}|{marco}|{hora_txt}"
                if clave in quiebres_cerr:
                    continue
                try:
                    ts = pd.Timestamp(hora_txt)
                except (TypeError, ValueError):
                    continue
                va = _velas_desde(df_av, ts)
                if va is not None and va >= _QUIEBRES_VENTANA_VELAS:
                    continue
                dia = _DIAS_ES[ts.weekday()]
                cuando = f"{dia} {ts.strftime('%d/%m/%Y')}" if es_swing else f"{dia} {ts.strftime('%d/%m/%Y')} · {ts.strftime('%H:%M')}"
                hace = f" · hace {va} vela{'s' if va != 1 else ''}" if va is not None else ""
                avisos.append(
                    {
                        "id": f"quiebre|{clave}",
                        "tipo": "quiebre",
                        "clave": clave,
                        "valor": "",
                        "ticker": tk,
                        "marco": marco,
                        "color": "#ff5252",
                        "texto": f"⚡ {tk} ({marco}) · Quiebre brusco de impulso desde {desde.strip()} → NEUTRAL · {cuando}{hace}",
                    }
                )

    # 2) Posible divergencia (solo 5m)
    if (
        diverg_on
        and str(marco) in tuple(getattr(config, "DIVERGENCIA_MARCOS_VISIBLES", ("5m",)))
        and isinstance(cuadro_est, pd.DataFrame)
        and not cuadro_est.empty
        and {"Ticker", "Divergencia"}.issubset(cuadro_est.columns)
    ):
        for tk_raw, texto_raw in zip(cuadro_est["Ticker"], cuadro_est["Divergencia"]):
            tk = str(tk_raw or "").strip().upper()
            if tk not in vis_set:
                continue
            texto = str(texto_raw or "")
            m = _RE_DIVERGENCIA.search(texto)
            if not m:
                continue
            df_tk = ((datos_mtf or {}).get(tk) or {}).get(marco)
            if not isinstance(df_tk, pd.DataFrame) or df_tk.empty:
                continue
            ts_ahora = pd.Timestamp(df_tk.index[-1])
            ts_txt = ts_ahora.strftime("%Y-%m-%d %H:%M")
            direccion = m.group(1)
            nivel = float(m.group(2).replace(",", "")) if m.group(2) else None
            base = f"{tk}|{marco}|{direccion}"
            ult_cerr = diverg_cerr.get(base)
            if ult_cerr:
                try:
                    va = _velas_desde(df_tk, pd.Timestamp(ult_cerr))
                except Exception:
                    va = None
                if va is not None and va <= _DIV_VELAS_CONTINUIDAD:
                    continue
            dia = _DIAS_ES[ts_ahora.weekday()]
            cuando = f"{dia} {ts_ahora.strftime('%d/%m/%Y')} · {ts_ahora.strftime('%H:%M')}"
            sentido = "a la baja" if direccion == "↓" else "al alza"
            nivel_txt = f" en ${nivel:,.2f}" if nivel is not None else ""
            avisos.append(
                {
                    "id": f"divergencia|{base}|{ts_txt}",
                    "tipo": "divergencia",
                    "clave": base,
                    "valor": ts_txt,
                    "ticker": tk,
                    "marco": marco,
                    "color": "#c084fc",
                    "texto": f"🔀 {tk} ({marco}) · Posible divergencia: giro {direccion} {sentido}{nivel_txt} · {cuando}",
                }
            )

    # 3) Desaceleración activa
    if (
        desac_on
        and isinstance(cuadro_est, pd.DataFrame)
        and not cuadro_est.empty
        and {"Ticker", "Veredicto"}.issubset(cuadro_est.columns)
    ):
        for tk_raw, ver_raw in zip(cuadro_est["Ticker"], cuadro_est["Veredicto"]):
            tk = str(tk_raw or "").strip().upper()
            if tk not in vis_set:
                continue
            ver = str(ver_raw or "").strip().upper()
            if "DESACELERANDO" not in ver:
                continue
            df_tk = ((datos_mtf or {}).get(tk) or {}).get(marco)
            if not isinstance(df_tk, pd.DataFrame) or df_tk.empty:
                continue
            ts_ahora = pd.Timestamp(df_tk.index[-1])
            ts_txt = ts_ahora.strftime("%Y-%m-%d %H:%M")
            clave = f"{tk}|{marco}|{ver}|{ts_txt}"
            if clave in desac_cerr:
                continue
            dia = _DIAS_ES[ts_ahora.weekday()]
            cuando = f"{dia} {ts_ahora.strftime('%d/%m/%Y')}" if es_swing else f"{dia} {ts_ahora.strftime('%d/%m/%Y')} · {ts_ahora.strftime('%H:%M')}"
            avisos.append(
                {
                    "id": f"desaceleracion|{clave}",
                    "tipo": "desaceleracion",
                    "clave": clave,
                    "valor": "",
                    "ticker": tk,
                    "marco": marco,
                    "color": "#ffb300",
                    "texto": f"⚠️ {tk} ({marco}) · {ver} · {cuando}",
                }
            )

    # 4) Niveles HTF cercanos (1D·1W·1M a <= 3 ATR)
    if niveles_htf_activo and not es_swing and str(marco) in NIVELES_HTF_MARCOS and isinstance(datos_mtf, dict):
        for tk in visibles:
            try:
                cercanos = niveles_htf_cercanos(datos_mtf.get(tk), marco) or []
            except Exception:
                continue
            for nv in cercanos:
                clave = f"{tk}|{'+'.join(nv['marcos'])}|{nv['nivel']:.4f}|{nv['fecha']}"
                if clave in htf_cerr:
                    continue
                es_res = nv["tipo"] == "Resistencia"
                marcos_txt = "·".join(nv["marcos"])
                nombres_txt = " / ".join(nv["nombres"])
                if nv["distancia_atr"] < 0.05:
                    dist_txt = "el precio está en el nivel"
                else:
                    arriba_abajo = "arriba" if es_res else "abajo"
                    dist_txt = f"a ${nv['distancia']:,.2f} {arriba_abajo} ({nv['distancia_pct']:.2f}% · {nv['distancia_atr']:.1f} ATR)"
                avisos.append(
                    {
                        "id": f"nivel_htf|{clave}",
                        "tipo": "nivel_htf",
                        "clave": clave,
                        "valor": "",
                        "ticker": tk,
                        "marco": marco,
                        "color": "#ef5350" if es_res else "#26a69a",
                        "texto": f"🧱 {tk} ({marco}) · {nv['tipo']} {marcos_txt} cerca en ${nv['nivel']:,.2f} ({nombres_txt}) · {dist_txt}",
                    }
                )

    return avisos


def cerrar_aviso_grafico(tipo: str, clave: str, valor: str = "") -> dict:
    """Persiste el cierre de un aviso del gráfico en `.ticker_cache.json` (o en memoria para niveles HTF)."""
    t = str(tipo or "").strip().lower()
    cl = str(clave or "").strip()
    if not cl:
        raise ValueError("La clave del aviso no puede estar vacía.")

    with _LOCK_AVISOS:
        if t == "quiebre":
            s = ticker_cache_disco.cargar_quiebres_cerrados_disco()
            s.add(cl)
            ticker_cache_disco.guardar_quiebres_cerrados_disco(s)
        elif t == "divergencia":
            d = ticker_cache_disco.cargar_divergencias_cerradas_disco()
            d[cl] = str(valor or "").strip() or pd.Timestamp.now("America/New_York").strftime("%Y-%m-%d %H:%M")
            ticker_cache_disco.guardar_divergencias_cerradas_disco(d)
        elif t == "desaceleracion":
            s = ticker_cache_disco.cargar_desaceleraciones_cerradas_disco()
            s.add(cl)
            ticker_cache_disco.guardar_desaceleraciones_cerradas_disco(s)
        elif t == "nivel_htf":
            _NIVELES_HTF_CERRADOS.add(cl)
        else:
            raise ValueError(f"Tipo de aviso desconocido: {t}")

    return {"ok": True, "tipo": t, "clave": cl}
