import { describe, expect, it } from 'vitest';
import { nivelesMal, seguirAlPrecio, textoNiveles } from './niveles';

describe('nivelesMal', () => {
  it('en una compra, el Stop por debajo de la entrada y el objetivo por encima', () => {
    expect(nivelesMal({ venta: false, entrada: 100, sl: 95, tp: 110 })).toEqual({});
    const mal = nivelesMal({ venta: false, entrada: 100, sl: 200, tp: 97.16 });
    expect(mal.sl).toContain('por debajo de la entrada');
    expect(mal.tp).toContain('por encima de la entrada');
    expect(textoNiveles(mal)).toMatch(/^El Stop .*\. El objetivo .*\.$/);
  });

  it('en una venta, al revés', () => {
    expect(nivelesMal({ venta: true, entrada: 100, sl: 105, tp: 90 })).toEqual({});
    expect(nivelesMal({ venta: true, entrada: 100, sl: 95, tp: 110 })).toEqual({
      sl: expect.stringContaining('por encima de la entrada'),
      tp: expect.stringContaining('por debajo de la entrada'),
    });
  });

  it('0 es sin Stop ni objetivo, y sin entrada no se juzga nada', () => {
    expect(nivelesMal({ venta: false, entrada: 100, sl: 0, tp: 0 })).toEqual({});
    expect(nivelesMal({ venta: false, entrada: 0, sl: 200, tp: 1 })).toEqual({});
  });

  it('en una posición abierta el Stop puede estar en ganancias, pero no pasar el precio de ahora', () => {
    expect(nivelesMal({ venta: false, entrada: 100, sl: 105, tp: 120, apertura: false, actual: 110 })).toEqual({});
    expect(nivelesMal({ venta: false, entrada: 100, sl: 112, tp: 120, apertura: false, actual: 110 }).sl).toContain('ya lo ha pasado');
    expect(nivelesMal({ venta: false, entrada: 100, sl: 125, tp: 120, apertura: false }).tp).toContain('del Stop');
  });
});

describe('seguirAlPrecio', () => {
  it('mueve el nivel lo mismo que el precio y deja el 0 como está', () => {
    expect(seguirAlPrecio(339.72, 345.74, 355.74)).toBeCloseTo(349.72);
    expect(seguirAlPrecio(357.78, 345.74, 335.74)).toBeCloseTo(347.78);
    expect(seguirAlPrecio(0, 345.74, 355.74)).toBe(0);
    expect(seguirAlPrecio(5, 100, 1)).toBe(0.01);
  });
});
