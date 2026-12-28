import { describe, expect, it } from 'vitest';
import { camposDeMetodo, diferencias, leerCompartidos, leerStop, separarTickers } from './campos';

describe('ajustes', () => {
  const config = {
    marco: '4h',
    capital: 1000,
    riesgo_pct: 0.5,
    tickers: ['AAPL'],
    mult_atr_sl: 1.5,
    ratio_rr: 2,
    config_por_marco: { '1h': { mult_atr_sl: 2.5 } },
  };

  it('lee los compartidos con valores por defecto', () => {
    const c = leerCompartidos(config);
    expect(c.capital).toBe(1000);
    expect(c.periodo).toBe('10d');
    expect(c.tickers).toEqual(['AAPL']);
  });

  it('lee el stop propio del marco y completa con el primer nivel', () => {
    expect(leerStop(config, '1h').mult_atr_sl).toBe(2.5);
    expect(leerStop(config, '1h').ratio_rr).toBe(2);
    expect(leerStop(config, '5m').mult_atr_sl).toBe(1.5);
  });

  it('solo envía lo que cambió', () => {
    expect(diferencias({ a: 1, b: [1], c: 'x' }, { a: 1, b: [1, 2], c: 'x' })).toEqual({ b: [1, 2] });
    expect(diferencias({ a: 0.1 + 0.2 }, { a: 0.3 })).toEqual({});
  });

  it('muestra los controles del método de stop como Streamlit', () => {
    expect(camposDeMetodo('ATR + Piso mínimo')).toMatchObject({ multAtr: true, piso: true, pctFijo: false });
    expect(camposDeMetodo('Porcentaje fijo del precio')).toMatchObject({ pctFijo: true, piso: false });
    expect(camposDeMetodo('Rango ORB')).toMatchObject({ multRango: true, lookback: false });
    expect(camposDeMetodo('Rango de velas / canal')).toMatchObject({ multRango: true, lookback: true });
  });

  it('separa los tickers escritos', () => {
    expect(separarTickers('coin, PLTR  smci,coin $$')).toEqual({ validos: ['COIN', 'PLTR', 'SMCI'], invalidos: ['$$'] });
    expect(separarTickers('btcusd, BTC/USD EUR/USD')).toEqual({ validos: ['BTC-USD', 'EURUSD=X'], invalidos: [] });
  });
});
