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
from nucleo import pares, ticker_cache_disco

_COLS_EST = ("E1_ORB", "E2_VWAP", "E3_ST", "E4_SQZ", "E5_VOL", "E6_PB")
_COLS_IND = ("I1_EMA", "I2_ADX", "I3_RSI", "I4_BB")
_RE_DIVERGENCIA = re.compile(r"Giro\s*([↑↓])(?:\s*en\s*\$([\d,]+(?:\.\d+)?))?")
_DIAS_ES = ("Lun", "Mar", "Mié", "Jue", "Vie", "Sáb", "Dom")
_QUIEBRES_VENTANA_VELAS = 30
_DIV_VELAS_CONTINUIDAD = 3

# Niveles HTF cerrados y divergencias acumuladas en memoria de la sesión API (paridad con Streamlit).
_NIVELES_HTF_CERRADOS: set[str] = set()
_AVISOS_DIVERGENCIA_MEM: dict[str, dict] = {}
_LOCK_AVISOS = threading.Lock()


def recorrido_diario(datos_tk: dict, clase: str = "") -> dict | None:
    """Cuánto lleva recorrido la última sesión (su máximo menos su mínimo, con las velas de 5m) frente al ATR diario con
    el que empezó: el del último día anterior, para que lo de hoy no se compare consigo mismo. None si falta algo.

    En las acciones, solo el horario regular, como sus velas diarias; en lo demás, el día de su vela diaria."""
    df5, df1d = (datos_tk or {}).get("5m"), (datos_tk or {}).get("1D")
    for df in (df5, df1d):
        if not isinstance(df, pd.DataFrame) or df.empty or not isinstance(df.index, pd.DatetimeIndex) or not {"High", "Low"} <= set(df.columns):
            return None
    if "ATR" not in df1d.columns:
        return None
    if not clase:
        df5 = df5.between_time("09:30", "15:59")
        if df5.empty:
            return None
    dias = np.asarray(pares.dias_de(df5.index, clase))
    dia = dias[-1]
    antes = pd.to_numeric(df1d["ATR"], errors="coerce")[np.asarray(df1d.index.date) < dia].dropna()
    sesion = df5[dias == dia]
    maximo, minimo = float(sesion["High"].max()), float(sesion["Low"].min())
    atr = float(antes.iloc[-1]) if len(antes) >= 14 else 0.0  # con menos días aún no es un ATR de 14
    if not (atr > 0 and math.isfinite(atr) and math.isfinite(maximo) and math.isfinite(minimo)):
        return None
    inicio = sesion.index[0]
    fin = pares.sesion_dia(pd.Timestamp(dia), clase)[1] if clase else inicio.normalize() + pd.Timedelta(hours=16)
    return {"dia": dia, "inicio": inicio, "fin": fin, "maximo": maximo, "minimo": minimo, "atr_diario": atr}


def maximos_a_favor(
    datos_tk: dict,
    desde: pd.Timestamp,
    largo: bool,
    ventas: list[pd.Timestamp] | None = None,
    hasta: pd.Timestamp | None = None,
) -> list[dict]:
    """El mejor precio que hubo para una posición y cuándo, como el MFE de Posiciones: con las velas de 5m posteriores
    a `desde` (la vela en la que entraste no cuenta: parte de ella fue antes). Si esas velas no llegan tan atrás, con
    las diarias de los días siguientes (`solo_dia`).

    Uno por cada tramo entre `ventas` parciales, porque tras cada una quedan menos acciones; la vela de una venta
    cuenta ya como de después. Con `hasta` (la salida), solo las velas que terminaron antes."""
    col = "High" if largo else "Low"

    def _velas(marco: str) -> pd.DataFrame | None:
        df = (datos_tk or {}).get(marco)
        vale = isinstance(df, pd.DataFrame) and not df.empty and isinstance(df.index, pd.DatetimeIndex) and col in df.columns
        return df if vale else None

    df5, df1d = _velas("5m"), _velas("1D")
    if df5 is not None and (df5.index[0] <= desde or df1d is None):
        solo_dia, velas = False, df5[df5.index > desde]
        antes_de = lambda ts: velas.index + pd.Timedelta(minutes=5) <= ts  # noqa: E731
    elif df1d is not None:
        solo_dia, velas = True, df1d[np.asarray(df1d.index.date) > desde.date()]
        antes_de = lambda ts: np.asarray(velas.index.date) < ts.date()  # noqa: E731
    else:
        return []
    precios = pd.to_numeric(velas[col], errors="coerce")
    tramo = np.zeros(len(velas), dtype=int)
    for ts in ventas or []:
        tramo += ~np.asarray(antes_de(ts), dtype=bool)
    vale = precios.notna().to_numpy()
    if hasta is not None:
        vale = vale & np.asarray(antes_de(hasta), dtype=bool)
    salida = []
    for n in np.unique(tramo[vale]):
        p = precios[vale & (tramo == n)]
        salida.append({"precio": float(p.max() if largo else p.min()), "cuando": p.idxmax() if largo else p.idxmin(), "solo_dia": solo_dia})
    return salida


def niveles_por_dia(df: pd.DataFrame, df_1d: pd.DataFrame | None, marco: str, clase: str, ahora) -> tuple[list[dict], list[dict]]:
    """Los máximos y mínimos anteriores que podían frenar el precio en cada vela de `df`, sin mirar el futuro, y los de
    `ahora` (una fecha). Hasta 1h, los del día, la semana y el mes anteriores; en 4h y 1D, los de la semana y el mes; en
    1W, los de las 12 semanas anteriores. Solo una entrada cuando cambian (`desde`, la vela)."""
    from advisor.niveles_htf import _NOMBRES, niveles_previos

    dias = pares.dias_de(df.index, clase)
    if marco == "1W":
        def _semanas(previas: pd.DataFrame) -> list[dict]:
            v = previas.tail(12)
            limites = (("máx. de 12 semanas", v["High"].max()), ("mín. de 12 semanas", v["Low"].min())) if not v.empty else ()
            return [{"nombre": n, "valor": float(x)} for n, x in limites if np.isfinite(x) and x > 0]

        lunes = pd.Timestamp(ahora) - pd.Timedelta(days=pd.Timestamp(ahora).weekday())
        antes = np.array([pd.Timestamp(d) < lunes for d in dias], dtype=bool)
        return [{"desde": df.index[i], "niveles": _semanas(df.iloc[:i])} for i in range(len(df))], _semanas(df[antes])

    if not isinstance(df_1d, pd.DataFrame) or df_1d.empty:
        return [], []
    fechas = np.asarray(df_1d.index.date)
    sin_dia = marco in ("4h", "1D")

    def _de(fecha) -> list[dict]:
        # Con 70 días basta para el mes anterior.
        cerca = df_1d[fechas >= (pd.Timestamp(fecha) - pd.Timedelta(days=70)).date()]
        previos = niveles_previos(cerca, fecha)
        return [{"nombre": _NOMBRES[k], "valor": v} for k, v in previos.items() if not (sin_dia and k[0] == "1D")]

    salida: list[dict] = []
    previa = None
    for i, d in enumerate(dias):
        clave = (tuple(d.isocalendar()[:2]), d.month) if sin_dia else d
        if clave != previa:
            salida.append({"desde": df.index[i], "niveles": _de(d)})
            previa = clave
    return salida, _de(ahora)


def _retornos(df: pd.DataFrame, es_swing: bool) -> pd.Series:
    """Lo que `_retorno_sesion_hoy` del asesor daría en cada vela: de la apertura de su día a su cierre o, en swing,
    desde el cierre de la vela anterior."""
    cierre = pd.to_numeric(df["Close"], errors="coerce").astype(float)
    if es_swing:
        base = cierre.shift(1)
    else:
        propio = "Dia_Propio" in df.columns and df["Dia_Propio"].notna().all()
        dias = df["Dia_Propio"] if propio else (df["Fecha"] if "Fecha" in df.columns else pd.Series(df.index.date, index=df.index))
        base = pd.to_numeric(df["Open"], errors="coerce").astype(float).groupby(dias.to_numpy()).transform("first")
    return cierre / base.where(base > 0) - 1.0


def fuerza_vs_spy(df: pd.DataFrame | None, df_spy: pd.DataFrame | None, es_swing: bool, ticker: str = "") -> pd.Series:
    """`Alpha_%` de cada vela: cuánto lleva el activo menos cuánto lleva el SPY, en puntos de %. Vacía si falta alguno.

    Como en el asesor, en el propio SPY y en criptos, divisas, índices y materias primas es solo lo que lleva el activo."""
    solo = str(ticker).strip().upper() == "SPY" or bool(pares.clase(ticker))
    for d in (df,) if solo else (df, df_spy):
        if not isinstance(d, pd.DataFrame) or d.empty or not isinstance(d.index, pd.DatetimeIndex) or not {"Open", "Close"} <= set(d.columns):
            return pd.Series(dtype=float)
    if solo:
        return _retornos(df, es_swing) * 100.0
    spy = _retornos(df_spy, es_swing)
    spy = spy[~spy.index.duplicated(keep="last")].sort_index().reindex(df.index, method="ffill")
    return (_retornos(df, es_swing) - spy) * 100.0


class _AvisosReplay:
    """⏪ Avisos de Replay, aparte de los de vivo: lo cerrado se olvida al volver a una vela anterior, así
    que el aviso reaparece al repetirla. Solo en memoria; al salir a vivo se vacía."""

    def __init__(self) -> None:
        self.limpiar()

    def limpiar(self) -> None:
        self.divergencias: dict[str, dict] = {}  # como `_AVISOS_DIVERGENCIA_MEM`
        self.cerrados: dict[str, dict[str, str]] = {"quiebre": {}, "desaceleracion": {}, "nivel_htf": {}}  # clave -> vela
        self.diverg_cerradas: dict[str, str] = {}  # base -> última vela en que seguía marcada
        self.diverg_desde: dict[str, str] = {}  # base -> vela en que se cerró

    def cerrar(self, tipo: str, clave: str, valor: str) -> None:
        if tipo == "divergencia":
            self.diverg_cerradas[clave] = self.diverg_desde[clave] = valor
        else:
            self.cerrados[tipo][clave] = valor or clave.rsplit("|", 1)[-1]

    def olvidar_posteriores(self, datos_mtf: dict | None, marco: str) -> None:
        def posterior(clave: str, vela: str) -> bool:
            try:
                return _posterior_a_ultima_vela(((datos_mtf or {}).get(clave.split("|", 1)[0]) or {}).get(marco), pd.Timestamp(vela))
            except (TypeError, ValueError):
                return False

        for cerrados in self.cerrados.values():
            for clave in [k for k, vela in cerrados.items() if posterior(k, vela)]:
                del cerrados[clave]
        for base, desde in list(self.diverg_desde.items()):
            if posterior(base, desde):
                del self.diverg_desde[base], self.diverg_cerradas[base]
            elif posterior(base, self.diverg_cerradas[base]):
                self.diverg_cerradas[base] = desde


_REPLAY = _AvisosReplay()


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


def _posterior_a_ultima_vela(df: pd.DataFrame | None, ts: pd.Timestamp) -> bool:
    if not isinstance(df, pd.DataFrame) or df.empty or not isinstance(df.index, pd.DatetimeIndex):
        return False
    ult = df.index[-1]
    t = ts
    if df.index.tz is not None and t.tzinfo is None:
        t = t.tz_localize(df.index.tz)
    elif df.index.tz is None and t.tzinfo is not None:
        t = t.tz_localize(None)
    elif df.index.tz is not None and t.tzinfo is not None:
        t = t.tz_convert(df.index.tz)
    return bool(t > ult)


def _fuera_horario_regular(ts: pd.Timestamp) -> bool:
    t_ny = ts.tz_convert("America/New_York") if ts.tzinfo is not None else ts
    mins = t_ny.hour * 60 + t_ny.minute
    return t_ny.weekday() >= 5 or mins < (9 * 60 + 30) or mins >= (16 * 60)


def calcular_votos_por_vela(
    advisor,
    df_marco: pd.DataFrame,
    df_5m: pd.DataFrame | None,
    es_swing: bool,
    n_velas: int = 120,
    df_vis: pd.DataFrame | None = None,
    ticker: str = "",
) -> list[dict]:
    """Recalcula, vela a vela, los votos de 6 estrategias + 4 indicadores para las velas visibles.
    Con `ticker`, con el asesor de ese activo (en criptos y divisas, su propia confluencia)."""
    if ticker and hasattr(advisor, "para"):
        advisor = advisor.para(ticker)
    if not isinstance(df_marco, pd.DataFrame) or df_marco.empty or not isinstance(df_marco.index, pd.DatetimeIndex):
        return []
    df_v = (
        df_vis
        if isinstance(df_vis, pd.DataFrame) and not df_vis.empty
        else df_marco.tail(max(5, min(int(n_velas), 1500)))
    )
    df_m = advisor._asegurar_indicadores(df_marco)
    df_5 = advisor._asegurar_indicadores(df_5m) if isinstance(df_5m, pd.DataFrame) and not df_5m.empty else None
    idx = df_m.index
    salida: list[dict] = []
    for ts in df_v.index:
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
    df_vis: pd.DataFrame | None = None,
) -> dict:
    """Calcula la Confluencia (Score_Total) por vela y su EMA para las velas visibles con calentamiento real."""
    from advisor.desaceleracion import _construir_series_historicas

    df_raw = datos_ticker.get(marco) if isinstance(datos_ticker, dict) else None
    periodo = max(2, int(periodo_ema or 9))
    umbral = float(getattr(advisor, "umbral_veredicto", float(getattr(config, "UMBRAL_VEREDICTO", 7.0))))
    if advisor is None or not isinstance(df_raw, pd.DataFrame) or df_raw.empty:
        return {"periodo_ema": periodo, "umbral": umbral, "puntos": []}

    df_v = (
        df_vis
        if isinstance(df_vis, pd.DataFrame) and not df_vis.empty
        else df_raw.tail(max(5, min(int(n_velas), 1500)))
    )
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
    # Asegurar que el tramo calculado cubra desde `df_v.index[0] - calentamiento` hasta el final de `df_m`.
    pos_ini = int(df_m.index.searchsorted(df_v.index[0], side="left"))
    necesarias = (len(df_m) - pos_ini) + calentamiento
    max_velas = min(len(df_m), max(len(df_v) + calentamiento, necesarias))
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
    vis_set = set(df_v.index)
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
    en_replay: bool = False,
) -> list[dict]:
    """Genera los avisos cerrables (quiebre, divergencia, desaceleración, niveles HTF) para los activos visibles."""
    from advisor.niveles_htf import NIVELES_HTF_MARCOS, niveles_htf_cercanos

    p = params if isinstance(params, dict) else {}
    visibles = [str(t).strip().upper() for t in activos_visibles if str(t).strip()]
    vis_set = set(visibles)
    avisos: list[dict] = []

    desac_on = bool(p.get("deteccion_desaceleracion_activa", False))
    diverg_on = bool(p.get("deteccion_divergencia_activa", True))
    solo_horario_reg = (not es_swing) and (not bool(p.get("horario_extendido", False)))

    with _LOCK_AVISOS:
        if en_replay:
            _REPLAY.olvidar_posteriores(datos_mtf, marco)
            quiebres_cerr = set(_REPLAY.cerrados["quiebre"])
            diverg_cerr = _REPLAY.diverg_cerradas
            desac_cerr = set(_REPLAY.cerrados["desaceleracion"])
            htf_cerr = set(_REPLAY.cerrados["nivel_htf"])
            divergencias = _REPLAY.divergencias
        else:
            _REPLAY.limpiar()
            quiebres_cerr = ticker_cache_disco.cargar_quiebres_cerrados_disco()
            diverg_cerr = ticker_cache_disco.cargar_divergencias_cerradas_disco()
            desac_cerr = ticker_cache_disco.cargar_desaceleraciones_cerradas_disco()
            htf_cerr = set(_NIVELES_HTF_CERRADOS)
            divergencias = _AVISOS_DIVERGENCIA_MEM
    diverg_cerr_mutado = False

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
                if _posterior_a_ultima_vela(df_av, ts):
                    continue
                if solo_horario_reg and _fuera_horario_regular(ts):
                    continue
                va = _velas_desde(df_av, ts)
                if va is not None and va >= _QUIEBRES_VENTANA_VELAS:
                    continue
                dia = _DIAS_ES[ts.weekday()]
                cuando = f"{dia} {ts.strftime('%d/%m/%Y')}" if es_swing else f"{dia} {ts.strftime('%d/%m/%Y')} · {ts.strftime('%H:%M')}"
                desde_limpio = desde.strip()
                flecha = "▲" if desde_limpio == "COMPRA" else "▼"
                hace = f" · hace {va} vela{'s' if va != 1 else ''}" if va is not None else ""
                avisos.append(
                    {
                        "id": f"quiebre|{clave}",
                        "tipo": "quiebre",
                        "clave": clave,
                        "valor": "",
                        "ticker": tk,
                        "marco": marco,
                        "color": "#f59e0b",
                        "texto": f"⚡ {tk} ({marco}) · Quiebre brusco de Impulso · {flecha} {desde_limpio} → NEUTRAL · {cuando}{hace}",
                    }
                )

    # 2) Posible divergencia (solo 5m; acumulativa durante la sesión hasta 30 velas, igual que Streamlit)
    if not diverg_on:
        with _LOCK_AVISOS:
            divergencias.clear()
    elif str(marco) in tuple(getattr(config, "DIVERGENCIA_MARCOS_VISIBLES", ("5m",))):
        with _LOCK_AVISOS:
            if (
                isinstance(cuadro_est, pd.DataFrame)
                and not cuadro_est.empty
                and {"Ticker", "Divergencia"}.issubset(cuadro_est.columns)
            ):
                for tk_raw, texto_raw in zip(cuadro_est["Ticker"], cuadro_est["Divergencia"]):
                    tk = str(tk_raw or "").strip().upper()
                    texto = str(texto_raw or "").strip()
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
                            if diverg_cerr.get(base) != ts_txt:
                                diverg_cerr[base] = ts_txt
                                diverg_cerr_mutado = True
                            continue
                    abierto = next(
                        (
                            k for k, av in divergencias.items()
                            if k.startswith(base + "|")
                            and not _posterior_a_ultima_vela(df_tk, av["ts"])
                            and (_velas_desde(df_tk, av["ultimo"]) or 0) <= _DIV_VELAS_CONTINUIDAD
                        ),
                        None,
                    )
                    if abierto is not None:
                        divergencias[abierto]["ultimo"] = ts_ahora
                        if nivel is not None:
                            divergencias[abierto]["nivel"] = nivel
                        divergencias[abierto]["texto"] = texto
                        continue
                    divergencias[f"{base}|{ts_txt}"] = {
                        "ticker": tk,
                        "marco": marco,
                        "dir": direccion,
                        "ts": ts_ahora,
                        "ultimo": ts_ahora,
                        "nivel": nivel,
                        "texto": texto,
                        "swing": bool(es_swing),
                    }

            filas_div: list[tuple[dict, int | None, bool, str]] = []
            for clave, av in list(divergencias.items()):
                if solo_horario_reg and _fuera_horario_regular(av["ts"]):
                    continue
                df_av = ((datos_mtf or {}).get(av["ticker"]) or {}).get(av["marco"])
                va = _velas_desde(df_av, av["ts"])
                if va is not None and va >= _QUIEBRES_VENTANA_VELAS:
                    divergencias.pop(clave, None)
                    continue
                if _posterior_a_ultima_vela(df_av, av["ts"]):
                    divergencias.pop(clave, None)
                    continue
                if av["marco"] != marco or av["ticker"] not in vis_set:
                    continue
                activa_div = (_velas_desde(df_av, av["ultimo"]) or 0) == 0
                filas_div.append((av, va, activa_div, clave))

        filas_div.sort(key=lambda f: f[0]["ts"], reverse=True)
        for av, va, activa_div, clave in filas_div:
            ts = av["ts"]
            dia = _DIAS_ES[ts.weekday()]
            cuando = f"{dia} {ts.strftime('%d/%m/%Y')}" if av["swing"] else f"{dia} {ts.strftime('%d/%m/%Y')} · {ts.strftime('%H:%M')}"
            sentido = "a la baja" if av["dir"] == "↓" else "al alza"
            nivel_txt = f" en {pares.texto(av['nivel'], av['ticker'])}" if av.get("nivel") is not None else ""
            m_niv = re.search(r"\(nivel ([^)]*)\)", str(av.get("texto", "")))
            if m_niv:
                nivel_txt += f" (nivel {m_niv.group(1)})"
            hace = f" · hace {va} vela{'s' if va != 1 else ''}" if va is not None else ""
            estado_div = " · sigue activa" if activa_div else " · ya no se marca"
            base = clave.rsplit("|", 1)[0]
            ult_txt = pd.Timestamp(av["ultimo"]).strftime("%Y-%m-%d %H:%M")
            avisos.append(
                {
                    "id": f"divergencia|{clave}",
                    "tipo": "divergencia",
                    "clave": base,
                    "valor": ult_txt,
                    "ticker": av["ticker"],
                    "marco": av["marco"],
                    "color": "#c084fc",
                    "texto": f"🔀 {av['ticker']} ({av['marco']}) · Posible divergencia: giro {av['dir']} {sentido}{nivel_txt} · {cuando}{hace}{estado_div}",
                }
            )

    if diverg_cerr_mutado and not en_replay:
        with _LOCK_AVISOS:
            ticker_cache_disco.guardar_divergencias_cerradas_disco(diverg_cerr)

    # 3) Desaceleración (usa Desac_Impulso igual que Streamlit para mantener clave por inicio del episodio)
    if desac_on and isinstance(cuadro_est, pd.DataFrame) and not cuadro_est.empty and "Ticker" in cuadro_est.columns:
        if "Desac_Impulso" in cuadro_est.columns:
            for tk_raw, texto_raw in zip(cuadro_est["Ticker"], cuadro_est["Desac_Impulso"]):
                tk = str(tk_raw or "").strip().upper()
                if tk not in vis_set:
                    continue
                texto = str(texto_raw or "").strip()
                if not texto or texto.lower() == "nan":
                    continue
                df_tk = ((datos_mtf or {}).get(tk) or {}).get(marco)
                for parte in texto.split(";"):
                    campos = parte.split("|")
                    if len(campos) < 5:
                        continue
                    ini_txt, fin_txt, estado_d, precio_txt, activa_txt = campos[:5]
                    est_limpio = estado_d.strip()
                    clave = f"{tk}|{marco}|{est_limpio}|{ini_txt}"
                    if clave in desac_cerr:
                        continue
                    try:
                        ts_ini = pd.Timestamp(ini_txt)
                        precio_d = float(precio_txt)
                    except (TypeError, ValueError):
                        continue
                    if _posterior_a_ultima_vela(df_tk, ts_ini):
                        continue
                    if solo_horario_reg and _fuera_horario_regular(ts_ini):
                        continue
                    va = _velas_desde(df_tk, ts_ini)
                    if va is not None and va >= _QUIEBRES_VENTANA_VELAS:
                        continue
                    activa_d = activa_txt.strip() == "1"
                    if isinstance(df_tk, pd.DataFrame) and len(df_tk) and fin_txt.strip():
                        try:
                            if pd.Timestamp(df_tk.index[-1]).strftime("%Y-%m-%d %H:%M") != pd.Timestamp(fin_txt).strftime("%Y-%m-%d %H:%M"):
                                activa_d = False
                        except Exception:
                            pass
                    estr_rota = len(campos) >= 6 and campos[5].strip() == "1"
                    dia = _DIAS_ES[ts_ini.weekday()]
                    cuando = (
                        f"{dia} {ts_ini.strftime('%d/%m/%Y')}"
                        if es_swing
                        else f"{dia} {ts_ini.strftime('%d/%m/%Y')} · {ts_ini.strftime('%H:%M')}"
                    )
                    es_compra = est_limpio.upper().startswith("COMPRA")
                    flecha_d = "▲" if es_compra else "▼"
                    texto_est = "Compra desacelerando" if es_compra else "Venta desacelerando"
                    hace = f" · hace {va} vela{'s' if va != 1 else ''}" if va is not None else ""
                    etq_act = " · sigue activa" if activa_d else " · ya no se marca"
                    etq_est = " · 🧱 Estructura rota" if estr_rota else ""
                    avisos.append(
                        {
                            "id": f"desaceleracion|{clave}",
                            "tipo": "desaceleracion",
                            "clave": clave,
                            "valor": "",
                            "ticker": tk,
                            "marco": marco,
                            "color": "#f97316",
                            "texto": (
                                f"🐢 {tk} ({marco}) · Impulso frenando: {flecha_d} {texto_est} en {pares.texto(precio_d, tk)} · "
                                f"{cuando}{hace}{etq_est}{etq_act}"
                            ),
                        }
                    )
        elif "Veredicto" in cuadro_est.columns:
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
                if solo_horario_reg and _fuera_horario_regular(ts_ahora):
                    continue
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
                df_tk = (datos_mtf.get(tk) or {}).get(marco) if en_replay else None
                # En Replay viaja la vela a la vista, para olvidar el cierre al volver a una anterior.
                vela = str(df_tk.index[-1]) if isinstance(df_tk, pd.DataFrame) and len(df_tk) else ""
                if clave in htf_cerr:
                    continue
                es_res = nv["tipo"] == "Resistencia"
                marcos_txt = "·".join(nv["marcos"])
                nombres_txt = " / ".join(nv["nombres"])
                if nv["distancia_atr"] < 0.05:
                    dist_txt = "el precio está en el nivel"
                else:
                    arriba_abajo = "arriba" if es_res else "abajo"
                    dist_txt = f"a {pares.texto(nv['distancia'], tk, nv['nivel'])} {arriba_abajo} ({nv['distancia_pct']:.2f}% · {nv['distancia_atr']:.1f} ATR)"
                avisos.append(
                    {
                        "id": f"nivel_htf|{clave}",
                        "tipo": "nivel_htf",
                        "clave": clave,
                        "valor": vela,
                        "ticker": tk,
                        "marco": marco,
                        "color": "#ef5350" if es_res else "#26a69a",
                        "texto": f"🧱 {tk} ({marco}) · {nv['tipo']} {marcos_txt} cerca en {pares.texto(nv['nivel'], tk)} ({nombres_txt}) · {dist_txt}",
                    }
                )

    return avisos


def cerrar_aviso_grafico(tipo: str, clave: str, valor: str = "", *, en_replay: bool = False) -> dict:
    """Persiste el cierre de un aviso en `.ticker_cache.json` (en memoria, los niveles HTF y todo lo cerrado en Replay)."""
    t = str(tipo or "").strip().lower()
    cl = str(clave or "").strip()
    if not cl:
        raise ValueError("La clave del aviso no puede estar vacía.")
    if t not in ("quiebre", "divergencia", "desaceleracion", "nivel_htf"):
        raise ValueError(f"Tipo de aviso desconocido: {t}")
    valor_div = str(valor or "").strip() or pd.Timestamp.now("America/New_York").strftime("%Y-%m-%d %H:%M")

    with _LOCK_AVISOS:
        divergencias = _REPLAY.divergencias if en_replay else _AVISOS_DIVERGENCIA_MEM
        if t == "divergencia":
            for k in list(divergencias.keys()):
                if k == cl or k.startswith(cl + "|"):
                    divergencias.pop(k, None)
        if en_replay:
            _REPLAY.cerrar(t, cl, valor_div if t == "divergencia" else str(valor or "").strip())
        elif t == "quiebre":
            s = ticker_cache_disco.cargar_quiebres_cerrados_disco()
            s.add(cl)
            ticker_cache_disco.guardar_quiebres_cerrados_disco(s)
        elif t == "divergencia":
            d = ticker_cache_disco.cargar_divergencias_cerradas_disco()
            d[cl] = valor_div
            ticker_cache_disco.guardar_divergencias_cerradas_disco(d)
        elif t == "desaceleracion":
            s = ticker_cache_disco.cargar_desaceleraciones_cerradas_disco()
            s.add(cl)
            ticker_cache_disco.guardar_desaceleraciones_cerradas_disco(s)
        else:
            _NIVELES_HTF_CERRADOS.add(cl)

    return {"ok": True, "tipo": t, "clave": cl}
