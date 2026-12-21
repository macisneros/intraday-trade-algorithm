import { afterEach, describe, expect, it, vi } from 'vitest';
import type { FilaRadar } from '../api/tipos';
import {
  actualizarSeguimiento,
  diasMercado,
  esViejo,
  leerSeguimiento,
  motivoSinSenal,
  senalEnOtroMarco,
} from './seguimientoSenal';

const fila = (veredicto: string, confluencia = 7): FilaRadar => ({ Ticker: 'AAPL', Veredicto: veredicto, Confluencia: confluencia });
const ms = (iso: string) => Date.parse(iso);

afterEach(() => {
  window.localStorage.clear();
  vi.useRealTimers();
});

describe('diasMercado', () => {
  it('cuenta solo días de lunes a viernes', () => {
    // Viernes 18/12 → lunes 21/12: 1 día de mercado (el fin de semana no cuenta).
    expect(diasMercado(ms('2026-12-18T15:00:00-05:00'), ms('2026-12-21T10:00:00-05:00'))).toBe(1);
    expect(diasMercado(ms('2026-12-21T10:00:00-05:00'), ms('2026-12-21T15:00:00-05:00'))).toBe(0);
    expect(diasMercado(ms('2026-12-14T10:00:00-05:00'), ms('2026-12-21T10:00:00-05:00'))).toBe(5);
  });
});

describe('seguimiento', () => {
  it('detecta la pérdida y la vuelta de la señal', () => {
    actualizarSeguimiento('5m', 'AAPL', fila('COMPRA', 7.2), 1000, 100);
    const perdido = actualizarSeguimiento('5m', 'AAPL', fila('ESPERAR / NEUTRAL', 2.6), 1300, 101);
    expect(perdido?.perdida).toEqual({ vela: 1300, precio: 101 });
    expect(motivoSinSenal(fila('ESPERAR / NEUTRAL', 2.6), perdido).texto).toContain('de 7,2 a 2,6');
    const vuelta = actualizarSeguimiento('5m', 'AAPL', fila('COMPRA', 8), 1600, 102);
    expect(vuelta?.perdida).toBeNull();
    expect(vuelta?.volvio).toBe(1600);
  });

  it('marca el giro de dirección', () => {
    actualizarSeguimiento('15m', 'AAPL', fila('COMPRA'), 1000, 100);
    const s = actualizarSeguimiento('15m', 'AAPL', fila('VENTA'), 1900, 99);
    expect(s?.giro).toEqual({ desde: 'COMPRA', vela: 1900 });
  });

  it('sugiere el otro marco con señal y descarta datos viejos', () => {
    actualizarSeguimiento('15m', 'AAPL', fila('COMPRA'), 1000, 100);
    expect(senalEnOtroMarco('AAPL', '1D')).toEqual({ marco: '15m', direccion: 'COMPRA' });
    expect(senalEnOtroMarco('AAPL', '15m')).toBeNull();
    // Dos días de mercado después, lo de 15m ya es viejo (límite intradía: 1 día).
    const s = leerSeguimiento('15m', 'AAPL')!;
    expect(esViejo(s, '15m', (s.guardado ?? 0) + 4 * 86400000)).toBe(true);
    expect(esViejo(s, '1W', (s.guardado ?? 0) + 4 * 86400000)).toBe(false);
  });
});

describe('señal en otro marco y motivo', () => {
  it('ordena los marcos recordados y olvida los que ya no la tienen', async () => {
    const { marcosConSenalRecordada, olvidarSenalRecordada } = await import('./seguimientoSenal');
    vi.useFakeTimers();
    vi.setSystemTime(ms('2026-12-21T10:00:00-05:00'));
    actualizarSeguimiento('1W', 'AAPL', fila('COMPRA', 8), 1000, 100);
    vi.setSystemTime(ms('2026-12-21T11:00:00-05:00'));
    actualizarSeguimiento('1D', 'AAPL', fila('COMPRA', 8), 1000, 100);
    expect(marcosConSenalRecordada('AAPL', '4h').map((c) => c.marco)).toEqual(['1D', '1W']);
    olvidarSenalRecordada('1D', 'AAPL');
    expect(marcosConSenalRecordada('AAPL', '4h').map((c) => c.marco)).toEqual(['1W']);
    // Al abrir 1D sin señal se apunta la vela real de la pérdida.
    expect(actualizarSeguimiento('1D', 'AAPL', fila('ESPERAR / NEUTRAL', 3), 2000, 99)?.perdida?.vela).toBe(2000);
  });

  it('no dice «bajó» si la fuerza subió y explica el fin de la desaceleración', () => {
    const subio = { direccion: 'COMPRA' as const, confluencia: 2.8, vela: 1, precio: 1 };
    expect(motivoSinSenal(fila('ESPERAR / NEUTRAL', 4.2), subio).texto).toContain('(4,2) sigue por debajo');
    expect(motivoSinSenal(fila('ESPERAR / NEUTRAL', 4.2), null).texto).toContain('(4,2) está por debajo');
    expect(motivoSinSenal(fila('ESPERAR / NEUTRAL', 4.2), { ...subio, desacelerando: true }).texto).toContain('se estaba frenando');
    const desac = actualizarSeguimiento('5m', 'AAPL', fila('COMPRA DESACELERANDO', 3), 1000, 100);
    expect(desac?.desacelerando).toBe(true);
  });
});
