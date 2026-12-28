import { cleanup, render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MantineProvider } from '@mantine/core';
import { afterEach, expect, it } from 'vitest';
import { columnasPortafolio } from './formato';
import { TablaConOrden } from './TablaConOrden';

afterEach(() => {
  cleanup();
  window.localStorage.clear();
});
const FILAS = [
  { Ticker: 'KO', 'Peso óptimo': 60, Volatilidad: 12, 'Monto $': 600 },
  { Ticker: 'MU', 'Peso óptimo': 30, Volatilidad: 77, 'Monto $': 300 },
  { Ticker: 'PG', 'Peso óptimo': 10, Volatilidad: 9, 'Monto $': 100 },
];
const pintar = (de?: string, filas = FILAS) =>
  render(
    <MantineProvider>
      <TablaConOrden tablaKey="portafolio_reparto" de={de} etiqueta="Reparto" columnas={columnasPortafolio(['Ticker', 'Peso óptimo', 'Monto $', 'Volatilidad'])} filas={filas} />
    </MantineProvider>,
  );
const orden = () => [...screen.getByRole('table').querySelectorAll('tbody tr')].map((tr) => tr.querySelector('td')?.textContent);

it('se ordena con el menú, no con la cabecera, y cada portafolio recuerda el suyo', async () => {
  const u = userEvent.setup();
  pintar('a');
  await u.click(screen.getByText('Volatilidad'));
  expect(orden()).toEqual(['KO', 'MU', 'PG']);
  await u.click(screen.getByRole('button', { name: 'Ordenamiento (portafolio_reparto)' }));
  // Solo ordena: esconder filas de un reparto confundiría.
  expect(screen.queryByText('Filtrar:')).toBeNull();
  await u.click(screen.getByRole('textbox', { name: 'Columna de orden (portafolio_reparto)' }));
  expect((await screen.findAllByRole('option')).map((o) => o.textContent)).toEqual(['Ticker', 'Peso', 'Volatilidad']);
  await u.click(screen.getByRole('option', { name: 'Volatilidad' }));
  await u.click(screen.getByRole('button', { name: 'Agregar orden (portafolio_reparto)' }));
  expect(orden()).toEqual(['MU', 'KO', 'PG']);
  cleanup();
  pintar('a');
  expect(orden()).toEqual(['MU', 'KO', 'PG']);
  cleanup();
  pintar('b');
  expect(orden()).toEqual(['KO', 'MU', 'PG']);
});

it('con una sola fila no hay menú', () => {
  pintar('a', FILAS.slice(0, 1));
  expect(screen.queryByRole('button', { name: /Ordenamiento/ })).toBeNull();
});
