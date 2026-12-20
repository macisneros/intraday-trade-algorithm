"""Fachada compatible: la lógica del portafolio por sectores vive en `nucleo/portafolio_sectores.py`."""

from __future__ import annotations

from nucleo.portafolio_sectores import (  # noqa: F401
    DIRECCIONES,
    EJEMPLOS_POR_SECTOR,
    INDICES,
    PCT_CONCENTRACION,
    SECTOR_ETF,
    SECTORES,
    SECTORES_YAHOO,
    SIN_SECTOR,
    VEREDICTOS_DIRECCION,
    _CLAVE_CACHE,
    _DIAS_VALIDEZ,
    _SEG_REINTENTO_FALLO,
    _consultar_yahoo,
    _num,
    armar_portafolio,
    obtener_sectores,
    sugerencias_para_sectores,
)
