from __future__ import annotations

from datetime import datetime, time as dt_time
from zoneinfo import ZoneInfo

import pandas as pd


TZ_NY = ZoneInfo("America/New_York")

DURACION_MARCO_MIN: dict[str, int] = {
    "5m": 5,
    "15m": 15,
    "1h": 60,
    "4h": 240,
}


def asegurar_hora_ny(ahora: datetime | pd.Timestamp | None = None) -> datetime:
    """Devuelve un datetime consciente de zona horaria en America/New_York."""
    if ahora is None:
        return datetime.now(TZ_NY)
    if isinstance(ahora, pd.Timestamp):
        ts = ahora
        if ts.tzinfo is None:
            ts = ts.tz_localize(TZ_NY)
        else:
            ts = ts.tz_convert(TZ_NY)
        return ts.to_pydatetime()
    if ahora.tzinfo is None:
        return ahora.replace(tzinfo=TZ_NY)
    return ahora.astimezone(TZ_NY)


def normalizar_timestamp_ny(ts: object) -> pd.Timestamp | None:
    """Convierte un timestamp a pd.Timestamp en America/New_York o None si es inválido."""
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


def es_mercado_abierto_ny(
    ahora_ny: datetime | pd.Timestamp | None = None,
    incluir_extendido: bool = False,
) -> bool:
    """Indica si el mercado de EE. UU. está en ventana operativa (incluye 5m de gracia post-cierre)."""
    dt_ny = asegurar_hora_ny(ahora_ny)
    if dt_ny.weekday() >= 5:
        return False
    from nucleo import sesion_bolsa

    if sesion_bolsa.festivo(dt_ny):
        return False
    hora = dt_ny.time()
    # 16:00 / 20:00 un día normal; antes si la bolsa cierra temprano.
    if incluir_extendido:
        fin = sesion_bolsa.hora_cierre_extendido(dt_ny)
        return dt_time(4, 0) <= hora < fin.replace(minute=fin.minute + 5)
    fin = sesion_bolsa.hora_cierre(dt_ny)
    return dt_time(9, 30) <= hora < fin.replace(minute=fin.minute + 5)


def calcular_slot_sincronizacion(
    ahora_epoch: float,
    intervalo_seg: int = 300,
    buffer_seg: int = 15,
) -> int:
    """
    Calcula el bloque temporal alineado al reloj con desplazamiento post-cierre.

    Con intervalo=300 y buffer=15, el bloque avanza exactamente en :00:15, :05:15, :10:15, etc.
    """
    intervalo = max(1, int(intervalo_seg))
    buffer = max(0, min(int(buffer_seg), intervalo - 1))
    return int((float(ahora_epoch) - buffer) // intervalo)


def proximo_cierre_epoch(
    ahora_epoch: float,
    intervalo_seg: int = 300,
    buffer_seg: int = 15,
) -> float:
    """Devuelve el epoch exacto de la próxima sincronización alineada (:00+buf, :05+buf, ...)."""
    intervalo = max(1, int(intervalo_seg))
    buffer = max(0, min(int(buffer_seg), intervalo - 1))
    slot_actual = calcular_slot_sincronizacion(ahora_epoch, intervalo, buffer)
    return float((slot_actual + 1) * intervalo + buffer)


def segundos_hasta_proximo_cierre(
    ahora_epoch: float,
    intervalo_seg: int = 300,
    buffer_seg: int = 15,
) -> float:
    """Segundos restantes hasta el próximo cierre de bloque + margen de gracia."""
    objetivo = proximo_cierre_epoch(ahora_epoch, intervalo_seg, buffer_seg)
    return max(1.0, objetivo - float(ahora_epoch))


def calcular_fin_vela_ny(
    ts_inicio: pd.Timestamp | datetime,
    marco: str,
    incluir_extendido: bool = False,
    clase: str = "",
) -> pd.Timestamp | None:
    """Calcula la hora de cierre de una vela intradía en horario NY (la sesión acaba antes en los cierres tempranos).

    `clase`: la de `nucleo/pares.py`; las criptos y las divisas no cierran con la bolsa."""
    dur_min = DURACION_MARCO_MIN.get(str(marco))
    if dur_min is None:
        return None
    ts_ny = normalizar_timestamp_ny(ts_inicio)
    if ts_ny is None:
        return None

    if clase:
        from nucleo import pares

        return pares.fin_bloque(ts_ny, dur_min, clase)
    fin = ts_ny + pd.Timedelta(minutes=dur_min)
    if str(marco) in ("1h", "4h"):
        from nucleo import sesion_bolsa

        cierre = (sesion_bolsa.hora_cierre_extendido if incluir_extendido else sesion_bolsa.hora_cierre)(ts_ny)
        cierre_sesion = ts_ny.replace(
            hour=cierre.hour, minute=cierre.minute, second=0, microsecond=0
        )
        if ts_ny < cierre_sesion < fin:
            fin = cierre_sesion
    return fin


def proximo_cierre_vela_ny(
    marco: str,
    ahora_ny: datetime | pd.Timestamp | None = None,
    incluir_extendido: bool = False,
) -> pd.Timestamp | None:
    """Hora (NY) a la que cierra la vela de acciones en curso del marco; None con la bolsa cerrada.

    Las velas intradía van alineadas a las 09:30, como las arma `market_data`; la de 1D cierra con la bolsa
    ese día y la de 1W, con la bolsa el último día hábil de la semana (también en los cierres tempranos)."""
    from nucleo import sesion_bolsa

    ahora = pd.Timestamp(asegurar_hora_ny(ahora_ny))
    if not es_mercado_abierto_ny(ahora, incluir_extendido=incluir_extendido):
        return None
    marco = str(marco)
    if marco in ("1D", "1W"):
        dia = ahora
        if marco == "1W":
            for i in range(1, 5 - ahora.weekday()):
                otro = ahora + pd.Timedelta(days=i)
                if not sesion_bolsa.festivo(otro):
                    dia = otro
        cierre = sesion_bolsa.hora_cierre(dia)
        fin = dia.replace(hour=cierre.hour, minute=cierre.minute, second=0, microsecond=0)
        return fin if fin > ahora else None
    dur_min = DURACION_MARCO_MIN.get(marco)
    if dur_min is None:
        return None
    duracion = pd.Timedelta(minutes=dur_min)
    ancla = ahora.replace(hour=9, minute=30, second=0, microsecond=0)
    inicio = ancla + ((ahora - ancla) // duracion) * duracion
    cierre = (sesion_bolsa.hora_cierre_extendido if incluir_extendido else sesion_bolsa.hora_cierre)(ahora)
    if inicio >= ahora.replace(hour=cierre.hour, minute=cierre.minute, second=0, microsecond=0):
        return None
    fin = calcular_fin_vela_ny(inicio, marco, incluir_extendido=incluir_extendido)
    return fin if fin is not None and fin > ahora else None


def vela_esta_en_formacion(
    ts_inicio: pd.Timestamp | datetime,
    marco: str,
    ahora_ny: datetime | pd.Timestamp | None = None,
    incluir_extendido: bool = False,
    clase: str = "",
) -> bool:
    """Devuelve True si la vela con apertura ts_inicio aún no ha cerrado a la hora ahora_ny."""
    fin = calcular_fin_vela_ny(ts_inicio, marco, incluir_extendido=incluir_extendido, clase=clase)
    if fin is None:
        return False
    ahora_ts = pd.Timestamp(asegurar_hora_ny(ahora_ny))
    return bool(ahora_ts < fin)


def filtrar_velas_cerradas_intradia(
    df: pd.DataFrame,
    marco: str = "5m",
    ahora_ny: datetime | pd.Timestamp | None = None,
    incluir_extendido: bool = False,
    clase: str = "",
) -> tuple[pd.DataFrame, bool]:
    """
    Descarta cualquier vela al final del DataFrame cuya hora de cierre aún esté en el futuro.

    Retorna (df_filtrado, hubo_recorte).
    """
    if (
        df is None
        or df.empty
        or not isinstance(df.index, pd.DatetimeIndex)
        or str(marco) not in DURACION_MARCO_MIN
    ):
        return df, False

    ahora_ts = pd.Timestamp(asegurar_hora_ny(ahora_ny))
    # Una vela cuyo inicio + duración ya pasó está cerrada seguro: `calcular_fin_vela_ny` solo puede
    # adelantar el fin (cierre de sesión), nunca retrasarlo. Así solo se revisan una a una las últimas
    # velas (antes se revisaban todas: con 60 días de 5m eran cientos de miles de comprobaciones).
    try:
        idx = df.index
        idx_ny = idx.tz_localize(TZ_NY) if idx.tz is None else idx.tz_convert(TZ_NY)
        cerrada_segura = (idx_ny + pd.Timedelta(minutes=DURACION_MARCO_MIN[str(marco)])) <= ahora_ts
        dudosas = [i for i, ok in enumerate(cerrada_segura) if not ok]
    except Exception:
        cerrada_segura = None
        dudosas = list(range(len(df.index)))
    mask_cerradas = [True] * len(df.index) if cerrada_segura is not None else [False] * len(df.index)
    for i in dudosas:
        mask_cerradas[i] = not vela_esta_en_formacion(
            df.index[i], marco, ahora_ny=ahora_ts, incluir_extendido=incluir_extendido, clase=clase
        )
    if all(mask_cerradas):
        return df, False

    df_cerradas = df.loc[mask_cerradas].copy()
    if df_cerradas.empty:
        return df, False
    return df_cerradas, True


def vela_5m_esperada_cerrada(
    ahora_ny: datetime | pd.Timestamp | None = None,
    incluir_extendido: bool = False,
    buffer_seg: int = 15,
) -> pd.Timestamp | None:
    """
    Devuelve la marca de apertura de la última vela 5m cerrada que ya debería estar disponible.

    Ejemplo: a las 09:40:15 NY (buffer=15), la vela esperada es 09:35:00 NY (cierra a las 09:40:00).
    Fuera de horario operativo (o antes de las 09:35 / 04:05) devuelve None.
    """
    dt_ny = asegurar_hora_ny(ahora_ny)
    from nucleo import sesion_bolsa

    if dt_ny.weekday() >= 5 or sesion_bolsa.festivo(dt_ny):
        return None
    fin_sesion = sesion_bolsa.hora_cierre_extendido(dt_ny) if incluir_extendido else sesion_bolsa.hora_cierre(dt_ny)

    ref = pd.Timestamp(dt_ny) - pd.Timedelta(seconds=max(0, int(buffer_seg)))
    if ref.date() != dt_ny.date():
        return None

    hora_ref = ref.time()
    inicio_check = dt_time(4, 5) if incluir_extendido else dt_time(9, 35)
    fin_check = fin_sesion.replace(minute=fin_sesion.minute + 15)
    if not (inicio_check <= hora_ref <= fin_check):
        return None

    cierre_esperado = ref.floor("5min")
    cierre_max = cierre_esperado.replace(
        hour=fin_sesion.hour, minute=fin_sesion.minute, second=0, microsecond=0
    )
    if cierre_esperado > cierre_max:
        cierre_esperado = cierre_max

    inicio_esperado = cierre_esperado - pd.Timedelta(minutes=5)
    apertura_sesion = dt_time(4, 0) if incluir_extendido else dt_time(9, 30)
    if inicio_esperado.time() < apertura_sesion:
        return None
    return inicio_esperado


def formatear_etiqueta_vela(
    ts_inicio: pd.Timestamp | None,
    marco: str,
    ahora_ny: datetime | pd.Timestamp | None = None,
    incluir_extendido: bool = False,
) -> tuple[str, bool]:
    """
    Formatea la última vela indicando su rango y si está cerrada o en curso.

    Ejemplos:
      - 5m cerrada:  "09:35–09:40 NY (cerrada)"
      - 15m abierta: "09:30–09:45 NY (en curso)"
      - 1D / 1W:     "2026-12-04"
    """
    if ts_inicio is None:
        return "-", False

    ts_ny = normalizar_timestamp_ny(ts_inicio)
    if ts_ny is None:
        return "-", False

    marco_str = str(marco or "5m")
    if marco_str in ("1D", "1W"):
        return ts_ny.strftime("%Y-%m-%d"), False

    fin_ny = calcular_fin_vela_ny(ts_ny, marco_str, incluir_extendido=incluir_extendido)
    en_formacion = vela_esta_en_formacion(
        ts_ny, marco_str, ahora_ny=ahora_ny, incluir_extendido=incluir_extendido
    )
    estado = "en curso" if en_formacion else "cerrada"
    if fin_ny is not None:
        return f"{ts_ny.strftime('%H:%M')}–{fin_ny.strftime('%H:%M')} NY ({estado})", en_formacion
    return f"{ts_ny.strftime('%H:%M')} NY ({estado})", en_formacion


def _extraer_ultima_vela(
    datos_mtf: dict | None,
    marco: str,
    ticker_preferido: str = "SPY",
) -> pd.Timestamp | None:
    if not isinstance(datos_mtf, dict) or not datos_mtf:
        return None

    orden: list[str] = []
    if ticker_preferido in datos_mtf:
        orden.append(ticker_preferido)
    for tk in datos_mtf.keys():
        if tk not in orden:
            orden.append(tk)

    for tk in orden:
        marcos = datos_mtf.get(tk)
        if not isinstance(marcos, dict):
            continue
        df_m = marcos.get(marco)
        if (
            isinstance(df_m, pd.DataFrame)
            and not df_m.empty
            and isinstance(df_m.index, pd.DatetimeIndex)
        ):
            ts_ny = normalizar_timestamp_ny(df_m.index[-1])
            if ts_ny is not None:
                return ts_ny
    return None


def evaluar_frescura_datos(
    datos_mtf: dict | None,
    marco_activo: str,
    ahora_ny: datetime | pd.Timestamp | None = None,
    incluir_extendido: bool = False,
    buffer_seg: int = 15,
) -> dict:
    """
    Evalúa si los datos descargados corresponden a la última vela 5m esperada y mide el desfase real.
    """
    dt_ny = asegurar_hora_ny(ahora_ny)
    ahora_ts = pd.Timestamp(dt_ny)
    mercado_abierto = es_mercado_abierto_ny(dt_ny, incluir_extendido=incluir_extendido)

    ultima_5m = _extraer_ultima_vela(datos_mtf, "5m")
    ultima_marco = _extraer_ultima_vela(datos_mtf, str(marco_activo or "5m"))
    etiqueta_vela, en_formacion = formatear_etiqueta_vela(
        ultima_marco,
        marco=str(marco_activo or "5m"),
        ahora_ny=ahora_ts,
        incluir_extendido=incluir_extendido,
    )

    esperada_5m = vela_5m_esperada_cerrada(
        dt_ny,
        incluir_extendido=incluir_extendido,
        buffer_seg=buffer_seg,
    )

    datos_retrasados = False
    desfase_velas_5m = 0
    lag_segundos: int | None = None

    if esperada_5m is not None and ultima_5m is not None:
        # Evita bucle de reintentos en días festivos de EE. UU. (sin velas de hoy tras 15m de sesión)
        corte_festivo = dt_time(4, 20) if incluir_extendido else dt_time(9, 50)
        posible_festivo = (
            ultima_5m.date() < dt_ny.date() and dt_ny.time() >= corte_festivo
        )
        if not posible_festivo:
            if ultima_5m < esperada_5m:
                datos_retrasados = True
                diff_seg = (esperada_5m - ultima_5m).total_seconds()
                desfase_velas_5m = max(1, int(round(diff_seg / 300.0)))
            fin_ultima_5m = calcular_fin_vela_ny(
                ultima_5m, "5m", incluir_extendido=incluir_extendido
            )
            if fin_ultima_5m is not None:
                lag_segundos = max(0, int((ahora_ts - fin_ultima_5m).total_seconds()))
    elif esperada_5m is not None and ultima_5m is None:
        datos_retrasados = True

    return {
        "ultima_vela_5m": ultima_5m,
        "ultima_vela_marco": ultima_marco,
        "etiqueta_ultima_vela": etiqueta_vela,
        "en_formacion": en_formacion,
        "esperada_5m": esperada_5m,
        "desfase_velas_5m": desfase_velas_5m,
        "lag_segundos": lag_segundos,
        "datos_retrasados": datos_retrasados,
        "mercado_abierto": mercado_abierto,
    }


def formatear_cuenta_regresiva(segundos: float) -> str:
    """Formatea una duración en segundos como MM:SS (ej. 04:15)."""
    total = max(0, int(round(float(segundos))))
    mins, segs = divmod(total, 60)
    return f"{mins:02d}:{segs:02d}"
