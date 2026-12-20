"""Aplicación principal FastAPI de Warren Strategy (solo lectura en esta fase).

Arranque recomendado (solo loopback, puerto 8600):
    .venv/bin/python -m uvicorn api.main:app --host 127.0.0.1 --port 8600

Este módulo NO importa ui/ ni streamlit.
"""
from __future__ import annotations

import sys
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

_RAIZ = str(Path(__file__).resolve().parent.parent)
if _RAIZ not in sys.path:
    sys.path.insert(0, _RAIZ)

from api.rutas import config as rutas_config  # noqa: E402
from api.rutas import mercado as rutas_mercado  # noqa: E402
from api.rutas import notificaciones as rutas_notificaciones  # noqa: E402
from api.rutas import posiciones as rutas_posiciones  # noqa: E402
from api.rutas import presets as rutas_presets  # noqa: E402
from api.rutas import salud as rutas_salud  # noqa: E402
from api.rutas import ws as rutas_ws  # noqa: E402


def crear_app() -> FastAPI:
    """Construye y configura la instancia de FastAPI con todos los routers de lectura."""
    aplicacion = FastAPI(
        title="Warren Strategy API",
        description=(
            "API local de solo lectura sobre la lógica de `nucleo/` y los datos publicados por `motor.py`. "
            "Escucha únicamente en 127.0.0.1:8600."
        ),
        version="0.1.0",
    )

    # CORS acotado exclusivamente a orígenes locales de desarrollo (futuro frontend React).
    aplicacion.add_middleware(
        CORSMiddleware,
        allow_origin_regex=r"^https?://(127\.0\.0\.1|localhost)(:\d+)?$",
        allow_credentials=False,
        allow_methods=["GET", "OPTIONS"],
        allow_headers=["*"],
    )

    aplicacion.include_router(rutas_salud.router)
    aplicacion.include_router(rutas_config.router)
    aplicacion.include_router(rutas_mercado.router)
    aplicacion.include_router(rutas_notificaciones.router)
    aplicacion.include_router(rutas_posiciones.router)
    aplicacion.include_router(rutas_presets.router)
    aplicacion.include_router(rutas_ws.router)
    return aplicacion


app = crear_app()
