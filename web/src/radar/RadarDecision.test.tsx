import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MantineProvider } from '@mantine/core';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { RadarResponse } from '../api/tipos';
import { RadarDecision } from './RadarDecision';
import { MarcoGlobalProvider, SelectorMarcoGlobal } from '../marco/MarcoGlobal';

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
    heatmap_estrategias_cols: ['E1_ORB', 'E2_VWAP', 'E3_ST'],
    heatmap_estrategias: [
      { Ticker: 'NVDA', E1_ORB: 'LONG', E2_VWAP: 'LONG', E3_ST: 'NEUTRAL' },
      { Ticker: 'AAPL', E1_ORB: 'SHORT', E2_VWAP: 'SHORT', E3_ST: 'SHORT' },
    ],
    heatmap_indicadores_cols: ['I1_EMA', 'I2_ADX'],
    heatmap_indicadores: [
      { Ticker: 'NVDA', I1_EMA: 'ALCISTA', I2_ADX: 'ALCISTA' },
      { Ticker: 'AAPL', I1_EMA: 'BAJISTA', I2_ADX: 'BAJISTA' },
    ],
    tickers_cache: ['AAPL'],
    gestion_riesgo_activa: true,
    permitir_fraccionadas: false,
    capital_cuenta: 25000,
    exposicion_max_pct: 50,
    capital_disponible: 20000,
    en_horario_regular: true,
    motivo_horario: '',
    limite_diario_alcanzado: false,
    limite_diario_motivos: [],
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
    fetchMock = vi.fn(async (url: string, init?: RequestInit) => {
      if (url === '/api/ajustes' && init?.method === 'PUT') {
        return jsonResponse({ guardado: true, claves: ['favoritos_ejecucion'], motor_avisado: true });
      }
      if ((url === '/api/cache-tickers' || url === '/api/radar/cache-tickers') && init?.method === 'PUT') {
        const body = JSON.parse(String(init.body)) as { tickers: string[] };
        return jsonResponse({ guardado: true, tickers: body.tickers, total: body.tickers.length });
      }
      if (url.startsWith('/api/posiciones/plan-radar')) {
        return jsonResponse({
          plan: {
            ticker: 'AAPL',
            direccion: 'SHORT',
            precio_entrada: 210,
            cantidad: 10,
            sl: 215,
            tp: 200,
            setup: 'RUPTURA',
            marco: '5m',
            veredicto: 'VENTA',
            confluencia: -8,
            entrada_ts: '2026-04-15T10:00:00-04:00',
          },
          capital_disponible: 20000,
          tope_exposicion: 12500,
        });
      }
      if (url === '/api/ajustes/marco' && init?.method === 'PUT') {
        const body = JSON.parse(String(init.body)) as { marco: string };
        return jsonResponse({ ok: true, marco: body.marco, cambiado: true, motor_avisado: true });
      }
      if (url === '/api/config') {
        return jsonResponse({ marco_activo: '5m', marcos_validos: [], ntfy_tema_configurado: false, config: { marco: '5m' } });
      }
      if (url === '/api/posiciones' && init?.method === 'POST') {
        return jsonResponse({ mensaje: '✅ Posición AAPL (SHORT) registrada.' });
      }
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

  it('no muestra filtros de búsqueda ni de veredicto que Streamlit no tenía', async () => {
    renderRadar();
    const tabla = await screen.findByRole('table', { name: 'Cuadro Detallado de Ejecución y Sizing' });
    expect(tabla).toHaveTextContent('AAPL');
    expect(screen.queryByLabelText('Buscar activo')).not.toBeInTheDocument();
    expect(screen.queryByLabelText('Filtrar por veredicto')).not.toBeInTheDocument();
  });

  it('sigue el ⏱️ Marco Temporal Global de la cabecera, lo guarda y lo recuerda', async () => {
    const user = userEvent.setup();
    render(
      <MantineProvider defaultColorScheme="dark" forceColorScheme="dark">
        <MarcoGlobalProvider>
          <SelectorMarcoGlobal />
          <RadarDecision />
        </MarcoGlobalProvider>
      </MantineProvider>,
    );
    await screen.findByText('Cuadro Detallado de Ejecución y Sizing');
    expect(screen.queryByLabelText('Marco temporal')).not.toBeInTheDocument();
    await user.click(within(screen.getByLabelText('Marco Temporal Global')).getByText('1h'));
    await waitFor(() => expect(fetchMock).toHaveBeenCalledWith('/api/radar/1h', expect.anything()));
    const put = fetchMock.mock.calls.find(([u, i]) => u === '/api/ajustes/marco' && i?.method === 'PUT');
    expect(JSON.parse(String(put![1].body))).toEqual({ marco: '1h' });
    expect(window.localStorage.getItem('warren.marco')).toBe('1h');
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

  it('muestra mapas de calor, permite editar favoritos, guardar caché y abrir registro rápido', async () => {
    const user = userEvent.setup();
    renderRadar();
    expect(await screen.findByText('Matriz de Votos de Estrategias')).toBeInTheDocument();
    expect(screen.getByText('Matriz de Salud de Indicadores')).toBeInTheDocument();
    expect(screen.getByRole('table', { name: 'Matriz de Votos de Estrategias' })).toHaveTextContent('▲ LONG');
    expect(screen.getByRole('table', { name: 'Matriz de Salud de Indicadores' })).toHaveTextContent('▼ BAJISTA');

    // Cargar favoritos desde caché
    await user.click(screen.getByRole('button', { name: 'Cargar favoritos desde caché' }));
    await waitFor(() => {
      const put = fetchMock.mock.calls.find(([u, i]) => u === '/api/ajustes' && i?.method === 'PUT');
      expect(put).toBeTruthy();
      expect(JSON.parse(String(put![1].body))).toEqual({ compartidos: { favoritos_ejecucion: ['AAPL'] } });
    });

    // Abrir registro rápido desde el tablero y enviar posición
    await user.click(screen.getByText('📌 Registrar posición rápida desde el tablero'));
    const btnTomar = await screen.findByRole('button', { name: /Tomar posición en AAPL/ });
    await user.click(btnTomar);
    expect(await screen.findByText(/Posición AAPL \(SHORT\) registrada/)).toBeInTheDocument();
  });

  it('guarda en caché solo los tickers visibles de la página actual del Cuadro Detallado', async () => {
    const filas15 = Array.from({ length: 15 }, (_, i) => ({
      Ticker: `TK${String(i + 1).padStart(2, '0')}`,
      Veredicto: 'COMPRA',
      ATR: 1 + i,
    }));
    fetchMock.mockImplementation(async (url: string, init?: RequestInit) => {
      if (url === '/api/cache-tickers' && init?.method === 'PUT') {
        const body = JSON.parse(String(init.body)) as { tickers: string[] };
        return jsonResponse({ guardado: true, tickers: body.tickers, total: body.tickers.length });
      }
      return jsonResponse(respuesta({ filas: filas15, favoritos: [] }));
    });
    const user = userEvent.setup();
    renderRadar();
    await screen.findAllByText('TK01');
    // Cambiar tamaño de página a 10
    await user.click(screen.getByRole('textbox', { name: 'Activos por página' }));
    await user.click(await screen.findByRole('option', { name: '10' }));
    await user.click(screen.getByRole('button', { name: 'Guardar en caché (Cuadro Detallado)' }));
    await waitFor(() => {
      const put = fetchMock.mock.calls.find(([u, i]) => u === '/api/cache-tickers' && i?.method === 'PUT');
      expect(put).toBeTruthy();
      expect(JSON.parse(String(put![1].body)).tickers).toHaveLength(10);
    });
    // La cantidad de filas por página queda persistida en localStorage
    expect(window.localStorage.getItem('warren.pag.cuadro detallado de ejecución y sizing')).toBe('10');
  });
});
