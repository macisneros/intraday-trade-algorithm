import { describe, expect, it } from 'vitest';
import type { FilaRadar, OptimizacionResponse, PortafolioResponse, PosicionEnlazable } from '../api/tipos';
import { repartoDeAhora } from './ahora';
import { comprasSinProponer, seguir as seguirTodo } from './seguimiento';

type Pos = Omit<PosicionEnlazable, 'id'>;
const PRECIOS: Record<string, number> = { SNDK: 100, LLY: 50, WMT: 20, CARA: 900 };
const ahora = (posiciones: Pos[] | null, p: object = {}) =>
  ({
    gestion_riesgo_activa: true, capital: 1000, fraccionadas: false, resumen: { inversion_total: 1000 }, descartados: [],
    filas: Object.entries(PRECIOS).map(([Ticker, Precio]) => ({ Ticker, Precio })), posiciones, ...p,
  }) as unknown as PortafolioResponse;
const pos = (ticker: string, acciones: number, precio = PRECIOS[ticker], venta = false): Pos => ({ ticker, venta, acciones, precio, suya: true });
const pesos = (p: Record<string, number>): FilaRadar[] => Object.entries(p).map(([Ticker, v]) => ({ Ticker, Dirección: 'Compra', 'Peso óptimo': v }));
const hacer = (filas: FilaRadar[] | null) => Object.fromEntries((filas ?? []).map((f) => [String(f.Ticker), f['Qué hacer']]));
const seguir = (...a: Parameters<typeof seguirTodo>) => seguirTodo(...a)?.filas ?? null;
const P = pesos({ SNDK: 40, LLY: 40, WMT: 20 });

describe('qué hacer para seguir un portafolio guardado', () => {
  it('compra lo que falta, vende lo que se pasa, deja lo que está cerca y señala lo que sobra', () => {
    const f = seguir(P, ahora([pos('SNDK', 5), pos('LLY', 2), pos('WMT', 11), pos('INTC', 8, 10)]), 1000, 1);
    expect(hacer(f)).toEqual({ SNDK: 'Vender 1', LLY: 'Comprar 6', WMT: '✓ Bien', INTC: 'Sobra: vender 8' });
    expect(f!.map((x) => x.Tienes)).toEqual([50, 10, 22, 8]);
    expect(f![3]).toMatchObject({ Ticker: 'INTC', 'Peso óptimo': 0, Precio: 10 });
  });

  it('sin nada comprado pide el total, también por partes, y dice cuándo no llega', () => {
    expect(hacer(seguir(P, ahora([]), 1000, 1))).toEqual({ SNDK: 'Comprar 4', LLY: 'Comprar 8', WMT: 'Comprar 10' });
    expect(hacer(seguir(P, ahora([pos('LLY', 6)]), 1000, 3))).toEqual({ SNDK: 'Comprar 4 (1 por parte)', LLY: 'Comprar 2', WMT: 'Comprar 10 (3 por parte)' });
    expect(hacer(seguir(pesos({ CARA: 50, WMT: 50 }), ahora([]), 1000, 1)).CARA).toBe('No llega para 1 acción');
    expect(hacer(seguir(P, ahora([], { fraccionadas: true }), 333, 1)).SNDK).toBe('Comprar 1.332');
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
    expect(hacer(seguir(P, ahora(doble), 4000, 1))).toEqual({ SNDK: 'Comprar 8', LLY: 'Comprar 16', WMT: 'Comprar 20' });
  });

  it('junta varias posiciones del mismo activo y separa las del lado contrario', () => {
    const f = seguir(P, ahora([pos('SNDK', 2), pos('SNDK', 2), pos('LLY', 3, 50, true)]), 1000, 1)!;
    expect(hacer(f.slice(0, 3))).toMatchObject({ SNDK: '✓ Bien', LLY: 'Comprar 8' });
    expect(f[3]).toMatchObject({ Ticker: 'LLY', Dirección: 'Venta', 'Qué hacer': 'Sobra: recomprar 3' });
  });

  it('un activo con peso 0 sobra si lo tienes, y sin saber las posiciones o el dinero no dice nada', () => {
    const f = pesos({ SNDK: 100, WMT: 0 });
    expect(hacer(seguir(f, ahora([pos('WMT', 3)]), 1000, 1)).WMT).toBe('Sobra: vender 3');
    expect(hacer(seguir(f, ahora([]), 1000, 1)).WMT).toBeNull();
    expect(seguir(P, ahora(null), 1000, 1)).toBeNull();
    expect(seguir(P, ahora([]), 0, 1)).toBeNull();
  });

  it('solo cuentan las posiciones de este portafolio, y las compras salen listas para registrar', () => {
    const filas = [{ Ticker: 'SNDK', Precio: 100, SL: 90.123, TP: 130 }, { Ticker: 'LLY', Precio: 50, SL: 0 }, { Ticker: 'WMT', Precio: 20 }];
    const s = seguirTodo(P, ahora([{ ...pos('SNDK', 4), suya: false }, pos('LLY', 2)], { filas }), 1000, 3)!;
    expect(hacer(s.filas)).toEqual({ SNDK: 'Comprar 4 (1 por parte)', LLY: 'Comprar 6 (3 por parte)', WMT: 'Comprar 10 (3 por parte)' });
    expect(s.compras).toEqual([
      { ticker: 'SNDK', venta: false, acciones: 1, precio: 100, sl: 90.123, tp: 130, suma: false, tenia: 0, parte: { n: 1, de: 3 } },
      { ticker: 'LLY', venta: false, acciones: 3, precio: 50, sl: null, tp: null, suma: true, tenia: 2, parte: { n: 2, de: 3 } },
      { ticker: 'WMT', venta: false, acciones: 3, precio: 20, sl: null, tp: null, suma: false, tenia: 0, parte: { n: 1, de: 3 } },
    ]);
    // De una vez, o con todas las partes ya hechas, no hay parte que decir.
    for (const [compras, partes] of [[1, 1], [3, 3]]) expect(seguirTodo(P, ahora([{ ...pos('LLY', 2), compras }]), 1000, partes)!.compras.find((c) => c.ticker === 'LLY')!.parte).toBeNull();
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
    expect(hacer(s.filas)).toEqual({ SNDK: 'Comprar 2 (1 por parte)', LLY: 'Comprar 4 (1 por parte)', WMT: 'Comprar 5 (1 por parte)' });
    expect(s.compras.map((c) => c.parte)).toEqual([{ n: 4, de: 6 }, { n: 4, de: 6 }, { n: 4, de: 6 }]);
    // Si ya pusiste más de lo que ella repartiría, no pide vender ni comprar: solo mantiene los pesos.
    expect(hacer(seguir(P, ahora(van, { filas }), 300, 6))).toEqual({ SNDK: '✓ Bien', LLY: '✓ Bien', WMT: '✓ Bien' });
  });

  it('cada activo lleva sus partes', () => {
    const s = seguirTodo(P, ahora([pos('LLY', 2)]), 1000, { todos: 4, de: { SNDK: 1, LLY: 2 } })!;
    expect(hacer(s.filas)).toEqual({ SNDK: 'Comprar 4', LLY: 'Comprar 6', WMT: 'Comprar 10 (2 por parte)' });
    expect(s.compras.map((c) => c.parte)).toEqual([null, { n: 2, de: 2 }, { n: 1, de: 4 }]);
  });

  it('no pide recomprar lo que ya vendiste, solo lo que falte además', () => {
    const con = (acciones: number, n: number, partes = 1) =>
      hacer(seguir(P, ahora(acciones ? [pos('LLY', acciones)] : [], { vendidas: [{ ticker: 'LLY', venta: false, acciones: n }] }), 1000, partes)).LLY;
    expect([con(5, 3), con(0, 8), con(2, 2)]).toEqual(['Vendiste 3', 'Vendiste 8', 'Comprar 4']);
    expect(con(0, 8, 3)).toBe('Vendiste 8');
    // Lo vendido del lado contrario no cuenta, y si aún tienes bastante no hay nada que decir.
    expect(hacer(seguir(P, ahora([], { vendidas: [{ ticker: 'LLY', venta: true, acciones: 8 }] }), 1000, 1)).LLY).toBe('Comprar 8');
    expect(con(8, 3)).toBe('✓ Bien');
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
          const m = /^(Comprar|Vender) ([\d.]+)$/.exec(String(f['Qué hacer']));
          if (!m) continue;
          quedan++;
          acciones[String(f.Ticker)] += (m[1] === 'Comprar' ? 1 : -1) * Number(m[2]);
          expect(acciones[String(f.Ticker)]).toBeGreaterThan(0);
        }
      }
      expect(quedan).toBe(0);
    }
  });
});

describe('entrar en partes', () => {
  const r = { columnas: ['Ticker', 'Peso óptimo', 'Monto $', 'Acciones'], filas: pesos({ SNDK: 20, LLY: 35, WMT: 45 }) } as unknown as OptimizacionResponse;
  it('enseña lo de cada parte y avisa de los que no llegan a una acción', () => {
    const { filas, total, sinLlegar, sobran, monto } = repartoDeAhora(r, ahora(null), null, undefined, 3);
    expect(filas.map((f) => f.Acciones)).toEqual([0, 2, 7]);
    expect(filas[1]['Monto $']).toBeCloseTo(350 / 3);
    expect([monto, total!.inversion]).toEqual([1000, 240]);
    expect(total!.monto).toBeCloseTo(1000 / 3);
    expect([sinLlegar, sobran]).toEqual([['SNDK'], true]);
    expect(repartoDeAhora(r, ahora(null), null)).toMatchObject({ sinLlegar: [], sobran: false });
    // Cada uno con las suyas: lo que se invierte en la primera de cada uno.
    const mixto = repartoDeAhora(r, ahora(null), null, undefined, { todos: 1, de: { LLY: 7, WMT: 3 } });
    expect(mixto.filas.map((f) => f.Acciones)).toEqual([2, 1, 7]);
    expect(mixto.total).toMatchObject({ inversion: 390, monto: 400 });
  });
});
