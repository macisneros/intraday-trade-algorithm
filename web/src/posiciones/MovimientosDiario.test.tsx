import { MantineProvider } from '@mantine/core';
import { render, screen } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import { MovimientosDiario } from './MovimientosDiario';

afterEach(() => vi.unstubAllGlobals());

it('en su vista, las tarjetas y la curva son solo de depósitos, retiros y correcciones', async () => {
  const movimientos = [
    { id: 'c', ts: '2026-12-26T15:12:00-05:00', tipo: 'ajuste', monto: 361.95, baja: true, nota: '', despues: 22438.94 },
    { id: 'r', ts: '2026-12-20T10:00:00-05:00', tipo: 'retiro', monto: 200, nota: '', despues: 22600 },
    { id: 'd', ts: '2026-12-19T10:00:00-05:00', tipo: 'deposito', monto: 1000, nota: 'nómina', despues: 22800 },
    // 🔄 Un reinicio solo aplica sus cambios: ni fila, ni tarjetas, ni punto.
    { id: 'x', ts: '2026-12-27T21:52:57-05:00', tipo: 'reinicio', monto: 817.78, baja: true, capital: 22094.58, nota: '', despues: 22205.45 },
  ];
  vi.stubGlobal(
    'fetch',
    vi.fn(async () => new Response(JSON.stringify({ movimientos, capital: 22438.94 }), { status: 200, headers: { 'Content-Type': 'application/json' } })),
  );
  render(
    <MantineProvider forceColorScheme="dark">
      <MovimientosDiario enVista />
    </MantineProvider>,
  );
  expect((await screen.findAllByText('+$1,000.00')).length).toBeGreaterThan(0);
  for (const t of ['−$200.00', '−$361.95', '+$438.05']) expect(screen.getAllByText(t).length).toBeGreaterThan(0);
  expect(screen.getByRole('img', { name: 'Depósitos, retiros y correcciones acumulados' })).toBeInTheDocument();
  // Inicio y un punto por movimiento, en orden de fecha.
  expect(screen.getAllByTestId('punto-curva')).toHaveLength(4);
  expect(screen.getAllByTestId('punto-movimiento')).toHaveLength(3);
  expect(screen.queryByText(/Reinicio/)).toBeNull();
});
