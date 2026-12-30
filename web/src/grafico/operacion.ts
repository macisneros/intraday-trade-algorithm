import type { GraficoResponse, PosicionGrafico } from '../api/tipos';
import { textoPrecio } from '../util/pares';
import { gananciaAbierta, textoGanancia } from './tituloPestana';

/** 📌 Panel «Tu operación» del gráfico inferior: lo que ganas o pierdes desde que entraste, tu máximo y lo que has devuelto. */

interface VelaCorta {
  time: number;
  high: number;
  low: number;
  close: number;
}

const SEGUNDOS: Record<string, number> = { '5m': 300, '15m': 900, '1h': 3600, '4h': 14400, '1D': 86400, '1W': 604800 };

export const COLOR_OPERACION = { gana: '#26a69a', pierde: '#ef5350', maximo: '#facc15', venta: '#29b6f6' } as const;

export const colorOperacion = (pct: number) => (pct >= 0 ? COLOR_OPERACION.gana : COLOR_OPERACION.pierde);

export const textoPct = (v: number) => `${v > 0 ? '+' : ''}${v.toFixed(2)}%`;

const corta = (p: PosicionGrafico) => p.direccion.toUpperCase() === 'SHORT';

const ventasDe = (p: PosicionGrafico) => p.ventas ?? [];

/** Las acciones con las que se mide: las que quedan y las ya vendidas; `null` si no se sabe. */
const cantidadTotal = (p: PosicionGrafico) => (typeof p.cantidad === 'number' ? ventasDe(p).reduce((a, v) => a + v.cantidad, p.cantidad) : null);

/** Cuánto gana (o pierde) toda la operación con ese precio, en % de su entrada y sin comisiones: lo cobrado en las
 * ventas anteriores a `antesDe` más lo que valen las acciones que quedaban entonces. */
export function pctOperacion(p: PosicionGrafico, precio: number, antesDe = Infinity): number {
  const pct = (x: number) => (x / (p.entrada as number) - 1) * (corta(p) ? -100 : 100);
  const total = cantidadTotal(p);
  const hechas = ventasDe(p).filter((v) => v.time < antesDe);
  if (!total || !hechas.length) return pct(precio);
  const vendidas = hechas.reduce((a, v) => a + v.cantidad, 0);
  return (hechas.reduce((a, v) => a + v.cantidad * pct(v.precio), 0) + (total - vendidas) * pct(precio)) / total;
}

/** Lo que lleva con la vela en curso (o la fantasma); `null` si ya estaba cerrada cuando empezó. */
export const pctEnCurso = (p: PosicionGrafico, x: { time: number; close: number }) =>
  typeof p.cerrada_ts === 'number' && x.time > p.cerrada_ts ? null : pctOperacion(p, x.close);

const enDolares = (p: PosicionGrafico, pct: number, cantidad: number | null, ticker: string) =>
  gananciaAbierta([{ ...p, cantidad }], (p.entrada as number) * (1 + (pct / 100) * (corta(p) ? -1 : 1)), ticker);

/** Ese % en dólares, con todas las acciones de la operación y sin comisiones; `null` si no se sabe cuántas son. */
export const usdOperacion = (p: PosicionGrafico, pct: number, ticker: string) => enDolares(p, pct, cantidadTotal(p), ticker);

/** Para el eje: «+$227», o el % si no se sabe cuántas acciones son. Sin centavos desde $100. */
export function textoEje(p: PosicionGrafico | null, pct: number, ticker: string): string {
  const usd = p ? usdOperacion(p, pct, ticker) : null;
  if (usd === null) return textoPct(pct);
  if (Math.abs(usd) < 0.005) return '$0';
  return Math.abs(usd) >= 100 ? textoGanancia(Math.round(usd)).replace(/\.00$/, '') : textoGanancia(usd);
}

/** Para la leyenda: «+0.26% (+$58.91)». */
export function textoConUsd(p: PosicionGrafico, pct: number, ticker: string): string {
  const usd = usdOperacion(p, pct, ticker);
  return usd === null ? textoPct(pct) : `${textoPct(pct)} (${textoGanancia(usd)})`;
}

/** La vela ya tiene parte de la operación dentro: termina después de la entrada. */
export const cuenta = (p: PosicionGrafico, time: number, marco: string) => time + (SEGUNDOS[marco] ?? 300) > (p.desde_ts as number);

/** La operación que se ve en el panel: la última abierta en la que entraste, antes las reales que las ficticias. Sin
 * ninguna abierta, la última que cerraste, mientras se vea en el gráfico. */
export function operacionVisible(datos: GraficoResponse): PosicionGrafico | null {
  const vale = (p: PosicionGrafico) => typeof p.entrada === 'number' && p.entrada > 0 && typeof p.desde_ts === 'number';
  const validas = (datos.posiciones ?? []).filter(vale);
  const reales = validas.filter((p) => !p.ficticia);
  const abierta = [...(reales.length ? reales : validas)].sort((a, b) => (b.desde_ts as number) - (a.desde_ts as number))[0];
  if (abierta) return abierta;
  const c = datos.operacion_cerrada;
  const [primera, ultima] = [datos.velas[0], datos.velas.at(-1)];
  if (!c || !vale(c) || typeof c.cerrada_ts !== 'number' || !primera || !ultima) return null;
  // Con una ventana Desde/Hasta de antes de entrar, no se ve.
  return c.cerrada_ts >= primera.time && (datos.rango_hasta_ts == null || cuenta(c, ultima.time, datos.marco)) ? c : null;
}

/** Lo que llevaba al cierre de cada vela, desde la de la entrada hasta la de la salida. Recién abierta, sin ninguna
 * vela cerrada aún, solo tu entrada (0 %), para que ya se vean el Stop y el objetivo. */
export function puntosOperacion(datos: GraficoResponse): { time: number; value: number }[] {
  const p = operacionVisible(datos);
  if (!p) return [];
  const tam = SEGUNDOS[datos.marco] ?? 300;
  const puntos = datos.velas
    .filter((v) => cuenta(p, v.time, datos.marco) && v.time <= (p.cerrada_ts ?? Infinity))
    .map((v) => ({ time: v.time, value: pctOperacion(p, v.close, v.time + tam) }));
  const ultima = datos.velas.at(-1);
  return !puntos.length && ultima && datos.rango_hasta_ts == null ? [{ time: ultima.time, value: 0 }] : puntos;
}

interface Maximo {
  precio: number;
  time: number;
  solo_dia: boolean;
  pct: number;
  /** Fue justo al vender. */
  venta?: boolean;
}

/** Lo máximo que llegó a ganar toda la operación, contando la vela en curso si empezó después de entrar. */
function maximoOperacion(p: PosicionGrafico, vivo: VelaCorta | null): Maximo | null {
  const todos: Maximo[] = [
    ...(p.mejores ?? []).map((m) => ({ ...m, pct: pctOperacion(p, m.precio, m.time + (m.solo_dia ? 86400 : 300)) })),
    ...ventasDe(p).map((v) => ({ precio: v.precio, time: v.time, solo_dia: false, pct: pctOperacion(p, v.precio, v.time), venta: true })),
  ];
  if (vivo && typeof p.cerrada_ts !== 'number' && vivo.time > (p.desde_ts as number)) {
    const precio = corta(p) ? vivo.low : vivo.high;
    todos.push({ precio, time: vivo.time, solo_dia: false, pct: pctOperacion(p, precio) });
  }
  return todos.reduce<Maximo | null>((a, b) => (!a || b.pct > a.pct ? b : a), null);
}

/** Puntos del máximo y de las ventas (la última, tu salida), cada uno en la vela del gráfico en la que pasó, si se ve. */
export function marcasOperacion(datos: GraficoResponse, vivo: VelaCorta | null) {
  const p = operacionVisible(datos);
  if (!p) return { maximo: [], ventas: [] };
  const horas = datos.velas.map((v) => v.time);
  if (vivo && vivo.time > (horas.at(-1) ?? -Infinity)) horas.push(vivo.time);
  const enVela = (ts: number) =>
    datos.rango_hasta_ts != null && ts >= (horas.at(-1) ?? 0) + (SEGUNDOS[datos.marco] ?? 300) ? undefined : horas.filter((x) => x <= ts).at(-1);
  const max = maximoOperacion(p, vivo);
  const enMaximo = max ? enVela(max.time) : undefined;
  const ventas = new Map<number, number>();
  for (const v of ventasDe(p)) {
    const h = enVela(v.time);
    if (h !== undefined) ventas.set(h, pctOperacion(p, v.precio, v.time));
  }
  return {
    maximo: max && enMaximo !== undefined && max.pct > 0 ? [{ time: enMaximo, value: max.pct }] : [],
    ventas: [...ventas].map(([time, value]) => ({ time, value })).sort((a, b) => a.time - b.time),
  };
}

const dos = (n: number) => String(n).padStart(2, '0');

/** «el 29/12, vela de las 09:35»; las horas del gráfico son las de Nueva York escritas como UTC. */
function cuando(m: { time: number; solo_dia?: boolean; venta?: boolean }, exacta = false): string {
  const d = new Date(m.time * 1000);
  const dia = `el ${dos(d.getUTCDate())}/${dos(d.getUTCMonth() + 1)}`;
  const hora = `${dos(d.getUTCHours())}:${dos(d.getUTCMinutes())}`;
  if (m.solo_dia) return dia;
  return exacta ? `${dia} a las ${hora}` : m.venta ? `${dia} a las ${hora}, al vender` : `${dia}, vela de las ${hora}`;
}

/** Desde esta ganancia máxima, haber devuelto la mitad o más sale en naranja: por debajo es ruido. */
const MAXIMO_QUE_CUENTA = 0.2;

export interface ResumenOperacion {
  ahora: string;
  maximo: string;
  /** Ya devolvió al menos la mitad de una ganancia que contaba. */
  alerta: boolean;
  sinStop: boolean;
  /** Cuántas operaciones abiertas hay en ese activo además de esta. */
  otras: number;
  cerrada: boolean;
  /** Ya vendiste una parte y queda otra abierta. */
  porPartes: boolean;
}

export function resumenOperacion(datos: GraficoResponse, vivo: VelaCorta | null, precio: number | null | undefined): ResumenOperacion | null {
  const p = operacionVisible(datos);
  if (!p) return null;
  const cerrada = typeof p.cerrada_ts === 'number';
  // En una cerrada el precio de ahora ya no cuenta: está todo vendido.
  const deAhora = cerrada ? (ventasDe(p).at(-1)?.precio ?? null) : precio;
  if (typeof deAhora !== 'number' || !Number.isFinite(deAhora)) return null;
  const pct = pctOperacion(p, deAhora);
  const enPrecio = (v: number) => textoPrecio(v, datos.ticker, deAhora);
  const desde = `desde ${p.promediada ? 'tu precio medio de ' : ''}${enPrecio(p.entrada as number)}`;
  const max = maximoOperacion(p, vivo);
  const cobrado = ventasDe(p).reduce<number | null>((a, v) => {
    const g = gananciaAbierta([{ ...p, cantidad: v.cantidad }], v.precio, datos.ticker);
    return a === null || g === null ? null : a + g;
  }, 0);
  const queda = gananciaAbierta([p], deAhora, datos.ticker);
  const porPartes = !cerrada && ventasDe(p).length > 0;

  let ahora: string;
  if (cerrada) ahora = `Cerrada ${cuando({ time: p.cerrada_ts as number }, true)}: ${pct < -0.005 ? 'perdiste' : 'ganaste'} ${textoConUsd(p, pct, datos.ticker)} ${desde}`;
  else if (porPartes)
    ahora = `Vas en total en ${textoConUsd(p, pct, datos.ticker)} ${desde}${cobrado !== null && queda !== null ? `: ${textoGanancia(cobrado)} en lo que ya vendiste y ${textoGanancia(queda)} en lo que queda abierto` : ''}`;
  else ahora = `Vas en ${textoConUsd(p, pct, datos.ticker)} ${desde}`;

  let maximo: string;
  let alerta = false;
  if (!max) maximo = 'Aún no ha cerrado ninguna vela desde que entraste.';
  else if (max.pct < 0.005) maximo = cerrada ? 'No llegó a ir a tu favor.' : 'Todavía no ha ido a tu favor.';
  else if (pct >= max.pct - 0.005) maximo = cerrada ? 'Saliste en lo máximo que llegaste a ganar.' : 'Estás en lo máximo que has llegado a ganar.';
  else {
    const llegaste = `Llegaste a ${textoPct(max.pct)} (${enPrecio(max.precio)}, ${cuando(max)})`;
    const devuelto = Math.round(((max.pct - pct) / max.pct) * 100);
    if (cerrada) {
      const [a, b] = [usdOperacion(p, max.pct, datos.ticker), usdOperacion(p, pct, datos.ticker)];
      const menos = a !== null && b !== null ? textoGanancia(a - b).slice(1) : `un ${(max.pct - pct).toFixed(2)}%`;
      maximo = `${llegaste}: saliste con ${menos} menos que en ese máximo.`;
    } else {
      maximo = `${llegaste}: ${pct > 0 ? `has devuelto el ${Math.min(devuelto, 99)}% de lo que ganabas.` : `has devuelto toda esa ganancia${pct < -0.005 ? ' y ahora pierdes' : ''}.`}`;
      alerta = max.pct >= MAXIMO_QUE_CUENTA && devuelto >= 50;
    }
  }
  const abiertas = (datos.posiciones ?? []).filter((x) => x.ficticia === p.ficticia).length;
  return {
    ahora: p.ficticia ? `🧪 Ficticia. ${ahora}` : ahora,
    maximo,
    alerta,
    sinStop: !cerrada && !(typeof p.sl === 'number' && p.sl > 0),
    otras: cerrada ? 0 : Math.max(0, abiertas - 1),
    cerrada,
    porPartes,
  };
}
