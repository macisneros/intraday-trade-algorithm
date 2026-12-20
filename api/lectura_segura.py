"""Lectura tolerante a concurrencia de archivos publicados por el motor y la interfaz.

Nunca escribe en disco, nunca lanza errores 500 por archivos ausentes o en medio de una escritura
atómica de otro proceso, y NO importa ui/ ni streamlit.
"""
from __future__ import annotations

import json
import pickle
import sqlite3
import threading
import time
from typing import Any, Callable
from zoneinfo import ZoneInfo

from fastapi import HTTPException
import pandas as pd

from api.seguridad import sanear_json
from nucleo import motor_estado

TZ_NY = ZoneInfo("America/New_York")
MARCOS_VALIDOS: tuple[str, ...] = ("5m", "15m", "1h", "4h", "1D", "1W")
_MAPA_MARCOS = {m.lower(): m for m in MARCOS_VALIDOS}
_MARCOS_INTRADIA = frozenset({"5m", "15m", "1h", "4h"})
_COLS_OHLCV = ("Open", "High", "Low", "Close", "Volume")

_CACHE_LOCK = threading.Lock()
_CACHE_PAQUETE: dict[str, Any] = {"ruta": None, "id": None, "paquete": None}

_EXCEPCIONES_CONCURRENCIA = (
    OSError,
    EOFError,
    json.JSONDecodeError,
    pickle.UnpicklingError,
    sqlite3.OperationalError,
    ValueError,
)


def leer_con_reintento(
    fn: Callable[[], Any],
    *,
    intentos: int = 3,
    pausa_seg: float = 0.04,
    por_defecto: Any = None,
) -> Any:
    """Reintenta brevemente una lectura si otro proceso estaba reemplazando el archivo o escribiendo SQLite."""
    n = max(1, int(intentos))
    for i in range(n):
        try:
            return fn()
        except _EXCEPCIONES_CONCURRENCIA:
            if i + 1 < n:
                time.sleep(pausa_seg)
    return por_defecto


def normalizar_marco_o_404(marco: str) -> str:
    """Valida el marco temporal contra la lista canónica; lanza HTTP 404 si no existe."""
    clave = str(marco or "").strip().lower()
    canonico = _MAPA_MARCOS.get(clave)
    if canonico is None:
        raise HTTPException(
            status_code=404,
            detail=f"Marco temporal inválido: '{marco}'. Valores válidos: {', '.join(MARCOS_VALIDOS)}.",
        )
    return canonico


def limpiar_cache_paquete() -> None:
    """Limpia la caché en memoria del último `datos_vivo.pkl` (útil en pruebas)."""
    with _CACHE_LOCK:
        _CACHE_PAQUETE["ruta"] = None
        _CACHE_PAQUETE["id"] = None
        _CACHE_PAQUETE["paquete"] = None


def leer_latido_seguro() -> dict | None:
    return leer_con_reintento(motor_estado.leer_latido, por_defecto=None)


def leer_meta_datos_vivo_seguro() -> dict | None:
    return leer_con_reintento(motor_estado.leer_meta_datos_vivo, por_defecto=None)


def deducir_marco_publicado(latido: dict | None = None) -> str | None:
    """Deduce qué marco corresponde al `cuadros` publicado por el motor sin exponer la foto completa."""
    if isinstance(latido, dict):
        ultimo = latido.get("ultimo_ciclo")
        if isinstance(ultimo, dict) and ultimo.get("marco"):
            m = _MAPA_MARCOS.get(str(ultimo["marco"]).strip().lower())
            if m:
                return m
    foto = leer_con_reintento(motor_estado.leer_foto_config, por_defecto=None)
    if isinstance(foto, dict) and isinstance(foto.get("params"), dict):
        raw_m = foto["params"].get("marco")
        m = _MAPA_MARCOS.get(str(raw_m or "").strip().lower())
        if m:
            return m
    return None


def leer_paquete_datos_vivo_seguro() -> tuple[dict | None, dict | None]:
    """Devuelve `(meta, paquete)` del último `datos_vivo` publicado por el motor (cacheado por id)."""
    meta = leer_meta_datos_vivo_seguro()
    if not isinstance(meta, dict) or not meta.get("id"):
        return None, None
    id_actual = str(meta["id"])
    ruta_actual = str(motor_estado.ruta_datos_vivo())
    with _CACHE_LOCK:
        if (
            _CACHE_PAQUETE["ruta"] == ruta_actual
            and _CACHE_PAQUETE["id"] == id_actual
            and isinstance(_CACHE_PAQUETE["paquete"], dict)
        ):
            return meta, _CACHE_PAQUETE["paquete"]

    paquete = leer_con_reintento(lambda: motor_estado.leer_datos_vivo(id_actual), por_defecto=None)
    if isinstance(paquete, dict):
        with _CACHE_LOCK:
            _CACHE_PAQUETE["ruta"] = ruta_actual
            _CACHE_PAQUETE["id"] = id_actual
            _CACHE_PAQUETE["paquete"] = paquete
        return meta, paquete
    return meta, None


def extraer_df_velas(paquete: dict | None, ticker: str, marco: str) -> pd.DataFrame | None:
    """Extrae el DataFrame de velas para `(ticker, marco)` desde el paquete publicado por el motor."""
    if not isinstance(paquete, dict):
        return None
    tk = str(ticker or "").strip().upper()
    if not tk:
        return None
    seccion = "intra" if marco in _MARCOS_INTRADIA else "diario"
    bloque = paquete.get(seccion)
    if not isinstance(bloque, dict):
        return None
    marcos_tk = bloque.get(tk)
    if not isinstance(marcos_tk, dict):
        return None
    df = marcos_tk.get(marco)
    if isinstance(df, pd.DataFrame) and not df.empty:
        return df
    return None


def dataframe_a_filas(df: pd.DataFrame | None) -> list[dict[str, Any]]:
    """Convierte un DataFrame de tablero a una lista de diccionarios seguros para JSON."""
    if not isinstance(df, pd.DataFrame) or df.empty:
        return []
    registros = df.to_dict(orient="records")
    return [sanear_json(fila) for fila in registros]


def velas_df_a_lista(
    df: pd.DataFrame | None,
    *,
    limite: int = 200,
    incluir_indicadores: bool = False,
) -> list[dict[str, Any]]:
    """Convierte un DataFrame de velas OHLCV a lista JSON ordenada cronológicamente."""
    if not isinstance(df, pd.DataFrame) or df.empty:
        return []
    n = max(1, min(int(limite), 1000))
    sub = df.tail(n)
    idx = sub.index
    es_dt = isinstance(idx, pd.DatetimeIndex)
    if es_dt:
        if idx.tz is None:
            idx_ny = idx.tz_localize(TZ_NY)
        else:
            idx_ny = idx.tz_convert(TZ_NY)
    else:
        idx_ny = idx

    cols_ohlcv = [c for c in _COLS_OHLCV if c in sub.columns]
    cols_ind = (
        [c for c in sub.columns if c not in _COLS_OHLCV]
        if incluir_indicadores
        else []
    )

    salida: list[dict[str, Any]] = []
    for pos in range(len(sub)):
        fila_s = sub.iloc[pos]
        ts_val = idx_ny[pos]
        ts_iso = ts_val.isoformat() if hasattr(ts_val, "isoformat") else str(ts_val)
        item: dict[str, Any] = {
            "timestamp": ts_iso,
            "open": sanear_json(fila_s["Open"]) if "Open" in cols_ohlcv else None,
            "high": sanear_json(fila_s["High"]) if "High" in cols_ohlcv else None,
            "low": sanear_json(fila_s["Low"]) if "Low" in cols_ohlcv else None,
            "close": sanear_json(fila_s["Close"]) if "Close" in cols_ohlcv else None,
            "volume": sanear_json(fila_s["Volume"]) if "Volume" in cols_ohlcv else None,
        }
        if cols_ind:
            item["indicadores"] = {c: sanear_json(fila_s[c]) for c in cols_ind}
        salida.append(item)
    return salida
