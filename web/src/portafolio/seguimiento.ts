import type { CompraPortafolio, FilaRadar, PortafolioResponse } from '../api/tipos';
import { esVenta } from './ahora';
import { fmtDinero } from './formato';
import { conPeso, cuantas, repartoIgual, type Partes } from './partes';
import { clasePar, cuantasTexto, redondearCantidad } from '../util/pares';
import { toleranciaPlan } from '../basico/semaforo';

const num = (v: unknown): number => (typeof v === 'number' && Number.isFinite(v) ? v : 0);
const cifra = (n: number, ticker = '') => String(redondearCantidad(n, ticker));
/** Con sus centavos: es lo que se paga. */
const enDinero = (usd: number) => fmtDinero(usd);

/** Cuántas acciones son las de «Qué hacer», que ahí solo dice el dinero: salen en su globo. */
export const ACCIONES_QUE_HACER = 'Acciones de «Qué hacer»';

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
  /** De los que saliste y por eso no se pide comprar: se puede decir de volver. */
  salidos: string[];
  /** Las acciones que faltan de cada activo, entre todas sus partes. */
  faltan: Record<string, number>;
  /** Lo que costaría llegar a todos los pesos, si no cabe en `libre` (0 si cabe): las compras van recortadas a lo que queda. */
  noCabe: number;
}

const clave = (ticker: string, venta: boolean) => `${ticker}|${venta}`;
/**
 * Partes enteras ya puestas de un activo: lo comprado desde que se eligieron sus partes entre lo que mide una (`total`, lo
 * que había que poner entonces, entre todas). Por lo invertido, no por cuántas compras: con 1,4 partes puestas va por la
 * segunda, y la siguiente compra es lo que le falta a ella (0,6 de una parte); las demás, de una parte entera. Con la
 * holgura de no poder comprar trozos de acción (19 acciones son la parte de 19,2).
 */
export function partesPuestas(compradas: number, total: number, partes: number, paso: number): number {
  if (partes <= 1 || total <= 0 || compradas <= 0) return 0;
  const una = total / partes;
  const holgura = Math.min(toleranciaPlan(una), una / 2);
  let p = 0;
  while (p < partes && compradas + holgura + 1e-9 >= hastaParte(total, partes, p + 1, paso)) p++;
  return p;
}

/** Lo que hay que llevar comprado al terminar la parte `p`, redondeado a lo que se puede comprar (acciones enteras, o con
 * sus decimales): así, sin trozos, cada parte es de 1 o 2 acciones cuando le tocan 1,14, y todas suman justo el total. */
export function hastaParte(total: number, partes: number, p: number, paso: number): number {
  return Math.round(((total * Math.min(p, partes)) / partes) * paso + 1e-6) / paso;
}

const parteDe = (compras: number, partes: number) => (partes > 1 && partes > compras ? { n: compras + 1, de: partes } : null);

/** Lo que tiene el portafolio de cada activo, juntando sus posiciones. */
function loQueTiene(ahora: PortafolioResponse) {
  const precioDe = new Map(ahora.filas.map((f) => [String(f.Ticker), num(f.Precio)]));
  const tengo = new Map<string, { ticker: string; venta: boolean; acciones: number; nuevas: number; precio: number; compras: number; sl: number | null; tp: number | null }>();
  for (const p of (ahora.posiciones ?? []).filter((x) => x.suya)) {
    const k = clave(p.ticker, p.venta);
    const van = tengo.get(k);
    tengo.set(k, { ticker: p.ticker, venta: p.venta, acciones: (van?.acciones ?? 0) + p.acciones, nuevas: (van?.nuevas ?? 0) + (p.nuevas ?? p.acciones), precio: precioDe.get(p.ticker) || p.precio, compras: (van?.compras ?? 0) + (p.compras ?? 1), sl: van?.sl ?? p.sl ?? null, tp: van?.tp ?? p.tp ?? null });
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
    // Se suma a una posición abierta: los suyos.
    const [sl, tp] = t ? [t.sl, t.tp] : ['SL', 'TP'].map((c) => (ahora.gestion_riesgo_activa && num(deAhora.get(ticker)?.[c])) || null);
    return { ticker, venta, acciones: null, precio: t?.precio || precioDe.get(ticker) || null, sl, tp, suma: Boolean(t), tenia: t?.acciones ?? 0, parte: parteDe(t?.compras ?? 0, cuantas(partes, ticker)) };
  });
}

/** Las filas del portafolio guardado con cuánto tienes de cada activo y qué hacer para volver a su peso. Solo cuentan sus
 * posiciones, no las demás que haya en `ahora` (null si no se sabe cuáles son).
 *
 * Lo que vendiste después de tu última compra de un activo no se vuelve a pedir: lo decidiste tú (o su Stop). Si saliste del
 * todo, no se propone nada de él hasta que vuelvas a entrar o digas de volver a comprarlo (`salidos`). Lo que vendiste para volver a su peso no llega en `vendidas`.
 *
 * Los pesos se miden sobre el dinero que hay de verdad: el capital del portafolio con lo que ganaron sus ventas (`monto`) y lo
 * que van ganando o perdiendo las que tienes.
 *
 * Las compras se reparten el dinero que queda de verdad (`libre`): si algo se pasa de su peso, las demás suben al venderlo.
 * `ajustado`: vender también lo que se pasa poco, porque entre todos dejan a otro sin dinero (lo decide ella sola).
 *
 * Lo que le falta a un activo que ya se da por bueno (dentro de su margen, o sin dinero para una acción más) no se queda
 * parado: se reparte entre los que aún tienen compras, en proporción a su peso (`extra`, puntos de peso de más de cada uno;
 * lo calcula ella sola). */
export function seguir(filas: FilaRadar[], ahora: PortafolioResponse, monto: number, enPartes: Partes, ajustado = false, extra?: Map<string, number>): Seguimiento | null {
  if (!ahora.posiciones || monto <= 0) return null;
  /** Las criptos se compran por dinero aunque no tengas las acciones fraccionadas. */
  const conTrozos = (ticker: string) => ahora.fraccionadas || clasePar(ticker) !== '';
  const pasoDe = (ticker: string) => (clasePar(ticker) ? 1e8 : ahora.fraccionadas ? 10_000 : 1);
  /** `una`: la siguiente compra; `quedan`: cuántas partes faltan contándola. Lo que queda después se reparte entre las
   * demás: si todas son casi iguales (sin trozos, de una acción más o menos), «por parte»; si no, lo que queda y en cuántas
   * (así el texto siempre suma lo que se pide). */
  const orden = (ticker: string, verbo: string, n: number, precio: number, una?: number, quedan = 2): FilaRadar => {
    const resto = una ? redondearCantidad(n - una, ticker) : 0;
    const k = Math.max(1, quedan - 1);
    const media = resto / k;
    const enteras = pasoDe(ticker) === 1;
    const [menor, mayor] = enteras ? [Math.min(una ?? 0, Math.max(1, Math.floor(media))), Math.max(una ?? 0, Math.ceil(media))] : [0, 0];
    const casiIgual = enteras ? mayor - menor <= 1 : Math.abs((una ?? 0) - media) * precio < Math.max(0.01, (una ?? 0) * precio * 0.01);
    const cada = (texto: (k: number) => string) =>
      !una
        ? ''
        : !casiIgual
          ? ` (${texto(una)} ahora y ${texto(resto)} en ${k} ${k === 1 ? 'parte' : 'partes'})`
          : enteras && mayor > menor
            ? ` (${texto(menor)} o ${texto(mayor)} por parte)`
            : ` (${texto(una)} por parte)`;
    // Siempre el dinero; cuántas acciones son (enteras o con trozos), en su globo.
    return { 'Qué hacer': `${verbo} ${enDinero(n * precio)}${cada((k) => enDinero(k * precio))}`, [ACCIONES_QUE_HACER]: `${cuantasTexto(n, ticker)}${cada((k) => cifra(k, ticker))}` };
  };
  const { precioDe, tengo } = loQueTiene(ahora);
  // De lo que ya saliste (por el Stop, en +1R…) no se pide volver a comprarlo.
  const vendidas = new Map((ahora.vendidas ?? []).map((v) => [clave(v.ticker, v.venta), v.acciones]));
  // Si no está en el portafolio y lo tienes, sobra.
  const dentro = new Set(filas.filter(conPeso).map((f) => clave(String(f.Ticker), esVenta(f))));
  const valor = [...tengo].reduce((s, [k, t]) => s + (dentro.has(k) ? t.acciones * t.precio : 0), 0);
  const suyas = ahora.posiciones.filter((p) => p.suya);
  /** Lo que pagaste por sus posiciones de ese activo. */
  const invertido = (k: string) => suyas.reduce((acc, p) => acc + (clave(p.ticker, p.venta) === k ? num(p.coste) : 0), 0);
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
    return t ? orden(t.ticker, `Sobra: ${t.venta ? 'recomprar' : 'vender'}`, t.acciones, t.precio) : null;
  };

  const faltas: { i: number; faltan: number; cada: number; quedan: number; precio: number; justo: number; compra: Omit<CompraPropuesta, 'acciones'>; meta: number; tiene: number }[] = [];
  let completo = dentro.size > 0;
  let cuesta = 0;
  // Dinero que les falta a los que ya se dan por buenos, y peso de los que aún tienen compras: para repartirlo.
  let parado = 0;
  const abiertos = new Map<string, number>();
  // Los que ya están bien (o no llegan para una acción) pero pueden recibir acciones de más con lo que sobre al final.
  const bienes: { i: number; meta: number; tiene: number; precio: number; compra: Omit<CompraPropuesta, 'acciones'> }[] = [];
  const vender = new Set<string>();
  const pasados: string[] = [];
  const salidos: string[] = [];
  const deAhora = new Map(ahora.filas.map((f) => [String(f.Ticker), f]));
  const salida: FilaRadar[] = filas.map((f, i) => {
    const venta = esVenta(f);
    const k = clave(String(f.Ticker), venta);
    const peso = num(f['Peso óptimo']) + (extra?.get(k) ?? 0);
    const partes = cuantas(enPartes, String(f.Ticker));
    const paso = pasoDe(String(f.Ticker));
    const fila = (hacer: string | FilaRadar | null) => ({ ...f, Tienes: tienes(k), 'Invertido $': invertido(k), ...(typeof hacer === 'object' ? (hacer ?? { 'Qué hacer': null }) : { 'Qué hacer': hacer }) });
    const incompleta = (hacer: string | FilaRadar | null) => {
      completo = false;
      return fila(hacer);
    };
    if (!dentro.has(k)) return fila(sobra(k));
    const t = tengo.get(k);
    const precio = t?.precio || precioDe.get(String(f.Ticker)) || 0;
    if (!precio) return incompleta(null);
    const hay = t?.acciones ?? 0;
    const objetivo = (base * peso) / 100 / precio;
    // Lo que ya había cuando se eligieron las partes no es ninguna: se reparten lo que faltaba entonces.
    const antes = Math.max(0, hay - (t?.nuevas ?? hay));
    // Hechas tantas compras como partes desde que se eligieron, ya empezada la última y con 3/4 de lo que toca, ya se entró
    // del todo: que baje un poco el precio no pide otra. Con menos, es que una parte se puso en varias compras: cuenta lo invertido.
    const llevas = objetivo > antes ? ((hay - antes) * partes) / (objetivo - antes) : 0;
    const puestas = (t?.compras ?? 0) >= partes && hay > antes && llevas >= Math.max(partes - 1, 0.75 * partes) ? partes : partesPuestas(hay - antes, objetivo - antes, partes, paso);
    // Hasta terminar de entrar por partes solo se da por bueno si falta menos de media parte.
    const quedan = Math.max(1, partes - puestas);
    // Media parte de lo que se reparte de verdad: lo que faltaba al elegirlas, entre las partes (no el peso entero).
    const reparto = Math.max(0, peso - (100 * antes * precio) / base);
    const margen = partes > Math.max(1, puestas) ? Math.min(banda(peso), reparto / partes / 2) : banda(peso);
    const falta = peso - parte(k);
    // Se suma a una posición abierta: los suyos.
    const stops = () => (t && hay > 0 ? [t.sl, t.tp] : ['SL', 'TP'].map((c) => num(deAhora.get(String(f.Ticker))?.[c]) || null));
    const puedeMas = () => {
      const [sl, tp] = stops();
      bienes.push({ i, meta: (base * peso) / 100, tiene: hay * precio, precio, compra: { ticker: String(f.Ticker), venta, precio, sl, tp, suma: hay > 0, tenia: hay, parte: null } });
    };
    if (falta <= margen && -falta <= (ajustado ? 0 : banda(peso))) {
      parado += Math.max(0, (objetivo - hay) * precio);
      if (hay < objetivo && !(vendidas.get(k) ?? 0)) puedeMas();
      return fila('✓ Bien');
    }
    if (hay < objetivo) {
      const fuera = vendidas.get(k) ?? 0;
      // Hacia abajo: comprando nunca se pasa de su peso.
      const faltan = Math.floor((objetivo - hay - fuera) * paso + 1e-6) / paso;
      if (fuera && (!hay || faltan * paso < 1 - 1e-6 || falta - (100 * fuera * precio) / base <= margen)) {
        salidos.push(String(f.Ticker));
        const verbo = venta ? 'Recompraste' : 'Vendiste';
        // Sin decir por cuánto: aquí solo se sabe el precio de ahora.
        return incompleta({ 'Qué hacer': hay ? `${verbo} una parte` : verbo, [ACCIONES_QUE_HACER]: cuantasTexto(fuera, String(f.Ticker)) });
      }
      if (faltan * paso < 1 - 1e-6) {
        puedeMas();
        if (!hay) return incompleta('No llega para 1 acción');
        parado += (objetivo - hay) * precio;
        return fila('✓ Bien');
      }
      // Lo invertido cuenta con sus decimales: la siguiente compra completa la parte empezada, las demás son de una parte
      // entera y la última lo completa todo. Con `iguales`, lo que falta va en partes iguales entre las que quedan.
      const iguales = repartoIgual(enPartes, String(f.Ticker));
      const hasta = (p: number) => hastaParte(objetivo - antes, Math.max(1, partes), p, paso);
      const siguiente = quedan <= 1 ? faltan : iguales ? faltan / quedan : hasta(puestas + 1) - (hay - antes);
      const cada = Math.min(faltan, Math.max(1, Math.floor(siguiente * paso + 1e-6)) / paso);
      const [sl, tp] = stops();
      cuesta += faltan * precio;
      const compra = { ticker: String(f.Ticker), venta, precio, sl, tp, suma: hay > 0, tenia: hay, parte: parteDe(puestas, partes) };
      abiertos.set(k, peso);
      faltas.push({ i, faltan, cada: partes > 1 ? cada : faltan, quedan, precio, justo: ((falta - margen) * base) / 100, compra, meta: (base * peso) / 100, tiene: hay * precio });
      return incompleta(null); // Se dice abajo, cuando se sabe cuánto cuesta todo.
    }
    // Lo más cerca de su peso, sin quedarse sin ninguna.
    const quitar = Math.min(Math.round((hay - objetivo) * paso), Math.ceil(hay * paso) - 1) / paso;
    if (quitar <= 0) return fila('✓ Bien');
    vender.add(String(f.Ticker));
    pasados.push(String(f.Ticker));
    return fila(orden(String(f.Ticker), venta ? 'Recomprar' : 'Vender', quitar, precio));
  });

  // Lo que no se puso en los que ya están bien va a los que aún tienen compras, en proporción a su peso: otra vuelta con
  // sus pesos subidos (una sola, para no perseguir céntimos).
  const pesoAbiertos = [...abiertos.values()].reduce((a, b) => a + b, 0);
  if (!extra && parado >= 1 && pesoAbiertos > 0) {
    const puntos = (100 * parado) / base;
    return seguir(filas, ahora, monto, enPartes, ajustado, new Map([...abiertos].map(([k, p]) => [k, (puntos * p) / pesoAbiertos])));
  }

  const enTabla = new Set(filas.map((f) => clave(String(f.Ticker), esVenta(f))));
  const fuera = [...tengo].filter(([k]) => !enTabla.has(k));
  const sueltas = fuera.map(([k, t]) => ({
    Ticker: t.ticker, Dirección: t.venta ? 'Venta' : 'Compra', 'Peso óptimo': 0, Precio: t.precio, Tienes: tienes(k), 'Invertido $': invertido(k), ...sobra(k),
  }));
  // Si no llega para todo, a cada una le toca lo mismo en proporción a lo que le falta.
  const cabe = cuesta <= libre * 1.01;
  const compras: Seguimiento['compras'] = [];
  const porComprar: Seguimiento['faltan'] = {};
  // Sin nada que vender, solo faltan los puntos que los demás llevan de más sin pasarse: no se avisa si aun así quedan en su peso.
  let quedanLejos = false;
  const plan = faltas.map((x) => {
    const paso = pasoDe(x.compra.ticker);
    const recorta = (n: number) => (cabe ? n : Math.floor(((n * libre) / cuesta) * paso + 1e-6) / paso);
    const todas = recorta(x.faltan);
    if (!cabe && todas * x.precio < x.justo) quedanLejos = true;
    const nada = !todas || (!cabe && todas * x.precio < 1);
    // `ultima`: la siguiente compra ya lo completa, así que lo que se le añada va en ella.
    return { ...x, paso, todas: nada ? 0 : todas, una: Math.max(1 / paso, recorta(x.cada)), ultima: recorta(x.cada) >= todas - 1e-9, mas: 0 };
  });
  if (quedanLejos && !vender.size && !ajustado) return seguir(filas, ahora, monto, enPartes, true, extra);

  // Que no quede dinero parado: lo que sobra tras estas compras va en acciones de más, primero en proporción a su peso y
  // luego, de una en una, al que menos tiene para su peso, hasta que no llegue para ninguna. Nunca más allá de su margen
  // (`tope`, el mismo con el que «Qué hacer» da por bueno lo que se pasa): si no, la próxima vez pediría venderlo.
  const extras = bienes.map((b) => ({ ...b, paso: pasoDe(b.compra.ticker), mas: 0, todas: 0 }));
  const todos = [...plan, ...extras].map((x) => Object.assign(x, { tope: x.meta + Math.min((5 * base) / 100, x.meta / 4) }));
  let resto = libre - plan.reduce((acc, x) => acc + x.todas * x.precio, 0);
  const metaTotal = todos.reduce((acc, x) => acc + x.meta, 0);
  // Solo si se sabe lo que costó cada posición: si no, `libre` no es el dinero que queda de verdad.
  const sabeLoLibre = suyas.every((p) => p.coste != null);
  if (sabeLoLibre && resto >= 1 && metaTotal > 0) {
    const tendra = (x: (typeof todos)[number]) => x.tiene + (x.todas + x.mas) * x.precio;
    const cabeHasta = (x: (typeof todos)[number]) => Math.max(0, x.tope - tendra(x));
    for (const x of todos) {
      const dinero = Math.min((resto * x.meta) / metaTotal, cabeHasta(x));
      x.mas += Math.floor((dinero / x.precio) * x.paso + 1e-6) / x.paso;
    }
    resto -= todos.reduce((acc, x) => acc + x.mas * x.precio, 0);
    // Acciones enteras, de una en una (como mucho tantas vueltas como activos por cada cien: nunca se atasca).
    for (let vuelta = 0; vuelta < 100 * todos.length; vuelta++) {
      const cabenUna = todos.filter((x) => x.paso === 1 && x.precio <= resto + 1e-9 && x.precio <= cabeHasta(x) + 1e-9);
      if (!cabenUna.length) break;
      const mejor = cabenUna.reduce((a, b) => ((tendra(b) + b.precio) / b.meta < (tendra(a) + a.precio) / a.meta ? b : a));
      mejor.mas += 1;
      resto -= mejor.precio;
    }
    // Con trozos, el resto entero al que menos tiene para su peso.
    const conTrozosAun = todos.filter((x) => x.paso > 1 && cabeHasta(x) >= 1);
    if (resto >= 1 && conTrozosAun.length) {
      const x = conTrozosAun.reduce((a, b) => (tendra(b) / b.meta < tendra(a) / a.meta ? b : a));
      x.mas += Math.floor((Math.min(resto, cabeHasta(x)) / x.precio) * x.paso + 1e-6) / x.paso;
    }
  }

  for (const x of plan) {
    const todas = x.todas + x.mas;
    if (!todas) {
      salida[x.i]['Qué hacer'] = 'No alcanza todavía';
      continue;
    }
    const una = x.ultima ? todas : x.una;
    porComprar[x.compra.ticker] = todas;
    const porPartes = todas > una + 1e-9;
    compras.push({ ...x.compra, acciones: redondearCantidad(porPartes ? una : todas, x.compra.ticker) });
    Object.assign(salida[x.i], orden(x.compra.ticker, x.compra.venta ? 'Vender' : 'Comprar', todas, x.precio, porPartes ? una : undefined, x.quedan));
  }
  for (const x of extras) {
    if (!x.mas) continue;
    completo = false;
    porComprar[x.compra.ticker] = x.mas;
    compras.push({ ...x.compra, acciones: redondearCantidad(x.mas, x.compra.ticker) });
    Object.assign(salida[x.i], orden(x.compra.ticker, x.compra.venta ? 'Vender' : 'Comprar', x.mas, x.precio));
  }
  // Con menos de un 1 % del capital (o de lo que cuesta la acción más barata) no cabe ninguna compra: el resto ya está puesto.
  const precios = filas.filter(conPeso).map((f) => (conTrozos(String(f.Ticker)) ? 0 : precioDe.get(String(f.Ticker)) || 0));
  const sinDinero = !compras.length && libre < Math.max(monto / 100, ahora.fraccionadas || !precios.length ? 0 : Math.min(...precios) / 1.01);
  return {
    filas: [...salida, ...sueltas],
    compras,
    completo: completo || sinDinero,
    deMas: puesto > monto * 1.01 ? puesto - monto : 0,
    libre,
    vender: [...vender],
    pasados,
    salidos,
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
  /** `mas`: tantas compras desde ahora; `total`: tantas contando lo ya invertido, completando primero la parte empezada;
   * `iguales`: igual, pero lo que falta en partes iguales (null si da lo mismo que `total`). En cuántas compras queda y de
   * cuánto es cada una (dinero o, con acciones enteras, cuántas). */
  mas: { compras: number; cada: string };
  total: { compras: number; cada: string };
  iguales: { compras: number; cada: string } | null;
}

/** null si no hay nada que elegir: no se ha comprado nada, no falta nada, ya van tantas compras como partes o las dos formas
 * dan lo mismo. */
export function opcionesPartes(filas: FilaRadar[], ahora: PortafolioResponse, monto: number, enPartes: Partes, ticker: string, n: number): OpcionesPartes | null {
  const fila = filas.find((f) => String(f.Ticker) === ticker);
  if (!fila) return null;
  const venta = esVenta(fila);
  const es = (p: { ticker: string; venta: boolean; suya: boolean }) => p.suya && p.ticker === ticker && p.venta === venta;
  const hechas = (ahora.posiciones ?? []).reduce((s, p) => s + (es(p) ? (p.hechas ?? 0) : 0), 0);
  // Sin nada comprado, o ya con tantas compras como partes: en total no queda ninguna, no hay nada que elegir.
  if (!hechas || hechas >= n) return null;
  const nuevas: Partes = {
    todos: typeof enPartes === 'number' ? enPartes : enPartes.todos,
    de: { ...(typeof enPartes === 'number' ? {} : enPartes.de), [ticker]: n },
    iguales: (typeof enPartes === 'number' ? [] : (enPartes.iguales ?? [])).filter((t) => t !== ticker),
  };
  // Desde ahora: todo lo que tiene ya estaba, y las partes se reparten lo que falta.
  const posiciones = ahora.posiciones?.map((p) => (es(p) ? { ...p, compras: 0, nuevas: 0 } : p));
  // Al cambiarlas, lo que vendiste antes deja de contar.
  const vendidas = ahora.vendidas?.filter((v) => v.ticker !== ticker || v.venta !== venta);
  const s = seguir(filas, { ...ahora, posiciones, vendidas }, monto, nuevas);
  const faltan = s?.faltan[ticker] ?? 0;
  const precio = s?.compras.find((c) => c.ticker === ticker)?.precio ?? 0;
  const enteras = !ahora.fraccionadas && !clasePar(ticker);
  // En total: las partes que ya llena lo que tiene, por lo invertido.
  const hay = (ahora.posiciones ?? []).reduce((acc, p) => acc + (es(p) ? p.acciones : 0), 0);
  const puestas = partesPuestas(hay, hay + faltan, n, clasePar(ticker) ? 1e8 : ahora.fraccionadas ? 10_000 : 1);
  if (!faltan || puestas >= n || (enteras && faltan <= n - puestas)) return null;
  const paso = clasePar(ticker) ? 1e8 : ahora.fraccionadas ? 10_000 : 1;
  const cuanto = (acciones: number) => (enteras ? `${cifra(acciones)} ${acciones === 1 ? 'acción' : 'acciones'}` : enDinero(acciones * precio));
  // En total, lo que tiene cuenta con sus decimales: la siguiente completa la parte empezada y las demás son de una parte.
  const enTotal = () => {
    const compras = n - puestas;
    const hasta = (p: number) => hastaParte(hay + faltan, n, p, paso);
    const siguiente = Math.min(faltan, Math.max(1, Math.floor((hasta(puestas + 1) - hay) * paso + 1e-6)) / paso);
    const luego = Math.max(1 / paso, hasta(puestas + 2) - hasta(puestas + 1));
    if (compras <= 1) return { opcion: { compras: 1, cada: cuanto(faltan) }, igual: true };
    // Las que quedan, de lo mismo (sin trozos, de una acción más o menos): como repartirlo en partes iguales.
    const tamanos = [siguiente, ...Array.from({ length: compras - 1 }, (_, j) => hasta(puestas + 2 + j) - hasta(puestas + 1 + j))];
    const [menor, mayor] = [Math.min(...tamanos), Math.max(...tamanos)];
    if (enteras ? mayor - menor <= 1 + 1e-9 : (mayor - menor) * precio < Math.max(0.01, menor * precio * 0.01)) return { opcion: en(compras), igual: true };
    return { opcion: { compras, cada: `${cuanto(siguiente)} la primera y luego ${cuanto(luego)}` }, igual: false };
  };
  const en = (compras: number) => {
    const van = enteras ? Math.min(compras, faltan) : compras;
    const una = faltan / van;
    if (!enteras) return { compras: van, cada: enDinero(una * precio) };
    // Con acciones enteras, unas compras llevan una más que otras.
    const cuantasAcciones = !Number.isInteger(una) ? `${Math.floor(una)} o ${Math.ceil(una)}` : cifra(una);
    return { compras: van, cada: `${cuantasAcciones} ${una === 1 ? 'acción' : 'acciones'}` };
  };
  const total = enTotal();
  const mas = en(n);
  // Las dos formas acaban en las mismas compras y de lo mismo (p. ej. con 1 parte): no hay nada que preguntar.
  if (total.igual && mas.compras === total.opcion.compras && mas.cada === total.opcion.cada) return null;
  return { venta, hechas, faltan, mas, total: total.opcion, iguales: total.igual ? null : en(n - puestas) };
}
