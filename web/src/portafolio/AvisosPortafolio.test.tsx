import { afterEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { MantineProvider } from '@mantine/core';
import type { CapturaPortafolio } from '../api/tipos';
import { AvisosPortafolio } from './AvisosPortafolio';

const captura = (p: Partial<CapturaPortafolio> = {}) => ({ id: 'p1', nombre: 'Jubilación', nombre_defecto: 'Portafolio', fecha: '', filas: [], ...p }) as unknown as CapturaPortafolio;

afterEach(() => vi.unstubAllGlobals());

describe('🔔 avisos de partes de un portafolio', () => {
  it('sale encendido y al pulsarlo se apaga, y apagado se vuelve a encender', async () => {
    const fetchMock = vi.fn(async () => new Response(JSON.stringify({ ok: true }), { status: 200, headers: { 'Content-Type': 'application/json' } }));
    vi.stubGlobal('fetch', fetchMock);
    const onCambio = vi.fn();
    const { rerender } = render(
      <MantineProvider>
        <AvisosPortafolio c={captura()} onCambio={onCambio} />
      </MantineProvider>,
    );
    fireEvent.click(screen.getByRole('button', { name: 'Dejar de avisar cuando toca una parte de Jubilación' }));
    await waitFor(() => expect(onCambio).toHaveBeenCalledTimes(1));
    const cuerpo = (n: number) => (fetchMock.mock.calls[n] as unknown as [string, RequestInit]);
    expect(cuerpo(0)[0]).toBe('/api/portafolio/capturas/p1/avisos');
    expect(JSON.parse(String(cuerpo(0)[1].body))).toEqual({ avisar: false });
    rerender(
      <MantineProvider>
        <AvisosPortafolio c={captura({ avisar: false })} onCambio={onCambio} />
      </MantineProvider>,
    );
    expect(screen.getByText('🔕')).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Avisar cuando toca una parte de Jubilación' }));
    await waitFor(() => expect(onCambio).toHaveBeenCalledTimes(2));
    expect(JSON.parse(String(cuerpo(1)[1].body))).toEqual({ avisar: true });
  });
});
