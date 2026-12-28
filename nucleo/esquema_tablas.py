"""Esquema canónico y normalización pura del estado de filtros/ordenamiento de tablas.

Compartido por persistencia de configuración, presets («Chunckies») e interfaz.
Este módulo NO importa streamlit.
"""
from __future__ import annotations

import copy
import json
import math
import re
import numpy as np


_RE_NUM_FORMATEADO = re.compile(
    r"^\s*([+-]?)\s*\$?\s*([+-]?)\s*(\d+(?:,\d{3})*(?:\.\d+)?)\s*(?:%|R|ATR|x)?(?:\s*\([^)]*\))?(?:\s*·\s*EV\s*[+-]?\d+(?:\.\d+)?R)?\s*$",
    re.IGNORECASE,
)
_VALORES_VACIOS = {"", "-", "—", "n/a", "na", "none", "nan", "sin calibrar", "reciente"}

OPS_NUMERICOS = (">=", "<=", ">", "<", "=", "!=")
OPS_CATEGORICOS = ("es", "no es", "contiene", "no contiene")
OPS_TEXTO = ("contiene", "no contiene", "es", "no es")

# Registro canónico de los menús de filtros y ordenamiento de tablas (para Chunckies y persistencia).
TABLAS_CON_MENU: dict[str, dict] = {
    "tab1_ejecucion": {
        "sec_id": "tabla_ejecucion",
        "clave_cfg": "tc_tab1_ejecucion",
        "etiqueta_chunckie": "📋 Filtros/Orden: Cuadro Detallado de Ejecución",
        "nombre_corto": "Cuadro Detallado",
        "permitir_tickers_extra": False,
    },
    "premarket_scan": {
        "sec_id": "tabla_premarket",
        "clave_cfg": "tc_premarket_scan",
        "etiqueta_chunckie": "🌅 Filtros/Orden: Escáner Pre-Market",
        "nombre_corto": "Escáner Pre-Market",
        "permitir_tickers_extra": True,
        # Con 'Tickers precargados (caché)': rellena el campo del filtro Y aplica la regla
        # 'Ticker contiene <caché>' (reemplazando la que hubiera).
        "autofiltro_cache": True,
        "autofiltro_rellena_campo": True,
    },
    "tab2_vol_diag": {
        "sec_id": "tabla_vol_diag",
        "clave_cfg": "tc_tab2_vol_diag",
        "etiqueta_chunckie": "📊 Filtros/Orden: Volúmenes y Diagnóstico",
        "nombre_corto": "Volúmenes y Diagnóstico",
        "permitir_tickers_extra": False,
        # Con 'Tickers precargados (caché)' activo, agrega solo la regla 'Ticker contiene <caché>'.
        "autofiltro_cache": True,
    },
    "hist_senales": {
        "sec_id": "tabla_hist_senales",
        "clave_cfg": "tc_hist_senales",
        "etiqueta_chunckie": "📜 Filtros/Orden: Señales Registradas",
        "nombre_corto": "Señales Registradas",
        "permitir_tickers_extra": True,
    },
    "pos_abiertas": {
        "sec_id": "tabla_pos_abiertas",
        "clave_cfg": "tc_pos_abiertas",
        "etiqueta_chunckie": "📌 Filtros/Orden: Posiciones Abiertas",
        "nombre_corto": "Posiciones Abiertas",
        "permitir_tickers_extra": True,
    },
    "pos_cerradas": {
        "sec_id": "tabla_pos_cerradas",
        "clave_cfg": "tc_pos_cerradas",
        "etiqueta_chunckie": "📒 Filtros/Orden: Operaciones Cerradas",
        "nombre_corto": "Operaciones Cerradas",
        "permitir_tickers_extra": True,
    },
    "portafolio": {
        "sec_id": "tabla_portafolio",
        "clave_cfg": "tc_portafolio",
        "etiqueta_chunckie": "💼 Filtros/Orden: Portafolio",
        "nombre_corto": "Portafolio",
        "permitir_tickers_extra": False,
    },
    # Mismo apartado de los Chunckies que cuando tenía sus propios filtros (`menu_desde_filtros_hm`).
    "mapas_calor": {
        "sec_id": "filtros_hm",
        "clave_cfg": "tc_mapas_calor",
        "etiqueta_chunckie": "🗺️ Filtros de Mapas de Calor",
        "nombre_corto": "Mapas de calor",
        "permitir_tickers_extra": False,
    },
}

SEC_ID_A_TABLA_KEY: dict[str, str] = {
    meta["sec_id"]: tkey for tkey, meta in TABLAS_CON_MENU.items()
}
CLAVE_CFG_A_TABLA_KEY: dict[str, str] = {
    meta["clave_cfg"]: tkey for tkey, meta in TABLAS_CON_MENU.items()
}
_OPS_VALIDOS_SET = set(OPS_NUMERICOS) | set(OPS_CATEGORICOS) | set(OPS_TEXTO)


def extraer_valor_numerico(val) -> float | None:
    """
    Extrae un float limpio tanto de valores numéricos nativos como de cadenas
    formateadas ('$345.69', '+$244.50', '-$13.70', '+2.06%', '+2.00R', '-1.76 ATR',
    '-3 (60.0%)', '1.00x'). Devuelve None para texto libre, fechas, horas o vacíos.
    """
    if val is None or isinstance(val, (bool, np.bool_)):
        return None
    if isinstance(val, (int, float, np.integer, np.floating)):
        f = float(val)
        return f if math.isfinite(f) else None
    txt = str(val).strip()
    if not txt or txt.lower() in _VALORES_VACIOS:
        return None
    m = _RE_NUM_FORMATEADO.match(txt)
    if not m:
        return None
    sig1, sig2, num_txt = m.group(1), m.group(2), m.group(3)
    if sig1 and sig2:
        return None
    signo = -1.0 if (sig1 == "-" or sig2 == "-") else 1.0
    try:
        f = signo * float(num_txt.replace(",", ""))
        return f if math.isfinite(f) else None
    except ValueError:
        return None


def normalizar_estado_menu_tabla(raw) -> dict:
    """Normaliza el estado `{ord: [...], flt: [...]}` de un menú de tabla."""
    if isinstance(raw, str):
        txt = raw.strip()
        if not txt:
            return {"ord": [], "flt": []}
        try:
            raw = json.loads(txt)
        except Exception:
            return {"ord": [], "flt": []}
    if not isinstance(raw, dict):
        return {"ord": [], "flt": []}

    ord_out: list[dict] = []
    vistas_ord: set[str] = set()
    for r in raw.get("ord") or []:
        if not isinstance(r, dict):
            continue
        col = str(r.get("col", "") or "").strip()
        if not col or col in vistas_ord:
            continue
        ord_out.append({"col": col, "asc": bool(r.get("asc", False))})
        vistas_ord.add(col)

    flt_out: list[dict] = []
    for r in raw.get("flt") or []:
        if not isinstance(r, dict):
            continue
        col = str(r.get("col", "") or "").strip()
        op = str(r.get("op", "") or "").strip()
        val = r.get("val")
        if not col or op not in _OPS_VALIDOS_SET:
            continue
        if op in OPS_NUMERICOS:
            num = extraer_valor_numerico(val)
            if num is None:
                continue
            regla_limpia = {"col": col, "op": op, "val": float(num)}
        elif isinstance(val, (list, tuple, set)):
            vals_l = [str(x).strip() for x in val if str(x).strip()]
            if not vals_l:
                continue
            regla_limpia = {"col": col, "op": op, "val": vals_l}
        else:
            val_s = str(val or "").strip()
            if not val_s:
                continue
            regla_limpia = {"col": col, "op": op, "val": val_s}
        if regla_limpia not in flt_out:
            flt_out.append(regla_limpia)

    return {"ord": ord_out, "flt": flt_out}


def leer_estado_menu_tabla_desde_dict(
    tabla_key: str,
    session_state=None,
    fallback=None,
) -> dict:
    """Lee el estado vivo (`ord`, `flt`) de una tabla desde un dict `session_state` o fallback."""
    ss = session_state if session_state is not None else {}
    k_ord = f"tc_ord_reglas_{tabla_key}"
    k_flt = f"tc_flt_reglas_{tabla_key}"
    if hasattr(ss, "__contains__") and (k_ord in ss or k_flt in ss):
        return normalizar_estado_menu_tabla(
            {
                "ord": copy.deepcopy(ss.get(k_ord, []) or []),
                "flt": copy.deepcopy(ss.get(k_flt, []) or []),
            }
        )
    if fallback is not None:
        return normalizar_estado_menu_tabla(fallback)
    return {"ord": [], "flt": []}
