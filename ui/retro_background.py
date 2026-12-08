"""
Grabación retrospectiva en segundo plano.

Al salir de Modo Replay con una grabación retrospectiva activa, el barrido hasta el fin
(o hasta el presente) se ejecuta en un hilo aparte: la interfaz no se bloquea y el avance
se consulta desde el sidebar. El trabajo vive en el proceso del servidor (no en la sesión
del navegador), así que sobrevive a recargar la página.

Si el motor en segundo plano (motor.py) está corriendo, el trabajo se le encarga a él mediante
la cola de trabajos (nucleo/cola_trabajos.py): así sobrevive incluso a reiniciar Streamlit.
Sin motor, todo funciona como antes, con un hilo dentro de la interfaz.
"""
from __future__ import annotations

import sys
import threading
import time
import traceback

_RETRO_BACKGROUND_REV = 4

# Velas por bloque: entre bloques se actualiza el progreso y se revisa la cancelación.
_VELAS_POR_BLOQUE = 10

# Claves de st.session_state que lee el evaluador; se copian al iniciar el trabajo.
CLAVES_ESTADO_EVALUADOR = (
    "chk_ponderacion_score",
    "slider_peso_est",
    "slider_peso_ind",
    "slider_peso_flujo",
    "busqueda_direccional_1d_cb",
    "modo_busqueda_1d_radio",
    "mem_calibracion_objetivo_r",
    "calibracion_objetivo_r",
    "_cal_sync_rr_base_sig",
)

# Registro global (en `sys` para sobrevivir a recargas del módulo).
_REGISTRO = getattr(sys, "_warren_retro_bg_registro", None)
if _REGISTRO is None:
    _REGISTRO = {"lock": threading.Lock(), "trabajo": None}
    setattr(sys, "_warren_retro_bg_registro", _REGISTRO)


TIPO_COLA = "grabacion_retro"


def _cola():
    """Módulo de la cola de trabajos (o None si no se puede usar: nunca rompe la interfaz)."""
    try:
        from nucleo import cola_trabajos

        return cola_trabajos
    except Exception:
        return None


def _motor_activo() -> bool:
    try:
        from nucleo import motor_estado

        return motor_estado.motor_activo()
    except Exception:
        return False


def _trabajo_de_cola() -> dict | None:
    cola = _cola()
    if cola is None:
        return None
    try:
        t = cola.ultimo_no_consumido(TIPO_COLA)
    except Exception:
        return None
    if not isinstance(t, dict):
        return None
    if t.get("estado") == "pendiente":
        t["estado"] = "preparando"  # para la interfaz es lo mismo: aún no empieza
    t["en_motor"] = True
    return t


def _estado_local() -> dict | None:
    with _REGISTRO["lock"]:
        trabajo = _REGISTRO["trabajo"]
        if not isinstance(trabajo, dict):
            return None
        return {k: v for k, v in trabajo.items() if k not in ("cancelar_evt", "hilo")}


def estado_trabajo() -> dict | None:
    """Copia del estado del trabajo actual (o None si no hay): primero el local, luego el del motor."""
    local = _estado_local()
    if isinstance(local, dict) and local.get("estado") in ("preparando", "en_curso"):
        return local
    remoto = _trabajo_de_cola()
    if isinstance(remoto, dict):
        return remoto
    return local


def hay_trabajo_en_curso() -> bool:
    est = estado_trabajo()
    return bool(est and est.get("estado") in ("preparando", "en_curso"))


def cancelar_trabajo() -> None:
    remoto = _trabajo_de_cola()
    if isinstance(remoto, dict) and remoto.get("estado") in ("preparando", "en_curso"):
        try:
            _cola().pedir_cancelacion(remoto["id"])
        except Exception:
            pass
    with _REGISTRO["lock"]:
        trabajo = _REGISTRO["trabajo"]
        if isinstance(trabajo, dict) and trabajo.get("estado") in ("preparando", "en_curso"):
            # Se marca cancelado al instante (libera el bloqueo); el hilo se detiene en el próximo bloque.
            trabajo["cancelar_evt"].set()
            trabajo["estado"] = "cancelado"
            trabajo["fin_epoch"] = time.time()


def tomar_resultado_terminado() -> dict | None:
    """Devuelve el trabajo terminado una sola vez (para mostrar el aviso) y lo retira."""
    with _REGISTRO["lock"]:
        trabajo = _REGISTRO["trabajo"]
        if isinstance(trabajo, dict) and trabajo.get("estado") in ("completado", "cancelado", "error"):
            _REGISTRO["trabajo"] = None
            return {k: v for k, v in trabajo.items() if k not in ("cancelar_evt", "hilo")}
    remoto = _trabajo_de_cola()
    if isinstance(remoto, dict) and remoto.get("estado") in ("completado", "cancelado", "error"):
        try:
            if _cola().marcar_consumido(remoto["id"]):
                return remoto
        except Exception:
            return None
    return None


def _actualizar_propio(trabajo: dict, **cambios) -> None:
    """Actualiza el trabajo de ESTE hilo (aunque ya no sea el registrado) sin pisar una cancelación."""
    with _REGISTRO["lock"]:
        if trabajo.get("estado") == "cancelado" and cambios.get("estado") not in (None, "cancelado"):
            cambios = {k: v for k, v in cambios.items() if k != "estado"}
        trabajo.update(cambios)


def _ejecutar(
    *,
    instantes,
    datos_mtf_raw: dict,
    marco: str,
    params: dict,
    desde_ts_iso: str,
    hasta_ts_iso: str | None,
    incluir_desde: bool,
    tickers_permitidos,
    estado_ui: dict,
    cancelar_evt: threading.Event,
    trabajo: dict,
    notificar=None,
) -> None:
    def _actualizar(**cambios) -> None:
        _actualizar_propio(trabajo, **cambios)
        if notificar is not None:
            # Motor: publica el avance en la cola; si la interfaz pidió cancelar, se detiene.
            try:
                if notificar(dict(cambios)):
                    cancelar_evt.set()
            except Exception:
                pass

    try:
        from replay_engine import recortar_datos_mtf_en_instante
        from signal_history import SignalHistoryManager
        from ui.market_service import MarketDataService

        def _evaluador(params: dict, datos_mtf: dict):
            fn = MarketDataService.construir_advisor_y_tableros
            try:
                return fn(params=params, datos_mtf=datos_mtf, estado_ui=dict(estado_ui))
            except TypeError as exc:
                # Evaluadores sin el parámetro estado_ui (versiones previas o sustitutos en pruebas)
                if "estado_ui" not in str(exc):
                    raise
                return fn(params=params, datos_mtf=datos_mtf)

        total = len(
            SignalHistoryManager.seleccionar_instantes_retrospectivos(
                instantes,
                desde_ts_iso=desde_ts_iso,
                hasta_ts_iso=hasta_ts_iso,
                incluir_desde=incluir_desde,
            )
        )
        _actualizar(estado="en_curso", velas_total=total)

        desde = desde_ts_iso
        incluir = incluir_desde
        hechas = 0
        nuevas = 0
        while True:
            if cancelar_evt.is_set():
                _actualizar(estado="cancelado", fin_epoch=time.time())
                return
            res = SignalHistoryManager.ejecutar_barrido_retrospectivo(
                instantes=instantes,
                datos_mtf_raw=datos_mtf_raw,
                marco=marco,
                params=params,
                desde_ts_iso=desde,
                hasta_ts_iso=hasta_ts_iso,
                incluir_desde=incluir,
                recortador_fn=recortar_datos_mtf_en_instante,
                evaluador_fn=_evaluador,
                tickers_permitidos=tickers_permitidos,
                max_velas=_VELAS_POR_BLOQUE,
            )
            hechas += int(res.get("velas_evaluadas", 0))
            nuevas += int(res.get("senales_nuevas", 0))
            ultimo = res.get("ultimo_ts_iso")
            _actualizar(
                velas_hechas=min(hechas, total) if total else hechas,
                senales_nuevas=nuevas,
                ultimo_ts_iso=ultimo or desde,
            )
            if res.get("completado", True) or not ultimo:
                _actualizar(estado="completado", fin_epoch=time.time())
                return
            desde = str(ultimo)
            incluir = False
    except Exception as exc:  # pragma: no cover - se informa en la interfaz
        _actualizar(
            estado="error",
            error=f"{type(exc).__name__}: {exc}",
            traza=traceback.format_exc(),
            fin_epoch=time.time(),
        )


def iniciar_trabajo(
    *,
    instantes,
    datos_mtf_raw: dict,
    marco: str,
    params: dict,
    desde_ts_iso: str,
    hasta_ts_iso: str | None,
    incluir_desde: bool,
    tickers_permitidos,
    estado_ui: dict,
    etiqueta_destino: str,
) -> bool:
    """Lanza el barrido (en el motor si está activo; si no, en un hilo). False si ya hay uno en curso."""
    if hay_trabajo_en_curso():
        return False
    if _motor_activo() and _cola() is not None:
        permitidos = set(tickers_permitidos) if tickers_permitidos is not None else None
        # El barrido solo evalúa los activos permitidos (+ SPY como referencia): solo esos viajan al motor.
        datos_envio = (
            {
                tk: v
                for tk, v in datos_mtf_raw.items()
                if str(tk).strip().upper() in {str(t).strip().upper() for t in permitidos} | {"SPY"}
            }
            if permitidos is not None
            else dict(datos_mtf_raw)
        )
        info = {
            "marco": str(marco),
            "desde_ts_iso": str(desde_ts_iso),
            "hasta_ts_iso": hasta_ts_iso,
            "etiqueta_destino": etiqueta_destino,
            "ultimo_ts_iso": str(desde_ts_iso),
            "velas_total": None,
            "velas_hechas": 0,
            "senales_nuevas": 0,
            "inicio_epoch": time.time(),
        }
        datos = dict(
            instantes=list(instantes),
            datos_mtf_raw=datos_envio,
            marco=marco,
            params=dict(params),
            desde_ts_iso=str(desde_ts_iso),
            hasta_ts_iso=hasta_ts_iso,
            incluir_desde=bool(incluir_desde),
            tickers_permitidos=permitidos,
            estado_ui=dict(estado_ui),
        )
        try:
            return _cola().encolar(TIPO_COLA, datos, info) is not None
        except Exception:
            pass  # si la cola falla, se hace como siempre (hilo local)
    with _REGISTRO["lock"]:
        previo = _REGISTRO["trabajo"]
        if isinstance(previo, dict) and previo.get("estado") in ("preparando", "en_curso"):
            return False
        cancelar_evt = threading.Event()
        trabajo = {
            "estado": "preparando",
            "marco": str(marco),
            "desde_ts_iso": str(desde_ts_iso),
            "hasta_ts_iso": hasta_ts_iso,
            "etiqueta_destino": etiqueta_destino,
            "ultimo_ts_iso": str(desde_ts_iso),
            "velas_total": None,
            "velas_hechas": 0,
            "senales_nuevas": 0,
            "inicio_epoch": time.time(),
            "cancelar_evt": cancelar_evt,
        }
        hilo = threading.Thread(
            target=_ejecutar,
            kwargs=dict(
                instantes=list(instantes),
                datos_mtf_raw=datos_mtf_raw,
                marco=marco,
                params=dict(params),
                desde_ts_iso=str(desde_ts_iso),
                hasta_ts_iso=hasta_ts_iso,
                incluir_desde=bool(incluir_desde),
                tickers_permitidos=(
                    set(tickers_permitidos) if tickers_permitidos is not None else None
                ),
                estado_ui=dict(estado_ui),
                cancelar_evt=cancelar_evt,
                trabajo=trabajo,
            ),
            name="warren-grabacion-retro",
            daemon=True,
        )
        trabajo["hilo"] = hilo
        _REGISTRO["trabajo"] = trabajo
    hilo.start()
    return True


def ejecutar_trabajo_de_cola(info: dict, datos: dict) -> None:
    """Lo llama el motor: corre una grabación retrospectiva encargada por la interfaz."""
    cola = _cola()
    id_t = info["id"]
    cancelar_evt = threading.Event()
    trabajo = {k: v for k, v in info.items() if k not in ("id", "tipo", "cancelar", "consumido")}
    _ejecutar(
        **datos,
        cancelar_evt=cancelar_evt,
        trabajo=trabajo,
        notificar=lambda cambios: cola.actualizar(id_t, **cambios),
    )
    # Garantiza un estado final aunque el barrido termine sin publicarlo
    if trabajo.get("estado") not in ("completado", "cancelado", "error"):
        cola.actualizar(id_t, estado="error", error="El trabajo terminó sin estado final.", fin_epoch=time.time())


def consumir_resultado_en_sesion(session_state) -> bool:
    """
    Si la grabación en segundo plano terminó, guarda en la sesión los avisos de fin
    (pantalla principal: `_retro_feedback`; sidebar de Replay: `_retro_msg_sidebar`).
    Devuelve True si había un resultado que consumir.
    """
    res = tomar_resultado_terminado()
    if not isinstance(res, dict):
        return False
    estado = str(res.get("estado") or "")
    hechas = int(res.get("velas_hechas", 0) or 0)
    nuevas = int(res.get("senales_nuevas", 0) or 0)
    destino = res.get("etiqueta_destino") or "el presente"
    if estado == "completado":
        session_state["_retro_feedback"] = (
            "success" if nuevas > 0 else "info",
            f"📼 **Grabación retrospectiva completada** hasta **{destino}**: "
            f"{hechas} vela(s) recorrida(s), **{nuevas}** señal(es) nueva(s) registrada(s).",
        )
        session_state["_retro_msg_sidebar"] = (
            "success",
            f"✅ **Grabación de sesión retrospectiva exitosa** (hasta {destino}): "
            f"{hechas} vela(s) recorrida(s), {nuevas} señal(es) nueva(s).",
        )
    elif estado == "cancelado":
        txt = (
            f"⏹️ Grabación retrospectiva cancelada: {hechas} vela(s) recorrida(s), "
            f"**{nuevas}** señal(es) nueva(s) registrada(s). Las señales ya grabadas se conservan."
        )
        session_state["_retro_feedback"] = ("info", txt)
        session_state["_retro_msg_sidebar"] = ("info", txt)
    else:
        txt = (
            f"❌ La grabación retrospectiva se detuvo por un error: {res.get('error', '')}. "
            f"Se conservan las {nuevas} señal(es) ya registrada(s)."
        )
        session_state["_retro_feedback"] = ("error", txt)
        session_state["_retro_msg_sidebar"] = ("error", txt)
    return True
