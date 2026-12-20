import { describe, expect, it } from 'vitest';
import {
  estiloContexto,
  estiloEspacio,
  estiloProbExito,
  estiloVeredicto,
  filtrarFilas,
  formatearCelda,
  ordenarFilas,
} from './formato';

describe('estilos copiados de Streamlit', () => {
  it('colorea el veredicto como la pestaña 1', () => {
    expect(estiloVeredicto('COMPRA')).toMatchObject({ backgroundColor: '#00c853', color: '#000000' });
    expect(estiloVeredicto('VENTA DESACELERANDO')).toMatchObject({ backgroundColor: '#ef6c00' });
    expect(estiloVeredicto('ESPERAR / NEUTRAL (LATERAL)')).toMatchObject({ backgroundColor: '#3b4060' });
    expect(estiloVeredicto('ESPERAR (EXTENDIDO)')).toMatchObject({ backgroundColor: '#f39c12' });
    expect(estiloVeredicto('ESPERAR')).toMatchObject({ backgroundColor: '#2f3542' });
  });

  it('marca el espacio corto en ámbar según los umbrales', () => {
    expect(estiloEspacio('Libre')).toMatchObject({ color: '#00c853' });
    expect(estiloEspacio('Cerca: 0.8 ATR (VWAP)')).toMatchObject({ color: '#f39c12' });
    expect(estiloEspacio('1.2 ATR (máx. ayer)', 50, 1.5)).toMatchObject({ color: '#f39c12' });
    expect(estiloEspacio('2.4 ATR (máx. ayer)', 50, 1.5)).toEqual({});
    expect(estiloEspacio('Choca al 30% del TP', 50, 1.5)).toMatchObject({ color: '#f39c12' });
  });

  it('colorea la probabilidad por EV y por porcentaje', () => {
    expect(estiloProbExito('⚪ Sin calibrar')).toEqual({ color: '#90a4ae' });
    expect(estiloProbExito('62% · EV 0.86R')).toMatchObject({ color: '#00e676' });
    expect(estiloProbExito('40% · EV -0.20R')).toMatchObject({ color: '#ffa726' });
    expect(estiloProbExito('85%')).toMatchObject({ color: '#00e676' });
    expect(estiloProbExito('10%')).toMatchObject({ color: '#ff5252' });
  });

  it('colorea el contexto macro', () => {
    expect(estiloContexto(1.2)).toMatchObject({ color: '#2e7d32' });
    expect(estiloContexto(0.8)).toMatchObject({ color: '#c62828' });
    expect(estiloContexto(1)).toEqual({});
    expect(estiloContexto(null)).toEqual({});
  });
});

describe('formatos numéricos', () => {
  it('aplica los formatos de st.column_config', () => {
    expect(formatearCelda(0.7418, '$%.2f')).toBe('$0.74');
    expect(formatearCelda(4.94, '%+.2f ATR')).toBe('+4.94 ATR');
    expect(formatearCelda(1234567.4, '%d')).toBe('1234567');
    expect(formatearCelda(45.4, '%.0f%%')).toBe('45%');
    expect(formatearCelda(-1.5, '%+.2f ATR')).toBe('-1.50 ATR');
    expect(formatearCelda(7.2234, '%.2f')).toBe('7.22');
    expect(formatearCelda('3/3 LONG', null)).toBe('3/3 LONG');
    expect(formatearCelda(null, '%.2f')).toBe('');
  });
});

describe('orden y filtros', () => {
  const filas = [
    { Ticker: 'NVDA', Veredicto: 'COMPRA', RVOL: 2.1 },
    { Ticker: 'AAPL', Veredicto: 'VENTA', RVOL: null },
    { Ticker: 'MSFT', Veredicto: 'ESPERAR', RVOL: 0.9 },
  ];

  it('ordena números y deja los vacíos al final', () => {
    expect(ordenarFilas(filas, 'RVOL', 'desc').map((f) => f.Ticker)).toEqual(['NVDA', 'MSFT', 'AAPL']);
    expect(ordenarFilas(filas, 'RVOL', 'asc').map((f) => f.Ticker)).toEqual(['MSFT', 'NVDA', 'AAPL']);
  });

  it('filtra por activo y veredicto', () => {
    expect(filtrarFilas(filas, 'ms', 'Todos').map((f) => f.Ticker)).toEqual(['MSFT']);
    expect(filtrarFilas(filas, '', 'Compras').map((f) => f.Ticker)).toEqual(['NVDA']);
    expect(filtrarFilas(filas, '', 'Esperar').map((f) => f.Ticker)).toEqual(['MSFT']);
  });
});
