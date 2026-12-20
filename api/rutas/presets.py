"""Endpoint `GET /api/presets`: catálogo de Chunckies en solo lectura (sin secretos)."""
from __future__ import annotations

from fastapi import APIRouter

from api.esquemas import PresetItem, PresetsResponse
from api.lectura_segura import leer_con_reintento
from api.seguridad import sanear_respuesta
from nucleo.presets_manager import PresetManager, SECCIONES_PRESET

router = APIRouter(prefix="/api", tags=["presets"])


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
    return PresetsResponse(
        total=len(items),
        secciones_disponibles=secciones,
        presets=items,
    )
