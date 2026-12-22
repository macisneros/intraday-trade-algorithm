import { describe, expect, it } from 'vitest';
import { mercadoEnHorario } from './horarioMercado';

// Horas en UTC de diciembre (NY = UTC-5) y de julio (NY = UTC-4, horario de verano).
const d = (iso: string) => new Date(iso);

describe('mercadoEnHorario', () => {
  it('horario regular: 09:30–16:05 NY de lunes a viernes', () => {
    expect(mercadoEnHorario(false, d('2026-12-21T14:29:00Z'))).toBe(false); // 09:29
    expect(mercadoEnHorario(false, d('2026-12-21T14:30:00Z'))).toBe(true); // 09:30
    expect(mercadoEnHorario(false, d('2026-12-21T21:04:00Z'))).toBe(true); // 16:04
    expect(mercadoEnHorario(false, d('2026-12-21T21:05:00Z'))).toBe(false); // 16:05
    expect(mercadoEnHorario(false, d('2026-12-22T00:30:00Z'))).toBe(false); // 19:30
  });

  it('horario extendido: 04:00–20:05 NY', () => {
    expect(mercadoEnHorario(true, d('2026-12-21T08:59:00Z'))).toBe(false); // 03:59
    expect(mercadoEnHorario(true, d('2026-12-21T09:00:00Z'))).toBe(true); // 04:00
    expect(mercadoEnHorario(true, d('2026-12-22T00:30:00Z'))).toBe(true); // 19:30
    expect(mercadoEnHorario(true, d('2026-12-22T01:05:00Z'))).toBe(false); // 20:05
  });

  it('fin de semana cerrado y horario de verano', () => {
    expect(mercadoEnHorario(true, d('2026-12-19T15:00:00Z'))).toBe(false); // sábado 10:00
    expect(mercadoEnHorario(false, d('2026-12-20T15:00:00Z'))).toBe(false); // domingo
    expect(mercadoEnHorario(false, d('2026-07-15T13:30:00Z'))).toBe(true); // miércoles 09:30 EDT
    expect(mercadoEnHorario(false, d('2026-07-15T13:29:00Z'))).toBe(false); // 09:29 EDT
  });
});
