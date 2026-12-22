"""Aviso de cambios sin guardar (con '💾 Guardar configuración automáticamente' desactivado).

Compara lo que se escribiría al pulsar «💾 Guardar Configuración» con lo que hay en el archivo y lista cada
ajuste distinto con su valor guardado y el actual. Separa los del marco que se está viendo (se descartan al
cambiar de marco) de los generales (se descartan al recargar la página).
"""

from __future__ import annotations

import json
import os

import streamlit as st

from ui import config_por_marco as cpm

_SS_CACHE = "_cambios_pendientes_archivo"
_MAX_LINEAS = 25

# Filas que no son ajustes que el usuario edita y guarda con el botón: se guardan solas o se derivan.
_IGNORAR = frozenset(
    {
        cpm.CLAVE_CFG,
        cpm.CLAVE_EVAL,
        cpm.CLAVE_NTFY,
        "ntfy_mov_pct",
        "ntfy_mov_marcos",
        "alertas_precio_activas",
        "alertas_precio_disparadas",
        "sl_cfg_calibracion",
        "objetivo_r_calibracion",
        "condiciones_cierre_default",
        "replay_ts_iso",
    }
)

ETIQUETAS = {
    # Configuración
    "marco": "Marco temporal",
    "auto_refresh": "Actualizar automáticamente",
    "auto_guardar_config": "Guardar configuración automáticamente",
    "cache_precargada": "Tickers precargados (caché)",
    "solo_velas_cerradas": "Solo velas cerradas",
    "sync_buffer_seg": "Margen post-cierre (seg)",
    "horario_extendido": "Horario extendido (pre/post)",
    "periodo": "Historial intradía",
    # Radar y tablas
    "tickers": "Activos en radar",
    "favoritos_ejecucion": "Favoritos",
    "filtro_filas_modo": "Filtro de filas",
    "filtro_filas_especificos": "Filas específicas",
    "vistas": "Vistas",
    "ocultar_favoritos": "Ocultar favoritos",
    # Riesgo y stop
    "gestion_riesgo_activa": "Gestión de riesgo",
    "capital": "Capital",
    "riesgo_pct": "Riesgo por operación (%)",
    "ratio_rr": "Ratio R:R",
    "exposicion_max_pct": "Exposición máxima (%)",
    "permitir_fraccionadas": "Acciones fraccionadas",
    "metodo_sl": "Método de stop loss",
    "mult_atr_sl": "Multiplicador ATR del stop",
    "piso_sl_pct": "Piso mínimo del stop",
    "piso_sl_valor": "Piso mínimo del stop (valor)",
    "tipo_piso_sl": "Tipo de piso del stop",
    "sl_pct_fijo": "Stop fijo (%)",
    "lookback_estructura_sl": "Velas para estructura del stop",
    "mult_rango_sl": "Multiplicador de rango del stop",
    "delta_sl_pct": "Delta de seguridad del stop (%)",
    "delta_sl_valor": "Delta de seguridad del stop",
    "tipo_delta_sl": "Tipo de delta del stop",
    "limite_perdida_diaria_activo": "Tope diario de pérdida",
    "limite_perdida_diaria_tipo": "Unidad del tope diario",
    "limite_perdida_diaria_valor": "Tope diario de pérdida (valor)",
    "limite_perdidas_seguidas": "Máx. pérdidas seguidas hoy",
    "limite_operaciones_dia": "Máx. operaciones por día",
    "pausa_perdidas_seguidas": "Pausa tras pérdidas seguidas",
    "pausa_minutos": "Minutos de pausa",
    "escalonar_con_probabilidad": "Contar la probabilidad al escalonar",
    "limite_perdida_incluir_flotante": "Incluir PnL flotante en el tope",
    # Umbral y combustible
    "usar_umbral_personalizado": "Umbral personalizado",
    "umbral_confluencia_habilitado": "Umbral de confluencia",
    "umbral_veredicto": "Umbral de veredicto",
    "filtros_combustible_activos": "Filtros de combustible",
    "rvol_min_senal": "RVOL mínimo para señal",
    "rvol_min_ruptura": "RVOL mínimo para ruptura",
    "rango_orb_min_pct": "Rango ORB mínimo (%)",
    # Lateral y anti-chasing
    "chasing_chop_activo": "Mercado lateral y anti-chasing",
    "filtro_anti_chasing": "Filtro anti-chasing",
    "max_ext_vwap_atr": "Máx. extensión sobre VWAP (× ATR)",
    "filtro_regimen_chop": "Filtro de mercado lateral",
    "etiqueta_neutral_lateral": "Marcar NEUTRAL en mercado lateral",
    # Moduladores, vela y espacio
    "moduladores_confluencia_activos": "Moduladores de confluencia",
    "mod_confluencia_regimen": "Modulador: régimen",
    "mod_confluencia_setup": "Modulador: setup",
    "mod_confluencia_rvol": "Modulador: RVOL",
    "mod_confluencia_ext_espacio": "Modulador: extensión + espacio",
    "mult_estructura_activo": "Multiplicador de estructura",
    "filtro_calidad_vela": "Filtro de calidad de vela",
    "espacio_niveles_activo": "Espacio a niveles clave",
    "filtro_espacio_niveles": "Exigir espacio libre a niveles",
    "espacio_min_tp_pct": "Espacio mínimo al TP (%)",
    "espacio_min_atr": "Espacio mínimo (× ATR)",
    "espacio_solo_con_veredicto": "Espacio solo con veredicto",
    "espacio_incluir_orb": "Incluir ORB en el espacio",
    # Ponderación y MTF
    "ponderacion_personalizada_activa": "Ponderación personalizada",
    "peso_estrategias": "Peso de estrategias",
    "peso_indicadores": "Peso de indicadores",
    "peso_flujo": "Peso de flujo",
    "exigir_alineacion_mtf": "Exigir alineación MTF",
    "mtf_modo_seleccion": "Modo de selección MTF",
    "marcos_consenso_mtf": "Marcos de consenso MTF",
    "consenso_mtf_estricto": "Consenso MTF estricto",
    "busqueda_direccional_1d": "Búsqueda direccional en 1D",
    "modo_busqueda_1d": "Modo de búsqueda en 1D",
    # Agotamiento y confirmación
    "deteccion_agotamiento_activa": "Detección de agotamiento",
    "deteccion_desaceleracion_activa": "Detectar desaceleración",
    "deteccion_divergencia_activa": "Detectar posible divergencia",
    "sensibilidad_desaceleracion": "Sensibilidad de desaceleración",
    "absorcion_impulso_activa": "Absorción de impulso",
    "absorcion_en_ventas": "Absorción en ventas",
    "pausa_sana_impulso_activa": "Pausa sana del impulso",
    "desac_al_bajar_umbral": "Desacelerar al bajar del umbral",
    "desac_umbral_bajar": "Umbral para desacelerar",
    "desac_salida_personalizada_activa": "Salida personalizada",
    "desac_salida_por_confluencia": "Salida por confluencia",
    "desac_umbral_confluencia_salida": "Umbral de confluencia de salida",
    "desac_salida_por_impulso": "Salida por impulso",
    "desac_umbral_impulso_salida": "Umbral de impulso de salida",
    "confirmacion_senales_activa": "Confirmación de señales",
    "confirmacion_entrada_activa": "Confirmar entradas",
    "confirmacion_quiebre_activa": "Confirmar quiebres",
    "confirmacion_entrada_velas": "Velas para confirmar entrada",
    "confirmacion_quiebre_velas": "Velas para confirmar quiebre",
    "histeresis_activa": "Histéresis",
    "histeresis_umbral_mantener": "Umbral para mantener (histéresis)",
    # Notificaciones
    "ntfy_activo": "Activar notificaciones",
    "ntfy_movil_senales": "Notificar en la app móvil",
    "ntfy_movil_alertas": "Alertas en la app móvil",
    "ntfy_alertas_precio": "Alertas de precio",
    "browser_notif_senales": "Notificar en el navegador",
    "browser_sonido_senales": "Sonido en el navegador",
    "browser_notif_alertas": "Alertas en el navegador",
    "browser_sonido_alertas": "Sonido de alertas en el navegador",
    "ntfy_tema": "Topic de ntfy",
    "ntfy_marcos_vigilados": "Marcos vigilados",
    "ntfy_solo_favoritos": "Notificar solo favoritos",
    "ntfy_alertar_desaceleracion": "Alertar desaceleración",
    "ntfy_alertar_resumen": "Notificar resumen de señales",
    "ntfy_aviso_divergencia": "Alertar posible divergencia",
    "ntfy_alertar_posiciones": "Alertar SL, TP, +1R y desaceleración en posiciones",
    "ntfy_pos_alcance": "Posiciones: activos",
    "ntfy_pos_tickers": "Posiciones: activos específicos",
    "ntfy_alertar_senales": "Alertar señales de COMPRA y VENTA",
    "ntfy_alcance": "Señales: activos",
    "ntfy_tipo_senal": "Señales: tipo",
    "ntfy_tickers_especificos": "Señales: activos específicos",
    "ntfy_reglas_tickers": "Señales: reglas por activo",
    "ntfy_desac_alcance": "Desaceleración: activos",
    "ntfy_desac_tipo": "Desaceleración: tipo",
    "ntfy_desac_tickers": "Desaceleración: activos específicos",
    "ntfy_diverg_alcance": "Divergencia: activos",
    "ntfy_diverg_tipo": "Divergencia: tipo",
    "ntfy_diverg_tickers": "Divergencia: activos específicos",
    "ntfy_mov_activo": "Alertar movimientos fuertes",
    "ntfy_mov_direccion": "Movimientos fuertes: dirección",
    "ntfy_mov_alcance": "Movimientos fuertes: activos",
    "ntfy_mov_tickers": "Movimientos fuertes: activos específicos",
    # Premarket
    "premarket_universo_modo": "Premarket: universo",
    "premarket_tickers_extra": "Premarket: activos extra",
    "premarket_filtro_dir": "Premarket: dirección",
    "premarket_filtro_gap_min": "Premarket: gap mínimo",
    "premarket_filtro_vol_min": "Premarket: volumen mínimo",
    "premarket_solo_recomendados": "Premarket: solo recomendados",
    # Historial y replay
    "grabar_senales": "Grabar señales",
    "grabar_vivo_alcance": "Grabar en vivo: activos",
    "grabar_vivo_tickers": "Grabar en vivo: activos específicos",
    "grabar_retro_alcance": "Grabar retro: activos",
    "grabar_retro_tickers": "Grabar retro: activos específicos",
    "grabar_direccion": "Grabar: dirección",
    "modo_replay": "Modo Replay",
    "replay_operaciones_ficticias": "Replay: operaciones ficticias",
    # Macro
    "contexto_macro_activo": "Contexto macro",
    "escena_macro": "Escena macro",
    "modo_macro": "Modo macro",
    "sesgo_macro": "Sesgo macro",
    "pausa_inmediata_noticia": "Pausa inmediata por noticia",
    "alcance_pausa_noticia": "Pausa por noticia: activos",
    "tickers_pausa_noticia": "Pausa por noticia: activos específicos",
    "bloquear_evento_macro": "Bloquear en evento macro",
    "ventana_macro_min": "Ventana de evento macro (min)",
    "mult_evento_macro": "Multiplicador en evento macro",
    "eventos_macro": "Eventos macro",
}


def etiqueta(clave: str) -> str:
    if clave in ETIQUETAS:
        return ETIQUETAS[clave]
    for prefijo, nombre in (("tc_", "Tabla "), ("hm_", "Mapa de calor: ")):
        if clave.startswith(prefijo):
            return nombre + clave[len(prefijo):].replace("_", " ")
    return clave.replace("_", " ").capitalize()


def _decodificar(valor):
    """Valor de una fila del archivo (texto) a su forma natural, para comparar y mostrar."""
    if not isinstance(valor, str):
        return valor
    texto = valor.strip()
    if texto in ("True", "False"):
        return texto == "True"
    try:
        return json.loads(texto)
    except (ValueError, TypeError):
        pass
    try:
        return float(texto)
    except ValueError:
        return texto


def _mostrar(valor) -> str:
    if valor is None or valor == "" or valor == [] or valor == {}:
        return "—"
    if isinstance(valor, bool):
        return "Sí" if valor else "No"
    if isinstance(valor, float):
        return f"{valor:g}"
    if isinstance(valor, (list, tuple)):
        texto = ", ".join(_mostrar(v) for v in valor)
    elif isinstance(valor, dict):
        texto = ", ".join(f"{k}: {_mostrar(v)}" for k, v in valor.items())
    else:
        texto = str(valor)
    return texto if len(texto) <= 60 else texto[:57] + "…"


def _linea(nombre: str, antes, ahora) -> str:
    return f"{nombre}: **{_mostrar(antes)}** → **{_mostrar(ahora)}**"


def _lineas_valor(nombre: str, antes, ahora) -> list[str]:
    """Una línea por valor distinto; en un diccionario (p. ej. vistas), una por cada clave que cambió."""
    if isinstance(antes, dict) and isinstance(ahora, dict):
        claves = [k for k in dict.fromkeys([*antes, *ahora]) if not cpm._igual(antes.get(k), ahora.get(k))]
        return [_linea(f"{nombre} · {str(k).replace('_', ' ')}", antes.get(k), ahora.get(k)) for k in claves]
    return [_linea(nombre, antes, ahora)]


def _archivo() -> tuple[dict, dict] | None:
    """(filas del archivo {parametro: texto}, configuración ya interpretada). Se relee si el archivo cambió."""
    from ui.state_manager import IntradayStateManager

    try:
        ruta = IntradayStateManager._ruta_csv()
        if not os.path.exists(ruta):
            return None
        marca = os.path.getmtime(ruta)
        cache = st.session_state.get(_SS_CACHE)
        if isinstance(cache, dict) and cache.get("marca") == marca:
            return cache["filas"], cache["cfg"]
        import pandas as pd

        df = pd.read_csv(ruta, dtype=str, keep_default_na=False)
        filas = {str(p).strip(): str(v) for p, v in zip(df["parametro"], df["valor"])}
        cfg = IntradayStateManager.cargar_configuracion()
        st.session_state[_SS_CACHE] = {"marca": marca, "filas": filas, "cfg": cfg}
        return filas, cfg
    except Exception:
        return None


def _cambios_del_marco(params_completos: dict, cfg_archivo: dict, marco: str) -> list[str] | None:
    from ui import movimientos_fuertes

    guardado = cpm.normalizar(cfg_archivo.get(cpm.CLAVE_CFG)).get(marco)
    if not guardado:
        return None
    actual = (params_completos.get(cpm.CLAVE_CFG) or {}).get(marco) or {}
    lineas = [
        _linea(etiqueta(k), guardado.get(k), actual.get(k))
        for k in sorted(cpm.CLAVES_POR_MARCO, key=etiqueta)
        if not cpm._igual(actual.get(k), guardado.get(k))
    ]
    ntfy_guardado = cpm.normalizar_ntfy(cfg_archivo.get(cpm.CLAVE_NTFY)).get(marco)
    if ntfy_guardado:
        ntfy_actual = (params_completos.get(cpm.CLAVE_NTFY) or {}).get(marco) or {}
        lineas += [
            _linea(etiqueta(k), ntfy_guardado.get(k), ntfy_actual.get(k))
            for k in cpm.CLAVES_NTFY_MARCO
            if not cpm._igual(ntfy_actual.get(k), ntfy_guardado.get(k))
        ]
    pct_guardado = movimientos_fuertes.normalizar_pct(cfg_archivo.get("ntfy_mov_pct")).get(marco)
    pct_actual = movimientos_fuertes.normalizar_pct(st.session_state.get("ntfy_mov_pct")).get(marco)
    if not cpm._igual(pct_actual, pct_guardado):
        lineas.append(_linea("Movimientos fuertes: mínimo (%)", pct_guardado, pct_actual))
    return lineas


def _cambios_generales(params_completos: dict, filas_archivo: dict) -> list[str]:
    from ui.state_manager import IntradayStateManager

    propias_del_marco = set(cpm.CLAVES_POR_MARCO) | set(cpm.CLAVES_NTFY_MARCO)
    lineas: list[str] = []
    for fila in IntradayStateManager.filas_configuracion(params_completos, efectos=False):
        clave = str(fila["parametro"])
        if clave in _IGNORAR or clave in propias_del_marco or clave not in filas_archivo:
            continue
        texto_actual, texto_guardado = str(fila["valor"]), filas_archivo[clave]
        if texto_actual == texto_guardado:
            continue
        antes, ahora = _decodificar(texto_guardado), _decodificar(texto_actual)
        if not cpm._igual(antes, ahora):
            lineas += _lineas_valor(etiqueta(clave), antes, ahora)
    return lineas


def render(contenedor, params_completos: dict) -> bool:
    """Dibuja el aviso en `contenedor` (un st.empty de la barra lateral). Devuelve si hay cambios por
    descartar."""
    if bool(params_completos.get("auto_guardar_config", False)):
        return False
    archivo = _archivo()
    if archivo is None:
        return False
    filas_archivo, cfg_archivo = archivo
    marco = str(params_completos.get("marco") or st.session_state.get("radio_marco_global") or "5m")
    try:
        del_marco = _cambios_del_marco(params_completos, cfg_archivo, marco)
        generales = _cambios_generales(params_completos, filas_archivo)
    except Exception:
        return False
    if not del_marco and not generales and del_marco is not None:
        return False

    partes = ["✏️ **Cambios sin guardar**"]
    restantes = _MAX_LINEAS

    def _bloque(titulo: str, lineas: list[str]) -> None:
        nonlocal restantes
        visibles = lineas[: max(restantes, 0)]
        restantes -= len(visibles)
        texto = "\n".join(f"- {l}" for l in visibles)
        if len(lineas) > len(visibles):
            texto += f"\n- … y {len(lineas) - len(visibles)} más"
        partes.append(f"**{titulo}**\n{texto}")

    if del_marco is None:
        partes.append(f"**{marco}** aún no tiene ajustes propios guardados.")
    elif del_marco:
        _bloque(f"Propios de {marco}", del_marco)
    if generales:
        _bloque("Generales", generales)
    pie = []
    if del_marco:
        pie.append(f"los de {marco} se descartan al cambiar de marco")
    pie.append("todos, al recargar la página")
    partes.append("_Si no guardas, " + "; ".join(pie) + "._")
    contenedor.warning("\n\n".join(partes))
    return bool(del_marco or generales)
