"""Fachada compatible de `nucleo/retro_background.py` para la interfaz Streamlit."""
from __future__ import annotations

from nucleo.retro_background import (
    CLAVES_ESTADO_EVALUADOR,
    TIPO_COLA,
    _REGISTRO,
    _RETRO_BACKGROUND_REV,
    _VELAS_POR_BLOQUE,
    _actualizar_propio,
    _cola,
    _ejecutar,
    _estado_local,
    _motor_activo,
    _trabajo_de_cola,
    cancelar_trabajo,
    consumir_resultado_en_sesion,
    ejecutar_trabajo_de_cola,
    estado_trabajo,
    hay_trabajo_en_curso,
    iniciar_trabajo as _iniciar_trabajo_nucleo,
    tomar_resultado_terminado,
)


def iniciar_trabajo(**kwargs) -> bool:
    """Delega en `nucleo.retro_background.iniciar_trabajo` usando el evaluador de `ui.market_service`."""
    if "evaluador_base_fn" not in kwargs or kwargs["evaluador_base_fn"] is None:
        from ui.market_service import MarketDataService

        kwargs["evaluador_base_fn"] = MarketDataService.construir_advisor_y_tableros
    return _iniciar_trabajo_nucleo(**kwargs)
