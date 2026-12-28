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
from concurrent.futures import Future, TimeoutError as TiempoAgotado
from datetime import datetime

import pandas as pd
from fastapi import APIRouter, Request
from pydantic import BaseModel, Field

from api import turnos
from api.esquemas import AvisoRadar, ColumnaRadar, KpisRadar, RadarResponse
from api.lectura_segura import (
    leer_con_reintento,
    leer_paquete_datos_vivo_seguro,
    normalizar_marco_o_404,
)
from api.rutas.ajustes import _exigir_origen_local
from api.seguridad import sanear_json
from nucleo import (
    calendario_resultados,
    capital_cuenta,
    capturas_portafolio,
    columnas_radar,
    config_por_marco,
    motor_estado,
    pares,
    ticker_cache_disco,
)
from nucleo import cuadro_ejecucion as ce
from nucleo import eventos_macro
from nucleo.firmas_eval import CLAVES_IGNORAR_EVAL, firma_muestra
from sync_scheduler import TZ_NY, proximo_cierre_vela_ny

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
    "Entrada": ("Entrada", None),
    "Salida": ("Salida", None),
    "Resultados": ("Resultados", None),
    "Inversion_$": ("Inversión $", None),
    "R": ("R", None),
    "SL": ("SL", None),
    "TP": ("TP", None),
    "Riesgo_$": ("Riesgo $", None),
    "Sesgo": ("Sesgo", None),
    "Veredicto": ("Veredicto", None),
}

# Resumen del activo encima de la gráfica (4️⃣): columnas fijas y en este orden, sin depender de 👁️ Columnas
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
# Columnas de la pantalla «¿Qué hago ahora?» del modo básico.
COLUMNAS_BASICO = (
    "Ticker",
    "Veredicto",
    "Prob_1R",
    "Confluencia",
    "Espacio",
    "Acciones",
    "Entrada",
    "Salida",
    "Entrada_Plan",
    "Setup",
    "Resultados",
    "Inversion_$",
    "Riesgo_$",
    "R",
    "SL",
    "TP",
)
_AYUDA_ESPACIO_USD = (
    "\nTras el guion va el mismo espacio en **dólares por acción** (Espacio en R × R). "
    "Si es **Libre** sin ningún obstáculo delante, no se muestra monto. El ORB High/Low solo "
    "cuenta como obstáculo si está activada **Incluir ORB High/Low como obstáculos** en el sidebar."
)

_CACHE_MAX = 24
_CACHE_LOCK = threading.Lock()
_CACHE_EVAL: "OrderedDict[tuple, tuple]" = OrderedDict()
_CACHE_CAL: "OrderedDict[tuple, dict | None]" = OrderedDict()
_CACHE_SCANNER: "OrderedDict[tuple, pd.DataFrame]" = OrderedDict()
_CACHE_RESP_RADAR: "OrderedDict[tuple, RadarResponse]" = OrderedDict()
_CALCULO_LOCK = turnos.Turno()
_STREAMLIT_SILENCIADO = False
_PRECALENTAR_LOCK = threading.Lock()
_PRECALENTAR_ULTIMA_CLAVE: tuple | None = None
_MARCOS_PRECALENTAR = ("5m", "15m", "1h", "4h", "1D", "1W")


def _stat_sig(ruta) -> tuple[int, int, int] | None:
    try:
        st = os.stat(ruta)
        return (st.st_ino, st.st_mtime_ns, st.st_size)
    except OSError:
        return None


def limpiar_cache_radar() -> None:
    """Vacía las cachés en memoria (útil en pruebas)."""
    global _PRECALENTAR_ULTIMA_CLAVE
    with _CACHE_LOCK:
        _CACHE_EVAL.clear()
        _CACHE_CAL.clear()
        _CACHE_SCANNER.clear()
        _CACHE_RESP_RADAR.clear()
        _CACHE_RECORTADO.clear()
    with _PRECALENTAR_LOCK:
        _PRECALENTAR_ULTIMA_CLAVE = None


def _precalentar_marcos_en_fondo(datos_id: str | None, paquete: dict, foto: dict, marco_actual: str) -> None:
    """Pre-calcula `_CACHE_EVAL` para los otros 5 marcos en un hilo de fondo sin competir con peticiones activas."""
    global _PRECALENTAR_ULTIMA_CLAVE
    if not datos_id:
        return
    foto_sig = _stat_sig(motor_estado.ruta_foto_config())
    clave_pre = (str(datos_id), foto_sig)
    with _PRECALENTAR_LOCK:
        if _PRECALENTAR_ULTIMA_CLAVE == clave_pre:
            return
        _PRECALENTAR_ULTIMA_CLAVE = clave_pre

    def _worker() -> None:
        import time as _time
        from api import evaluacion_paralela, replay_precalculo

        try:
            params_base = dict(foto.get("params") or {})
            params_base["modo_replay"] = False
            datos_mtf_raw = _unir_marcos(paquete.get("tickers"), paquete.get("intra") or {}, paquete.get("diario") or {})
            if not datos_mtf_raw:
                return
            evaluacion_paralela.esperar_procesos(len(datos_mtf_raw))
            for m in _MARCOS_PRECALENTAR:
                if m == marco_actual:
                    continue
                # Aborta si llegó un nuevo paquete o cambió la config.
                with _PRECALENTAR_LOCK:
                    if _PRECALENTAR_ULTIMA_CLAVE != clave_pre:
                        return
                # Espera brevemente si hay peticiones HTTP activas para no quitar CPU a la UI.
                espera_fin = _time.monotonic() + 15.0
                while _time.monotonic() < espera_fin:
                    with replay_precalculo._COND:
                        if replay_precalculo._ESTADO.get("activas", 0) == 0:
                            break
                    _time.sleep(0.2)
                sel = _params_de_marco(params_base, foto, m)
                if sel is None:
                    continue
                params_m, estado_ui = sel
                try:
                    turnos.en_fondo(lambda: _cuadros_de_marco(paquete, foto, params_m, estado_ui, datos_mtf_raw, m))
                except Exception:
                    continue
                # Prob. Éxito del marco (muestra de velas + modelo): lo otro lento al cambiar de marco.
                try:
                    contexto = {"datos_mtf": datos_mtf_raw, "estado_ui": estado_ui, "foto": foto, "paquete": paquete}
                    turnos.en_fondo(lambda: _modelo_calibracion(params_m, m, datos_mtf_raw, datos_id, "", contexto=contexto))
                except Exception:
                    pass
        except Exception:
            pass

    threading.Thread(target=_worker, daemon=True, name="api-precalentar-marcos").start()


def firmas_veredicto() -> tuple:
    """Firma de evaluación de los 6 marcos (en la foto del motor y en la configuración guardada).

    Si cambia entre antes y después de guardar, algún veredicto puede cambiar: la interfaz bloquea las
    pestañas hasta que recargan. Ignora lo que no cuenta para evaluar (`CLAVES_IGNORAR_EVAL`, vistas…).
    """
    from nucleo import config_persistencia

    def _de(params: dict | None, foto: dict) -> tuple:
        if not isinstance(params, dict):
            return ()
        base = dict(params)
        base["modo_replay"] = False
        out = []
        for m in _MARCOS_PRECALENTAR:
            try:
                sel = _params_de_marco(base, foto, m)
            except Exception:
                sel = None
            out.append(_firma(*sel) if sel else None)
        return tuple(out)

    try:
        foto = motor_estado.leer_foto_config()
    except Exception:
        foto = None
    foto = foto if isinstance(foto, dict) else {}
    try:
        cfg = config_persistencia.cargar_configuracion()
    except Exception:
        cfg = None
    return (_de(foto.get("params"), foto), _de(cfg, foto))


def con_cambio_veredictos(guardar):
    """Ejecuta `guardar()` y añade `cambia_veredictos` a su resultado (dict) comparando las firmas."""
    try:
        antes = firmas_veredicto()
    except Exception:
        antes = None
    r = guardar()
    if isinstance(r, dict):
        try:
            cambia = antes is not None and firmas_veredicto() != antes
        except Exception:
            cambia = False
        r = {**r, "cambia_veredictos": bool(cambia)}
    return r


def precalentar_desde_disco() -> None:
    """Lanza el precálculo de los 6 marcos (tableros y Prob. Éxito) con las velas y ajustes publicados.

    No hace nada si ya se lanzó para ese paquete y esos ajustes, si no hay velas o si el ⏪ Replay está activo.
    """
    from api.rutas.replay import leer_estado_replay_memoria

    _silenciar_avisos_streamlit()
    foto = leer_con_reintento(motor_estado.leer_foto_config, por_defecto=None)
    if not isinstance(foto, dict) or not isinstance(foto.get("params"), dict):
        return
    params = dict(foto["params"])
    params["modo_replay"] = False
    if leer_estado_replay_memoria(params)[0]:
        return
    meta, paquete = leer_paquete_datos_vivo_seguro()
    if not isinstance(meta, dict) or not meta.get("id") or not isinstance(paquete, dict):
        return
    # Sin marco «actual»: también el marco a la vista (sus tableros suelen venir ya del motor; su Prob. Éxito no).
    _precalentar_marcos_en_fondo(str(meta["id"]), paquete, foto, "")


_VIGILANTE_LOCK = threading.Lock()
_VIGILANTE_INICIADO = False


def iniciar_vigilante_precalculo(intervalo_seg: float = 2.0) -> None:
    """Hilo de fondo que precalcula los marcos al arrancar la API y cada vez que el motor publica velas o
    cambian los ajustes, sin esperar a que se abra el Radar. Solo lee: no escribe ningún archivo."""
    global _VIGILANTE_INICIADO
    with _VIGILANTE_LOCK:
        if _VIGILANTE_INICIADO:
            return
        _VIGILANTE_INICIADO = True

    def _bucle() -> None:
        import time as _time

        from api.lectura_segura import leer_meta_datos_vivo_seguro
        from api.rutas.replay import leer_estado_replay_memoria

        ultima = None
        while True:
            try:
                meta = leer_meta_datos_vivo_seguro()
                datos_id = str(meta.get("id") or "") if isinstance(meta, dict) else ""
                clave = (
                    datos_id,
                    _stat_sig(motor_estado.ruta_foto_config()),
                    leer_estado_replay_memoria({})[0],
                )
                if datos_id and clave != ultima:
                    ultima = clave
                    precalentar_desde_disco()
            except Exception:
                pass
            _time.sleep(intervalo_seg)

    threading.Thread(target=_bucle, daemon=True, name="api-vigilante-precalculo").start()


def obtener_ranking_actividad_cacheado(
    datos_mtf: dict,
    tickers: list[str],
    datos_id: str | None = None,
    replay_ts_iso: str = "",
    marco_replay: str = "",
) -> pd.DataFrame:
    """Ranking de actividad (`IntradayScanner`) cacheado por `(datos_id, replay_ts_iso, marco_replay, tickers)`."""
    from scanner import IntradayScanner

    clave_tks = tuple(sorted({str(t).strip().upper() for t in tickers if str(t).strip() and str(t).strip().upper() in datos_mtf}))
    if not clave_tks:
        return pd.DataFrame()
    clave = (str(datos_id or ""), str(replay_ts_iso or ""), str(marco_replay or "") if replay_ts_iso else "", clave_tks)
    if datos_id:
        hit, val = _cache_get(_CACHE_SCANNER, clave)
        if hit and isinstance(val, pd.DataFrame):
            return val
    df_sc = IntradayScanner.generar_ranking_actividad({tk: datos_mtf[tk] for tk in clave_tks})
    if not isinstance(df_sc, pd.DataFrame):
        df_sc = pd.DataFrame()
    if datos_id:
        _cache_put(_CACHE_SCANNER, clave, df_sc)
    return df_sc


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
    global _STREAMLIT_SILENCIADO
    if _STREAMLIT_SILENCIADO:
        return
    for nombre in [n for n in list(logging.root.manager.loggerDict) if n.startswith("streamlit")] + [
        "streamlit",
        "streamlit.runtime.scriptrunner_utils.script_run_context",
        "streamlit.runtime.state.session_state_proxy",
    ]:
        logging.getLogger(nombre).setLevel(logging.ERROR)
    _STREAMLIT_SILENCIADO = True


AVISO_RADAR_VACIO = (
    "Tu Radar no tiene activos: agrégalos en ⚙️ Ajustes. "
    "Tus operaciones abiertas y tus alertas de precio se siguen vigilando."
)


def _no_disponible(marco: str, motivo: str, **extra) -> RadarResponse:
    return RadarResponse(disponible=False, marco=marco, motivo=motivo, **extra)


_CACHE_RECORTADO: "OrderedDict[tuple, dict]" = OrderedDict()


def _unir_marcos(tickers, intra: dict, diario: dict, incluir_extendido: bool | None = None) -> dict:
    """Velas por activo y marco a partir del paquete publicado (igual que `nucleo.ciclo_vivo`).

    Si `horario_extendido` está desactivado en la configuración actual pero el paquete aún contiene
    velas de pre/post-mercado (mientras el motor termina de re-descargar), recorta al instante a
    sesión regular (09:30–15:59 NY) con caché en memoria por paquete para responder en 0 ms.
    """
    from nucleo import config_persistencia

    if incluir_extendido is None:
        cfg = leer_con_reintento(config_persistencia.cargar_configuracion, por_defecto={}) or {}
        incluir_extendido = bool(cfg.get("horario_extendido", False))

    datos_mtf: dict[str, dict[str, pd.DataFrame]] = {}
    for tk in tickers or []:
        combinado: dict[str, pd.DataFrame] = {}
        if isinstance(intra.get(tk), dict):
            combinado.update(intra[tk])
        if isinstance(diario.get(tk), dict):
            combinado.update(diario[tk])
        if combinado:
            datos_mtf[tk] = combinado
    if incluir_extendido or not datos_mtf:
        return datos_mtf

    # Comprobar rápido si hay alguna vela intradía fuera de 09:30–15:59 NY.
    tiene_ext = False
    for tk, info in datos_mtf.items():
        if pares.clase(tk):
            continue
        df5 = info.get("5m")
        if isinstance(df5, pd.DataFrame) and not df5.empty and isinstance(df5.index, pd.DatetimeIndex):
            idx = df5.index.tz_convert("America/New_York") if df5.index.tz is not None else df5.index
            h_min = int(idx.hour.min())
            h_max = int(idx.hour.max())
            if h_min < 9 or h_max >= 16 or (h_min == 9 and int(idx[idx.hour == 9].minute.min()) < 30):
                tiene_ext = True
                break
    if not tiene_ext:
        return datos_mtf

    clave_rec = (id(intra), id(diario), tuple(sorted(datos_mtf.keys())))
    hit, rec = _cache_get(_CACHE_RECORTADO, clave_rec)
    if hit and isinstance(rec, dict):
        return rec
    from market_data import YFinanceMultiTimeframeHandler

    recortado = YFinanceMultiTimeframeHandler.recortar_sesion_regular(datos_mtf, incluir_extendido=False)
    _cache_put(_CACHE_RECORTADO, clave_rec, recortado)
    return recortado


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


def asesor_de_marco(params: dict, foto: dict, datos_mtf: dict):
    """Para `evaluar_motor_para_posiciones`: el evaluador de cada marco con sus propios ajustes (None si no los tiene)."""

    def _de(marco: str):
        from nucleo.market_service import MarketDataService

        sel = _params_de_marco(params, foto, marco)
        return None if sel is None else MarketDataService.construir_advisor(sel[0], sel[1], datos_mtf=datos_mtf)

    return _de


def _tiene_evento_macro_horario(params_m: dict) -> bool:
    if not bool(params_m.get("contexto_macro_activo", True)):
        return False
    # Lejos de la hora de los eventos de hoy el resultado no depende del minuto: sirve lo ya calculado.
    return eventos_macro.en_ventana_ahora(params_m)


# Claves que no cambian la evaluación pero sí difieren entre el marco a la vista y el mismo marco leído de
# `config_por_marco` (p. ej. `estilo_marco` solo se guarda): fuera de la firma para que lo precalculado sirva.
_IGNORAR_FIRMA_RADAR = frozenset({"estilo_marco"})


def _firma(params_m: dict, estado_ui: dict) -> str:
    return json.dumps(
        {
            "p": {
                k: v
                for k, v in eventos_macro.para_firma(params_m).items()
                if k not in CLAVES_IGNORAR_EVAL and k not in _IGNORAR_FIRMA_RADAR
            },
            "e": {k: v for k, v in estado_ui.items() if not str(k).startswith("_")},
        },
        sort_keys=True,
        default=str,
        ensure_ascii=False,
    )


def _tableros_hechos(paquete: dict, foto: dict, params_m: dict, estado_ui: dict, marco: str):
    """((advisor, cuadro_ind, cuadro_est, origen) ya calculados por el motor o aquí, o None; clave con que se guardan)."""
    replay_ts = str(params_m.get("replay_ts_iso") or "").strip() if bool(params_m.get("modo_replay")) else ""
    tiene_evento_horario = _tiene_evento_macro_horario(params_m)
    cuadros = paquete.get("cuadros")
    if (
        not replay_ts
        and not tiene_evento_horario
        and marco == str((foto.get("params") or {}).get("marco"))
        and isinstance(cuadros, (tuple, list))
        and len(cuadros) >= 3
        and isinstance(cuadros[2], pd.DataFrame)
        and foto.get("firma_eval") is not None
        and paquete.get("firma_eval") == foto.get("firma_eval")
        and dict(paquete.get("estado_ui") or {}) == dict(foto.get("estado_ui") or {})
        and eventos_macro.cuadro_al_dia(cuadros[0], params_m)
    ):
        ind = cuadros[1] if isinstance(cuadros[1], pd.DataFrame) else None
        return (cuadros[0], ind, cuadros[2], "motor"), None

    minuto_ev = datetime.now(TZ_NY).strftime("%Y-%m-%d %H:%M") if (tiene_evento_horario and not replay_ts) else ""
    clave = (str(paquete.get("id")), marco, replay_ts, minuto_ev, _firma(params_m, estado_ui))
    hit, valor = _cache_get(_CACHE_EVAL, clave)
    return ((valor[0], valor[1], valor[2], "calculado") if hit else None), clave


def _tableros_de_marco(paquete: dict, foto: dict, params_m: dict, estado_ui: dict, datos_mtf: dict, marco: str):
    """(advisor, cuadro_ind, cuadro_est, origen). Reutiliza los del motor si coinciden; si no, los evalúa con las velas publicadas."""
    hechos, clave = _tableros_hechos(paquete, foto, params_m, estado_ui, marco)
    if hechos is not None:
        return hechos
    replay_ts = clave[2]
    with _CALCULO_LOCK:
        hit, valor = _cache_get(_CACHE_EVAL, clave)
        if hit:
            return valor[0], valor[1], valor[2], "calculado"
        from nucleo.market_service import MarketDataService

        from nucleo import macro_automatico

        # 🤖 Contexto automático: el régimen se detecta aquí con las velas (recortadas en Replay) para que los
        # procesos auxiliares usen el mismo.
        params_m = macro_automatico.aplicar(params_m, datos_mtf)
        if replay_ts:
            # ⏪ Replay: repartir la evaluación entre varios núcleos (mismo resultado, más rápido).
            en_paralelo = _evaluar_replay_en_paralelo(paquete, params_m, estado_ui, marco, replay_ts)
            if en_paralelo is not None:
                _cache_put(_CACHE_EVAL, clave, en_paralelo)
                return en_paralelo[0], en_paralelo[1], en_paralelo[2], "calculado"
        else:
            from api import evaluacion_paralela

            advisor = MarketDataService.construir_advisor(params_m, copy.deepcopy(estado_ui), datos_mtf=datos_mtf)
            repartidos = evaluacion_paralela.evaluar(advisor, datos_mtf, params_m["tickers"], params_m["marco"])
            if repartidos is not None:
                _cache_put(_CACHE_EVAL, clave, (advisor, *repartidos))
                return advisor, *repartidos, "calculado"
        advisor, cuadro_ind, cuadro_est = MarketDataService.construir_advisor_y_tableros(
            params=params_m, datos_mtf=datos_mtf, estado_ui=copy.deepcopy(estado_ui)
        )
        _cache_put(_CACHE_EVAL, clave, (advisor, cuadro_ind, cuadro_est))
        return advisor, cuadro_ind, cuadro_est, "calculado"


def _cuadro_de_visibles(
    paquete: dict, foto: dict, params_m: dict, estado_ui: dict, datos_mtf: dict, marco: str, visibles: str, primeros: int
):
    """(cuadro_ind, cuadro_est) solo de los activos a la vista y los favoritos, en el orden del Radar.

    None si el Cuadro entero ya está calculado o si no compensa adelantar una parte."""
    lista = list(params_m.get("tickers") or [])
    pedidos = {t.strip().upper() for t in visibles.split(",") if t.strip()}
    pedidos &= {str(t).upper() for t in lista}
    if not pedidos:
        pedidos = {str(t).upper() for t in lista[: max(0, primeros)]}
    if not pedidos:
        return None
    pedidos |= {str(t).strip().upper() for t in _favoritos(params_m, foto)}
    elegidos = [t for t in lista if str(t).upper() in pedidos]
    # Hasta dos tercios: una página de 25 y algún favorito de otra página entran con 51 activos en el Radar.
    if len(elegidos) * 3 > len(lista) * 2 or _tableros_hechos(paquete, foto, params_m, estado_ui, marco)[0] is not None:
        return None
    from api import evaluacion_paralela
    from nucleo import macro_automatico
    from nucleo.market_service import MarketDataService

    p = macro_automatico.aplicar(params_m, datos_mtf)
    advisor = MarketDataService.construir_advisor(p, copy.deepcopy(estado_ui), datos_mtf=datos_mtf)
    cuadros = evaluacion_paralela.evaluar(advisor, datos_mtf, elegidos, p["marco"]) or advisor.generar_tableros(
        datos_mtf, elegidos, marco=p["marco"]
    )
    # Si mientras tanto otra petición terminó el Cuadro entero, mejor ese.
    if cuadros[1].empty or _tableros_hechos(paquete, foto, params_m, estado_ui, marco)[0] is not None:
        return None
    return cuadros


def _favoritos(params_m: dict, foto: dict) -> list:
    favs = params_m.get("favoritos_ejecucion")
    return list((foto.get("favoritos_ntfy") if favs is None else favs) or [])


def _evaluar_replay_en_paralelo(paquete: dict, params_m: dict, estado_ui: dict, marco: str, replay_ts: str):
    """(advisor, cuadro_ind, cuadro_est) evaluados en los procesos auxiliares del Replay, o None."""
    try:
        from api import replay_paralelo, replay_precalculo
        from nucleo.market_service import MarketDataService

        datos_raw = _unir_marcos(paquete.get("tickers"), paquete.get("intra") or {}, paquete.get("diario") or {})
        if not replay_precalculo.tiene_recorte(datos_raw, replay_ts, marco):
            return None
        clave = replay_paralelo.clave_datos(replay_precalculo._firma_datos(datos_raw))
        filas = replay_paralelo.evaluar(
            datos_raw, clave, replay_ts, marco, params_m, estado_ui, firma=_firma(params_m, estado_ui)
        )
        if filas is None:
            return None
        advisor = MarketDataService.construir_advisor(params_m, copy.deepcopy(estado_ui))
        cuadro_ind, cuadro_est = advisor.tableros_desde_filas([f[1] for f in filas], [f[2] for f in filas])
        return advisor, cuadro_ind, cuadro_est
    except Exception:
        return None


def ajustes_evaluacion_replay(marco: str, ts_iso: str, ficticias: bool):
    """(foto, paquete, params_m, estado_ui, firma) con que `GET /api/radar/{marco}` evalúa ese instante del Replay, o None."""
    foto = leer_con_reintento(motor_estado.leer_foto_config, por_defecto=None)
    if not isinstance(foto, dict) or not isinstance(foto.get("params"), dict):
        return None
    params = dict(foto["params"])
    params["modo_replay"] = False
    _, paquete = leer_paquete_datos_vivo_seguro()
    if not isinstance(paquete, dict):
        return None
    sel = _params_de_marco(params, foto, marco)
    if sel is None:
        return None
    params_m, estado_ui = sel
    params_m = {
        **params_m,
        "modo_replay": True,
        "replay_ts_iso": ts_iso,
        "replay_operaciones_ficticias": ficticias,
    }
    return foto, paquete, params_m, estado_ui, _firma(params_m, estado_ui)


def precalentar_evaluacion_replay(marco: str, ts_iso: str, datos_cut: dict, ficticias: bool) -> None:
    """Deja en caché la evaluación del Cuadro de `marco` en el instante `ts_iso` del Replay.

    Usa exactamente los mismos ajustes y la misma clave que `GET /api/radar/{marco}`, para que al
    avanzar a esa vela el endpoint la encuentre ya hecha (lo usa `api/replay_precalculo.py`).
    """
    _silenciar_avisos_streamlit()
    aj = ajustes_evaluacion_replay(marco, ts_iso, ficticias)
    if aj is None:
        return
    foto, paquete, params_m, estado_ui, _ = aj
    _tableros_de_marco(paquete, foto, params_m, estado_ui, datos_cut, marco)


def _cuadros_de_marco(paquete: dict, foto: dict, params_m: dict, estado_ui: dict, datos_mtf: dict, marco: str):
    """(cuadro_ind, cuadro_est, origen)."""
    _, ind, est, origen = _tableros_de_marco(paquete, foto, params_m, estado_ui, datos_mtf, marco)
    return ind, est, origen


def _cuadro_de_marco(paquete: dict, foto: dict, params_m: dict, estado_ui: dict, datos_mtf: dict, marco: str):
    """(cuadro_est, origen). Reutiliza el del motor si coincide; si no, lo evalúa con las velas publicadas."""
    _, cuadro_est, origen = _cuadros_de_marco(paquete, foto, params_m, estado_ui, datos_mtf, marco)
    return cuadro_est, origen


_VELAS_EN_CURSO: set = set()
_VELAS_EN_CURSO_LOCK = threading.Lock()


def _velas_calibradas(
    marco: str,
    firma_r: str,
    firma_m: tuple[str, str],
    datos_id: str | None,
    contexto: dict | None = None,
):
    """Muestra de velas actuales para sumar al historial en la Prob. Éxito (la misma que 5️⃣ Calibración).

    Ya no depende de haber abierto 5️⃣: si falta para esta descarga se calcula aquí. Con una muestra de la
    descarga anterior se usa esa mientras se recalcula en segundo plano (sin frenar el Radar); la primera vez
    se calcula al momento. En Replay solo se usa la que ya exista.
    """
    if not datos_id:
        return None
    try:
        from api.rutas import senales as _senales

        # En Replay el contexto macro es el de ese momento: sirve la muestra que haya con los mismos ajustes.
        df_v, exacta = _senales.velas_calibracion_en_cache(marco, firma_r, firma_m, datos_id, otro_macro=not contexto)
        if exacta or not contexto:
            return df_v

        def _calcular(invalidar: bool):
            return _senales.muestra_velas_calibracion(
                str(marco),
                contexto["cfg_r"],
                str(datos_id),
                contexto["datos_mtf"],
                contexto["params"],
                contexto.get("estado_ui") or {},
                contexto.get("foto"),
                contexto.get("paquete"),
                invalidar_radar=invalidar,
            )

        if df_v is None:
            df_n = _calcular(False)
            return df_n if isinstance(df_n, pd.DataFrame) and not df_n.empty else None
        clave = (str(marco), firma_r, firma_m, str(datos_id))
        with _VELAS_EN_CURSO_LOCK:
            lanzar = clave not in _VELAS_EN_CURSO
            if lanzar:
                _VELAS_EN_CURSO.add(clave)
        if lanzar:

            def _worker() -> None:
                try:
                    turnos.en_fondo(lambda: _calcular(True))
                except Exception:
                    pass
                finally:
                    with _VELAS_EN_CURSO_LOCK:
                        _VELAS_EN_CURSO.discard(clave)

            threading.Thread(target=_worker, daemon=True, name="api-velas-calibracion").start()
        return df_v
    except Exception:
        return None


def _modelo_calibracion(
    params_m: dict,
    marco: str,
    datos_mtf: dict,
    datos_id: str | None = None,
    replay_ts_iso: str = "",
    contexto: dict | None = None,
) -> dict | None:
    """Modelo de Prob. Éxito desde el historial grabado (+ velas actuales si ya se calibró con ellas en 5️⃣).

    Funciona también si todavía no existe la BD de señales pero ya se calibró con velas en 5️⃣ (paridad Streamlit).
    """
    from advisor.calibracion_probabilidad import CalibradorProbabilidad, resolver_config_r_calibracion
    from signal_history import SignalHistoryManager

    try:
        ruta_db = SignalHistoryManager.ruta_db()
        existe_db = os.path.exists(ruta_db)
        cfg_r = resolver_config_r_calibracion(params_m)
        firma_av = str(SignalHistoryManager.construir_snapshot_config(params_m, marco=marco)[1] or "").strip()
        ctx_v = None
        if contexto and not replay_ts_iso:
            ctx_v = dict(contexto, cfg_r=cfg_r, params=params_m)
        firma_m = firma_muestra(params_m, (contexto or {}).get("estado_ui"), ctx_v["datos_mtf"] if ctx_v else datos_mtf)
        df_velas = _velas_calibradas(marco, cfg_r["firma"], firma_m, datos_id, ctx_v)
        if not existe_db and df_velas is None:
            return None
        df_hist = leer_con_reintento(SignalHistoryManager.cargar_historial, por_defecto=None) if existe_db else None
        hay_hist = isinstance(df_hist, pd.DataFrame) and not df_hist.empty
        if not hay_hist and df_velas is None:
            return None
        clave = (
            str(marco),
            cfg_r["firma"],
            firma_av,
            firma_m,
            _stat_sig(ruta_db) if existe_db else None,
            int(len(df_hist)) if hay_hist else 0,
            str(df_hist["id"].iloc[-1]) if hay_hist and "id" in df_hist.columns else "",
            (int(len(df_velas)), id(df_velas)) if df_velas is not None else 0,
            str(datos_id or ""),
            str(replay_ts_iso or ""),
            bool(params_m.get("prob_ajuste_factores", True)),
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
            ajuste_factores=bool(params_m.get("prob_ajuste_factores", True)),
        )
        if not (modelo.get("suficiente") or int(modelo.get("n_total", 0) or 0) > 0):
            modelo = None
        _cache_put(_CACHE_CAL, clave, modelo)
        return modelo
    except Exception:
        return None


def _columnas_disponibles(params_m: dict, marco: str, gestion_riesgo_activa: bool) -> list[str]:
    """Todas las que tienen sentido con los ajustes de ese marco: cuáles se ven lo decide la web (👁️ Columnas)."""
    import config

    return columnas_radar.disponibles(
        gestion_riesgo=gestion_riesgo_activa,
        contexto_macro=bool(params_m.get("contexto_macro_activo", True)),
        divergencia=str(marco) in tuple(getattr(config, "DIVERGENCIA_MARCOS_VISIBLES", ("5m",)))
        and bool(params_m.get("deteccion_divergencia_activa", True)),
    )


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


def _aviso_1r(salida_escalonada, pos: dict, ev: dict, fracc: bool, parciales: list) -> str | None:
    """Instrucción de +1R de la salida escalonada si la posición ya está lista para breakeven."""
    if not ev.get("listo_breakeven"):
        return None
    try:
        return salida_escalonada.texto_aviso_1r(pos, fraccionadas=fracc, parciales=parciales) or None
    except Exception:
        return None


def _aviso_2r(salida_escalonada, pos: dict, ev: dict, fracc: bool, parciales: list) -> str | None:
    """Instrucción de la segunda venta de una salida en 3 partes («Llegó a +2R. …»), si ya toca."""
    try:
        a2 = salida_escalonada.aviso_2r(pos, ev, fraccionadas=fracc, parciales=parciales)
    except Exception:
        return None
    return f"Llegó a {a2['nivel_texto']}. {a2['texto']}" if a2 else None


def _posiciones_basico(posiciones: list, abiertas_pool: list, datos_mtf: dict, params: dict) -> list[dict]:
    """Posiciones abiertas (mismo conjunto que el Radar) con el estado de su entrada escalonada."""
    try:
        from nucleo import partes_entrada, salida_escalonada

        evs = {str(ev.get("id", "")): ev for ev in abiertas_pool if isinstance(ev, dict)}
        ids = set(evs)
        fracc = bool(params.get("permitir_fraccionadas", False))
        # Sin 💼 Gestión de Riesgo no se sugieren partes, ni de entrada ni de salida (igual que en Posiciones).
        gestion = bool(params.get("gestion_riesgo_activa", True))
        from api.rutas.posiciones import _riesgo_desde_params  # aquí: posiciones importa este módulo

        riesgo = _riesgo_desde_params(params)
        tope = float(riesgo["capital"]) * float(riesgo["riesgo_pct"]) if gestion else 0.0
        salida = []
        for pos in posiciones:
            if not isinstance(pos, dict) or str(pos.get("id", "")) not in ids:
                continue
            tk = str(pos.get("ticker", "")).strip().upper()
            df_p = ((datos_mtf or {}).get(tk) or {}).get(str(pos.get("marco") or "5m"))
            ev = evs.get(str(pos.get("id", ""))) or {}
            est = (
                partes_entrada.estado_partes(pos, df_p, ev, ((datos_mtf or {}).get(tk) or {}).get("5m")) if gestion else None
            )
            sig = (est or {}).get("proxima")
            lista = bool(sig) and sig.get("estado") == "lista"
            precio_sig = partes_entrada.precio_sugerido(sig, df_p, tk) if sig else None
            # Solo las acciones que caben en tu riesgo máximo con el Stop de la posición: si no, «✅ Entré» se rechazaría.
            sig = partes_entrada.con_riesgo(pos, sig, precio_sig or ev.get("precio_actual"), tope, fracc)
            parc = salida_escalonada.parciales_de(posiciones, pos)
            salida.append(
                sanear_json(
                    {
                        "id": str(pos.get("id", "")),
                        "ticker": tk,
                        "direccion": "COMPRA" if str(pos.get("direccion", "LONG")).upper() == "LONG" else "VENTA",
                        "ficticia": bool(pos.get("ficticia", False)),
                        "marco": str(pos.get("marco") or "5m"),
                        "de_portafolio": bool(pos.get("portafolio_id")),
                        "cantidad": pos.get("cantidad"),
                        "precio_entrada": pos.get("precio_entrada"),
                        "en_curso_texto": (est or {}).get("en_curso_texto") or "✅ En curso",
                        "partes": int((est or {}).get("partes") or 1),
                        "compradas": (est or {}).get("compradas"),
                        "total": (est or {}).get("total"),
                        "puede_anadir": partes_entrada.conviene_anadir(pos, ev),
                        "sl": pos.get("sl"),
                        "tp": pos.get("tp"),
                        "pnl_usd": ev.get("pnl_usd"),
                        "precio_actual": ev.get("precio_actual"),
                        "r_actual": ev.get("r_actual"),
                        "aviso_1r": _aviso_1r(salida_escalonada, pos, ev, fracc, parc) if gestion else None,
                        "aviso_2r": _aviso_2r(salida_escalonada, pos, ev, fracc, parc) if gestion else None,
                        "salida": salida_escalonada.estado_salida(pos, parc, fraccionadas=fracc) if gestion else None,
                        "siguiente": (
                            {
                                **sig,
                                "precio": precio_sig,
                                "texto": (
                                    partes_entrada.texto_parte_lista(
                                        tk, sig, fraccionadas=fracc or not float(sig.get("acciones") or 0).is_integer(), sl=pos.get("sl")
                                    )
                                    if lista
                                    else partes_entrada.texto_parte_pendiente(sig, fraccionadas=fracc, ticker=tk, sl=pos.get("sl"))
                                ),
                            }
                            if sig
                            else None
                        ),
                    }
                )
            )
        return salida
    except Exception:
        return []


# Con `prob_despues`, lo que se espera a la Prob. Éxito antes de responder sin ella (ya calculada tarda menos).
_ESPERA_PROB_SEG = 0.25
PROB_PENDIENTE = "⏳ Calculando…"
_MODELOS_EN_CURSO: dict[tuple, Future] = {}
_MODELOS_LOCK = threading.Lock()


def _modelo_en_curso(clave: tuple, calcular) -> Future:
    """Cálculo del modelo de Prob. Éxito en un hilo, compartido por las peticiones con la misma `clave`."""
    with _MODELOS_LOCK:
        fut = _MODELOS_EN_CURSO.get(clave)
        if fut is not None:
            return fut
        fut = _MODELOS_EN_CURSO[clave] = Future()

    def _worker() -> None:
        try:
            fut.set_result(calcular())
        except Exception:
            fut.set_result(None)
        finally:
            with _MODELOS_LOCK:
                _MODELOS_EN_CURSO.pop(clave, None)

    threading.Thread(target=_worker, daemon=True, name="api-prob-exito").start()
    return fut


@router.get("/radar/{marco}", response_model=RadarResponse)
def obtener_radar(
    marco: str, sin_heatmaps: bool = False, prob_despues: bool = False, visibles: str = "", primeros: int = 0
) -> RadarResponse:
    """KPIs, Favoritos y Cuadro Detallado de Ejecución y Sizing del marco pedido (solo lectura).

    Con `prob_despues`, si la Prob. Éxito todavía no está calculada responde ya con los veredictos y
    `prob_pendiente`; otra petición sin `prob_despues` espera a ese mismo cálculo y trae la tabla completa.

    Si además se dicen los activos a la vista (`visibles`, separados por comas, o los `primeros` N del Radar) y el
    Cuadro aún no está calculado, responde solo con ellos y `parcial`: es únicamente para pintar la pantalla antes
    (no se guarda en caché ni graba señales).
    """
    import config
    from nucleo import config_persistencia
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

    from api.rutas.replay import aplicar_replay_a_datos, leer_estado_replay_memoria
    from signal_history import SignalHistoryManager

    en_replay_mem, replay_ts_mem, replay_fict_mem = leer_estado_replay_memoria(params)
    clave_resp = (
        str(base["datos_id"] or ""),
        marco_norm,
        motor_activo,
        _stat_sig(motor_estado.ruta_foto_config()),
        _stat_sig(config_persistencia.ruta_csv()),
        _stat_sig(PositionManager.ruta_archivo()),
        _stat_sig(ticker_cache_disco._ruta_archivo_cache()),
        _stat_sig(SignalHistoryManager.ruta_db()),
        bool(en_replay_mem),
        str(replay_ts_mem or ""),
        bool(replay_fict_mem),
        bool(sin_heatmaps),
        datetime.now(TZ_NY).strftime("%Y-%m-%d %H:%M"),
    )
    if base["datos_id"]:
        hit_r, resp_cached = _cache_get(_CACHE_RESP_RADAR, clave_resp)
        if hit_r and isinstance(resp_cached, RadarResponse):
            if not en_replay_mem:
                _precalentar_marcos_en_fondo(base["datos_id"], paquete, foto, marco_norm)
            return resp_cached

    sel = _params_de_marco(params, foto, marco_norm)
    if sel is None:
        return _no_disponible(
            marco_norm,
            f"El marco {marco_norm} aún no tiene ajustes guardados: ábrelo una vez en la app para guardarlos.",
            **base,
        )
    params_m, estado_ui = sel
    datos_mtf_raw = _unir_marcos(paquete.get("tickers"), paquete.get("intra") or {}, paquete.get("diario") or {})
    if not datos_mtf_raw:
        return _no_disponible(marco_norm, "El paquete publicado por el motor no tiene velas.", **base)

    datos_mtf, en_replay, replay_ts_iso, replay_fict = aplicar_replay_a_datos(datos_mtf_raw, marco_norm)
    replay_fict_activo = bool(en_replay and replay_fict)
    if en_replay and replay_ts_iso:
        params_m = {
            **params_m,
            "modo_replay": True,
            "replay_ts_iso": replay_ts_iso,
            "replay_operaciones_ficticias": replay_fict_activo,
        }

    try:
        adelanto = (
            _cuadro_de_visibles(paquete, foto, params_m, estado_ui, datos_mtf, marco_norm, visibles, primeros)
            if prob_despues and not en_replay
            else None
        )
        parcial = adelanto is not None
        if parcial:
            cuadro_ind, cuadro_est, origen = *adelanto, "calculado"
        else:
            cuadro_ind, cuadro_est, origen = _cuadros_de_marco(paquete, foto, params_m, estado_ui, datos_mtf, marco_norm)
    except Exception as exc:  # una evaluación fallida no debe dar un error 500
        return _no_disponible(marco_norm, f"No se pudo evaluar el marco {marco_norm}: {exc}", **base)
    # Radar vacío: no hay tablas ni tarjetas, pero sí tus operaciones abiertas (modo básico).
    radar_vacio = not params_m.get("tickers")
    if not radar_vacio and (not isinstance(cuadro_est, pd.DataFrame) or cuadro_est.empty):
        return _no_disponible(marco_norm, "No hay activos evaluados en este marco.", **base)

    # Grabación en vivo: igual que Streamlit (`ui/app_replay_retro.py`), si el toggle está activo
    # fuera de Replay, registra al instante las señales accionables del marco vigente (deduplicadas).
    if (
        not en_replay
        and not parcial
        and bool(params_m.get("grabar_senales", False))
        and marco_norm == str(params.get("marco", marco_norm) or marco_norm)
    ):
        try:
            from signal_history import SignalHistoryManager

            tickers_perm_vivo = SignalHistoryManager.resolver_tickers_permitidos_grabacion(
                str(params_m.get("grabar_vivo_alcance", "Todos los activos") or "Todos los activos"),
                tickers_especificos=params_m.get("grabar_vivo_tickers") or [],
                favoritos=params_m.get("favoritos_ejecucion") or [],
                sectores=params_m.get("grabar_vivo_sectores"),
                radar=params_m.get("tickers"),
            )
            SignalHistoryManager.registrar_senales_desde_cuadro(
                cuadro_est=cuadro_est,
                marco=marco_norm,
                datos_mtf=datos_mtf,
                cuadro_ind=cuadro_ind,
                grabar_activo=True,
                claves_suprimidas=foto.get("claves_suprimidas"),
                params=params_m,
                origen="En vivo",
                tickers_permitidos=tickers_perm_vivo,
            )
        except Exception:
            pass

    posiciones = capturas_portafolio.sin_huerfanas(leer_con_reintento(PositionManager.cargar_posiciones, por_defecto=[]) or [])
    tickers_vis = [str(t).strip().upper() for t in (params_m.get("tickers") or [])]
    try:
        # Igual que Streamlit: en Replay las reales se evalúan con datos_mtf_raw y solo las ficticias con Replay.
        kwargs_eval_pos: dict = {
            "cuadro_est": (None if en_replay else cuadro_est),
            "marco_cuadro": marco_norm,
            "tickers_radar": tickers_vis,
        }
        if en_replay:
            kwargs_eval_pos["datos_mtf_ficticias"] = datos_mtf
            kwargs_eval_pos["cuadro_est_ficticias"] = cuadro_est
        abiertas = PositionManager.evaluar_posiciones_abiertas(
            posiciones, datos_mtf_raw, **kwargs_eval_pos
        )
    except Exception:
        abiertas = [
            p for p in posiciones if isinstance(p, dict) and str(p.get("estado", "ABIERTA")).upper() == "ABIERTA"
        ]
    abiertas_pool = [ev for ev in abiertas if bool(ev.get("ficticia", False)) == replay_fict_activo]
    # El veredicto evaluado aquí es el del marco a la vista: solo vale para las posiciones de ese marco.
    for ev in abiertas_pool:
        if str(ev.get("marco") or "5m") == marco_norm:
            ev["senal_marco"] = ev.get("veredicto_motor")
        if replay_fict_activo:
            ev["ahora_replay"] = replay_ts_iso
        ev["pausa_evento"] = eventos_macro.pausa_partes(params_m, ev.get("ticker"))
    posiciones_basico = _posiciones_basico(
        posiciones, abiertas_pool, datos_mtf if replay_fict_activo else datos_mtf_raw, params_m
    )

    def _calcular_modelo() -> dict | None:
        return _modelo_calibracion(
            params_m,
            marco_norm,
            datos_mtf,
            base.get("datos_id"),
            replay_ts_iso if en_replay else "",
            contexto={"datos_mtf": datos_mtf_raw, "estado_ui": estado_ui, "foto": foto, "paquete": paquete},
        )

    prob_pendiente = parcial
    if parcial or radar_vacio:
        modelo = None
    elif en_replay or not base["datos_id"]:
        modelo = _calcular_modelo()
    else:
        # La clave de la respuesta sin mapas de calor ni minuto: mismas velas, ajustes e historial.
        en_curso = _modelo_en_curso(clave_resp[:-2], _calcular_modelo)
        try:
            modelo = en_curso.result(timeout=_ESPERA_PROB_SEG if prob_despues else None)
        except TiempoAgotado:
            modelo, prob_pendiente = None, True
    try:
        resultados_prox = (
            None
            if en_replay or "Ticker" not in cuadro_est.columns
            else calendario_resultados.proximos_resultados(cuadro_est["Ticker"].tolist())
        )
    except Exception:
        resultados_prox = None
    tabla = ce.construir_tabla_ejecucion(
        params=params_m,
        datos_mtf=datos_mtf,
        cuadro_est=cuadro_est,
        posiciones_abiertas=abiertas_pool,
        modelo_calibracion=modelo,
        resultados_proximos=resultados_prox,
    )
    df_ej = tabla["df_ejecucion"]
    gestion = bool(tabla["gestion_riesgo_activa"])
    if prob_pendiente:
        df_ej["Prob_1R"] = PROB_PENDIENTE
        # La sugerencia de entrada cuenta la probabilidad: no se enseña una que luego podría cambiar.
        df_ej["Entrada"] = [v if v == "-" else PROB_PENDIENTE for v in df_ej["Entrada"]]
        df_ej["Entrada_Plan"] = None

    # KPIs (mismo cálculo que la fila superior de la app)
    def _kpis() -> KpisRadar:
        scanner_df = obtener_ranking_actividad_cacheado(
            datos_mtf, tickers_vis, base.get("datos_id"), replay_ts_iso if en_replay else "", marco_norm if en_replay else ""
        )
        resumen = PositionManager.resumir_portafolio(
            abiertas_pool,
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
        return KpisRadar(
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

    # Las tarjetas cuentan todos los activos: con solo los visibles no se dan cifras a medias.
    kpis = None if parcial or radar_vacio else _kpis()

    # Columnas, títulos y ayudas
    etq = ce.etiquetas_prob_y_espacio(params_m, modelo)
    columnas: list[ColumnaRadar] = []
    for c in _columnas_disponibles(params_m, marco_norm, gestion):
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
        columnas.append(
            ColumnaRadar(id=c, etiqueta=etiqueta, ayuda=ayuda, formato=formato, grupo=columnas_radar.GRUPO_DE.get(c, ""))
        )

    ids = [c.id for c in columnas]
    filas = [sanear_json(f) for f in df_ej[ids].to_dict(orient="records")] if ids else []

    # Resumen del activo de 4️⃣ Gráfico: siempre las mismas columnas, aunque estén ocultas en 👁️ Columnas.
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
    veredictos_puros = (
        dict(zip(cuadro_est["Ticker"].astype(str), cuadro_est["Veredicto"]))
        if "Ticker" in cuadro_est.columns and "Veredicto" in cuadro_est.columns
        else {}
    )
    resumen_filas = []
    if resumen_columnas:
        for f in df_ej[ids_res].to_dict(orient="records"):
            tk_r = str(f.get("Ticker", ""))
            if "Veredicto" in f and tk_r in veredictos_puros:
                f["Veredicto"] = veredictos_puros[tk_r]
            resumen_filas.append(sanear_json(f))
    # Modo básico: columnas fijas para la pantalla «¿Qué hago ahora?» (veredicto puro).
    ids_bas = [c for c in COLUMNAS_BASICO if c in df_ej.columns]
    basico_filas = []
    if "Ticker" in ids_bas:
        for f in df_ej[ids_bas].to_dict(orient="records"):
            tk_b = str(f.get("Ticker", ""))
            if "Veredicto" in f and tk_b in veredictos_puros:
                f["Veredicto"] = veredictos_puros[tk_b]
            basico_filas.append(sanear_json(f))
    disponibles = [str(t) for t in df_ej["Ticker"].tolist()]
    if parcial:
        # Los demás activos van en su sitio, sin datos: así la tabla ya tiene sus páginas y su orden.
        disponibles = [str(t) for t in params_m["tickers"] if t in datos_mtf]
        hechas = dict(zip(df_ej["Ticker"].astype(str), filas))
        sin_datos = {**dict.fromkeys(ids), **({"Veredicto": PROB_PENDIENTE} if "Veredicto" in ids else {})}
        filas = [hechas.get(t) or {**sin_datos, "Ticker": t} for t in disponibles] if ids else []
    favs_fuente = _favoritos(params_m, foto)
    favoritos = list(
        dict.fromkeys(
            str(t).strip().upper()
            for t in favs_fuente
            if str(t).strip().upper() in disponibles
        )
    )

    # Matrices de votos y salud (mapas de calor de estrategias e indicadores)
    cols_hm_est: list[str] = []
    hm_est_rows: list[dict] = []
    cols_hm_ind: list[str] = []
    hm_ind_rows: list[dict] = []
    if not sin_heatmaps and not parcial:
        cols_hm_est = [c for c in _COLS_HM_EST if c in cuadro_est.columns]
        if not cols_hm_est:
            cols_hm_est = [c for c in cuadro_est.columns if c.startswith("E") and len(c) > 1 and c[1].isdigit()]
        hm_est_rows = (
            [sanear_json(f) for f in cuadro_est[["Ticker", *cols_hm_est]].to_dict(orient="records")]
            if cols_hm_est and "Ticker" in cuadro_est.columns
            else []
        )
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
        reloj_mkt = PositionManager.ahora_ny()
        if replay_fict_activo and replay_ts_iso:
            reloj_mkt = pd.Timestamp(replay_ts_iso).tz_convert("America/New_York").to_pydatetime()
        estado_mkt = PositionManager.evaluar_horario_mercado_ny(reloj_mkt)
    except Exception:
        estado_mkt = {"en_horario_regular": True, "motivo": ""}
    try:
        cerradas = [p for p in posiciones if isinstance(p, dict) and str(p.get("estado", "")).upper() == "CERRADA"]
        lim_d = (
            {"alcanzado": False, "motivos": []}
            if replay_fict_activo
            else capital_cuenta.limite_diario(abiertas, cerradas, params_m)
        )
    except Exception:
        lim_d = {"alcanzado": False, "motivos": []}
    proxima_vela_ms = None
    if not en_replay:
        try:
            fin_vela = proximo_cierre_vela_ny(
                marco_norm, incluir_extendido=bool(params_m.get("horario_extendido", False))
            )
            proxima_vela_ms = int(fin_vela.timestamp() * 1000) if fin_vela is not None else None
        except Exception:
            proxima_vela_ms = None

    respuesta = RadarResponse(
        disponible=not radar_vacio,
        radar_vacio=radar_vacio,
        motivo=AVISO_RADAR_VACIO if radar_vacio else "",
        marco=marco_norm,
        origen=origen,
        prob_pendiente=prob_pendiente,
        parcial=parcial,
        kpis=kpis,
        columnas=columnas,
        filas=filas,
        resumen_columnas=resumen_columnas,
        resumen_filas=resumen_filas,
        basico_filas=basico_filas,
        posiciones_basico=posiciones_basico,
        tickers_con_posicion=sorted(
            {str(ev.get("ticker", "")).strip().upper() for ev in abiertas if str(ev.get("ticker", "")).strip()}
        ),
        favoritos=favoritos,
        umbral_espacio_pct=float(params_m.get("espacio_min_tp_pct", 50.0)),
        umbral_espacio_atr=float(params_m.get("espacio_min_atr", 1.50)),
        aviso_capital=_aviso_capital(cap_info, sl_cfg_vivo, gestion),
        posiciones_en_radar=_posiciones_en_radar(abiertas_pool, disponibles),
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
        proxima_vela_ms=proxima_vela_ms,
        limite_diario_alcanzado=bool((lim_d or {}).get("alcanzado", False)),
        limite_diario_motivos=[str(x) for x in ((lim_d or {}).get("motivos") or [])],
        pausa_activa=bool((lim_d or {}).get("pausa_activa", False)),
        pausa_texto=str((lim_d or {}).get("pausa_texto", "") or ""),
        modo_replay=bool(en_replay),
        replay_ts_iso=str(replay_ts_iso or ""),
        replay_operaciones_ficticias=replay_fict_activo,
        **base,
    )
    if base["datos_id"] and not prob_pendiente:
        _cache_put(_CACHE_RESP_RADAR, clave_resp, respuesta)
    if not en_replay and not parcial and not radar_vacio:
        _precalentar_marcos_en_fondo(base["datos_id"], paquete, foto, marco_norm)
    return respuesta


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
