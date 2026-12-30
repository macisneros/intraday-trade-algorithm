"""Endpoint `GET /api/grafico/{ticker}/{marco}`: datos de la pestaña «4️⃣ Gráfico y Estructura».

Velas e indicadores ya calculados que publicó el motor (`datos_vivo.pkl`), más lo que la pestaña de
Streamlit dibuja encima: rango ORB, niveles clave, máx./mín. 1D·1W·1M cercanos, perfil de volumen y las
líneas de las posiciones abiertas del activo. Solo lectura: nunca escribe, y solo la 👻 vela fantasma y el precio en vivo
(`GET /api/grafico/{ticker}/{marco}/fantasma` y `/barrido`) pide a Yahoo las velas de hoy del activo; en criptos y divisas,
también el gráfico si la bolsa está cerrada, porque el motor no descarga.

Las horas se envían como «hora de Nueva York escrita como si fuera UTC» (segundos), que es como
lightweight-charts muestra la hora local de la bolsa sin convertirla a la zona del navegador.

Este módulo NO importa ui/ ni streamlit.
"""
from __future__ import annotations

import copy
import math
import threading
from collections import OrderedDict
from types import SimpleNamespace

import pandas as pd
from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import BaseModel

from api.esquemas import BarridoActivosResponse, BarridoResponse, GraficoResponse, PuntoBarrido, RangoBarrido, VelaFantasmaResponse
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
from nucleo import grafico_calculos, motor_estado, pares, ticker_cache_disco
from sync_scheduler import calcular_fin_vela_ny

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


def _cierre_vela_ms(inicio, marco: str, extendido: bool, clase: str = "") -> int | None:
    """Hora a la que cierra la vela (ms), también si la sesión acaba antes que ella."""
    fin = calcular_fin_vela_ny(inicio, marco, incluir_extendido=extendido, clase=clase)
    return int(fin.timestamp() * 1000) if fin is not None else None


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


def _recorrido(datos_tk: dict, tk: str, en_replay: bool) -> dict | None:
    """Lo recorrido en la última sesión frente al ATR diario; `es_hoy`, si esa sesión es la de hoy (en Replay, siempre)."""
    clase = pares.clase(tk)
    try:
        r = grafico_calculos.recorrido_diario(datos_tk, clase)
    except Exception:
        return None
    if r is None:
        return None
    ahora = pd.Timestamp.now(tz="America/New_York")
    hoy = pares.dia_de(ahora, clase).date() if clase else ahora.date()
    return {
        "dia": r["dia"].isoformat(),
        "es_hoy": bool(en_replay or r["dia"] == hoy),
        "desde": _segundos_ny(r["inicio"]),
        "hasta": _segundos_ny(r["fin"]),
        "maximo": r["maximo"],
        "minimo": r["minimo"],
        "atr_diario": r["atr_diario"],
    }


def _perfil(datos_tk: dict, df_marco: pd.DataFrame, marco: str, n_velas: int, todo_el_dia: bool = False) -> dict | None:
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
    perfil = perfil_volumen_sesion(df5 if usa_5m else df_marco, inicio=inicio, fin=fin, horario_normal=usa_5m and not todo_el_dia)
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


def _evolucion(p: dict, todas: list, datos_tk: dict, limite: pd.Timestamp | None) -> dict:
    """Lo que necesita el panel «Tu operación»: desde cuándo se mide, el mejor precio que hubo entre venta y venta, las
    ventas (la última, el cierre, si ya la cerraste) y cuántas acciones quedan. Vacío si en ⏪ Replay aún no existía."""
    from positions_manager import _normalizar_ts_ny, ultima_compra_ts

    entrada = _normalizar_ts_ny(p.get("entrada_ts"))
    if entrada is None:
        return {}
    # Tras añadir acciones, desde la última compra: antes, el precio medio era otro.
    compra = ultima_compra_ts(p)
    desde = max(entrada, compra) if compra is not None else entrada
    cerrada = str(p.get("estado", "ABIERTA")).upper() == "CERRADA"
    salida = _normalizar_ts_ny(p.get("salida_ts")) if cerrada else None
    if (cerrada and salida is None) or (limite is not None and max(desde, salida or desde) > limite):
        return {}
    ventas = []
    for v in todas:
        if not isinstance(v, dict) or not p.get("id") or v.get("posicion_origen_id") != p.get("id"):
            continue
        ts = _normalizar_ts_ny(v.get("salida_ts"))
        if ts is not None and ts >= desde and (limite is None or ts <= limite):
            ventas.append((ts, _num(v.get("precio_salida")), _num(v.get("cantidad"))))
    if cerrada:
        ventas.append((salida, _num(p.get("precio_salida")), _num(p.get("cantidad"))))
    ventas = sorted((v for v in ventas if v[1] is not None and v[2]), key=lambda v: v[0])
    largo = str(p.get("direccion", "LONG")).upper() != "SHORT"
    mejores = grafico_calculos.maximos_a_favor(datos_tk, desde, largo, [v[0] for v in ventas], salida)
    return {
        "desde_ts": _segundos_ny(desde),
        "promediada": desde > entrada,
        "mejores": [{"precio": m["precio"], "time": _segundos_ny(m["cuando"]), "solo_dia": m["solo_dia"]} for m in mejores],
        "ventas": [{"time": _segundos_ny(ts), "precio": precio, "cantidad": cantidad} for ts, precio, cantidad in ventas],
        "cerrada_ts": _segundos_ny(salida) if salida is not None else None,
    }


def _posiciones(ticker: str, datos_tk: dict, limite: pd.Timestamp | None = None) -> tuple[list[dict], dict | None]:
    """Las posiciones abiertas de ese activo y la última que cerraste (antes las reales; en ⏪ Replay, las ficticias)."""
    from positions_manager import PositionManager

    todas = leer_con_reintento(PositionManager.cargar_posiciones, por_defecto=[]) or []

    def _fila(p: dict) -> dict:
        try:
            evolucion = _evolucion(p, todas, datos_tk, limite)
        except Exception:
            evolucion = {}
        return {
            **evolucion,
            "direccion": str(p.get("direccion", "LONG")).upper(),
            "ficticia": bool(p.get("ficticia", False)),
            "entrada": _num(p.get("precio_entrada")),
            "sl": _num(p.get("sl")),
            # Lo que arriesgabas por acción al entrar: la R se mide con él aunque hayas movido el Stop.
            "riesgo_unitario": PositionManager.calcular_riesgo_unitario_inicial(p),
            "cambio_usd": pares.cambio(p.get("ticker"), p.get("precio_entrada")),
            "tp": _num(p.get("tp")),
            # Para el bloque «Tu operación» del modo básico.
            "id": str(p.get("id", "") or ""),
            "cantidad": _num(p.get("cantidad")),
            "entrada_ts": str(p.get("entrada_ts", "") or ""),
            "marco": str(p.get("marco", "") or ""),
        }

    abiertas, cerradas = [], []
    for p in todas:
        if not isinstance(p, dict) or str(p.get("ticker", "")).strip().upper() != ticker:
            continue
        estado = str(p.get("estado", "ABIERTA")).upper()
        if estado == "ABIERTA":
            abiertas.append(_fila(p))
        elif estado == "CERRADA" and not p.get("es_parcial"):
            cerradas.append(p)
    primero_ficticias = limite is not None
    cerradas.sort(key=lambda p: (bool(p.get("ficticia", False)) == primero_ficticias, str(p.get("salida_ts") or "")), reverse=True)
    for p in cerradas:
        fila = _fila(p)
        if fila.get("cerrada_ts") is not None:
            # Ya no queda ninguna acción: todas están en `ventas`.
            return abiertas, {**fila, "cantidad": 0.0}
    return abiertas, None


def _vale_la_pena(
    asesor, df: pd.DataFrame, df_vis: pd.DataFrame, datos_tk: dict, marco: str, tk: str, orb: tuple, abiertas: list[dict], fila: dict, en_replay: bool
) -> dict | None:
    """Panel «¿Vale la pena?»: los niveles que pueden frenar el precio en cada vela y a qué distancia pondría la app el
    Stop y el objetivo con tus ajustes de ese marco. La división la hace la web, con tu Stop y tu objetivo si tienes una abierta."""
    if asesor is None or df_vis.empty:
        return None
    # Con 💼 Gestión de Riesgo apagada, «Espacio» usa el 1R de la calibración; aquí, siempre el Stop de tus ajustes.
    asesor = copy.copy(asesor)
    asesor.gestion_riesgo_activa = True
    clase = pares.clase(tk)
    ultimo = pares.dias_de(df.index[-1:], clase)[0]
    hoy = ultimo
    if not en_replay:
        ahora = pd.Timestamp.now(tz="America/New_York")
        hoy = max(ultimo, pares.dia_de(ahora, clase).date() if clase else ahora.date())
    todos, de_ahora = grafico_calculos.niveles_por_dia(df, datos_tk.get("1D"), marco, clase, hoy)
    dias = pares.dias_de(df.index, clase)
    col_atr = "ATR" if "ATR" in df.columns else "ATR_14"
    objetivo_r = 0.0

    def _distancia(i: int, precio: float, direccion: str) -> float | None:
        nonlocal objetivo_r
        atr = _num(df[col_atr].iloc[i]) if col_atr in df.columns else None
        orb_h, orb_l = orb if dias[i] == ultimo else (None, None)
        dist, objetivo_r = asesor._calcular_1r_y_objetivo_espacio(
            precio=precio, atr=atr or 0.0, direccion=direccion, df_marco=df.iloc[: i + 1], orb_high=orb_h, orb_low=orb_l
        )
        return _num(dist) if dist and dist > 0 else None

    stops = []
    primera = len(df) - len(df[df.index >= df_vis.index[0]])
    for i in range(primera, primera + len(df_vis)):
        precio = _num(df["Close"].iloc[i])
        if precio:
            stops.append({"time": _segundos_ny(df.index[i]), "compra": _distancia(i, precio, "COMPRA"), "venta": _distancia(i, precio, "VENTA")})

    # El que habría propuesto al entrar en las que no tienen Stop.
    propuestos: dict[str, float] = {}
    tiempos = [_segundos_ny(t) for t in df.index]
    for p in abiertas:
        if p.get("sl") or not p.get("entrada") or p.get("desde_ts") is None:
            continue
        i = max(0, sum(t <= p["desde_ts"] for t in tiempos) - 1)
        corto = p["direccion"] == "SHORT"
        dist = _distancia(i, p["entrada"], "VENTA" if corto else "COMPRA")
        if dist:
            propuestos[p["id"]] = p["entrada"] + dist if corto else p["entrada"] - dist

    veredicto, conf = str(fila.get("Veredicto") or "").upper(), _num(fila.get("Confluencia"))
    direccion = "VENTA" if veredicto.startswith("VENTA") or (not veredicto.startswith("COMPRA") and (conf or 0) < 0) else "COMPRA"
    return {
        "direccion": direccion,
        "dias": [{"time": _segundos_ny(d["desde"]), "niveles": d["niveles"]} for d in todos],
        "ahora": de_ahora,
        "stops": stops,
        "propuestos": propuestos,
        "objetivo_r": _num(objetivo_r) or None,
    }


class CerrarAvisoBody(BaseModel):
    tipo: str
    clave: str
    valor: str = ""


@router.post("/grafico/avisos/cerrar")
def cerrar_aviso(cuerpo: CerrarAvisoBody, request: Request) -> dict:
    """Cierra y persiste un aviso de la pestaña 4 en `.ticker_cache.json` (en Replay, solo en memoria)."""
    _exigir_origen_local(request)
    from api.rutas.replay import leer_estado_replay_memoria

    try:
        return grafico_calculos.cerrar_aviso_grafico(
            cuerpo.tipo, cuerpo.clave, cuerpo.valor, en_replay=leer_estado_replay_memoria({})[0]
        )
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
    inferior: str = Query("volumen", description="Panel inferior: volumen | squeeze | votos | confluencia | atr | rvol | fuerza | operacion | vale."),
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
    if datos_tk and not en_replay:
        from datetime import datetime

        from nucleo import config_persistencia, vela_fantasma as vf

        if pares.clase(tk):
            cfg = leer_con_reintento(config_persistencia.cargar_configuracion, por_defecto={}) or {}
            datos_tk = vf.al_dia(tk, datos_tk, marco_norm, datetime.now(vf.TZ_NY), bool(cfg.get("horario_extendido", False)))
    df = (datos_tk or {}).get(marco_norm)
    if not isinstance(df, pd.DataFrame) or df.empty:
        return GraficoResponse(
            disponible=False, motivo=f"No hay datos disponibles para graficar {tk} en el marco {marco_norm}.", **base
        )

    foto = leer_con_reintento(motor_estado.leer_foto_config, por_defecto=None)
    params_cfg = (foto.get("params") if isinstance(foto, dict) else None) or {}
    params_eff = dict(params_cfg) if isinstance(params_cfg, dict) else {}
    estado_ui_eff: dict = {}
    sel_marco = None
    if isinstance(foto, dict) and isinstance(params_cfg, dict):
        try:
            sel_marco = _params_de_marco(dict(params_cfg), foto, marco_norm)
            if sel_marco is not None:
                params_m_pre, estado_ui_pre = sel_marco
                estado_ui_eff = dict(estado_ui_pre or {})
                if en_replay and replay_ts_iso:
                    params_m_pre = {**params_m_pre, "modo_replay": True, "replay_ts_iso": replay_ts_iso}
                params_eff = params_m_pre
        except Exception:
            sel_marco = None

    from nucleo import saltos

    df = saltos.velas(df, not es_swing and bool(params_eff.get("ignorar_saltos_indicadores", False)))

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
    aviso_rango = ""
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
        else:
            aviso_rango = f"No hay velas de {marco_norm} entre «Desde» y «Hasta»: se ven las últimas."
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
        "atr": _serie(df_vis, "ATR", t_vis),
        "rvol": _serie(df_vis, "RVOL", t_vis),
    }
    try:
        # Con todas las velas: la primera visible puede ser de mitad de su sesión.
        fuerza = grafico_calculos.fuerza_vs_spy(datos_tk.get(marco_norm), (datos_mtf.get("SPY") or {}).get(marco_norm), es_swing, tk)
        series["fuerza"] = _serie(fuerza.reindex(df_vis.index).to_frame("fuerza"), "fuerza", t_vis) if len(fuerza) else []
    except Exception:
        series["fuerza"] = []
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
        niveles = MultiTimeframeIntradayAdvisor.extraer_niveles_clave(datos_tk, marco=marco_norm, ticker=tk) or {}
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
    cuadro_est: pd.DataFrame | None = None
    advisor_activo = None
    if isinstance(foto, dict) and sel_marco is not None:
        try:
            advisor_activo, _, cuadro_est, _ = _tableros_de_marco(
                paquete, foto, params_eff, estado_ui_eff, datos_mtf, marco_norm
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
                    "ignorar_saltos_indicadores": bool(params_eff.get("ignorar_saltos_indicadores", False)),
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
                        ticker=tk,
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
        en_replay=en_replay,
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

    limite = None
    if en_replay and replay_ts_iso:
        from positions_manager import _normalizar_ts_ny

        limite = _normalizar_ts_ny(replay_ts_iso)
    abiertas, operacion_cerrada = _posiciones(tk, datos_tk, limite)

    vale: dict | None = None
    if inf_norm == "vale":
        fila_tk: dict = {}
        if cuadro_est is not None and "Ticker" in cuadro_est.columns:
            m_vale = cuadro_est[cuadro_est["Ticker"].astype(str).str.upper() == tk]
            fila_tk = m_vale.iloc[0].to_dict() if not m_vale.empty else {}
        try:
            vale = _vale_la_pena(advisor_activo, df, df_vis, datos_tk, marco_norm, tk, (orb_h, orb_l), abiertas, fila_tk, en_replay)
        except Exception:
            vale = None

    return GraficoResponse(
        disponible=True,
        datos_id=str(meta.get("id")) if meta.get("id") else None,
        velas=velas,
        series=series,
        squeeze_on=squeeze_on,
        orb_high=orb_h,
        orb_low=orb_l,
        recorrido=_recorrido(datos_tk, tk, en_replay),
        niveles_clave=niveles_clave,
        niveles_htf=htf,
        niveles_htf_disponible=(not es_swing and marco_norm in NIVELES_HTF_MARCOS),
        perfil=_perfil(datos_tk, df_rango, marco_norm, n_velas_eff, bool(pares.clase(tk))) if perfil_volumen else None,
        posiciones=abiertas,
        operacion_cerrada=operacion_cerrada,
        vale=sanear_json(vale) if vale is not None else None,
        ultimo_cierre=_num(ult["Close"]),
        ultima_alcista=bool(_num(ult["Close"]) is not None and _num(ult["Close"]) >= (_num(ult["Open"]) or 0.0)),
        cierre_vela_ms=(
            _cierre_vela_ms(df.index[-1], marco_norm, bool(params_cfg.get("horario_extendido", False)), pares.clase(tk)) if periodo else None
        ),
        votos=sanear_json(votos_out),
        confluencia=sanear_json(confluencia_out) if confluencia_out is not None else None,
        umbral_veredicto=_umbral_veredicto(params_eff),
        avisos=sanear_json(avisos_out),
        sesiones_disponibles=sesiones_disp,
        horas_por_sesion=horas_por_sesion,
        rango_desde_ts=rango_desde_ts,
        rango_hasta_ts=rango_hasta_ts,
        aviso_rango=aviso_rango,
        espacio_usd=espacio_usd,
        r_espacio=r_espacio,
        **base,
    )


def _umbral_veredicto(params: dict) -> float | None:
    """El que usa el asesor de ese marco: el de sus ajustes o, sin él, el de por defecto."""
    import config

    try:
        return float(params.get("umbral_veredicto") if params.get("umbral_veredicto") is not None else config.UMBRAL_VEREDICTO)
    except (TypeError, ValueError):
        return None


def _preparar_comun(marco: str) -> SimpleNamespace:
    """Lo que comparten todos los activos al suponer el cierre de la vela en curso; `motivo` si no se puede."""
    from datetime import datetime

    from api.rutas.replay import aplicar_replay_a_datos
    from nucleo import config_persistencia, macro_automatico, vela_fantasma as vf

    marco_norm = normalizar_marco_o_404(marco)
    _silenciar_avisos_streamlit()

    def _no(motivo: str) -> SimpleNamespace:
        return SimpleNamespace(motivo=motivo, marco=marco_norm)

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
    return SimpleNamespace(
        motivo="", marco=marco_norm, paquete=paquete, foto=foto, datos_mtf=datos_mtf, en_replay=en_replay, replay_ts=replay_ts,
        params_radar=params_m, params_marco=sel[0], estado_ui=estado_ui,
        # Las velas de 1D y 1W de Yahoo son siempre de la sesión regular.
        extendido=bool(cfg.get("horario_extendido", False)) and marco_norm not in vf.MARCOS_DIAS,
        # El régimen del día sale de las velas de todo el mercado, como en el veredicto real.
        params_m=macro_automatico.aplicar(params_m, datos_mtf),
        ahora=None if en_replay else datetime.now(vf.TZ_NY),
    )


def _preparar_activo(comun: SimpleNamespace, tk: str, leidas: tuple[pd.DataFrame, float] | None = None) -> SimpleNamespace:
    """Todo lo que la vela en curso del activo necesita antes de ponerle un cierre; `motivo` si no se puede.

    Un barrido lo prepara una sola vez: así todos sus precios se evalúan con la misma vela y a la misma hora.
    `leidas`: las velas de hoy de Yahoo, si ya se pidieron."""
    from nucleo import vela_fantasma as vf

    clase = pares.clase(tk)
    marco, ahora, extendido, datos_mtf = comun.marco, comun.ahora, comun.extendido, comun.datos_mtf

    def _no(motivo: str) -> SimpleNamespace:
        return SimpleNamespace(motivo=motivo, tk=tk, marco=marco)

    datos_tk = datos_mtf.get(tk) or {}
    if ahora is not None and pares.es_futuro(clase):
        # Yahoo los da con retraso: la vela en curso es la de sus precios, no la del reloj.
        try:
            leidas = leidas or vf.leer_hoy(tk, extendido)
            ahora = pares.hora_de_datos(leidas[0], ahora, clase)
        except Exception:
            leidas = None
    if ahora is not None:
        datos_tk = vf.al_dia(tk, vf.solo_cerradas(datos_tk, ahora, extendido, clase), marco, ahora, extendido)
    df = datos_tk.get(marco)
    if not isinstance(df, pd.DataFrame) or df.empty:
        return _no(f"No hay velas de {tk} en {marco}.")
    inicio, motivo = vf.inicio_vela(df.index[-1], marco, ahora, extendido, clase)
    if inicio is None:
        return _no(motivo)
    fin = vf.fin_vela(inicio, marco, extendido, clase)

    ultimo = float(df["Close"].iloc[-1])
    viva = lleva = None
    en_dias = marco in vf.MARCOS_DIAS
    if en_dias and ahora is not None:
        try:
            leidas = leidas or vf.leer_hoy(tk, extendido)
        except Exception:
            leidas = None
        de_hoy = leidas[0] if leidas else None
        lleva = vf.en_curso_dias(datos_tk, marco, inicio, ahora, de_hoy, clase)
        # «En vivo» solo con la bolsa abierta y velas de hoy; si no, lo último publicado.
        if lleva and vf.se_mueve(de_hoy, ahora, clase):
            viva = {**lleva, "antiguedad_seg": leidas[1]}
    elif ahora is not None:
        try:
            viva = vf.vela_en_vivo(tk, inicio, fin, extendido, leidas)
        except Exception:
            viva = None
    real = viva or lleva or {"open": ultimo, "high": ultimo, "low": ultimo, "close": ultimo, "volume": 0.0}
    # Copia aparte: `datos_mtf` se usa después para el veredicto real, que se guarda en la caché del Radar.
    referencia: dict = {}
    if tk != "SPY" and "SPY" in datos_mtf:
        spy = vf.solo_cerradas(datos_mtf["SPY"], ahora, extendido) if ahora is not None else datos_mtf["SPY"]
        referencia = {"SPY": vf.referencia_al_dia(spy, marco, inicio, ahora)}
    # Las velas de 5m reales que lleva la vela, leídas una vez.
    hoy = None
    if viva is not None and marco != "5m" and not en_dias and isinstance(datos_tk.get("5m"), pd.DataFrame):
        hoy = leidas[0] if leidas else vf.velas_de_hoy(tk, extendido)
    return SimpleNamespace(
        **{**vars(comun), "motivo": "", "ahora": ahora}, tk=tk, datos_tk=datos_tk, df=df, inicio=inicio, fin=fin, ultimo=ultimo, viva=viva, real=real,
        referencia=referencia, hoy=hoy, habitual=vf.volumen_habitual(df[df.index < inicio], inicio, marco),
    )


def con_precio_vivo(ctx: SimpleNamespace, precio: float | None) -> SimpleNamespace:
    """La vela en curso con ese último precio en vivo ya leído, para que todos los marcos de un barrido partan del mismo.

    Solo con la vela en vivo (no en Replay ni con la bolsa parada) y si el precio está cerca del leído aquí (un 3 %): si no,
    es de otro momento y se queda el de aquí."""
    if precio is None or ctx.viva is None or ctx.ahora is None:
        return ctx
    leido = float(ctx.real["close"])
    if not leido > 0 or abs(precio - leido) > leido * 0.03:
        return ctx
    precio = pares.redondear(float(precio), ctx.tk)
    vela = {**ctx.real, "close": precio, "high": max(float(ctx.real["high"]), precio), "low": min(float(ctx.real["low"]), precio)}
    return SimpleNamespace(**{**vars(ctx), "real": vela, "viva": {**ctx.viva, **vela}})


def _preparar_fantasma(ticker: str, marco: str) -> SimpleNamespace:
    """`_preparar_activo` de un solo activo."""
    normalizar_marco_o_404(marco)
    tk = str(ticker or "").strip().upper()
    if not tk or len(tk) > 15:
        raise HTTPException(status_code=404, detail="Ticker no válido.")
    comun = _preparar_comun(marco)
    if comun.motivo:
        return SimpleNamespace(motivo=comun.motivo, tk=tk, marco=comun.marco)
    return _preparar_activo(comun, tk)


@router.get("/grafico/{ticker}/{marco}/fantasma", response_model=VelaFantasmaResponse)
def obtener_vela_fantasma(
    ticker: str,
    marco: str,
    cierre: float | None = Query(None, gt=0, description="Precio al que cerraría; sin él, el último de Yahoo."),
    con_rango: bool = Query(False, description="Añade el rango automático del 📏 barrido, sin barrer."),
) -> VelaFantasmaResponse:
    """👻 Veredicto del activo si la vela en curso cerrara a ese precio; la apertura, el máximo, el mínimo y el volumen
    son los que lleva la vela en Yahoo. No guarda nada ni cambia el veredicto real."""
    from nucleo import cuadro_ejecucion, vela_fantasma as vf
    from nucleo.esquema_heatmaps_macro import estilo_activo

    ctx = _preparar_fantasma(ticker, marco)
    if ctx.motivo:
        return VelaFantasmaResponse(disponible=False, motivo=ctx.motivo, ticker=ctx.tk, marco=ctx.marco)
    tk, marco_norm, df, real, viva = ctx.tk, ctx.marco, ctx.df, ctx.real, ctx.viva
    paquete, foto, datos_mtf, en_replay = ctx.paquete, ctx.foto, ctx.datos_mtf, ctx.en_replay
    params_m, estado_ui, referencia = ctx.params_m, ctx.estado_ui, ctx.referencia
    precio = cierre or real["close"]
    vela, velas_tk = vf.velas_con_cierre(ctx, precio)
    asesor, cuadro_tk = vf.tablero(params_m, estado_ui, referencia, tk, velas_tk)
    if cuadro_tk is None:
        return VelaFantasmaResponse(
            disponible=False, motivo=f"No hay velas suficientes de {tk} para evaluar el marco {marco_norm}.", ticker=tk, marco=marco_norm
        )
    fila = vf.fila_de(cuadro_tk)
    # Lo que esa vela dibuja en el gráfico inferior.
    df_vela = velas_tk[marco_norm]
    try:
        votos = grafico_calculos.calcular_votos_por_vela(
            asesor, df_vela, velas_tk.get("5m"), estilo_activo(marco_norm) == "Swing Trading", df_vis=df_vela.tail(1), ticker=tk
        )
    except Exception:
        votos = []
    ult_vela = df_vela.iloc[-1]
    try:
        fuerza = grafico_calculos.fuerza_vs_spy(
            df_vela, (referencia.get("SPY") or {}).get(marco_norm), estilo_activo(marco_norm) == "Swing Trading", tk
        )
    except Exception:
        fuerza = pd.Series(dtype=float)
    abajo = {
        "volumen": real["volume"],
        "volumen_estimado": vela["volume"],
        "squeeze": _num(ult_vela.get("Squeeze_Mom")),
        "squeeze_on": bool(ult_vela["Squeeze_On"]) if "Squeeze_On" in df_vela.columns else None,
        "votos": votos[-1] if votos else None,
        "atr": _num(ult_vela.get("ATR")),
        "rvol": _num(ult_vela.get("RVOL")),
        "fuerza": _num(fuerza.iloc[-1]) if len(fuerza) else None,
        "conf": _num(fila.get("Score_Total")),
    }
    # La misma tabla que el Radar, con el mismo modelo de Prob. Éxito y solo este activo.
    modelo = _modelo_calibracion(
        ctx.params_radar,
        marco_norm,
        datos_mtf,
        str(paquete.get("id") or "") or None,
        str(ctx.replay_ts or "") if en_replay else "",
        contexto={"datos_mtf": datos_mtf, "estado_ui": estado_ui, "foto": foto, "paquete": paquete},
    )
    tabla = cuadro_ejecucion.construir_tabla_ejecucion(
        params=params_m, datos_mtf={**referencia, tk: velas_tk}, cuadro_est=cuadro_tk, modelo_calibracion=modelo
    )["df_ejecucion"]
    resumen_fila = {c: tabla.iloc[0][c] for c in ("Ticker", *COLUMNAS_RESUMEN_GRAFICO) if c in tabla.columns}
    resumen_fila = sanear_json({**resumen_fila, "Veredicto": fila.get("Veredicto")})
    actual: dict = {}
    try:
        _, _, cuadro, _ = _tableros_de_marco(paquete, foto, ctx.params_marco if not en_replay else params_m, estado_ui, datos_mtf, marco_norm)
        m = cuadro[cuadro["Ticker"].astype(str).str.upper() == tk]
        actual = m.iloc[0].to_dict() if not m.empty else {}
    except Exception:
        actual = {}
    return VelaFantasmaResponse(
        disponible=True,
        # En 1W, fuera de sesión, la vela sigue abierta pero el precio no se mueve.
        motivo="La bolsa está cerrada: la vela sigue abierta, con el último cierre." if marco_norm == "1W" and not en_replay and not vf.abierta(ctx.ahora, pares.clase(tk)) else "",
        ticker=tk,
        marco=marco_norm,
        time=_segundos_ny(ctx.inicio),
        horario=vf.texto_horario(ctx.inicio, ctx.fin, ctx.marco),
        en_vivo=viva is not None,
        sin_motor=bool(pares.clase(tk)) and not en_replay and vf.atrasadas(datos_mtf.get(tk), ctx.ahora, pares.clase(tk)),
        antiguedad_seg=round(viva["antiguedad_seg"], 1) if viva else None,
        abajo=sanear_json(abajo),
        open=real["open"],
        high=real["high"],
        low=real["low"],
        close=real["close"],
        cierre=precio,
        ultimo_cierre=ctx.ultimo,
        atr=_num(df["ATR"].iloc[-1]) if "ATR" in df.columns else None,
        veredicto=str(fila.get("Veredicto") or ""),
        confluencia=_num(fila.get("Score_Total")),
        falta_confirmar=vf.falta_confirmar(params_m, fila),
        sl=_num(fila.get("SL")),
        tp=_num(fila.get("TP")),
        veredicto_actual=str(actual.get("Veredicto") or ""),
        confluencia_actual=_num(actual.get("Score_Total")),
        resumen_fila=resumen_fila,
        rango_barrido=_rango_automatico(ctx) if con_rango else None,
        espacio_usd=_num(fila.get("Espacio_USD")),
        r_espacio=_num(fila.get("R_Espacio")),
    )


# Cada precio tarda unos 0.06 s: con 300, el barrido más largo ronda los 20 s.
MAX_PRECIOS_BARRIDO = 300


def _desde_ahora(ctx: SimpleNamespace) -> pd.Timestamp:
    """Desde cuándo le queda recorrido a la vela. En Replay o sin dato de Yahoo no está empezada: queda entera."""
    return max(ctx.inicio, pd.Timestamp(ctx.ahora)) if ctx.viva is not None else ctx.inicio


def _atr_5m(ctx: SimpleNamespace) -> float | None:
    """ATR de 5m con el que mide el 📏 barrido: sin el salto entre sesiones (`prob_cierre.atr_sin_salto`)."""
    from nucleo import prob_cierre

    df5 = ctx.datos_tk.get("5m")
    if not isinstance(df5, pd.DataFrame) or not len(df5) or "ATR" not in df5.columns:
        return None
    return _num(prob_cierre.atr_sin_salto(df5.iloc[-400:]).iloc[-1])


def _aviso_salto(ctx: SimpleNamespace) -> str:
    from nucleo import prob_cierre, saltos

    try:
        return prob_cierre.aviso_salto(
            ctx.datos_tk.get("5m"), ctx.datos_tk.get("1D"),
            ignorados=ctx.marco in saltos.MARCOS and bool(ctx.params_m.get("ignorar_saltos_indicadores")),
        )
    except Exception:
        return ""


def _rango_automatico(ctx: SimpleNamespace) -> RangoBarrido | None:
    """El rango con el que barrería ahora mismo `obtener_barrido` sin rango escrito."""
    from api import barrido_activos as ba

    try:
        base = ba.base(ctx, _desde_ahora(ctx), _atr_5m(ctx))
        return RangoBarrido(desde=base.precios[0], hasta=base.precios[-1], paso=base.paso)
    except Exception:
        return None


@router.get("/grafico/{ticker}/{marco}/barrido", response_model=BarridoResponse)
def obtener_barrido(
    ticker: str,
    marco: str,
    desde: float | None = Query(None, gt=0, description="Primer precio de cierre."),
    hasta: float | None = Query(None, gt=0, description="Último precio de cierre (siempre se incluye)."),
    paso: float | None = Query(None, gt=0, description="Distancia entre precios."),
    en_proceso: bool = Query(False, description="Calcula en un proceso auxiliar: para barrer varios marcos a la vez."),
    precio: float | None = Query(None, gt=0, description="Precio en vivo ya leído (el del barrido de la cabecera), para que todos los marcos partan del mismo."),
) -> BarridoResponse:
    """📏 El veredicto y la confluencia que daría la vela en curso en cada precio de cierre de un rango. No guarda nada.

    Sin `desde`, `hasta` ni `paso`, el rango automático: el mismo que usan las tablas del Radar."""
    from api import barrido_activos as ba
    from nucleo import vela_fantasma as vf

    precios = None
    if desde is not None or hasta is not None or paso is not None:
        if desde is None or hasta is None or paso is None:
            raise HTTPException(status_code=422, detail="Escribe «Desde», «Hasta» y «Paso», o ninguno.")
        if hasta <= desde:
            raise HTTPException(status_code=422, detail="«Hasta» debe ser mayor que «Desde».")
        tk = str(ticker or "").strip().upper()
        if paso < pares.paso_precio(desde, tk) * (1 - 1e-9):
            raise HTTPException(status_code=422, detail=f"El paso mínimo es {pares.paso_precio(desde, tk):.{pares.decimales(desde, tk)}f}.")
        if (hasta - desde) / paso > MAX_PRECIOS_BARRIDO + 1e-6:
            raise HTTPException(status_code=422, detail=f"Son demasiados precios (máximo {MAX_PRECIOS_BARRIDO}). Sube el paso o acorta el rango.")
        n = int((hasta - desde) / paso + 1e-6)
        precios = sorted({pares.redondear(desde + k * paso, tk) for k in range(n + 1)} | {pares.redondear(hasta, tk)})
    ctx = _preparar_fantasma(ticker, marco)
    if ctx.motivo:
        return BarridoResponse(disponible=False, motivo=ctx.motivo, ticker=ctx.tk, marco=ctx.marco)
    ctx = con_precio_vivo(ctx, precio)
    if precios and (desde < ctx.ultimo * 0.5 or hasta > ctx.ultimo * 1.5):
        raise HTTPException(status_code=422, detail=f"El rango está muy lejos del precio actual ({pares.texto(ctx.ultimo, ctx.tk)}).")
    base = ba.base(ctx, _desde_ahora(ctx), _atr_5m(ctx))
    if precios is None:
        precios, paso = base.precios, base.paso
    res = (ba.puntos_en_proceso if en_proceso else ba.puntos_y_cortes)(ctx, precios)
    if res is None:
        return BarridoResponse(
            disponible=False, motivo=f"No hay velas suficientes de {ctx.tk} para evaluar el marco {ctx.marco}.", ticker=ctx.tk, marco=ctx.marco
        )
    crudos, cortes = res
    puntos = [PuntoBarrido(precio=p, veredicto=v, confluencia=c, falta_confirmar=f) for p, v, c, f in crudos]
    veredictos = [p.veredicto for p in puntos]
    tramos, fuera = ba.tramos(base, precios, veredictos, cortes, [p.confluencia for p in puntos])
    return BarridoResponse(
        disponible=True,
        ticker=ctx.tk,
        marco=ctx.marco,
        time=_segundos_ny(ctx.inicio),
        horario=vf.texto_horario(ctx.inicio, ctx.fin, ctx.marco),
        cierra_en=ctx.fin.timestamp(),
        precio_actual=base.precio,
        prob_fuera=fuera,
        paso=paso,
        tramos=tramos,
        puntos=puntos,
        aviso_salto=_aviso_salto(ctx),
    )


# Más activos que los de cualquier página del Radar.
MAX_ACTIVOS_BARRIDO = 200
# Los barridos de las dos tablas van de uno en uno: a la vez se quitarían el procesador.
_LOCK_BARRIDO = threading.Lock()


@router.get("/barrido/{marco}", response_model=BarridoActivosResponse)
def obtener_barrido_activos(
    marco: str,
    tickers: str = Query(..., min_length=1, max_length=4000, description="Activos separados por comas."),
) -> BarridoActivosResponse:
    """📏 Barrido de varios activos a la vez, cada uno alrededor de su precio: dónde cambiaría su veredicto si la vela en
    curso cerrara ahí y con qué probabilidad. No guarda nada."""
    lista = list(dict.fromkeys(t.strip().upper() for t in tickers.split(",") if t.strip()))
    if not lista or len(lista) > MAX_ACTIVOS_BARRIDO or any(len(t) > 15 for t in lista):
        raise HTTPException(status_code=422, detail=f"Lista de activos no válida (máximo {MAX_ACTIVOS_BARRIDO}).")
    from api import barrido_activos

    with _LOCK_BARRIDO:
        comun = _preparar_comun(marco)
        if comun.motivo:
            return BarridoActivosResponse(disponible=False, motivo=comun.motivo, marco=comun.marco)
        activos = barrido_activos.barrer(comun, lista, _preparar_activo, _desde_ahora, _atr_5m)
    buenos = [a for a in activos if a.disponible]
    return BarridoActivosResponse(
        disponible=bool(buenos),
        motivo="" if buenos else activos[0].motivo,
        marco=comun.marco,
        horario=buenos[0].horario if buenos else "",
        en_replay=comun.en_replay,
        activos=activos,
    )
