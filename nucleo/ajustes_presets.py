"""Lectura y escritura de presets parciales («Chunckies») desde la API, sin Streamlit.

Mantiene paridad con `ui/sidebar_presets.py` y `nucleo/presets_manager.py`:
- Extrae secciones desde `user_config.csv` (incluyendo los ajustes propios del marco elegido).
- Nunca lee ni sobrescribe secretos como `ntfy_tema`.
- Al aplicar uno o varios Chunckies, guarda en `user_config.csv`, sincroniza los mapas por marco,
  actualiza la foto del motor (para reevaluación inmediata) y marca cambio externo para Streamlit.

Este módulo NO importa streamlit ni ui/.
"""
from __future__ import annotations

import copy
import threading

from nucleo import (
    ajustes_avanzados,
    ajustes_notificaciones,
    config_escritura,
    config_persistencia,
    config_por_marco,
    motor_estado,
)
from nucleo.presets_manager import (
    SECCIONES_PRESET,
    PresetManager,
    asegurar_secciones_activadas_en_parche,
)

MARCOS = config_escritura.MARCOS
_LOCK = threading.Lock()
_CLAVES_SECRETAS = frozenset({"ntfy_tema"})
_ULTIMO_BACKUP_PRESET: dict | None = None


def _construir_params_para_marco(cfg: dict, marco: str) -> dict:
    """Arma un diccionario plano `params` combinando cfg general + ajustes propios del marco."""
    params = copy.deepcopy(cfg) if isinstance(cfg, dict) else {}
    if marco in MARCOS:
        por_m = config_por_marco.normalizar(cfg.get("config_por_marco"))
        bloque_m = por_m.get(marco) if isinstance(por_m.get(marco), dict) else {}
        for k in config_por_marco.CLAVES_STOP:
            if k in bloque_m:
                params[k] = copy.deepcopy(bloque_m[k])
        avz_m = ajustes_avanzados.valores_de_marco(cfg, marco)
        params.update(avz_m)
        ntfy_m = ajustes_notificaciones.valores_de_marco(cfg, marco)
        params.update(ntfy_m)
    return params


def guardar_preset_desde_config(
    nombre: str,
    secciones: list[str] | tuple[str, ...],
    marco: str | None = None,
) -> dict:
    """Guarda o actualiza un Chunckie con los valores actuales guardados de las secciones elegidas."""
    nom = str(nombre or "").strip()
    if not nom:
        raise ValueError("El nombre del Chunckie no puede estar vacío.")
    secs = PresetManager.normalizar_secciones(secciones)
    if not secs:
        raise ValueError("Selecciona al menos una sección válida para guardar.")

    with _LOCK:
        cfg = config_persistencia.cargar_configuracion()
        marco_ef = marco if marco in MARCOS else str(cfg.get("marco", "5m"))
        params = _construir_params_para_marco(cfg, marco_ef)
        datos = PresetManager.extraer_datos_secciones(params=params, secciones=secs)
        for k in _CLAVES_SECRETAS:
            datos.pop(k, None)
        catalogo = PresetManager.guardar_preset(nom, secs, datos)

    return {
        "nombre": nom,
        "secciones": secs,
        "total": len(catalogo),
        "actualizado_en": str((catalogo.get(nom) or {}).get("actualizado_en", "")),
    }


def aplicar_presets_a_config(
    nombres: list[str] | tuple[str, ...],
    marco: str | None = None,
    activar_secciones: bool = True,
) -> dict:
    """Compone y aplica uno o varios Chunckies a `user_config.csv` y notifica al motor."""
    global _ULTIMO_BACKUP_PRESET
    lista = [str(n).strip() for n in (nombres or ()) if str(n).strip()]
    if not lista:
        raise ValueError("Elige al menos un Chunckie para aplicar.")

    with _LOCK:
        catalogo = PresetManager.cargar_presets()
        faltantes = [n for n in lista if n not in catalogo]
        if faltantes:
            raise KeyError(f"Chunckie(s) no encontrado(s): {', '.join(faltantes)}")

        parche, secciones, solapadas = PresetManager.componer_presets(lista, presets=catalogo)
        if not parche or not secciones:
            raise ValueError("No se encontraron cambios válidos en los Chunckies seleccionados.")

        for k in _CLAVES_SECRETAS:
            parche.pop(k, None)

        if activar_secciones:
            parche = asegurar_secciones_activadas_en_parche(parche, secciones)

        cfg = config_persistencia.cargar_configuracion()
        _ULTIMO_BACKUP_PRESET = {
            "etiqueta": ", ".join(lista),
            "cfg": copy.deepcopy(cfg),
        }
        marco_vigente = str(cfg.get("marco", "5m"))
        marco_dest = marco if marco in MARCOS else marco_vigente

        claves_stop = set(config_por_marco.CLAVES_STOP)
        claves_avz = set(ajustes_avanzados.CAMPOS.keys())
        claves_ntfy_m = set(ajustes_notificaciones.CLAVES_MARCO)

        stop_parche: dict = {}
        avz_parche: dict = {}
        ntfy_parche: dict = {}
        comp_parche: dict = {}

        for k, v in parche.items():
            if k in _CLAVES_SECRETAS:
                continue
            if k in claves_stop:
                stop_parche[k] = copy.deepcopy(v)
            elif k in claves_avz:
                avz_parche[k] = copy.deepcopy(v)
            elif k in claves_ntfy_m:
                ntfy_parche[k] = copy.deepcopy(v)
            else:
                comp_parche[k] = copy.deepcopy(v)

        # Aplica a user_config.csv
        for k, v in comp_parche.items():
            if k == "vistas" and isinstance(v, dict):
                base_v = cfg.get("vistas") if isinstance(cfg.get("vistas"), dict) else {}
                cfg["vistas"] = {**base_v, **v}
            elif k == "ntfy_mov_pct" and isinstance(v, dict):
                base_p = cfg.get("ntfy_mov_pct") if isinstance(cfg.get("ntfy_mov_pct"), dict) else {}
                cfg["ntfy_mov_pct"] = {**base_p, **v}
            else:
                cfg[k] = copy.deepcopy(v)

        if stop_parche:
            config_escritura._aplicar_stop_a_config(cfg, marco_dest, stop_parche, marco_vigente=marco_vigente)
        if avz_parche:
            ajustes_avanzados.aplicar_a_config(cfg, marco_dest, avz_parche, marco_vigente=marco_vigente)
        if ntfy_parche:
            ajustes_notificaciones.aplicar_a_config(cfg, marco_dest, ntfy_parche, marco_vigente=marco_vigente)
        elif "ntfy_marcos_vigilados" in comp_parche:
            ajustes_notificaciones.recomputar_mov_marcos(cfg)

        config_persistencia.guardar_configuracion(cfg)

        motor_avisado = config_escritura._actualizar_foto_motor(
            comp_parche,
            marco_dest if stop_parche else None,
            stop_parche,
            avz_parche,
            marco_dest if avz_parche else None,
            ntfy_parche,
            marco_dest if ntfy_parche else None,
        )
        motor_estado.marcar_config_externa("api")

    etiquetas = [PresetManager.etiqueta_seccion(s) for s in secciones]
    return {
        "ok": True,
        "aplicados": lista,
        "marco": marco_dest,
        "secciones": secciones,
        "secciones_solapadas": solapadas,
        "claves": sorted(parche.keys()),
        "motor_avisado": motor_avisado,
        "puede_deshacer": True,
        "mensaje": f"Aplicados {len(lista)} Chunckie(s) en {marco_dest}: {', '.join(etiquetas)}.",
    }


def hay_deshacer_disponible() -> dict:
    with _LOCK:
        if not isinstance(_ULTIMO_BACKUP_PRESET, dict):
            return {"disponible": False, "etiqueta": ""}
        return {"disponible": True, "etiqueta": str(_ULTIMO_BACKUP_PRESET.get("etiqueta", ""))}


def deshacer_ultimo_preset() -> dict:
    """Revierte la configuración al estado previo al último Chunckie aplicado."""
    global _ULTIMO_BACKUP_PRESET
    with _LOCK:
        if not isinstance(_ULTIMO_BACKUP_PRESET, dict) or not isinstance(_ULTIMO_BACKUP_PRESET.get("cfg"), dict):
            raise ValueError("No hay ningún Chunckie reciente para deshacer.")
        etiqueta = str(_ULTIMO_BACKUP_PRESET.get("etiqueta", ""))
        cfg_prev = copy.deepcopy(_ULTIMO_BACKUP_PRESET["cfg"])
        actual = config_persistencia.cargar_configuracion()
        if actual.get("ntfy_tema"):
            cfg_prev["ntfy_tema"] = actual["ntfy_tema"]
        config_persistencia.guardar_configuracion(cfg_prev)
        foto = motor_estado.leer_foto_config()
        motor_avisado = False
        if isinstance(foto, dict) and isinstance(foto.get("params"), dict):
            foto_n = dict(foto)
            antes = copy.deepcopy(foto["params"])
            params_n = copy.deepcopy(cfg_prev)
            if "riesgo_pct" in params_n:
                r_ui = float(params_n["riesgo_pct"])
                params_n["riesgo_pct_ui"] = r_ui
                params_n["riesgo_pct"] = r_ui / 100.0
            foto_n["params"] = params_n
            foto_n["firma_eval"] = config_escritura._firma_eval_nueva(antes, params_n, foto.get("firma_eval"))
            motor_estado.guardar_foto_config(foto_n)
            motor_avisado = True
        motor_estado.marcar_config_externa("api")
        _ULTIMO_BACKUP_PRESET = None
    return {
        "ok": True,
        "motor_avisado": motor_avisado,
        "mensaje": f"↩️ Se revirtió la aplicación de {etiqueta or 'el último Chunckie'}.",
    }


def eliminar_preset_por_nombre(nombre: str) -> dict:
    """Elimina un Chunckie guardado por nombre exacto."""
    nom = str(nombre or "").strip()
    if not nom:
        raise ValueError("El nombre del Chunckie no puede estar vacío.")
    with _LOCK:
        catalogo = PresetManager.cargar_presets()
        if nom not in catalogo:
            raise KeyError(f"No existe el Chunckie «{nom}».")
        restantes = PresetManager.eliminar_preset(nom)
    return {"ok": True, "nombre": nom, "total": len(restantes)}


def etiquetas_secciones_disponibles() -> dict[str, str]:
    return {sec_id: str(meta.get("etiqueta", sec_id)) for sec_id, meta in SECCIONES_PRESET.items()}
