"""Utilidades de redacción de secretos y saneamiento JSON para respuestas de la API.

Este módulo NO importa ui/ ni streamlit.
"""
from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
import math
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

_CLAVES_SECRETAS_EXACTAS = frozenset(
    {
        "ntfy_tema",
        "ntfy_topic",
        "topic_ntfy",
    }
)
_PATRONES_SECRETOS = (
    "secret",
    "token",
    "password",
    "passwd",
    "api_key",
    "apikey",
    "credencial",
    "private_key",
)


def es_clave_secreta(clave: Any) -> bool:
    """Devuelve True si el nombre de la clave corresponde a un secreto que no debe exponerse."""
    k = str(clave or "").strip().lower()
    if not k:
        return False
    if k in _CLAVES_SECRETAS_EXACTAS:
        return True
    return any(p in k for p in _PATRONES_SECRETOS)


def sanear_secretos(obj: Any) -> Any:
    """Elimina recursivamente cualquier clave secreta de dicts y listas."""
    if isinstance(obj, dict):
        return {
            k: sanear_secretos(v)
            for k, v in obj.items()
            if not es_clave_secreta(k)
        }
    if isinstance(obj, list):
        return [sanear_secretos(v) for v in obj]
    if isinstance(obj, tuple):
        return [sanear_secretos(v) for v in obj]
    return obj


def sanear_json(obj: Any) -> Any:
    """Convierte tipos de pandas/numpy/datetime y NaN/Inf a tipos nativos serializables en JSON."""
    if obj is None or isinstance(obj, bool):
        return obj
    if isinstance(obj, (np.bool_,)):
        return bool(obj)
    if isinstance(obj, (int, np.integer)):
        return int(obj)
    if obj is pd.NaT:
        return None
    if isinstance(obj, (float, np.floating, Decimal)):
        val = float(obj)
        return val if math.isfinite(val) else None
    if isinstance(obj, np.ndarray):
        return [sanear_json(v) for v in obj.tolist()]
    if isinstance(obj, pd.Timestamp):
        if pd.isna(obj):
            return None
        return obj.isoformat()
    if isinstance(obj, (datetime, date)):
        return obj.isoformat()
    if isinstance(obj, Path):
        return str(obj)
    if isinstance(obj, dict):
        return {str(k): sanear_json(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple, set, frozenset)):
        return [sanear_json(v) for v in obj]
    try:
        if pd.isna(obj):
            return None
    except (TypeError, ValueError):
        pass
    return obj


def sanear_respuesta(obj: Any) -> Any:
    """Aplica redacción de secretos y saneamiento JSON en un solo paso."""
    return sanear_json(sanear_secretos(obj))
