"""Construcción de foto de configuración para motor.py y política de canales UI vs motor.

Este módulo NO importa streamlit.
"""
from __future__ import annotations

from nucleo.ciclo_vivo import motor_envia_alertas_precio


def construir_foto_config_motor(
    params: dict,
    *,
    estado_ui: dict,
    tickers_perm_vivo,
    claves_suprimidas,
    ntfy_tema: str,
    favoritos_ntfy: list[str],
    firma_eval: str | None = None,
    extra_tickers=None,
    alertas_pausadas_ids=None,
    alerta_editando_id=None,
) -> dict:
    """Arma el payload limpio que se guarda en `.motor/config_interfaz.pkl` para `motor.py`."""
    return {
        "params": {
            k: v
            for k, v in (params or {}).items()
            if k not in ("forzar_recarga",) and not callable(v)
        },
        "estado_ui": dict(estado_ui or {}),
        "tickers_permitidos_vivo": (
            None if tickers_perm_vivo is None else sorted(tickers_perm_vivo)
        ),
        "claves_suprimidas": (
            set(claves_suprimidas)
            if isinstance(claves_suprimidas, (set, list, tuple, dict))
            else None
        ),
        "ntfy_tema": str(ntfy_tema or "").strip(),
        "favoritos_ntfy": list(favoritos_ntfy or []),
        # Para que el motor descargue lo mismo y su Cuadro sea reutilizable aquí
        "firma_eval": firma_eval,
        "extra_tickers": [
            str(t).strip().upper()
            for t in (extra_tickers or [])
            if str(t).strip()
        ],
        # Alertas de precio: el motor no dispara las pausadas ni la que se está editando
        "alertas_pausadas_ids": [str(a) for a in (alertas_pausadas_ids or [])],
        "alerta_editando_id": alerta_editando_id,
    }


def resolver_politica_notificaciones_ui(
    params: dict,
    *,
    motor_vivo: bool,
    tema_ntfy: str,
) -> dict:
    """Determina qué canales maneja la interfaz cuando el motor está activo o detenido."""
    espejo_movil = bool(motor_vivo and params.get("ntfy_movil_senales", True) and tema_ntfy)
    ntfy_activo = bool(params.get("ntfy_activo", True))
    posiciones_al_movil = bool(params.get("ntfy_movil_senales", True)) and not motor_vivo
    solo_conciliar_alertas = bool(motor_vivo and motor_envia_alertas_precio(params, tema_ntfy))
    return {
        "espejo_movil": espejo_movil,
        "notif_espejo_movil": bool(espejo_movil and ntfy_activo and params.get("browser_notif_senales", False)),
        "posiciones_al_movil": posiciones_al_movil,
        "solo_conciliar_alertas": solo_conciliar_alertas,
    }
