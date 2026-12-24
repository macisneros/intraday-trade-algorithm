"""Endpoints `GET /api/config` y `GET /api/config/marcos/{marco}` (solo lectura, sin secretos)."""
from __future__ import annotations

from fastapi import APIRouter

from api.esquemas import ConfigMarcoResponse, ConfigResponse
from api.lectura_segura import MARCOS_VALIDOS, leer_con_reintento, normalizar_marco_o_404
from api.seguridad import sanear_respuesta
from nucleo import config_persistencia, config_por_marco, config_schema

router = APIRouter(prefix="/api", tags=["configuracion"])


def _cargar_config_segura() -> dict:
    cfg = leer_con_reintento(config_persistencia.cargar_configuracion, por_defecto=None)
    if isinstance(cfg, dict) and cfg:
        return cfg
    return config_schema._valores_por_defecto()


@router.get("/config", response_model=ConfigResponse)
def obtener_configuracion() -> ConfigResponse:
    """Devuelve la configuración vigente sin ningún secreto (`ntfy_tema` excluido)."""
    cfg = _cargar_config_segura()
    tema_configurado = bool(str(cfg.get("ntfy_tema") or "").strip())
    marco_activo = str(cfg.get("marco", "5m") or "5m")
    cfg_limpia = sanear_respuesta(cfg)
    from api.rutas.replay import leer_estado_replay_memoria
    from nucleo import capital_cuenta
    from positions_manager import PositionManager

    posiciones = leer_con_reintento(PositionManager.cargar_posiciones, por_defecto=[]) or []
    try:
        en_replay, _, ficticias = leer_estado_replay_memoria(cfg)
        cap = PositionManager.calcular_capital_disponible(
            posiciones, capital_cuenta=float(cfg.get("capital", 0) or 0), solo_ficticias=bool(en_replay and ficticias)
        )
        cerradas = [p for p in posiciones if str(p.get("estado", "")).upper() == "CERRADA"]
        sumado_hoy = PositionManager.sumado_al_capital_hoy(capital_cuenta.con_borradas_hoy(cerradas))
    except Exception:
        cap, sumado_hoy = {"capital_invertido": 0.0, "n_abiertas": 0}, 0.0
    return ConfigResponse(
        marco_activo=marco_activo,
        marcos_validos=list(MARCOS_VALIDOS),
        ntfy_tema_configurado=tema_configurado,
        config=cfg_limpia,
        capital_invertido=float(cap.get("capital_invertido", 0.0) or 0.0),
        n_abiertas=int(cap.get("n_abiertas", 0) or 0),
        capital_sumado_hoy=sumado_hoy,
    )


@router.get("/config/marcos/{marco}", response_model=ConfigMarcoResponse)
def obtener_configuracion_marco(marco: str) -> ConfigMarcoResponse:
    """Devuelve los ajustes de evaluación, stop y notificaciones propios de un marco temporal."""
    marco_norm = normalizar_marco_o_404(marco)
    cfg = _cargar_config_segura()
    marco_activo = str(cfg.get("marco", "5m") or "5m")
    es_activo = marco_norm == marco_activo

    por_marco = config_por_marco.normalizar(cfg.get(config_por_marco.CLAVE_CFG))
    eval_por_marco = config_por_marco.normalizar_eval(cfg.get(config_por_marco.CLAVE_EVAL))
    ntfy_por_marco = config_por_marco.normalizar_ntfy(cfg.get(config_por_marco.CLAVE_NTFY))

    if es_activo:
        evaluacion = {
            k: v for k, v in cfg.items() if config_por_marco.es_clave_eval(k)
        }
        notificaciones = {
            k: cfg.get(k) for k in config_por_marco.CLAVES_NTFY_MARCO if k in cfg
        }
        estado_ui = dict((eval_por_marco.get(marco_norm) or {}).get("estado_ui") or {})
        tiene_guardados = True
    else:
        ent_eval = eval_por_marco.get(marco_norm) or {}
        ent_cfg = por_marco.get(marco_norm) or {}
        evaluacion = {**ent_cfg, **(ent_eval.get("params") or {})}
        notificaciones = dict(ntfy_por_marco.get(marco_norm) or {})
        estado_ui = dict(ent_eval.get("estado_ui") or {})
        tiene_guardados = bool(evaluacion or notificaciones or estado_ui)

    return ConfigMarcoResponse(
        marco=marco_norm,
        es_marco_activo=es_activo,
        tiene_ajustes_guardados=tiene_guardados,
        evaluacion=sanear_respuesta(evaluacion),
        notificaciones=sanear_respuesta(notificaciones),
        estado_ui=sanear_respuesta(estado_ui),
    )
