import { act, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MantineProvider } from '@mantine/core';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { App } from './App';
import { verActivoEnGrafico } from './grafico/pedirActivo';

vi.mock('./EncabezadoGlobal', () => ({ EncabezadoGlobal: ({ huecoReplay }: { huecoReplay: HTMLElement | null }) => <p>{huecoReplay ? 'con hueco para Replay' : ''}</p> }));
vi.mock('./eventos/SidebarEventos', () => ({ SidebarEventos: () => null }));
vi.mock('./notificaciones/SidebarNotificaciones', () => ({ SidebarNotificaciones: () => null }));
vi.mock('./radar/RadarDecision', () => ({ RadarDecision: () => <p>pantalla radar</p> }));
vi.mock('./grafico/GraficoEstructura', () => ({ GraficoEstructura: () => <p>pantalla gráfico</p> }));
vi.mock('./portafolio/Portafolio', () => ({ Portafolio: () => <p>pantalla portafolio</p> }));

const json = (c: unknown) => new Response(JSON.stringify(c), { status: 200, headers: { 'Content-Type': 'application/json' } });

describe('App', () => {
  let marco = '1D';
  beforeEach(() => {
    window.localStorage.clear();
    window.history.replaceState(null, '', '/');
    marco = '1D';
    window.localStorage.setItem('warren.marco', marco);
    vi.stubGlobal(
      'fetch',
      vi.fn(async (url: string, init?: RequestInit) => {
        if (String(url).startsWith('/api/ajustes/marco')) {
          marco = JSON.parse(String(init?.body)).marco;
          return json({ ok: true, marco, cambiado: true });
        }
        if (String(url).startsWith('/api/config')) return json({ config: { marco, modo_interfaz: 'Avanzado' }, marco_activo: marco });
        return json({});
      }),
    );
  });
  afterEach(() => vi.unstubAllGlobals());

  it('deja sitio al botón de Replay en la fila del marco', async () => {
    render(
      <MantineProvider forceColorScheme="dark">
        <App />
      </MantineProvider>,
    );
    expect(await screen.findByText('con hueco para Replay')).toBeInTheDocument();
  });

  it('el activo de una notificación abre la pestaña del gráfico', async () => {
    vi.stubGlobal('scrollTo', vi.fn());
    render(
      <MantineProvider forceColorScheme="dark">
        <App />
      </MantineProvider>,
    );
    act(() => verActivoEnGrafico('NVDA'));
    expect(screen.getByRole('tab', { name: /Gráfico/ })).toHaveAttribute('aria-selected', 'true');
    expect(await screen.findByText('pantalla gráfico')).toBeInTheDocument();
    expect(window.scrollTo).toHaveBeenCalledWith(0, 0);
  });

  it('la pestaña Portafolio solo sale en 4h, 1D y 1W', async () => {
    const user = userEvent.setup();
    render(
      <MantineProvider forceColorScheme="dark">
        <App />
      </MantineProvider>,
    );
    const pestana = () => screen.queryByRole('tab', { name: /Portafolio/ });
    const elegir = async (m: string) => {
      await waitFor(() => expect(screen.getByRole('radio', { name: m })).toBeEnabled(), { timeout: 4000 });
      await user.click(screen.getByRole('radio', { name: m }));
    };
    await user.click(pestana()!);
    expect(await screen.findByText('pantalla portafolio')).toBeInTheDocument();
    const nombres = () => screen.getAllByRole('tab').map((t) => t.textContent);
    expect(nombres()).toHaveLength(6);
    expect(nombres()[1]).toBe('2️⃣ Portafolio');
    // Al pasar a un marco intradía desaparece y se va al Radar.
    await elegir('15m');
    await waitFor(() => expect(pestana()).toBeNull());
    expect(screen.getByRole('tab', { name: /Radar/ })).toHaveAttribute('aria-selected', 'true');
    expect(await screen.findByText('pantalla radar')).toBeVisible();
    expect(screen.getByText('pantalla portafolio')).not.toBeVisible();
    // Los números van seguidos, sin saltarse el 2.
    expect(nombres()).toEqual([
      '1️⃣ Radar y Decisión',
      '2️⃣ Volumen e Indicadores',
      '3️⃣ Gráfico y Estructura',
      '4️⃣ Señales y Calibración',
      '5️⃣ Posiciones y Diario',
    ]);
    // Al volver, sale otra vez sin sacarte de donde estás.
    await elegir('4h');
    await waitFor(() => expect(pestana()).toBeInTheDocument());
    expect(screen.getByRole('tab', { name: /Radar/ })).toHaveAttribute('aria-selected', 'true');
  }, 15_000);
});
