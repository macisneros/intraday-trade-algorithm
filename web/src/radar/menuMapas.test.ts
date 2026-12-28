import { describe, expect, it } from 'vitest';
import { aplicarFiltrosYOrden, type EstadoMenuTabla } from '../tablas/motorFiltros';
import { colorDe, columnasMapas, enSuOrden, filasMapas } from './menuMapas';

const est = (Ticker: string, a: string, b: string) => ({ Ticker, E1_ORB: a, E4_SQZ: b });
const ind = (Ticker: string, a: string) => ({ Ticker, I1_EMA: a });
const FAVORITOS = ['ccc', 'AAA'];
const FILAS = filasMapas(
  {
    colsEst: ['E1_ORB', 'E4_SQZ'],
    filasEst: [est('AAA', 'LONG', 'LONG'), est('BBB', 'LONG', 'NEUTRAL'), est('CCC', 'SHORT', 'NEUTRAL'), est('SIN', 'LONG', 'LONG')],
    colsInd: ['I1_EMA'],
    filasInd: [ind('AAA', 'ALCISTA'), ind('BBB', 'BAJISTA'), ind('CCC', 'NEUTRAL')],
  },
  [{ Ticker: 'BBB', Veredicto: 'COMPRA', Confluencia: 7 }],
  FAVORITOS,
);
const ver = (m: Partial<EstadoMenuTabla>) => {
  const menu = { ord: [], flt: [], ...m };
  return aplicarFiltrosYOrden(enSuOrden(FILAS, menu, FAVORITOS), menu, (f, c) => f.valores[c]).map((f) => f.tk).join();
};

describe('menú de los mapas de calor', () => {
  it('hace lo mismo que los controles de antes', () => {
    expect(ver({})).toBe('AAA,BBB,CCC'); // SIN no está en los dos mapas.
    expect(ver({ flt: [{ col: 'Favorito', op: 'es', val: ['Sí'] }] })).toBe('CCC,AAA'); // En el orden de los favoritos…
    expect(ver({ flt: [{ col: 'Ticker', op: 'es', val: ['CCC', 'BBB'] }] })).toBe('CCC,BBB'); // …y en el que se eligieron.
    expect(ver({ ord: [{ col: 'Gris', asc: false }] })).toBe('CCC,BBB,AAA');
    expect(ver({ ord: [{ col: 'Verde', asc: false }] })).toBe('AAA,BBB,CCC');
    // La combinación es exacta, y se pueden pedir varias.
    expect(ver({ flt: [{ col: 'Combinacion', op: 'es', val: ['Solo verde'] }] })).toBe('AAA');
    expect(ver({ flt: [{ col: 'Combinacion', op: 'es', val: ['Solo verde', 'Gris + rojo'] }] })).toBe('AAA,CCC');
    expect(ver({ flt: [{ col: 'Combinacion', op: 'es', val: ['Verde + gris + rojo'] }] })).toBe('BBB');
  });

  it('y además filtra por cada columna, por cuántas hay de un color y por el veredicto', () => {
    expect(ver({ flt: [{ col: 'E1_ORB', op: 'es', val: ['LONG'] }, { col: 'E4_SQZ', op: 'no es', val: ['LONG'] }] })).toBe('BBB');
    expect(ver({ flt: [{ col: 'I1_EMA', op: 'es', val: ['NEUTRAL', 'BAJISTA'] }] })).toBe('BBB,CCC');
    expect(ver({ flt: [{ col: 'Rojo', op: '=', val: 0 }] })).toBe('AAA');
    expect(ver({ flt: [{ col: 'Veredicto', op: 'es', val: ['COMPRA'] }] })).toBe('BBB');
    expect(ver({ ord: [{ col: 'Confluencia', asc: true }] })).toBe('BBB,AAA,CCC');
  });

  it('todas las combinaciones posibles están en la lista', () => {
    const lista = columnasMapas([], []).find((c) => c.id === 'Combinacion')!.opciones!;
    expect(new Set(lista).size).toBe(7);
    expect(FILAS.every((f) => lista.includes(f.valores.Combinacion as string))).toBe(true);
    expect(['LONG', 'alcista', 'SHORT', 'BAJISTA', '-', null].map(colorDe)).toEqual(['verde', 'verde', 'rojo', 'rojo', 'gris', 'gris']);
  });
});
