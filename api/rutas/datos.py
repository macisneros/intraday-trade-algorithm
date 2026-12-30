"""📦 Endpoints `/api/datos`: exportar la información de la app a un CSV e importarla en otra instancia."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
import re
from typing import Literal
from urllib.parse import quote

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import Response
from pydantic import BaseModel, Field

from api.lectura_segura import leer_paquete_datos_vivo_seguro
from api.rutas.ajustes import _exigir_origen_local, _lanzar_recarga_velas_si_motor_detenido
from nucleo import ajustes_alertas, exportar_importar, vela_fantasma
from positions_manager import TZ_NY

router = APIRouter(prefix="/api/datos", tags=["datos"])


class ArchivoBody(BaseModel):
    contenido: str = Field(..., min_length=1)


class ImportarBody(ArchivoBody):
    secciones: list[str] = Field(..., min_length=1)
    modo_activos: Literal["anadir", "reemplazar"] = "anadir"
    modo_favoritos: Literal["anadir", "reemplazar"] = "anadir"
    sumar_capital: bool = False


def _nombre_propuesto() -> str:
    """Con fecha y hora (NY) hasta el segundo, para que dos exportaciones no se llamen igual."""
    return f"warren_{datetime.now(TZ_NY):%Y-%m-%d_%H-%M-%S}"


def _nombre_archivo(nombre: str) -> str:
    """El nombre escrito, sin lo que un archivo no admite (en Windows o macOS) y con una sola extensión .csv."""
    limpio = re.sub(r'[\\/:*?"<>|\x00-\x1f\x7f]', "", nombre).strip()
    limpio = re.sub(r"(\.csv)+$", "", limpio, flags=re.IGNORECASE).strip(" .")
    return f"{limpio or _nombre_propuesto()}.csv"


@router.get("/partes")
def partes() -> dict:
    """Qué se puede exportar (cuánto hay de cada cosa y cuánto ocuparía) y el nombre propuesto para el archivo."""
    return {"nombre": _nombre_propuesto(), "secciones": exportar_importar.partes_exportables()}


@router.get("/exportar")
def exportar(
    secciones: list[str] | None = Query(default=None),
    nombre: str = Query(default="", max_length=150),
    periodo: Literal["todo", "1a", "3m"] = "todo",
) -> Response:
    """CSV con las partes elegidas de la información de la app, o con todas (nunca el tema de ntfy). `periodo`: solo las señales,
    las notificaciones y los análisis de la IA del último año o de los últimos 3 meses."""
    try:
        contenido = exportar_importar.exportar(secciones, periodo)
    except exportar_importar.ErrorImportacion as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    archivo = quote(_nombre_archivo(nombre))
    return Response(
        # Con BOM para que Excel muestre bien los acentos.
        content=contenido.encode("utf-8-sig"),
        media_type="text/csv",
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{archivo}", "Cache-Control": "no-store"},
    )


@router.post("/analizar")
def analizar(cuerpo: ArchivoBody, request: Request) -> dict:
    """Qué trae el archivo y qué cambiaría aquí, sin tocar nada."""
    _exigir_origen_local(request)
    try:
        return {**exportar_importar.analizar(cuerpo.contenido), "deshacer": exportar_importar.pendiente_de_deshacer()}
    except exportar_importar.ErrorImportacion as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


def _precio_hoy(ticker: str) -> float | None:
    """Último precio de hoy según Yahoo, para un activo que aquí aún no tiene velas."""
    try:
        velas = vela_fantasma.leer_hoy(ticker, True)[0]
        return float(velas["Close"].iloc[-1]) if len(velas) else None
    except Exception:
        return None


def _precios(tickers: list[str]) -> dict[str, float]:
    _, paquete = leer_paquete_datos_vivo_seguro()
    precios = {t: ajustes_alertas.obtener_ultimo_precio(paquete, t) for t in tickers}
    faltan = [t for t, p in precios.items() if not p]
    if faltan:
        with ThreadPoolExecutor(max_workers=8) as pool:
            precios.update(zip(faltan, pool.map(_precio_hoy, faltan)))
    return {t: p for t, p in precios.items() if p}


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
    return _con_cambios(
        lambda: exportar_importar.importar(
            cuerpo.contenido, cuerpo.secciones, _precios, cuerpo.modo_activos, cuerpo.sumar_capital, cuerpo.modo_favoritos
        )
    )


@router.get("/deshacer")
def por_deshacer() -> dict:
    """La última importación, si aún se puede deshacer."""
    return {"deshacer": exportar_importar.pendiente_de_deshacer()}


@router.post("/deshacer")
def deshacer(request: Request) -> dict:
    """Quita lo que trajo la última importación."""
    _exigir_origen_local(request, requiere_json=False)
    return _con_cambios(exportar_importar.deshacer)
