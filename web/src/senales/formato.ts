import type { CSSProperties } from 'react';
import type { SenalHistorial } from '../api/tipos';

export const ESTADOS_EVALUADOS = ['A favor', 'En contra', 'Plano'];

/** Igual que `_fmt_num` de Streamlit: "-" si no hay número. */
export function fmtNum(v: number | null | undefined, f: (n: number) => string): string {
  return typeof v === 'number' && Number.isFinite(v) ? f(v) : '-';
}

const usd = (n: number) => `$${n.toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
const signo = (n: number) => `${n >= 0 ? '+' : ''}${n.toFixed(2)}%`;

export interface ColumnaSenal {
  id: keyof SenalHistorial;
  etiqueta: string;
  ayuda: string;
  texto: (s: SenalHistorial) => string;
}

const txt = (v: unknown) => (v === null || v === undefined || String(v).trim() === '' ? '-' : String(v));

/** Columnas de solo lectura de «Señales registradas» (mismos títulos y ayudas que Streamlit). */
export const COLUMNAS_SENALES: ColumnaSenal[] = [
  { id: 'fecha_ny', etiqueta: 'Fecha', ayuda: 'Día (hora de Nueva York) en que se generó la señal. Solo se graba una señal por día, marco, ticker y dirección.', texto: (s) => s.fecha_ny },
  { id: 'hora_ny', etiqueta: 'Hora NY', ayuda: 'Hora de cierre de la vela que disparó la señal, en horario de Nueva York.', texto: (s) => s.hora_ny },
  { id: 'ticker', etiqueta: 'Ticker', ayuda: 'Símbolo del activo que dio la señal.', texto: (s) => s.ticker },
  { id: 'marco', etiqueta: 'Marco', ayuda: 'Marco temporal en el que se evaluó la señal (5m, 15m, 1h, 4h, 1D o 1W).', texto: (s) => s.marco },
  { id: 'veredicto', etiqueta: 'Veredicto', ayuda: 'Dirección de la señal: COMPRA (apuesta a que sube) o VENTA (apuesta a que baja). Solo se graban veredictos accionables.', texto: (s) => s.veredicto },
  {
    id: 'origen',
    etiqueta: 'Origen',
    ayuda: 'En vivo: grabada en tiempo real mientras el mercado corría. Retrospectiva: grabada desde Modo Replay avanzando velas del pasado.',
    texto: (s) => (String(s.origen ?? '').trim().toLowerCase().startsWith('retro') ? '📼 Retrospectiva' : '🔴 En vivo'),
  },
  { id: 'precio_senal', etiqueta: 'Precio Señal', ayuda: 'Precio de cierre de la vela en la que se generó la señal. Es el precio de referencia para medir todo lo demás.', texto: (s) => fmtNum(s.precio_senal, usd) },
  { id: 'precio_actual', etiqueta: 'Precio Actual', ayuda: 'Último precio de cierre disponible en las velas descargadas (no es tiempo real tick a tick).', texto: (s) => fmtNum(s.precio_actual, usd) },
  { id: 'var_pct', etiqueta: 'Var %', ayuda: 'Resultado actual de la señal en %, ya ajustado a su dirección: positivo = va a favor (sube en COMPRA o baja en VENTA), negativo = va en contra. Vacío si aún no hay velas posteriores.', texto: (s) => fmtNum(s.var_pct, signo) },
  { id: 'max_favor_pct', etiqueta: 'Máx. a favor %', ayuda: 'Mayor avance a favor alcanzado después de la señal (MFE), en % sobre el precio de señal. Usa el máximo (COMPRA) o el mínimo (VENTA) de las velas posteriores. Indica cuánto pudo haberse ganado como máximo.', texto: (s) => fmtNum(s.max_favor_pct, (n) => `+${n.toFixed(2)}%`) },
  { id: 'max_contra_pct', etiqueta: 'Máx. en contra %', ayuda: 'Mayor retroceso en contra sufrido después de la señal (MAE), en % sobre el precio de señal. Indica qué tan lejos habría tenido que estar el Stop Loss para no saltar.', texto: (s) => fmtNum(s.max_contra_pct, (n) => `-${n.toFixed(2)}%`) },
  { id: 'estado', etiqueta: 'Estado', ayuda: 'A favor: Var % > +0.10%. En contra: Var % < -0.10%. Plano: entre ambos. Reciente: aún no hay velas cerradas después de la señal. Sin datos: el ticker no está cargado en el Radar actual.', texto: (s) => txt(s.estado) },
  { id: 'confluencia', etiqueta: 'Confluencia', ayuda: 'Puntaje de confluencia (de -10 a +10) en el momento de la señal: suma ponderada de estrategias, indicadores y flujo institucional. Cuanto más lejos de 0, más acuerdo entre señales.', texto: (s) => fmtNum(s.confluencia, (n) => n.toFixed(2)) },
  { id: 'setup', etiqueta: 'Setup', ayuda: 'Patrón detectado al generarse la señal (por ejemplo Pullback VWAP, Squeeze o Ruptura). Úsalo con el Resumen por Setup para ver cuáles funcionan mejor.', texto: (s) => txt(s.setup) },
  { id: 'regimen', etiqueta: 'Régimen', ayuda: 'Tipo de mercado en ese momento: tendencia (el precio se mueve con dirección clara) o rango/lateral (oscila sin dirección).', texto: (s) => txt(s.regimen) },
  { id: 'espacio', etiqueta: 'Espacio', ayuda: 'Distancia libre hasta el nivel clave más cercano en contra (máx./mín. de ayer, apertura, etc.), medida en múltiplos de R. Libre: no hay nivel antes del objetivo. X.XR (nivel): hay espacio parcial. Cerca: el nivel está a menos del mínimo exigido y puede frenar el movimiento.', texto: (s) => txt(s.espacio) },
  { id: 'objetivo_r', etiqueta: 'Objetivo', ayuda: 'Meta de ganancia usada para evaluar la señal, en múltiplos de R (riesgo). +1R = ganar lo mismo que se arriesga; +2R = el doble.', texto: (s) => txt(s.objetivo_r) },
  { id: 'metodo_r', etiqueta: 'Método de cálculo de R', ayuda: 'Fórmula con la que se calculó 1R (la distancia al Stop Loss), por ejemplo ATR + Piso mínimo. Señales con métodos distintos no son del todo comparables.', texto: (s) => txt(s.metodo_r) },
  { id: 'rvol', etiqueta: 'RVOL', ayuda: 'Volumen relativo: volumen actual dividido entre el volumen normal para esa misma franja horaria. 1.0 = normal; 2.0 = el doble de lo habitual (más interés en el activo).', texto: (s) => fmtNum(s.rvol, (n) => n.toFixed(2)) },
  { id: 'contexto_macro', etiqueta: 'Contexto Macro', ayuda: 'Escena macro activa al grabar (día normal, noticia, evento económico cercano, etc.) y el multiplicador que aplicó a la confluencia. Abre el detalle de la señal para ver todo.', texto: (s) => txt(s.contexto_macro) },
  { id: 'ajustes_avanzados', etiqueta: 'Ajustes Avanzados', ayuda: 'Resumen de los filtros y ponderaciones activos cuando se grabó la señal (umbral, filtros de calidad, MTF, desaceleración...). Sirve para comparar resultados entre configuraciones.', texto: (s) => txt(s.ajustes_avanzados) },
];

export const AYUDA_OPERADA = 'Márcala si tomaste esta operación en la vida real. Se guarda al instante y permite filtrar Solo operadas.';
export const AYUDA_NOTA = 'Comentario libre (por qué entraste, qué aprendiste...). Se guarda al instante.';

export function estiloEstado(estado: string): CSSProperties {
  if (estado === 'A favor') return { color: '#26a69a', fontWeight: 600 };
  if (estado === 'En contra') return { color: '#ef5350', fontWeight: 600 };
  return {};
}

export interface FiltrosSenales {
  busqueda: string;
  marcos: string[];
  veredicto: string | null;
  estado: string | null;
  origen: string | null;
  soloOperadas: boolean;
}

export const FILTROS_VACIOS: FiltrosSenales = { busqueda: '', marcos: [], veredicto: null, estado: null, origen: null, soloOperadas: false };

export function filtrarSenales(filas: SenalHistorial[], f: FiltrosSenales): SenalHistorial[] {
  const q = f.busqueda.trim().toUpperCase();
  return filas.filter((s) => {
    if (q && !String(s.ticker).toUpperCase().includes(q) && !String(s.nota ?? '').toUpperCase().includes(q)) return false;
    if (f.marcos.length && !f.marcos.includes(s.marco)) return false;
    if (f.veredicto && s.veredicto !== f.veredicto) return false;
    if (f.estado && s.estado !== f.estado) return false;
    if (f.origen) {
      const retro = String(s.origen ?? '').trim().toLowerCase().startsWith('retro');
      if ((f.origen === 'Retrospectiva') !== retro) return false;
    }
    if (f.soloOperadas && !s.operada) return false;
    return true;
  });
}

const media = (xs: number[]) => (xs.length ? xs.reduce((a, b) => a + b, 0) / xs.length : null);
const numeros = (xs: (number | null)[]) => xs.filter((x): x is number => typeof x === 'number' && Number.isFinite(x));

/** KPIs de la cabecera (mismo cálculo que Streamlit sobre las señales filtradas). */
export function kpisSenales(filas: SenalHistorial[]) {
  const ev = filas.filter((s) => ESTADOS_EVALUADOS.includes(s.estado));
  const nFav = ev.filter((s) => s.estado === 'A favor').length;
  const varProm = media(numeros(ev.map((s) => s.var_pct)));
  const mfeProm = media(numeros(ev.map((s) => s.max_favor_pct)));
  return {
    registradas: String(filas.length),
    aFavor: ev.length ? `${nFav}/${ev.length} (${((nFav / ev.length) * 100).toFixed(0)}%)` : '-',
    varProm: varProm === null ? '-' : signo(varProm),
    mfeProm: mfeProm === null ? '-' : `+${mfeProm.toFixed(2)}%`,
  };
}

export interface FilaResumenSetup {
  Setup: string;
  Señales: number;
  'A favor (%)': string;
  'Var % prom.': string;
  'Máx. a favor prom.': string;
  'Máx. en contra prom.': string;
}

/** Resumen por Setup (igual que `nucleo.senales_detalle.resumen_por_setup`). */
export function resumenPorSetup(filas: SenalHistorial[]): FilaResumenSetup[] {
  const grupos = new Map<string, SenalHistorial[]>();
  for (const s of filas) {
    const etq = String(s.setup ?? '-').trim() || '-';
    grupos.set(etq, [...(grupos.get(etq) ?? []), s]);
  }
  const salida: FilaResumenSetup[] = [];
  for (const [setup, grp] of grupos) {
    const ev = grp.filter((s) => ESTADOS_EVALUADOS.includes(s.estado));
    const nFav = ev.filter((s) => s.estado === 'A favor').length;
    salida.push({
      Setup: setup,
      Señales: grp.length,
      'A favor (%)': ev.length ? `${((nFav / ev.length) * 100).toFixed(1)}%` : '-',
      'Var % prom.': fmtNum(media(numeros(ev.map((s) => s.var_pct))), signo),
      'Máx. a favor prom.': fmtNum(media(numeros(ev.map((s) => s.max_favor_pct))), (n) => `+${n.toFixed(2)}%`),
      'Máx. en contra prom.': fmtNum(media(numeros(ev.map((s) => s.max_contra_pct))), (n) => `-${n.toFixed(2)}%`),
    });
  }
  // Orden estable por número de señales (de más a menos).
  return salida.sort((a, b) => b.Señales - a.Señales);
}

export const AYUDAS_RESUMEN: Record<keyof FilaResumenSetup, string> = {
  Setup: 'Patrón detectado al generarse la señal.',
  Señales: 'Total de señales grabadas con ese Setup (según los filtros actuales).',
  'A favor (%)': 'Porcentaje de señales evaluadas (A favor, En contra o Plano) que hoy van A favor.',
  'Var % prom.': 'Resultado medio actual de las señales del Setup, en % y ajustado a su dirección.',
  'Máx. a favor prom.': 'Promedio del mayor avance a favor (MFE) tras la señal: el potencial típico de ganancia.',
  'Máx. en contra prom.': 'Promedio del mayor retroceso en contra (MAE) tras la señal: cuánto suele moverse en tu contra antes de decidir.',
};
