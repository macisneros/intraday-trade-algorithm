import { describe, expect, it } from 'vitest';
import { renderHook } from '@testing-library/react';
import { fijarAvisosTitulo, flechaVeredicto, umbralDoble, tituloDeActivo, TITULO_APP, useTituloPestana } from './tituloPestana';

describe('título de la pestaña', () => {
  it('lleva el activo, su precio y la flecha de su veredicto', () => {
    expect(flechaVeredicto('COMPRA')).toBe('▲');
    expect(flechaVeredicto('COMPRA DESACELERANDO')).toBe('△');
    expect(flechaVeredicto('VENTA DESACELERANDO')).toBe('▽');
    expect(flechaVeredicto('VENTA')).toBe('▼');
    expect(flechaVeredicto('ESPERAR / NEUTRAL')).toBe('–');
    expect(flechaVeredicto(undefined)).toBe('–');
    // Doble a medio camino entre el umbral de ese marco y 10: con 7, desde 8.5; con 8, desde 9.
    expect([umbralDoble(7), umbralDoble(6), umbralDoble(8)]).toEqual([8.5, 8, 9]);
    expect(flechaVeredicto('COMPRA', 8.5, 7)).toBe('▲▲');
    expect(flechaVeredicto('COMPRA', 8.4, 7)).toBe('▲');
    expect(flechaVeredicto('COMPRA', 8.5, 8)).toBe('▲');
    expect(flechaVeredicto('VENTA', '-9.1', 8)).toBe('▼▼');
    expect(flechaVeredicto('COMPRA DESACELERANDO', 9.5, 7)).toBe('△');
    expect(tituloDeActivo('AAPL', '1h', 201.5, 'VENTA')).toMatch(/^AAPL 1h \S*201\.50 ▼$/);
    expect(tituloDeActivo('NAS100', '5m', null, 'COMPRA')).toBe('NAS100 5m ▲');
  });

  it('se pone con el activo y vuelve al de la app sin él o al cerrar el gráfico', () => {
    const { rerender, unmount } = renderHook(({ t }) => useTituloPestana(t), { initialProps: { t: 'NAS100 1 ▲' as string | null } });
    expect(document.title).toBe('NAS100 1 ▲');
    rerender({ t: null });
    expect(document.title).toBe(TITULO_APP);
    rerender({ t: 'NAS100 2 ▼' });
    fijarAvisosTitulo(3);
    expect(document.title).toBe('(3) NAS100 2 ▼');
    fijarAvisosTitulo(0);
    unmount();
    expect(document.title).toBe(TITULO_APP);
  });
});
