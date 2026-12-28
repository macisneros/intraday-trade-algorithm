import { MantineProvider } from '@mantine/core';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { ReiniciarCuenta } from './ReiniciarCuenta';

const respuesta = (extra: object = {}) => ({ movimientos: [], capital: 5000, ...extra });

describe('🔄 Reiniciar cuenta', () => {
  afterEach(() => vi.restoreAllMocks());

  it('solo es un icono; su pop-up pide el capital, el momento y, para borrar lo de antes, que lo confirmes', async () => {
    const envios: { url: string; cuerpo: Record<string, unknown> }[] = [];
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (url, init) => {
      if (init?.method === 'POST') envios.push({ url: String(url), cuerpo: JSON.parse(String(init.body)) });
      const cuerpo = init?.method === 'POST' ? respuesta({ borrado: { operaciones: 3, movimientos: 1, portafolios: 0, con_abiertas: [] } }) : respuesta({ capital_en: 8000 });
      return new Response(JSON.stringify(cuerpo), { status: 200, headers: { 'Content-Type': 'application/json' } });
    });
    const alTerminar = vi.fn();
    render(
      <MantineProvider>
        <ReiniciarCuenta capital={10000} alTerminar={alTerminar} />
      </MantineProvider>,
    );
    expect(screen.queryByText('Reiniciar cuenta')).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: 'Reiniciar cuenta' }));
    expect(await screen.findByLabelText('Capital inicial')).toHaveValue('$10,000');
    // Un momento del pasado: viene con el capital de entonces.
    fireEvent.change(screen.getByLabelText('Fecha del reinicio (NY)'), { target: { value: '2026-01-05' } });
    fireEvent.change(screen.getByLabelText('Hora del reinicio (NY)'), { target: { value: '10:00' } });
    await waitFor(() => expect(screen.getByLabelText('Capital inicial')).toHaveValue('$8,000'));
    fireEvent.click(screen.getByLabelText('🗑️ Borrar todo lo de antes de ese momento'));
    const boton = screen.getByRole('button', { name: 'Reiniciar y borrar' });
    expect(boton).toBeDisabled();
    fireEvent.click(screen.getByLabelText('Entiendo que lo borrado no se puede recuperar'));
    expect(boton).toBeEnabled();
    fireEvent.click(boton);
    await waitFor(() => expect(alTerminar).toHaveBeenCalled());
    expect(envios[0].cuerpo).toMatchObject({ tipo: 'reinicio', capital: 8000, desde: '2026-01-05T10:00:00', borrar_antes: true });
    expect(alTerminar.mock.calls[0][0]).toContain('🗑️ Borrado: 3 operación(es)');
  });

  it('si ya escribiste el capital, elegir el momento no lo pisa', async () => {
    const envios: Record<string, unknown>[] = [];
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (_url, init) => {
      if (init?.method === 'POST') envios.push(JSON.parse(String(init.body)));
      return new Response(JSON.stringify(respuesta({ capital_en: 22912.36 })), { status: 200, headers: { 'Content-Type': 'application/json' } });
    });
    const alTerminar = vi.fn();
    render(
      <MantineProvider>
        <ReiniciarCuenta capital={23023.23} alTerminar={alTerminar} />
      </MantineProvider>,
    );
    fireEvent.click(screen.getByRole('button', { name: 'Reiniciar cuenta' }));
    const campo = await screen.findByLabelText('Capital inicial');
    fireEvent.change(campo, { target: { value: '22094.58' } });
    fireEvent.change(screen.getByLabelText('Fecha del reinicio (NY)'), { target: { value: '2026-12-01' } });
    fireEvent.change(screen.getByLabelText('Hora del reinicio (NY)'), { target: { value: '10:00' } });
    await waitFor(() => expect(screen.getByText(/El que escribiste/)).toBeInTheDocument());
    await new Promise((r) => setTimeout(r, 50));
    expect(screen.getByLabelText('Capital inicial')).toHaveValue('$22,094.58');
    fireEvent.click(screen.getByRole('button', { name: 'Reiniciar' }));
    await waitFor(() => expect(alTerminar).toHaveBeenCalled());
    expect(envios[0]).toMatchObject({ tipo: 'reinicio', capital: 22094.58, desde: '2026-12-01T10:00:00' });
  });
});
