import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MantineProvider } from '@mantine/core';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { RadarResponse } from '../api/tipos';
import { RadarDecision } from './RadarDecision';

class WsSilencioso {
  static readonly CONNECTING = 0;
  static readonly OPEN = 1;
  readyState = 0;
  onopen = null;
  onmessage = null;
  onerror = null;
  onclose = null;
  close() {}
}

function respuesta(overrides: Partial<RadarResponse> = {}): RadarResponse {
  return {
    disponible: true,
    marco: '5m',
    motivo: '',
    marco_interfaz: '5m',
    origen: 'motor',
    motor_activo: true,
    datos_id: 'paq-1',
    descargado_en: 1_776_000_000,
    kpis: {
      marco: '5m',
      compras: 1,
      ventas: 1,
      compras_desacelerando: 1,
      ventas_desacelerando: 0,
      lider_rvol: 'NVDA',
      rvol_top: 2.14,
      gestion_riesgo_activa: true,
      riesgo_por_op: 125,
      riesgo_delta: '1 act · $125 (0.5%)',
      riesgo_alto: false,
    },
    columnas: [
      { id: 'Ticker', etiqueta: 'Ticker', ayuda: 'Símbolo del activo.', formato: null },
      { id: 'Veredicto', etiqueta: 'Veredicto', ayuda: 'Decisión final.', formato: null },
      { id: 'ATR', etiqueta: 'ATR', ayuda: 'Rango medio.', formato: '$%.2f' },
    ],
    filas: [
      { Ticker: 'NVDA', Veredicto: 'COMPRA', ATR: 3.456 },
      { Ticker: 'AAPL', Veredicto: 'VENTA', ATR: 1.2 },
    ],
    favoritos: ['NVDA'],
    mostrar_favoritos: true,
    mostrar_cuadro: true,
    umbral_espacio_pct: 50,
    umbral_espacio_atr: 1.5,
    aviso_capital: null,
    posiciones_en_radar: '📌 Posiciones abiertas en este radar: NVDA (LONG · +0.50R)',
    ...overrides,
  };
}

function jsonResponse(cuerpo: unknown): Response {
  return new Response(JSON.stringify(cuerpo), {
    status: 200,
    headers: { 'Content-Type': 'application/json' },
  });
}

function renderRadar() {
  return render(
    <MantineProvider defaultColorScheme="dark" forceColorScheme="dark">
      <RadarDecision />
    </MantineProvider>,
  );
}

describe('RadarDecision', () => {
  let fetchMock: ReturnType<typeof vi.fn>;

  beforeEach(() => {
    window.localStorage.clear();
    vi.stubGlobal('WebSocket', WsSilencioso);
    fetchMock = vi.fn(async (url: string) => {
      const marco = decodeURIComponent(String(url).split('/').pop() ?? '5m');
      return jsonResponse(respuesta({ marco, kpis: { ...respuesta().kpis!, marco } }));
    });
    vi.stubGlobal('fetch', fetchMock);
  });

  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it('muestra KPIs, favoritos y el cuadro con colores y formatos', async () => {
    renderRadar();
    expect(await screen.findByText('Cuadro Detallado de Ejecución y Sizing')).toBeInTheDocument();
    expect(screen.getByText('⭐ Favoritos')).toBeInTheDocument();
    expect(screen.getByText('1 desacelerando')).toBeInTheDocument();
    expect(screen.getByText('NVDA 2.1x')).toBeInTheDocument();
    expect(screen.getByText('$125.00')).toBeInTheDocument();
    expect(screen.getByText(/Posiciones abiertas en este radar/)).toBeInTheDocument();
    const tabla = screen.getByRole('table', { name: 'Cuadro Detallado de Ejecución y Sizing' });
    expect(tabla).toHaveTextContent('$3.46');
    const celdaCompra = screen.getAllByText('COMPRA')[0];
    expect(celdaCompra).toHaveStyle({ backgroundColor: '#00c853' });
    expect(fetchMock).toHaveBeenCalledWith('/api/radar/5m', expect.anything());
  });

  it('filtra por veredicto y por activo', async () => {
    const user = userEvent.setup();
    renderRadar();
    const tabla = await screen.findByRole('table', { name: 'Cuadro Detallado de Ejecución y Sizing' });
    expect(tabla).toHaveTextContent('AAPL');
    await user.click(screen.getByText('Compras'));
    await waitFor(() => expect(tabla).not.toHaveTextContent('AAPL'));
    await user.click(screen.getByText('Todos'));
    await user.type(screen.getByLabelText('Buscar activo'), 'zzz');
    expect(await screen.findByText(/Ningún activo cumple los filtros/)).toBeInTheDocument();
  });

  it('cambia de marco y lo recuerda', async () => {
    const user = userEvent.setup();
    renderRadar();
    await screen.findByText('Cuadro Detallado de Ejecución y Sizing');
    await user.click(screen.getByText('1h'));
    await waitFor(() => expect(fetchMock).toHaveBeenCalledWith('/api/radar/1h', expect.anything()));
    expect(window.localStorage.getItem('warren.radar.marco')).toBe('1h');
  });

  it('explica cuando el marco no está disponible', async () => {
    fetchMock.mockImplementation(async () =>
      jsonResponse(
        respuesta({
          disponible: false,
          motivo: 'El motor aún no ha publicado velas.',
          kpis: null,
          filas: [],
          columnas: [],
        }),
      ),
    );
    renderRadar();
    expect(await screen.findByText('El motor aún no ha publicado velas.')).toBeInTheDocument();
  });
});
