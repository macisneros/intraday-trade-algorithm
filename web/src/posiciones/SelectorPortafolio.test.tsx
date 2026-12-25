import { MantineProvider } from '@mantine/core';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { expect, it } from 'vitest';
import { SelectorPortafolio } from './SelectorPortafolio';

const p = (id: string, libre: number) => ({ id, etiqueta: id, objetivo: 'sharpe', marco: '1D', libre, activos: [{ ticker: 'LLY', venta: false }] });
const pintar = (libres: number[], cantidad: number, precio = 1349.47) =>
  render(
    <MantineProvider forceColorScheme="dark">
      <SelectorPortafolio portafolios={libres.map((n, i) => p(`p${i}`, n))} ticker="LLY" direccion="LONG" valor="" marco="1D" precio={precio} cantidad={cantidad} onChange={() => {}} />
    </MantineProvider>,
  );

it.each([
  [[22797, 100], 500, 'Esta posición cuesta $674,735.00 y es más de lo que les queda por invertir a tus portafolios. Baja la cantidad a 16 acciones o menos'],
  [[22797, 2000], 5, 'es más de lo que les queda por invertir a los apagados. Baja la cantidad a 1 acción o menos'],
  [[0], 5, 'le queda por invertir a tu portafolio. Sube antes el capital del portafolio.'],
  [[22797], 5, null],
])('al abrir la lista dice por qué no cabe y qué ajustar (%j, %i)', async (libres, cantidad, texto) => {
  pintar(libres, cantidad);
  expect(screen.queryByText(/⚠️/)).toBeNull();
  await userEvent.setup().click(screen.getByRole('textbox', { name: /Portafolio guardado/ }));
  if (texto) expect(screen.getByText(/⚠️/)).toHaveTextContent(texto);
  else expect(screen.queryByText(/⚠️/)).toBeNull();
});
