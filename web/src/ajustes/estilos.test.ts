import { describe, expect, it } from 'vitest';
import { MARCOS_ESTILO, detectarEstilo, estiloParaMarco, resumenEstilo, type Estilo } from './estilos';

const ESTILOS: Estilo[] = ['Prudente', 'Equilibrado', 'Agresivo'];

describe('estilos por marco', () => {
  it('anti-chasing solo donde corresponde', () => {
    const anti = (e: Estilo, m: string) => estiloParaMarco(e, m).filtro_anti_chasing;
    for (const e of ESTILOS) expect(anti(e, '5m')).toBe(true);
    for (const m of ['15m', '1h', '4h', '1D']) {
      expect(anti('Prudente', m)).toBe(true);
      expect(anti('Equilibrado', m)).toBe(true);
      expect(anti('Agresivo', m)).toBe(false);
    }
    expect(anti('Prudente', '1W')).toBe(true);
    expect(anti('Equilibrado', '1W')).toBe(false);
    expect(anti('Agresivo', '1W')).toBe(false);
  });

  it('confirmación de 2 velas solo en 5m y 15m (Prudente); sin alineación en 1W', () => {
    for (const m of MARCOS_ESTILO) {
      const conf = estiloParaMarco('Prudente', m).confirmacion_entrada_activa;
      expect(conf).toBe(m === '5m' || m === '15m');
      for (const e of ESTILOS) expect(estiloParaMarco(e, m).confirmacion_entrada_activa && e !== 'Prudente').toBe(false);
    }
    for (const e of ESTILOS) expect(estiloParaMarco(e, '1W').exigir_alineacion_mtf).toBe(false);
  });

  it('cada estilo se reconoce en su marco y los tres son distintos', () => {
    for (const m of MARCOS_ESTILO) {
      for (const e of ESTILOS) expect(detectarEstilo(estiloParaMarco(e, m), m)).toEqual({ estilo: e, anterior: false });
    }
  });

  it('reconoce la versión anterior y lo tocado a mano', () => {
    // Agresivo anterior: umbral 6, anti-chasing sí, sin lateral → en 15m ya no coincide con el nuevo.
    const anteriorAgresivo = { ...estiloParaMarco('Agresivo', '15m'), filtro_anti_chasing: true };
    expect(detectarEstilo(anteriorAgresivo, '15m')).toEqual({ estilo: 'Agresivo', anterior: true });
    const aMano = { ...estiloParaMarco('Equilibrado', '1h'), umbral_veredicto: 9.1, usar_umbral_personalizado: true };
    expect(detectarEstilo(aMano, '1h').estilo).toBe('Personalizado');
  });

  it('resumen legible', () => {
    expect(resumenEstilo('Agresivo', '1W')).toContain('alineación con el marco mayor no aplica');
    expect(resumenEstilo('Prudente', '1h')).toContain('fuerza mínima 7,5');
  });
});
