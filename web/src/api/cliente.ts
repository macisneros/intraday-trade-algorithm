import type { CuentasResponse } from '../cuentas/cuentaActual';
import type { FiltrosIA } from '../ia/formato';
import { OTRO_DIA } from './tipos';
import type {
  EstadoIA,
  EstrategiaEntrada,
  HistorialIA,
  OrdenLeida,
  RespuestaAnalisisIA,
  MovimientosCapitalResponse,
  CondicionesCierre,
  AlertaPrecioItem,
  AlertasPrecioResponse,
  AvanzadosMarco,
  MacroResponse,
  NotificacionesAjustesResponse,
  CalculoTamanoResponse,
  CambiosAjustes,
  ConfigResponse,
  DetalleSenal,
  EditarPosicionAbiertaPayload,
  EstadoGlobalResponse,
  EstadoNotificacionesResp,
  EstadoReplayResponse,
  VelasParaGrabar,
  FechaFiltro,
  FiltrosDiario,
  FiltrosNotificacionesState,
  GraficoResponse,
  IniciarRetroResponse,
  NotificacionesResponse,
  NuevaPosicionPayload,
  ParametrosPortafolio,
  PlanRadarResponse,
  CapturaPortafolio,
  CapturasPortafolioResponse,
  CompraPortafolio,
  ComoVa,
  MesesReparto,
  OptimizacionGuardada,
  OptimizacionResponse,
  ParametrosOptimizar,
  PortafolioResponse,
  PreMarketResponse,
  PresetsResponse,
  AplicarPresetsResponse,
  AnalisisImportacion,
  ModoActivos,
  ParteExportable,
  PorDeshacer,
  ResultadoImportacion,
  CalibracionResponse,
  FiltrosLaboratorio,
  LaboratorioResponse,
  RadarResponse,
  RespuestaAccionPos,
  ResultadoCambios,
  ResultadoTicker,
  SaludMotorResponse,
  SectoresResponse,
  SenalesResponse,
  VistaPosiciones,
  VolumenResponse,
  VelaFantasmaResponse,
  BarridoActivosResponse,
  BarridoResponse,
} from './tipos';
import type { PeticionAnalisis } from '../ia/pedirAnalisis';
import { dineroPorRiesgo } from '../portafolio/ahora';
import { peticionInicio } from '../replay/cargaReplay';
import { iniciarBloqueoUi, terminarAlCalmarse } from '../util/bloqueoUi';

export class ErrorApi extends Error {
  readonly status: number;
  /** Mensajes por ajuste cuando la API rechaza valores (HTTP 422). */
  readonly errores: Record<string, string>;

  /** Qué restricción lo frenó, si se puede confirmar y seguir: «riesgo» o «fuera_mercado». */
  readonly motivo: string;

  constructor(message: string, status: number, errores: Record<string, string> = {}, motivo = '') {
    super(message);
    this.name = 'ErrorApi';
    this.status = status;
    this.errores = errores;
    this.motivo = motivo;
  }
}

async function fetchJson<T>(url: string, signal?: AbortSignal): Promise<T> {
  // Cuenta las lecturas en curso: las capas de carga esperan a las que pintan la pestaña a la vista.
  const fin = peticionInicio(url);
  try {
    return await fetchJsonSinContar<T>(url, signal);
  } finally {
    fin();
  }
}

async function fetchJsonSinContar<T>(url: string, signal?: AbortSignal): Promise<T> {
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
  dia?: string;
  hora_desde?: string;
  hora_hasta?: string;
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
  if (params.fecha === OTRO_DIA) {
    for (const k of ['dia', 'hora_desde', 'hora_hasta'] as const) {
      if (params[k]) qs.set(k, params[k]);
    }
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

/** Necesita el Cuadro entero: solo con `esperar` (en ⏪ Replay) la esperan las capas de carga de las pestañas. */
export async function obtenerEstadoGlobal(signal?: AbortSignal, esperar = false): Promise<EstadoGlobalResponse> {
  return (esperar ? fetchJson : fetchJsonSinContar)<EstadoGlobalResponse>('/api/estado-global', signal);
}

export async function refrescarDatosAhoraApi(): Promise<{ ok: boolean; mensaje: string; n_tickers?: number }> {
  const res = await fetch('/api/refrescar', { method: 'POST', headers: { Accept: 'application/json' } });
  if (!res.ok) throw new ErrorApi(`HTTP ${res.status}`, res.status);
  return (await res.json()) as { ok: boolean; mensaje: string; n_tickers?: number };
}

export async function obtenerNotificaciones(
  params: ParametrosNotificaciones = {},
  signal?: AbortSignal,
): Promise<NotificacionesResponse> {
  return fetchJson<NotificacionesResponse>(construirUrlNotificaciones(params), signal);
}

/** Sin `ids`, todas (al abrir el panel); con `ids`, solo esas (al cerrar su aviso flotante). */
export async function marcarNotificacionesVistas(ids?: number[]): Promise<EstadoNotificacionesResp> {
  return enviarJson<EstadoNotificacionesResp>('/api/notificaciones/vistas', 'POST', ids ? { ids } : {});
}

export async function registrarCanalNavegador(ids: number[]): Promise<{ ok: boolean }> {
  return enviarJson<{ ok: boolean }>('/api/notificaciones/canal-navegador', 'POST', { ids });
}

export async function borrarNotificaciones(payload: {
  ids?: number[];
  hasta_id?: number;
  filtro?: FiltrosNotificacionesState;
}): Promise<EstadoNotificacionesResp> {
  return enviarJson<EstadoNotificacionesResp>('/api/notificaciones/borrar', 'POST', payload);
}

export async function obtenerRadar(
  marco: string,
  signal?: AbortSignal,
  /** `enSegundoPlano`: no es lo que pinta la pestaña (p. ej. otro marco) y no la espera ninguna capa de carga. */
  opciones?: { sinHeatmaps?: boolean; enSegundoPlano?: boolean },
): Promise<RadarResponse> {
  return (opciones?.enSegundoPlano ? fetchJsonSinContar : fetchJson)<RadarResponse>(urlRadar(marco, opciones), signal);
}

/** Activos que se ven ahora en la tabla o, si aún no hay tabla, cuántos caben en su primera página. */
export interface AlaVista {
  tickers: string[];
  primeros: number;
}

function urlRadar(marco: string, opciones?: { sinHeatmaps?: boolean; probDespues?: boolean; aLaVista?: AlaVista }): string {
  const qs = new URLSearchParams();
  if (opciones?.sinHeatmaps) qs.set('sin_heatmaps', 'true');
  if (opciones?.probDespues) qs.set('prob_despues', 'true');
  if (opciones?.aLaVista?.tickers.length) qs.set('visibles', opciones.aLaVista.tickers.join(','));
  else if (opciones?.aLaVista?.primeros) qs.set('primeros', String(opciones.aLaVista.primeros));
  const txt = qs.toString();
  return `/api/radar/${encodeURIComponent(marco)}${txt ? `?${txt}` : ''}`;
}

/**
 * Radar por pasos, para cuando hay alguien esperando. `alRecibir` recibe, según lo que falte por calcular: las
 * filas a la vista (solo con `aLaVista`), todos los veredictos y, al final, la tabla entera con su Prob. Éxito.
 * Solo la primera lectura cuenta como «en curso»: las capas de carga se quitan con ella.
 */
export async function obtenerRadarPorPasos(
  marco: string,
  signal: AbortSignal,
  alRecibir: (r: RadarResponse) => void,
  opciones?: { sinHeatmaps?: boolean; aLaVista?: AlaVista },
): Promise<void> {
  let r = await fetchJson<RadarResponse>(urlRadar(marco, { ...opciones, probDespues: true }), signal);
  alRecibir(r);
  if (r.parcial && !signal.aborted) {
    r = await fetchJsonSinContar<RadarResponse>(urlRadar(marco, { sinHeatmaps: opciones?.sinHeatmaps, probDespues: true }), signal);
    alRecibir(r);
  }
  if (r.prob_pendiente && !signal.aborted) {
    alRecibir(await fetchJsonSinContar<RadarResponse>(urlRadar(marco, { sinHeatmaps: opciones?.sinHeatmaps }), signal));
  }
}

export async function obtenerCacheTickers(
  signal?: AbortSignal,
): Promise<{ tickers: string[]; origen: string; cache_precargada: boolean }> {
  return fetchJson('/api/cache-tickers', signal);
}

export async function guardarCacheTickers(
  tickers: string[],
  origen = '',
): Promise<{ guardado: boolean; tickers: string[]; origen?: string; total: number }> {
  return enviarJson('/api/cache-tickers', 'PUT', { tickers, origen });
}

/** `enSegundoPlano` (también en las siguientes): recarga automática que ninguna capa de carga espera. */
export async function obtenerVolumen(marco: string, signal?: AbortSignal, enSegundoPlano = false): Promise<VolumenResponse> {
  return (enSegundoPlano ? fetchJsonSinContar : fetchJson)<VolumenResponse>(`/api/volumen/${encodeURIComponent(marco)}`, signal);
}

export async function escanearPreMarketApi(payload: {
  universo_modo: string;
  tickers_extra: string;
}): Promise<PreMarketResponse> {
  return enviarJson<PreMarketResponse>('/api/volumen/premarket', 'POST', payload);
}

/** `marco`: el de la cabecera. */
export async function obtenerPortafolio(
  marco: string,
  p: ParametrosPortafolio,
  signal?: AbortSignal,
  enSegundoPlano = false,
): Promise<PortafolioResponse> {
  const q = new URLSearchParams({
    // Todos cuentan como compra y el veredicto no filtra: es para varios días y la señal cambia en horas.
    direccion: 'Solo compras',
    solo_veredicto: 'false',
    marco,
    max_por_sector: String(p.max_por_sector),
    incluir_indices: String(p.incluir_indices),
    criterio: p.criterio,
  });
  if (p.a_mano.length) q.set('mano', p.a_mano.join(','));
  if (p.excluidos.length) q.set('excluir', p.excluidos.join(','));
  if (p.por_sector) Object.entries(p.cantidades).forEach(([s, n]) => q.append('sector', `${s}:${n}`));
  return (enSegundoPlano ? fetchJsonSinContar : fetchJson)<PortafolioResponse>(`/api/portafolio?${q.toString()}`, signal);
}

/** Las señales y la 💼 Gestión de Riesgo de ahora de esos activos (sin datos en ⏪ Replay). */
export async function obtenerPortafolioAhora(marco: string, compras: string[], ventas: string[], captura: string, signal?: AbortSignal): Promise<PortafolioResponse> {
  const q = new URLSearchParams({ marco, compras: compras.join(','), ventas: ventas.join(','), captura });
  return fetchJson<PortafolioResponse>(`/api/portafolio/ahora?${q.toString()}`, signal);
}

/** 📸 Capturas de portafolios, de la más nueva a la más vieja. */
export async function obtenerCapturasPortafolio(
  limite: number,
  desde: number,
  signal?: AbortSignal,
  soloAbiertos = false,
): Promise<CapturasPortafolioResponse> {
  return fetchJson<CapturasPortafolioResponse>(`/api/portafolio/capturas?limite=${limite}&desde=${desde}${soloAbiertos ? '&abiertos=true' : ''}`, signal);
}

/** Uno solo de los guardados; null si ya no está. */
export async function obtenerCapturaPortafolio(id: string, signal?: AbortSignal): Promise<CapturaPortafolio | null> {
  return (await fetchJson<CapturasPortafolioResponse>(`/api/portafolio/capturas?ident=${encodeURIComponent(id)}`, signal)).capturas[0] ?? null;
}

/** 🔔 La campana de uno ya cerrado, hasta su última venta; sin `meses` si no se puede dar. */
export async function obtenerCampanaCerrado(id: string, signal?: AbortSignal): Promise<{ meses?: MesesReparto | null }> {
  return fetchJson(`/api/portafolio/capturas/${encodeURIComponent(id)}/campana`, signal);
}

/** 📈 Cómo va cada uno de esos portafolios guardados, por su id. */
export async function obtenerComoVa(ids: string[], signal?: AbortSignal): Promise<Record<string, ComoVa>> {
  return fetchJson(`/api/portafolio/capturas/como-va?ids=${ids.join(',')}`, signal);
}

/** ✅ Apunta esas compras como posiciones del portafolio: todas o ninguna. */
/** `entradaTs`: cuándo se hicieron, en hora de Nueva York («AAAA-MM-DDTHH:MM»); null, ahora. */
export async function registrarComprasPortafolio(
  id: string,
  compras: CompraPortafolio[],
  entradaTs: string | null = null,
): Promise<{ mensaje: string; aviso: string }> {
  return enviarJson(`/api/portafolio/capturas/${id}/compras`, 'POST', { compras, ...(entradaTs ? { entrada_ts: entradaTs } : {}) });
}

/** 🔗 Dice que una posición abierta es de ese portafolio, o que ya no. */
export async function enlazarPosicionPortafolio(id: string, posicion: string, enlazar: boolean): Promise<{ ok: boolean }> {
  return enviarJson(`/api/portafolio/capturas/${id}/posiciones`, 'PUT', { posicion, enlazar });
}

const activosDe = (p: PortafolioResponse) => {
  const inversion = dineroPorRiesgo(p);
  return p.filas.map((f) => ({
    ticker: f.Ticker,
    // Sin exigir veredicto, cuenta la dirección con la que entró en el portafolio.
    veredicto: f.Dirección ? String(f.Dirección).toUpperCase() : f.Veredicto,
    senal: f.Veredicto,
    sector: f.Sector,
    precio: f.Precio ?? null,
    inversion: inversion.get(String(f.Ticker)) ?? null,
  }));
};

/** ⚖️ Pesos óptimos de los activos del portafolio a la vista. */
export async function optimizarPortafolio(
  p: PortafolioResponse,
  params: ParametrosOptimizar,
  monto: number,
  signal: AbortSignal,
): Promise<OptimizacionResponse> {
  return enviarJson('/api/portafolio/optimizar', 'POST', { ...params, monto: monto || null, activos: activosDe(p) }, true, signal);
}

/** 📊 🔍 ➕ 🧪 🏦 Un análisis del portafolio a la vista con lo elegido en ⚖️ Optimizar. */
export async function analizarPortafolio<T>(
  ruta: 'comparar' | 'radiografia' | 'candidatos' | 'prueba' | 'solvencia',
  p: PortafolioResponse,
  params: Partial<ParametrosOptimizar>,
  extra: Record<string, unknown>,
  signal: AbortSignal,
): Promise<T> {
  return enviarJson(`/api/portafolio/${ruta}`, 'POST', { ...params, ...extra, activos: activosDe(p) }, true, signal);
}

/** 📸 Guarda el portafolio tal como se está viendo. */
export async function guardarCapturaPortafolio(
  p: PortafolioResponse,
  optimizacion: OptimizacionGuardada | null = null,
): Promise<{ ok: boolean; id: string }> {
  return enviarJson('/api/portafolio/capturas', 'POST', {
    marco: p.marco,
    direccion: p.direccion,
    max_por_sector: p.max_por_sector,
    por_sector: p.por_sector ?? null,
    incluir_indices: p.incluir_indices,
    solo_veredicto: p.solo_veredicto ?? true,
    criterio: p.criterio ?? null,
    a_mano: p.a_mano ?? [],
    excluidos: p.excluidos ?? [],
    // Con 💼 Gestión de Riesgo apagada también se guardan sus datos, por si luego se quieren ver.
    filas: (p.captura ?? p).filas,
    gestion: (p.captura ?? p).gestion ?? null,
    gestion_activa: p.gestion_riesgo_activa,
    optimizacion,
  });
}

/** ✏️ Vacío vuelve al nombre por defecto. */
export async function renombrarPortafolio(id: string, nombre: string): Promise<{ ok: boolean; nombre: string; filtros?: boolean }> {
  return enviarJson(`/api/portafolio/capturas/${id}/nombre`, 'PUT', { nombre });
}

/** En cuántas partes se entra en un activo de ese portafolio: desde ahora o, con `enTotal`, contando las compras que ya lleva. */
export async function cambiarPartesPortafolio(id: string, ticker: string, partes: number, enTotal: boolean, iguales = false): Promise<{ ok: boolean }> {
  return enviarJson(`/api/portafolio/capturas/${id}/partes`, 'PUT', { ticker, partes, en_total: enTotal, iguales });
}

/** Vuelve a proponer las compras de un activo del que saliste. */
export async function volverAComprarPortafolio(id: string, ticker: string): Promise<{ ok: boolean }> {
  return enviarJson(`/api/portafolio/capturas/${id}/volver`, 'PUT', { ticker });
}

/** 🏁 Cierra un portafolio sin posiciones abiertas, o lo reabre. */
export async function cerrarPortafolio(id: string, cerrado: boolean): Promise<{ ok: boolean }> {
  return enviarJson(`/api/portafolio/capturas/${id}/cerrado`, 'PUT', { cerrado });
}

/** 💵 Depósitos y retiros de la cuenta, del más reciente al más antiguo. */
/** Con `en` (ISO, hora de Nueva York), además el capital que había entonces (`capital_en`). */
export async function obtenerMovimientosCapital(signal?: AbortSignal, en?: string): Promise<MovimientosCapitalResponse> {
  return fetchJson<MovimientosCapitalResponse>(`/api/capital/movimientos${en ? `?en=${encodeURIComponent(en)}` : ''}`, signal);
}

/** 💵 Mete o saca dinero del capital de 💼 Gestión de Riesgo y lo apunta. */
export async function nuevoMovimientoCapital(tipo: 'deposito' | 'retiro', monto: number, nota: string): Promise<MovimientosCapitalResponse> {
  return enviarJson('/api/capital/movimientos', 'POST', { tipo, monto, nota });
}

export async function notaMovimientoCapital(id: string, nota: string): Promise<MovimientosCapitalResponse> {
  return enviarJson(`/api/capital/movimientos/${encodeURIComponent(id)}`, 'PATCH', { nota });
}

/** ✏️ Pone el capital en ese valor y apunta la diferencia como ajuste. */
export async function corregirCapital(capital: number, nota: string): Promise<MovimientosCapitalResponse> {
  return enviarJson('/api/capital/movimientos', 'POST', { tipo: 'ajuste', capital, nota });
}

/** 🔄 Empieza la cuenta de cero con ese capital: la curva del Diario cuenta desde ahora o desde `desde` (ISO, NY). */
export async function reiniciarCuenta(capital: number, nota: string, desde?: string, borrarAntes = false): Promise<MovimientosCapitalResponse> {
  return enviarJson('/api/capital/movimientos', 'POST', { tipo: 'reinicio', capital, nota, ...(desde ? { desde } : {}), ...(borrarAntes ? { borrar_antes: true } : {}) });
}

/** 📝 Deja escrito qué fue un cambio del capital sin explicar, sin tocar el capital. */
export async function apuntarMovimientoCapital(
  desde: string,
  tipo: 'deposito' | 'retiro' | 'ajuste' | 'nada',
  nota: string,
): Promise<MovimientosCapitalResponse> {
  return enviarJson('/api/capital/movimientos/apuntar', 'POST', { desde, tipo, nota });
}

/** 💵 Lo borra y deshace lo que movió del capital. */
export async function borrarMovimientoCapital(id: string): Promise<MovimientosCapitalResponse> {
  return enviarJson(`/api/capital/movimientos/${encodeURIComponent(id)}`, 'DELETE');
}

/** 💰 Con cuánto dinero trabaja ese portafolio. */
export async function cambiarCapitalPortafolio(id: string, capital: number): Promise<{ ok: boolean }> {
  return enviarJson(`/api/portafolio/capturas/${id}/capital`, 'PUT', { capital });
}

/** ⏳ Cuándo se propone la siguiente parte de los activos de un portafolio guardado o, con `ticker`, solo de ese activo
 * (`e` null: deja la suya y vuelve a seguir la general). */
export async function cambiarEntradaPortafolio(
  id: string,
  e: Omit<EstrategiaEntrada, 'cambios' | 'activos'> | null,
  ticker?: string,
): Promise<{ ok: boolean; estrategia: EstrategiaEntrada }> {
  return enviarJson(`/api/portafolio/capturas/${id}/entrada`, 'PUT', e ? { ...e, ...(ticker ? { ticker } : {}) } : { modo: 'libre', ticker, general: true });
}

/** 🔔 Si el motor avisa cuando toca la siguiente parte de los activos de un portafolio guardado. */
export async function cambiarAvisosPortafolio(id: string, avisar: boolean): Promise<{ ok: boolean; avisar: boolean }> {
  return enviarJson(`/api/portafolio/capturas/${id}/avisos`, 'PUT', { avisar });
}

export async function eliminarCapturasPortafolio(ids: string[]): Promise<{ ok: boolean; eliminadas: number }> {
  return enviarJson('/api/portafolio/capturas/eliminar', 'POST', { ids });
}

/** 🏷️ Sector de los activos del Radar, Favoritos y posiciones abiertas, y de los `tickers` que se añadan. */
export async function obtenerSectores(signal?: AbortSignal, tickers: string[] = []): Promise<SectoresResponse> {
  return fetchJson<SectoresResponse>(`/api/sectores${tickers.length ? `?tickers=${encodeURIComponent(tickers.join(','))}` : ''}`, signal);
}

/** Vela en curso con el veredicto y el resumen del activo si cerrara a `cierre` (👻) o, sin él, al último precio de Yahoo. */
export async function obtenerVelaFantasma(
  ticker: string,
  marco: string,
  cierre: number | null,
  signal?: AbortSignal,
  /** Trae también el rango automático del 📏 barrido (sin barrer). */
  conRango = false,
): Promise<VelaFantasmaResponse> {
  const qs = [cierre === null ? '' : `cierre=${cierre}`, conRango ? 'con_rango=true' : ''].filter(Boolean).join('&');
  return fetchJson<VelaFantasmaResponse>(
    `/api/grafico/${encodeURIComponent(ticker)}/${encodeURIComponent(marco)}/fantasma${qs ? `?${qs}` : ''}`,
    signal,
  );
}

/** 📏 Veredicto y confluencia de la vela en curso en cada precio de cierre del rango (null: el automático, como en el Radar). */
export async function obtenerBarrido(
  ticker: string,
  marco: string,
  rango: { desde: number; hasta: number; paso: number } | null,
  signal?: AbortSignal,
  /** En un proceso auxiliar: para barrer varios marcos a la vez. */
  enProceso = false,
  /** Precio en vivo ya leído (el del barrido de la cabecera): todos los marcos parten del mismo. */
  precio: number | null = null,
): Promise<BarridoResponse> {
  const qs = [
    rango ? `desde=${rango.desde}&hasta=${rango.hasta}&paso=${rango.paso}` : '',
    enProceso ? 'en_proceso=true' : '',
    precio ? `precio=${precio}` : '',
  ]
    .filter(Boolean)
    .join('&');
  return fetchJson<BarridoResponse>(
    `/api/grafico/${encodeURIComponent(ticker)}/${encodeURIComponent(marco)}/barrido${qs ? `?${qs}` : ''}`,
    signal,
  );
}

/** 📏 Barrido de varios activos a la vez, cada uno alrededor de su precio. */
export async function obtenerBarridoActivos(marco: string, tickers: string[], signal?: AbortSignal): Promise<BarridoActivosResponse> {
  return fetchJson<BarridoActivosResponse>(`/api/barrido/${encodeURIComponent(marco)}?tickers=${encodeURIComponent(tickers.join(','))}`, signal);
}

export async function obtenerGrafico(
  ticker: string,
  marco: string,
  opciones: {
    nivelesHtf: boolean;
    perfilVolumen: boolean;
    nVelas?: number;
    inferior?: 'volumen' | 'squeeze' | 'votos' | 'confluencia' | 'atr' | 'rvol' | 'fuerza' | 'operacion' | 'vale';
    soloActivoAvisos?: boolean;
    activosAvisos?: string[];
    desdeFecha?: string;
    desdeHora?: string;
    hastaFecha?: string;
    hastaHora?: string;
  },
  signal?: AbortSignal,
  enSegundoPlano = false,
): Promise<GraficoResponse> {
  const q = new URLSearchParams({
    niveles_htf: String(opciones.nivelesHtf),
    perfil_volumen: String(opciones.perfilVolumen),
    n_velas: String(opciones.nVelas ?? 120),
    inferior: opciones.inferior ?? 'volumen',
    solo_activo_avisos: String(Boolean(opciones.soloActivoAvisos)),
  });
  if (opciones.activosAvisos && opciones.activosAvisos.length > 0) {
    q.set('activos_avisos', opciones.activosAvisos.join(','));
  }
  if (opciones.desdeFecha) q.set('desde_fecha', opciones.desdeFecha);
  if (opciones.desdeHora) q.set('desde_hora', opciones.desdeHora);
  if (opciones.hastaFecha) q.set('hasta_fecha', opciones.hastaFecha);
  if (opciones.hastaHora) q.set('hasta_hora', opciones.hastaHora);
  return (enSegundoPlano ? fetchJsonSinContar : fetchJson)<GraficoResponse>(
    `/api/grafico/${encodeURIComponent(ticker)}/${encodeURIComponent(marco)}?${q.toString()}`,
    signal,
  );
}

export async function obtenerListaGraficoApi(signal?: AbortSignal): Promise<{ tickers: string[]; activo: string }> {
  return fetchJson<{ tickers: string[]; activo: string }>('/api/grafico/lista-personalizada', signal);
}

export async function guardarListaGraficoApi(tickers: string[], activo: string): Promise<{ ok: boolean; tickers: string[]; activo: string }> {
  return enviarJson('/api/grafico/lista-personalizada', 'PUT', { tickers, activo });
}

export async function cerrarAvisoGraficoApi(payload: {
  tipo: string;
  clave: string;
  valor?: string;
}): Promise<{ ok: boolean; tipo: string; clave: string }> {
  return enviarJson('/api/grafico/avisos/cerrar', 'POST', payload);
}

export async function obtenerConfig(signal?: AbortSignal): Promise<ConfigResponse> {
  return fetchJson<ConfigResponse>('/api/config', signal);
}

async function enviarJson<T>(
  url: string,
  metodo: 'PUT' | 'POST' | 'PATCH' | 'DELETE',
  cuerpo?: unknown,
  // false: quien guarda pone su propia capa de carga (p. ej. el cambio de modo).
  bloquearVeredictos = true,
  signal?: AbortSignal,
): Promise<T> {
  const tieneCuerpo = cuerpo !== undefined;
  const respuesta = await fetch(url, {
    method: metodo,
    ...(signal ? { signal } : {}),
    headers: tieneCuerpo
      ? { Accept: 'application/json', 'Content-Type': 'application/json' }
      : { Accept: 'application/json' },
    ...(tieneCuerpo ? { body: JSON.stringify(cuerpo) } : {}),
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
    throw new ErrorApi(detalle, respuesta.status, errores, respuesta.headers.get('X-Motivo') ?? '');
  }
  const datos = (await respuesta.json()) as T;
  if (bloquearVeredictos) bloquearSiCambianVeredictos(datos);
  return datos;
}

/**
 * Si un guardado cambia algún veredicto (la API lo indica con `cambia_veredictos`), bloquea la interfaz con
 * una capa con spinner hasta que las pestañas terminan de recargar (las recargas que lanza quien guarda).
 */
function bloquearSiCambianVeredictos(datos: unknown): void {
  if (!datos || typeof datos !== 'object' || (datos as { cambia_veredictos?: unknown }).cambia_veredictos !== true) return;
  const fin = iniciarBloqueoUi('🔄 Recalculando los veredictos con los ajustes nuevos…');
  terminarAlCalmarse(fin);
}

export async function guardarAjustes(
  cambios: CambiosAjustes,
  opciones?: { sinCapaVeredictos?: boolean },
): Promise<ResultadoCambios> {
  return enviarJson<ResultadoCambios>('/api/ajustes', 'PUT', cambios, !opciones?.sinCapaVeredictos);
}

/** Modo básico: usar en ese marco los filtros del modo avanzado, o volver al estilo que tenía. */
export async function usarAvanzadoEnBasico(marco: string, activo: boolean): Promise<ResultadoCambios> {
  return enviarJson<ResultadoCambios>('/api/ajustes/basico-avanzado', 'PUT', { marco, activo });
}

/** ✏️ Cambia el topic de ntfy (solo escritura; la API nunca devuelve su valor). */
export async function cambiarTemaNtfy(tema: string): Promise<{ ntfy_tema_configurado: boolean; aviso: string; mensaje: string }> {
  return enviarJson('/api/ajustes/ntfy-tema', 'PUT', { tema });
}

/** ⏱️ Marco Temporal Global: lo guarda y carga los ajustes propios de ese marco. */
export async function cambiarMarcoGlobal(marco: string): Promise<{ ok: boolean; marco: string; cambiado: boolean; motor_avisado: boolean }> {
  return enviarJson('/api/ajustes/marco', 'PUT', { marco });
}

export async function obtenerMacro(): Promise<MacroResponse> {
  return fetchJson<MacroResponse>('/api/ajustes/macro');
}

/** Vuelve a poner en la tabla de Macro un evento de la app que se quitó. */
export async function recuperarEventoMacro(autoId: string): Promise<{ ok: boolean }> {
  return enviarJson('/api/ajustes/macro/recuperar-evento', 'POST', { auto_id: autoId });
}

export async function obtenerAvanzados(marco: string): Promise<AvanzadosMarco> {
  return fetchJson<AvanzadosMarco>(`/api/ajustes/avanzados/${encodeURIComponent(marco)}`);
}

export async function obtenerNotificacionesAjustes(marco: string): Promise<NotificacionesAjustesResponse> {
  return fetchJson<NotificacionesAjustesResponse>(`/api/ajustes/notificaciones/${encodeURIComponent(marco)}`);
}

export async function obtenerAlertasPrecio(
  ticker?: string,
  marco = '5m',
): Promise<AlertasPrecioResponse> {
  const q = new URLSearchParams({ marco });
  if (ticker) q.set('ticker', ticker);
  return fetchJson<AlertasPrecioResponse>(`/api/ajustes/alertas?${q.toString()}`);
}

export async function crearAlertaPrecio(payload: {
  ticker: string;
  condicion: '>=' | '<=';
  precio_objetivo: number;
  nivel?: string;
}): Promise<{ alerta: AlertaPrecioItem }> {
  return enviarJson<{ alerta: AlertaPrecioItem }>('/api/ajustes/alertas', 'POST', payload);
}

export async function editarAlertaPrecio(
  alertaId: string,
  payload: { condicion: '>=' | '<='; precio_objetivo: number; mantener_pausada?: boolean },
): Promise<{ alerta: AlertaPrecioItem }> {
  return enviarJson<{ alerta: AlertaPrecioItem }>(
    `/api/ajustes/alertas/${encodeURIComponent(alertaId)}`,
    'PATCH',
    payload,
  );
}

export async function reactivarAlertaPrecio(alertaId: string): Promise<{ alerta: AlertaPrecioItem }> {
  return enviarJson<{ alerta: AlertaPrecioItem }>(
    `/api/ajustes/alertas/${encodeURIComponent(alertaId)}/reactivar`,
    'POST',
    {},
  );
}

export async function borrarAlertaPrecio(alertaId: string): Promise<{ borrada: boolean; id: string }> {
  return enviarJson<{ borrada: boolean; id: string }>(
    `/api/ajustes/alertas/${encodeURIComponent(alertaId)}`,
    'DELETE',
  );
}

export async function validarTickers(tickers: string[]): Promise<ResultadoTicker[]> {
  return enviarJson<ResultadoTicker[]>('/api/ajustes/validar-tickers', 'POST', { tickers });
}

export async function obtenerSenales(signal?: AbortSignal, enSegundoPlano = false): Promise<SenalesResponse> {
  return (enSegundoPlano ? fetchJsonSinContar : fetchJson)<SenalesResponse>('/api/senales', signal);
}

export async function obtenerDetalleSenal(id: string, signal?: AbortSignal): Promise<DetalleSenal> {
  return fetchJson<DetalleSenal>(`/api/senales/${encodeURIComponent(id)}/detalle`, signal);
}

export async function cambiarSenal(id: string, cambio: { operada?: boolean; nota?: string }): Promise<{ id: string; guardado: boolean }> {
  return enviarJson(`/api/senales/${encodeURIComponent(id)}`, 'PATCH', cambio);
}

/** Parámetros de filtro del Diario (mismos que Streamlit). Con ⭐ Favoritos filtra la API con tus Favoritos guardados. */
export function consultaDiario(f: FiltrosDiario): string {
  const q = new URLSearchParams({ periodo: f.periodo, tipo: f.tipo });
  if (f.periodo === 'Rango personalizado') {
    if (f.desde) q.set('desde', f.desde);
    if (f.hasta) q.set('hasta', f.hasta);
  }
  if (f.alcance === 'Solo favoritos') q.set('usar_favoritos', 'true');
  if (f.alcance === 'Activos específicos') for (const t of f.tickers) q.append('tickers', t);
  if (f.alcance === 'Por sector') for (const s of f.sectores) q.append('sectores', s);
  for (const m of f.motivos) q.append('motivos', m);
  if (f.portafolio) q.set('portafolio', f.portafolio);
  if (f.memoria) q.set('memoria', 'true');
  return q.toString();
}

/** ⚡ Precio, ganancia y R de las abiertas reales con la vela en curso de Yahoo (por id de posición). */
export async function obtenerPosicionesEnVivo(
  signal?: AbortSignal,
): Promise<{ filas: Record<string, { fila: Record<string, string | number | null>; estilos: Record<string, string> }> }> {
  return fetchJsonSinContar(`/api/posiciones/en-vivo`, signal);
}

export async function obtenerVistaPosiciones(f: FiltrosDiario, signal?: AbortSignal, enSegundoPlano = false): Promise<VistaPosiciones> {
  return (enSegundoPlano ? fetchJsonSinContar : fetchJson)<VistaPosiciones>(`/api/posiciones/vista?${consultaDiario(f)}`, signal);
}

export async function obtenerPlanRadar(
  ticker: string,
  direccion?: 'LONG' | 'SHORT',
  ficticia = false,
  signal?: AbortSignal,
  apalancamiento?: number | null,
): Promise<PlanRadarResponse> {
  const q = new URLSearchParams({ ticker, ficticia: String(ficticia) });
  if (direccion) q.set('direccion', direccion);
  if (apalancamiento) q.set('apalancamiento', String(apalancamiento));
  return fetchJson<PlanRadarResponse>(`/api/posiciones/plan-radar?${q.toString()}`, signal);
}

export async function calcularTamanoDesdeMonto(
  montoUsd: number,
  precioEntrada: number,
  ticker: string,
  signal?: AbortSignal,
  apalancamiento?: number | null,
): Promise<CalculoTamanoResponse> {
  const q = new URLSearchParams({
    monto_usd: String(montoUsd),
    precio_entrada: String(precioEntrada),
    ticker,
  });
  if (apalancamiento) q.set('apalancamiento', String(apalancamiento));
  return fetchJson<CalculoTamanoResponse>(`/api/posiciones/calcular-tamano?${q.toString()}`, signal);
}

export async function registrarPosicion(payload: NuevaPosicionPayload): Promise<RespuestaAccionPos> {
  return enviarJson<RespuestaAccionPos>('/api/posiciones', 'POST', payload);
}

/** 🪜 «✋ No pondré más partes»: da la entrada escalonada por terminada (no se proponen más partes). */
export async function terminarEntradaApi(posId: string): Promise<RespuestaAccionPos> {
  return enviarJson<RespuestaAccionPos>(`/api/posiciones/${encodeURIComponent(posId)}/descartar-parte`, 'POST', {
    todas: true,
  });
}

export async function cerrarPosicionApi(
  posId: string,
  payload: {
    precio_salida: number;
    motivo_cierre: string;
    salida_ts?: string | null;
    nota?: string | null;
    cantidad_cerrar?: number | null;
    /** Las acciones que había en pantalla: evita cerrar dos veces la misma parte. */
    tenia?: number;
    /** 💸 Lo que cobró el bróker por esta venta (USD). */
    comision_cierre?: number | null;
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
  /** 💸 Lo que cobra el bróker por cada venta (USD). */
  comision_cierre?: number | null;
}): Promise<RespuestaAccionPos> {
  return enviarJson<RespuestaAccionPos>('/api/posiciones/cerrar-eod', 'POST', payload);
}

/** ⭐ Guarda o 🚫 desactiva la plantilla por defecto de condiciones de cierre. */
export async function guardarPlantillaCondicionesApi(
  condiciones: CondicionesCierre,
): Promise<{ condiciones: CondicionesCierre; resumen: string; mensaje: string }> {
  return enviarJson('/api/posiciones/plantilla-condiciones', 'PUT', { condiciones });
}

/** 🔗 Une en una sola, con su precio medio, varias posiciones abiertas del mismo activo y dirección. */
export async function unirPosicionesApi(ids: string[]): Promise<RespuestaAccionPos> {
  return enviarJson<RespuestaAccionPos>('/api/posiciones/abiertas/unir', 'POST', { ids });
}

export async function eliminarPosicionesAbiertasApi(ids: string[], confirmar: boolean): Promise<RespuestaAccionPos> {
  return enviarJson<RespuestaAccionPos>('/api/posiciones/abiertas/eliminar', 'POST', { ids, confirmar });
}

/** ↩️ Devuelve las posiciones abiertas del último borrado, tal como estaban. */
export async function deshacerBorradoApi(): Promise<RespuestaAccionPos> {
  return enviarJson<RespuestaAccionPos>('/api/posiciones/abiertas/deshacer-borrado', 'POST', {});
}

export async function editarPosicionCerradaApi(
  posId: string,
  payload: { motivo_cierre?: string; nota?: string; precio_entrada?: number; precio_salida?: number; capital_cierre?: number; comision?: number; comision_cierre?: number; apalancamiento?: number; salida_ts?: string },
): Promise<RespuestaAccionPos> {
  return enviarJson<RespuestaAccionPos>(`/api/posiciones/cerradas/${encodeURIComponent(posId)}`, 'PATCH', payload);
}

/** 💰 Deduce el capital de los cierres anteriores a que la app lo guardara. */
export async function rellenarCapitalApi(incluyeUltimo: boolean): Promise<RespuestaAccionPos> {
  return enviarJson<RespuestaAccionPos>('/api/posiciones/cerradas/rellenar-capital', 'POST', {
    incluye_ultimo: incluyeUltimo,
  });
}

export async function eliminarPosicionesCerradasApi(
  ids: string[],
  confirmar: boolean,
  restarCapital: boolean,
): Promise<RespuestaAccionPos> {
  return enviarJson<RespuestaAccionPos>('/api/posiciones/cerradas/eliminar', 'POST', {
    ids,
    confirmar,
    restar_capital: restarCapital,
  });
}

export async function obtenerPresets(signal?: AbortSignal): Promise<PresetsResponse> {
  return fetchJson<PresetsResponse>('/api/presets', signal);
}

export async function guardarPresetApi(payload: {
  nombre: string;
  secciones: string[];
  marco?: string;
  valores_vivos?: Record<string, unknown>;
  actualizar?: boolean;
}): Promise<{ nombre: string; secciones: string[]; total: number; actualizado_en: string }> {
  return enviarJson('/api/presets', 'POST', payload);
}

export async function aplicarPresetsApi(payload: {
  nombres: string[];
  marco?: string;
  activar_secciones?: boolean;
}): Promise<AplicarPresetsResponse> {
  return enviarJson<AplicarPresetsResponse>('/api/presets/aplicar', 'POST', payload);
}

export async function eliminarPresetApi(nombre: string): Promise<{ ok: boolean; nombre: string; total: number }> {
  const res = await fetch(`/api/presets/${encodeURIComponent(nombre)}`, { method: 'DELETE' });
  if (!res.ok) {
    let detail = `Error HTTP ${res.status}`;
    try {
      const cuerpo = (await res.json()) as { detail?: string };
      if (typeof cuerpo.detail === 'string') detail = cuerpo.detail;
    } catch {
      // Ignorado.
    }
    throw new ErrorApi(detail, res.status);
  }
  return (await res.json()) as { ok: boolean; nombre: string; total: number };
}

/** 📦 Qué se puede exportar, cuánto pesa cada parte y el nombre propuesto para el archivo. */
export async function obtenerPartesExportables(): Promise<{ nombre: string; secciones: ParteExportable[] }> {
  return fetchJson<{ nombre: string; secciones: ParteExportable[] }>('/api/datos/partes');
}

/** 📦 Qué trae un archivo exportado y qué cambiaría aquí, sin tocar nada. */
export async function analizarImportacion(contenido: string): Promise<AnalisisImportacion> {
  return enviarJson<AnalisisImportacion>('/api/datos/analizar', 'POST', { contenido });
}

export async function importarDatos(
  contenido: string,
  secciones: string[],
  modos: { activos: ModoActivos; favoritos: ModoActivos },
  sumarCapital: boolean,
): Promise<ResultadoImportacion> {
  return enviarJson<ResultadoImportacion>('/api/datos/importar', 'POST', {
    contenido,
    secciones,
    modo_activos: modos.activos,
    modo_favoritos: modos.favoritos,
    sumar_capital: sumarCapital,
  });
}

export async function obtenerPorDeshacer(): Promise<PorDeshacer | null> {
  return (await fetchJson<{ deshacer?: PorDeshacer | null }>('/api/datos/deshacer')).deshacer ?? null;
}

export async function deshacerImportacion(): Promise<ResultadoImportacion> {
  return enviarJson<ResultadoImportacion>('/api/datos/deshacer', 'POST');
}

export async function deshacerPresetApi(): Promise<{ ok: boolean; motor_avisado: boolean; mensaje: string }> {
  const res = await fetch('/api/presets/deshacer', { method: 'POST', headers: { Accept: 'application/json' } });
  if (!res.ok) {
    let detail = `Error HTTP ${res.status}`;
    try {
      const cuerpo = (await res.json()) as { detail?: string };
      if (typeof cuerpo.detail === 'string') detail = cuerpo.detail;
    } catch {
      // Ignorado.
    }
    throw new ErrorApi(detail, res.status);
  }
  const datos = (await res.json()) as { ok: boolean; motor_avisado: boolean; mensaje: string };
  bloquearSiCambianVeredictos(datos);
  return datos;
}

export async function copiarMarcoApi(origen: string, destino: string): Promise<{ ok: boolean; motor_avisado: boolean; mensaje: string }> {
  return enviarJson('/api/ajustes/copiar-marco', 'POST', { origen, destino });
}

export async function restablecerAjustesApi(payload: {
  confirmar: boolean;
  conservar_tickers?: boolean;
}): Promise<{ ok: boolean; motor_avisado: boolean; mensaje: string }> {
  return enviarJson('/api/ajustes/restablecer', 'POST', payload);
}

export async function eliminarSenalesApi(ids: string[]): Promise<{ ok: boolean; eliminadas: number }> {
  return enviarJson('/api/senales/eliminar', 'POST', { ids });
}

export async function vaciarSenalesApi(confirmar: boolean): Promise<{ ok: boolean; mensaje: string }> {
  return enviarJson('/api/senales/vaciar', 'POST', { confirmar });
}

export async function obtenerCalibracionSenales(
  params: {
    marco: string;
    fuente: 'combinado' | 'historial';
    objetivoR?: number;
    soloMarco: boolean;
    activo: string;
    veredicto: string;
    ajustesObjetivo?: string;
    recalibrarVelas?: boolean;
  },
  signal?: AbortSignal,
): Promise<CalibracionResponse> {
  const q = new URLSearchParams({
    marco: params.marco,
    fuente: params.fuente,
    solo_marco: String(params.soloMarco),
    activo: params.activo,
    veredicto: params.veredicto,
    recalibrar_velas: String(Boolean(params.recalibrarVelas)),
  });
  if (params.objetivoR !== undefined) q.set('objetivo_r', String(params.objetivoR));
  if (params.ajustesObjetivo) q.set('ajustes_objetivo', params.ajustesObjetivo);
  return fetchJson<CalibracionResponse>(`/api/senales/calibracion?${q.toString()}`, signal);
}

/** 🧪 Laboratorio de filtros: solo lee (POST porque los filtros viajan en el cuerpo). */
export async function analizarLaboratorioFiltros(
  cuerpo: { marco: string; fuente: 'combinado' | 'historial' | 'velas'; objetivo_r?: number; filtros: FiltrosLaboratorio },
  signal?: AbortSignal,
): Promise<LaboratorioResponse> {
  const respuesta = await fetch('/api/senales/laboratorio', {
    method: 'POST',
    headers: { Accept: 'application/json', 'Content-Type': 'application/json' },
    body: JSON.stringify(cuerpo),
    signal,
  });
  if (!respuesta.ok) throw new ErrorApi(`HTTP ${respuesta.status}`, respuesta.status);
  return (await respuesta.json()) as LaboratorioResponse;
}

export async function guardarConfig1RCalibracionApi(payload: {
  objetivo_r_calibracion?: number;
  sl_cfg_calibracion?: Record<string, unknown>;
  prob_ajuste_factores?: boolean;
}): Promise<{ ok: boolean }> {
  return enviarJson('/api/senales/calibracion/config-1r', 'PUT', payload);
}

export async function obtenerEstadoReplay(marco?: string, signal?: AbortSignal): Promise<EstadoReplayResponse> {
  const qs = marco ? `?marco=${encodeURIComponent(marco)}` : '';
  return fetchJson<EstadoReplayResponse>(`/api/replay/estado${qs}`, signal);
}

/** 📼 Días y horas entre los que se puede grabar con esos marcos marcados. */
export async function obtenerVelasParaGrabar(marcos: string[], signal?: AbortSignal): Promise<VelasParaGrabar> {
  return fetchJson<VelasParaGrabar>(`/api/replay/retro/velas?marcos=${encodeURIComponent(marcos.join(','))}`, signal);
}

export async function actualizarEstadoReplay(payload: {
  modo_replay?: boolean;
  replay_ts_iso?: string;
  replay_operaciones_ficticias?: boolean;
  marco?: string;
  grabar_retro_activo?: boolean;
  retro_fin_ts_iso?: string;
  retro_volver_vivo?: boolean;
  grabar_retro_alcance?: string;
  grabar_retro_tickers?: string[];
  grabar_retro_sectores?: string[];
  grabar_retro_direccion?: string;
}): Promise<EstadoReplayResponse> {
  return enviarJson<EstadoReplayResponse>('/api/replay/estado', 'PUT', payload);
}

export async function iniciarGrabacionRetroApi(payload: {
  marco: string;
  marcos?: string[];
  desde_ts_iso: string;
  hasta_ts_iso?: string | null;
  incluir_desde?: boolean;
  alcance: string;
  tickers?: string[];
  sectores?: string[];
  direccion?: string;
}): Promise<IniciarRetroResponse> {
  return enviarJson<IniciarRetroResponse>('/api/replay/retro/iniciar', 'POST', payload);
}

export async function cancelarGrabacionRetroApi(idTrabajo?: string): Promise<{ ok: boolean; en_curso: boolean }> {
  const qs = idTrabajo ? `?id_trabajo=${encodeURIComponent(idTrabajo)}` : '';
  const res = await fetch(`/api/replay/retro/cancelar${qs}`, { method: 'POST', headers: { Accept: 'application/json' } });
  if (!res.ok) throw new ErrorApi(`HTTP ${res.status}`, res.status);
  return (await res.json()) as { ok: boolean; en_curso: boolean };
}

export async function descartarResultadoRetroApi(idTrabajo?: string): Promise<{ ok: boolean; consumido: boolean }> {
  const qs = idTrabajo ? `?id_trabajo=${encodeURIComponent(idTrabajo)}` : '';
  const res = await fetch(`/api/replay/retro/descartar-resultado${qs}`, {
    method: 'POST',
    headers: { Accept: 'application/json' },
  });
  if (!res.ok) throw new ErrorApi(`HTTP ${res.status}`, res.status);
  return (await res.json()) as { ok: boolean; consumido: boolean };
}

export async function obtenerEstadoIA(): Promise<EstadoIA> {
  return fetchJson('/api/ia/estado');
}

export async function guardarAjustesIA(cambios: { activada?: boolean; tope?: number }): Promise<EstadoIA> {
  return enviarJson('/api/ia/ajustes', 'PUT', cambios, false);
}

/** 🔑 La comprueba con Claude (gratis) y la guarda en este equipo. */
export async function guardarClaveIA(clave: string): Promise<EstadoIA> {
  return enviarJson('/api/ia/clave', 'PUT', { clave }, false);
}

export async function quitarClaveIA(): Promise<EstadoIA> {
  return enviarJson('/api/ia/clave', 'DELETE', undefined, false);
}

export async function analizarConIA(p: PeticionAnalisis, motivo: string, aFondo: boolean): Promise<RespuestaAnalisisIA> {
  const cuerpo = { tipo: p.tipo, ticker: p.ticker ?? '', direccion: p.direccion ?? 'LONG', pos_id: p.posId ?? '', activos: p.activos ?? [], motivo, a_fondo: aFondo };
  return enviarJson('/api/ia/analizar', 'POST', cuerpo, false);
}

/** 📷 Se paga cada vez. No registra nada. */
export async function leerOrdenImagen(imagen: string, tipo: string): Promise<OrdenLeida[]> {
  return (await enviarJson<{ ordenes: OrdenLeida[] }>('/api/ia/leer-orden', 'POST', { imagen, tipo }, false)).ordenes;
}

export async function preguntarIA(id: number, pregunta: string): Promise<RespuestaAnalisisIA> {
  return enviarJson(`/api/ia/${id}/preguntar`, 'POST', { pregunta }, false);
}

export async function borrarAnalisisIA(id: number): Promise<EstadoIA> {
  return enviarJson(`/api/ia/${id}`, 'DELETE', undefined, false);
}

export async function obtenerHistorialIA(f: FiltrosIA, limite: number, antesDe: number): Promise<HistorialIA> {
  const qs = new URLSearchParams({ ...f, fecha: f.fecha === 'rango' ? '' : f.fecha, limite: String(limite), antes_de: String(antesDe) });
  return fetchJson(`/api/ia/historial?${qs}`);
}

/** 💼 Las cuentas de la app. */
export function obtenerCuentas(): Promise<CuentasResponse> {
  return fetchJson<CuentasResponse>('/api/cuentas');
}

export function crearCuenta(nombre: string, capital: number, copiar: boolean): Promise<CuentasResponse> {
  return enviarJson<CuentasResponse>('/api/cuentas', 'POST', { nombre, capital, copiar });
}

export function cambiarCuenta(id: string, cambios: { nombre?: string; archivada?: boolean }): Promise<CuentasResponse> {
  return enviarJson<CuentasResponse>(`/api/cuentas/${id}`, 'PATCH', cambios);
}

/** La deja elegida: la app vuelve a arrancar con ella y durante unos segundos no responde. */
export function activarCuenta(id: string): Promise<CuentasResponse> {
  return enviarJson<CuentasResponse>(`/api/cuentas/${id}/activar`, 'POST', {});
}
