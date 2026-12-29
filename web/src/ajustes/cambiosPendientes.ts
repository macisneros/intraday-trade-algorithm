import type { Valores } from './campos';

/**
 * Detalle de «✏️ Cambios sin guardar», igual que `ui/cambios_pendientes.py` en Streamlit: una línea por ajuste
 * distinto con su valor guardado y el actual («Etiqueta: antes → ahora»).
 */

export const MAX_LINEAS_CAMBIOS = 25;

/** Nombres de los ajustes (copiados de `ETIQUETAS` en `ui/cambios_pendientes.py`). */
export const ETIQUETAS_AJUSTES: Record<string, string> = {
  "marco": "Marco temporal",
  "auto_refresh": "Actualizar automáticamente",
  "auto_guardar_config": "Guardar configuración automáticamente",
  "cache_precargada": "Tickers precargados (caché)",
  "solo_velas_cerradas": "Solo velas cerradas",
  "sync_buffer_seg": "Margen post-cierre (seg)",
  "horario_extendido": "Horario extendido (pre/post)",
  "periodo": "Historial intradía",
  "tickers": "Activos en radar",
  "favoritos_ejecucion": "Favoritos",
  "filtro_filas_modo": "Filtro de filas",
  "filtro_filas_especificos": "Filas específicas",
  "filtro_filas_sectores": "Filas por sector",
  "radar_vista": "Columnas del Radar",
  "gestion_riesgo_activa": "Gestión de riesgo",
  "capital": "Capital",
  "riesgo_pct": "Riesgo por operación (%)",
  "ratio_rr": "Ratio R:R",
  "exposicion_max_pct": "Exposición máxima (%)",
  "apalancamiento_divisas": "Apalancamiento en divisas",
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
  "entrada_por_partes": "Entrar por partes",
  "salida_por_partes": "Salir por partes",
  "escalonar_con_probabilidad": "Contar la probabilidad al escalonar",
  "pct_riesgo_correlacionado": "Aviso de riesgo concentrado (%)",
  "limite_perdida_incluir_flotante": "Incluir PnL flotante en el tope",
  "usar_umbral_personalizado": "Umbral personalizado",
  "umbral_confluencia_habilitado": "Umbral de confluencia",
  "umbral_veredicto": "Umbral de veredicto",
  "filtros_combustible_activos": "Filtros de combustible",
  "rvol_min_senal": "RVOL mínimo para señal",
  "rvol_min_ruptura": "RVOL mínimo para ruptura",
  "rango_orb_min_pct": "Rango ORB mínimo (%)",
  "chasing_chop_activo": "Mercado lateral, anti-chasing y saltos",
  "filtro_anti_chasing": "Filtro anti-chasing",
  "max_ext_vwap_atr": "Máx. extensión sobre VWAP (× ATR)",
  "filtro_regimen_chop": "Filtro de mercado lateral",
  "etiqueta_neutral_lateral": "Marcar NEUTRAL en mercado lateral",
  "ignorar_saltos_indicadores": "Ignorar saltos entre sesiones en indicadores",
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
  "ntfy_activo": "Activar notificaciones",
  "ntfy_movil_senales": "Notificar en la app móvil",
  "ntfy_movil_alertas": "Notificar en la app móvil",
  "ntfy_alertas_precio": "Alertas de precio",
  "browser_notif_senales": "Notificar en el navegador",
  "browser_sonido_senales": "Sonido en el navegador",
  "browser_notif_alertas": "Notificar en el navegador",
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
  "ntfy_pos_sectores": "Posiciones: sectores",
  "ntfy_alertar_senales": "Alertar señales de COMPRA y VENTA",
  "ntfy_alcance": "Señales: activos",
  "ntfy_tipo_senal": "Señales: tipo",
  "ntfy_tickers_especificos": "Señales: activos específicos",
  "ntfy_reglas_tickers": "Señales: reglas por activo",
  "ntfy_sectores": "Señales: sectores",
  "ntfy_desac_alcance": "Desaceleración: activos",
  "ntfy_desac_tipo": "Desaceleración: tipo",
  "ntfy_desac_tickers": "Desaceleración: activos específicos",
  "ntfy_desac_sectores": "Desaceleración: sectores",
  "ntfy_diverg_alcance": "Divergencia: activos",
  "ntfy_diverg_tipo": "Divergencia: tipo",
  "ntfy_diverg_tickers": "Divergencia: activos específicos",
  "ntfy_diverg_sectores": "Divergencia: sectores",
  "ntfy_mov_activo": "Alertar movimientos fuertes",
  "ntfy_mov_direccion": "Movimientos fuertes: dirección",
  "ntfy_mov_pct": "Movimientos fuertes: mínimo (%)",
  "ntfy_mov_alcance": "Movimientos fuertes: activos",
  "ntfy_mov_tickers": "Movimientos fuertes: activos específicos",
  "ntfy_mov_sectores": "Movimientos fuertes: sectores",
  "premarket_universo_modo": "Premarket: universo",
  "premarket_tickers_extra": "Premarket: activos extra",
  "premarket_filtro_dir": "Premarket: dirección",
  "premarket_filtro_gap_min": "Premarket: gap mínimo",
  "premarket_filtro_vol_min": "Premarket: volumen mínimo",
  "premarket_solo_recomendados": "Premarket: solo recomendados",
  "grabar_senales": "Grabar señales",
  "grabar_vivo_alcance": "Grabar en vivo: activos",
  "grabar_vivo_tickers": "Grabar en vivo: activos específicos",
  "grabar_vivo_sectores": "Grabar en vivo: sectores",
  "grabar_direccion": "Grabar en vivo: dirección",
  "grabar_retro_alcance": "Grabar del pasado: activos",
  "grabar_retro_tickers": "Grabar del pasado: activos específicos",
  "grabar_retro_sectores": "Grabar del pasado: sectores",
  "grabar_retro_direccion": "Grabar del pasado: dirección",
  "modo_replay": "Modo Replay",
  "replay_operaciones_ficticias": "Replay: operaciones ficticias",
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
};

export function etiquetaAjuste(clave: string): string {
  if (ETIQUETAS_AJUSTES[clave]) return ETIQUETAS_AJUSTES[clave];
  if (clave.startsWith('tc_')) return 'Tabla ' + clave.slice(3).replaceAll('_', ' ');
  if (clave.startsWith('hm_')) return 'Mapa de calor: ' + clave.slice(3).replaceAll('_', ' ');
  const t = clave.replaceAll('_', ' ');
  return t.charAt(0).toUpperCase() + t.slice(1).toLowerCase();
}

function mostrarNumero(n: number): string {
  // Hasta 6 decimales, sin ceros de sobra (un capital de 123456.78 se lee entero).
  return String(Number(n.toFixed(6)));
}

export function mostrarValor(valor: unknown): string {
  if (valor === null || valor === undefined || valor === '') return '—';
  if (Array.isArray(valor) && valor.length === 0) return '—';
  if (typeof valor === 'object' && !Array.isArray(valor) && Object.keys(valor as object).length === 0) return '—';
  if (typeof valor === 'boolean') return valor ? 'Sí' : 'No';
  let texto: string;
  if (typeof valor === 'number') texto = Number.isInteger(valor) ? String(valor) : mostrarNumero(valor);
  else if (Array.isArray(valor)) texto = valor.map(mostrarValor).join(', ');
  else if (typeof valor === 'object') texto = Object.entries(valor as Record<string, unknown>).map(([k, v]) => `${k}: ${mostrarValor(v)}`).join(', ');
  else texto = String(valor);
  return texto.length <= 60 ? texto : texto.slice(0, 57) + '…';
}

export interface LineaCambio {
  nombre: string;
  antes: string;
  ahora: string;
}

function igual(a: unknown, b: unknown): boolean {
  if (typeof a === 'number' && typeof b === 'number') return Math.abs(a - b) < 1e-9;
  return JSON.stringify(a) === JSON.stringify(b);
}

/** Una línea por valor distinto; en un diccionario (p. ej. las columnas del Radar), una por cada clave que cambió. */
export function lineasCambio(nombre: string, antes: unknown, ahora: unknown): LineaCambio[] {
  const esDict = (v: unknown): v is Record<string, unknown> => typeof v === 'object' && v !== null && !Array.isArray(v);
  if (esDict(antes) && esDict(ahora)) {
    const claves = [...new Set([...Object.keys(antes), ...Object.keys(ahora)])].filter((k) => !igual(antes[k], ahora[k]));
    return claves.map((k) => ({ nombre: `${nombre} · ${k.replaceAll('_', ' ')}`, antes: mostrarValor(antes[k]), ahora: mostrarValor(ahora[k]) }));
  }
  return [{ nombre, antes: mostrarValor(antes), ahora: mostrarValor(ahora) }];
}

/** Líneas de todas las claves de `cambios` (valores nuevos) frente a `original` (lo guardado). */
export function lineasDeCambios(original: Valores, cambios: Valores): LineaCambio[] {
  return Object.keys(cambios)
    .sort((a, b) => etiquetaAjuste(a).localeCompare(etiquetaAjuste(b), 'es'))
    .flatMap((k) => lineasCambio(etiquetaAjuste(k), original[k], cambios[k]));
}
