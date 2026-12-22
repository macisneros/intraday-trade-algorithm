"""Endpoint `GET /api/grafico/{ticker}/{marco}`: datos de la pestaña «4️⃣ Gráfico y Estructura».

Velas e indicadores ya calculados que publicó el motor (`datos_vivo.pkl`), más lo que la pestaña de
Streamlit dibuja encima: rango ORB, niveles clave, máx./mín. 1D·1W·1M cercanos, perfil de volumen y las
líneas de las posiciones abiertas del activo. Solo lectura: nunca escribe, y solo la 👻 vela fantasma y el precio en vivo
(`GET /api/grafico/{ticker}/{marco}/fantasma`) pide a Yahoo las velas de hoy del activo.

Las horas se envían como «hora de Nueva York escrita como si fuera UTC» (segundos), que es como
lightweight-charts muestra la hora local de la bolsa sin convertirla a la zona del navegador.

Este módulo NO importa ui/ ni streamlit.
"""
from __future__ import annotations

import math
import threading
from collections import OrderedDict

import pandas as pd
from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import BaseModel

from api.esquemas import GraficoResponse, VelaFantasmaResponse
from api.lectura_segura import leer_con_reintento, leer_paquete_datos_vivo_seguro, normalizar_marco_o_404
from api.rutas.ajustes import _exigir_origen_local
from api.rutas.radar import (
    COLUMNAS_RESUMEN_GRAFICO,
    _modelo_calibracion,
    _params_de_marco,
    _silenciar_avisos_streamlit,
    _tableros_de_marco,
    _unir_marcos,
)
from api.seguridad import sanear_json
from nucleo import grafico_calculos, motor_estado, ticker_cache_disco

router = APIRouter(prefix="/api", tags=["grafico"])

_GRAF_CACHE_MAX = 32
_GRAF_CACHE_LOCK = threading.Lock()
_CACHE_VOTOS: "OrderedDict[tuple, list[dict]]" = OrderedDict()
_CACHE_CONF: "OrderedDict[tuple, dict]" = OrderedDict()


def _graf_cache_get(cache: OrderedDict, clave):
    with _GRAF_CACHE_LOCK:
        if clave in cache:
            cache.move_to_end(clave)
            return True, cache[clave]
    return False, None


def _graf_cache_put(cache: OrderedDict, clave, valor) -> None:
    with _GRAF_CACHE_LOCK:
        cache[clave] = valor
        cache.move_to_end(clave)
        while len(cache) > _GRAF_CACHE_MAX:
            cache.popitem(last=False)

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
                # Para el bloque «Tu operación» del modo básico.
                "id": str(p.get("id", "") or ""),
                "cantidad": _num(p.get("cantidad")),
                "entrada_ts": str(p.get("entrada_ts", "") or ""),
                "marco": str(p.get("marco", "") or ""),
            }
        )
    return salida


class CerrarAvisoBody(BaseModel):
    tipo: str
    clave: str
    valor: str = ""


@router.post("/grafico/avisos/cerrar")
def cerrar_aviso(cuerpo: CerrarAvisoBody, request: Request) -> dict:
    """Cierra y persiste un aviso de la pestaña 4 en `.ticker_cache.json`."""
    _exigir_origen_local(request)
    try:
        return grafico_calculos.cerrar_aviso_grafico(cuerpo.tipo, cuerpo.clave, cuerpo.valor)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


class ListaGraficoBody(BaseModel):
    tickers: list[str] = []
    activo: str = ""


@router.get("/grafico/lista-personalizada")
def obtener_lista_grafico() -> dict:
    """Lee la lista personalizada de la pestaña 4 compartida con Streamlit en `.ticker_cache.json`."""
    tks, activo = leer_con_reintento(
        lambda: ticker_cache_disco.cargar_lista_ui_desde_disco("tab3_grafico"), por_defecto=([], "")
    )
    return {"tickers": list(tks), "activo": str(activo or "")}


@router.put("/grafico/lista-personalizada")
def guardar_lista_grafico(cuerpo: ListaGraficoBody, request: Request) -> dict:
    """Persiste la lista personalizada de la pestaña 4 en `.ticker_cache.json`."""
    _exigir_origen_local(request)
    ticker_cache_disco.guardar_lista_ui_en_disco("tab3_grafico", cuerpo.tickers, activo=cuerpo.activo)
    tks, activo = ticker_cache_disco.cargar_lista_ui_desde_disco("tab3_grafico")
    return {"ok": True, "tickers": tks, "activo": activo}


@router.get("/grafico/{ticker}/{marco}", response_model=GraficoResponse)
def obtener_grafico(
    ticker: str,
    marco: str,
    n_velas: int = Query(120, ge=5, le=MAX_VELAS, description="Velas visibles (para el perfil de volumen)."),
    niveles_htf: bool = Query(True, description="Máx./mín. 1D·1W·1M a ≤ 3 ATR (solo 5m, 15m y 1h)."),
    perfil_volumen: bool = Query(False),
    inferior: str = Query("volumen", description="Panel inferior: volumen | squeeze | votos | confluencia."),
    solo_activo_avisos: bool = Query(False, description="Si True, solo devuelve avisos del activo en vista."),
    activos_avisos: str = Query("", description="Lista separada por comas de activos visibles para avisos."),
    desde_fecha: str = Query("", description="Fecha NY inicio (YYYY-MM-DD)."),
    desde_hora: str = Query("", description="Hora NY inicio (HH:MM)."),
    hasta_fecha: str = Query("", description="Fecha NY fin (YYYY-MM-DD)."),
    hasta_hora: str = Query("", description="Hora NY fin (HH:MM)."),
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
    from api.rutas.replay import aplicar_replay_a_datos

    datos_mtf, en_replay, replay_ts_iso, _ = aplicar_replay_a_datos(datos_mtf, marco_norm)
    datos_tk = datos_mtf.get(tk)
    df = (datos_tk or {}).get(marco_norm)
    if not isinstance(df, pd.DataFrame) or df.empty:
        return GraficoResponse(
            disponible=False, motivo=f"No hay datos disponibles para graficar {tk} en el marco {marco_norm}.", **base
        )

    df = df.tail(MAX_VELAS)

    # Sesiones disponibles y horas por sesión (para selector Desde/Hasta sesión y hora).
    sesiones_disp: list[str] = []
    horas_por_sesion: dict[str, list[str]] = {}
    if isinstance(df.index, pd.DatetimeIndex) and not df.empty:
        idx_ny = (
            df.index.tz_convert("America/New_York")
            if df.index.tz is not None
            else df.index
        )
        fechas_s = sorted({ts.strftime("%Y-%m-%d") for ts in idx_ny}, reverse=True)[:20]
        sesiones_disp = fechas_s
        if marco_norm not in ("1D", "1W"):
            for f_s in fechas_s:
                hrs = sorted({ts.strftime("%H:%M") for ts in idx_ny if ts.strftime("%Y-%m-%d") == f_s})
                horas_por_sesion[f_s] = hrs

    # Ventana visible solicitada (solo marcos intradía, igual que `recortar_velas_visibles` en Streamlit).
    rango_desde_ts: int | None = None
    rango_hasta_ts: int | None = None
    hasta_seleccionado = (not es_swing) and bool(hasta_fecha.strip())
    df_rango = df
    if (not es_swing) and (desde_fecha.strip() or hasta_seleccionado) and isinstance(df.index, pd.DatetimeIndex) and not df.empty:
        idx_ny = df.index.tz_convert("America/New_York").tz_localize(None) if df.index.tz is not None else df.index
        mask = pd.Series(True, index=df.index)
        if desde_fecha.strip():
            try:
                t_d = pd.Timestamp(f"{desde_fecha.strip()} {desde_hora.strip() or '00:00'}")
                mask = mask & (idx_ny >= t_d)
            except Exception:
                pass
        if hasta_seleccionado:
            try:
                t_h = pd.Timestamp(f"{hasta_fecha.strip()} {hasta_hora.strip() or '23:59'}")
                mask = mask & (idx_ny <= t_h)
            except Exception:
                pass
        sub = df.loc[mask]
        if not sub.empty:
            df_rango = sub
            rango_desde_ts = _segundos_ny(sub.index[0])
            rango_hasta_ts = _segundos_ny(sub.index[-1])
    hay_rango = rango_desde_ts is not None or rango_hasta_ts is not None
    n_velas_eff = len(df_rango) if hay_rango else n_velas
    # Como Streamlit (`recortar_velas_visibles`): con Desde/Hasta solo se dibujan las velas de esa ventana.
    # Los indicadores ya vienen calculados con todo el historial, así que no cambian al recortar.
    # Sin ventana, solo las últimas `n_velas` (como `recortar_velas_visibles` con `df.tail(n)`): así las velas,
    # los indicadores y el panel de votos/confluencia cubren el mismo tramo.
    df_vis = df_rango if hay_rango else df.tail(n_velas)
    t_vis = [_segundos_ny(t) for t in df_vis.index]
    velas = []
    for t, o, h, l, c, v in zip(
        t_vis, df_vis["Open"], df_vis["High"], df_vis["Low"], df_vis["Close"], df_vis.get("Volume", [None] * len(df_vis))
    ):
        fo, fh, fl, fc = _num(o), _num(h), _num(l), _num(c)
        if None in (fo, fh, fl, fc):
            continue
        velas.append({"time": t, "open": fo, "high": fh, "low": fl, "close": fc, "volume": _num(v) or 0.0})

    st_dir = pd.to_numeric(df_vis.get("SuperTrend_Dir"), errors="coerce") if "SuperTrend_Dir" in df_vis.columns else None
    series = {
        "vwap": _serie(df_vis, "VWAP", t_vis),
        "ema9": _serie(df_vis, "EMA_9", t_vis),
        "ema21": _serie(df_vis, "EMA_21", t_vis),
        "squeeze_mom": _serie(df_vis, "Squeeze_Mom", t_vis),
    }
    if not es_swing:
        series["vwap_sup"] = _serie(df_vis, "VWAP_Upper_2", t_vis)
        series["vwap_inf"] = _serie(df_vis, "VWAP_Lower_2", t_vis)
    if st_dir is not None:
        series["supertrend_alcista"] = _serie(df_vis, "SuperTrend", t_vis, list(st_dir == 1))
        series["supertrend_bajista"] = _serie(df_vis, "SuperTrend", t_vis, list(st_dir == -1))
    squeeze_on = (
        [{"time": t, "on": bool(v)} for t, v in zip(t_vis, df_vis["Squeeze_On"])]
        if "Squeeze_On" in df_vis.columns
        else []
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

    # Paneles opcionales (votos por vela / confluencia EMA) y avisos cerrables.
    foto = leer_con_reintento(motor_estado.leer_foto_config, por_defecto=None)
    params_cfg = (foto.get("params") if isinstance(foto, dict) else None) or {}
    params_eff = dict(params_cfg) if isinstance(params_cfg, dict) else {}
    estado_ui_eff: dict = {}
    cuadro_est: pd.DataFrame | None = None
    advisor_activo = None
    if isinstance(foto, dict) and isinstance(params_cfg, dict):
        try:
            sel = _params_de_marco(dict(params_cfg), foto, marco_norm)
            if sel is not None:
                params_m, estado_ui = sel
                estado_ui_eff = dict(estado_ui or {})
                if en_replay and replay_ts_iso:
                    params_m = {**params_m, "modo_replay": True, "replay_ts_iso": replay_ts_iso}
                params_eff = params_m
                advisor_activo, _, cuadro_est, _ = _tableros_de_marco(
                    paquete, foto, params_m, estado_ui, datos_mtf, marco_norm
                )
        except Exception:
            cuadro_est = None
            advisor_activo = None
    if not isinstance(cuadro_est, pd.DataFrame):
        cuadro_est = None

    votos_out: list[dict] = []
    confluencia_out: dict | None = None
    inf_norm = str(inferior or "volumen").strip().lower()
    if inf_norm in ("votos", "confluencia"):
        try:
            from api.rutas.radar import _firma as _firma_radar

            datos_id_g = str(meta.get("id") or "")
            firma_g = _firma_radar(params_eff, estado_ui_eff)
            vis_sig = (len(df_vis), t_vis[0] if t_vis else 0, t_vis[-1] if t_vis else 0)
            rep_sig = str(replay_ts_iso or "") if en_replay else ""
            advisor = advisor_activo
            if advisor is None:
                adv_kwargs = {
                    "filtros_combustible_activos": bool(params_eff.get("filtros_combustible_activos", False)),
                    "rvol_min_senal": float(params_eff.get("rvol_min_senal", 1.10)),
                    "rvol_min_ruptura": float(params_eff.get("rvol_min_ruptura", 1.25)),
                    "rango_orb_min_pct": float(params_eff.get("rango_orb_min_pct", 0.25)),
                    "filtro_calidad_vela": bool(params_eff.get("filtro_calidad_vela", True)),
                }
                if params_eff.get("umbral_veredicto") is not None:
                    adv_kwargs["umbral_veredicto"] = float(params_eff["umbral_veredicto"])
                advisor = MultiTimeframeIntradayAdvisor(**adv_kwargs)
            # Igual que Streamlit: siempre pasamos el historial completo para calentamiento real de
            # indicadores/EMA y recortamos la salida a `df_vis` (sin desalinear SPY ni la última vela).
            if inf_norm == "votos":
                clave_v = (datos_id_g, tk, marco_norm, rep_sig, firma_g, vis_sig)
                hit_v, val_v = _graf_cache_get(_CACHE_VOTOS, clave_v)
                if hit_v:
                    votos_out = val_v
                else:
                    votos_out = grafico_calculos.calcular_votos_por_vela(
                        advisor,
                        df,
                        datos_tk.get("5m"),
                        es_swing,
                        n_velas=n_velas_eff,
                        df_vis=df_vis,
                    )
                    _graf_cache_put(_CACHE_VOTOS, clave_v, votos_out)
            else:
                import config as _cfg_mod

                periodo_ema = int(
                    params_eff.get("ema_confluencia_periodo")
                    or getattr(_cfg_mod, "CONFLUENCIA_EMA_PERIODO", 9)
                    or 9
                )
                conf_actual = None
                if cuadro_est is not None and {"Ticker", "Confluencia"}.issubset(cuadro_est.columns):
                    m_fila = cuadro_est[cuadro_est["Ticker"].astype(str).str.upper() == tk]
                    if not m_fila.empty:
                        conf_actual = _num(m_fila.iloc[0]["Confluencia"])
                clave_c = (
                    datos_id_g,
                    tk,
                    marco_norm,
                    rep_sig,
                    firma_g,
                    vis_sig,
                    periodo_ema,
                    round(conf_actual, 4) if conf_actual is not None else None,
                )
                hit_c, val_c = _graf_cache_get(_CACHE_CONF, clave_c)
                if hit_c:
                    confluencia_out = val_c
                else:
                    df_spy = (datos_mtf.get("SPY") or {}).get(marco_norm)
                    confluencia_out = grafico_calculos.calcular_confluencia_por_vela(
                        advisor,
                        tk,
                        marco_norm,
                        datos_tk,
                        df_spy,
                        es_swing,
                        n_velas=n_velas_eff,
                        periodo_ema=periodo_ema,
                        confluencia_actual=conf_actual,
                        df_vis=df_vis,
                    )
                    _graf_cache_put(_CACHE_CONF, clave_c, confluencia_out)
        except Exception:
            votos_out = []
            confluencia_out = None

    if solo_activo_avisos:
        lista_av = [tk]
    elif activos_avisos.strip():
        lista_av = [x.strip().upper() for x in activos_avisos.split(",") if x.strip()]
    else:
        # Se descargan también los activos con posición abierta fuera del Radar: aquí no se avisan.
        en_radar = {str(t).strip().upper() for t in (params_eff.get("tickers") or [])} | {tk}
        lista_av = [t for t in datos_mtf if t in en_radar]

    avisos_out = grafico_calculos.construir_avisos_grafico(
        cuadro_est=cuadro_est,
        marco=marco_norm,
        datos_mtf=datos_mtf,
        activos_visibles=lista_av,
        params=params_eff,
        es_swing=es_swing,
        niveles_htf_activo=niveles_htf,
    )

    espacio_usd: float | None = None
    r_espacio: float | None = None
    if cuadro_est is not None and "Ticker" in cuadro_est.columns:
        m_row = cuadro_est[cuadro_est["Ticker"].astype(str).str.upper() == tk]
        if not m_row.empty:
            if "Espacio_USD" in m_row.columns:
                espacio_usd = _num(m_row.iloc[0]["Espacio_USD"])
            if "R_Espacio" in m_row.columns:
                r_espacio = _num(m_row.iloc[0]["R_Espacio"])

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
        perfil=_perfil(datos_tk, df_rango, marco_norm, n_velas_eff) if perfil_volumen else None,
        posiciones=_posiciones(tk),
        ultimo_cierre=_num(ult["Close"]),
        ultima_alcista=bool(_num(ult["Close"]) is not None and _num(ult["Close"]) >= (_num(ult["Open"]) or 0.0)),
        cierre_vela_ms=(
            int(
                (
                    (
                        pd.Timestamp(df.index[-1]).tz_localize("America/New_York")
                        if pd.Timestamp(df.index[-1]).tzinfo is None
                        else pd.Timestamp(df.index[-1])
                    ).timestamp()
                    + periodo
                )
                * 1000
            )
            if periodo
            else None
        ),
        votos=sanear_json(votos_out),
        confluencia=sanear_json(confluencia_out) if confluencia_out is not None else None,
        avisos=sanear_json(avisos_out),
        sesiones_disponibles=sesiones_disp,
        horas_por_sesion=horas_por_sesion,
        rango_desde_ts=rango_desde_ts,
        rango_hasta_ts=rango_hasta_ts,
        espacio_usd=espacio_usd,
        r_espacio=r_espacio,
        **base,
    )


@router.get("/grafico/{ticker}/{marco}/fantasma", response_model=VelaFantasmaResponse)
def obtener_vela_fantasma(
    ticker: str,
    marco: str,
    cierre: float | None = Query(None, gt=0, description="Precio al que cerraría; sin él, el último de Yahoo."),
) -> VelaFantasmaResponse:
    """👻 Veredicto del activo si la vela en curso cerrara a ese precio; la apertura, el máximo, el mínimo y el volumen
    son los que lleva la vela en Yahoo. No guarda nada ni cambia el veredicto real."""
    from datetime import datetime

    from api.rutas.replay import aplicar_replay_a_datos
    from nucleo import config_persistencia, cuadro_ejecucion, macro_automatico, vela_fantasma as vf
    from nucleo.esquema_heatmaps_macro import estilo_activo

    marco_norm = normalizar_marco_o_404(marco)
    tk = str(ticker or "").strip().upper()
    if not tk or len(tk) > 15:
        raise HTTPException(status_code=404, detail="Ticker no válido.")
    _silenciar_avisos_streamlit()

    def _no(motivo: str) -> VelaFantasmaResponse:
        return VelaFantasmaResponse(disponible=False, motivo=motivo, ticker=tk, marco=marco_norm)

    if marco_norm not in vf.MARCOS:
        return _no("La vela fantasma funciona en 5m, 15m, 1h y 4h.")
    _, paquete = leer_paquete_datos_vivo_seguro()
    foto = leer_con_reintento(motor_estado.leer_foto_config, por_defecto=None)
    if not isinstance(paquete, dict) or not isinstance(foto, dict) or not isinstance(foto.get("params"), dict):
        return _no("El motor aún no ha publicado velas.")
    datos_mtf = _unir_marcos(paquete.get("tickers"), paquete.get("intra") or {}, paquete.get("diario") or {})
    datos_mtf, en_replay, replay_ts, _ = aplicar_replay_a_datos(datos_mtf, marco_norm)
    sel = _params_de_marco(dict(foto["params"]), foto, marco_norm)
    if sel is None:
        return _no(f"El marco {marco_norm} aún no tiene ajustes guardados.")
    params_m, estado_ui = sel
    if en_replay and replay_ts:
        params_m = {**params_m, "modo_replay": True, "replay_ts_iso": replay_ts}
    cfg = leer_con_reintento(config_persistencia.cargar_configuracion, por_defecto={}) or {}
    extendido = bool(cfg.get("horario_extendido", False))
    ahora = None if en_replay else datetime.now(vf.TZ_NY)
    datos_tk = datos_mtf.get(tk) or {}
    if ahora is not None:
        datos_tk = vf.solo_cerradas(datos_tk, ahora, extendido)
    df = datos_tk.get(marco_norm)
    if not isinstance(df, pd.DataFrame) or df.empty:
        return _no(f"No hay velas de {tk} en {marco_norm}.")
    inicio, motivo = vf.inicio_vela(df.index[-1], marco_norm, ahora, extendido)
    if inicio is None:
        return _no(motivo)
    fin = vf.calcular_fin_vela_ny(inicio, marco_norm, incluir_extendido=extendido)

    ultimo = float(df["Close"].iloc[-1])
    viva = None
    if ahora is not None:
        try:
            viva = vf.vela_en_vivo(tk, inicio, fin, extendido)
        except Exception:
            viva = None
    real = viva or {"open": ultimo, "high": ultimo, "low": ultimo, "close": ultimo, "volume": 0.0}
    precio = cierre or real["close"]
    habitual = vf.volumen_habitual(df[df.index < inicio], inicio, marco_norm)
    vela = {
        "open": real["open"],
        "high": max(real["high"], precio),
        "low": min(real["low"], precio),
        "close": precio,
        "volume": vf.volumen_al_cierre(real["volume"], habitual, inicio, fin, ahora),
    }

    # El régimen del día sale de las velas de todo el mercado, como en el veredicto real.
    params_radar = params_m
    params_m = macro_automatico.aplicar(params_m, datos_mtf)
    # Copia aparte: `datos_mtf` se usa abajo para el veredicto real, que se guarda en la caché del Radar.
    referencia: dict = {}
    if tk != "SPY" and "SPY" in datos_mtf:
        spy = vf.solo_cerradas(datos_mtf["SPY"], ahora, extendido) if ahora is not None else datos_mtf["SPY"]
        referencia = {"SPY": vf.referencia_al_dia(spy, marco_norm, inicio)}
    reales = None
    if viva is not None and marco_norm != "5m" and isinstance(datos_tk.get("5m"), pd.DataFrame):
        reales = vf.reales_de_5m(tk, inicio, fin, ahora, extendido, datos_tk["5m"], precio)
    velas_tk = vf.con_vela(datos_tk, marco_norm, inicio, vela, extendido, reales)
    asesor, cuadro_tk = vf.tablero(params_m, estado_ui, referencia, tk, velas_tk)
    if cuadro_tk is None:
        return _no(f"No hay velas suficientes de {tk} para evaluar el marco {marco_norm}.")
    fila = vf.fila_de(cuadro_tk)
    # Lo que esa vela dibuja en el gráfico inferior.
    df_vela = velas_tk[marco_norm]
    try:
        votos = grafico_calculos.calcular_votos_por_vela(
            asesor, df_vela, velas_tk.get("5m"), estilo_activo(marco_norm) == "Swing Trading", df_vis=df_vela.tail(1)
        )
    except Exception:
        votos = []
    ult_vela = df_vela.iloc[-1]
    abajo = {
        "volumen": real["volume"],
        "volumen_estimado": vela["volume"],
        "squeeze": _num(ult_vela.get("Squeeze_Mom")),
        "squeeze_on": bool(ult_vela["Squeeze_On"]) if "Squeeze_On" in df_vela.columns else None,
        "votos": votos[-1] if votos else None,
        "conf": _num(fila.get("Score_Total")),
    }
    # La misma tabla que el Radar, con el mismo modelo de Prob. Éxito y solo este activo.
    modelo = _modelo_calibracion(
        params_radar,
        marco_norm,
        datos_mtf,
        str(paquete.get("id") or "") or None,
        str(replay_ts or "") if en_replay else "",
        contexto={"datos_mtf": datos_mtf, "estado_ui": estado_ui, "foto": foto, "paquete": paquete},
    )
    tabla = cuadro_ejecucion.construir_tabla_ejecucion(
        params=params_m, datos_mtf={**referencia, tk: velas_tk}, cuadro_est=cuadro_tk, modelo_calibracion=modelo
    )["df_ejecucion"]
    resumen_fila = {c: tabla.iloc[0][c] for c in ("Ticker", *COLUMNAS_RESUMEN_GRAFICO) if c in tabla.columns}
    resumen_fila = sanear_json({**resumen_fila, "Veredicto": fila.get("Veredicto")})
    actual: dict = {}
    try:
        _, _, cuadro, _ = _tableros_de_marco(paquete, foto, sel[0] if not en_replay else params_m, estado_ui, datos_mtf, marco_norm)
        m = cuadro[cuadro["Ticker"].astype(str).str.upper() == tk]
        actual = m.iloc[0].to_dict() if not m.empty else {}
    except Exception:
        actual = {}
    return VelaFantasmaResponse(
        disponible=True,
        ticker=tk,
        marco=marco_norm,
        time=_segundos_ny(inicio),
        horario=f"{inicio:%H:%M}–{fin:%H:%M}",
        en_vivo=viva is not None,
        antiguedad_seg=round(viva["antiguedad_seg"], 1) if viva else None,
        abajo=sanear_json(abajo),
        open=real["open"],
        high=real["high"],
        low=real["low"],
        close=real["close"],
        cierre=precio,
        ultimo_cierre=ultimo,
        atr=_num(df["ATR"].iloc[-1]) if "ATR" in df.columns else None,
        veredicto=str(fila.get("Veredicto") or ""),
        confluencia=_num(fila.get("Score_Total")),
        falta_confirmar=vf.falta_confirmar(params_m, fila),
        sl=_num(fila.get("SL")),
        tp=_num(fila.get("TP")),
        veredicto_actual=str(actual.get("Veredicto") or ""),
        confluencia_actual=_num(actual.get("Score_Total")),
        resumen_fila=resumen_fila,
        espacio_usd=_num(fila.get("Espacio_USD")),
        r_espacio=_num(fila.get("R_Espacio")),
    )
