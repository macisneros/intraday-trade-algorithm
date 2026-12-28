import { describe, expect, it } from 'vitest';
import {
  cabenPar, campoPrecio, clasePar, cuantasTexto, monedas, ocupaUsd, parado, pasoPrecio, simboloYahoo, textoPrecio, cuandoPara,
} from './pares';

describe('simboloYahoo', () => {
  it.each([
    ['btcusd', 'BTC-USD'],
    ['BTC/USD', 'BTC-USD'],
    ['BTC-USD', 'BTC-USD'],
    ['dogeusd', 'DOGE-USD'],
    ['ETHBTC', 'ETH-BTC'],
    ['eurusd', 'EURUSD=X'],
    ['USD/JPY', 'USDJPY=X'],
    ['EURUSD=X', 'EURUSD=X'],
    // El oro no está en Yahoo como par: XAU-USD es otra moneda.
    ['XAUUSD', 'XAUUSD'],
    ['UNIUSD', 'UNIUSD'],
    ['USDUSD', 'USDUSD'],
    [' brk-b ', 'BRK-B'],
    ['GOOGL', 'GOOGL'],
    ['LINK', 'LINK'],
    ['nas100', 'NAS100'],
    ['us100', 'NAS100'],
    ['NAS100USD', 'NAS100'],
    ['NQ=F', 'NAS100'],
    ['spx500', 'US500'],
    ['US30/USD', 'US30'],
    ['rty=f', 'US2000'],
    ['DOW', 'DOW'],
  ])('%s → %s', (escrito, yahoo) => expect(simboloYahoo(escrito)).toBe(yahoo));
});

describe('cómo se opera cada activo', () => {
  it('distingue criptos y divisas de lo que cotiza en la bolsa', () => {
    expect(['BTC-USD', 'EURUSD=X', 'AAPL', 'BRK-B', ''].map(clasePar)).toEqual(['cripto', 'divisa', '', '', '']);
    expect(monedas('EURGBP=X')).toEqual(['EUR', 'GBP']);
  });

  it('cada precio con sus decimales; los de la bolsa, como siempre', () => {
    expect(textoPrecio(1234.5, 'AAPL')).toBe('$1,234.50');
    expect(textoPrecio(1.07251, 'EURUSD=X')).toBe('1.07251');
    expect(textoPrecio(157.123, 'USDJPY=X')).toBe('157.123');
    expect(textoPrecio(97123.4, 'BTC-USD')).toBe('$97,123.40');
    expect(pasoPrecio(345, 'AAPL')).toBe(0.01);
    expect(campoPrecio('AAPL', 345)).toEqual({});
  });

  it('las cantidades: acciones, lotes o la propia moneda', () => {
    expect(cuantasTexto(1, 'AAPL')).toBe('1 acción');
    expect(cuantasTexto(10_000, 'EURUSD=X')).toBe('0.10 lotes');
    expect(cuantasTexto(0.0571, 'BTC-USD')).toBe('0.0571 BTC');
    expect(cabenPar(15_900, 'EURUSD=X')).toBe(15_000);
  });

  it('una divisa retiene el margen, en dólares; el resto, su valor', () => {
    expect(ocupaUsd('EURUSD=X', 1.2, 100_000, 30)).toBeCloseTo(4000);
    expect(ocupaUsd('USDJPY=X', 150, 100_000, 100)).toBeCloseTo(1000);
    expect(ocupaUsd('EURGBP=X', 0.8, 100_000, 100, 1.25)).toBeCloseTo(1000);
    expect(ocupaUsd('BTC-USD', 100_000, 0.5, 30)).toBe(50_000);
    expect(ocupaUsd('AAPL', 100, 5, 30)).toBe(500);
  });

  it('los índices van en puntos, en centésimas y con el nombre de los brókers', () => {
    expect(['NAS100', 'us30', 'QQQ'].map(clasePar)).toEqual(['indice', 'indice', '']);
    expect(textoPrecio(28267.25, 'NAS100')).toBe('28,267.25');
    expect(cabenPar(0.879, 'NAS100')).toBe(0.87);
    expect(cuantasTexto(0.35, 'NAS100')).toBe('0.35 NAS100');
    expect(ocupaUsd('US500', 7000, 0.5, 30)).toBe(3500);
  });

  it('los índices paran de 17:00 a 18:00, el fin de semana y los festivos', () => {
    const bolsa = { festivos: ['2026-12-25'], cierres: { '2026-12-24': '13:00' } };
    const abiertos = [['2026-12-22', '03:00'], ['2026-12-22', '18:00'], ['2026-12-20', '18:00'], ['2026-12-24', '12:59'], ['2026-12-23', '19:00']];
    const parados = [['2026-12-22', '17:30'], ['2026-12-18', '17:00'], ['2026-12-19', '12:00'], ['2026-12-20', '17:30'], ['2026-12-24', '13:00'], ['2026-12-24', '19:00'], ['2026-12-25', '11:00']];
    expect(abiertos.map(([d, h]) => parado('NAS100', d, h, bolsa))).toEqual(abiertos.map(() => false));
    expect(parados.map(([d, h]) => parado('NAS100', d, h, bolsa))).toEqual(parados.map(() => true));
    expect(parado('BTC-USD', '2026-12-19', '12:00')).toBe(false);
  });

  it('las materias primas: nombres, unidades, centavos y el horario de cada una', () => {
    expect(['xau/usd', 'xauusd', 'Café', 'maíz', 'GC=F', 'brent', 'plata'].map(simboloYahoo)).toEqual(['XAUUSD', 'XAUUSD', 'CAFE', 'MAIZ', 'XAUUSD', 'UKOIL', 'XAGUSD']);
    expect(['gold', 'oro', 'wti', 'corn'].map(simboloYahoo)).toEqual(['GOLD', 'ORO', 'WTI', 'CORN']); // acciones y fondos
    expect(cuantasTexto(2.5, 'XAUUSD')).toBe('2.5 oz');
    expect([textoPrecio(3644.8, 'XAUUSD'), textoPrecio(445.75, 'MAIZ')]).toEqual(['$3,644.80', '445.75']);
    expect(ocupaUsd('MAIZ', 445, 1000)).toBeCloseTo(4450);
    const casos: [string, string, boolean][] = [
      ['MAIZ', '08:44', false], ['MAIZ', '08:50', true], ['MAIZ', '20:00', false], ['CAFE', '04:10', true], ['CAFE', '10:00', false], ['CAFE', '13:30', true], ['USOIL', '17:30', true],
    ];
    expect(casos.map(([t, h]) => parado(t, '2026-12-22', h))).toEqual(casos.map((c) => c[2]));
    expect(cuandoPara('MAIZ')).toBe('abre de 20:00 a 14:20, con una pausa de 08:45 a 09:30 (NY), de domingo a viernes, menos los festivos');
  });

  it('las divisas paran del viernes a las 17:00 al domingo a las 17:00', () => {
    expect([['2026-12-18', '16:59'], ['2026-12-18', '17:00'], ['2026-12-19', '12:00'], ['2026-12-20', '16:00'], ['2026-12-20', '17:00']].map(([d, h]) => parado('EURUSD=X', d, h))).toEqual([
      false, true, true, true, false,
    ]);
  });
});
