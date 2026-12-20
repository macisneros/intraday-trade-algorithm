"""Fachada compatible de `IntradayStateManager` sobre `nucleo/config_*` y `ui/state_*`.

La lógica de esquema, parsers y persistencia CSV vive sin Streamlit en:
- `nucleo/config_schema.py`
- `nucleo/config_persistencia.py`

El puente con `st.session_state`, editores vivos y callbacks de tickers vive en:
- `ui/state_sync.py`
- `ui/state_tickers_condiciones.py`
"""
from __future__ import annotations

import streamlit as st

from nucleo import config_persistencia as _persist
from nucleo import config_schema as _schema
from ui import state_sync as _sync
from ui import state_tickers_condiciones as _tc


class IntradayStateManager:
    """Gestiona el estado de sesión y persistencia en CSV de la configuración del usuario."""

    MARCOS_VALIDOS = _schema.MARCOS_VALIDOS
    ALCANCES_NTFY_VALIDOS = _schema.ALCANCES_NTFY_VALIDOS
    TIPOS_SENAL_NTFY_VALIDOS = _schema.TIPOS_SENAL_NTFY_VALIDOS
    CONDICIONES_ALERTA_VALIDAS = _schema.CONDICIONES_ALERTA_VALIDAS
    MODOS_FILTRO_FILAS_VALIDOS = _schema.MODOS_FILTRO_FILAS_VALIDOS
    METODOS_SL_VALIDOS = _schema.METODOS_SL_VALIDOS
    SENSIBILIDADES_DESACELERACION_VALIDAS = _schema.SENSIBILIDADES_DESACELERACION_VALIDAS
    PREMARKET_UNIVERSOS_VALIDOS = _schema.PREMARKET_UNIVERSOS_VALIDOS
    PREMARKET_DIRS_VALIDAS = _schema.PREMARKET_DIRS_VALIDAS

    @classmethod
    def _ruta_csv(cls) -> str:
        return _persist.ruta_csv()

    @staticmethod
    def _parsear_bool(raw_val, default: bool = False) -> bool:
        return _schema._parsear_bool(raw_val, default=default)

    @staticmethod
    def _parsear_float(raw_val, default: float) -> float:
        return _schema._parsear_float(raw_val, default)

    @staticmethod
    def _parsear_int(raw_val, default: int) -> int:
        return _schema._parsear_int(raw_val, default)

    @staticmethod
    def _parsear_lista_tickers(raw_val) -> list[str]:
        return _schema._parsear_lista_tickers(raw_val)

    @classmethod
    def _parsear_reglas_ntfy_tickers(cls, raw_val) -> dict[str, str]:
        return _schema._parsear_reglas_ntfy_tickers(raw_val)

    @classmethod
    def _parsear_lista_alertas(cls, raw_val) -> list[dict]:
        return _schema._parsear_lista_alertas(raw_val)

    @classmethod
    def _parsear_marcos_consenso(cls, raw_val) -> list[str]:
        return _schema._parsear_marcos_consenso(raw_val)

    @staticmethod
    def _a_porcentaje_riesgo_ui(raw_val, default_pct: float = 0.5) -> float:
        return _schema._a_porcentaje_riesgo_ui(raw_val, default_pct=default_pct)

    @staticmethod
    def _valores_por_defecto() -> dict:
        return _schema._valores_por_defecto()

    @classmethod
    def cargar_configuracion(cls) -> dict:
        return _persist.cargar_configuracion()

    @classmethod
    def guardar_claves(cls, cambios: dict) -> str:
        return _persist.guardar_claves(cambios, session_state=st.session_state)

    @classmethod
    def guardar_configuracion(cls, params: dict) -> str:
        return _persist.guardar_configuracion(params, session_state=st.session_state)

    @classmethod
    def filas_configuracion(cls, params: dict, efectos: bool = True) -> list[dict]:
        return _persist.filas_configuracion(params, efectos=efectos, session_state=st.session_state)

    @classmethod
    def _sincronizar_secciones_a_session_state(
        cls,
        cfg: dict,
        secciones: list[str] | tuple[str, ...] | set[str] | None = None,
        *,
        desde_chunckie: bool = False,
    ) -> list[str]:
        return _sync.sincronizar_secciones_a_session_state(
            cfg,
            secciones=secciones,
            desde_chunckie=desde_chunckie,
            session_state=st.session_state,
        )

    @staticmethod
    def _parsear_condiciones_cierre_default(raw) -> dict:
        return _schema._parsear_condiciones_cierre_default(raw)

    @staticmethod
    def _leer_condiciones_desde_prefijo(pref: str, base: dict) -> dict | None:
        return _tc._leer_condiciones_desde_prefijo(pref, base)

    @staticmethod
    def registrar_edicion_viva_condiciones(
        prefijo: str,
        cond: dict,
        tpl_ver: int,
        *,
        forzar_sync: bool = False,
    ) -> bool:
        return _tc.registrar_edicion_viva_condiciones(
            prefijo, cond, tpl_ver, forzar_sync=forzar_sync
        )

    @classmethod
    def leer_condiciones_cierre_vivas(cls, fallback: dict | None = None) -> dict:
        return _tc.leer_condiciones_cierre_vivas(fallback=fallback)

    @classmethod
    def guardar_plantilla_condiciones_cierre(
        cls,
        condiciones: dict,
        params_base: dict | None = None,
    ) -> dict:
        return _tc.guardar_plantilla_condiciones_cierre(condiciones, params_base=params_base)

    @classmethod
    def aplicar_config_a_session_state(cls, cfg: dict) -> None:
        _sync.aplicar_config_a_session_state(cfg, session_state=st.session_state)

    @classmethod
    def aplicar_parche_a_session_state(
        cls,
        parche: dict,
        secciones: list[str] | tuple[str, ...] | None = None,
        *,
        desde_chunckie: bool = False,
    ) -> list[str]:
        return _sync.aplicar_parche_a_session_state(
            parche,
            secciones=secciones,
            desde_chunckie=desde_chunckie,
            session_state=st.session_state,
        )

    @classmethod
    def restablecer_configuracion_por_defecto(cls) -> dict:
        return _sync.restablecer_configuracion_por_defecto(session_state=st.session_state)

    @classmethod
    def inicializar(cls) -> None:
        _sync.inicializar(session_state=st.session_state)

    @staticmethod
    def procesar_enter_ticker(validador=None) -> None:
        _tc.procesar_enter_ticker(validador=validador)

    @staticmethod
    def sincronizar_borrado_etiquetas() -> None:
        _tc.sincronizar_borrado_etiquetas()

    @staticmethod
    def ordenar_tickers_alfabeticamente() -> None:
        _tc.ordenar_tickers_alfabeticamente()

    @staticmethod
    def deshacer_ultimo_borrado_ticker() -> None:
        _tc.deshacer_ultimo_borrado_ticker()

    @staticmethod
    def quitar_tickers_sin_datos() -> None:
        return _tc.quitar_tickers_sin_datos()
