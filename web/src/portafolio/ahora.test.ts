import { describe, expect, it } from 'vitest';
import type { OptimizacionResponse, PortafolioResponse } from '../api/tipos';
import { conDineroDeAhora, dineroPorRiesgo, repartoDeAhora, riesgoDesigual, stopHaCambiado } from './ahora';

const ahora = (p: object = {}) =>
  ({
    gestion_riesgo_activa: true, capital: 800, fraccionadas: false, resumen: { inversion_total: 300 }, descartados: [],
    filas: [{ Ticker: 'A', Veredicto: 'VENTA', Precio: 50, SL: 45, TP: 60 }, { Ticker: 'B', Veredicto: 'COMPRA', Precio: 30, SL: 28, TP: 36 }],
    ...p,
  }) as unknown as PortafolioResponse;
const r = {
  columnas: ['Ticker', 'Veredicto', 'Peso óptimo', 'Peso actual', 'Cambio', 'Monto $', 'Acciones', 'Volatilidad'],
  filas: [
    { Ticker: 'A', Veredicto: 'COMPRA', 'Peso óptimo': 60, 'Peso actual': 50, Cambio: 10, 'Monto $': 60, Acciones: 1, Volatilidad: 20 },
    { Ticker: 'B', Veredicto: 'COMPRA', 'Peso óptimo': 40, 'Peso actual': 50, Cambio: -10, 'Monto $': 40, Acciones: 1, Volatilidad: 30 },
  ],
} as unknown as OptimizacionResponse;

describe('datos de ahora en el reparto óptimo', () => {
  it('al construir reparte todo el capital de la gestión, al precio de ahora y sin tocar los pesos óptimos', () => {
    const { columnas, filas, total } = repartoDeAhora(r, ahora(), null);
    // Ya no sale el peso que llevaba con la gestión: es un reparto más del menú.
    expect(columnas).toEqual(['Ticker', 'Veredicto', 'Peso óptimo', 'Monto $', 'Acciones', 'SL', 'TP', 'Riesgo $', 'Volatilidad']);
    expect(filas[0]).toMatchObject({ Veredicto: 'VENTA', 'Peso óptimo': 60, 'Monto $': 480, Acciones: 9, SL: 45, TP: 60, 'Riesgo $': 45, Volatilidad: 20 });
    expect(filas[1]).toMatchObject({ 'Monto $': 320, Acciones: 10, 'Riesgo $': 20 });
    expect(total).toEqual({ monto: 800, inversion: 750, riesgo: 65, pct: 8.125 });
    expect(repartoDeAhora(r, ahora({ fraccionadas: true }), null).filas[0].Acciones).toBe(9.6);
  });

  it('sin gestión de riesgo no queda ningún dinero viejo en el reparto', () => {
    const viejo = { ...r, filas: r.filas.map((f) => ({ ...f, 'Monto $': 999 })) };
    expect(repartoDeAhora(viejo, ahora({ gestion_riesgo_activa: false }), null).filas.map((f) => f['Monto $'])).toEqual([null, null]);
    expect(repartoDeAhora(viejo, ahora(), null).filas.map((f) => f['Monto $'])).toEqual([480, 320]);
  });

  it('al capturar guarda el dinero de ahora', () => {
    const p = ahora();
    const guardado = conDineroDeAhora(r, p);
    expect(guardado.filas.map((f) => [f['Peso óptimo'], f['Monto $'], f.Acciones, f.Veredicto])).toEqual([[60, 480, 9, 'VENTA'], [40, 320, 10, 'COMPRA']]);
    // Con la gestión apagada no hay dinero que guardar.
    expect(conDineroDeAhora(r, ahora({ gestion_riesgo_activa: false }))).toBe(r);
  });

  it('junta el dato del criterio, la señal y el precio de cada activo, sin columnas vacías', () => {
    const filas = [{ Ticker: 'A', PER: 41, Confluencia: 6, Precio: 50 }];
    const con = repartoDeAhora(r, ahora({ gestion_riesgo_activa: false }), null, { filas, criterios: ['PER', 'ROE'] });
    expect(con.columnas).toEqual(['Ticker', 'PER', 'Veredicto', 'Confluencia', 'Precio', 'Peso óptimo', 'Volatilidad']);
    // La volatilidad del criterio (1 año) no pisa la del reparto (el histórico elegido).
    const volatil = repartoDeAhora(r, ahora({ gestion_riesgo_activa: false }), null, { filas: [{ Ticker: 'A', Volatilidad: 7 }], criterios: ['Volatilidad'] });
    expect(volatil.columnas).toEqual(['Ticker', 'Volatilidad (1 año)', 'Veredicto', 'Peso óptimo', 'Volatilidad']);
    expect(volatil.filas[0]).toMatchObject({ 'Volatilidad (1 año)': 7, Volatilidad: 20 });
    expect(con.filas[0]).toMatchObject({ PER: 41, Confluencia: 6, Precio: 50, 'Peso óptimo': 60 });
    expect(con.filas[1]).toMatchObject({ Ticker: 'B', PER: null, Confluencia: null });
  });

  it('un guardado trabaja solo con su capital, con la gestión apagada o encendida', () => {
    const apagada = ahora({ gestion_riesgo_activa: false });
    expect(repartoDeAhora(r, apagada, null).columnas).toEqual(['Ticker', 'Veredicto', 'Peso óptimo', 'Volatilidad']);
    const propio = repartoDeAhora(r, apagada, 5000);
    expect(propio.columnas).toEqual(['Ticker', 'Veredicto', 'Peso óptimo', 'Monto $', 'Acciones', 'Volatilidad']);
    expect(propio.filas[0]).toMatchObject({ 'Monto $': 3000, Acciones: 60 });
    expect(propio.total).toMatchObject({ riesgo: null, pct: null });
    const encendida = repartoDeAhora(r, ahora({ capital: 99 }), 5000);
    expect(encendida.filas.map((f) => [f['Monto $'], f.Acciones])).toEqual(propio.filas.map((f) => [f['Monto $'], f.Acciones]));
    expect(encendida.total!.riesgo).toBe(60 * 5 + 66 * 2);
  });

  it('si falta un activo, no se inventan sus acciones; sin datos de ahora, todo como se guardó', () => {
    const falta = repartoDeAhora(r, ahora({ filas: [ahora().filas[0]] }), null);
    expect(falta.filas[0]).toMatchObject({ Veredicto: 'VENTA', Acciones: 9 });
    expect(falta.filas[1]).toMatchObject({ Veredicto: 'COMPRA', Acciones: null, 'Riesgo $': null });
    const sinPeso = r.columnas.filter((k) => k !== 'Peso actual' && k !== 'Cambio');
    expect(repartoDeAhora(r, null, null)).toMatchObject({ columnas: sinPeso, filas: r.filas, total: null });
    // Con el capital cambiado después, el dinero es el suyo y las acciones de entonces ya no valen.
    expect(repartoDeAhora(r, null, 100)).toMatchObject({ columnas: sinPeso, filas: r.filas });
    const otro = repartoDeAhora(r, null, 1000);
    expect(otro.columnas).toEqual(sinPeso.filter((k) => k !== 'Acciones'));
    expect(otro.filas.map((f) => f['Monto $'])).toEqual([600, 400]);
  });

  it('«Mismo riesgo» sale de la distancia al Stop y avisa si cambia; sin Stop no se inventa', () => {
    const con = (SL: number) => ahora({ filas: [{ Ticker: 'A', Precio: 100, SL }, { Ticker: 'B', Precio: 100, SL: 95 }] });
    expect([...dineroPorRiesgo(con(90))]).toEqual([['A', 10], ['B', 20]]);
    expect(dineroPorRiesgo(ahora({ filas: [{ Ticker: 'A', Precio: 100 }] })).get('A')).toBeNull();
    const reparto = { filas: [{ Ticker: 'A', 'Peso óptimo': 33.33 }, { Ticker: 'B', 'Peso óptimo': 66.67 }] } as unknown as OptimizacionResponse;
    expect([stopHaCambiado(reparto, con(90)), stopHaCambiado(reparto, con(85))]).toEqual([false, true]);
  });

  it('una captura de «Mismo riesgo» lo deja de ser si algún Stop se aleja o se acerca bastante', () => {
    const reparto = { filas: [{ Ticker: 'A', 'Peso óptimo': 33.33 }, { Ticker: 'B', 'Peso óptimo': 66.67 }] } as unknown as OptimizacionResponse;
    const filas = (SL: number | null) => [{ Ticker: 'A', Precio: 100, SL }, { Ticker: 'B', Precio: 100, SL: 95 }];
    const con = (SL: number | null, p: object = {}) => riesgoDesigual(reparto, ahora({ filas: filas(SL), ...p }));
    expect([con(90), con(89), con(85), con(95)]).toEqual([false, false, true, true]);
    // Sin Stop de ahora (gestión apagada, o un activo que ya no está en el radar) no se dice nada.
    expect([con(null), con(85, { gestion_riesgo_activa: false }), con(85, { filas: filas(85).slice(0, 1) })]).toEqual([false, false, false]);
  });
});
