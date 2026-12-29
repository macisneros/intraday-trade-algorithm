"""🎲 Probabilidad de que la vela en curso cierre entre dos precios (📏 Barrido de 4️⃣ Gráfico).

Mira cuánto se movieron todos los activos publicados a esa misma hora y con ese tiempo por delante, medido en
ATR de 5m, y supone que hoy será parecido. No opina sobre la dirección: subir y bajar pesan lo mismo.

Para los días enteros que le falten a la vela (1W, o 1D en Replay) mira los cierres diarios, que incluyen los saltos con
la bolsa cerrada, medidos en ATR diario, y les suma lo que quede de hoy.

El ATR de 5m con el que mide es el suyo (`atr_sin_salto`): la primera vela de cada sesión no cuenta el salto con la bolsa
cerrada, que inflaría el rango la primera hora. El ATR de los indicadores, los votos y el Stop no cambia."""
from __future__ import annotations

import numpy as np
import pandas as pd

from nucleo import pares

TZ_NY = "America/New_York"
MIN_MUESTRA = 500
# Velas de 5m que empiezan hasta estos minutos antes o después de la hora actual.
VENTANA_MIN = 5
# La vela de las 09:30 se mueve mucho más que las siguientes: solo se compara con otras aperturas.
APERTURA = 9 * 60 + 30
# Un hueco de tiempo así entre dos velas de 5m es una pausa de la sesión (no una vela que Yahoo no trajo).
PAUSA_MIN = pd.Timedelta(minutes=55)


def atr_sin_salto(df: pd.DataFrame) -> pd.Series:
    """📏 ATR de 5m del barrido: el de siempre (Wilder, 14), pero en la primera vela tras una pausa solo cuenta su máximo
    menos su mínimo, sin el salto desde el cierre de la sesión anterior. Sin máximos ni mínimos, el ATR publicado."""
    if not {"High", "Low", "Close"} <= set(df.columns) or len(df) < 2:
        return pd.to_numeric(df["ATR"], errors="coerce")
    rango = df["High"] - df["Low"]
    antes = df["Close"].shift(1)
    tr = pd.concat([rango, (df["High"] - antes).abs(), (df["Low"] - antes).abs()], axis=1).max(axis=1)
    pausa = np.r_[False, np.asarray(df.index[1:] - df.index[:-1]) >= PAUSA_MIN.to_timedelta64()]
    tr[pausa] = rango[pausa]
    return tr.ewm(alpha=1 / 14, min_periods=1, adjust=False).mean().bfill().ffill()


def preparar(datos_mtf: dict, antes_de: pd.Timestamp | None = None, clase: str = "") -> list[tuple[np.ndarray, ...]]:
    """(día, minuto del día, apertura, cierre, ATR de la vela anterior) de las 5m de cada activo.

    `clase` (criptos o divisas, `nucleo/pares.py`): solo las de su clase y seguidas, sin cortar por días: (0, minuto desde 1970…)."""
    salida = []
    for tk, marcos in (datos_mtf or {}).items():
        if clase and pares.clase(tk) != clase:
            continue
        df = marcos.get("5m") if isinstance(marcos, dict) else None
        if not isinstance(df, pd.DataFrame) or len(df) < 2 or "ATR" not in df.columns:
            continue
        idx = df.index.tz_convert(TZ_NY)
        if antes_de is not None:
            ok = idx < antes_de
            df, idx = df[ok], idx[ok]
            if len(df) < 2:
                continue
        dia = (idx.year * 10000 + idx.month * 100 + idx.day).to_numpy()
        minuto = (idx.hour * 60 + idx.minute).to_numpy()
        if clase:
            dia, minuto = np.zeros(len(df), dtype=int), ((idx - pd.Timestamp(0, tz="UTC")) // pd.Timedelta(minutes=1)).to_numpy()
        apertura, cierre = (df[c].to_numpy(dtype=float) for c in ("Open", "Close"))
        atr = atr_sin_salto(df).to_numpy(dtype=float)
        salida.append((dia[1:], minuto[1:], apertura[1:], cierre[1:], atr[:-1]))
    return salida


def movimientos(muestra: list[tuple[np.ndarray, ...]], minuto: int | None, n: int) -> np.ndarray:
    """Lo que se movió el precio (en ATR) en `n` velas de 5m seguidas que empezaron alrededor de `minuto`, y su espejo.

    `minuto=None` (criptos y divisas): a cualquier hora, perdonando alguna vela que Yahoo no trae."""
    trozos = []
    for dia, mins, apertura, cierre, atr in muestra:
        cerca = np.ones(len(mins), dtype=bool) if minuto is None else mins == APERTURA if minuto == APERTURA else (np.abs(mins - minuto) <= VENTANA_MIN) & (mins != APERTURA)
        i = np.flatnonzero(cerca)
        i = i[i + n - 1 < len(cierre)]
        j = i + n - 1
        # Mismo día y sin huecos entre medias.
        huecos = mins[j] - mins[i] - 5 * (n - 1)
        ok = (dia[i] == dia[j]) & (huecos <= (0.5 * n if minuto is None else 0)) & (huecos >= 0) & (atr[i] > 0)
        i, j = i[ok], j[ok]
        trozos.append((cierre[j] - apertura[i]) / atr[i])
    z = np.concatenate(trozos) if trozos else np.empty(0)
    z = z[np.isfinite(z)]
    return np.sort(np.concatenate([z, -z]))


def recorrido(muestra: list[tuple[np.ndarray, ...]], desde: pd.Timestamp, hasta: pd.Timestamp, a_cualquier_hora: bool = False) -> tuple[np.ndarray, float] | None:
    """(movimientos en ATR ya ordenados, cuánto encogerlos) entre dos horas. None si no hay muestra suficiente.

    Sin tiempo por delante (la vela ya cerró y el motor aún no publica la siguiente), cierra donde está el precio."""
    quedan = (hasta - desde).total_seconds() / 300.0
    if quedan <= 0:
        return np.zeros(1), 1.0
    ini = desde.tz_convert(TZ_NY)
    n = max(1, int(np.ceil(quedan - 1e-6)))
    z = movimientos(muestra, None if a_cualquier_hora else ini.hour * 60 + ini.minute // 5 * 5, n)
    if len(z) < MIN_MUESTRA * 2:
        return None
    # A mitad de una vela de 5m queda menos recorrido: crece con la raíz del tiempo.
    return z, float(np.sqrt(quedan / n))


def preparar_dias(datos_mtf: dict, antes_de: pd.Timestamp, clase: str = "") -> list[tuple[np.ndarray, ...]]:
    """(número de semana, cierre, ATR) de las velas diarias de cada activo anteriores a ese día (`clase`: solo los suyos)."""
    salida = []
    for tk, marcos in (datos_mtf or {}).items():
        if clase and pares.clase(tk) != clase:
            continue
        df = marcos.get("1D") if isinstance(marcos, dict) else None
        if not isinstance(df, pd.DataFrame) or "ATR" not in df.columns:
            continue
        df = df[df.index < antes_de]
        # El 1970-01-05 fue lunes.
        dias = (df.index.tz_localize(None).normalize() - pd.Timestamp("1970-01-05")).days
        salida.append(((dias // 7).to_numpy(), df["Close"].to_numpy(dtype=float), df["ATR"].to_numpy(dtype=float)))
    return salida


def movimientos_dias(muestra: list[tuple[np.ndarray, ...]], n: int, desde_otra_semana: bool | None) -> np.ndarray | None:
    """Lo que se movió el cierre (en ATR diario) en `n` sesiones, y su espejo.

    `desde_otra_semana`: True, contando desde el último cierre de la semana anterior; False, dentro de la misma semana
    (sin fin de semana por medio); None, desde cualquier día."""
    trozos = []
    for semana, cierre, atr in muestra:
        i = np.arange(max(0, len(cierre) - n))
        ok = atr[i] > 0
        if desde_otra_semana is True:
            ok &= semana[i] != semana[i + 1]
        elif desde_otra_semana is False:
            ok &= semana[i] == semana[i + n]
        i = i[ok]
        trozos.append((cierre[i + n] - cierre[i]) / atr[i])
    z = np.concatenate(trozos) if trozos else np.empty(0)
    z = z[np.isfinite(z)]
    return np.sort(np.concatenate([z, -z])) if len(z) >= MIN_MUESTRA else None


def sumar(rec_hoy: tuple[np.ndarray, float] | None, razon_atr: float, dias: np.ndarray | None) -> tuple[np.ndarray, float]:
    """Lo que queda de hoy (`rec_hoy`, en ATR de 5m; `razon_atr` = ATR de 5m / ATR diario) más los días enteros que
    siguen, en ATR diario."""
    if rec_hoy is None:
        return dias, 1.0
    if dias is None:
        return rec_hoy[0], rec_hoy[1] * razon_atr
    # Todas las combinaciones de un movimiento de hoy con uno de los días siguientes.
    hoy, resto = (np.quantile(z, (np.arange(k) + 0.5) / k) for z, k in ((rec_hoy[0], 201), (dias, 1001)))
    return np.sort(np.add.outer(hoy * rec_hoy[1] * razon_atr, resto).ravel()), 1.0


def alcance(rec: tuple[np.ndarray, float] | None, atr: float | None, fuera: float = 0.01) -> float | None:
    """Distancia al precio actual (a cada lado) que deja fuera solo esa probabilidad."""
    if rec is None or not atr or atr <= 0:
        return None
    return float(np.quantile(rec[0], 1 - fuera / 2)) * rec[1] * atr


def entre(rec: tuple[np.ndarray, float] | None, desde: float, hasta: float, precio_actual: float, atr: float | None) -> float | None:
    """Probabilidad de que el cierre caiga entre dos precios."""
    if rec is None or not atr or atr <= 0:
        return None
    z, encoge = rec
    a, b = np.searchsorted(z, (np.array([desde, hasta], dtype=float) - precio_actual) / (atr * encoge), side="right")
    return float(b - a) / len(z)


# ⚠️ Desde qué tamaño, en ATR diario, el salto con el que abrió la sesión hace avisar, toda esa sesión, de que el barrido
# es menos fiable.
SALTO_AVISO_ATR_DIA = 0.75
def inicio_sesion(df5: pd.DataFrame) -> pd.Timestamp | None:
    """Hora de la primera vela de 5m tras la última pausa. None si no hay ninguna pausa."""
    idx = df5.index[-400:]
    pausas = np.flatnonzero(np.asarray(idx[1:] - idx[:-1]) >= PAUSA_MIN.to_timedelta64()) + 1
    return idx[int(pausas[-1])] if len(pausas) else None


def salto_sesion(df5: pd.DataFrame | None, df1d: pd.DataFrame | None) -> tuple[float, float] | None:
    """Salto con el que empezó la sesión en curso: (en %, en ATR diario del último día anterior). None sin datos.

    Las EMA, el RSI y el ATR de 5m a 1h lo arrastran: tras la pausa, la primera vela parte del cierre de la sesión anterior."""
    if not isinstance(df5, pd.DataFrame) or len(df5) < 2 or not {"Open", "Close"} <= set(df5.columns):
        return None
    if not isinstance(df1d, pd.DataFrame) or df1d.empty or "ATR" not in df1d.columns:
        return None
    d = df5.iloc[-400:]
    inicio = inicio_sesion(d)
    if inicio is None:
        return None
    i = int(d.index.get_loc(inicio))
    abre, antes = float(d["Open"].iloc[i]), float(d["Close"].iloc[i - 1])
    dia = pd.Timestamp(d.index[i]).tz_convert(TZ_NY).date() if d.index.tz is not None else pd.Timestamp(d.index[i]).date()
    fechas = df1d.index.tz_convert(TZ_NY).date if df1d.index.tz is not None else df1d.index.date
    previas = df1d["ATR"][fechas < dia]
    atr_dia = float(previas.iloc[-1]) if len(previas) else 0.0
    if not (antes > 0 and atr_dia > 0 and np.isfinite(abre)):
        return None
    return (abre / antes - 1) * 100, (abre - antes) / atr_dia


def aviso_salto(df5: pd.DataFrame | None, df1d: pd.DataFrame | None, ignorados: bool = False) -> str:
    """⚠️ Texto para el barrido si la sesión en curso empezó con un salto grande; dura toda la sesión. Vacío si no.

    `ignorados`: el marco tiene «Ignorar saltos entre sesiones en indicadores», así que sus indicadores no lo arrastran."""
    r = salto_sesion(df5, df1d)
    if r is None or abs(r[1]) < SALTO_AVISO_ATR_DIA:
        return ""
    pct, en_atr = r
    if ignorados:
        return (
            f"⚠️ Esta sesión abrió con un salto de {pct:+.1f} % ({abs(en_atr):.2f} ATR diario) frente al cierre anterior. Los "
            "indicadores no lo cuentan (tienes activado «Ignorar saltos entre sesiones»), pero al principio el precio suele "
            "moverse más de lo normal: toma los veredictos con cautela."
        )
    return (
        f"⚠️ Esta sesión abrió con un salto de {pct:+.1f} % ({abs(en_atr):.2f} ATR diario) frente al cierre anterior: los "
        "indicadores (EMA, RSI, ATR) arrastran la sesión anterior y pueden quedar desplazados, así que los veredictos del "
        "barrido son menos fiables durante toda la sesión. El rango y las probabilidades ya no cuentan el salto."
    )
