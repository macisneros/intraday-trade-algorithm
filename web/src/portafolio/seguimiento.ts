import type { CompraPortafolio, FilaRadar, PortafolioResponse } from '../api/tipos';
import { esVenta } from './ahora';
import { fmtDinero } from './formato';
import { conPeso, cuantas, type Partes } from './partes';

const num = (v: unknown): number => (typeof v === 'number' && Number.isFinite(v) ? v : 0);
const cifra = (n: number) => String(Number(n.toFixed(4)));
/** Las acciones y cuánto dinero son. */
const conDinero = (acciones: number, precio: number) => {
  const usd = acciones * precio;
  return `${cifra(acciones)} · ${usd < 10 ? fmtDinero(usd) : `$${Math.round(usd).toLocaleString('en-US')}`}`;
};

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
  /** No hay compra que registrar: ya se tiene todo lo del reparto o no queda dinero para ninguna. */
  completo: boolean;
  /** Dinero puesto por encima del capital del portafolio (0 si no llega al 1 %). */
  deMas: number;
  /** Lo que queda de su capital por poner, contando todas sus posiciones. */
  libre: number;
  /** Activos de los que hay que vender algo. */
  vender: string[];
  /** Los del reparto que pasan de su peso: no hay compra que partir. */
  pasados: string[];
  /** Las acciones que faltan de cada activo, entre todas sus partes. */
  faltan: Record<string, number>;
  /** Lo que costaría llegar a todos los pesos, si no cabe en `libre` (0 si cabe): las compras van recortadas a lo que queda. */
  noCabe: number;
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

/** Todos los activos del portafolio sin decir cuántas acciones, para apuntar lo comprado cuando la app no sabe cuánto
 * toca (sin capital, sin precio o si saliste de alguno). */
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
 * Lo que vendiste después de tu última compra de un activo no se vuelve a pedir: lo decidiste tú (o su Stop). Si saliste del
 * todo, no se propone nada de él hasta que vuelvas a entrar. Lo que vendiste para volver a su peso no llega en `vendidas`.
 *
 * Los pesos se miden sobre el dinero que hay de verdad: el capital del portafolio con lo que ganaron sus ventas (`monto`) y lo
 * que van ganando o perdiendo las que tienes.
 *
 * Las compras se reparten el dinero que queda de verdad (`libre`): si algo se pasa de su peso, las demás suben al venderlo.
 * `ajustado`: vender también lo que se pasa poco, porque entre todos dejan a otro sin dinero (lo decide ella sola). */
export function seguir(filas: FilaRadar[], ahora: PortafolioResponse, monto: number, enPartes: Partes, ajustado = false): Seguimiento | null {
  if (!ahora.posiciones || monto <= 0) return null;
  const paso = ahora.fraccionadas ? 10_000 : 1;
  const { precioDe, tengo } = loQueTiene(ahora);
  // De lo que ya saliste (por el Stop, en +1R…) no se pide volver a comprarlo.
  const vendidas = new Map((ahora.vendidas ?? []).map((v) => [clave(v.ticker, v.venta), v.acciones]));
  // Si no está en el portafolio y lo tienes, sobra.
  const dentro = new Set(filas.filter(conPeso).map((f) => clave(String(f.Ticker), esVenta(f))));
  const valor = [...tengo].reduce((s, [k, t]) => s + (dentro.has(k) ? t.acciones * t.precio : 0), 0);
  const suyas = ahora.posiciones.filter((p) => p.suya);
  const lasDeDentro = suyas.filter((p) => dentro.has(clave(p.ticker, p.venta)));
  const puesto = lasDeDentro.reduce((s, p) => s + num(p.coste), 0);
  // Lo que van ganando: una venta gana cuando baja.
  const ganan = (de: typeof suyas) =>
    de.reduce((s, p) => s + (p.coste ? (p.venta ? -1 : 1) * (p.acciones * (tengo.get(clave(p.ticker, p.venta))?.precio ?? p.precio) - p.coste) : 0), 0);
  const libre = Math.max(0, monto - suyas.reduce((s, p) => s + num(p.coste), 0));
  const base = puesto > monto ? (valor * monto) / puesto : Math.max(monto + ganan(lasDeDentro), valor);
  const parte = (k: string) => {
    const t = tengo.get(k);
    return t ? (100 * t.acciones * t.precio) / base : 0;
  };
  // Lo que se enseña es sobre todo lo que tienes de él, para que nunca sume más de 100 %.
  const total = [...tengo.values()].reduce((s, t) => s + t.acciones * t.precio, 0);
  const deTodo = Math.max(monto + ganan(suyas), total);
  const tienes = (k: string) => {
    const t = tengo.get(k);
    return t ? (100 * t.acciones * t.precio) / deTodo : 0;
  };
  const sobra = (k: string) => {
    const t = tengo.get(k);
    if (t) vender.add(t.ticker);
    return t ? `Sobra: ${t.venta ? 'recomprar' : 'vender'} ${conDinero(t.acciones, t.precio)}` : null;
  };

  const faltas: { i: number; faltan: number; cada: number; precio: number; justo: number; compra: Omit<CompraPropuesta, 'acciones'> }[] = [];
  let completo = dentro.size > 0;
  let cuesta = 0;
  const vender = new Set<string>();
  const pasados: string[] = [];
  const deAhora = new Map(ahora.filas.map((f) => [String(f.Ticker), f]));
  const salida: FilaRadar[] = filas.map((f, i) => {
    const venta = esVenta(f);
    const k = clave(String(f.Ticker), venta);
    const peso = num(f['Peso óptimo']);
    const partes = cuantas(enPartes, String(f.Ticker));
    const fila = (hacer: string | null) => ({ ...f, Tienes: tienes(k), 'Qué hacer': hacer });
    const incompleta = (hacer: string | null) => {
      completo = false;
      return fila(hacer);
    };
    if (!dentro.has(k)) return fila(sobra(k));
    const t = tengo.get(k);
    const precio = t?.precio || precioDe.get(String(f.Ticker)) || 0;
    if (!precio) return incompleta(null);
    const hay = t?.acciones ?? 0;
    const objetivo = (base * peso) / 100 / precio;
    // Hasta terminar de entrar por partes solo se da por bueno si falta menos de media parte.
    const quedan = Math.max(1, partes - (t?.compras ?? 0));
    const margen = partes > Math.max(1, t?.compras ?? 0) ? Math.min(banda(peso), peso / partes / 2) : banda(peso);
    const falta = peso - parte(k);
    if (falta <= margen && -falta <= (ajustado ? 0 : banda(peso))) return fila('✓ Bien');
    if (hay < objetivo) {
      const fuera = vendidas.get(k) ?? 0;
      // Hacia abajo: comprando nunca se pasa de su peso.
      const faltan = Math.floor((objetivo - hay - fuera) * paso + 1e-6) / paso;
      if (fuera && (!hay || faltan * paso < 1 - 1e-6 || falta - (100 * fuera * precio) / base <= margen)) return incompleta(`${venta ? 'Recompraste' : 'Vendiste'} ${cifra(fuera)}`);
      if (faltan * paso < 1 - 1e-6) return hay ? fila('✓ Bien') : incompleta('No llega para 1 acción');
      // Lo que falta, entre las partes que quedan: la última lo completa.
      const cada = Math.max(1, Math.floor((faltan / quedan) * paso + 1e-6)) / paso;
      const [sl, tp] = ['SL', 'TP'].map((c) => num(deAhora.get(String(f.Ticker))?.[c]) || null);
      cuesta += faltan * precio;
      const compra = { ticker: String(f.Ticker), venta, precio, sl, tp, suma: hay > 0, tenia: hay, parte: parteDe(t?.compras ?? 0, partes) };
      faltas.push({ i, faltan, cada: partes > 1 ? cada : faltan, precio, justo: ((falta - margen) * base) / 100, compra });
      return incompleta(null); // Se dice abajo, cuando se sabe cuánto cuesta todo.
    }
    // Lo más cerca de su peso, sin quedarse sin ninguna.
    const quitar = Math.min(Math.round((hay - objetivo) * paso), Math.ceil(hay * paso) - 1) / paso;
    if (quitar <= 0) return fila('✓ Bien');
    vender.add(String(f.Ticker));
    pasados.push(String(f.Ticker));
    return fila(`${venta ? 'Recomprar' : 'Vender'} ${conDinero(quitar, precio)}`);
  });

  const enTabla = new Set(filas.map((f) => clave(String(f.Ticker), esVenta(f))));
  const fuera = [...tengo].filter(([k]) => !enTabla.has(k));
  const sueltas = fuera.map(([k, t]) => ({
    Ticker: t.ticker, Dirección: t.venta ? 'Venta' : 'Compra', 'Peso óptimo': 0, Precio: t.precio, Tienes: tienes(k), 'Qué hacer': sobra(k),
  }));
  // Si no llega para todo, a cada una le toca lo mismo en proporción a lo que le falta.
  const cabe = cuesta <= libre * 1.01;
  const compras: Seguimiento['compras'] = [];
  const porComprar: Seguimiento['faltan'] = {};
  // Sin nada que vender, solo faltan los puntos que los demás llevan de más sin pasarse: no se avisa si aun así quedan en su peso.
  let quedanLejos = false;
  for (const { i, faltan, cada, precio, justo, compra } of faltas) {
    const recorta = (n: number) => (cabe ? n : Math.floor(((n * libre) / cuesta) * paso + 1e-6) / paso);
    const todas = recorta(faltan);
    if (!cabe && todas * precio < justo) quedanLejos = true;
    if (!todas || (!cabe && todas * precio < 1)) {
      salida[i]['Qué hacer'] = 'No alcanza todavía';
      continue;
    }
    const una = Math.max(1 / paso, recorta(cada));
    porComprar[compra.ticker] = todas;
    const porPartes = todas > una + 1e-9;
    compras.push({ ...compra, acciones: Number((porPartes ? una : todas).toFixed(4)) });
    salida[i]['Qué hacer'] = `${compra.venta ? 'Vender' : 'Comprar'} ${conDinero(todas, precio)}${porPartes ? ` (${cifra(una)} por parte)` : ''}`;
  }
  if (quedanLejos && !vender.size && !ajustado) return seguir(filas, ahora, monto, enPartes, true);
  // Con menos de un 1 % del capital (o de lo que cuesta la acción más barata) no cabe ninguna compra: el resto ya está puesto.
  const precios = filas.filter(conPeso).map((f) => precioDe.get(String(f.Ticker)) || 0);
  const sinDinero = !compras.length && libre < Math.max(monto / 100, ahora.fraccionadas || !precios.length ? 0 : Math.min(...precios) / 1.01);
  return {
    filas: [...salida, ...sueltas],
    compras,
    completo: completo || sinDinero,
    deMas: puesto > monto * 1.01 ? puesto - monto : 0,
    libre,
    vender: [...vender],
    pasados,
    faltan: porComprar,
    noCabe: cabe || (!vender.size && !quedanLejos) ? 0 : cuesta,
  };
}

/** Las dos formas de contar unas partes nuevas cuando ya se compró algo de ese activo. */
export interface OpcionesPartes {
  venta: boolean;
  /** Compras que ya lleva, y acciones que faltan. */
  hechas: number;
  faltan: number;
  /** `mas`: tantas compras desde ahora; `total`: tantas contando las hechas. En cuántas compras queda y de cuánto es cada una. */
  mas: { compras: number; cada: string };
  total: { compras: number; cada: string };
}

/** null si no hay nada que elegir: no se ha comprado nada, no falta nada, ya van tantas compras como partes o las dos formas
 * dan lo mismo. */
export function opcionesPartes(filas: FilaRadar[], ahora: PortafolioResponse, monto: number, enPartes: Partes, ticker: string, n: number): OpcionesPartes | null {
  const fila = filas.find((f) => String(f.Ticker) === ticker);
  if (!fila) return null;
  const venta = esVenta(fila);
  const es = (p: { ticker: string; venta: boolean; suya: boolean }) => p.suya && p.ticker === ticker && p.venta === venta;
  const hechas = (ahora.posiciones ?? []).reduce((s, p) => s + (es(p) ? (p.hechas ?? 0) : 0), 0);
  if (!hechas || n <= hechas) return null;
  const nuevas: Partes = { todos: typeof enPartes === 'number' ? enPartes : enPartes.todos, de: { ...(typeof enPartes === 'number' ? {} : enPartes.de), [ticker]: n } };
  const posiciones = ahora.posiciones?.map((p) => (es(p) ? { ...p, compras: 0 } : p));
  const faltan = seguir(filas, { ...ahora, posiciones }, monto, nuevas)?.faltan[ticker] ?? 0;
  const enteras = !ahora.fraccionadas;
  if (!faltan || (enteras && faltan <= n - hechas)) return null;
  const en = (compras: number) => {
    const van = enteras ? Math.min(compras, faltan) : compras;
    const una = faltan / van;
    // Con acciones enteras, unas compras llevan una más que otras.
    const cuantasAcciones = enteras && !Number.isInteger(una) ? `${Math.floor(una)} o ${Math.ceil(una)}` : cifra(una);
    return { compras: van, cada: `${cuantasAcciones} ${una === 1 ? 'acción' : 'acciones'}` };
  };
  return { venta, hechas, faltan, mas: en(n), total: en(n - hechas) };
}
