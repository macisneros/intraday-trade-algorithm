"""👁️ Columnas de las tablas del Radar (Favoritos y Cuadro Detallado): cuáles hay, en qué grupo y cuáles oculta el usuario.

Se guarda en `radar_vista`: {"ocultas": [ids], "plegadas": ["favoritos", "cuadro"]}. Solo cambia lo que se ve. Se apuntan las
ocultas y no las visibles para que una columna nueva salga sola. Este módulo NO importa streamlit.
"""
from __future__ import annotations

import json

CLAVE = "radar_vista"
# Sin ellas no se sabe de qué activo es una fila ni qué dice.
FIJAS = ("Ticker", "Veredicto")
# En el orden en que salen en la tabla, después de las fijas: primero lo que hace falta para decidir.
GRUPOS: dict[str, tuple[str, ...]] = {
    "🎯 Señal": ("Prob_1R", "Confluencia", "Confluencia_EMA"),
    "💼 Operación": ("R", "Riesgo_$", "Inversion_$", "Acciones", "Entrada", "Salida", "SL", "TP"),
    "🧮 De dónde sale el puntaje": ("Est_Neto", "Ind_Neto", "Flujo_Inst", "Sesgo", "MTF_Corto", "MTF_Largo"),
    "📅 Avisos": ("Contexto", "Resultados"),
    "📐 Precio y volumen": (
        "RVOL", "Rango_ORB_%", "ATR", "Regimen", "Setup", "Divergencia", "Ext_ATR", "Espacio", "Impulso",
    ),
}  # fmt: skip
GRUPO_DE = {c: g for g, cols in GRUPOS.items() for c in cols}
COLUMNAS = (*FIJAS, *GRUPO_DE)
SECCIONES = ("favoritos", "cuadro")

# Las casillas de la antigua sección 👁️ Vistas de Ajustes.
_VISTAS_ANTES = {
    "contexto": ("Contexto", "Resultados"),
    "mtf": ("MTF_Corto", "MTF_Largo"),
    "estructura": ("Regimen", "Setup", "Divergencia", "Ext_ATR", "Espacio", "Impulso"),
    "gestion_riesgo": GRUPOS["💼 Operación"],
    "volumen": ("RVOL", "Rango_ORB_%", "ATR"),
    "veredicto": GRUPOS["🎯 Señal"],
    "metricas": ("Est_Neto", "Ind_Neto", "Flujo_Inst", "Sesgo"),
}


def disponibles(*, gestion_riesgo: bool, contexto_macro: bool, divergencia: bool) -> list[str]:
    """Las que tienen sentido con los ajustes de ahora."""
    fuera = set() if gestion_riesgo else set(GRUPOS["💼 Operación"])
    if not contexto_macro:
        fuera.add("Contexto")
    if not divergencia:
        fuera.add("Divergencia")
    return [c for c in COLUMNAS if c not in fuera]


def normalizar(raw) -> dict[str, list[str]]:
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except ValueError:
            raw = None
    raw = raw if isinstance(raw, dict) else {}

    def lista(clave: str, validas) -> list[str]:
        puestas = raw.get(clave)
        return [c for c in validas if c in puestas] if isinstance(puestas, (list, tuple)) else []

    return {"ocultas": lista("ocultas", GRUPO_DE), "plegadas": lista("plegadas", SECCIONES)}


def desde_vistas(vistas) -> dict[str, list[str]]:
    """Lo mismo que hacían las casillas de 👁️ Vistas, para no perder lo que hubiera en los ajustes, los Chunckies o un archivo
    exportado. El Ticker y el Veredicto ya no se pueden quitar."""
    vistas = vistas if isinstance(vistas, dict) else {}
    ocultas = [c for casilla, cols in _VISTAS_ANTES.items() if vistas.get(casilla) is False for c in cols]
    antes = {"favoritos": "ocultar_favoritos", "cuadro": "ocultar_cuadro_ejecucion"}
    return normalizar({"ocultas": ocultas, "plegadas": [s for s, k in antes.items() if vistas.get(k) is True]})


def en_chunckie(datos: dict) -> dict:
    """Los datos de un Chunckie, con `radar_vista` en vez de las vistas de antes."""
    if "vistas" not in datos:
        return datos
    return {CLAVE: desde_vistas(datos["vistas"]), **{k: v for k, v in datos.items() if k != "vistas"}}
