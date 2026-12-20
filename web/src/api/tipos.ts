export const TIPOS_NOTIFICACION = [
  'Señales',
  'Resumen',
  'Desaceleración',
  'Posiciones',
  'Mov. fuertes',
  'Divergencia',
  'Precio',
] as const;

export type TipoNotificacion = (typeof TIPOS_NOTIFICACION)[number];

export const MARCOS_TEMPORALES = ['5m', '15m', '1h', '4h', '1D', '1W'] as const;

export type MarcoTemporal = (typeof MARCOS_TEMPORALES)[number];

export const FECHAS_FILTRO = ['Hoy', '7 días', 'Todas'] as const;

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

export interface FiltrosNotificacionesState {
  tipos: string[];
  marcos: string[];
  activos: string[];
  fecha: FechaFiltro;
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
  marco_interfaz: string | null;
  origen: 'motor' | 'calculado' | null;
  motor_activo: boolean;
  datos_id: string | null;
  descargado_en: number | null;
  kpis: KpisRadar | null;
  columnas: ColumnaRadar[];
  filas: FilaRadar[];
  favoritos: string[];
  mostrar_favoritos: boolean;
  mostrar_cuadro: boolean;
  umbral_espacio_pct: number;
  umbral_espacio_atr: number;
  aviso_capital: AvisoRadar | null;
  posiciones_en_radar: string | null;
}

export interface ConfigResponse {
  marco_activo: string;
  marcos_validos: string[];
  ntfy_tema_configurado: boolean;
  config: Record<string, unknown>;
}

export interface CambiosAjustes {
  compartidos?: Record<string, unknown>;
  stop?: Record<string, unknown>;
  marco_stop?: string | null;
}

export interface ResultadoCambios {
  guardado: boolean;
  claves: string[];
  motor_avisado: boolean;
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

export interface PortafolioResponse {
  disponible: boolean;
  motivo: string;
  direccion: string;
  marco: string;
  marco_interfaz: string | null;
  max_por_sector: number;
  incluir_indices: boolean;
  gestion_riesgo_activa: boolean;
  capital: number;
  n_sectores_total: number;
  resumen: Partial<ResumenPortafolio>;
  columnas: string[];
  filas: FilaRadar[];
  descartados: FilaRadar[];
  radar_por_sector: FilaRadar[];
  sectores_faltantes: string[];
  sugerencias: { ticker: string; sector: string }[];
}

export interface ParametrosPortafolio {
  direccion: string;
  marco: string;
  max_por_sector: number;
  incluir_indices: boolean;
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

export interface PosicionGrafico {
  direccion: string;
  ficticia: boolean;
  entrada: number | null;
  sl: number | null;
  tp: number | null;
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

export interface GraficoResponse {
  disponible: boolean;
  motivo: string;
  ticker: string;
  marco: string;
  es_swing: boolean;
  datos_id: string | null;
  velas: VelaGrafico[];
  series: Partial<Record<'vwap' | 'vwap_sup' | 'vwap_inf' | 'ema9' | 'ema21' | 'supertrend_alcista' | 'supertrend_bajista' | 'squeeze_mom', PuntoSerie[]>>;
  squeeze_on: { time: number; on: boolean }[];
  orb_high: number | null;
  orb_low: number | null;
  niveles_clave: { nombre: string; valor: number }[];
  niveles_htf: { tipo: string; nivel: number; marcos: string[] }[];
  niveles_htf_disponible: boolean;
  perfil: PerfilVolumen | null;
  posiciones: PosicionGrafico[];
  ultimo_cierre: number | null;
  ultima_alcista: boolean;
  cierre_vela_ms: number | null;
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
}

export interface DetallePosCerrada {
  id: string;
  ticker: string;
  direccion: string;
  ficticia: boolean;
  motivo_cierre: string;
  nota: string;
  salida_ts: string;
  pnl_usd_realizado: number | null;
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

export interface FiltrosDiario {
  periodo: string;
  desde: string;
  hasta: string;
  tickers: string[];
  motivos: string[];
  tipo: string;
  usarFavoritos: boolean;
}

export interface ParamsRiesgoPos {
  capital: number;
  riesgo_pct: number;
  exposicion_max_pct: number;
  permitir_fraccionadas: boolean;
  gestion_riesgo_activa: boolean;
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
  pnl_estimado: number;
  pnl_estimado_txt: string;
  sin_precio: string[];
}

export interface HorarioMercadoPos {
  en_horario_regular: boolean;
  es_fin_de_semana: boolean;
  hora_ny_txt: string;
  motivo: string;
  ultimo_dia_habil: string;
  fecha_default: string;
  hora_default: string;
}

export interface LimiteDiarioPos {
  activo: boolean;
  alcanzado: boolean;
  alerta_preventiva: boolean;
  motivos: string[];
}

export interface VistaPosiciones {
  marco: string;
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
  kpis: MetricaPos[];
  abiertas: FilaPosAbierta[];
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
    curva: { etiqueta: string; acumulado: number; detalle: string }[];
    filas: FilaPosCerrada[];
    setups: { fila: Record<string, string | number | null>; estilos: Record<string, string> }[];
    opciones_tickers: string[];
    opciones_motivos: string[];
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
  capital_disponible: number;
  tope_exposicion: number;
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
  origen?: 'radar' | 'manual';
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
  ignorar_limites_riesgo?: boolean;
  permitir_fuera_mercado?: boolean;
  permitir_duplicado?: boolean;
  validar_ticker_mercado?: boolean;
}

export interface EditarPosicionAbiertaPayload {
  precio_entrada?: number;
  sl?: number | null;
  tp?: number | null;
  cantidad?: number;
  nota?: string;
  en_breakeven?: boolean;
  condiciones_cierre?: CondicionesCierre;
  ignorar_limites_riesgo?: boolean;
  ts_referencia?: string | null;
}

export interface RespuestaAccionPos {
  mensaje: string;
  [k: string]: unknown;
}
