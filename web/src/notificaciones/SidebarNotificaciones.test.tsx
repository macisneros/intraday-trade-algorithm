import { act, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MantineProvider } from '@mantine/core';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { NotificacionItem, NotificacionesResponse } from '../api/tipos';
import { EVENTO_VER_ACTIVO, tomarPeticionActivo } from '../grafico/pedirActivo';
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

  it('el título abre el activo en el Gráfico desde el aviso y desde el historial; el de un resumen de varios, no', async () => {
    const base = { creada: TS, mensaje: 'x', canales: ['navegador'], tipo: 'Señales', marco: '5m' };
    const lista: NotificacionItem[] = [
      { ...base, id: 11, titulo: '📋 Señales vigentes en 5m: 2', tipo: 'Resumen', activo: '', activos: ['NVDA', 'AAPL'] },
      { ...base, id: 9, titulo: '📋 Señales vigentes en 1h: 1', tipo: 'Resumen', activo: '', activos: ['NVDA'] },
      { ...base, id: 10, titulo: '🆕 Warren Strategy · NVDA', activo: 'NVDA', activos: ['NVDA'] },
    ];
    globalThis.fetch = vi.fn(async (input: RequestInfo | URL) =>
      String(input).startsWith('/api/notificaciones')
        ? new Response(JSON.stringify(resp(lista)), { status: 200 })
        : String(input) === '/api/config'
        ? new Response(JSON.stringify({ config: { browser_notif_senales: true, browser_sonido_senales: false } }), { status: 200 })
        : new Response(JSON.stringify({ activo: true, sano: true, motivo: '' }), { status: 200 }),
    ) as typeof fetch;
    const pedidos: (string | null)[] = [];
    const alPedir = () => pedidos.push(tomarPeticionActivo());
    window.addEventListener(EVENTO_VER_ACTIVO, alPedir);
    // La del sistema, que saca el navegador.
    const sistema: { onclick?: () => void; close: () => void }[] = [];
    vi.stubGlobal('Notification', class {
      static permission = 'granted';
      onclick?: () => void;
      constructor() {
        sistema.push(this);
      }
      close() {}
    });
    const user = userEvent.setup();
    render(
      <MantineProvider defaultColorScheme="dark" forceColorScheme="dark">
        <SidebarNotificaciones />
      </MantineProvider>,
    );
    await screen.findByRole('button', { name: /Notificaciones \(3\)/ });
    act(() => {
      MockWebSocket.instancias[0].emitir({
        tipo: 'notificaciones_nuevas',
        ultimo_id: 12,
        items: [{ ...base, id: 12, titulo: '🆕 Warren Strategy · GE', activo: 'GE', activos: ['GE'] }],
      });
    });
    await user.click(await screen.findByRole('button', { name: '🆕 Warren Strategy · GE' }));
    expect(pedidos).toEqual(['GE']);
    expect(sistema).toHaveLength(1);
    // El aviso ya atendido se quita.
    expect(screen.queryByTestId('notif-toast-12')).toBeNull();

    await user.click(screen.getByRole('button', { name: /^Notificaciones/ }));
    expect(await screen.findByText('📋 Señales vigentes en 5m: 2')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: '📋 Señales vigentes en 5m: 2' })).toBeNull();
    // Tampoco el que trae un solo activo.
    expect(screen.getByText('📋 Señales vigentes en 1h: 1')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: '📋 Señales vigentes en 1h: 1' })).toBeNull();
    await user.click(screen.getByRole('button', { name: '🆕 Warren Strategy · NVDA' }));
    expect(pedidos).toEqual(['GE', 'NVDA']);
    // El historial se cierra: taparía las últimas velas.
    expect(screen.queryByRole('complementary', { name: 'Historial de notificaciones' })).toBeNull();
    act(() => sistema[0].onclick?.());
    expect(pedidos).toEqual(['GE', 'NVDA', 'GE']);
    window.removeEventListener(EVENTO_VER_ACTIVO, alPedir);
    vi.unstubAllGlobals();
  });
});
