"""Constantes y normalizadores puros de marcos temporales, heatmaps y escenas macro.

Este módulo NO importa streamlit.
"""
from __future__ import annotations

import json

import pandas as pd


MARCOS_INTRADIA = ["5m", "15m", "1h"]
MARCOS_SWING = ["4h", "1D", "1W"]
OPCIONES_MARCO = MARCOS_INTRADIA + MARCOS_SWING
OPCIONES_FILTRO_FILAS = ["Todos los activos", "Solo favoritos", "Activos en específico", "Por sector"]
OPCIONES_ORDEN_HEATMAPS = (
    "Sin ordenamiento",
    "Mayor cantidad de métricas en verde",
    "Menor cantidad de métricas en verde",
    "Mayor cantidad de métricas en rojo",
    "Menor cantidad de métricas en rojo",
    "Mayor cantidad de métricas en gris",
    "Menor cantidad de métricas en gris",
)

ESTADOS_LONG_ALCISTA = {"LONG", "ALCISTA"}
ESTADOS_SHORT_BAJISTA = {"SHORT", "BAJISTA"}
ESTADOS_NEUTRAL = {"NEUTRAL"}
ESTADOS_VALIDOS_HM = {"LONG_ALCISTA", "SHORT_BAJISTA", "NEUTRAL"}
ORDEN_ESTADOS_HM = ("LONG_ALCISTA", "NEUTRAL", "SHORT_BAJISTA")
ETIQUETAS_ESTADOS_HM = {
    "LONG_ALCISTA": "LONG / ALCISTA",
    "NEUTRAL": "NEUTRAL",
    "SHORT_BAJISTA": "SHORT / BAJISTA",
}

CLAVES_FILTRO_ESTADOS_HM = (
    "hm_filtro_estados_activo",
    "hm_chk_long_alcista",
    "hm_chk_neutral",
    "hm_chk_short_bajista",
    "hm_subconjuntos_estados",
    "hm_orden_metricas",
)

ESCENAS_MACRO = {
    "Día normal": ("NORMAL", "NEUTRAL", False),
    # Entorno y dirección se detectan en cada evaluación (nucleo/macro_automatico.py); esto es lo guardado.
    "Automático": ("NORMAL", "NEUTRAL", False),
    "Mercado alcista": ("RIESGO_ON", "ALCISTA", False),
    "Mercado defensivo": ("RIESGO_OFF", "BAJISTA", False),
    "Pausa por noticia / dato": ("EVENTO_PROXIMO", "NEUTRAL", True),
    "Personalizado": (None, None, None),
}

ALIAS_ESCENAS_MACRO = {
    "Mercado alcista (a favor de compras)": "Mercado alcista",
    "Mercado defensivo / cautela": "Mercado defensivo",
}

ETIQUETAS_MODO_MACRO = {
    "NORMAL": "Normal",
    "RIESGO_ON": "Apetito de riesgo",
    "RIESGO_OFF": "Cautela / Defensivo",
    "EVENTO_PROXIMO": "Evento próximo",
}

ETIQUETAS_SESGO_MACRO = {
    "NEUTRAL": "Neutral",
    "ALCISTA": "Alcista",
    "BAJISTA": "Bajista",
}


def estilo_activo(marco: str) -> str:
    return "Swing Trading" if marco in MARCOS_SWING else "Day Trading"


def escena_desde_cfg(cfg: dict) -> str:
    escena_guardada = str(cfg.get("escena_macro", "")).strip()
    escena_guardada = ALIAS_ESCENAS_MACRO.get(escena_guardada, escena_guardada)
    if escena_guardada in ESCENAS_MACRO:
        return escena_guardada

    modo = str(cfg.get("modo_macro", "NORMAL")).upper()
    sesgo = str(cfg.get("sesgo_macro", "NEUTRAL")).upper()
    bloqueo = bool(cfg.get("bloquear_evento_macro", False))

    if modo == "NORMAL" and sesgo == "NEUTRAL" and not bloqueo:
        return "Día normal"
    if modo == "RIESGO_ON" and sesgo == "ALCISTA" and not bloqueo:
        return "Mercado alcista"
    if modo == "RIESGO_OFF" and sesgo == "BAJISTA" and not bloqueo:
        return "Mercado defensivo"
    if modo == "EVENTO_PROXIMO" and bloqueo:
        return "Pausa por noticia / dato"
    return "Personalizado"


def normalizar_subconjunto_estados(
    long_alcista: bool = False,
    neutral: bool = False,
    short_bajista: bool = False,
) -> list[str]:
    """Devuelve el subconjunto ordenado de estados marcados."""
    estados: list[str] = []
    if long_alcista:
        estados.append("LONG_ALCISTA")
    if neutral:
        estados.append("NEUTRAL")
    if short_bajista:
        estados.append("SHORT_BAJISTA")
    return estados


def normalizar_subconjuntos_hm(raw_subconjuntos) -> list[list[str]]:
    """Normaliza una lista de subconjuntos evitando duplicados exactos y respetando el orden canónico."""
    datos = raw_subconjuntos
    if isinstance(datos, str) and datos.strip():
        try:
            datos = json.loads(datos.strip())
        except Exception:
            datos = []

    if not isinstance(datos, (list, tuple)):
        return []

    resultado: list[list[str]] = []
    vistos: set[tuple[str, ...]] = set()

    for item in datos:
        if isinstance(item, dict):
            candidatos = [
                k
                for k, v in item.items()
                if str(k).strip().upper() in ESTADOS_VALIDOS_HM and bool(v)
            ]
        elif isinstance(item, (list, tuple, set)):
            candidatos = [str(x).strip().upper() for x in item if str(x).strip()]
        else:
            candidatos = []

        set_est = {c for c in candidatos if c in ESTADOS_VALIDOS_HM}
        if not set_est:
            continue

        ordenado = [est for est in ORDEN_ESTADOS_HM if est in set_est]
        clave = tuple(ordenado)
        if clave not in vistos:
            vistos.add(clave)
            resultado.append(ordenado)

    return resultado


_COLOR_HM = {"LONG_ALCISTA": "verde", "NEUTRAL": "gris", "SHORT_BAJISTA": "rojo"}


def menu_desde_filtros_hm(cfg: dict) -> dict:
    """El menú «🎛️ Filtros y orden» de los mapas de calor (`tc_mapas_calor`) que hace lo mismo que sus controles de antes
    (`filtro_filas_*` y `hm_*`), para no perder lo que hubiera en los ajustes, los Chunckies o un archivo exportado.
    Las columnas y los textos son los de `web/src/radar/menuMapas.ts`."""
    flt: list[dict] = []
    modo = cfg.get("filtro_filas_modo")
    if modo == "Solo favoritos":
        flt.append({"col": "Favorito", "op": "es", "val": ["Sí"]})
    for de_modo, clave, col in (
        ("Activos en específico", "filtro_filas_especificos", "Ticker"),
        ("Por sector", "filtro_filas_sectores", "Sector"),
    ):
        if modo == de_modo and cfg.get(clave):
            flt.append({"col": col, "op": "es", "val": [str(x) for x in cfg[clave]]})
    combinaciones = []
    for estados in normalizar_subconjuntos_hm(cfg.get("hm_subconjuntos_estados")):
        texto = " + ".join(_COLOR_HM[e] for e in estados)
        combinaciones.append(f"Solo {texto}" if len(estados) == 1 else texto.capitalize())
    if combinaciones:
        flt.append({"col": "Combinacion", "op": "es", "val": combinaciones})
    orden = str(cfg.get("hm_orden_metricas") or "")
    ord_ = [
        {"col": color.capitalize(), "asc": orden.startswith("Menor")}
        for color in _COLOR_HM.values()
        if orden.endswith(f"métricas en {color}")
    ]
    return {"ord": ord_, "flt": flt}


def con_menu_de_mapas(secciones, datos: dict) -> dict:
    """Los datos de un Chunckie, con el menú de los mapas de calor en vez de sus filtros de antes."""
    if "filtros_hm" not in secciones or "tc_mapas_calor" in datos:
        return datos
    viejas = {*CLAVES_FILTRO_ESTADOS_HM, "filtro_filas_modo", "filtro_filas_especificos", "filtro_filas_sectores"}
    return {**{k: v for k, v in datos.items() if k not in viejas}, "tc_mapas_calor": menu_desde_filtros_hm(datos)}


def formatear_subconjunto_estados(estados: list[str] | set[str] | tuple[str, ...]) -> str:
    set_est = {str(e).strip().upper() for e in (estados or []) if str(e).strip()}
    partes = [
        ETIQUETAS_ESTADOS_HM[est]
        for est in ORDEN_ESTADOS_HM
        if est in set_est
    ]
    return " + ".join(partes)


def limpiar_texto_celda(series: pd.Series, default_val: str) -> pd.Series:
    return (
        series.fillna(default_val)
        .astype(str)
        .str.strip()
        .replace(
            {
                "": default_val,
                "None": default_val,
                "NONE": default_val,
                "nan": default_val,
                "NaN": default_val,
            }
        )
    )


def normalizar_df_eventos(raw_eventos) -> pd.DataFrame:
    cols = ["activo", "hora_ny", "evento", "impacto", "activos", "todo_el_dia"]
    if isinstance(raw_eventos, pd.DataFrame):
        df = raw_eventos.copy()
    elif isinstance(raw_eventos, list):
        df = pd.DataFrame(raw_eventos)
    else:
        df = pd.DataFrame()

    fila_base = {
        "hora_ny": "08:30",
        "evento": "Dato Macro",
        "impacto": "ALTO",
        "activos": "TODOS",
        "todo_el_dia": False,
        "activo": False,
    }

    if df.empty:
        return pd.DataFrame([fila_base], columns=cols)

    if "activos" not in df.columns:
        if "mercado" in df.columns:
            df["activos"] = df["mercado"].apply(
                lambda v: "TODOS"
                if str(v).strip().upper()
                in ("", "NONE", "NAN", "ALL", "USD", "SPY", "QQQ", "EQUITIES", "MACRO")
                else str(v).strip().upper()
            )
        else:
            df["activos"] = "TODOS"

    for col, default_val in [
        ("hora_ny", "08:30"),
        ("evento", "Evento Macro"),
        ("impacto", "ALTO"),
        ("activos", "TODOS"),
        ("todo_el_dia", False),
        ("activo", False),
    ]:
        if col not in df.columns:
            df[col] = default_val

    hora_raw = limpiar_texto_celda(df["hora_ny"], "")
    evento_raw = limpiar_texto_celda(df["evento"], "")
    activos_raw = limpiar_texto_celda(df["activos"], "")
    es_fila_vacia = (hora_raw == "") & (evento_raw == "") & (activos_raw == "")
    df = df[~es_fila_vacia].copy()

    if df.empty:
        return pd.DataFrame([fila_base], columns=cols)

    df["hora_ny"] = limpiar_texto_celda(df["hora_ny"], "08:30").str.replace(r"^(\d):", r"0\1:", regex=True)
    df["evento"] = limpiar_texto_celda(df["evento"], "Evento Macro")
    df["impacto"] = (
        limpiar_texto_celda(df["impacto"], "ALTO")
        .str.upper()
        .where(lambda s: s.isin(["ALTO", "MEDIO", "BAJO"]), "ALTO")
    )
    df["activos"] = limpiar_texto_celda(df["activos"], "TODOS").str.upper()
    df["todo_el_dia"] = df["todo_el_dia"].fillna(False).astype(bool)
    df["activo"] = df["activo"].fillna(False).astype(bool)
    # `fecha` (vacía = todos los días) y `auto_id` (la agregó nucleo/calendario_macro.py) solo si alguna fila las usa.
    for extra in ("fecha", "auto_id"):
        if extra in df.columns:
            df[extra] = limpiar_texto_celda(df[extra], "")
            if (df[extra] != "").any():
                cols.append(extra)
    return df[cols].reset_index(drop=True)
