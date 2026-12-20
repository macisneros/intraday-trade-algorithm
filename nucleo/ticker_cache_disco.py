"""Lectura y escritura atómica de la caché de tickers en disco (`.ticker_cache.json`), sin Streamlit.

Compartido por `ui/ticker_cache.py` (que lo re-exporta con los mismos nombres) y la API.
"""
from __future__ import annotations

import json
import os
import tempfile

_ARCHIVO_CACHE_DEFAULT = ".ticker_cache.json"


def _ruta_archivo_cache() -> str:
    env_ruta = os.environ.get("TRADING_TICKER_CACHE_JSON", "").strip()
    if env_ruta:
        return os.path.abspath(env_ruta)
    base_dir = os.path.dirname(os.path.abspath(__file__))
    if os.path.basename(base_dir) in ("ui", "nucleo"):
        base_dir = os.path.dirname(base_dir)
    return os.path.abspath(os.path.join(base_dir, _ARCHIVO_CACHE_DEFAULT))


def _leer_payload_cache_disco(ruta: str | None = None) -> dict:
    path = os.path.abspath(ruta) if ruta else _ruta_archivo_cache()
    if not os.path.exists(path):
        return {}
    try:
        with open(path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        if isinstance(data, dict):
            return data
        if isinstance(data, list):
            return {"tickers": normalizar_lista_tickers(data), "origen": ""}
    except Exception:
        pass
    return {}


def _escribir_payload_cache_disco(payload: dict, ruta: str | None = None) -> None:
    path = os.path.abspath(ruta) if ruta else _ruta_archivo_cache()
    dir_dest = os.path.dirname(path) or "."
    tmp_path = None
    try:
        os.makedirs(dir_dest, exist_ok=True)
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=dir_dest,
            prefix=".ticker_cache_",
            suffix=".tmp",
            delete=False,
        ) as tf:
            json.dump(payload, tf, ensure_ascii=False)
            tmp_path = tf.name
        os.replace(tmp_path, path)
    except Exception:
        if tmp_path and os.path.exists(tmp_path):
            try:
                os.remove(tmp_path)
            except Exception:
                pass


def normalizar_lista_tickers(valores) -> list[str]:
    """Normaliza una colección de tickers a mayúsculas sin vacíos ni duplicados preservando orden."""
    if not valores:
        return []
    salida: list[str] = []
    vistos: set[str] = set()
    for v in valores:
        tk = str(v or "").strip().upper()
        if tk and tk not in vistos:
            vistos.add(tk)
            salida.append(tk)
    return salida


def cargar_cache_desde_disco(ruta: str | None = None) -> tuple[list[str], str]:
    """Lee la caché persistida en disco; devuelve ([], '') si no existe o está vacía."""
    data = _leer_payload_cache_disco(ruta=ruta)
    return (
        normalizar_lista_tickers(data.get("tickers", [])),
        str(data.get("origen", "") or "").strip(),
    )


def guardar_cache_en_disco(
    tickers,
    *,
    origen: str = "",
    ruta: str | None = None,
) -> list[str]:
    """Guarda atómicamente la lista de tickers preservando las demás claves del JSON (p. ej. `listas_ui`)."""
    limpios = normalizar_lista_tickers(tickers)
    origen_txt = str(origen or "").strip()
    payload = _leer_payload_cache_disco(ruta=ruta)
    payload["tickers"] = limpios
    payload["origen"] = origen_txt
    _escribir_payload_cache_disco(payload, ruta=ruta)
    return limpios


_MAX_AVISOS_CERRADOS = 500


def cargar_quiebres_cerrados_disco(*, ruta: str | None = None) -> set[str]:
    data = _leer_payload_cache_disco(ruta=ruta)
    claves = data.get("quiebres_cerrados")
    if not isinstance(claves, list):
        return set()
    return {str(c) for c in claves if str(c).strip()}


def guardar_quiebres_cerrados_disco(claves, *, ruta: str | None = None) -> None:
    ordenadas = sorted(
        {str(c) for c in (claves or []) if str(c).strip()},
        key=lambda c: c.rsplit("|", 1)[-1],
    )[-_MAX_AVISOS_CERRADOS:]
    payload = _leer_payload_cache_disco(ruta=ruta)
    payload["quiebres_cerrados"] = ordenadas
    _escribir_payload_cache_disco(payload, ruta=ruta)


def cargar_divergencias_cerradas_disco(*, ruta: str | None = None) -> dict[str, str]:
    data = _leer_payload_cache_disco(ruta=ruta)
    cerr = data.get("divergencias_cerradas")
    if not isinstance(cerr, dict):
        return {}
    return {str(k): str(v) for k, v in cerr.items() if str(k).strip()}


def guardar_divergencias_cerradas_disco(cerradas: dict, *, ruta: str | None = None) -> None:
    ordenadas = sorted(
        ((str(k), str(v)) for k, v in (cerradas or {}).items() if str(k).strip()),
        key=lambda kv: kv[1],
    )[-_MAX_AVISOS_CERRADOS:]
    payload = _leer_payload_cache_disco(ruta=ruta)
    payload["divergencias_cerradas"] = dict(ordenadas)
    _escribir_payload_cache_disco(payload, ruta=ruta)


def cargar_desaceleraciones_cerradas_disco(*, ruta: str | None = None) -> set[str]:
    data = _leer_payload_cache_disco(ruta=ruta)
    claves = data.get("desaceleraciones_cerradas")
    if not isinstance(claves, list):
        return set()
    return {str(c) for c in claves if str(c).strip()}


def guardar_desaceleraciones_cerradas_disco(claves, *, ruta: str | None = None) -> None:
    ordenadas = sorted(
        {str(c) for c in (claves or []) if str(c).strip()},
        key=lambda c: c.rsplit("|", 1)[-1],
    )[-_MAX_AVISOS_CERRADOS:]
    payload = _leer_payload_cache_disco(ruta=ruta)
    payload["desaceleraciones_cerradas"] = ordenadas
    _escribir_payload_cache_disco(payload, ruta=ruta)


def cargar_lista_ui_desde_disco(nombre: str, *, ruta: str | None = None) -> tuple[list[str], str]:
    data = _leer_payload_cache_disco(ruta=ruta)
    listas = data.get("listas_ui")
    if not isinstance(listas, dict):
        return [], ""
    item = listas.get(str(nombre))
    if not isinstance(item, dict):
        return [], ""
    return (
        normalizar_lista_tickers(item.get("tickers", [])),
        str(item.get("activo", "") or "").strip().upper(),
    )


def guardar_lista_ui_en_disco(nombre: str, tickers, *, activo: str = "", ruta: str | None = None) -> None:
    payload = _leer_payload_cache_disco(ruta=ruta)
    listas = payload.get("listas_ui")
    if not isinstance(listas, dict):
        listas = {}
    listas[str(nombre)] = {
        "tickers": normalizar_lista_tickers(tickers),
        "activo": str(activo or "").strip().upper(),
    }
    payload["listas_ui"] = listas
    _escribir_payload_cache_disco(payload, ruta=ruta)
