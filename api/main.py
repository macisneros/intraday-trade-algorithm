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


def crear_app() -> FastAPI:
    """Construye y configura la instancia de FastAPI."""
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
    return aplicacion


app = crear_app()
