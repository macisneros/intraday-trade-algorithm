"""Aplicación principal FastAPI de Warren Strategy (solo lectura en esta fase).

Sirve la API en `/api/*`, el WebSocket en `/ws/eventos` y, si está compilado `web/dist`,
la interfaz React en `/`.

Arranque recomendado (solo loopback, puerto 8600):
    .venv/bin/python -m uvicorn api.main:app --host 127.0.0.1 --port 8600

Este módulo NO importa ui/ ni streamlit.
"""
from __future__ import annotations

import sys
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.middleware.trustedhost import TrustedHostMiddleware
from fastapi.responses import FileResponse, JSONResponse

try:
    import orjson as _orjson

    class _DefaultJsonResponse(JSONResponse):
        """JSONResponse acelerado con `orjson` (soporta claves no-string y escalares numpy)."""

        def render(self, content) -> bytes:
            try:
                return _orjson.dumps(
                    content,
                    option=_orjson.OPT_NON_STR_KEYS | _orjson.OPT_SERIALIZE_NUMPY,
                )
            except TypeError:
                return super().render(content)
except Exception:  # pragma: no cover - respaldo si orjson no está instalado
    _DefaultJsonResponse = JSONResponse

_RAIZ_PATH = Path(__file__).resolve().parent.parent
_RAIZ = str(_RAIZ_PATH)
if _RAIZ not in sys.path:
    sys.path.insert(0, _RAIZ)

from api import replay_precalculo  # noqa: E402
from api.seguridad import sanear_respuesta  # noqa: E402
from api.rutas import ajustes as rutas_ajustes  # noqa: E402
from api.rutas import capital as rutas_capital  # noqa: E402
from api.rutas import config as rutas_config  # noqa: E402
from api.rutas import cuentas as rutas_cuentas  # noqa: E402
from api.rutas import datos as rutas_datos  # noqa: E402
from api.rutas import grafico as rutas_grafico  # noqa: E402
from api.rutas import ia as rutas_ia  # noqa: E402
from api.rutas import mercado as rutas_mercado  # noqa: E402
from api.rutas import notificaciones as rutas_notificaciones  # noqa: E402
from api.rutas import portafolio as rutas_portafolio  # noqa: E402
from api.rutas import portafolio_analisis as rutas_portafolio_analisis  # noqa: E402
from api.rutas import portafolio_seguimiento as rutas_portafolio_seguimiento  # noqa: E402
from api.rutas import posiciones as rutas_posiciones  # noqa: E402
from api.rutas import presets as rutas_presets  # noqa: E402
from api.rutas import radar as rutas_radar  # noqa: E402
from api.rutas import replay as rutas_replay  # noqa: E402
from api.rutas import salud as rutas_salud  # noqa: E402
from api.rutas import senales as rutas_senales  # noqa: E402
from api.rutas import volumen as rutas_volumen  # noqa: E402
from api.rutas import ws as rutas_ws  # noqa: E402

_PREFIJOS_RESERVADOS = ("api", "ws", "docs", "redoc", "openapi.json")


def ruta_web_dist() -> Path:
    """Carpeta del build de producción del frontend React (`web/dist`)."""
    return _RAIZ_PATH / "web" / "dist"


def _archivo_seguro_en_dist(dist_dir: Path, ruta_relativa: str) -> Path | None:
    """Resuelve un archivo dentro de `dist_dir` evitando traversal (`..`)."""
    try:
        base = dist_dir.resolve()
        candidato = (base / ruta_relativa).resolve()
        candidato.relative_to(base)
    except (OSError, ValueError):
        return None
    return candidato if candidato.is_file() else None


def crear_app(precalcular_en_fondo: bool = False) -> FastAPI:
    """Construye y configura la instancia de FastAPI con todos los routers de lectura y SPA.

    `precalcular_en_fondo`: al arrancar el servidor, lanza el hilo que deja calculados los 6 marcos en cuanto
    hay velas nuevas o cambian los ajustes (solo la app servida por uvicorn; las pruebas no lo arrancan).
    """

    @asynccontextmanager
    async def _ciclo_vida(_app: FastAPI):
        if precalcular_en_fondo:
            from nucleo import cuentas

            cuentas.asegurar_foto()
            from nucleo import calendario_resultados

            calendario_resultados.habilitar_descarga()
            from nucleo import macro_automatico

            macro_automatico.habilitar_descarga()
            from nucleo import coinbase

            coinbase.habilitar()
            from nucleo import contado

            # 📐 Los índices, al precio de contado.
            contado.habilitar()
            from nucleo import precio_en_vivo

            precio_en_vivo.habilitar()
            from nucleo import noticias

            # 📰 Titulares para 🤖 Analizar con IA: solo se piden al pulsar «Analizar».
            noticias.habilitar()
            from nucleo import calendario_macro

            calendario_macro.iniciar()
            rutas_radar.iniciar_vigilante_precalculo()
        yield

    aplicacion = FastAPI(
        lifespan=_ciclo_vida,
        title="Warren Strategy API",
        description=(
            "API local sobre la lógica de `nucleo/` y los datos publicados por `motor.py`. "
            "Escucha únicamente en 127.0.0.1:8600."
        ),
        version="0.1.0",
        default_response_class=_DefaultJsonResponse,
    )

    # CORS acotado exclusivamente a orígenes locales de desarrollo (Vite en 5173).
    aplicacion.add_middleware(
        CORSMiddleware,
        allow_origin_regex=r"^https?://(127\.0\.0\.1|localhost)(:\d+)?$",
        allow_credentials=False,
        allow_methods=["GET", "PUT", "POST", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["*"],
    )
    # Comprime respuestas JSON y estáticos >= 1 KB para reducir latencia en tablas/velas grandes.
    aplicacion.add_middleware(GZipMiddleware, minimum_size=1024)
    # Cuenta las peticiones en curso: el precálculo del Modo Replay solo trabaja cuando la interfaz no espera nada.
    aplicacion.add_middleware(replay_precalculo.ContadorPeticiones)
    # 💼 Una pestaña abierta con otra cuenta no lee ni apunta nada en esta.
    aplicacion.add_middleware(rutas_cuentas.GuardiaCuenta)
    # Solo se atiende a quien abre la app por su dirección local: una web ajena no puede leer los datos apuntando su
    # propio dominio a 127.0.0.1. («testserver» es el cliente de pruebas.)
    aplicacion.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost", "testserver"])

    @aplicacion.exception_handler(RequestValidationError)
    async def _datos_invalidos(_request, exc: RequestValidationError) -> JSONResponse:
        # Como el de FastAPI, pero sin fallar cuando el dato rechazado es NaN o infinito.
        detalle = [{k: v for k, v in e.items() if k not in ("ctx", "input")} for e in exc.errors()]
        return JSONResponse(status_code=422, content={"detail": sanear_respuesta(detalle)})

    aplicacion.include_router(rutas_salud.router)
    aplicacion.include_router(rutas_config.router)
    aplicacion.include_router(rutas_mercado.router)
    aplicacion.include_router(rutas_grafico.router)
    aplicacion.include_router(rutas_volumen.router)
    aplicacion.include_router(rutas_notificaciones.router)
    aplicacion.include_router(rutas_portafolio.router)
    aplicacion.include_router(rutas_portafolio_analisis.router)
    aplicacion.include_router(rutas_portafolio_seguimiento.router)
    aplicacion.include_router(rutas_posiciones.router)
    aplicacion.include_router(rutas_presets.router)
    aplicacion.include_router(rutas_radar.router)
    aplicacion.include_router(rutas_replay.router)
    aplicacion.include_router(rutas_senales.router)
    aplicacion.include_router(rutas_ajustes.router)
    aplicacion.include_router(rutas_datos.router)
    aplicacion.include_router(rutas_capital.router)
    aplicacion.include_router(rutas_ia.router)
    aplicacion.include_router(rutas_cuentas.router)
    aplicacion.include_router(rutas_ws.router)

    _SIN_CACHE = {"Cache-Control": "no-cache, no-store, must-revalidate"}
    _CACHE_INMUTABLE = {"Cache-Control": "public, max-age=31536000, immutable"}

    @aplicacion.get("/", include_in_schema=False)
    def servir_spa_raiz():
        index_html = ruta_web_dist() / "index.html"
        if index_html.is_file():
            return FileResponse(index_html, headers=_SIN_CACHE)
        return JSONResponse(
            {
                "app": "Warren Strategy API",
                "frontend_compilado": False,
                "mensaje": "Compila el frontend con `cd web && npm run build` para abrir la app React aquí.",
                "docs": "/docs",
            }
        )

    @aplicacion.get("/{ruta:path}", include_in_schema=False)
    def servir_spa_estatico(ruta: str):
        primer_segmento = ruta.split("/", 1)[0].lower()
        if primer_segmento in _PREFIJOS_RESERVADOS:
            raise HTTPException(status_code=404, detail="Recurso no encontrado.")
        dist_dir = ruta_web_dist()
        archivo = _archivo_seguro_en_dist(dist_dir, ruta)
        if archivo is not None:
            if archivo.name == "index.html":
                headers = _SIN_CACHE
            elif "assets" in archivo.parts:
                headers = _CACHE_INMUTABLE
            else:
                headers = None
            return FileResponse(archivo, headers=headers)
        index_html = dist_dir / "index.html"
        if index_html.is_file():
            return FileResponse(index_html, headers=_SIN_CACHE)
        raise HTTPException(status_code=404, detail="Recurso no encontrado.")

    return aplicacion


app = crear_app(precalcular_en_fondo=True)
