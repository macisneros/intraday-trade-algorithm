import type {
  FechaFiltro,
  NotificacionesResponse,
  SaludMotorResponse,
} from './tipos';

export class ErrorApi extends Error {
  readonly status: number;

  constructor(message: string, status: number) {
    super(message);
    this.name = 'ErrorApi';
    this.status = status;
  }
}

async function fetchJson<T>(url: string, signal?: AbortSignal): Promise<T> {
  const respuesta = await fetch(url, {
    method: 'GET',
    headers: { Accept: 'application/json' },
    signal,
  });
  if (!respuesta.ok) {
    let detalle = `HTTP ${respuesta.status}`;
    try {
      const cuerpo = (await respuesta.json()) as { detail?: string };
      if (cuerpo && typeof cuerpo.detail === 'string') {
        detalle = cuerpo.detail;
      }
    } catch {
      // Respuesta no JSON: se conserva el código HTTP.
    }
    throw new ErrorApi(detalle, respuesta.status);
  }
  return (await respuesta.json()) as T;
}

export interface ParametrosNotificaciones {
  marcos?: string[];
  tipos?: string[];
  activos?: string[];
  fecha?: FechaFiltro;
  desdeId?: number;
  limite?: number;
  offset?: number;
}

export function construirUrlNotificaciones(params: ParametrosNotificaciones): string {
  const qs = new URLSearchParams();
  for (const m of params.marcos ?? []) {
    if (m.trim()) qs.append('marco', m.trim());
  }
  for (const t of params.tipos ?? []) {
    if (t.trim()) qs.append('tipo', t.trim());
  }
  for (const a of params.activos ?? []) {
    if (a.trim()) qs.append('activo', a.trim().toUpperCase());
  }
  if (params.fecha) {
    qs.set('fecha', params.fecha);
  }
  if (typeof params.desdeId === 'number') {
    qs.set('desde_id', String(params.desdeId));
  }
  if (typeof params.limite === 'number') {
    qs.set('limite', String(params.limite));
  }
  if (typeof params.offset === 'number') {
    qs.set('offset', String(params.offset));
  }
  const query = qs.toString();
  return query ? `/api/notificaciones?${query}` : '/api/notificaciones';
}

export async function obtenerSaludMotor(signal?: AbortSignal): Promise<SaludMotorResponse> {
  return fetchJson<SaludMotorResponse>('/api/salud', signal);
}

export async function obtenerNotificaciones(
  params: ParametrosNotificaciones = {},
  signal?: AbortSignal,
): Promise<NotificacionesResponse> {
  return fetchJson<NotificacionesResponse>(construirUrlNotificaciones(params), signal);
}
