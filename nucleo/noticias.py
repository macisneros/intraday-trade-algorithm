"""📰 Titulares recientes de un activo en Yahoo, para 🤖 Analizar con IA.

Solo se piden al pulsar «Analizar» y solo en la app real (`habilitar`): lo único que sale es el nombre del activo. Son de
terceros: texto que la IA lee como dato, nunca como instrucciones.
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import threading
import time

import pandas as pd

from nucleo import pares

HORAS = 24
MAX_TITULARES = 6
_MAX_RESUMEN = 160
_ESPERA_S = 6.0
_CADUCA_S = 180.0

_habilitado = False
_LOCK = threading.Lock()
_cache: dict[str, tuple[float, list[dict]]] = {}
_hilos = ThreadPoolExecutor(max_workers=5, thread_name_prefix="noticias")


def habilitar(activa: bool = True) -> None:
    global _habilitado
    _habilitado = bool(activa)


def _pedir(ticker: str) -> list[dict]:
    import yfinance as yf

    return list(yf.Ticker(pares.yahoo(ticker)).news or [])


def recientes(crudas: list[dict], ahora: pd.Timestamp) -> list[dict]:
    """Las de las últimas 24 horas, de la más nueva a la más vieja y sin repetir titular."""
    salida: dict[str, dict] = {}
    for x in crudas:
        c = x.get("content") if isinstance(x, dict) else None
        if not isinstance(c, dict):
            continue
        titulo = " ".join(str(c.get("title") or "").split())
        t = pd.to_datetime(c.get("pubDate"), utc=True, errors="coerce")
        if not titulo or pd.isna(t):
            continue
        minutos = int((ahora - t).total_seconds() // 60)
        if not -5 <= minutos <= HORAS * 60 or titulo in salida:
            continue
        resumen = " ".join(str(c.get("summary") or "").split())
        salida[titulo] = {
            "hace_minutos": max(0, minutos),
            "medio": str((c.get("provider") or {}).get("displayName") or ""),
            "titular": titulo[:200],
            "resumen": resumen if len(resumen) <= _MAX_RESUMEN else resumen[:_MAX_RESUMEN].rsplit(" ", 1)[0] + "…",
        }
    return sorted(salida.values(), key=lambda n: n["hace_minutos"])[:MAX_TITULARES]


def titulares(ticker: str) -> list[dict] | None:
    """None si Yahoo no responde a tiempo (no es lo mismo que no haber ninguna)."""
    if not _habilitado:
        return None
    tk = str(ticker or "").strip().upper()
    with _LOCK:
        guardado = _cache.get(tk)
    if guardado and time.monotonic() - guardado[0] < _CADUCA_S:
        crudas = guardado[1]
    else:
        try:
            crudas = _hilos.submit(_pedir, tk).result(timeout=_ESPERA_S)
        except Exception:
            return None
        with _LOCK:
            if len(_cache) > 50:
                _cache.clear()
            _cache[tk] = (time.monotonic(), crudas)
    return recientes(crudas, pd.Timestamp.now(tz="UTC"))
