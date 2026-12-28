import { act, render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MantineProvider } from '@mantine/core';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { RadarResponse } from '../api/tipos';
import { estadoPeticiones } from '../replay/cargaReplay';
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
      { id: 'ATR', etiqueta: 'ATR', ayuda: 'Rango medio.', formato: '$%.2f', grupo: '📐 Precio y volumen' },
    ],
    filas: [
      { Ticker: 'NVDA', Veredicto: 'COMPRA', ATR: 3.456 },
      { Ticker: 'AAPL', Veredicto: 'VENTA', ATR: 1.2 },
    ],
    favoritos: ['NVDA'],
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

const arbol = (versionAjustes = 0) => (
  <MantineProvider defaultColorScheme="dark" forceColorScheme="dark">
    <RadarDecision versionAjustes={versionAjustes} />
  </MantineProvider>
);

function renderRadar() {
  return render(arbol());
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
      if (url.split('?')[0] === '/api/sectores') return jsonResponse({ sectores: { NVDA: 'Tecnología', AAPL: 'Salud' }, descargando: false });
      if (url === '/api/config') {
        return jsonResponse({ marco_activo: '5m', marcos_validos: [], ntfy_tema_configurado: false, config: { marco: '5m' } });
      }
      if (url === '/api/posiciones' && init?.method === 'POST') {
        return jsonResponse({ mensaje: '✅ Posición AAPL (SHORT) registrada.' });
      }
      const marco = decodeURIComponent(String(url).split('?')[0].split('/').pop() ?? '5m');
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
    expect(fetchMock).toHaveBeenCalledWith('/api/radar/5m?prob_despues=true&primeros=25', expect.anything());
  });

  it('el menú del Cuadro filtra y ordena por sector', async () => {
    const user = userEvent.setup();
    renderRadar();
    const filas = () =>
      within(screen.getByRole('table', { name: 'Cuadro Detallado de Ejecución y Sizing' }))
        .getAllByRole('row')
        .map((r) => /NVDA|AAPL/.exec(r.textContent ?? '')?.[0])
        .filter(Boolean);
    await screen.findByRole('table', { name: 'Cuadro Detallado de Ejecución y Sizing' });
    await user.click(screen.getByRole('button', { name: 'Filtros y ordenamiento (tab1_ejecucion)' }));
    // De la A a la Z: Salud (AAPL) antes que Tecnología (NVDA); al revés al cambiar el sentido.
    await user.click(screen.getByRole('textbox', { name: 'Columna de orden (tab1_ejecucion)' }));
    await user.click(await screen.findByRole('option', { name: 'Sector' }));
    await user.click(screen.getByRole('button', { name: 'Agregar orden (tab1_ejecucion)' }));
    await waitFor(() => expect(filas()).toEqual(['NVDA', 'AAPL']));
    await user.click(screen.getByText('↓ Sector'));
    await waitFor(() => expect(filas()).toEqual(['AAPL', 'NVDA']));
    await user.click(screen.getByRole('textbox', { name: 'Columna de filtro (tab1_ejecucion)' }));
    await user.click((await screen.findAllByRole('option', { name: 'Sector' })).at(-1)!);
    await user.click(screen.getByRole('textbox', { name: 'Valores filtro (tab1_ejecucion)' }));
    await user.click(await screen.findByRole('option', { name: 'Tecnología' }));
    await user.click(screen.getByRole('button', { name: 'Agregar filtro (tab1_ejecucion)' }));
    await waitFor(() => expect(filas()).toEqual(['NVDA']));
    expect(screen.getByText('🔎 Sector es Tecnología')).toBeInTheDocument();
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
    await waitFor(() => expect(fetchMock).toHaveBeenCalledWith('/api/radar/1h?prob_despues=true&visibles=NVDA%2CAAPL', expect.anything()));
    const put = fetchMock.mock.calls.find(([u, i]) => u === '/api/ajustes/marco' && i?.method === 'PUT');
    expect(JSON.parse(String(put![1].body))).toEqual({ marco: '1h' });
    expect(window.localStorage.getItem('warren.marco')).toBe('1h');
  });

  const conProb = (prob: string, pendiente: boolean) => {
    const r = respuesta();
    return respuesta({
      prob_pendiente: pendiente,
      columnas: [...r.columnas, { id: 'Prob_1R', etiqueta: 'Prob. Éxito', ayuda: '', formato: null }],
      filas: r.filas.map((f) => ({ ...f, Prob_1R: prob })),
    });
  };

  it('enseña los veredictos sin esperar a la Prob. Éxito, que llega después', async () => {
    let llegar: () => void = () => {};
    const segunda = new Promise<void>((ok) => (llegar = ok));
    fetchMock.mockImplementation(async (url: string) => {
      if (String(url).includes('prob_despues')) return jsonResponse(conProb('⏳ Calculando…', true));
      if (String(url).startsWith('/api/radar/5m')) await segunda;
      return jsonResponse(conProb('61% (N=22)', false));
    });
    renderRadar();
    const tabla = await screen.findByRole('table', { name: 'Cuadro Detallado de Ejecución y Sizing' });
    // Sin filtros ni orden, las filas van como en 📡 Activos en Radar.
    expect(within(tabla).getAllByRole('row').slice(1).map((f) => f.textContent?.slice(0, 4))).toEqual(['NVDA', 'AAPL']);
    expect(within(tabla).getAllByText('⏳ Calculando…')).toHaveLength(2);
    // Lo que tapa la pantalla mientras se carga ya no espera por la segunda lectura.
    expect(estadoPeticiones().enCurso).toBe(0);
    llegar();
    await waitFor(() => expect(within(tabla).getAllByText('61% (N=22)')).toHaveLength(2));
    expect(within(tabla).queryByText('⏳ Calculando…')).not.toBeInTheDocument();
  });

  it('calcula primero lo que se ve: tarjetas en «-» y mapa de calor en espera', async () => {
    let llegar: () => void = () => {};
    const todos = new Promise<void>((ok) => (llegar = ok));
    const parcial = respuesta({
      parcial: true,
      prob_pendiente: true,
      kpis: null,
      filas: [
        { Ticker: 'NVDA', Veredicto: 'COMPRA', ATR: 3.456 },
        { Ticker: 'AAPL', Veredicto: '⏳ Calculando…', ATR: null },
      ],
      heatmap_estrategias: [],
      heatmap_indicadores: [],
    });
    fetchMock.mockImplementation(async (url: string) => {
      if (String(url).includes('primeros=')) return jsonResponse(parcial);
      if (String(url).startsWith('/api/radar/5m')) {
        await todos;
        return jsonResponse(respuesta());
      }
      return jsonResponse({ config: {} });
    });
    renderRadar();
    const tabla = await screen.findByRole('table', { name: 'Cuadro Detallado de Ejecución y Sizing' });
    expect(within(tabla).getByText('COMPRA')).toBeInTheDocument();
    expect(within(tabla).getByText('⏳ Calculando…')).toBeInTheDocument();
    for (const t of ['🟢 Compras', '🔴 Ventas', 'Líder RVOL', 'Riesgo / op.']) {
      expect(screen.getByText(t).nextElementSibling ?? screen.getByText(t).parentElement).toHaveTextContent('-');
    }
    expect(screen.getByText('🗺️ Matriz de votos y salud (mapas de calor)')).toBeInTheDocument();
    expect(screen.queryByRole('table', { name: 'Matriz de Votos de Estrategias' })).not.toBeInTheDocument();
    expect(estadoPeticiones().enCurso).toBe(0);
    llegar();
    expect(await screen.findByText('NVDA 2.1x')).toBeInTheDocument();
    expect(screen.getByRole('table', { name: 'Matriz de Votos de Estrategias' })).toBeInTheDocument();
    expect(within(tabla).getByText('VENTA')).toBeInTheDocument();
  });

  it('si falla a medias vuelve lo último completo en vez de quedarse en «Calculando…»', async () => {
    const { rerender } = renderRadar();
    expect(await screen.findByText('NVDA 2.1x')).toBeInTheDocument();
    fetchMock.mockImplementation(async (url: string) => {
      if (String(url).includes('prob_despues')) return jsonResponse({ ...conProb('⏳ Calculando…', true), kpis: null });
      if (String(url).startsWith('/api/radar/5m')) throw new Error('Sin conexión');
      return jsonResponse({ config: {} });
    });
    rerender(arbol(1));
    expect(await screen.findByText('Sin conexión')).toBeInTheDocument();
    expect(screen.queryByText('⏳ Calculando…')).not.toBeInTheDocument();
    expect(screen.getByText('NVDA 2.1x')).toBeInTheDocument();
  });

  it('si la tabla ya está filtrada u ordenada, espera a tener todos los activos', async () => {
    window.localStorage.setItem('warren.tc.tab1_ejecucion', JSON.stringify({ ord: [{ col: 'ATR', dir: 'desc' }], flt: [] }));
    renderRadar();
    await screen.findByRole('table', { name: 'Cuadro Detallado de Ejecución y Sizing' });
    const pedidas = fetchMock.mock.calls.map(([u]) => String(u)).filter((u) => u.startsWith('/api/radar/5m'));
    expect(pedidas).toEqual(['/api/radar/5m?prob_despues=true']);
  });

  it('si la tabla se ordena por Prob. Éxito espera a tenerla', async () => {
    window.localStorage.setItem('warren.tc.tab1_ejecucion', JSON.stringify({ ord: [{ col: 'Prob_1R', dir: 'desc' }], flt: [] }));
    fetchMock.mockImplementation(async () => jsonResponse(conProb('61% (N=22)', false)));
    renderRadar();
    await screen.findByRole('table', { name: 'Cuadro Detallado de Ejecución y Sizing' });
    expect(fetchMock.mock.calls.some(([u]) => String(u).includes('prob_despues'))).toBe(false);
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

  it('al borrar una posición deja de ofrecer sumarle, aunque hubiera una recarga a medias', async () => {
    const user = userEvent.setup();
    const pos = { id: 'p1', ticker: 'AAPL', direccion: 'VENTA', ficticia: false, cantidad: 33.98, precio_entrada: 57.9, partes: 1, en_curso_texto: '', siguiente: null };
    const base = fetchMock.getMockImplementation() as (u: string, i?: RequestInit) => Promise<Response>;
    let abiertas: unknown[] = [pos];
    let soltar: (() => void) | null = null;
    let retener = false;
    fetchMock.mockImplementation(async (u: string, i?: RequestInit) => {
      if (!String(u).startsWith('/api/radar/')) return base(u, i);
      const cuerpo = { ...((await (await base(u, i)).json()) as object), posiciones_basico: abiertas };
      if (retener) {
        retener = false;
        await new Promise<void>((r) => (soltar = r));
      }
      return jsonResponse(cuerpo as never);
    });
    renderRadar();
    await user.click(await screen.findByText('📌 Registrar posición rápida desde el tablero'));
    expect(await screen.findByLabelText(/Sumar a la que tengo \(33\.98/)).toBeInTheDocument();
    // Una recarga ya pedida trae todavía la posición; entonces la borras en «Posiciones y Diario».
    retener = true;
    act(() => void window.dispatchEvent(new Event('warren:posiciones-cambiadas')));
    await waitFor(() => expect(soltar).not.toBeNull());
    abiertas = [];
    act(() => void window.dispatchEvent(new Event('warren:posiciones-cambiadas')));
    await waitFor(() => expect(screen.queryByLabelText(/Sumar a la que tengo/)).toBeNull());
    await act(async () => soltar?.());
    expect(screen.queryByLabelText(/Sumar a la que tengo/)).toBeNull();
  });

  it('elige las columnas de las dos tablas al momento, por grupo o una a una, y pliega cada tabla', async () => {
    const user = userEvent.setup();
    const base = respuesta();
    const columnas = [...base.columnas, { id: 'RVOL', etiqueta: 'RVOL', ayuda: 'Volumen relativo.', formato: '%.2f', grupo: '📐 Precio y volumen' }];
    const previo = fetchMock.getMockImplementation()!;
    fetchMock.mockImplementation(async (url: string, init?: RequestInit) =>
      url.startsWith('/api/radar/') ? jsonResponse(respuesta({ columnas })) : previo(url, init),
    );
    const { unmount } = renderRadar();
    const cuadro = () => screen.getByRole('table', { name: /Cuadro Detallado/ });
    const favoritos = () => screen.getByRole('table', { name: 'Favoritos' });
    const cabeceras = (t: HTMLElement) => within(t).getAllByRole('columnheader').map((h) => h.textContent);
    await screen.findByRole('table', { name: 'Favoritos' });
    await user.click(screen.getByRole('button', { name: 'Columnas de las tablas del Radar' }));
    const grupo = await screen.findByRole('checkbox', { name: '📐 Precio y volumen' });
    expect(grupo).toBeChecked();
    // El Ticker y el Veredicto no se pueden quitar.
    expect(screen.getAllByRole('checkbox')).toHaveLength(3);

    await user.click(screen.getByRole('checkbox', { name: 'ATR' }));
    for (const t of [cuadro(), favoritos()]) {
      expect(cabeceras(t).join()).not.toContain('ATR');
      expect(cabeceras(t).join()).toContain('RVOL');
    }
    expect(screen.getByRole('button', { name: 'Columnas de las tablas del Radar' })).toHaveTextContent('(1 oculta)');
    await user.click(grupo); // A medias: el primer toque las enseña todas.
    expect(cabeceras(cuadro()).join()).toContain('ATR');
    await user.click(grupo);
    expect(cabeceras(cuadro())).toHaveLength(2);
    await waitFor(() => {
      const puts = fetchMock.mock.calls.filter(([u, i]) => u === '/api/ajustes' && i?.method === 'PUT');
      expect(JSON.parse(String(puts.at(-1)?.[1].body ?? '{}')).compartidos).toEqual({ radar_vista: { ocultas: ['ATR', 'RVOL'], plegadas: [] } });
    });
    await user.click(screen.getByRole('button', { name: 'Mostrar todas' }));

    // Plegar el Cuadro deja el botón en Favoritos, y se recuerda.
    await user.click(screen.getByRole('button', { name: /^Cuadro Detallado/ }));
    expect(screen.queryByRole('table', { name: /Cuadro Detallado/ })).toBeNull();
    expect(screen.getByRole('button', { name: 'Columnas de las tablas del Radar' })).toBeInTheDocument();
    unmount();
    renderRadar();
    await screen.findByRole('table', { name: 'Favoritos' });
    expect(screen.queryByRole('table', { name: /Cuadro Detallado/ })).toBeNull();
    await user.click(screen.getByRole('button', { name: /^⭐ Favoritos/ }));
    expect(screen.queryByRole('table', { name: 'Favoritos' })).toBeNull();
  });

  it('los mapas de calor se filtran por sector', async () => {
    const user = userEvent.setup();
    renderRadar();
    const matriz = () => screen.getByRole('table', { name: 'Matriz de Votos de Estrategias' });
    await screen.findByText('Matriz de Votos de Estrategias');
    expect(matriz()).toHaveTextContent('AAPL');
    await user.click(screen.getByRole('button', { name: 'Filtros y ordenamiento (mapas_calor)' }));
    await user.click(screen.getByRole('textbox', { name: 'Columna de filtro (mapas_calor)' }));
    const columnas = (await screen.findAllByRole('option')).map((o) => o.textContent);
    expect(columnas).toEqual(expect.arrayContaining(['Favorito', 'Métricas en gris', 'Combinación de colores', 'E1_ORB', 'I2_ADX']));
    await user.click(screen.getByRole('option', { name: 'Sector' }));
    await user.click(screen.getByRole('textbox', { name: 'Valores filtro (mapas_calor)' }));
    await user.click(await screen.findByRole('option', { name: 'Tecnología' }));
    await user.click(screen.getByRole('button', { name: 'Agregar filtro (mapas_calor)' }));
    await waitFor(() => expect(matriz()).toHaveTextContent('NVDA'));
    expect(matriz()).not.toHaveTextContent('AAPL');
    await waitFor(() => {
      const puts = fetchMock.mock.calls.filter(([u, i]) => u === '/api/ajustes' && i?.method === 'PUT');
      expect(JSON.parse(String(puts.at(-1)?.[1].body ?? '{}')).compartidos).toEqual({ tc_mapas_calor: { ord: [], flt: [{ col: 'Sector', op: 'es', val: ['Tecnología'] }] } });
    });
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

  it('al recargar sigue en la misma página del Cuadro y adelanta sus activos', async () => {
    window.localStorage.setItem('warren.pag.cuadro detallado de ejecución y sizing', '10');
    let n = 25;
    fetchMock.mockImplementation(async () =>
      jsonResponse(
        respuesta({
          filas: Array.from({ length: n }, (_, i) => ({ Ticker: `TK${String(i + 1).padStart(2, '0')}`, Veredicto: 'COMPRA', ATR: 1 })),
          favoritos: [],
        }),
      ),
    );
    const cuadro = () => screen.getByRole('table', { name: 'Cuadro Detallado de Ejecución y Sizing' });
    const user = userEvent.setup();
    const primera = renderRadar();
    await screen.findAllByText('TK01');
    await user.click(screen.getByRole('button', { name: '3' }));
    expect(cuadro()).toHaveTextContent('TK21');
    primera.unmount();

    fetchMock.mockClear();
    const segunda = renderRadar();
    await waitFor(() => expect(cuadro()).toHaveTextContent('TK21'));
    expect(cuadro()).not.toHaveTextContent('TK01');
    const pedida = String(fetchMock.mock.calls.find(([u]) => String(u).startsWith('/api/radar/5m'))![0]);
    expect(decodeURIComponent(pedida)).toContain('visibles=TK21,TK22,TK23,TK24,TK25');
    segunda.unmount();

    // Con menos páginas se ve la última, no una vacía.
    n = 15;
    renderRadar();
    await waitFor(() => expect(cuadro()).toHaveTextContent('TK11'));
  });
});
