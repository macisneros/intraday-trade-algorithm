import { cleanup, render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MantineProvider } from '@mantine/core';
import { afterEach, expect, it, vi } from 'vitest';
import { tema } from '../tema';
import { RegistrarCompras } from './RegistrarCompras';

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

it.each([
  ['0.5', 0.5],
  ['0,7', 0.7],
  ['.25', 0.25],
  ['0.0503', 0.0503],
  ['10.05', 10.05],
])('deja escribir %s acciones y las registra', async (texto, acciones) => {
  const envio = vi.fn<typeof fetch>(async () => new Response(JSON.stringify({ mensaje: 'ok' }), { status: 200 }));
  vi.stubGlobal('fetch', envio);
  const u = userEvent.setup();
  const compra = { ticker: 'SNDK', venta: false, acciones: 14.2, precio: 87.46, sl: null, tp: null, tenia: 0, suma: true };
  render(
    <MantineProvider theme={tema}>
      <RegistrarCompras id="1" compras={[compra] as never} libre={null} suyo={null} conGestion={false} alDia onHecho={() => {}} />
    </MantineProvider>,
  );
  await u.click(screen.getByRole('button', { name: '📝 Registrar compras' }));
  await u.click(await screen.findByLabelText('Ya compré SNDK'));
  const campo = screen.getByLabelText('Acciones de SNDK');
  await u.clear(campo);
  const boton = screen.getByRole('button', { name: 'Registrar 1 compra' });
  expect(boton).toBeDisabled();
  await u.type(campo, '0');
  expect(boton).toBeDisabled();
  await u.clear(campo);
  await u.type(campo, texto);
  await u.click(boton);
  expect(JSON.parse(String(envio.mock.calls[0][1]?.body)).compras[0]).toMatchObject({ acciones, precio: 87.46 });
});
