"""Datos de empresa que se piden a Yahoo como mucho una vez por semana y se guardan en un JSON de la carpeta del motor.

Solo descarga en la app real (mismo interruptor que el calendario de resultados), nunca en las pruebas.
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import threading
import time
from typing import Callable

from escritura_atomica import escribir_texto_atomico
from nucleo import calendario_resultados

_HILOS = 4
_VALIDEZ_S = 7 * 86400
_ESPERA_REINTENTO_S = 10 * 60
_LOCK = threading.Lock()


def _leer(ruta: Path, campo: str) -> dict:
    try:
        d = json.loads(ruta.read_text(encoding="utf-8"))
        return {k: v for k, v in d.items() if isinstance(v, dict) and isinstance(v.get("t"), (int, float)) and campo in v}
    except (OSError, ValueError, AttributeError):
        return {}


def pedir(tickers, ruta: Path, bajar: Callable[[str], dict], fallidos: dict[str, float], campo: str) -> dict[str, dict]:
    """Lo de cada activo que se sepa. Los que Yahoo no dé ahora se vuelven a pedir pasados 10 minutos (`fallidos`); mientras,
    vale lo de la semana anterior. Una entrada guardada sin `campo` no sirve."""
    tks = list(dict.fromkeys(str(t).strip().upper() for t in tickers if str(t).strip()))
    with _LOCK:
        guardado, ahora = _leer(ruta, campo), time.time()
        faltan = [
            t
            for t in tks
            if ahora - guardado.get(t, {}).get("t", 0) > _VALIDEZ_S
            and time.monotonic() - fallidos.get(t, float("-inf")) > _ESPERA_REINTENTO_S
        ]
        if faltan and calendario_resultados._descarga_habilitada:

            def una(tk: str) -> tuple[str, dict | None]:
                try:
                    return tk, bajar(tk)
                except Exception:
                    return tk, None

            nuevos = {}
            with ThreadPoolExecutor(max_workers=_HILOS) as pool:
                for tk, d in pool.map(una, faltan):
                    if d is None:
                        fallidos[tk] = time.monotonic()
                    else:
                        nuevos[tk] = {**d, "t": ahora}
            if nuevos:
                guardado.update(nuevos)
                try:
                    ruta.parent.mkdir(parents=True, exist_ok=True)
                    escribir_texto_atomico(str(ruta), json.dumps(guardado, ensure_ascii=False, sort_keys=True))
                except OSError:
                    pass
    return {t: {k: v for k, v in guardado[t].items() if k != "t"} for t in tks if t in guardado}
