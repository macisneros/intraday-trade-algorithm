import { act, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MantineProvider } from '@mantine/core';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { NotificacionItem, NotificacionesResponse } from '../api/tipos';
import { SidebarNotificaciones } from './SidebarNotificaciones';

const TS = Date.UTC(2026, 3, 15, 14, 30, 0) / 1000;

class MockWebSocket {
  static instancias: MockWebSocket[] = [];
  readonly url: string;
  onopen: ((ev: Event) => void) | null = null;
  onmessage: ((ev: MessageEvent) => void) | null = null;
  onerror: ((ev: Event) => void) | null = null;
  onclose: ((ev: CloseEvent) => void) | null = null;

  constructor(url: string) {
    this.url = url;
    MockWebSocket.instancias.push(this);
    queueMicrotask(() => this.onopen?.(new Event('open')));
  }
  emitir(payload: unknown) {
    this.onmessage?.(new MessageEvent('message', { data: JSON.stringify(payload) }));
  }
  close() {}
}

function resp(items: NotificacionItem[], overrides: Partial<NotificacionesResponse> = {}): NotificacionesResponse {
  return {
    total_historial: items.length,
    total_filtradas: items.length,
    devueltas: items.length,
    offset: 0,
    limite: 50,
    no_vistas: items.length,
    visto_id: 0,
    ultimo_id: items[0]?.id ?? 0,
    activos_disponibles: Array.from(new Set(items.flatMap((i) => i.activos))).sort(),
    items,
    ...overrides,
  };
}

describe('SidebarNotificaciones', () => {
  const originalFetch = globalThis.fetch;
  const originalWs = globalThis.WebSocket;

  beforeEach(() => {
    MockWebSocket.instancias = [];
    window.localStorage.clear();
    globalThis.WebSocket = MockWebSocket as unknown as typeof WebSocket;
  });

  afterEach(() => {
    globalThis.fetch = originalFetch;
    globalThis.WebSocket = originalWs;
    vi.restoreAllMocks();
  });

  it('muestra la pestaña fija en el borde derecho con contador en vivo, abre el sidebar, marca vistas y borra', async () => {
    let lista: NotificacionItem[] = [
      {
        id: 10,
        creada: TS,
        titulo: 'Warren Strategy · NVDA',
        mensaje: 'COMPRA en (5m)',
        canales: ['movil'],
        tipo: 'Señales',
        activo: 'NVDA',
        activos: ['NVDA'],
        marco: '5m',
      },
    ];
    let vistoId = 0;

    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      if (url.startsWith('/api/salud')) {
        return new Response(JSON.stringify({ activo: true, sano: true, motivo: '' }), { status: 200 });
      }
      if (url === '/api/notificaciones/vistas' && init?.method === 'POST') {
        vistoId = lista[0]?.id ?? vistoId;
        return new Response(
          JSON.stringify({ total_historial: lista.length, no_vistas: 0, visto_id: vistoId, ultimo_id: vistoId, borradas: 0 }),
          { status: 200 },
        );
      }
      if (url === '/api/notificaciones/borrar' && init?.method === 'POST') {
        const body = JSON.parse(String(init.body)) as { ids?: number[]; hasta_id?: number };
        const antes = lista.length;
        if (body.ids) lista = lista.filter((x) => !body.ids!.includes(x.id));
        if (typeof body.hasta_id === 'number') lista = lista.filter((x) => x.id > body.hasta_id!);
        return new Response(
          JSON.stringify({
            total_historial: lista.length,
            no_vistas: 0,
            visto_id: vistoId,
            ultimo_id: lista[0]?.id ?? 0,
            borradas: antes - lista.length,
          }),
          { status: 200 },
        );
      }
      const noVistas = lista.filter((x) => x.id > vistoId).length;
      return new Response(JSON.stringify(resp(lista, { no_vistas: noVistas, visto_id: vistoId })), { status: 200 });
    });
    globalThis.fetch = fetchMock as typeof fetch;

    const user = userEvent.setup();
    render(
      <MantineProvider defaultColorScheme="dark" forceColorScheme="dark">
        <SidebarNotificaciones />
      </MantineProvider>,
    );

    const pestana = await screen.findByRole('button', { name: /Notificaciones \(1\)/ });
    expect(pestana).toHaveAttribute('aria-expanded', 'false');
    expect(screen.queryByRole('complementary', { name: 'Historial de notificaciones' })).not.toBeInTheDocument();

    // Llega una nueva por WS mientras está cerrado -> sube el contador a (2)
    act(() => {
      MockWebSocket.instancias[0].emitir({
        tipo: 'notificaciones_nuevas',
        ultimo_id: 11,
        items: [
          {
            id: 11,
            creada: TS + 60,
            titulo: 'Warren Strategy · AAPL',
            mensaje: 'VENTA en (5m)',
            canales: ['navegador'],
            tipo: 'Señales',
            activo: 'AAPL',
            activos: ['AAPL'],
            marco: '5m',
          },
        ],
      });
    });
    expect(await screen.findByRole('button', { name: /Notificaciones \(2\)/ })).toBeInTheDocument();

    // Abrir el sidebar -> cambia pestaña a "✕ Cerrar", llama POST /vistas y muestra las tarjetas con ● Nueva
    await user.click(screen.getByRole('button', { name: /Notificaciones \(2\)/ }));
    expect(screen.getByRole('button', { name: '✕ Cerrar' })).toHaveAttribute('aria-expanded', 'true');
    expect(await screen.findByTestId('notif-item-10')).toHaveTextContent('● Nueva');
    await waitFor(() => {
      expect(fetchMock).toHaveBeenCalledWith('/api/notificaciones/vistas', expect.objectContaining({ method: 'POST' }));
    });

    // Borrar notificación individual
    await user.click(screen.getByRole('button', { name: 'Borrar notificación 10' }));
    await waitFor(() => {
      expect(screen.queryByTestId('notif-item-10')).not.toBeInTheDocument();
    });

    // Cerrar el sidebar -> ya no muestra (N) porque quedaron vistas
    await user.click(screen.getByRole('button', { name: '✕ Cerrar' }));
    expect(screen.getByRole('button', { name: 'Notificaciones' })).toBeInTheDocument();
  });
});
