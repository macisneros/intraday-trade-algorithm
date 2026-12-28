import type { CondicionEntrada, EsperaActivo, EstrategiaEntrada, ModoEntrada } from '../api/tipos';
import { esVenta } from './ahora';
import { fmtDinero } from './formato';
import { ACCIONES_QUE_HACER, type Seguimiento } from './seguimiento';

/** ⏳ Las formas de esperar a la siguiente parte (`nucleo/estrategia_entrada.py`). `deActivo`: solo en la de un activo. */
export const MODOS: { value: ModoEntrada; label: string; ayuda: string; deActivo?: boolean }[] = [
  { value: 'libre', label: 'Cuando quieras', ayuda: 'La siguiente parte se propone enseguida, como siempre.' },
  { value: 'dias', label: 'Cada N días', ayuda: 'La siguiente parte toca cuando pasan esos días desde tu última compra de ese activo.' },
  { value: 'dia_mes', label: 'Un día fijo del mes', ayuda: 'La siguiente parte toca ese día de cada mes: el primero que llegue después de tu última compra (la compra periódica de siempre).' },
  { value: 'baja', label: 'Si baja un %', ayuda: 'La siguiente parte toca cuando el precio baja ese % desde tu última compra (o desde lo más alto que llegó después).' },
  { value: 'atr', label: 'Si baja N ATR', ayuda: 'Como «Si baja un %», pero medido en ATR diario (lo que suele moverse en un día): cada activo espera según su volatilidad.' },
  { value: 'precio', label: 'Si llega a un precio', ayuda: 'La siguiente parte toca cuando el precio baja al que escribas, como una orden límite. Solo para un activo: cada uno tiene su precio.', deActivo: true },
  { value: 'sube', label: 'Si sube un %', ayuda: 'La siguiente parte toca cuando el precio sube ese % desde tu última compra: solo añades si el precio te da la razón («piramidar»).' },
  { value: 'media', label: 'Si vuelve a su media', ayuda: 'La siguiente parte toca cuando el precio vuelve a su media de esos días (EMA de los cierres diarios) o baja de ella.' },
  { value: 'soporte', label: 'Cerca de un soporte', ayuda: 'La siguiente parte toca cuando el precio se acerca al mínimo de los últimos días (como mucho ese % por encima de él).' },
  { value: 'rsi', label: 'Con el RSI bajo', ayuda: 'La siguiente parte toca cuando el RSI de 14 días baja de ese valor: el activo viene de caer con fuerza (sobreventa).' },
  { value: 'resultados', label: 'Lejos de los resultados', ayuda: 'La siguiente parte no toca si la empresa presenta resultados en esos días: espera a que pasen. Sin fecha conocida (ETF, criptos…), no espera.' },
  { value: 'senal', label: 'Con la señal a favor', ayuda: 'La siguiente parte solo toca mientras la señal de ahora de ese activo sea de COMPRA.' },
];

export const POR_DEFECTO: Omit<EstrategiaEntrada, 'cambios' | 'activos'> = {
  modo: 'libre', dias: 7, pct: 3, referencia: 'compra', atr: 2, sube_pct: 3, precio: 0, ema: 20, soporte_dias: 20, soporte_pct: 1, rsi: 30, dia_mes: 1, resultados_dias: 7,
  mas: [], union: 'o', max_espera: 0, primera: false,
}; // prettier-ignore

/** Una condición con todos sus números (los que falten, los de por defecto). */
export const completa = (c: CondicionEntrada): Required<CondicionEntrada> => ({ ...(POR_DEFECTO as Required<CondicionEntrada>), ...c });
const plural = (n: number, uno: string, varios: string) => `${n} ${n === 1 ? uno : varios}`;
const desdeDonde = (c: CondicionEntrada) => (c.referencia === 'maximo' ? 'el máximo' : 'tu última compra');

/** Una condición en pocas palabras. */
export function textoCondicion(c0: CondicionEntrada): string {
  const c = completa(c0);
  switch (c.modo) {
    case 'dias':
      return `Cada ${plural(c.dias, 'día', 'días')}`;
    case 'dia_mes':
      return `El día ${c.dia_mes} de cada mes`;
    case 'baja':
      return `Si baja ${c.pct} % desde ${desdeDonde(c)}`;
    case 'atr':
      return `Si baja ${c.atr} ATR desde ${desdeDonde(c)}`;
    case 'precio':
      return `Si baja a ${fmtDinero(c.precio)}`;
    case 'sube':
      return `Si sube ${c.sube_pct} %`;
    case 'media':
      return `Si vuelve a su media de ${c.ema} días`;
    case 'soporte':
      return `Cerca del mínimo de ${c.soporte_dias} días`;
    case 'rsi':
      return `Con el RSI bajo ${c.rsi}`;
    case 'resultados':
      return `Lejos de los resultados (${plural(c.resultados_dias, 'día', 'días')})`;
    case 'senal':
      return 'Con la señal a favor';
    default:
      return 'Cuando quieras';
  }
}

const condicionesDe = (e: EstrategiaEntrada): CondicionEntrada[] => (e.modo === 'libre' ? [] : [e, ...(e.mas ?? [])]);

/** La estrategia en pocas palabras, para el botón. */
export function textoEstrategia(e: EstrategiaEntrada | null | undefined): string {
  const cs = e ? condicionesDe(e) : [];
  if (!e || !cs.length) return 'Cuando quieras';
  const base = cs.map((c, i) => (i ? textoCondicion(c).replace(/^\p{Lu}/u, (l) => l.toLowerCase()) : textoCondicion(c))).join(e.union === 'y' ? ' y ' : ' o ');
  return `${base}${e.max_espera ? ` · como mucho ${e.max_espera} días` : ''}${e.primera ? ' · también la primera' : ''}`;
}

/** Cuándo se cumple una condición, para el globo. */
function explicarCondicion(c0: CondicionEntrada): string {
  const c = completa(c0);
  const desde = c.referencia === 'maximo' ? 'lo más alto que llegó después de tu última compra' : 'el precio de tu última compra';
  switch (c.modo) {
    case 'dias':
      return `pasan ${plural(c.dias, 'día', 'días')} desde tu última compra de ese activo`;
    case 'dia_mes':
      return `llega el día ${c.dia_mes} del mes (el primero después de tu última compra)`;
    case 'baja':
      return `el precio baja un ${c.pct} % desde ${desde}`;
    case 'atr':
      return `el precio baja ${c.atr} veces su ATR diario (lo que suele moverse en un día) desde ${desde}`;
    case 'precio':
      return `el precio baja a ${fmtDinero(c.precio)} o menos`;
    case 'sube':
      return `el precio sube un ${c.sube_pct} % desde tu última compra (solo añades si te da la razón)`;
    case 'media':
      return `el precio vuelve a su media de ${c.ema} días (EMA de los cierres diarios) o baja de ella`;
    case 'soporte':
      return `el precio está como mucho un ${c.soporte_pct} % por encima del mínimo de los últimos ${c.soporte_dias} días`;
    case 'rsi':
      return `el RSI de 14 días baja de ${c.rsi} (viene de caer con fuerza)`;
    case 'resultados':
      return `la empresa no presenta resultados en los próximos ${plural(c.resultados_dias, 'día', 'días')} (sin fecha conocida, como en un ETF o una cripto, no espera)`;
    case 'senal':
      return 'la señal de ahora del activo es de COMPRA';
    default:
      return 'quieras';
  }
}

/** Cómo funciona la estrategia, en frases, para el globo de «Partes y entrada». */
export function explicarEstrategia(e: EstrategiaEntrada | null | undefined): string {
  const cs = e ? condicionesDe(e) : [];
  if (!e || !cs.length) return 'La siguiente parte se propone enseguida, en cuanto termina la anterior: tú decides cuándo comprarla.';
  const partes = cs.map(explicarCondicion);
  const cuando =
    partes.length === 1
      ? `La siguiente parte toca cuando ${partes[0]}.`
      : `La siguiente parte toca cuando se ${e.union === 'y' ? 'cumplen todas' : 'cumple cualquiera'} de estas: ${partes.map((p, i) => `${i + 1}) ${p}`).join('; ')}.`;
  const extra = [
    e.max_espera ? `Si no toca en ${plural(e.max_espera, 'día', 'días')}, se propone igual, para no dejar el dinero parado.` : '',
    e.primera ? 'También espera para la primera compra: sin compras, se cuenta desde que guardaste el portafolio y su precio de entonces.' : 'La primera compra no espera.',
  ].filter(Boolean);
  return [cuando, ...extra, 'Solo decide cuándo, no cuánto.'].join(' ');
}

const NOMBRE = Object.fromEntries(MODOS.map((m) => [m.value, m.label.toLowerCase()])) as Record<ModoEntrada, string>;

/** El último cambio de estrategia, para que se vea si se saltó una espera. */
export function ultimoCambio(e: EstrategiaEntrada | null | undefined, desde: ModoEntrada = 'libre'): string | null {
  const c = e?.cambios ?? [];
  if (!c.length) return null;
  const ult = c[c.length - 1];
  // `desde`: el modo antes del primer cambio (en un activo, el de la general que seguía).
  const antes = c.length > 1 ? c[c.length - 2].modo : desde;
  const fecha = new Date(ult.ts).toLocaleDateString('es-ES', { day: '2-digit', month: '2-digit', year: 'numeric', timeZone: 'America/New_York' });
  return `Cambiaste de «${NOMBRE[antes]}» a «${NOMBRE[ult.modo]}» el ${fecha}${c.length > 1 ? ` (${c.length} cambios en total)` : ''}.`;
}

/**
 * «Qué hacer» con la estrategia de entrada: la compra de un activo que aún espera sale de las que se pueden apuntar y su
 * celda dice cuándo tocará (lo que se compraría entonces va en su globo). Una que ya esperó demasiado (`forzada`) se propone
 * igual, diciéndolo. No cambia cuánto se compra: solo cuándo. Las ventas (lo que sobra) no esperan.
 */
export function conEspera(s: Seguimiento | null, espera: Record<string, EsperaActivo> | null | undefined): Seguimiento | null {
  if (!s || !espera || !Object.keys(espera).length) return s;
  const esperan = new Set(s.compras.filter((c) => !c.venta && espera[c.ticker]?.espera).map((c) => c.ticker));
  const forzadas = new Set(s.compras.filter((c) => !c.venta && espera[c.ticker]?.forzada).map((c) => c.ticker));
  if (!esperan.size && !forzadas.size) return s;
  const filas = s.filas.map((f) => {
    const t = String(f.Ticker);
    if (esVenta(f) || !(esperan.has(t) || forzadas.has(t))) return f;
    const hacer = String(f['Qué hacer'] ?? '');
    if (forzadas.has(t)) return { ...f, 'Qué hacer': `${hacer} · ${espera[t].texto}` };
    const acciones = f[ACCIONES_QUE_HACER];
    return { ...f, 'Qué hacer': espera[t].texto, [ACCIONES_QUE_HACER]: `Cuando toque: ${hacer}${acciones ? ` (${String(acciones)})` : ''}` };
  });
  const compras = s.compras.filter((c) => c.venta || !esperan.has(c.ticker));
  // Si todas esperan, no hay nada que apuntar ahora.
  return { ...s, filas, compras, completo: s.completo || (!compras.length && esperan.size > 0) };
}
