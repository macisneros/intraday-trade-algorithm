import { fireEvent, act, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MantineProvider } from '@mantine/core';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { NotificacionItem, NotificacionesResponse, SaludMotorResponse } from '../api/tipos';
import { PanelNotificaciones } from './PanelNotificaciones';
import { claveDiaNy } from './formato';
import type { FiltrosNotificacionesState } from '../api/tipos';

const AHORA_FIJO_MS = Date.UTC(2026, 3, 15, 16, 0, 0);
const TS_HOY = Date.UTC(2026, 3, 15, 14, 30, 0) / 1000;

class MockWebSocket {
  static instancias: MockWebSocket[] = [];
  static readonly CONNECTING = 0;
  static readonly OPEN = 1;
  static readonly CLOSING = 2;
  static readonly CLOSED = 3;

  readonly url: string;
  readyState = MockWebSocket.OPEN;
  onopen: ((ev: Event) => void) | null = null;
  onmessage: ((ev: MessageEvent) => void) | null = null;
  onerror: ((ev: Event) => void) | null = null;
  onclose: ((ev: CloseEvent) => void) | null = null;

  constructor(url: string) {
    this.url = url;
    MockWebSocket.instancias.push(this);
    queueMicrotask(() => {
      this.onopen?.(new Event('open'));
    });
  }

  emitir(payload: unknown) {
    this.onmessage?.(new MessageEvent('message', { data: JSON.stringify(payload) }));
  }

  close() {
    this.readyState = MockWebSocket.CLOSED;
  }
}

function renderConMantine(ui: React.ReactElement) {
  return render(
    <MantineProvider defaultColorScheme="dark" forceColorScheme="dark">
      {ui}
    </MantineProvider>,
  );
}

function crearSalud(overrides: Partial<SaludMotorResponse> = {}): SaludMotorResponse {
  return {
    activo: true,
    sano: true,
    motivo: '',
    pid: 1234,
    ultimo_latido_ts: TS_HOY,
    edad_latido_seg: 2,
    ultimo_ciclo: { estado: 'ok', marco: '5m' },
    datos_vivo_disponibles: true,
    datos_vivo_id: 'paq-1',
    datos_vivo_descargado_en: TS_HOY,
    marco_publicado: '5m',
    ...overrides,
  };
}

function crearRespNotif(
  items: NotificacionItem[],
  overrides: Partial<NotificacionesResponse> = {},
): NotificacionesResponse {
  const activos = Array.from(new Set(items.flatMap((i) => i.activos))).sort();
  return {
    total_historial: items.length,
    total_filtradas: items.length,
    devueltas: items.length,
    offset: 0,
    limite: 50,
    no_vistas: 0,
    visto_id: 0,
    ultimo_id: items[0]?.id ?? 0,
    activos_disponibles: activos,
    items,
    ...overrides,
  };
}

describe('PanelNotificaciones', () => {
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

  it('colapsa mensajes de más de 8 líneas y abre automáticamente al filtrar por un activo oculto', async () => {
    const tickers = ['NVDA', 'AAPL', 'MSFT', 'AMD', 'META', 'TSLA', 'GOOGL', 'AMZN', 'PLTR', 'MU'];
    const resumenLargo: NotificacionItem = {
      id: 10,
      creada: TS_HOY,
      titulo: 'Señales vigentes en 5m',
      mensaje: tickers.map((t) => `${t} COMPRA · +3.10`).join('\n'),
      canales: ['movil', 'navegador'],
      tipo: 'Resumen',
      activo: '',
      activos: tickers,
      marco: '5m',
    };

    globalThis.fetch = vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url.startsWith('/api/salud')) {
        return new Response(JSON.stringify(crearSalud()), { status: 200 });
      }
      return new Response(JSON.stringify(crearRespNotif([resumenLargo], { visto_id: 10 })), {
        status: 200,
      });
    }) as typeof fetch;

    const user = userEvent.setup();
    renderConMantine(
      <PanelNotificaciones persistirFiltros={false} ahoraMs={AHORA_FIJO_MS} />,
    );

    const tarjeta = await screen.findByTestId('notif-item-10');
    const details = tarjeta.querySelector('details.notif-mas') as HTMLDetailsElement;
    expect(details).not.toBeNull();
    expect(details.open).toBe(false);
    expect(screen.getByText('▾ Ver 4 más')).toBeInTheDocument();
    expect(screen.getByText('▴ Ver menos')).toBeInTheDocument();

    // Seleccionar PLTR (que está en las 4 líneas ocultas) en el MultiSelect "Activo:"
    const inputActivo = screen.getByPlaceholderText('Todos');
    await user.click(inputActivo);
    const opcionPltr = await screen.findByRole('option', { name: 'PLTR' });
    await user.click(opcionPltr);

    await waitFor(() => {
      const detailsActualizado = screen
        .getByTestId('notif-item-10')
        .querySelector('details.notif-mas') as HTMLDetailsElement;
      expect(detailsActualizado.open).toBe(true);
    });

    // El activo filtrado queda resaltado dentro del texto
    const resaltado = tarjeta.querySelector('mark.notif-resaltado b');
    expect(resaltado?.textContent).toBe('PLTR');
  });

  it('resalta grupos en ámbar en formato nuevo y en formato antiguo "Grupo: A, B"', async () => {
    const notifGrupos: NotificacionItem = {
      id: 20,
      creada: TS_HOY,
      titulo: 'Señales vigentes en 15m',
      mensaje: [
        'NVDA COMPRA · +4.20',
        '',
        'Terminadas en esta vela (2):',
        'AAPL (COMPRA → ESPERAR)',
        'MSFT (VENTA → ESPERAR)',
        '',
        'Ya no vigentes con estos ajustes (1):',
        'AMD (COMPRA → ESPERAR)',
        '',
        'Siguen vigentes, pero ya no se avisan: TSLA, META',
      ].join('\n'),
      canales: ['sin_movil', 'navegador'],
      tipo: 'Resumen',
      activo: '',
      activos: ['NVDA', 'AAPL', 'MSFT', 'AMD', 'TSLA', 'META'],
      marco: '15m',
    };

    globalThis.fetch = vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url.startsWith('/api/salud')) {
        return new Response(JSON.stringify(crearSalud()), { status: 200 });
      }
      return new Response(JSON.stringify(crearRespNotif([notifGrupos])), { status: 200 });
    }) as typeof fetch;

    renderConMantine(
      <PanelNotificaciones persistirFiltros={false} ahoraMs={AHORA_FIJO_MS} />,
    );

    const tarjeta = await screen.findByTestId('notif-item-20');
    const grupos = Array.from(tarjeta.querySelectorAll('.notif-grupo')).map((el) =>
      el.textContent?.trim(),
    );
    expect(grupos).toEqual([
      'Terminadas en esta vela (2):',
      'Ya no vigentes con estos ajustes (1):',
      'Siguen vigentes, pero ya no se avisan:',
    ]);
    expect(tarjeta.textContent).toContain('TSLA, META');
    expect(tarjeta.textContent).toContain('🌐 📵');
  });

  it('recibe notificaciones en vivo por WebSocket sin recargar y sin duplicados', async () => {
    const inicial: NotificacionItem = {
      id: 1,
      creada: TS_HOY,
      titulo: 'Warren Strategy · AAPL',
      mensaje: 'COMPRA en (5m)',
      canales: ['movil'],
      tipo: 'Señales',
      activo: 'AAPL',
      activos: ['AAPL'],
      marco: '5m',
    };

    const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url.startsWith('/api/salud')) {
        return new Response(JSON.stringify(crearSalud()), { status: 200 });
      }
      return new Response(JSON.stringify(crearRespNotif([inicial], { visto_id: 1 })), {
        status: 200,
      });
    });
    globalThis.fetch = fetchMock as typeof fetch;

    renderConMantine(
      <PanelNotificaciones persistirFiltros={false} ahoraMs={AHORA_FIJO_MS} />,
    );

    await screen.findByTestId('notif-item-1');
    expect(screen.getByTestId('notif-encabezado').textContent).toBe(
      '🔔 Historial de notificaciones (1)',
    );
    // Solo cuentan las lecturas: al llegar notificaciones con el panel abierto se marcan como vistas (POST aparte).
    const lecturas = () => fetchMock.mock.calls.filter(([u]) => !String(u).includes('/api/notificaciones/vistas')).length;
    const llamadasFetchIniciales = lecturas();

    const ws = MockWebSocket.instancias[0];
    expect(ws).toBeDefined();

    const entrante: NotificacionItem = {
      id: 2,
      creada: TS_HOY + 60,
      titulo: 'Warren Strategy · NVDA',
      mensaje: 'COMPRA confirmada (5m)',
      canales: ['movil'],
      tipo: 'Señales',
      activo: 'NVDA',
      activos: ['NVDA'],
      marco: '5m',
    };

    // Envío con 1 nueva + 1 repetida (id 1) -> no duplica id 1 ni dispara nuevo fetch
    act(() => {
      ws.emitir({
        tipo: 'notificaciones_nuevas',
        ultimo_id: 2,
        items: [entrante, inicial],
      });
    });

    await screen.findByTestId('notif-item-2');
    expect(screen.getAllByTestId('notif-item-1')).toHaveLength(1);
    expect(screen.getAllByTestId('notif-item-2')).toHaveLength(1);
    expect(screen.getByTestId('notif-encabezado').textContent).toBe(
      '🔔 Historial de notificaciones (2)',
    );
    expect(screen.getByTestId('notif-item-2').textContent).toContain('● Nueva');
    expect(lecturas()).toBe(llamadasFetchIniciales);

    // Reenvío duplicado del id 2 -> sigue sin duplicarse ni incrementar el contador
    act(() => {
      ws.emitir({
        tipo: 'notificaciones_nuevas',
        ultimo_id: 2,
        items: [entrante],
      });
    });
    expect(screen.getAllByTestId('notif-item-2')).toHaveLength(1);
    expect(screen.getByTestId('notif-encabezado').textContent).toBe(
      '🔔 Historial de notificaciones (2)',
    );
  });

  it('soporta paginación con "Ver más", filtros con "Quitar filtros" y estado vacío sin motor', async () => {
    const itemPagina1: NotificacionItem = {
      id: 100,
      creada: TS_HOY,
      titulo: 'Alerta Precio · NVDA',
      mensaje: 'Toco 140.00 (5m)',
      canales: ['movil'],
      tipo: 'Precio',
      activo: 'NVDA',
      activos: ['NVDA'],
      marco: '5m',
    };
    const itemPagina2: NotificacionItem = {
      id: 99,
      creada: TS_HOY - 120,
      titulo: 'Warren Strategy · MSFT',
      mensaje: 'VENTA en (1h)',
      canales: ['navegador'],
      tipo: 'Señales',
      activo: 'MSFT',
      activos: ['MSFT'],
      marco: '1h',
    };

    const urlsPedidas: string[] = [];
    globalThis.fetch = vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      urlsPedidas.push(url);
      if (url.startsWith('/api/salud')) {
        return new Response(JSON.stringify(crearSalud({ activo: false, sano: false })), {
          status: 200,
        });
      }
      if (url.includes('offset=1')) {
        return new Response(
          JSON.stringify(
            crearRespNotif([itemPagina2], {
              total_historial: 2,
              total_filtradas: 2,
              offset: 1,
              activos_disponibles: ['MSFT', 'NVDA'],
            }),
          ),
          { status: 200 },
        );
      }
      if (url.includes('marco=1h')) {
        return new Response(
          JSON.stringify(
            crearRespNotif([itemPagina2], {
              total_historial: 2,
              total_filtradas: 1,
              activos_disponibles: ['MSFT', 'NVDA'],
            }),
          ),
          { status: 200 },
        );
      }
      return new Response(
        JSON.stringify(
          crearRespNotif([itemPagina1], {
            total_historial: 2,
            total_filtradas: 2,
            activos_disponibles: ['MSFT', 'NVDA'],
          }),
        ),
        { status: 200 },
      );
    }) as typeof fetch;

    const user = userEvent.setup();
    renderConMantine(
      <PanelNotificaciones persistirFiltros={false} ahoraMs={AHORA_FIJO_MS} />,
    );

    await screen.findByTestId('notif-item-100');
    expect(screen.getByText('Motor apagado')).toBeInTheDocument();

    // Paginación: clic en "Ver más"
    await user.click(screen.getByRole('button', { name: 'Ver más' }));
    await screen.findByTestId('notif-item-99');

    // Filtro por marco "1h" -> muestra (1 de 2) y botón "Quitar filtros"
    await user.click(screen.getByText('1h'));
    await waitFor(() => {
      expect(screen.getByTestId('notif-encabezado').textContent).toBe(
        '🔔 Historial de notificaciones (1 de 2)',
      );
    });
    expect(urlsPedidas.some((u) => u.includes('marco=1h'))).toBe(true);

    // Quitar filtros vuelve al total completo
    await user.click(screen.getByRole('button', { name: 'Quitar filtros' }));
    await waitFor(() => {
      expect(screen.getByTestId('notif-encabezado').textContent).toBe(
        '🔔 Historial de notificaciones (2)',
      );
    });
  });

  it('filtra por un día y unas horas, borra solo esas y recuerda los filtros al volver a abrirse', async () => {
    const urls: string[] = [];
    const borrados: unknown[] = [];
    globalThis.fetch = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      if (url.startsWith('/api/salud')) return new Response(JSON.stringify(crearSalud()), { status: 200 });
      if (url.endsWith('/borrar')) {
        borrados.push(JSON.parse(String(init?.body)));
        return new Response(JSON.stringify({ total_historial: 0, no_vistas: 0, visto_id: 0, ultimo_id: 0, borradas: 1 }), { status: 200 });
      }
      urls.push(decodeURIComponent(url));
      const item: NotificacionItem = {
        id: 1, creada: TS_HOY, titulo: 'Warren Strategy · NVDA', mensaje: 'x', canales: ['movil'], tipo: 'Señales', activo: 'NVDA', activos: ['NVDA'], marco: '5m',
      };
      return new Response(JSON.stringify(crearRespNotif([item])), { status: 200 });
    }) as typeof fetch;
    const user = userEvent.setup();
    let guardados: FiltrosNotificacionesState | undefined;
    const panel = () => <PanelNotificaciones ahoraMs={AHORA_FIJO_MS} filtrosIniciales={guardados} onFiltros={(f) => { guardados = f; }} />;
    const { unmount } = renderConMantine(panel());
    await screen.findByTestId('notif-item-1');
    expect(screen.queryByLabelText('Día (NY)')).toBeNull();
    await user.click(screen.getByRole('radio', { name: 'Otro día' }));
    // Empieza en hoy, en horario de bolsa; una hora borrada vuelve a la suya al salir del campo.
    expect(screen.getByLabelText('Día (NY)')).toHaveValue(claveDiaNy(new Date()));
    await waitFor(() => expect(urls.at(-1)).toContain('hora_desde=09:30&hora_hasta=16:05'));
    const hasta = screen.getByLabelText('Hasta');
    fireEvent.change(hasta, { target: { value: '' } });
    expect(hasta).toHaveValue('');
    fireEvent.blur(hasta);
    expect(hasta).toHaveValue('16:05');
    fireEvent.change(screen.getByLabelText('Día (NY)'), { target: { value: '2026-04-15' } });
    fireEvent.change(screen.getByLabelText('Desde'), { target: { value: '09:30' } });
    fireEvent.change(screen.getByLabelText('Hasta'), { target: { value: '09:00' } });
    expect(screen.getByText('«Hasta» va antes que «Desde».')).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText('Hasta'), { target: { value: '10:30' } });
    await waitFor(() => expect(urls.at(-1)).toContain('fecha=Otro+día&dia=2026-04-15&hora_desde=09:30&hora_hasta=10:30'));
    // Borrar lo filtrado lleva también el día y las horas: si no, borraría de más.
    await user.click(await screen.findByRole('button', { name: /Borrar esta 1/ }));
    expect(borrados).toEqual([
      { filtro: { tipos: [], marcos: [], activos: [], fecha: 'Otro día', dia: '2026-04-15', hora_desde: '09:30', hora_hasta: '10:30' } },
    ]);
    unmount();
    renderConMantine(panel());
    expect(await screen.findByLabelText('Desde')).toHaveValue('09:30');
  });

  it('muestra el estado vacío exacto cuando no hay notificaciones', async () => {
    globalThis.fetch = vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url.startsWith('/api/salud')) {
        return new Response(JSON.stringify(crearSalud({ activo: false, sano: false })), {
          status: 200,
        });
      }
      return new Response(JSON.stringify(crearRespNotif([])), { status: 200 });
    }) as typeof fetch;

    renderConMantine(
      <PanelNotificaciones persistirFiltros={false} ahoraMs={AHORA_FIJO_MS} />,
    );

    expect(
      await screen.findByText(
        'Todavía no hay notificaciones. Aquí aparecerán las que se envíen desde ahora.',
      ),
    ).toBeInTheDocument();
    expect(screen.getByTestId('notif-encabezado').textContent).toBe(
      '🔔 Historial de notificaciones (0)',
    );
  });
});
