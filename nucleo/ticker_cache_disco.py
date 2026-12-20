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
