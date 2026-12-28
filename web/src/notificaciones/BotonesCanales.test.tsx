import { cleanup, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MantineProvider } from '@mantine/core';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { BotonesCanales } from './BotonesCanales';

const json = (c: unknown, status = 200) => new Response(JSON.stringify(c), { status, headers: { 'Content-Type': 'application/json' } });

describe('📱 🌐 Canales de avisos', () => {
  let config: Record<string, unknown>;
  let tema: boolean;
  let falla: boolean;
  let puts: Record<string, unknown>[];
  beforeEach(() => {
    config = { ntfy_activo: true, ntfy_alertas_precio: false, ntfy_movil_senales: true, ntfy_movil_alertas: true, browser_notif_senales: false, browser_notif_alertas: false };
    [tema, falla, puts] = [true, false, []];
    vi.stubGlobal('fetch', vi.fn(async (url: string, init?: RequestInit) => {
      if (url === '/api/ajustes' && init?.method === 'PUT') {
        if (falla) return json({ detail: 'servidor ocupado' }, 500);
        const { compartidos } = JSON.parse(String(init.body)) as { compartidos: Record<string, unknown> };
        puts.push(compartidos);
        Object.assign(config, compartidos);
        return json({ guardado: true, claves: [], motor_avisado: true });
      }
      return json({ config, ntfy_tema_configurado: tema });
    }));
  });
  afterEach(() => {
    cleanup();
    vi.unstubAllGlobals();
  });
  const pintar = () => render(<MantineProvider><BotonesCanales /></MantineProvider>);
  const boton = (n: string) => screen.findByRole('button', { name: `Avisos en el ${n}` });

  it('cada botón cambia su canal para las notificaciones y las alertas, y avisa a las demás pantallas', async () => {
    const u = userEvent.setup();
    const alCambiar = vi.fn();
    window.addEventListener('warren:config-actualizada', alCambiar);
    pintar();
    expect(await boton('móvil')).toHaveAttribute('aria-pressed', 'true');
    expect(await boton('navegador')).toHaveAttribute('aria-pressed', 'false');
    await u.click(await boton('navegador'));
    await waitFor(() => expect(puts).toEqual([{ browser_notif_senales: true, browser_notif_alertas: true }]));
    await waitFor(() => expect(alCambiar).toHaveBeenCalledTimes(1));
    await u.click(await boton('móvil'));
    await waitFor(() => expect(puts[1]).toEqual({ ntfy_movil_senales: false, ntfy_movil_alertas: false }));
    expect(await boton('móvil')).toHaveAttribute('aria-pressed', 'false');
    expect(await boton('navegador')).toHaveAttribute('aria-pressed', 'true');
    window.removeEventListener('warren:config-actualizada', alCambiar);
  });

  it('sin topic de ntfy el del móvil no se enciende y dice qué falta', async () => {
    tema = false;
    const u = userEvent.setup();
    pintar();
    const movil = await boton('móvil');
    expect(movil).toHaveAttribute('aria-pressed', 'false');
    await u.click(movil);
    expect(puts).toEqual([]);
    expect(await screen.findByText(/primero escribe tu topic de ntfy/)).toBeInTheDocument();
  });

  it('avisa si está encendido pero no hay ningún aviso activado', async () => {
    config.ntfy_activo = false;
    const u = userEvent.setup();
    pintar();
    await u.hover(await boton('móvil'));
    expect(await screen.findByText(/no llegará nada/)).toBeInTheDocument();
  });

  it('si no se pudo guardar vuelve a como estaba', async () => {
    falla = true;
    const u = userEvent.setup();
    pintar();
    await u.click(await boton('navegador'));
    expect(await screen.findByText(/No se pudo guardar/)).toBeInTheDocument();
    expect(await boton('navegador')).toHaveAttribute('aria-pressed', 'false');
  });
});
