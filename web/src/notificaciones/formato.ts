import { OTRO_DIA, type FiltrosNotificacionesState, type NotificacionItem } from '../api/tipos';

export const LINEAS_SIN_COLAPSAR = 8;
export const LINEAS_VISIBLES = 6;
export const CANAL_SIN_MOVIL = 'sin_movil';

/** «Desde» y «Hasta» de «Otro día» mientras no se elijan otras: la sesión regular y sus avisos de cierre (hora de NY). */
export const HORAS_BOLSA = { desde: '09:30', hasta: '16:05' };

export const FILTROS_INICIALES: FiltrosNotificacionesState = {
  tipos: [],
  marcos: [],
  activos: [],
  fecha: 'Todas',
};

const RE_ENCABEZADO = /^[^\n]{3,80}:$/;
const RE_GRUPO_EN_LINEA =
  /^(Terminadas en esta vela:|Ya no vigentes con estos ajustes:|Siguen vigentes, pero ya no se avisan:) (.+)$/;

export interface SegmentoTexto {
  texto: string;
  resaltado: boolean;
}

export interface BloqueNotificacion {
  encabezado: string | null;
  visibles: string[];
  ocultas: string[];
  abiertoPorFiltro: boolean;
}

function escaparRegex(texto: string): string {
  return texto.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
}

export function construirPatronActivos(activosFiltro: string[]): string {
  const limpios = Array.from(
    new Set(activosFiltro.map((a) => a.trim()).filter(Boolean)),
  ).sort((a, b) => b.length - a.length);
  if (limpios.length === 0) return '';
  return limpios.map(escaparRegex).join('|');
}

export function construirRegexActivos(
  activosFiltro: string[],
  global = true,
): RegExp | null {
  const patron = construirPatronActivos(activosFiltro);
  if (!patron) return null;
  return new RegExp(`(?<![\\w.-])(${patron})(?![\\w.-])`, global ? 'g' : '');
}

export function dividirSegmentosResaltados(
  texto: string,
  activosFiltro: string[],
  debeResaltar: boolean,
): SegmentoTexto[] {
  if (!debeResaltar || activosFiltro.length === 0 || !texto) {
    return [{ texto, resaltado: false }];
  }
  const regex = construirRegexActivos(activosFiltro, true);
  if (!regex) {
    return [{ texto, resaltado: false }];
  }
  const segmentos: SegmentoTexto[] = [];
  let ultimoIndice = 0;
  for (const match of texto.matchAll(regex)) {
    const inicio = match.index ?? 0;
    const valor = match[0];
    if (inicio > ultimoIndice) {
      segmentos.push({ texto: texto.slice(ultimoIndice, inicio), resaltado: false });
    }
    segmentos.push({ texto: valor, resaltado: true });
    ultimoIndice = inicio + valor.length;
  }
  if (ultimoIndice < texto.length) {
    segmentos.push({ texto: texto.slice(ultimoIndice), resaltado: false });
  }
  return segmentos.length > 0 ? segmentos : [{ texto, resaltado: false }];
}

export function debeResaltarActivos(
  notificacion: Pick<NotificacionItem, 'activos'>,
  activosFiltro: string[],
): boolean {
  return (notificacion.activos?.length ?? 0) >= 2 && activosFiltro.length > 0;
}

export function parsearBloquesCuerpo(
  notificacion: Pick<NotificacionItem, 'mensaje' | 'activos'>,
  activosFiltro: string[],
): BloqueNotificacion[] {
  const resaltar = debeResaltarActivos(notificacion, activosFiltro);
  const reActivo = resaltar ? construirRegexActivos(activosFiltro, false) : null;

  const bloquesCrudos: string[][] = [[]];
  for (const linea of String(notificacion.mensaje ?? '').split('\n')) {
    if (linea.trim()) {
      bloquesCrudos[bloquesCrudos.length - 1].push(linea);
    } else if (bloquesCrudos[bloquesCrudos.length - 1].length > 0) {
      bloquesCrudos.push([]);
    }
  }

  const resultado: BloqueNotificacion[] = [];
  for (const bloque of bloquesCrudos) {
    if (bloque.length === 0) continue;
    let encabezado: string | null = null;
    let lineas = bloque;

    if (bloque.length > 1 && RE_ENCABEZADO.test(bloque[0])) {
      encabezado = bloque[0];
      lineas = bloque.slice(1);
    } else {
      const m = bloque[0].match(RE_GRUPO_EN_LINEA);
      if (m) {
        encabezado = m[1];
        lineas = [m[2], ...bloque.slice(1)];
      }
    }

    if (lineas.length <= LINEAS_SIN_COLAPSAR) {
      resultado.push({
        encabezado,
        visibles: lineas,
        ocultas: [],
        abiertoPorFiltro: false,
      });
    } else {
      const visibles = lineas.slice(0, LINEAS_VISIBLES);
      const ocultas = lineas.slice(LINEAS_VISIBLES);
      const abiertoPorFiltro = Boolean(reActivo && reActivo.test(ocultas.join('\n')));
      resultado.push({
        encabezado,
        visibles,
        ocultas,
        abiertoPorFiltro,
      });
    }
  }
  return resultado;
}

/** El activo de la notificación, para abrirlo en el Gráfico. Los resúmenes no abren ninguno, aunque traigan uno solo. */
export function activoUnico({ tipo, activo, activos }: Pick<NotificacionItem, 'tipo' | 'activo' | 'activos'>): string {
  return tipo === 'Resumen' || activos.length > 1 ? '' : activos[0] || activo;
}

export function iconosCanales(canales: string[]): string {
  const set = new Set(canales.map((c) => c.trim()).filter(Boolean));
  const iconos: string[] = [];
  if (set.has('navegador')) {
    iconos.push('🌐');
  }
  if (set.has('movil')) {
    iconos.push('📱');
  } else if (set.has(CANAL_SIN_MOVIL)) {
    iconos.push('📵');
  }
  return iconos.join(' ');
}

function partesFechaNy(fecha: Date): {
  year: string;
  month: string;
  day: string;
  hour: string;
  minute: string;
} {
  const fmt = new Intl.DateTimeFormat('en-GB', {
    timeZone: 'America/New_York',
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
    hour12: false,
  });
  const partes = fmt.formatToParts(fecha);
  const obtener = (tipo: Intl.DateTimeFormatPartTypes) =>
    partes.find((p) => p.type === tipo)?.value ?? '00';
  const horaRaw = obtener('hour');
  return {
    year: obtener('year'),
    month: obtener('month'),
    day: obtener('day'),
    hour: horaRaw === '24' ? '00' : horaRaw,
    minute: obtener('minute'),
  };
}

/** AAAA-MM-DD de NY. */
export function claveDiaNy(fecha: Date): string {
  const p = partesFechaNy(fecha);
  return `${p.year}-${p.month}-${p.day}`;
}

export function formatearHoraNy(creadaSeg: number, ahoraMs: number = Date.now()): string {
  const momento = new Date(creadaSeg * 1000);
  const hoy = new Date(ahoraMs);
  const p = partesFechaNy(momento);
  if (claveDiaNy(momento) === claveDiaNy(hoy)) {
    return `Hoy ${p.hour}:${p.minute} NY`;
  }
  return `${p.day}/${p.month}/${p.year} ${p.hour}:${p.minute} NY`;
}

function diaNyComoEpochUtc(fecha: Date): number {
  const p = partesFechaNy(fecha);
  return Date.UTC(Number(p.year), Number(p.month) - 1, Number(p.day));
}

export function hayFiltrosActivos(filtros: FiltrosNotificacionesState): boolean {
  return (
    filtros.tipos.length > 0 ||
    filtros.marcos.length > 0 ||
    filtros.activos.length > 0 ||
    filtros.fecha !== 'Todas'
  );
}

export function coincideConFiltros(
  item: NotificacionItem,
  filtros: FiltrosNotificacionesState,
  ahoraMs: number = Date.now(),
): boolean {
  if (filtros.tipos.length > 0 && !filtros.tipos.includes(item.tipo)) {
    return false;
  }
  if (filtros.marcos.length > 0 && !filtros.marcos.includes(item.marco)) {
    return false;
  }
  if (filtros.activos.length > 0) {
    const activosItem = item.activos.length > 0 ? item.activos : item.activo ? [item.activo] : [];
    const setFiltro = new Set(filtros.activos.map((a) => a.toUpperCase()));
    if (!activosItem.some((a) => setFiltro.has(a.toUpperCase()))) {
      return false;
    }
  }
  if (filtros.fecha === OTRO_DIA) {
    const momento = new Date(item.creada * 1000);
    const p = partesFechaNy(momento);
    const hora = `${p.hour}:${p.minute}`;
    if (claveDiaNy(momento) !== filtros.dia || hora < (filtros.hora_desde || '00:00') || hora > (filtros.hora_hasta || '23:59')) {
      return false;
    }
  }
  if (filtros.fecha === 'Hoy' || filtros.fecha === '7 días') {
    const diaItem = diaNyComoEpochUtc(new Date(item.creada * 1000));
    const diaHoy = diaNyComoEpochUtc(new Date(ahoraMs));
    const margenDias = filtros.fecha === 'Hoy' ? 0 : 6;
    const desde = diaHoy - margenDias * 86_400_000;
    if (diaItem < desde) {
      return false;
    }
  }
  return true;
}

export function fusionarSinDuplicados(
  actuales: NotificacionItem[],
  entrantes: NotificacionItem[],
): { lista: NotificacionItem[]; nuevos: NotificacionItem[] } {
  const idsExistentes = new Set(actuales.map((x) => x.id));
  const nuevos: NotificacionItem[] = [];
  for (const item of entrantes) {
    if (!idsExistentes.has(item.id)) {
      idsExistentes.add(item.id);
      nuevos.push(item);
    }
  }
  if (nuevos.length === 0) {
    return { lista: actuales, nuevos: [] };
  }
  const combinados = [...nuevos, ...actuales].sort((a, b) => b.id - a.id);
  return { lista: combinados, nuevos };
}
