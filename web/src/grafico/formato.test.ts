import { describe, expect, it } from 'vitest';
import type { GraficoResponse } from '../api/tipos';
import { barrasSqueeze, barrasVolumen, capasExtra, colorRvol, cuentaAtras, lineasDePrecio, puntosSqueeze, sinCompararConSpy, sinVelasDesde, textoAtr, textoFuerza, textoRecorrido, textoRvol } from './formato';

function datos(extra: Partial<GraficoResponse> = {}): GraficoResponse {
  return {
    disponible: true, motivo: '', ticker: 'AAPL', marco: '5m', es_swing: false, datos_id: 'x', velas: [], series: {},
    squeeze_on: [], orb_high: 101, orb_low: 99, niveles_clave: [{ nombre: 'Máx. ayer', valor: 105 }],
    niveles_htf: [], niveles_htf_disponible: true, perfil: null, posiciones: [], ultimo_cierre: 100,
    ultima_alcista: true, cierre_vela_ms: null, ...extra,
  };
}

describe('gráfico', () => {
  it('dibuja ORB y niveles clave con los colores de Streamlit', () => {
    const l = lineasDePrecio(datos(), { nivelesHtf: true, perfil: false });
    expect(l.map((x) => x.titulo)).toEqual(['ORB High', 'ORB Low', 'Máx. ayer $105.00']);
    expect(l[2].color).toBe('#ff8a65');
  });

  it('en marcos swing no hay ORB', () => {
    expect(lineasDePrecio(datos({ es_swing: true }), { nivelesHtf: true, perfil: false }).map((x) => x.titulo)).toEqual(['Máx. ayer $105.00']);
  });

  it('un nivel 🧱 que coincide con otro solo pone la etiqueta y se oculta si se desmarca', () => {
    const d = datos({ niveles_htf: [{ tipo: 'Resistencia', nivel: 105, marcos: ['1D'] }, { tipo: 'Soporte', nivel: 95, marcos: ['1W', '1M'] }] });
    const htf = lineasDePrecio(d, { nivelesHtf: true, perfil: false }).filter((x) => x.titulo.startsWith('🧱'));
    expect(htf.map((x) => [x.titulo, x.lineaVisible])).toEqual([
      ['🧱 Resistencia 1D $105.00', false],
      ['🧱 Soporte 1W·1M $95.00', true],
    ]);
    expect(lineasDePrecio(d, { nivelesHtf: false, perfil: false }).some((x) => x.titulo.startsWith('🧱'))).toBe(false);
  });

  it('dibuja entrada, SL y TP de posiciones reales y ficticias', () => {
    const d = datos({
      orb_high: null,
      niveles_clave: [],
      posiciones: [
        { direccion: 'LONG', ficticia: false, entrada: 100, sl: 98, tp: 104 },
        { direccion: 'SHORT', ficticia: true, entrada: 100, sl: null, tp: null },
      ],
    });
    expect(lineasDePrecio(d, { nivelesHtf: true, perfil: false }).map((x) => x.titulo)).toEqual([
      '📌 Entrada LONG $100.00',
      '🛑 SL Pos. $98.00',
      '🎯 TP Pos. $104.00',
      '🧪 Entrada SHORT (Ficticia) $100.00',
    ]);
  });

  it('colorea volumen y squeeze', () => {
    expect(barrasVolumen([{ time: 1, open: 1, high: 2, low: 0, close: 2, volume: 5 }])[0].color).toBe('#26a69a');
    expect(barrasSqueeze([{ time: 1, value: 1 }, { time: 2, value: 2 }, { time: 3, value: 1 }, { time: 4, value: -1 }, { time: 5, value: -0.5 }]).map((b) => b.color)).toEqual([
      '#00e676', '#00e676', '#2e7d32', '#ff1744', '#8e2438',
    ]);
    expect(puntosSqueeze([{ time: 1, on: true }])[0]).toEqual({ time: 1, value: 0, color: '#ff1744' });
  });

  it('el ATR lleva un decimal más que el precio y la vela en curso sigue su línea', () => {
    expect(textoAtr(0.0912, 26.97, 'SMCI')).toBe('$0.091 (0.34%)');
    const d = datos({ series: { atr: [{ time: 1, value: 0.1 }, { time: 2, value: 0.2 }] } });
    const vivo = { time: 3, open: 1, high: 1, low: 1, close: 1, abajo: { volumen: 0, volumen_estimado: 0, squeeze: null, squeeze_on: null, votos: null, conf: null, atr: 0.3 } };
    expect(capasExtra('atr', d, vivo, null).map((c) => c.puntos)).toEqual([[{ time: 2, value: 0.2 }, { time: 3, value: 0.3 }], []]);
  });

  it('lo recorrido hoy frente al ATR diario cuenta la vela en curso, pero no la de otra sesión', () => {
    const r = { dia: '2026-12-29', es_hoy: true, desde: 1000, hasta: 2000, maximo: 27, minimo: 26.5, atr_diario: 1 };
    expect(textoRecorrido(r, 'SMCI', '5m', null)?.texto).toBe('Recorrido de hoy: $0.50, el 50% de lo que suele moverse en un día ($1.00)');
    expect(textoRecorrido(r, 'SMCI', '5m', { time: 1500, high: 27.4, low: 26.9 })?.pct).toBe(90);
    expect(textoRecorrido(r, 'SMCI', '5m', { time: 1000 + 86400, high: 30, low: 20 })?.texto).toContain('Recorrido del 29/12: $0.50, el 50%');
    expect(textoRecorrido(null, 'SMCI', '5m', null)).toBeNull();
  });

  it('RVOL y fuerza frente al SPY: colores, textos y la vela en curso', () => {
    expect([0.44, 1, 1.5].map(colorRvol)).toEqual(['#64748b', '#3b82f6', '#f59e0b']);
    expect([textoRvol(0.444), textoFuerza(0.35), textoFuerza(-1.2)]).toEqual(['0.44x', '+0.35%', '-1.20%']);
    expect(['SMCI', 'spy', 'BTC-USD'].map(sinCompararConSpy)).toEqual([false, true, true]);
    const vivo = { time: 3, open: 1, high: 1, low: 1, close: 1, abajo: { volumen: 0, volumen_estimado: 0, squeeze: null, squeeze_on: null, votos: null, conf: null, rvol: 2, fuerza: -0.5 } };
    expect(capasExtra('rvol', datos(), vivo, null)[0].puntos).toEqual([{ time: 3, value: 2, color: '#f59e0b' }]);
    expect(capasExtra('fuerza', datos(), vivo, null)[0].puntos).toEqual([{ time: 3, value: -0.5, color: '#ef5350' }]);
  });

  it('cuenta atrás del cierre de la vela', () => {
    expect(cuentaAtras(65_000, 0)).toBe('01:05');
    expect(cuentaAtras(3_725_000, 0)).toBe('1:02:05');
    expect(cuentaAtras(1000, 5000)).toBeNull();
    expect(cuentaAtras(null, 0)).toBeNull();
  });

  it('en 1D y 1W quita la vela publicada a medias, con lo suyo, para poner la que aún no cierra', () => {
    const vela = (time: number) => ({ time, open: 1, high: 2, low: 0, close: 1, volume: 5 });
    const d = sinVelasDesde(
      datos({ velas: [vela(1), vela(2)], series: { ema9: [{ time: 1, value: 1 }, { time: 2, value: 2 }] }, squeeze_on: [{ time: 2, on: true }] }),
      2,
    );
    expect([d.velas.length, d.series.ema9?.length, d.squeeze_on.length]).toEqual([1, 1, 0]);
  });
});
