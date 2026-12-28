"""👻 Vela fantasma de 4️⃣ Gráfico: qué veredicto daría el activo si la vela en curso cerrara a cierto precio.

Añade una vela supuesta detrás de las cerradas que publicó el motor, recalcula los indicadores de ese activo y lo
evalúa a él solo. Todo en memoria: no toca las velas publicadas, el Radar, los avisos ni las señales grabadas.

En 1D y 1W la vela del día o de la semana ya está publicada a medias: la fantasma ocupa su sitio. Lo que lleva sale de
las velas diarias publicadas y de las de 5m de hoy, siempre en horario regular (como las diarias de Yahoo).

Las criptos y las divisas (`clase`, de `nucleo/pares.py`) no siguen el calendario de la bolsa: su vela está en curso a cualquier
hora, también en festivos y, las criptos, en fin de semana.
"""
from __future__ import annotations

import threading
import time
from datetime import datetime, time as dt_time

import numpy as np
import pandas as pd

from market_data import YFinanceMultiTimeframeHandler as _Velas
from nucleo import coinbase, contado, pares, sesion_bolsa
from nucleo.market_service import MarketDataService
from sync_scheduler import TZ_NY, calcular_fin_vela_ny, filtrar_velas_cerradas_intradia

MARCOS_DIAS = ("1D", "1W")
_INTRADIA = ("5m", "15m", "1h", "4h")
# Ventana de RVOL y si el VWAP se reinicia cada día (1D y 1W, como en `descargar_diario_semanal`).
_INDICADORES = {**MarketDataService.CONFIG_INDICADORES_MARCO, "1D": (20, False), "1W": (12, False)}
_MINUTOS = {"5m": 5, "15m": 15, "1h": 60, "4h": 240}
_OHLCV = ["Open", "High", "Low", "Close", "Volume"]
# Tras cerrar una vela, el motor tarda unos segundos en publicarla: mientras, la fantasma sigue siendo esa.
_MARGEN_PUBLICAR_S = 60
_REUTILIZAR_S = 8.0
# (activo, horario extendido) → (último intento, velas, cuándo las dio Yahoo)
_HOY: dict[tuple[str, bool], tuple[float, pd.DataFrame, float]] = {}
_LOCK_HOY = threading.Lock()
# activo → (último intento, velas diarias del último mes)
_DIAS: dict[str, tuple[float, pd.DataFrame]] = {}
_REUTILIZAR_DIAS_S = 300.0
# Con el motor en marcha, la última vela de 5m publicada empezó hace 5 a 10 minutos (y lo que tarde en publicarse).
_ATRASO = pd.Timedelta(minutes=12)
# Sin velas nuevas en este rato, el par está parado aunque sea su horario (p. ej. las divisas en Navidad).
_PARADO = pd.Timedelta(minutes=20)


def solo_cerradas(datos_tk: dict, ahora: datetime, extendido: bool, clase: str = "") -> dict:
    """Velas del activo sin las que aún se están formando (por si se evalúa también la vela abierta)."""
    salida = dict(datos_tk)
    for m in _INTRADIA:
        df = salida.get(m)
        if isinstance(df, pd.DataFrame) and not df.empty:
            salida[m] = filtrar_velas_cerradas_intradia(df, marco=m, ahora_ny=ahora, incluir_extendido=extendido, clase=clase)[0]
    return salida


def _sesion(dia: pd.Timestamp, extendido: bool) -> tuple[pd.Timestamp, pd.Timestamp]:
    """Apertura y cierre (hora NY) de la sesión de la bolsa de ese día."""
    fin = sesion_bolsa.hora_cierre_extendido(dia) if extendido else sesion_bolsa.hora_cierre(dia)
    abre = dt_time(4, 0) if extendido else dt_time(9, 30)
    d = dia.normalize()
    return (
        d + pd.Timedelta(hours=abre.hour, minutes=abre.minute),
        d + pd.Timedelta(hours=min(fin.hour, 20), minutes=fin.minute),
    )


def _abre(dia: pd.Timestamp, clase: str = "") -> bool:
    return pares.abre(dia, clase) if clase else dia.weekday() < 5 and not sesion_bolsa.festivo(dia)


def _dia(ahora, clase: str = "") -> pd.Timestamp:
    """El día de la vela diaria de ahora."""
    return pares.dia_de(ahora, clase) if clase else pd.Timestamp(ahora).tz_convert(TZ_NY).normalize()


def sesion_dia(dia: pd.Timestamp, clase: str = "") -> tuple[pd.Timestamp, pd.Timestamp]:
    """Desde cuándo y hasta cuándo se mueve la vela diaria de ese día."""
    return pares.sesion_dia(dia, clase) if clase else _sesion(dia, False)


def _lunes(dia: pd.Timestamp) -> pd.Timestamp:
    return dia.normalize() - pd.DateOffset(days=dia.weekday())


def _sesiones(inicio: pd.Timestamp, marco: str, clase: str = "") -> list[pd.Timestamp]:
    """Días de bolsa de esa vela: el suyo en 1D, los de su semana en 1W."""
    if marco == "1D":
        return [inicio.normalize()]
    return [d for d in (_lunes(inicio) + pd.DateOffset(days=i) for i in range(7)) if _abre(d, clase)]


def _inicio_dias(ultima: pd.Timestamp, marco: str, ahora: datetime | None, clase: str = "") -> tuple[pd.Timestamp | None, str]:
    if ahora is None:
        if marco == "1W":
            return _lunes(ultima) + pd.DateOffset(days=7), ""
        d = ultima.normalize() + pd.DateOffset(days=1)
        while not _abre(d, clase):
            d += pd.DateOffset(days=1)
        return d, ""
    t = pd.Timestamp(ahora).tz_convert(TZ_NY)
    hoy = _dia(t, clase)
    if marco == "1D":
        if abierta(t, clase):
            return hoy, ""
        return None, pares.parado_texto(clase) if clase else "La bolsa está cerrada: no hay ninguna vela en curso."
    dias = _sesiones(hoy, marco, clase)
    if dias and sesion_dia(dias[0], clase)[0] <= t < sesion_dia(dias[-1], clase)[1]:
        return _lunes(hoy), ""
    if clase:
        return None, pares.parado_texto(clase)
    return None, "La semana ya cerró: la siguiente vela empieza cuando abra la bolsa."


def fin_vela(inicio: pd.Timestamp, marco: str, extendido: bool, clase: str = "") -> pd.Timestamp:
    """Cuándo cierra esa vela, en cualquier marco."""
    if marco in MARCOS_DIAS:
        return sesion_dia(_sesiones(inicio, marco, clase)[-1], clase)[1]
    return calcular_fin_vela_ny(inicio, marco, incluir_extendido=extendido, clase=clase)


def texto_horario(inicio: pd.Timestamp, fin: pd.Timestamp, marco: str) -> str:
    """«10:00–10:05», «del 23/12» o «del 21/12 al 24/12»."""
    if marco == "1D":
        return f"del {inicio:%d/%m}"
    return f"del {inicio:%d/%m} al {fin:%d/%m}" if marco == "1W" else f"{inicio:%H:%M}–{fin:%H:%M}"


def abierta(ahora: datetime | None, clase: str = "") -> bool:
    """¿Está la sesión regular en marcha? En criptos y divisas, ¿se mueven ahora?"""
    if ahora is None:
        return False
    t = pd.Timestamp(ahora).tz_convert(TZ_NY)
    dia = _dia(t, clase)
    abre, cierra = sesion_dia(dia, clase)
    return _abre(dia, clase) and abre <= t < cierra


def por_delante(marco: str, inicio: pd.Timestamp, ahora: datetime | None, clase: str = "") -> tuple[pd.Timestamp | None, int]:
    """Lo que le falta a una vela de 1D o 1W: (cierre de hoy si la bolsa está abierta, sesiones enteras después)."""
    dias = _sesiones(inicio, marco, clase)
    if ahora is None:
        return None, len(dias)
    t = pd.Timestamp(ahora).tz_convert(TZ_NY)
    despues = sum(sesion_dia(d, clase)[0] > t for d in dias)
    return (sesion_dia(_dia(t, clase), clase)[1] if abierta(t, clase) else None), despues


def parte_que_queda(marco: str, inicio: pd.Timestamp, ahora: datetime | None, clase: str = "") -> float:
    """Qué parte del tiempo de bolsa de esa vela de 1D o 1W queda por delante (1 = entera)."""
    if ahora is None:
        return 1.0
    t = pd.Timestamp(ahora)
    tramos = [sesion_dia(d, clase) for d in _sesiones(inicio, marco, clase)]
    total = sum((c - a).total_seconds() for a, c in tramos)
    return sum(max(0.0, (c - max(a, t)).total_seconds()) for a, c in tramos) / total


def _inicio_par(ultima: pd.Timestamp, minutos: int, ahora: datetime | None, clase: str) -> tuple[pd.Timestamp | None, str]:
    """`inicio_vela` de una cripto o divisa en los marcos intradía: a las horas en punto, todo el día."""
    if ahora is None:
        ini = pares.fin_bloque(ultima, minutos, clase)
        return (None, pares.parado_texto(clase)) if pares.descansa(ini, clase) else (ini, "")
    t = pd.Timestamp(ahora).tz_convert(TZ_NY)
    if pares.descansa(t, clase):
        return None, pares.parado_texto(clase)
    ini = pares.inicio_bloque(t, minutos, clase)
    anterior = pares.inicio_bloque(ini - pd.Timedelta(seconds=1), minutos, clase)
    if (t - ini).total_seconds() < _MARGEN_PUBLICAR_S and ultima < anterior and not pares.descansa(anterior, clase):
        ini = anterior
    return ini, ""


def inicio_vela(
    ultima: pd.Timestamp, marco: str, ahora: datetime | None, extendido: bool, clase: str = ""
) -> tuple[pd.Timestamp | None, str]:
    """(inicio de la vela en curso, motivo si no hay). `ahora=None` (Replay): la siguiente a la última visible."""
    if marco in MARCOS_DIAS:
        return _inicio_dias(pd.Timestamp(ultima).tz_convert(TZ_NY), marco, ahora, clase)
    dur = pd.Timedelta(minutes=_MINUTOS[marco])
    ultima = pd.Timestamp(ultima).tz_convert(TZ_NY)
    if clase:
        return _inicio_par(ultima, _MINUTOS[marco], ahora, clase)
    if ahora is None:
        ini = ultima + dur
        _, cierra = _sesion(ultima, extendido)
        return (ini, "") if ini < cierra else (None, "Es la última vela de esa sesión.")
    t = pd.Timestamp(ahora).tz_convert(TZ_NY)
    abre, cierra = _sesion(t, extendido)
    if not _abre(t) or t < abre or t >= cierra + pd.Timedelta(seconds=_MARGEN_PUBLICAR_S):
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
        # De un par, varios días y todas sus horas: puede que el motor lleve todo el fin de semana sin descargar.
        clase = pares.clase(ticker)
        # 🪙 Las criptos, de Coinbase; si no está o no responde, de Yahoo.
        crudo = coinbase.velas_5m(ticker, 5) if clase == pares.CRIPTO else None
        if crudo is None or crudo.empty:
            crudo = yf.Ticker(pares.yahoo(ticker)).history(
                period="5d" if clase else "1d", interval="5m", prepost=bool(extendido), auto_adjust=True, actions=False, timeout=8
            )
            crudo = contado.mezclar(ticker, contado.ajustar(ticker, crudo), "5d" if clase else "1d")
        df = _Velas._preparar_intradia(crudo, usar_prepost=extendido, recortar=not clase)
        df = pares.con_volumen(df, clase)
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


def _leer_dias(ticker: str) -> pd.DataFrame:
    """Las velas diarias del último mes de un par, leídas cada pocos minutos."""
    import yfinance as yf

    with _LOCK_HOY:
        guardado = _DIAS.get(ticker)
    if guardado is not None and time.monotonic() - guardado[0] < _REUTILIZAR_DIAS_S:
        return guardado[1]
    try:
        crudo = coinbase.velas_dia(ticker, 31) if pares.clase(ticker) == pares.CRIPTO else None
        if crudo is None or crudo.empty:
            crudo = contado.ajustar(ticker, yf.Ticker(pares.yahoo(ticker)).history(period="1mo", interval="1d", auto_adjust=True, actions=False, timeout=8))
        df = _Velas.con_diarias(ticker, crudo[_OHLCV].astype(float).dropna(), "1mo")
        df.index = pd.DatetimeIndex([pd.Timestamp(d.date()) for d in df.index]).tz_localize(TZ_NY)
        df = pares.con_volumen(df, pares.clase(ticker))
    except Exception:
        df = pd.DataFrame() if guardado is None else guardado[1]
    with _LOCK_HOY:
        _DIAS[ticker] = (time.monotonic(), df)
    return df


def _sumar_velas(df: pd.DataFrame, nuevas: pd.DataFrame, marco: str) -> pd.DataFrame:
    """Las publicadas con las nuevas detrás (o en su sitio, si ya estaban), con los indicadores al día."""
    nuevas = nuevas[nuevas.index >= df.index[-1]] if len(nuevas) else nuevas
    return _anexar(df[df.index < nuevas.index[0]], nuevas, marco) if len(nuevas) else df


def atrasadas(datos_tk: dict | None, ahora: datetime | None, clase: str = "") -> bool:
    """¿Lleva el motor un rato sin publicar velas nuevas de ese activo?"""
    df5 = (datos_tk or {}).get("5m")
    if ahora is None or not isinstance(df5, pd.DataFrame) or df5.empty:
        return ahora is not None
    # Las de los futuros ya llegan de Yahoo con unos 10 minutos de retraso.
    return pd.Timestamp(ahora) - df5.index[-1] > (_ATRASO * 2 if pares.es_futuro(clase) else _ATRASO)


def al_dia(ticker: str, datos_tk: dict, marco: str, ahora: datetime | None, extendido: bool) -> dict:
    """Las velas de una cripto o divisa con las cerradas que faltan desde la última publicación.

    Con el motor apagado o sin haber publicado aún. En los demás activos, o si están al día, devuelve lo mismo. Solo en
    memoria: ni el Radar ni los avisos cambian."""
    clase = pares.clase(ticker)
    if not clase or not atrasadas(datos_tk, ahora, clase):
        return datos_tk
    salida = dict(datos_tk)
    if marco in MARCOS_DIAS:
        d1 = datos_tk.get("1D")
        dias = _leer_dias(ticker)
        if isinstance(d1, pd.DataFrame) and not d1.empty and not dias.empty:
            salida["1D"] = _sumar_velas(d1, dias, "1D")
        return salida
    df5 = datos_tk.get("5m")
    hoy = leer_hoy(ticker, extendido)[0]
    if not isinstance(df5, pd.DataFrame) or df5.empty or hoy.empty:
        return datos_tk
    ahora = pd.Timestamp(pares.hora_de_datos(hoy, ahora, clase))
    hoy = hoy[hoy.index + pd.Timedelta(minutes=5) <= ahora]
    salida["5m"] = _sumar_velas(df5, hoy, "5m")
    for m, armadas in zip(("15m", "1h", "4h"), _Velas.velas_mayores(salida["5m"][_OHLCV].tail(2000), clase)):
        df = datos_tk.get(m)
        if isinstance(df, pd.DataFrame) and not df.empty:
            salida[m] = _sumar_velas(df, armadas[[fin_vela(t, m, extendido, clase) <= ahora for t in armadas.index]], m)
    return salida


def se_mueve(velas: pd.DataFrame | None, ahora: datetime, clase: str = "") -> bool:
    """¿Hay velas de la sesión de ahora? Un par sin velas recientes está parado."""
    if velas is None or velas.empty or not abierta(ahora, clase):
        return False
    ultima = velas.index[-1]
    return ultima >= sesion_dia(_dia(ahora, clase), clase)[0] and (not clase or pd.Timestamp(ahora) - ultima < _PARADO)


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


def _juntar(velas: pd.DataFrame) -> dict:
    return {
        "open": float(velas["Open"].iloc[0]),
        "high": float(velas["High"].max()),
        "low": float(velas["Low"].min()),
        "close": float(velas["Close"].iloc[-1]),
        "volume": float(velas["Volume"].sum()),
    }


def en_curso_dias(datos_tk: dict, marco: str, inicio: pd.Timestamp, ahora: datetime, hoy5: pd.DataFrame | None,
                  clase: str = "") -> dict | None:
    """Lo que lleva la vela de 1D o 1W: sus días ya publicados y, en el de hoy, lo que añadan las velas de 5m (`hoy5`)."""
    hoy = _dia(ahora, clase)
    d1 = datos_tk.get("1D")
    if isinstance(d1, pd.DataFrame) and not d1.empty:
        dias = d1.loc[(d1.index >= inicio) & (d1.index <= hoy), _OHLCV].astype(float).dropna()
    else:
        dias = pd.DataFrame(columns=_OHLCV, index=pd.DatetimeIndex([], tz=TZ_NY), dtype=float)
    if isinstance(hoy5, pd.DataFrame) and not hoy5.empty and hoy >= inicio:
        abre, cierra = sesion_dia(hoy, clase)
        de_hoy = hoy5.loc[(hoy5.index >= abre) & (hoy5.index < cierra), _OHLCV].astype(float).dropna()
        if not de_hoy.empty:
            v = _juntar(de_hoy)
            if len(dias) and dias.index[-1] >= hoy:
                pub = dias.iloc[-1]
                # Cerrada la bolsa manda el cierre oficial, que es el de la vela diaria.
                cierre = v["close"] if abierta(ahora, clase) else float(pub["Close"])
                v = {"open": float(pub["Open"]), "high": max(v["high"], float(pub["High"])), "low": min(v["low"], float(pub["Low"])),
                     "close": cierre, "volume": max(v["volume"], float(pub["Volume"]))}
            if clase == pares.DIVISA:
                v["volume"] = 1.0  # como las publicadas (`pares.con_volumen`)
            dias = pd.concat([dias[dias.index < hoy], pd.DataFrame([list(v.values())], columns=_OHLCV, index=pd.DatetimeIndex([hoy]))])
    return _juntar(dias) if len(dias) else None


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
        if pares.clase(ticker) == pares.DIVISA:
            vol = 1.0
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
    ventana, reinicia = _INDICADORES[marco]
    nuevo = pd.concat([df[_OHLCV], filas[_OHLCV]]).astype(float)
    # Criptos, divisas y futuros, con su propia confluencia (`pares.confluencia`), como las publicadas.
    return _Velas._calcular_indicadores(nuevo, ventana_rvol=ventana, reiniciar_vwap_diario=reinicia, clase=df.attrs.get("clase", ""))


def _fila(vela: dict, inicio: pd.Timestamp) -> pd.DataFrame:
    return pd.DataFrame(
        [[vela["open"], vela["high"], vela["low"], vela["close"], vela["volume"]]],
        columns=_OHLCV, index=pd.DatetimeIndex([inicio]),
    )


def _con_vela_dias(datos_tk: dict, marco: str, inicio: pd.Timestamp, vela: dict, clase: str = "") -> dict:
    """La vela de 1D o 1W en el sitio de la publicada; la del día, también dentro de su semana."""
    fila, df = _fila(vela, inicio), datos_tk[marco]
    salida = {**datos_tk, marco: _anexar(df[df.index < inicio], fila, marco)}
    semanal = datos_tk.get("1W")
    if marco == "1D" and isinstance(semanal, pd.DataFrame) and not semanal.empty:
        lunes = _lunes(inicio)
        semana = _juntar(pd.concat([df.loc[(df.index >= lunes) & (df.index < inicio), _OHLCV], fila]))
        if clase == pares.DIVISA:
            semana["volume"] = 1.0
        salida["1W"] = _anexar(semanal[semanal.index < lunes], _fila(semana, lunes), "1W")
    return salida


def con_vela(datos_tk: dict, marco: str, inicio: pd.Timestamp, vela: dict, extendido: bool = False,
             reales_5m: pd.DataFrame | None = None, clase: str = "") -> dict:
    """Velas del activo con la fantasma puesta en `marco`, en 5m y en los marcos cuya vela se completa con ella.

    `reales_5m`: las de 5m que lleva esa vela en Yahoo. Sin ellas (Replay, Yahoo caído) se supone una al final.
    """
    if marco in MARCOS_DIAS:
        return _con_vela_dias(datos_tk, marco, inicio, vela, clase)
    fin = fin_vela(inicio, marco, extendido, clase)
    fila = _fila(vela, inicio)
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
    # Las de 4h de un par pueden empezar la noche anterior.
    dia5 = nuevo5[nuevo5.index >= inicio.normalize() - pd.Timedelta(days=1 if clase else 0)][_OHLCV]
    for m, armadas in zip(("15m", "1h", "4h"), _Velas.velas_mayores(dia5, clase)):
        df = datos_tk.get(m)
        if m == marco or not isinstance(df, pd.DataFrame) or df.empty:
            continue
        nuevas = armadas[[t > df.index[-1] and fin_vela(t, m, extendido, clase) <= fin for t in armadas.index]]
        if len(nuevas):
            salida[m] = _anexar(df, nuevas, m)
    return salida


def velas_con_cierre(ctx, precio: float) -> tuple[dict, dict]:
    """(la vela en curso cerrando en `precio`, las velas del activo con ella puesta).

    `ctx`: lo que prepara `api.rutas.grafico._preparar_activo`."""
    clase = pares.clase(ctx.tk)
    if ctx.marco in MARCOS_DIAS:
        lleva = ctx.real["volume"]
        volumen = lleva + ctx.habitual * parte_que_queda(ctx.marco, ctx.inicio, ctx.ahora, clase) if lleva > 0 else ctx.habitual
    else:
        volumen = volumen_al_cierre(ctx.real["volume"], ctx.habitual, ctx.inicio, ctx.fin, ctx.ahora)
    if clase == pares.DIVISA:
        volumen = ctx.habitual  # Sin volumen real, todas las velas pesan lo mismo.
    vela = {
        "open": ctx.real["open"],
        "high": max(ctx.real["high"], precio),
        "low": min(ctx.real["low"], precio),
        "close": precio,
        "volume": volumen,
    }
    reales = None
    if ctx.hoy is not None:
        reales = reales_de_5m(ctx.tk, ctx.inicio, ctx.fin, ctx.ahora, ctx.extendido, ctx.datos_tk["5m"], precio, ctx.hoy)
    return vela, con_vela(ctx.datos_tk, ctx.marco, ctx.inicio, vela, ctx.extendido, reales, clase)


def referencia_al_dia(datos_spy: dict, marco: str, inicio: pd.Timestamp, ahora: datetime | None = None) -> dict:
    """SPY con su vela en curso (lo que llevan sus velas de 5m): la fuerza del activo se compara en el mismo tramo."""
    df, df5 = (datos_spy or {}).get(marco), (datos_spy or {}).get("5m")
    if marco == "5m" or not isinstance(df, pd.DataFrame) or df.empty or not isinstance(df5, pd.DataFrame):
        return datos_spy
    if marco in MARCOS_DIAS:
        vela = en_curso_dias(datos_spy, marco, inicio, ahora, df5) if ahora is not None else None
        return datos_spy if vela is None else {**datos_spy, marco: _anexar(df[df.index < inicio], _fila(vela, inicio), marco)}
    dentro = df5[df5.index >= inicio]
    if dentro.empty or df.index[-1] >= inicio:
        return datos_spy
    return {**datos_spy, marco: _anexar(df, _fila(_juntar(dentro), inicio), marco)}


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
