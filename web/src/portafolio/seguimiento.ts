import type { CompraPortafolio, FilaRadar, PortafolioResponse } from '../api/tipos';
import { esVenta } from './ahora';
import { conPeso, cuantas, type Partes } from './partes';

const num = (v: unknown): number => (typeof v === 'number' && Number.isFinite(v) ? v : 0);
const cifra = (n: number) => String(Number(n.toFixed(4)));

/** Se avisa con 5 puntos de diferencia o, si el peso es pequeño, con una cuarta parte de él: ajustar menos es pagar comisiones. */
const banda = (peso: number) => Math.min(5, peso / 4);

/** Una compra para «📝 Registrar compras». `acciones` y `precio`: null si la app no sabe cuántas tocan o a cuánto está.
 * `suma`: ya hay una posición suya de ese activo. `parte`: cuál le toca a él, que cada activo va a su ritmo (null si no se
 * entra por partes o ya se hicieron todas). */
export type CompraPropuesta = Omit<CompraPortafolio, 'acciones' | 'precio'> & {
  acciones: number | null;
  precio: number | null;
  suma: boolean;
  parte: { n: number; de: number } | null;
};

export interface Seguimiento {
  filas: FilaRadar[];
  /** Lo que toca comprar ahora (entrando por partes, una). */
  compras: CompraPropuesta[];
}

const clave = (ticker: string, venta: boolean) => `${ticker}|${venta}`;
const parteDe = (compras: number, partes: number) => (partes > 1 && partes > compras ? { n: compras + 1, de: partes } : null);

/** Lo que tiene el portafolio de cada activo, juntando sus posiciones. */
function loQueTiene(ahora: PortafolioResponse) {
  const precioDe = new Map(ahora.filas.map((f) => [String(f.Ticker), num(f.Precio)]));
  const tengo = new Map<string, { ticker: string; venta: boolean; acciones: number; precio: number; compras: number }>();
  for (const p of (ahora.posiciones ?? []).filter((x) => x.suya)) {
    const k = clave(p.ticker, p.venta);
    const van = tengo.get(k);
    tengo.set(k, { ticker: p.ticker, venta: p.venta, acciones: (van?.acciones ?? 0) + p.acciones, precio: precioDe.get(p.ticker) || p.precio, compras: (van?.compras ?? 0) + (p.compras ?? 1) });
  }
  return { precioDe, tengo };
}

/** Todos los activos del portafolio sin decir cuántas acciones, para apuntar lo comprado cuando la app no propone nada: con
 * todo en su peso no toca comprar más. */
export function comprasSinProponer(filas: FilaRadar[], ahora: PortafolioResponse, partes: Partes): CompraPropuesta[] {
  if (!ahora.posiciones) return [];
  const { precioDe, tengo } = loQueTiene(ahora);
  const deAhora = new Map(ahora.filas.map((f) => [String(f.Ticker), f]));
  return filas.filter(conPeso).map((f) => {
    const [ticker, venta] = [String(f.Ticker), esVenta(f)];
    const t = tengo.get(clave(ticker, venta));
    const [sl, tp] = ['SL', 'TP'].map((c) => (ahora.gestion_riesgo_activa && num(deAhora.get(ticker)?.[c])) || null);
    return { ticker, venta, acciones: null, precio: t?.precio || precioDe.get(ticker) || null, sl, tp, suma: Boolean(t), tenia: t?.acciones ?? 0, parte: parteDe(t?.compras ?? 0, cuantas(partes, ticker)) };
  });
}

/** Las filas del portafolio guardado con cuánto tienes de cada activo y qué hacer para volver a su peso. Solo cuentan sus
 * posiciones, no las demás que haya en `ahora` (null si no se sabe cuáles son).
 *
 * Lo que vendiste después de tu última compra de un activo no se vuelve a pedir: lo decidiste tú (o su Stop).
 *
 * Los pesos se miden sobre el capital del portafolio (`monto`) o, si ya vale más, sobre lo que tienes de él: que suba no obliga
 * a vender. Haber puesto más de su capital, o bajarlo después, sí. */
export function seguir(filas: FilaRadar[], ahora: PortafolioResponse, monto: number, enPartes: Partes): Seguimiento | null {
  if (!ahora.posiciones || monto <= 0) return null;
  const paso = ahora.fraccionadas ? 10_000 : 1;
  const { precioDe, tengo } = loQueTiene(ahora);
  // De lo que ya saliste (por el Stop, en +1R…) no se pide volver a comprarlo.
  const vendidas = new Map((ahora.vendidas ?? []).map((v) => [clave(v.ticker, v.venta), v.acciones]));
  // Si no está en el portafolio y lo tienes, sobra.
  const dentro = new Set(filas.filter(conPeso).map((f) => clave(String(f.Ticker), esVenta(f))));
  const valor = [...tengo].reduce((s, [k, t]) => s + (dentro.has(k) ? t.acciones * t.precio : 0), 0);
  const puesto = ahora.posiciones.reduce((s, p) => s + (p.suya && dentro.has(clave(p.ticker, p.venta)) ? num(p.coste) : 0), 0);
  const base = Math.max(monto, puesto > monto ? (valor * monto) / puesto : valor);
  const parte = (k: string) => {
    const t = tengo.get(k);
    return t ? (100 * t.acciones * t.precio) / base : 0;
  };
  const sobra = (k: string) => {
    const t = tengo.get(k);
    return t ? `Sobra: ${t.venta ? 'recomprar' : 'vender'} ${cifra(t.acciones)}` : null;
  };

  const compras: Seguimiento['compras'] = [];
  const deAhora = new Map(ahora.filas.map((f) => [String(f.Ticker), f]));
  const salida = filas.map((f) => {
    const venta = esVenta(f);
    const k = clave(String(f.Ticker), venta);
    const peso = num(f['Peso óptimo']);
    const partes = cuantas(enPartes, String(f.Ticker));
    const fila = (hacer: string | null) => ({ ...f, Tienes: parte(k), 'Qué hacer': hacer });
    if (!dentro.has(k)) return fila(sobra(k));
    const t = tengo.get(k);
    const precio = t?.precio || precioDe.get(String(f.Ticker)) || 0;
    if (!precio) return fila(null);
    const hay = t?.acciones ?? 0;
    const objetivo = (base * peso) / 100 / precio;
    // Hasta terminar de entrar por partes solo se da por bueno si falta menos de media parte.
    const quedan = Math.max(1, partes - (t?.compras ?? 0));
    const margen = partes > Math.max(1, t?.compras ?? 0) ? Math.min(banda(peso), peso / partes / 2) : banda(peso);
    const falta = peso - parte(k);
    if (falta <= margen && -falta <= banda(peso)) return fila('✓ Bien');
    if (hay < objetivo) {
      const fuera = vendidas.get(k) ?? 0;
      // Hacia abajo: comprando nunca se pasa de su peso.
      const faltan = Math.floor((objetivo - hay - fuera) * paso + 1e-6) / paso;
      if (fuera && (faltan * paso < 1 - 1e-6 || falta - (100 * fuera * precio) / base <= margen)) return fila(`${venta ? 'Recompraste' : 'Vendiste'} ${cifra(fuera)}`);
      if (faltan * paso < 1 - 1e-6) return fila(hay ? '✓ Bien' : 'No llega para 1 acción');
      // Lo que falta, entre las partes que quedan: la última lo completa.
      const cada = Math.max(1, Math.floor((objetivo / partes) * paso + 1e-6), Math.floor((faltan / quedan) * paso + 1e-6)) / paso;
      const porPartes = partes > 1 && faltan > cada + 1e-9 ? ` (${cifra(cada)} por parte)` : '';
      const [sl, tp] = ['SL', 'TP'].map((c) => num(deAhora.get(String(f.Ticker))?.[c]) || null);
      compras.push({ ticker: String(f.Ticker), venta, acciones: Number((porPartes ? cada : faltan).toFixed(4)), precio, sl, tp, suma: hay > 0, tenia: hay, parte: parteDe(t?.compras ?? 0, partes) });
      return fila(`${venta ? 'Vender' : 'Comprar'} ${cifra(faltan)}${porPartes}`);
    }
    // Lo más cerca de su peso, sin quedarse sin ninguna.
    const quitar = Math.min(Math.round((hay - objetivo) * paso), Math.ceil(hay * paso) - 1) / paso;
    return fila(quitar > 0 ? `${venta ? 'Recomprar' : 'Vender'} ${cifra(quitar)}` : '✓ Bien');
  });

  const enTabla = new Set(filas.map((f) => clave(String(f.Ticker), esVenta(f))));
  const fuera = [...tengo].filter(([k]) => !enTabla.has(k));
  const sueltas = fuera.map(([k, t]) => ({
    Ticker: t.ticker, Dirección: t.venta ? 'Venta' : 'Compra', 'Peso óptimo': 0, Precio: t.precio, Tienes: parte(k), 'Qué hacer': sobra(k),
  }));
  return { filas: [...salida, ...sueltas], compras };
}
