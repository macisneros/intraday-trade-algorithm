"""Perfil de volumen de la sesión normal (9:30–16:00): volumen negociado por nivel de precio.

Con velas de 5m no se sabe a qué precio exacto se hizo el volumen dentro de cada vela, así que se reparte
de forma uniforme entre su mínimo y su máximo. Es una aproximación razonable para el perfil de una sesión.
"""

import numpy as np
import pandas as pd

PERFIL_NIVELES = 40          # nº de franjas de precio del perfil
PERFIL_ZONA_VALOR = 0.70     # fracción del volumen que forma la zona de valor (VAH–VAL)


def perfil_volumen_sesion(
    df_5m: pd.DataFrame | None,
    inicio=None,
    fin=None,
    horario_normal: bool = True,
    n_niveles: int = PERFIL_NIVELES,
    zona_valor: float = PERFIL_ZONA_VALOR,
) -> dict | None:
    """Perfil de volumen con las velas de 5m de la sesión normal entre `inicio` y `fin` (incluidos).

    Pensado para el rango de velas que muestra la gráfica (como el "Visible Range" de TradingView). Sin
    `inicio`, es la última sesión normal disponible (antes de la apertura o en Replay, p. ej. la de ayer).
    Con `horario_normal=False` usa todas las velas de `df_5m` (sirve para velas 4h, diarias o semanales,
    cuando no hay 5m que cubra el rango).
    Devuelve {fecha, fecha_ini, bordes, centros, volumen, i_poc, i_val, i_vah, poc, vah, val} o None.
    """
    if not isinstance(df_5m, pd.DataFrame) or df_5m.empty or not isinstance(df_5m.index, pd.DatetimeIndex):
        return None
    if not {"High", "Low", "Volume"}.issubset(df_5m.columns):
        return None
    normal = df_5m.between_time("09:30", "15:59") if horario_normal else df_5m
    normal = normal[pd.to_numeric(normal["Volume"], errors="coerce").fillna(0) > 0]
    if inicio is not None:
        normal = normal[normal.index >= _como_ts(inicio, normal.index)]
    if fin is not None:
        normal = normal[normal.index <= _como_ts(fin, normal.index)]
    if normal.empty:
        return None
    fecha = normal.index[-1].date()
    ses = normal if inicio is not None else normal[normal.index.date == fecha]
    fecha_ini = ses.index[0].date()
    alto = pd.to_numeric(ses["High"], errors="coerce").to_numpy(dtype=float)
    bajo = pd.to_numeric(ses["Low"], errors="coerce").to_numpy(dtype=float)
    vol = pd.to_numeric(ses["Volume"], errors="coerce").fillna(0).to_numpy(dtype=float)
    ok = np.isfinite(alto) & np.isfinite(bajo) & (vol > 0)
    alto, bajo, vol = alto[ok], bajo[ok], vol[ok]
    if len(vol) == 0:
        return None
    lo, hi = float(bajo.min()), float(alto.max())
    n = max(5, int(n_niveles))
    if not hi > lo:
        return None
    bordes = np.linspace(lo, hi, n + 1)
    perfil = np.zeros(n)
    for a, b, v in zip(bajo, alto, vol):
        if b <= a:
            k = min(max(int(np.searchsorted(bordes, a, side="right")) - 1, 0), n - 1)
            perfil[k] += v
            continue
        solape = np.clip(np.minimum(bordes[1:], b) - np.maximum(bordes[:-1], a), 0.0, None)
        perfil += v * solape / (b - a)

    i_poc = int(perfil.argmax())
    # Zona de valor: crece desde el POC hacia el lado con más volumen hasta reunir `zona_valor` del total.
    i0 = i1 = i_poc
    acumulado = perfil[i_poc]
    objetivo = zona_valor * perfil.sum()
    while acumulado < objetivo and (i0 > 0 or i1 < n - 1):
        arriba = perfil[i1 + 1] if i1 + 1 < n else -1.0
        abajo = perfil[i0 - 1] if i0 > 0 else -1.0
        if arriba >= abajo:
            i1 += 1
            acumulado += arriba
        else:
            i0 -= 1
            acumulado += abajo
    centros = (bordes[:-1] + bordes[1:]) / 2.0
    return {
        "fecha": fecha,
        "fecha_ini": fecha_ini,
        "bordes": bordes,
        "centros": centros,
        "volumen": perfil,
        "i_poc": i_poc,
        "i_val": i0,
        "i_vah": i1,
        "poc": float(centros[i_poc]),
        "vah": float(bordes[i1 + 1]),
        "val": float(bordes[i0]),
    }


def _como_ts(valor, indice: pd.DatetimeIndex) -> pd.Timestamp:
    """`valor` como Timestamp en la misma zona horaria que `indice`."""
    ts = pd.Timestamp(valor)
    tz = indice.tz
    if tz is not None and ts.tzinfo is None:
        return ts.tz_localize(tz)
    if tz is None and ts.tzinfo is not None:
        return ts.tz_convert(None)
    if tz is not None:
        return ts.tz_convert(tz)
    return ts
