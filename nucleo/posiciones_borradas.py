"""↩️ Las posiciones abiertas que borraste la última vez, para poder devolverlas tal como estaban.

Se guardan en `<carpeta del motor>/posiciones_borradas.json`, así que sirven aunque se reinicie la app, hasta el siguiente
borrado. NO importa streamlit.
"""
from __future__ import annotations

import json

from escritura_atomica import escribir_texto_atomico
from nucleo import motor_estado


def _ruta():
    return motor_estado.carpeta_motor() / "posiciones_borradas.json"


def recordar(posiciones: list[dict], siguen: list[dict], libres: dict[str, float]) -> None:
    """`siguen`: las que quedaron abiertas. `libres`: lo que le quedó por invertir a cada portafolio sin ellas."""
    datos = {"posiciones": posiciones, "siguen": [p["id"] for p in siguen], "libres": libres}
    escribir_texto_atomico(_ruta(), json.dumps(datos, ensure_ascii=False))


def ultimo(actuales: list[dict]) -> dict | None:
    """Lo del último borrado que aún falta en `actuales` (None si no hay nada que devolver)."""
    try:
        datos = json.loads(_ruta().read_text(encoding="utf-8"))
        estan = {p["id"] for p in actuales}
        faltan = [p for p in datos["posiciones"] if p["id"] not in estan]
        return {**datos, "posiciones": faltan} if faltan else None
    except (OSError, ValueError, TypeError, KeyError):
        return None


def texto(posiciones: list[dict]) -> str:
    """«LLY · 4 acciones», o los tickers si son varias."""
    if len(posiciones) == 1:
        p = posiciones[0]
        n = float(p["cantidad"])
        return f"{p['ticker']} · {n:.4f}".rstrip("0").rstrip(".") + (" acción" if n == 1 else " acciones")
    return ", ".join(p["ticker"] for p in posiciones)
