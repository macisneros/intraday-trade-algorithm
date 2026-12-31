"""💼 Las cuentas de la app (`nucleo/cuentas.py`).

GET /api/cuentas (`actual` es la de este proceso; `activa`, la elegida: distintas mientras la app vuelve a arrancar), POST /api/cuentas
({nombre, capital, copiar}), PATCH /api/cuentas/{id} ({nombre} o {archivada}) y POST /api/cuentas/{id}/activar.
"""
from __future__ import annotations

import os
from urllib.parse import parse_qs

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from starlette.responses import JSONResponse

from api.rutas.ajustes import _exigir_origen_local
from nucleo import cuentas

router = APIRouter(prefix="/api/cuentas", tags=["cuentas"])


class GuardiaCuenta:
    """Una pestaña que se quedó abierta con otra cuenta no puede leer ni apuntar nada en esta: 409 con `X-Motivo: cuenta`, y la web
    se recarga. La web dice con cuál trabaja en `X-Cuenta` (o en `cuenta=`, en los enlaces de descarga)."""

    def __init__(self, app) -> None:
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http" and scope["path"].startswith("/api/") and not scope["path"].startswith("/api/cuentas"):
            pedida = next((v.decode("latin-1") for k, v in scope["headers"] if k == b"x-cuenta"), "")
            if not pedida and b"cuenta=" in scope["query_string"]:
                pedida = parse_qs(scope["query_string"].decode("latin-1")).get("cuenta", [""])[0]
            if pedida and pedida != cuentas.actual():
                aviso = {"detail": "Has cambiado de cuenta en otra pestaña: recarga esta página."}
                await JSONResponse(aviso, status_code=409, headers={"X-Motivo": "cuenta"})(scope, receive, send)
                return
        await self.app(scope, receive, send)


class NuevaCuentaBody(BaseModel):
    nombre: str
    capital: float = Field(ge=1, le=1e12, allow_inf_nan=False)
    # Con el Radar, los ajustes y los Chunckies de la cuenta de ahora, sin sus operaciones.
    copiar: bool = True


class CambiosCuentaBody(BaseModel):
    nombre: str | None = None
    archivada: bool | None = None


def _hacer(fn, *args):
    try:
        return fn(*args)
    except cuentas.ErrorCuenta as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


def _abiertas(ident: str) -> int | None:
    try:
        return cuentas.posiciones_abiertas(ident)
    except cuentas.ErrorCuenta:
        return None


def _respuesta(**extra) -> dict:
    datos = _hacer(cuentas.leer)
    return {
        "actual": cuentas.actual(),
        "activa": datos["activa"],
        "cuentas": [{**c, "abiertas": _abiertas(c["id"])} for c in datos["cuentas"]],
        # Arrancada a mano con uvicorn no hay quien la vuelva a arrancar con la otra cuenta.
        "puede_cambiar": os.environ.get("WARREN_LANZADOR") == "1",
        **extra,
    }


@router.get("")
def ver_cuentas() -> dict:
    return _respuesta()


@router.post("", dependencies=[Depends(_exigir_origen_local)], status_code=201)
def crear_cuenta(body: NuevaCuentaBody) -> dict:
    return _respuesta(creada=_hacer(cuentas.crear, body.nombre, body.capital, body.copiar))


@router.patch("/{ident}", dependencies=[Depends(_exigir_origen_local)])
def cambiar_cuenta(ident: str, body: CambiosCuentaBody) -> dict:
    if body.nombre is not None:
        _hacer(cuentas.renombrar, ident, body.nombre)
    if body.archivada is not None:
        _hacer(cuentas.archivar, ident, body.archivada)
    return _respuesta()


@router.post("/{ident}/activar", dependencies=[Depends(_exigir_origen_local)])
def activar_cuenta(ident: str, body: dict) -> dict:
    if os.environ.get("WARREN_LANZADOR") != "1":
        raise HTTPException(status_code=409, detail="Para cambiar de cuenta, abre la app con iniciar.sh o iniciar.bat.")
    _hacer(cuentas.activar, ident)
    return _respuesta()
