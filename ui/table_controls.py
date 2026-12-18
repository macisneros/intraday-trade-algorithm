from __future__ import annotations

import copy
import json
import math
import re
import numpy as np
import pandas as pd
import streamlit as st
from ui.ticker_cache import (
    consumir_precarga_pendiente,
    obtener_tickers_cache,
    precargar_campo_cache,
    render_boton_cargar_cache,
    validar_tickers_manuales_multiselect,
)


_RE_NUM_FORMATEADO = re.compile(
    r"^\s*([+-]?)\s*\$?\s*([+-]?)\s*(\d+(?:,\d{3})*(?:\.\d+)?)\s*(?:%|R|ATR|x)?(?:\s*\([^)]*\))?(?:\s*·\s*EV\s*[+-]?\d+(?:\.\d+)?R)?\s*$",
    re.IGNORECASE,
)
_VALORES_VACIOS = {"", "-", "—", "n/a", "na", "none", "nan", "sin calibrar", "reciente"}

OPS_NUMERICOS = (">=", "<=", ">", "<", "=", "!=")
OPS_CATEGORICOS = ("es", "no es", "contiene", "no contiene")
OPS_TEXTO = ("contiene", "no contiene", "es", "no es")

_MULTI_ORDEN_ACTIVO = True
_TABLE_CONTROLS_REV = 14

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
    "portafolio": {
        "sec_id": "tabla_portafolio",
        "clave_cfg": "tc_portafolio",
        "etiqueta_chunckie": "💼 Filtros/Orden: Portafolio",
        "nombre_corto": "Portafolio",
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


def leer_estado_menu_tabla(
    tabla_key: str,
    session_state=None,
    fallback=None,
) -> dict:
    """Lee el estado vivo (`ord`, `flt`) de una tabla desde `session_state` o fallback."""
    ss = session_state if session_state is not None else st.session_state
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


def aplicar_estado_menu_tabla(
    tabla_key: str,
    estado_raw,
    session_state=None,
) -> dict:
    """Aplica un estado `{ord, flt}` a `session_state` para `tabla_key` y reinicia su página."""
    ss = session_state if session_state is not None else st.session_state
    estado = normalizar_estado_menu_tabla(estado_raw)
    ss[f"tc_ord_reglas_{tabla_key}"] = copy.deepcopy(estado["ord"])
    ss[f"tc_flt_reglas_{tabla_key}"] = copy.deepcopy(estado["flt"])
    ss[f"pag_num_{tabla_key}"] = 1
    ss[f"tc_flt_val_num_{tabla_key}"] = ""
    ss[f"tc_flt_val_txt_{tabla_key}"] = ""
    meta = TABLAS_CON_MENU.get(tabla_key)
    if meta and isinstance(ss.get("cfg_inicial"), dict):
        ss["cfg_inicial"][meta["clave_cfg"]] = copy.deepcopy(estado)
    return estado


def resumir_estado_menu_tabla(estado_raw) -> str:
    """Devuelve un resumen corto legible del orden y filtros de una tabla (para Chunckies)."""
    estado = normalizar_estado_menu_tabla(estado_raw)
    partes: list[str] = []
    if estado["ord"]:
        ord_txt = ", ".join(
            f"{i + 1}. {r['col']} {'↑' if r['asc'] else '↓'}"
            for i, r in enumerate(estado["ord"])
        )
        partes.append(f"Orden: {ord_txt}")
    if estado["flt"]:
        flt_txt = ", ".join(
            _formatear_regla_chip(r, {}) for r in estado["flt"]
        )
        partes.append(f"Filtros: {flt_txt}")
    return " · ".join(partes) if partes else "Sin orden ni filtros activos"


def contenedor_sin_orden_cabecera(tabla_id: str):
    """
    Devuelve un `st.container(key='wrp_nosort_<tabla_id>')` que garantiza la clase CSS
    `st-key-wrp_nosort_<tabla_id>` en el DOM (incluso en `st.dataframe` sin `on_select`)
    para bloquear el ordenamiento por clic en cabeceras.
    """
    return st.container(key=f"wrp_nosort_{tabla_id}")


def inyectar_bloqueo_orden_cabeceras() -> None:
    """
    Deshabilita el ordenamiento al hacer clic en las cabeceras de las 6 tablas que
    tienen menú propio de filtros y ordenamiento (preservando tooltips, scroll, edición
    de celdas y el checkbox de selección global en Posiciones Abiertas).

    Además conserva el scroll horizontal de todas las tablas entre re-ejecuciones (p. ej.
    al avanzar/retroceder en Modo Replay) para que no vuelvan a la izquierda solas.
    """
    html = """<!doctype html>
<html><body><script>
(function() {
  try {
    const hostWin = window.parent || window;
    const doc = hostWin.document;
    if (!doc || hostWin.__warrenNoHeaderSortRev === 4) return;
    hostWin.__warrenNoHeaderSortRev = 4;
    const EVTS = ["mousedown", "pointerdown", "mouseup", "pointerup", "click", "dblclick", "contextmenu"];
    if (hostWin.__warrenNoHeaderSortHandler) {
      EVTS.forEach(function(ev) {
        try { doc.removeEventListener(ev, hostWin.__warrenNoHeaderSortHandler, true); } catch (e) {}
        try { hostWin.removeEventListener(ev, hostWin.__warrenNoHeaderSortHandler, true); } catch (e) {}
      });
    }
    const handler = function(e) {
      const t = e.target;
      if (!t || typeof t.closest !== "function") return;
      const wrapper = t.closest('[class*="st-key-wrp_nosort_"]');
      if (!wrapper) return;
      const glideEditor = t.closest('[data-testid="stDataFrameGlideDataEditor"]');
      const editor =
        glideEditor ||
        t.closest('[data-testid="stDataFrameResizable"]') ||
        t.closest('[data-testid="stDataFrame"]');
      if (!editor) return;
      // Permitir los botones de la barra flotante (buscar, descargar CSV, pantalla completa)
      if (t.closest('[data-testid="stElementToolbar"]')) return;
      const rect = (glideEditor || editor.querySelector("canvas") || editor).getBoundingClientRect();
      const relY = e.clientY - rect.top;
      const relX = e.clientX - rect.left;
      if (relY >= 0 && relY <= 37) {
        const cls = typeof wrapper.className === "string" ? wrapper.className : "";
        if (cls.indexOf("st-key-wrp_nosort_pos_abiertas") !== -1 && relX >= 0 && relX <= 42) {
          return;
        }
        e.stopImmediatePropagation();
        e.stopPropagation();
        e.preventDefault();
      }
    };
    hostWin.__warrenNoHeaderSortHandler = handler;
    EVTS.forEach(function(ev) {
      hostWin.addEventListener(ev, handler, true);
    });
  } catch (err) {}
})();
</script>
<script>
// Conservar el scroll horizontal de las tablas: al avanzar/retroceder en Modo Replay (o en
// cualquier re-ejecución) Streamlit puede volver a montar la tabla o reiniciar su scroll y
// la deja pegada a la izquierda. Se recuerda el scroll que eligió el usuario por tabla y se
// restaura si vuelve a la izquierda sin que el usuario haya interactuado con ella.
(function() {
  try {
    const hostWin = window.parent || window;
    const doc = hostWin.document;
    if (!doc || hostWin.__warrenScrollTablasRev === 1) return;
    hostWin.__warrenScrollTablasRev = 1;
    const SEL_DF = '[data-testid="stDataFrame"]';
    const SEL_SCROLLER = '.dvn-scroller';
    const VENTANA_USUARIO_MS = 1500;
    const guardado = {};
    let ultimoUsuario = { df: null, ts: 0 };

    const claveTabla = function(scroller) {
      const df = scroller.closest(SEL_DF);
      if (!df) return null;
      const amb = df.parentElement ? df.parentElement.closest('[class*="st-key-"]') : null;
      let prefijo = "";
      if (amb) {
        const m = String(amb.className || "").match(/st-key-[^ ]+/);
        prefijo = m ? m[0] : "";
      }
      const todos = Array.from((amb || doc).querySelectorAll(SEL_DF));
      return prefijo + "#" + todos.indexOf(df);
    };
    const visible = function(scroller) {
      return scroller.offsetParent !== null && scroller.clientWidth > 0;
    };
    const interaccionReciente = function(scroller) {
      const df = scroller.closest(SEL_DF);
      return !!df && ultimoUsuario.df === df && (Date.now() - ultimoUsuario.ts) < VENTANA_USUARIO_MS;
    };
    const marcarUsuario = function(e) {
      if (!e.isTrusted || !e.target || typeof e.target.closest !== "function") return;
      const df = e.target.closest(SEL_DF);
      if (df) ultimoUsuario = { df: df, ts: Date.now() };
    };
    ["wheel", "pointerdown", "mousedown", "touchstart", "keydown"].forEach(function(ev) {
      doc.addEventListener(ev, marcarUsuario, { capture: true, passive: true });
    });

    const restaurar = function(scroller) {
      if (!visible(scroller)) return;
      const clave = claveTabla(scroller);
      if (clave === null) return;
      const objetivo = guardado[clave];
      if (!objetivo || interaccionReciente(scroller)) return;
      const maximo = scroller.scrollWidth - scroller.clientWidth;
      if (maximo <= 0) return;
      const destino = Math.min(objetivo, maximo);
      if (scroller.scrollLeft < destino - 2) {
        scroller.scrollLeft = destino;
      }
    };

    doc.addEventListener("scroll", function(e) {
      const t = e.target;
      if (!t || !t.classList || !t.classList.contains("dvn-scroller")) return;
      if (!visible(t)) return;
      const clave = claveTabla(t);
      if (clave === null) return;
      if (interaccionReciente(t)) {
        guardado[clave] = t.scrollLeft;
      } else if ((guardado[clave] || 0) > t.scrollLeft + 2) {
        // Volvió a la izquierda sin que el usuario la moviera: restaurar.
        hostWin.requestAnimationFrame(function() { restaurar(t); });
      } else {
        guardado[clave] = t.scrollLeft;
      }
    }, true);

    const revisarTodas = function() {
      doc.querySelectorAll(SEL_DF + " " + SEL_SCROLLER).forEach(restaurar);
    };
    let pendiente = false;
    try {
      new hostWin.MutationObserver(function() {
        if (pendiente) return;
        pendiente = true;
        hostWin.setTimeout(function() { pendiente = false; revisarTodas(); }, 60);
      }).observe(doc.body, { childList: true, subtree: true });
    } catch (err) {}
    hostWin.setInterval(revisarTodas, 400);
  } catch (err) {}
})();
</script></body></html>"""
    if hasattr(st, "iframe"):
        st.iframe(html, width=1, height=1)
    else:
        import streamlit.components.v1 as components

        components.html(html, height=0, width=0)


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


def _es_serie_booleana(serie: pd.Series) -> bool:
    if pd.api.types.is_bool_dtype(serie):
        return True
    no_nulos = [v for v in serie.tolist() if v is not None and not (isinstance(v, float) and math.isnan(v))]
    return bool(no_nulos) and all(isinstance(v, (bool, np.bool_)) for v in no_nulos)


def es_columna_numerica(serie: pd.Series) -> bool:
    """Determina si una columna debe filtrarse y ordenarse numéricamente."""
    if _es_serie_booleana(serie):
        return False
    if pd.api.types.is_numeric_dtype(serie):
        return True
    validos = 0
    numericos = 0
    for v in serie.tolist():
        if v is None:
            continue
        txt = str(v).strip()
        if not txt or txt.lower() in _VALORES_VACIOS:
            continue
        validos += 1
        if extraer_valor_numerico(v) is not None:
            numericos += 1
    if validos == 0:
        return False
    return (numericos / validos) >= 0.6


def _normalizar_texto_celda(val, es_bool: bool = False) -> str:
    if val is None:
        return ""
    if isinstance(val, float) and math.isnan(val):
        return ""
    if es_bool or isinstance(val, (bool, np.bool_)):
        return "Sí" if bool(val) else "No"
    return str(val).strip()


def _valores_unicos_ordenados(serie: pd.Series) -> list[str]:
    es_b = _es_serie_booleana(serie)
    vistos: dict[str, None] = {}
    for v in serie.tolist():
        t = _normalizar_texto_celda(v, es_bool=es_b)
        if t:
            vistos[t] = None
    return sorted(vistos.keys(), key=lambda s: s.lower())


def aplicar_regla_filtro(df: pd.DataFrame, regla: dict) -> pd.Series:
    """Evalúa una única regla de filtro sobre `df` y devuelve una máscara booleana."""
    if df.empty or not isinstance(regla, dict):
        return pd.Series(True, index=df.index, dtype=bool)

    col = str(regla.get("col", "")).strip()
    op = str(regla.get("op", "")).strip()
    val = regla.get("val")
    if not col or col not in df.columns or not op:
        return pd.Series(True, index=df.index, dtype=bool)

    serie = df[col]
    if op in OPS_NUMERICOS:
        objetivo = extraer_valor_numerico(val)
        if objetivo is None:
            return pd.Series(True, index=df.index, dtype=bool)
        nums = serie.apply(extraer_valor_numerico)
        if op == ">=":
            return nums.notna() & (nums >= objetivo - 1e-9)
        if op == "<=":
            return nums.notna() & (nums <= objetivo + 1e-9)
        if op == ">":
            return nums.notna() & (nums > objetivo + 1e-9)
        if op == "<":
            return nums.notna() & (nums < objetivo - 1e-9)
        if op == "=":
            return nums.notna() & ((nums - objetivo).abs() <= 1e-6)
        if op == "!=":
            return nums.isna() | ((nums - objetivo).abs() > 1e-6)
        return pd.Series(True, index=df.index, dtype=bool)

    es_b = _es_serie_booleana(serie)
    textos = serie.apply(lambda v: _normalizar_texto_celda(v, es_bool=es_b))
    textos_l = textos.str.lower()

    es_col_ticker = col.strip().lower() == "ticker"
    if isinstance(val, (list, tuple, set)):
        objetivos = {str(x).strip().lower() for x in val if str(x).strip()}
        if not objetivos:
            return pd.Series(True, index=df.index, dtype=bool)
        if op == "es":
            return textos_l.isin(objetivos)
        if op == "no es":
            return ~textos_l.isin(objetivos)
        if op == "contiene":
            if es_col_ticker:
                return textos_l.isin(objetivos)
            return textos_l.apply(lambda s: any(o in s for o in objetivos))
        if op == "no contiene":
            if es_col_ticker:
                return ~textos_l.isin(objetivos)
            return textos_l.apply(lambda s: all(o not in s for o in objetivos))
        return pd.Series(True, index=df.index, dtype=bool)

    q_raw = str(val or "").strip()
    if not q_raw:
        return pd.Series(True, index=df.index, dtype=bool)
    tokens = [t.strip().lower() for t in re.split(r"[,;\n]+", q_raw) if t.strip()]
    if not tokens:
        return pd.Series(True, index=df.index, dtype=bool)
    if len(tokens) >= 2:
        objetivos_l = set(tokens)
        if op == "es":
            return textos_l.isin(objetivos_l)
        if op == "no es":
            return ~textos_l.isin(objetivos_l)
        if op == "contiene":
            if es_col_ticker:
                return textos_l.isin(objetivos_l)
            return textos_l.apply(lambda s: any(o in s for o in tokens))
        if op == "no contiene":
            if es_col_ticker:
                return ~textos_l.isin(objetivos_l)
            return textos_l.apply(lambda s: all(o not in s for o in tokens))
        return pd.Series(True, index=df.index, dtype=bool)

    q = tokens[0]
    if op == "es":
        return textos_l == q
    if op == "no es":
        return textos_l != q
    if op == "contiene":
        return textos_l.str.contains(q, regex=False, na=False)
    if op == "no contiene":
        return ~textos_l.str.contains(q, regex=False, na=False)
    return pd.Series(True, index=df.index, dtype=bool)


def _construir_regla_inline_desde_ss(
    df: pd.DataFrame,
    *,
    key: str,
    columnas: list[str],
    session_state=None,
) -> dict | None:
    ss = session_state if session_state is not None else st.session_state
    col = str(ss.get(f"tc_flt_col_{key}", "") or "").strip()
    if col not in columnas or col not in df.columns:
        return None
    op = str(ss.get(f"tc_flt_op_{key}", "") or "").strip()
    if not op:
        return None

    if op in OPS_NUMERICOS:
        raw_num = str(ss.get(f"tc_flt_val_num_{key}", "") or "").strip()
        if not raw_num:
            return None
        parsed = extraer_valor_numerico(raw_num)
        if parsed is None:
            return None
        return {"col": col, "op": op, "val": parsed}

    es_col_ticker = col.strip().lower() == "ticker"
    es_num = es_columna_numerica(df[col])
    if es_col_ticker and not es_num:
        if op in ("contiene", "no contiene"):
            sel_cat = list(ss.get(f"tc_flt_val_cat_{key}_{col}", []) or [])
            if not sel_cat:
                return None
            return {"col": col, "op": op, "val": sel_cat}
    elif op in ("es", "no es") and not es_num:
        unicos = _valores_unicos_ordenados(df[col])
        if unicos and len(unicos) <= 30:
            sel_cat = list(ss.get(f"tc_flt_val_cat_{key}_{col}", []) or [])
            if not sel_cat:
                return None
            return {"col": col, "op": op, "val": sel_cat}

    raw_txt = str(ss.get(f"tc_flt_val_txt_{key}", "") or "").strip()
    if not raw_txt:
        return None
    return {"col": col, "op": op, "val": raw_txt}


def evaluar_filtros_tabla(
    df: pd.DataFrame,
    *,
    key: str,
    columnas: list[str],
    session_state=None,
) -> pd.Series:
    """
    Evalúa únicamente las reglas de filtro agregadas (`tc_flt_reglas_{key}`) en
    `st.session_state` y devuelve una máscara booleana alineada con `df.index`.
    Los valores borrador de los desplegables NO afectan hasta pulsar ➕.
    """
    if df.empty:
        return pd.Series(dtype=bool)
    ss = session_state if session_state is not None else st.session_state
    reglas = list(ss.get(f"tc_flt_reglas_{key}", []) or [])
    if not reglas:
        return pd.Series(True, index=df.index, dtype=bool)

    mask = pd.Series(True, index=df.index, dtype=bool)
    for regla in reglas:
        if isinstance(regla, dict) and str(regla.get("col", "")) in columnas:
            mask &= aplicar_regla_filtro(df, regla)
    return mask


def hay_filtro_activo_tabla(
    df: pd.DataFrame,
    *,
    key: str,
    columnas: list[str],
    session_state=None,
) -> bool:
    """Indica si `key` tiene al menos una regla de filtro agregada."""
    ss = session_state if session_state is not None else st.session_state
    reglas = list(ss.get(f"tc_flt_reglas_{key}", []) or [])
    return any(
        isinstance(r, dict) and str(r.get("col", "")) in columnas and str(r.get("col", "")) in df.columns
        for r in reglas
    )


def _obtener_reglas_orden_efectivas(
    df: pd.DataFrame,
    *,
    key: str,
    columnas: list[str],
    session_state=None,
) -> list[dict]:
    """Devuelve únicamente los criterios de ordenamiento agregados (`tc_ord_reglas_{key}`)."""
    ss = session_state if session_state is not None else st.session_state
    reglas_raw = list(ss.get(f"tc_ord_reglas_{key}", []) or [])
    reglas: list[dict] = []
    vistas: set[str] = set()
    for r in reglas_raw:
        if not isinstance(r, dict):
            continue
        col = str(r.get("col", "")).strip()
        if col in columnas and col in df.columns and col not in vistas:
            reglas.append({"col": col, "asc": bool(r.get("asc", False))})
            vistas.add(col)
    return reglas


def _claves_orden_columna(serie: pd.Series, asc: bool) -> list[tuple]:
    """Devuelve la clave comparable de ordenamiento por fila para `serie`."""
    vals = serie.tolist()
    if es_columna_numerica(serie):
        parsed = [
            (round(num, 6) if (num := extraer_valor_numerico(v)) is not None else None)
            for v in vals
        ]
        return [
            (1, 0.0) if p is None else (0, p if asc else -p)
            for p in parsed
        ]
    es_b = _es_serie_booleana(serie)
    txts = [_normalizar_texto_celda(v, es_bool=es_b).lower() for v in vals]
    es_vac = [t in _VALORES_VACIOS for t in txts]
    if asc:
        return [
            (1, "") if vac else (0, txt)
            for txt, vac in zip(txts, es_vac)
        ]
    unicos_desc = sorted(
        {t for t, v in zip(txts, es_vac) if not v}, reverse=True
    )
    rango = {t: r for r, t in enumerate(unicos_desc)}
    return [
        (1, 0) if vac else (0, rango[txt])
        for txt, vac in zip(txts, es_vac)
    ]


def _particionar_en_subgrupos(df: pd.DataFrame, reglas: list[dict]) -> list[list[int]]:
    """
    Aplica las `reglas` de ordenamiento nivel por nivel:
    - En cada nivel ordena únicamente los subgrupos con tamaño > 1 (los de tamaño 1
      permanecen intactos en su posición).
    - Parte cada subgrupo ordenado en nuevos subgrupos contiguos de valores empatados
      para que el siguiente nivel ordene solo dentro de los subgrupos con tamaño > 1.
    """
    n = len(df)
    if n == 0:
        return []
    grupos: list[list[int]] = [list(range(n))]
    for regla in reglas or []:
        if not isinstance(regla, dict):
            continue
        col = str(regla.get("col", "")).strip()
        if not col or col not in df.columns:
            continue
        asc = bool(regla.get("asc", False))
        claves_col = _claves_orden_columna(df[col], asc)
        nuevos_grupos: list[list[int]] = []
        for grupo in grupos:
            if len(grupo) <= 1:
                nuevos_grupos.append(grupo)
                continue
            grupo_ord = sorted(grupo, key=lambda i: claves_col[i])
            sub_actual = [grupo_ord[0]]
            clave_actual = claves_col[grupo_ord[0]]
            for pos in grupo_ord[1:]:
                c = claves_col[pos]
                if c == clave_actual:
                    sub_actual.append(pos)
                else:
                    nuevos_grupos.append(sub_actual)
                    sub_actual = [pos]
                    clave_actual = c
            nuevos_grupos.append(sub_actual)
        grupos = nuevos_grupos
    return grupos


def tiene_subgrupos_ordenables(df: pd.DataFrame, reglas: list[dict]) -> bool:
    """
    Devuelve True si tras aplicar `reglas` sobre `df` existe al menos un subgrupo
    de filas empatadas con tamaño > 1 que permita un ordenamiento de mayor orden.
    """
    if df.empty or len(df) <= 1:
        return False
    reglas_ok = [
        r
        for r in (reglas or [])
        if isinstance(r, dict) and str(r.get("col", "")).strip() in df.columns
    ]
    if not reglas_ok:
        return True
    grupos = _particionar_en_subgrupos(df, reglas_ok)
    return any(len(g) > 1 for g in grupos)


def aplicar_orden_tabla(
    df: pd.DataFrame,
    *,
    key: str,
    columnas: list[str],
    session_state=None,
) -> pd.DataFrame:
    """
    Ordena `df` únicamente según los criterios agregados (`tc_ord_reglas_{key}`, en orden
    de prioridad), aplicando cada criterio únicamente sobre los subgrupos con tamaño > 1
    formados por el criterio anterior. Si no hay criterios agregados, devuelve `df` intacto.
    """
    if df.empty:
        return df
    ss = session_state if session_state is not None else st.session_state
    reglas = _obtener_reglas_orden_efectivas(
        df, key=key, columnas=columnas, session_state=ss
    )
    if not reglas:
        return df

    grupos = _particionar_en_subgrupos(df, reglas)
    posiciones = [pos for g in grupos for pos in g]
    return df.iloc[posiciones]


def _formatear_regla_orden_chip(idx: int, regla: dict, etiquetas: dict[str, str]) -> str:
    col = str(regla.get("col", ""))
    etq = etiquetas.get(col, col)
    flecha = "↑" if bool(regla.get("asc", False)) else "↓"
    return f"{idx + 1}. {etq} {flecha}"


def _formatear_regla_chip(regla: dict, etiquetas: dict[str, str]) -> str:
    col = str(regla.get("col", ""))
    etq = etiquetas.get(col, col)
    op = str(regla.get("op", ""))
    val = regla.get("val")
    if isinstance(val, (list, tuple, set)):
        val_txt = ", ".join(str(x) for x in val)
    elif isinstance(val, float):
        val_txt = f"{val:g}"
    else:
        val_txt = str(val)
    return f"{etq} {op} {val_txt}"


def render_controles_tabla(
    df_base: pd.DataFrame,
    *,
    key: str,
    columnas: list[str],
    etiquetas: dict[str, str] | None = None,
    key_pag: str | None = None,
    keys_pag: tuple[str, ...] | list[str] | None = None,
) -> None:
    """
    Renderiza una barra minimalista (NO colapsable) para agregar criterios de
    ordenamiento y reglas de filtro por cualquier columna. Solo afectan a la tabla
    los criterios/reglas agregados con ➕ (quitarlos con ✕ o Limpiar los desactiva).
    """
    cols_ok = [c for c in columnas if c in df_base.columns]
    if not cols_ok:
        return
    etq_map = dict(etiquetas or {})

    k_ord_col = f"tc_ord_col_{key}"
    k_ord_dir = f"tc_ord_dir_{key}"
    k_ord_reglas = f"tc_ord_reglas_{key}"
    k_flt_col = f"tc_flt_col_{key}"
    k_flt_op = f"tc_flt_op_{key}"
    k_flt_num = f"tc_flt_val_num_{key}"
    k_flt_txt = f"tc_flt_val_txt_{key}"
    k_flt_reglas = f"tc_flt_reglas_{key}"

    if st.session_state.get(k_ord_col) not in cols_ok:
        st.session_state[k_ord_col] = cols_ok[0]
    st.session_state.setdefault(k_ord_dir, "↓ Desc")
    _meta_init = TABLAS_CON_MENU.get(key)
    _cfg_init = st.session_state.get("cfg_inicial") if isinstance(st.session_state.get("cfg_inicial"), dict) else {}
    _est_init = (
        normalizar_estado_menu_tabla(_cfg_init.get(_meta_init["clave_cfg"]))
        if _meta_init and _meta_init["clave_cfg"] in _cfg_init
        else {"ord": [], "flt": []}
    )
    if k_ord_reglas not in st.session_state:
        st.session_state[k_ord_reglas] = copy.deepcopy(_est_init["ord"])

    if st.session_state.get(k_flt_col) not in cols_ok:
        st.session_state[k_flt_col] = cols_ok[0]
    if k_flt_reglas not in st.session_state:
        st.session_state[k_flt_reglas] = copy.deepcopy(_est_init["flt"])

    pags_reset = list(keys_pag or [])
    if key_pag and key_pag not in pags_reset:
        pags_reset.append(key_pag)

    autofiltro_cache = bool((_meta_init or {}).get("autofiltro_cache", False))
    # Tablas donde, además de la regla automática, se rellena el campo de valores del filtro
    rellenar_campo_cache = (not autofiltro_cache) or bool(
        (_meta_init or {}).get("autofiltro_rellena_campo", False)
    )
    col_ticker_tabla = next(
        (c for c in df_base.columns if str(c).strip().lower() == "ticker"), None
    )
    if autofiltro_cache and col_ticker_tabla is not None:
        tks_auto = consumir_precarga_pendiente(f"__autofiltro_tabla_{key}")
        if tks_auto:
            k_auto_regla = f"_tc_autoflt_regla_{key}"
            regla_auto = {"col": col_ticker_tabla, "op": "contiene", "val": list(tks_auto)}
            # Reemplaza cualquier regla 'Ticker contiene …' (la automática anterior o una puesta a
            # mano) en su misma posición; si no había ninguna, la agrega al final.
            lista_auto = []
            insertada = False
            for r in (st.session_state.get(k_flt_reglas, []) or []):
                es_ticker_contiene = (
                    isinstance(r, dict)
                    and str(r.get("col", "")).strip().lower() == "ticker"
                    and str(r.get("op", "")) == "contiene"
                )
                if es_ticker_contiene:
                    if not insertada:
                        lista_auto.append(regla_auto)
                        insertada = True
                    continue
                lista_auto.append(r)
            if not insertada:
                lista_auto.append(regla_auto)
            st.session_state[k_flt_reglas] = lista_auto
            st.session_state[k_auto_regla] = regla_auto
            for kp in pags_reset:
                st.session_state[f"pag_num_{kp}"] = 1

    def _reset_pag_cb() -> None:
        for kp in pags_reset:
            st.session_state[f"pag_num_{kp}"] = 1

    col_flt_cur = str(st.session_state[k_flt_col])
    serie_flt = df_base[col_flt_cur]
    col_es_num = es_columna_numerica(serie_flt)
    unicos_cat = [] if col_es_num else _valores_unicos_ordenados(serie_flt)
    es_col_ticker = str(col_flt_cur or "").strip().lower() == "ticker"
    permite_extra_tk = es_col_ticker and bool(
        (TABLAS_CON_MENU.get(key) or {}).get("permitir_tickers_extra", False)
    )
    usa_cat_opts = (not col_es_num) and (
        es_col_ticker or (bool(unicos_cat) and len(unicos_cat) <= 30)
    )

    ops_disponibles = (
        list(OPS_NUMERICOS)
        if col_es_num
        else (
            list(OPS_TEXTO)
            if es_col_ticker
            else (list(OPS_CATEGORICOS) if usa_cat_opts else list(OPS_TEXTO))
        )
    )
    if st.session_state.get(k_flt_op) not in ops_disponibles:
        st.session_state[k_flt_op] = ops_disponibles[0]
    op_cur = str(st.session_state[k_flt_op])

    def _fmt_col(c: str) -> str:
        return etq_map.get(c, c)

    mask_ord_eval = evaluar_filtros_tabla(df_base, key=key, columnas=cols_ok)
    df_eval_ord = df_base.loc[mask_ord_eval] if not df_base.empty else df_base

    def _agregar_orden_cb() -> None:
        col_o = str(st.session_state.get(k_ord_col, "") or "").strip()
        if col_o not in cols_ok:
            return
        asc_o = str(st.session_state.get(k_ord_dir, "↓ Desc") or "↓ Desc").startswith("↑")
        lista_o = [
            r
            for r in (st.session_state.get(k_ord_reglas, []) or [])
            if isinstance(r, dict) and str(r.get("col", "")) != col_o
        ]
        if lista_o and not tiene_subgrupos_ordenables(df_eval_ord, lista_o):
            return
        lista_o.append({"col": col_o, "asc": asc_o})
        st.session_state[k_ord_reglas] = lista_o
        _reset_pag_cb()

    # Una sola fila minimalista inline (sin checkboxes ni expander): solo aplica lo agregado con ➕
    mostrar_cache_tk = es_col_ticker and (not col_es_num) and (op_cur in ("contiene", "no contiene"))
    if mostrar_cache_tk:
        c_olbl, c_oc, c_od, c_oadd, c_flbl, c_fc, c_fop, c_fv, c_fcache, c_fadd = st.columns(
            [0.62, 1.45, 0.92, 0.40, 0.58, 1.45, 0.92, 1.72, 0.38, 0.40],
            vertical_alignment="center",
        )
    else:
        c_olbl, c_oc, c_od, c_oadd, c_flbl, c_fc, c_fop, c_fv, c_fadd = st.columns(
            [0.65, 1.5, 0.95, 0.42, 0.6, 1.5, 0.95, 2.0, 0.42],
            vertical_alignment="center",
        )
        c_fcache = None

    c_olbl.caption("Ordenar")
    col_ord_sel = str(
        c_oc.selectbox(
            "Ordenar por",
            options=cols_ok,
            format_func=_fmt_col,
            key=k_ord_col,
            label_visibility="collapsed",
        )
    )
    c_od.selectbox(
        "Dirección",
        options=["↓ Desc", "↑ Asc"],
        key=k_ord_dir,
        label_visibility="collapsed",
    )
    reglas_ord_activas = _obtener_reglas_orden_efectivas(
        df_eval_ord, key=key, columnas=cols_ok
    )
    reglas_previas_sel = [r for r in reglas_ord_activas if r["col"] != col_ord_sel]
    puede_agregar_orden = (
        not reglas_previas_sel
        or tiene_subgrupos_ordenables(df_eval_ord, reglas_previas_sel)
    )
    ayuda_ord_add = (
        "Agregar nivel de ordenamiento: cada criterio ordena dentro de los subgrupos formados por el anterior (1° → 2° → 3°...)."
        if puede_agregar_orden
        else "No se puede agregar un ordenamiento de mayor orden: el ordenamiento anterior no formó ningún subgrupo con más de 1 fila."
    )
    c_oadd.button(
        "➕",
        key=f"tc_ord_add_{key}",
        disabled=(not puede_agregar_orden),
        help=ayuda_ord_add,
        use_container_width=True,
        on_click=_agregar_orden_cb,
    )

    c_flbl.caption("Filtrar")
    c_fc.selectbox(
        "Columna filtro",
        options=cols_ok,
        format_func=_fmt_col,
        key=k_flt_col,
        label_visibility="collapsed",
    )
    op_sel = c_fop.selectbox(
        "Operador",
        options=ops_disponibles,
        key=k_flt_op,
        label_visibility="collapsed",
    )

    k_flt_cat = f"tc_flt_val_cat_{key}_{col_flt_cur}"
    k_tk_inv_aviso = f"_tc_tk_invalid_{key}"
    usa_multiselect_actual = (
        (not col_es_num)
        and (
            (es_col_ticker and op_sel in ("contiene", "no contiene"))
            or ((not es_col_ticker) and usa_cat_opts and op_sel in ("es", "no es"))
        )
    )
    if col_es_num:
        st.session_state.setdefault(k_flt_num, "")
        c_fv.text_input(
            "Valor numérico",
            key=k_flt_num,
            placeholder="Valor (ej: 1.5)",
            label_visibility="collapsed",
        )
    elif usa_multiselect_actual:
        if permite_extra_tk:
            if es_col_ticker and rellenar_campo_cache:
                precargar_campo_cache(k_flt_cat)
            sel_prev_raw = [
                str(v).strip().upper()
                for v in (st.session_state.get(k_flt_cat) or [])
                if str(v).strip()
            ]
            opciones_cat = list(dict.fromkeys(sel_prev_raw))
            if sel_prev_raw != list(st.session_state.get(k_flt_cat) or []):
                st.session_state[k_flt_cat] = sel_prev_raw
            else:
                st.session_state.setdefault(k_flt_cat, [])

            def _validar_tc_cat_cb(
                _k=k_flt_cat,
                _k_inv=k_tk_inv_aviso,
                _conocidos=tuple(unicos_cat),
            ) -> None:
                raw_s = list(st.session_state.get(_k) or [])
                validos_s, inv_s = validar_tickers_manuales_multiselect(
                    raw_s,
                    conocidos=set(_conocidos) | set(obtener_tickers_cache()),
                )
                st.session_state[_k] = validos_s
                if inv_s:
                    st.session_state[_k_inv] = inv_s

            try:
                c_fv.multiselect(
                    "Valores",
                    options=opciones_cat,
                    key=k_flt_cat,
                    accept_new_options=True,
                    on_change=_validar_tc_cat_cb,
                    placeholder="Escribe ticker o pulsa 📋...",
                    label_visibility="collapsed",
                )
            except TypeError:
                c_fv.multiselect(
                    "Valores",
                    options=sorted(
                        dict.fromkeys([*unicos_cat, *sel_prev_raw]),
                        key=lambda s: s.lower(),
                    ),
                    key=k_flt_cat,
                    placeholder="Escribe o elige valor(es)...",
                    label_visibility="collapsed",
                )
            if c_fcache is not None:
                render_boton_cargar_cache(
                    c_fcache,
                    key=f"btn_cache_load_tc_cat_{key}",
                    destino_widget_key=k_flt_cat,
                    modo="multiselect",
                    opciones=None,
                )
        else:
            opciones_cat = unicos_cat
            if es_col_ticker and rellenar_campo_cache:
                precargar_campo_cache(k_flt_cat, opciones=list(opciones_cat))
            prev_cat = [v for v in (st.session_state.get(k_flt_cat) or []) if v in opciones_cat]
            if prev_cat != list(st.session_state.get(k_flt_cat) or []):
                st.session_state[k_flt_cat] = prev_cat
            else:
                st.session_state.setdefault(k_flt_cat, [])
            c_fv.multiselect(
                "Valores",
                options=opciones_cat,
                key=k_flt_cat,
                placeholder="Elige valor(es)...",
                label_visibility="collapsed",
            )
            if c_fcache is not None:
                render_boton_cargar_cache(
                    c_fcache,
                    key=f"btn_cache_load_tc_cat_{key}",
                    destino_widget_key=k_flt_cat,
                    modo="multiselect",
                    opciones=opciones_cat,
                )
    else:
        st.session_state.setdefault(k_flt_txt, "")
        c_fv.text_input(
            "Texto filtro",
            key=k_flt_txt,
            placeholder="Ej: NVDA" if es_col_ticker else "Buscar texto...",
            label_visibility="collapsed",
        )

    regla_inline_actual = _construir_regla_inline_desde_ss(
        df_base, key=key, columnas=cols_ok
    )

    def _agregar_regla_cb() -> None:
        regla_n = _construir_regla_inline_desde_ss(df_base, key=key, columnas=cols_ok)
        if regla_n is None:
            return
        lista = list(st.session_state.get(k_flt_reglas, []) or [])
        if regla_n not in lista:
            lista.append(regla_n)
        st.session_state[k_flt_reglas] = lista
        st.session_state[k_flt_num] = ""
        st.session_state[k_flt_txt] = ""
        st.session_state[k_flt_cat] = []
        _reset_pag_cb()

    c_fadd.button(
        "➕",
        key=f"tc_flt_add_{key}",
        disabled=(regla_inline_actual is None),
        help="Agregar esta regla de filtro a la tabla.",
        use_container_width=True,
        on_click=_agregar_regla_cb,
    )

    inv_tc_aviso = st.session_state.pop(k_tk_inv_aviso, None)
    if inv_tc_aviso:
        st.warning(
            f"⚠️ Ticker(s) inválido(s) o sin datos en mercado: **{', '.join(inv_tc_aviso)}**"
        )

    reglas_ord_guardadas = list(st.session_state.get(k_ord_reglas, []) or [])
    if reglas_ord_guardadas:
        def _quitar_orden_cb(idx_rm: int) -> None:
            lst = list(st.session_state.get(k_ord_reglas, []) or [])
            if 0 <= idx_rm < len(lst):
                lst.pop(idx_rm)
            st.session_state[k_ord_reglas] = lst
            _reset_pag_cb()

        def _limpiar_ordenes_cb() -> None:
            st.session_state[k_ord_reglas] = []
            _reset_pag_cb()

        n_ord_chips = len(reglas_ord_guardadas)
        cols_ochips = st.columns([0.7] + [1.45] * n_ord_chips + [0.85], vertical_alignment="center")
        cols_ochips[0].caption("Orden:")
        for idx_o, regla_o in enumerate(reglas_ord_guardadas):
            cols_ochips[idx_o + 1].button(
                f"✕ {_formatear_regla_orden_chip(idx_o, regla_o, etq_map)}",
                key=f"tc_ord_rm_{key}_{idx_o}",
                use_container_width=True,
                help="Quitar este criterio de ordenamiento",
                on_click=_quitar_orden_cb,
                args=(idx_o,),
            )
        cols_ochips[-1].button(
            "Limpiar",
            key=f"tc_ord_clr_{key}",
            use_container_width=True,
            help="Quitar todos los criterios de ordenamiento",
            on_click=_limpiar_ordenes_cb,
        )
        if not tiene_subgrupos_ordenables(df_eval_ord, reglas_ord_activas):
            st.caption(
                "ℹ️ El ordenamiento actual no forma subgrupos con más de 1 fila; no se pueden agregar niveles adicionales."
            )

    reglas_guardadas = list(st.session_state.get(k_flt_reglas, []) or [])
    if reglas_guardadas:
        def _quitar_regla_cb(idx_rm: int) -> None:
            lst = list(st.session_state.get(k_flt_reglas, []) or [])
            if 0 <= idx_rm < len(lst):
                lst.pop(idx_rm)
            st.session_state[k_flt_reglas] = lst
            _reset_pag_cb()

        def _limpiar_reglas_cb() -> None:
            st.session_state[k_flt_reglas] = []
            st.session_state[k_flt_num] = ""
            st.session_state[k_flt_txt] = ""
            st.session_state[k_flt_cat] = []
            _reset_pag_cb()

        n_chips = len(reglas_guardadas)
        cols_chips = st.columns([0.7] + [1.6] * n_chips + [0.85], vertical_alignment="center")
        cols_chips[0].caption("Filtros:")
        for idx_r, regla_r in enumerate(reglas_guardadas):
            cols_chips[idx_r + 1].button(
                f"✕ {_formatear_regla_chip(regla_r, etq_map)}",
                key=f"tc_flt_rm_{key}_{idx_r}",
                use_container_width=True,
                help="Quitar esta regla de filtro",
                on_click=_quitar_regla_cb,
                args=(idx_r,),
            )
        cols_chips[-1].button(
            "Limpiar",
            key=f"tc_flt_clr_{key}",
            use_container_width=True,
            help="Quitar todas las reglas de filtro",
            on_click=_limpiar_reglas_cb,
        )
