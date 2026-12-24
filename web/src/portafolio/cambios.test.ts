import { describe, expect, it } from 'vitest';
import type { CapturaPortafolio, OptimizacionResponse, ParametrosOptimizar } from '../api/tipos';
import { cambiosDesde } from './cambios';
import { DEFECTO } from './optimizar';

const reparto = (pesos: Record<string, number>, hasta = '2026-12-23', extra = {}) =>
  ({ filas: Object.entries(pesos).map(([Ticker, p]) => ({ Ticker, Dirección: 'Compra', 'Peso óptimo': p, ...extra })), hasta }) as unknown as OptimizacionResponse;
const guardado = (resultado: OptimizacionResponse, params: Partial<ParametrosOptimizar> = {}) =>
  ({ marco: '1W', filas: resultado.filas, optimizacion: { params: { ...DEFECTO, ...params }, resultado } }) as unknown as CapturaPortafolio;
const ahora = (datos: OptimizacionResponse, params: Partial<ParametrosOptimizar> = {}, marco = '1W') => ({ datos, params: { ...DEFECTO, ...params }, marco });

describe('cambiosDesde', () => {
  it('una décima de redondeo no es un cambio', () => {
    expect(cambiosDesde(guardado(reparto({ A: 16.6, B: 16.7, C: 66.7 })), ahora(reparto({ A: 16.7, B: 16.6, C: 66.7 })), [])).toBeNull();
    expect(cambiosDesde(guardado(reparto({ A: 16.6, B: 83.4 })), ahora(reparto({ A: 16.8, B: 83.2 })), [])).not.toBeNull();
  });

  it('avisa de una venta que ahora cuenta como compra aunque los pesos sean iguales', () => {
    const iguales = { objetivo: 'iguales' };
    const c = cambiosDesde(guardado(reparto({ A: 50, B: 50 }, '', { Dirección: 'Venta' }), iguales), ahora(reparto({ A: 50, B: 50 }, ''), iguales), [])!;
    expect(c).toEqual({ pesos: [], motivos: ['Contaban como venta y aquí cuentan como compra: A, B.'] });
  });

  it('distingue al que no estaba del que estaba sin histórico, y dice los sectores solo si hay un máximo', () => {
    const g = guardado(reparto({ A: 60, B: 40 }, '2026-12-23', { Sector: 'Salud' }), { max_sector: 50 });
    g.filas = [...g.filas, { Ticker: 'NUEVA' }];
    const hoy = reparto({ A: 50, B: 30, NUEVA: 15, X: 5 }, '2026-12-23', { Sector: 'Energía' });
    expect(cambiosDesde(g, ahora(hoy, { max_sector: 50 }), [])!.motivos).toEqual(['No estaban en el guardado: X.', 'Ahora sí tienen histórico suficiente: NUEVA.', 'Cambió su sector: A pasó de Salud a Energía, B pasó de Salud a Energía.']);
    expect(cambiosDesde(guardado(reparto({ A: 60, B: 40 }, '2026-12-23', { Sector: 'Salud' })), ahora(hoy), [])!.motivos).toEqual(['No estaban en el guardado: NUEVA, X.']);
  });

  it('no avisa si los pesos se ven iguales, aunque haya cierres nuevos, ni sin reparto guardado', () => {
    expect(cambiosDesde(guardado(reparto({ A: 60.01, B: 39.99 })), ahora(reparto({ A: 59.99, B: 40.01 }, '2026-12-24')), [])).toBeNull();
    expect(cambiosDesde({ marco: '1W', optimizacion: null } as CapturaPortafolio, ahora(reparto({ A: 100 })), [])).toBeNull();
  });

  it('dice los pesos que cambian, primero los que más, y los activos que faltan o sobran', () => {
    const c = cambiosDesde(guardado(reparto({ A: 50, B: 30, C: 20, D: 0 })), ahora(reparto({ A: 52, B: 30, E: 18 })), ['C'])!;
    expect(c.pesos).toEqual(['C 20.0 % → fuera', 'E no estaba → 18.0 %', 'A 50.0 % → 52.0 %', 'D 0.0 % → fuera']);
    expect(c.motivos).toEqual(['Ya no están en tu radar: C.', 'No entran en este reparto: D.', 'No estaban en el guardado: E.']);
  });

  it('dice qué parámetros cambiaron, solo los que cuentan con ese objetivo', () => {
    const c = cambiosDesde(guardado(reparto({ A: 60, B: 40 }), { peso_max: 100, volatilidad_max: 20 }), ahora(reparto({ A: 40, B: 60 }), { objetivo: 'min_volatilidad', tasa_libre: 1 }), [])!;
    expect(c.motivos).toEqual(['Cambió el objetivo: de Máximo ratio de Sharpe a Mínima volatilidad.', 'Cambió el peso máximo por activo: de 100 % a 40 %.']);
  });

  it('«Mismo riesgo» sale de los Stops de ahora, y las ventas antiguas cuentan como compra', () => {
    const mismo = { objetivo: 'mismo_riesgo' };
    const c = cambiosDesde(guardado(reparto({ A: 60, B: 40 }, '2026-12-01', { Dirección: 'Venta' }), mismo), ahora(reparto({ A: 55, B: 45 }), { ...mismo, periodo: '2a' }, '4h'), [])!;
    expect(c.motivos).toEqual(['Contaban como venta y aquí cuentan como compra: A, B.', 'Usa los precios y los Stops de ahora, en 4h (se guardó en 1W).']);
  });

  it('con todo igual y otros pesos, lo dice', () => {
    expect(cambiosDesde(guardado(reparto({ A: 60, B: 40 })), ahora(reparto({ A: 55, B: 45 })), [])!.motivos).toEqual(['Los días son los mismos: se corrigió algún cierre después de guardarlo, o hay varios repartos casi igual de buenos.']);
  });
});
