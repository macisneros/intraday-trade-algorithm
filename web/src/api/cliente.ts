import type {
  CalculoTamanoResponse,
  CambiosAjustes,
  ConfigResponse,
  DetalleSenal,
  EditarPosicionAbiertaPayload,
  FechaFiltro,
  FiltrosDiario,
  GraficoResponse,
  NotificacionesResponse,
  NuevaPosicionPayload,
  ParametrosPortafolio,
  PlanRadarResponse,
  PortafolioResponse,
  RadarResponse,
  RespuestaAccionPos,
  ResultadoCambios,
  ResultadoTicker,
  SaludMotorResponse,
  SenalesResponse,
  VistaPosiciones,
  VolumenResponse,
} from './tipos';

export class ErrorApi extends Error {
  readonly status: number;
  /** Mensajes por ajuste cuando la API rechaza valores (HTTP 422). */
  readonly errores: Record<string, string>;

  constructor(message: string, status: number, errores: Record<string, string> = {}) {
    super(message);
    this.name = 'ErrorApi';
    this.status = status;
    this.errores = errores;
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

export async function obtenerRadar(marco: string, signal?: AbortSignal): Promise<RadarResponse> {
  return fetchJson<RadarResponse>(`/api/radar/${encodeURIComponent(marco)}`, signal);
}

export async function obtenerVolumen(marco: string, signal?: AbortSignal): Promise<VolumenResponse> {
  return fetchJson<VolumenResponse>(`/api/volumen/${encodeURIComponent(marco)}`, signal);
}

export async function obtenerPortafolio(p: ParametrosPortafolio, signal?: AbortSignal): Promise<PortafolioResponse> {
  const q = new URLSearchParams({
    direccion: p.direccion,
    marco: p.marco,
    max_por_sector: String(p.max_por_sector),
    incluir_indices: String(p.incluir_indices),
  });
  return fetchJson<PortafolioResponse>(`/api/portafolio?${q.toString()}`, signal);
}

export async function obtenerGrafico(
  ticker: string,
  marco: string,
  opciones: { nivelesHtf: boolean; perfilVolumen: boolean; nVelas?: number },
  signal?: AbortSignal,
): Promise<GraficoResponse> {
  const q = new URLSearchParams({
    niveles_htf: String(opciones.nivelesHtf),
    perfil_volumen: String(opciones.perfilVolumen),
    n_velas: String(opciones.nVelas ?? 120),
  });
  return fetchJson<GraficoResponse>(
    `/api/grafico/${encodeURIComponent(ticker)}/${encodeURIComponent(marco)}?${q.toString()}`,
    signal,
  );
}

export async function obtenerConfig(signal?: AbortSignal): Promise<ConfigResponse> {
  return fetchJson<ConfigResponse>('/api/config', signal);
}

async function enviarJson<T>(url: string, metodo: 'PUT' | 'POST' | 'PATCH', cuerpo: unknown): Promise<T> {
  const respuesta = await fetch(url, {
    method: metodo,
    headers: { Accept: 'application/json', 'Content-Type': 'application/json' },
    body: JSON.stringify(cuerpo),
  });
  if (!respuesta.ok) {
    let detalle = `HTTP ${respuesta.status}`;
    let errores: Record<string, string> = {};
    try {
      const datos = (await respuesta.json()) as { detail?: unknown };
      if (typeof datos?.detail === 'string') {
        detalle = datos.detail;
      } else if (datos?.detail && typeof datos.detail === 'object' && 'errores' in datos.detail) {
        errores = (datos.detail as { errores: Record<string, string> }).errores ?? {};
        detalle = Object.entries(errores)
          .map(([k, v]) => `${k}: ${v}`)
          .join(' · ');
      }
    } catch {
      // Respuesta no JSON: se conserva el código HTTP.
    }
    throw new ErrorApi(detalle, respuesta.status, errores);
  }
  return (await respuesta.json()) as T;
}

export async function guardarAjustes(cambios: CambiosAjustes): Promise<ResultadoCambios> {
  return enviarJson<ResultadoCambios>('/api/ajustes', 'PUT', cambios);
}

export async function validarTickers(tickers: string[]): Promise<ResultadoTicker[]> {
  return enviarJson<ResultadoTicker[]>('/api/ajustes/validar-tickers', 'POST', { tickers });
}

export async function obtenerSenales(signal?: AbortSignal): Promise<SenalesResponse> {
  return fetchJson<SenalesResponse>('/api/senales', signal);
}

export async function obtenerDetalleSenal(id: string, signal?: AbortSignal): Promise<DetalleSenal> {
  return fetchJson<DetalleSenal>(`/api/senales/${encodeURIComponent(id)}/detalle`, signal);
}

export async function cambiarSenal(id: string, cambio: { operada?: boolean; nota?: string }): Promise<{ id: string; guardado: boolean }> {
  return enviarJson(`/api/senales/${encodeURIComponent(id)}`, 'PATCH', cambio);
}

/** CSV de las señales indicadas (mismas columnas que «⬇️ Descargar CSV» de Streamlit). */
export async function descargarCsvSenales(ids: string[]): Promise<Blob> {
  const r = await fetch('/api/senales/csv', {
    method: 'POST',
    headers: { Accept: 'text/csv', 'Content-Type': 'application/json' },
    body: JSON.stringify({ ids }),
  });
  if (!r.ok) throw new ErrorApi(`HTTP ${r.status}`, r.status);
  return r.blob();
}

/** Parámetros de filtro del Diario (mismos que Streamlit). Con ⭐ Favoritos filtra la API con tus Favoritos guardados. */
export function consultaDiario(f: FiltrosDiario): string {
  const q = new URLSearchParams({ periodo: f.periodo, tipo: f.tipo });
  if (f.periodo === 'Rango personalizado') {
    if (f.desde) q.set('desde', f.desde);
    if (f.hasta) q.set('hasta', f.hasta);
  }
  if (f.usarFavoritos) q.set('usar_favoritos', 'true');
  else for (const t of f.tickers) q.append('tickers', t);
  for (const m of f.motivos) q.append('motivos', m);
  return q.toString();
}

export async function obtenerVistaPosiciones(f: FiltrosDiario, signal?: AbortSignal): Promise<VistaPosiciones> {
  return fetchJson<VistaPosiciones>(`/api/posiciones/vista?${consultaDiario(f)}`, signal);
}

export async function obtenerPlanRadar(
  ticker: string,
  direccion?: 'LONG' | 'SHORT',
  ficticia = false,
  signal?: AbortSignal,
): Promise<PlanRadarResponse> {
  const q = new URLSearchParams({ ticker, ficticia: String(ficticia) });
  if (direccion) q.set('direccion', direccion);
  return fetchJson<PlanRadarResponse>(`/api/posiciones/plan-radar?${q.toString()}`, signal);
}

export async function calcularTamanoDesdeMonto(
  montoUsd: number,
  precioEntrada: number,
  signal?: AbortSignal,
): Promise<CalculoTamanoResponse> {
  const q = new URLSearchParams({
    monto_usd: String(montoUsd),
    precio_entrada: String(precioEntrada),
  });
  return fetchJson<CalculoTamanoResponse>(`/api/posiciones/calcular-tamano?${q.toString()}`, signal);
}

export async function registrarPosicion(payload: NuevaPosicionPayload): Promise<RespuestaAccionPos> {
  return enviarJson<RespuestaAccionPos>('/api/posiciones', 'POST', payload);
}

export async function cerrarPosicionApi(
  posId: string,
  payload: {
    precio_salida: number;
    motivo_cierre: string;
    salida_ts?: string | null;
    nota?: string | null;
    cantidad_cerrar?: number | null;
  },
): Promise<RespuestaAccionPos> {
  return enviarJson<RespuestaAccionPos>(`/api/posiciones/${encodeURIComponent(posId)}/cerrar`, 'POST', payload);
}

export async function ignorarAlertaPosicion(
  posId: string,
  payload: { nivel: 'SL' | 'TP' | 'AMBOS' | 'CONDICION'; hasta_ts?: string | null },
): Promise<RespuestaAccionPos> {
  return enviarJson<RespuestaAccionPos>(`/api/posiciones/${encodeURIComponent(posId)}/ignorar-alerta`, 'POST', payload);
}

export async function editarPosicionAbierta(
  posId: string,
  payload: EditarPosicionAbiertaPayload,
): Promise<RespuestaAccionPos> {
  return enviarJson<RespuestaAccionPos>(`/api/posiciones/${encodeURIComponent(posId)}`, 'PATCH', payload);
}

export async function moverSlBreakevenApi(posId: string, tsReferencia?: string | null): Promise<RespuestaAccionPos> {
  return enviarJson<RespuestaAccionPos>(`/api/posiciones/${encodeURIComponent(posId)}/breakeven`, 'POST', {
    ts_referencia: tsReferencia ?? null,
  });
}

export async function aplicarTrailingSlApi(
  posId: string,
  payload: { nuevo_sl: number; precio_actual_ref?: number | null; ts_referencia?: string | null },
): Promise<RespuestaAccionPos> {
  return enviarJson<RespuestaAccionPos>(`/api/posiciones/${encodeURIComponent(posId)}/trailing-sl`, 'POST', payload);
}

export async function cerrarMasivoEodApi(payload: {
  motivo_cierre: string;
  nota?: string;
  solo_ficticias?: boolean | null;
  confirmar: boolean;
}): Promise<RespuestaAccionPos> {
  return enviarJson<RespuestaAccionPos>('/api/posiciones/cerrar-eod', 'POST', payload);
}

export async function eliminarPosicionesAbiertasApi(ids: string[], confirmar: boolean): Promise<RespuestaAccionPos> {
  return enviarJson<RespuestaAccionPos>('/api/posiciones/abiertas/eliminar', 'POST', { ids, confirmar });
}

export async function editarPosicionCerradaApi(
  posId: string,
  payload: { motivo_cierre?: string; nota?: string },
): Promise<RespuestaAccionPos> {
  return enviarJson<RespuestaAccionPos>(`/api/posiciones/cerradas/${encodeURIComponent(posId)}`, 'PATCH', payload);
}

export async function eliminarPosicionesCerradasApi(ids: string[], confirmar: boolean): Promise<RespuestaAccionPos> {
  return enviarJson<RespuestaAccionPos>('/api/posiciones/cerradas/eliminar', 'POST', { ids, confirmar });
}
