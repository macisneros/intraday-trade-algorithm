"""↕️ El salto con el que abre una sesión (la bolsa cerrada mueve el precio sin velas), en 5m, 15m y 1h.

- `velas`: las del marco con sus indicadores sin los saltos, si ese marco tiene «Ignorar saltos entre sesiones en
  indicadores» (🔧 Ajustes Avanzados), para que los niveles sueltos (parte 2 de la entrada, trailing, alertas rápidas)
  sean los mismos que dibuja 4️⃣ Gráfico. El cálculo está en `market_data.aplicar_indicadores_sin_saltos`.
- `motivo_cautela`: un salto grande cuenta como motivo de cautela de la entrada durante la primera hora, esté o no esa
  opción: las velas son mayores que su ATR y es más fácil que toquen el Stop."""
from __future__ import annotations

import pandas as pd

from nucleo import pares, prob_cierre

MARCOS = ("5m", "15m", "1h")
PRIMERA_HORA = pd.Timedelta(hours=1)


def activo(cfg: dict | None, marco: str) -> bool:
    """Si `marco` ignora los saltos, según los ajustes guardados."""
    if marco not in MARCOS or not isinstance(cfg, dict):
        return False
    from nucleo import ajustes_avanzados

    v = ajustes_avanzados.valores_de_marco(cfg, marco)
    return bool(v.get("chasing_chop_activo") and v.get("ignorar_saltos_indicadores"))


def velas(df: pd.DataFrame | None, ignorar: bool) -> pd.DataFrame | None:
    if not ignorar or not isinstance(df, pd.DataFrame):
        return df
    from market_data import YFinanceMultiTimeframeHandler

    return YFinanceMultiTimeframeHandler.aplicar_indicadores_sin_saltos(df)


def motivo_cautela(datos_tk: dict | None, marco: str, ticker: str = "") -> str:
    """«abrió con un salto grande (+2.1 %)» en la primera hora de una sesión que empezó así; vacío si no."""
    if marco not in MARCOS or not isinstance(datos_tk, dict) or pares.clase(ticker) == pares.CRIPTO:
        return ""
    df5 = datos_tk.get("5m")
    r = prob_cierre.salto_sesion(df5, datos_tk.get("1D"))
    if r is None or abs(r[1]) < prob_cierre.SALTO_AVISO_ATR_DIA:
        return ""
    if df5.index[-1] - prob_cierre.inicio_sesion(df5) >= PRIMERA_HORA:
        return ""
    return f"abrió con un salto grande ({r[0]:+.1f} %)"
