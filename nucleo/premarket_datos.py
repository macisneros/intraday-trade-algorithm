"""Escáner Pre-Market de Gappers (04:00–09:29 NY) sin Streamlit.

Reutiliza `market_data.YFinanceMultiTimeframeHandler` y `scanner.IntradayScanner.generar_escaner_premarket`.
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


# Ayuda de cada columna al pasar el ratón por la cabecera (mismos textos que el escáner de Streamlit).
AYUDAS_PREMARKET: dict[str, str] = {
    "Ticker": "Símbolo bursátil del activo escaneado en la sesión pre-market.",
    "En_Radar": "Indica con ✅ si este activo ya está en tu Radar principal.",
    "Sesion": "Fecha de la sesión pre-market escaneada (hora de Nueva York).",
    "Hora_Pre": "Hora NY de la última vela pre-market (04:00–09:29 NY) usada para el Precio Pre.",
    "Lectura_Pre": "Semáforo objetivo para priorizar qué mandar al Radar:\n- **🔥 Sigue subiendo ↑ / Sigue bajando ↓**: gap 1.5%–8%, ya rompió el Máx. (o Mín.) de ayer y sigue pegado a ese extremo del rango pre-market (sin devolver el movimiento). Candidato a continuar en esa dirección tras la apertura.\n- **🎯 Nivel clave**: gap 1.0%–8%, aún sin romper y a ≤ 0.5% de Máx./Mín. ayer.\n- **🔄 Posible Gap-Fill**: gap 1.5%–8% con fuerte retroceso/rebote en el rango pre-market.\n- **⚠️ Muy extendido**: |Gap %| ≥ 8% (alto riesgo de latigazo en apertura).\n- **👀 Observar**: gap intermedio (≥ 1%) o volumen pre-market alto (≥ 3% del diario).\n- **⚪ Ruido**: movimiento pequeño (< 1%) sin volumen inusual.",
    "Precio_Pre": "Último precio registrado durante el horario pre-market (04:00–09:29 NY).",
    "Cierre_Ayer": "Precio de cierre oficial de la sesión regular anterior (base para calcular el Gap %).",
    "Gap_%": "Salto porcentual entre el Cierre Ayer y el Precio Pre:\n- **Positivo (+)**: Gap Up (abre más arriba que ayer).\n- **Negativo (-)**: Gap Down (abre más abajo que ayer).\n- Gaps de **1.5% a 8%** suelen ofrecer las mejores jugadas de apertura.",
    "Vol_Pre": "Acciones negociadas acumuladas en pre-market (04:00–09:29 NY).\n- Nota: Yahoo Finance a veces reporta 0 en velas pre-market; en ese caso el ranking prioriza Gap % y ruptura de niveles de ayer.",
    "Vol_Pre_%_1D": "Volumen pre-market expresado como % del volumen diario promedio (20 días):\n- **≥ 3%**: interés institucional inusual antes de la apertura.\n- **0.0%**: sin reporte de volumen pre-market desde Yahoo Finance.",
    "Pos_Rango_Pre_%": "Dónde está el precio dentro del rango Mín–Máx del pre-market (0% = mínimo, 100% = máximo):\n- En **Gap Up**: ≥ 70% confirma fuerza compradora; ≤ 35% sugiere retroceso (Gap-Fill).\n- En **Gap Down**: ≤ 30% confirma presión vendedora; ≥ 65% sugiere rebote (Gap-Fill).",
    "Cercania_Ayer": "Posición del precio pre-market respecto al Máximo o Mínimo de la sesión anterior:\n- **Sobre Máx. ayer / Bajo Mín. ayer**: ya rompió el rango previo (favorables para continuación).\n- **≤ 0.50% de distancia**: pegado a un nivel clave listo para quiebre o rechazo a las 9:30.",
    "Score_Gap": "Puntaje de ordenamiento del escáner pre-market:\n- Combina magnitud del **|Gap %|**, impulso por **Vol % 1D** y bono **1.25×** si ya rompió el Máx./Mín. de ayer.",
}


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
    from market_data import YFinanceMultiTimeframeHandler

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
    corte_ts: pd.Timestamp | None = None,
    descargar_fn=None,
) -> dict:
    """Construye el universo y ejecuta el ranking de gappers Pre-Market (con soporte Replay sin fuga futura)."""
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
    ahora_ny_dt = dt.datetime.now(ZoneInfo("America/New_York"))
    corte_eff: pd.Timestamp | None = None
    if corte_ts is not None:
        try:
            ts_c = pd.Timestamp(corte_ts)
            corte_eff = ts_c.tz_localize("America/New_York") if ts_c.tzinfo is None else ts_c.tz_convert("America/New_York")
        except Exception:
            corte_eff = None
    hora_ny = (
        corte_eff.strftime("%Y-%m-%d %H:%M NY")
        if corte_eff is not None
        else ahora_ny_dt.strftime("%H:%M:%S NY")
    )

    if not universo:
        return {
            "ok": True,
            "universo_modo": modo,
            "hora_ny": hora_ny,
            "horario_extendido": bool(horario_extendido),
            "modo_replay": corte_eff is not None,
            "n_universo": 0,
            "filas": [],
            "sin_velas_extra": extras,
            "motivo": (
                "Aún no tienes favoritos marcados para escanear (o agrega tickers adicionales)."
                if modo == "Solo favoritos"
                else "Agrega al menos un ticker para escanear."
            ),
        }

    # Si estamos en Replay con fecha pasada, ampliar ventana de descarga igual que Streamlit.
    periodo_5m, periodo_1d = "5d", "1mo"
    if corte_eff is not None:
        dias_atras = max(0, (ahora_ny_dt.date() - corte_eff.date()).days)
        if dias_atras >= 25:
            periodo_5m, periodo_1d = "60d", "6mo"
        elif dias_atras >= 7:
            periodo_5m, periodo_1d = "1mo", "3mo"
        elif dias_atras >= 3:
            periodo_5m, periodo_1d = "10d", "1mo"

    if descargar_fn is not None:
        datos_pre = descargar_fn(universo)
    else:
        datos_pre = descargar_datos_premarket(universo, periodo_5m=periodo_5m, periodo_1d=periodo_1d)
    df_pre = IntradayScanner.generar_escaner_premarket(datos_pre, corte_ts=corte_eff)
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

    # Activos del universo sin ninguna operación antes de las 09:30 (sin precio no hay gap que medir):
    # se muestran al final, marcados, para que se vea que se escanearon (los tickers adicionales sin
    # velas ya se avisan aparte en `sin_velas_extra`).
    extras_fuera = set(extras) - rad_set
    for tk in universo:
        if tk in presentes or tk in extras_fuera:
            continue
        df5 = (datos_pre.get(tk) or {}).get("5m") if isinstance(datos_pre, dict) else None
        tiene_velas = isinstance(df5, pd.DataFrame) and not df5.empty
        sesion = ""
        if tiene_velas and isinstance(df5.index, pd.DatetimeIndex):
            try:
                idx = df5.index.tz_convert("America/New_York") if df5.index.tz is not None else df5.index
                if corte_eff is not None:
                    idx = idx[idx <= corte_eff]
                if len(idx):
                    sesion = str(idx.max().date())
            except Exception:
                sesion = ""
        filas.append(
            {
                "Ticker": tk,
                "Sesion": sesion,
                "Hora_Pre": "",
                "Lectura_Pre": "⚪ Sin operaciones pre-market" if tiene_velas else "⚪ Sin velas (Yahoo no devolvió datos)",
                "Precio_Pre": None,
                "Cierre_Ayer": None,
                "Gap_%": None,
                "Vol_Pre": None,
                "Vol_Pre_%_1D": None,
                "Pos_Rango_Pre_%": None,
                "Cercania_Ayer": "-",
                "Score_Gap": None,
                "En_Radar": "✅" if tk in rad_set else "",
                "Sin_Pre": True,
            }
        )

    return {
        "ok": True,
        "universo_modo": modo,
        "hora_ny": hora_ny,
        "horario_extendido": bool(horario_extendido),
        "modo_replay": corte_eff is not None,
        "n_universo": len(universo),
        "tickers_radar": rad_norm,
        "filas": filas,
        "sin_velas_extra": sin_velas_extra,
        "motivo": "" if filas else "No se encontraron velas de pre-market (04:00–09:29 NY) para este universo.",
    }
