"""Escritura de ajustes desde la app React: `PUT /api/ajustes` y `POST /api/ajustes/validar-tickers`.

Solo acepta peticiones JSON desde la propia app (orígenes locales). Valida con los mismos límites que la
barra lateral de Streamlit, guarda el archivo de configuración, pone al día la foto del motor (reevalúa en
~3 s) y avisa a las sesiones de Streamlit abiertas para que recarguen en vez de pisar el cambio.
Nunca devuelve ni escribe el tema de ntfy.

Este módulo NO importa ui/ ni streamlit.
"""
from __future__ import annotations

import re
import threading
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
    recargando_velas: bool = False
    # Algún veredicto puede cambiar (cambió un ajuste que cuenta para evaluar): la interfaz bloquea las
    # pestañas hasta que recargan.
    cambia_veredictos: bool = False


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


_CLAVES_RECARGA_VELAS = frozenset({"horario_extendido", "solo_velas_cerradas", "periodo", "tickers"})


_RECARGA_VELAS_LOCK = threading.Lock()
_RECARGA_VELAS_SEQ = 0
# Memoria entre recargas (motor detenido): descarga en bruto del bloque y velas diarias, para no volver a
# descargar todo al cambiar solo el horario extendido o «solo velas cerradas». Solo se usa bajo el lock.
_MEMORIA_RECARGA: dict = {}


def _lanzar_recarga_velas_si_motor_detenido(claves: list[str]) -> bool:
    """Si cambió `horario_extendido`, `solo_velas_cerradas`, `periodo` o `tickers`:
    devuelve True si `datos_vivo.pkl` necesita re-descarga; si el motor está detenido, la lanza en hilo serializado."""
    global _RECARGA_VELAS_SEQ
    if not (_CLAVES_RECARGA_VELAS & set(claves)):
        return False
    from nucleo import ciclo_vivo, config_persistencia, motor_estado

    cfg = config_persistencia.cargar_configuracion()
    foto = motor_estado.leer_foto_config()
    params = dict((foto or {}).get("params") if isinstance(foto, dict) and isinstance(foto.get("params"), dict) else cfg)
    meta = motor_estado.leer_meta_datos_vivo()
    necesita = not isinstance(meta, dict) or list(meta.get("config") or []) != ciclo_vivo._config_descarga(params)
    if not necesita and "tickers" in claves:
        req = set(ciclo_vivo.tickers_requeridos(params, foto if isinstance(foto, dict) else None))
        necesita = not req <= set(meta.get("tickers") or ())
    if not necesita:
        return False
    if motor_estado.motor_activo():
        return True

    with _RECARGA_VELAS_LOCK:
        _RECARGA_VELAS_SEQ += 1
        mi_seq = _RECARGA_VELAS_SEQ

    def _run() -> None:
        with _RECARGA_VELAS_LOCK:
            if mi_seq != _RECARGA_VELAS_SEQ:
                return
            try:
                cfg_n = config_persistencia.cargar_configuracion()
                foto_n = motor_estado.leer_foto_config()
                params_n = dict((foto_n or {}).get("params") if isinstance(foto_n, dict) and isinstance(foto_n.get("params"), dict) else cfg_n)
                ciclo_vivo.publicar_velas_silencioso(
                    params_n, foto_n if isinstance(foto_n, dict) else None, _MEMORIA_RECARGA
                )
            except Exception:
                pass

    threading.Thread(target=_run, daemon=True, name="api-recarga-velas").start()
    return True


@router.put("/ajustes", response_model=ResultadoCambios)
def guardar_ajustes(cambios: CambiosAjustes, request: Request) -> ResultadoCambios:
    """Guarda ajustes compartidos y por marco (stop, avanzados y notificaciones)."""
    _exigir_origen_local(request)
    from api.rutas.radar import con_cambio_veredictos

    try:
        r = con_cambio_veredictos(
            lambda: config_escritura.aplicar_cambios(
                cambios.compartidos,
                cambios.stop,
                cambios.marco_stop,
                cambios.avanzados,
                cambios.marco_avanzados,
                cambios.notificaciones,
                cambios.marco_notificaciones,
            )
        )
    except config_escritura.ErrorCambios as e:
        raise HTTPException(status_code=422, detail={"errores": e.errores}) from e
    recargando = _lanzar_recarga_velas_si_motor_detenido(list(r.get("claves") or []))
    return ResultadoCambios(**r, recargando_velas=recargando)


@router.get("/ajustes/avanzados/{marco}")
def leer_avanzados(marco: str) -> dict:
    """🔧 Ajustes Avanzados guardados de un marco (lo que eligió el usuario, como lo muestra Streamlit)."""
    from advisor.contexto_evaluador import ContextoMercadoMixin
    from api.lectura_segura import leer_con_reintento
    from nucleo import ajustes_avanzados, config_persistencia, perfiles_modo

    if marco not in config_escritura.MARCOS:
        raise HTTPException(status_code=404, detail=f"Marco desconocido: {marco}")
    cfg = leer_con_reintento(config_persistencia.cargar_configuracion, por_defecto={}) or {}
    return {
        "marco": marco,
        "marco_vigente": str(cfg.get("marco", "5m") or "5m"),
        "gestion_riesgo_activa": bool(cfg.get("gestion_riesgo_activa", True)),
        "marcos_superiores": list(ContextoMercadoMixin.marcos_superiores_para(marco)),
        "valores": ajustes_avanzados.valores_de_marco(cfg, marco),
        # Interruptor del modo básico «Usar configuración del modo avanzado en…» para este marco.
        "basico_usa_avanzado": marco in perfiles_modo.marcos_con_avanzado(cfg),
    }


@router.get("/ajustes/macro")
def leer_macro() -> dict:
    """🌐 Contexto Macro y Eventos guardado, como lo muestra la barra lateral al abrirla."""
    from datetime import datetime
    from zoneinfo import ZoneInfo

    from api.lectura_segura import leer_con_reintento
    from nucleo import config_persistencia, contexto_macro
    from nucleo.esquema_heatmaps_macro import ESCENAS_MACRO, ETIQUETAS_MODO_MACRO, ETIQUETAS_SESGO_MACRO

    from api.rutas.replay import leer_estado_replay_memoria
    import pandas as _pd

    cfg = leer_con_reintento(config_persistencia.cargar_configuracion, por_defecto={}) or {}
    en_rep, rep_ts, _ = leer_estado_replay_memoria(cfg)
    automatico = None
    try:
        # 🤖 Régimen que usaría la escena «Automático» con las velas publicadas (recortadas en Replay).
        from api.lectura_segura import leer_paquete_datos_vivo_seguro
        from api.rutas.radar import _unir_marcos
        from api.rutas.replay import aplicar_replay_a_datos
        from nucleo import macro_automatico

        _meta, paquete = leer_paquete_datos_vivo_seguro()
        if isinstance(paquete, dict):
            datos_raw = _unir_marcos(
                [t for t in ("SPY", "QQQ")], paquete.get("intra") or {}, paquete.get("diario") or {}
            )
            datos_mtf, *_ = aplicar_replay_a_datos(datos_raw, str(cfg.get("marco", "5m") or "5m"), cfg=cfg)
            automatico = macro_automatico.detectar(datos_mtf)
    except Exception:
        automatico = None
    hora_ny_txt = datetime.now(ZoneInfo("America/New_York")).strftime("%Y-%m-%d %H:%M NY")
    if en_rep and rep_ts:
        try:
            hora_ny_txt = _pd.Timestamp(rep_ts).tz_convert("America/New_York").strftime("%Y-%m-%d %H:%M NY (Replay)")
        except Exception:
            pass
    from nucleo import calendario_macro

    valores_macro = contexto_macro.valores(cfg)
    tickers_cfg = [str(t).strip().upper() for t in (cfg.get("tickers") or [])]
    try:
        sensibles = calendario_macro.mas_sensibles(valores_macro["eventos_macro"], tickers_cfg)
        quitados = calendario_macro.quitados(tickers_cfg)
    except Exception:
        sensibles, quitados = {}, []
    return {
        "valores": valores_macro,
        "eventos_sensibles": sensibles,
        "eventos_quitados": quitados,
        "calendario_cargando": calendario_macro.cargando(),
        "escenas": {k: list(v) for k, v in ESCENAS_MACRO.items()},
        "etiquetas_modo": ETIQUETAS_MODO_MACRO,
        "etiquetas_sesgo": ETIQUETAS_SESGO_MACRO,
        "hora_ny": hora_ny_txt,
        "activos_disponibles": [str(t).strip().upper() for t in (cfg.get("tickers") or []) if str(t).strip()],
        "automatico": automatico,
    }


class RecuperarEventoBody(BaseModel):
    auto_id: str = Field(..., min_length=1, max_length=40)


@router.post("/ajustes/macro/recuperar-evento")
def recuperar_evento_macro(payload: RecuperarEventoBody, request: Request) -> dict:
    """Vuelve a poner en la tabla de Macro un evento de la app que quitaste."""
    _exigir_origen_local(request)
    from api.rutas.radar import con_cambio_veredictos
    from nucleo import calendario_macro

    def _recuperar() -> dict:
        if not calendario_macro.recuperar(payload.auto_id):
            raise HTTPException(status_code=404, detail="Ese evento ya no está entre los quitados.")
        return {"ok": True}

    return con_cambio_veredictos(_recuperar)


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
            if not ok and "." in tk:
                alt = tk.replace(".", "-")
                ok_alt, motivo_alt = MarketDataService.validar_ticker(alt, session_state=ss)
                if ok_alt:
                    tk, ok, motivo = alt, True, motivo_alt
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
    from api.rutas.radar import con_cambio_veredictos

    try:
        return con_cambio_veredictos(
            lambda: config_escritura.copiar_ajustes_entre_marcos(payload.origen, payload.destino)
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.post("/ajustes/restablecer")
def restablecer_ajustes(payload: RestablecerBody, request: Request) -> dict:
    """Restablece la configuración a valores por defecto (conservando ntfy_tema)."""
    _exigir_origen_local(request)
    if not payload.confirmar:
        raise HTTPException(status_code=422, detail="Debes confirmar el restablecimiento a valores por defecto.")
    from api.rutas.radar import con_cambio_veredictos

    return con_cambio_veredictos(
        lambda: config_escritura.restablecer_valores_por_defecto(conservar_tickers=payload.conservar_tickers)
    )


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


class BasicoAvanzadoBody(BaseModel):
    marco: str
    activo: bool


@router.put("/ajustes/basico-avanzado", response_model=ResultadoCambios)
def usar_avanzado_en_basico(payload: BasicoAvanzadoBody, request: Request) -> ResultadoCambios:
    """Modo básico: usar en ese marco los filtros del modo avanzado, o volver al estilo que tenía."""
    _exigir_origen_local(request)
    from api.rutas.radar import con_cambio_veredictos

    try:
        return ResultadoCambios(
            **con_cambio_veredictos(lambda: config_escritura.usar_avanzado_en_basico(payload.marco, payload.activo))
        )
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
    # Mismo lock que el resto de escrituras de user_config.csv y de la foto del motor.
    with config_escritura._LOCK:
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
