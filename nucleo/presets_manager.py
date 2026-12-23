"""Gestión de presets parciales componibles («Chunckies») persistidos en JSON.

Este módulo NO importa streamlit.
"""
from __future__ import annotations

import copy
from datetime import datetime
import json
import os
from pathlib import Path
import config
from escritura_atomica import escribir_texto_atomico
from nucleo import alcances_avisos
from nucleo.esquema_tablas import (
    CLAVE_CFG_A_TABLA_KEY,
    TABLAS_CON_MENU,
    leer_estado_menu_tabla_desde_dict,
    normalizar_estado_menu_tabla,
)
from positions_manager import normalizar_condiciones_cierre


# Registro canónico de secciones capturables como presets parciales componibles.
# Cada sección declara exactamente las llaves de configuración que modifica.
SECCIONES_PRESET: dict[str, dict] = {
    "config": {
        "etiqueta": "⚙️ Configuración (Marco, Velas, Horario, Periodo)",
        "claves": (
            "marco",
            "auto_refresh",
            "solo_velas_cerradas",
            "sync_buffer_seg",
            "horario_extendido",
            "periodo",
        ),
    },
    "radar": {
        "etiqueta": "📡 Activos en Radar y Favoritos",
        "claves": (
            "tickers",
            "favoritos_ejecucion",
        ),
    },
    "vistas": {
        "etiqueta": "👁️ Vistas (Columnas y Tablas)",
        "claves": ("vistas",),
    },
    "riesgo": {
        "etiqueta": "💼 Gestión de Riesgo y Stop Loss",
        "claves": (
            # Sin el capital: es el saldo de tu cuenta y lo mueven los cierres (nucleo/capital_cuenta.py).
            "gestion_riesgo_activa",
            "riesgo_pct",
            "ratio_rr",
            "exposicion_max_pct",
            "permitir_fraccionadas",
            "metodo_sl",
            "mult_atr_sl",
            "piso_sl_pct",
            "piso_sl_valor",
            "tipo_piso_sl",
            "sl_pct_fijo",
            "lookback_estructura_sl",
            "mult_rango_sl",
            "delta_sl_pct",
            "delta_sl_valor",
            "tipo_delta_sl",
            "limite_perdida_diaria_activo",
            "limite_perdida_diaria_tipo",
            "limite_perdida_diaria_valor",
            "limite_perdidas_seguidas",
            "limite_operaciones_dia",
            "pausa_perdidas_seguidas",
            "pausa_minutos",
            "escalonar_con_probabilidad",
            "pct_riesgo_correlacionado",
            "limite_perdida_incluir_flotante",
        ),
    },
    "macro": {
        "etiqueta": "🌐 Contexto Macro y Eventos",
        "claves": (
            "contexto_macro_activo",
            "escena_macro",
            "modo_macro",
            "sesgo_macro",
            "pausa_inmediata_noticia",
            "alcance_pausa_noticia",
            "tickers_pausa_noticia",
            "bloquear_evento_macro",
            "ventana_macro_min",
            "mult_evento_macro",
            "eventos_macro",
        ),
    },
    "filtros_hm": {
        "etiqueta": "🗺️ Filtros de Mapas de Calor",
        "claves": (
            "filtro_filas_modo",
            "filtro_filas_especificos",
            "filtro_filas_sectores",
            "hm_filtro_estados_activo",
            "hm_chk_long_alcista",
            "hm_chk_neutral",
            "hm_chk_short_bajista",
            "hm_subconjuntos_estados",
            "hm_orden_metricas",
        ),
    },
    "umbral": {
        "etiqueta": "🎯 Umbral de Confluencia",
        "claves": (
            "usar_umbral_personalizado",
            "umbral_confluencia_habilitado",
            "umbral_veredicto",
        ),
    },
    "combustible": {
        "etiqueta": "⛽ Combustible y Ruptura (RVOL / ORB)",
        "claves": (
            "filtros_combustible_activos",
            "rvol_min_senal",
            "rvol_min_ruptura",
            "rango_orb_min_pct",
        ),
    },
    "chasing_chop": {
        "etiqueta": "🛡️ Mercado lateral y anti-chasing",
        "claves": (
            "chasing_chop_activo",
            "filtro_anti_chasing",
            "max_ext_vwap_atr",
            "filtro_regimen_chop",
            "etiqueta_neutral_lateral",
        ),
    },
    "moduladores": {
        "etiqueta": "🎛️ Moduladores de Confluencia (y Sesgo)",
        "claves": (
            "moduladores_confluencia_activos",
            "mod_confluencia_regimen",
            "mod_confluencia_setup",
            "mod_confluencia_rvol",
            "mod_confluencia_ext_espacio",
            "mult_estructura_activo",
        ),
    },
    "vela_espacio": {
        "etiqueta": "🕯️ Espacio a niveles clave y calidad de vela",
        "claves": (
            "espacio_niveles_activo",
            "filtro_calidad_vela",
            "filtro_espacio_niveles",
            "espacio_min_tp_pct",
            "espacio_min_atr",
            "espacio_solo_con_veredicto",
            "espacio_incluir_orb",
        ),
    },
    "mtf": {
        "etiqueta": "🔀 Alineación Multi-Timeframe (MTF)",
        "claves": (
            "exigir_alineacion_mtf",
            "mtf_modo_seleccion",
            "marcos_consenso_mtf",
            "consenso_mtf_estricto",
        ),
    },
    "ponderacion": {
        "etiqueta": "⚖️ Ponderación de Confluencia",
        "claves": (
            "ponderacion_personalizada_activa",
            "peso_estrategias",
            "peso_indicadores",
            "peso_flujo",
        ),
    },
    "busqueda_1d": {
        "etiqueta": "📅 Búsqueda direccional en 1D",
        "claves": (
            "busqueda_direccional_1d",
            "modo_busqueda_1d",
        ),
    },
    "desaceleracion": {
        "etiqueta": "🚦 Agotamiento de Tendencia (Salidas)",
        "claves": (
            "deteccion_agotamiento_activa",
            "deteccion_desaceleracion_activa",
            "deteccion_divergencia_activa",
            "sensibilidad_desaceleracion",
            "desac_al_bajar_umbral",
            "desac_umbral_bajar",
            "absorcion_impulso_activa",
            "absorcion_en_ventas",
            "pausa_sana_impulso_activa",
            "desac_salida_personalizada_activa",
            "desac_salida_por_confluencia",
            "desac_umbral_confluencia_salida",
            "desac_salida_por_impulso",
            "desac_umbral_impulso_salida",
        ),
    },
    "confirmacion": {
        "etiqueta": "🧷 Confirmación de señales (anti-parpadeo)",
        "claves": (
            "confirmacion_senales_activa",
            "confirmacion_entrada_activa",
            "confirmacion_entrada_velas",
            "confirmacion_quiebre_activa",
            "confirmacion_quiebre_velas",
            "histeresis_activa",
            "histeresis_umbral_mantener",
        ),
    },
    "ntfy": {
        "etiqueta": "🔔 Notificaciones (ntfy y navegador)",
        "claves": (
            "ntfy_activo",
            "ntfy_alertar_senales",
            "ntfy_alertar_resumen",
            "ntfy_alertar_desaceleracion",
            "ntfy_alertar_posiciones",
            "ntfy_aviso_divergencia",
            "ntfy_movil_senales",
            "browser_notif_senales",
            "browser_sonido_senales",
            "ntfy_tema",
            "ntfy_alcance",
            "ntfy_solo_favoritos",
            "ntfy_tipo_senal",
            "ntfy_tickers_especificos",
            "ntfy_reglas_tickers",
            "ntfy_sectores",
            *alcances_avisos.CLAVES_CFG,
            "ntfy_mov_activo",
            "ntfy_mov_direccion",
            "ntfy_mov_marcos",
            "ntfy_mov_pct",
            "ntfy_mov_alcance",
            "ntfy_mov_tickers",
            "ntfy_mov_sectores",
        ),
    },
    "alertas": {
        "etiqueta": "🎯 Alertas (Precio, móvil y navegador)",
        "claves": (
            "ntfy_alertas_precio",
            "ntfy_movil_alertas",
            "browser_notif_alertas",
            "browser_sonido_alertas",
            "alertas_precio_activas",
        ),
    },
    "condiciones_pos": {
        "etiqueta": "⚡ Plantilla de Cierre por Motor (Posiciones)",
        "claves": ("condiciones_cierre_default",),
    },
    "premarket": {
        "etiqueta": "🌅 Escáner Pre-Market de Gappers",
        "claves": (
            "premarket_universo_modo",
            "premarket_tickers_extra",
            "premarket_filtro_dir",
            "premarket_filtro_gap_min",
            "premarket_filtro_vol_min",
            "premarket_solo_recomendados",
        ),
    },
    **{
        meta["sec_id"]: {
            "etiqueta": meta["etiqueta_chunckie"],
            "claves": (meta["clave_cfg"],),
        }
        for meta in TABLAS_CON_MENU.values()
    },
}

ORDEN_SECCIONES_PRESET: tuple[str, ...] = tuple(SECCIONES_PRESET.keys())

# Secciones que poseen un checkbox habilitador en la UI:
# - No se pueden guardar en un Chunckie mientras estén desactivadas.
# - Al aplicar/cargar un Chunckie con alguna de estas secciones desactivadas,
#   se pregunta al usuario si desea activar el menú y aplicar los cambios.
SECCIONES_CHECKBOX_HABILITAR: dict[str, dict] = {
    "riesgo": {
        "claves_params": ("gestion_riesgo_activa",),
        "claves_ss": ("chk_gestion_riesgo_activa",),
        "activar_parche": {"gestion_riesgo_activa": True},
        "nombre_check": "Activar gestión de riesgo",
    },
    "macro": {
        "claves_params": ("contexto_macro_activo",),
        "claves_ss": ("chk_contexto_macro_activo",),
        "activar_parche": {"contexto_macro_activo": True},
        "nombre_check": "Activar contexto macro",
    },
    "umbral": {
        "claves_params": ("usar_umbral_personalizado",),
        "claves_ss": ("chk_umbral_confluencia",),
        "activar_parche": {
            "usar_umbral_personalizado": True,
            "umbral_confluencia_habilitado": True,
        },
        "nombre_check": "Personalizar umbral de confluencia",
    },
    "combustible": {
        "claves_params": ("filtros_combustible_activos",),
        "claves_ss": ("chk_filtros_combustible",),
        "activar_parche": {"filtros_combustible_activos": True},
        "nombre_check": "Activar filtros de combustible y ruptura",
    },
    "chasing_chop": {
        "claves_params": ("chasing_chop_activo",),
        "claves_ss": ("chk_chasing_chop_activo",),
        "activar_parche": {"chasing_chop_activo": True},
        "nombre_check": "Activar mercado lateral y anti-chasing",
    },
    "moduladores": {
        "claves_params": ("moduladores_confluencia_activos",),
        "claves_ss": ("chk_moduladores_confluencia_activos",),
        "activar_parche": {"moduladores_confluencia_activos": True},
        "nombre_check": "Activar moduladores de Confluencia",
    },
    "vela_espacio": {
        "claves_params": ("espacio_niveles_activo",),
        "claves_ss": ("chk_espacio_niveles_activo",),
        "activar_parche": {"espacio_niveles_activo": True},
        "nombre_check": "Activar espacio a niveles clave y calidad de vela",
    },
    "mtf": {
        "claves_params": ("exigir_alineacion_mtf",),
        "claves_ss": ("chk_exigir_mtf",),
        "activar_parche": {"exigir_alineacion_mtf": True},
        "nombre_check": "Exigir alineación MTF en señales",
    },
    "ponderacion": {
        "claves_params": ("ponderacion_personalizada_activa",),
        "claves_ss": ("chk_ponderacion_score",),
        "activar_parche": {"ponderacion_personalizada_activa": True},
        "nombre_check": "Activar ponderación personalizada",
    },
    "busqueda_1d": {
        "claves_params": ("busqueda_direccional_1d",),
        "claves_ss": ("busqueda_direccional_1d_cb",),
        "activar_parche": {"busqueda_direccional_1d": True},
        "nombre_check": "Búsqueda direccional en 1D",
    },
    "desaceleracion": {
        "claves_params": ("deteccion_agotamiento_activa",),
        "claves_ss": ("mem_deteccion_agotamiento_activa",),
        "activar_parche": {"deteccion_agotamiento_activa": True},
        "nombre_check": "Activar detección de agotamiento",
    },
    "confirmacion": {
        "claves_params": ("confirmacion_senales_activa",),
        "claves_ss": ("chk_confirmacion_senales_activa",),
        "activar_parche": {"confirmacion_senales_activa": True},
        "nombre_check": "Activar confirmación de señales",
    },
    "ntfy": {
        "claves_params": ("ntfy_activo",),
        "claves_ss": ("ntfy_activo",),
        "activar_parche": {"ntfy_activo": True},
        "nombre_check": "Activar notificaciones",
    },
    "alertas": {
        "claves_params": ("ntfy_alertas_precio",),
        "claves_ss": ("ntfy_alertas_precio",),
        "activar_parche": {"ntfy_alertas_precio": True},
        "nombre_check": "Activar alertas",
    },
    "condiciones_pos": {
        "claves_params": ("condiciones_cierre_default",),
        "claves_ss": ("condiciones_cierre_default",),
        "activar_parche": None,
        "nombre_check": "Activar cierre por condiciones del motor Warren",
    },
}


def seccion_esta_activada(
    sec_id: str,
    params: dict | None = None,
    session_state=None,
) -> bool:
    """
    Indica si una sección con checkbox habilitador está actualmente activada en la UI.
    Para secciones sin checkbox habilitador devuelve siempre True.
    """
    info = SECCIONES_CHECKBOX_HABILITAR.get(str(sec_id))
    if not isinstance(info, dict):
        return True
    p = params if isinstance(params, dict) else {}
    ss = session_state if session_state is not None else {}
    cfg_ini = ss.get("cfg_inicial") if hasattr(ss, "get") else {}
    if not isinstance(cfg_ini, dict):
        cfg_ini = {}

    if sec_id == "condiciones_pos":
        raw_cond = (
            p.get("condiciones_cierre_default")
            if "condiciones_cierre_default" in p
            else (
                ss.get("condiciones_cierre_default")
                if hasattr(ss, "get") and "condiciones_cierre_default" in ss
                else cfg_ini.get("condiciones_cierre_default")
            )
        )
        return bool(normalizar_condiciones_cierre(raw_cond).get("activa", False))

    claves_ss = info.get("claves_ss") or ()
    claves_p = info.get("claves_params") or ()
    valores: list[bool] = []
    for idx, k_p in enumerate(claves_p):
        k_ss = claves_ss[idx] if idx < len(claves_ss) else None
        if k_ss and hasattr(ss, "__contains__") and k_ss in ss:
            valores.append(bool(ss.get(k_ss, False)))
        elif k_p in p:
            valores.append(bool(p.get(k_p, False)))
        elif k_p in cfg_ini:
            valores.append(bool(cfg_ini.get(k_p, False)))
        else:
            valores.append(False)
    return any(valores)


def detectar_secciones_inactivas_en_ui(
    secciones: list[str] | tuple[str, ...],
    params: dict | None = None,
    session_state=None,
) -> list[str]:
    """Devuelve las secciones (en orden canónico) cuyo checkbox habilitador está desactivado."""
    secs = PresetManager.normalizar_secciones(secciones)
    return [
        sec
        for sec in secs
        if not seccion_esta_activada(sec, params=params, session_state=session_state)
    ]


def asegurar_secciones_activadas_en_parche(
    parche: dict,
    secciones: list[str] | tuple[str, ...],
) -> dict:
    """
    Garantiza que las secciones confirmadas para activarse tengan al menos su checkbox
    habilitador en True dentro del parche (preservando sub-opciones ya activas del Chunckie).
    """
    out = copy.deepcopy(parche) if isinstance(parche, dict) else {}
    for sec in PresetManager.normalizar_secciones(secciones):
        info = SECCIONES_CHECKBOX_HABILITAR.get(sec)
        if not isinstance(info, dict):
            continue
        if sec == "condiciones_pos":
            cond = normalizar_condiciones_cierre(out.get("condiciones_cierre_default"))
            cond["activa"] = True
            out["condiciones_cierre_default"] = cond
            continue
        claves_p = info.get("claves_params") or ()
        if not any(bool(out.get(k, False)) for k in claves_p):
            for k_act, v_act in (info.get("activar_parche") or {}).items():
                out[k_act] = v_act
    return out


class PresetManager:
    """Gestiona presets parciales componibles (capas) persistidos en JSON."""

    @classmethod
    def ruta_archivo(cls) -> str:
        env_ruta = os.environ.get("TRADING_PRESETS_JSON", "").strip()
        if env_ruta:
            return str(Path(env_ruta).resolve())

        ruta_cfg = getattr(config, "ARCHIVO_PRESETS_JSON", "")
        base_dir = Path(__file__).resolve().parent.parent
        if ruta_cfg:
            p_cfg = Path(ruta_cfg)
            if p_cfg.is_absolute():
                return str(p_cfg.resolve())
            return str((base_dir / p_cfg).resolve())
        return str((base_dir / "user_presets.json").resolve())

    @classmethod
    def normalizar_secciones(cls, secciones: list[str] | tuple[str, ...] | None) -> list[str]:
        if not secciones:
            return []
        presentes = {str(s).strip() for s in secciones if str(s).strip()}
        return [sec for sec in ORDEN_SECCIONES_PRESET if sec in presentes]

    @classmethod
    def etiqueta_seccion(cls, sec_id: str) -> str:
        info = SECCIONES_PRESET.get(str(sec_id))
        return str(info["etiqueta"]) if isinstance(info, dict) else str(sec_id)

    @classmethod
    def extraer_datos_secciones(
        cls,
        params: dict,
        secciones: list[str] | tuple[str, ...],
        session_state: dict | None = None,
    ) -> dict:
        """Extrae únicamente las llaves de configuración pertenecientes a las secciones elegidas."""
        ss = session_state if session_state is not None else {}
        secs = cls.normalizar_secciones(secciones)
        datos: dict = {}

        for sec in secs:
            for clave in SECCIONES_PRESET[sec]["claves"]:
                if clave == "riesgo_pct":
                    if "riesgo_pct_ui" in params:
                        val = float(params["riesgo_pct_ui"])
                    elif "slider_riesgo_pct" in ss:
                        val = float(ss["slider_riesgo_pct"])
                    else:
                        raw = float(params.get("riesgo_pct", 0.5))
                        val = raw * 100.0 if raw < 0.1 else raw
                    datos[clave] = round(val, 2)
                elif clave == "umbral_veredicto":
                    val = params.get(
                        "umbral_slider_guardado",
                        params.get("umbral_veredicto", float(config.UMBRAL_VEREDICTO)),
                    )
                    datos[clave] = float(val)
                elif clave in (
                    "filtro_anti_chasing",
                    "filtro_regimen_chop",
                    "filtro_calidad_vela",
                    "filtro_espacio_niveles",
                    "espacio_solo_con_veredicto",
                    "espacio_incluir_orb",
                    "mod_confluencia_regimen",
                    "mod_confluencia_setup",
                    "mod_confluencia_rvol",
                    "mod_confluencia_ext_espacio",
                ):
                    datos[clave] = bool(
                        params.get(f"{clave}_guardado", params.get(clave, True))
                    )
                elif clave in ("deteccion_desaceleracion_activa", "deteccion_divergencia_activa"):
                    # La casilla tal como la dejó el usuario (sin aplicar la maestra de la sección).
                    datos[clave] = bool(
                        params.get(f"{clave}_guardado", params.get(clave, True))
                    )
                elif clave in (
                    "etiqueta_neutral_lateral",
                    "confirmacion_entrada_activa",
                    "confirmacion_quiebre_activa",
                    "histeresis_activa",
                ):
                    datos[clave] = bool(
                        params.get(f"{clave}_guardado", params.get(clave, False))
                    )
                elif clave == "vistas":
                    vistas_base = (
                        dict(params["vistas"])
                        if isinstance(params.get("vistas"), dict)
                        else {}
                    )
                    if not params.get("gestion_riesgo_activa", True) and "mem_vista_col_gestion_riesgo" in ss:
                        vistas_base["gestion_riesgo"] = bool(ss["mem_vista_col_gestion_riesgo"])
                    if not params.get("contexto_macro_activo", True) and "mem_vista_col_contexto" in ss:
                        vistas_base["contexto"] = bool(ss["mem_vista_col_contexto"])
                    datos[clave] = copy.deepcopy(vistas_base)
                elif clave == "alertas_precio_activas":
                    raw_al = ss.get(
                        "alertas_precio_activas",
                        params.get("alertas_precio_activas", []),
                    )
                    datos[clave] = (
                        copy.deepcopy(list(raw_al)) if isinstance(raw_al, list) else []
                    )
                elif clave in CLAVE_CFG_A_TABLA_KEY:
                    tkey = CLAVE_CFG_A_TABLA_KEY[clave]
                    datos[clave] = leer_estado_menu_tabla_desde_dict(
                        tkey,
                        session_state=ss,
                        fallback=params.get(clave),
                    )
                elif clave in params:
                    datos[clave] = copy.deepcopy(params[clave])

            if sec == "moduladores":
                activo_mod = bool(datos.get("moduladores_confluencia_activos", True))
                datos["mult_estructura_activo"] = bool(
                    activo_mod
                    and (
                        datos.get("mod_confluencia_regimen", True)
                        or datos.get("mod_confluencia_setup", True)
                    )
                )

        return datos

    @classmethod
    def cargar_presets(cls) -> dict[str, dict]:
        ruta = Path(cls.ruta_archivo())
        if not ruta.exists():
            return {}
        try:
            with ruta.open("r", encoding="utf-8") as fh:
                raw = json.load(fh)
        except Exception:
            return {}

        items = raw.get("presets", raw) if isinstance(raw, dict) else {}
        if not isinstance(items, dict):
            return {}

        limpio: dict[str, dict] = {}
        for nombre, obj in items.items():
            nom = str(nombre or "").strip()
            if not nom or not isinstance(obj, dict):
                continue
            secs = cls.normalizar_secciones(obj.get("secciones"))
            datos = obj.get("datos")
            if not secs or not isinstance(datos, dict):
                continue
            limpio[nom] = {
                "secciones": secs,
                "datos": copy.deepcopy(datos),
                "actualizado_en": str(obj.get("actualizado_en", "")).strip(),
            }
        return limpio

    @classmethod
    def _escribir_presets(cls, presets: dict[str, dict]) -> str:
        ruta = Path(cls.ruta_archivo())
        ruta.parent.mkdir(parents=True, exist_ok=True)
        payload = {"version": 1, "presets": presets}
        escribir_texto_atomico(str(ruta), json.dumps(payload, ensure_ascii=False, indent=2))
        return str(ruta)

    @classmethod
    def guardar_preset(
        cls,
        nombre: str,
        secciones: list[str] | tuple[str, ...],
        datos: dict,
    ) -> dict[str, dict]:
        nom = str(nombre or "").strip()
        secs = cls.normalizar_secciones(secciones)
        if not nom:
            raise ValueError("El nombre del Chunckie no puede estar vacío.")
        if not secs:
            raise ValueError("Selecciona al menos una sección para guardar en el Chunckie.")

        claves_permitidas = {
            c for sec in secs for c in SECCIONES_PRESET[sec]["claves"]
        }
        datos_filtrados = {
            k: copy.deepcopy(v) for k, v in (datos or {}).items() if k in claves_permitidas
        }

        presets = cls.cargar_presets()
        presets[nom] = {
            "secciones": secs,
            "datos": datos_filtrados,
            "actualizado_en": datetime.now().strftime("%Y-%m-%d %H:%M"),
        }
        cls._escribir_presets(presets)
        return presets

    @classmethod
    def eliminar_preset(cls, nombre: str) -> dict[str, dict]:
        nom = str(nombre or "").strip()
        presets = cls.cargar_presets()
        if nom in presets:
            del presets[nom]
            cls._escribir_presets(presets)
        return presets

    @classmethod
    def componer_presets(
        cls,
        nombres: list[str] | tuple[str, ...],
        presets: dict[str, dict] | None = None,
    ) -> tuple[dict, list[str], list[str]]:
        """
        Compone uno o varios presets parciales en orden.
        Retorna: (parche_datos, secciones_afectadas, secciones_solapadas).
        Cuando dos presets modifican la misma sección, prevalece el último en el orden elegido.
        """
        catalogo = presets if presets is not None else cls.cargar_presets()
        parche: dict = {}
        secciones_vistas: list[str] = []
        solapadas: list[str] = []

        for nombre in nombres or []:
            nom = str(nombre or "").strip()
            item = catalogo.get(nom)
            if not isinstance(item, dict):
                continue
            secs = cls.normalizar_secciones(item.get("secciones"))
            datos = item.get("datos")
            if not secs or not isinstance(datos, dict):
                continue
            for sec in secs:
                if sec in secciones_vistas:
                    if sec not in solapadas:
                        solapadas.append(sec)
                else:
                    secciones_vistas.append(sec)
            claves_sec = {c for sec in secs for c in SECCIONES_PRESET[sec]["claves"]}
            for k, v in datos.items():
                if k in claves_sec:
                    parche[k] = copy.deepcopy(v)

        secciones_ord = cls.normalizar_secciones(secciones_vistas)
        solapadas_ord = cls.normalizar_secciones(solapadas)
        return parche, secciones_ord, solapadas_ord
