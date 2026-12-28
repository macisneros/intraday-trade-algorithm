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

const pintar = async (compra: object, fraccionadas: boolean, libre: number | null = null) => {
  const envio = vi.fn<typeof fetch>(async () => new Response(JSON.stringify({ mensaje: 'ok' }), { status: 200 }));
  vi.stubGlobal('fetch', envio);
  const u = userEvent.setup();
  render(
    <MantineProvider theme={tema}>
      <RegistrarCompras
        id="1"
        compras={[{ ticker: 'SNDK', venta: false, precio: 87.41, sl: null, tp: null, tenia: 0, suma: true, ...compra }] as never}
        libre={libre}
        suyo={null}
        conGestion={false}
        fraccionadas={fraccionadas}
        alDia
        onHecho={() => {}}
      />
    </MantineProvider>,
  );
  await u.click(screen.getByRole('button', { name: '📝 Registrar compras' }));
  // Con un solo activo no hay casillas: ya va marcado.
  await screen.findByRole('table', { name: 'Compras del portafolio' });
  expect(screen.queryByLabelText('Ya compré SNDK')).toBeNull();
  const enviado = () => JSON.parse(String(envio.mock.calls[0][1]?.body)).compras[0];
  return { u, enviado, boton: screen.getByRole('button', { name: 'Registrar 1 compra' }) };
};

it.each([
  ['0.5', 0.5],
  ['0,7', 0.7],
  ['.25', 0.25],
  ['0.0503', 0.0503],
  ['10.05', 10.05],
])('deja escribir %s acciones y las registra', async (texto, acciones) => {
  const { u, enviado, boton } = await pintar({ acciones: 14.2, precio: 87.46 }, false);
  const campo = screen.getByLabelText('Acciones de SNDK');
  await u.clear(campo);
  expect(boton).toBeDisabled();
  await u.type(campo, '0');
  expect(boton).toBeDisabled();
  await u.clear(campo);
  await u.type(campo, texto);
  await u.click(boton);
  expect(enviado()).toMatchObject({ acciones, precio: 87.46 });
});

it('con acciones fraccionadas se escribe el dinero y el precio, y las acciones salen solas', async () => {
  const { u, enviado, boton } = await pintar({ acciones: 48.4496 }, true, 5000);
  expect(screen.queryByLabelText('Acciones de SNDK')).toBeNull();
  expect(screen.getAllByRole('columnheader').map((h) => h.textContent)).toEqual(['Activo', 'Dinero', 'Precio pagado', 'Comisión', 'Acciones']);
  const [dinero, precio] = [screen.getByLabelText('Dinero de SNDK'), screen.getByLabelText('Precio pagado de SNDK')];
  expect(dinero).toHaveValue('$4,234.98');
  // Lo que toca, sin cambiar nada.
  expect(screen.getByText('48.4496')).toBeInTheDocument();
  // Con otro precio, el dinero sigue igual y cambian las acciones.
  await u.clear(precio);
  expect(boton).toBeDisabled();
  await u.type(precio, '88');
  expect(dinero).toHaveValue('$4,234.98');
  expect(screen.getByText('48.1248')).toBeInTheDocument();
  // Más de lo que queda libre no se puede.
  await u.clear(dinero);
  expect(boton).toBeDisabled();
  await u.type(dinero, '6000');
  expect(dinero).toHaveValue('$6,000');
  expect(screen.getByText(/más de lo que te queda libre/)).toHaveTextContent('Son $1,000.00 más');
  await u.clear(dinero);
  await u.type(dinero, '4400');
  expect(screen.getByTestId('total-compras')).toHaveTextContent('$4,400.00');
  // 💸 La comisión empieza en 0 y se manda si la pones.
  const comision = screen.getByLabelText('Comisión de SNDK');
  expect(comision).toHaveValue('$0');
  await u.clear(comision);
  await u.type(comision, '1.25');
  await u.click(boton);
  expect(enviado()).toMatchObject({ ticker: 'SNDK', acciones: 50, precio: 88, comision: 1.25 });
});

it('si no se sabe cuánto toca, el dinero sale vacío', async () => {
  const { boton } = await pintar({ acciones: null }, true);
  expect(screen.getByLabelText('Dinero de SNDK')).toHaveValue('');
  expect(boton).toBeDisabled();
});

it('si se enciende la gestión de riesgo con el pop-up abierto, el Stop y el objetivo se ponen solos, sin pisar lo escrito', async () => {
  const u = userEvent.setup();
  const con = (gestion: boolean, mas = 0) => (
    <MantineProvider theme={tema}>
      <RegistrarCompras
        id="1"
        compras={['KO', 'PG'].map((ticker) => ({ ticker, venta: false, acciones: 2, precio: 50 + mas, sl: gestion ? 45 + mas : null, tp: gestion ? 60 + mas : null, tenia: 0, suma: false, parte: null })) as never}
        libre={null}
        suyo={null}
        conGestion={gestion}
        fraccionadas
        alDia
        onHecho={() => {}}
      />
    </MantineProvider>
  );
  const { rerender } = render(con(false));
  await u.click(screen.getByRole('button', { name: '📝 Registrar compras' }));
  await u.click(await screen.findByLabelText('Marcar todas'));
  expect(screen.queryByRole('button', { name: /Stop y objetivo/ })).toBeNull();
  rerender(con(true));
  await u.click(screen.getByRole('button', { name: '✏️ Cambiar Stop y objetivo' }));
  expect(screen.getByLabelText('Stop de KO')).toHaveValue('$45');
  expect(screen.getByLabelText('Objetivo de PG')).toHaveValue('$60');
  // Desde ahí no se mueven: ni lo que se borró a propósito ni con otro precio.
  await u.clear(screen.getByLabelText('Stop de KO'));
  await u.clear(screen.getByLabelText('Objetivo de KO'));
  rerender(con(true, 1));
  expect(screen.getByLabelText('Stop de KO')).toHaveValue('');
  expect(screen.getByLabelText('Stop de PG')).toHaveValue('$45');
  expect(screen.getByLabelText('Precio pagado de PG')).toHaveValue('$50');
});

it('con otro precio pagado, el Stop y el objetivo propuestos se mueven con él aunque no se vean', async () => {
  const envio = vi.fn<typeof fetch>(async () => new Response(JSON.stringify({ mensaje: 'ok' }), { status: 200 }));
  vi.stubGlobal('fetch', envio);
  const u = userEvent.setup();
  render(
    <MantineProvider theme={tema}>
      <RegistrarCompras
        id="1"
        compras={[{ ticker: 'BRK-B', venta: false, acciones: 2, precio: 587.84, sl: 575.85, tp: 611.82, tenia: 0, suma: false }] as never}
        libre={null}
        suyo={null}
        conGestion
        fraccionadas={false}
        alDia
        onHecho={() => {}}
      />
    </MantineProvider>,
  );
  await u.click(screen.getByRole('button', { name: '📝 Registrar compras' }));
  await screen.findByRole('table', { name: 'Compras del portafolio' });
  const precio = screen.getByLabelText('Precio pagado de BRK-B');
  // Se borra y se escribe cifra a cifra: cuenta siempre desde lo que propuso la app.
  await u.clear(precio);
  await u.type(precio, '557.46');
  await u.click(screen.getByRole('button', { name: 'Registrar 1 compra' }));
  expect(JSON.parse(String(envio.mock.calls[0][1]?.body)).compras[0]).toMatchObject({ precio: 557.46, sl: 545.47, tp: 581.44 });
});

it('no deja registrar con el Stop o el objetivo al otro lado del precio, ni escribirlos en negativo', async () => {
  vi.stubGlobal('fetch', vi.fn<typeof fetch>(async () => new Response(JSON.stringify({ mensaje: 'ok' }), { status: 200 })));
  const u = userEvent.setup();
  render(
    <MantineProvider theme={tema}>
      <RegistrarCompras
        id="1"
        compras={[{ ticker: 'SNDK', venta: false, acciones: 42, precio: 100, sl: 95, tp: 110, tenia: 0, suma: false }] as never}
        libre={null}
        suyo={null}
        conGestion
        fraccionadas={false}
        alDia
        onHecho={() => {}}
      />
    </MantineProvider>,
  );
  await u.click(screen.getByRole('button', { name: '📝 Registrar compras' }));
  await screen.findByRole('table', { name: 'Compras del portafolio' });
  const boton = screen.getByRole('button', { name: 'Registrar 1 compra' });
  expect(boton).toBeEnabled();
  await u.click(screen.getByRole('button', { name: '✏️ Cambiar Stop y objetivo' }));
  const stop = screen.getByLabelText('Stop de SNDK');
  await u.clear(stop);
  await u.type(stop, '200');
  expect(screen.getByTestId('niveles-mal')).toHaveTextContent('el Stop ($200.00) tiene que quedar por debajo de la entrada ($100.00)');
  expect(boton).toBeDisabled();
  await u.clear(stop);
  await u.type(stop, '90');
  const objetivo = screen.getByLabelText('Objetivo de SNDK');
  await u.clear(objetivo);
  await u.type(objetivo, '-2');
  // El signo no se escribe: queda 2, por debajo del precio.
  expect(objetivo).toHaveValue('$2');
  expect(screen.getByTestId('niveles-mal')).toHaveTextContent('el objetivo ($2.00) tiene que quedar por encima de la entrada');
  expect(boton).toBeDisabled();
  await u.clear(objetivo);
  expect(screen.queryByTestId('niveles-mal')).toBeNull();
  expect(boton).toBeEnabled();
});

it('si cambias el Stop a mano, al cambiar el precio se queda el tuyo y el objetivo sigue al precio', async () => {
  const envio = vi.fn<typeof fetch>(async () => new Response(JSON.stringify({ mensaje: 'ok' }), { status: 200 }));
  vi.stubGlobal('fetch', envio);
  const u = userEvent.setup();
  render(
    <MantineProvider theme={tema}>
      <RegistrarCompras
        id="1"
        compras={[{ ticker: 'SNDK', venta: false, acciones: 4, precio: 87.41, sl: 73.9, tp: 114.57, tenia: 0, suma: false }] as never}
        libre={null}
        suyo={null}
        conGestion
        fraccionadas={false}
        alDia
        onHecho={() => {}}
      />
    </MantineProvider>,
  );
  await u.click(screen.getByRole('button', { name: '📝 Registrar compras' }));
  await screen.findByRole('table', { name: 'Compras del portafolio' });
  await u.click(screen.getByRole('button', { name: '✏️ Cambiar Stop y objetivo' }));
  // Entrar y salir del Stop sin cambiarlo no lo deja fijo.
  await u.click(screen.getByLabelText('Stop de SNDK'));
  await u.tab();
  const precio = screen.getByLabelText('Precio pagado de SNDK');
  await u.clear(precio);
  await u.type(precio, '97.41');
  expect(screen.getByLabelText('Stop de SNDK')).toHaveValue('$83.9');
  expect(screen.getByLabelText('Objetivo de SNDK')).toHaveValue('$124.57');
  const stop = screen.getByLabelText('Stop de SNDK');
  await u.clear(stop);
  await u.type(stop, '80');
  await u.clear(precio);
  await u.type(precio, '107.41');
  expect(stop).toHaveValue('$80');
  expect(screen.getByLabelText('Objetivo de SNDK')).toHaveValue('$134.57');
});
