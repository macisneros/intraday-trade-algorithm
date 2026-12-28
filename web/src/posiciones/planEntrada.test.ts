import { describe, expect, it } from 'vitest';
import type { PlanEntradaRadar } from '../api/tipos';
import { riesgoDeMas } from './planEntrada';

const tramo = (parte: number, tipo: string, acciones: number, precio: number) => ({ parte, tipo, pct: 0, acciones, precio, cuando: '' });
// AAPL: 9.31 ahora a $345.74 y 9.31 si retrocede a $343.73, con el Stop en $339.72.
const dos: PlanEntradaRadar = { partes: 2, motivos: [], tramos: [tramo(1, 'ahora', 9.31, 345.74), tramo(2, 'retroceso', 9.31, 343.73)] };

describe('riesgoDeMas', () => {
  it('las acciones de más se toman de la parte del retroceso y arriesgan hasta el Stop desde tu precio', () => {
    const r = riesgoDeMas(dos, 18.62, 339.72)!;
    expect(r.acciones).toBeCloseTo(9.31);
    expect(r.partes).toEqual([2]);
    expect(r.precio).toBe(343.73);
    expect(r.usd).toBeCloseTo(9.31 * 2.01, 4);
    expect(riesgoDeMas(dos, 12, 339.72)!.usd).toBeCloseTo(2.69 * 2.01, 4);
  });

  it('nada que avisar con la parte 1 o menos, sin Stop, o si la parte esperaba el mismo precio (confirmación)', () => {
    expect(riesgoDeMas(dos, 9.31, 339.72)).toBeNull();
    expect(riesgoDeMas(dos, 5, 339.72)).toBeNull();
    expect(riesgoDeMas(dos, 18.62, 0)).toBeNull();
    const tres: PlanEntradaRadar = { partes: 3, motivos: [], tramos: [tramo(1, 'ahora', 4, 100), tramo(2, 'confirmacion', 3, 100), tramo(3, 'retroceso', 3, 98)] };
    expect(riesgoDeMas(tres, 7, 95)).toBeNull();
    expect(riesgoDeMas(tres, 10, 95)).toEqual({ usd: 6, acciones: 3, partes: [3], precio: 98 });
  });

  it('en corto, el Stop está arriba', () => {
    const corto: PlanEntradaRadar = { partes: 2, motivos: [], tramos: [tramo(1, 'ahora', 5, 100), tramo(2, 'retroceso', 5, 102)] };
    expect(riesgoDeMas(corto, 10, 105)!.usd).toBeCloseTo(10);
  });
});
