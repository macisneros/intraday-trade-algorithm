"""Endpoints `/api/presets`: listar, guardar, aplicar y eliminar Chunckies (sin secretos)."""
from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from api.esquemas import PresetItem, PresetsResponse
from api.lectura_segura import leer_con_reintento
from api.rutas.ajustes import _exigir_origen_local
from api.seguridad import sanear_respuesta
from nucleo import ajustes_presets, config_persistencia
from nucleo.presets_manager import PresetManager, SECCIONES_PRESET
from positions_manager import normalizar_condiciones_cierre

router = APIRouter(prefix="/api", tags=["presets"])


class GuardarPresetBody(BaseModel):
    nombre: str = Field(..., min_length=1, max_length=120)
    secciones: list[str] = Field(..., min_length=1)
    marco: str | None = None
    valores_vivos: dict | None = None
    actualizar: bool = False


class AplicarPresetsBody(BaseModel):
    nombres: list[str] = Field(..., min_length=1)
    marco: str | None = None
    activar_secciones: bool = True


@router.get("/presets", response_model=PresetsResponse)
def listar_presets() -> PresetsResponse:
    """Devuelve los presets parciales guardados, excluyendo cualquier secreto como `ntfy_tema`."""
    catalogo = leer_con_reintento(PresetManager.cargar_presets, por_defecto={})
    if not isinstance(catalogo, dict):
        catalogo = {}

    items: list[PresetItem] = []
    for nombre, info in catalogo.items():
        if not isinstance(info, dict):
            continue
        datos_raw = info.get("datos") if isinstance(info.get("datos"), dict) else {}
        tenia_tema = bool(str(datos_raw.get("ntfy_tema") or "").strip())
        items.append(
            PresetItem(
                nombre=str(nombre),
                secciones=[str(s) for s in (info.get("secciones") or [])],
                actualizado_en=str(info.get("actualizado_en", "") or ""),
                ntfy_tema_incluido_y_omitido=tenia_tema,
                datos=sanear_respuesta(datos_raw),
            )
        )

    secciones = {sec_id: str(meta.get("etiqueta", sec_id)) for sec_id, meta in SECCIONES_PRESET.items()}
    info_deshacer = ajustes_presets.hay_deshacer_disponible()
    cfg_act = leer_con_reintento(config_persistencia.cargar_configuracion, por_defecto={})
    cond_act = normalizar_condiciones_cierre(
        cfg_act.get("condiciones_cierre_default") if isinstance(cfg_act, dict) else None
    )
    cond_act["marco_eval"] = ""
    return PresetsResponse(
        total=len(items),
        secciones_disponibles=secciones,
        presets=items,
        puede_deshacer=bool(info_deshacer.get("disponible", False)),
        deshacer_etiqueta=str(info_deshacer.get("etiqueta", "") or ""),
        condiciones_cierre_actual=sanear_respuesta(cond_act),
    )


@router.post("/presets")
def guardar_preset(cuerpo: GuardarPresetBody, request: Request) -> dict:
    """Guarda o actualiza un Chunckie a partir de la configuración guardada actual."""
    _exigir_origen_local(request)
    try:
        return ajustes_presets.guardar_preset_desde_config(
            nombre=cuerpo.nombre,
            secciones=cuerpo.secciones,
            marco=cuerpo.marco,
            valores_vivos=cuerpo.valores_vivos,
            actualizar=cuerpo.actualizar,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.post("/presets/aplicar")
def aplicar_presets(cuerpo: AplicarPresetsBody, request: Request) -> dict:
    """Compone y aplica uno o varios Chunckies a la configuración y avisa al motor."""
    _exigir_origen_local(request)
    from api.rutas.radar import con_cambio_veredictos

    try:
        return con_cambio_veredictos(
            lambda: ajustes_presets.aplicar_presets_a_config(
                nombres=cuerpo.nombres,
                marco=cuerpo.marco,
                activar_secciones=cuerpo.activar_secciones,
            )
        )
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc).strip("'")) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.delete("/presets/{nombre}")
def eliminar_preset(nombre: str, request: Request) -> dict:
    """Elimina un Chunckie guardado por nombre."""
    _exigir_origen_local(request, requiere_json=False)
    try:
        return ajustes_presets.eliminar_preset_por_nombre(nombre)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc).strip("'")) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.post("/presets/deshacer")
def deshacer_preset(request: Request) -> dict:
    """Revierte la configuración al estado previo al último Chunckie aplicado."""
    _exigir_origen_local(request, requiere_json=False)
    from api.rutas.radar import con_cambio_veredictos

    try:
        return con_cambio_veredictos(ajustes_presets.deshacer_ultimo_preset)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
