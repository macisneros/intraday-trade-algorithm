import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MantineProvider } from '@mantine/core';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { GraficoEstructura } from './GraficoEstructura';

vi.mock('../api/useEventosWs', () => ({ useEventosWs: () => 'conectado' }));
// El gráfico real necesita un lienzo (canvas) que el entorno de pruebas no tiene.
vi.mock('./GraficoVelas', () => ({
  GraficoVelas: ({ datos }: { datos: { ticker: string; marco: string } }) => <div data-testid="grafico">{`${datos.ticker} ${datos.marco}`}</div>,
}));

const RADAR = {
  disponible: true, marco: '5m', motivo: '', favoritos: ['NVDA'], umbral_espacio_pct: 50, umbral_espacio_atr: 1.5,
  columnas: [
    { id: 'Ticker', etiqueta: 'Ticker', ayuda: '', formato: null },
    { id: 'Veredicto', etiqueta: 'Veredicto', ayuda: '', formato: null },
    { id: 'RVOL', etiqueta: 'RVOL', ayuda: '', formato: '%.2f' },
  ],
  filas: [
    { Ticker: 'AAPL', Veredicto: 'COMPRA', RVOL: 1.5 },
    { Ticker: 'NVDA', Veredicto: 'VENTA', RVOL: 2.25 },
  ],
};

function grafico(ticker: string, marco: string) {
  return {
    disponible: true, motivo: '', ticker, marco, es_swing: false, datos_id: 'x', velas: [], series: {}, squeeze_on: [],
    orb_high: null, orb_low: null, niveles_clave: [], niveles_htf: [], niveles_htf_disponible: true, perfil: null,
    posiciones: [], ultimo_cierre: 1, ultima_alcista: true, cierre_vela_ms: null,
  };
}

function json(c: unknown) {
  return new Response(JSON.stringify(c), { status: 200, headers: { 'Content-Type': 'application/json' } });
}

describe('GraficoEstructura', () => {
  let fetchMock: ReturnType<typeof vi.fn>;
  beforeEach(() => {
    window.localStorage.clear();
    fetchMock = vi.fn(async (url: string) => {
      if (url.startsWith('/api/radar/')) return json(RADAR);
      const m = /\/api\/grafico\/([^/]+)\/([^?]+)/.exec(url);
      if (m) return json(grafico(decodeURIComponent(m[1]), decodeURIComponent(m[2])));
      return json({});
    });
    vi.stubGlobal('fetch', fetchMock);
  });
  afterEach(() => vi.unstubAllGlobals());

  it('grafica el primer activo, muestra su resumen y cambia a Favoritos', async () => {
    const user = userEvent.setup();
    render(
      <MantineProvider forceColorScheme="dark">
        <GraficoEstructura />
      </MantineProvider>,
    );
    expect(await screen.findByTestId('grafico')).toHaveTextContent('AAPL 5m');
    expect(screen.getByText('1.50')).toBeInTheDocument();
    await user.click(screen.getByText('⚙️ Opciones'));
    await user.click(screen.getByText('Favoritos'));
    await waitFor(() => expect(screen.getByTestId('grafico')).toHaveTextContent('NVDA 5m'));
    expect(screen.getByText('2.25')).toBeInTheDocument();
  });

  it('pide el perfil de volumen al marcar la casilla y lo recuerda', async () => {
    const user = userEvent.setup();
    render(
      <MantineProvider forceColorScheme="dark">
        <GraficoEstructura />
      </MantineProvider>,
    );
    await screen.findByTestId('grafico');
    await user.click(screen.getByText('⚙️ Opciones'));
    await user.click(screen.getByLabelText('📊 Perfil de volumen'));
    await waitFor(() => expect(fetchMock.mock.calls.some(([u]) => String(u).includes('perfil_volumen=true'))).toBe(true));
    expect(JSON.parse(window.localStorage.getItem('warren.grafico') ?? '{}').perfil).toBe(true);
  });
});
