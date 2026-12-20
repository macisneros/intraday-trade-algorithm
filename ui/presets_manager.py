"""Fachada compatible: la implementación vive en `nucleo/presets_manager.py` (sin Streamlit)."""
from nucleo.presets_manager import (  # noqa: F401
    ORDEN_SECCIONES_PRESET,
    SECCIONES_CHECKBOX_HABILITAR,
    SECCIONES_PRESET,
    PresetManager,
    asegurar_secciones_activadas_en_parche,
    detectar_secciones_inactivas_en_ui,
    seccion_esta_activada,
)
