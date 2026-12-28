import type { EstadoReplayResponse } from '../api/tipos';

export interface Instante {
  fecha: string;
  hora: string;
}

export type VelasPublicadas = Pick<EstadoReplayResponse, 'es_intradia' | 'instantes_iso' | 'fechas_disponibles' | 'horas_por_fecha'>;

/** La vela publicada de ese día y hora; sin esa hora, la primera del día o la última. */
export function isoDe(datos: VelasPublicadas, { fecha, hora }: Instante, cual: 'primera' | 'ultima'): string | null {
  const delDia = fecha ? datos.instantes_iso.filter((iso) => iso.startsWith(fecha)) : [];
  const exacta = datos.es_intradia && hora ? delDia.find((iso) => iso.slice(11, 16) === hora) : undefined;
  return exacta ?? (cual === 'primera' ? delDia[0] : delDia[delDia.length - 1]) ?? null;
}
