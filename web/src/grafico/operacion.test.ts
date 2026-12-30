import { describe, expect, it } from 'vitest';
import type { GraficoResponse, PosicionGrafico } from '../api/tipos';
import { marcasOperacion, operacionVisible, puntosOperacion, resumenOperacion, textoConUsd, textoEje } from './operacion';

const hora = (hhmm: string) => Date.parse(`2026-12-29T${hhmm}:00Z`) / 1000;
const vela = (hhmm: string, close: number, high = close, low = close) => ({ time: hora(hhmm), open: close, high, low, close, volume: 1 });
const posicion = (extra: Partial<PosicionGrafico> = {}): PosicionGrafico => ({
  direccion: 'LONG', ficticia: false, entrada: 100, sl: null, tp: null, cantidad: 10, id: 'a', desde_ts: hora('09:32'),
  mejores: [{ precio: 101, time: hora('09:35'), solo_dia: false }], ventas: [], ...extra,
});
const grafico = (posiciones: PosicionGrafico[]) =>
  ({ ticker: 'SMCI', marco: '5m', velas: [vela('09:25', 90), vela('09:30', 100.5), vela('09:35', 100.8), vela('09:40', 99)], posiciones }) as unknown as GraficoResponse;

describe('Tu operación', () => {
  it('empieza en la vela de la entrada y dice cuánto se ha devuelto', () => {
    const d = grafico([posicion()]);
    expect(puntosOperacion(d).map((p) => p.time)).toEqual(['09:30', '09:35', '09:40'].map(hora));
    const pierde = resumenOperacion(d, null, 99)!;
    expect(pierde.ahora).toBe('Vas en -1.00% (−$10.00) desde $100.00');
    expect(pierde.maximo).toBe('Llegaste a +1.00% ($101.00, el 29/12, vela de las 09:35): has devuelto toda esa ganancia y ahora pierdes.');
    expect([pierde.alerta, pierde.sinStop, pierde.otras]).toEqual([true, true, 0]);
    expect(resumenOperacion(d, null, 100.3)!.maximo).toContain('has devuelto el 70% de lo que ganabas.');
    expect(resumenOperacion(d, null, 101)!.maximo).toBe('Estás en lo máximo que has llegado a ganar.');
  });

  it('la vela en curso mueve el máximo, y las ventas parciales van en su vela', () => {
    const d = grafico([posicion({ ventas: [{ time: hora('09:37'), precio: 100.9, cantidad: 5 }] })]);
    const vivo = { time: hora('09:45'), high: 102, low: 99, close: 101.5 };
    const m = marcasOperacion(d, vivo);
    expect(m.maximo[0].time).toBe(hora('09:45'));
    expect(m.maximo[0].value).toBeCloseTo(1.45); // la mitad vendida a +0.9% y la otra a +2%
    expect(m.ventas[0].time).toBe(hora('09:35'));
    expect(marcasOperacion(d, null).maximo[0].time).toBe(hora('09:35'));
  });

  it('el eje y la leyenda, en dólares', () => {
    const p = posicion({ cantidad: 841.6426, entrada: 26.86 });
    expect([textoEje(p, 1.0052, 'SMCI'), textoEje(p, 0.26, 'SMCI'), textoEje(p, 0, 'SMCI')]).toEqual(['+$227', '+$58.78', '$0']);
    expect(textoEje(posicion({ cantidad: null }), 0.26, 'SMCI')).toBe('+0.26%');
    expect(textoConUsd(posicion({ direccion: 'SHORT' }), 1, 'SMCI')).toBe('+1.00% (+$10.00)');
  });

  it('tras vender una parte cuenta lo cobrado más lo que queda', () => {
    // 5 de 10 vendidas a $101 (+$5); las otras 5, a $99 (−$5).
    const d = grafico([posicion({ cantidad: 5, ventas: [{ time: hora('09:36'), precio: 101, cantidad: 5 }], mejores: [{ precio: 100.9, time: hora('09:35'), solo_dia: false }] })]);
    const r = resumenOperacion(d, null, 99.5)!;
    expect(r.ahora).toBe('Vas en total en +0.25% (+$2.50) desde $100.00: +$5.00 en lo que ya vendiste y −$2.50 en lo que queda abierto');
    expect(r.maximo).toBe('Llegaste a +1.00% ($101.00, el 29/12 a las 09:36, al vender): has devuelto el 75% de lo que ganabas.');
    expect(puntosOperacion(d).map((p) => Number(p.value.toFixed(2)) + 0)).toEqual([0.5, 0.9, 0]);
  });

  it('recién abierta sale con tu entrada, y al cerrarla se queda con su salida', () => {
    const nueva = grafico([posicion({ desde_ts: hora('09:47'), mejores: [] })]);
    expect(puntosOperacion(nueva)).toEqual([{ time: hora('09:40'), value: 0 }]);
    expect(resumenOperacion(nueva, null, 100)!.maximo).toBe('Aún no ha cerrado ninguna vela desde que entraste.');

    const cerrada = posicion({ cantidad: 0, cerrada_ts: hora('09:36'), ventas: [{ time: hora('09:36'), precio: 100.4, cantidad: 10 }] });
    const d = { ...grafico([]), operacion_cerrada: cerrada } as GraficoResponse;
    const r = resumenOperacion(d, null, 50)!;
    expect(r.ahora).toBe('Cerrada el 29/12 a las 09:36: ganaste +0.40% (+$4.00) desde $100.00');
    expect([r.cerrada, r.sinStop, r.alerta]).toEqual([true, false, false]);
    expect(puntosOperacion(d).map((p) => p.time)).toEqual(['09:30', '09:35'].map(hora));
    // Con otra abierta, manda la abierta.
    expect(operacionVisible({ ...d, posiciones: [posicion({ id: 'z' })] })?.id).toBe('z');
  });

  it('en corto gana al bajar, y primero va la real más reciente', () => {
    const corto = posicion({ direccion: 'SHORT', mejores: [{ precio: 98, time: hora('09:35'), solo_dia: false }] });
    expect(resumenOperacion(grafico([corto]), null, 99)!.maximo).toContain('Llegaste a +2.00%');
    const varias = grafico([posicion(), posicion({ id: 'b', desde_ts: hora('09:36') }), posicion({ id: 'c', ficticia: true, desde_ts: hora('09:41') })]);
    expect(operacionVisible(varias)?.id).toBe('b');
    expect(resumenOperacion(varias, null, 99)!.otras).toBe(1);
    expect(resumenOperacion(grafico([]), null, 99)).toBeNull();
  });
});
