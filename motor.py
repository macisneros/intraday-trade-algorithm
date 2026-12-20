"""
Motor en segundo plano de Warren Strategy.

Corre aparte de la interfaz (Streamlit): en cada cierre de vela de 5 minutos descarga los datos,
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


def _hilo_latido(detener: threading.Event, estado: dict) -> None:
    while not detener.is_set():
        motor_estado.escribir_latido(**estado)
        detener.wait(INTERVALO_LATIDO_SEG)


def _hilo_cola_trabajos(detener: threading.Event, estado: dict) -> None:
    """Procesa los trabajos que encarga la interfaz (p. ej. grabaciones retrospectivas)."""
    from nucleo import cola_trabajos
    from ui import retro_background

    ejecutores = {retro_background.TIPO_COLA: retro_background.ejecutar_trabajo_de_cola}
    try:
        n = cola_trabajos.reencolar_interrumpidos()
        if n:
            log.info("Trabajos interrumpidos vueltos a la cola: %s", n)
        cola_trabajos.limpiar_viejos()
    except Exception as exc:
        log.error("Cola de trabajos no disponible: %s", exc)
    while not detener.is_set():
        try:
            siguiente = cola_trabajos.tomar_siguiente()
        except Exception as exc:
            log.error("Error leyendo la cola: %s", exc)
            siguiente = None
        if siguiente is None:
            detener.wait(1.0)
            continue
        info, datos = siguiente
        fn = ejecutores.get(info.get("tipo"))
        log.info("Trabajo %s (%s) iniciado", info["id"][:8], info.get("tipo"))
        estado["trabajo_actual"] = info.get("tipo")
        t0 = time.time()
        try:
            if fn is None:
                cola_trabajos.actualizar(info["id"], estado="error", error="Tipo de trabajo desconocido",
                                         fin_epoch=time.time())
            else:
                fn(info, datos)
        except Exception as exc:
            log.error("Trabajo %s con error: %s\n%s", info["id"][:8], exc, traceback.format_exc())
            try:
                cola_trabajos.actualizar(info["id"], estado="error", error=str(exc), fin_epoch=time.time())
            except Exception:
                pass
        estado.pop("trabajo_actual", None)
        log.info("Trabajo %s terminado en %.1f s", info["id"][:8], time.time() - t0)


def _mercado_en_ventana(foto: dict | None = None) -> bool:
    """¿Estamos en el horario que ve el usuario? Con horario extendido, 04:00–20:05 NY; si no, el regular
    (09:30–16:05 NY), de lunes a viernes. Fuera de él no se descarga, evalúa ni avisa nada."""
    from sync_scheduler import es_mercado_abierto_ny

    if foto is None:
        foto = motor_estado.leer_foto_config() or {}
    extendido = bool(((foto or {}).get("params") or {}).get("horario_extendido", False))
    return es_mercado_abierto_ny(datetime.now(TZ_NY), incluir_extendido=extendido)


def _correr_ciclo(memoria: dict, estado: dict) -> None:
    from nucleo.ciclo_vivo import ejecutar_ciclo

    t0 = time.time()
    try:
        res = ejecutar_ciclo(memoria)
    except Exception as exc:  # el motor nunca se cae por un ciclo fallido
        log.error("Ciclo con error: %s\n%s", exc, traceback.format_exc())
        estado["ultimo_ciclo"] = {"estado": "error", "detalle": str(exc), "ts": time.time()}
        return
    res["duracion_seg"] = round(time.time() - t0, 1)
    res["ts"] = time.time()
    estado["ultimo_ciclo"] = res
    log.info("Ciclo: %s", res)


# Revisión de cambios de ajustes entre cierres de vela.
_SEG_REVISION_AJUSTES = 0.5
_SEG_CALMA_AJUSTES = 3.0


def _firma_ajustes(foto: dict) -> str | None:
    """Ajustes que, si cambian en la interfaz, hacen reevaluar ya: los de evaluación y los de a quién y
    qué se avisa (señales, desaceleración, posiciones, movimientos…). None si la interfaz aún no ha
    enviado ajustes."""
    from nucleo.ciclo_vivo import firma_notificaciones

    foto = foto or {}
    if foto.get("firma_eval") is None:
        return None
    try:
        notif = firma_notificaciones(foto)
    except Exception:
        notif = ""
    return f"{foto.get('firma_eval')}\n{notif}"


def _esperar_cierre_o_cambio(detener: threading.Event, hasta: float, firma_ciclo) -> None:
    """Espera al próximo cierre de vela, salvo que en la interfaz cambien los ajustes de evaluación
    (umbral de confluencia, pesos, filtros…) o los de notificaciones (casillas, alcances, tipos,
    activos, dirección y % mínimo de movimientos): entonces vuelve antes para reevaluar con las velas
    ya cerradas y avisar sin esperar al siguiente cierre. Espera unos segundos sin más cambios, para no reevaluar por cada paso de un
    deslizador."""
    firma_vista = firma_ciclo
    cambio_en = None
    while not detener.is_set():
        ahora = time.time()
        if ahora >= hasta:
            return
        if firma_ciclo is not None:
            foto_actual = None
            try:
                foto_actual = motor_estado.leer_foto_config() or {}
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
                and _mercado_en_ventana(foto_actual)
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
