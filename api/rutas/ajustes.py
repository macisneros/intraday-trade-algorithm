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

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field

from api.lectura_segura import leer_paquete_datos_vivo_seguro
from nucleo import config_escritura

router = APIRouter(prefix="/api", tags=["ajustes"])

_ORIGEN_LOCAL = re.compile(r"^https?://(127\.0\.0\.1|localhost)(:\d+)?$")


class CambiosAjustes(BaseModel):
    compartidos: dict[str, Any] = Field(default_factory=dict)
    stop: dict[str, Any] = Field(default_factory=dict)
    marco_stop: str | None = None
    avanzados: dict[str, Any] = Field(default_factory=dict)
    marco_avanzados: str | None = None
    notificaciones: dict[str, Any] = Field(default_factory=dict)
    marco_notificaciones: str | None = None


class NuevaAlertaPayload(BaseModel):
    ticker: str
    condicion: str
    precio_objetivo: float
    nivel: str = ""


class EditarAlertaPayload(BaseModel):
    condicion: str
    precio_objetivo: float
    mantener_pausada: bool = False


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


def _exigir_origen_local(request: Request, *, requiere_json: bool = True) -> None:
    """Bloquea escrituras lanzadas por otras webs abiertas en el navegador."""
    origen = request.headers.get("origin")
    if origen is not None and not _ORIGEN_LOCAL.match(origen):
        raise HTTPException(status_code=403, detail="Origen no permitido.")
    if requiere_json:
        tipo = request.headers.get("content-type", "")
        if "application/json" not in tipo.lower():
            raise HTTPException(status_code=415, detail="Se espera JSON.")


@router.put("/ajustes", response_model=ResultadoCambios)
def guardar_ajustes(cambios: CambiosAjustes, request: Request) -> ResultadoCambios:
    """Guarda ajustes compartidos y por marco (stop, avanzados y notificaciones)."""
    _exigir_origen_local(request)
    try:
        r = config_escritura.aplicar_cambios(
            cambios.compartidos,
            cambios.stop,
            cambios.marco_stop,
            cambios.avanzados,
            cambios.marco_avanzados,
            cambios.notificaciones,
            cambios.marco_notificaciones,
        )
    except config_escritura.ErrorCambios as e:
        raise HTTPException(status_code=422, detail={"errores": e.errores}) from e
    return ResultadoCambios(**r)


@router.get("/ajustes/avanzados/{marco}")
def leer_avanzados(marco: str) -> dict:
    """🔧 Ajustes Avanzados guardados de un marco (lo que eligió el usuario, como lo muestra Streamlit)."""
    from advisor.contexto_evaluador import ContextoMercadoMixin
    from api.lectura_segura import leer_con_reintento
    from nucleo import ajustes_avanzados, config_persistencia

    if marco not in config_escritura.MARCOS:
        raise HTTPException(status_code=404, detail=f"Marco desconocido: {marco}")
    cfg = leer_con_reintento(config_persistencia.cargar_configuracion, por_defecto={}) or {}
    return {
        "marco": marco,
        "marco_vigente": str(cfg.get("marco", "5m") or "5m"),
        "gestion_riesgo_activa": bool(cfg.get("gestion_riesgo_activa", True)),
        "marcos_superiores": list(ContextoMercadoMixin.marcos_superiores_para(marco)),
        "valores": ajustes_avanzados.valores_de_marco(cfg, marco),
    }


@router.get("/ajustes/macro")
def leer_macro() -> dict:
    """🌐 Contexto Macro y Eventos guardado, como lo muestra la barra lateral al abrirla."""
    from datetime import datetime
    from zoneinfo import ZoneInfo

    from api.lectura_segura import leer_con_reintento
    from nucleo import config_persistencia, contexto_macro
    from nucleo.esquema_heatmaps_macro import ESCENAS_MACRO, ETIQUETAS_MODO_MACRO, ETIQUETAS_SESGO_MACRO

    cfg = leer_con_reintento(config_persistencia.cargar_configuracion, por_defecto={}) or {}
    return {
        "valores": contexto_macro.valores(cfg),
        "escenas": {k: list(v) for k, v in ESCENAS_MACRO.items()},
        "etiquetas_modo": ETIQUETAS_MODO_MACRO,
        "etiquetas_sesgo": ETIQUETAS_SESGO_MACRO,
        "hora_ny": datetime.now(ZoneInfo("America/New_York")).strftime("%Y-%m-%d %H:%M NY"),
        "activos_disponibles": [str(t).strip().upper() for t in (cfg.get("tickers") or []) if str(t).strip()],
    }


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


@router.get("/ajustes/notificaciones/{marco}")
def leer_notificaciones_marco(marco: str) -> dict:
    """🔔 Notificaciones guardadas: generales + propias del marco (sin secretos)."""
    from api.lectura_segura import leer_con_reintento
    from nucleo import ajustes_notificaciones, config_persistencia

    if marco not in config_escritura.MARCOS:
        raise HTTPException(status_code=404, detail=f"Marco desconocido: {marco}")
    cfg = leer_con_reintento(config_persistencia.cargar_configuracion, por_defecto={}) or {}
    return ajustes_notificaciones.leer_vista_marco(cfg, marco)


@router.get("/ajustes/alertas")
def leer_alertas(
    ticker: str | None = Query(default=None),
    marco: str = Query(default="5m"),
) -> dict:
    """🎯 Alertas de precio, último precio del ticker y niveles clave rápidos."""
    from api.lectura_segura import leer_con_reintento
    from nucleo import ajustes_alertas, config_persistencia

    cfg = leer_con_reintento(config_persistencia.cargar_configuracion, por_defecto={}) or {}
    _, paquete = leer_paquete_datos_vivo_seguro()
    return ajustes_alertas.estado_alertas(cfg, paquete, ticker=ticker, marco=marco)


@router.post("/ajustes/alertas")
def crear_alerta_precio(payload: NuevaAlertaPayload, request: Request) -> dict:
    """Crea una alerta de precio validando que el precio actual no cumpla ya la condición."""
    _exigir_origen_local(request)
    from nucleo import ajustes_alertas

    _, paquete = leer_paquete_datos_vivo_seguro()
    try:
        alerta = ajustes_alertas.crear_alerta(
            payload.ticker,
            payload.condicion,
            payload.precio_objetivo,
            nivel=payload.nivel,
            paquete=paquete,
        )
    except ajustes_alertas.ErrorAlerta as e:
        raise HTTPException(status_code=e.status, detail=str(e)) from e
    return {"alerta": alerta}


@router.patch("/ajustes/alertas/{alerta_id}")
def editar_alerta_precio(alerta_id: str, payload: EditarAlertaPayload, request: Request) -> dict:
    """Edita condición y precio objetivo de una alerta activa o disparada."""
    _exigir_origen_local(request)
    from nucleo import ajustes_alertas

    _, paquete = leer_paquete_datos_vivo_seguro()
    try:
        alerta = ajustes_alertas.editar_alerta(
            alerta_id,
            payload.condicion,
            payload.precio_objetivo,
            mantener_pausada=payload.mantener_pausada,
            paquete=paquete,
        )
    except ajustes_alertas.ErrorAlerta as e:
        raise HTTPException(status_code=e.status, detail=str(e)) from e
    return {"alerta": alerta}


@router.post("/ajustes/alertas/{alerta_id}/reactivar")
def reactivar_alerta_precio(alerta_id: str, request: Request) -> dict:
    """Valida precio actual y mueve una alerta disparada de vuelta a Activas."""
    _exigir_origen_local(request)
    from nucleo import ajustes_alertas

    _, paquete = leer_paquete_datos_vivo_seguro()
    try:
        alerta = ajustes_alertas.reactivar_alerta(alerta_id, paquete=paquete)
    except ajustes_alertas.ErrorAlerta as e:
        raise HTTPException(status_code=e.status, detail=str(e)) from e
    return {"alerta": alerta}


@router.delete("/ajustes/alertas/{alerta_id}")
def borrar_alerta_precio(alerta_id: str, request: Request) -> dict:
    """Borra una alerta activa o disparada y limpia su historial de disparo."""
    _exigir_origen_local(request, requiere_json=False)
    from nucleo import ajustes_alertas

    try:
        ajustes_alertas.borrar_alerta(alerta_id)
    except ajustes_alertas.ErrorAlerta as e:
        raise HTTPException(status_code=e.status, detail=str(e)) from e
    return {"borrada": True, "id": alerta_id}


class CopiarMarcoBody(BaseModel):
    origen: str
    destino: str


class RestablecerBody(BaseModel):
    confirmar: bool = False
    conservar_tickers: bool = True


@router.post("/ajustes/copiar-marco")
def copiar_marco(payload: CopiarMarcoBody, request: Request) -> dict:
    """Copia Stop Loss/R:R, Ajustes Avanzados y Notificaciones de un marco a otro."""
    _exigir_origen_local(request)
    try:
        return config_escritura.copiar_ajustes_entre_marcos(payload.origen, payload.destino)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.post("/ajustes/restablecer")
def restablecer_ajustes(payload: RestablecerBody, request: Request) -> dict:
    """Restablece la configuración a valores por defecto (conservando ntfy_tema)."""
    _exigir_origen_local(request)
    if not payload.confirmar:
        raise HTTPException(status_code=422, detail="Debes confirmar el restablecimiento a valores por defecto.")
    return config_escritura.restablecer_valores_por_defecto(conservar_tickers=payload.conservar_tickers)


class CambioMarcoBody(BaseModel):
    marco: str


@router.put("/ajustes/marco")
def cambiar_marco(payload: CambioMarcoBody, request: Request) -> dict:
    """⏱️ Marco Temporal Global: lo guarda y carga los ajustes propios de ese marco."""
    _exigir_origen_local(request)
    try:
        return config_escritura.cambiar_marco_vigente(payload.marco)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


class CambioTemaNtfy(BaseModel):
    tema: str = ""


@router.put("/ajustes/ntfy-tema", dependencies=[Depends(_exigir_origen_local)])
def cambiar_tema_ntfy(req: CambioTemaNtfy, request: Request) -> dict:
    """✏️ Cambia el topic de ntfy (solo escritura: nunca se devuelve su valor).

    Igual que la barra lateral de Streamlit: vacío vuelve al `NTFY_TOPIC` de `.streamlit/secrets.toml`
    (si existe); si no, solo letras sin acentos, números, guion o guion bajo (máx. 64). El motor lo usa desde su
    siguiente ciclo, como cuando se guarda en Streamlit.
    """
    import re
    import tomllib
    from pathlib import Path

    from nucleo import config_persistencia, motor_estado

    nuevo = str(req.tema or "").strip()
    if not nuevo:
        defecto = ""
        try:
            ruta = Path(__file__).resolve().parents[2] / ".streamlit" / "secrets.toml"
            if ruta.is_file():
                defecto = str(tomllib.loads(ruta.read_text(encoding="utf-8")).get("NTFY_TOPIC", "") or "").strip()
        except Exception:
            defecto = ""
        if not defecto:
            raise HTTPException(status_code=422, detail={"errores": {"ntfy_tema": "El topic no puede quedar vacío."}})
        nuevo = defecto
        aviso = "Topic vacío: se vuelve a usar el de `secrets.toml`."
    elif re.fullmatch(r"[A-Za-z0-9_-]{1,64}", nuevo):
        aviso = ""
    else:
        raise HTTPException(
            status_code=422,
            detail={"errores": {"ntfy_tema": "No válido: usa solo letras sin acentos, números, guion o guion bajo (máx. 64)."}},
        )
    config_persistencia.guardar_claves({"ntfy_tema": nuevo})
    foto = motor_estado.leer_foto_config()
    if isinstance(foto, dict):
        foto = dict(foto)
        foto["ntfy_tema"] = nuevo
        if isinstance(foto.get("params"), dict):
            foto["params"] = {**foto["params"], "ntfy_tema": nuevo}
        motor_estado.guardar_foto_config(foto)
    try:
        motor_estado.marcar_config_externa("api")
    except Exception:
        pass
    return {"ntfy_tema_configurado": True, "aviso": aviso, "mensaje": "✅ Topic de ntfy actualizado."}
