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
