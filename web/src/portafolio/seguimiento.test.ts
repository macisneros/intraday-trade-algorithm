import { describe, expect, it } from 'vitest';
import type { FilaRadar, PortafolioResponse, PosicionEnlazable } from '../api/tipos';
import { ACCIONES_QUE_HACER, comprasSinProponer, opcionesPartes, seguir as seguirTodo } from './seguimiento';

type Pos = Omit<PosicionEnlazable, 'id'>;
const PRECIOS: Record<string, number> = { SNDK: 100, LLY: 50, WMT: 20, CARA: 900 };
const ahora = (posiciones: Pos[] | null, p: object = {}) =>
  ({
    gestion_riesgo_activa: true, capital: 1000, fraccionadas: false, resumen: { inversion_total: 1000 }, descartados: [],
    filas: Object.entries(PRECIOS).map(([Ticker, Precio]) => ({ Ticker, Precio })), posiciones, ...p,
  }) as unknown as PortafolioResponse;
const pos = (ticker: string, acciones: number, precio = PRECIOS[ticker], venta = false): Pos => ({ ticker, venta, acciones, precio, suya: true });
const pesos = (p: Record<string, number>): FilaRadar[] => Object.entries(p).map(([Ticker, v]) => ({ Ticker, Dirección: 'Compra', 'Peso óptimo': v }));
/** Sin el dinero, que tiene su propia prueba. */
/** «Qué hacer» solo dice el dinero; con acciones enteras, las pruebas lo leen en acciones, como dice su globo («Comprar 4»). */
const enAcciones = (f: FilaRadar) => {
  const texto = f['Qué hacer'];
  const m = /^(Vendiste|Recompraste)$|^([^$]*?) \$/.exec(String(texto));
  const g = /^(\d+) acci(?:ón|ones)(.*)$/.exec(String(f[ACCIONES_QUE_HACER] ?? ''));
  return typeof texto === 'string' && m && g ? `${m[1] ?? m[2]} ${g[1]}${g[2]}` : texto;
};
const hacer = (filas: FilaRadar[] | null) =>
  Object.fromEntries((filas ?? []).map((f) => [String(f.Ticker), enAcciones(f)]));
/** El texto tal cual, con las acciones fraccionadas: solo el dinero. */
const enDinero = (filas: FilaRadar[] | null) => Object.fromEntries((filas ?? []).map((f) => [String(f.Ticker), f['Qué hacer']]));
const seguir = (...a: Parameters<typeof seguirTodo>) => seguirTodo(...a)?.filas ?? null;
const P = pesos({ SNDK: 40, LLY: 40, WMT: 20 });

describe('qué hacer para seguir un portafolio guardado', () => {
  it('compra lo que falta, vende lo que se pasa, deja lo que está cerca y señala lo que sobra', () => {
    const f = seguir(P, ahora([pos('SNDK', 5), pos('LLY', 2), pos('WMT', 11), pos('INTC', 8, 10)]), 1000, 1);
    expect(hacer(f)).toEqual({ SNDK: 'Vender 1', LLY: 'Comprar 6', WMT: '✓ Bien', INTC: 'Sobra: vender 8' });
    expect(f!.map((x) => x.Tienes)).toEqual([50, 10, 22, 8]);
    expect(f![3]).toMatchObject({ Ticker: 'INTC', 'Peso óptimo': 0, Precio: 10 });
  });

  it('dice cuánto dinero es y qué activos se pasan de su peso', () => {
    const s = seguirTodo(P, ahora([pos('SNDK', 60), pos('WMT', 30), pos('INTC', 8, 10)], { fraccionadas: true }), 10_000, 1)!;
    expect(s.filas.map((f) => f['Qué hacer'])).toEqual(['Vender $2,000.00', 'Comprar $4,000.00', 'Comprar $1,400.00', 'Sobra: vender $80.00']);
    // Cuántas acciones son va aparte, en su globo.
    expect(s.filas.map((f) => f[ACCIONES_QUE_HACER])).toEqual(['20 acciones', '80 acciones', '70 acciones', '8 acciones']);
    // En los que se pasan no hay compra que partir.
    expect(s.pasados).toEqual(['SNDK']);
    // Con poco dinero, los centavos cuentan.
    expect(seguirTodo(P, ahora([], { fraccionadas: true }), 10, 1)!.filas[0]['Qué hacer']).toBe('Comprar $4.00');
  });

  it('sin nada comprado pide el total, también por partes, y dice cuándo no llega', () => {
    expect(hacer(seguir(P, ahora([]), 1000, 1))).toEqual({ SNDK: 'Comprar 4', LLY: 'Comprar 8', WMT: 'Comprar 10' });
    expect(hacer(seguir(P, ahora([pos('LLY', 6)]), 1000, 3))).toEqual({ SNDK: 'Comprar 4 (1 o 2 por parte)', LLY: 'Comprar 2', WMT: 'Comprar 10 (3 o 4 por parte)' });
    expect(hacer(seguir(pesos({ CARA: 50, WMT: 50 }), ahora([]), 1000, 1)).CARA).toBe('No llega para 1 acción');
    expect(seguir(P, ahora([], { fraccionadas: true }), 333, 1)![0]).toMatchObject({ 'Qué hacer': 'Comprar $133.20', [ACCIONES_QUE_HACER]: '1.332 acciones' });
  });

  it('que el portafolio suba entero no obliga a vender, y una operación ajena no lo agranda', () => {
    const doble = [pos('SNDK', 8), pos('LLY', 16), pos('WMT', 20)];
    expect(hacer(seguir(P, ahora(doble), 1000, 1))).toEqual({ SNDK: '✓ Bien', LLY: '✓ Bien', WMT: '✓ Bien' });
    expect(hacer(seguir(P, ahora([pos('INTC', 500, 10)]), 1000, 1)).SNDK).toBe('Comprar 4');
  });

  it('haber puesto más de su capital, o bajarlo después, sí pide vender; lo que ganó no cuenta como puesto', () => {
    // Pagó 1,000 $ y ya vale 2,000 $.
    const doble = [{ ...pos('SNDK', 8), coste: 400 }, { ...pos('LLY', 16), coste: 400 }, { ...pos('WMT', 20), coste: 200 }];
    const bien = { SNDK: '✓ Bien', LLY: '✓ Bien', WMT: '✓ Bien' };
    expect(hacer(seguir(P, ahora(doble), 1000, 1))).toEqual(bien);
    // Unos dólares de más al comprar no obligan a vender lo que subió.
    expect(hacer(seguir(P, ahora(doble), 990, 1))).toEqual(bien);
    expect(hacer(seguir(P, ahora(doble), 500, 1))).toEqual({ SNDK: 'Vender 4', LLY: 'Vender 8', WMT: 'Vender 10' });
    // Al subirlo, pide lo que falta.
    expect(hacer(seguir(P, ahora(doble), 4000, 1))).toEqual({ SNDK: 'Comprar 12', LLY: 'Comprar 24', WMT: 'Comprar 30' });
  });

  it('junta varias posiciones del mismo activo y separa las del lado contrario', () => {
    const f = seguir(P, ahora([pos('SNDK', 2), pos('SNDK', 2), pos('LLY', 3, 50, true)]), 1000, 1)!;
    expect(hacer(f.slice(0, 3))).toMatchObject({ SNDK: '✓ Bien', LLY: 'Comprar 8' });
    expect(f[3]).toMatchObject({ Ticker: 'LLY', Dirección: 'Venta', 'Qué hacer': 'Sobra: recomprar $150.00', [ACCIONES_QUE_HACER]: '3 acciones' });
  });

  it('un activo con peso 0 sobra si lo tienes, y sin saber las posiciones o el dinero no dice nada', () => {
    const f = pesos({ SNDK: 100, WMT: 0 });
    expect(hacer(seguir(f, ahora([pos('WMT', 3)]), 1000, 1)).WMT).toBe('Sobra: vender 3');
    expect(hacer(seguir(f, ahora([]), 1000, 1)).WMT).toBeNull();
    expect(seguir(P, ahora(null), 1000, 1)).toBeNull();
    expect(seguir(P, ahora([]), 0, 1)).toBeNull();
  });

  it('«Tienes» no suma más de 100 % aunque se ponga más dinero que el capital, y dice cuánto de más', () => {
    const dos = pesos({ LLY: 54.8, JPM: 45.2 });
    const van = ahora([{ ...pos('LLY', 92.488, 135.055), coste: 12_490.97 }, { ...pos('JPM', 36, 311.72), coste: 11_221.92 }], { filas: [{ Ticker: 'LLY', Precio: 135.055 }, { Ticker: 'JPM', Precio: 311.72 }] });
    const s = seguirTodo(dos, van, 22_797, 1)!;
    expect(s.filas.map((f) => Number(f.Tienes).toFixed(1))).toEqual(['52.7', '47.3']);
    expect(s.deMas).toBeCloseTo(915.89, 0);
    // Uno que no es del reparto también cuenta en el total.
    const conOtro = seguirTodo(dos, { ...van, posiciones: [...van.posiciones!, { id: 'x', ...pos('INTC', 100, 50) }] }, 22_797, 1)!;
    expect(conOtro.filas.reduce((t, f) => t + Number(f.Tienes), 0)).toBeCloseTo(100, 6);
    // A medio entrar se sigue midiendo sobre el capital entero.
    const medio = seguirTodo(dos, ahora([pos('LLY', 46.244, 135.055)], { filas: [{ Ticker: 'LLY', Precio: 135.055 }] }), 22_797, 1)!;
    expect(Number(medio.filas[0].Tienes).toFixed(1)).toBe('27.4');
    expect(medio.deMas).toBe(0);
  });

  it('si baja, no pide más dinero que el que queda de su capital', () => {
    // 1,000 $ puestos que ya valen 800 $: no hay nada más que poner.
    const cayo = [{ ...pos('SNDK', 4, 80), coste: 400 }, { ...pos('LLY', 8, 40), coste: 400 }, { ...pos('WMT', 10, 16), coste: 200 }];
    const filas = [{ Ticker: 'SNDK', Precio: 80 }, { Ticker: 'LLY', Precio: 40 }, { Ticker: 'WMT', Precio: 16 }];
    const s = seguirTodo(P, ahora(cayo, { filas }), 1000, 1)!;
    expect(hacer(s.filas)).toEqual({ SNDK: '✓ Bien', LLY: '✓ Bien', WMT: '✓ Bien' });
    expect(s.filas.map((f) => f.Tienes)).toEqual([40, 40, 20]);
    expect([s.completo, s.libre]).toEqual([true, 0]);
    // Con la mitad puesta y bajando, lo que propone cabe en lo que queda.
    const mitad = seguirTodo(P, ahora(cayo.map((p) => ({ ...p, acciones: p.acciones / 2, coste: p.coste / 2 })), { filas, fraccionadas: true }), 1000, 1)!;
    expect(mitad.libre).toBe(500);
    expect(mitad.compras.reduce((t, c) => t + c.acciones! * c.precio!, 0)).toBeCloseTo(500, 1);
  });

  it('si antes hay que vender, propone solo lo que cabe y dice de qué sobra', () => {
    const filas = [{ Ticker: 'LLY', Precio: 1350.55 }, { Ticker: 'JPM', Precio: 311.72 }];
    const lly = { ...pos('LLY', 15, 1350.55), coste: 20_258.25 };
    const dos = pesos({ LLY: 54.8, JPM: 45.2 });
    const van = (partes: number) => seguirTodo(dos, ahora([lly], { filas, fraccionadas: true }), 22_797, partes)!;
    const s = van(1);
    // Lo que se puede comprar ahora con lo que queda, no lo que faltaría para su peso (33.056).
    expect(s.filas.map((f) => f['Qué hacer'])).toEqual(['Vender $7,765.53', 'Comprar $2,538.74']);
    expect([s.libre, s.vender]).toEqual([2538.75, ['LLY']]);
    expect(s.noCabe).toBeCloseTo(10_304.2, 0);
    expect(s.compras[0].acciones! * 311.72).toBeCloseTo(2538.75, 0);
    // Por partes, se parte lo que cabe.
    expect(van(5).filas[1]).toMatchObject({ 'Qué hacer': 'Comprar $2,538.74 ($507.73 por parte)', [ACCIONES_QUE_HACER]: '8.1443 acciones (1.6288 por parte)' });
    expect(van(5).compras[0].acciones).toBe(1.6288);
    // Vendido lo que sobraba, cabe todo.
    const ya = seguirTodo(dos, ahora([{ ...lly, acciones: 9.2501, coste: 12_492.72 }], { filas, fraccionadas: true }), 22_797, 1)!;
    expect([hacer(ya.filas).LLY, ya.noCabe, ya.vender]).toEqual(['✓ Bien', 0, []]);
    expect(ya.compras[0].acciones).toBeCloseTo(33.056, 2);
  });

  it('con uno pasado de su peso, los demás se reparten lo que queda, y al venderlo suben hasta el suyo', () => {
    const filas = [{ Ticker: 'SNDK', Precio: 87.46 }, { Ticker: 'LLY', Precio: 1350.55 }, { Ticker: 'JPM', Precio: 311.72 }, { Ticker: 'PG', Precio: 176.38 }];
    const r = pesos({ SNDK: 37.2, LLY: 23.4, JPM: 19.7, PG: 19.7 });
    const con = (acciones: number, coste: number) => seguirTodo(r, ahora([{ ...pos('LLY', acciones, 1350.55), coste }], { filas, fraccionadas: true }), 22_792.72, 1)!;
    const antes = con(13, 17_557.15);
    const cuesta = (s: typeof antes) => s.compras.reduce((t, c) => t + c.acciones! * c.precio!, 0);
    expect(hacer(antes.filas).LLY).toBe('Vender $12,223.69');
    expect(cuesta(antes)).toBeCloseTo(5235.57, 0);
    // En la misma proporción que sus pesos.
    expect((antes.compras[0].acciones! * 87.46) / (antes.compras[1].acciones! * 311.72)).toBeCloseTo(37.2 / 19.7, 2);
    const despues = con(3.9491, 5333.46);
    expect(hacer(despues.filas)).toMatchObject({ SNDK: 'Comprar $8,478.89', LLY: '✓ Bien', JPM: 'Comprar $4,490.14', PG: 'Comprar $4,490.16' });
    expect(cuesta(despues)).toBeCloseTo(17_459.2, 0);
    // Sin nada libre no propone comprar.
    const sin = con(17, 22_792.72);
    expect(hacer(sin.filas)).toMatchObject({ SNDK: 'No alcanza todavía', JPM: 'No alcanza todavía', PG: 'No alcanza todavía' });
    expect([sin.compras, sin.completo]).toEqual([[], true]);
  });

  it('sabe cuándo ya está todo comprado', () => {
    const completo = (...a: Parameters<typeof ahora>) => seguirTodo(P, ahora(...a), 1000, 1)!.completo;
    const todo = [pos('SNDK', 4), pos('LLY', 8), pos('WMT', 10)];
    expect(completo(todo)).toBe(true);
    // Tener de más no es que falte.
    expect(completo([pos('SNDK', 8), ...todo.slice(1)].map((p) => ({ ...p, coste: p.acciones * p.precio })))).toBe(true);
    expect(completo(todo.slice(1))).toBe(false);
    // Saliste de uno: puede que vuelvas a entrar.
    expect(completo(todo.slice(1), { vendidas: [{ ticker: 'SNDK', venta: false, acciones: 4 }] })).toBe(false);
    // Con el dinero puesto en otro no cabe ninguna compra, hasta que vendas lo que sobra.
    const lly = (coste: number, p: object = { fraccionadas: true }) => completo([{ ...pos('LLY', coste / 50), coste }], p);
    expect([lly(1000), lly(999.5), lly(900), lly(980)]).toEqual([true, true, false, false]);
    // Con acciones enteras, si no llega ni para la más barata ($20).
    expect([lly(985, {}), lly(950, {})]).toEqual([true, false]);
  });

  it('solo cuentan las posiciones de este portafolio, y las compras salen listas para registrar', () => {
    const filas = [{ Ticker: 'SNDK', Precio: 100, SL: 90.123, TP: 130 }, { Ticker: 'LLY', Precio: 50, SL: 0 }, { Ticker: 'WMT', Precio: 20 }];
    const s = seguirTodo(P, ahora([{ ...pos('SNDK', 4), suya: false }, pos('LLY', 2)], { filas }), 1000, 3)!;
    expect(hacer(s.filas)).toEqual({ SNDK: 'Comprar 4 (1 o 2 por parte)', LLY: 'Comprar 6 (1 ahora y 5 en 2 partes)', WMT: 'Comprar 10 (3 o 4 por parte)' });
    expect(s.compras).toEqual([
      { ticker: 'SNDK', venta: false, acciones: 1, precio: 100, sl: 90.123, tp: 130, suma: false, tenia: 0, parte: { n: 1, de: 3 } },
      { ticker: 'LLY', venta: false, acciones: 1, precio: 50, sl: null, tp: null, suma: true, tenia: 2, parte: { n: 1, de: 3 } },
      { ticker: 'WMT', venta: false, acciones: 3, precio: 20, sl: null, tp: null, suma: false, tenia: 0, parte: { n: 1, de: 3 } },
    ]);
    // De una vez, o con todas las partes ya hechas, no hay parte que decir.
    for (const [acciones, compras, partes] of [[2, 1, 1], [6, 3, 3]]) expect(seguirTodo(P, ahora([{ ...pos('LLY', acciones), compras }]), 1000, partes)!.compras.find((c) => c.ticker === 'LLY')!.parte).toBeNull();
  });

  it('sin gestión de riesgo ofrece todos sus activos sin decir cuántas acciones, y al activarla cuenta lo apuntado', () => {
    const filas = [{ Ticker: 'SNDK', Precio: 100, SL: 90 }, { Ticker: 'LLY', Precio: 50 }, { Ticker: 'WMT', Precio: 20 }];
    const van = [{ ...pos('SNDK', 2), compras: 3 }, { ...pos('LLY', 4), compras: 3 }, { ...pos('WMT', 5), compras: 3 }];
    const sin = ahora(van, { filas: filas.slice(0, 2), gestion_riesgo_activa: false });
    const nada = { acciones: null, sl: null, tp: null, venta: false };
    expect(comprasSinProponer([...P, ...pesos({ INTC: 0, KO: 5 })], sin, 6)).toEqual([
      { ...nada, ticker: 'SNDK', precio: 100, suma: true, tenia: 2, parte: { n: 4, de: 6 } },
      { ...nada, ticker: 'LLY', precio: 50, suma: true, tenia: 4, parte: { n: 4, de: 6 } },
      { ...nada, ticker: 'WMT', precio: 20, suma: true, tenia: 5, parte: { n: 4, de: 6 } },
      { ...nada, ticker: 'KO', precio: null, suma: false, tenia: 0, parte: { n: 1, de: 6 } },
    ]);
    expect(comprasSinProponer(P, ahora(null), 1)).toEqual([]);
    expect(comprasSinProponer(P, ahora([], { filas }), 1)[0].sl).toBe(90);
    // Al activarla con la mitad puesta, pide solo la otra mitad, en las partes que quedan.
    const s = seguirTodo(P, ahora(van, { filas }), 1000, 6)!;
    expect(hacer(s.filas)).toEqual({ SNDK: 'Comprar 2 (1 por parte)', LLY: 'Comprar 4 (1 o 2 por parte)', WMT: 'Comprar 5 (1 o 2 por parte)' });
    expect(s.compras.map((c) => c.parte)).toEqual([{ n: 4, de: 6 }, { n: 4, de: 6 }, { n: 4, de: 6 }]);
    // Si ya pusiste más de lo que ella repartiría, no pide vender ni comprar: solo mantiene los pesos.
    expect(hacer(seguir(P, ahora(van, { filas }), 300, 6))).toEqual({ SNDK: '✓ Bien', LLY: '✓ Bien', WMT: '✓ Bien' });
  });

  it('al elegir las partes se reparte lo que falta, aunque ya tuvieras algo', () => {
    // 2 de las 8 que tocan, compradas antes de elegir: no gastan ninguna parte.
    const con = (partes: number) => seguirTodo(P, ahora([{ ...pos('LLY', 2), compras: 0 }], { fraccionadas: true }), 1000, partes)!;
    expect([2, 3, 4].map((n) => enDinero(con(n).filas).LLY)).toEqual(['Comprar $300.00 ($100.00 ahora y $200.00 en 1 parte)', 'Comprar $300.00 ($33.34 ahora y $266.67 en 2 partes)', 'Comprar $300.00 ($100.00 por parte)']);
    expect(con(3).compras.find((c) => c.ticker === 'LLY')!.parte).toEqual({ n: 1, de: 3 });
  });

  it('con muchas partes de lo poco que faltaba, no se da por bueno antes de tiempo', () => {
    // De LLY tocan 8 ($400, el 40 %). Tenías 6 al elegir 4 partes desde ahora: se reparten las 2 que faltaban, media por parte.
    // Con 1 más (2 partes puestas) falta 1 acción (5 puntos): con media parte del peso entero (5) diría «✓ Bien».
    const con = (acciones: number) => hacer(seguir(P, ahora([{ ...pos('LLY', acciones), compras: 2, nuevas: acciones - 6 }], { fraccionadas: true }), 1000, { todos: 1, de: { LLY: 4 } }));
    expect(con(7).LLY).toBe('Comprar 1 (0.5 por parte)');
    // Con 7,9 (falta menos de media parte de las suyas) ya sí.
    expect(con(7.9).LLY).toBe('✓ Bien');
  });

  it('al cambiar las partes con algo comprado, dice cómo queda contándolas desde ahora o en total', () => {
    // De LLY tocan 8 a $50.
    const con = (n: number, acciones: number, hechas: number | undefined, p: object = {}, filas = P) =>
      opcionesPartes(filas, ahora(acciones ? [{ ...pos('LLY', acciones, 50, filas !== P), hechas, compras: 1 }] : [], p), 1000, 3, 'LLY', n);
    expect(con(4, 2, 1)).toEqual({ venta: false, hechas: 1, faltan: 6, mas: { compras: 4, cada: '1 o 2 acciones' }, total: { compras: 3, cada: '2 acciones' }, iguales: null });
    expect(con(4, 2, 1, { fraccionadas: true })).toMatchObject({ mas: { compras: 4, cada: '$75.00' }, total: { compras: 3, cada: '$100.00' } });
    // Coincide con lo que pedirá después «Qué hacer».
    // Las 6 que faltan en 4 partes: 2, 1, 2 y 1 (redondeando lo que toca llevar al acabar cada una).
    const luego = (acciones: number, compras: number) =>
      seguirTodo(P, ahora([{ ...pos('LLY', acciones), compras, nuevas: acciones - 2 }]), 1000, { todos: 1, de: { LLY: 4 } })!.compras.find((c) => c.ticker === 'LLY')!;
    expect([luego(2, 0).parte, luego(2, 0).acciones, luego(4, 1).parte, luego(4, 1).acciones]).toEqual([{ n: 1, de: 4 }, 2, { n: 2, de: 4 }, 1]);
    // Aunque vendieras algo: al cambiarlas deja de contar.
    expect(con(4, 2, 1, { vendidas: [{ ticker: 'LLY', venta: false, acciones: 6 }] })).toMatchObject({ faltan: 6 });
    // Menos acciones que compras: no se prometen más de las que caben.
    expect(con(4, 5, 2)).toMatchObject({ faltan: 3, mas: { compras: 3, cada: '1 acción' }, total: { compras: 2, cada: '1 o 2 acciones' } });
    // Sin nada que elegir: nada comprado, ya van tantas, completo, sale lo mismo o el servidor aún no lo dice.
    for (const o of [con(4, 0, 0), con(1, 2, 1), con(3, 2, 3), con(4, 8, 1), con(8, 2, 1), con(4, 2, undefined)]) expect(o).toBeNull();
    // «Una vez» con algo comprado: 1 compra más o 1 en total es la misma compra.
    expect(con(1, 2, 1, { fraccionadas: true })).toBeNull();
    // En corto, solo cuenta lo vendido en corto.
    const cortos = P.map((f) => ({ ...f, Dirección: 'Venta' }));
    expect(con(4, 2, 1, {}, cortos)).toMatchObject({ venta: true, hechas: 1 });
    expect(opcionesPartes(cortos, ahora([{ ...pos('LLY', 2), hechas: 1 }]), 1000, 3, 'LLY', 4)).toBeNull();
  });

  it('una parte puesta en varias compras cuenta por lo invertido, no por cuántas compras', () => {
    // De WMT tocan 10 en 3 partes: llevar 3, luego 7 y luego 10.
    const wmt = (acciones: number, compras: number) => {
      const s = seguirTodo(P, ahora([{ ...pos('WMT', acciones), compras }]), 1000, { todos: 1, de: { WMT: 3 } })!;
      const c = s.compras.find((x) => x.ticker === 'WMT');
      return [hacer(s.filas).WMT, c?.acciones, c?.parte];
    };
    // La primera parte en tres compras: sigue la segunda, no todo lo que falta de una vez.
    expect(wmt(3, 3)).toEqual(['Comprar 7 (3 o 4 por parte)', 4, { n: 2, de: 3 }]);
    // A medias de la primera, aunque ya sean tres compras: lo que le falta.
    expect(wmt(2, 3)).toEqual(['Comprar 8 (1 ahora y 7 en 2 partes)', 1, { n: 1, de: 3 }]);
    // Con las tres partes hechas, que falte un poco (porque bajó el precio) no pide otra parte.
    expect(wmt(9, 3)[0]).toBe('✓ Bien');
  });

  it('cada activo lleva sus partes', () => {
    const s = seguirTodo(P, ahora([pos('LLY', 2)]), 1000, { todos: 4, de: { SNDK: 1, LLY: 2 } })!;
    expect(hacer(s.filas)).toEqual({ SNDK: 'Comprar 4', LLY: 'Comprar 6 (2 ahora y 4 en 1 parte)', WMT: 'Comprar 10 (2 o 3 por parte)' });
    expect(s.compras.map((c) => c.parte)).toEqual([null, { n: 1, de: 2 }, { n: 1, de: 4 }]);
  });

  it('no pide recomprar lo que ya vendiste, solo lo que falte además', () => {
    const con = (acciones: number, n: number, partes = 1) =>
      hacer(seguir(P, ahora(acciones ? [pos('LLY', acciones)] : [], { vendidas: [{ ticker: 'LLY', venta: false, acciones: n }] }), 1000, partes)).LLY;
    expect([con(5, 3), con(0, 8), con(2, 2)]).toEqual(['Vendiste una parte', 'Vendiste 8', 'Comprar 4']);
    expect(con(0, 8, 3)).toBe('Vendiste 8');
    // Con acciones fraccionadas, cuántas fueron va en su globo.
    const suelta = (quedan: number, acciones: number) => seguir(P, ahora(quedan ? [pos('LLY', quedan)] : [], { fraccionadas: true, vendidas: [{ ticker: 'LLY', venta: false, acciones }] }), 1000, 1)![1];
    expect(suelta(0, 8)).toMatchObject({ 'Qué hacer': 'Vendiste', [ACCIONES_QUE_HACER]: '8 acciones' });
    expect(suelta(5, 3)).toMatchObject({ 'Qué hacer': 'Vendiste una parte', [ACCIONES_QUE_HACER]: '3 acciones' });
    // Lo vendido del lado contrario no cuenta, y si aún tienes bastante no hay nada que decir.
    expect(hacer(seguir(P, ahora([], { vendidas: [{ ticker: 'LLY', venta: true, acciones: 8 }] }), 1000, 1)).LLY).toBe('Comprar 8');
    expect(con(8, 3)).toBe('✓ Bien');
  });

  it('si uno sube mucho, con vender lo que sobra una vez basta para comprar lo demás', () => {
    const DOS = pesos({ SNDK: 50, LLY: 50 });
    const con = (sndk: number, coste: number, lly: number, dinero: number) =>
      seguirTodo(DOS, ahora([{ ...pos('SNDK', sndk), coste }, { ...pos('LLY', lly), coste: lly * 50 }], { fraccionadas: true }), dinero, 1)!;
    // $1,000 a medias; SNDK ha doblado: vale $1,000 y LLY $500.
    expect(enDinero(con(10, 500, 10, 1000).filas)).toEqual({ SNDK: 'Vender $250.00', LLY: 'No alcanza todavía' });
    // Los $125 ganados al venderlas ya son del portafolio.
    const luego = con(7.5, 375, 10, 1125);
    expect([enDinero(luego.filas), luego.libre]).toEqual([{ SNDK: '✓ Bien', LLY: 'Comprar $250.00' }, 250]);
    expect(enDinero(con(7.5, 375, 15, 1125).filas)).toEqual({ SNDK: '✓ Bien', LLY: '✓ Bien' });
  });

  it('si saliste del todo no propone recomprar aunque baje el precio, hasta que vuelvas a entrar', () => {
    const barato = { vendidas: [{ ticker: 'LLY', venta: false, acciones: 3 }] };
    expect(hacer(seguir(P, ahora([], barato), 1000, 1)).LLY).toBe('Vendiste 3');
    expect(seguirTodo(P, ahora([], barato), 1000, 1)!.salidos).toEqual(['LLY']);
    expect(seguirTodo(P, ahora([], barato), 1000, 1)!.compras.map((c) => c.ticker)).toEqual(['SNDK', 'WMT']);
    expect(hacer(seguir(P, ahora([pos('LLY', 1)]), 1000, 1)).LLY).toBe('Comprar 7');
  });

  it('si varios se pasan un poco y dejan a otro sin dinero, pide vender ese poco', () => {
    const T = pesos({ SNDK: 50, LLY: 40, WMT: 10 });
    const con = (a: number, b: number) => seguirTodo(T, ahora([{ ...pos('SNDK', a), coste: a * 100 }, { ...pos('LLY', b), coste: b * 50 }], { fraccionadas: true }), 1000, 1)!;
    const s = con(5.45, 9);
    expect(enDinero(s.filas)).toEqual({ SNDK: 'Vender $45.00', LLY: 'Vender $50.00', WMT: 'Comprar $5.00' });
    expect([s.vender, s.noCabe]).toEqual([['SNDK', 'LLY'], 100]);
    // Si con lo que queda llega a su peso, no se toca nada ni se avisa.
    const bien = con(5.1, 8);
    expect(hacer(bien.filas)).toEqual({ SNDK: '✓ Bien', LLY: '✓ Bien', WMT: 'Comprar $90.00' });
    expect(bien.noCabe).toBe(0);
  });

  it('con acciones sueltas de antes y las fraccionadas apagadas propone comprar enteras', () => {
    expect(hacer(seguir(P, ahora([pos('LLY', 2.5)]), 1000, 1)).LLY).toBe('Comprar 5');
  });

  it.each([2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12])('en %i partes se compra todo, y después solo avisa si se aleja', (partes) => {
    for (const monto of [1000, 5400, 22793]) {
      const van: Record<string, Pos> = {};
      for (let i = 0; i < partes; i++) {
        const { compras } = seguirTodo(P, ahora(Object.values(van)), monto, partes)!;
        for (const c of compras) van[c.ticker] = { ...pos(c.ticker, (van[c.ticker]?.acciones ?? 0) + c.acciones!), compras: (van[c.ticker]?.compras ?? 0) + 1 };
      }
      const f = seguir(P, ahora(Object.values(van)), monto, partes);
      expect(hacer(f)).toEqual({ SNDK: '✓ Bien', LLY: '✓ Bien', WMT: '✓ Bien' });
      for (const x of f!) expect(Number(x['Peso óptimo']) - Number(x.Tienes)).toBeLessThan((100 * PRECIOS[String(x.Ticker)]) / monto + 1e-9);
      // Terminado, una bajada pequeña no pide comprar más.
      expect(hacer(seguir(P, ahora([{ ...van.LLY, precio: 47 }], { filas: [{ Ticker: 'LLY', Precio: 47 }] }), monto, partes)).LLY).toBe('✓ Bien');
    }
  });

  it('haciendo lo que dice se llega y no vuelve a pedir nada, sin pasarse nunca al comprar', () => {
    let semilla = 7;
    const azar = () => (semilla = (semilla * 16807) % 2147483647) / 2147483647;
    for (let n = 0; n < 400; n++) {
      const nombres = Array.from({ length: 2 + Math.floor(azar() * 6) }, (_, i) => `T${i}`);
      const brutos = nombres.map(() => azar());
      const suma = brutos.reduce((s, v) => s + v, 0);
      const filas = pesos(Object.fromEntries(nombres.map((t, i) => [t, (100 * brutos[i]) / suma])));
      const precio = Object.fromEntries(nombres.map((t) => [t, 5 + azar() * 600]));
      const acciones = Object.fromEntries(nombres.map((t) => [t, azar() < 0.4 ? 0 : Math.floor(azar() * 30)]));
      const monto = 500 + azar() * 20000;
      const paso = () =>
        seguir(filas, ahora(nombres.filter((t) => acciones[t]).map((t) => pos(t, acciones[t], precio[t])), { filas: nombres.map((t) => ({ Ticker: t, Precio: precio[t] })) }), monto, 1)!;
      let quedan = -1;
      for (let vuelta = 0; vuelta < 12 && quedan; vuelta++) {
        quedan = 0;
        for (const f of paso()) {
          const m = /^(Comprar|Vender) ([\d.]+)$/.exec(String(enAcciones(f)));
          if (!m) continue;
          quedan++;
          acciones[String(f.Ticker)] += (m[1] === 'Comprar' ? 1 : -1) * Number(m[2]);
          expect(acciones[String(f.Ticker)]).toBeGreaterThan(0);
        }
      }
      expect(quedan).toBe(0);
    }
  });

  it('una cripto se compra por dinero aunque no tengas acciones fraccionadas', () => {
    const datos = ahora([], { filas: [{ Ticker: 'BTC-USD', Precio: 100_000 }, { Ticker: 'WMT', Precio: 20 }] });
    const f = seguir(pesos({ 'BTC-USD': 50, WMT: 50 }), datos, 1000, 1)!;
    expect(f.map((x) => x['Qué hacer'])).toEqual(['Comprar $500.00', 'Comprar $500.00']);
    expect(f[1][ACCIONES_QUE_HACER]).toBe('25 acciones');
    expect(f[0][ACCIONES_QUE_HACER]).toBe('0.005 BTC');
  });
});
