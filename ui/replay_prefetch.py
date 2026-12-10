"""Precálculo en segundo plano de las velas vecinas del Modo Replay.

Mientras el usuario mira una vela del Replay, un único hilo trabajador prepara las vecinas: recorta
los datos a ese instante y evalúa el Cuadro con la misma configuración. Al pulsar ⏭/⏮ la interfaz
toma el resultado ya hecho en vez de recalcularlo.

- Hay un solo trabajador y una cola: cada paso del Replay REEMPLAZA la cola con las vecinas de la
  vela nueva, así no se acumulan cálculos viejos compitiendo por el procesador.
- Si la vela pedida se está calculando justo en ese momento, se espera a que termine; si solo estaba
  en cola, se quita de la cola y la interfaz la calcula como siempre.
- Si algo falla o no coincide la configuración, la interfaz calcula como siempre.
"""

from __future__ import annotations

import sys
import threading
import time
from collections import OrderedDict

_REV = 3

# Registro global (en `sys` para sobrevivir a recargas del módulo con runOnSave).
_REG = getattr(sys, "_warren_replay_prefetch", None)
if _REG is None or _REG.get("rev") != _REV:
    _REG = {
        "rev": _REV,
        "cond": threading.Condition(),
        "res": OrderedDict(),
        "cola": [],
        "actual": None,  # clave que se está calculando ahora
        "evento_actual": None,
        "hilo": None,
        "ocupados": {},  # dibujos de la interfaz en curso: token -> inicio (monotonic)
    }
    setattr(sys, "_warren_replay_prefetch", _REG)

# 3 velas adelante + 3 atrás + la actual (para volver a ella sin recalcular) y algo de margen.
_MAX_RESULTADOS = 8
_ESPERA_MAX_SEG = 20.0
# Un dibujo de la interfaz que no avisó que terminó (p. ej. se cortó) deja de contar tras esto.
_OCUPADO_MAX_SEG = 15.0


def interfaz_dibujando() -> object:
    """Marca que la interfaz empezó a dibujar: el trabajador no empieza otro cálculo mientras tanto,
    para no quitarle procesador a lo que el usuario está esperando. Devuelve un token para `interfaz_lista`."""
    token = object()
    with _REG["cond"]:
        _REG["ocupados"][token] = time.monotonic()
    return token


def interfaz_lista(token: object) -> None:
    with _REG["cond"]:
        _REG["ocupados"].pop(token, None)
        _REG["cond"].notify_all()


def _interfaz_ocupada() -> bool:
    ahora = time.monotonic()
    ocupados = _REG["ocupados"]
    for tk in [tk for tk, t0 in ocupados.items() if ahora - t0 > _OCUPADO_MAX_SEG]:
        ocupados.pop(tk, None)
    return bool(ocupados)


def _copiar_datos(datos: dict) -> dict:
    return {
        tk: ({m: df.copy() for m, df in info.items()} if isinstance(info, dict) else info)
        for tk, info in datos.items()
    }


def tomar(clave_datos: tuple) -> dict | None:
    """Resultado precalculado para `clave_datos` ({"datos", "clave_eval", "evaluacion"}) o None.
    Se conserva en memoria (al volver a esa vela no se recalcula); los datos se entregan como copia."""
    cond = _REG["cond"]
    with cond:
        evento = _REG["evento_actual"] if _REG["actual"] == clave_datos else None
        if evento is None:
            # Si solo estaba en cola, la interfaz la calcula ya: no esperar ni duplicar.
            _REG["cola"] = [t for t in _REG["cola"] if t["clave_datos"] != clave_datos]
    if evento is not None:
        evento.wait(_ESPERA_MAX_SEG)
    with cond:
        entrada = _REG["res"].get(clave_datos)
        if entrada is None:
            return None
        _REG["res"].move_to_end(clave_datos)
    return {**entrada, "datos": _copiar_datos(entrada["datos"])}


def programar(trabajos: list[dict]) -> None:
    """Reemplaza la cola con estos trabajos (en orden), omitiendo los ya hechos o en curso.
    Cada trabajo: {"clave_datos", "clave_eval", "datos_raw", "ts_iso", "marco", "params", "estado_ui"}."""
    cond = _REG["cond"]
    with cond:
        _REG["cola"] = [
            t
            for t in trabajos
            if t["clave_datos"] not in _REG["res"] and t["clave_datos"] != _REG["actual"]
        ]
        # Los que siguen pedidos no se descartan del caché aunque sean los más viejos.
        for t in trabajos:
            if t["clave_datos"] in _REG["res"]:
                _REG["res"].move_to_end(t["clave_datos"])
        hilo = _REG["hilo"]
        if hilo is None or not hilo.is_alive():
            hilo = threading.Thread(target=_trabajador, daemon=True, name="replay-prefetch")
            _REG["hilo"] = hilo
            hilo.start()
        cond.notify_all()


def _trabajador() -> None:
    from replay_engine import recortar_datos_mtf_en_instante
    from ui.market_service import MarketDataService

    cond = _REG["cond"]
    while True:
        with cond:
            # Esperar a que haya trabajo y a que la interfaz no esté dibujando.
            while not _REG["cola"] or _interfaz_ocupada():
                cond.wait(0.25)
            t = _REG["cola"].pop(0)
            clave = t["clave_datos"]
            evento = threading.Event()
            _REG["actual"] = clave
            _REG["evento_actual"] = evento
        try:
            datos = recortar_datos_mtf_en_instante(
                t["datos_raw"], t["ts_iso"], marco_activo=t["marco"]
            )
            evaluacion = MarketDataService.construir_advisor_y_tableros(
                params=t["params"],
                datos_mtf=datos,
                estado_ui=t["estado_ui"],
            )
            with cond:
                _REG["res"][clave] = {
                    "datos": datos,
                    "clave_eval": t["clave_eval"],
                    "evaluacion": evaluacion,
                }
                while len(_REG["res"]) > _MAX_RESULTADOS:
                    _REG["res"].popitem(last=False)
        except Exception:
            pass  # sin precálculo: la interfaz calculará como siempre
        finally:
            with cond:
                _REG["actual"] = None
                _REG["evento_actual"] = None
            evento.set()
