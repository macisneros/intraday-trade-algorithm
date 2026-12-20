"""Escritura de ajustes desde la app React: `PUT /api/ajustes` y `POST /api/ajustes/validar-tickers`.

Solo acepta peticiones JSON desde la propia app (orígenes locales). Valida con los mismos límites que la
barra lateral de Streamlit, guarda el archivo de configuración, pone al día la foto del motor (reevalúa en
~3 s) y avisa a las sesiones de Streamlit abiertas para que recarguen en vez de pisar el cambio.
Nunca devuelve ni escribe el tema de ntfy.

Este módulo NO importa ui/ ni streamlit.
"""
from __future__ import annotations

import re
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from api.lectura_segura import leer_paquete_datos_vivo_seguro
from nucleo import config_escritura

router = APIRouter(prefix="/api", tags=["ajustes"])

_ORIGEN_LOCAL = re.compile(r"^https?://(127\.0\.0\.1|localhost)(:\d+)?$")


class CambiosAjustes(BaseModel):
    compartidos: dict[str, Any] = Field(default_factory=dict)
    stop: dict[str, Any] = Field(default_factory=dict)
    marco_stop: str | None = None


class ResultadoCambios(BaseModel):
    guardado: bool
    claves: list[str]
    motor_avisado: bool


class PeticionTickers(BaseModel):
    tickers: list[str]


class ResultadoTicker(BaseModel):
    ticker: str
    valido: bool
    motivo: str


def _exigir_origen_local(request: Request) -> None:
    """Bloquea escrituras lanzadas por otras webs abiertas en el navegador."""
    origen = request.headers.get("origin")
    if origen is not None and not _ORIGEN_LOCAL.match(origen):
        raise HTTPException(status_code=403, detail="Origen no permitido.")
    tipo = request.headers.get("content-type", "")
    if "application/json" not in tipo.lower():
        raise HTTPException(status_code=415, detail="Se espera JSON.")


@router.put("/ajustes", response_model=ResultadoCambios)
def guardar_ajustes(cambios: CambiosAjustes, request: Request) -> ResultadoCambios:
    """Guarda ajustes de ⚙️ Configuración, 📡 Activos en Radar y 💼 Gestión de Riesgo."""
    _exigir_origen_local(request)
    try:
        r = config_escritura.aplicar_cambios(cambios.compartidos, cambios.stop, cambios.marco_stop)
    except config_escritura.ErrorCambios as e:
        raise HTTPException(status_code=422, detail={"errores": e.errores}) from e
    return ResultadoCambios(**r)


@router.post("/ajustes/validar-tickers", response_model=list[ResultadoTicker])
def validar_tickers(peticion: PeticionTickers, request: Request) -> list[ResultadoTicker]:
    """Comprueba que los tickers existen antes de sumarlos al radar (como el botón ➕ de Streamlit).

    Primero mira las velas ya publicadas por el motor; solo si no están consulta Yahoo Finance.
    """
    _exigir_origen_local(request)
    from nucleo.market_service import MarketDataService

    _, paquete = leer_paquete_datos_vivo_seguro()
    ss = {"ultimo_datos_mtf_raw": (paquete or {}).get("intra") or {}}
    resultados: list[ResultadoTicker] = []
    for raw in peticion.tickers[:20]:
        tk = str(raw or "").strip().upper()
        if not tk:
            continue
        try:
            ok, motivo = MarketDataService.validar_ticker(tk, session_state=ss)
        except Exception:
            ok, motivo = False, "no se pudo comprobar"
        resultados.append(ResultadoTicker(ticker=tk, valido=bool(ok), motivo=str(motivo)))
    return resultados
