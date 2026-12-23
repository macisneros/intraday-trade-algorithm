"""📦 Endpoints `/api/datos`: exportar la información de la app a un CSV e importarla en otra instancia."""
from __future__ import annotations

from datetime import datetime
from typing import Literal

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import Response
from pydantic import BaseModel, Field

from api.lectura_segura import leer_paquete_datos_vivo_seguro
from api.rutas.ajustes import _exigir_origen_local, _lanzar_recarga_velas_si_motor_detenido
from nucleo import ajustes_alertas, exportar_importar
from positions_manager import TZ_NY

router = APIRouter(prefix="/api/datos", tags=["datos"])


class ArchivoBody(BaseModel):
    contenido: str = Field(..., min_length=1)


class ImportarBody(ArchivoBody):
    secciones: list[str] = Field(..., min_length=1)
    modo_activos: Literal["anadir", "reemplazar"] = "anadir"


@router.get("/partes")
def partes() -> dict:
    """Qué se puede exportar: cuánto hay de cada cosa y cuánto ocuparía en el archivo."""
    return {"secciones": exportar_importar.partes_exportables()}


@router.get("/exportar")
def exportar(secciones: list[str] | None = Query(default=None)) -> Response:
    """CSV con las partes elegidas de la información de la app, o con todas (nunca el tema de ntfy)."""
    try:
        contenido = exportar_importar.exportar(secciones)
    except exportar_importar.ErrorImportacion as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    nombre = f"warren_{datetime.now(TZ_NY):%Y-%m-%d}.csv"
    return Response(
        # Con BOM para que Excel muestre bien los acentos.
        content=contenido.encode("utf-8-sig"),
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="{nombre}"', "Cache-Control": "no-store"},
    )


@router.post("/analizar")
def analizar(cuerpo: ArchivoBody, request: Request) -> dict:
    """Qué trae el archivo y qué cambiaría aquí, sin tocar nada."""
    _exigir_origen_local(request)
    try:
        return {**exportar_importar.analizar(cuerpo.contenido), "puede_deshacer": exportar_importar.hay_deshacer()}
    except exportar_importar.ErrorImportacion as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


def _con_cambios(accion) -> dict:
    from api.rutas.radar import con_cambio_veredictos

    try:
        r = con_cambio_veredictos(accion)
    except exportar_importar.ErrorImportacion as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    r["recargando_velas"] = bool(_lanzar_recarga_velas_si_motor_detenido(r["claves"]))
    return r


@router.post("/importar")
def importar(cuerpo: ImportarBody, request: Request) -> dict:
    """Trae del archivo solo las partes elegidas."""
    _exigir_origen_local(request)
    _, paquete = leer_paquete_datos_vivo_seguro()
    return _con_cambios(
        lambda: exportar_importar.importar(
            cuerpo.contenido,
            cuerpo.secciones,
            lambda t: ajustes_alertas.obtener_ultimo_precio(paquete, t),
            cuerpo.modo_activos,
        )
    )


@router.post("/deshacer")
def deshacer(request: Request) -> dict:
    """Quita lo que trajo la última importación."""
    _exigir_origen_local(request, requiere_json=False)
    return _con_cambios(exportar_importar.deshacer)
