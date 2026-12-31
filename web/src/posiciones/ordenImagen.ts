import type { DetallePosAbierta, OrdenLeida } from '../api/tipos';
import { LOTE, clasePar, monedas, redondearCantidad, simboloYahoo } from '../util/pares';

// Lo que se compra con un lote en los brókers de CFD, en las unidades de la app. En lo demás cambia con el bróker.
const POR_LOTE: Record<string, number> = { XAUUSD: 100, XAGUSD: 5000 };

/** La imagen lista para enviar: sin los datos ocultos de la foto y no más grande de lo que la IA lee. */
export async function prepararImagen(archivo: Blob): Promise<{ imagen: string; tipo: string }> {
  const mapa = await createImageBitmap(archivo);
  const escala = Math.min(1, 2576 / Math.max(mapa.width, mapa.height));
  const lienzo = document.createElement('canvas');
  lienzo.width = Math.max(1, Math.round(mapa.width * escala));
  lienzo.height = Math.max(1, Math.round(mapa.height * escala));
  const ctx = lienzo.getContext('2d');
  if (!ctx) throw new Error('El navegador no pudo abrir la imagen.');
  // Fondo blanco: una captura con transparencia quedaría en negro al pasarla a JPEG.
  ctx.fillStyle = '#fff';
  ctx.fillRect(0, 0, lienzo.width, lienzo.height);
  ctx.drawImage(mapa, 0, 0, lienzo.width, lienzo.height);
  mapa.close();
  let url = lienzo.toDataURL('image/png');
  if (url.length > 6_000_000) url = lienzo.toDataURL('image/jpeg', 0.92);
  const [cabeza, imagen] = url.split(',');
  return { imagen, tipo: cabeza.slice(5, cabeza.indexOf(';')) };
}

const enNy = (t: Date): [string, string] => {
  const s = t.toLocaleString('sv-SE', { timeZone: 'America/New_York' });
  return [s.slice(0, 10), s.slice(11, 16)];
};

/** [día, hora] de la orden en Nueva York; vacío lo que no se ve. Si la imagen no dice su zona, la de `suelta`. */
export function momentoNy(o: OrdenLeida, suelta: 'local' | 'NY'): [string, string] {
  if (!o.hora) return [o.fecha, ''];
  const zona = o.zona || (suelta === 'NY' ? 'NY' : '');
  // Solo con la hora, la orden es de hoy.
  const dia = o.fecha || (zona === 'NY' ? enNy(new Date())[0] : new Date().toLocaleDateString('sv-SE'));
  if (zona === 'NY') return [dia, o.hora];
  const t = new Date(`${dia}T${o.hora}:00${zona}`);
  return Number.isNaN(t.getTime()) ? [dia, o.hora] : enNy(t);
}

/** Si hay que preguntar de dónde es la hora: la imagen no lo dice y este equipo no va con la de Nueva York. */
export const horaDudosa = (o: OrdenLeida) => o.hora !== '' && !o.zona && momentoNy(o, 'local').join() !== momentoNy(o, 'NY').join();

/** Los campos del formulario; null lo que no se ve en la imagen. */
export function camposDeOrden(o: OrdenLeida) {
  const ticker = simboloYahoo(o.ticker);
  let cantidad = o.cantidad ?? (o.importe && o.precio && !clasePar(ticker) ? o.importe / o.precio : null);
  if (cantidad && o.unidad === 'lotes') cantidad *= clasePar(ticker) === 'divisa' ? LOTE : (POR_LOTE[ticker] ?? 1);
  return {
    ticker,
    direccion: o.lado === 'venta' ? ('SHORT' as const) : ('LONG' as const),
    precio: o.precio,
    cantidad: cantidad ? redondearCantidad(cantidad, ticker) : null,
    sl: o.stop,
    tp: o.objetivo,
    comision: o.comision,
    apalancamiento: o.apalancamiento,
  };
}

type Abierta = Pick<DetallePosAbierta, 'ticker' | 'direccion' | 'cantidad' | 'precio_entrada'>;

/** Lo que hace falta para registrarla y no se ve en la imagen. */
export function faltaEn(o: OrdenLeida) {
  const c = camposDeOrden(o);
  return { ticker: !c.ticker, precio: !c.precio, cantidad: !c.cantidad, fecha: !o.fecha, hora: !o.hora };
}

/** «Compra · 840.11 SMCI a 26.9 · 2026-12-29 09:32 NY». Sin `momento`, con la hora tal como sale en la imagen. */
export function resumenOrden(o: OrdenLeida, momento?: [string, string]): string {
  const lado = { compra: 'Compra', venta: 'Venta', no_se_ve: '' }[o.lado];
  const que = [o.cantidad && `${o.cantidad}${o.unidad === 'lotes' ? ' lotes de' : ''}`, o.ticker, o.precio && `a ${o.precio}`].filter(Boolean).join(' ');
  const cuando = momento ? `${momento.join(' ')} NY` : `${o.fecha} ${o.hora}`.trim();
  return [lado, que, cuando].filter(Boolean).join(' · ');
}

/** El resto de lo leído, para comprobarlo: «Stop: 25 · Objetivo: no sale · Comisión: 0.15». */
export const detalleOrden = (o: OrdenLeida): string =>
  [`Stop: ${o.stop ?? 'no sale'}`, `Objetivo: ${o.objetivo ?? 'no sale'}`, `Comisión: ${o.comision ?? 'no sale'}`, o.apalancamiento && o.apalancamiento > 1 ? `Apalancamiento: ×${o.apalancamiento}` : '']
    .filter(Boolean)
    .join(' · ');

/** Si esa posición abierta puede ser esta misma orden, ya registrada. */
export function esLaMisma(o: OrdenLeida, a: Abierta): boolean {
  const c = camposDeOrden(o);
  return a.ticker === c.ticker && a.direccion === c.direccion && Math.abs(a.cantidad - (c.cantidad ?? 0)) < 0.01 && Math.abs(a.precio_entrada - (c.precio ?? 0)) < 0.01;
}

/** Lo raro de la orden, que hay que confirmar. `suyas`: las posiciones abiertas de ese activo. */
export function dudasDeOrden(o: OrdenLeida, suyas: Abierta[]): string[] {
  const c = camposDeOrden(o);
  const clase = clasePar(c.ticker);
  const dudas: string[] = [];
  if (o.clase === 'opcion') dudas.push('Es una opción, y la app no lleva opciones: su precio y su ganancia no saldrían bien.');
  if (o.efecto === 'cierra') dudas.push('Parece una orden de cierre. Si con ella cerraste una posición, cancela y ciérrala desde su fila de la tabla.');
  else if (o.efecto === 'no_se_ve' && suyas.some((a) => a.direccion !== c.direccion)) dudas.push(`Ya tienes una posición contraria en ${c.ticker}. Si con esta orden la cerraste, cancela y ciérrala desde su fila de la tabla.`);
  else if (o.efecto === 'no_se_ve' && o.lado === 'venta') dudas.push('Es una venta: se registrará como SHORT. Si vendiste algo que ya tenías, cancela.');
  if (o.estado === 'pendiente') dudas.push('La orden aparece pendiente: su precio real puede ser otro.');
  if (o.estado === 'cancelada') dudas.push('La orden aparece cancelada o rechazada.');
  if (o.estado === 'no_se_ve' && o.efecto !== 'abre') dudas.push('La imagen no dice si la orden se ejecutó.');
  if (o.unidad === 'lotes' && clase !== 'divisa' && !(c.ticker in POR_LOTE)) dudas.push(`Viene en lotes, y lo que vale un lote depende de tu bróker: se registrarán ${c.cantidad} unidades.`);
  if (o.moneda && !clase && o.moneda !== 'USD') dudas.push(`Los precios están en ${o.moneda}, y la app cuenta las acciones en dólares.`);
  const esperada = monedas(c.ticker)[1];
  if (o.moneda && clase === 'cripto' && o.moneda !== esperada && !(o.moneda.startsWith('USD') && esperada === 'USD')) dudas.push(`Los precios están en ${o.moneda}, no en ${esperada}.`);
  return dudas;
}
