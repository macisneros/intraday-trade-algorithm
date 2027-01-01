export const TIPOS_NOTIFICACION = [
  'Señales',
  'Resumen',
  'Desaceleración',
  'Posiciones',
  'Mov. fuertes',
  'Divergencia',
  'Precio',
  'Portafolio',
] as const;

export type TipoNotificacion = (typeof TIPOS_NOTIFICACION)[number];

export const MARCOS_TEMPORALES = ['5m', '15m', '1h', '4h', '1D', '1W'] as const;

export type MarcoTemporal = (typeof MARCOS_TEMPORALES)[number];

export const OTRO_DIA = 'Otro día';
export const FECHAS_FILTRO = ['Hoy', '7 días', OTRO_DIA, 'Todas'] as const;

export type FechaFiltro = (typeof FECHAS_FILTRO)[number];

export interface SaludMotorResumen {
  activo: boolean;
  sano: boolean;
  motivo: string;
}

export interface SaludMotorResponse extends SaludMotorResumen {
  pid: number | null;
  ultimo_latido_ts: number | null;
  edad_latido_seg: number | null;
  ultimo_ciclo: Record<string, unknown> | null;
  datos_vivo_disponibles: boolean;
  datos_vivo_id: string | null;
  datos_vivo_descargado_en: number | null;
  marco_publicado: string | null;
}

export interface NotificacionItem {
  id: number;
  creada: number;
  titulo: string;
  mensaje: string;
  canales: string[];
  tipo: string;
  activo: string;
  activos: string[];
  marco: string;
}

export interface NotificacionesResponse {
  total_historial: number;
  total_filtradas: number;
  devueltas: number;
  offset: number;
  limite: number;
  no_vistas: number;
  visto_id: number;
  ultimo_id: number;
  activos_disponibles: string[];
  items: NotificacionItem[];
}

export interface EstadoNotificacionesResp {
  total_historial: number;
  no_vistas: number;
  visto_id: number;
  ultimo_id: number;
  borradas: number;
}

export interface FiltrosNotificacionesState {
  tipos: string[];
  marcos: string[];
  activos: string[];
  fecha: FechaFiltro;
  /** Solo con «Otro día», en hora de NY: AAAA-MM-DD y HH:MM (vacías, el día entero). */
  dia?: string;
  hora_desde?: string;
  hora_hasta?: string;
}

export interface EventoWsConectado {
  tipo: 'conectado';
  salud: SaludMotorResumen;
  ultimo_id_notificacion: number;
  datos_vivo_id: string | null;
  marco_publicado: string | null;
}

export interface EventoWsNotificacionesNuevas {
  tipo: 'notificaciones_nuevas';
  ultimo_id: number;
  items: NotificacionItem[];
}

export interface EventoWsCuadroActualizado {
  tipo: 'cuadro_actualizado';
  datos_id: string;
  slot: number | null;
  marco_publicado: string | null;
  descargado_en: number | null;
  tickers: string[];
}

export interface EventoWsSaludMotor extends SaludMotorResumen {
  tipo: 'salud_motor';
}

export interface EventoWsPong {
  tipo: 'pong';
}

export type EventoWs =
  | EventoWsConectado
  | EventoWsNotificacionesNuevas
  | EventoWsCuadroActualizado
  | EventoWsSaludMotor
  | EventoWsPong;

export type EstadoWs = 'conectando' | 'conectado' | 'reconectando' | 'sin_conexion';

export interface ColumnaRadar {
  id: string;
  etiqueta: string;
  ayuda: string;
  formato: string | null;
  /** Apartado de «👁️ Columnas»; vacío en las que no se pueden ocultar. */
  grupo?: string;
}

export interface AvisoRadar {
  nivel: 'info' | 'warning' | string;
  texto: string;
}

export interface KpisRadar {
  marco: string;
  compras: number;
  ventas: number;
  compras_desacelerando: number;
  ventas_desacelerando: number;
  lider_rvol: string;
  rvol_top: number;
  gestion_riesgo_activa: boolean;
  riesgo_por_op: number;
  riesgo_delta: string | null;
  riesgo_alto: boolean;
}

export type FilaRadar = Record<string, string | number | boolean | null>;

export interface RadarResponse {
  disponible: boolean;
  marco: string;
  motivo: string;
  /** Sin activos en el Radar: solo llegan las operaciones abiertas. */
  radar_vacio?: boolean;
  marco_interfaz: string | null;
  origen: 'motor' | 'calculado' | null;
  motor_activo: boolean;
  datos_id: string | null;
  descargado_en: number | null;
  kpis: KpisRadar | null;
  columnas: ColumnaRadar[];
  filas: FilaRadar[];
  /** Resumen del activo de 4️⃣ Gráfico: columnas fijas. */
  resumen_columnas?: ColumnaRadar[];
  resumen_filas?: FilaRadar[];
  /** La Prob. Éxito y la «Entrada» aún se calculan (solo si se pidió con `probDespues`). */
  prob_pendiente?: boolean;
  /** Solo están calculados los activos a la vista: los demás van sin datos, y sin KPIs ni mapas de calor. */
  parcial?: boolean;
  /** Modo básico: columnas fijas para «¿Qué hago ahora?». */
  basico_filas?: FilaRadar[];
  posiciones_basico?: PosicionBasico[];
  /** Activos con alguna operación abierta (real o de prueba). */
  tickers_con_posicion?: string[];
  favoritos: string[];
  umbral_espacio_pct: number;
  umbral_espacio_atr: number;
  aviso_capital: AvisoRadar | null;
  posiciones_en_radar: string | null;
  heatmap_estrategias_cols?: string[];
  heatmap_estrategias?: FilaRadar[];
  heatmap_indicadores_cols?: string[];
  heatmap_indicadores?: FilaRadar[];
  tickers_cache?: string[];
  gestion_riesgo_activa?: boolean;
  permitir_fraccionadas?: boolean;
  capital_cuenta?: number;
  exposicion_max_pct?: number;
  capital_disponible?: number | null;
  en_horario_regular?: boolean;
  motivo_horario?: string;
  /** Cuándo cierra la vela de acciones en curso del marco (ms); null con la bolsa cerrada o en Replay. */
  proxima_vela_ms?: number | null;
  limite_diario_alcanzado?: boolean;
  limite_diario_motivos?: string[];
  pausa_activa?: boolean;
  pausa_texto?: string;
  modo_replay?: boolean;
  replay_ts_iso?: string;
  replay_operaciones_ficticias?: boolean;
}

export interface ConfigResponse {
  marco_activo: string;
  marcos_validos: string[];
  ntfy_tema_configurado: boolean;
  config: Record<string, unknown>;
  capital_invertido?: number;
  /** Lo que los cierres de hoy ya sumaron al capital. */
  capital_sumado_hoy?: number;
  n_abiertas?: number;
}

export interface CambiosAjustes {
  compartidos?: Record<string, unknown>;
  stop?: Record<string, unknown>;
  marco_stop?: string | null;
  avanzados?: Record<string, unknown>;
  marco_avanzados?: string | null;
  notificaciones?: Record<string, unknown>;
  marco_notificaciones?: string | null;
}

/** 🔔 Notificaciones guardadas: generales + propias del marco (sin secretos). */
export interface NotificacionesAjustesResponse {
  marco: string;
  marco_vigente: string;
  ntfy_tema_configurado: boolean;
  deteccion_desaceleracion_activa: boolean;
  deteccion_divergencia_activa: boolean;
  marcos_sin_ajustes: string[];
  tickers_radar: string[];
  tickers_disponibles: string[];
  tickers_posiciones: string[];
  favoritos: string[];
  generales: Record<string, unknown>;
  marco_valores: Record<string, unknown>;
}

export interface AlertaPrecioItem {
  id: string;
  ticker: string;
  condicion: '>=' | '<=' | string;
  precio_objetivo: number;
  nivel?: string;
  creada_en?: string;
  disparada_en?: string;
  precio_disparo?: number | null;
}

export interface NivelRapidoAlerta {
  nombre: string;
  precio: number;
  condicion: '>=' | '<=';
  etiqueta: string;
}

export interface AlertasPrecioResponse {
  ntfy_alertas_precio: boolean;
  ntfy_movil_alertas: boolean;
  browser_notif_alertas: boolean;
  activas: AlertaPrecioItem[];
  disparadas: AlertaPrecioItem[];
  pausadas_ids: string[];
  opciones_ticker: string[];
  ticker_seleccionado: string;
  precio_actual: number | null;
  niveles_rapidos: NivelRapidoAlerta[];
}

/** Fila de la tabla de eventos programados (🌐 Contexto Macro). */
export interface EventoMacro {
  activo: boolean;
  hora_ny: string;
  evento: string;
  impacto: string;
  activos: string;
  todo_el_dia: boolean;
  /** «AAAA-MM-DD» (NY); vacía = todos los días. */
  fecha?: string;
  /** La agregó la app (nucleo/calendario_macro.py). */
  auto_id?: string;
}

/** 👻 Vela fantasma de 4️⃣ Gráfico: la vela en curso y el veredicto si cerrara así. */
/** 🏷️ Sector de cada activo del Radar, Favoritos y posiciones abiertas. */
export interface SectoresResponse {
  sectores: Record<string, string>;
  /** Aún se está pidiendo alguno a Yahoo. */
  descargando: boolean;
  /** Ejemplos de activos de cada sector que existe. */
  ejemplos?: Record<string, string[]>;
}

export interface RangoBarrido {
  desde: number;
  hasta: number;
  paso: number;
}

export interface VelaFantasmaResponse {
  disponible: boolean;
  motivo: string;
  ticker: string;
  marco: string;
  time: number | null;
  horario: string;
  en_vivo: boolean;
  /** Cripto o divisa con la bolsa cerrada: el motor no publica sus velas. */
  sin_motor?: boolean;
  open: number | null;
  high: number | null;
  low: number | null;
  close: number | null;
  /** Precio al que se supone que cierra (el tuyo o, sin él, `close`). */
  cierre: number | null;
  ultimo_cierre: number | null;
  atr: number | null;
  veredicto: string;
  confluencia: number | null;
  falta_confirmar: boolean;
  sl: number | null;
  tp: number | null;
  veredicto_actual: string;
  confluencia_actual: number | null;
  abajo: InferiorVela | null;
  /** Segundos desde que Yahoo dio el dato. */
  antiguedad_seg: number | null;
  /** Fila del resumen del activo con esa vela. */
  resumen_fila: FilaRadar;
  /** Rango automático del 📏 barrido con el precio de ahora (solo si se pide). */
  rango_barrido?: RangoBarrido | null;
  espacio_usd: number | null;
  r_espacio: number | null;
}

export interface PuntoBarrido {
  precio: number;
  veredicto: string;
  confluencia: number | null;
  falta_confirmar: boolean;
}

/** Precios de cierre seguidos con el mismo veredicto (en las tablas del Radar, los «ESPERAR…» van juntos). */
export interface TramoBarrido {
  veredicto: string;
  desde: number;
  hasta: number;
  /** Probabilidad (0 a 1) de cerrar ahí; null si no se pudo calcular. */
  prob: number | null;
  conf_min: number | null;
  conf_max: number | null;
}

/** 📏 Un activo del barrido de las tablas del Radar. */
export interface BarridoActivo {
  ticker: string;
  disponible: boolean;
  motivo: string;
  horario: string;
  /** Cuándo cierra la vela (segundos UTC): después ya no vale. */
  cierra_en: number | null;
  /** false: Yahoo no dio el precio de ahora y se parte del último cierre. */
  en_vivo: boolean;
  precio_actual: number | null;
  prob_fuera: number | null;
  tramos: TramoBarrido[];
}

export interface BarridoActivosResponse {
  disponible: boolean;
  motivo: string;
  marco: string;
  horario: string;
  en_replay: boolean;
  activos: BarridoActivo[];
}

/** 📏 Qué daría la vela en curso en cada precio de cierre de un rango. */
export interface BarridoResponse {
  disponible: boolean;
  motivo: string;
  ticker: string;
  marco: string;
  time: number | null;
  horario: string;
  /** Cuándo cierra esa vela (segundos desde 1970): después, el barrido ya no vale. */
  cierra_en?: number | null;
  /** Precio desde el que se calculan las probabilidades. */
  precio_actual: number | null;
  prob_fuera: number | null;
  paso: number | null;
  tramos: TramoBarrido[];
  puntos: PuntoBarrido[];
  /** ⚠️ La sesión abrió con un salto grande: el barrido es menos fiable toda la sesión. Vacío si no. */
  aviso_salto?: string;
}

/** 🌐 Contexto Macro y Eventos guardado. */
export interface MacroResponse {
  valores: Record<string, unknown>;
  escenas: Record<string, [string | null, string | null, boolean | null]>;
  etiquetas_modo: Record<string, string>;
  etiquetas_sesgo: Record<string, string>;
  hora_ny: string;
  activos_disponibles: string[];
  /** Por `auto_id`: los activos del Radar que más suelen moverse con ese evento. */
  eventos_sensibles?: Record<string, string>;
  /** Eventos de la app que quitaste y aún no han pasado (se pueden recuperar). */
  eventos_quitados?: EventoMacro[];
  /** Primera descarga del calendario en curso: los eventos aún están llegando. */
  calendario_cargando?: boolean;
  /** Régimen que fija la escena «Automático» (null sin velas de SPY suficientes). */
  automatico?: { regimen: string; titulo: string; modo_macro: string; sesgo_macro: string; texto: string } | null;
}

/** 🔧 Ajustes Avanzados guardados de un marco. */
export interface AvanzadosMarco {
  marco: string;
  marco_vigente: string;
  gestion_riesgo_activa: boolean;
  marcos_superiores: string[];
  valores: Record<string, unknown>;
  /** En modo básico, este marco usa los filtros del modo avanzado en vez de un «Estilo». */
  basico_usa_avanzado?: boolean;
}

export interface ResultadoCambios {
  guardado: boolean;
  claves: string[];
  motor_avisado: boolean;
  recargando_velas?: boolean;
  /** Algún veredicto puede cambiar: la interfaz se bloquea hasta que las pestañas recargan. */
  cambia_veredictos?: boolean;
}

export interface ResultadoTicker {
  ticker: string;
  valido: boolean;
  motivo: string;
}

export interface ResumenPortafolio {
  n_activos: number;
  n_candidatos: number;
  sectores_cubiertos: string[];
  sectores_sin_veredicto: string[];
  riesgo_total: number;
  riesgo_pct_cuenta: number | null;
  inversion_total: number;
  supera_capital: boolean;
  riesgo_por_sector: Record<string, number>;
  pct_por_sector: Record<string, number>;
  concentrados: string[];
  riesgo_compras: number;
  riesgo_ventas: number;
  sectores_mixtos: string[];
}

/** 🏛️ Días especiales de la bolsa y el horario elegido en Ajustes. */
export interface DiasBolsa {
  festivos: string[];
  cierres: Record<string, string>;
  extendido: boolean;
}

export interface PortafolioResponse {
  disponible: boolean;
  motivo: string;
  direccion: string;
  marco: string;
  marco_interfaz: string | null;
  max_por_sector: number;
  /** Cuántos caben en cada sector, si se eligió uno por uno. */
  por_sector?: Record<string, number> | null;
  incluir_indices: boolean;
  criterio?: string | null;
  /** Las columnas con los datos de los criterios, y el aviso si se tuvo que usar otro. */
  columnas_criterio?: string[];
  nota_criterio?: string;
  /** Los que están solo porque se añadieron a mano, y los que se pidieron pero aún no tienen velas. */
  a_mano?: string[];
  a_mano_sin_datos?: string[];
  excluidos?: string[];
  gestion_riesgo_activa: boolean;
  capital: number;
  /** Si se pueden comprar fracciones de acción. */
  fraccionadas?: boolean;
  /** 🏛️ Festivos, cierres tempranos y si el horario es el extendido (solo con un portafolio guardado). */
  bolsa?: DiasBolsa | null;
  n_sectores_total: number;
  resumen: Partial<ResumenPortafolio>;
  columnas: string[];
  filas: FilaRadar[];
  descartados: FilaRadar[];
  radar_por_sector: FilaRadar[];
  modo_replay?: boolean;
  replay_ts_iso?: string;
  /** Último día con cierre diario: al cambiar, el reparto y los análisis se calculan otra vez. */
  dia_cierres?: string;
  /** 💼 Lo que acompaña a su 📸 captura (null con la Gestión de Riesgo apagada). */
  gestion?: GestionPortafolio | null;
  /** Con ella apagada, lo que saldría encendida: se guarda en la captura. */
  captura?: { filas: FilaRadar[]; gestion: GestionPortafolio } | null;
  /** ⚠️ Los que presentan resultados en los próximos días, con su texto. */
  resultados?: Record<string, string>;
  /** Las posiciones abiertas del portafolio guardado que se pide y las que se le podrían enlazar (`suya` false). */
  posiciones?: PosicionEnlazable[] | null;
  /** Las acciones suyas de las que ya saliste desde tu última compra de ese activo (no las que vendiste para volver a su peso). */
  vendidas?: { ticker: string; venta: boolean; acciones: number }[];
  /** Lo que ganaron o perdieron las ventas del portafolio guardado: se suma a su capital. */
  ganado?: number;
  /** Lo que no usan tus posiciones reales abiertas. */
  capital_libre?: number | null;
  /** 🔔 Cómo le habría ido cada mes al portafolio guardado con sus pesos; null sin cierres para tanto. */
  meses?: MesesReparto | null;
  solo_veredicto?: boolean;
  /** ⏳ Cuándo se propone la siguiente parte de cada activo del portafolio guardado. */
  estrategia?: EstrategiaEntrada | null;
  /** ⏳ Los activos que aún esperan (o que ya esperaron demasiado, `forzada`), con su texto para «Qué hacer». */
  espera?: Record<string, EsperaActivo> | null;
  /** 📏 Precio medio frente a haberlo comprado todo en la primera compra. */
  coste_espera?: CosteEspera | null;
}

export type ModoEntrada = 'libre' | 'dias' | 'baja' | 'atr' | 'sube' | 'precio' | 'media' | 'soporte' | 'rsi' | 'dia_mes' | 'resultados' | 'senal';

/** Una condición de la ⏳ estrategia de entrada (`nucleo/estrategia_entrada.py`): su modo y sus números. */
export interface CondicionEntrada {
  modo: ModoEntrada;
  /** «dias»: cada cuántos días desde tu última compra. */
  dias: number;
  /** «baja»: cuánto tiene que bajar, en %. */
  pct: number;
  /** «baja» y «atr»: desde tu última compra o desde lo más alto que llegó después. */
  referencia: 'compra' | 'maximo';
  /** «atr»: cuántas veces el ATR diario tiene que bajar. */
  atr?: number;
  /** «sube»: cuánto tiene que subir, en %. */
  sube_pct?: number;
  /** «precio»: el precio al que tiene que bajar (solo en la de un activo). */
  precio?: number;
  /** «media»: de cuántos cierres diarios es la media (EMA). */
  ema?: number;
  /** «soporte»: el mínimo de cuántos días, y como mucho cuánto por encima de él (%). */
  soporte_dias?: number;
  soporte_pct?: number;
  /** «rsi»: el RSI de 14 días tiene que bajar de este valor. */
  rsi?: number;
  /** «dia_mes»: qué día de cada mes (1 a 28). */
  dia_mes?: number;
  /** «resultados»: no toca si la empresa los presenta en tantos días. */
  resultados_dias?: number;
}

export interface EstrategiaEntrada extends CondicionEntrada {
  /** Hasta 11 condiciones más (12 en total); con `union` «o» toca con cualquiera, con «y» con todas. */
  mas?: CondicionEntrada[];
  union?: 'o' | 'y';
  /** Con tantos días esperando, la parte se propone igual (0 = nunca). */
  max_espera: number;
  /** Esperar también para la primera compra. */
  primera: boolean;
  /** Cada cambio de modo, con su fecha. */
  cambios?: { ts: string; modo: ModoEntrada }[];
  /** La de cada activo que lleva la suya: en él sustituye a esta, la general. */
  activos?: Record<string, EstrategiaEntrada>;
}

export interface EsperaActivo {
  espera: boolean;
  forzada: boolean;
  dias: number;
  texto: string;
}

export interface CosteEspera {
  activos: { ticker: string; compras: number; primera: number; media: number; ahorro: number; pct: number; de_golpe: number }[];
  /** Lo que te ahorraste (negativo: lo que pagaste de más) frente a comprarlo todo en tu primera compra. */
  ahorro: number;
  pct: number;
}

export interface PosicionEnlazable {
  id: string;
  ticker: string;
  venta: boolean;
  acciones: number;
  precio: number;
  suya: boolean;
  /** En cuántas veces se compró desde que se eligieron sus partes; `hechas`, contando también las de antes. */
  compras?: number;
  hechas?: number;
  /** Las acciones compradas desde que se eligieron sus partes (todas, si se eligieron en total). */
  nuevas?: number;
  /** Lo que se pagó por ellas. */
  coste?: number;
  /** Su Stop y su objetivo (null, sin ellos). */
  sl?: number | null;
  tp?: number | null;
}

/** ✅ Una compra ya hecha en el bróker que se apunta en un portafolio guardado. */
export interface CompraPortafolio {
  ticker: string;
  venta: boolean;
  acciones: number;
  precio: number;
  sl: number | null;
  tp: number | null;
  /** Las que tenía el portafolio al proponerla: si ya no son esas, no se apunta (así nunca se apunta dos veces). */
  tenia: number;
  /** Sumada a una posición abierta: su Stop y su objetivo pasan a ser `sl` y `tp`. */
  cambia_stop?: boolean;
  /** 💸 Lo que cobró el bróker por esta compra (USD): se resta del resultado al cerrar. */
  comision?: number | null;
}

/** 📈 Cómo va un portafolio guardado, en %. `plan`: sus pesos desde ese día; `real`: tus posiciones, sobre el capital del
 * portafolio (`spy`, con tu mismo dinero y fechas); `vendido` y `abierto`, de dónde sale lo ganado. */
export interface ComoVa {
  /** `hasta`: solo en uno cerrado. */
  plan: { dias: number; desde: string; hasta?: string; pct: number | null; iguales: number | null; spy: number | null; faltan: string[] } | null;
  real: { usd: number; pct: number; vendido: number; abierto: number; spy: number | null; abiertas: number; cerradas: number; ventas?: { ticker: string; venta: boolean; acciones: number; usd: number }[];
    /** Lo ganado en cada mes («2026-12») y año, en % del dinero que había al empezarlo, del último al primero. Vacíos si falta algún cierre. */
    meses?: { mes: string; pct: number }[];
    anos?: { ano: number; pct: number }[] } | null;
}

/** ⚖️ Lo que se elige para optimizar el portafolio (los porcentajes, en %). */
export interface ParametrosOptimizar {
  objetivo: string;
  periodo: string;
  tasa_libre: number;
  peso_min: number;
  peso_max: number;
  max_sector: number;
  volatilidad_max: number;
  rendimiento_min: number;
  confianza: number;
  /** 🧠 Solo cuentan en Black-Litterman. */
  opiniones?: Opinion[];
  prima_mercado?: number;
}

/** 🧠 «activo rendirá tanto al año» o, con `contra`, «tanto más que contra». En %. */
export interface Opinion {
  activo: string;
  contra: string;
  rendimiento: number;
  confianza: number;
}

interface PeriodoAnalisis {
  avisos: string[];
  dias: number;
  desde: string;
  hasta: string;
}

/** 📊 Todos los métodos con los mismos activos. `clave` es el objetivo, «actual» o «iguales». */
export interface ComparacionMetodos extends PeriodoAnalisis {
  filas: (FilaRadar & { clave: string; pesos: Record<string, number> })[];
  frontera: { x: number; y: number }[];
  activos: { ticker: string; x: number; y: number }[];
  dias_no_vistos: number;
  sin_margen: string | null;
}

/** 🔍 `clave`: «optimo», «actual» o «iguales». */
export interface RadiografiaPortafolio extends PeriodoAnalisis {
  filas: FilaRadar[];
  resumen: (FilaRadar & { clave: string })[];
  grupos: { tickers: string[]; sectores: string[]; correlacion: number }[];
  correlaciones: { tickers: string[]; valores: number[][] };
}

/** ➕ Activos del Radar que no están en el portafolio. */
export interface CandidatosPortafolio extends PeriodoAnalisis {
  filas: FilaRadar[];
  /** Los de dentro sin los que el portafolio mejoraría. */
  quitar: FilaRadar[];
  volatilidad: number;
  hay_actual: boolean;
}

type SeriePrueba = Record<'optimo' | 'iguales' | 'spy', number[]>;

/** 🧪 Qué habría pasado siguiendo el optimizador. Curvas y caídas en %. */
export interface PruebaHistoricaResponse extends PeriodoAnalisis {
  filas: (FilaRadar & { clave: string })[];
  fechas: string[];
  curvas: SeriePrueba;
  caidas: SeriePrueba;
  meses: number;
  meses_ganados: number;
  cambios: number;
  activos: string[];
  ventas: string[];
}

/** 🏦 Altman Z de una empresa, o por qué no hay. */
export interface Solvencia {
  z: number | null;
  zona: string;
  ejercicio?: string;
}

interface MedidaPrueba {
  rendimiento: number;
  volatilidad: number;
  caida: number;
}

/** 🔔 Lo que habría hecho la cartera entera en cada mes del histórico, en %. 9 de cada 10 veces quedó entre `bajo` y `alto`. */
export interface MesesReparto {
  bajo: number;
  medio: number;
  alto: number;
  peor: number;
  mejor?: number;
  desde: string;
  hasta: string;
  tramos: { desde: number; hasta: number; pct: number }[];
}

export interface OptimizacionResponse {
  columnas: string[];
  filas: FilaRadar[];
  comparacion: FilaRadar[];
  /** Medido en días que la optimización no vio (null si no hay histórico para tanto). */
  prueba: { dias: number; desde: string; optimo: MedidaPrueba; iguales: MedidaPrueba } | null;
  avisos: string[];
  /** Los límites solo dejan un reparto posible: qué cambiar para que haya algo que optimizar. */
  sin_margen?: string | null;
  /** null si no hay cierres para tanto. Las capturas no lo guardan. */
  meses?: MesesReparto | null;
  dias: number;
  desde: string;
  hasta: string;
}

export type GestionPortafolio = Record<
  'capital' | 'riesgo_pct' | 'ratio_rr' | 'riesgo_total' | 'riesgo_pct_cuenta' | 'inversion_total',
  number | null
>;

/** 📸 Portafolio guardado en su momento. */
/** ⚖️ Un reparto óptimo con lo que se eligió para calcularlo. */
export interface OptimizacionGuardada {
  params: ParametrosOptimizar;
  resultado: OptimizacionResponse;
  /** En cuántas partes se entra, si no es de una vez, y los activos que llevan otras. */
  partes?: number;
  partes_activo?: Record<string, number>;
  /** Cuándo se eligieron las de cada activo: lo comprado antes no gasta ninguna. */
  partes_desde?: Record<string, string>;
  /** Cuándo dijiste de volver a comprar cada activo: lo vendido antes ya no lo impide. */
  vuelve_desde?: Record<string, string>;
  /** Los activos que reparten lo que falta en partes iguales, en vez de completar primero la parte empezada. */
  partes_iguales?: string[];
}

export interface CapturaPortafolio {
  id: string;
  nombre: string;
  /** El que tiene mientras no se le ponga otro. */
  nombre_defecto: string;
  /** Fecha y hora de NY. */
  fecha: string;
  /** El dinero con el que trabaja: se copia de 💼 Gestión de Riesgo al guardarlo y luego va por su cuenta. */
  capital?: number | null;
  /** 🏁 Cuándo se cerró; sin él, sigue abierto. */
  cerrado?: string;
  /** 🔔 false: el motor no avisa cuando toca la siguiente parte de sus activos (sin él, sí). */
  avisar?: boolean;
  /** Activos en los que aún tiene posiciones abiertas, y cuántas ventas lleva. */
  abiertas?: string[];
  vendidas?: number;
  marco: string;
  direccion: string;
  max_por_sector: number;
  por_sector?: Record<string, number> | null;
  incluir_indices: boolean;
  columnas: string[];
  filas: FilaRadar[];
  solo_veredicto?: boolean;
  criterio?: string | null;
  /** Los que se añadieron a mano y los que se excluyeron. */
  a_mano?: string[];
  excluidos?: string[];
  /** null en las primeras capturas hechas con la 💼 Gestión de Riesgo apagada. */
  gestion: GestionPortafolio | null;
  /** Si estaba encendida al capturar. Apagada, `gestion` y sus columnas son lo que habría salido. */
  gestion_activa: boolean;
  /** Solo en las capturas del ⚖️ reparto óptimo. */
  optimizacion?: OptimizacionGuardada | null;
}

export interface CapturasPortafolioResponse {
  total: number;
  /** Cuántos hay cerrados, que se ven en el Diario de Posiciones. */
  cerrados?: number;
  /** Primera que trae (la última página que quede si se pidió una que ya no existe). */
  desde: number;
  capturas: CapturaPortafolio[];
}

export interface ParametrosPortafolio {
  max_por_sector: number;
  /** Manda `cantidades` en vez del máximo común y de «Incluir índices». */
  por_sector: boolean;
  /** Solo los sectores que se han tocado. */
  cantidades: Record<string, number>;
  /** Con qué se elige si un sector tiene más de los que caben: varios, con comas; vacío, ningún activo. */
  criterio: string;
  incluir_indices: boolean;
  /** Activos del radar que entran además de los elegidos. */
  a_mano: string[];
  /** Los que se quitan de los elegidos, sin poner otro en su sitio. */
  excluidos: string[];
}

export interface PuntoSerie {
  time: number;
  value: number;
}

export interface VelaGrafico {
  time: number;
  open: number;
  high: number;
  low: number;
  close: number;
  volume: number;
}

export interface NivelVale {
  nombre: string;
  valor: number;
}

export interface ValeGrafico {
  /** Hacia dónde se mide sin ninguna operación abierta. */
  direccion: 'COMPRA' | 'VENTA';
  /** Los máximos y mínimos anteriores que contaban desde cada vela en la que cambian. */
  dias: { time: number; niveles: NivelVale[] }[];
  /** Los de hoy, para la vela en curso. */
  ahora: NivelVale[];
  /** A qué distancia pondría la app el Stop en cada vela. */
  stops: { time: number; compra: number | null; venta: number | null }[];
  /** El Stop que habría propuesto al entrar, en las abiertas que no tienen (por su id). */
  propuestos: Record<string, number>;
  /** El objetivo que pondría, en veces la distancia al Stop. */
  objetivo_r?: number | null;
}

export interface PosicionGrafico {
  direccion: string;
  ficticia: boolean;
  entrada: number | null;
  sl: number | null;
  tp: number | null;
  /** Riesgo por acción al entrar (con el Stop inicial): con él se mide la R. */
  riesgo_unitario?: number | null;
  /** Dólares que es 1 de la moneda en la que se paga (cruces de divisas). */
  cambio_usd?: number | null;
  id?: string;
  cantidad?: number | null;
  entrada_ts?: string;
  /** Marco en el que se abrió la operación. */
  marco?: string;
  /** Desde cuándo se mide: la entrada o, si añadiste acciones, la última compra. */
  desde_ts?: number;
  promediada?: boolean;
  /** El mejor precio que hubo desde entonces en cada tramo entre ventas, con las velas ya cerradas. */
  mejores?: { precio: number; time: number; solo_dia: boolean }[];
  /** Lo que ya vendiste (en una cerrada, también el cierre). */
  ventas?: { time: number; precio: number; cantidad: number }[];
  /** Cuándo la cerraste. */
  cerrada_ts?: number | null;
}

export interface PerfilVolumen {
  volumen: number[];
  centros: number[];
  i_poc: number;
  i_val: number;
  i_vah: number;
  poc: number | null;
  vah: number | null;
  val: number | null;
}

export interface PuntoVotosVela {
  time: number;
  est_long: number;
  est_short: number;
  ind_alc: number;
  ind_baj: number;
  alcistas: number;
  bajistas: number;
  lst_est_long: string;
  lst_est_short: string;
  lst_ind_alc: string;
  lst_ind_baj: string;
}

/** Lo que la vela en curso (o la 👻 fantasma) dibuja en el gráfico inferior. */
export interface InferiorVela {
  /** Lo negociado hasta ahora y lo estimado al cierre. */
  volumen: number;
  volumen_estimado: number;
  squeeze: number | null;
  squeeze_on: boolean | null;
  votos: PuntoVotosVela | null;
  conf: number | null;
  atr?: number | null;
  rvol?: number | null;
  fuerza?: number | null;
}

export interface ConfluenciaVelaResponse {
  periodo_ema: number;
  umbral: number;
  puntos: { time: number; conf: number; ema: number }[];
}

export interface AvisoGrafico {
  id: string;
  tipo: 'quiebre' | 'divergencia' | 'desaceleracion' | 'nivel_htf';
  clave: string;
  valor: string;
  ticker: string;
  marco: string;
  color: string;
  texto: string;
}

/** Lo recorrido en la última sesión, frente al ATR diario con el que empezó. */
export interface RecorridoDia {
  dia: string;
  es_hoy: boolean;
  /** Primera vela y final de esa sesión, en la hora del gráfico. */
  desde: number;
  hasta: number;
  maximo: number;
  minimo: number;
  atr_diario: number;
}

export interface GraficoResponse {
  disponible: boolean;
  motivo: string;
  ticker: string;
  marco: string;
  es_swing: boolean;
  datos_id: string | null;
  velas: VelaGrafico[];
  series: Partial<Record<'vwap' | 'vwap_sup' | 'vwap_inf' | 'ema9' | 'ema21' | 'supertrend_alcista' | 'supertrend_bajista' | 'squeeze_mom' | 'atr' | 'rvol' | 'fuerza', PuntoSerie[]>>;
  squeeze_on: { time: number; on: boolean }[];
  orb_high: number | null;
  orb_low: number | null;
  niveles_clave: { nombre: string; valor: number }[];
  niveles_htf: { tipo: string; nivel: number; marcos: string[] }[];
  niveles_htf_disponible: boolean;
  perfil: PerfilVolumen | null;
  posiciones: PosicionGrafico[];
  /** 📌 La última que cerraste en ese activo. */
  operacion_cerrada?: PosicionGrafico | null;
  /** ⚖️ Panel «¿Vale la pena?» (solo si se pide). */
  vale?: ValeGrafico | null;
  ultimo_cierre: number | null;
  ultima_alcista: boolean;
  cierre_vela_ms: number | null;
  recorrido?: RecorridoDia | null;
  votos?: PuntoVotosVela[];
  confluencia?: ConfluenciaVelaResponse | null;
  /** El umbral del veredicto de ese marco. */
  umbral_veredicto?: number | null;
  avisos?: AvisoGrafico[];
  sesiones_disponibles?: string[];
  horas_por_sesion?: Record<string, string[]>;
  rango_desde_ts?: number | null;
  rango_hasta_ts?: number | null;
  /** No hay velas en la ventana Desde/Hasta: se envían las últimas. */
  aviso_rango?: string;
  espacio_usd?: number | null;
  r_espacio?: number | null;
}

/** Pestaña 3️⃣: escáner de volumen y diagnóstico numérico (mismas filas, unidas por Ticker). */
export interface VolumenResponse {
  disponible: boolean;
  marco: string;
  motivo: string;
  datos_id: string | null;
  columnas_escaner: ColumnaRadar[];
  columnas_diagnostico: ColumnaRadar[];
  filas: FilaRadar[];
  umbral_espacio_pct: number;
  umbral_espacio_atr: number;
}

/** Pestaña 5️⃣: una señal registrada con su seguimiento actual. */
export interface SenalHistorial {
  id: string;
  fecha_ny: string;
  hora_ny: string;
  ticker: string;
  marco: string;
  veredicto: string;
  origen: string;
  precio_senal: number | null;
  precio_actual: number | null;
  var_pct: number | null;
  max_favor_pct: number | null;
  max_contra_pct: number | null;
  estado: string;
  confluencia: number | null;
  setup: string | null;
  regimen: string | null;
  espacio: string | null;
  objetivo_r: string | null;
  metodo_r: string | null;
  rvol: number | null;
  contexto_macro: string | null;
  ajustes_avanzados: string | null;
  operada: boolean;
  nota: string;
}

export interface SenalesResponse {
  disponible: boolean;
  motivo: string;
  grabacion_en_vivo: boolean;
  grabacion_retrospectiva?: boolean;
  velas_disponibles: boolean;
  filas: SenalHistorial[];
}

export interface DetalleSenal {
  id: string;
  etiqueta: string;
  con_snapshot: boolean;
  macro_activo: boolean;
  texto_macro: string;
  eventos: Record<string, string | number | boolean | null>[];
  texto_ajustes: string;
}

/** Pestaña 6️⃣: Posiciones y Diario. */
export interface MetricaPos {
  titulo: string;
  valor: string;
  /** Ganancia Neta, Ganancias y Pérdidas del Diario: % sobre el dinero invertido en todas las operaciones. */
  pct?: string | null;
  delta: string | null;
  delta_mala: boolean;
}

export interface CondicionesCierre {
  activa: boolean;
  marco_eval: string;
  accion: string;
  logica: 'O' | 'Y';
  en_desacelerando: boolean;
  en_neutral: boolean;
  en_senal_contraria: boolean;
  en_quiebre_brusco: boolean;
  usar_confluencia_min: boolean;
  confluencia_min: number;
  usar_impulso_min: boolean;
  impulso_min: number;
  solo_en_ganancia: boolean;
}

export interface NivelTrailingSl {
  id: string;
  etiqueta: string;
  sl: number;
  bloquea_ganancia: boolean;
  r_protegido: number | null;
  pnl_protegido_usd: number | null;
}

export interface AlertaSalidaPos {
  id: string;
  ticker: string;
  direccion: string;
  ficticia: boolean;
  evento_critico: string;
  nivel: 'error' | 'success' | 'warning';
  texto: string;
  motivo_sugerido: string;
  precio_sugerido: number;
  nivel_ignorar: 'SL' | 'TP' | 'AMBOS' | 'CONDICION';
  salida_ts_sugerido: string;
  ultima_vela_ts: string;
  /** Hasta qué vela vale «Mantener abierta»: en una condición, la del marco de la posición. */
  hasta_ts_ignorar?: string;
  nota_cierre: string | null;
  etiqueta_ignorar: string;
  ayuda_ignorar: string;
}

export interface DetallePosAbierta {
  id: string;
  ticker: string;
  direccion: 'LONG' | 'SHORT';
  ficticia: boolean;
  marco: string;
  setup: string;
  precio_entrada: number;
  precio_actual: number | null;
  sl: number | null;
  tp: number | null;
  cantidad: number;
  nota: string;
  en_breakeven: boolean;
  entrada_ts: string;
  ultima_vela_ts: string;
  sl_tocado_ts: string;
  tp_tocado_ts: string;
  pnl_usd: number | null;
  r_actual: number | null;
  inversion_usd: number | null;
  cambio_usd?: number | null;
  riesgo_abierto_usd: number | null;
  veredicto_motor: string;
  confluencia_motor: number | null;
  impulso_motor: string;
  impulso_pct_motor: number | null;
  condicion_activa: boolean;
  condicion_marco: string;
  condicion_resumen: string;
  condicion_cumplida: boolean;
  condiciones_cierre: CondicionesCierre;
  etiqueta_selector: string;
  en_ganancia: boolean;
  puede_be: boolean;
  help_be: string;
  marco_trailing: string;
  niveles_trailing: NivelTrailingSl[];
  /** 🪜🏁 Estado del plan de entrada y salida (el mismo de las tarjetas del modo básico). */
  plan?: PosicionBasico | null;
  /** 💾 Portafolio guardado del que es; vacío, de ninguno. */
  /** ⚖️ Apalancamiento con el que se abrió (1 = sin apalancar). */
  apalancamiento?: number;
  /** 💸 La comisión de entrada que aún no se ha cobrado (USD). */
  comision?: number;
  portafolio_id?: string;
}

/** 💾 Un portafolio guardado que se puede elegir para una posición. */
export interface PortafolioElegible {
  id: string;
  etiqueta: string;
  objetivo: string;
  marco: string;
  /** Lo que queda por invertir de su capital; null si no se sabe. */
  libre?: number | null;
  activos: { ticker: string; venta: boolean }[];
}

export interface DetallePosCerrada {
  id: string;
  ticker: string;
  direccion: string;
  ficticia: boolean;
  motivo_cierre: string;
  nota: string;
  salida_ts: string;
  /** Hora de entrada (NY), para no dejar poner la salida antes. */
  entrada_ts?: string;
  pnl_usd_realizado: number | null;
  precio_entrada?: number | null;
  precio_salida?: number | null;
  /** 💰 Capital de la cuenta que había al cerrar (solo reales). */
  capital_cierre?: number | null;
  /** 💸 Comisiones que se restaron: la parte de la de apertura y la de cierre (USD). */
  comision?: number;
  comision_cierre?: number;
  /** ⚖️ ×N con el que se abrió (1, sin apalancar). */
  apalancamiento?: number;
  /** Con portafolio guardado no se puede apalancar. */
  portafolio_id?: string | null;
  etiqueta_selector: string;
}

export interface FilaPosAbierta {
  id: string;
  fila: Record<string, string | number | null>;
  estilos: Record<string, string>;
  detalle?: DetallePosAbierta;
}

export interface FilaPosCerrada {
  id: string;
  fila: Record<string, string | number | null>;
  estilos: Record<string, string>;
  detalle?: DetallePosCerrada;
}

export interface FilaPos {
  id: string;
  fila: Record<string, string | number | null>;
  estilos: Record<string, string>;
}

/** 🏁 Un portafolio guardado ya cerrado, en el Diario. `hasta`: su última venta. Sin operaciones en el Diario, lo que sale de
 * ellas es null y `hasta` es el día en que se cerró. */
export interface PortafolioCerrado {
  id: string;
  nombre: string;
  cerrado: string;
  desde: string | null;
  hasta: string;
  dias: number | null;
  capital: number | null;
  ganancia: number | null;
  operaciones: number;
  ganadoras: number;
  perdedoras: number;
}

export interface FiltrosDiario {
  periodo: string;
  desde: string;
  hasta: string;
  /** Qué activos se ven (`ALCANCES_DIARIO`): `tickers` y `sectores` solo cuentan con el suyo elegido. */
  alcance: string;
  tickers: string[];
  sectores: string[];
  motivos: string[];
  /** 💾 Id de un portafolio guardado, «ninguno» (las que no son de ninguno) o '' (todas). */
  portafolio: string;
  tipo: string;
  /** 🏁 Vista de portafolios: también las operaciones cerradas suyas que se borraron del Diario (su `memoria`). */
  memoria?: boolean;
}

export interface ParamsRiesgoPos {
  capital: number;
  riesgo_pct: number;
  exposicion_max_pct: number;
  permitir_fraccionadas: boolean;
  gestion_riesgo_activa: boolean;
  apalancamiento_divisas?: number;
  /** Dólares que vale 1 de cada moneda conocida. */
  cambios_usd?: Record<string, number>;
  desaceleracion_activa: boolean;
  horario_extendido: boolean;
  capital_disponible_real: number;
  capital_disponible_ficticia: number;
}

export interface InfoEodPos {
  en_ventana: boolean;
  n_intradia: number;
  n_cerrables: number;
  n_total: number;
  n_ficticias: number;
  solo_ficticias_replay?: boolean;
  pnl_estimado: number;
  pnl_estimado_txt: string;
  sin_precio: string[];
  /** Las de portafolios guardados, que este cierre no toca. */
  n_portafolio?: number;
}

export interface HorarioMercadoPos {
  en_horario_regular: boolean;
  es_fin_de_semana: boolean;
  hora_ny_txt: string;
  motivo: string;
  ultimo_dia_habil: string;
  fecha_default: string;
  hora_default: string;
  /** Días que la bolsa no abre y, en los cierres tempranos, su hora («2026-12-24» → «13:00»). */
  festivos?: string[];
  cierres?: Record<string, string>;
}

export interface LimiteDiarioPos {
  activo: boolean;
  alcanzado: boolean;
  alerta_preventiva: boolean;
  motivos: string[];
  pausa_activa?: boolean;
  pausa_texto?: string;
}

/** 📉 Lo que cambiarían tus posiciones si el SPY cae `caida` %: las reales o, si no hay ninguna, las ficticias. */
export interface CaidaMercado {
  ficticias?: boolean;
  caida: number;
  usd: number;
  filas: { ticker: string; beta: number; usd: number }[];
  /** Con poco historial: no cuentan. */
  sin_datos: string[];
  /** Grupos que se mueven muy parecido y qué % de lo abierto suman. */
  parecidas: { tickers: string[]; peso: number }[];
}

/** 🎲 Resultado medio por operación con su margen de error al 95 %. */
export interface VentajaDiario {
  unidad: 'R' | '%';
  media: number;
  margen: number | null;
  estado: 'faltan' | 'suerte' | 'ventaja' | 'pierde';
  faltan: number;
}

export interface VistaPosiciones {
  marco: string;
  modo_replay?: boolean;
  replay_operaciones_ficticias?: boolean;
  replay_ts_iso?: string;
  gestion_riesgo_activa: boolean;
  params_riesgo?: ParamsRiesgoPos;
  condiciones_cierre_default?: CondicionesCierre;
  limite_diario?: LimiteDiarioPos;
  horario_mercado?: HorarioMercadoPos;
  motivos_cierre_validos?: string[];
  marcos_condicion?: string[];
  tickers_radar?: { ticker: string; veredicto: string }[];
  tickers_cache?: string[];
  titulo_alertas: string | null;
  alertas: AlertaSalidaPos[];
  avisos_salida?: AvisoSalidaEscalonada[];
  avisos_parte?: AvisoParteEntrada[];
  kpis: MetricaPos[];
  /** Solo con el marco global en 4h, 1D o 1W, fuera del Replay y con posiciones abiertas. */
  caida_mercado?: CaidaMercado | null;
  /** 💾 Los que se pueden elegir al crear o editar una posición. */
  portafolios?: PortafolioElegible[];
  abiertas: FilaPosAbierta[];
  /** Lo del último borrado que aún se puede devolver, para el botón «Deshacer borrado». */
  borrado_deshacer?: string | null;
  aviso_eod: string | null;
  eod?: InfoEodPos;
  diario: {
    total: number;
    n_filtradas: number;
    rango_txt: string;
    rango_invertido: boolean;
    fecha_min: string;
    fecha_max: string;
    ganancia_bruta: string;
    perdida_bruta: string;
    ganancia_neta: string;
    metricas: MetricaPos[];
    /** Con `capital`, cada punto es el capital que dejó ese cierre y `acumulado_pct`, lo que creció la cuenta hasta él. */
    curva: {
      etiqueta: string;
      acumulado: number;
      acumulado_pct?: string;
      capital?: number;
      /** Lo que tendrías con ese dinero en el SPY (fuera del Replay y sin filtros que dejen cierres fuera). */
      spy?: number;
      /** Día de cierre (AAAA-MM-DD). */
      fecha?: string;
      detalle: string;
      /** 💵 Punto de un depósito, retiro o corrección (o un cambio del capital del portafolio): lo que movió el capital. */
      movimiento?: number;
    }[];
    /** 💰 Capital de la cuenta en el periodo; null al ver solo ficticias. */
    capital?: CapitalDiario | null;
    filas: FilaPosCerrada[];
    setups: { fila: Record<string, string | number | null>; estilos: Record<string, string> }[];
    /** 📊 Análisis del diario (nucleo/diario_metricas.py); null si no se pudo calcular. */
    estadisticas?: EstadisticasDiario | null;
    opciones_tickers: string[];
    opciones_motivos: string[];
    opciones_sectores?: string[];
    opciones_portafolios?: { value: string; label: string }[];
    portafolios_cerrados?: PortafolioCerrado[];
    favoritos: string[];
  };
}

export interface PlanRadarResponse {
  plan: {
    ticker: string;
    direccion: 'LONG' | 'SHORT';
    precio_entrada: number;
    cantidad: number;
    sl: number;
    tp: number;
    setup: string;
    marco: string;
    veredicto: string;
    confluencia: number | null;
    entrada_ts: string;
  };
  /** 🪜 Entrada por partes de la señal repartida sobre `plan.cantidad`; null si vas contra la señal o no hay. */
  plan_entrada?: PlanEntradaRadar | null;
  /** El ajuste «Entrar por partes» de 💼 Gestión de Riesgo; apagado, el formulario no habla de partes. */
  entrada_por_partes?: boolean;
  capital_disponible: number;
  tope_exposicion: number;
  cambio_usd?: number | null;
  apalancamiento_divisas?: number;
}

export interface PlanEntradaRadar {
  partes: number;
  motivos: string[];
  /** false: «Entrar por partes» está apagado, así que es todo de una vez aunque haya motivos. */
  por_partes?: boolean;
  tramos: { parte: number; tipo: string; pct: number; acciones: number; precio: number; cuando: string }[];
}

export interface CalculoTamanoResponse {
  cantidad: number;
  inversion_real: number;
  sobrante_usd: number;
  solo_enteras: boolean;
  error: string | null;
  caption: string | null;
}

export interface NuevaPosicionPayload {
  origen?: 'radar' | 'manual' | 'basico';
  /** ⚖️ Apalancamiento de esta operación (×1 a ×1000): solo retiene el margen. Al promediar no cuenta. */
  apalancamiento?: number | null;
  ticker: string;
  direccion: 'LONG' | 'SHORT';
  precio_entrada: number;
  cantidad?: number | null;
  monto_usd?: number | null;
  sl?: number | null;
  tp?: number | null;
  marco?: string;
  setup?: string;
  entrada_ts?: string | null;
  nota?: string;
  ficticia?: boolean;
  condiciones_cierre?: CondicionesCierre | null;
  promediar_pos_id?: string | null;
  /** 💾 Portafolio guardado del que es (solo en una posición nueva y real). */
  portafolio_id?: string | null;
  ignorar_limites_riesgo?: boolean;
  permitir_fuera_mercado?: boolean;
  permitir_duplicado?: boolean;
  validar_ticker_mercado?: boolean;
  /** 🪜 «✅ Entré» desde una tarjeta: plan de entrada escalonada (posición nueva). */
  plan_entrada?: unknown;
  /** 🪜 Parte del plan que se confirma al promediar. */
  parte_plan?: number | null;
  /** Al promediar: `sl` y `tp` pasan a ser los de la posición. */
  cambia_niveles?: boolean;
  /** 💸 Lo que cobró el bróker por esta compra (USD): se resta del resultado al cerrar. */
  comision?: number | null;
  /** 🏁 «✅ Entré»: si el plan que se veía salía por partes; sin él, el servidor usa el ajuste de ahora. */
  salida_por_partes?: boolean;
  /** Al promediar, acciones que tenía la posición en pantalla: si ya no son esas, el servidor no la suma (409). */
  tenia?: number | null;
}

export interface EditarPosicionAbiertaPayload {
  precio_entrada?: number;
  sl?: number | null;
  tp?: number | null;
  cantidad?: number;
  nota?: string;
  en_breakeven?: boolean;
  condiciones_cierre?: CondicionesCierre;
  /** 💾 Portafolio guardado del que es; null, de ninguno. */
  portafolio_id?: string | null;
  ignorar_limites_riesgo?: boolean;
  ts_referencia?: string | null;
  /** Último precio en pantalla: un Stop nuevo que ya haya pasado no se acepta. */
  precio_actual_ref?: number | null;
  /** El Stop anterior estaba mal escrito: el +1R se mide desde el nuevo. */
  corrige_sl_inicial?: boolean;
  /** 💸 La comisión de entrada que aún no se ha cobrado (USD; 0, ninguna). */
  comision?: number;
  /** ⚖️ Corregido: solo cambia el capital que retiene. */
  apalancamiento?: number;
  /** Fecha y hora de entrada corregidas, en hora de Nueva York («AAAA-MM-DDTHH:MM»). */
  entrada_ts?: string;
  /** Al cambiar la cantidad, las acciones que había en pantalla. */
  tenia?: number;
}

export interface RespuestaAccionPos {
  mensaje: string;
  /** Lo que se acaba de borrar se puede devolver. */
  deshacer?: boolean;
  /** Al editar una operación cerrada: cómo ha quedado. */
  detalle?: DetallePosCerrada;
  [k: string]: unknown;
}

export interface PresetItem {
  nombre: string;
  secciones: string[];
  actualizado_en: string;
  ntfy_tema_incluido_y_omitido: boolean;
  datos: Record<string, unknown>;
}

export interface PresetsResponse {
  total: number;
  secciones_disponibles: Record<string, string>;
  presets: PresetItem[];
  puede_deshacer?: boolean;
  deshacer_etiqueta?: string;
  condiciones_cierre_actual?: CondicionesCierre;
}

export interface AplicarPresetsResponse {
  ok: boolean;
  aplicados: string[];
  marco: string;
  secciones: string[];
  secciones_solapadas: string[];
  claves: string[];
  motor_avisado: boolean;
  mensaje: string;
}

/** Una parte del archivo exportado (operaciones, ajustes, señales…) y qué cambiaría aquí al importarla. */
export interface ParteImportable {
  id: string;
  etiqueta: string;
  detalle: string;
  cambia: boolean;
  /** Si viene marcada. */
  propuesta: boolean;
  /** Solo activos y favoritos: qué pasaría al añadirlos a los de aquí y al reemplazarlos. */
  modos?: ModosImportar;
  /** Solo favoritos: lo mismo si además se traen los activos, según cómo (solo se guardan los que están en el Radar). */
  con_activos?: Record<ModoActivos, ModosImportar>;
  /** Solo operaciones: lo que ganaron o perdieron las cerradas que entran. */
  suma?: number;
  /** Solo operaciones: cuántas de las que llegarían son de los portafolios que trae el archivo. */
  enlazadas?: number;
  /** 🏁 Cuántos de esos portafolios están cerrados: van siempre enteros. */
  cerrados?: number;
}

export type ModoActivos = 'anadir' | 'reemplazar';

/** `sin_favoritos`: los de aquí que dejarían de ser favoritos al salir del Radar, si no se traen los del archivo. */
export type ModosImportar = Record<ModoActivos, { detalle: string; cambia: boolean; sin_favoritos?: string }>;

/** Una parte que se puede exportar: cuánto hay y cuánto ocuparía en el archivo. */
export type PeriodoExportar = 'todo' | '1a' | '3m';

export interface ParteExportable {
  id: string;
  etiqueta: string;
  detalle: string;
  bytes: number;
  /** Solo operaciones: cuántas son de algún portafolio guardado. */
  enlazadas?: number;
  /** 🏁 Cuántos de esos portafolios están cerrados: van siempre enteros. */
  cerrados?: number;
  /** Señales, notificaciones y análisis de la IA: lo mismo según desde cuándo se exporten. */
  periodos?: Record<PeriodoExportar, { detalle: string; bytes: number }>;
}

/** La última importación, si aún se puede deshacer. */
export interface PorDeshacer {
  desde: string;
  partes: string;
}

export interface AnalisisImportacion {
  exportado: string;
  /** Si trae datos dañados que no se pueden traer; vacío si no. */
  aviso: string;
  /** El de ahora y si se propone sumarle lo que ganaron o perdieron las operaciones que entran. */
  capital: { actual: number; sumar: boolean };
  secciones: ParteImportable[];
  deshacer: PorDeshacer | null;
}

export interface ResultadoImportacion {
  mensaje: string;
  deshacer: PorDeshacer | null;
  recargando_velas: boolean;
}

export interface BinCalibracion {
  rango: string;
  lo: number;
  hi: number;
  n: number;
  exitos: number;
  tasa_empirica_pct?: number;
  prob_emp_pct?: number;
  prob_calibrada_pct: number;
  ic_inf_pct: number;
  ic_sup_pct: number;
  score_medio: number;
}

export interface CalibracionResponse {
  marco: string;
  solo_marco: boolean;
  fuente: string;
  objetivo_r: number;
  etiqueta_r: string;
  metodo_sl: string;
  metodo_sl_corto: string;
  gestion_riesgo_activa: boolean;
  equilibrio_pct: number;
  suficiente: boolean;
  min_muestras: number;
  n_total: number;
  exitos_total: number;
  tasa_base_pct: number | null;
  bins: BinCalibracion[];
  activos_disponibles: string[];
  conteo_activos: Record<string, number>;
  conteo_veredictos: Record<string, number>;
  sl_cfg?: Record<string, unknown>;
  ajustes_disponibles?: { valor: string; etiqueta: string; es_actual: boolean }[];
  configs_1r_grabadas?: { clave: string; etiqueta: string; sl_cfg: Record<string, unknown> }[];
  velas_disponibles: boolean;
  n_velas_resueltas: number;
  excluidas_config: Record<string, number>;
  config_mezcladas?: boolean;
  prob_ajuste_factores?: boolean;
  factores?: FactoresCalibracion;
}

/** Acierto por tramo de un factor de contexto frente a la probabilidad base. */
export interface TramoFactor {
  tramo: string;
  n: number;
  exitos: number;
  tasa_pct: number;
  pred_media_pct: number | null;
  diferencia_pct: number | null;
  ic_inf_pct: number;
  ic_sup_pct: number;
  muestra_suficiente: boolean;
}

export interface ModeloFactoresDireccion {
  n: number;
  valido: boolean;
  motivo: string;
  n_entrenamiento?: number | null;
  n_validacion?: number | null;
  brier_base?: number | null;
  brier_ajustado?: number | null;
  mejora_pct?: number | null;
  efectos: { factor: string; tramo: string; puntos_aprox: number }[];
}

/** Ajuste de Prob. Éxito por factores: diagnóstico (fase 1) y modelo combinado validado (fases 2–3). */
export interface FactoresCalibracion {
  diagnostico: { factor: string; nombre: string; tramos: TramoFactor[] }[];
  modelo: Record<string, ModeloFactoresDireccion>;
  reglas: {
    umbral_vwap_atr: number;
    umbral_spy_atr: number;
    rvol_bajo: number;
    rvol_alto: number;
    tope_pts: number;
    min_muestras_tramo: number;
    min_muestras_modelo: number;
    fraccion_validacion: number;
    referencias?: Record<string, string>;
  };
}

export interface PreMarketResponse {
  ok: boolean;
  universo_modo: string;
  hora_ny: string;
  horario_extendido: boolean;
  modo_replay?: boolean;
  n_universo: number;
  tickers_radar?: string[];
  columnas: ColumnaRadar[];
  filas: FilaRadar[];
  sin_velas_extra: string[];
  motivo: string;
}

export interface EstadoGlobalResponse {
  hora_ny: string;
  marco: string;
  auto_refresh: boolean;
  sync_buffer_seg: number;
  sync_intervalo_seg?: number;
  ultima_vela?: string;
  mercado_abierto?: boolean;
  datos_retrasados?: boolean;
  desfase_velas_5m?: number;
  macro_txt?: string;
  modo_replay: boolean;
  replay_ts_iso: string;
  replay_operaciones_ficticias?: boolean;
  grabar_activo?: boolean;
  grabar_retro_activo?: boolean;
  grabar_resumen?: string;
  trabajo_retro_en_curso?: boolean;
  pos_reales_abiertas_n?: number;
  pos_reales_abiertas_tickers?: string[];
  pos_ficticias_abiertas_n?: number;
  aviso_macro?: string;
  aviso_macro_auto?: string;
  motor: { activo: boolean; sano: boolean; motivo: string };
  descargado_en: number | null;
  tickers_sin_datos: string[];
  limite_diario: {
    activo?: boolean;
    alcanzado?: boolean;
    alerta_preventiva?: boolean;
    pct_consumido?: number;
    perdida_hoy_usd?: number;
    restante_usd?: number;
    motivos?: string[];
    pausa_activa?: boolean;
    pausa_texto?: string;
  };
  alertas_posiciones: string[];
  avisos_riesgo: string[];
}

export interface TrabajoRetro {
  id?: string;
  estado: 'pendiente' | 'preparando' | 'en_curso' | 'completado' | 'cancelado' | 'error' | string;
  marco?: string;
  desde_ts_iso?: string;
  hasta_ts_iso?: string | null;
  etiqueta_destino?: string;
  ultimo_ts_iso?: string | null;
  velas_total?: number | null;
  velas_hechas?: number;
  senales_nuevas?: number;
  en_motor?: boolean;
  error?: string;
  inicio_epoch?: number;
  fin_epoch?: number;
}

/** Lo que se puede elegir para grabar del pasado. `primeras`: la primera vela de cada marco marcado. */
export interface VelasParaGrabar {
  es_intradia: boolean;
  instantes_iso: string[];
  fechas_disponibles: string[];
  horas_por_fecha: Record<string, string[]>;
  primeras: Record<string, string>;
}

export interface EstadoReplayResponse {
  marco: string;
  es_intradia: boolean;
  modo_replay: boolean;
  replay_ts_iso: string;
  replay_operaciones_ficticias: boolean;
  grabar_retro_activo?: boolean;
  retro_inicio_ts_iso?: string;
  retro_max_ts_iso?: string;
  retro_fin_ts_iso?: string;
  retro_volver_vivo?: boolean;
  fecha_actual: string;
  hora_actual: string;
  indice_actual: number;
  total_instantes: number;
  instantes_iso: string[];
  fechas_disponibles: string[];
  horas_por_fecha: Record<string, string[]>;
  salto_velas: number;
  etiqueta_salto: string;
  grabar_retro_alcance: string;
  grabar_retro_tickers: string[];
  grabar_retro_sectores?: string[];
  grabar_retro_direccion: string;
  n_senales_guardadas: number;
  en_curso: boolean;
  marcos_en_curso?: string[];
  trabajo_retro: TrabajoRetro | null;
  trabajos_retro?: TrabajoRetro[];
}

export interface IniciarRetroResponse {
  ok: boolean;
  iniciado: boolean;
  marcos?: string[];
  velas_estimadas: number;
  velas_por_marco?: Record<string, number>;
  etiqueta_destino: string;
  omitidos_en_curso?: string[];
  trabajo_retro: TrabajoRetro | null;
  trabajos_retro?: TrabajoRetro[];
}

/** Fila de un grupo del 📊 Análisis del diario (hora, día, dirección…). */
export interface GrupoDiario {
  grupo: string;
  n: number;
  ganadoras: number;
  perdedoras: number;
  win_rate: number | null;
  pnl_total: number;
  expectativa_usd: number | null;
  expectativa_r: number | null;
  n_con_r: number;
  fiabilidad: string;
  ventaja?: VentajaDiario | null;
  prob_media?: number;
  pct_llego_1r?: number | null;
  ev_medio?: number | null;
}

export interface ExcursionDiario {
  id: string;
  ticker: string;
  salida: string;
  mfe_usd_accion: number;
  mae_usd_accion: number;
  mfe_pct: number;
  mae_pct: number;
  mfe_r: number | null;
  mae_r: number | null;
  resultado_r: number | null;
  dejado_usd: number | null;
  pnl_usd: number | null;
}

export interface CapitalDiario {
  valor: string;
  pct: string | null;
  crece: number | null;
  /** Los filtros dejan fuera cierres reales del periodo: el % y la curva son solo los de las operaciones a la vista. */
  parcial?: boolean;
  detalle: string;
  /** 📉 Lo que llevas de más o de menos que en el SPY. */
  spy?: { diferencia: number; detalle: string } | null;
  /** Cierres anteriores a que la app guardara el capital: se pregunta una sola vez. */
  pendiente: { n: number; capital: number; ticker: string; pnl: number } | null;
}

export interface EstadisticasDiario {
  min_fiables: number;
  totales: {
    n: number;
    pocas_operaciones: boolean;
    expectativa_usd: number | null;
    /** % sobre el dinero invertido (de todas, de las ganadoras y de las perdedoras). */
    expectativa_pct?: number | null;
    ganancia_media_pct?: number | null;
    perdida_media_pct?: number | null;
    expectativa_r: number | null;
    n_con_r: number;
    ganancia_media: number | null;
    perdida_media: number | null;
    payoff: number | null;
    drawdown: { usd: number; pct: number | null; fecha: string };
    rachas: { ganadoras: number; perdedoras: number };
    duracion_ganadoras_min: number | null;
    duracion_perdedoras_min: number | null;
    pct_con_sl: number | null;
    n_con_sl: number;
    ventaja?: VentajaDiario | null;
  };
  grupos: Record<'hora' | 'dia' | 'direccion' | 'marco' | 'activo' | 'cierre' | 'stop', GrupoDiario[]>;
  senal: { n_con_dato: number; n_sin_dato: number; por_prob: GrupoDiario[]; por_ev: GrupoDiario[] };
  mfe_mae: {
    n_con_velas: number;
    n_sin_velas: number;
    mfe_pct_medio?: number | null;
    mae_pct_medio?: number | null;
    mfe_r_medio?: number | null;
    mae_r_medio?: number | null;
    dejado_usd_total?: number;
    pct_devueltas?: number | null;
    n_devueltas?: number;
    filas: ExcursionDiario[];
  };
}

/** 🧪 Laboratorio de filtros (pestaña 5️⃣). */
export interface FiltrosLaboratorio {
  direccion: 'AMBAS' | 'COMPRA' | 'VENTA';
  conf_min: number;
  prob_min: number;
  activos: string[];
  tramos: Record<string, string[]>;
}

export interface EstadisticasLaboratorio {
  n: number;
  ganadas: number;
  perdidas: number;
  pct_acierto: number | null;
  ic_inf: number | null;
  ic_sup: number | null;
  exp_r: number | null;
  total_r: number;
  peor_racha: number;
  max_caida_r: number;
  factor_beneficio: number | null;
}

export interface TramoLaboratorio {
  tramo: string;
  nombre: string;
  incluido: boolean;
  n: number;
  pct_acierto: number | null;
  exp_r: number | null;
  total_r: number;
}

export interface LaboratorioResponse {
  marco: string;
  fuente: 'combinado' | 'historial' | 'velas';
  etiqueta_r: string;
  metodo_sl_corto: string;
  velas_disponibles: boolean;
  n_historial: number;
  n_velas: number;
  min_muestra_fiable: number;
  objetivo_r: number;
  equilibrio_pct: number;
  filtros: FiltrosLaboratorio;
  hay_filtros: boolean;
  todas: EstadisticasLaboratorio;
  filtradas: EstadisticasLaboratorio;
  conclusion: string;
  desglose: Record<string, TramoLaboratorio[]>;
  nombres_factor: Record<string, string>;
  nombres_tramo: Record<string, Record<string, string>>;
  activos: { ticker: string; n: number }[];
}

/** Salida escalonada: posición que llegó a +1R (6️⃣ Posiciones). */
export interface AvisoSalidaEscalonada {
  id: string;
  ticker: string;
  direccion: string;
  ficticia: boolean;
  texto: string;
  r_actual: number | null;
  precio_actual: number | null;
  precio_entrada: number;
  cantidad: number;
  acciones_vender: number;
  partes: number;
  /** Paso de la salida: «1R» (vender y Stop a breakeven) o «2R» (segunda venta y Stop a +1R). */
  nivel?: '1R' | '2R';
  /** R en la que toca la segunda venta (+2R con objetivo +3R, +5.5R con +10R). */
  r_aviso?: number;
  nuevo_sl?: number | null;
  ultima_vela_ts: string;
}

/** 🪜 Parte de una entrada escalonada guardada en la posición. */
export interface ParteEntradaPos {
  parte: number;
  tipo: 'ahora' | 'retroceso' | 'confirmacion';
  pct: number;
  acciones: number;
  precio: number | null;
  cuando: string;
  estado: 'entrada' | 'descartada' | 'lista' | 'esperando' | 'caducada';
  texto?: string;
  /** Caben menos acciones de las del plan en tu riesgo máximo con el Stop de la posición (`del_plan`: las del plan). */
  por_riesgo?: boolean;
  del_plan?: number;
}

/** 🪜 Modo básico: posición abierta de un activo y su siguiente parte (si ya toca). */
/** 🏁 Tramo del plan de salida de una posición abierta, con lo que ya se hizo. */
export interface TramoSalidaPos {
  parte: number;
  r: number;
  precio: number;
  cuando: string;
  /** Acciones que faltan por cerrar en este tramo. */
  acciones: number;
  /** Acciones ya cerradas en este tramo. */
  cerradas: number;
  /** «omitida»: subiste el Stop sin cerrar esa parte. */
  estado: 'hecha' | 'omitida' | 'pendiente';
  stop_despues: number | null;
  stop_despues_texto: string;
  stop_hecho: boolean;
}

export interface PosicionBasico {
  id: string;
  ticker: string;
  direccion: 'COMPRA' | 'VENTA';
  ficticia: boolean;
  cantidad: number;
  precio_entrada: number;
  en_curso_texto: string;
  partes: number;
  /** Acciones compradas en total y total del plan de entrada (si lo tiene). */
  compradas?: number | null;
  total?: number | null;
  sl?: number | null;
  tp?: number | null;
  pnl_usd?: number | null;
  r_actual?: number | null;
  precio_actual?: number | null;
  /** Marco en el que la abriste y si es de un portafolio guardado. */
  marco?: string;
  de_portafolio?: boolean;
  /** false: no ofrecer «+ Añadir acciones» (Stop u objetivo tocado, tras +1R o señal en contra). */
  puede_anadir?: boolean;
  /** Solo en la web: las posiciones sumadas del mismo activo y dirección (la del plan, primero) y cuántas. */
  suyas?: PosicionBasico[];
  grupo?: number;
  /** 🛡️ Instrucción de +1R (vender parte y Stop a breakeven), si ya toca. */
  aviso_1r?: string | null;
  /** 🛡️ Segunda venta de una salida en 3 partes («Llegó a +2R. …», con Stop a +1R), si ya toca. */
  aviso_2r?: string | null;
  /** 🏁 Plan de salida calculado con tu precio medio, tu Stop y tus acciones. */
  salida?: { partes: number; tramos: TramoSalidaPos[]; sin_objetivo?: boolean } | null;
  siguiente: ParteEntradaPos | null;
}

/** 🪜 6️⃣ Posiciones: parte del plan de entrada que ya toca. */
export interface AvisoParteEntrada {
  id: string;
  ticker: string;
  direccion: string;
  ficticia: boolean;
  parte: number;
  partes: number;
  acciones: number;
  /** Acciones de la posición ahora: evita sumar dos veces la misma parte. */
  tenia?: number;
  sl?: number | null;
  precio: number | null;
  texto: string;
}

/** 💵 Un depósito o retiro de la cuenta, hecho desde 💼 Gestión de Riesgo. */
export interface MovimientoCapital {
  id: string;
  ts: string;
  tipo: 'deposito' | 'retiro' | 'ajuste' | 'reinicio';
  monto: number;
  /** Un ajuste o un reinicio que bajó el capital. */
  baja?: boolean;
  /** 🔄 Un reinicio: con cuánto empezó la cuenta de nuevo. */
  capital?: number;
  /** 🔄 Un reinicio desde un momento del pasado (`ts` es cuándo se hizo). */
  desde?: string;
  nota: string;
  antes?: number;
  despues?: number;
  /** 📝 Apuntado después: ya estaba en el capital, así que ni apuntarlo ni borrarlo lo mueve. */
  apuntado?: boolean;
}

/** 📝 Un cambio del capital que no explica ninguna operación ni movimiento apuntado (el «⚖️ Ajuste» de la curva). */
export interface CapitalSinApuntar {
  /** Hora del cierre anterior: identifica el hueco al apuntarlo. */
  desde: string;
  /** Hora del cierre siguiente, o null tras el último (hasta el capital de ahora). */
  hasta: string | null;
  /** Lo que falta por explicar, con signo. */
  monto: number;
  fecha: string;
}

export interface MovimientosCapitalResponse {
  movimientos: MovimientoCapital[];
  capital: number;
  /** 🏁 Con cuánto empezó la cuenta: el «Inicio» de la curva del Diario sin filtros. */
  inicial?: number;
  /** 🔄 El último reinicio de la cuenta: desde él cuentan la curva y la tarjeta «Capital» del Diario. */
  reinicio?: MovimientoCapital | null;
  /** 🔄 Con `?en=`: el capital que había en ese momento. */
  capital_en?: number;
  /** 🔄 Lo que cambió la cuenta desde ese momento (cierres y movimientos): con un reinicio desde ahí con X, el de ahora queda en X más esto. */
  despues_de?: number;
  /** 🔄🗑️ Lo que se borró al reiniciar con «Borrar todo lo de antes»; `con_abiertas`, los portafolios que se quedaron. */
  borrado?: { operaciones: number; movimientos: number; portafolios: number; con_abiertas: string[] };
  sin_apuntar?: CapitalSinApuntar[];
  ok?: boolean;
}

export interface AciertosIA {
  a_favor: { objetivo: number; stop: number };
  dudosa: { objetivo: number; stop: number };
  en_contra: { objetivo: number; stop: number };
}

/** 🤖 `cuenta`: de quién se gasta. La clave nunca llega a la web. */
export interface EstadoIA {
  activada: boolean;
  tope: number;
  gastado: number;
  modelo: string;
  cuenta: 'propia' | 'equipo' | 'ninguna' | 'danada';
  aciertos: AciertosIA;
}

/** 📷 Una orden leída de la captura del bróker: null o vacío lo que no se ve. */
export interface OrdenLeida {
  ticker: string;
  clase: 'bolsa' | 'cripto' | 'divisa' | 'indice' | 'materia' | 'opcion' | 'otro';
  lado: 'compra' | 'venta' | 'no_se_ve';
  efecto: 'abre' | 'cierra' | 'no_se_ve';
  estado: 'ejecutada' | 'pendiente' | 'cancelada' | 'no_se_ve';
  unidad: 'unidades' | 'lotes';
  precio: number | null;
  cantidad: number | null;
  importe: number | null;
  stop: number | null;
  objetivo: number | null;
  comision: number | null;
  apalancamiento: number | null;
  moneda: string;
  fecha: string;
  hora: string;
  /** «NY», un desfase («+02:00») o vacía si la imagen no lo dice. */
  zona: string;
}

export interface AnalisisIA {
  id: number;
  creado: number;
  tipo: 'entrada' | 'posicion' | 'diario' | 'comparar';
  /** En una comparación, todos: «ORCL,SNDK». */
  ticker: string;
  marco: string;
  direccion: string;
  motivo: string;
  a_fondo: boolean;
  respuesta: {
    resumen: string;
    conclusion?: 'a_favor' | 'dudosa' | 'en_contra';
    seguridad?: 'baja' | 'media' | 'alta';
    razones?: string[];
    en_contra?: string;
    invalida?: string;
    falta?: string[];
    bien?: string[];
    se_repite?: string[];
    corregir?: string[];
    /** De una comparación. */
    mejor?: string;
    orden?: { activo: string; direccion: 'LONG' | 'SHORT'; conclusion?: 'a_favor' | 'dudosa' | 'en_contra'; motivo: string }[];
    aviso?: string;
    /** Los que no entraron en «orden»: con más de 10 solo vienen los mejores. */
    demas?: { activo: string; direccion: 'LONG' | 'SHORT' }[];
    sin_datos?: string[];
  };
  /** Lo que se envió a Claude. */
  datos: Record<string, unknown>;
  dialogo: { quien: 'yo' | 'ia'; texto: string }[];
  seguimiento: { precio?: number | null; pct?: number; resultado?: 'abierto' | 'objetivo' | 'stop' };
  tu_operacion?: { estado: 'abierta' | 'cerrada'; pct: number | null } | null;
  modelo: string;
  coste: number;
}

export interface RespuestaAnalisisIA {
  analisis: AnalisisIA;
  /** Ya se había pagado el mismo análisis con las mismas velas. */
  repetido: boolean;
  estado: EstadoIA;
}

export interface HistorialIA {
  analisis: AnalisisIA[];
  total: number;
  /** Todos los activos del historial, sea cual sea el filtro. */
  activos: string[];
  estado: EstadoIA;
}
