from __future__ import annotations

import copy
from datetime import datetime
import json
import os
import config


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
            "gestion_riesgo_activa",
            "capital",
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
            "hm_filtro_estados_activo",
            "hm_chk_long_alcista",
            "hm_chk_neutral",
            "hm_chk_short_bajista",
            "hm_subconjuntos_estados",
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
        "etiqueta": "🛡️ Anti-Chasing y Mercado Lateral",
        "claves": (
            "filtro_anti_chasing",
            "max_ext_vwap_atr",
            "filtro_regimen_chop",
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
        "etiqueta": "🕯️ Calidad de Vela y Espacio a Niveles",
        "claves": (
            "filtro_calidad_vela",
            "filtro_espacio_niveles",
            "espacio_min_tp_pct",
            "espacio_min_atr",
            "espacio_solo_con_veredicto",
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
        "etiqueta": "🚦 Desaceleración de Tendencia (Salidas)",
        "claves": (
            "deteccion_desaceleracion_activa",
            "sensibilidad_desaceleracion",
            "desac_salida_personalizada_activa",
            "desac_salida_por_confluencia",
            "desac_umbral_confluencia_salida",
            "desac_salida_por_impulso",
            "desac_umbral_impulso_salida",
        ),
    },
    "ntfy": {
        "etiqueta": "🔔 Notificaciones (ntfy)",
        "claves": (
            "ntfy_activo",
            "ntfy_alertar_desaceleracion",
            "ntfy_alertar_posiciones",
            "ntfy_alertas_precio",
            "ntfy_tema",
            "ntfy_alcance",
            "ntfy_solo_favoritos",
            "ntfy_tipo_senal",
            "ntfy_tickers_especificos",
            "ntfy_reglas_tickers",
        ),
    },
    "condiciones_pos": {
        "etiqueta": "⚡ Plantilla de Cierre por Motor (Posiciones)",
        "claves": ("condiciones_cierre_default",),
    },
}

ORDEN_SECCIONES_PRESET: tuple[str, ...] = tuple(SECCIONES_PRESET.keys())


class PresetManager:
    """Gestiona presets parciales componibles (capas) persistidos en JSON."""

    @classmethod
    def ruta_archivo(cls) -> str:
        env_ruta = os.environ.get("TRADING_PRESETS_JSON", "").strip()
        if env_ruta:
            return os.path.abspath(env_ruta)

        ruta_cfg = getattr(config, "ARCHIVO_PRESETS_JSON", "")
        base_dir = os.path.dirname(os.path.abspath(__file__))
        if os.path.basename(base_dir) == "ui":
            base_dir = os.path.dirname(base_dir)
        if ruta_cfg:
            if os.path.isabs(ruta_cfg):
                return os.path.abspath(ruta_cfg)
            return os.path.abspath(os.path.join(base_dir, ruta_cfg))
        return os.path.abspath(os.path.join(base_dir, "user_presets.json"))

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
                    "mod_confluencia_regimen",
                    "mod_confluencia_setup",
                    "mod_confluencia_rvol",
                    "mod_confluencia_ext_espacio",
                ):
                    datos[clave] = bool(
                        params.get(f"{clave}_guardado", params.get(clave, True))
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
        ruta = cls.ruta_archivo()
        if not os.path.exists(ruta):
            return {}
        try:
            with open(ruta, "r", encoding="utf-8") as fh:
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
        ruta = cls.ruta_archivo()
        carpeta = os.path.dirname(ruta)
        if carpeta:
            os.makedirs(carpeta, exist_ok=True)
        payload = {"version": 1, "presets": presets}
        with open(ruta, "w", encoding="utf-8") as fh:
            json.dump(payload, fh, ensure_ascii=False, indent=2)
        return ruta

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
