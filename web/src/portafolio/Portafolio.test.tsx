import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MantineProvider } from '@mantine/core';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { avisarPosicionesCambiadas } from '../basico/recargaSenales';
import { tomarPeticionActivo } from '../grafico/pedirActivo';
import { MarcoContext } from '../marco/useMarcoGlobal';
import { Portafolio } from './Portafolio';
import { tamanoDe } from './tamano';

vi.mock('../api/useEventosWs', () => ({ useEventosWs: () => 'conectado' }));

const RESPUESTA = {
  disponible: true, motivo: '', direccion: 'Solo compras', marco: '4h', marco_interfaz: '4h', max_por_sector: 1,
  incluir_indices: false, gestion_riesgo_activa: true, capital: 1000, n_sectores_total: 11,
  resumen: { n_activos: 1, n_candidatos: 3, sectores_cubiertos: ['Tecnología'], riesgo_total: 5, riesgo_pct_cuenta: 0.5, inversion_total: 200, concentrados: [], pct_por_sector: {}, supera_capital: false, sectores_mixtos: [] },
  columnas: ['Ticker', 'Sector', 'Veredicto', 'Dirección', 'Confluencia', 'Riesgo $'],
  filas: [{ Ticker: 'NVDA', Sector: 'Tecnología', Veredicto: 'COMPRA', Dirección: 'Compra', Confluencia: 6.5, 'Riesgo $': 5 }],
  descartados: [{ Ticker: 'AMD', Sector: 'Tecnología', Veredicto: 'COMPRA', Confluencia: 3, Motivo: 'Ya hay 1 de Tecnología que se mueve menos como el resto' }],
  radar_por_sector: [{ Sector: 'Tecnología', Activos: 'NVDA, AMD', N: 2 }],
};

function json(c: unknown, status = 200) {
  return new Response(JSON.stringify(c), { status, headers: { 'Content-Type': 'application/json' } });
}

const CAPTURA = {
  id: 'c1', nombre: 'Portafolio 2026-12-22 10:35', nombre_defecto: 'Portafolio 2026-12-22 10:35', fecha: '2026-12-22 10:35', marco: '1h', direccion: 'Solo compras', max_por_sector: 1, incluir_indices: false,
  columnas: ['Ticker', 'Sector', 'SL', 'Riesgo $', 'Peso del riesgo'],
  filas: [{ Ticker: 'ORCL', Sector: 'Tecnología', SL: 110.5, 'Riesgo $': 60, 'Peso del riesgo': 100 }],
  gestion_activa: true, solo_veredicto: true, gestion: { capital: 22000, riesgo_pct: 0.5, ratio_rr: 3, riesgo_total: 60, riesgo_pct_cuenta: 0.2727, inversion_total: 5000 },
};

/** Lo que valen ahora los activos de las capturas: KO ya no está en el radar. */
const AHORA = {
  ...RESPUESTA, marco: '1h', capital: 30000, resumen: { inversion_total: 6000 }, descartados: [],
  gestion: { capital: 30000, riesgo_pct: 1, ratio_rr: 2, riesgo_total: 300, riesgo_pct_cuenta: 1, inversion_total: 6000 },
  filas: [{ Ticker: 'ORCL', Sector: 'Tecnología', Veredicto: 'VENTA', Dirección: 'Compra', Confluencia: -3.25, Precio: 120, Acciones: 50, 'Inversión $': 6000, SL: 114.25, TP: 131.5, 'Riesgo $': 300, 'Peso del riesgo': 100 }],
};

/** Pasa a la vista de 💾 los guardados, si no se está ya en ella. */
const verGuardados = async (user: ReturnType<typeof userEvent.setup>) => {
  const boton = await screen.findByRole('button', { name: /^(💾 Portafolios|💼 Construir portafolio)/ });
  if (boton.textContent?.startsWith('💾')) await user.click(boton);
};

/** El % de «Tienes» de un activo en el último portafolio abierto; en su globo, cuántas acciones son. */
const tienesDe = (ticker: string) => {
  const tabla = screen.getAllByRole('table', { name: 'Reparto óptimo' }).at(-1)!;
  const col = within(tabla).getAllByRole('columnheader').findIndex((h) => h.textContent === 'Tienes');
  return within(within(tabla).getByRole('button', { name: ticker }).closest('tr')!).getAllByRole('cell')[col].firstElementChild;
};

describe('Portafolio', () => {
  let capturas: unknown[] = [];
  let ahora: unknown;
  let fetchMock: ReturnType<typeof vi.fn>;
  beforeEach(() => {
    window.localStorage.clear();
    capturas = [];
    ahora = AHORA;
    fetchMock = vi.fn(async (url: string) => {
      if (url.startsWith('/api/portafolio/capturas/eliminar')) {
        capturas = [];
        return json({ ok: true, eliminadas: 1 });
      }
      if (url.startsWith('/api/portafolio/capturas')) return json({ total: capturas.length, desde: 0, capturas });
      if (url.startsWith('/api/portafolio/ahora')) return json(ahora);
      if (url.startsWith('/api/portafolio')) return json(RESPUESTA);
      return json({}, 404);
    });
    vi.stubGlobal('fetch', fetchMock);
  });
  afterEach(() => vi.unstubAllGlobals());

  it('muestra KPIs, tabla y pide de nuevo al cambiar un control', async () => {
    const user = userEvent.setup();
    render(
      <MantineProvider forceColorScheme="dark">
        <Portafolio />
      </MantineProvider>,
    );
    expect(await screen.findByText('NVDA', { ignore: '[role="option"] *' })).toBeInTheDocument();
    expect(screen.getByTestId('totales-portafolio')).toHaveTextContent('1 de 3 activos1 de 11 sectores ⓘ1 de 5 tipos de activo ⓘTamaño del portafolio: Muy pequeño ⓘ');
    expect([0, 4, 5, 9, 10, 20, 21, 30, 31].map((n) => tamanoDe(n)?.nombre)).toEqual([undefined, 'Muy pequeño', 'Pequeño', 'Pequeño', 'Mediano', 'Mediano', 'Grande', 'Grande', 'Muy grande']);
    // Qué suele pasar con ese tamaño, solo al pasar por encima.
    expect(screen.queryByRole('table', { name: /Qué suele pasar/ })).toBeNull();
    await user.hover(screen.getByText(/Tamaño del portafolio/));
    const guia = await screen.findByRole('table', { name: /Qué suele pasar/ });
    expect(within(guia).getAllByRole('row').filter((f) => f.getAttribute('aria-current')).map((f) => f.textContent)).toEqual(['👉 Muy pequeñoMenos de 5Una sola mala noticia mueve mucho toda la cartera']);
    await user.unhover(screen.getByText(/Tamaño del portafolio/));
    // El dinero solo sale en ⚖️ Optimizar.
    expect(screen.queryByText('$5.00')).toBeNull();
    expect(screen.queryByText('Riesgo total')).toBeNull();
    await user.click(screen.getByLabelText('Incluir índices'));
    await waitFor(() => expect(fetchMock.mock.calls.some(([u]) => String(u).includes('incluir_indices=true'))).toBe(true));
    expect(JSON.parse(window.localStorage.getItem('warren.portafolio') ?? '{}').incluir_indices).toBe(true);
  });

  it('enseña las capturas guardadas y deja borrarlas', async () => {
    const user = userEvent.setup();
    capturas = [CAPTURA, { ...CAPTURA, id: 'c2', nombre: 'Portafolio 2026-12-21 10:00', nombre_defecto: 'Portafolio 2026-12-21 10:00', fecha: '2026-12-21 10:00', marco: '4h' }];
    render(
      <MantineProvider forceColorScheme="dark">
        <Portafolio />
      </MantineProvider>,
    );
    expect(await screen.findByText('💾 Portafolios (2)')).toBeInTheDocument();
    await verGuardados(user);
    // Sin tener que abrirlo.
    await user.click(screen.getByRole('button', { name: 'Eliminar Portafolio 2026-12-22 10:35' }));
    await screen.findByText(/No se puede deshacer/);
    expect(fetchMock.mock.calls.some(([u]) => String(u).includes('eliminar'))).toBe(false);
    await user.click(screen.getByText('Sí, eliminar'));
    expect(await screen.findByText('Todavía no hay ninguno.')).toBeInTheDocument();
    const [, init] = fetchMock.mock.calls.find(([u]) => String(u).includes('eliminar'))!;
    expect(JSON.parse(String((init as RequestInit).body))).toEqual({ ids: ['c1'] });
  });

  it('carga la configuración de un guardado en «Construir portafolio», sin tocar el capital, y se puede deshacer', async () => {
    const user = userEvent.setup();
    const base = fetchMock.getMockImplementation()!;
    const dos = [...RESPUESTA.filas, { Ticker: 'AMD', Sector: 'Tecnología', Precio: 10 }];
    const resultado = { columnas: ['Ticker', 'Peso óptimo'], filas: [{ Ticker: 'NVDA', 'Peso óptimo': 60 }, { Ticker: 'AMD', 'Peso óptimo': 40 }], comparacion: [{ Reparto: '⚖️ Óptimo' }], avisos: [], dias: 252, desde: '2024-12-24', hasta: '2026-12-23' };
    fetchMock.mockImplementation(async (url: string, init?: RequestInit) =>
      url.startsWith('/api/portafolio?') ? json({ ...RESPUESTA, filas: dos }) : url === '/api/portafolio/optimizar' ? json(resultado) : url.includes('/como-va') ? json({}) : url.endsWith('/nombre') ? json({ ok: true, nombre: 'Retiro', filtros: true }) : base(url, init),
    );
    const antes = {
      'warren.portafolio': { max_por_sector: 1, por_sector: false, cantidades: {}, criterio: 'sharpe', incluir_indices: true, a_mano: [], excluidos: ['AMD'] },
    };
    for (const [k, v] of Object.entries(antes)) window.localStorage.setItem(k, JSON.stringify(v));
    window.localStorage.setItem('warren.optimizar', JSON.stringify({ objetivo: 'min_volatilidad', opiniones: [{ activo: 'NVDA', contra: '', rendimiento: 5, confianza: 50 }] }));
    const params = { objetivo: 'max_rendimiento', periodo: '2a', peso_min: 5, peso_max: 89, max_sector: 100, tasa_libre: 5, volatilidad_max: 33, rendimiento_min: 10, confianza: 95 };
    capturas = [
      { ...CAPTURA, nombre: 'Jubilación', capital: 5000, criterio: 'caida,sharpe', por_sector: { Tecnología: 2 }, filas: ['NVDA', 'AMD', 'ZZZ'].map((Ticker) => ({ Ticker, Sector: 'Tecnología' })), excluidos: ['TSLA'], optimizacion: { params, partes: 6, partes_activo: { AMD: 4 }, resultado: { ...resultado } } },
      { ...CAPTURA, id: 'c2', nombre: 'Antiguo', max_por_sector: 4 },
    ];
    const leido = (k: string) => JSON.parse(window.localStorage.getItem(k) ?? 'null');
    render(<MantineProvider forceColorScheme="dark"><Portafolio /></MantineProvider>);
    // Solo está al construir.
    await verGuardados(user);
    expect(screen.queryByRole('textbox', { name: 'Cargar configuración de portafolio' })).toBeNull();
    await user.click(screen.getByRole('button', { name: /Construir portafolio/ }));
    const lista = () => screen.getByRole('textbox', { name: 'Cargar configuración de portafolio' });
    const cargar = async (nombre: RegExp) => {
      await user.click(lista());
      await user.click(await screen.findByRole('option', { name: nombre }));
    };
    await cargar(/^Jubilación.*Máximo rendimiento.*NVDA, AMD, ZZZ/);
    // Con sus mismos activos, no los que elegiría hoy su criterio.
    expect(await screen.findByText(/Configuración de «Jubilación» cargada.* ZZZ ya no está en tu radar y no entra\./)).toBeInTheDocument();
    expect(lista()).toHaveValue('');
    // Dentro de ⚖️ Optimizar, entre la descripción y los campos.
    expect(screen.getByText(/Configuración de «Jubilación»/).closest('.mantine-Paper-root:not([role=alert])')).toHaveTextContent(/⚖️ Optimizar portafolio.*Qué parte del dinero poner.*Configuración de «Jubilación».*Objetivo/);
    // Si le cambias el nombre, el aviso dice el nuevo y las demás pantallas se vuelven a leer.
    const avisos: string[] = [];
    const anotar = (e: Event) => void avisos.push(e.type);
    for (const e of ['warren:posiciones-cambiadas', 'warren:config-actualizada']) window.addEventListener(e, anotar);
    await verGuardados(user);
    await user.click(screen.getByRole('button', { name: 'Cambiar el nombre de Jubilación' }));
    await user.type(screen.getByRole('textbox', { name: 'Nombre del portafolio' }), ' 2{Enter}');
    expect(await screen.findByText(/Configuración de «Retiro» cargada/)).toBeInTheDocument();
    for (const e of ['warren:posiciones-cambiadas', 'warren:config-actualizada']) window.removeEventListener(e, anotar);
    expect(avisos).toEqual(['warren:posiciones-cambiadas', 'warren:config-actualizada']);
    await user.click(screen.getByRole('button', { name: /Construir portafolio/ }));
    await waitFor(() => expect(leido('warren.portafolio')).toMatchObject({ max_por_sector: 1, por_sector: true, criterio: '', incluir_indices: false, a_mano: ['NVDA', 'AMD'], excluidos: [] }));
    // «Sector por sector» con 0 en todos, también en los que hoy no hay en el radar.
    const { cantidades } = leido('warren.portafolio') as { cantidades: Record<string, number> };
    expect(cantidades).toMatchObject({ Tecnología: 0, Energía: 0, Índices: 0, 'Sin sector': 0 });
    expect(Object.values(cantidades).every((n) => n === 0)).toBe(true);
    expect(screen.getByRole('textbox', { name: 'Tecnología (hay 2)' })).toHaveValue('0');
    expect(screen.queryByRole('textbox', { name: 'Máx. por sector' })).toBeNull();
    expect(screen.getByRole('textbox', { name: 'Elegir por' })).toHaveValue('');
    await waitFor(() => expect(fetchMock.mock.calls.some(([u]) => /^\/api\/portafolio\?.*mano=NVDA(%2C|,)AMD/.test(String(u)))).toBe(true));
    expect(leido('warren.optimizar')).toMatchObject({ ...params, opiniones: [{ activo: 'NVDA' }] });
    // Ni se guarda nada en los ajustes ni se reparte su capital: sigue siendo el de la gestión.
    await waitFor(() => expect(fetchMock.mock.calls.some(([u, i]) => u === '/api/portafolio/optimizar' && String((i as RequestInit).body).includes('max_rendimiento'))).toBe(true));
    const [, envio] = fetchMock.mock.calls.filter(([u]) => u === '/api/portafolio/optimizar').at(-1)!;
    expect(JSON.parse(String((envio as RequestInit).body))).toMatchObject({ objetivo: 'max_rendimiento', volatilidad_max: 33, monto: 1000 });
    expect(fetchMock.mock.calls.some(([u, i]) => ((i as RequestInit | undefined)?.method === 'PUT' && !String(u).endsWith('/nombre')) || String(u).startsWith('/api/ajustes'))).toBe(false);
    // Sale igual que el guardado: no hay nada que avisar. Al cambiar algo que lo mueve, dice qué y por qué.
    expect(screen.queryByTestId('cambios-guardado')).toBeNull();
    resultado.hasta = '2026-12-24';
    resultado.filas = [{ Ticker: 'NVDA', 'Peso óptimo': 57.96 }, { Ticker: 'AMD', 'Peso óptimo': 42.04 }];
    await user.click(screen.getByRole('textbox', { name: 'Histórico' }));
    await user.click(await screen.findByRole('option', { name: '1 año' }));
    const aviso = await screen.findByTestId('cambios-guardado');
    for (const x of ['no es igual al que guardaste', 'NVDA 60.0 % → 58.0 % · AMD 40.0 % → 42.0 %', 'Ya no están en tu radar: ZZZ.', 'Cambió el histórico: de 2 años a 1 año.', 'Usa los cierres hasta el 24/12/2026; el guardado, hasta el 23/12/2026.']) expect(aviso).toHaveTextContent(x);
    expect(screen.queryByText(/ZZZ ya no está/)).toBeNull();
    await user.click(screen.getByRole('button', { name: '↩️ Deshacer' }));
    expect(screen.queryByTestId('cambios-guardado')).toBeNull();
    for (const [k, v] of Object.entries(antes)) expect(leido(k)).toEqual(v);
    expect(leido('warren.optimizar').objetivo).toBe('min_volatilidad');
    expect(screen.queryByText(/Configuración de/)).toBeNull();
    // Uno antiguo, sin reparto: solo cambian los activos.
    await cargar(/^Antiguo/);
    expect(leido('warren.portafolio')).toMatchObject({ max_por_sector: 4, por_sector: true, criterio: '' });
    expect(leido('warren.optimizar').objetivo).toBe('min_volatilidad');
  });

  it('al cargar un guardado no avisa de más mientras llega la lectura, y sigue al radar si cambia después', async () => {
    const user = userEvent.setup();
    const base = fetchMock.getMockImplementation()!;
    let radar = ['NVDA', 'AMD', 'KO'];
    let falla = false;
    let soltar: (() => void) | null = null;
    let esperar = true;
    const pesos: Record<string, number> = { NVDA: 50, AMD: 30, KO: 20 };
    const reparto = (ts: string[]) => {
      const total = ts.reduce((s, t) => s + pesos[t], 0);
      return { columnas: ['Ticker', 'Peso óptimo'], filas: ts.map((Ticker) => ({ Ticker, 'Peso óptimo': (100 * pesos[Ticker]) / total })), comparacion: [{ Reparto: '⚖️ Óptimo' }], avisos: [], dias: 252, desde: '2024-12-24', hasta: '2026-12-23' };
    };
    fetchMock.mockImplementation(async (url: string, init?: RequestInit) => {
      if (url.startsWith('/api/portafolio?')) {
        const q = new URLSearchParams(url.split('?')[1]);
        const mano = (q.get('mano') ?? '').split(',').filter((t) => radar.includes(t));
        // La primera lectura tarda: se carga el guardado antes de saber qué hay en el radar.
        if (esperar) await new Promise<void>((ok) => (soltar = ok));
        // Con criterio, la app elige NVDA y AMD.
        const elige = q.get('criterio') ? ['NVDA', 'AMD'].filter((t) => radar.includes(t)) : [];
        return json({ ...RESPUESTA, criterio: q.get('criterio'), filas: [...new Set([...elige, ...mano])].map((Ticker) => ({ Ticker, Sector: 'Tecnología', Precio: 10 })), radar_por_sector: [{ Sector: 'Tecnología', Activos: radar.join(', '), N: radar.length }] });
      }
      if (url === '/api/portafolio/optimizar') {
        if (falla) return json({ detail: 'No hay cierres.' }, 422);
        return json(reparto((JSON.parse(String(init?.body)) as { activos: { ticker: string }[] }).activos.map((a) => a.ticker)));
      }
      return base(url, init);
    });
    const params = { objetivo: 'sharpe', periodo: '1a', peso_min: 0, peso_max: 100, max_sector: 100, tasa_libre: 4, volatilidad_max: 15, rendimiento_min: 15, confianza: 95 };
    const captura = (id: string, nombre: string, ts: string[]) => ({ ...CAPTURA, id, nombre, filas: ts.map((Ticker) => ({ Ticker, Sector: 'Tecnología' })), optimizacion: { params, resultado: reparto(ts.filter((t) => t in pesos)) } });
    pesos.ZZZ = 25;
    capturas = [captura('a', 'Con todos', ['NVDA', 'AMD', 'KO']), captura('b', 'Con uno que falta', ['NVDA', 'AMD', 'ZZZ'])];
    const vista = (v: number) => <MantineProvider forceColorScheme="dark"><Portafolio versionAjustes={v} /></MantineProvider>;
    const { rerender } = render(vista(0));
    const vistos: string[] = [];
    const vigia = new MutationObserver(() => {
      const a = screen.queryByTestId('cambios-guardado')?.textContent;
      if (a && vistos.at(-1) !== a) vistos.push(a);
    });
    vigia.observe(document.body, { subtree: true, childList: true, characterData: true });
    const cargar = async (nombre: RegExp) => {
      await user.click(await screen.findByRole('textbox', { name: 'Cargar configuración de portafolio' }));
      await user.click((await screen.findAllByRole('option', { name: nombre })).at(-1)!);
    };
    await cargar(/^Con todos/);
    esperar = false;
    soltar!();
    await waitFor(() => expect(screen.getAllByRole('table', { name: 'Reparto óptimo' })[0]).toHaveTextContent('KO'));
    await waitFor(() => expect(screen.getAllByRole('table', { name: 'Reparto óptimo' })[0]).toHaveTextContent('20.0 %'));
    expect(vistos).toEqual([]);

    // Otro encima, con uno que ya no está: solo dice lo de este.
    await cargar(/^Con uno que falta/);
    let aviso = await screen.findByTestId('cambios-guardado');
    expect(aviso).toHaveTextContent('ZZZ 23.8 % → fuera');
    expect(aviso).toHaveTextContent('Ya no están en tu radar: ZZZ.');
    expect(aviso).not.toHaveTextContent('No entran en este reparto');
    // Deshacer vuelve al que había antes, sin su aviso.
    await user.click(screen.getByRole('button', { name: '↩️ Deshacer' }));
    expect(screen.queryByTestId('cambios-guardado')).toBeNull();
    expect(JSON.parse(window.localStorage.getItem('warren.portafolio')!).a_mano).toEqual(['NVDA', 'AMD', 'KO']);

    // Un activo que se quita del radar después de cargarlo también es del radar, y si no se puede calcular no se inventa nada.
    await cargar(/^Con todos/);
    await waitFor(() => expect(screen.queryByText('Calculando…')).toBeNull());
    expect(screen.queryByTestId('cambios-guardado')).toBeNull();
    radar = ['NVDA', 'AMD'];
    rerender(vista(1));
    aviso = await screen.findByTestId('cambios-guardado');
    await waitFor(() => expect(screen.getByTestId('cambios-guardado')).toHaveTextContent('Ya no están en tu radar: KO.'));
    falla = true;
    await user.click(screen.getByRole('textbox', { name: 'Histórico' }));
    await user.click((await screen.findAllByRole('option', { name: '2 años' })).at(-1)!);
    expect(await screen.findByText('No hay cierres.')).toBeInTheDocument();
    expect(screen.queryByTestId('cambios-guardado')).toBeNull();
    expect(screen.getByText(/KO ya no está en tu radar/)).toBeInTheDocument();
    vigia.disconnect();
  });

  it('el botón de arriba alterna entre optimizar y los guardados, y se recuerda', async () => {
    const user = userEvent.setup();
    capturas = [CAPTURA];
    const app = (
      <MantineProvider forceColorScheme="dark">
        <Portafolio />
      </MantineProvider>
    );
    const { unmount } = render(app);
    const activos = await screen.findByTestId('totales-portafolio');
    expect(activos).toBeVisible();
    expect(await screen.findByText('Portafolio 2026-12-22 10:35')).not.toBeVisible();
    await user.click(await screen.findByRole('button', { name: '💾 Portafolios (1)' }));
    expect(screen.getByText('Portafolio 2026-12-22 10:35')).toBeVisible();
    expect(screen.getByRole('heading', { name: '💾 Portafolios (1)' })).toBeVisible();
    expect(activos).not.toBeVisible();
    // Al volver a la pestaña sigue ahí.
    unmount();
    render(app);
    expect(await screen.findByText('Portafolio 2026-12-22 10:35')).toBeVisible();
    await user.click(screen.getByRole('button', { name: '💼 Construir portafolio' }));
    expect(await screen.findByTestId('totales-portafolio')).toBeVisible();
    expect(screen.getByText('Portafolio 2026-12-22 10:35')).not.toBeVisible();
  });

  it('deja cambiar el nombre de un portafolio guardado', async () => {
    const user = userEvent.setup();
    capturas = [CAPTURA];
    const base = fetchMock.getMockImplementation()!;
    fetchMock.mockImplementation(async (url: string, init?: RequestInit) => {
      if (!url.endsWith('/nombre')) return base(url, init);
      const { nombre } = JSON.parse(String(init?.body));
      if (nombre === 'Otro') return new Response(JSON.stringify({ detail: 'Ya tienes otro portafolio con ese nombre.' }), { status: 422, headers: { 'Content-Type': 'application/json' } });
      capturas = [{ ...CAPTURA, nombre: nombre || CAPTURA.nombre_defecto }];
      return json({ ok: true, nombre });
    });
    const envios = () => fetchMock.mock.calls.filter(([u]) => String(u).endsWith('/capturas/c1/nombre'));
    render(
      <MantineProvider forceColorScheme="dark">
        <Portafolio />
      </MantineProvider>,
    );
    await verGuardados(user);
    const abrir = async () => user.click(await screen.findByRole('button', { name: /^Cambiar el nombre de/ }));
    const campo = () => screen.getByRole('textbox', { name: 'Nombre del portafolio' });
    // Escape y dejarlo igual no guardan nada.
    await abrir();
    await user.type(campo(), 'Nada{Escape}');
    await abrir();
    await user.type(campo(), '{Enter}');
    expect(envios()).toHaveLength(0);
    // Uno repetido lo dice sin perder lo escrito.
    await abrir();
    await user.type(campo(), 'Otro{Enter}');
    expect(await screen.findByText('Ya tienes otro portafolio con ese nombre.')).toBeInTheDocument();
    await user.clear(campo());
    await user.type(campo(), 'Jubilación{Enter}');
    expect(await screen.findByText('Jubilación')).toBeInTheDocument();
    expect(screen.getByText('2026-12-22 10:35 NY')).toBeInTheDocument();
    expect(envios()).toHaveLength(2);
    // Vacío vuelve al de por defecto.
    await abrir();
    await user.clear(campo());
    await user.tab();
    expect(await screen.findByText('Portafolio 2026-12-22 10:35')).toBeInTheDocument();
  });

  it('una captura abierta enseña el dinero y la gestión de riesgo de ahora, sin la señal, los precios ni los Stops, aunque no las guardara', async () => {
    const user = userEvent.setup();
    const base = fetchMock.getMockImplementation()!;
    let activa = true;
    fetchMock.mockImplementation(async (url: string, init?: RequestInit) =>
      url.startsWith('/api/portafolio?') ? json({ ...RESPUESTA, gestion_riesgo_activa: activa }) : base(url, init),
    );
    const fila = { Sector: 'Tecnología', Veredicto: 'COMPRA', Confluencia: 6.51, Precio: 111.5, 'Peso del riesgo': 50 };
    const optimo = {
      columnas: ['Ticker', 'Veredicto', 'Dirección', 'Peso óptimo'],
      filas: [{ Ticker: 'ORCL', Veredicto: 'COMPRA', Dirección: 'Compra', 'Peso óptimo': 60 }, { Ticker: 'KO', Veredicto: 'COMPRA', Dirección: 'Compra', 'Peso óptimo': 40 }],
      comparacion: [{ Reparto: '⚖️ Óptimo', Sharpe: 1 }], prueba: null, avisos: [], sin_margen: null, dias: 252, desde: '2025-12-20', hasta: '2026-12-22',
    };
    const params = { objetivo: 'sharpe', periodo: '1a', peso_min: 0, peso_max: 100, max_sector: 100, tasa_libre: 4, volatilidad_max: 20, rendimiento_min: 10, confianza: 95 };
    // De una versión anterior, con la gestión apagada: sin acciones, SL, TP ni riesgo.
    capturas = [{ ...CAPTURA, gestion: null, gestion_activa: undefined, filas: [{ Ticker: 'ORCL', ...fila }, { Ticker: 'KO', ...fila }], optimizacion: { params, resultado: optimo } }];
    const app = (v: number) => (
      <MantineProvider forceColorScheme="dark">
        <Portafolio versionAjustes={v} />
      </MantineProvider>
    );
    const { rerender } = render(app(0));
    const pedidas = () => fetchMock.mock.calls.map(([u]) => String(u)).filter((u) => u.startsWith('/api/portafolio/ahora'));
    const boton = await screen.findByText('Portafolio 2026-12-22 10:35');
    expect(pedidas()).toEqual([]); // Cerrada no se calcula nada.
    await verGuardados(user);
    await user.click(boton);
    const reparto = await screen.findByRole('table', { name: 'Reparto óptimo' });
    expect(pedidas()[0]).toBe('/api/portafolio/ahora?marco=1h&compras=ORCL%2CKO&ventas=&captura=c1');
    for (const t of ['Veredicto', 'Confluencia', 'VENTA', '-3.25', '+6.51', 'Precio', '$120.00', '$111.50', 'SL', 'TP', 'Riesgo $', '$114.25', '$172.50']) expect(reparto).not.toHaveTextContent(t);
    expect(reparto).not.toHaveTextContent('Dirección');
    // El nombre del activo lo abre en el Gráfico, también en un guardado.
    await user.click(within(reparto).getByRole('button', { name: 'KO' }));
    expect(tomarPeticionActivo()).toBe('KO');
    // Todo va en la misma tabla.
    expect(screen.queryByRole('table', { name: 'Portafolio 2026-12-22 10:35' })).toBeNull();
    // Guardado sin decir su capital: el de ahora, hasta que se cambie.
    expect(screen.getByText('$30,000.00')).toBeInTheDocument();
    expect(screen.queryByText(/Riesgo por operación/)).toBeNull();
    expect(screen.getByText('Precios de ahora en 1h, salvo KO, que ya no está en tu radar.')).toBeInTheDocument();
    for (const t of ['$18,000.00', '150']) expect(reparto).toHaveTextContent(t); // 60 % de $30,000 a $120.
    expect(screen.queryByText(/tocan su SL|inviertes|Máx. por sector:/)).toBeNull();
    // Al apagarla, su dinero sigue.
    const antes = pedidas().length;
    activa = false;
    ahora = { ...AHORA, gestion_riesgo_activa: false, gestion: null };
    rerender(app(1));
    await waitFor(() => expect(pedidas().length).toBeGreaterThan(antes));
    expect(screen.getByText('$30,000.00')).toBeInTheDocument();
    expect(screen.getByRole('table', { name: 'Reparto óptimo' })).toHaveTextContent('$18,000.00');
    expect(screen.queryByText(/Activa 💼 Gestión de Riesgo/)).toBeNull();
  });

  it('una captura de «Mismo riesgo» avisa solo cuando los Stops de ahora ya no reparten igual el riesgo', async () => {
    const user = userEvent.setup();
    const params = { objetivo: 'mismo_riesgo', periodo: '1a', peso_min: 0, peso_max: 100, max_sector: 100, tasa_libre: 4, volatilidad_max: 20, rendimiento_min: 10, confianza: 95 };
    const fila = (Ticker: string, SL: number) => ({ Ticker, Sector: 'Tecnología', Veredicto: 'COMPRA', Dirección: 'Compra', Precio: 100, SL });
    const optimo = {
      columnas: ['Ticker', 'Veredicto', 'Peso óptimo'], filas: [{ Ticker: 'ORCL', 'Peso óptimo': 66.67 }, { Ticker: 'KO', 'Peso óptimo': 33.33 }],
      comparacion: [{ Reparto: 'Mismo riesgo', Sharpe: 1 }], prueba: null, avisos: [], sin_margen: null, dias: 252, desde: '2025-12-20', hasta: '2026-12-22',
    };
    capturas = [{ ...CAPTURA, filas: [fila('ORCL', 95), fila('KO', 90)], optimizacion: { params, resultado: optimo } }];
    ahora = { ...AHORA, filas: [fila('ORCL', 95), fila('KO', 90)] };
    const app = (v: number) => (
      <MantineProvider forceColorScheme="dark">
        <Portafolio versionAjustes={v} />
      </MantineProvider>
    );
    const { rerender } = render(app(0));
    await verGuardados(user);
    await user.click(await screen.findByText('Portafolio 2026-12-22 10:35'));
    await screen.findByRole('table', { name: 'Reparto óptimo' });
    expect(screen.queryByText(/Los Stops han cambiado/)).toBeNull();
    ahora = { ...AHORA, filas: [fila('ORCL', 92), fila('KO', 90)] };
    rerender(app(1));
    expect(await screen.findByText(/Los Stops han cambiado desde que lo guardaste/)).toBeInTheDocument();
    // Los pesos guardados no se tocan.
    expect(screen.getByRole('table', { name: 'Reparto óptimo' })).toHaveTextContent('66.7');
  });

  it('sin datos de ahora, la captura enseña lo que guardó y lo dice', async () => {
    const user = userEvent.setup();
    ahora = { disponible: false, filas: [], modo_replay: true };
    capturas = [CAPTURA];
    render(
      <MantineProvider forceColorScheme="dark">
        <Portafolio />
      </MantineProvider>,
    );
    await verGuardados(user);
    await user.click(await screen.findByText('Portafolio 2026-12-22 10:35'));
    expect(await screen.findByText('$110.50')).toBeInTheDocument();
    expect(screen.getByText('$22,000.00')).toBeInTheDocument();
    expect(screen.getByText(/Todo es del momento en que lo guardaste/)).toBeInTheDocument();
  });

  it('entran todos los activos como compra, sin tabla aparte, con el reparto siempre a la vista, y recuerda qué secciones están abiertas', async () => {
    const user = userEvent.setup();
    window.localStorage.setItem('warren.portafolio', JSON.stringify({ direccion: 'Solo ventas', solo_veredicto: false }));
    const base = fetchMock.getMockImplementation()!;
    const dos = [...RESPUESTA.filas, { Ticker: 'XOM', Sector: 'Energía' }];
    fetchMock.mockImplementation(async (url: string, init?: RequestInit) => (url.startsWith('/api/portafolio?') ? json({ ...RESPUESTA, filas: dos }) : base(url, init)));
    const pintar = () =>
      render(
        <MantineProvider forceColorScheme="dark">
          <Portafolio />
        </MantineProvider>,
      );
    const { unmount } = pintar();
    expect(await screen.findByText('⚖️ Optimizar portafolio')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /Optimizar portafolio/ })).toBeNull();
    expect(screen.getByRole('textbox', { name: 'Objetivo' })).toBeInTheDocument();
    expect(screen.getByText('Solo 1 sector: la diversificación es baja.')).toBeInTheDocument();
    const seccion = () => screen.findByRole('button', { name: /Qué añadir o quitar/ });
    expect(await seccion()).toHaveAttribute('aria-expanded', 'false');
    expect(screen.queryByText(/Activos elegidos/)).toBeNull();
    // Todos como compra, sin selector ni casilla, aunque antes se eligiera otra cosa; la columna que diría siempre «Compra» sobra.
    const pedido = String(fetchMock.mock.calls.map(([u]) => String(u)).find((u) => u.startsWith('/api/portafolio?')));
    expect(pedido).toMatch(/direccion=Solo\+compras&solo_veredicto=false/);
    expect(screen.queryByText('Solo ventas')).toBeNull();
    expect(screen.queryByLabelText('Solo activos con veredicto')).toBeNull();
    expect(screen.queryByRole('columnheader', { name: /Dirección/ })).toBeNull();
    await user.click(await seccion());
    unmount();
    pintar();
    expect(await seccion()).toHaveAttribute('aria-expanded', 'true');
  });

  it('con 0 o 1 activos se ve lo mismo y solo cambia el mensaje', async () => {
    const base = fetchMock.getMockImplementation()!;
    let filas: unknown[] = RESPUESTA.filas;
    fetchMock.mockImplementation(async (url: string, init?: RequestInit) =>
      url.startsWith('/api/portafolio?') ? json({ ...RESPUESTA, filas, resumen: { ...RESPUESTA.resumen, n_activos: filas.length } }) : base(url, init),
    );
    const casos: [unknown[], object, RegExp][] = [
      [RESPUESTA.filas, {}, /Solo entra NVDA y hacen falta al menos 2 activos: sube «Máx. por sector»/],
      [RESPUESTA.filas, { por_sector: true }, /Solo entra NVDA.*sube la cantidad de algún sector/],
      [[], {}, /Ningún activo de tu radar puede entrar/],
      [[], { por_sector: true }, /pon al menos 1 en algún sector/],
      [RESPUESTA.filas, { criterio: '' }, /Elige al menos un criterio/],
    ];
    for (const [f, prefs, mensaje] of casos) {
      filas = f;
      window.localStorage.setItem('warren.portafolio', JSON.stringify(prefs));
      const { unmount } = render(
        <MantineProvider forceColorScheme="dark">
          <Portafolio />
        </MantineProvider>,
      );
      const avisos = await screen.findAllByRole('alert');
      expect(avisos).toHaveLength(1);
      expect(avisos[0]).toHaveTextContent(mensaje);
      expect(screen.getByText('⚖️ Optimizar portafolio')).toBeInTheDocument();
      expect(screen.getByTestId('totales-portafolio')).toHaveTextContent(`${'criterio' in prefs ? 0 : f.length} de 3 activos`);
      // Nada que elegir ni que comparar.
      expect(screen.queryByRole('textbox', { name: 'Objetivo' })).toBeNull();
      expect(screen.queryByText('📊 Comparar métodos')).toBeNull();
      unmount();
    }
    expect(fetchMock.mock.calls.some(([u]) => String(u).includes('optimizar'))).toBe(false);
  });

  it('usa el marco de la cabecera y no tiene uno propio', async () => {
    const pedidos = () => fetchMock.mock.calls.map(([u]) => String(u)).filter((u) => u.startsWith('/api/portafolio?'));
    const con = (marco: string) => (
      <MantineProvider forceColorScheme="dark">
        <MarcoContext.Provider value={{ marco, autoRefresh: false, cambiar: () => {}, guardando: false, error: null }}>
          <Portafolio />
        </MarcoContext.Provider>
      </MantineProvider>
    );
    // Lo que se eligió en el selector que había ya no cuenta.
    window.localStorage.setItem('warren.portafolio', JSON.stringify({ marco: '4h', max_por_sector: 2 }));
    const { rerender } = render(con('1W'));
    expect(await screen.findByText('NVDA', { ignore: '[role="option"] *' })).toBeInTheDocument();
    expect(screen.queryByRole('textbox', { name: 'Marco del veredicto' })).not.toBeInTheDocument();
    expect(pedidos().at(-1)).toMatch(/marco=1W&max_por_sector=2/);
    rerender(con('1D'));
    await waitFor(() => expect(pedidos().at(-1)).toContain('marco=1D'));
  });

  it('alterna entre el mismo máximo y una cantidad para cada sector, y lo recuerda', async () => {
    const user = userEvent.setup();
    const base = fetchMock.getMockImplementation()!;
    const radar = [{ Sector: 'Tecnología', Activos: 'NVDA, AMD, ORCL', N: 3 }, { Sector: 'Salud', Activos: 'LLY', N: 1 }, { Sector: 'Índices', Activos: 'SPY', N: 1 }];
    fetchMock.mockImplementation(async (url: string, init?: RequestInit) =>
      url.startsWith('/api/portafolio?') ? json({ ...RESPUESTA, radar_por_sector: radar }) : base(url, init),
    );
    window.localStorage.setItem('warren.portafolio', JSON.stringify({ max_por_sector: 2 }));
    const pedido = () => new URLSearchParams(String(fetchMock.mock.calls.map(([u]) => String(u)).filter((u) => u.startsWith('/api/portafolio?')).at(-1)).split('?')[1]);
    render(
      <MantineProvider forceColorScheme="dark">
        <Portafolio />
      </MantineProvider>,
    );
    expect(await screen.findByText('NVDA', { ignore: '[role="option"] *' })).toBeInTheDocument();
    expect(screen.queryByRole('textbox', { name: /Tecnología/ })).toBeNull();
    await user.click(screen.getByText('Sector por sector'));
    // Empieza como estaba: 2 como mucho en cada uno y sin índices.
    const valor = (s: RegExp) => (screen.getByRole('textbox', { name: s }) as HTMLInputElement).value;
    expect([valor(/Tecnología \(hay 3\)/), valor(/Salud/), valor(/Índices/)]).toEqual(['2', '1', '0']);
    expect(screen.queryByRole('textbox', { name: 'Máx. por sector' })).toBeNull();
    expect(screen.queryByLabelText('Incluir índices')).toBeNull();
    await user.click(screen.getByRole('textbox', { name: /Tecnología/ }));
    await user.click(await screen.findByRole('option', { name: '3' }));
    await waitFor(() => expect(pedido().getAll('sector')).toEqual(['Tecnología:3']));
    expect(JSON.parse(window.localStorage.getItem('warren.portafolio') ?? '{}')).toMatchObject({ por_sector: true, cantidades: { Tecnología: 3 } });
    // Al volver manda el máximo común, pero las cantidades no se pierden.
    await user.click(screen.getByText('Mismo máximo'));
    await waitFor(() => expect(pedido().getAll('sector')).toEqual([]));
    await user.click(screen.getByText('Sector por sector'));
    expect(valor(/Tecnología/)).toBe('3');
  });

  it('elige con el criterio del selector, lo recuerda y enseña su dato', async () => {
    const user = userEvent.setup();
    const base = fetchMock.getMockImplementation()!;
    fetchMock.mockImplementation(async (url: string, init?: RequestInit) =>
      url.startsWith('/api/portafolio?') && url.includes('criterio=per')
        ? json({
            ...RESPUESTA, criterio: 'per', columnas_criterio: ['PER'], nota_criterio: 'En Replay se elige por «Menos parecidos».',
            columnas: ['Ticker', 'Sector', 'PER'], filas: [{ Ticker: 'NVDA', Sector: 'Tecnología', PER: 41.26 }],
          })
        : base(url, init),
    );
    render(
      <MantineProvider forceColorScheme="dark">
        <Portafolio />
      </MantineProvider>,
    );
    expect(await screen.findByText('NVDA', { ignore: '[role="option"] *' })).toBeInTheDocument();
    expect(fetchMock.mock.calls.some(([u]) => String(u).includes('criterio=parecidos'))).toBe(true);
    await user.click(screen.getByRole('textbox', { name: 'Elegir por' }));
    // Sin ningún criterio no hay activos, aunque la lectura nueva no haya llegado.
    await user.click(await screen.findByText('✓ Menos parecidos'));
    expect(await screen.findByText(/Elige al menos un criterio/)).toBeInTheDocument();
    expect(screen.getByTestId('totales-portafolio')).toHaveTextContent('0 de 3 activos');
    expect(screen.queryByText('Capital necesario')).not.toBeInTheDocument();
    await user.click(screen.getByText('Menos parecidos'));
    expect(await screen.findByText('NVDA', { ignore: '[role="option"] *' })).toBeInTheDocument();
    // «Menos riesgo en conjunto» ya incluye el parecido: sale apagado con el motivo.
    expect(await screen.findByText('Repite «Menos parecidos»')).toBeInTheDocument();
    await user.click(screen.getByText('Menos riesgo en conjunto'));
    expect(fetchMock.mock.calls.some(([u]) => String(u).includes('conjunto'))).toBe(false);
    await user.click(await screen.findByText('Más baratas (PER)'));
    await waitFor(() => expect(fetchMock.mock.calls.some(([u]) => String(u).includes('criterio=parecidos%2Cper'))).toBe(true));
    expect(screen.getByText('Choca con «Más baratas (PER)»')).toBeInTheDocument();
    await user.click(screen.getByText('✓ Menos parecidos'));
    expect(await screen.findByText(/En Replay se elige/)).toBeInTheDocument();
    expect(JSON.parse(window.localStorage.getItem('warren.portafolio') ?? '{}').criterio).toBe('per');
  });

  it('deja añadir varios activos a mano, también sin criterio, y olvida los que salen del radar', async () => {
    const user = userEvent.setup();
    const base = fetchMock.getMockImplementation()!;
    const fila = (Ticker: string, Sector: string) => ({ Ticker, Sector, Dirección: 'Compra' });
    const radar: Record<string, string> = { NVDA: 'Tecnología', AMD: 'Tecnología', XOM: 'Energía', NUEVO: 'Energía' };
    fetchMock.mockImplementation(async (url: string, init?: RequestInit) => {
      if (!url.startsWith('/api/portafolio?')) return base(url, init);
      const q = new URLSearchParams(url.split('?')[1]);
      const mano = (q.get('mano') ?? '').split(',').filter((t) => t in radar && t !== 'NUEVO');
      const de = q.get('criterio') ? ['NVDA', ...mano] : mano;
      return json({
        ...RESPUESTA, criterio: q.get('criterio'), a_mano: mano, a_mano_sin_datos: (q.get('mano') ?? '').includes('NUEVO') ? ['NUEVO'] : [],
        filas: de.map((t) => fila(t, radar[t])), radar_por_sector: [{ Sector: 'Tecnología', Activos: 'NVDA, AMD', N: 2 }, { Sector: 'Energía', Activos: 'XOM, NUEVO', N: 2 }],
      });
    });
    window.localStorage.setItem('warren.portafolio', JSON.stringify({ a_mano: ['VIEJO'] }));
    const guardados = () => JSON.parse(window.localStorage.getItem('warren.portafolio') ?? '{}').a_mano;
    const ultima = () => new URLSearchParams(String(fetchMock.mock.calls.filter(([u]) => String(u).startsWith('/api/portafolio?')).at(-1)![0]).split('?')[1]);
    render(
      <MantineProvider forceColorScheme="dark">
        <Portafolio />
      </MantineProvider>,
    );
    await waitFor(() => expect(guardados()).toEqual([]));
    await user.click(screen.getByRole('textbox', { name: 'Añadir activos' }));
    // El que ya eligió la app no se ofrece.
    expect(await screen.findByRole('option', { name: 'AMD' })).toBeInTheDocument();
    expect(screen.queryByRole('option', { name: 'NVDA' })).toBeNull();
    await user.click(screen.getByRole('option', { name: 'AMD' }));
    await user.click(screen.getByRole('option', { name: 'XOM' }));
    await waitFor(() => expect(ultima().get('mano')).toBe('AMD,XOM'));
    await waitFor(() => expect(screen.getByTestId('totales-portafolio')).toHaveTextContent('3 de 3 activos'));
    await user.click(screen.getByRole('option', { name: 'NUEVO' }));
    expect(await screen.findByText(/NUEVO todavía no tiene datos: entrará/)).toBeInTheDocument();
    expect(guardados()).toEqual(['AMD', 'XOM', 'NUEVO']);
    // Sin criterio quedan solo los añadidos.
    await user.click(screen.getByRole('textbox', { name: 'Elegir por' }));
    await user.click(await screen.findByText('✓ Menos parecidos'));
    await waitFor(() => expect(screen.getByTestId('totales-portafolio')).toHaveTextContent('2 de 3 activos'));
    expect(screen.queryByText(/Elige al menos un criterio/)).toBeNull();
  });

  it('excluye activos de los que eligió la app, y al añadirlos dejan de estar excluidos', async () => {
    const user = userEvent.setup();
    const base = fetchMock.getMockImplementation()!;
    fetchMock.mockImplementation(async (url: string, init?: RequestInit) => {
      if (!url.startsWith('/api/portafolio?')) return base(url, init);
      const q = new URLSearchParams(url.split('?')[1]);
      const lista = (k: string) => (q.get(k) ?? '').split(',').filter(Boolean);
      const de = [...new Set([...['NVDA', 'XOM'].filter((t) => !lista('excluir').includes(t)), ...lista('mano')])];
      return json({
        ...RESPUESTA, criterio: q.get('criterio'), a_mano: lista('mano'), excluidos: lista('excluir'),
        filas: de.map((Ticker) => ({ Ticker, Sector: 'Energía', Dirección: 'Compra' })), radar_por_sector: [{ Sector: 'Energía', Activos: 'NVDA, XOM, AMD', N: 3 }],
      });
    });
    window.localStorage.setItem('warren.portafolio', JSON.stringify({ excluidos: ['VIEJO'], a_mano: ['AMD'] }));
    const prefs = () => JSON.parse(window.localStorage.getItem('warren.portafolio') ?? '{}');
    render(
      <MantineProvider forceColorScheme="dark">
        <Portafolio />
      </MantineProvider>,
    );
    await waitFor(() => expect(prefs().excluidos).toEqual([]));
    await user.click(screen.getByRole('textbox', { name: 'Excluir activos' }));
    expect(await screen.findByRole('option', { name: 'XOM' })).toBeInTheDocument();
    // Los añadidos se quitan de su lista, no de esta.
    expect(screen.queryByRole('option', { name: 'AMD' })).toBeNull();
    await user.click(screen.getByRole('option', { name: 'NVDA' }));
    await user.click(screen.getByRole('option', { name: 'XOM' }));
    expect(await screen.findByText(/Ahora excluyes NVDA, XOM\./)).toBeInTheDocument();
    await user.click(screen.getByRole('textbox', { name: 'Añadir activos' }));
    await user.click(await screen.findByRole('option', { name: 'XOM' }));
    expect(prefs()).toMatchObject({ a_mano: ['AMD', 'XOM'], excluidos: ['NVDA'] });
    await waitFor(() => expect(screen.getByTestId('totales-portafolio')).toHaveTextContent('2 de 3 activos'));
  });

  it('al construir solo salen los pesos, y el guardado dice en cuántas partes entrar y qué hacer con lo que ya tienes', async () => {
    const user = userEvent.setup();
    const base = fetchMock.getMockImplementation()!;
    const filas = ['ORCL', 'KO'].map((Ticker) => ({ Ticker, Sector: 'Salud', Veredicto: 'COMPRA', Dirección: 'Compra', Precio: 100, SL: 90, TP: 130 }));
    const vivo = { ...RESPUESTA, filas, capital: 1000, resumen: { ...RESPUESTA.resumen, inversion_total: 1000 }, resultados: { KO: 'Presenta resultados mañana' } };
    const resultado = {
      columnas: ['Ticker', 'Peso óptimo', 'Monto $', 'Acciones'],
      filas: [{ Ticker: 'ORCL', Dirección: 'Compra', 'Peso óptimo': 70 }, { Ticker: 'KO', Dirección: 'Compra', 'Peso óptimo': 30 }],
      comparacion: [{ Reparto: '⚖️ Óptimo', Sharpe: 1 }], prueba: null, avisos: [], sin_margen: null, dias: 252, desde: '2025-12-20', hasta: '2026-12-22',
    };
    const posiciones = [
      { id: 'a', ticker: 'ORCL', venta: false, acciones: 2, precio: 100, suya: true },
      { id: 'b', ticker: 'INTC', venta: false, acciones: 4, precio: 20, suya: true },
      { id: 'd', ticker: 'KO', venta: false, acciones: 3, precio: 100, suya: false },
    ];
    let falla = true;
    let cabe = false;
    fetchMock.mockImplementation(async (url: string, init?: RequestInit) => {
      if (url.startsWith('/api/portafolio/capturas/como-va')) {
        return json({ c1: { plan: { dias: 5, desde: '2026-12-15', pct: 3.14, iguales: 2.6, spy: 1.8, faltan: [] }, real: { usd: -312.4, pct: -3.1, vendido: 87.6, abierto: -400, spy: 0.4, abiertas: 2, cerradas: 1, ventas: [{ ticker: 'KO', venta: false, acciones: 9, usd: 88 }] } } });
      }
      if (url === '/api/portafolio/capturas/c1/compras') {
        if (falla) {
          falla = false;
          return json({ detail: 'ORCL: el SL no vale. No se registró ninguna.' }, 422);
        }
        return json({ mensaje: '✅ Registrado: 1 compra sumada a las que ya tenías.', aviso: 'Te pasas de tu máximo.' });
      }
      if (url === '/api/portafolio/capturas/c1/posiciones') {
        if (!cabe) {
          cabe = true;
          return json({ detail: 'No se puede añadir KO: son $300.00.' }, 422);
        }
        posiciones[2].suya = true;
        return json({ ok: true });
      }
      if (url.startsWith('/api/portafolio?')) return json(vivo);
      if (url.startsWith('/api/portafolio/ahora')) return json({ ...vivo, posiciones });
      if (url === '/api/portafolio/capturas') {
        const { optimizacion, ...resto } = JSON.parse(String(init?.body)) as { optimizacion: object };
        expect(optimizacion).not.toHaveProperty('partes_activo');
        // Como si después se eligieran 3 partes en el guardado.
        capturas = [{ ...CAPTURA, ...resto, optimizacion: { ...optimizacion, partes: 3 }, columnas: RESPUESTA.columnas }];
        return json({ ok: true, id: 'c1' });
      }
      return url === '/api/portafolio/optimizar' ? json(resultado) : base(url, init);
    });
    render(
      <MantineProvider forceColorScheme="dark">
        <Portafolio />
      </MantineProvider>,
    );
    const tabla = await screen.findByRole('table', { name: 'Reparto óptimo' });
    expect(tabla).toHaveTextContent('70.0 %');
    expect(screen.getByRole('img', { name: 'Presenta resultados mañana' })).toBeInTheDocument();
    // El dinero de cada uno está junto al gráfico; las partes se eligen en el guardado.
    for (const x of ['Monto $', '$700.00', 'Partes']) expect(tabla).not.toHaveTextContent(x);
    expect(screen.getByRole('img', { name: /dona: ORCL: 70.0 % · \$700.00/ })).toBeInTheDocument();
    expect(fetchMock.mock.calls.filter(([u]) => u === '/api/portafolio/optimizar')).toHaveLength(1);
    await user.click(screen.getByRole('button', { name: '💾 Guardar portafolio' }));
    await verGuardados(user);
    await user.click(await screen.findByText('Portafolio 2026-12-22 10:35'));
    expect(await screen.findByText(/Entrar en 3 partes/)).toBeInTheDocument();
    const guardado = screen.getAllByRole('table', { name: 'Reparto óptimo' }).at(-1)!;
    // Son de cada compra, no del reparto: se ven al registrarlas.
    for (const t of ['Acciones', 'SL', 'TP']) {
      expect(tabla).not.toHaveTextContent(t);
      expect(guardado).not.toHaveTextContent(t);
    }
    expect(within(guardado).getAllByRole('columnheader').map((h) => h.textContent)).toEqual(['Ticker', 'Peso', 'Monto $', 'Tienes', 'Partes y entrada', 'Qué hacer']);
    for (const x of ['Comprar $500.00 ($200.00 o $300.00 por parte)', 'Comprar $300.00 ($100.00 por parte)', 'Sobra: vender $80.00', '$700.00']) expect(guardado).toHaveTextContent(x);
    expect(tabla).not.toHaveTextContent('Qué hacer');

    // 📈 Cómo va: en la cabecera lo tuyo y dentro el reparto tal como se guardó.
    expect(screen.getByText('-$312 (-3.1 %)').closest('button')).toHaveTextContent('Tú -$312 (-3.1 %) · SPY +0.4 %');
    expect(screen.getByText(/^💵 Rentabilidad/)).toHaveTextContent('💵 Rentabilidad -3.1 %');
    // En la misma línea que su capital.
    expect(screen.getByText(/^💵 Rentabilidad/).closest('.mantine-Group-root')).toHaveTextContent('Capital del portafolio');
    expect(screen.queryByText(/Este mes/)).toBeNull();
    expect(screen.queryByText(/Ya vendiste|En este portafolio tienes/)).toBeNull();
    expect(screen.getByText(/Este reparto, desde el cierre del 15\/12/)).toHaveTextContent('+3.1 % · SPY +1.8 % · Pesos iguales +2.6 % (5 días de bolsa');

    // 📝 Registrar compras: solo se registra lo que se marca, cada activo en su parte y, si falla, no se pierde lo escrito.
    await user.click(screen.getByRole('button', { name: '📝 Registrar compras' }));
    const compras = await screen.findByRole('table', { name: 'Compras del portafolio' });
    for (const x of ['Parte 2 de 3', 'Parte 1 de 3']) expect(compras).toHaveTextContent(x);
    expect(screen.getByRole('button', { name: 'Marca alguna compra' })).toBeDisabled();
    expect(screen.queryByLabelText('Acciones de ORCL')).toBeNull();
    await user.click(screen.getByLabelText('Marcar todas'));
    expect(screen.getByRole('button', { name: 'Registrar 2 compras' })).toBeEnabled();
    expect(screen.queryByLabelText('Stop de KO')).toBeNull();
    await user.click(screen.getByRole('button', { name: '✏️ Cambiar Stop y objetivo' }));
    // La que se suma a una posición abierta también: viene con los suyos y se pueden cambiar.
    expect(screen.getByLabelText('Stop de ORCL')).toBeInTheDocument();
    expect([screen.getByLabelText('Stop de KO'), screen.getByLabelText('Objetivo de KO')].map((e) => (e as HTMLInputElement).value)).toEqual(['$90', '$130']);
    await user.click(screen.getByLabelText('Ya compré KO'));
    await user.click(screen.getByLabelText('Ya compré ORCL'));
    // También se marca pulsando en la fila.
    await user.click(screen.getByText('Parte 2 de 3'));
    expect(screen.getByLabelText('Ya compré ORCL')).toBeChecked();
    expect(screen.getByLabelText('Acciones de ORCL')).toHaveValue('3');
    await user.clear(screen.getByLabelText('Precio pagado de ORCL'));
    expect(screen.getByRole('button', { name: 'Registrar 1 compra' })).toBeDisabled();
    await user.type(screen.getByLabelText('Precio pagado de ORCL'), '101.5');
    expect(screen.getByTestId('total-compras')).toHaveTextContent('$304.50');
    await user.click(screen.getByRole('button', { name: 'Registrar 1 compra' }));
    expect(await screen.findByText(/No se registró ninguna/)).toBeInTheDocument();
    expect(screen.getByLabelText('Precio pagado de ORCL')).toHaveValue('$101.5');
    await user.click(screen.getByRole('button', { name: 'Registrar 1 compra' }));
    expect(await screen.findByText(/1 compra sumada a las que ya tenías. Te pasas de tu máximo/)).toBeInTheDocument();
    const [, envio] = fetchMock.mock.calls.filter(([u]) => String(u).endsWith('/compras')).at(-1)!;
    expect(JSON.parse(String((envio as RequestInit).body))).toEqual({ compras: [{ ticker: 'ORCL', venta: false, acciones: 3, precio: 101.5, sl: null, tp: null, tenia: 2, cambia_stop: false }] });

    // 🔗 Una que ya tenías pasa a ser de este portafolio con una pulsación.
    // Si no cabe en su capital, lo dice y se queda fuera.
    await user.click(screen.getByRole('button', { name: 'KO · 3 acciones' }));
    expect(await screen.findByText(/No se puede añadir KO/)).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: 'KO · 3 acciones' }));
    await waitFor(() => expect(screen.queryByText(/No se puede añadir KO/)).toBeNull());
    await waitFor(() => expect(screen.queryByRole('button', { name: 'KO · 3 acciones' })).toBeNull());
    await user.hover(tienesDe('KO')!);
    expect(await screen.findByText(/^3 acciones\. Para sacarlas de este portafolio/)).toBeInTheDocument();
    await waitFor(() => expect(guardado).toHaveTextContent('✓ Bien'));
  });

  it('en un guardado: sin sus activos en el radar siguen tus posiciones, avisa del capital y no deja registrar dos veces', async () => {
    const user = userEvent.setup();
    const base = fetchMock.getMockImplementation()!;
    const filas = [{ Ticker: 'ORCL', Dirección: 'Compra', 'Peso óptimo': 60, 'Monto $': 600 }, { Ticker: 'KO', Dirección: 'Compra', 'Peso óptimo': 40, 'Monto $': 400 }];
    capturas = [{ ...CAPTURA, gestion: null, optimizacion: { params: { objetivo: 'sharpe', periodo: '2a' }, resultado: { columnas: ['Ticker', 'Peso óptimo'], filas, comparacion: [], avisos: [], dias: 252, desde: '2025-12-20', hasta: '2026-12-22' } } }];
    const orcl = { id: 'a', ticker: 'ORCL', venta: false, acciones: 6, precio: 100, suya: true };
    const deAhora = { ...AHORA, disponible: false, filas: [], resumen: {}, capital: 1000, posiciones: [orcl] as object[], capital_libre: 100 };
    let responder: (() => void) | null = null;
    let envios = 0;
    fetchMock.mockImplementation(async (url: string, init?: RequestInit) => {
      if (url.endsWith('/compras')) {
        if (!envios++) throw new TypeError('Failed to fetch');
        return json({ mensaje: '✅ Registrado.', aviso: '' });
      }
      if (url.startsWith('/api/portafolio/capturas/como-va')) return json({});
      if (url.startsWith('/api/portafolio/ahora')) {
        if (envios > 1) await new Promise<void>((r) => (responder = r));
        return json(ahora);
      }
      return base(url, init);
    });
    ahora = deAhora;
    const pintar = () => render(<MantineProvider forceColorScheme="dark"><Portafolio /></MantineProvider>);
    const { unmount } = pintar();
    await verGuardados(user);
    await user.click(await screen.findByText('Portafolio 2026-12-22 10:35'));
    await waitFor(() => expect(screen.getAllByRole('table', { name: 'Reparto óptimo' }).at(-1)).toHaveTextContent('✓ Bien'));
    // De KO no tiene nada que decir.
    expect(tienesDe('KO')).toBeNull();
    await user.hover(tienesDe('ORCL')!);
    expect(await screen.findByText(/^6 acciones\./)).toBeInTheDocument();
    unmount();

    ahora = { ...deAhora, disponible: true, filas: [{ Ticker: 'KO', Dirección: 'Compra', Precio: 50 }] };
    pintar();
    await verGuardados(user);
    // Sigue abierto, como estaba.
    await user.click(await screen.findByRole('button', { name: '📝 Registrar compras' }));
    // Una sola compra: sin casilla, ya va marcada.
    expect(await screen.findByText(/más de lo que te queda libre \(\$100.00\)/)).toHaveTextContent('Son $300.00 más');
    // Bloqueada hasta que quepa.
    expect(screen.getByRole('button', { name: 'Registrar 1 compra' })).toBeDisabled();
    await user.clear(screen.getByLabelText('Acciones de KO'));
    await user.type(screen.getByLabelText('Acciones de KO'), '2');
    await user.click(screen.getByRole('button', { name: 'Registrar 1 compra' }));
    expect(await screen.findByText(/No llegó la respuesta de la app/)).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: 'Registrar 1 compra' }));
    expect(await screen.findByText('✅ Registrado.')).toBeInTheDocument();
    // Hasta que llegue lo nuevo no se puede apuntar otra vez lo mismo.
    expect(screen.getByRole('button', { name: '📝 Registrar compras', hidden: true })).toBeDisabled();
    ahora = { ...deAhora, disponible: true, filas: [{ Ticker: 'KO', Precio: 50 }], posiciones: [orcl, { ...orcl, id: 'b', ticker: 'KO', acciones: 8, precio: 50 }] };
    await waitFor(() => expect(responder).not.toBeNull());
    responder!();
    await waitFor(() => expect(tienesDe('KO')).not.toBeNull());
    // Con todo comprado ya no hay nada que registrar.
    expect(screen.queryByRole('button', { name: '📝 Registrar compras', hidden: true })).toBeNull();
  });

  it('cada activo puede entrar en sus propias partes, que se eligen en el guardado', async () => {
    const user = userEvent.setup();
    const base = fetchMock.getMockImplementation()!;
    const filas = [{ Ticker: 'ORCL', Dirección: 'Compra', 'Peso óptimo': 70 }, { Ticker: 'KO', Dirección: 'Compra', 'Peso óptimo': 30 }];
    const resultado = { columnas: ['Ticker', 'Peso óptimo', 'Monto $', 'Acciones'], filas, comparacion: [{ Reparto: '⚖️ Óptimo' }], avisos: [], dias: 252, desde: '2025-12-20', hasta: '2026-12-22' };
    const vivo = {
      ...RESPUESTA, gestion_riesgo_activa: true, capital: 1000, resumen: { ...RESPUESTA.resumen, inversion_total: 1000 }, descartados: [],
      filas: [{ Ticker: 'ORCL', Sector: 'Tecnología', Dirección: 'Compra', Precio: 100 }, { Ticker: 'KO', Sector: 'Consumo básico', Dirección: 'Compra', Precio: 50 }],
    };
    let falla = false;
    let posiciones: object[] = [];
    fetchMock.mockImplementation(async (url: string, init?: RequestInit) => {
      if (url === '/api/portafolio/capturas/c1/partes') {
        if (falla) return json({ detail: 'No se pudieron cambiar las partes.' }, 500);
        const { ticker, partes } = JSON.parse(String(init?.body)) as { ticker: string; partes: number };
        const c = capturas[0] as { optimizacion: { partes_activo: object } };
        capturas = [{ ...c, optimizacion: { ...c.optimizacion, partes_activo: { ...c.optimizacion.partes_activo, [ticker]: partes } } }];
        return json({ ok: true });
      }
      if (url.includes('/como-va')) return json({});
      if (url.startsWith('/api/portafolio?')) return json(vivo);
      if (url.startsWith('/api/portafolio/ahora')) return json({ ...vivo, posiciones, capital_libre: 1000 });
      if (url === '/api/portafolio/capturas') {
        capturas = [{ ...CAPTURA, ...JSON.parse(String(init?.body)), columnas: RESPUESTA.columnas }];
        return json({ ok: true, id: 'c1' });
      }
      return url === '/api/portafolio/optimizar' ? json(resultado) : base(url, init);
    });
    const elegir = async (campo: string, texto: string) => {
      await user.click(screen.getByRole('textbox', { name: campo }));
      await user.click((await screen.findAllByRole('option', { name: texto })).at(-1)!);
    };
    render(<MantineProvider forceColorScheme="dark"><Portafolio /></MantineProvider>);
    const tabla = await screen.findByRole('table', { name: 'Reparto óptimo' });
    await user.click(within(tabla).getByRole('button', { name: 'ORCL' }));
    expect(tomarPeticionActivo()).toBe('ORCL');
    expect(screen.queryByRole('textbox', { name: 'Partes de ORCL' })).toBeNull();
    expect(screen.getByText(/En total inviertes/)).toHaveTextContent('$1,000.00 de los $1,000.00');
    expect(screen.getByRole('img', { name: /dona: ORCL: 70.0 % · \$700.00/ })).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: '💾 Guardar portafolio' }));
    await verGuardados(user);
    await user.click(await screen.findByText('Portafolio 2026-12-22 10:35'));
    const guardado = () => screen.getAllByRole('table', { name: 'Reparto óptimo' }).at(-1)!;
    await waitFor(() => expect(screen.getByRole('textbox', { name: 'Partes de KO' })).toHaveValue('Una vez'));
    await elegir('Partes de ORCL', '7 partes');
    await waitFor(() => expect(guardado()).toHaveTextContent('Comprar $700.00 ($100.00 por parte)'));
    expect(guardado()).toHaveTextContent('Comprar $300.00');
    expect(screen.getByText(/ · Entrar por partes/)).toBeInTheDocument();
    // Si falla se dice.
    await waitFor(() => expect(screen.getByRole('textbox', { name: 'Partes de KO' })).toBeEnabled());
    await elegir('Partes de KO', '3 partes');
    await waitFor(() => expect(guardado()).toHaveTextContent('Comprar $300.00 ($100.00 por parte)'));
    falla = true;
    await waitFor(() => expect(screen.getByRole('textbox', { name: 'Partes de KO' })).toBeEnabled());
    await elegir('Partes de KO', '2 partes');
    expect(await screen.findByText('No se pudieron cambiar las partes.')).toBeInTheDocument();
    expect(screen.getByRole('textbox', { name: 'Partes de KO' })).toHaveValue('3 partes');
    // Con una compra de KO ya hecha, pregunta cómo contar las nuevas, y se guarda lo elegido.
    falla = false;
    posiciones = [{ id: 'k', ticker: 'KO', venta: false, acciones: 2, precio: 50, coste: 100, suya: true, compras: 1, hechas: 1 }];
    avisarPosicionesCambiadas();
    await waitFor(() => expect(guardado()).toHaveTextContent('Comprar $200.00 ($100.00 por parte)'));
    await elegir('Partes de KO', '4 partes');
    expect(await screen.findByRole('button', { name: '4 compras más · 1 acción cada una' })).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: '4 en total, quedan 3 · 1 o 2 acciones cada una' }));
    await waitFor(() => expect(screen.getByRole('textbox', { name: 'Partes de KO' })).toHaveValue('4 partes'));
    const enviado = fetchMock.mock.calls.filter(([u]) => String(u).endsWith('/partes')).at(-1)!;
    expect(JSON.parse(String((enviado[1] as RequestInit).body))).toEqual({ ticker: 'KO', partes: 4, en_total: true, iguales: false });
  });

  it('un guardado trabaja con su capital, que se edita, aunque la gestión de riesgo esté apagada: solo faltan el Stop y el objetivo', async () => {
    const user = userEvent.setup();
    const base = fetchMock.getMockImplementation()!;
    const filas = [{ Ticker: 'ORCL', Dirección: 'Compra', 'Peso óptimo': 60 }, { Ticker: 'KO', Dirección: 'Compra', 'Peso óptimo': 40 }, { Ticker: 'PG', Dirección: 'Compra', 'Peso óptimo': 0 }];
    capturas = [{ ...CAPTURA, capital: 1000, gestion: null, gestion_activa: false, optimizacion: { params: { objetivo: 'sharpe', periodo: '2a' }, partes: 3, resultado: { columnas: ['Ticker', 'Peso óptimo'], filas, comparacion: [], avisos: [], dias: 252, desde: '2025-12-20', hasta: '2026-12-22' } } }];
    ahora = {
      ...AHORA, gestion_riesgo_activa: false, capital: 77, capital_libre: 10, filas: [{ Ticker: 'ORCL', Dirección: 'Compra', Precio: 100 }, { Ticker: 'KO', Dirección: 'Compra', Precio: 50 }],
      posiciones: [{ id: 'a', ticker: 'ORCL', venta: false, acciones: 2, precio: 100, coste: 190, suya: true, compras: 1 }],
    };
    let falla = true;
    fetchMock.mockImplementation(async (url: string, init?: RequestInit) => {
      if (url === '/api/portafolio/capturas/c1/capital') {
        if (falla) return json({ detail: 'No se pudo cambiar el capital.' }, 500);
        capturas = [{ ...(capturas[0] as object), ...(JSON.parse(String(init?.body)) as object) }];
        return json({ ok: true });
      }
      return url.endsWith('/compras') ? json({ mensaje: '✅ Registrado.', aviso: '' }) : url.includes('/como-va') ? json({}) : base(url, init);
    });
    render(<MantineProvider forceColorScheme="dark"><Portafolio /></MantineProvider>);
    await verGuardados(user);
    await user.click(await screen.findByText('Portafolio 2026-12-22 10:35'));
    const reparto = () => screen.getByRole('table', { name: 'Reparto óptimo' });
    await waitFor(() => expect(reparto()).toHaveTextContent('Comprar $400.00 ($100.00 o $150.00 por parte)'));
    for (const x of ['$600.00', '$400.00', '19.8 %', 'Comprar $400.00 ($200.00 por parte)']) expect(reparto()).toHaveTextContent(x);
    // Escape, vacío o el mismo no cambian nada; fuera de los límites o con un fallo se dice sin perder lo escrito.
    const envios = () => fetchMock.mock.calls.filter(([u]) => String(u).endsWith('/capital')).map(([, i]) => JSON.parse(String((i as RequestInit).body)));
    const editar = async (texto: string) => {
      await user.click(screen.getByRole('button', { name: 'Cambiar el capital del portafolio' }));
      await user.clear(screen.getByLabelText('Capital del portafolio'));
      await user.type(screen.getByLabelText('Capital del portafolio'), texto);
    };
    for (const x of ['5000{Escape}', '{Enter}', '1,000{Enter}']) await editar(x);
    expect(envios()).toEqual([]);
    const linea = () => screen.getByText(/^💰 Capital del portafolio/);
    expect(linea()).toHaveTextContent('$1,000.00');
    await editar('9000000{Enter}');
    expect(screen.getByText('Entre $1.00 y $5,000,000.00.')).toBeInTheDocument();
    await user.clear(screen.getByLabelText('Capital del portafolio'));
    await user.type(screen.getByLabelText('Capital del portafolio'), '189{Enter}');
    expect(screen.getByText('No puede ser menos de $190.00: es lo que necesitan las posiciones que ya tiene.')).toBeInTheDocument();
    expect(envios()).toEqual([]);
    await user.clear(screen.getByLabelText('Capital del portafolio'));
    await user.type(screen.getByLabelText('Capital del portafolio'), '2,000{Enter}');
    expect(await screen.findByText('No se pudo cambiar el capital.')).toBeInTheDocument();
    falla = false;
    await user.type(screen.getByLabelText('Capital del portafolio'), '{Enter}');
    await waitFor(() => expect(linea()).toHaveTextContent('$2,000.00'));
    expect(envios()).toEqual([{ capital: 2000 }, { capital: 2000 }]);
    for (const x of ['$1,200.00', '$800.00', /Comprar \$[\d,.]+ \(\$[\d,.]+ o \$[\d,.]+ por parte\)/]) await waitFor(() => expect(reparto()).toHaveTextContent(x));
    await user.click(await screen.findByRole('button', { name: '📝 Registrar compras' }));
    const tabla = await screen.findByRole('table', { name: 'Compras del portafolio' });
    // De ORCL hay $190 de los $400 de la primera parte: aún va por ella.
    expect(within(tabla).getAllByText('Parte 1 de 3')).toHaveLength(2);
    expect(tabla).not.toHaveTextContent('PG');
    await user.click(screen.getByLabelText('Ya compré KO'));
    expect(screen.getByLabelText('Acciones de KO')).toHaveValue('5');
    await user.clear(screen.getByLabelText('Acciones de KO'));
    await user.type(screen.getByLabelText('Acciones de KO'), '3');
    expect(screen.getByLabelText('Precio pagado de KO')).toHaveValue('$50');
    // Sin gestión de riesgo no hay capital que vigilar.
    expect(screen.queryByText(/más de lo que te queda libre/)).toBeNull();
    expect(screen.queryByRole('button', { name: /Stop y objetivo/ })).toBeNull();
    await user.click(screen.getByRole('button', { name: 'Registrar 1 compra' }));
    expect(await screen.findByText('✅ Registrado.')).toBeInTheDocument();
    const [, envio] = fetchMock.mock.calls.filter(([u]) => String(u).endsWith('/compras')).at(-1)!;
    expect(JSON.parse(String((envio as RequestInit).body))).toEqual({ compras: [{ ticker: 'KO', venta: false, acciones: 3, precio: 50, sl: null, tp: null, tenia: 0, cambia_stop: false }] });
  });

  it('optimiza solo con lo elegido, lo repite si cambia algo y captura lo que se ve', async () => {
    const user = userEvent.setup();
    const base = fetchMock.getMockImplementation()!;
    const medidas = { 'Rend. anual': 20, Volatilidad: 12, Sharpe: 1.33, Sortino: 2, Calmar: 3, 'Caída máx.': -6, CVaR: -1.5, Diversificación: 1.4 };
    const dos = [...RESPUESTA.filas, { Ticker: 'XOM', Sector: 'Energía', Veredicto: 'COMPRA', Confluencia: 4, 'Riesgo $': 5 }];
    const resultado = {
      columnas: ['Ticker', 'Veredicto', 'Peso óptimo'],
      filas: [{ Ticker: 'NVDA', Veredicto: 'COMPRA', 'Peso óptimo': 62.5 }, { Ticker: 'XOM', Veredicto: 'COMPRA', 'Peso óptimo': 37.5 }],
      comparacion: [{ Reparto: '⚖️ Óptimo', ...medidas }, { Reparto: 'Pesos iguales', ...medidas }],
      prueba: { dias: 76, desde: '2026-09-01', optimo: { rendimiento: 3.2, volatilidad: 1, caida: -2 }, iguales: { rendimiento: 4.1, volatilidad: 1, caida: -1 } },
      avisos: ['**NVDA** y **XOM** se mueven casi igual'], sin_margen: null,
      dias: 252, desde: '2025-12-20', hasta: '2026-12-22',
    };
    fetchMock.mockImplementation(async (url: string, init?: RequestInit) => {
      if (url.startsWith('/api/portafolio?')) return json({ ...RESPUESTA, filas: dos });
      if (url === '/api/portafolio/capturas') {
        const c = JSON.parse(String(init?.body));
        capturas = [{ ...CAPTURA, ...c, columnas: RESPUESTA.columnas }];
        return json({ ok: true, id: 'c1' });
      }
      return url === '/api/portafolio/optimizar' ? json(resultado) : base(url, init);
    });
    render(
      <MantineProvider forceColorScheme="dark">
        <Portafolio />
      </MantineProvider>,
    );
    await screen.findByText('⚖️ Optimizar portafolio');
    expect(await screen.findAllByText('62.5 %')).toHaveLength(2); // Leyenda de la dona y tabla.
    expect(screen.getByText(/ganó repartir por igual/)).toBeInTheDocument();
    // La señal solo sale en las capturas.
    for (const t of ['Veredicto', 'Confluencia']) expect(screen.getByRole('table', { name: 'Reparto óptimo' })).not.toHaveTextContent(t);
    expect(screen.getByRole('img', { name: /dona: NVDA: 62.5 %/ })).toBeInTheDocument();
    // Todas las medidas van en tarjetas, sin tabla que las repita.
    const tarjetas = screen.getByRole('group', { name: 'Métricas del reparto' });
    expect(tarjetas.children).toHaveLength(8);
    for (const t of ['Sortino', 'Calmar', 'CVaR', 'Diversificación']) expect(tarjetas).toHaveTextContent(t);
    expect(screen.queryByRole('table', { name: 'Comparación de repartos' })).toBeNull();
    const [, init] = fetchMock.mock.calls.find(([u]) => u === '/api/portafolio/optimizar')!;
    // El dinero a repartir es el capital de la gestión, el mismo que se copia al guardarlo.
    expect(JSON.parse(String((init as RequestInit).body))).toMatchObject({
      objetivo: 'sharpe', peso_max: 50, monto: 1000, activos: [{ ticker: 'NVDA', veredicto: 'COMPRA' }, { ticker: 'XOM' }],
    });
    const calculos = () => fetchMock.mock.calls.filter(([u]) => u === '/api/portafolio/optimizar');
    expect(calculos()).toHaveLength(1);
    const capturar = () => screen.getByRole('button', { name: '💾 Guardar portafolio' });
    expect(capturar()).toBeEnabled();
    await user.click(screen.getByRole('textbox', { name: 'Objetivo' }));
    await user.click(await screen.findByText('Máximo rendimiento con volatilidad límite'));
    // Mientras se recalcula no se puede guardar lo de antes.
    expect(capturar()).toBeDisabled();
    expect(screen.getByLabelText('Volatilidad máxima')).toBeInTheDocument();
    // Aquí la tasa libre de riesgo no cambia el reparto: no se pide.
    expect(screen.queryByLabelText('Tasa libre de riesgo')).toBeNull();
    expect(JSON.parse(window.localStorage.getItem('warren.optimizar') ?? '{}').objetivo).toBe('max_rendimiento');
    await waitFor(() => expect(capturar()).toBeEnabled());
    expect(calculos()).toHaveLength(2);
    await user.click(capturar());
    expect(await screen.findByText('💾 Portafolios (1)')).toBeInTheDocument();
    const [, cap] = fetchMock.mock.calls.find(([u]) => u === '/api/portafolio/capturas')!;
    expect(JSON.parse(String((cap as RequestInit).body))).toMatchObject({
      filas: dos, optimizacion: { params: { objetivo: 'max_rendimiento', peso_max: 50 }, resultado },
    });
    expect(screen.getByText('⚖️ Máximo rendimiento con volatilidad límite')).toBeInTheDocument();
    await verGuardados(user);
    await user.click(screen.getByText('Portafolio 2026-12-22 10:35'));
    expect(await screen.findByText(/Peso por activo de 0 % a 50 %/)).toBeInTheDocument();
    // Lo que sirve para decidir el reparto se queda en «Construir portafolio».
    expect(screen.queryByRole('group', { name: 'Métricas del reparto' })).toBeNull();
    expect(screen.getByText(/ganó repartir por igual/)).not.toBeVisible(); // El de la vista de construir, escondida.
  });

  it('de un activo del que saliste se puede decir de volver a comprarlo', async () => {
    const user = userEvent.setup();
    const base = fetchMock.getMockImplementation()!;
    const pedidos: string[] = [];
    fetchMock.mockImplementation(async (url: string, init?: RequestInit) => {
      if (!url.endsWith('/volver')) return base(url, init);
      pedidos.push(`${init?.method} ${url} ${String(init?.body)}`);
      // Con acciones fraccionadas, solo el dinero.
      ahora = { ...AHORA, fraccionadas: true, posiciones: [], vendidas: [] };
      return json({ ok: true });
    });
    const params = { objetivo: 'sharpe', periodo: '1a', peso_min: 0, peso_max: 100, max_sector: 100, tasa_libre: 4, volatilidad_max: 20, rendimiento_min: 10, confianza: 95 };
    const resultado = { columnas: ['Ticker', 'Peso óptimo'], filas: [{ Ticker: 'ORCL', Dirección: 'Compra', 'Peso óptimo': 100 }], comparacion: [{ Reparto: '⚖️ Óptimo' }], prueba: null, avisos: [], sin_margen: null, dias: 0, desde: 'a', hasta: 'b' };
    capturas = [{ ...CAPTURA, capital: 1200, filas: [{ Ticker: 'ORCL', Dirección: 'Compra' }], optimizacion: { params, resultado } }];
    const meses = { bajo: -5, medio: 1, alto: 9, peor: -12, mejor: 14, desde: '2024-12-23', hasta: '2026-12-22', tramos: [{ desde: -20, hasta: 0, pct: 40 }, { desde: 0, hasta: 20, pct: 60 }] };
    ahora = { ...AHORA, posiciones: [], vendidas: [{ ticker: 'ORCL', venta: false, acciones: 10 }], meses };
    render(
      <MantineProvider forceColorScheme="dark">
        <Portafolio />
      </MantineProvider>,
    );
    await verGuardados(user);
    await user.click(await screen.findByText('Portafolio 2026-12-22 10:35'));
    const tabla = await screen.findByRole('table', { name: 'Reparto óptimo' });
    expect(tabla).toHaveTextContent('Vendiste');
    await user.click(screen.getByText('🔔 Campana'));
    expect(screen.getByRole('img', { name: /Campana de la cartera.*\+9.0 % \(\+\$108\)/ })).toBeInTheDocument();
    await user.click(within(tabla).getByRole('button', { name: 'Volver a comprar' }));
    await waitFor(() => expect(tabla).toHaveTextContent('Comprar $1,200.00'));
    await user.hover(within(tabla).getByText('Comprar $1,200.00'));
    expect(await screen.findByText('10 acciones · Apuntar esta compra de ORCL')).toBeInTheDocument();
    expect(within(tabla).queryByRole('button', { name: 'Volver a comprar' })).toBeNull();
    expect(pedidos).toEqual(['PUT /api/portafolio/capturas/c1/volver {"ticker":"ORCL"}']);
    // La campana, sobre su capital; si el servidor no la manda, no se ofrece.
    expect(screen.queryByText('🔔 Campana')).toBeNull();
    // Con todo al día no hay más que decir debajo.
    expect(screen.queryByText(/Precios de ahora/)).toBeNull();
  });

  it('captura con el marco y el precio de ahora, y calcula otra vez cuando hay un cierre nuevo', async () => {
    const user = userEvent.setup();
    const base = fetchMock.getMockImplementation()!;
    let de = { marco: '4h', precio: 100, dia_cierres: '2026-12-22' };
    fetchMock.mockImplementation(async (url: string, init?: RequestInit) => {
      if (url.startsWith('/api/portafolio?')) {
        const filas = ['NVDA', 'XOM'].map((Ticker) => ({ Ticker, Sector: Ticker, Veredicto: 'COMPRA', Dirección: 'Compra', Precio: de.precio }));
        return json({ ...RESPUESTA, ...de, filas });
      }
      if (url === '/api/portafolio/capturas' && init?.method === 'POST') return json({ ok: true, id: 'c1' });
      if (url !== '/api/portafolio/optimizar') return base(url, init);
      return json({
        columnas: ['Ticker', 'Peso óptimo'], filas: [{ Ticker: 'NVDA', 'Peso óptimo': 50 }, { Ticker: 'XOM', 'Peso óptimo': 50 }],
        comparacion: [{ Reparto: '⚖️ Óptimo' }], prueba: null, avisos: [], sin_margen: null, dias: 252, desde: 'a', hasta: 'b',
      });
    });
    const app = (v: number) => (
      <MantineProvider forceColorScheme="dark">
        <Portafolio versionAjustes={v} />
      </MantineProvider>
    );
    const { rerender } = render(app(0));
    const calculos = () => fetchMock.mock.calls.filter(([u]) => u === '/api/portafolio/optimizar');
    await screen.findByRole('button', { name: '💾 Guardar portafolio' });
    de = { ...de, marco: '1D', precio: 130 };
    rerender(app(1));
    // $1,000 a repartir: a $130, 3 acciones de cada uno (a $100 eran 5).
    expect(await screen.findByText('$780.00', { selector: 'b' })).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: '💾 Guardar portafolio' }));
    const guardada = () => fetchMock.mock.calls.find(([u, i]) => u === '/api/portafolio/capturas' && (i as RequestInit)?.method === 'POST');
    await waitFor(() => expect(guardada()).toBeTruthy());
    expect(JSON.parse(String((guardada()![1] as RequestInit).body))).toMatchObject({ marco: '1D', filas: [{ Precio: 130 }, { Precio: 130 }] });
    expect(calculos()).toHaveLength(1);
    de = { ...de, dia_cierres: '2026-12-23' };
    rerender(app(2));
    await waitFor(() => expect(calculos()).toHaveLength(2), { timeout: 2000 });
  });

  it('los repartos sencillos no piden límites y el de mismo riesgo manda la distancia al Stop', async () => {
    const user = userEvent.setup();
    const base = fetchMock.getMockImplementation()!;
    const dos = [{ Ticker: 'NVDA', Sector: 'Tecnología', Veredicto: 'COMPRA', Confluencia: 6.5, 'Parecido al resto': 0.12, Precio: 100, SL: 90 }, { Ticker: 'XOM', Sector: 'Energía', Veredicto: 'COMPRA', Confluencia: -4, 'Parecido al resto': 0.34, Precio: 100, SL: 95 }];
    fetchMock.mockImplementation(async (url: string, init?: RequestInit) => {
      if (url.startsWith('/api/portafolio?')) return json({ ...RESPUESTA, filas: dos, columnas_criterio: ['Parecido al resto'] });
      if (url !== '/api/portafolio/optimizar') return base(url, init);
      return json({
        columnas: ['Ticker', 'Veredicto', 'Peso óptimo'], filas: [{ Ticker: 'NVDA', 'Peso óptimo': 33.33 }, { Ticker: 'XOM', 'Peso óptimo': 66.67 }],
        comparacion: [{ Reparto: 'Mismo riesgo' }, { Reparto: 'Pesos iguales' }], prueba: null, avisos: [], sin_margen: null, dias: 252, desde: 'a', hasta: 'b',
      });
    });
    render(
      <MantineProvider forceColorScheme="dark">
        <Portafolio />
      </MantineProvider>,
    );
    await screen.findByText('⚖️ Optimizar portafolio');
    expect(screen.getByLabelText('Peso máx. por activo')).toBeInTheDocument();
    await user.click(screen.getByRole('textbox', { name: 'Objetivo' }));
    await user.click(await screen.findByText('Mismo riesgo hasta el Stop'));
    for (const t of ['Peso máx. por activo', 'Tasa libre de riesgo', 'Dinero a repartir']) expect(screen.queryByLabelText(t)).toBeNull();
    expect(screen.queryByRole('textbox', { name: 'Histórico' })).toBeNull();
    // $1,000 a repartir: 3 acciones de NVDA, que arriesgan $30, y 6 de XOM, otros $30.
    expect(await screen.findByText('$60.00', { selector: 'b' })).toBeInTheDocument();
    expect(screen.getByText(/Cómo habría ido/)).toBeInTheDocument();
    expect(screen.getByText(/de los \$1,000\.00 a repartir/)).toBeInTheDocument();
    // Por qué se eligió cada activo va en la misma tabla; el precio, no.
    const tabla = screen.getByRole('table', { name: 'Reparto óptimo' });
    for (const t of ['0.12', '0.34']) expect(tabla).toHaveTextContent(t);
    for (const t of ['Precio', 'Acciones', '$100.00']) expect(tabla).not.toHaveTextContent(t);
    const [, init] = fetchMock.mock.calls.filter(([u]) => u === '/api/portafolio/optimizar').at(-1)!;
    expect(JSON.parse(String((init as RequestInit).body))).toMatchObject({ objetivo: 'mismo_riesgo', activos: [{ inversion: 10 }, { inversion: 20 }] });
  });

  it('sin Gestión de Riesgo no se puede usar «Mismo riesgo»: pasa a pesos iguales y vuelve al activarla', async () => {
    const user = userEvent.setup();
    const base = fetchMock.getMockImplementation()!;
    window.localStorage.setItem('warren.optimizar', JSON.stringify({ objetivo: 'mismo_riesgo' }));
    let gestion = false;
    fetchMock.mockImplementation(async (url: string, init?: RequestInit) => {
      const filas = ['NVDA', 'XOM'].map((Ticker) => ({ Ticker, Veredicto: 'COMPRA', Precio: 100, ...(gestion ? { SL: 95 } : {}) }));
      if (url.startsWith('/api/portafolio?')) return json({ ...RESPUESTA, filas, gestion_riesgo_activa: gestion });
      if (url !== '/api/portafolio/optimizar') return base(url, init);
      return json({
        columnas: ['Ticker', 'Peso óptimo'], filas: filas.map((f) => ({ Ticker: f.Ticker, 'Peso óptimo': 50 })),
        comparacion: [{ Reparto: 'Pesos iguales' }], prueba: null, avisos: [], sin_margen: null, dias: 252, desde: 'a', hasta: 'b',
      });
    });
    const app = (v: number) => (
      <MantineProvider forceColorScheme="dark">
        <Portafolio versionAjustes={v} />
      </MantineProvider>
    );
    const pedido = () => {
      const [, init] = fetchMock.mock.calls.filter(([u]) => u === '/api/portafolio/optimizar').at(-1) ?? [];
      return init ? JSON.parse(String((init as RequestInit).body)) : null;
    };
    const { rerender } = render(app(0));
    const selector = await screen.findByRole('textbox', { name: 'Objetivo' });
    expect(selector).toHaveValue('Pesos iguales');
    await waitFor(() => expect(pedido()).toMatchObject({ objetivo: 'iguales', activos: [{ inversion: null }, { inversion: null }] }), { timeout: 2000 });
    // El dinero de cada uno sale igual con ella apagada; lo que depende del Stop, no.
    expect(await screen.findByRole('img', { name: /dona: NVDA: 50.0 % · \$500.00/ })).toBeInTheDocument();
    expect(screen.queryByText(/si todas tocan su SL/)).toBeNull();
    await user.click(selector);
    expect(await screen.findByText('Necesita 💼 Gestión de Riesgo activada')).toBeInTheDocument();
    await user.click(screen.getByText('Mismo riesgo hasta el Stop'));
    expect(selector).toHaveValue('Pesos iguales');
    gestion = true;
    rerender(app(1));
    await waitFor(() => expect(selector).toHaveValue('Mismo riesgo hasta el Stop'));
    await waitFor(() => expect(pedido()).toMatchObject({ objetivo: 'mismo_riesgo' }), { timeout: 2000 });
  });

  it('el peso mínimo no puede pasar de lo que cabe con los activos que hay', async () => {
    const user = userEvent.setup();
    const base = fetchMock.getMockImplementation()!;
    window.localStorage.setItem('warren.optimizar', JSON.stringify({ peso_min: 19, peso_max: 100 }));
    const filas = Array.from({ length: 18 }, (_, i) => ({ Ticker: `T${i}`, Sector: `S${i % 14}`, Veredicto: 'COMPRA', Precio: 100 }));
    fetchMock.mockImplementation(async (url: string, init?: RequestInit) => {
      if (url.startsWith('/api/portafolio?')) return json({ ...RESPUESTA, filas });
      if (url !== '/api/portafolio/optimizar') return base(url, init);
      return json({
        columnas: ['Ticker', 'Peso óptimo'], filas: filas.map((f) => ({ ...f, 'Peso óptimo': 100 / 18 })),
        comparacion: [{ Reparto: '⚖️ Óptimo' }], prueba: null, avisos: [], sin_margen: null, dias: 252, desde: 'a', hasta: 'b',
      });
    });
    render(
      <MantineProvider forceColorScheme="dark">
        <Portafolio />
      </MantineProvider>,
    );
    const campo = await screen.findByLabelText('Peso mín. por activo');
    expect(campo).toHaveValue('5.55 %');
    await waitFor(() => {
      const [, init] = fetchMock.mock.calls.filter(([u]) => u === '/api/portafolio/optimizar').at(-1)!;
      expect(JSON.parse(String((init as RequestInit).body))).toMatchObject({ peso_min: 5.55, peso_max: 100 });
    }, { timeout: 2000 });
    await user.clear(campo);
    await user.type(campo, '19');
    expect(screen.getByText('Máximo 5.55 %')).toBeInTheDocument();
    await user.tab();
    expect(campo).toHaveValue('5.55 %');
  });

  it('si los límites no dejan elegir, lo dice en vez de comparar repartos iguales', async () => {
    const base = fetchMock.getMockImplementation()!;
    const dos = [...RESPUESTA.filas, { Ticker: 'XOM', Sector: 'Energía', Veredicto: 'COMPRA', Confluencia: 4, 'Riesgo $': 5 }];
    fetchMock.mockImplementation(async (url: string, init?: RequestInit) => {
      if (url.startsWith('/api/portafolio?')) return json({ ...RESPUESTA, filas: dos });
      if (url !== '/api/portafolio/optimizar') return base(url, init);
      return json({
        columnas: ['Ticker', 'Peso óptimo'], filas: dos.map((f) => ({ Ticker: f.Ticker, 'Peso óptimo': 50 })),
        comparacion: [{ Reparto: '⚖️ Óptimo', Volatilidad: 20 }, { Reparto: 'Pesos iguales', Volatilidad: 20 }], prueba: null, avisos: [], sin_margen: 'Con 2 activos solo cabe este reparto', dias: 252, desde: 'a', hasta: 'b',
      });
    });
    render(
      <MantineProvider forceColorScheme="dark">
        <Portafolio />
      </MantineProvider>,
    );
    await screen.findByText('⚖️ Optimizar portafolio');
    expect(await screen.findByText('Con 2 activos solo cabe este reparto')).toBeInTheDocument();
    expect(screen.queryByText(/¿Mejora algo\?/)).toBeNull();
    // Las medidas siguen a la vista, sin repetir las de los otros repartos, que son iguales.
    expect(screen.getByRole('group', { name: 'Métricas del reparto' })).toHaveTextContent('Volatilidad20.0 %');
    expect(screen.queryByText(/^Pesos iguales:/)).toBeNull();
  });

  it('en Replay no deja guardar capturas', async () => {
    const base = fetchMock.getMockImplementation()!;
    const dos = [...RESPUESTA.filas, { Ticker: 'XOM', Sector: 'Energía', Veredicto: 'COMPRA' }];
    fetchMock.mockImplementation(async (url: string, init?: RequestInit) => {
      if (url.startsWith('/api/portafolio?')) return json({ ...RESPUESTA, filas: dos, modo_replay: true });
      if (url !== '/api/portafolio/optimizar') return base(url, init);
      return json({
        columnas: ['Ticker', 'Peso óptimo'], filas: dos.map((f) => ({ Ticker: f.Ticker, 'Peso óptimo': 50 })),
        comparacion: [{ Reparto: '⚖️ Óptimo' }], prueba: null, avisos: [], sin_margen: null, dias: 252, desde: 'a', hasta: 'b',
      });
    });
    render(
      <MantineProvider forceColorScheme="dark">
        <Portafolio />
      </MantineProvider>,
    );
    expect(await screen.findByText('NVDA · XOM')).toBeInTheDocument();
    expect(await screen.findByRole('button', { name: '💾 Guardar portafolio' })).toBeDisabled();
  });

  it('explica cuando no hay datos', async () => {
    fetchMock.mockImplementation(async () => json({ ...RESPUESTA, disponible: false, motivo: 'El motor aún no ha publicado velas.' }));
    render(
      <MantineProvider forceColorScheme="dark">
        <Portafolio />
      </MantineProvider>,
    );
    expect(await screen.findByText('El motor aún no ha publicado velas.')).toBeInTheDocument();
  });
});
