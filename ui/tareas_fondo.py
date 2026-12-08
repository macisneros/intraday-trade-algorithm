"""
Gestor mínimo de tareas en segundo plano (hilos) para cálculos que no deben bloquear la UI.

Cada tarea se identifica con una clave hashable. El resultado se guarda en un registro del
proceso (en `sys`, para sobrevivir a recargas del módulo) y se recoge desde la UI con `tomar`.
Las funciones que se ejecutan aquí NO deben usar `st.*` ni `st.session_state`.
"""
from __future__ import annotations

import sys
import threading
import time
import traceback
from typing import Any, Callable

_TAREAS_FONDO_REV = 1
_MAX_EDAD_SEG = 1800.0

_REGISTRO = getattr(sys, "_warren_tareas_fondo", None)
if _REGISTRO is None:
    _REGISTRO = {"lock": threading.Lock(), "tareas": {}}
    setattr(sys, "_warren_tareas_fondo", _REGISTRO)


def _limpiar_viejas(ahora: float) -> None:
    tareas = _REGISTRO["tareas"]
    for k in [k for k, v in tareas.items() if ahora - float(v.get("inicio", ahora)) > _MAX_EDAD_SEG]:
        tareas.pop(k, None)


def iniciar(clave: Any, fn: Callable[[], Any], nombre: str = "warren-tarea") -> bool:
    """Lanza `fn` en un hilo si no hay ya una tarea con esa clave. Devuelve True si la lanzó."""
    ahora = time.time()
    with _REGISTRO["lock"]:
        _limpiar_viejas(ahora)
        if clave in _REGISTRO["tareas"]:
            return False
        _REGISTRO["tareas"][clave] = {"estado": "en_curso", "inicio": ahora}

    def _worker():
        try:
            res = {"estado": "listo", "resultado": fn(), "fin": time.time()}
        except Exception as exc:  # pragma: no cover - se informa a la UI
            res = {
                "estado": "error",
                "error": f"{type(exc).__name__}: {exc}",
                "traza": traceback.format_exc(),
                "fin": time.time(),
            }
        with _REGISTRO["lock"]:
            if clave in _REGISTRO["tareas"]:
                _REGISTRO["tareas"][clave].update(res)

    threading.Thread(target=_worker, daemon=True, name=nombre).start()
    return True


def estado(clave: Any) -> str | None:
    """'en_curso', 'listo', 'error' o None si no existe."""
    with _REGISTRO["lock"]:
        t = _REGISTRO["tareas"].get(clave)
        return None if t is None else str(t.get("estado"))


def tomar(clave: Any) -> dict | None:
    """Devuelve y retira la tarea si ya terminó (listo/error); None si sigue en curso o no existe."""
    with _REGISTRO["lock"]:
        t = _REGISTRO["tareas"].get(clave)
        if t is None or t.get("estado") == "en_curso":
            return None
        _REGISTRO["tareas"].pop(clave, None)
        return dict(t)


def alguna_en_curso(prefijo: Any) -> bool:
    """True si hay alguna tarea en curso cuya clave es una tupla que empieza por `prefijo`."""
    with _REGISTRO["lock"]:
        for k, v in _REGISTRO["tareas"].items():
            if v.get("estado") == "en_curso" and isinstance(k, tuple) and k[:1] == (prefijo,):
                return True
    return False
