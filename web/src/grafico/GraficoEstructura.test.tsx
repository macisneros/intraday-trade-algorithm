import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MantineProvider } from '@mantine/core';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { act } from 'react';
import { GraficoEstructura } from './GraficoEstructura';
import { verBarridoEnGrafico } from './pedirBarrido';
import { ModoInterfazProvider } from '../modo/ModoInterfaz';

vi.mock('../api/useEventosWs', () => ({ useEventosWs: () => 'conectado' }));
// El gráfico real necesita un lienzo (canvas) que el entorno de pruebas no tiene.
vi.mock('./GraficoVelas', () => ({
  GraficoVelas: ({ datos, vivo }: { datos: { ticker: string; marco: string }; vivo?: { close: number } | null }) => (
    <div data-testid="grafico">{`${datos.ticker} ${datos.marco}${vivo ? ` en vivo ${vivo.close}` : ''}`}</div>
  ),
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
      if (url === '/api/sectores') return json({ sectores: { NVDA: 'Tecnología' }, descargando: false });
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

  it('deja elegir los activos por sector', async () => {
    const user = userEvent.setup();
    render(
      <MantineProvider forceColorScheme="dark">
        <GraficoEstructura />
      </MantineProvider>,
    );
    expect(await screen.findByTestId('grafico')).toHaveTextContent('AAPL 5m');
    await user.click(screen.getByText('⚙️ Opciones'));
    await user.click(screen.getByText('Por sector'));
    expect(await screen.findByText('Selecciona uno o más sectores.')).toBeInTheDocument();
    await user.click(screen.getByRole('textbox', { name: 'Sectores del gráfico' }));
    expect(await screen.findByRole('option', { name: 'Sin sector (1)' })).toBeInTheDocument();
    await user.click(screen.getByRole('option', { name: 'Tecnología (1)' }));
    await waitFor(() => expect(screen.getByTestId('grafico')).toHaveTextContent('NVDA 5m'));
  });

  it('abre el barrido pedido desde el Radar y lo deja puesto en los demás activos', async () => {
    const barridos: string[] = [];
    fetchMock.mockImplementation(async (url: string) => {
      if (url.startsWith('/api/radar/')) return json({ ...RADAR, favoritos: ['AAPL'] });
      const f = /\/api\/grafico\/([^/]+)\/([^/?]+)\/(fantasma|barrido)/.exec(url);
      if (f?.[3] === 'barrido') {
        barridos.push(`${f[1]} ${url.split('?')[1] ?? 'automático'}`);
        return json({
          disponible: true, motivo: '', ticker: f[1], marco: '5m', time: 1, horario: '10:30–10:35', precio_actual: 100, prob_fuera: 0.01, paso: 0.2,
          tramos: [{ veredicto: 'VENTA', desde: 98, hasta: 102, prob: 0.99, conf_min: -8, conf_max: -8 }],
          puntos: [98, 102].map((precio) => ({ precio, veredicto: 'VENTA', confluencia: -8, falta_confirmar: false })),
        });
      }
      if (f) {
        return json({
          disponible: true, motivo: '', ticker: f[1], marco: '5m', time: 1, horario: '10:30–10:35', en_vivo: true, open: 100, high: 101, low: 99, close: 100,
          cierre: 100, ultimo_cierre: 100, atr: 1, veredicto: 'ESPERAR / NEUTRAL', confluencia: 1, falta_confirmar: false, sl: null, tp: null, veredicto_actual: '',
          confluencia_actual: null, abajo: null, antiguedad_seg: 1, resumen_fila: {}, espacio_usd: null, r_espacio: null,
        });
      }
      const m = /\/api\/grafico\/([^/]+)\/([^?]+)/.exec(url);
      if (m) return json(grafico(decodeURIComponent(m[1]), decodeURIComponent(m[2])));
      return json({});
    });
    // Sin montar y con «Favoritos» elegido, donde NVDA no está.
    window.localStorage.setItem('warren.grafico', JSON.stringify({ modo: 'Favoritos', ticker: 'AAPL' }));
    verBarridoEnGrafico('NVDA');
    const user = userEvent.setup();
    const elegir = async (tk: string) => {
      await user.click(screen.getAllByLabelText('Selecciona el Activo:')[0]);
      await user.click(await screen.findByRole('option', { name: tk, hidden: true }));
    };
    render(
      <MantineProvider forceColorScheme="dark">
        <GraficoEstructura />
      </MantineProvider>,
    );
    await waitFor(() => expect(barridos).toEqual(['NVDA automático']));
    expect(screen.getByTestId('grafico')).toHaveTextContent('NVDA 5m');
    // Ya montado, y otro activo.
    act(() => verBarridoEnGrafico('AAPL'));
    await waitFor(() => expect(barridos).toEqual(['NVDA automático', 'AAPL automático']));
    await waitFor(() => expect(screen.getByLabelText('Hasta (barrido)')).toHaveValue('$102'));
    // Al elegir otro activo a mano, el barrido sigue puesto y se calcula solo.
    await elegir('NVDA');
    await waitFor(() => expect(barridos).toHaveLength(3));
    expect(barridos[2]).toBe('NVDA automático');
    // Quitado con su botón, el siguiente activo ya no lo lleva.
    await user.click(await screen.findByRole('button', { name: '📏 Barrido' }));
    await elegir('AAPL');
    await waitFor(() => expect(screen.getByTestId('grafico')).toHaveTextContent('AAPL 5m'));
    expect(await screen.findByRole('button', { name: '📏 Barrido' })).toHaveAttribute('aria-expanded', 'false');
    expect(barridos).toHaveLength(3);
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

  it('en el modo básico el precio en vivo está siempre puesto, sin casilla', async () => {
    // El entorno de pruebas no calcula posiciones: sin esto, el gráfico cuenta como oculto y no pide el precio.
    const visible = vi.spyOn(HTMLElement.prototype, 'offsetParent', 'get').mockReturnValue(document.body);
    window.localStorage.setItem('warren.modo', 'Básico');
    fetchMock.mockImplementation(async (url: string) => {
      if (url.startsWith('/api/config')) return json({ config: { modo_interfaz: 'Básico' } });
      if (url.startsWith('/api/radar/')) return json({ ...RADAR, basico_filas: RADAR.filas });
      if (url.includes('/fantasma'))
        return json({
          disponible: true, motivo: '', ticker: 'AAPL', marco: '5m', time: 600, horario: '10:05–10:10', en_vivo: true, antiguedad_seg: 1,
          open: 10, high: 12, low: 9, close: 11.5, abajo: null, resumen_fila: {},
        });
      if (url.startsWith('/api/grafico/AAPL/5m')) return json({ ...grafico('AAPL', '5m'), velas: [{ time: 300, open: 9, high: 10, low: 8, close: 10, volume: 1 }] });
      return json({});
    });
    render(
      <MantineProvider forceColorScheme="dark">
        <ModoInterfazProvider>
          <GraficoEstructura />
        </ModoInterfazProvider>
      </MantineProvider>,
    );
    await waitFor(() => expect(screen.getByTestId('grafico')).toHaveTextContent('AAPL 5m en vivo 11.5'));
    expect(screen.getByText('● En vivo')).toBeInTheDocument();
    expect(screen.queryByLabelText('Precio en vivo')).not.toBeInTheDocument();
    visible.mockRestore();
  });
});
