"""Endpoint `GET /api/grafico/{ticker}/{marco}`: datos de la pestaña «4️⃣ Gráfico y Estructura».

Velas e indicadores ya calculados que publicó el motor (`datos_vivo.pkl`), más lo que la pestaña de
Streamlit dibuja encima: rango ORB, niveles clave, máx./mín. 1D·1W·1M cercanos, perfil de volumen y las
líneas de las posiciones abiertas del activo. Solo lectura: nunca descarga ni escribe.

Las horas se envían como «hora de Nueva York escrita como si fuera UTC» (segundos), que es como
lightweight-charts muestra la hora local de la bolsa sin convertirla a la zona del navegador.

Este módulo NO importa ui/ ni streamlit.
"""
from __future__ import annotations

import math

import pandas as pd
from fastapi import APIRouter, HTTPException, Query

from api.esquemas import GraficoResponse
from api.lectura_segura import leer_con_reintento, leer_paquete_datos_vivo_seguro, normalizar_marco_o_404
from api.rutas.radar import _silenciar_avisos_streamlit, _unir_marcos
from api.seguridad import sanear_json
from nucleo import motor_estado

router = APIRouter(prefix="/api", tags=["grafico"])

MAX_VELAS = 1500
_DURACION = {
    "5m": pd.Timedelta(minutes=5),
    "15m": pd.Timedelta(minutes=15),
    "1h": pd.Timedelta(hours=1),
    "4h": pd.Timedelta(hours=4),
    "1D": pd.Timedelta(days=1),
    "1W": pd.Timedelta(days=7),
}
_PERIODO_SEG = {"5m": 300, "15m": 900, "1h": 3600, "4h": 14400}


def _num(v) -> float | None:
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f if math.isfinite(f) else None


def _segundos_ny(ts) -> int:
    """Hora de Nueva York «como si fuera UTC» (lightweight-charts no convierte zonas)."""
    t = pd.Timestamp(ts)
    if t.tzinfo is not None:
        t = t.tz_convert("America/New_York").tz_localize(None)
    return int(t.tz_localize("UTC").timestamp())


def _serie(df: pd.DataFrame, columna: str, tiempos: list[int], condicion=None) -> list[dict]:
    if columna not in df.columns:
        return []
    valores = pd.to_numeric(df[columna], errors="coerce")
    salida = []
    for i, (t, v) in enumerate(zip(tiempos, valores)):
        if condicion is not None and not condicion[i]:
            continue
        f = _num(v)
        if f is not None:
            salida.append({"time": t, "value": round(f, 6)})
    return salida


def _orb(datos_tk: dict) -> tuple[float | None, float | None]:
    """Máximo y mínimo de 09:30–09:44 de la última sesión de 5m (igual que la pestaña de Streamlit)."""
    df5 = datos_tk.get("5m")
    if not isinstance(df5, pd.DataFrame) or df5.empty:
        return None, None
    fechas = df5["Fecha"] if "Fecha" in df5.columns else pd.Series(df5.index.date, index=df5.index)
    orb_df = df5[fechas == fechas.max()].between_time("09:30", "09:44")
    if orb_df.empty:
        return None, None
    return _num(orb_df["High"].max()), _num(orb_df["Low"].min())


def _perfil(datos_tk: dict, df_marco: pd.DataFrame, marco: str, n_velas: int) -> dict | None:
    """Perfil de volumen de las últimas `n_velas` velas, con el mismo criterio que la pestaña de Streamlit."""
    from advisor.perfil_volumen import perfil_volumen_sesion

    visibles = df_marco.tail(max(5, n_velas))
    if visibles.empty:
        return None
    inicio = visibles.index[0]
    fin = visibles.index[-1] + _DURACION.get(marco, pd.Timedelta(minutes=5)) - pd.Timedelta(minutes=1)
    df5 = datos_tk.get("5m")
    usa_5m = (
        marco in ("5m", "15m", "1h", "4h")
        and isinstance(df5, pd.DataFrame)
        and not df5.empty
        and df5.index[0] <= inicio
    )
    perfil = perfil_volumen_sesion(df5 if usa_5m else df_marco, inicio=inicio, fin=fin, horario_normal=usa_5m)
    if not isinstance(perfil, dict):
        return None
    try:
        return sanear_json(
            {
                "volumen": [float(x) for x in perfil["volumen"]],
                "centros": [float(x) for x in perfil["centros"]],
                "i_poc": int(perfil["i_poc"]),
                "i_val": int(perfil["i_val"]),
                "i_vah": int(perfil["i_vah"]),
                "poc": _num(perfil.get("poc")),
                "vah": _num(perfil.get("vah")),
                "val": _num(perfil.get("val")),
            }
        )
    except (KeyError, TypeError, ValueError):
        return None


def _posiciones(ticker: str) -> list[dict]:
    from positions_manager import PositionManager

    salida = []
    for p in leer_con_reintento(PositionManager.cargar_posiciones, por_defecto=[]) or []:
        if not isinstance(p, dict) or str(p.get("estado", "ABIERTA")).upper() != "ABIERTA":
            continue
        if str(p.get("ticker", "")).strip().upper() != ticker:
            continue
        salida.append(
            {
                "direccion": str(p.get("direccion", "LONG")).upper(),
                "ficticia": bool(p.get("ficticia", False)),
                "entrada": _num(p.get("precio_entrada")),
                "sl": _num(p.get("sl")),
                "tp": _num(p.get("tp")),
            }
        )
    return salida


@router.get("/grafico/{ticker}/{marco}", response_model=GraficoResponse)
def obtener_grafico(
    ticker: str,
    marco: str,
    n_velas: int = Query(120, ge=5, le=MAX_VELAS, description="Velas visibles (para el perfil de volumen)."),
    niveles_htf: bool = Query(True, description="Máx./mín. 1D·1W·1M a ≤ 3 ATR (solo 5m, 15m y 1h)."),
    perfil_volumen: bool = Query(False),
) -> GraficoResponse:
    from advisor.niveles_htf import NIVELES_HTF_MARCOS, niveles_htf_cercanos
    from intraday_advisor import MultiTimeframeIntradayAdvisor
    from nucleo.esquema_heatmaps_macro import estilo_activo

    marco_norm = normalizar_marco_o_404(marco)
    tk = str(ticker or "").strip().upper()
    if not tk or len(tk) > 15:
        raise HTTPException(status_code=404, detail="Ticker no válido.")
    _silenciar_avisos_streamlit()
    es_swing = estilo_activo(marco_norm) == "Swing Trading"
    base = {"ticker": tk, "marco": marco_norm, "es_swing": es_swing}

    meta, paquete = leer_paquete_datos_vivo_seguro()
    if not isinstance(meta, dict) or not isinstance(paquete, dict):
        return GraficoResponse(disponible=False, motivo="El motor aún no ha publicado velas.", **base)
    datos_mtf = _unir_marcos(paquete.get("tickers"), paquete.get("intra") or {}, paquete.get("diario") or {})
    datos_tk = datos_mtf.get(tk)
    df = (datos_tk or {}).get(marco_norm)
    if not isinstance(df, pd.DataFrame) or df.empty:
        return GraficoResponse(
            disponible=False, motivo=f"No hay datos disponibles para graficar {tk} en el marco {marco_norm}.", **base
        )

    df = df.tail(MAX_VELAS)
    tiempos = [_segundos_ny(t) for t in df.index]
    velas = []
    for t, o, h, l, c, v in zip(tiempos, df["Open"], df["High"], df["Low"], df["Close"], df.get("Volume", [None] * len(df))):
        fo, fh, fl, fc = _num(o), _num(h), _num(l), _num(c)
        if None in (fo, fh, fl, fc):
            continue
        velas.append({"time": t, "open": fo, "high": fh, "low": fl, "close": fc, "volume": _num(v) or 0.0})

    st_dir = pd.to_numeric(df.get("SuperTrend_Dir"), errors="coerce") if "SuperTrend_Dir" in df.columns else None
    series = {
        "vwap": _serie(df, "VWAP", tiempos),
        "ema9": _serie(df, "EMA_9", tiempos),
        "ema21": _serie(df, "EMA_21", tiempos),
        "squeeze_mom": _serie(df, "Squeeze_Mom", tiempos),
    }
    if not es_swing:
        series["vwap_sup"] = _serie(df, "VWAP_Upper_2", tiempos)
        series["vwap_inf"] = _serie(df, "VWAP_Lower_2", tiempos)
    if st_dir is not None:
        series["supertrend_alcista"] = _serie(df, "SuperTrend", tiempos, list(st_dir == 1))
        series["supertrend_bajista"] = _serie(df, "SuperTrend", tiempos, list(st_dir == -1))
    squeeze_on = (
        [{"time": t, "on": bool(v)} for t, v in zip(tiempos, df["Squeeze_On"])] if "Squeeze_On" in df.columns else []
    )

    orb_h, orb_l = _orb(datos_tk) if not es_swing else (None, None)
    try:
        niveles = MultiTimeframeIntradayAdvisor.extraer_niveles_clave(datos_tk, marco=marco_norm) or {}
    except Exception:
        niveles = {}
    niveles_clave = [
        {"nombre": str(k), "valor": float(v)} for k, v in niveles.items() if _num(v) is not None and float(v) > 0
    ]
    htf: list[dict] = []
    if niveles_htf and not es_swing and marco_norm in NIVELES_HTF_MARCOS:
        try:
            for nv in niveles_htf_cercanos(datos_tk, marco_norm) or []:
                val = _num(nv.get("nivel"))
                if val is not None:
                    htf.append({"tipo": str(nv.get("tipo", "")), "nivel": val, "marcos": list(nv.get("marcos") or [])})
        except Exception:
            htf = []

    ult = df.iloc[-1]
    periodo = _PERIODO_SEG.get(marco_norm)
    return GraficoResponse(
        disponible=True,
        datos_id=str(meta.get("id")) if meta.get("id") else None,
        velas=velas,
        series=series,
        squeeze_on=squeeze_on,
        orb_high=orb_h,
        orb_low=orb_l,
        niveles_clave=niveles_clave,
        niveles_htf=htf,
        niveles_htf_disponible=(not es_swing and marco_norm in NIVELES_HTF_MARCOS),
        perfil=_perfil(datos_tk, df, marco_norm, n_velas) if perfil_volumen else None,
        posiciones=_posiciones(tk),
        ultimo_cierre=_num(ult["Close"]),
        ultima_alcista=bool(_num(ult["Close"]) is not None and _num(ult["Close"]) >= (_num(ult["Open"]) or 0.0)),
        cierre_vela_ms=(
            int((pd.Timestamp(df.index[-1]).timestamp() + periodo) * 1000) if periodo else None
        ),
        **base,
    )
