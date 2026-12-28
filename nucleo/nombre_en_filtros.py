"""✏️ Al cambiar el nombre de un portafolio guardado, los filtros que lo llevan escrito pasan al nuevo.

Todo lo demás sale de su id y ya enseña el nombre actual; los menús de las tablas de Posiciones, en cambio, filtran por el
texto de «Setup» («TENDENCIA · 💾 Jubilación»), y con el antiguo se quedarían sin filas. Cambia los guardados ahora y los de
los Chunckies."""

from __future__ import annotations

import copy

from nucleo import config_escritura, config_persistencia
from nucleo.presets_manager import PresetManager

CLAVES = ("tc_pos_abiertas", "tc_pos_cerradas")


def _texto(valor: str, antes: str, ahora: str) -> str:
    """`antes` y `ahora` son etiquetas («💾 Jubilación»). También si se escribió solo el nombre."""
    v = valor.strip()
    if v.casefold() == antes.casefold():
        return ahora
    if v.casefold() == antes.removeprefix("💾 ").casefold():
        return ahora.removeprefix("💾 ")
    return f"{v[: -len(antes)]}{ahora}" if v.endswith(f" · {antes}") else valor


def _menu(estado, antes: str, ahora: str):
    """El menú con el nombre nuevo, o None si no lo lleva."""
    if not isinstance(estado, dict):
        return None
    nuevo = copy.deepcopy(estado)
    for regla in nuevo.get("flt") or []:
        if not isinstance(regla, dict) or regla.get("col") != "Setup":
            continue
        val = regla.get("val")
        if isinstance(val, list):
            regla["val"] = [_texto(v, antes, ahora) if isinstance(v, str) else v for v in val]
        elif isinstance(val, str):
            regla["val"] = _texto(val, antes, ahora)
    return nuevo if nuevo != estado else None


def _cambiados(datos: dict, antes: str, ahora: str) -> dict:
    return {k: m for k in CLAVES if (m := _menu(datos.get(k), antes, ahora)) is not None}


def renombrar(antes: str, ahora: str) -> bool:
    """True si cambió algún filtro de los puestos ahora, para que las tablas abiertas lo vuelvan a leer."""
    if antes == ahora:
        return False
    presets = PresetManager.cargar_presets()
    tocados = {n: c for n, p in presets.items() if (c := _cambiados(p["datos"], antes, ahora))}
    if tocados:
        for n, c in tocados.items():
            presets[n]["datos"].update(c)
        PresetManager._escribir_presets(presets)
    puestos = _cambiados(config_persistencia.cargar_configuracion(), antes, ahora)
    if puestos:
        config_escritura.aplicar_cambios(puestos)
    return bool(puestos)
