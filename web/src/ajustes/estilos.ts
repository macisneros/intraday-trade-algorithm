/**
 * «Estilo» del modo básico: un juego conocido de 🔧 Ajustes Avanzados (umbral y filtros) ajustado a cada
 * marco temporal. Solo se tocan estas claves; el resto de ajustes avanzados queda como esté. Se guarda en el
 * perfil del modo básico (nucleo/perfiles_modo.py): no cambia los ajustes del modo avanzado.
 */

export type Estilo = 'Prudente' | 'Equilibrado' | 'Agresivo';

export const MARCOS_ESTILO = ['5m', '15m', '1h', '4h', '1D', '1W'] as const;

interface Valores {
  /** Umbral de fuerza; null = el recomendado de la app (sin umbral personalizado). */
  umbral: number | null;
  /** Filtro de mercado lateral (chop). */
  lateral: boolean;
  /** Anti-chasing: no entrar con el precio demasiado lejos del VWAP. */
  antiChasing: boolean;
  /** Espacio a niveles: true = bloquea la señal si hay un obstáculo cerca; false = solo avisa. */
  espacioBloquea: boolean;
  /** Exigir alineación con el marco mayor. */
  alineacion: boolean;
  /** Confirmación de entrada de 2 velas. */
  confirmacion: boolean;
}

/**
 * Tabla por marco. Criterios:
 * - Confirmación de 2 velas solo en marcos cortos (en 1h son 2 h de retraso; en 1D, 2 días).
 * - Alineación con el marco mayor no aplica en 1W (se compara consigo mismo).
 * - El filtro lateral pesa más intradía; en swing quita muchas señales.
 * - Anti-chasing: en 5m siempre (Stops ajustados, el precio vuelve al VWAP); en 15m–1D salvo Agresivo;
 *   en 1W solo Prudente (en tendencia semanal estar «estirado» es normal).
 */
const TABLA: Record<(typeof MARCOS_ESTILO)[number], Record<Estilo, Valores>> = {
  '5m': {
    Prudente: { umbral: 8, lateral: true, antiChasing: true, espacioBloquea: true, alineacion: true, confirmacion: true },
    Equilibrado: { umbral: null, lateral: true, antiChasing: true, espacioBloquea: true, alineacion: true, confirmacion: false },
    Agresivo: { umbral: 6.5, lateral: true, antiChasing: true, espacioBloquea: false, alineacion: false, confirmacion: false },
  },
  '15m': {
    Prudente: { umbral: 8, lateral: true, antiChasing: true, espacioBloquea: true, alineacion: true, confirmacion: true },
    Equilibrado: { umbral: null, lateral: true, antiChasing: true, espacioBloquea: true, alineacion: true, confirmacion: false },
    Agresivo: { umbral: 6, lateral: false, antiChasing: false, espacioBloquea: false, alineacion: false, confirmacion: false },
  },
  '1h': {
    Prudente: { umbral: 7.5, lateral: true, antiChasing: true, espacioBloquea: true, alineacion: true, confirmacion: false },
    Equilibrado: { umbral: null, lateral: true, antiChasing: true, espacioBloquea: true, alineacion: true, confirmacion: false },
    Agresivo: { umbral: 6, lateral: false, antiChasing: false, espacioBloquea: false, alineacion: false, confirmacion: false },
  },
  '4h': {
    Prudente: { umbral: 7.5, lateral: true, antiChasing: true, espacioBloquea: true, alineacion: true, confirmacion: false },
    Equilibrado: { umbral: null, lateral: false, antiChasing: true, espacioBloquea: true, alineacion: true, confirmacion: false },
    Agresivo: { umbral: 6, lateral: false, antiChasing: false, espacioBloquea: false, alineacion: false, confirmacion: false },
  },
  '1D': {
    Prudente: { umbral: 7.5, lateral: true, antiChasing: true, espacioBloquea: true, alineacion: true, confirmacion: false },
    Equilibrado: { umbral: null, lateral: false, antiChasing: true, espacioBloquea: true, alineacion: true, confirmacion: false },
    Agresivo: { umbral: 6, lateral: false, antiChasing: false, espacioBloquea: false, alineacion: false, confirmacion: false },
  },
  '1W': {
    Prudente: { umbral: 7, lateral: true, antiChasing: true, espacioBloquea: true, alineacion: false, confirmacion: false },
    Equilibrado: { umbral: 6.5, lateral: false, antiChasing: false, espacioBloquea: true, alineacion: false, confirmacion: false },
    Agresivo: { umbral: 5.5, lateral: false, antiChasing: false, espacioBloquea: false, alineacion: false, confirmacion: false },
  },
};

function aClaves(v: Valores): Record<string, unknown> {
  return {
    usar_umbral_personalizado: v.umbral != null,
    umbral_veredicto: v.umbral ?? 7,
    chasing_chop_activo: true,
    filtro_regimen_chop: v.lateral,
    filtro_anti_chasing: v.antiChasing,
    espacio_niveles_activo: true,
    filtro_espacio_niveles: v.espacioBloquea,
    filtro_calidad_vela: true,
    exigir_alineacion_mtf: v.alineacion,
    confirmacion_senales_activa: v.confirmacion,
    confirmacion_entrada_activa: v.confirmacion,
    confirmacion_entrada_velas: 2,
  };
}

const tablaDe = (marco: string) =>
  TABLA[(MARCOS_ESTILO as readonly string[]).includes(marco) ? (marco as keyof typeof TABLA) : '15m'];

/** 🔧 Ajustes Avanzados del estilo en ese marco (lo que se guarda al elegirlo). */
export function estiloParaMarco(estilo: Estilo, marco: string): Record<string, unknown> {
  return aClaves(tablaDe(marco)[estilo]);
}

/** Versión anterior (igual en todos los marcos), para reconocer lo ya guardado con ella. */
const ESTILOS_ANTERIORES: Record<Estilo, Record<string, unknown>> = {
  Prudente: aClaves({ umbral: 8, lateral: true, antiChasing: true, espacioBloquea: true, alineacion: true, confirmacion: true }),
  Equilibrado: aClaves({ umbral: null, lateral: true, antiChasing: true, espacioBloquea: true, alineacion: true, confirmacion: false }),
  Agresivo: aClaves({ umbral: 6, lateral: false, antiChasing: true, espacioBloquea: false, alineacion: false, confirmacion: false }),
};

export const DESCRIPCION_ESTILO: Record<Estilo, string> = {
  Prudente: 'Menos señales, más filtradas y confirmadas. Para ir con calma.',
  Equilibrado: 'Los ajustes recomendados de la app.',
  Agresivo: 'Más señales, con menos filtros. Más oportunidades, pero más ruido.',
};

/** Resumen legible de lo que hace el estilo en ese marco. */
export function resumenEstilo(estilo: Estilo, marco: string): string {
  const v = tablaDe(marco)[estilo];
  const si = (b: boolean) => (b ? 'sí' : 'no');
  const partes = [
    `fuerza mínima ${v.umbral == null ? '7 (recomendada)' : String(v.umbral).replace('.', ',')}`,
    `anti-chasing ${si(v.antiChasing)}`,
    `filtro de mercado lateral ${si(v.lateral)}`,
    `alineación con el marco mayor ${marco === '1W' ? 'no aplica' : si(v.alineacion)}`,
    `obstáculo cerca del objetivo ${v.espacioBloquea ? 'bloquea' : 'solo avisa'}`,
    `confirmación de 2 velas ${si(v.confirmacion)}`,
  ];
  return `En ${marco}: ${partes.join(' · ')}.`;
}

/**
 * Descripción de los 🔧 Ajustes Avanzados que se aplican en ese marco (interruptor «Usar configuración del modo
 * avanzado»). Solo nombra lo que está encendido; una casilla cuenta si también lo está su interruptor general.
 */
export function resumenAvanzado(v: Record<string, unknown>, marco: string): string {
  const on = (...claves: string[]) => claves.every((k) => v[k] === true);
  const num = (k: string) => String(Number(v[k])).replace('.', ',');
  const activos = [
    on('filtros_combustible_activos') && `volumen mínimo (RVOL ${num('rvol_min_senal')})`,
    on('chasing_chop_activo', 'filtro_regimen_chop') && 'filtro de mercado lateral',
    on('chasing_chop_activo', 'filtro_anti_chasing') && 'anti-chasing',
    on('moduladores_confluencia_activos') &&
      ['regimen', 'setup', 'rvol', 'ext_espacio'].some((k) => on(`mod_confluencia_${k}`)) &&
      'moduladores de confluencia',
    on('espacio_niveles_activo') &&
      (on('filtro_espacio_niveles') ? 'obstáculo cerca del objetivo bloquea' : 'obstáculo cerca del objetivo solo avisa'),
    on('espacio_niveles_activo', 'filtro_calidad_vela') && 'calidad de vela',
    marco !== '1W' && on('exigir_alineacion_mtf') && 'alineación con otros marcos',
    on('ponderacion_personalizada_activa') && 'ponderación propia',
    on('busqueda_direccional_1d') && `búsqueda en 1D (${String(v.modo_busqueda_1d).toLowerCase()})`,
    on('deteccion_agotamiento_activa', 'deteccion_desaceleracion_activa') && 'aviso de desaceleración',
    on('deteccion_agotamiento_activa', 'deteccion_divergencia_activa') && 'aviso de divergencia',
    on('confirmacion_senales_activa', 'confirmacion_entrada_activa') &&
      `confirmación de ${num('confirmacion_entrada_velas')} velas`,
    on('confirmacion_senales_activa', 'confirmacion_quiebre_activa') &&
      `confirmación de quiebre de ${num('confirmacion_quiebre_velas')} velas`,
    on('confirmacion_senales_activa', 'histeresis_activa') &&
      `mantiene la señal hasta fuerza ${num('histeresis_umbral_mantener')}`,
  ].filter((x): x is string => typeof x === 'string');
  const fuerza = on('usar_umbral_personalizado') ? num('umbral_veredicto') : '7 (recomendada)';
  return (
    `Configuración de tu modo avanzado en ${marco}: fuerza mínima ${fuerza}. ` +
    (activos.length ? `Activado: ${activos.join(' · ')}.` : 'Tienes todos los filtros apagados.')
  );
}

function igual(a: unknown, b: unknown): boolean {
  if (typeof a === 'number' || typeof b === 'number') return Math.abs(Number(a) - Number(b)) < 1e-9;
  return a === b;
}

function coincide(valores: Record<string, unknown>, claves: Record<string, unknown>): boolean {
  return Object.entries(claves).every(([k, v]) => {
    // Sin umbral personalizado el valor del umbral no se usa (vale el recomendado).
    if (k === 'umbral_veredicto' && claves.usar_umbral_personalizado === false) return true;
    // Sin confirmación de entrada, el número de velas no importa.
    if (k === 'confirmacion_entrada_velas' && claves.confirmacion_entrada_activa === false) return true;
    return igual(valores[k], v);
  });
}

export interface EstiloDetectado {
  estilo: Estilo | 'Personalizado';
  /** true si coincide con la versión anterior (igual en todos los marcos), aún no ajustada a este marco. */
  anterior: boolean;
}

/** Estilo que coincide con los ajustes guardados del marco, o «Personalizado» si se tocaron a mano. */
export function detectarEstilo(valores: Record<string, unknown> | null | undefined, marco: string): EstiloDetectado {
  if (!valores) return { estilo: 'Personalizado', anterior: false };
  const nombres: Estilo[] = ['Prudente', 'Equilibrado', 'Agresivo'];
  for (const e of nombres) if (coincide(valores, estiloParaMarco(e, marco))) return { estilo: e, anterior: false };
  for (const e of nombres) if (coincide(valores, ESTILOS_ANTERIORES[e])) return { estilo: e, anterior: true };
  return { estilo: 'Personalizado', anterior: false };
}
