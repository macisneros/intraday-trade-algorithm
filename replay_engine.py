from __future__ import annotations

from bisect import bisect_left, bisect_right
from collections import OrderedDict
from datetime import time as dt_time
import threading

import pandas as pd
from market_data import YFinanceMultiTimeframeHandler
from nucleo import pares, sesion_bolsa


TZ_NY = "America/New_York"
_REPLAY_ENGINE_REV = 3

MIN_VELAS_REPLAY = {
    "5m": 15,
    "15m": 12,
    "1h": 10,
    "4h": 4,
    "1D": 15,
    "1W": 4,
}


def _normalizar_idx_ny(df: pd.DataFrame, marco: str) -> pd.DatetimeIndex | None:
    if not isinstance(df, pd.DataFrame) or df.empty or not isinstance(df.index, pd.DatetimeIndex):
        return None
    idx = df.index
    if idx.tz is None:
        if str(marco) in ("1D", "1W"):
            return idx.tz_localize(TZ_NY)
        return idx.tz_localize("UTC").tz_convert(TZ_NY)
    return idx.tz_convert(TZ_NY)


def _normalizar_ts_ny(ts) -> pd.Timestamp | None:
    if ts is None:
        return None
    try:
        t = pd.Timestamp(ts)
    except Exception:
        return None
    if pd.isna(t):
        return None
    if t.tzinfo is None:
        return t.tz_localize(TZ_NY)
    return t.tz_convert(TZ_NY)


def _fin_vela_intradia(instante_ny: pd.Timestamp, marco_activo: str) -> pd.Timestamp:
    """Devuelve el último timestamp 5m incluido dentro de la vela del marco activo."""
    m = str(marco_activo or "5m")
    if m == "5m":
        return instante_ny
    if m == "15m":
        return instante_ny + pd.Timedelta(minutes=10)
    if m == "1h":
        return instante_ny + pd.Timedelta(minutes=55)
    if m == "4h":
        return instante_ny + pd.Timedelta(minutes=235)
    return instante_ny.normalize() + pd.Timedelta(hours=23, minutes=59, seconds=59)


def obtener_instantes_disponibles(
    datos_mtf: dict | None,
    marco: str = "5m",
    tickers: list[str] | None = None,
) -> list[pd.Timestamp]:
    """Devuelve la lista ordenada de timestamps válidos para Replay en el marco indicado.

    Los de la bolsa y, si entre `tickers` hay criptos o divisas, también los de sus velas con la bolsa cerrada."""
    if not isinstance(datos_mtf, dict) or not datos_mtf:
        return []

    marco_str = str(marco or "5m")
    en_radar = [str(t).strip().upper() for t in tickers or []]
    suyos = [t for t in dict.fromkeys(en_radar) if pares.clase(t) and isinstance(datos_mtf.get(t), dict)]
    if not suyos:
        return _instantes_de_bolsa(datos_mtf, marco_str, tickers)
    solo_pares = all(pares.clase(t) for t in en_radar)
    # Un activo de fuera del Radar no da horas: SPY sigue ahí, pero sin acciones que mirar no hace falta su reloj.
    bolsa = [] if solo_pares else _instantes_de_bolsa({t: v for t, v in datos_mtf.items() if not pares.clase(t)}, marco_str, tickers)
    if bolsa and marco_str == "1W":
        return bolsa
    return _con_pares(bolsa, [datos_mtf[t].get(marco_str) for t in suyos], marco_str)


def _con_pares(bolsa: list[pd.Timestamp], velas: list, marco: str) -> list[pd.Timestamp]:
    """Los instantes de la bolsa y, donde está cerrada, los de esas velas de criptos y divisas.

    Con la bolsa abierta no se añade ninguno: sus velas de 1h y 4h empiezan a otra hora, y pararse ahí dejaría a medias las de
    las acciones. No se pierde nada: en cada instante de la bolsa ya se ve la última vela cerrada de cada par."""
    minimo = MIN_VELAS_REPLAY.get(marco, 10)
    firma, indices = [], []
    for df in velas:
        idx = _normalizar_idx_ny(df, marco)
        if idx is None or len(idx) <= minimo:
            continue
        firma.append((id(df), len(idx), idx[0].value, idx[-1].value))
        indices.append(idx.unique().sort_values()[minimo:])
    if not indices:
        return bolsa
    clave = (marco, tuple(firma), len(bolsa), bolsa[0].value if bolsa else 0, bolsa[-1].value if bolsa else 0)
    with _LOCK_CACHE_INSTANTES:
        previo = _CACHE_INSTANTES.get(clave)
    if previo is not None:
        return list(previo)

    todos = indices[0]
    for idx in indices[1:]:
        todos = todos.union(idx)
    nuevos = list(todos)
    if bolsa:
        if marco == "1D":
            dias = {t.date() for t in bolsa}
            nuevos = [t for t in nuevos if t > bolsa[0] and t.date() not in dias]
        else:
            extendido = any(t.time() < _ABRE for t in bolsa)
            nuevos = [t for t in nuevos if _bolsa_cerrada(t, bolsa, marco, extendido)]
    lista = sorted([*bolsa, *nuevos])
    with _LOCK_CACHE_INSTANTES:
        _CACHE_INSTANTES[clave] = lista
        while len(_CACHE_INSTANTES) > _MAX_CACHE_INSTANTES:
            _CACHE_INSTANTES.popitem(last=False)
    return list(lista)


_ABRE = dt_time(9, 30)


def _bolsa_cerrada(t: pd.Timestamp, bolsa: list[pd.Timestamp], marco: str, extendido: bool) -> bool:
    """¿Cabe la vela que empieza en `t` entre dos sesiones, sin pisar ninguna vela de la bolsa?"""
    n = bisect_right(bolsa, t)
    if n == 0 or bolsa[n - 1] == t:
        return False
    fin = _fin_vela_intradia(t, marco)
    if n < len(bolsa):
        return bolsa[n - 1].date() != bolsa[n].date() and fin < bolsa[n]
    # Tras la última vela publicada: tampoco dentro de una sesión de la que aún faltan velas.
    ultima = _fin_vela_intradia(bolsa[-1], marco)
    for dia in {t.date(), fin.date()}:
        if dia.weekday() >= 5 or sesion_bolsa.festivo(dia):
            continue
        cierra = sesion_bolsa.hora_cierre_extendido(dia) if extendido else sesion_bolsa.hora_cierre(dia)
        abre, cierra = (pd.Timestamp.combine(dia, h).tz_localize(TZ_NY) for h in (dt_time(4) if extendido else _ABRE, cierra))
        if ultima + pd.Timedelta(minutes=5) < cierra and t < cierra and fin >= abre:
            return False
    return True


def _instantes_de_bolsa(datos_mtf: dict, marco_str: str, tickers: list[str] | None) -> list[pd.Timestamp]:
    orden_tickers: list[str] = []
    if "SPY" in datos_mtf:
        orden_tickers.append("SPY")
    if tickers:
        for tk in tickers:
            tk_u = str(tk).strip().upper()
            if tk_u in datos_mtf and tk_u not in orden_tickers:
                orden_tickers.append(tk_u)
    for tk in datos_mtf.keys():
        if tk not in orden_tickers:
            orden_tickers.append(tk)

    mejor_idx: pd.DatetimeIndex | None = None
    df_mejor = None
    for tk in orden_tickers:
        info = datos_mtf.get(tk)
        if not isinstance(info, dict):
            continue
        df_m = info.get(marco_str)
        idx_ny = _normalizar_idx_ny(df_m, marco_str)
        if idx_ny is not None and len(idx_ny) > 0:
            if mejor_idx is None or len(idx_ny) > len(mejor_idx):
                mejor_idx = idx_ny
                df_mejor = df_m
                if tk == "SPY":
                    break

    if mejor_idx is None or len(mejor_idx) == 0:
        return []

    min_velas = MIN_VELAS_REPLAY.get(marco_str, 10)
    # Se llama en cada interacción con los mismos datos: se reutiliza la lista si no cambiaron las velas.
    clave = (id(df_mejor), len(mejor_idx), str(mejor_idx[0]), str(mejor_idx[-1]), marco_str, min_velas)
    with _LOCK_CACHE_INSTANTES:
        previo = _CACHE_INSTANTES.get(clave)
    if previo is not None:
        return list(previo)

    idx_unico = mejor_idx.unique().sort_values()
    if len(idx_unico) > min_velas:
        idx_unico = idx_unico[min_velas:]
    lista = list(idx_unico)
    with _LOCK_CACHE_INSTANTES:
        _CACHE_INSTANTES[clave] = lista
        while len(_CACHE_INSTANTES) > _MAX_CACHE_INSTANTES:
            _CACHE_INSTANTES.popitem(last=False)
    return list(lista)


def buscar_indice_instante(
    instantes: list[pd.Timestamp],
    ts_objetivo: pd.Timestamp | str | None,
) -> int:
    """Encuentra el índice más cercano <= ts_objetivo (o el último si no hay objetivo)."""
    if not instantes:
        return 0
    ts_ny = _normalizar_ts_ny(ts_objetivo)
    if ts_ny is None:
        return len(instantes) - 1

    # Si el mismo día existe pero ts_ny cae antes de su apertura (ej. 04:00 pre-market al apagar Horario Extendido),
    # mantener el mismo día en su primera vela (09:30) en vez de saltar al día anterior.
    n = bisect_right(instantes, ts_ny)
    if n == bisect_left(instantes, ts_ny.normalize()) and n < len(instantes) and instantes[n].date() == ts_ny.date():
        return n
    return max(0, n - 1)


def _agregar_vela_parcial_diaria(
    df_1d_prev: pd.DataFrame,
    df_5m_dia: pd.DataFrame,
    fecha_objetivo,
    clase: str = "",
) -> pd.DataFrame:
    """Construye la vela diaria parcial hasta el instante del Replay para evitar fuga futura."""
    cols_ohlcv = [c for c in ("Open", "High", "Low", "Close", "Volume") if c in df_5m_dia.columns]
    if df_5m_dia.empty or len(cols_ohlcv) < 5:
        return df_1d_prev

    vela_dia = pd.DataFrame(
        {
            "Open": [float(df_5m_dia["Open"].iloc[0])],
            "High": [float(df_5m_dia["High"].max())],
            "Low": [float(df_5m_dia["Low"].min())],
            "Close": [float(df_5m_dia["Close"].iloc[-1])],
            "Volume": [float(df_5m_dia["Volume"].sum())],
        },
        index=pd.DatetimeIndex([pd.Timestamp(fecha_objetivo, tz=TZ_NY)]),
    )

    vela_dia = pares.con_volumen(vela_dia, clase)
    if isinstance(df_1d_prev, pd.DataFrame) and not df_1d_prev.empty:
        base_1d = df_1d_prev[["Open", "High", "Low", "Close", "Volume"]].copy()
        idx_base = _normalizar_idx_ny(base_1d, "1D")
        if idx_base is not None:
            base_1d.index = idx_base
        combinado = pd.concat([base_1d, vela_dia])
    else:
        combinado = vela_dia

    combinado = combinado[~combinado.index.duplicated(keep="last")].sort_index()
    combinado["Fecha"] = combinado.index.date
    return YFinanceMultiTimeframeHandler._calcular_indicadores(
        combinado, ventana_rvol=20, reiniciar_vwap_diario=False, clase=clase
    )


def _construir_semanal_sin_fuga(
    df_1w_orig: pd.DataFrame | None,
    df_1d_cut: pd.DataFrame | None,
    fecha_objetivo,
    clase: str = "",
) -> pd.DataFrame:
    """Recorta 1W a semanas cerradas previas y agrega la semana parcial desde 1D recortado."""
    sem_obj = fecha_objetivo.isocalendar()[:2]
    df_1w_prev = pd.DataFrame()

    if isinstance(df_1w_orig, pd.DataFrame) and not df_1w_orig.empty:
        idx_1w = _normalizar_idx_ny(df_1w_orig, "1W")
        if idx_1w is not None:
            mask_prev = [d.isocalendar()[:2] < sem_obj for d in idx_1w.date]
            if any(mask_prev):
                df_1w_prev = df_1w_orig.loc[mask_prev].copy()
                df_1w_prev.index = idx_1w[mask_prev]

    # Si no tenemos 1D para reconstruir semana parcial, devolvemos semanas previas cerradas
    if not isinstance(df_1d_cut, pd.DataFrame) or df_1d_cut.empty:
        return df_1w_prev

    idx_1d = _normalizar_idx_ny(df_1d_cut, "1D")
    if idx_1d is None:
        return df_1w_prev

    mask_sem_act = [d.isocalendar()[:2] == sem_obj for d in idx_1d.date]
    if not any(mask_sem_act):
        return df_1w_prev

    df_sem_act = df_1d_cut.loc[mask_sem_act]
    vela_sem = pd.DataFrame(
        {
            "Open": [float(df_sem_act["Open"].iloc[0])],
            "High": [float(df_sem_act["High"].max())],
            "Low": [float(df_sem_act["Low"].min())],
            "Close": [float(df_sem_act["Close"].iloc[-1])],
            "Volume": [float(df_sem_act["Volume"].sum())],
        },
        index=pd.DatetimeIndex([pd.Timestamp(fecha_objetivo, tz=TZ_NY)]),
    )

    vela_sem = pares.con_volumen(vela_sem, clase)
    if not df_1w_prev.empty:
        base_1w = df_1w_prev[["Open", "High", "Low", "Close", "Volume"]].copy()
        combinado = pd.concat([base_1w, vela_sem])
    else:
        combinado = vela_sem

    combinado = combinado[~combinado.index.duplicated(keep="last")].sort_index()
    combinado["Fecha"] = combinado.index.date
    return YFinanceMultiTimeframeHandler._calcular_indicadores(
        combinado, ventana_rvol=12, reiniciar_vwap_diario=False, clase=clase
    )


# Memoria de recortes ya calculados: el mismo ticker, con los mismos datos base y el mismo
# instante, produce siempre el mismo recorte. Acelera regrabar un rango o moverse por Replay.
_CACHE_RECORTES: "OrderedDict[tuple, dict[str, pd.DataFrame]]" = OrderedDict()
# Cada entrada (un activo en un instante) ocupa unos 3,8 MB: 400 llegaban a ~1,5 GB de memoria.
_MAX_CACHE_RECORTES = 120

_CACHE_INSTANTES: "OrderedDict[tuple, list]" = OrderedDict()
_MAX_CACHE_INSTANTES = 12
_LOCK_CACHE_RECORTES = threading.Lock()
_LOCK_CACHE_INSTANTES = threading.Lock()


def _firma_info_ticker(info: dict) -> tuple:
    """Huella barata de los datos base de un ticker (cambia si llegan velas nuevas o se revisan)."""
    partes = []
    for marco in sorted(str(k) for k in info.keys()):
        df = info.get(marco)
        if not isinstance(df, pd.DataFrame) or df.empty:
            partes.append((marco, 0))
            continue
        ult = df.iloc[-1]
        partes.append(
            (
                marco,
                len(df),
                int(pd.Timestamp(df.index[0]).value),
                int(pd.Timestamp(df.index[-1]).value),
                float(ult.get("Close", float("nan"))),
                float(ult.get("Volume", float("nan"))),
                float(df["Close"].sum()) if "Close" in df.columns else 0.0,
            )
        )
    return tuple(partes)


def _recortar_5m(df_5m_orig, es_intradia: bool, fin_5m_ny: pd.Timestamp, fecha_obj, clase: str = "") -> pd.DataFrame:
    """Velas de 5m hasta el instante (sin fuga futura), con índice en hora NY."""
    df_5m_cut = pd.DataFrame()
    if isinstance(df_5m_orig, pd.DataFrame) and not df_5m_orig.empty:
        idx_5m = _normalizar_idx_ny(df_5m_orig, "5m")
        if idx_5m is not None:
            mask_5m = (
                (idx_5m <= fin_5m_ny)
                if es_intradia
                else (idx_5m < pares.sesion_dia(pd.Timestamp(fecha_obj), clase)[1])
                if clase
                else (pd.Series(idx_5m.date, index=df_5m_orig.index) <= fecha_obj).values
            )
            if mask_5m.any():
                df_5m_cut = df_5m_orig.loc[mask_5m].copy()
                df_5m_cut.index = idx_5m[mask_5m]
                if "Fecha" not in df_5m_cut.columns:
                    df_5m_cut["Fecha"] = df_5m_cut.index.date
    return df_5m_cut


def recortar_5m_en_instante(
    df_5m_orig, instante_ny: pd.Timestamp | str, marco_activo: str = "5m", clase: str = ""
) -> pd.DataFrame | None:
    """Solo la parte de 5m de `recortar_datos_mtf_en_instante` (idéntica), o None si el instante no es válido."""
    ts_ny = _normalizar_ts_ny(instante_ny)
    if ts_ny is None:
        return None
    marco_str = str(marco_activo or "5m")
    es_intradia = marco_str in ("5m", "15m", "1h", "4h")
    return _recortar_5m(df_5m_orig, es_intradia, _fin_vela_intradia(ts_ny, marco_str), ts_ny.date(), clase)


def recortar_datos_mtf_en_instante(
    datos_mtf: dict | None,
    instante_ny: pd.Timestamp | str,
    marco_activo: str = "5m",
) -> dict[str, dict[str, pd.DataFrame]]:
    """Recorta todos los marcos de todos los tickers al instante exacto sin fuga de datos futuros."""
    if not isinstance(datos_mtf, dict) or not datos_mtf:
        return {}

    ts_ny = _normalizar_ts_ny(instante_ny)
    if ts_ny is None:
        return datos_mtf

    marco_str = str(marco_activo or "5m")
    es_intradia = marco_str in ("5m", "15m", "1h", "4h")
    fecha_obj = ts_ny.date()
    fin_5m_ny = _fin_vela_intradia(ts_ny, marco_str)

    salida: dict[str, dict[str, pd.DataFrame]] = {}

    for ticker, info in datos_mtf.items():
        if not isinstance(info, dict):
            continue

        clave_cache = None
        try:
            clave_cache = (str(ticker), _firma_info_ticker(info), int(fin_5m_ny.value), int(ts_ny.value), marco_str)
        except Exception:
            clave_cache = None
        if clave_cache is not None:
            with _LOCK_CACHE_RECORTES:
                guardado = _CACHE_RECORTES.get(clave_cache)
                if guardado is not None:
                    _CACHE_RECORTES.move_to_end(clave_cache)
            if guardado is not None:
                salida[ticker] = {k: v.copy() for k, v in guardado.items()}
                continue

        nuevos: dict[str, pd.DataFrame] = {}
        clase = pares.clase(ticker)

        # 1) Intradía (5m -> reconstruir 15m, 1h, 4h sin fuga de barras futuras)
        df_5m_cut = _recortar_5m(info.get("5m"), es_intradia, fin_5m_ny, fecha_obj, clase)

        nuevos["5m"] = df_5m_cut

        if not df_5m_cut.empty:
            base_ohlcv_5m = df_5m_cut[["Open", "High", "Low", "Close", "Volume"]].copy()
            df_15m_cut, df_1h_cut, df_4h_cut = YFinanceMultiTimeframeHandler.velas_mayores(base_ohlcv_5m, clase)
            if clase:
                # Con la bolsa abierta, las horas del Replay son las suyas: ahí la vela de un par puede ir a medias.
                visto = df_5m_cut.index[-1] + pd.Timedelta(minutes=5)
                df_15m_cut, df_1h_cut, df_4h_cut = (
                    d if d.empty or pares.fin_bloque(d.index[-1], m, clase) <= visto else d.iloc[:-1]
                    for d, m in ((df_15m_cut, 15), (df_1h_cut, 60), (df_4h_cut, 240))
                )

            nuevos["15m"] = (
                YFinanceMultiTimeframeHandler._calcular_indicadores(df_15m_cut, 20, True, clase=clase)
                if not df_15m_cut.empty
                else pd.DataFrame()
            )
            nuevos["1h"] = (
                YFinanceMultiTimeframeHandler._calcular_indicadores(df_1h_cut, 20, True, clase=clase)
                if not df_1h_cut.empty
                else pd.DataFrame()
            )
            nuevos["4h"] = (
                YFinanceMultiTimeframeHandler._calcular_indicadores(df_4h_cut, 20, False, clase=clase)
                if not df_4h_cut.empty
                else pd.DataFrame()
            )
        else:
            nuevos["15m"] = pd.DataFrame()
            nuevos["1h"] = pd.DataFrame()
            nuevos["4h"] = pd.DataFrame()

        # El día de su vela diaria: el de las criptos empieza la tarde de antes en NY.
        dia_obj = pares.dia_de(fin_5m_ny, clase).date() if clase and es_intradia else fecha_obj

        # 2) Diario (1D): en intradía, solo días previos + vela parcial del día hasta fin_5m_ny
        df_1d_orig = info.get("1D")
        df_1d_cut = pd.DataFrame()
        if isinstance(df_1d_orig, pd.DataFrame) and not df_1d_orig.empty:
            idx_1d = _normalizar_idx_ny(df_1d_orig, "1D")
            if idx_1d is not None:
                if es_intradia:
                    mask_prev = idx_1d.date < dia_obj
                    df_1d_prev = df_1d_orig.loc[mask_prev].copy() if mask_prev.any() else pd.DataFrame()
                    if not df_1d_prev.empty:
                        df_1d_prev.index = idx_1d[mask_prev]
                    if not df_5m_cut.empty:
                        df_5m_hoy = (
                            df_5m_cut[df_5m_cut.index >= pares.sesion_dia(pd.Timestamp(dia_obj), clase)[0]]
                            if clase
                            else df_5m_cut[df_5m_cut.index.date == fecha_obj]
                        )
                        df_1d_cut = _agregar_vela_parcial_diaria(df_1d_prev, df_5m_hoy, dia_obj, clase)
                    else:
                        df_1d_cut = df_1d_prev
                else:
                    mask_1d = idx_1d.date <= fecha_obj
                    if mask_1d.any():
                        df_1d_cut = df_1d_orig.loc[mask_1d].copy()
                        df_1d_cut.index = idx_1d[mask_1d]
        nuevos["1D"] = df_1d_cut

        # 3) Semanal (1W): si marco == 1W cortamos directo; si no, semanas cerradas + parcial desde 1D
        df_1w_orig = info.get("1W")
        if marco_str == "1W" and isinstance(df_1w_orig, pd.DataFrame) and not df_1w_orig.empty:
            idx_1w = _normalizar_idx_ny(df_1w_orig, "1W")
            if idx_1w is not None:
                mask_1w = idx_1w.date <= fecha_obj
                if mask_1w.any():
                    df_1w_cut = df_1w_orig.loc[mask_1w].copy()
                    df_1w_cut.index = idx_1w[mask_1w]
                else:
                    df_1w_cut = pd.DataFrame()
            else:
                df_1w_cut = pd.DataFrame()
        else:
            df_1w_cut = _construir_semanal_sin_fuga(df_1w_orig, df_1d_cut, dia_obj, clase)
        nuevos["1W"] = df_1w_cut

        salida[ticker] = nuevos
        if clave_cache is not None:
            copia_cache = {k: v.copy() for k, v in nuevos.items()}
            with _LOCK_CACHE_RECORTES:
                _CACHE_RECORTES[clave_cache] = copia_cache
                while len(_CACHE_RECORTES) > _MAX_CACHE_RECORTES:
                    _CACHE_RECORTES.popitem(last=False)

    return salida
