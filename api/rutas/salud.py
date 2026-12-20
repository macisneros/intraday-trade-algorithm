"""Endpoint `GET /api/salud`: estado en vivo del motor en segundo plano."""
from __future__ import annotations

import time

from fastapi import APIRouter

from api.esquemas import SaludMotorResponse
from api.lectura_segura import (
    deducir_marco_publicado,
    leer_latido_seguro,
    leer_meta_datos_vivo_seguro,
)
from api.seguridad import sanear_respuesta
from nucleo import motor_estado

router = APIRouter(prefix="/api", tags=["salud"])


@router.get("/salud", response_model=SaludMotorResponse)
def obtener_salud_motor() -> SaludMotorResponse:
    """Devuelve el estado del motor (activo, sano, motivo, último latido y metadatos de `datos_vivo`)."""
    ahora = time.time()
    latido = leer_latido_seguro()
    salud = motor_estado.salud_motor(ahora=ahora)
    meta_vivo = leer_meta_datos_vivo_seguro()
    marco_pub = deducir_marco_publicado(latido)

    ultimo_latido_ts: float | None = None
    edad_latido_seg: float | None = None
    pid: int | None = None
    ultimo_ciclo: dict | None = None

    if isinstance(latido, dict):
        if latido.get("pid") is not None:
            try:
                pid = int(latido["pid"])
            except (TypeError, ValueError):
                pid = None
        if latido.get("ts") is not None:
            try:
                ultimo_latido_ts = float(latido["ts"])
                edad_latido_seg = round(max(0.0, ahora - ultimo_latido_ts), 2)
            except (TypeError, ValueError):
                ultimo_latido_ts = None
        if isinstance(latido.get("ultimo_ciclo"), dict):
            ultimo_ciclo = sanear_respuesta(latido["ultimo_ciclo"])

    return SaludMotorResponse(
        activo=bool(salud.get("activo", False)),
        sano=bool(salud.get("sano", False)),
        motivo=str(salud.get("motivo", "") or ""),
        pid=pid,
        ultimo_latido_ts=ultimo_latido_ts,
        edad_latido_seg=edad_latido_seg,
        ultimo_ciclo=ultimo_ciclo,
        datos_vivo_disponibles=bool(isinstance(meta_vivo, dict) and meta_vivo.get("id")),
        datos_vivo_id=str(meta_vivo["id"]) if isinstance(meta_vivo, dict) and meta_vivo.get("id") else None,
        datos_vivo_descargado_en=(
            float(meta_vivo["descargado_en"])
            if isinstance(meta_vivo, dict) and meta_vivo.get("descargado_en") is not None
            else None
        ),
        marco_publicado=marco_pub,
    )
