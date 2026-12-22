"""👻 Vela fantasma de 4️⃣ Gráfico: qué veredicto daría el activo si la vela en curso cerrara a cierto precio.

Añade una vela supuesta detrás de las cerradas que publicó el motor, recalcula los indicadores de ese activo y lo
evalúa a él solo. Todo en memoria: no toca las velas publicadas, el Radar, los avisos ni las señales grabadas.
"""
from __future__ import annotations

import threading
import time
from datetime import datetime, time as dt_time

import numpy as np
import pandas as pd

from market_data import YFinanceMultiTimeframeHandler as _Velas
from nucleo import sesion_bolsa
from nucleo.market_service import MarketDataService
from sync_scheduler import TZ_NY, calcular_fin_vela_ny, filtrar_velas_cerradas_intradia

MARCOS = ("5m", "15m", "1h", "4h")
_MINUTOS = {"5m": 5, "15m": 15, "1h": 60, "4h": 240}
_OHLCV = ["Open", "High", "Low", "Close", "Volume"]
# Tras cerrar una vela, el motor tarda unos segundos en publicarla: mientras, la fantasma sigue siendo esa.
_MARGEN_PUBLICAR_S = 60
_REUTILIZAR_S = 8.0
# (activo, horario extendido) → (último intento, velas, cuándo las dio Yahoo)
_HOY: dict[tuple[str, bool], tuple[float, pd.DataFrame, float]] = {}
_LOCK_HOY = threading.Lock()


def solo_cerradas(datos_tk: dict, ahora: datetime, extendido: bool) -> dict:
    """Velas del activo sin las que aún se están formando (por si se evalúa también la vela abierta)."""
    salida = dict(datos_tk)
    for m in MARCOS:
        df = salida.get(m)
        if isinstance(df, pd.DataFrame) and not df.empty:
            salida[m] = filtrar_velas_cerradas_intradia(df, marco=m, ahora_ny=ahora, incluir_extendido=extendido)[0]
    return salida


def _sesion(dia: pd.Timestamp, extendido: bool) -> tuple[pd.Timestamp, pd.Timestamp]:
    """Apertura y cierre (hora NY) de la sesión de ese día."""
    fin = sesion_bolsa.hora_cierre_extendido(dia) if extendido else sesion_bolsa.hora_cierre(dia)
    abre = dt_time(4, 0) if extendido else dt_time(9, 30)
    d = dia.normalize()
    return (
        d + pd.Timedelta(hours=abre.hour, minutes=abre.minute),
        d + pd.Timedelta(hours=min(fin.hour, 20), minutes=fin.minute),
    )


def inicio_vela(ultima: pd.Timestamp, marco: str, ahora: datetime | None, extendido: bool) -> tuple[pd.Timestamp | None, str]:
    """(inicio de la vela en curso, motivo si no hay). `ahora=None` (Replay): la siguiente a la última visible."""
    dur = pd.Timedelta(minutes=_MINUTOS[marco])
    ultima = pd.Timestamp(ultima).tz_convert(TZ_NY)
    if ahora is None:
        ini = ultima + dur
        _, cierra = _sesion(ultima, extendido)
        return (ini, "") if ini < cierra else (None, "Es la última vela de esa sesión.")
    t = pd.Timestamp(ahora).tz_convert(TZ_NY)
    abre, cierra = _sesion(t, extendido)
    if t.weekday() >= 5 or sesion_bolsa.festivo(t) or t < abre or t >= cierra + pd.Timedelta(seconds=_MARGEN_PUBLICAR_S):
        return None, "La bolsa está cerrada: no hay ninguna vela en curso."
    base = t.normalize() + pd.Timedelta(hours=9, minutes=30)
    ini = base + dur * int((t - base) // dur)
    anterior = ini - dur
    if (t - ini).total_seconds() < _MARGEN_PUBLICAR_S and ultima < anterior and anterior + dur > abre:
        ini = anterior
    return (ini, "") if ini < cierra else (None, "La sesión ya terminó: no hay ninguna vela en curso.")


def leer_hoy(ticker: str, extendido: bool) -> tuple[pd.DataFrame, float]:
    """(velas de 5m de hoy de ese activo según Yahoo, segundos desde que las dio). Mientras mueves el precio se reutilizan unos segundos; si Yahoo
    falla, sigue lo último que dio."""
    import yfinance as yf

    clave = (ticker, bool(extendido))
    with _LOCK_HOY:
        guardado = _HOY.get(clave)
        if guardado is not None and time.monotonic() - guardado[0] < _REUTILIZAR_S:
            return guardado[1], time.monotonic() - guardado[2]
    try:
        crudo = yf.Ticker(ticker).history(
            period="1d", interval="5m", prepost=bool(extendido), auto_adjust=True, actions=False, timeout=8
        )
        df = _Velas._preparar_intradia(crudo, usar_prepost=extendido)
    except Exception:
        df = pd.DataFrame()
    ahora = leido = time.monotonic()
    if df.empty and guardado is not None:
        df, leido = guardado[1], guardado[2]
    with _LOCK_HOY:
        _HOY[clave] = (ahora, df, leido)
        while len(_HOY) > 200:
            _HOY.pop(next(iter(_HOY)))
    return df, ahora - leido


def vela_en_vivo(ticker: str, inicio: pd.Timestamp, fin: pd.Timestamp, extendido: bool,
                 leidas: tuple[pd.DataFrame, float] | None = None) -> dict | None:
    """Lo que Yahoo lleva de la vela en curso de ese activo (`leidas`: lo que ya dio `leer_hoy`). None si aún no la trae."""
    df, antiguedad = leidas or leer_hoy(ticker, extendido)
    if df.empty:
        return None
    df = df[(df.index >= inicio) & (df.index < fin)]
    if df.empty:
        return None
    return {
        "open": float(df["Open"].iloc[0]),
        "high": float(df["High"].max()),
        "low": float(df["Low"].min()),
        "close": float(df["Close"].iloc[-1]),
        "volume": float(df["Volume"].sum()),
        "antiguedad_seg": antiguedad,
    }


def velas_de_hoy(ticker: str, extendido: bool) -> pd.DataFrame:
    """Velas de 5m de hoy del activo según Yahoo (las últimas leídas, si son de hace unos segundos)."""
    return leer_hoy(ticker, extendido)[0]


def reales_de_5m(ticker: str, inicio: pd.Timestamp, fin: pd.Timestamp, ahora: datetime, extendido: bool, df5: pd.DataFrame,
                 cierre: float, hoy: pd.DataFrame | None = None) -> pd.DataFrame:
    """Las velas de 5m que lleva la vela en curso en Yahoo; la última, cerrando en `cierre` y con su volumen estimado.

    `hoy`: las velas de hoy ya leídas, para que un barrido use las mismas en todos sus precios."""
    df = leer_hoy(ticker, extendido)[0] if hoy is None else hoy
    if df.empty:
        return df
    df = df.loc[(df.index >= inicio) & (df.index < fin), _OHLCV].astype(float)
    if not df.empty:
        t = df.index[-1]
        vol = volumen_al_cierre(float(df["Volume"].iloc[-1]), volumen_habitual(df5[df5.index < t], t, "5m"), t, t + pd.Timedelta(minutes=5), ahora)
        ult = df.iloc[-1]
        df.iloc[-1] = [ult["Open"], max(ult["High"], cierre), min(ult["Low"], cierre), cierre, vol]
    return df


def volumen_al_cierre(llevado: float, habitual: float, inicio: pd.Timestamp, fin: pd.Timestamp, ahora: datetime | None) -> float:
    """Volumen con el que cerraría la vela: el que lleva más el habitual de esa hora por el tiempo que le queda."""
    if ahora is None or llevado <= 0:
        return habitual
    queda = (fin - pd.Timestamp(ahora)).total_seconds() / max(1.0, (fin - inicio).total_seconds())
    return llevado + habitual * min(1.0, max(0.0, queda))


def volumen_habitual(df: pd.DataFrame, inicio: pd.Timestamp, marco: str) -> float:
    """Volumen medio de esa misma franja horaria en las últimas 20 sesiones (o de las últimas velas si no hay)."""
    vol = pd.to_numeric(df["Volume"], errors="coerce").fillna(0.0)
    idx = df.index.tz_convert(TZ_NY)
    franja = vol[(idx.hour == inicio.hour) & (idx.minute == inicio.minute)].tail(20)
    if len(franja) >= 2 and float(franja.mean()) > 0:
        return float(franja.mean())
    return float(vol.tail(78 if marco == "5m" else 20).mean() or 0.0)


def _anexar(df: pd.DataFrame, filas: pd.DataFrame, marco: str) -> pd.DataFrame:
    ventana, reinicia = MarketDataService.CONFIG_INDICADORES_MARCO[marco]
    nuevo = pd.concat([df[_OHLCV], filas[_OHLCV]]).astype(float)
    return _Velas._calcular_indicadores(nuevo, ventana_rvol=ventana, reiniciar_vwap_diario=reinicia)


def con_vela(datos_tk: dict, marco: str, inicio: pd.Timestamp, vela: dict, extendido: bool = False,
             reales_5m: pd.DataFrame | None = None) -> dict:
    """Velas del activo con la fantasma puesta en `marco`, en 5m y en los marcos cuya vela se completa con ella.

    `reales_5m`: las de 5m que lleva esa vela en Yahoo. Sin ellas (Replay, Yahoo caído) se supone una al final.
    """
    fin = calcular_fin_vela_ny(inicio, marco, incluir_extendido=extendido)
    fila = pd.DataFrame(
        [[vela["open"], vela["high"], vela["low"], vela["close"], vela["volume"]]],
        columns=_OHLCV, index=pd.DatetimeIndex([inicio]),
    )
    salida = dict(datos_tk)
    df_m = datos_tk[marco]
    salida[marco] = _anexar(df_m[df_m.index < inicio], fila, marco)

    df5 = datos_tk.get("5m")
    if not isinstance(df5, pd.DataFrame) or df5.empty:
        return salida
    df5 = df5[df5.index < fin]
    if marco == "5m":
        nuevo5 = salida["5m"]
    elif reales_5m is not None and not reales_5m.empty:
        nuevo5 = salida["5m"] = _anexar(df5[df5.index < inicio], reales_5m, "5m")
    else:
        # Lo que falta de la vela, en una sola de 5m al final: así su cierre también es el precio supuesto.
        ini5 = fin - pd.Timedelta(minutes=5)
        df5 = df5[df5.index < ini5]
        dentro = df5[df5.index >= inicio]
        abre = float(dentro["Close"].iloc[-1]) if len(dentro) else vela["open"]
        alto = vela["high"] if not len(dentro) or vela["high"] > float(dentro["High"].max()) else max(abre, vela["close"])
        bajo = vela["low"] if not len(dentro) or vela["low"] < float(dentro["Low"].min()) else min(abre, vela["close"])
        if len(dentro) and dentro.index[-1] + pd.Timedelta(minutes=5) >= ini5:
            falta = max(0.0, vela["volume"] - float(dentro["Volume"].sum()))
        else:
            # Queda más de una vela de 5m por delante: cargarle todo su volumen a la última dispararía el RVOL.
            falta = volumen_habitual(df5, ini5, "5m")
        nuevo5 = _anexar(
            df5,
            pd.DataFrame([[abre, max(alto, abre), min(bajo, abre), vela["close"], falta]], columns=_OHLCV,
                         index=pd.DatetimeIndex([ini5])),
            "5m",
        )
        salida["5m"] = nuevo5

    # Otros marcos intradía: sus velas que terminan de cerrar justo con la fantasma.
    dia5 = nuevo5[nuevo5.index >= inicio.normalize()][_OHLCV]
    velas_1h = _Velas._remuestrear_intradia(dia5, "60min")
    armadas_de = {
        "15m": _Velas._remuestrear_intradia(dia5, "15min"), "1h": velas_1h, "4h": _Velas._remuestrear_4h(velas_1h),
    }
    for m, armadas in armadas_de.items():
        df = datos_tk.get(m)
        if m == marco or not isinstance(df, pd.DataFrame) or df.empty:
            continue
        nuevas = armadas[[t > df.index[-1] and calcular_fin_vela_ny(t, m, incluir_extendido=extendido) <= fin for t in armadas.index]]
        if len(nuevas):
            salida[m] = _anexar(df, nuevas, m)
    return salida


def velas_con_cierre(ctx, precio: float) -> tuple[dict, dict]:
    """(la vela en curso cerrando en `precio`, las velas del activo con ella puesta).

    `ctx`: lo que prepara `api.rutas.grafico._preparar_activo`."""
    vela = {
        "open": ctx.real["open"],
        "high": max(ctx.real["high"], precio),
        "low": min(ctx.real["low"], precio),
        "close": precio,
        "volume": volumen_al_cierre(ctx.real["volume"], ctx.habitual, ctx.inicio, ctx.fin, ctx.ahora),
    }
    reales = None
    if ctx.hoy is not None:
        reales = reales_de_5m(ctx.tk, ctx.inicio, ctx.fin, ctx.ahora, ctx.extendido, ctx.datos_tk["5m"], precio, ctx.hoy)
    return vela, con_vela(ctx.datos_tk, ctx.marco, ctx.inicio, vela, ctx.extendido, reales)


def referencia_al_dia(datos_spy: dict, marco: str, inicio: pd.Timestamp) -> dict:
    """SPY con su vela en curso (lo que llevan sus velas de 5m): la fuerza del activo se compara en el mismo tramo."""
    df, df5 = (datos_spy or {}).get(marco), (datos_spy or {}).get("5m")
    if marco == "5m" or not isinstance(df, pd.DataFrame) or df.empty or not isinstance(df5, pd.DataFrame):
        return datos_spy
    dentro = df5[df5.index >= inicio]
    if dentro.empty or df.index[-1] >= inicio:
        return datos_spy
    fila = pd.DataFrame(
        [[dentro["Open"].iloc[0], dentro["High"].max(), dentro["Low"].min(), dentro["Close"].iloc[-1], dentro["Volume"].sum()]],
        columns=_OHLCV, index=pd.DatetimeIndex([inicio]),
    )
    return {**datos_spy, marco: _anexar(df, fila, marco)}


def tablero(params_m: dict, estado_ui: dict, datos_mtf: dict, ticker: str, datos_tk: dict) -> tuple:
    """(asesor, cuadro de estrategias de una sola fila: la del activo con esas velas; None si no se puede evaluar)."""
    datos = {tk: datos_mtf[tk] for tk in ("SPY",) if tk in datos_mtf}
    datos[ticker] = datos_tk
    asesor, _, cuadro = MarketDataService.construir_advisor_y_tableros(
        params={**params_m, "tickers": [ticker]}, datos_mtf=datos, estado_ui=dict(estado_ui)
    )
    return asesor, (cuadro if isinstance(cuadro, pd.DataFrame) and not cuadro.empty else None)


def evaluar(params_m: dict, estado_ui: dict, datos_mtf: dict, ticker: str, datos_tk: dict) -> dict | None:
    """La fila de `tablero` como diccionario (None si no se puede evaluar)."""
    _, cuadro = tablero(params_m, estado_ui, datos_mtf, ticker, datos_tk)
    return None if cuadro is None else fila_de(cuadro)


def fila_de(cuadro: pd.DataFrame) -> dict:
    return {k: (None if isinstance(v, float) and not np.isfinite(v) else v) for k, v in cuadro.iloc[0].to_dict().items()}


def falta_confirmar(params_m: dict, fila: dict) -> bool:
    """El puntaje alcanza el umbral, pero la señal espera a otra vela por «confirmación de entrada»."""
    try:
        return (
            str(fila.get("Veredicto")).startswith("ESPERAR / NEUTRAL")
            and bool(params_m.get("confirmacion_entrada_activa"))
            and int(params_m.get("confirmacion_entrada_velas") or 1) > 1
            and abs(float(fila.get("Score_Total"))) >= float(params_m.get("umbral_veredicto") or 7.0)
        )
    except (TypeError, ValueError):
        return False
