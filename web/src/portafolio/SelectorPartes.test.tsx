import { cleanup, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MantineProvider } from '@mantine/core';
import { afterEach, expect, it, vi } from 'vitest';
import type { OpcionesPartes } from './seguimiento';
import { SelectorPartes } from './SelectorPartes';

afterEach(cleanup);
const O: OpcionesPartes = { venta: false, hechas: 1, faltan: 8, mas: { compras: 4, cada: '2 acciones' }, total: { compras: 3, cada: '2 o 3 acciones' }, iguales: null };

const pintar = (o: OpcionesPartes | null) => {
  const cambiar = vi.fn();
  render(<MantineProvider><SelectorPartes ticker="KO" valor={3} ocupado={false} cambiar={cambiar} opciones={() => o} /></MantineProvider>);
  const u = userEvent.setup();
  const elegir = async (n: string) => {
    await u.click(screen.getByRole('textbox', { name: 'Partes de KO' }));
    await u.click(await screen.findByRole('option', { name: n }));
  };
  return { cambiar, u, elegir };
};

it('con algo ya comprado pregunta cómo contarlas, y sin elegir no cambia nada', async () => {
  const { cambiar, u, elegir } = pintar(O);
  await elegir('4 partes');
  expect(await screen.findByText(/Ya hiciste 1 compra de/)).toHaveTextContent('Ya hiciste 1 compra de KO y faltan 8 acciones. ¿Cómo lo repartimos?');
  expect(cambiar).not.toHaveBeenCalled();
  await u.keyboard('{Escape}');
  await waitFor(() => expect(screen.queryByText(/Ya hiciste/)).toBeNull());
  expect(cambiar).not.toHaveBeenCalled();
  expect(screen.getByRole('textbox', { name: 'Partes de KO' })).toHaveValue('3 partes');

  await elegir('4 partes');
  await u.click(await screen.findByRole('button', { name: '4 en total, quedan 3 · 2 o 3 acciones cada una' }));
  expect(cambiar).toHaveBeenLastCalledWith('KO', 4, true, false);
  await elegir('4 partes');
  await u.click(await screen.findByRole('button', { name: '4 compras más · 2 acciones cada una' }));
  expect(cambiar).toHaveBeenLastCalledWith('KO', 4, false, false);
  expect(cambiar).toHaveBeenCalledTimes(2);
});

it('al elegir las mismas que tenía también pregunta, para poder contarlas de la otra forma', async () => {
  const { cambiar, u, elegir } = pintar(O);
  await elegir('3 partes');
  await u.click(await screen.findByRole('button', { name: /^3 en total/ }));
  expect(cambiar).toHaveBeenCalledWith('KO', 3, true, false);
});

it('sin nada que elegir, las cambia directamente', async () => {
  const { cambiar, elegir } = pintar(null);
  // Las mismas que tenía no cambian nada.
  await elegir('3 partes');
  expect(cambiar).not.toHaveBeenCalled();
  await elegir('2 partes');
  expect(cambiar).toHaveBeenCalledWith('KO', 2, false);
  expect(screen.queryByText(/Ya hiciste/)).toBeNull();
});
