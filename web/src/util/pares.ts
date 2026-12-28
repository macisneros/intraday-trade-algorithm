// Las que tienen par con el dólar en Yahoo.
const MONEDAS = new Set(
  'USD EUR GBP JPY CHF CAD AUD NZD MXN BRL CLP COP PEN ARS UYU CNY HKD SGD KRW INR TWD THB IDR PHP MYR SEK NOK DKK PLN CZK HUF TRY ILS ZAR'.split(' '),
);
// Solo las que en Yahoo se llaman igual: otras llevan un número (UNI7083-USD), y con su nombre a secas sale otra moneda.
const CRIPTOS = new Set(
  'BTC ETH SOL XRP ADA DOGE LTC BCH LINK DOT AVAX XLM ETC TRX BNB ATOM XMR ALGO FIL HBAR AAVE NEAR SHIB ICP VET EOS DASH ZEC XTZ'.split(' '),
);

// Los índices de la bolsa de EE. UU., con el nombre de los brókers, y las otras formas de escribirlos (la última, la de su futuro en Yahoo).
const INDICES: Record<string, string> = {
  NAS100: 'US100 USTEC USTECH100 NASDAQ100 NSDQ100 NDX100 NDX ^NDX NQ=F',
  US500: 'SPX500 SP500 S&P500 SPX ^SPX ^GSPC ES=F',
  US30: 'DJ30 DJI30 WS30 WALLSTREET30 DJI ^DJI YM=F',
  US2000: 'RUSSELL2000 RUSS2000 RUT ^RUT RTY=F',
};
// Materias primas: horario, decimales del precio, lo que es 1 unidad, en qué se paga (USX = centavos) y las otras formas de escribirlas.
// GOLD, ORO, WTI y CORN no están: son acciones y fondos de la bolsa.
const MATERIAS: Record<string, [string, number, string, string, string]> = {
  XAUUSD: ['materia', 2, 'oz', 'USD', 'XAU GC=F'],
  XAGUSD: ['materia', 3, 'oz', 'USD', 'XAG SILVER PLATA SI=F'],
  XPTUSD: ['materia', 2, 'oz', 'USD', 'XPT PLATINO PLATINUM PL=F'],
  XPDUSD: ['materia', 2, 'oz', 'USD', 'XPD PALADIO PALLADIUM PA=F'],
  COBRE: ['materia', 4, 'lb', 'USD', 'COPPER XCUUSD HG=F'],
  ALUMINIO: ['materia', 2, 't', 'USD', 'ALUMINUM ALUMINIUM XALUSD ALI=F'],
  USOIL: ['materia', 2, 'barriles', 'USD', 'USOUSD WTIUSD XTIUSD CRUDE PETROLEO CL=F'],
  UKOIL: ['materia', 2, 'barriles', 'USD', 'UKOUSD BRENT XBRUSD BZ=F'],
  NATGAS: ['materia', 3, 'MMBtu', 'USD', 'NGAS XNGUSD GASNATURAL NG=F'],
  GASOLINA: ['materia', 4, 'galones', 'USD', 'GASOLINE RB=F'],
  GASOLEO: ['materia', 4, 'galones', 'USD', 'GASOIL DIESEL HO=F'],
  MAIZ: ['granos', 2, 'bushels', 'USX', 'ZC=F'],
  TRIGO: ['granos', 2, 'bushels', 'USX', 'WHEAT ZW=F'],
  SOJA: ['granos', 2, 'bushels', 'USX', 'SOYBEAN SOYBEANS SOYA ZS=F'],
  ACEITESOJA: ['granos', 2, 'lb', 'USX', 'SOYOIL ZL=F'],
  HARINASOJA: ['granos', 2, 't cortas', 'USD', 'SOYMEAL ZM=F'],
  AVENA: ['granos', 2, 'bushels', 'USX', 'OATS ZO=F'],
  ARROZ: ['arroz', 3, 'quintales', 'USD', 'RICE ZR=F'],
  CAFE: ['cafe', 2, 'lb', 'USX', 'COFFEE KC=F'],
  CACAO: ['cacao', 2, 't', 'USD', 'COCOA CC=F'],
  AZUCAR: ['azucar', 2, 'lb', 'USX', 'SUGAR SB=F'],
  ALGODON: ['algodon', 2, 'lb', 'USX', 'COTTON CT=F'],
  NARANJA: ['naranja', 2, 'lb', 'USX', 'ORANGEJUICE OJ=F'],
  GANADO: ['ganado', 3, 'lb', 'USX', 'CATTLE LE=F'],
  TERNEROS: ['ganado', 3, 'lb', 'USX', 'GF=F'],
  CERDO: ['ganado', 3, 'lb', 'USX', 'HOGS HE=F'],
  MADERA: ['madera', 2, 'mil pies', 'USD', 'LUMBER LBR=F'],
};
// Horario (NY) de los futuros, en minutos desde las 00:00 de su día (en negativo, la tarde anterior): abre, cierra y pausa.
const SESION: Record<string, [number, number, [number, number] | null]> = {
  indice: [-360, 1020, null],
  materia: [-360, 1020, null],
  granos: [-240, 860, [525, 570]],
  arroz: [-240, 860, [-120, 570]],
  cafe: [255, 810, null],
  cacao: [285, 810, null],
  azucar: [210, 780, null],
  algodon: [-180, 860, null],
  naranja: [480, 840, null],
  ganado: [570, 845, null],
  madera: [600, 965, null],
};
const FUTURO_DE = new Map([
  ...Object.entries(INDICES).map(([tk, otros]) => [tk, otros] as const),
  ...Object.entries(MATERIAS).map(([tk, m]) => [tk, m[4]] as const),
].flatMap(([tk, otros]) => [tk, ...otros.split(' ')].filter(Boolean).map((o) => [o, tk] as const)));

/** El nombre con el que la app conoce un activo escrito de otra forma: «btcusd» o «BTC/USD» → BTC-USD; «eur-usd» → EURUSD=X;
 * «us100» → NAS100; «xau/usd» → XAUUSD; «café» → CAFE. Lo demás, igual y en mayúsculas. */
export function simboloYahoo(texto: string): string {
  const tk = texto.trim().toUpperCase();
  const limpio = tk.normalize('NFD').replace(/[\u0300-\u036f]/g, '');
  const futuro = FUTURO_DE.get(/^[A-Z]+\d+[/.-]?USD$/.test(limpio) ? limpio.replace(/[/.-]?USD$/, '') : limpio.replace(/^(X[A-Z]{2})[/.-]USD$/, '$1USD'));
  if (futuro) return futuro;
  const par = /^([A-Z]{3,4})[/-]?([A-Z]{3})$/.exec(tk);
  if (!par || par[1] === par[2]) return tk;
  const [, base, moneda] = par;
  if (CRIPTOS.has(base) && (MONEDAS.has(moneda) || moneda === 'BTC' || moneda === 'ETH')) return `${base}-${moneda}`;
  return MONEDAS.has(base) && MONEDAS.has(moneda) ? `${base}${moneda}=X` : tk;
}

// --- Cómo se opera cada activo: las mismas reglas que `nucleo/pares.py` (si cambia una, cambia la otra) ---

export type ClasePar = 'cripto' | 'divisa' | 'indice' | 'materia' | '';
/** Unidades de un lote. */
export const LOTE = 100_000;
const RE_CRIPTO = new RegExp(`^([A-Z0-9]{2,11})-(${[...MONEDAS, 'BTC', 'ETH'].join('|')})$`);

/** «cripto», «divisa», «indice», «materia» o '' (cotiza en la bolsa). */
export function clasePar(ticker: string | null | undefined): ClasePar {
  const tk = (ticker ?? '').trim().toUpperCase();
  if (tk in INDICES) return 'indice';
  if (tk in MATERIAS) return 'materia';
  if (tk.endsWith('=X')) return 'divisa';
  return RE_CRIPTO.test(tk) ? 'cripto' : '';
}

/** [lo que compras, en qué se paga]. */
export function monedas(ticker: string): [string, string] {
  const tk = ticker.trim().toUpperCase();
  if (clasePar(tk) === 'cripto') return [tk.slice(0, tk.lastIndexOf('-')), tk.slice(tk.lastIndexOf('-') + 1)];
  if (clasePar(tk) === 'divisa') return tk.length === 8 ? [tk.slice(0, 3), tk.slice(3, 6)] : ['USD', tk.slice(0, -2)];
  return [tk, MATERIAS[tk]?.[3] ?? 'USD'];
}

/** Cómo se llama lo que se compra: «oz», «barriles» o el propio nombre («BTC», «NAS100»). */
export const unidadDe = (ticker: string) => MATERIAS[ticker.trim().toUpperCase()]?.[2] ?? monedas(ticker)[0];

/** Con cuántos decimales van sus precios. */
export function decimalesPrecio(precio: number, ticker: string): number {
  const cls = clasePar(ticker);
  if (!cls || cls === 'indice') return 2;
  if (cls === 'materia') return MATERIAS[ticker.trim().toUpperCase()][1];
  const p = Math.abs(precio);
  if (cls === 'divisa') return p >= 20 ? 3 : 5;
  if (p >= 1000 || p === 0 || !Number.isFinite(p)) return 2;
  return p >= 1 ? 4 : Math.min(12, 4 - Math.floor(Math.log10(p)));
}

export const redondearPrecio = (precio: number, ticker: string) => Number(precio.toFixed(decimalesPrecio(precio, ticker)));

/** Lo mínimo que puede cambiar su precio: un centavo en la bolsa. */
export const pasoPrecio = (precio: number, ticker: string) => Number((10 ** -decimalesPrecio(precio, ticker)).toFixed(12));

/** ¿Va su precio en dólares? El de las divisas es un cambio, el de los índices, puntos, y el de algunas materias primas, centavos. */
export const enDolares = (ticker: string) => !['divisa', 'indice'].includes(clasePar(ticker)) && monedas(ticker)[1] === 'USD';

/** «$123.45»; las divisas, los índices y lo que va en centavos, sin «$». `como`: con los decimales de ese precio (para una distancia). */
export function textoPrecio(precio: number, ticker: string, como?: number | null): string {
  const d = decimalesPrecio(como ?? precio, ticker);
  const signo = enDolares(ticker) ? '$' : '';
  return `${signo}${precio.toLocaleString('en-US', { minimumFractionDigits: d, maximumFractionDigits: d })}`;
}

/** Lo que cambia en un campo de precio si es de una cripto o una divisa (en las acciones, nada). */
export function campoPrecio(ticker: string, precio: number): { step?: number; decimalScale?: number; fixedDecimalScale?: boolean; min?: number } {
  const cls = clasePar(ticker);
  if (!cls) return {};
  const d = decimalesPrecio(precio, ticker);
  return { step: Number((10 ** (1 - d)).toFixed(d)), decimalScale: cls === 'divisa' ? 5 : 12, fixedDecimalScale: false, min: 0 };
}

/** «0.10 lotes», «0.0571 BTC» o «2.5 oz». */
export function textoCantidadPar(cantidad: number, ticker: string): string {
  if (clasePar(ticker) === 'divisa') {
    return `${(cantidad / LOTE).toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 4 })} lotes`;
  }
  return `${cantidad.toLocaleString('en-US', { maximumFractionDigits: Math.abs(cantidad) < 1e4 ? 8 : 2 })} ${unidadDe(ticker)}`;
}

/** «12 acciones», «0.10 lotes» o «0.0571 BTC». */
export function cuantasTexto(n: number, ticker: string): string {
  if (clasePar(ticker)) return textoCantidadPar(n, ticker);
  return `${Number(n.toFixed(4))} ${n === 1 ? 'acción' : 'acciones'}`;
}

/** Cómo se llama lo que se compra: «Acciones», «Lotes», «Cantidad» o «Cantidad (oz)». */
export const nombreTamano = (ticker: string) =>
  ({ divisa: 'Lotes', cripto: 'Cantidad', indice: 'Cantidad', materia: `Cantidad (${unidadDe(ticker)})`, '': 'Acciones' })[clasePar(ticker)];

/** La cantidad sin lo que se pierde al sumar o repartir. */
export const redondearCantidad = (n: number, ticker: string) => Number(n.toFixed(clasePar(ticker) === 'cripto' ? 8 : 4));

/** Cuántas caben sin pasarse: micro lotes, centésimas de índice (1 gana o pierde $1 por punto) o de materia prima, fracciones de cripto. No para acciones. */
export function cabenPar(cantidad: number, ticker: string): number {
  if (clasePar(ticker) === 'divisa') return Math.floor(cantidad / 1000 + 1e-9) * 1000;
  if (['indice', 'materia'].includes(clasePar(ticker))) return Math.floor(cantidad * 100 + 1e-9) / 100;
  const paso = cantidad >= 100 ? 100 : cantidad >= 1 ? 1e4 : 1e6;
  return Math.floor(cantidad * paso + 1e-9) / paso;
}

/** Cuántos dólares es 1 de la moneda en la que se paga. `conocido`: el de los cruces (EURGBP), que lo da la API. */
export function cambioUsd(ticker: string, precio: number, conocido?: number | null): number {
  const [base, paga] = monedas(ticker);
  if (!clasePar(ticker) || paga === 'USD') return 1;
  if (paga === 'USX') return 0.01;
  if (base === 'USD') return precio > 0 ? 1 / precio : 0;
  return conocido || 1;
}

/** Los dólares de tu capital que retiene: su valor o, con apalancamiento, el margen. `apalancamiento`: el de las divisas
 * de 💼 Gestión de Riesgo; `orden`: el elegido para esta operación (⚖️), que vale para cualquier activo y manda. */
export function ocupaUsd(ticker: string, precio: number, cantidad: number, apalancamiento?: number, cambio?: number | null, orden?: number | null): number {
  const valor = precio * cantidad * cambioUsd(ticker, precio, cambio);
  if (orden) return valor / Math.max(1, orden);
  return clasePar(ticker) === 'divisa' ? valor / Math.max(1, apalancamiento || 30) : valor;
}

/** ⚖️ El apalancamiento que se propone en una orden: ×30 en las divisas, ×1 en lo demás (`pares.apalancamiento_de`). */
export function apalancamientoPorDefecto(ticker: string, divisas?: number): number {
  return clasePar(ticker) === 'divisa' ? Math.max(1, divisas || 30) : 1;
}

const sesionDe = (ticker: string) => SESION[MATERIAS[ticker.trim().toUpperCase()]?.[0] ?? clasePar(ticker)];
const enMinutos = (hora: string) => Number(hora.slice(0, 2)) * 60 + Number(hora.slice(3, 5));

/** ¿Está parado ese mercado ese día y a esa hora de Nueva York? Las criptos nunca; las divisas, del viernes a las 17:00 al domingo a
 * las 17:00; los índices y las materias primas, fuera de su horario, los fines de semana y los festivos (que da la API). */
export function parado(ticker: string, fecha: string, hora: string, bolsa?: { festivos?: string[]; cierres?: Record<string, string> }): boolean {
  const cls = clasePar(ticker);
  const medianoche = Date.parse(`${fecha}T00:00:00Z`);
  if (cls === 'divisa') {
    const dia = new Date(medianoche).getUTCDay();
    const h = Number(hora.slice(0, 2));
    return dia === 6 || (dia === 5 && h >= 17) || (dia === 0 && h < 17);
  }
  const suya = sesionDe(ticker);
  if (!suya) return false;
  const [abre, cierra, pausa] = suya;
  let m = enMinutos(hora);
  // Los que abren la tarde anterior: desde esa hora ya es la sesión del día siguiente.
  const manana = abre < 0 && m >= 1440 + abre;
  if (manana) m -= 1440;
  const sesion = new Date(medianoche + (manana ? 86_400_000 : 0));
  const dia = sesion.toISOString().slice(0, 10);
  if ([0, 6].includes(sesion.getUTCDay()) || bolsa?.festivos?.includes(dia)) return true;
  const antes = bolsa?.cierres?.[dia];
  const fin = antes && antes < '16:00' ? Math.min(cierra, enMinutos(antes)) : cierra;
  return m < abre || m >= fin || Boolean(pausa && m >= pausa[0] && m < pausa[1]);
}

/** Cuándo para ese mercado. */
export function cuandoPara(ticker: string): string {
  if (clasePar(ticker) === 'divisa') return 'las divisas paran del viernes a las 17:00 al domingo a las 17:00 (NY)';
  const [abre, cierra, pausa] = sesionDe(ticker) ?? SESION.indice;
  if (abre === -360) {
    const quienes = clasePar(ticker) === 'indice' ? 'los índices' : 'los metales y la energía';
    return `${quienes} paran cada día de 17:00 a 18:00, del viernes a las 17:00 al domingo a las 18:00 (NY) y los festivos`;
  }
  const hhmm = (m: number) => new Date(((m + 1440) % 1440) * 60_000).toISOString().slice(11, 16);
  return `abre de ${hhmm(abre)} a ${hhmm(cierra)}${pausa ? `, con una pausa de ${hhmm(pausa[0])} a ${hhmm(pausa[1])}` : ''} (NY), ${abre < 0 ? 'de domingo a viernes' : 'de lunes a viernes'}, menos los festivos`;
}

/** [fecha, hora] de ahora en Nueva York: «2026-12-25», «21:05». */
export function ahoraNy(): [string, string] {
  const t = new Date().toLocaleString('sv-SE', { timeZone: 'America/New_York' });
  return [t.slice(0, 10), t.slice(11, 16)];
}

/** Por qué no se pudo operar ese activo ese día y a esa hora de Nueva York; '' si el mercado estaba abierto. Las acciones, con
 * el horario regular (09:30 al cierre de ese día) o, con `extendido`, de 04:00 a 20:00; las demás, con el suyo. Lo mismo que
 * `PositionManager.motivo_mercado_cerrado`. */
export function motivoFueraDeMercado(
  ticker: string,
  fecha: string,
  hora: string,
  bolsa?: { festivos?: string[]; cierres?: Record<string, string>; extendido?: boolean } | null,
): string {
  if (!/^\d{4}-\d{2}-\d{2}$/.test(fecha) || !/^\d{2}:\d{2}/.test(hora)) return '';
  if (clasePar(ticker)) return parado(ticker, fecha, hora, bolsa ?? undefined) ? `${ticker}: mercado cerrado a esa hora (${cuandoPara(ticker)}).` : '';
  const dia = new Date(`${fecha}T00:00:00Z`).getUTCDay();
  if (dia === 0 || dia === 6) return 'La bolsa no opera los fines de semana.';
  if (bolsa?.festivos?.includes(fecha)) return 'Ese día la bolsa no abre (festivo).';
  const cierre = bolsa?.cierres?.[fecha] ?? '16:00';
  const abre = bolsa?.extendido ? 4 * 60 : 9 * 60 + 30;
  // El extendido acaba cuatro horas después del cierre regular de ese día.
  const fin = enMinutos(cierre) + (bolsa?.extendido ? 4 * 60 : 0);
  const m = enMinutos(hora);
  if (m >= abre && m <= fin) return '';
  const hhmm = (x: number) => `${String(Math.floor(x / 60)).padStart(2, '0')}:${String(x % 60).padStart(2, '0')}`;
  return `La bolsa no opera a las ${hora.slice(0, 5)} NY. Horario permitido: ${hhmm(abre)}–${hhmm(fin)} NY.`;
}

/** Por qué no se puede operar ahora en ese activo; '' si está abierto. `bolsa`: el motivo si es una acción. */
export function motivoCerrado(ticker: string, bolsa: string, dias?: Parameters<typeof parado>[3]): string {
  if (!clasePar(ticker)) return bolsa;
  return parado(ticker, ...ahoraNy(), dias) ? `Mercado cerrado: ${cuandoPara(ticker)}.` : '';
}
