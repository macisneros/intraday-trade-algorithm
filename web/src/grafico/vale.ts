import type { GraficoResponse, NivelVale, PosicionGrafico, ValeGrafico } from '../api/tipos';
import { textoPrecio } from '../util/pares';
import { COLOR_OPERACION, cuenta, operacionVisible } from './operacion';

/** ⚖️ Panel «¿Vale la pena?»: lo que queda hasta el próximo freno entre lo que hay hasta el Stop. Solo son distancias:
 * no dice qué es más probable. */

/** Pegado al Stop la división se dispara: por encima de esto da igual cuánto. */
export const TOPE_VALE = 5;

/** Con la operación en pérdida el valor es negativo: 0, tu entrada; −1, tu Stop. */
export const COLOR_PERDIENDO = '#fb923c';

export const colorVale = (v: number) => (v < 0 ? COLOR_PERDIENDO : v >= 1 ? COLOR_OPERACION.gana : COLOR_OPERACION.pierde);

export const textoVale = (v: number) => (v < 0 ? `−${Math.round(-v * 100)}%` : v >= TOPE_VALE ? `${TOPE_VALE}+` : v.toFixed(2));

/** Para la leyenda, al pasar el ratón. */
export const leyendaVale = (v: number) =>
  v >= 0 ? `¿Vale la pena? ${textoVale(v)}` : v <= -1 ? 'Perdiendo: llegó al Stop' : `Perdiendo: ${Math.round(-v * 100)}% del camino al Stop`;

interface Contexto {
  vale: ValeGrafico;
  signo: 1 | -1;
  /** Tu operación abierta; sin ella se mide como si entraras en cada vela. */
  op: PosicionGrafico | null;
  /** Su Stop (el tuyo o el que habría propuesto la app). */
  stop: number | null;
  propuesto: boolean;
}

const OBJETIVO_APP = 'el objetivo que pondría la app';

const positivo = (v: unknown): v is number => typeof v === 'number' && Number.isFinite(v) && v > 0;

function contexto(datos: GraficoResponse): Contexto | null {
  const vale = datos.vale;
  if (!vale) return null;
  const visible = operacionVisible(datos);
  const op = visible && visible.cerrada_ts == null ? visible : null;
  if (!op) return { vale, signo: vale.direccion === 'VENTA' ? -1 : 1, op, stop: null, propuesto: true };
  const propuesto = !positivo(op.sl);
  return {
    vale,
    signo: op.direccion.toUpperCase() === 'SHORT' ? -1 : 1,
    op,
    stop: positivo(op.sl) ? op.sl : (vale.propuestos[op.id ?? ''] ?? null),
    propuesto,
  };
}

interface Medida {
  ratio: number | null;
  freno: NivelVale | null;
  queda: number | null;
  stop: number;
  arriesga: number;
  llego: boolean;
  /** Cuánto va en contra de tu entrada; 0 si ganas o no hay operación. */
  pierde: number;
}

function medir(c: Contexto, precio: number, niveles: NivelVale[], distancia: number | null | undefined): Medida | null {
  const stop = c.op ? c.stop : positivo(distancia) ? precio - c.signo * distancia : null;
  if (stop === null || !positivo(precio)) return null;
  const tp = c.op?.tp;
  // Sin operación, como mucho el objetivo que pondría la app: un nivel muy lejano no es lo que ibas a ganar.
  const r = c.vale.objetivo_r;
  const propio = positivo(tp)
    ? [{ nombre: 'tu objetivo', valor: tp }]
    : !c.op && positivo(r) && positivo(distancia)
      ? [{ nombre: OBJETIVO_APP, valor: precio + c.signo * distancia * r }]
      : [];
  const frenos = [...niveles.map((n) => ({ ...n, nombre: `el ${n.nombre}` })), ...propio]
    .filter((n) => (n.valor - precio) * c.signo > 0)
    .sort((a, b) => (a.valor - b.valor) * c.signo);
  const freno = frenos[0] ?? null;
  const queda = freno ? Math.abs(freno.valor - precio) : null;
  const arriesga = (precio - stop) * c.signo;
  const pierde = c.op ? Math.max(0, ((c.op.entrada as number) - precio) * c.signo) : 0;
  return {
    freno,
    queda,
    stop,
    arriesga,
    llego: positivo(tp) && (precio - tp) * c.signo >= 0,
    pierde,
    // Perdiendo no se divide: al caer hacia el Stop la división sube, y parecería que cada vez compensa más.
    ratio: queda !== null && arriesga > 0 && pierde === 0 ? Math.min(queda / arriesga, TOPE_VALE) : null,
  };
}

/** Lo que se dibuja: la división o, perdiendo, qué parte del camino de tu entrada a tu Stop lleva recorrida, en negativo. */
function valorDe(c: Contexto, m: Medida | null): number | null {
  if (!m) return null;
  if (!c.op || m.pierde <= 0) return m.ratio;
  const riesgo = ((c.op.entrada as number) - m.stop) * c.signo;
  return riesgo > 0 && m.arriesga > 0 ? -m.pierde / riesgo : -1;
}

const distanciaDe = (c: Contexto, s: ValeGrafico['stops'][number] | undefined) => (c.signo > 0 ? s?.compra : s?.venta);

/** La línea, al cierre de cada vela: desde que entraste o, sin operación, en todas. Sin valor donde no se puede medir
 * (ningún nivel delante). */
export function puntosVale(datos: GraficoResponse): { time: number; value: number | null }[] {
  const c = contexto(datos);
  if (!c) return [];
  const stops = new Map(c.vale.stops.map((s) => [s.time, s]));
  const punto = (v: { time: number; close: number }) => {
    const niveles = c.vale.dias.filter((d) => d.time <= v.time).at(-1)?.niveles ?? [];
    return { time: v.time, value: valorDe(c, medir(c, v.close, niveles, distanciaDe(c, stops.get(v.time)))) };
  };
  const { op } = c;
  const velas = op ? datos.velas.filter((v) => cuenta(op, v.time, datos.marco)) : datos.velas;
  // Recién abierta, la última vela cerrada, para que haya de dónde partir.
  return (velas.length || datos.rango_hasta_ts != null ? velas : datos.velas.slice(-1)).map(punto);
}

/** Los puntos sin otro al lado: no hay línea que trazar hasta ellos y se pintan sueltos. */
export function sueltosVale(datos: GraficoResponse): { time: number; value: number }[] {
  const puntos = puntosVale(datos);
  return puntos.flatMap((p, i) => (p.value !== null && puntos[i - 1]?.value == null && puntos[i + 1]?.value == null ? [{ time: p.time, value: p.value }] : []));
}

const medirAhora = (c: Contexto, precio: number, niveles: NivelVale[]) => medir(c, precio, niveles, distanciaDe(c, c.vale.stops.at(-1)));

/** Con el precio de la vela en curso o de la fantasma. */
export function valeEnCurso(datos: GraficoResponse, precio: number): number | null {
  const c = contexto(datos);
  return c ? valorDe(c, medirAhora(c, precio, c.vale.ahora)) : null;
}

export interface ResumenVale {
  texto: string;
  /** No compensa: queda menos por ganar que por perder, o ya pasó el Stop. */
  alerta: boolean;
  /** Tu operación no tiene Stop: se mide con el que habría propuesto la app. */
  sinStop: boolean;
}

export function resumenVale(datos: GraficoResponse, vivo: { close: number } | null): ResumenVale | null {
  const c = contexto(datos);
  const precio = vivo?.close ?? datos.ultimo_cierre;
  if (!c || !positivo(precio)) return null;
  // Con la última vela cerrada, los niveles que contaban en ella.
  const m = medirAhora(c, precio, vivo ? c.vale.ahora : (c.vale.dias.at(-1)?.niveles ?? []));
  if (!m) return null;
  const usd = (v: number) => textoPrecio(v, datos.ticker, precio);
  const elStop = !c.op ? 'el Stop que pondría la app' : c.propuesto ? 'el Stop que habría propuesto la app' : 'tu Stop';
  const inicio = `${c.op ? 'Con tu operación' : c.signo > 0 ? 'Si compraras' : 'Si vendieras en corto'}, a ${usd(precio)}: `;
  const hastaStop = `hasta ${elStop} (${usd(m.stop)}) hay ${usd(m.arriesga)}`;
  const sinStop = Boolean(c.op) && c.propuesto;
  if (m.arriesga <= 0) return { texto: `${inicio}el precio ya pasó ${elStop} (${usd(m.stop)})${c.propuesto ? '' : ', que era tu punto de salida'}.`, alerta: true, sinStop };
  if (m.pierde > 0)
    return {
      texto: `${inicio}vas perdiendo, el precio está ${usd(m.pierde)} en contra de tu entrada (${usd(c.op?.entrada as number)}), y ${hastaStop}: llevas el ${Math.round(-(valorDe(c, m) ?? 0) * 100)}% del camino. Que el Stop esté cerca no es motivo para aguantar ni para comprar más.`,
      alerta: true,
      sinStop,
    };
  if (m.llego) return { texto: `${inicio}el precio ya llegó a tu objetivo (${usd(c.op?.tp as number)}); ${hastaStop}.`, alerta: false, sinStop };
  if (m.ratio === null || m.queda === null || !m.freno)
    return { texto: `${inicio}no hay ningún nivel ${c.signo > 0 ? 'por encima' : 'por debajo'}, así que no se puede medir lo que queda; ${hastaStop}.`, alerta: false, sinStop };
  const compensa = m.ratio >= 1;
  return {
    texto: `${inicio}hasta ${m.freno.nombre} (${usd(m.freno.valor)}) quedan ${usd(m.queda)} y ${hastaStop}. ${textoVale(m.ratio)}: ${m.freno.nombre === OBJETIVO_APP ? 'camino libre, ningún nivel antes de ese objetivo.' : compensa ? 'queda más por ganar que por perder.' : 'arriesgas más de lo que queda por ganar.'}`,
    alerta: !compensa,
    sinStop,
  };
}
