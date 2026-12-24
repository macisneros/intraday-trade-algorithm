import type { CapturaPortafolio, OptimizacionResponse, ParametrosOptimizar } from '../api/tipos';
import { esSimple, nombreObjetivo, PERIODOS, usaTasa } from './optimizar';

/** El reparto que se ve al construir y con qué se calculó. */
export interface Calculado {
  datos: OptimizacionResponse;
  params: ParametrosOptimizar;
  marco: string;
}

export interface Cambios {
  pesos: string[];
  motivos: string[];
}

const pct = (v: number | undefined, sin: string) => (v === undefined ? sin : `${v.toFixed(1)} %`);
const dia = (iso: string) => iso.slice(0, 10).split('-').reverse().join('/');
/** Hasta una décima es del redondeo: no cuenta como cambio. */
const REDONDEO = 0.1001;
const pesosDe = (r: OptimizacionResponse) => new Map(r.filas.map((f) => [String(f.Ticker), Number(f['Peso óptimo'] ?? 0)]));

/** Lo elegido que cuenta con ese objetivo y ya no es lo mismo. */
function parametros(antes: ParametrosOptimizar, ahora: ParametrosOptimizar): string[] {
  const o = ahora.objetivo;
  const campos: [string, boolean, (p: ParametrosOptimizar) => string][] = [
    ['el objetivo', true, (p) => nombreObjetivo(p.objetivo)],
    ['el histórico', !esSimple(o), (p) => PERIODOS.find((x) => x.value === p.periodo)?.label ?? p.periodo],
    ['la tasa libre de riesgo', usaTasa(o), (p) => `${p.tasa_libre} %`],
    ['el peso mínimo por activo', !esSimple(o), (p) => `${p.peso_min} %`],
    ['el peso máximo por activo', !esSimple(o), (p) => `${p.peso_max} %`],
    ['el peso máximo por sector', !esSimple(o), (p) => `${p.max_sector} %`],
    ['la volatilidad máxima', o === 'max_rendimiento', (p) => `${p.volatilidad_max} %`],
    ['el rendimiento mínimo', o === 'min_vol_rendimiento', (p) => `${p.rendimiento_min} %`],
    ['la confianza', o === 'min_cvar', (p) => `${p.confianza} %`],
    ['la prima del mercado', o === 'black_litterman' && antes.objetivo === o, (p) => `${p.prima_mercado} %`],
  ];
  const opiniones = (p: ParametrosOptimizar) => JSON.stringify((p.opiniones ?? []).map((x) => [x.activo, x.contra, x.rendimiento, x.confianza]));
  return [
    ...campos.filter(([, cuenta, valor]) => cuenta && valor(antes) !== valor(ahora)).map(([que, , valor]) => `Cambió ${que}: de ${valor(antes)} a ${valor(ahora)}.`),
    ...(o === 'black_litterman' && antes.objetivo === o && opiniones(antes) !== opiniones(ahora) ? ['Cambiaron tus opiniones.'] : []),
  ];
}

/** En qué se diferencia el reparto a la vista del que se guardó y por qué. null si es el mismo.
 * `sinRadar`: sus activos que ya no están en el radar. */
export function cambiosDesde(guardado: CapturaPortafolio, ahora: Calculado, sinRadar: string[]): Cambios | null {
  const o = guardado.optimizacion;
  if (!o) return null;
  const [antes, hoy] = [pesosDe(o.resultado), pesosDe(ahora.datos)];
  const distintos = [...new Set([...antes.keys(), ...hoy.keys()])]
    .filter((t) => !antes.has(t) || !hoy.has(t) || Math.abs(antes.get(t)! - hoy.get(t)!) > REDONDEO)
    .sort((a, b) => Math.abs((hoy.get(b) ?? 0) - (antes.get(b) ?? 0)) - Math.abs((hoy.get(a) ?? 0) - (antes.get(a) ?? 0)));
  const noEntran = [...antes.keys()].filter((t) => !hoy.has(t) && !sinRadar.includes(t));
  const nuevos = [...hoy.keys()].filter((t) => !antes.has(t));
  // Estaban en el portafolio, pero sin cierres para repartirles dinero.
  const conHistorico = nuevos.filter((t) => guardado.filas.some((f) => f.Ticker === t));
  const entran = nuevos.filter((t) => !conHistorico.includes(t));
  const ventas = o.resultado.filas.filter((f) => f.Dirección === 'Venta' && hoy.has(String(f.Ticker))).map((f) => String(f.Ticker));
  if (!distintos.length && !ventas.length) return null;
  // El sector de cada activo solo cuenta si hay un máximo por sector.
  const sector = new Map(ahora.datos.filas.map((f) => [String(f.Ticker), String(f.Sector ?? '')]));
  const otroSector =
    esSimple(ahora.params.objetivo) || ahora.params.max_sector >= 100
      ? []
      : o.resultado.filas.filter((f) => f.Sector && sector.get(String(f.Ticker)) && f.Sector !== sector.get(String(f.Ticker))).map((f) => `${f.Ticker} pasó de ${f.Sector} a ${sector.get(String(f.Ticker))}`);
  const motivos = [
    ...(sinRadar.length ? [`Ya no están en tu radar: ${sinRadar.join(', ')}.`] : []),
    ...(noEntran.length ? [`No entran en este reparto: ${noEntran.join(', ')}.`] : []),
    ...(entran.length ? [`No estaban en el guardado: ${entran.join(', ')}.`] : []),
    ...(conHistorico.length ? [`Ahora sí tienen histórico suficiente: ${conHistorico.join(', ')}.`] : []),
    ...(ventas.length ? [`Contaban como venta y aquí cuentan como compra: ${ventas.join(', ')}.`] : []),
    ...(otroSector.length ? [`Cambió su sector: ${otroSector.join(', ')}.`] : []),
    ...parametros(o.params, ahora.params),
  ];
  const objetivo = ahora.params.objetivo;
  if (objetivo === 'mismo_riesgo') {
    motivos.push(`Usa los precios y los Stops de ahora${guardado.marco === ahora.marco ? '' : `, en ${ahora.marco} (se guardó en ${guardado.marco})`}.`);
  } else if (!esSimple(objetivo)) {
    const [a, b] = [dia(o.resultado.hasta), dia(ahora.datos.hasta)];
    if (a !== b) motivos.push(`Usa los cierres hasta el ${b}; el guardado, hasta el ${a}.`);
    else if (!motivos.length) motivos.push('Los días son los mismos: se corrigió algún cierre después de guardarlo, o hay varios repartos casi igual de buenos.');
  }
  return { pesos: distintos.map((t) => `${t} ${pct(antes.get(t), 'no estaba')} → ${pct(hoy.get(t), 'fuera')}`), motivos };
}
