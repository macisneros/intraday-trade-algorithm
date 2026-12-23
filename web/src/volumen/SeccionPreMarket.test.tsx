import { render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MantineProvider } from '@mantine/core';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { SeccionPreMarket } from './SeccionPreMarket';

const col = (id: string, etiqueta: string) => ({ id, etiqueta, ayuda: `Ayuda de ${etiqueta}`, formato: null });
const DATOS = {
  ok: true, motivo: '', hora_ny: '09:10', horario_extendido: true, tickers_radar: [], sin_velas_extra: [],
  columnas: [col('Ticker', 'Ticker'), col('Gap_%', 'Gap %'), col('Vol_Pre', 'Vol. Pre'), col('Lectura_Pre', 'Lectura')],
  filas: [
    { Ticker: 'AAPL', 'Gap_%': 0.4, Vol_Pre: 1000, Lectura_Pre: '⚪ Ruido' },
    { Ticker: 'NVDA', 'Gap_%': 3.1, Vol_Pre: 90000, Lectura_Pre: '🔥 Sigue subiendo ↑' },
  ],
};

describe('SeccionPreMarket', () => {
  beforeEach(() => {
    window.localStorage.clear();
    vi.stubGlobal('fetch', vi.fn(async () => new Response(JSON.stringify(DATOS), { status: 200, headers: { 'Content-Type': 'application/json' } })));
  });
  afterEach(() => vi.unstubAllGlobals());

  it('recuerda el gap mínimo y su menú no repite los filtros de arriba', async () => {
    const user = userEvent.setup();
    window.localStorage.setItem('warren.premarket.abierto', '"premarket"');
    window.localStorage.setItem('warren.premarket.gap_min', '1.5');
    render(
      <MantineProvider forceColorScheme="dark">
        <SeccionPreMarket />
      </MantineProvider>,
    );
    expect(screen.getByLabelText('|Gap %| mínimo')).toHaveValue('1.5');
    await user.click(screen.getByRole('button', { name: /Escanear Pre-Market/ }));
    const tabla = await screen.findByRole('table', { name: 'Escáner Pre-Market' });
    expect(within(tabla).getByText('NVDA')).toBeInTheDocument();
    expect(within(tabla).queryByText('AAPL')).not.toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: 'Filtros y ordenamiento (premarket_scan)' }));
    const opciones = async (nombre: string) => {
      await user.click(screen.getByRole('textbox', { name: nombre }));
      const textos = (await screen.findAllByRole('option')).map((o) => o.textContent);
      await user.keyboard('{Escape}');
      return textos;
    };
    expect(await opciones('Columna de filtro (premarket_scan)')).toEqual(['Ticker', 'Sector', 'Lectura']);
    expect(await opciones('Columna de orden (premarket_scan)')).toEqual(['Ticker', 'Sector', 'Gap %', 'Vol. Pre', 'Lectura']);
  });
});
