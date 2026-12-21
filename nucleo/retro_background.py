"""
Grabación retrospectiva en segundo plano (sin dependencia de Streamlit ni ui/).

Al salir de Modo Replay con una grabación retrospectiva activa, el barrido hasta el fin
(o hasta el presente) se ejecuta en un hilo aparte o se delega al motor mediante la cola
de trabajos (`nucleo/cola_trabajos.py`).
"""
from __future__ import annotations

import sys
import threading
import time
import traceback
import uuid

_RETRO_BACKGROUND_REV = 5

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
    _REGISTRO = {"lock": threading.Lock(), "trabajo": None, "trabajos": {}}
    setattr(sys, "_warren_retro_bg_registro", _REGISTRO)
elif "trabajos" not in _REGISTRO:
    _REGISTRO["trabajos"] = {}


TIPO_COLA = "grabacion_retro"
_ESTADOS_ACTIVOS = ("preparando", "en_curso")
_ESTADOS_FINALES = ("completado", "cancelado", "error")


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


def _normalizar_remoto(t: dict) -> dict:
    d = dict(t)
    if d.get("estado") == "pendiente":
        d["estado"] = "preparando"  # para la interfaz es lo mismo: aún no empieza
    d["en_motor"] = True
    return d


def _trabajos_de_cola() -> list[dict]:
    cola = _cola()
    if cola is None:
        return []
    try:
        if hasattr(cola, "listar_no_consumidos"):
            lista = cola.listar_no_consumidos(TIPO_COLA)
        else:
            uno = cola.ultimo_no_consumido(TIPO_COLA)
            lista = [uno] if isinstance(uno, dict) else []
    except Exception:
        return []
    return [_normalizar_remoto(t) for t in lista if isinstance(t, dict)]


def _trabajo_de_cola() -> dict | None:
    todos = _trabajos_de_cola()
    return todos[0] if todos else None


def _limpiar_dict_local(trabajo: dict) -> dict:
    return {k: v for k, v in trabajo.items() if k not in ("cancelar_evt", "hilo")}


def _trabajos_locales() -> list[dict]:
    with _REGISTRO["lock"]:
        mapa = _REGISTRO.get("trabajos") or {}
        lista = [_limpiar_dict_local(t) for t in mapa.values() if isinstance(t, dict)]
        legado = _REGISTRO.get("trabajo")
        if isinstance(legado, dict) and str(legado.get("id") or "") not in mapa:
            lista.append(_limpiar_dict_local(legado))
    lista.sort(key=lambda t: float(t.get("inicio_epoch") or 0.0), reverse=True)
    return lista


def _estado_local() -> dict | None:
    locales = _trabajos_locales()
    return locales[0] if locales else None


def listar_trabajos() -> list[dict]:
    """Todos los trabajos activos y terminados sin recoger (locales + motor), activos primero."""
    vistos: set[str] = set()
    combinados: list[dict] = []
    for t in (*_trabajos_locales(), *_trabajos_de_cola()):
        tid = str(t.get("id") or "")
        if tid and tid in vistos:
            continue
        if tid:
            vistos.add(tid)
        combinados.append(t)
    combinados.sort(
        key=lambda t: (
            0 if t.get("estado") in _ESTADOS_ACTIVOS else 1,
            -float(t.get("inicio_epoch") or t.get("creado") or 0.0),
        )
    )
    return combinados


def marcos_en_curso() -> set[str]:
    """Marcos temporales que tienen una grabación retrospectiva en curso en este momento."""
    return {
        str(t.get("marco") or "").strip()
        for t in listar_trabajos()
        if t.get("estado") in _ESTADOS_ACTIVOS and str(t.get("marco") or "").strip()
    }


def estado_trabajo() -> dict | None:
    """Copia del trabajo más relevante (o None si no hay): primero activos, luego último terminado."""
    todos = listar_trabajos()
    return todos[0] if todos else None


def hay_trabajo_en_curso() -> bool:
    return any(t.get("estado") in _ESTADOS_ACTIVOS for t in listar_trabajos())


def cancelar_trabajo(id_trabajo: str | None = None) -> None:
    """Cancela un trabajo específico por `id_trabajo`, o todos los trabajos activos si `id_trabajo` es None."""
    for remoto in _trabajos_de_cola():
        if remoto.get("estado") not in _ESTADOS_ACTIVOS:
            continue
        if id_trabajo is not None and str(remoto.get("id") or "") != str(id_trabajo):
            continue
        try:
            _cola().pedir_cancelacion(remoto["id"])
        except Exception:
            pass
    with _REGISTRO["lock"]:
        mapa = _REGISTRO.get("trabajos") or {}
        candidatos = [t for t in mapa.values() if isinstance(t, dict)]
        legado = _REGISTRO.get("trabajo")
        if isinstance(legado, dict) and legado not in candidatos:
            candidatos.append(legado)
        for trabajo in candidatos:
            if trabajo.get("estado") not in _ESTADOS_ACTIVOS:
                continue
            if id_trabajo is not None and str(trabajo.get("id") or "") != str(id_trabajo):
                continue
            # Se marca cancelado al instante (libera el bloqueo); el hilo se detiene en el próximo bloque.
            evt = trabajo.get("cancelar_evt")
            if evt is not None:
                evt.set()
            trabajo["estado"] = "cancelado"
            trabajo["fin_epoch"] = time.time()


def tomar_resultado_terminado(id_trabajo: str | None = None) -> dict | None:
    """Devuelve el trabajo terminado pedido (o el más reciente) una sola vez y lo retira."""
    with _REGISTRO["lock"]:
        mapa = _REGISTRO.get("trabajos") or {}
        if id_trabajo is not None:
            t_loc = mapa.get(str(id_trabajo))
            if isinstance(t_loc, dict) and t_loc.get("estado") in _ESTADOS_FINALES:
                mapa.pop(str(id_trabajo), None)
                if _REGISTRO.get("trabajo") is t_loc:
                    _REGISTRO["trabajo"] = None
                return _limpiar_dict_local(t_loc)
        else:
            terminados = [t for t in mapa.values() if isinstance(t, dict) and t.get("estado") in _ESTADOS_FINALES]
            if terminados:
                terminados.sort(key=lambda t: float(t.get("fin_epoch") or t.get("inicio_epoch") or 0.0), reverse=True)
                elegido = terminados[0]
                mapa.pop(str(elegido.get("id") or ""), None)
                if _REGISTRO.get("trabajo") is elegido:
                    _REGISTRO["trabajo"] = None
                return _limpiar_dict_local(elegido)
            legado = _REGISTRO.get("trabajo")
            if isinstance(legado, dict) and legado.get("estado") in _ESTADOS_FINALES:
                _REGISTRO["trabajo"] = None
                return _limpiar_dict_local(legado)
    for remoto in _trabajos_de_cola():
        if remoto.get("estado") not in _ESTADOS_FINALES:
            continue
        if id_trabajo is not None and str(remoto.get("id") or "") != str(id_trabajo):
            continue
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
    evaluador_base_fn=None,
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
        from nucleo.market_service import MarketDataService

        def _evaluador(params: dict, datos_mtf: dict):
            fn = evaluador_base_fn or MarketDataService.construir_advisor_y_tableros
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
    evaluador_base_fn=None,
    permitir_multiples: bool = False,
) -> bool:
    """Lanza el barrido (en el motor si está activo; si no, en un hilo). False si ya hay conflicto.
    Con `permitir_multiples=True`, permite grabar varios marcos en simultáneo (uno activo por marco)."""
    marco_str = str(marco).strip()
    if permitir_multiples:
        if marco_str in marcos_en_curso():
            return False
    elif hay_trabajo_en_curso():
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
            "marco": marco_str,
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
            marco=marco_str,
            params=dict(params),
            desde_ts_iso=str(desde_ts_iso),
            hasta_ts_iso=hasta_ts_iso,
            incluir_desde=bool(incluir_desde),
            tickers_permitidos=permitidos,
            estado_ui=dict(estado_ui),
        )
        try:
            clave_u = marco_str if permitir_multiples else None
            return _cola().encolar(TIPO_COLA, datos, info, clave_unica=clave_u) is not None
        except Exception:
            pass  # si la cola falla, se hace como siempre (hilo local)
    with _REGISTRO["lock"]:
        mapa = _REGISTRO.setdefault("trabajos", {})
        if permitir_multiples:
            if any(
                isinstance(t, dict)
                and t.get("estado") in _ESTADOS_ACTIVOS
                and str(t.get("marco") or "").strip() == marco_str
                for t in mapa.values()
            ):
                return False
        else:
            previo = _REGISTRO.get("trabajo")
            if isinstance(previo, dict) and previo.get("estado") in _ESTADOS_ACTIVOS:
                return False
            if any(isinstance(t, dict) and t.get("estado") in _ESTADOS_ACTIVOS for t in mapa.values()):
                return False
        cancelar_evt = threading.Event()
        id_local = f"local_{uuid.uuid4().hex[:10]}"
        trabajo = {
            "id": id_local,
            "estado": "preparando",
            "marco": marco_str,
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
                marco=marco_str,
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
                evaluador_base_fn=evaluador_base_fn,
            ),
            name=f"warren-grabacion-retro-{marco_str}",
            daemon=True,
        )
        trabajo["hilo"] = hilo
        mapa[id_local] = trabajo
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
