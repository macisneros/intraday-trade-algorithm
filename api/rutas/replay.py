"""Endpoints y utilidades de ⏪ Modo Replay y 📼 Grabación retrospectiva (sin Streamlit).

- `GET /api/replay/estado`: estado actual de Replay, fechas/horas/instantes disponibles para el marco
  y avance de cualquier grabación retrospectiva en curso (en el motor o en hilo local).
- `PUT /api/replay/estado`: activa/desactiva Modo Replay, mueve el instante o cambia backtesting ficticio.
  Guarda en `user_config.csv` sin poner `modo_replay=True` en la foto del motor en vivo, de modo que el
  motor sigue publicando velas reales sin interrumpirse.
- `POST /api/replay/retro/iniciar`: lanza un barrido retrospectivo en segundo plano (delegado al motor vía
  `cola_trabajos` si está activo, o en hilo local).
- `POST /api/replay/retro/cancelar`: detiene la grabación retrospectiva en curso.
- `POST /api/replay/retro/descartar-resultado`: consume el aviso de finalización/error ya leído.

Este módulo NO importa ui/ ni streamlit.
"""
from __future__ import annotations

import copy
import threading
from typing import Any

import pandas as pd
from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import BaseModel, Field

from api import replay_precalculo
from api.lectura_segura import leer_con_reintento, leer_paquete_datos_vivo_seguro, normalizar_marco_o_404
from api.rutas.ajustes import _exigir_origen_local
from api.seguridad import sanear_json
from nucleo import config_escritura, config_persistencia, motor_estado, retro_background

router = APIRouter(prefix="/api", tags=["replay"])

PASOS_SALTO: dict[str, tuple[int, str]] = {
    "5m": (12, "+1h"),
    "15m": (4, "+1h"),
    "1h": (6, "+1d"),
    "4h": (2, "+1d"),
    "1D": (5, "+1s"),
    "1W": (4, "+1m"),
}

# Estado activo de Modo Replay en memoria del proceso API.
# Al igual que Streamlit (`config_persistencia` fuerza `modo_replay=False` al cargar),
# la app SIEMPRE arranca en vivo tras un reinicio, conservando `replay_ts_iso` y
# `replay_operaciones_ficticias` en `user_config.csv` para cuando se reactive Replay a mano.
_REPLAY_LOCK = threading.Lock()
_MAX_VELAS_RETRO_EN_LINEA = 3
_ESTADO_REPLAY_MEM: dict[str, Any] = {
    "activo": False,
    "ts_iso": "",
    "ficticias": None,
    "grabar_retro": False,
    "retro_inicio_ts": "",
    "retro_max_ts": "",
    "retro_fin_ts": "",
    "retro_marco": "",
    "retro_volver_vivo": False,
}


def reiniciar_estado_replay_memoria() -> None:
    """Restablece el estado de Replay en memoria (útil para aislar pruebas)."""
    with _REPLAY_LOCK:
        _ESTADO_REPLAY_MEM["activo"] = False
        _ESTADO_REPLAY_MEM["ts_iso"] = ""
        _ESTADO_REPLAY_MEM["ficticias"] = None
        _ESTADO_REPLAY_MEM["grabar_retro"] = False
        _ESTADO_REPLAY_MEM["retro_inicio_ts"] = ""
        _ESTADO_REPLAY_MEM["retro_max_ts"] = ""
        _ESTADO_REPLAY_MEM["retro_fin_ts"] = ""
        _ESTADO_REPLAY_MEM["retro_marco"] = ""
        _ESTADO_REPLAY_MEM["retro_volver_vivo"] = False
    replay_precalculo.reiniciar()


def leer_estado_replay_memoria(cfg: dict | None = None) -> tuple[bool, str, bool]:
    """Devuelve `(modo_replay_activo, replay_ts_iso, replay_operaciones_ficticias)`."""
    if cfg is None:
        cfg = leer_con_reintento(config_persistencia.cargar_configuracion, por_defecto={}) or {}
    with _REPLAY_LOCK:
        activo = bool(_ESTADO_REPLAY_MEM["activo"])
        ts_mem = str(_ESTADO_REPLAY_MEM["ts_iso"] or "").strip()
        fict_mem = _ESTADO_REPLAY_MEM["ficticias"]
    ts_eff = ts_mem or str(cfg.get("replay_ts_iso", "") or "").strip()
    fict_eff = bool(cfg.get("replay_operaciones_ficticias", False)) if fict_mem is None else bool(fict_mem)
    return activo, ts_eff, fict_eff


def leer_grabar_retro_memoria() -> bool:
    """Indica si la grabación retrospectiva paso a paso dentro de Replay está activa."""
    with _REPLAY_LOCK:
        return bool(_ESTADO_REPLAY_MEM["activo"] and _ESTADO_REPLAY_MEM["grabar_retro"])


def detener_grabar_retro_memoria() -> None:
    """Pausa la grabación retrospectiva paso a paso en Replay (p. ej. al vaciar el historial)."""
    with _REPLAY_LOCK:
        _ESTADO_REPLAY_MEM["grabar_retro"] = False
        _ESTADO_REPLAY_MEM["retro_inicio_ts"] = ""
        _ESTADO_REPLAY_MEM["retro_max_ts"] = ""
        _ESTADO_REPLAY_MEM["retro_fin_ts"] = ""
        _ESTADO_REPLAY_MEM["retro_marco"] = ""


def aplicar_replay_a_datos(
    datos_mtf_raw: dict,
    marco: str,
    *,
    cfg: dict | None = None,
) -> tuple[dict, bool, str | None, bool]:
    """Si Modo Replay está activo en la sesión API, recorta `datos_mtf_raw` sin fuga futura.

    Devuelve `(datos_mtf_efectivos, modo_replay, replay_ts_iso_resuelto, replay_ficticias)`.
    Cuando Modo Replay está desactivado devuelve `datos_mtf_raw` intacto sin coste adicional.
    """
    if not isinstance(datos_mtf_raw, dict) or not datos_mtf_raw:
        return datos_mtf_raw, False, None, False
    if cfg is None:
        cfg = leer_con_reintento(config_persistencia.cargar_configuracion, por_defecto={}) or {}
    activo, ts_cfg_str, fict_eff = leer_estado_replay_memoria(cfg)
    if not activo:
        return datos_mtf_raw, False, None, False

    from replay_engine import buscar_indice_instante, obtener_instantes_disponibles

    marco_str = str(marco or cfg.get("marco", "5m") or "5m")
    ts_cfg = ts_cfg_str or None
    instantes = obtener_instantes_disponibles(datos_mtf_raw, marco=marco_str, tickers=cfg.get("tickers"))
    if instantes:
        idx = buscar_indice_instante(instantes, ts_cfg)
        ts_eff = instantes[idx].isoformat()
    else:
        ts_eff = ts_cfg

    if not ts_eff:
        return datos_mtf_raw, True, None, fict_eff

    # Recorte compartido: las pestañas que piden el mismo instante a la vez no lo recalculan cada una.
    datos_cut = replay_precalculo.recorte(datos_mtf_raw, ts_eff, marco_str, ficticias=fict_eff)
    return (
        datos_cut if datos_cut else datos_mtf_raw,
        True,
        ts_eff,
        fict_eff,
    )


def _sanear_trabajo(trabajo: dict | None) -> dict | None:
    if not isinstance(trabajo, dict):
        return None
    limpio = {k: v for k, v in trabajo.items() if k not in ("cancelar_evt", "hilo", "traza")}
    return sanear_json(limpio)


def _unir_velas_paquete(paquete: dict | None) -> dict:
    from api.rutas.radar import _unir_marcos

    if not isinstance(paquete, dict):
        return {}
    return _unir_marcos(paquete.get("tickers"), paquete.get("intra") or {}, paquete.get("diario") or {})


# Instantes y listas de fechas/horas por (paquete, marco, activos): no cambian entre pasos del Replay y
# la interfaz pide este estado varias veces por paso, así que se calculan una sola vez.
_CACHE_INSTANTES_ESTADO: dict[str, Any] = {"paquete": None, "valores": {}}
_CACHE_INSTANTES_LOCK = threading.Lock()


def _instantes_para_estado(paquete, cfg: dict, marco_eff: str, es_intradia: bool):
    from replay_engine import obtener_instantes_disponibles

    tickers = cfg.get("tickers")
    # El paquete publicado se compara por identidad (lectura_segura devuelve el mismo objeto mientras
    # datos_vivo.pkl no cambie); se guarda la referencia para que su id no pueda reutilizarse.
    # `_unir_velas_paquete` recorta o no a sesión regular según «Incluir Horario Extendido» de la config,
    # así que ese ajuste también forma parte de la clave (el paquete no cambia hasta la re-descarga).
    clave = (marco_eff, tuple(str(t) for t in (tickers or [])), bool(cfg.get("horario_extendido", False)))
    with _CACHE_INSTANTES_LOCK:
        if _CACHE_INSTANTES_ESTADO["paquete"] is paquete and clave in _CACHE_INSTANTES_ESTADO["valores"]:
            return _CACHE_INSTANTES_ESTADO["valores"][clave]
    datos_raw = _unir_velas_paquete(paquete)
    instantes = obtener_instantes_disponibles(datos_raw, marco=marco_eff, tickers=tickers)
    instantes_iso = [ts.isoformat() for ts in instantes]
    fechas_desc = list(dict.fromkeys(ts.strftime("%Y-%m-%d") for ts in reversed(instantes)))
    horas_por_fecha: dict[str, list[str]] = {}
    if es_intradia:
        for ts in instantes:
            f = ts.strftime("%Y-%m-%d")
            h = ts.strftime("%H:%M")
            lista = horas_por_fecha.setdefault(f, [])
            if h not in lista:
                lista.append(h)
    valor = (instantes, instantes_iso, fechas_desc, horas_por_fecha)
    with _CACHE_INSTANTES_LOCK:
        # Uno por marco (la grabación puede pedir varios); al cambiar las velas, el horario o el Radar se empieza de nuevo.
        previos = _CACHE_INSTANTES_ESTADO["valores"] if _CACHE_INSTANTES_ESTADO["paquete"] is paquete else {}
        _CACHE_INSTANTES_ESTADO["valores"] = {k: v for k, v in previos.items() if k[1:] == clave[1:]} | {clave: valor}
        _CACHE_INSTANTES_ESTADO["paquete"] = paquete
    return valor


def velas_para_grabar(marcos: list[str]) -> dict[str, Any]:
    """📼 Días y horas entre los que se puede grabar con esos marcos marcados, sin mirar el de la cabecera: todos los días
    que tenga alguno y, en cada uno, las horas del marco más pequeño que tenga velas ese día. `primeras`: dónde empieza cada
    marco, porque los pequeños no llegan tan atrás."""
    cfg = leer_con_reintento(config_persistencia.cargar_configuracion, por_defecto={}) or {}
    _, paquete = leer_paquete_datos_vivo_seguro()
    dias: dict[str, list[str]] = {}
    horas: dict[str, list[str]] = {}
    primeras: dict[str, str] = {}
    for m in (x for x in config_escritura.MARCOS if x in marcos):
        intradia = m not in ("1D", "1W")
        _, isos, fechas, horas_m = _instantes_para_estado(paquete, cfg, m, intradia)
        if not isos:
            continue
        primeras[m] = isos[0]
        nuevas = set(fechas) - dias.keys()
        for iso in isos:
            if iso[:10] in nuevas:
                dias.setdefault(iso[:10], []).append(iso)
        horas.update({f: list(horas_m[f]) for f in nuevas if f in horas_m})
    return {
        "es_intradia": bool(horas),
        "instantes_iso": [iso for f in sorted(dias) for iso in dias[f]],
        "fechas_disponibles": sorted(dias, reverse=True),
        "horas_por_fecha": horas,
        "primeras": primeras,
    }


def _construir_estado_replay(marco: str | None = None) -> dict[str, Any]:
    from replay_engine import buscar_indice_instante
    from signal_history import SignalHistoryManager

    cfg = leer_con_reintento(config_persistencia.cargar_configuracion, por_defecto={}) or {}
    marco_eff = normalizar_marco_o_404(marco) if marco else str(cfg.get("marco", "5m") or "5m")
    if marco_eff not in config_escritura.MARCOS:
        marco_eff = "5m"

    _, paquete = leer_paquete_datos_vivo_seguro()
    es_intradia = marco_eff in ("5m", "15m", "1h", "4h")
    instantes, instantes_iso, fechas_desc, horas_por_fecha = _instantes_para_estado(paquete, cfg, marco_eff, es_intradia)

    modo_replay_act, ts_guardado, fict_act = leer_estado_replay_memoria(cfg)
    idx_actual = buscar_indice_instante(instantes, ts_guardado or None) if instantes else 0
    ts_actual = instantes[idx_actual] if instantes else None
    replay_ts_iso = ts_actual.isoformat() if ts_actual is not None else ts_guardado

    salto_n, etq_salto = PASOS_SALTO.get(marco_eff, (6, "+6"))
    trabajos_todos = retro_background.listar_trabajos()
    trabajo = trabajos_todos[0] if trabajos_todos else None
    marcos_act = sorted(
        retro_background.marcos_en_curso(),
        key=lambda x: config_escritura.MARCOS.index(x) if x in config_escritura.MARCOS else 99,
    )
    try:
        n_senales = int(SignalHistoryManager.contar_senales())
    except Exception:
        n_senales = 0
    with _REPLAY_LOCK:
        grabar_retro_act = bool(_ESTADO_REPLAY_MEM["grabar_retro"]) and modo_replay_act
        retro_inicio_ts = str(_ESTADO_REPLAY_MEM["retro_inicio_ts"] or "")
        retro_max_ts = str(_ESTADO_REPLAY_MEM["retro_max_ts"] or "")
        retro_fin_ts = str(_ESTADO_REPLAY_MEM["retro_fin_ts"] or "")
        retro_volver_vivo = bool(_ESTADO_REPLAY_MEM["retro_volver_vivo"])

    salida = sanear_json(
        {
            "marco": marco_eff,
            "es_intradia": es_intradia,
            "modo_replay": modo_replay_act,
            "replay_ts_iso": replay_ts_iso,
            "replay_operaciones_ficticias": fict_act,
            "grabar_retro_activo": grabar_retro_act,
            "retro_inicio_ts_iso": retro_inicio_ts,
            "retro_max_ts_iso": retro_max_ts,
            "retro_fin_ts_iso": retro_fin_ts,
            "retro_volver_vivo": retro_volver_vivo,
            "fecha_actual": ts_actual.strftime("%Y-%m-%d") if ts_actual is not None else "",
            "hora_actual": ts_actual.strftime("%H:%M") if (ts_actual is not None and es_intradia) else "",
            "indice_actual": idx_actual,
            "total_instantes": len(instantes),
            "salto_velas": salto_n,
            "etiqueta_salto": etq_salto,
            "grabar_retro_alcance": str(cfg.get("grabar_retro_alcance", "Todos los activos") or "Todos los activos"),
            "grabar_retro_tickers": list(cfg.get("grabar_retro_tickers") or []),
            "grabar_retro_sectores": list(cfg.get("grabar_retro_sectores") or []),
            "grabar_retro_direccion": str(cfg.get("grabar_retro_direccion", "Ambos") or "Ambos"),
            "n_senales_guardadas": n_senales,
            "en_curso": bool(marcos_act),
            "marcos_en_curso": marcos_act,
            "trabajo_retro": _sanear_trabajo(trabajo),
            "trabajos_retro": [t for t in (_sanear_trabajo(x) for x in trabajos_todos) if t is not None],
        }
    )
    # Listas ya limpias (solo textos) y compartidas entre llamadas: copias superficiales para no tocarlas.
    salida["instantes_iso"] = list(instantes_iso)
    salida["fechas_disponibles"] = list(fechas_desc)
    salida["horas_por_fecha"] = {f: list(h) for f, h in horas_por_fecha.items()}
    return salida


class ActualizarReplayPayload(BaseModel):
    modo_replay: bool | None = None
    replay_ts_iso: str | None = None
    replay_operaciones_ficticias: bool | None = None
    marco: str | None = None
    grabar_retro_activo: bool | None = None
    retro_fin_ts_iso: str | None = None
    retro_volver_vivo: bool | None = None
    grabar_retro_alcance: str | None = None
    grabar_retro_tickers: list[str] | None = None
    grabar_retro_sectores: list[str] | None = None
    grabar_retro_direccion: str | None = None


class IniciarRetroPayload(BaseModel):
    marco: str = "5m"
    marcos: list[str] | None = None
    desde_ts_iso: str
    hasta_ts_iso: str | None = None
    incluir_desde: bool = True
    alcance: str = "Todos los activos"
    tickers: list[str] = Field(default_factory=list)
    sectores: list[str] = Field(default_factory=list)
    direccion: str | None = None


def _validar_sectores(raw: list[str]) -> list[str]:
    from nucleo import alcance_sector

    try:
        return alcance_sector.validar(raw)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=f"Sectores: {exc}") from exc


@router.get("/replay/estado")
def obtener_estado_replay(marco: str | None = Query(default=None)) -> dict:
    """Devuelve el estado de Modo Replay, instantes disponibles y estado de grabación retrospectiva."""
    return _construir_estado_replay(marco=marco)


@router.get("/replay/retro/velas")
def obtener_velas_para_grabar(marcos: str = Query(...)) -> dict:
    """📼 Días y horas que se pueden elegir para grabar esos marcos (separados por comas)."""
    return velas_para_grabar([normalizar_marco_o_404(m) for m in marcos.split(",") if m.strip()])


def _preparar_params_retro(cfg: dict, marco_norm: str, direccion: str | None = None) -> tuple[dict, dict]:
    from api.rutas.radar import _params_de_marco

    foto = leer_con_reintento(motor_estado.leer_foto_config, por_defecto=None)
    foto_eff = foto if isinstance(foto, dict) else {}
    tiene_foto_params = isinstance(foto_eff.get("params"), dict)
    params_base = copy.deepcopy(foto_eff["params"] if tiene_foto_params else cfg)
    if not tiene_foto_params and "riesgo_pct" in params_base:
        r_ui = float(params_base.get("riesgo_pct") or 0.5)
        params_base["riesgo_pct_ui"] = r_ui
        params_base["riesgo_pct"] = r_ui / 100.0
    sel = _params_de_marco(params_base, foto_eff, marco_norm)
    if sel is not None:
        params_m, estado_ui = sel
    else:
        params_m, estado_ui = {**params_base, "marco": marco_norm}, dict(foto_eff.get("estado_ui") or {})
    params_m["grabar_direccion"] = str(direccion or cfg.get("grabar_retro_direccion", "Ambos") or "Ambos")
    params_m["modo_replay"] = True
    return params_m, estado_ui


def _ejecutar_paso_retro(
    *,
    cfg: dict,
    marco_norm: str,
    desde_iso: str,
    hasta_iso: str | None,
    incluir_desde: bool,
    forzar_fondo: bool = False,
) -> str | None:
    """Ejecuta grabación retrospectiva en línea (<=3 velas) o en segundo plano (>3 velas o al salir de Replay)."""
    from api.rutas.radar import _silenciar_avisos_streamlit
    from nucleo.market_service import MarketDataService
    from replay_engine import obtener_instantes_disponibles, recortar_datos_mtf_en_instante
    from signal_history import SignalHistoryManager

    _silenciar_avisos_streamlit()
    _, paquete = leer_paquete_datos_vivo_seguro()
    datos_raw = _unir_velas_paquete(paquete)
    if not datos_raw:
        return None
    params_m, estado_ui = _preparar_params_retro(cfg, marco_norm)
    tickers_perm = SignalHistoryManager.resolver_tickers_permitidos_grabacion(
        str(cfg.get("grabar_retro_alcance", "Todos los activos") or "Todos los activos"),
        tickers_especificos=list(cfg.get("grabar_retro_tickers") or []),
        favoritos=list(cfg.get("favoritos_ejecucion") or []),
        sectores=cfg.get("grabar_retro_sectores"),
        radar=cfg.get("tickers"),
    )
    if not cfg.get("tickers") or (tickers_perm is not None and len(tickers_perm) == 0):
        return None
    instantes = obtener_instantes_disponibles(datos_raw, marco=marco_norm, tickers=_tickers_a_grabar(params_m, tickers_perm))
    if not instantes:
        return None
    objetivo = SignalHistoryManager.seleccionar_instantes_retrospectivos(
        instantes,
        desde_ts_iso=desde_iso,
        hasta_ts_iso=hasta_iso,
        incluir_desde=incluir_desde,
    )
    if not objetivo:
        return None

    etq_dest = "el presente"
    if hasta_iso:
        ts_f = SignalHistoryManager._normalizar_ts_ny_seguro(hasta_iso)
        if ts_f is not None:
            etq_dest = (
                ts_f.strftime("%Y-%m-%d")
                if marco_norm in ("1D", "1W")
                else ts_f.strftime("%Y-%m-%d %H:%M NY")
            )

    if forzar_fondo or len(objetivo) > _MAX_VELAS_RETRO_EN_LINEA:
        if not retro_background.hay_trabajo_en_curso():
            retro_background.iniciar_trabajo(
                instantes=instantes,
                datos_mtf_raw=datos_raw,
                marco=marco_norm,
                params=params_m,
                desde_ts_iso=desde_iso,
                hasta_ts_iso=hasta_iso,
                incluir_desde=incluir_desde,
                tickers_permitidos=tickers_perm,
                estado_ui=estado_ui,
                etiqueta_destino=etq_dest,
            )
            return objetivo[-1].isoformat()
        return None

    def _eval_fn(params: dict, datos_mtf: dict):
        return MarketDataService.construir_advisor_y_tableros(
            params=params, datos_mtf=datos_mtf, estado_ui=dict(estado_ui)
        )

    res = SignalHistoryManager.ejecutar_barrido_retrospectivo(
        instantes=instantes,
        datos_mtf_raw=datos_raw,
        marco=marco_norm,
        params=params_m,
        desde_ts_iso=desde_iso,
        hasta_ts_iso=hasta_iso,
        incluir_desde=incluir_desde,
        recortador_fn=recortar_datos_mtf_en_instante,
        evaluador_fn=_eval_fn,
        tickers_permitidos=tickers_perm,
    )
    return str(res.get("ultimo_ts_iso") or objetivo[-1].isoformat())


@router.put("/replay/estado")
def actualizar_estado_replay(payload: ActualizarReplayPayload, request: Request) -> dict:
    """Actualiza Modo Replay, instante activo, grabación retrospectiva paso a paso u opciones de backtesting."""
    _exigir_origen_local(request)
    from replay_engine import buscar_indice_instante, obtener_instantes_disponibles
    from signal_history import SignalHistoryManager

    marco_eff = normalizar_marco_o_404(payload.marco) if payload.marco else None

    accion_retro: dict[str, Any] | None = None
    activar_vivo_al_salir = False

    # Validar todo lo que puede rechazar la petición ANTES de tocar el estado en memoria: un 409/422
    # no debe dejar el Replay movido a medias (instante cambiado sin guardar ni precalcular).
    if payload.grabar_retro_alcance is not None and payload.grabar_retro_alcance not in (
        "Todos los activos",
        "Favoritos",
        "Activos específicos",
        "Por sector",
    ):
        raise HTTPException(status_code=422, detail="Alcance retrospectivo no válido.")
    if payload.grabar_retro_direccion is not None and payload.grabar_retro_direccion not in ("Ambos", "Compras", "Ventas"):
        raise HTTPException(status_code=422, detail="Dirección no válida.")
    retro_sectores = None if payload.grabar_retro_sectores is None else _validar_sectores(payload.grabar_retro_sectores)
    retro_tickers_norm = None
    if payload.grabar_retro_tickers is not None:
        try:
            retro_tickers_norm = config_escritura._normalizar_tickers_opcionales(
                "grabar_retro_tickers", payload.grabar_retro_tickers
            )
        except config_escritura.ErrorCambios as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    with config_escritura._LOCK:
        cfg = config_persistencia.cargar_configuracion()
        marco_tab = marco_eff or str(cfg.get("marco", "5m") or "5m")
        with _REPLAY_LOCK:
            activo_previsto = (
                bool(payload.modo_replay) if payload.modo_replay is not None else bool(_ESTADO_REPLAY_MEM["activo"])
            )
            enciende_retro = bool(payload.grabar_retro_activo) and not bool(_ESTADO_REPLAY_MEM["grabar_retro"])
        if activo_previsto and enciende_retro and retro_background.hay_trabajo_en_curso():
            raise HTTPException(
                status_code=409,
                detail="Hay una grabación retrospectiva en segundo plano en curso.",
            )
        with _REPLAY_LOCK:
            era_activo = bool(_ESTADO_REPLAY_MEM["activo"])
            era_grabar_retro = bool(_ESTADO_REPLAY_MEM["grabar_retro"])
            if payload.modo_replay is not None:
                _ESTADO_REPLAY_MEM["activo"] = bool(payload.modo_replay)
            if payload.replay_ts_iso is not None:
                ts_limpio = str(payload.replay_ts_iso or "").strip()
                cfg["replay_ts_iso"] = ts_limpio
                _ESTADO_REPLAY_MEM["ts_iso"] = ts_limpio
            if payload.replay_operaciones_ficticias is not None:
                fict = bool(payload.replay_operaciones_ficticias)
                cfg["replay_operaciones_ficticias"] = fict
                _ESTADO_REPLAY_MEM["ficticias"] = fict
            if payload.retro_fin_ts_iso is not None:
                _ESTADO_REPLAY_MEM["retro_fin_ts"] = str(payload.retro_fin_ts_iso or "").strip()
            if payload.retro_volver_vivo is not None:
                _ESTADO_REPLAY_MEM["retro_volver_vivo"] = bool(payload.retro_volver_vivo)
            activo_ahora = bool(_ESTADO_REPLAY_MEM["activo"])
            ts_ahora = str(_ESTADO_REPLAY_MEM["ts_iso"] or cfg.get("replay_ts_iso") or "").strip()

        if payload.grabar_retro_alcance is not None:
            cfg["grabar_retro_alcance"] = payload.grabar_retro_alcance
        if retro_tickers_norm is not None:
            cfg["grabar_retro_tickers"] = retro_tickers_norm
        if retro_sectores is not None:
            cfg["grabar_retro_sectores"] = retro_sectores
        if payload.grabar_retro_direccion is not None:
            cfg["grabar_retro_direccion"] = payload.grabar_retro_direccion

        # Si se acaba de encender Replay sin instante elegido, fijar en la última vela disponible del marco.
        if activo_ahora and not ts_ahora:
            _, paquete = leer_paquete_datos_vivo_seguro()
            inst = obtener_instantes_disponibles(_unir_velas_paquete(paquete), marco=marco_tab, tickers=cfg.get("tickers"))
            if inst:
                idx = buscar_indice_instante(inst, None)
                ts_ini = inst[idx].isoformat()
                cfg["replay_ts_iso"] = ts_ini
                with _REPLAY_LOCK:
                    _ESTADO_REPLAY_MEM["ts_iso"] = ts_ini
                    ts_ahora = ts_ini

        # Gestión de la sesión paso a paso de 📼 Grabar señales retrospectivas (paridad con Streamlit).
        with _REPLAY_LOCK:
            ts_final = str(_ESTADO_REPLAY_MEM["ts_iso"] or cfg.get("replay_ts_iso") or "").strip()
            fict_mem = _ESTADO_REPLAY_MEM["ficticias"]

            if not activo_ahora:
                # Al salir de Replay con grabación retrospectiva activa: barrer en segundo plano hasta fin o presente.
                if era_activo and era_grabar_retro and _ESTADO_REPLAY_MEM["retro_max_ts"]:
                    accion_retro = {
                        "marco": str(_ESTADO_REPLAY_MEM["retro_marco"] or marco_tab),
                        "desde_iso": str(_ESTADO_REPLAY_MEM["retro_max_ts"]),
                        "hasta_iso": str(_ESTADO_REPLAY_MEM["retro_fin_ts"] or "").strip() or None,
                        "incluir_desde": False,
                        "forzar_fondo": True,
                    }
                    activar_vivo_al_salir = bool(_ESTADO_REPLAY_MEM["retro_volver_vivo"])
                _ESTADO_REPLAY_MEM["grabar_retro"] = False
                _ESTADO_REPLAY_MEM["retro_inicio_ts"] = ""
                _ESTADO_REPLAY_MEM["retro_max_ts"] = ""
                _ESTADO_REPLAY_MEM["retro_fin_ts"] = ""
                _ESTADO_REPLAY_MEM["retro_marco"] = ""
            else:
                if payload.grabar_retro_activo is not None:
                    nuevo_gr = bool(payload.grabar_retro_activo)
                    if nuevo_gr and not era_grabar_retro:
                        if retro_background.hay_trabajo_en_curso():
                            raise HTTPException(
                                status_code=409,
                                detail="Hay una grabación retrospectiva en segundo plano en curso.",
                            )
                        _ESTADO_REPLAY_MEM["grabar_retro"] = True
                        _ESTADO_REPLAY_MEM["retro_inicio_ts"] = ts_final
                        _ESTADO_REPLAY_MEM["retro_max_ts"] = ts_final
                        _ESTADO_REPLAY_MEM["retro_marco"] = marco_tab
                        if ts_final:
                            fin_cur = str(_ESTADO_REPLAY_MEM["retro_fin_ts"] or "").strip() or None
                            ts_f_obj = SignalHistoryManager._normalizar_ts_ny_seguro(fin_cur) if fin_cur else None
                            ts_a_obj = SignalHistoryManager._normalizar_ts_ny_seguro(ts_final)
                            if ts_f_obj is None or (ts_a_obj is not None and ts_a_obj <= ts_f_obj):
                                accion_retro = {
                                    "marco": marco_tab,
                                    "desde_iso": ts_final,
                                    "hasta_iso": ts_final,
                                    "incluir_desde": True,
                                    "forzar_fondo": False,
                                }
                    elif not nuevo_gr:
                        _ESTADO_REPLAY_MEM["grabar_retro"] = False
                        _ESTADO_REPLAY_MEM["retro_inicio_ts"] = ""
                        _ESTADO_REPLAY_MEM["retro_max_ts"] = ""
                        _ESTADO_REPLAY_MEM["retro_fin_ts"] = ""
                        _ESTADO_REPLAY_MEM["retro_marco"] = ""
                elif era_grabar_retro and payload.replay_ts_iso is not None and ts_final:
                    ts_act_obj = SignalHistoryManager._normalizar_ts_ny_seguro(ts_final)
                    ts_ini_obj = SignalHistoryManager._normalizar_ts_ny_seguro(_ESTADO_REPLAY_MEM["retro_inicio_ts"])
                    ts_max_obj = SignalHistoryManager._normalizar_ts_ny_seguro(_ESTADO_REPLAY_MEM["retro_max_ts"])
                    fin_cur = str(_ESTADO_REPLAY_MEM["retro_fin_ts"] or "").strip() or None
                    ts_fin_obj = SignalHistoryManager._normalizar_ts_ny_seguro(fin_cur) if fin_cur else None
                    if ts_act_obj is not None and ts_ini_obj is not None and ts_act_obj < ts_ini_obj:
                        # Retrocedió antes del inicio: no graba nada hasta volver a pasar el inicio.
                        pass
                    elif ts_act_obj is not None and ts_max_obj is not None and ts_act_obj < ts_max_obj:
                        # Rebobinar dentro del rango: actualiza max_ts a la nueva posición.
                        _ESTADO_REPLAY_MEM["retro_max_ts"] = ts_final
                    elif ts_act_obj is not None and ts_max_obj is not None and ts_act_obj > ts_max_obj:
                        ts_tope = min(ts_act_obj, ts_fin_obj) if ts_fin_obj is not None else ts_act_obj
                        if ts_tope > ts_max_obj:
                            accion_retro = {
                                "marco": str(_ESTADO_REPLAY_MEM["retro_marco"] or marco_tab),
                                "desde_iso": str(_ESTADO_REPLAY_MEM["retro_max_ts"]),
                                "hasta_iso": ts_tope.isoformat(),
                                "incluir_desde": False,
                                "forzar_fondo": False,
                            }

        if activar_vivo_al_salir:
            cfg["grabar_senales"] = True
        config_persistencia.guardar_configuracion(cfg)
        if activar_vivo_al_salir:
            foto_act = motor_estado.leer_foto_config()
            if isinstance(foto_act, dict) and isinstance(foto_act.get("params"), dict):
                foto_act = copy.deepcopy(foto_act)
                foto_act["params"]["grabar_senales"] = True
                foto_act["claves_suprimidas"] = set()
                foto_act["tickers_permitidos_vivo"] = config_escritura._tickers_permitidos_vivo(foto_act["params"])
                motor_estado.guardar_foto_config(foto_act)
        motor_estado.marcar_config_externa("api")
        fict_final = bool(cfg.get("replay_operaciones_ficticias", False)) if fict_mem is None else bool(fict_mem)

    if accion_retro is not None:
        ult = _ejecutar_paso_retro(
            cfg=cfg,
            marco_norm=accion_retro["marco"],
            desde_iso=accion_retro["desde_iso"],
            hasta_iso=accion_retro["hasta_iso"],
            incluir_desde=accion_retro["incluir_desde"],
            forzar_fondo=accion_retro["forzar_fondo"],
        )
        if ult and activo_ahora:
            with _REPLAY_LOCK:
                if _ESTADO_REPLAY_MEM["grabar_retro"]:
                    _ESTADO_REPLAY_MEM["retro_max_ts"] = ult

    # Como Streamlit: mientras miras esta vela se preparan las vecinas para que ⏭️/→ sea inmediato.
    if activo_ahora and ts_final:
        from api import replay_paralelo

        replay_paralelo.preparar()
        _, paquete = leer_paquete_datos_vivo_seguro()
        marco_tab_pre = str(cfg.get("marco", "5m") or "5m")
        replay_precalculo.programar(
            _unir_velas_paquete(paquete),
            cfg.get("tickers"),
            marco_tab_pre,
            marco_eff or marco_tab_pre,
            ts_final,
            fict_final,
        )
    elif not activo_ahora:
        replay_precalculo.reiniciar()

    return _construir_estado_replay(marco=marco_eff)


def _tickers_a_grabar(params: dict, permitidos) -> list[str]:
    """Los del Radar que se graban: sin criptos ni divisas entre ellos, solo cuentan las horas de la bolsa."""
    return [t for t in params.get("tickers") or [] if permitidos is None or t in permitidos]


@router.post("/replay/retro/iniciar")
def iniciar_grabacion_retro(payload: IniciarRetroPayload, request: Request) -> dict:
    """Inicia una o varias grabaciones retrospectivas en simultáneo (una por marco temporal elegido)."""
    _exigir_origen_local(request)
    from api.rutas.radar import _silenciar_avisos_streamlit
    from replay_engine import obtener_instantes_disponibles
    from signal_history import SignalHistoryManager

    _silenciar_avisos_streamlit()
    if payload.marcos is not None:
        ped_raw = [normalizar_marco_o_404(m) for m in payload.marcos if str(m or "").strip()]
        marcos_ped = [m for m in config_escritura.MARCOS if m in set(ped_raw)]
        if not marcos_ped:
            raise HTTPException(status_code=422, detail="Elige al menos un marco temporal para grabar.")
    else:
        marcos_ped = [normalizar_marco_o_404(payload.marco)]

    sectores = _validar_sectores(payload.sectores)
    if payload.alcance not in ("Todos los activos", "Favoritos", "Activos específicos", "Por sector"):
        raise HTTPException(status_code=422, detail="Alcance no válido.")
    if payload.direccion is not None and payload.direccion not in ("Ambos", "Compras", "Ventas"):
        raise HTTPException(status_code=422, detail="Dirección no válida.")

    _, paquete = leer_paquete_datos_vivo_seguro()
    datos_raw = _unir_velas_paquete(paquete)
    if not datos_raw:
        raise HTTPException(status_code=422, detail="No hay velas publicadas todavía para ejecutar la grabación.")

    cfg = leer_con_reintento(config_persistencia.cargar_configuracion, por_defecto={}) or {}
    # Persistir alcance, tickers y dirección elegidos para la grabación retrospectiva (paridad Streamlit).
    with config_escritura._LOCK:
        cfg_g = config_persistencia.cargar_configuracion()
        cfg_g["grabar_retro_alcance"] = payload.alcance
        cfg_g["grabar_retro_tickers"] = config_escritura._normalizar_tickers_opcionales(
            "grabar_retro_tickers", payload.tickers
        )
        if payload.alcance == "Por sector":
            cfg_g["grabar_retro_sectores"] = sectores
        if payload.direccion is not None:
            cfg_g["grabar_retro_direccion"] = payload.direccion
        config_persistencia.guardar_configuracion(cfg_g)
        cfg = cfg_g

    favoritos = list(cfg.get("favoritos_ejecucion") or [])
    tickers_perm = SignalHistoryManager.resolver_tickers_permitidos_grabacion(
        payload.alcance,
        tickers_especificos=payload.tickers,
        favoritos=favoritos,
        sectores=sectores,
        radar=cfg.get("tickers"),
    )
    if not cfg.get("tickers"):
        raise HTTPException(status_code=422, detail="Tu Radar no tiene activos: agrega al menos uno para grabar.")
    if tickers_perm is not None and len(tickers_perm) == 0:
        raise HTTPException(
            status_code=422,
            detail=(
                "No hay activos seleccionados para grabar (elige al menos uno, un sector con activos o agrega favoritos al Radar)."
            ),
        )

    desde_iso = str(payload.desde_ts_iso or "").strip()
    hasta_iso = str(payload.hasta_ts_iso or "").strip() or None
    ya_activos = retro_background.marcos_en_curso()

    # Preparar y validar cada marco solicitado antes de lanzar.
    preparados: list[dict[str, Any]] = []
    omitidos_en_curso: list[str] = []
    errores_marco: list[str] = []
    for m in marcos_ped:
        if m in ya_activos:
            omitidos_en_curso.append(m)
            continue
        params_m, estado_ui = _preparar_params_retro(cfg, m, direccion=payload.direccion)
        instantes = obtener_instantes_disponibles(datos_raw, marco=m, tickers=_tickers_a_grabar(params_m, tickers_perm))
        if not instantes:
            errores_marco.append(f"{m}: sin velas suficientes")
            continue
        # En 1D/1W las velas se fechan a 00:00 NY: usar la fecha completa para no excluir el día de inicio/fin.
        desde_m = desde_iso[:10] if (m in ("1D", "1W") and len(desde_iso) >= 10) else desde_iso
        hasta_m = (
            f"{hasta_iso[:10]}T23:59:59"
            if (hasta_iso and m in ("1D", "1W") and len(hasta_iso) >= 10)
            else hasta_iso
        )
        objetivo = SignalHistoryManager.seleccionar_instantes_retrospectivos(
            instantes,
            desde_ts_iso=desde_m,
            hasta_ts_iso=hasta_m,
            incluir_desde=bool(payload.incluir_desde),
        )
        if not objetivo:
            errores_marco.append(f"{m}: sin velas en el rango seleccionado")
            continue
        etq_dest = "el presente"
        if hasta_iso:
            ts_f = SignalHistoryManager._normalizar_ts_ny_seguro(hasta_iso)
            if ts_f is not None:
                etq_dest = (
                    ts_f.strftime("%Y-%m-%d")
                    if m in ("1D", "1W")
                    else ts_f.strftime("%Y-%m-%d %H:%M NY")
                )
        preparados.append(
            {
                "marco": m,
                "instantes": instantes,
                "params": params_m,
                "estado_ui": estado_ui,
                "desde_iso": desde_m,
                "hasta_iso": hasta_m,
                "etiqueta_destino": etq_dest,
                "velas": len(objetivo),
            }
        )

    if not preparados:
        if omitidos_en_curso and not errores_marco:
            raise HTTPException(
                status_code=409,
                detail=f"Ya hay una grabación retrospectiva en curso para {', '.join(omitidos_en_curso)}.",
            )
        raise HTTPException(
            status_code=422,
            detail="; ".join(errores_marco) or "El rango seleccionado no contiene velas disponibles.",
        )

    iniciados: list[str] = []
    velas_por_marco: dict[str, int] = {}
    for item in preparados:
        ok = retro_background.iniciar_trabajo(
            instantes=item["instantes"],
            datos_mtf_raw=datos_raw,
            marco=item["marco"],
            params=item["params"],
            desde_ts_iso=item["desde_iso"],
            hasta_ts_iso=item["hasta_iso"],
            incluir_desde=bool(payload.incluir_desde),
            tickers_permitidos=tickers_perm,
            estado_ui=item["estado_ui"],
            etiqueta_destino=item["etiqueta_destino"],
            permitir_multiples=True,
        )
        if ok:
            iniciados.append(item["marco"])
            velas_por_marco[item["marco"]] = int(item["velas"])

    if not iniciados:
        raise HTTPException(status_code=409, detail="No se pudo iniciar: esos marcos ya tienen una grabación en curso.")

    trabajos_act = [t for t in (_sanear_trabajo(x) for x in retro_background.listar_trabajos()) if t is not None]
    return sanear_json(
        {
            "ok": True,
            "iniciado": True,
            "marcos": iniciados,
            "velas_estimadas": sum(velas_por_marco.values()),
            "velas_por_marco": velas_por_marco,
            "etiqueta_destino": preparados[0]["etiqueta_destino"],
            "omitidos_en_curso": omitidos_en_curso,
            "trabajo_retro": trabajos_act[0] if trabajos_act else None,
            "trabajos_retro": trabajos_act,
        }
    )


@router.post("/replay/retro/cancelar")
def cancelar_grabacion_retro(
    request: Request,
    id_trabajo: str | None = Query(default=None, description="ID del trabajo a cancelar (vacío = cancelar todos)."),
) -> dict:
    """Cancela una grabación retrospectiva concreta o todas las que estén en curso."""
    _exigir_origen_local(request, requiere_json=False)
    retro_background.cancelar_trabajo(id_trabajo=id_trabajo)
    trabajos_act = [t for t in (_sanear_trabajo(x) for x in retro_background.listar_trabajos()) if t is not None]
    return {
        "ok": True,
        "en_curso": retro_background.hay_trabajo_en_curso(),
        "trabajo_retro": trabajos_act[0] if trabajos_act else None,
        "trabajos_retro": trabajos_act,
    }


@router.post("/replay/retro/descartar-resultado")
def descartar_resultado_retro(
    request: Request,
    id_trabajo: str | None = Query(default=None, description="ID del resultado terminado a descartar."),
) -> dict:
    """Consume y retira el resultado terminado (completado/cancelado/error) de una grabación."""
    _exigir_origen_local(request, requiere_json=False)
    res = retro_background.tomar_resultado_terminado(id_trabajo=id_trabajo)
    return {"ok": True, "consumido": res is not None}
