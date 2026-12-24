import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MantineProvider } from '@mantine/core';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { QueHagoAhora } from './QueHagoAhora';
import { ordenarSenales } from './semaforo';

vi.mock('../api/useEventosWs', () => ({ useEventosWs: () => 'conectado' }));

const fila = (Ticker: string, Confluencia: number, extra = {}) => ({ Ticker, Veredicto: 'COMPRA', Confluencia, Prob_1R: '⏳ Muestra baja (6/20)', ...extra });
const FILAS = [
  fila('AAA', 7.1), fila('BBB', 9.9), fila('CCC', 8), fila('DDD', -9.5, { Veredicto: 'VENTA' }), fila('EEE', 7.5), fila('FFF', 7.3),
  fila('GGG', 7.2), fila('HHH', 7), fila('III', 9.99, { Veredicto: 'COMPRA DESACELERANDO' }), fila('JJJ', 1, { Veredicto: 'ESPERAR / NEUTRAL' }),
];
const posicion = (ticker: string, direccion: string) => ({
  id: ticker, ticker, direccion, ficticia: false, cantidad: 10, precio_entrada: 100, en_curso_texto: 'En curso', partes: 1, sl: 95, tp: 110,
  pnl_usd: 5, r_actual: 0.1, precio_actual: 100.5, salida: null, siguiente: null,
});

describe('¿Qué hago ahora?', () => {
  let radar: Record<string, unknown>;
  beforeEach(() => {
    window.localStorage.clear();
    radar = { disponible: true, marco: '5m', motivo: '', columnas: [], favoritos: [], filas: FILAS, basico_filas: FILAS, posiciones_basico: [], en_horario_regular: true };
    vi.stubGlobal('fetch', vi.fn(async (url: string) =>
      new Response(JSON.stringify(url.startsWith('/api/radar/') ? radar : {}), { status: 200, headers: { 'Content-Type': 'application/json' } })));
  });
  afterEach(() => vi.unstubAllGlobals());

  const montar = async () => {
    render(<MantineProvider forceColorScheme="dark"><QueHagoAhora /></MantineProvider>);
    await waitFor(() => expect(screen.getByText('BBB')).toBeInTheDocument());
  };
  const orden = () => screen.getAllByText(/^([A-J])\1\1$/).map((e) => e.textContent);

  it('enseña las 6 señales más fuertes y despliega el resto sin perder ninguna', async () => {
    const user = userEvent.setup();
    await montar();
    expect(orden()).toEqual(['BBB', 'DDD', 'CCC', 'EEE', 'FFF', 'GGG']);
    await user.click(screen.getByRole('button', { name: 'Ver las otras 3 señales' }));
    expect(orden()).toEqual(['BBB', 'DDD', 'CCC', 'EEE', 'FFF', 'GGG', 'AAA', 'HHH', 'III']);
    await user.click(screen.getByRole('button', { name: 'Ver menos' }));
    expect(orden()).toHaveLength(6);
  });

  it('las operaciones abiertas van arriba y nunca se pliegan', async () => {
    // HHH: con señal a favor (la más débil) · III: señal en contra · JJJ: sin señal.
    radar.posiciones_basico = [posicion('HHH', 'COMPRA'), posicion('III', 'VENTA'), posicion('JJJ', 'COMPRA')];
    await montar();
    // La que va en contra, primero: tu operación y, en su misma fila, la señal contraria.
    expect(orden()).toEqual(['III', 'III', 'JJJ', 'HHH', 'BBB', 'DDD', 'CCC', 'EEE', 'FFF', 'GGG']);
    expect(screen.getByRole('button', { name: 'Ver la otra señal' })).toBeInTheDocument();
  });

  it('con el Radar sin activos lo dice y las operaciones abiertas siguen a la vista', async () => {
    Object.assign(radar, { disponible: false, radar_vacio: true, motivo: 'Tu Radar no tiene activos', filas: [], basico_filas: [], posiciones_basico: [posicion('BBB', 'COMPRA')] });
    await montar();
    expect(screen.getByText('Tu Radar no tiene activos')).toBeInTheDocument();
    expect(orden()).toEqual(['BBB']);
  });

  it('con 6 señales o menos no hay nada que desplegar', async () => {
    radar.basico_filas = FILAS.slice(0, 6);
    await montar();
    expect(orden()).toHaveLength(6);
    expect(screen.queryByRole('button', { name: /^Ver (las|la) otra/ })).toBeNull();
  });

  it('ordena por color, después por fuerza y deja las que frenan al final, también sin confluencia', () => {
    const t = (id: string, luz: 'verde' | 'amarillo' | 'rojo', Confluencia: unknown, desacelerando = false) => ({ id, luz, desacelerando, fila: { Confluencia } as never });
    const lista = [t('sin dato', 'amarillo', null), t('roja', 'rojo', 9), t('frena', 'verde', 10, true), t('media', 'amarillo', 7), t('venta fuerte', 'amarillo', -9), t('verde', 'verde', 6)];
    expect(ordenarSenales(lista).map((x) => x.id)).toEqual(['verde', 'venta fuerte', 'media', 'sin dato', 'roja', 'frena']);
    expect(lista[0].id).toBe('sin dato');
  });
});
