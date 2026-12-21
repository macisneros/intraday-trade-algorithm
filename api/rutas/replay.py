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
_ESTADO_REPLAY_MEM: dict[str, Any] = {"activo": False, "ts_iso": "", "ficticias": None}


def reiniciar_estado_replay_memoria() -> None:
    """Restablece el estado de Replay en memoria (útil para aislar pruebas)."""
    with _REPLAY_LOCK:
        _ESTADO_REPLAY_MEM["activo"] = False
        _ESTADO_REPLAY_MEM["ts_iso"] = ""
        _ESTADO_REPLAY_MEM["ficticias"] = None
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
    datos_cut = replay_precalculo.recorte(datos_mtf_raw, ts_eff, marco_str)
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


def _construir_estado_replay(marco: str | None = None) -> dict[str, Any]:
    from replay_engine import buscar_indice_instante, obtener_instantes_disponibles
    from signal_history import SignalHistoryManager

    cfg = leer_con_reintento(config_persistencia.cargar_configuracion, por_defecto={}) or {}
    marco_eff = normalizar_marco_o_404(marco) if marco else str(cfg.get("marco", "5m") or "5m")
    if marco_eff not in config_escritura.MARCOS:
        marco_eff = "5m"

    _, paquete = leer_paquete_datos_vivo_seguro()
    datos_raw = _unir_velas_paquete(paquete)
    instantes = obtener_instantes_disponibles(datos_raw, marco=marco_eff, tickers=cfg.get("tickers"))
    es_intradia = marco_eff in ("5m", "15m", "1h", "4h")

    instantes_iso = [ts.isoformat() for ts in instantes]
    modo_replay_act, ts_guardado, fict_act = leer_estado_replay_memoria(cfg)
    idx_actual = buscar_indice_instante(instantes, ts_guardado or None) if instantes else 0
    ts_actual = instantes[idx_actual] if instantes else None
    replay_ts_iso = ts_actual.isoformat() if ts_actual is not None else ts_guardado

    fechas_desc = list(dict.fromkeys(ts.strftime("%Y-%m-%d") for ts in reversed(instantes)))
    horas_por_fecha: dict[str, list[str]] = {}
    if es_intradia:
        for ts in instantes:
            f = ts.strftime("%Y-%m-%d")
            h = ts.strftime("%H:%M")
            lista = horas_por_fecha.setdefault(f, [])
            if h not in lista:
                lista.append(h)

    salto_n, etq_salto = PASOS_SALTO.get(marco_eff, (6, "+6"))
    trabajo = retro_background.estado_trabajo()
    try:
        n_senales = int(SignalHistoryManager.contar_senales())
    except Exception:
        n_senales = 0

    return sanear_json(
        {
            "marco": marco_eff,
            "es_intradia": es_intradia,
            "modo_replay": modo_replay_act,
            "replay_ts_iso": replay_ts_iso,
            "replay_operaciones_ficticias": fict_act,
            "fecha_actual": ts_actual.strftime("%Y-%m-%d") if ts_actual is not None else "",
            "hora_actual": ts_actual.strftime("%H:%M") if (ts_actual is not None and es_intradia) else "",
            "indice_actual": idx_actual,
            "total_instantes": len(instantes),
            "instantes_iso": instantes_iso,
            "fechas_disponibles": fechas_desc,
            "horas_por_fecha": horas_por_fecha,
            "salto_velas": salto_n,
            "etiqueta_salto": etq_salto,
            "grabar_retro_alcance": str(cfg.get("grabar_retro_alcance", "Todos los activos") or "Todos los activos"),
            "grabar_retro_tickers": list(cfg.get("grabar_retro_tickers") or []),
            "grabar_direccion": str(cfg.get("grabar_direccion", "Ambos") or "Ambos"),
            "n_senales_guardadas": n_senales,
            "en_curso": retro_background.hay_trabajo_en_curso(),
            "trabajo_retro": _sanear_trabajo(trabajo),
        }
    )


class ActualizarReplayPayload(BaseModel):
    modo_replay: bool | None = None
    replay_ts_iso: str | None = None
    replay_operaciones_ficticias: bool | None = None
    marco: str | None = None
    grabar_retro_alcance: str | None = None
    grabar_retro_tickers: list[str] | None = None


class IniciarRetroPayload(BaseModel):
    marco: str = "5m"
    desde_ts_iso: str
    hasta_ts_iso: str | None = None
    incluir_desde: bool = True
    alcance: str = "Todos los activos"
    tickers: list[str] = Field(default_factory=list)
    direccion: str | None = None


@router.get("/replay/estado")
def obtener_estado_replay(marco: str | None = Query(default=None)) -> dict:
    """Devuelve el estado de Modo Replay, instantes disponibles y estado de grabación retrospectiva."""
    return _construir_estado_replay(marco=marco)


@router.put("/replay/estado")
def actualizar_estado_replay(payload: ActualizarReplayPayload, request: Request) -> dict:
    """Actualiza Modo Replay, instante activo u opciones de backtesting ficticio en `user_config.csv`."""
    _exigir_origen_local(request)
    from replay_engine import buscar_indice_instante, obtener_instantes_disponibles

    marco_eff = normalizar_marco_o_404(payload.marco) if payload.marco else None

    with config_escritura._LOCK:
        cfg = config_persistencia.cargar_configuracion()
        with _REPLAY_LOCK:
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
            activo_ahora = bool(_ESTADO_REPLAY_MEM["activo"])
            ts_ahora = str(_ESTADO_REPLAY_MEM["ts_iso"] or cfg.get("replay_ts_iso") or "").strip()

        if payload.grabar_retro_alcance is not None:
            if payload.grabar_retro_alcance not in ("Todos los activos", "Favoritos", "Activos específicos"):
                raise HTTPException(status_code=422, detail="Alcance retrospectivo no válido.")
            cfg["grabar_retro_alcance"] = payload.grabar_retro_alcance
        if payload.grabar_retro_tickers is not None:
            try:
                cfg["grabar_retro_tickers"] = config_escritura._normalizar_tickers_opcionales(
                    "grabar_retro_tickers", payload.grabar_retro_tickers
                )
            except config_escritura.ErrorCambios as exc:
                raise HTTPException(status_code=422, detail=str(exc)) from exc

        # Si se acaba de encender Replay sin instante elegido, fijar en la última vela disponible del marco.
        if activo_ahora and not ts_ahora:
            m_ref = marco_eff or str(cfg.get("marco", "5m") or "5m")
            _, paquete = leer_paquete_datos_vivo_seguro()
            inst = obtener_instantes_disponibles(_unir_velas_paquete(paquete), marco=m_ref, tickers=cfg.get("tickers"))
            if inst:
                idx = buscar_indice_instante(inst, None)
                ts_ini = inst[idx].isoformat()
                cfg["replay_ts_iso"] = ts_ini
                with _REPLAY_LOCK:
                    _ESTADO_REPLAY_MEM["ts_iso"] = ts_ini

        config_persistencia.guardar_configuracion(cfg)
        motor_estado.marcar_config_externa("api")
        with _REPLAY_LOCK:
            ts_final = str(_ESTADO_REPLAY_MEM["ts_iso"] or cfg.get("replay_ts_iso") or "").strip()
            fict_mem = _ESTADO_REPLAY_MEM["ficticias"]
        fict_final = bool(cfg.get("replay_operaciones_ficticias", False)) if fict_mem is None else bool(fict_mem)

    # Como Streamlit: mientras miras esta vela se preparan las vecinas para que ⏭️/→ sea inmediato.
    if activo_ahora and ts_final:
        _, paquete = leer_paquete_datos_vivo_seguro()
        marco_tab = str(cfg.get("marco", "5m") or "5m")
        replay_precalculo.programar(
            _unir_velas_paquete(paquete),
            cfg.get("tickers"),
            marco_tab,
            marco_eff or marco_tab,
            ts_final,
            fict_final,
        )
    elif not activo_ahora:
        replay_precalculo.reiniciar()

    return _construir_estado_replay(marco=marco_eff)


@router.post("/replay/retro/iniciar")
def iniciar_grabacion_retro(payload: IniciarRetroPayload, request: Request) -> dict:
    """Inicia una grabación retrospectiva de señales sobre un rango de velas (en motor o hilo local)."""
    _exigir_origen_local(request)
    from api.rutas.radar import _params_de_marco, _silenciar_avisos_streamlit
    from replay_engine import obtener_instantes_disponibles
    from signal_history import SignalHistoryManager

    _silenciar_avisos_streamlit()
    marco_norm = normalizar_marco_o_404(payload.marco)

    if retro_background.hay_trabajo_en_curso():
        raise HTTPException(
            status_code=409,
            detail="Ya hay una grabación retrospectiva en curso. Espera a que termine o cancélala primero.",
        )

    if payload.alcance not in ("Todos los activos", "Favoritos", "Activos específicos"):
        raise HTTPException(status_code=422, detail="Alcance no válido.")
    if payload.direccion is not None and payload.direccion not in ("Ambos", "Compras", "Ventas"):
        raise HTTPException(status_code=422, detail="Dirección no válida.")

    _, paquete = leer_paquete_datos_vivo_seguro()
    datos_raw = _unir_velas_paquete(paquete)
    if not datos_raw:
        raise HTTPException(status_code=422, detail="No hay velas publicadas todavía para ejecutar la grabación.")

    cfg = leer_con_reintento(config_persistencia.cargar_configuracion, por_defecto={}) or {}
    foto = leer_con_reintento(motor_estado.leer_foto_config, por_defecto=None)
    foto_eff = foto if isinstance(foto, dict) else {}
    params_base = copy.deepcopy(foto_eff.get("params") if isinstance(foto_eff.get("params"), dict) else cfg)
    if "riesgo_pct" in params_base and float(params_base.get("riesgo_pct") or 0) > 0.5:
        params_base["riesgo_pct"] = float(params_base["riesgo_pct"]) / 100.0

    sel = _params_de_marco(params_base, foto_eff, marco_norm)
    if sel is not None:
        params_m, estado_ui = sel
    else:
        params_m, estado_ui = {**params_base, "marco": marco_norm}, dict(foto_eff.get("estado_ui") or {})

    if payload.direccion is not None:
        params_m["grabar_direccion"] = payload.direccion
    else:
        params_m["grabar_direccion"] = str(cfg.get("grabar_direccion", "Ambos") or "Ambos")
    params_m["modo_replay"] = True

    instantes = obtener_instantes_disponibles(datos_raw, marco=marco_norm, tickers=params_m.get("tickers"))
    if not instantes:
        raise HTTPException(status_code=422, detail=f"No hay suficientes velas en {marco_norm} para grabar.")

    desde_iso = str(payload.desde_ts_iso or "").strip()
    hasta_iso = str(payload.hasta_ts_iso or "").strip() or None
    objetivo = SignalHistoryManager.seleccionar_instantes_retrospectivos(
        instantes,
        desde_ts_iso=desde_iso,
        hasta_ts_iso=hasta_iso,
        incluir_desde=bool(payload.incluir_desde),
    )
    if not objetivo:
        raise HTTPException(
            status_code=422,
            detail="El rango seleccionado no contiene ninguna vela disponible para evaluar.",
        )

    favoritos = list(cfg.get("favoritos_ejecucion") or [])
    tickers_perm = SignalHistoryManager.resolver_tickers_permitidos_grabacion(
        payload.alcance,
        tickers_especificos=payload.tickers,
        favoritos=favoritos,
    )
    if tickers_perm is not None and len(tickers_perm) == 0:
        raise HTTPException(
            status_code=422,
            detail=(
                "No hay activos seleccionados para grabar (elige al menos uno o agrega favoritos al Radar)."
            ),
        )

    etq_dest = "el presente"
    if hasta_iso:
        ts_f = SignalHistoryManager._normalizar_ts_ny_seguro(hasta_iso)
        if ts_f is not None:
            etq_dest = (
                ts_f.strftime("%Y-%m-%d")
                if marco_norm in ("1D", "1W")
                else ts_f.strftime("%Y-%m-%d %H:%M NY")
            )

    iniciado = retro_background.iniciar_trabajo(
        instantes=instantes,
        datos_mtf_raw=datos_raw,
        marco=marco_norm,
        params=params_m,
        desde_ts_iso=desde_iso,
        hasta_ts_iso=hasta_iso,
        incluir_desde=bool(payload.incluir_desde),
        tickers_permitidos=tickers_perm,
        estado_ui=estado_ui,
        etiqueta_destino=etq_dest,
    )
    if not iniciado:
        raise HTTPException(status_code=409, detail="No se pudo iniciar: ya existe una grabación en curso.")

    return sanear_json(
        {
            "ok": True,
            "iniciado": True,
            "velas_estimadas": len(objetivo),
            "etiqueta_destino": etq_dest,
            "trabajo_retro": _sanear_trabajo(retro_background.estado_trabajo()),
        }
    )


@router.post("/replay/retro/cancelar")
def cancelar_grabacion_retro(request: Request) -> dict:
    """Cancela la grabación retrospectiva en curso (en el motor o en hilo local)."""
    _exigir_origen_local(request, requiere_json=False)
    retro_background.cancelar_trabajo()
    return {
        "ok": True,
        "en_curso": retro_background.hay_trabajo_en_curso(),
        "trabajo_retro": _sanear_trabajo(retro_background.estado_trabajo()),
    }


@router.post("/replay/retro/descartar-resultado")
def descartar_resultado_retro(request: Request) -> dict:
    """Consume y retira el resultado terminado (completado/cancelado/error) de la última grabación."""
    _exigir_origen_local(request, requiere_json=False)
    res = retro_background.tomar_resultado_terminado()
    return {"ok": True, "consumido": res is not None}
