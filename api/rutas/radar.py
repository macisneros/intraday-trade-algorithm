"""Endpoint `GET /api/radar/{marco}`: pestaña «1️⃣ Radar y Decisión» (KPIs, Favoritos y Cuadro Detallado).

Solo lectura. Usa los ajustes en vivo que la interfaz deja al motor (`config_interfaz.pkl`) y las velas que
el motor ya publicó (`datos_vivo.pkl`): nunca descarga datos ni escribe en disco. Si el motor publicó el
Cuadro del marco pedido con la misma configuración, se reutiliza; si no, ese marco se evalúa aquí con sus
propios ajustes guardados sobre esas mismas velas (como hace el motor con los marcos vigilados).

Este módulo NO importa ui/ ni streamlit.
"""
from __future__ import annotations

import copy
import json
import logging
import os
import threading
from collections import OrderedDict

import pandas as pd
from fastapi import APIRouter, Request
from pydantic import BaseModel, Field

from api.esquemas import AvisoRadar, ColumnaRadar, KpisRadar, RadarResponse
from api.lectura_segura import (
    leer_con_reintento,
    leer_paquete_datos_vivo_seguro,
    normalizar_marco_o_404,
)
from api.rutas.ajustes import _exigir_origen_local
from api.seguridad import sanear_json
from nucleo import config_por_marco, motor_estado, ticker_cache_disco
from nucleo import cuadro_ejecucion as ce

router = APIRouter(prefix="/api", tags=["radar"])

_COLS_HM_EST = ("E1_ORB", "E2_VWAP", "E3_ST", "E4_SQZ", "E5_VOL", "E6_PB")
_COLS_HM_IND = ("I1_EMA", "I2_ADX", "I3_RSI", "I4_BB")


class CacheTickersPayload(BaseModel):
    tickers: list[str] = Field(default_factory=list)
    origen: str = ""

_COLUMNAS_FIJAS: dict[str, tuple[str, str | None]] = {
    # id: (etiqueta, formato) — mismos títulos y formatos que la tabla de Streamlit.
    "Ticker": ("Ticker", None),
    "Est_Neto": ("Est_Neto", None),
    "Ind_Neto": ("Ind_Neto", None),
    "Flujo_Inst": ("Flujo_Inst", None),
    "MTF_Corto": ("MTF Corto", None),
    "MTF_Largo": ("MTF Largo", None),
    "Contexto": ("Contexto", "%.2f"),
    "Regimen": ("Régimen", None),
    "Setup": ("Setup", None),
    "Divergencia": ("Divergencia", None),
    "ATR": ("ATR", "$%.2f"),
    "Ext_ATR": ("Dist. VWAP", "%+.2f ATR"),
    "RVOL": ("RVOL", "%.2f"),
    "Rango_ORB_%": ("Rango_ORB_%", "%.2f"),
    "Confluencia": ("Confluencia", "%.2f"),
    "Confluencia_EMA": ("", "%.2f"),  # el título depende de config.CONFLUENCIA_EMA_PERIODO
    "Impulso": ("Impulso", None),
    "Acciones": ("Acciones", None),
    "Inversion_$": ("Inversión $", None),
    "R": ("R", None),
    "SL": ("SL", None),
    "TP": ("TP", None),
    "Riesgo_$": ("Riesgo $", None),
    "Sesgo": ("Sesgo", None),
    "Veredicto": ("Veredicto", None),
}

# Resumen del activo encima de la gráfica (4️⃣): columnas fijas y en este orden, sin depender de 👁️ Vistas
# (como `TabEscanerVelasView.COLUMNAS_RESUMEN_GRAFICO` en Streamlit). «R» (1R en $) lo añade la gráfica.
COLUMNAS_RESUMEN_GRAFICO = (
    "Regimen",
    "Setup",
    "Divergencia",
    "Ext_ATR",
    "Espacio",
    "Impulso",
    "RVOL",
    "ATR",
    "Confluencia",
    "Prob_1R",
    "Veredicto",
)
_AYUDA_ESPACIO_USD = (
    "\nTras el guion va el mismo espacio en **dólares por acción** (Espacio en R × R). "
    "Si es **Libre** sin ningún obstáculo delante, no se muestra monto. El ORB High/Low solo "
    "cuenta como obstáculo si está activada **Incluir ORB High/Low como obstáculos** en el sidebar."
)

_CACHE_MAX = 12
_CACHE_LOCK = threading.Lock()
_CACHE_EVAL: "OrderedDict[tuple, tuple]" = OrderedDict()
_CACHE_CAL: "OrderedDict[tuple, dict | None]" = OrderedDict()
_CALCULO_LOCK = threading.Lock()


def limpiar_cache_radar() -> None:
    """Vacía las cachés en memoria (útil en pruebas)."""
    with _CACHE_LOCK:
        _CACHE_EVAL.clear()
        _CACHE_CAL.clear()


def _cache_get(cache: OrderedDict, clave):
    with _CACHE_LOCK:
        if clave in cache:
            cache.move_to_end(clave)
            return True, cache[clave]
    return False, None


def _cache_put(cache: OrderedDict, clave, valor) -> None:
    with _CACHE_LOCK:
        cache[clave] = valor
        cache.move_to_end(clave)
        while len(cache) > _CACHE_MAX:
            cache.popitem(last=False)


def _silenciar_avisos_streamlit() -> None:
    """Algunos módulos compartidos importan streamlit; fuera de la interfaz solo dan avisos sin efecto
    («missing ScriptRunContext»). Se silencian como en el motor (`nucleo.ciclo_vivo`)."""
    for nombre in [n for n in list(logging.root.manager.loggerDict) if n.startswith("streamlit")] + [
        "streamlit",
        "streamlit.runtime.scriptrunner_utils.script_run_context",
        "streamlit.runtime.state.session_state_proxy",
    ]:
        logging.getLogger(nombre).setLevel(logging.ERROR)


def _no_disponible(marco: str, motivo: str, **extra) -> RadarResponse:
    return RadarResponse(disponible=False, marco=marco, motivo=motivo, **extra)


def _unir_marcos(tickers, intra: dict, diario: dict) -> dict:
    """Velas por activo y marco a partir del paquete publicado (igual que `nucleo.ciclo_vivo`)."""
    datos_mtf: dict[str, dict[str, pd.DataFrame]] = {}
    for tk in tickers or []:
        combinado: dict[str, pd.DataFrame] = {}
        if isinstance(intra.get(tk), dict):
            combinado.update(intra[tk])
        if isinstance(diario.get(tk), dict):
            combinado.update(diario[tk])
        if combinado:
            datos_mtf[tk] = combinado
    return datos_mtf


def _params_de_marco(params: dict, foto: dict, marco: str) -> tuple[dict, dict] | None:
    """Ajustes con los que la interfaz evalúa `marco` (los del marco que ve, o los guardados de ese marco)."""
    from nucleo.esquema_heatmaps_macro import estilo_activo

    estado_ui = dict(foto.get("estado_ui") or {})
    if marco == str(params.get("marco")):
        return dict(params), estado_ui
    ent = config_por_marco.normalizar_eval(params.get(config_por_marco.CLAVE_EVAL)).get(marco)
    if not ent:
        return None
    params_m = {**params, **ent["params"], "marco": marco, "estilo_marco": estilo_activo(marco)}
    return params_m, {**estado_ui, **ent["estado_ui"]}


def _firma(params_m: dict, estado_ui: dict) -> str:
    return json.dumps(
        {
            "p": {k: v for k, v in params_m.items() if config_por_marco.es_clave_eval(k) or k == "tickers"},
            "e": {k: v for k, v in estado_ui.items() if not str(k).startswith("_")},
        },
        sort_keys=True,
        default=str,
        ensure_ascii=False,
    )


def _tableros_de_marco(paquete: dict, foto: dict, params_m: dict, estado_ui: dict, datos_mtf: dict, marco: str):
    """(advisor, cuadro_ind, cuadro_est, origen). Reutiliza los del motor si coinciden; si no, los evalúa con las velas publicadas."""
    replay_ts = str(params_m.get("replay_ts_iso") or "").strip() if bool(params_m.get("modo_replay")) else ""
    cuadros = paquete.get("cuadros")
    if (
        not replay_ts
        and marco == str((foto.get("params") or {}).get("marco"))
        and isinstance(cuadros, (tuple, list))
        and len(cuadros) >= 3
        and isinstance(cuadros[2], pd.DataFrame)
        and paquete.get("firma_eval") == foto.get("firma_eval")
        and dict(paquete.get("estado_ui") or {}) == dict(foto.get("estado_ui") or {})
    ):
        ind = cuadros[1] if isinstance(cuadros[1], pd.DataFrame) else None
        return cuadros[0], ind, cuadros[2], "motor"

    clave = (str(paquete.get("id")), marco, replay_ts, _firma(params_m, estado_ui))
    hit, valor = _cache_get(_CACHE_EVAL, clave)
    if hit:
        return valor[0], valor[1], valor[2], "calculado"
    with _CALCULO_LOCK:
        hit, valor = _cache_get(_CACHE_EVAL, clave)
        if hit:
            return valor[0], valor[1], valor[2], "calculado"
        from nucleo.market_service import MarketDataService

        advisor, cuadro_ind, cuadro_est = MarketDataService.construir_advisor_y_tableros(
            params=params_m, datos_mtf=datos_mtf, estado_ui=copy.deepcopy(estado_ui)
        )
        _cache_put(_CACHE_EVAL, clave, (advisor, cuadro_ind, cuadro_est))
        return advisor, cuadro_ind, cuadro_est, "calculado"


def precalentar_evaluacion_replay(marco: str, ts_iso: str, datos_cut: dict, ficticias: bool) -> None:
    """Deja en caché la evaluación del Cuadro de `marco` en el instante `ts_iso` del Replay.

    Usa exactamente los mismos ajustes y la misma clave que `GET /api/radar/{marco}`, para que al
    avanzar a esa vela el endpoint la encuentre ya hecha (lo usa `api/replay_precalculo.py`).
    """
    _silenciar_avisos_streamlit()
    foto = leer_con_reintento(motor_estado.leer_foto_config, por_defecto=None)
    if not isinstance(foto, dict) or not isinstance(foto.get("params"), dict):
        return
    params = dict(foto["params"])
    params["modo_replay"] = False
    _, paquete = leer_paquete_datos_vivo_seguro()
    if not isinstance(paquete, dict):
        return
    sel = _params_de_marco(params, foto, marco)
    if sel is None:
        return
    params_m, estado_ui = sel
    params_m = {
        **params_m,
        "modo_replay": True,
        "replay_ts_iso": ts_iso,
        "replay_operaciones_ficticias": ficticias,
    }
    _tableros_de_marco(paquete, foto, params_m, estado_ui, datos_cut, marco)


def _cuadros_de_marco(paquete: dict, foto: dict, params_m: dict, estado_ui: dict, datos_mtf: dict, marco: str):
    """(cuadro_ind, cuadro_est, origen)."""
    _, ind, est, origen = _tableros_de_marco(paquete, foto, params_m, estado_ui, datos_mtf, marco)
    return ind, est, origen


def _cuadro_de_marco(paquete: dict, foto: dict, params_m: dict, estado_ui: dict, datos_mtf: dict, marco: str):
    """(cuadro_est, origen). Reutiliza el del motor si coincide; si no, lo evalúa con las velas publicadas."""
    _, cuadro_est, origen = _cuadros_de_marco(paquete, foto, params_m, estado_ui, datos_mtf, marco)
    return cuadro_est, origen


def _velas_calibradas(marco: str, firma_r: str, datos_id: str | None):
    """Muestra de velas actuales ya calculada en 5️⃣ Señales y Calibración para este marco y 1R (si existe).

    Igual que la interfaz: el Tablero suma esa muestra al historial grabado cuando ya se calibró con velas.
    """
    if not datos_id:
        return None
    try:
        from api.rutas import senales as _senales

        with _senales._LOCK:
            df_v = _senales._CACHE_VELAS_CAL.get((str(marco), firma_r, str(datos_id)))
    except Exception:
        return None
    return df_v if isinstance(df_v, pd.DataFrame) and not df_v.empty else None


def _modelo_calibracion(params_m: dict, marco: str, datos_mtf: dict, datos_id: str | None = None) -> dict | None:
    """Modelo de Prob. Éxito desde el historial grabado (+ velas actuales si ya se calibró con ellas en 5️⃣).

    Solo si la base de señales ya existe: así nunca se crea ni se migra nada desde la API.
    """
    from advisor.calibracion_probabilidad import CalibradorProbabilidad, resolver_config_r_calibracion
    from signal_history import SignalHistoryManager

    try:
        if not os.path.exists(SignalHistoryManager.ruta_db()):
            return None
        cfg_r = resolver_config_r_calibracion(params_m)
        firma_av = str(SignalHistoryManager.construir_snapshot_config(params_m, marco=marco)[1] or "").strip()
        df_hist = leer_con_reintento(SignalHistoryManager.cargar_historial, por_defecto=None)
        hay_hist = isinstance(df_hist, pd.DataFrame) and not df_hist.empty
        df_velas = _velas_calibradas(marco, cfg_r["firma"], datos_id)
        if not hay_hist and df_velas is None:
            return None
        clave = (
            str(marco),
            cfg_r["firma"],
            firma_av,
            int(len(df_hist)) if hay_hist else 0,
            str(df_hist["id"].iloc[-1]) if hay_hist and "id" in df_hist.columns else "",
            int(len(df_velas)) if df_velas is not None else 0,
            str(datos_id or "") if df_velas is not None else "",
        )
        hit, valor = _cache_get(_CACHE_CAL, clave)
        if hit:
            return valor
        partes: list[pd.DataFrame] = []
        if hay_hist:
            partes.append(
                SignalHistoryManager.evaluar_historial_para_objetivo_r(
                    df_hist,
                    datos_mtf,
                    objetivo_r=cfg_r["objetivo_r"],
                    sl_cfg=cfg_r["sl_cfg"],
                    params_ajustes=params_m,
                )
            )
        if df_velas is not None:
            partes.append(df_velas)
        df_r = pd.concat(partes, ignore_index=True) if partes else pd.DataFrame()
        modelo = CalibradorProbabilidad.entrenar_desde_df(
            df_r,
            marco=marco,
            fuente="Historial + Velas" if df_velas is not None else "Historial grabado",
            objetivo_r=cfg_r["objetivo_r"],
            metodo_sl=cfg_r["metodo_sl"],
            por_activo=True,
        )
        if not (modelo.get("suficiente") or int(modelo.get("n_total", 0) or 0) > 0):
            modelo = None
        _cache_put(_CACHE_CAL, clave, modelo)
        return modelo
    except Exception:
        return None


def _columnas_visibles(params_m: dict, marco: str, gestion_riesgo_activa: bool) -> tuple[list[str], dict]:
    """Mismas reglas de columnas que la pestaña 1 (Vistas, Gestión de Riesgo, Contexto y Divergencia)."""
    import config

    vistas = dict(params_m.get("vistas") or {})
    efectivas = dict(vistas)
    if not gestion_riesgo_activa:
        efectivas["gestion_riesgo"] = False
    if not bool(params_m.get("contexto_macro_activo", True)):
        efectivas["contexto"] = False
    cols = ce.priorizar_columnas_decision(ce.obtener_columnas_visibles(efectivas))
    if str(marco) not in tuple(getattr(config, "DIVERGENCIA_MARCOS_VISIBLES", ("5m",))) or not bool(
        params_m.get("deteccion_divergencia_activa", True)
    ):
        cols = [c for c in cols if c != "Divergencia"]
    return cols, vistas


def _aviso_capital(cap_info, sl_cfg_vivo: dict, gestion_riesgo_activa: bool) -> AvisoRadar | None:
    if not (gestion_riesgo_activa and isinstance(cap_info, dict) and cap_info["n_abiertas"] > 0):
        return None
    tope_op = float(cap_info["capital_cuenta"]) * (float(sl_cfg_vivo.get("exposicion_max_pct", 50.0)) / 100.0)
    tope_ef = min(tope_op, float(cap_info["capital_disponible"]))
    if float(cap_info["capital_disponible"]) <= 0.0:
        return AvisoRadar(
            nivel="warning",
            texto=(
                f"⚠️ Sin capital disponible ($0.00 libres · invertido: ${cap_info['capital_invertido']:,.2f} "
                f"en {cap_info['n_abiertas']} pos.): las nuevas señales no tienen tamaño asignado hasta liberar capital."
            ),
        )
    return AvisoRadar(
        nivel="info",
        texto=(
            f"💰 Sizing ajustado a capital disponible: ${cap_info['capital_disponible']:,.2f} libres "
            f"de ${cap_info['capital_cuenta']:,.2f} (invertido: ${cap_info['capital_invertido']:,.2f} "
            f"en {cap_info['n_abiertas']} pos.) · Tope efectivo/op: ${tope_ef:,.2f}"
        ),
    )


def _posiciones_en_radar(abiertas: list[dict], tickers_tabla: list[str]) -> str | None:
    """Texto «📌 Posiciones abiertas en este radar: …» (mismo formato que la interfaz, sin negritas)."""
    tks = {str(t).upper() for t in tickers_tabla}
    chips = []
    for ev in abiertas or []:
        if not isinstance(ev, dict) or str(ev.get("ticker", "")).upper() not in tks:
            continue
        r_val = ev.get("r_actual")
        if r_val is not None:
            r_f = 0.0 if abs(float(r_val)) < 0.005 else float(r_val)
            r_s = f" · {'0.00R' if r_f == 0.0 else f'{r_f:+.2f}R'}"
        else:
            r_s = ""
        al_s = (
            " · 🚨 SL"
            if ev.get("evento_critico") == "SL_TOCADO"
            else (" · 🎯 TP" if ev.get("evento_critico") == "TP_TOCADO" else "")
        )
        fict_s = " · 🧪 Ficticia" if ev.get("ficticia") else ""
        chips.append(f"{ev.get('ticker')} ({ev.get('direccion')}{fict_s}{r_s}{al_s})")
    return f"📌 Posiciones abiertas en este radar: {' · '.join(chips)}" if chips else None


@router.get("/radar/{marco}", response_model=RadarResponse)
def obtener_radar(marco: str) -> RadarResponse:
    """KPIs, Favoritos y Cuadro Detallado de Ejecución y Sizing del marco pedido (solo lectura)."""
    import config
    from positions_manager import PositionManager
    from scanner import IntradayScanner

    marco_norm = normalizar_marco_o_404(marco)
    _silenciar_avisos_streamlit()
    motor_activo = bool(leer_con_reintento(motor_estado.motor_activo, por_defecto=False))
    foto = leer_con_reintento(motor_estado.leer_foto_config, por_defecto=None)
    if not isinstance(foto, dict) or not isinstance(foto.get("params"), dict):
        return _no_disponible(
            marco_norm,
            "Todavía no hay configuración compartida: abre la app una vez para que la guarde.",
            motor_activo=motor_activo,
        )
    params = dict(foto["params"])
    params["modo_replay"] = False
    marco_ui = str(params.get("marco", "5m"))

    meta, paquete = leer_paquete_datos_vivo_seguro()
    if not isinstance(meta, dict) or not isinstance(paquete, dict):
        return _no_disponible(
            marco_norm,
            "El motor aún no ha publicado velas." if motor_activo else "El motor no está activo y no hay velas publicadas.",
            marco_interfaz=marco_ui,
            motor_activo=motor_activo,
        )
    base = {
        "marco_interfaz": marco_ui,
        "motor_activo": motor_activo,
        "datos_id": str(meta.get("id")) if meta.get("id") else None,
        "descargado_en": float(meta["descargado_en"]) if meta.get("descargado_en") is not None else None,
    }

    sel = _params_de_marco(params, foto, marco_norm)
    if sel is None:
        return _no_disponible(
            marco_norm,
            f"El marco {marco_norm} aún no tiene ajustes guardados: ábrelo una vez en la app para guardarlos.",
            **base,
        )
    params_m, estado_ui = sel
    datos_mtf = _unir_marcos(paquete.get("tickers"), paquete.get("intra") or {}, paquete.get("diario") or {})
    if not datos_mtf:
        return _no_disponible(marco_norm, "El paquete publicado por el motor no tiene velas.", **base)

    from api.rutas.replay import aplicar_replay_a_datos

    datos_mtf, en_replay, replay_ts_iso, replay_fict = aplicar_replay_a_datos(datos_mtf, marco_norm)
    if en_replay and replay_ts_iso:
        params_m = {
            **params_m,
            "modo_replay": True,
            "replay_ts_iso": replay_ts_iso,
            "replay_operaciones_ficticias": replay_fict,
        }

    try:
        cuadro_ind, cuadro_est, origen = _cuadros_de_marco(paquete, foto, params_m, estado_ui, datos_mtf, marco_norm)
    except Exception as exc:  # una evaluación fallida no debe dar un error 500
        return _no_disponible(marco_norm, f"No se pudo evaluar el marco {marco_norm}: {exc}", **base)
    if not isinstance(cuadro_est, pd.DataFrame) or cuadro_est.empty:
        return _no_disponible(marco_norm, "No hay activos evaluados en este marco.", **base)

    posiciones = leer_con_reintento(PositionManager.cargar_posiciones, por_defecto=[]) or []
    tickers_vis = [str(t).strip().upper() for t in (params_m.get("tickers") or [])]
    try:
        # Igual que la interfaz: posiciones abiertas evaluadas con las velas y el Cuadro (R actual, SL/TP tocado).
        abiertas = PositionManager.evaluar_posiciones_abiertas(
            posiciones, datos_mtf, cuadro_est=cuadro_est, tickers_radar=tickers_vis
        )
    except Exception:
        abiertas = [
            p for p in posiciones if isinstance(p, dict) and str(p.get("estado", "ABIERTA")).upper() == "ABIERTA"
        ]
    modelo = _modelo_calibracion(params_m, marco_norm, datos_mtf, base.get("datos_id"))
    tabla = ce.construir_tabla_ejecucion(
        params=params_m,
        datos_mtf=datos_mtf,
        cuadro_est=cuadro_est,
        posiciones_abiertas=abiertas,
        modelo_calibracion=modelo,
    )
    df_ej = tabla["df_ejecucion"]
    gestion = bool(tabla["gestion_riesgo_activa"])

    # KPIs (mismo cálculo que la fila superior de la app)
    scanner_df = IntradayScanner.generar_ranking_actividad({tk: datos_mtf[tk] for tk in tickers_vis if tk in datos_mtf})
    resumen = PositionManager.resumir_portafolio(
        [ev for ev in abiertas if not bool(ev.get("ficticia", False))],
        [],
        capital_cuenta=float(params_m.get("capital", 25000.0)),
    )
    k = ce.calcular_kpis(params_m, marco_norm, cuadro_est, scanner_df, resumen, datos_mtf)
    riesgo_delta = None
    if k["gestion_riesgo_activa"] and k["n_activas"] > 0:
        riesgo_delta = (
            "Sin capital disponible"
            if (k["cap_disp_kpi"] is not None and k["n_activas_con_capital"] == 0)
            else f"{k['n_activas_con_capital']} act · ${k['riesgo_total']:,.0f} ({k['pct_cta']:.1f}%)"
        )
    kpis = KpisRadar(
        marco=marco_norm,
        compras=k["compras"],
        ventas=k["ventas"],
        compras_desacelerando=k["compras_desacelerando"],
        ventas_desacelerando=k["ventas_desacelerando"],
        lider_rvol=str(k["lider_rvol"]),
        rvol_top=float(k["rvol_top"] or 0.0),
        gestion_riesgo_activa=bool(k["gestion_riesgo_activa"]),
        riesgo_por_op=float(k["riesgo_por_op"]),
        riesgo_delta=riesgo_delta,
        riesgo_alto=bool(k["pct_cta"] > 2.0),
    )

    # Columnas, títulos y ayudas
    cols_vis, vistas = _columnas_visibles(params_m, marco_norm, gestion)
    etq = ce.etiquetas_prob_y_espacio(params_m, modelo)
    columnas: list[ColumnaRadar] = []
    for c in cols_vis:
        if c not in df_ej.columns:
            continue
        etiqueta, formato = _COLUMNAS_FIJAS.get(c, (c, None))
        ayuda = ce.AYUDA_COLUMNAS_TABLA.get(c, "")
        if c == "Confluencia_EMA":
            etiqueta = f"Confluencia (EMA {int(getattr(config, 'CONFLUENCIA_EMA_PERIODO', 9))})"
        elif c == "Prob_1R":
            etiqueta, ayuda = etq["lbl_prob_col"], etq["help_prob_col"]
        elif c == "Espacio":
            etiqueta, ayuda = etq["lbl_espacio_col"], etq["help_espacio_col"]
        columnas.append(ColumnaRadar(id=c, etiqueta=etiqueta, ayuda=ayuda, formato=formato))

    ids = [c.id for c in columnas]
    filas = [sanear_json(f) for f in df_ej[ids].to_dict(orient="records")] if ids else []

    # Resumen del activo de 4️⃣ Gráfico: siempre las mismas columnas, aunque estén ocultas en 👁️ Vistas.
    divergencia_visible = marco_norm in tuple(getattr(config, "DIVERGENCIA_MARCOS_VISIBLES", ("5m",))) and bool(
        params_m.get("deteccion_divergencia_activa", True)
    )
    resumen_columnas: list[ColumnaRadar] = []
    for c in COLUMNAS_RESUMEN_GRAFICO:
        if c not in df_ej.columns or (c == "Divergencia" and not divergencia_visible):
            continue
        etiqueta, formato = _COLUMNAS_FIJAS.get(c, (c, None))
        ayuda = ce.AYUDA_COLUMNAS_TABLA.get(c, "")
        if c == "Prob_1R":
            etiqueta, ayuda = etq["lbl_prob_col"], etq["help_prob_col"]
        elif c == "Espacio":
            etiqueta, ayuda = etq["lbl_espacio_col"], etq["help_espacio_col"] + _AYUDA_ESPACIO_USD
        resumen_columnas.append(ColumnaRadar(id=c, etiqueta=etiqueta, ayuda=ayuda, formato=formato))
    ids_res = ["Ticker", *[c.id for c in resumen_columnas]] if "Ticker" in df_ej.columns else []
    resumen_filas = [sanear_json(f) for f in df_ej[ids_res].to_dict(orient="records")] if resumen_columnas else []
    disponibles = [str(t) for t in df_ej["Ticker"].tolist()]
    favs_fuente = params_m.get("favoritos_ejecucion")
    if favs_fuente is None:
        favs_fuente = foto.get("favoritos_ntfy") or []
    favoritos = list(
        dict.fromkeys(
            str(t).strip().upper()
            for t in favs_fuente
            if str(t).strip().upper() in disponibles
        )
    )

    # Matrices de votos y salud (mapas de calor de estrategias e indicadores)
    cols_hm_est = [c for c in _COLS_HM_EST if c in cuadro_est.columns]
    if not cols_hm_est:
        cols_hm_est = [c for c in cuadro_est.columns if c.startswith("E") and len(c) > 1 and c[1].isdigit()]
    hm_est_rows = (
        [sanear_json(f) for f in cuadro_est[["Ticker", *cols_hm_est]].to_dict(orient="records")]
        if cols_hm_est and "Ticker" in cuadro_est.columns
        else []
    )
    cols_hm_ind: list[str] = []
    hm_ind_rows: list[dict] = []
    if isinstance(cuadro_ind, pd.DataFrame) and not cuadro_ind.empty and "Ticker" in cuadro_ind.columns:
        cols_hm_ind = [c for c in _COLS_HM_IND if c in cuadro_ind.columns]
        if not cols_hm_ind:
            cols_hm_ind = [c for c in cuadro_ind.columns if c.startswith("I") and len(c) > 1 and c[1].isdigit()]
        if cols_hm_ind:
            hm_ind_rows = [sanear_json(f) for f in cuadro_ind[["Ticker", *cols_hm_ind]].to_dict(orient="records")]

    payload_cache = leer_con_reintento(ticker_cache_disco._leer_payload_cache_disco, por_defecto={}) or {}
    tickers_cache = ticker_cache_disco.normalizar_lista_tickers(payload_cache.get("tickers") or [])

    cap_info = tabla.get("cap_info")
    sl_cfg_vivo = tabla.get("sl_cfg_vivo") or {}
    try:
        estado_mkt = PositionManager.evaluar_horario_mercado_ny(PositionManager.ahora_ny())
    except Exception:
        estado_mkt = {"en_horario_regular": True, "motivo": ""}
    try:
        cerradas = [p for p in posiciones if isinstance(p, dict) and str(p.get("estado", "")).upper() == "CERRADA"]
        lim_d = PositionManager.evaluar_limite_perdida_diaria(
            posiciones_abiertas=[ev for ev in abiertas if not bool(ev.get("ficticia", False))],
            posiciones_cerradas=[p for p in cerradas if not bool(p.get("ficticia", False))],
            params_riesgo=params_m,
        )
    except Exception:
        lim_d = {"alcanzado": False, "motivos": []}

    return RadarResponse(
        disponible=True,
        marco=marco_norm,
        origen=origen,
        kpis=kpis,
        columnas=columnas,
        filas=filas,
        resumen_columnas=resumen_columnas,
        resumen_filas=resumen_filas,
        favoritos=favoritos,
        mostrar_favoritos=not bool(vistas.get("ocultar_favoritos", False)),
        mostrar_cuadro=not bool(vistas.get("ocultar_cuadro_ejecucion", False)),
        umbral_espacio_pct=float(params_m.get("espacio_min_tp_pct", 50.0)),
        umbral_espacio_atr=float(params_m.get("espacio_min_atr", 1.50)),
        aviso_capital=_aviso_capital(cap_info, sl_cfg_vivo, gestion),
        posiciones_en_radar=_posiciones_en_radar(abiertas, disponibles),
        heatmap_estrategias_cols=cols_hm_est,
        heatmap_estrategias=hm_est_rows,
        heatmap_indicadores_cols=cols_hm_ind,
        heatmap_indicadores=hm_ind_rows,
        tickers_cache=tickers_cache,
        gestion_riesgo_activa=gestion,
        permitir_fraccionadas=bool(params_m.get("permitir_fraccionadas", False)),
        capital_cuenta=float(params_m.get("capital", 25000.0)),
        exposicion_max_pct=float(sl_cfg_vivo.get("exposicion_max_pct", params_m.get("exposicion_max_pct", 50.0))),
        capital_disponible=(float(cap_info["capital_disponible"]) if isinstance(cap_info, dict) else None),
        en_horario_regular=bool(estado_mkt.get("en_horario_regular", True)),
        motivo_horario=str(estado_mkt.get("motivo", "") or ""),
        limite_diario_alcanzado=bool((lim_d or {}).get("alcanzado", False)),
        limite_diario_motivos=[str(x) for x in ((lim_d or {}).get("motivos") or [])],
        **base,
    )


@router.get("/cache-tickers")
def leer_cache_tickers() -> dict:
    """Lee la memoria caché de tickers en disco y si el modo precargado está activo (solo lectura)."""
    from nucleo import config_persistencia

    tks, origen = leer_con_reintento(ticker_cache_disco.cargar_cache_desde_disco, por_defecto=([], "")) or ([], "")
    cfg = leer_con_reintento(config_persistencia.cargar_configuracion, por_defecto={}) or {}
    return {
        "tickers": list(tks),
        "origen": str(origen or ""),
        "cache_precargada": bool(cfg.get("cache_precargada", False)),
    }


@router.put("/cache-tickers")
@router.put("/radar/cache-tickers")
def guardar_cache_tickers(payload: CacheTickersPayload, request: Request) -> dict:
    """Guarda la lista de tickers en `.ticker_cache.json` preservando `listas_ui` y otras preferencias."""
    _exigir_origen_local(request)
    limpios = ticker_cache_disco.guardar_cache_en_disco(payload.tickers, origen=str(payload.origen or "").strip())
    return {"guardado": True, "tickers": limpios, "origen": str(payload.origen or "").strip(), "total": len(limpios)}
