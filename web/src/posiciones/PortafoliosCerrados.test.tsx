import { MantineProvider } from '@mantine/core';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, expect, it, vi } from 'vitest';
import { PortafoliosCerrados } from './PortafoliosCerrados';

afterEach(() => vi.unstubAllGlobals());
const F = { id: 'p1', nombre: '💾 Uno', desde: '2026-11-03', hasta: '2026-12-22', dias: 49, capital: 10000, ganancia: 640, operaciones: 7, ganadoras: 5, perdedoras: 2 };
const ui = (elegido: string, onElegir: (id: string) => void, filas = [F]) => (
  <MantineProvider>
    <PortafoliosCerrados filas={filas} elegido={elegido} onElegir={onElegir} />
  </MantineProvider>
);

it('enseña cada portafolio cerrado y al pulsarlo lo elige o lo quita', async () => {
  vi.stubGlobal('fetch', vi.fn(async () => new Response(JSON.stringify({ p1: { plan: null, real: { usd: 640, pct: 6.4, spy: 3.1 } } }), { status: 200, headers: { 'Content-Type': 'application/json' } })));
  const onElegir = vi.fn();
  const { rerender } = render(ui('', onElegir));
  expect(await screen.findByText('+$640.00 (+6.4 %)')).toBeInTheDocument();
  for (const t of ['03/11/26 → 22/12/26 (49 días)', '$10,000.00', '+3.1 %', '7 (5G / 2P)']) expect(screen.getByText(t)).toBeInTheDocument();
  const u = userEvent.setup();
  await u.click(screen.getByRole('button', { name: '💾 Uno' }));
  expect(onElegir.mock.calls).toEqual([['p1']]);
  rerender(ui('p1', onElegir));
  await u.click(screen.getByText('$10,000.00'));
  expect(onElegir).toHaveBeenLastCalledWith('');
});

it('si no se puede comparar con el SPY, el resto se ve igual; sin ninguno no sale nada', async () => {
  vi.stubGlobal('fetch', vi.fn(async () => new Response('{}', { status: 500 })));
  const { rerender } = render(ui('', () => {}, [{ ...F, ganancia: -5 }]));
  expect(await screen.findByText('-')).toBeInTheDocument();
  expect(screen.getByText('-$5.00')).toBeInTheDocument();
  rerender(ui('', () => {}, []));
  expect(screen.queryByText('🏁 Portafolios cerrados')).toBeNull();
});
