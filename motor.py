"""
Motor en segundo plano de Warren Strategy.

Corre aparte de la interfaz (API FastAPI + React): en cada cierre de vela de 5 minutos descarga los datos,
evalúa con la última configuración guardada por la interfaz, graba las señales en vivo y envía
las notificaciones ntfy de señales. Así siguen funcionando aunque cierres el navegador.
Además procesa la cola de trabajos que encarga la interfaz (grabaciones retrospectivas).

Uso:
    .venv/bin/python motor.py            # bucle continuo
    .venv/bin/python motor.py --una-vez  # un solo ciclo (para probar)
"""
from __future__ import annotations

import argparse
import logging
import os
import signal
import sys
import threading
import time
import traceback
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

RAIZ = str(Path(__file__).resolve().parent)
if RAIZ not in sys.path:
    sys.path.insert(0, RAIZ)

from nucleo import motor_estado  # noqa: E402

TZ_NY = ZoneInfo("America/New_York")
INTERVALO_LATIDO_SEG = 15.0

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [motor] %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
log = logging.getLogger("motor")


_ESTADO_LOCK = threading.Lock()


def _hilo_latido(detener: threading.Event, estado: dict) -> None:
    while not detener.is_set():
        try:
            with _ESTADO_LOCK:
                snap = dict(estado)
            motor_estado.escribir_latido(**snap)
        except Exception as exc:
            log.error("Error escribiendo latido: %s", exc)
        detener.wait(INTERVALO_LATIDO_SEG)


def _hilo_cola_trabajos(detener: threading.Event, estado: dict) -> None:
    """Procesa los trabajos que encarga la interfaz (p. ej. grabaciones retrospectivas en varios marcos a la vez)."""
    from nucleo import cola_trabajos, retro_background

    ejecutores = {retro_background.TIPO_COLA: retro_background.ejecutar_trabajo_de_cola}
    max_concurrentes = 6
    semaforo = threading.Semaphore(max_concurrentes)
    activos: dict[str, str] = {}
    try:
        n = cola_trabajos.reencolar_interrumpidos()
        if n:
            log.info("Trabajos interrumpidos vueltos a la cola: %s", n)
        cola_trabajos.limpiar_viejos()
    except Exception as exc:
        log.error("Cola de trabajos no disponible: %s", exc)

    def _correr_trabajo(info: dict, datos: dict) -> None:
        id_t = str(info["id"])
        tipo_t = str(info.get("tipo") or "")
        marco_t = str(info.get("marco") or "")
        etq = f"{tipo_t}:{marco_t}" if marco_t else tipo_t
        fn = ejecutores.get(tipo_t)
        log.info("Trabajo %s (%s) iniciado", id_t[:8], etq)
        with _ESTADO_LOCK:
            activos[id_t] = etq
            estado["trabajo_actual"] = ", ".join(activos.values())
        t0 = time.time()
        try:
            if fn is None:
                cola_trabajos.actualizar(
                    id_t,
                    estado="error",
                    error="Tipo de trabajo desconocido",
                    fin_epoch=time.time(),
                )
            else:
                fn(info, datos)
        except Exception as exc:
            log.error("Trabajo %s (%s) con error: %s\n%s", id_t[:8], etq, exc, traceback.format_exc())
            try:
                cola_trabajos.actualizar(id_t, estado="error", error=str(exc), fin_epoch=time.time())
            except Exception:
                pass
        finally:
            with _ESTADO_LOCK:
                activos.pop(id_t, None)
                if activos:
                    estado["trabajo_actual"] = ", ".join(activos.values())
                else:
                    estado.pop("trabajo_actual", None)
            semaforo.release()
            log.info("Trabajo %s (%s) terminado en %.1f s", id_t[:8], etq, time.time() - t0)

    while not detener.is_set():
        if not semaforo.acquire(timeout=0.5):
            continue
        try:
            siguiente = cola_trabajos.tomar_siguiente()
        except Exception as exc:
            log.error("Error leyendo la cola: %s", exc)
            siguiente = None
        if siguiente is None:
            semaforo.release()
            detener.wait(1.0)
            continue
        info, datos = siguiente
        hilo_w = threading.Thread(
            target=_correr_trabajo,
            args=(info, datos),
            daemon=True,
            name=f"motor-trabajo-{str(info['id'])[:8]}",
        )
        hilo_w.start()


def _ultimo_cierre_mercado_ny(extendido: bool) -> float:
    """Epoch del último cierre de mercado NY (L–V 16:05 o 20:05 con extendido) ya transcurrido."""
    from datetime import timedelta

    from nucleo import sesion_bolsa

    def _cierre(dia) -> datetime:
        fin = sesion_bolsa.hora_cierre_extendido(dia) if extendido else sesion_bolsa.hora_cierre(dia)
        return datetime(dia.year, dia.month, dia.day, fin.hour, fin.minute + 5, 0, tzinfo=TZ_NY)

    ahora = datetime.now(TZ_NY)
    dia = ahora.date()
    if dia.weekday() < 5 and not sesion_bolsa.festivo(dia) and ahora >= _cierre(dia):
        return _cierre(dia).timestamp()
    dia -= timedelta(days=1)
    while dia.weekday() >= 5 or sesion_bolsa.festivo(dia):
        dia -= timedelta(days=1)
    return _cierre(dia).timestamp()


def _datos_vivo_config_desactualizada(foto: dict) -> bool:
    """True si `datos_vivo.pkl` falta, cambió la config de descarga (periodo, horario_extendido, solo_velas_cerradas)
    o faltan tickers requeridos. Aplica incluso con mercado cerrado o `auto_refresh=False`."""
    from nucleo import ciclo_vivo

    params = foto.get("params") if isinstance(foto.get("params"), dict) else {}
    if not params:
        return False
    meta = motor_estado.leer_meta_datos_vivo()
    if not isinstance(meta, dict) or meta.get("descargado_en") is None:
        return True
    if list(meta.get("config") or []) != ciclo_vivo._config_descarga(params):
        return True
    requeridos = set(ciclo_vivo.tickers_requeridos(params, foto))
    if not requeridos <= set(meta.get("tickers") or ()):
        return True
    return False


def _datos_vivo_incompletos(foto: dict) -> bool:
    """True si `datos_vivo.pkl` requiere descarga: cambió config/tickers o (con auto_refresh activo) es anterior al último cierre NY."""
    params = foto.get("params") if isinstance(foto.get("params"), dict) else {}
    if not params:
        return False
    if _datos_vivo_config_desactualizada(foto):
        return True
    if not bool(params.get("auto_refresh", True)):
        return False
    meta = motor_estado.leer_meta_datos_vivo()
    if not isinstance(meta, dict) or meta.get("descargado_en") is None:
        return True
    try:
        desc_en = float(meta["descargado_en"])
    except (TypeError, ValueError):
        return True
    cierre_ts = _ultimo_cierre_mercado_ny(bool(params.get("horario_extendido", False)))
    if desc_en < cierre_ts:
        return True
    return False


def _mercado_en_ventana(foto: dict | None = None) -> bool:
    """¿Estamos en el horario que ve el usuario? Con horario extendido, 04:00–20:05 NY; si no, el regular
    (09:30–16:05 NY), de lunes a viernes. Fuera de él no se descarga, evalúa ni avisa nada."""
    from sync_scheduler import es_mercado_abierto_ny

    if foto is None:
        foto = motor_estado.leer_foto_config() or {}
    extendido = bool(((foto or {}).get("params") or {}).get("horario_extendido", False))
    return es_mercado_abierto_ny(datetime.now(TZ_NY), incluir_extendido=extendido)


def _pares_en_marcha(foto: dict | None) -> bool:
    """Con la bolsa cerrada, ¿hay criptos o divisas que seguir ahora? Se mueven de noche y, las criptos, en fin de semana."""
    from nucleo.ciclo_vivo import pares_en_marcha

    params = (foto or {}).get("params")
    try:
        return isinstance(params, dict) and bool(pares_en_marcha(params, foto))
    except Exception:
        return False


def _correr_ciclo(memoria: dict, estado: dict, solo_pares: bool = False) -> None:
    from nucleo.ciclo_vivo import ejecutar_ciclo

    t0 = time.time()
    try:
        res = ejecutar_ciclo(memoria, solo_pares=True) if solo_pares else ejecutar_ciclo(memoria)
    except Exception as exc:  # el motor nunca se cae por un ciclo fallido
        log.error("Ciclo con error: %s\n%s", exc, traceback.format_exc())
        with _ESTADO_LOCK:
            estado["ultimo_ciclo"] = {"estado": "error", "detalle": str(exc), "ts": time.time()}
        return
    res["duracion_seg"] = round(time.time() - t0, 1)
    res["ts"] = time.time()
    with _ESTADO_LOCK:
        estado["ultimo_ciclo"] = res
    log.info("Ciclo: %s", res)


# Revisión de cambios de ajustes entre cierres de vela.
_SEG_REVISION_AJUSTES = 0.5
_SEG_CALMA_AJUSTES = 3.0


def _firma_ajustes(foto: dict) -> str | None:
    """Ajustes que, si cambian en la interfaz, hacen reevaluar ya: los de evaluación (del marco activo y
    de cada marco vigilado) y los de a quién y qué se avisa (canales, interruptor maestro, casillas,
    alcances, tipos, alertas de precio, movimientos…). None si la interfaz aún no ha enviado ajustes."""
    from nucleo.ciclo_vivo import firma_eval_vigilados, firma_notificaciones

    foto = foto or {}
    if foto.get("firma_eval") is None:
        return None
    try:
        notif = firma_notificaciones(foto)
    except Exception:
        notif = ""
    try:
        eval_vig = firma_eval_vigilados(foto)
    except Exception:
        eval_vig = ""
    return f"{foto.get('firma_eval')}\n{notif}\n{eval_vig}"


def _esperar_cierre_o_cambio(detener: threading.Event, hasta: float, firma_ciclo) -> None:
    """Espera al próximo cierre de vela, salvo que en la interfaz cambien los ajustes de evaluación
    (umbral de confluencia, pesos, filtros…) o los de notificaciones (casillas, alcances, tipos,
    activos, dirección y % mínimo de movimientos): entonces vuelve antes para reevaluar con las velas
    ya cerradas y avisar sin esperar al siguiente cierre. Espera unos segundos sin más cambios, para no reevaluar por cada paso de un
    deslizador."""
    firma_vista = firma_ciclo
    cambio_en = None
    desact_en = None
    while not detener.is_set():
        ahora = time.time()
        if ahora >= hasta:
            return
        foto_actual = None
        try:
            foto_actual = motor_estado.leer_foto_config() or {}
        except Exception:
            foto_actual = None
        if isinstance(foto_actual, dict) and _datos_vivo_config_desactualizada(foto_actual):
            if desact_en is None:
                desact_en = ahora
            elif ahora - desact_en >= 1.0:
                log.info("Configuración de descarga o tickers cambiada (horario extendido / historial / velas cerradas): se actualizan velas ahora.")
                return
        else:
            desact_en = None
        if firma_ciclo is not None and isinstance(foto_actual, dict):
            try:
                firma_actual = _firma_ajustes(foto_actual)
            except Exception:
                firma_actual = firma_vista
            if firma_actual is not None and firma_actual != firma_vista:
                firma_vista = firma_actual
                cambio_en = ahora
            if (
                cambio_en is not None
                and firma_vista != firma_ciclo
                and ahora - cambio_en >= _SEG_CALMA_AJUSTES
                and (_mercado_en_ventana(foto_actual) or _pares_en_marcha(foto_actual))
            ):
                log.info("Ajustes de evaluación o de notificaciones cambiados en la interfaz: se reevalúa ahora.")
                return
        detener.wait(max(0.2, min(_SEG_REVISION_AJUSTES, hasta - ahora)))


def _proceso_vivo(pid: int) -> bool:
    """¿Sigue vivo el proceso `pid`? En Windows no se usa os.kill(pid, 0): allí CIERRA el proceso."""
    if pid <= 0:
        return False
    if os.name == "nt":
        import ctypes

        kernel32 = ctypes.windll.kernel32
        handle = kernel32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
        if not handle:
            return False
        try:
            codigo = ctypes.c_ulong()
            ok = kernel32.GetExitCodeProcess(handle, ctypes.byref(codigo))
            return bool(ok) and codigo.value == 259  # STILL_ACTIVE
        finally:
            kernel32.CloseHandle(handle)
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def main() -> int:
    ap = argparse.ArgumentParser(description="Motor en segundo plano de Warren Strategy")
    ap.add_argument("--una-vez", action="store_true", help="Corre un ciclo y termina")
    ap.add_argument("--forzar", action="store_true", help="Corre aunque el mercado esté cerrado")
    args = ap.parse_args()

    from nucleo.ciclo_vivo import preparar_entorno_sin_interfaz
    import config
    from sync_scheduler import proximo_cierre_epoch

    preparar_entorno_sin_interfaz()
    from nucleo import macro_automatico

    # El motor es la app real: puede descargar el VIX diario para el Contexto Macro automático.
    macro_automatico.habilitar_descarga()
    from nucleo import cuentas

    cuentas.asegurar_foto()
    from nucleo import coinbase

    # 🪙 Y las velas de las criptos de Coinbase.
    coinbase.habilitar()
    from nucleo import contado

    # 📐 Y los índices, al precio de contado.
    contado.habilitar()

    lat = motor_estado.leer_latido()
    if not args.una_vez and motor_estado.motor_activo() and lat and int(lat.get("pid", 0)) != os.getpid():
        try:
            if _proceso_vivo(int(lat["pid"])):
                log.error("Ya hay un motor corriendo (pid %s). Saliendo.", lat["pid"])
                return 1
        except (OSError, ValueError, TypeError):
            pass  # latido de un proceso que ya no existe

    memoria: dict = {}
    if args.una_vez:
        _correr_ciclo(memoria, {})
        return 0

    detener = threading.Event()
    estado: dict = {"inicio": time.time()}

    def _salir(*_a):
        detener.set()

    signal.signal(signal.SIGINT, _salir)
    signal.signal(signal.SIGTERM, _salir)

    hilo = threading.Thread(target=_hilo_latido, args=(detener, estado), daemon=True)
    hilo.start()
    # El latido va primero: la interfaz solo encarga trabajos si ve al motor vivo.
    threading.Thread(target=_hilo_cola_trabajos, args=(detener, estado), daemon=True,
                     name="motor-cola-trabajos").start()
    from nucleo import calendario_macro

    # 💼 Si esta cuenta no es la que está abierta, sus eventos los pone al día su motor.
    calendario_macro.iniciar_en_motor()
    intervalo = int(getattr(config, "SYNC_INTERVALO_SEG", 300))
    log.info("Motor iniciado (pid %s). Ctrl+C para detener.", os.getpid())

    try:
        while not detener.is_set():
            foto = motor_estado.leer_foto_config() or {}
            params = foto.get("params") or {}
            firma_ciclo = _firma_ajustes(foto)
            buffer_seg = int(params.get("sync_buffer_seg", getattr(config, "SYNC_BUFFER_CIERRE_SEG", 15)))
            buffer_seg = max(0, min(buffer_seg, intervalo - 1))
            if args.forzar or _mercado_en_ventana(foto):
                _correr_ciclo(memoria, estado)
            else:
                if _datos_vivo_incompletos(foto):
                    try:
                        from nucleo.ciclo_vivo import publicar_velas_silencioso

                        res_sil = publicar_velas_silencioso(params, foto, memoria)
                        log.info(
                            "Mercado cerrado pero datos previos al último cierre: velas actualizadas en silencio (%s activos).",
                            res_sil.get("n_tickers", 0),
                        )
                    except Exception as exc:
                        log.error("Error al completar velas fuera de horario: %s", exc)
                if _pares_en_marcha(foto):
                    _correr_ciclo(memoria, estado, solo_pares=True)
                with _ESTADO_LOCK:
                    estado["ultimo_ciclo"] = {"estado": "mercado_cerrado", "ts": time.time()}
            hasta = proximo_cierre_epoch(time.time(), intervalo, buffer_seg)
            _esperar_cierre_o_cambio(detener, hasta, firma_ciclo)
    finally:
        detener.set()
        motor_estado.borrar_latido()
        log.info("Motor detenido.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
