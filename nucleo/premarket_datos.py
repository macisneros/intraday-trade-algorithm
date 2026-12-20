"""Escáner Pre-Market de Gappers (04:00–09:29 NY) sin Streamlit.

Reutiliza `data_loader.YFinanceMultiTimeframeHandler` y `scanner.IntradayScanner.generar_escaner_premarket`.
Este módulo NO importa streamlit ni ui/.
"""
from __future__ import annotations

import datetime as dt
import re
from zoneinfo import ZoneInfo

import pandas as pd

from scanner import UNIVERSO_PREMARKET_DEFAULT, IntradayScanner

UNIVERSOS_PREMARKET = (
    "Radar + Líderes líquidos (~35)",
    "Solo Radar actual",
    "Solo favoritos",
)

COLUMNAS_PREMARKET: tuple[tuple[str, str, str | None], ...] = (
    ("Ticker", "Ticker", None),
    ("En_Radar", "Radar", None),
    ("Sesion", "Sesión", None),
    ("Hora_Pre", "Hora Pre", None),
    ("Lectura_Pre", "Lectura Pre-Market", None),
    ("Precio_Pre", "Precio Pre", "$%.2f"),
    ("Cierre_Ayer", "Cierre ayer", "$%.2f"),
    ("Gap_%", "Gap %", "%+.2f%%"),
    ("Vol_Pre", "Vol. Pre", "%d"),
    ("Vol_Pre_%_1D", "Vol. Pre (% 1D)", "%.2f%%"),
    ("Pos_Rango_Pre_%", "Pos. Rango Pre %", "%.0f%%"),
    ("Cercania_Ayer", "Vs Máx./Mín. ayer", None),
    ("Score_Gap", "Score Gap", "%.2f"),
)


def parsear_tickers_extra(texto: str) -> list[str]:
    limpios: list[str] = []
    vistos: set[str] = set()
    for tok in re.split(r"[\s,;]+", str(texto or "")):
        tk = tok.strip().upper()
        if tk and tk not in vistos and len(tk) <= 15:
            vistos.add(tk)
            limpios.append(tk)
    return limpios


def descargar_datos_premarket(
    tickers: list[str] | tuple[str, ...],
    *,
    periodo_5m: str = "5d",
    periodo_1d: str = "1mo",
) -> dict[str, dict[str, pd.DataFrame]]:
    """Descarga en lote velas 5m (prepost=True) y 1D para el escáner pre-market."""
    from data_loader import YFinanceMultiTimeframeHandler

    tks = list(dict.fromkeys(str(t).strip().upper() for t in tickers if str(t).strip()))
    if not tks:
        return {}
    provider = YFinanceMultiTimeframeHandler()
    raw_5m = provider._descargar_lote_yf(
        tks,
        periodo=str(periodo_5m or "5d"),
        intervalo="5m",
        usar_prepost=True,
        usar_threads=True,
    )
    raw_1d = provider._descargar_lote_yf(
        tks,
        periodo=str(periodo_1d or "1mo"),
        intervalo="1d",
        usar_prepost=False,
        usar_threads=True,
    )
    unico = len(tks) == 1
    salida: dict[str, dict[str, pd.DataFrame]] = {}
    for tk in tks:
        df_5m_raw = provider._extraer_df_ticker(raw_5m, tk, unico=unico)
        df_5m = provider._preparar_intradia(df_5m_raw, usar_prepost=True)
        if df_5m.empty:
            continue
        df_1d_raw = provider._extraer_df_ticker(raw_1d, tk, unico=unico)
        df_1d = provider._preparar_diario_o_semanal(df_1d_raw)
        salida[tk] = {"5m": df_5m, "1D": df_1d}
    return salida


def ejecutar_escaner_premarket(
    *,
    universo_modo: str = "Radar + Líderes líquidos (~35)",
    tickers_radar: list[str] | None = None,
    favoritos: list[str] | None = None,
    tickers_extra: str = "",
    horario_extendido: bool = False,
    descargar_fn=None,
) -> dict:
    """Construye el universo y ejecuta el ranking de gappers Pre-Market."""
    modo = universo_modo if universo_modo in UNIVERSOS_PREMARKET else UNIVERSOS_PREMARKET[0]
    rad_norm = list(dict.fromkeys(str(t).strip().upper() for t in (tickers_radar or []) if str(t).strip()))
    fav_norm = list(dict.fromkeys(str(t).strip().upper() for t in (favoritos or []) if str(t).strip()))
    extras = parsear_tickers_extra(tickers_extra)

    if modo == "Solo favoritos":
        base = fav_norm
    elif modo == "Solo Radar actual":
        base = rad_norm
    else:
        base = list(dict.fromkeys(rad_norm + list(UNIVERSO_PREMARKET_DEFAULT)))

    universo = list(dict.fromkeys(base + extras))
    hora_ny = dt.datetime.now(ZoneInfo("America/New_York")).strftime("%H:%M:%S NY")

    if not universo:
        return {
            "ok": True,
            "universo_modo": modo,
            "hora_ny": hora_ny,
            "horario_extendido": bool(horario_extendido),
            "n_universo": 0,
            "filas": [],
            "sin_velas_extra": extras,
            "motivo": (
                "Aún no tienes favoritos marcados para escanear (o agrega tickers adicionales)."
                if modo == "Solo favoritos"
                else "Agrega al menos un ticker para escanear."
            ),
        }

    fn = descargar_fn or descargar_datos_premarket
    datos_pre = fn(universo)
    df_pre = IntradayScanner.generar_escaner_premarket(datos_pre)
    presentes = (
        set(df_pre["Ticker"].astype(str).str.upper().tolist())
        if isinstance(df_pre, pd.DataFrame) and not df_pre.empty
        else set()
    )
    sin_velas_extra = [tk for tk in extras if tk not in presentes]
    rad_set = set(rad_norm)
    filas = []
    if isinstance(df_pre, pd.DataFrame) and not df_pre.empty:
        for f in df_pre.to_dict(orient="records"):
            tk = str(f.get("Ticker", "")).strip().upper()
            f["En_Radar"] = "✅" if tk in rad_set else ""
            filas.append(f)

    return {
        "ok": True,
        "universo_modo": modo,
        "hora_ny": hora_ny,
        "horario_extendido": bool(horario_extendido),
        "n_universo": len(universo),
        "tickers_radar": rad_norm,
        "filas": filas,
        "sin_velas_extra": sin_velas_extra,
        "motivo": "" if filas else "No se encontraron velas de pre-market (04:00–09:29 NY) para este universo.",
    }
