"""WebSocket `/ws/eventos`: empuja notificaciones nuevas, actualizaciones del cuadro y cambios de salud.

Opera en modo estrictamente solo lectura mediante sondeo ligero de los archivos que ya publica el motor
(`.notificaciones.db`, `datos_vivo.json` y `latido.json`), sin tocar el motor ni importar `ui/` ni `streamlit`.
"""
from __future__ import annotations

import asyncio
import re

from fastapi import APIRouter, Query, WebSocket, WebSocketDisconnect

from api.lectura_segura import (
    deducir_marco_publicado,
    leer_con_reintento,
    leer_latido_seguro,
    leer_meta_datos_vivo_seguro,
)
from api.rutas.notificaciones import _fila_a_item
from api.seguridad import sanear_respuesta
from nucleo import historial_notificaciones as hist
from nucleo import motor_estado

router = APIRouter(tags=["eventos"])

INTERVALO_SONDEO_DEFAULT_SEG = 2.0


def _leer_ultimo_id_notificacion() -> int:
    if not hist.ruta_db().exists():
        return 0
    val = leer_con_reintento(hist.ultimo_id, por_defecto=0)
    try:
        return int(val or 0)
    except (TypeError, ValueError):
        return 0


def _leer_notificaciones_nuevas(desde_id: int) -> list[dict]:
    if not hist.ruta_db().exists():
        return []
    filas = leer_con_reintento(lambda: hist.listar_desde(desde_id, limite=200), por_defecto=[])
    if not isinstance(filas, list):
        return []
    return [_fila_a_item(f).model_dump() for f in filas]


def _snapshot_salud() -> dict:
    s = leer_con_reintento(motor_estado.salud_motor, por_defecto=None)
    if not isinstance(s, dict):
        return {"activo": False, "sano": False, "motivo": ""}
    return {
        "activo": bool(s.get("activo", False)),
        "sano": bool(s.get("sano", False)),
        "motivo": str(s.get("motivo", "") or ""),
    }


_ORIGEN_LOCAL = re.compile(r"^https?://(127\.0\.0\.1|localhost)(:\d+)?$")


@router.websocket("/ws/eventos")
async def ws_eventos(
    websocket: WebSocket,
    intervalo_seg: float = Query(default=INTERVALO_SONDEO_DEFAULT_SEG, ge=0.05, le=30.0),
) -> None:
    """Canal WebSocket que notifica en tiempo real nuevos avisos y publicaciones del motor."""
    # CORS no protege los WebSocket: sin esto, cualquier web abierta en el navegador podría
    # conectarse y leer las notificaciones. Solo se aceptan la app local o clientes sin Origin.
    origen = websocket.headers.get("origin")
    if origen is not None and not _ORIGEN_LOCAL.match(origen):
        await websocket.close(code=1008)
        return
    await websocket.accept()

    salud_prev = _snapshot_salud()
    ultimo_id_notif = _leer_ultimo_id_notificacion()
    meta_inicial = leer_meta_datos_vivo_seguro()
    ultimo_datos_id = (
        str(meta_inicial.get("id"))
        if isinstance(meta_inicial, dict) and meta_inicial.get("id")
        else None
    )
    marco_pub = deducir_marco_publicado(leer_latido_seguro())

    await websocket.send_json(
        sanear_respuesta(
            {
                "tipo": "conectado",
                "salud": salud_prev,
                "ultimo_id_notificacion": ultimo_id_notif,
                "datos_vivo_id": ultimo_datos_id,
                "marco_publicado": marco_pub,
            }
        )
    )

    try:
        while True:
            try:
                msg = await asyncio.wait_for(websocket.receive_text(), timeout=float(intervalo_seg))
                if str(msg or "").strip().lower() == "ping":
                    await websocket.send_json({"tipo": "pong"})
            except asyncio.TimeoutError:
                pass

            # 1. Notificaciones nuevas en SQLite
            nuevo_id = _leer_ultimo_id_notificacion()
            if nuevo_id > ultimo_id_notif:
                items = _leer_notificaciones_nuevas(ultimo_id_notif)
                ultimo_id_notif = nuevo_id
                await websocket.send_json(
                    sanear_respuesta(
                        {
                            "tipo": "notificaciones_nuevas",
                            "ultimo_id": ultimo_id_notif,
                            "items": items,
                        }
                    )
                )

            # 2. Nuevo paquete publicado por el motor en datos_vivo.json
            meta_actual = leer_meta_datos_vivo_seguro()
            nuevo_datos_id = (
                str(meta_actual.get("id"))
                if isinstance(meta_actual, dict) and meta_actual.get("id")
                else None
            )
            if nuevo_datos_id and nuevo_datos_id != ultimo_datos_id:
                ultimo_datos_id = nuevo_datos_id
                marco_actual = deducir_marco_publicado(leer_latido_seguro())
                await websocket.send_json(
                    sanear_respuesta(
                        {
                            "tipo": "cuadro_actualizado",
                            "datos_id": ultimo_datos_id,
                            "slot": meta_actual.get("slot"),
                            "marco_publicado": marco_actual,
                            "descargado_en": meta_actual.get("descargado_en"),
                            "tickers": list(meta_actual.get("tickers") or []),
                        }
                    )
                )

            # 3. Cambio en el estado de salud del motor
            salud_actual = _snapshot_salud()
            if salud_actual != salud_prev:
                salud_prev = salud_actual
                await websocket.send_json(
                    sanear_respuesta(
                        {
                            "tipo": "salud_motor",
                            **salud_actual,
                        }
                    )
                )
    except WebSocketDisconnect:
        return
    except RuntimeError:
        return
