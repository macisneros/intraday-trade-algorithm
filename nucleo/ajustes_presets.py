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


def _construir_params_para_marco(cfg: dict, marco: str, valores_vivos: dict | None = None) -> dict:
    """Arma un diccionario plano `params` combinando cfg general + ajustes propios del marco (+ borrador vivo)."""
    params = copy.deepcopy(cfg) if isinstance(cfg, dict) else {}
    params.update(ajustes_notificaciones.valores_generales(params))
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
    if isinstance(valores_vivos, dict):
        for k, v in valores_vivos.items():
            if k in _CLAVES_SECRETAS:
                continue
            params[k] = copy.deepcopy(v)
    if "riesgo_pct" in params and "riesgo_pct_ui" not in params:
        try:
            params["riesgo_pct_ui"] = float(params["riesgo_pct"])
        except (TypeError, ValueError):
            pass
    return params


def guardar_preset_desde_config(
    nombre: str,
    secciones: list[str] | tuple[str, ...],
    marco: str | None = None,
    valores_vivos: dict | None = None,
    actualizar: bool = False,
) -> dict:
    """Guarda o actualiza un Chunckie con los valores actuales (vivos o guardados) de las secciones elegidas."""
    nom = str(nombre or "").strip()
    if not nom:
        raise ValueError("El nombre del Chunckie no puede estar vacío.")
    secs = PresetManager.normalizar_secciones(secciones)
    if not secs:
        raise ValueError("Selecciona al menos una sección válida para guardar.")

    with _LOCK:
        existentes = PresetManager.cargar_presets()
        if not actualizar:
            duplicado = next((k for k in existentes if k.lower() == nom.lower()), None)
            if duplicado is not None:
                raise ValueError(
                    f"El nombre «{duplicado}» ya existe. Elige otro nombre o cárgalo con ✏️ para actualizarlo."
                )
        cfg = config_persistencia.cargar_configuracion()
        marco_ef = marco if marco in MARCOS else str(cfg.get("marco", "5m"))
        params = _construir_params_para_marco(cfg, marco_ef, valores_vivos=valores_vivos)
        if "condiciones_pos" in secs:
            from positions_manager import PositionManager, normalizar_condiciones_cierre

            cond_norm = normalizar_condiciones_cierre(params.get("condiciones_cierre_default"))
            cond_norm["marco_eval"] = ""
            if cond_norm.get("activa"):
                errores_cond = PositionManager.validar_condiciones_cierre(cond_norm)
                if errores_cond:
                    raise ValueError(
                        f"Las reglas activas de cierre en Posiciones tienen un error: {errores_cond[0]}"
                    )
            params["condiciones_cierre_default"] = cond_norm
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

    # Mismo lock que PUT /api/ajustes y demás escrituras de user_config.csv: sin él, un autoguardado
    # simultáneo podría pisar el Chunckie aplicado (o al revés).
    with _LOCK, config_escritura._LOCK:
        catalogo = PresetManager.cargar_presets()
        faltantes = [n for n in lista if n not in catalogo]
        if faltantes:
            raise KeyError(f"Chunckie(s) no encontrado(s): {', '.join(faltantes)}")

        parche, secciones, solapadas = PresetManager.componer_presets(lista, presets=catalogo)
        if not parche or not secciones:
            raise ValueError("No se encontraron cambios válidos en los Chunckies seleccionados.")

        # En Modo Replay omitir notificaciones y alertas de precio (igual que Streamlit).
        try:
            from api.rutas.replay import leer_estado_replay_memoria

            en_rep_p, _, _ = leer_estado_replay_memoria()
        except Exception:
            en_rep_p = False
        if en_rep_p:
            omitir_secs = {"ntfy", "alertas"}
            secs_filtradas = [s for s in secciones if s not in omitir_secs]
            claves_omitir = set()
            for sec_o in omitir_secs:
                meta_o = SECCIONES_PRESET.get(sec_o)
                if isinstance(meta_o, dict):
                    claves_omitir.update(meta_o.get("claves") or ())
            for k_o in list(parche.keys()):
                if k_o in claves_omitir or k_o.startswith("ntfy_") or k_o.startswith("alertas_") or k_o.startswith("browser_"):
                    parche.pop(k_o, None)
            secciones = secs_filtradas
            if not parche or not secciones:
                raise ValueError("En Modo Replay se omiten Notificaciones y Alertas; no quedan secciones aplicables.")

        for k in _CLAVES_SECRETAS:
            parche.pop(k, None)

        if activar_secciones:
            parche = asegurar_secciones_activadas_en_parche(parche, secciones)

        suf_cond = ""
        if "condiciones_pos" in secciones and "condiciones_cierre_default" in parche:
            from positions_manager import normalizar_condiciones_cierre, resumir_condiciones_cierre

            cond_ap = normalizar_condiciones_cierre(parche.get("condiciones_cierre_default"))
            cond_ap["marco_eval"] = ""
            parche["condiciones_cierre_default"] = cond_ap
            if cond_ap.get("activa"):
                suf_cond = f" · ⚡ {resumir_condiciones_cierre(cond_ap)}"
            else:
                suf_cond = " · ⚠️ Plantilla desactivada"

        cfg = config_persistencia.cargar_configuracion()
        _ULTIMO_BACKUP_PRESET = {
            "etiqueta": ", ".join(lista),
            "cfg": copy.deepcopy(cfg),
        }
        marco_vigente = str(cfg.get("marco", "5m"))
        # Si el Chunckie incluye un cambio de marco (`config`), cambiar marco vigente antes de aplicar.
        nuevo_marco_p = parche.get("marco")
        if isinstance(nuevo_marco_p, str) and nuevo_marco_p in MARCOS and nuevo_marco_p != marco_vigente:
            por_m_tmp = config_por_marco.normalizar(cfg.get(config_por_marco.CLAVE_CFG))
            por_n_tmp = config_por_marco.normalizar_ntfy(cfg.get(config_por_marco.CLAVE_NTFY))
            actuales_m = {k: copy.deepcopy(cfg[k]) for k in config_por_marco.CLAVES_POR_MARCO if k in cfg}
            actuales_n = {k: copy.deepcopy(cfg[k]) for k in config_por_marco.CLAVES_NTFY_MARCO if k in cfg}
            if marco_vigente in MARCOS:
                por_m_tmp.setdefault(marco_vigente, copy.deepcopy(actuales_m))
                por_n_tmp.setdefault(marco_vigente, copy.deepcopy(actuales_n))
            por_m_tmp.setdefault(nuevo_marco_p, copy.deepcopy(actuales_m))
            por_n_tmp.setdefault(nuevo_marco_p, copy.deepcopy(actuales_n))
            cfg.update(copy.deepcopy(por_m_tmp[nuevo_marco_p]))
            cfg.update(copy.deepcopy(por_n_tmp[nuevo_marco_p]))
            cfg[config_por_marco.CLAVE_CFG] = por_m_tmp
            cfg[config_por_marco.CLAVE_NTFY] = por_n_tmp
            cfg["marco"] = nuevo_marco_p
            marco_vigente = nuevo_marco_p
            marco_dest = nuevo_marco_p
        else:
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
            elif k == "eventos_macro":
                from nucleo.eventos_macro import conservar_automaticos

                cfg[k] = conservar_automaticos(copy.deepcopy(v), cfg.get(k))
            else:
                cfg[k] = copy.deepcopy(v)

        if stop_parche:
            config_escritura._aplicar_stop_a_config(cfg, marco_dest, stop_parche, marco_vigente=marco_vigente)
        if avz_parche:
            ajustes_avanzados.aplicar_a_config(cfg, marco_dest, avz_parche, marco_vigente=marco_vigente)
        if "ntfy_marcos_vigilados" in comp_parche:
            ajustes_notificaciones.fijar_marcos_vigilados(cfg)
        if ntfy_parche:
            ajustes_notificaciones.aplicar_a_config(cfg, marco_dest, ntfy_parche, marco_vigente=marco_vigente)
        elif "ntfy_marcos_vigilados" in comp_parche:
            ajustes_notificaciones.recomputar_mov_marcos(cfg)

        config_persistencia.guardar_configuracion(cfg)

        foto_act = motor_estado.leer_foto_config()
        if isinstance(foto_act, dict) and isinstance(foto_act.get("params"), dict):
            foto_n = config_escritura.foto_desde_config(cfg, foto_act)
            if "alertas_precio_activas" in comp_parche:
                foto_n["alertas_pausadas_ids"] = []
            motor_estado.guardar_foto_config(foto_n)
            motor_avisado = True
        else:
            motor_avisado = False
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
        "mensaje": f"Aplicados {len(lista)} Chunckie(s) en {marco_dest}: {', '.join(etiquetas)}{suf_cond}.",
    }


def hay_deshacer_disponible() -> dict:
    with _LOCK:
        if not isinstance(_ULTIMO_BACKUP_PRESET, dict):
            return {"disponible": False, "etiqueta": ""}
        return {"disponible": True, "etiqueta": str(_ULTIMO_BACKUP_PRESET.get("etiqueta", ""))}


def deshacer_ultimo_preset() -> dict:
    """Revierte la configuración al estado previo al último Chunckie aplicado."""
    global _ULTIMO_BACKUP_PRESET
    with _LOCK, config_escritura._LOCK:
        if not isinstance(_ULTIMO_BACKUP_PRESET, dict) or not isinstance(_ULTIMO_BACKUP_PRESET.get("cfg"), dict):
            raise ValueError("No hay ningún Chunckie reciente para deshacer.")
        etiqueta = str(_ULTIMO_BACKUP_PRESET.get("etiqueta", ""))
        cfg_prev = copy.deepcopy(_ULTIMO_BACKUP_PRESET["cfg"])
        actual = config_persistencia.cargar_configuracion()
        if actual.get("ntfy_tema"):
            cfg_prev["ntfy_tema"] = actual["ntfy_tema"]
        # Pudo cerrarse una operación desde entonces: el capital es el de ahora.
        if actual.get("capital"):
            cfg_prev["capital"] = actual["capital"]
        config_persistencia.guardar_configuracion(cfg_prev)
        foto = motor_estado.leer_foto_config()
        motor_avisado = False
        if isinstance(foto, dict) and isinstance(foto.get("params"), dict):
            motor_estado.guardar_foto_config(config_escritura.foto_desde_config(cfg_prev, foto))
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
