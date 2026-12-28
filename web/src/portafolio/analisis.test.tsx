import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MantineProvider } from '@mantine/core';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { agrupar, marcas, separar } from './mapa';
import { DEFECTO, leerPrefs, prefsEfectivas } from './optimizar';
import { Portafolio } from './Portafolio';
import { ResultadoOptimizacion } from './ResultadoOptimizacion';
import type { OptimizacionResponse } from '../api/tipos';

vi.mock('../api/useEventosWs', () => ({ useEventosWs: () => 'conectado' }));

const fila = (Ticker: string, Sector: string) => ({ Ticker, Sector, Veredicto: 'COMPRA', Confluencia: 5 });
const PORTAFOLIO = {
  disponible: true, motivo: '', direccion: 'Solo compras', marco: '1D', marco_interfaz: '1D', max_por_sector: 1,
  incluir_indices: false, gestion_riesgo_activa: false, capital: 1000, n_sectores_total: 11,
  resumen: { n_activos: 2, sectores_cubiertos: ['Tecnología', 'Energía'] },
  columnas: ['Ticker', 'Sector'], filas: [fila('NVDA', 'Tecnología'), fila('XOM', 'Energía')],
  descartados: [{ ...fila('AMD', 'Tecnología'), Motivo: 'Ya hay 1 de Tecnología que se mueve menos como el resto' }],
  radar_por_sector: [],
};
const PERIODO = { avisos: [], dias: 252, desde: '2025-12-20', hasta: '2026-12-22' };
const medidas = { 'Rend. anual': 20, Volatilidad: 12, Sharpe: 1.3, 'Caída máx.': -6, Diversificación: 1.4, 'Rend. no visto': 2, 'Sharpe no visto': 0.4 };
const anual = (clave: string, v: number) => ({ clave, 'Ganancia al año': v, 'Ganancia total': v * 3, Beta: 1 });
const RESPUESTAS: Record<string, unknown> = {
  comparar: {
    ...PERIODO, sin_margen: null, dias_no_vistos: 76, frontera: [{ x: 11, y: 15 }, { x: 20, y: 30 }], activos: [{ ticker: 'NVDA', x: 90, y: 150 }, { ticker: 'XOM', x: 12, y: 21 }],
    filas: [{ clave: 'sharpe', ...medidas, pesos: { NVDA: 62.5, XOM: 37.5 } }, { clave: 'iguales', ...medidas, Volatilidad: 18, pesos: { NVDA: 50, XOM: 50 } }],
  },
  prueba: {
    ...PERIODO, filas: [anual('optimo', 12), anual('iguales', 15), anual('spy', 10)], fechas: ['2024-12-30', '2024-12-31', '2025-01-02'],
    curvas: { optimo: [0, 1, 3], iguales: [0, 2, 4], spy: [0, 1, 2] }, caidas: { optimo: [0, 0, 0], iguales: [0, 0, 0], spy: [0, -1, 0] },
    meses: 2, meses_ganados: 1, cambios: 4, activos: ['NVDA', 'XOM'], ventas: [],
  },
  radiografia: {
    ...PERIODO,
    filas: [{ Ticker: 'NVDA', Sector: 'Tecnología', Dirección: 'Compra', Beta: 2.1, 'Movido por el mercado': 50, Volatilidad: 50 }, { Ticker: 'XOM', Sector: 'Energía', Dirección: 'Compra', Beta: 0.4, 'Movido por el mercado': 10, Volatilidad: 25 }],
    resumen: [{ clave: 'optimo', Beta: 0.9, 'Si el SPY cae 10 %': -9 }, { clave: 'iguales', Beta: 1.25, 'Si el SPY cae 10 %': -12.5 }],
    grupos: [{ tickers: ['NVDA', 'XOM'], sectores: ['Tecnología', 'Energía'], correlacion: 0.71 }],
    correlaciones: { tickers: ['NVDA', 'XOM'], valores: [[1, 0.71], [0.71, 1]] },
  },
  solvencia: { solvencia: { NVDA: { z: 12.5, zona: '🟢 Segura', ejercicio: '2026-01-31' }, XOM: { z: 1.2, zona: '🔴 Riesgo alto', ejercicio: '2025-12-31' } } },
  candidatos: {
    ...PERIODO, volatilidad: 21.4, hay_actual: false, quitar: [{ Ticker: 'NVDA', Sector: 'Tecnología', 'Al quitarlo': '🛡️ Baja bastante el riesgo', 'Cambio de volatilidad': -3.2, 'Correlación con el resto': 0.44 }],
    filas: [{ Ticker: 'KO', Sector: 'Consumo básico', 'Qué aporta': '🛡️ Baja bastante el riesgo', 'Cambio de volatilidad': -2.1 }, { Ticker: 'AMD', Sector: 'Tecnología', 'Qué aporta': '➖ No baja el riesgo', 'Cambio de volatilidad': 1.4 }],
  },
};
const json = (c: unknown, status = 200) => new Response(JSON.stringify(c), { status, headers: { 'Content-Type': 'application/json' } });

describe('Lo elegido en ⚖️ Optimizar', () => {
  it('un número guardado fuera de los límites vuelve al límite', () => {
    window.localStorage.setItem('warren.optimizar', JSON.stringify({ tasa_libre: 60, peso_max: 0, peso_min: 5 }));
    expect(leerPrefs()).toMatchObject({ tasa_libre: 50, peso_max: 1, peso_min: 5 });
    window.localStorage.removeItem('warren.optimizar');
  });

  it('los límites de peso no pasan de lo que cabe con los activos que hay, y lo elegido vuelve si cambian', () => {
    const con = (sectores: string[], p: object) => {
      const { peso_min, peso_max, max_sector } = prefsEfectivas({ ...DEFECTO, ...p }, { gestion_riesgo_activa: true, filas: sectores.map((Sector, i) => ({ Ticker: `T${i}`, Sector })) });
      return [peso_min, peso_max, max_sector];
    };
    const sectores18 = Array.from({ length: 18 }, (_, i) => `S${i % 14}`);
    const elegido = { peso_min: 19, peso_max: 100, max_sector: 100 };
    expect(con(sectores18, elegido)).toEqual([5.55, 100, 100]);
    expect(con(['A', 'B', 'C'], elegido)).toEqual([19, 100, 100]);
    expect(con(sectores18, { peso_min: 2, peso_max: 3, max_sector: 100 })).toEqual([2, 5.56, 100]);
    // Dos sectores: alguno tiene que llevar la mitad. Los que no tienen sector no son un grupo.
    expect(con(['A', 'A', 'B', 'B'], { max_sector: 10 })).toEqual([0, 40, 50]);
    expect(con(Array(4).fill('Sin sector'), { max_sector: 10 })).toEqual([0, 40, 25]);
    // Tres de un sector con un mínimo del 20 % ya suman 60 %.
    expect(con(['A', 'A', 'A', 'B', 'C'], { peso_min: 20, max_sector: 30 })).toEqual([20, 40, 60]);
  });
});

describe('⚖️ Cuánto poner en cada activo', () => {
  it('avisa si el objetivo pone casi todo en un activo, menos en los guardados', () => {
    const r = (pesos: number[]) => ({
      columnas: ['Ticker', 'Peso óptimo'], filas: pesos.map((p, i) => ({ Ticker: ['LLY', 'PG'][i], 'Peso óptimo': p })),
      comparacion: [{ Reparto: '⚖️ Óptimo' }], prueba: null, avisos: [], sin_margen: null, dias: 0, desde: '', hasta: '',
    }) as unknown as OptimizacionResponse;
    const pinta = (pesos: number[], guardado = false) => (
      <MantineProvider forceColorScheme="dark">
        <ResultadoOptimizacion r={r(pesos)} ahora={null} seguimiento={guardado ? () => null : undefined} />
      </MantineProvider>
    );
    const { rerender } = render(pinta([100, 0]));
    expect(screen.getByText(/El objetivo elegido pone todo en/)).toHaveTextContent('LLY');
    rerender(pinta([92, 8]));
    expect(screen.getByText(/pone casi todo en/)).toBeInTheDocument();
    rerender(pinta([60, 40]));
    expect(screen.queryByText(/El objetivo elegido pone/)).toBeNull();
    rerender(pinta([100, 0], true));
    expect(screen.queryByText(/El objetivo elegido pone/)).toBeNull();
  });
});

describe('Análisis del portafolio', () => {
  let fetchMock: ReturnType<typeof vi.fn>;
  const pedidos = (ruta: string) => fetchMock.mock.calls.filter(([u]) => u === `/api/portafolio/${ruta}`).map(([, i]) => JSON.parse(String((i as RequestInit).body)));
  const pintar = () =>
    render(
      <MantineProvider forceColorScheme="dark">
        <Portafolio />
      </MantineProvider>,
    );
  beforeEach(() => {
    window.localStorage.clear();
    fetchMock = vi.fn(async (url: string) => {
      const r = RESPUESTAS[url.replace('/api/portafolio/', '')];
      if (r) return json(r);
      if (url.startsWith('/api/portafolio/capturas')) return json({ total: 0, desde: 0, capturas: [] });
      return url.startsWith('/api/portafolio?') ? json(PORTAFOLIO) : json({}, 404);
    });
    vi.stubGlobal('fetch', fetchMock);
  });
  afterEach(() => vi.unstubAllGlobals());

  it('compara los métodos solo al abrir la sección, con su número en el mapa y sus pesos', async () => {
    const user = userEvent.setup();
    pintar();
    const seccion = await screen.findByText('📊 Comparar métodos');
    expect(pedidos('comparar')).toHaveLength(0);
    await user.click(seccion);
    expect(await screen.findByRole('img', { name: /Mapa de volatilidad/ })).toBeInTheDocument();
    // El que se sale del dibujo queda en el borde, con sus cifras.
    expect(screen.getByText(/^NVDA: rendimiento .* % · volatilidad .* %$/)).toBeInTheDocument();
    expect(screen.getByText(/un activo que queda más allá del mapa/)).toBeInTheDocument();
    await user.click(screen.getByText('Ver los pesos de cada método ▾'));
    expect(screen.getByText('62.5 %')).toBeInTheDocument();
    expect(pedidos('comparar')).toHaveLength(1);
  });

  it('la prueba histórica dice quién ganó y se repite al cambiar cada cuánto se ajusta', async () => {
    const user = userEvent.setup();
    pintar();
    await user.click(await screen.findByText('🧪 Prueba histórica contra el SPY'));
    expect(await screen.findByText(/Ganó más que el SPY pero no más que repartir por igual/)).toBeInTheDocument();
    expect(screen.getByRole('img', { name: /Ganancia acumulada: ⚖️ Óptimo acaba en 3.0 %/ })).toBeInTheDocument();
    await user.click(screen.getByRole('textbox', { name: 'Reajustar cada' }));
    await user.click(await screen.findByText('Mes'));
    await waitFor(() => expect(pedidos('prueba').at(-1)).toMatchObject({ cada: 'mes', coste: 0.05, objetivo: 'sharpe' }));
    expect(pedidos('prueba')).toHaveLength(2);
  });

  it('la radiografía junta el riesgo de mercado con el Altman Z', async () => {
    const user = userEvent.setup();
    pintar();
    const radiografia = await screen.findByText('🔍 Radiografía del riesgo');
    expect(radiografia.compareDocumentPosition(screen.getByText('🧪 Prueba histórica contra el SPY')) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    await user.click(radiografia);
    expect(await screen.findByText('12.50')).toBeInTheDocument();
    expect(screen.getByText('-12.5 %')).toBeInTheDocument();
    expect(screen.getByText(/se mueven casi igual/)).toHaveTextContent('NVDA, XOM son de sectores distintos');
    expect(screen.getByText(/riesgo de no poder pagar sus deudas/)).toHaveTextContent('XOM');
    // Cada pareja sale una sola vez y sin la diagonal.
    expect(screen.getByRole('table', { name: 'Correlaciones entre activos' })).toHaveTextContent(/^XOM0\.71NVDA$/);
    expect(screen.getByTitle('XOM y NVDA: 0.71, casi la misma apuesta')).toBeInTheDocument();
  });

  it('los que quedaron fuera van en una sola tabla, con su motivo y qué aportarían, sin su señal', async () => {
    const user = userEvent.setup();
    const base = fetchMock.getMockImplementation()!;
    // KO no tiene histórico para compararlo, y AMD sí.
    const descartados = [{ ...fila('KO', 'Consumo básico'), Motivo: 'Pusiste 0 en Consumo básico' }, ...PORTAFOLIO.descartados];
    const candidatos = { ...(RESPUESTAS.candidatos as object), filas: [{ Ticker: 'AMD', Sector: 'Tecnología', 'Qué aporta': '➖ No baja el riesgo', Correlación: 0.63 }] };
    let falla = false;
    fetchMock.mockImplementation(async (url: string, init?: RequestInit) => {
      if (url.startsWith('/api/portafolio?')) return json({ ...PORTAFOLIO, descartados });
      if (url === '/api/portafolio/candidatos') return falla ? json({ detail: 'sin datos' }, 422) : json(candidatos);
      return base(url, init);
    });
    const { unmount } = pintar();
    const titulo = await screen.findByText('🔄 Qué añadir o quitar');
    // Va delante de los demás análisis.
    expect(titulo.compareDocumentPosition(screen.getByText('📊 Comparar métodos')) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    await user.click(titulo);
    // La lista sale sin esperar al cálculo.
    const tabla = await screen.findByRole('table', { name: 'Fuera del portafolio' });
    expect(tabla).toHaveTextContent('Pusiste 0 en Consumo básico');
    expect(screen.getByText('➕ Fuera del portafolio (2)')).toBeInTheDocument();
    await waitFor(() => expect(tabla).toHaveTextContent('No baja el riesgo'));
    for (const t of ['Ya hay 1 de Tecnología que se mueve menos como el resto', 'Correlación con el portafolio', '0.63']) expect(tabla).toHaveTextContent(t);
    for (const t of ['Veredicto', 'Confluencia', 'COMPRA']) expect(tabla).not.toHaveTextContent(t);
    expect(tabla.querySelectorAll('tbody tr')).toHaveLength(2);
    // Con 2 activos no se puede quitar ninguno.
    expect(screen.queryByText(/Podrías quitar/)).toBeNull();
    expect(pedidos('candidatos')[0]).toMatchObject({ hacia: 'COMPRA', periodo: '1a' });
    // Si el cálculo falla, la lista y sus motivos siguen (y la sección, abierta).
    unmount();
    falla = true;
    pintar();
    expect(await screen.findByText('sin datos', undefined, { timeout: 3000 })).toBeInTheDocument();
    expect(screen.getByRole('table', { name: 'Fuera del portafolio' })).toHaveTextContent('Pusiste 0 en Consumo básico');
    expect(screen.getByRole('table', { name: 'Fuera del portafolio' })).not.toHaveTextContent('Qué aporta');
    // Y se puede volver a intentar sin cambiar nada.
    falla = false;
    await user.click(screen.getAllByRole('button', { name: 'Reintentar' }).at(-1)!);
    await waitFor(() => expect(screen.getByRole('table', { name: 'Fuera del portafolio' })).toHaveTextContent('No baja el riesgo'), { timeout: 2000 });
    expect(screen.queryByText('sin datos')).toBeNull();
  });

  it('los que quedaron fuera se filtran y ordenan con su menú, y un filtro sin datos no deja la tabla vacía', async () => {
    const user = userEvent.setup();
    const base = fetchMock.getMockImplementation()!;
    const descartados = ['AMD', 'KO', 'PEP'].map((t) => ({ ...fila(t, t === 'AMD' ? 'Tecnología' : 'Consumo básico'), Motivo: 'No cabe', PER: t === 'PEP' ? 20 : 30 }));
    const filas = [
      { Ticker: 'KO', Sector: 'Consumo básico', 'Qué aporta': '🛡️ Baja bastante el riesgo', 'Cambio de volatilidad': -2.1 },
      { Ticker: 'PEP', Sector: 'Consumo básico', 'Qué aporta': '🛡️ Baja bastante el riesgo', 'Cambio de volatilidad': -1.8 },
      { Ticker: 'AMD', Sector: 'Tecnología', 'Qué aporta': '➖ No baja el riesgo', 'Cambio de volatilidad': 1.4 },
    ];
    fetchMock.mockImplementation(async (url: string, init?: RequestInit) => {
      if (url.startsWith('/api/portafolio?')) return json({ ...PORTAFOLIO, descartados, columnas_criterio: ['PER'] });
      if (url === '/api/portafolio/candidatos') return json({ ...(RESPUESTAS.candidatos as object), filas });
      return base(url, init);
    });
    // Un filtro de un criterio que ya no está elegido no actúa.
    window.localStorage.setItem('warren.tc.portafolio_fuera', JSON.stringify({ ord: [], flt: [{ col: 'ROE', op: '>=', val: 10 }] }));
    const { unmount } = pintar();
    await user.click(await screen.findByText('🔄 Qué añadir o quitar'));
    const orden = () => [...screen.getByRole('table', { name: 'Fuera del portafolio' }).querySelectorAll('tbody tr')].map((tr) => tr.querySelector('td')?.textContent);
    await waitFor(() => expect(orden()).toEqual(['KO', 'PEP', 'AMD']));
    await user.click(screen.getByRole('button', { name: 'Quitar filtro 1' }));

    await user.click(screen.getByRole('button', { name: 'Filtros y ordenamiento (portafolio_fuera)' }));
    await user.click(screen.getByRole('textbox', { name: 'Columna de filtro (portafolio_fuera)' }));
    const ofrece = (await screen.findAllByRole('option')).map((o) => o.textContent);
    expect(ofrece).toEqual(['Ticker', 'Sector', 'PER', 'Qué aporta', 'Cambio de volatilidad', 'Correlación con el portafolio', 'Cambio de Sharpe']);
    await user.keyboard('{Escape}');

    // El orden y los filtros se recuerdan en el navegador, sin enviarse a los ajustes.
    window.localStorage.setItem(
      'warren.tc.portafolio_fuera',
      JSON.stringify({ ord: [{ col: 'PER', asc: true }], flt: [{ col: 'Sector', op: 'es', val: ['Consumo básico'] }] }),
    );
    unmount();
    pintar();
    await waitFor(() => expect(orden()).toEqual(['PEP', 'KO']), { timeout: 3000 });
    await user.click(screen.getByRole('button', { name: 'Limpiar todo' }));
    await waitFor(() => expect(orden()).toEqual(['KO', 'PEP', 'AMD']));
    expect(fetchMock.mock.calls.some(([u, i]) => u === '/api/ajustes' && i?.method === 'PUT')).toBe(false);
    window.localStorage.removeItem('warren.tc.portafolio_fuera');
  });

  it('con 3 activos o más dice cuáles convendría quitar, también si no quedó ninguno fuera', async () => {
    const user = userEvent.setup();
    const base = fetchMock.getMockImplementation()!;
    let quitar = (RESPUESTAS.candidatos as { quitar: object[] }).quitar;
    fetchMock.mockImplementation(async (url: string, init?: RequestInit) => {
      if (url.startsWith('/api/portafolio?')) return json({ ...PORTAFOLIO, filas: [...PORTAFOLIO.filas, fila('KO', 'Consumo básico')], descartados: [] });
      if (url === '/api/portafolio/candidatos') return json({ ...(RESPUESTAS.candidatos as object), filas: [], quitar });
      return base(url, init);
    });
    const { unmount } = pintar();
    await user.click(await screen.findByText('🔄 Qué añadir o quitar'));
    const tabla = await screen.findByRole('table', { name: 'Podrías quitar' }, { timeout: 3000 });
    for (const t of ['NVDA', 'Baja bastante el riesgo', '-3.20', '0.44']) expect(tabla).toHaveTextContent(t);
    expect(screen.queryByText(/Fuera del portafolio/)).toBeNull();
    unmount();
    quitar = [];
    pintar();
    expect(await screen.findByText(/Ninguno: sin cualquiera/, undefined, { timeout: 3000 })).toBeInTheDocument();
  });

  it('cada fila tiene su botón para añadir o excluir, y uno añadido a mano no se excluye: se quita de los añadidos', async () => {
    const user = userEvent.setup();
    const base = fetchMock.getMockImplementation()!;
    const todos: Record<string, string> = { NVDA: 'Tecnología', XOM: 'Energía', KO: 'Consumo básico', AMD: 'Tecnología' };
    const de = (t: string) => fila(t, todos[t]);
    fetchMock.mockImplementation(async (url: string, init?: RequestInit) => {
      if (url.startsWith('/api/portafolio?')) {
        const q = new URLSearchParams(url.split('?')[1]);
        const lista = (k: string) => (q.get(k) ?? '').split(',').filter(Boolean);
        const dentro = [...['NVDA', 'XOM', 'KO'].filter((t) => !lista('excluir').includes(t)), ...lista('mano')];
        const fuera = Object.keys(todos).filter((t) => !dentro.includes(t));
        return json({
          ...PORTAFOLIO, filas: dentro.map(de), a_mano: lista('mano'), excluidos: lista('excluir'), descartados: fuera.map((t) => ({ ...de(t), Motivo: 'Motivo' })),
          radar_por_sector: [{ Sector: 'Varios', Activos: Object.keys(todos).join(', '), N: 4 }],
        });
      }
      const quitar = ['NVDA', 'AMD'].map((Ticker) => ({ Ticker, 'Al quitarlo': '🙂 Baja algo el riesgo' }));
      if (url === '/api/portafolio/candidatos') return json({ ...(RESPUESTAS.candidatos as object), filas: [], quitar });
      return base(url, init);
    });
    const prefs = () => JSON.parse(window.localStorage.getItem('warren.portafolio') ?? '{}');
    pintar();
    await user.click(await screen.findByText('🔄 Qué añadir o quitar'));
    await user.click(await screen.findByRole('button', { name: 'Añadir AMD' }));
    expect(prefs()).toMatchObject({ a_mano: ['AMD'], excluidos: [] });
    await waitFor(() => expect(screen.queryByRole('button', { name: 'Añadir AMD' })).toBeNull());
    await user.click(await screen.findByRole('button', { name: 'Excluir AMD' }, { timeout: 3000 }));
    expect(prefs()).toMatchObject({ a_mano: [], excluidos: [] });
    // Mientras llega el portafolio nuevo no se puede pulsar otra vez.
    expect(screen.getByRole('button', { name: 'Excluir AMD' })).toBeDisabled();
    await user.click(screen.getByRole('button', { name: 'Excluir NVDA' }));
    expect(prefs()).toMatchObject({ a_mano: [], excluidos: ['NVDA'] });
    // Uno excluido se puede volver a añadir desde su fila.
    await user.click(await screen.findByRole('button', { name: 'Añadir NVDA' }));
    expect(prefs()).toMatchObject({ a_mano: ['NVDA'], excluidos: [] });
  });

  it('al quitar del Radar un activo que no estaba en el portafolio, los candidatos se calculan otra vez', async () => {
    const user = userEvent.setup();
    const base = fetchMock.getMockImplementation()!;
    let radar = 'NVDA, AMD, TEST';
    fetchMock.mockImplementation(async (url: string, init?: RequestInit) => {
      if (url.startsWith('/api/portafolio?')) {
        const d = await (await base(url, init)).json();
        return json({ ...d, radar_por_sector: [{ Sector: 'Tecnología', Activos: radar, N: 3 }] });
      }
      if (url === '/api/portafolio/candidatos') {
        const d = await (await base(url, init)).json();
        return json({ ...d, avisos: radar.includes('TEST') ? ['Sin histórico suficiente para compararlos: TEST.'] : [] });
      }
      return base(url, init);
    });
    const app = (v: number) => (
      <MantineProvider forceColorScheme="dark">
        <Portafolio versionAjustes={v} />
      </MantineProvider>
    );
    const { rerender } = render(app(0));
    await user.click(await screen.findByText('🔄 Qué añadir o quitar'));
    expect(await screen.findByText(/Sin histórico suficiente.*TEST/)).toBeInTheDocument();
    radar = 'NVDA, AMD';
    rerender(app(1));
    await waitFor(() => expect(screen.queryByText(/Sin histórico suficiente/)).toBeNull(), { timeout: 3000 });
    expect(pedidos('candidatos')).toHaveLength(2);
  });

  it('las opiniones salen con Black-Litterman, se recuerdan y se envían', async () => {
    const user = userEvent.setup();
    const base = fetchMock.getMockImplementation()!;
    fetchMock.mockImplementation(async (url: string, init?: RequestInit) => (url === '/api/portafolio/optimizar' ? json({ detail: 'prueba' }, 422) : base(url, init)));
    pintar();
    await screen.findByText('⚖️ Optimizar portafolio');
    expect(screen.queryByText('🧠 Tus opiniones')).toBeNull();
    await user.click(screen.getByRole('textbox', { name: 'Objetivo' }));
    await user.click(await screen.findByText('Black-Litterman (tus opiniones)'));
    await user.click(screen.getByRole('button', { name: '➕ Añadir opinión' }));
    const opinion = { activo: 'NVDA', contra: '', rendimiento: 10, confianza: 50 };
    await waitFor(() => expect(pedidos('optimizar').at(-1)).toMatchObject({ objetivo: 'black_litterman', prima_mercado: 5.5, opiniones: [opinion] }));
    expect(leerPrefs().opiniones).toEqual([opinion]);
    // Un fallo no se repite solo: se reintenta a mano.
    const antes = pedidos('optimizar').length;
    await user.click(await screen.findByRole('button', { name: 'Reintentar' }));
    await waitFor(() => expect(pedidos('optimizar')).toHaveLength(antes + 1), { timeout: 2000 });
    expect(await screen.findByText('prueba')).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: 'Quitar la opinión sobre NVDA' }));
    expect(leerPrefs().opiniones).toEqual([]);
  });

  it('el mapa separa los puntos que se tapan y las marcas son redondas', () => {
    const p = separar(Array.from({ length: 12 }, () => ({ x: 100, y: 5, w: 40, h: 24 })), 4, 700, 300);
    for (let i = 0; i < p.length; i++) {
      expect(p[i].y).toBeGreaterThanOrEqual(12);
      for (let j = i + 1; j < p.length; j++) expect(Math.abs(p[i].x - p[j].x) >= 40 || Math.abs(p[i].y - p[j].y) >= 24).toBe(true);
    }
    // Los métodos que dan lo mismo comparten etiqueta.
    expect(agrupar([{ x: 0, y: 0 }, { x: 50, y: 0 }, { x: 3, y: 4 }], 14)).toEqual([[0, 2], [1]]);
    expect(marcas(-3, 21)).toEqual([0, 5, 10, 15, 20]);
    expect(marcas(0.1, 0.32)).toEqual([0.1, 0.15, 0.2, 0.25, 0.3]);
  });
});
