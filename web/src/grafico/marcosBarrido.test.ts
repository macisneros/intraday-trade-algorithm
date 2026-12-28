import { describe, expect, it } from 'vitest';
import type { BarridoResponse, PuntoBarrido, TramoBarrido } from '../api/tipos';
import { colaMarcos, direccion, posicionEnFranja, zonasDeAcuerdo } from './marcosBarrido';

const tramo = (veredicto: string, desde: number, hasta: number): TramoBarrido => ({ veredicto, desde, hasta, prob: null, conf_min: null, conf_max: null });
const barrido = (tramos: TramoBarrido[], disponible = true): BarridoResponse => ({
  disponible,
  motivo: '',
  ticker: 'BTC-USD',
  marco: '1h',
  time: null,
  horario: '',
  precio_actual: null,
  prob_fuera: null,
  paso: null,
  tramos,
  puntos: [],
});
const puntos = (precios: number[]): PuntoBarrido[] => precios.map((precio) => ({ precio, veredicto: 'COMPRA', confluencia: 7, falta_confirmar: false }));

describe('marcosBarrido', () => {
  it('los otros marcos van del más pequeño al más grande, sin el de la cabecera', () => {
    expect(colaMarcos('15m', ['1W', '5m', '1h', '15m'])).toEqual(['5m', '1h', '1W']);
    expect(colaMarcos('1h', [])).toEqual([]);
  });

  it('la dirección agrupa las variantes y deja fuera los ESPERAR', () => {
    expect(direccion('COMPRA')).toBe('COMPRA');
    expect(direccion('VENTA DESACELERANDO')).toBe('VENTA');
    expect(direccion('ESPERAR / NEUTRAL')).toBeNull();
  });

  it('la zona de acuerdo es donde todos los marcos dan la misma dirección', () => {
    const h1 = barrido([tramo('ESPERAR / NEUTRAL', 100, 104), tramo('COMPRA', 104.5, 110)]);
    const h4 = barrido([tramo('ESPERAR / NEUTRAL', 95, 106), tramo('COMPRA', 106.5, 120)]);
    expect(zonasDeAcuerdo([h1, h4])).toEqual([{ direccion: 'COMPRA', desde: 106.5, hasta: 110 }]);
  });

  it('sin acuerdo, con un solo marco o con uno no disponible no hay zona', () => {
    const compra = barrido([tramo('COMPRA', 100, 110)]);
    const venta = barrido([tramo('VENTA', 100, 110)]);
    expect(zonasDeAcuerdo([compra, venta])).toEqual([]);
    expect(zonasDeAcuerdo([compra])).toEqual([]);
    expect(zonasDeAcuerdo([compra, barrido([], false)])).toEqual([]);
  });

  it('la marca del cursor cae en la barra más cercana y no sale fuera del rango', () => {
    const p = puntos([100, 101, 102, 103]);
    expect(posicionEnFranja(p, 100)).toBeCloseTo(0.125);
    expect(posicionEnFranja(p, 102.4)).toBeCloseTo(0.625);
    expect(posicionEnFranja(p, 99.6)).toBeCloseTo(0.125);
    expect(posicionEnFranja(p, 98)).toBeNull();
    expect(posicionEnFranja(p, null)).toBeNull();
  });
});
