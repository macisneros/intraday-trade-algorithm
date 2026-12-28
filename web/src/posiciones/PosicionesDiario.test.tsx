import { act, cleanup, render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MantineProvider } from '@mantine/core';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { MarcoContext } from '../marco/useMarcoGlobal';
import { CurvaGanancia } from './CurvaGanancia';
import { PosicionesDiario } from './PosicionesDiario';
import { consultaDiario } from '../api/cliente';
import {
  CONDICIONES_CIERRE_DEFECTO,
  FILTROS_DIARIO_DEFECTO,
  alcanceGuardado,
  advertenciasCondicionesCierre,
  cssAObjeto,
  AYUDAS_CERRADAS,
  AYUDAS_SETUPS,
  vistaDiario,
  sinEscapes,
  validarCondicionesCierre,
} from './formato';

vi.mock('../api/useEventosWs', () => ({ useEventosWs: () => 'conectado' }));

const VISTA = {
  marco: '5m',
  gestion_riesgo_activa: true,
  params_riesgo: {
    capital: 25000,
    riesgo_pct: 0.01,
    exposicion_max_pct: 50,
    permitir_fraccionadas: false,
    gestion_riesgo_activa: true,
    desaceleracion_activa: true,
    horario_extendido: false,
    capital_disponible_real: 20000,
    capital_disponible_ficticia: 25000,
  },
  condiciones_cierre_default: CONDICIONES_CIERRE_DEFECTO,
  limite_diario: { activo: false, alcanzado: false, alerta_preventiva: false, motivos: [] },
  horario_mercado: {
    en_horario_regular: true,
    es_fin_de_semana: false,
    hora_ny_txt: '2026-12-18 11:00 NY',
    motivo: '',
    ultimo_dia_habil: '2026-12-18',
    fecha_default: '2026-12-18',
    hora_default: '11:00',
  },
  motivos_cierre_validos: ['TP', 'SL', 'Breakeven', 'Desaceleración', 'Condición', 'Cierre EOD', 'Manual'],
  marcos_condicion: ['5m', '15m', '1h', '4h', '1D', '1W'],
  tickers_radar: [{ ticker: 'TSLA', veredicto: 'COMPRA' }],
  tickers_cache: ['AMD'],
  titulo_alertas: '🚨 Toques de SL / TP detectados (barrido de velas post-entrada)',
  alertas: [
    {
      id: 't1',
      ticker: 'AAPL',
      direccion: 'LONG',
      ficticia: false,
      evento_critico: 'SL_TOCADO',
      nivel: 'error' as const,
      texto: '🚨 **AAPL (LONG)** cruzó tu **SL (\\$336.50)**.',
      motivo_sugerido: 'SL',
      precio_sugerido: 336.5,
      nivel_ignorar: 'SL' as const,
      salida_ts_sugerido: '2026-12-18T10:05:00-05:00',
      ultima_vela_ts: '2026-12-18T10:10:00-05:00',
      nota_cierre: null,
      etiqueta_ignorar: '👁️ Mantener abierta (ignorar toque)',
      ayuda_ignorar: 'Marca este toque previo como revisado.',
    },
  ],
  kpis: [{ titulo: 'Posiciones Abiertas', valor: '2', delta: '⚠️ 1 alerta(s) SL/TP', delta_mala: true }],
  abiertas: [
    {
      id: 't1',
      fila: { Ticker: 'AAPL', 'PnL $': '+$80.30', Estado: '🚨 SL tocado' },
      estilos: { 'PnL $': 'color: #4caf50; font-weight: 700;' },
      detalle: {
        id: 't1',
        ticker: 'AAPL',
        direccion: 'LONG' as const,
        ficticia: false,
        marco: '5m',
        setup: 'PULLBACK',
        precio_entrada: 340,
        precio_actual: 348.03,
        sl: 336.5,
        tp: 355,
        cantidad: 10,
        nota: 'entrada inicial',
        en_breakeven: false,
        entrada_ts: '2026-12-18T09:45:00-05:00',
        ultima_vela_ts: '2026-12-18T10:10:00-05:00',
        sl_tocado_ts: '2026-12-18T10:05:00-05:00',
        tp_tocado_ts: '',
        pnl_usd: 80.3,
        r_actual: 2.29,
        inversion_usd: 3400,
        riesgo_abierto_usd: 35,
        veredicto_motor: 'COMPRA',
        confluencia_motor: 5.5,
        impulso_motor: 'Fuerte',
        impulso_pct_motor: 85,
        condicion_activa: false,
        condicion_marco: '5m',
        condicion_resumen: '-',
        condicion_cumplida: false,
        condiciones_cierre: CONDICIONES_CIERRE_DEFECTO,
        etiqueta_selector: 'AAPL · LONG (10 @ $340.00 · SL $336.50 · TP $355.00 · 18/12 09:45)',
        en_ganancia: true,
        puede_be: true,
        help_be: 'Mover SL a entrada',
        marco_trailing: '5m',
        niveles_trailing: [
          { id: 'mas_1r', etiqueta: '+1R', sl: 343.5, bloquea_ganancia: true, r_protegido: 1.0, pnl_protegido_usd: 35 },
        ],
      },
    },
    {
      id: 't2',
      fila: { Ticker: 'NVDA', 'PnL $': '-$1,200.00', Estado: '🟢 En curso' },
      estilos: {},
      detalle: {
        id: 't2',
        ticker: 'NVDA',
        direccion: 'LONG' as const,
        ficticia: false,
        marco: '5m',
        setup: '-',
        precio_entrada: 130,
        precio_actual: 118,
        sl: 115,
        tp: 145,
        cantidad: 100,
        nota: '',
        en_breakeven: false,
        entrada_ts: '2026-12-18T09:50:00-05:00',
        ultima_vela_ts: '2026-12-18T10:10:00-05:00',
        sl_tocado_ts: '',
        tp_tocado_ts: '',
        pnl_usd: -1200,
        r_actual: -0.8,
        inversion_usd: 13000,
        riesgo_abierto_usd: 1500,
        veredicto_motor: 'NEUTRAL',
        confluencia_motor: 0,
        impulso_motor: '-',
        impulso_pct_motor: 0,
        condicion_activa: false,
        condicion_marco: '5m',
        condicion_resumen: '-',
        condicion_cumplida: false,
        condiciones_cierre: CONDICIONES_CIERRE_DEFECTO,
        etiqueta_selector: 'NVDA · LONG (100 @ $130.00 · SL $115.00 · TP $145.00 · 18/12 09:50)',
        en_ganancia: false,
        puede_be: false,
        help_be: 'Solo en ganancia',
        marco_trailing: '5m',
        niveles_trailing: [],
      },
    },
  ],
  aviso_eod: '⏰ Cerca del cierre de mercado NY (16:00): tienes **2** posición(es) intradía abierta(s). Puedes cerrar todo de una vez con **Cierre masivo (Flat EOD)** abajo.',
  eod: {
    en_ventana: true,
    n_intradia: 2,
    n_cerrables: 2,
    n_total: 2,
    n_ficticias: 0,
    pnl_estimado: -1119.7,
    pnl_estimado_txt: '-$1,119.70',
    sin_precio: [],
  },
  diario: {
    total: 1,
    n_filtradas: 1,
    rango_txt: 'Todo (2026-12-07 → 2026-12-09)',
    rango_invertido: false,
    fecha_min: '2026-12-07',
    fecha_max: '2026-12-09',
    ganancia_bruta: '+$10.00',
    perdida_bruta: '$0.00',
    ganancia_neta: '+$10.00',
    metricas: [{ titulo: 'Win Rate', valor: '100.0%', delta: null, delta_mala: false }],
    curva: [
      { etiqueta: 'Inicio', acumulado: 0, detalle: 'Inicio' },
      { etiqueta: '#1 SKYD', acumulado: 10, detalle: '#1 SKYD' },
    ],
    filas: [
      {
        id: 'c1',
        fila: { 'Salida NY': '09/12 14:23', Ticker: 'SKYD', Marco: '5m', 'PnL $': '+$10.00' },
        estilos: {},
        detalle: {
          id: 'c1',
          ticker: 'SKYD',
          direccion: 'LONG',
          ficticia: false,
          motivo_cierre: 'Manual',
          nota: 'nota previa',
          salida_ts: '2026-12-09T14:23:00-05:00',
          pnl_usd_realizado: 10,
          etiqueta_selector: '09/12 14:23 · SKYD (LONG) · Manual · +$10.00',
        },
      },
    ],
    setups: [],
    opciones_tickers: ['SKYD'],
    opciones_motivos: ['Manual'],
    opciones_sectores: ['Energía', 'Tecnología'],
    favoritos: ['AAPL'],
  },
};

/** ✏️ Abre la edición de la primera operación cerrada de la tabla pulsando su fila. */
async function abrirCerrada(user: ReturnType<typeof userEvent.setup>) {
  const tabla = await screen.findByRole('table', { name: 'Operaciones cerradas' });
  await user.click(within(tabla).getAllByRole('row')[1].querySelectorAll('td')[2]);
  await screen.findByText('✏️ Editar operación cerrada');
}

/** ⚙️ Abre la gestión de una posición abierta pulsando su fila en la tabla. */
async function abrirGestion(user: ReturnType<typeof userEvent.setup>, ticker = 'AAPL') {
  const tabla = await screen.findByRole('table', { name: 'Posiciones abiertas' });
  await user.click(within(tabla).getAllByText(ticker)[0]);
  await screen.findByText('⚙️ Gestionar Posición Abierta');
}

describe('formato de posiciones', () => {
  it('convierte estilos, quita escapes y valida condiciones de cierre', () => {
    expect(cssAObjeto('background-color: #7a1c1c; font-weight: 700;')).toEqual({ backgroundColor: '#7a1c1c', fontWeight: '700' });
    expect(sinEscapes('SL (\\$336.50)')).toBe('SL ($336.50)');

    const errY = validarCondicionesCierre({
      ...CONDICIONES_CIERRE_DEFECTO,
      activa: true,
      logica: 'Y',
      en_desacelerando: true,
      en_neutral: true,
    });
    expect(errY.length).toBeGreaterThan(0);

    const avO = advertenciasCondicionesCierre({
      ...CONDICIONES_CIERRE_DEFECTO,
      activa: true,
      logica: 'O',
      en_neutral: true,
      en_quiebre_brusco: true,
      en_senal_contraria: false,
    });
    expect(avO.length).toBe(1);
  });
});

describe('tablas del Diario', () => {
  const op = (id: string, salida: string, ts: string, pnl: string) => ({
    id,
    fila: { 'Salida NY': salida, Ticker: id, 'PnL $': pnl },
    detalle: { salida_ts: ts },
  });
  const filas = [
    op('ENE', '05/01 10:00', '2027-01-05T10:00:00-05:00', '+$5.00'),
    op('DIC', '22/12 13:45', '2026-12-22T13:45:00-05:00', '-$20.00'),
    op('NOV', '30/11 09:45', '2026-11-30T09:45:00-05:00', '+$1,200.00'),
  ];

  it('ordena la salida por su fecha completa y filtra por lo que se ve', () => {
    const ids = (m: Parameters<typeof vistaDiario>[1]) => vistaDiario(filas, m).map((f) => f.id);
    expect(ids({ flt: [], ord: [{ col: 'Salida NY', asc: true }] })).toEqual(['NOV', 'DIC', 'ENE']);
    expect(ids({ flt: [{ col: 'Salida NY', op: 'contiene', val: '22/12' }], ord: [] })).toEqual(['DIC']);
    expect(ids({ flt: [{ col: 'PnL $', op: '>', val: 0 }], ord: [{ col: 'PnL $', asc: false }] })).toEqual(['NOV', 'ENE']);
    // En las abiertas, la entrada también.
    const abiertas = filas.map((f) => ({ id: f.id, fila: { 'Entrada NY': f.fila['Salida NY'] }, detalle: { entrada_ts: f.detalle.salida_ts } }));
    expect(vistaDiario(abiertas, { flt: [], ord: [{ col: 'Entrada NY', asc: true }] }).map((f) => f.id)).toEqual(['NOV', 'DIC', 'ENE']);
  });

  it('filtra y ordena por sector, con los que no lo tienen al final', () => {
    const sector = (t: unknown) => ({ ENE: 'Tecnología', DIC: 'Energía' })[String(t)] ?? 'Sin sector';
    const ids = (m: Parameters<typeof vistaDiario>[1]) => vistaDiario(filas, m, sector).map((f) => f.id);
    expect(ids({ flt: [{ col: 'Sector', op: 'es', val: ['Energía', 'Sin sector'] }], ord: [] })).toEqual(['DIC', 'NOV']);
    expect(ids({ flt: [], ord: [{ col: 'Sector', asc: true }] })).toEqual(['DIC', 'ENE', 'NOV']);
    expect(ids({ flt: [], ord: [{ col: 'Sector', asc: false }] })).toEqual(['ENE', 'DIC', 'NOV']);
  });

  it('explica todas las columnas que envía la API', () => {
    // Las mismas de `fila_cerrada` (nucleo/posiciones_vista.py) y `resumen_cerradas_por_setup` (positions_manager.py).
    const cerradas = 'Salida NY|Ticker|Tipo|Dir.|Setup|Marco|Entrada|Salida|Cant.|Motivo|PnL $|PnL %|R|Nota';
    const setups = 'Setup|Ops|Win Rate|R prom.|R total|Profit Factor|PnL $';
    expect(cerradas.split('|').filter((c) => !AYUDAS_CERRADAS[c])).toEqual([]);
    expect(setups.split('|').filter((c) => !AYUDAS_SETUPS[c])).toEqual([]);
  });
});

describe('PosicionesDiario', () => {
  let fetchMock: ReturnType<typeof vi.fn>;

  beforeEach(() => {
    window.localStorage.clear();
    fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      const method = (init?.method ?? 'GET').toUpperCase();
      if (url.startsWith('/api/posiciones/vista')) {
        return new Response(JSON.stringify(VISTA), { status: 200, headers: { 'Content-Type': 'application/json' } });
      }
      if (url.startsWith('/api/posiciones/plan-radar')) {
        return new Response(
          JSON.stringify({
            plan: {
              ticker: 'TSLA',
              direccion: 'LONG',
              precio_entrada: 250,
              cantidad: 10,
              sl: 245,
              tp: 260,
              setup: 'RUPTURA',
              marco: '5m',
              veredicto: 'COMPRA',
              confluencia: 6,
              entrada_ts: '2026-12-18T11:00:00-05:00',
            },
            capital_disponible: 20000,
            tope_exposicion: 12500,
          }),
          { status: 200, headers: { 'Content-Type': 'application/json' } },
        );
      }
      if (url.startsWith('/api/posiciones/calcular-tamano')) {
        return new Response(
          JSON.stringify({
            cantidad: 10,
            inversion_real: 1000,
            sobrante_usd: 50,
            solo_enteras: true,
            error: null,
            caption: '🧮 $1,050.00 ÷ $100.00 = 10 acc. enteras · Inversión real: $1,000.00 (sobrante: $50.00)',
          }),
          { status: 200, headers: { 'Content-Type': 'application/json' } },
        );
      }
      if (method !== 'GET') {
        return new Response(JSON.stringify({ mensaje: `OK ${method} ${url}` }), {
          status: 200,
          headers: { 'Content-Type': 'application/json' },
        });
      }
      return new Response(JSON.stringify({}), { status: 200, headers: { 'Content-Type': 'application/json' } });
    });
    vi.stubGlobal('fetch', fetchMock);
  });

  afterEach(() => vi.unstubAllGlobals());

  it('muestra alertas, KPIs, abiertas y diario sin el aviso de Streamlit, y permite cerrar/ignorar desde alerta', async () => {
    const user = userEvent.setup();
    render(
      <MantineProvider forceColorScheme="dark">
        <PosicionesDiario />
      </MantineProvider>,
    );
    expect(await screen.findByText(/cruzó tu/)).toHaveTextContent('SL ($336.50)');
    expect(screen.queryByText(/se siguen haciendo en Streamlit/i)).not.toBeInTheDocument();
    expect(screen.getByText('⚠️ 1 alerta(s) SL/TP')).toBeInTheDocument();

    const abiertas = screen.getByRole('table', { name: 'Posiciones abiertas' });
    expect(within(abiertas).getByText('+$80.30')).toHaveStyle({ color: '#4caf50' });
    expect(screen.getByRole('table', { name: 'Operaciones cerradas' })).toHaveTextContent('SKYD');
    expect(screen.getByRole('img', { name: 'Ganancia neta acumulada' })).toBeInTheDocument();

    // Cerrar desde la alerta con motivo/precio sugeridos
    await user.click(screen.getByRole('button', { name: /Confirmar cierre por SL/ }));
    await waitFor(() =>
      expect(
        fetchMock.mock.calls.some(([u, o]) => String(u) === '/api/posiciones/t1/cerrar' && o?.method === 'POST'),
      ).toBe(true),
    );

    // Ignorar toque desde la alerta
    await user.click(screen.getByRole('button', { name: /Mantener abierta \(ignorar toque\)/ }));
    await waitFor(() =>
      expect(
        fetchMock.mock.calls.some(([u, o]) => String(u) === '/api/posiciones/t1/ignorar-alerta' && o?.method === 'POST'),
      ).toBe(true),
    );
  });

  it('muestra la curva en capital, pregunta una vez por los cierres antiguos y corrige el capital de un cierre', async () => {
    const user = userEvent.setup();
    const base = fetchMock.getMockImplementation() as (u: RequestInfo | URL, o?: RequestInit) => Promise<Response>;
    const fila = VISTA.diario.filas[0];
    const vista = {
      ...VISTA,
      diario: {
        ...VISTA.diario,
        curva: [
          { etiqueta: 'Inicio', acumulado: 0, capital: 20000, detalle: 'Inicio' },
          { etiqueta: '#1 SKYD', acumulado: 10, acumulado_pct: '+0.05%', capital: 20010, detalle: '#1 SKYD' },
        ],
        capital: {
          valor: '$20,010.00',
          pct: '+0.05%',
          crece: 0.05,
          detalle: 'empezaste con $20,000.00',
          pendiente: { n: 3, capital: 20010, ticker: 'ORCL', pnl: 96.14 },
        },
        filas: [{ ...fila, detalle: { ...fila.detalle, precio_salida: 11, capital_cierre: 20000 } }],
      },
    };
    fetchMock.mockImplementation(async (u: RequestInfo | URL, o?: RequestInit) =>
      String(u).startsWith('/api/posiciones/vista') ? new Response(JSON.stringify(vista), { status: 200 }) : base(u, o),
    );
    const cuerpo = (ruta: string) => {
      const c = fetchMock.mock.calls.find(([u]) => String(u) === ruta);
      return c ? JSON.parse(String(c[1]?.body)) : null;
    };
    render(
      <MantineProvider forceColorScheme="dark">
        <PosicionesDiario />
      </MantineProvider>,
    );
    expect(await screen.findByRole('img', { name: 'Capital de la cuenta' })).toBeInTheDocument();
    await user.hover(screen.getAllByTestId('punto-curva')[1]);
    expect(await screen.findByText('Capital: $20,010.00')).toBeInTheDocument();
    expect(screen.getByText('Ganado hasta aquí: +$10.00 (+0.05% de la cuenta)')).toBeInTheDocument();
    expect(screen.getByText(/ya cuentan el resultado de/)).toHaveTextContent('$20,010.00');
    expect(screen.getByText('Capital: $20,010.00')).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: 'No, súmalo' }));
    await waitFor(() => expect(cuerpo('/api/posiciones/cerradas/rellenar-capital')).toEqual({ incluye_ultimo: false }));

    await abrirCerrada(user);
    const campo = await screen.findByLabelText(/^Capital al cerrar \(\$\)/);
    expect(campo).toHaveValue('20,000');
    await user.clear(campo);
    await user.type(campo, '21000');
    await user.click(screen.getByRole('button', { name: /Guardar cambios/ }));
    await waitFor(() => expect(cuerpo('/api/posiciones/cerradas/c1')).toMatchObject({ capital_cierre: 21000 }));
    expect(cuerpo('/api/posiciones/cerradas/c1')).not.toHaveProperty('precio_salida');

    // Con un filtro que deja cierres fuera, el globo dice que el capital es solo con esas operaciones.
    cleanup();
    render(
      <MantineProvider forceColorScheme="dark">
        <CurvaGanancia puntos={vista.diario.curva} parcial />
      </MantineProvider>,
    );
    await user.hover(screen.getAllByTestId('punto-curva')[1]);
    expect(await screen.findByText('Capital solo con estas operaciones: $20,010.00')).toBeInTheDocument();
  });

  it('compara con el SPY y dice si es ventaja o suerte en todos los marcos; la caída del SPY, solo si llega', async () => {
    const base = fetchMock.getMockImplementation() as typeof fetch;
    const v = JSON.parse(await (await base('/api/posiciones/vista')).text());
    const ventaja = { unidad: '%', media: 0.8, margen: 1.1, estado: 'suerte', faltan: 0 };
    const grupo = {
      grupo: 'Mañana', n: 25, ganadoras: 15, perdedoras: 10, win_rate: 60, pnl_total: 100, expectativa_usd: 4, expectativa_r: null,
      n_con_r: 0, fiabilidad: '🟠 baja', ventaja,
    };
    const vista = (marco: string) => ({
      ...v,
      marco,
      caida_mercado:
        marco === '1D'
          ? {
              caida: 2, usd: -180.5, ficticias: true, sin_datos: [], parecidas: [{ tickers: ['NVDA', 'AMD'], peso: 70 }],
              filas: [{ ticker: 'NVDA', beta: 1.8, usd: -180.5 }],
            }
          : null,
      diario: {
        ...v.diario,
        curva: [
          { etiqueta: 'Inicio', acumulado: 0, capital: 20000, spy: 20000, detalle: 'Inicio' },
          { etiqueta: '#1 A', acumulado: 10, capital: 20010, spy: 19950, fecha: '2026-12-21', detalle: '#1 A' },
        ],
        capital: {
          valor: '$20,010.00', pct: '+0.05%', crece: 0.05, detalle: '', pendiente: null,
          spy: { diferencia: 60, detalle: 'tú +0.05% · SPY -0.25%' },
        },
        estadisticas: {
          min_fiables: 20,
          totales: {
            n: 25, pocas_operaciones: false, expectativa_usd: 4, expectativa_r: null, n_con_r: 0, ganancia_media: 10, perdida_media: -5,
            payoff: 2, drawdown: { usd: 0, pct: null, fecha: '' }, rachas: { ganadoras: 3, perdedoras: 2 },
            duracion_ganadoras_min: 10, duracion_perdedoras_min: 10, pct_con_sl: 0, n_con_sl: 0, ventaja,
          },
          grupos: { hora: [grupo], dia: [], direccion: [], marco: [], activo: [], cierre: [], stop: [] },
          senal: { n_con_dato: 0, n_sin_dato: 25, por_prob: [], por_ev: [] },
          mfe_mae: { n_con_velas: 0, n_sin_velas: 25, filas: [] },
        },
      },
    });
    let marco = '1D';
    fetchMock.mockImplementation(async (u: RequestInfo | URL, o?: RequestInit) =>
      String(u).startsWith('/api/posiciones/vista') ? new Response(JSON.stringify(vista(marco)), { status: 200 }) : base(u, o),
    );
    const pinta = () =>
      render(
        <MantineProvider forceColorScheme="dark">
          <PosicionesDiario />
        </MantineProvider>,
      );
    pinta();
    expect(await screen.findByText('Si el SPY cae 2 %')).toBeInTheDocument();
    expect(screen.getByText('-$180.50')).toBeInTheDocument();
    expect(screen.getByText('aprox., en tus posiciones ficticias')).toBeInTheDocument();
    expect(screen.getByText(/NVDA, AMD se mueven muy parecido: juntas son el 70 %/)).toBeInTheDocument();
    expect(screen.getByText('Contra el SPY').parentElement).toHaveTextContent('+$60.00');
    expect(screen.getByText('+0.80 ± 1.10 %')).toBeInTheDocument();
    expect(screen.getAllByText(/todavía puede ser suerte/).length).toBeGreaterThan(0);
    expect(screen.getByTestId('linea-spy')).toBeInTheDocument();
    cleanup();
    marco = '5m';
    pinta();
    expect(await screen.findByText('Rachas')).toBeInTheDocument();
    expect(screen.queryByText('Si el SPY cae 2 %')).not.toBeInTheDocument();
    expect(screen.getByText('Contra el SPY')).toBeInTheDocument();
    expect(screen.getAllByText('¿Ventaja o suerte?').length).toBeGreaterThan(0);
    expect(screen.getByTestId('linea-spy')).toBeInTheDocument();
  });

  it('con 100 operaciones la curva enseña unas pocas fechas y solo el punto bajo el cursor', async () => {
    const user = userEvent.setup();
    const puntos = Array.from({ length: 101 }, (_, i) => ({
      etiqueta: i ? `#${i} AAPL` : 'Inicio',
      acumulado: i,
      capital: 20000 + i,
      fecha: i ? new Date(Date.UTC(2026, 6, 1 + i)).toISOString().slice(0, 10) : undefined,
      detalle: i ? `#${i} AAPL` : 'Inicio del periodo',
    }));
    const { container } = render(
      <MantineProvider forceColorScheme="dark">
        <CurvaGanancia puntos={puntos} />
      </MantineProvider>,
    );
    const textos = [...container.querySelectorAll('svg text')].map((t) => t.textContent);
    expect(textos).toHaveLength(2 + 7);
    expect(textos).toContain('2 jul');
    expect(textos).toContain('9 oct');
    expect(container.querySelectorAll('circle')).toHaveLength(0);
    await user.hover(screen.getAllByTestId('punto-curva')[50]);
    expect(await screen.findByText('Capital: $20,050.00')).toBeInTheDocument();
    expect(container.querySelectorAll('circle')).toHaveLength(1);
  });

  it('con más de 150 operaciones el globo va por día y la línea las sigue dibujando todas', async () => {
    const user = userEvent.setup();
    // 20 días con 10 cierres de $5 cada uno; el último día se metieron $100 (su propio punto).
    const puntos: Parameters<typeof CurvaGanancia>[0]['puntos'] = Array.from({ length: 201 }, (_, i) => ({
      etiqueta: i ? `#${i} AAPL` : 'Inicio',
      acumulado: i * 5,
      capital: 20000 + i * 5 + (i > 195 ? 100 : 0),
      fecha: i ? `2026-11-${String(Math.ceil(i / 10)).padStart(2, '0')}` : undefined,
      detalle: i ? `#${i} AAPL · PnL: +$5.00` : 'Inicio del periodo',
    }));
    puntos.splice(196, 0, { etiqueta: '💵 Depósito', acumulado: 975, capital: 21075, fecha: '2026-11-20', detalle: '💵 Depósito: +$100.00', movimiento: 100 });
    const { container } = render(
      <MantineProvider forceColorScheme="dark">
        <CurvaGanancia puntos={puntos} />
      </MantineProvider>,
    );
    expect(screen.getAllByTestId('punto-curva')).toHaveLength(21);
    expect(container.querySelector('path[fill="none"]')?.getAttribute('d')?.match(/[ML]/g)).toHaveLength(202);
    await user.hover(screen.getAllByTestId('punto-curva')[20]);
    expect(await screen.findByText('Capital: $21,100.00')).toBeInTheDocument();
    expect(screen.getByText('20 nov 26: 10 operaciones, +$50.00')).toBeInTheDocument();
    expect(screen.getByText('#191 AAPL: +$5.00')).toBeInTheDocument();
    expect(screen.getByText('y 2 más')).toBeInTheDocument();
    expect(screen.getByText('💵 Depósito: +$100.00')).toBeInTheDocument();
  });

  it('si no se ganó ni se perdió nada, la curva va por el centro y no pegada arriba', () => {
    const punto = (etiqueta: string) => ({ etiqueta, acumulado: 0, capital: 22768.72, detalle: etiqueta, fecha: '2026-12-25' });
    const { container } = render(
      <MantineProvider>
        <CurvaGanancia puntos={[punto('Inicio'), punto('#1 SNDK')] as never} />
      </MantineProvider>,
    );
    expect(screen.getAllByText('$22,768.72')).toHaveLength(1);
    expect(container.querySelector('path[stroke]')?.getAttribute('d')).toBe('M78.0,102.0 L888.0,102.0');
  });

  it('con años de operaciones el globo va por semana y después por mes', async () => {
    const user = userEvent.setup();
    // Dos cierres cada día desde el lunes 4 de enero de 2027: uno gana $10 y otro pierde $4.
    const serie = (dias: number) =>
      Array.from({ length: dias * 2 + 1 }, (_, i) => ({
        etiqueta: i ? `#${i} AAPL` : 'Inicio',
        acumulado: Math.ceil(i / 2) * 10 - Math.floor(i / 2) * 4,
        fecha: i ? new Date(Date.UTC(2027, 0, 4 + Math.ceil(i / 2) - 1)).toISOString().slice(0, 10) : undefined,
        detalle: i ? `#${i} AAPL` : 'Inicio del periodo',
      }));
    const pinta = (dias: number) =>
      render(
        <MantineProvider forceColorScheme="dark">
          <CurvaGanancia puntos={serie(dias)} />
        </MantineProvider>,
      );
    pinta(52 * 7);
    expect(screen.getAllByTestId('punto-curva')).toHaveLength(53);
    await user.hover(screen.getAllByTestId('punto-curva')[1]);
    expect(await screen.findByText('Semana del 4 ene 27: 14 operaciones, +$42.00')).toBeInTheDocument();
    expect(screen.getByText('7 ganadoras')).toBeInTheDocument();
    expect(screen.getByText('La mejor, #1 AAPL: +$10.00')).toBeInTheDocument();
    expect(screen.getByText(/^La peor, #\d+ AAPL: -\$4\.00$/)).toBeInTheDocument();
    cleanup();
    // Cuatro años: 208 semanas ya no caben.
    pinta(4 * 364);
    expect(screen.getAllByTestId('punto-curva')).toHaveLength(49);
    await user.hover(screen.getAllByTestId('punto-curva')[2]);
    expect(await screen.findByText('feb 27: 56 operaciones, +$168.00')).toBeInTheDocument();
  });

  it('filtra las cerradas con su menú y no ordena al pulsar la cabecera', async () => {
    const user = userEvent.setup();
    window.localStorage.setItem(
      'warren.tc.pos_cerradas',
      JSON.stringify({ ord: [], flt: [{ col: 'Marco', op: 'es', val: ['OTRO'] }] }),
    );
    render(
      <MantineProvider forceColorScheme="dark">
        <PosicionesDiario />
      </MantineProvider>,
    );
    expect(await screen.findByText(/Ninguna operación cerrada cumple/)).toBeInTheDocument();
    expect(screen.getByText('0 de 1 operaciones')).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: 'Quitar filtro 1' }));
    const tabla = await screen.findByRole('table', { name: 'Operaciones cerradas' });
    // La casilla de la cabecera marca las de la tabla, y sale lo que se puede hacer con todas.
    await user.click(screen.getByLabelText('Seleccionar todas en Operaciones cerradas'));
    expect(screen.getByText('☑️ 1 operación(es) marcada(s)')).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: 'Desmarcar' }));
    expect(screen.queryByText(/operación\(es\) marcada/)).toBeNull();
    expect(tabla).toHaveTextContent('SKYD');
    expect(within(tabla).queryByText('Marco')).toBeNull(); // Solo está en el menú.
    expect(within(tabla).queryByRole('button')).not.toBeInTheDocument();
    const abiertas = screen.getByRole('table', { name: 'Posiciones abiertas' });
    expect(within(abiertas).queryByRole('button')).not.toBeInTheDocument();
    // Lo que ya se filtra arriba del Diario solo se puede ordenar desde el menú.
    await user.click(screen.getByRole('button', { name: 'Filtros y ordenamiento (pos_cerradas)' }));
    const opciones = async (nombre: string) => {
      await user.click(screen.getByRole('textbox', { name: nombre }));
      const textos = (await screen.findAllByRole('option')).map((o) => o.textContent);
      await user.keyboard('{Escape}');
      return textos;
    };
    const paraFiltrar = await opciones('Columna de filtro (pos_cerradas)');
    expect(paraFiltrar).not.toContain('Ticker');
    expect(paraFiltrar).toContain('Marco');
    const paraOrdenar = await opciones('Columna de orden (pos_cerradas)');
    expect(paraOrdenar).toContain('Ticker');
    expect(paraOrdenar).not.toContain('Marco');
  });

  it('↩️ lo borrado se puede devolver desde el aviso y, al volver, desde el título', async () => {
    const user = userEvent.setup();
    const base = fetchMock.getMockImplementation()!;
    let pendiente: string | null = null;
    let aviso = false;
    fetchMock.mockImplementation(async (u: RequestInfo | URL, o?: RequestInit) => {
      const url = String(u);
      if (url.startsWith('/api/posiciones/vista')) return new Response(JSON.stringify({ ...VISTA, borrado_deshacer: pendiente }), { status: 200 });
      if (url.endsWith('/abiertas/eliminar')) {
        pendiente = 'AAPL · 10 acciones';
        return new Response(JSON.stringify({ mensaje: '🗑️ Borraste AAPL · 10 acciones.', eliminadas: 1, deshacer: true }), { status: 200 });
      }
      if (url.endsWith('/abiertas/deshacer-borrado')) {
        pendiente = null;
        return new Response(JSON.stringify({ mensaje: '↩️ Recuperaste AAPL · 10 acciones.', aviso }), { status: 200 });
      }
      return base(u, o);
    });
    const pintar = () => render(<MantineProvider forceColorScheme="dark"><PosicionesDiario /></MantineProvider>);
    const { unmount } = pintar();
    // Desde «Gestionar Posición Abierta»: el botón va en su mismo aviso.
    await abrirGestion(user);
    await user.click(screen.getByRole('button', { name: '🗑️ Eliminar' }));
    await user.click(screen.getByRole('button', { name: 'Confirmar borrado' }));
    expect(await screen.findByText(/🗑️ Borraste AAPL/)).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /Deshacer borrado/ })).toBeNull();
    await user.click(screen.getByRole('button', { name: '↩️ Deshacer' }));
    expect(await screen.findByText(/↩️ Recuperaste AAPL/)).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /Deshacer/ })).toBeNull();
    unmount();
    // Al volver a la pestaña el aviso ya no está.
    pendiente = 'AAPL · 10 acciones';
    aviso = true;
    pintar();
    await user.click(await screen.findByRole('button', { name: '↩️ Deshacer borrado: AAPL · 10 acciones' }));
    expect(await screen.findByText(/↩️ Recuperaste AAPL/)).toBeInTheDocument();
    await waitFor(() => expect(screen.queryByRole('button', { name: /Deshacer/ })).toBeNull());
  });

  it('permite borrar abiertas seleccionadas con confirmación y ejecutar cierre masivo Flat EOD', async () => {
    const user = userEvent.setup();
    render(
      <MantineProvider forceColorScheme="dark">
        <PosicionesDiario />
      </MantineProvider>,
    );
    await screen.findByRole('table', { name: 'Posiciones abiertas' });

    // Seleccionar fila AAPL -> botón deshabilitado hasta confirmar
    const btnDel = screen.getByRole('button', { name: /Borrar posiciones seleccionadas/ });
    expect(btnDel).toBeDisabled();
    await user.click(screen.getByLabelText('Seleccionar AAPL'));
    expect(btnDel).toBeDisabled();
    await user.click(screen.getByLabelText(/Confirmo borrar 1 posición/));
    expect(btnDel).toBeEnabled();
    await user.click(btnDel);
    await waitFor(() =>
      expect(
        fetchMock.mock.calls.some(([u, o]) => String(u) === '/api/posiciones/abiertas/eliminar' && o?.method === 'POST'),
      ).toBe(true),
    );

    // Flat EOD con confirmación: sale al marcar todas las filas
    expect(screen.queryByRole('button', { name: /Cerrar todas las abiertas/ })).toBeNull();
    await user.click(screen.getByLabelText('Seleccionar todas en Posiciones abiertas'));
    // 🔗 De activos distintos no se pueden unir.
    expect(screen.getByRole('button', { name: /Unir en una \(2\)/ })).toBeDisabled();
    const btnEod = screen.getByRole('button', { name: /Cerrar todas las abiertas \(2\)/ });
    expect(btnEod).toBeDisabled();
    await user.click(screen.getByLabelText(/Confirmo cerrar 2 posición\(es\) abierta\(s\)/));
    expect(btnEod).toBeEnabled();
    await user.click(btnEod);
    await waitFor(() =>
      expect(
        fetchMock.mock.calls.some(([u, o]) => String(u) === '/api/posiciones/cerrar-eod' && o?.method === 'POST'),
      ).toBe(true),
    );
  });

  it('si algo cambia con una recarga a medias, no se queda lo de antes', async () => {
    const base = fetchMock.getMockImplementation() as (u: RequestInfo | URL, o?: RequestInit) => Promise<Response>;
    let abiertas: unknown[] = VISTA.abiertas;
    let soltar: (() => void) | null = null;
    let retener = false;
    fetchMock.mockImplementation(async (u: RequestInfo | URL, o?: RequestInit) => {
      if (!String(u).startsWith('/api/posiciones/vista')) return base(u, o);
      const cuerpo = JSON.stringify({ ...VISTA, abiertas });
      if (retener) {
        retener = false;
        await new Promise<void>((r) => (soltar = r));
      }
      return new Response(cuerpo, { status: 200 });
    });
    render(
      <MantineProvider forceColorScheme="dark">
        <PosicionesDiario />
      </MantineProvider>,
    );
    expect(await screen.findByRole('table', { name: 'Posiciones abiertas' })).toHaveTextContent('NVDA');
    retener = true;
    act(() => void window.dispatchEvent(new Event('warren:posiciones-cambiadas')));
    await waitFor(() => expect(soltar).not.toBeNull());
    abiertas = VISTA.abiertas.slice(0, 1);
    act(() => void window.dispatchEvent(new Event('warren:posiciones-cambiadas')));
    await waitFor(() => expect(screen.getByRole('table', { name: 'Posiciones abiertas' })).not.toHaveTextContent('NVDA'));
    await act(async () => soltar?.());
    expect(screen.getByRole('table', { name: 'Posiciones abiertas' })).not.toHaveTextContent('NVDA');
  });

  it('el cierre masivo solo sale en 5m, 15m y 1h', async () => {
    const con = (marco: string) => (
      <MantineProvider forceColorScheme="dark">
        <MarcoContext.Provider value={{ marco, autoRefresh: false, cambiar: () => {}, guardando: false, error: null }}>
          <PosicionesDiario />
        </MarcoContext.Provider>
      </MantineProvider>
    );
    const { rerender } = render(con('5m'));
    await screen.findByRole('table', { name: 'Posiciones abiertas' });
    await userEvent.setup().click(screen.getByLabelText('Seleccionar todas en Posiciones abiertas'));
    for (const m of ['5m', '4h', '15m', '1D', '1h', '1W']) {
      rerender(con(m));
      expect(screen.queryAllByRole('button', { name: /Cerrar todas las abiertas/ })).toHaveLength(m.endsWith('m') || m === '1h' ? 1 : 0);
    }
  });

  it('permite registrar una nueva posición ficticia calculando tamaño desde monto', async () => {
    const user = userEvent.setup();
    render(
      <MantineProvider forceColorScheme="dark">
        <PosicionesDiario />
      </MantineProvider>,
    );
    // El «+» junto al título abre el pop-up.
    await user.click(await screen.findByRole('button', { name: 'Registrar nueva posición' }));
    expect(await screen.findByText('➕ Registrar Nueva Posición')).toBeInTheDocument();
    await user.click(screen.getByLabelText('Entrada manual (ticker y fecha/hora)'));
    await user.click(screen.getByLabelText(/Marcar como posición Ficticia/));
    await user.type(screen.getByLabelText('Ticker'), 'PLTR');
    await user.click(screen.getByLabelText('Monto ($)'));

    await waitFor(() =>
      expect(fetchMock.mock.calls.some(([u]) => String(u).includes('/api/posiciones/calcular-tamano'))).toBe(true),
    );
    expect(await screen.findByText(/10 acc\. enteras/)).toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: /Registrar posición manual FICTICIA/ }));
    await waitFor(() => {
      const call = fetchMock.mock.calls.find(([u, o]) => String(u) === '/api/posiciones' && o?.method === 'POST');
      expect(call).toBeDefined();
      const body = JSON.parse(String(call?.[1]?.body ?? '{}'));
      expect(body.ticker).toBe('PLTR');
      expect(body.ficticia).toBe(true);
      expect(body.monto_usd).toBeGreaterThan(0);
    });
    // Registrada: el pop-up se cierra y el aviso sale arriba, en la sección.
    expect(await screen.findByText('✅ Posición registrada')).toBeInTheDocument();
    await waitFor(() => expect(screen.queryByText('➕ Registrar Nueva Posición')).toBeNull());
  });

  describe('💾 elegir portafolio guardado', () => {
    const conPortafolios = () => {
      const base = fetchMock.getMockImplementation()!;
      const portafolio = (id: string, objetivo: string, ticker: string, venta = false, libre = 500_000) => ({ id, etiqueta: `💾 ${id}`, objetivo, marco: '1D', libre, activos: [{ ticker, venta }] });
      const vista = structuredClone(VISTA) as Record<string, unknown> & typeof VISTA;
      vista.portafolios = [portafolio('p1', 'sharpe', 'AAPL', false, 0), portafolio('p2', 'sortino', 'AAPL'), portafolio('p3', 'sharpe', 'AAPL', true)];
      (vista.abiertas[0].detalle as Record<string, unknown>).portafolio_id = 'p1';
      fetchMock.mockImplementation((u: RequestInfo | URL, i?: RequestInit) =>
        String(u).startsWith('/api/posiciones/vista') ? Promise.resolve(new Response(JSON.stringify(vista), { status: 200 })) : base(u, i),
      );
    };
    const enviado = (url: string, metodo: string) => {
      const call = fetchMock.mock.calls.filter(([u, o]) => String(u) === url && o?.method === metodo).at(-1);
      return call ? JSON.parse(String(call[1]?.body)) : null;
    };
    const etiqueta = /Portafolio guardado/;

    it('al crear: solo los que llevan ese activo en esa dirección, y en su marco', async () => {
      conPortafolios();
      const user = userEvent.setup();
      render(<MantineProvider forceColorScheme="dark"><PosicionesDiario /></MantineProvider>);
      await user.click(await screen.findByRole('button', { name: 'Registrar nueva posición' }));
      await user.click(screen.getByLabelText('Entrada manual (ticker y fecha/hora)'));
      const ticker = screen.getByLabelText('Ticker');
      // Sin activo, o con uno que no está en ningún portafolio, no sale.
      expect(screen.queryByRole('textbox', { name: etiqueta })).toBeNull();
      await user.type(ticker, 'PLTR');
      expect(screen.queryByRole('textbox', { name: etiqueta })).toBeNull();
      await user.clear(ticker);
      await user.type(ticker, 'AAPL');
      await user.click(screen.getByRole('textbox', { name: etiqueta }));
      expect(screen.queryByRole('option', { name: /p3/ })).toBeNull();
      // Sin capital para ella, sale apagado y dice lo que le queda.
      expect(screen.getByRole('option', { name: /p1.*No cabe: le quedan \$0.00/ })).toHaveAttribute('data-combobox-disabled', 'true');
      await user.click(await screen.findByRole('option', { name: /p2/ }));
      expect(screen.getByText('Se vigilará en 1D, el marco del portafolio.')).toBeInTheDocument();
      // Una ficticia no es de ninguno; al quitar la marca vuelve lo elegido.
      await user.click(screen.getByLabelText(/Marcar como posición Ficticia/));
      expect(screen.queryByRole('textbox', { name: etiqueta })).toBeNull();
      await user.click(screen.getByLabelText(/Marcar como posición Ficticia/));
      // Al promediar tampoco se elige: es el de la posición.
      await user.click(screen.getByLabelText('➕ Promediar con posición abierta'));
      expect(screen.queryByRole('textbox', { name: etiqueta })).toBeNull();
      await user.click(screen.getByLabelText('Añadir como posición separada'));
      const fuera = screen.queryByLabelText('🕒 Habilitar operación fuera de mercado');
      if (fuera) await user.click(fuera);
      // Si subes la cantidad después de elegirlo, tampoco deja.
      const boton = screen.getByRole('button', { name: '📌 Registrar posición manual' });
      const cantidad = screen.getAllByLabelText('Cantidad')[0];
      const antes = (cantidad as HTMLInputElement).value;
      await user.clear(cantidad);
      await user.type(cantidad, '90000');
      expect(screen.getByText(/y le quedan \$500,000.00 de su capital por invertir/)).toBeInTheDocument();
      expect(boton).toBeDisabled();
      await user.clear(cantidad);
      await user.type(cantidad, antes || '1');
      await user.click(boton);
      await waitFor(() => expect(enviado('/api/posiciones', 'POST')).toMatchObject({ ticker: 'AAPL', portafolio_id: 'p2', marco: '1D' }));
    });

    it('al editar: enseña el suyo, no lo manda si no cambia y lo puede quitar', async () => {
      conPortafolios();
      const user = userEvent.setup();
      render(<MantineProvider forceColorScheme="dark"><PosicionesDiario /></MantineProvider>);
      await abrirGestion(user);
      const campo = screen.getAllByRole('textbox', { name: etiqueta })[0];
      expect(campo).toHaveValue('💾 p1 · Máximo ratio de Sharpe');
      await user.click(screen.getByRole('button', { name: '💾 Actualizar' }));
      await waitFor(() => expect(enviado('/api/posiciones/t1', 'PATCH')).not.toBeNull());
      expect(enviado('/api/posiciones/t1', 'PATCH')).not.toHaveProperty('portafolio_id');
      await user.click(screen.getByLabelText('Quitar del portafolio'));
      await user.click(screen.getByRole('button', { name: '💾 Actualizar' }));
      await waitFor(() => expect(enviado('/api/posiciones/t1', 'PATCH').portafolio_id).toBeNull());
    });
  });

  it('lo que haces en «Gestionar posición abierta» se avisa ahí mismo, no arriba, y al elegir otra se quita', async () => {
    const base = fetchMock.getMockImplementation() as (url: string, init?: RequestInit) => Promise<Response>;
    let falla = false;
    fetchMock.mockImplementation(async (url: string, init?: RequestInit) =>
      !url.endsWith('/cerrar') ? base(url, init)
      : falla ? new Response(JSON.stringify({ detail: 'Ya no tienes esas acciones.' }), { status: 409, headers: { 'Content-Type': 'application/json' } })
      : new Response(JSON.stringify({ mensaje: '✂️ Cierre parcial en AAPL' }), { status: 200, headers: { 'Content-Type': 'application/json' } }),
    );
    const user = userEvent.setup();
    render(<MantineProvider forceColorScheme="dark"><PosicionesDiario /></MantineProvider>);
    await abrirGestion(user);
    const selector = screen.getByText('⚙️ Gestionar Posición Abierta');
    const cerrar = () => screen.getByRole('button', { name: /Cerrar (parcial )?AAPL/ });
    const enSuSitio = (texto: string) => {
      const aviso = screen.getByText(texto); // Una sola vez.
      expect(selector.compareDocumentPosition(aviso) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
      expect(aviso.compareDocumentPosition(cerrar()) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    };
    await user.click(cerrar());
    await screen.findByText('✂️ Cierre parcial en AAPL');
    enSuSitio('✂️ Cierre parcial en AAPL');
    falla = true;
    await user.click(cerrar());
    await screen.findByText('Ya no tienes esas acciones.');
    enSuSitio('Ya no tienes esas acciones.');
    // Volver a pulsar su fila la cierra, y con ella el aviso.
    await user.click(within(screen.getByRole('table', { name: 'Posiciones abiertas' })).getAllByText('AAPL')[0]);
    expect(screen.queryByText('Ya no tienes esas acciones.')).toBeNull();
  });

  it('un SL o TP borrado cuenta como «sin SL/TP», no como lo último que se escribió', async () => {
    const user = userEvent.setup();
    render(
      <MantineProvider forceColorScheme="dark">
        <PosicionesDiario />
      </MantineProvider>,
    );
    await user.click(await screen.findByRole('button', { name: 'Registrar nueva posición' }));
    await user.click(screen.getByLabelText('Entrada manual (ticker y fecha/hora)'));
    await user.click(screen.getByLabelText(/Marcar como posición Ficticia/));
    await user.type(screen.getByLabelText('Ticker'), 'PLTR');
    for (const campo of ['SL ($ · 0=sin SL)', 'TP ($ · 0=sin TP)']) {
      const input = screen.getByLabelText(campo);
      await user.clear(input);
      await user.type(input, '27.05');
      expect(input).toHaveValue('27.05');
      await user.type(input, '{Backspace}'.repeat(5));
      expect(input).toHaveValue('');
    }
    // Sin cantidad no se puede registrar; al escribirla vuelve a poderse.
    const cantidad = screen.getByLabelText('Cantidad', { selector: 'input' });
    await user.type(cantidad, '{Backspace}'.repeat(6));
    const boton = screen.getByRole('button', { name: /Registrar posición manual FICTICIA/ });
    expect(boton).toBeDisabled();
    await user.type(cantidad, '5');
    await user.click(boton);
    await waitFor(() => {
      const call = fetchMock.mock.calls.find(([u, o]) => String(u) === '/api/posiciones' && o?.method === 'POST');
      expect(call).toBeDefined();
      expect(JSON.parse(String(call?.[1]?.body ?? '{}'))).toMatchObject({ sl: null, tp: null, cantidad: 5 });
    });
  });

  it('permite editar nota/motivo y borrar operaciones cerradas en el Diario con confirmación', async () => {
    const user = userEvent.setup();
    render(
      <MantineProvider forceColorScheme="dark">
        <PosicionesDiario />
      </MantineProvider>,
    );
    // Pulsar la fila abre su edición y volver a pulsarla la cierra.
    await abrirCerrada(user);
    const fila = within(screen.getByRole('table', { name: 'Operaciones cerradas' })).getAllByRole('row')[1];
    await user.click(fila.querySelectorAll('td')[2]);
    expect(screen.queryByText('✏️ Editar operación cerrada')).toBeNull();
    await abrirCerrada(user);

    const inputNota = screen.getByLabelText('Nota');
    await user.clear(inputNota);
    await user.type(inputNota, 'salida perfecta');
    await user.click(screen.getByRole('button', { name: '💾 Guardar cambios' }));
    await waitFor(() => {
      const call = fetchMock.mock.calls.find(([u, o]) => String(u) === '/api/posiciones/cerradas/c1' && o?.method === 'PATCH');
      expect(call).toBeDefined();
      const body = JSON.parse(String(call?.[1]?.body ?? '{}'));
      expect(body.nota).toBe('salida perfecta');
    });

    // Borrar cerrada con confirmación
    await user.click(screen.getByRole('button', { name: '🗑️ Borrar cerrada' }));
    expect(screen.getByText('Tu capital se queda en $25,000.00.')).toBeInTheDocument();
    await user.click(screen.getByRole('radio', { name: 'Restar de mi capital' }));
    expect(screen.getByText('Tu capital pasa de $25,000.00 a $24,990.00.')).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: 'Confirmar borrado' }));
    await waitFor(() => {
      const call = fetchMock.mock.calls.find(([u, o]) => String(u) === '/api/posiciones/cerradas/eliminar' && o?.method === 'POST');
      expect(JSON.parse(String(call?.[1]?.body ?? '{}'))).toEqual({ ids: ['c1'], confirmar: true, restar_capital: true });
    });
  });

  it('permite editar SL/TP y condiciones de cierre en Gestionar Posición Abierta', async () => {
    const user = userEvent.setup();
    render(
      <MantineProvider forceColorScheme="dark">
        <PosicionesDiario />
      </MantineProvider>,
    );
    // Abrir la gestión de AAPL pulsando su fila; volver a pulsarla la cierra.
    await abrirGestion(user);
    const tabla = screen.getByRole('table', { name: 'Posiciones abiertas' });
    await user.click(within(tabla).getAllByText('AAPL')[0]);
    expect(screen.queryByText('⚙️ Gestionar Posición Abierta')).toBeNull();
    await abrirGestion(user);

    // Activar condiciones de cierre y guardar con Actualizar
    const cbCond = screen.getAllByLabelText(/Activar cierre por condiciones del motor Warren/)[0];
    await user.click(cbCond);
    // Un TP borrado tecla a tecla se quita; antes se guardaba el último número que quedó a medias.
    const tpEdit = screen.getByLabelText('TP ($ · 0=sin)');
    await user.type(tpEdit, '{Backspace}'.repeat(8));
    expect(tpEdit).toHaveValue('');
    await user.click(screen.getByRole('button', { name: '💾 Actualizar' }));
    await waitFor(() => {
      const call = fetchMock.mock.calls.find(([u, o]) => String(u) === '/api/posiciones/t1' && o?.method === 'PATCH');
      expect(call).toBeDefined();
      const body = JSON.parse(String(call?.[1]?.body ?? '{}'));
      expect(body.condiciones_cierre.activa).toBe(true);
      expect(body.tp).toBeNull();
      // El Stop no se tocó: no se manda, así no puede cambiar.
      expect(body).not.toHaveProperty('sl');
    });
  });

  it('guardar otro ajuste no pisa las condiciones de cierre que hay en pantalla', async () => {
    const user = userEvent.setup();
    const ver = (n: number) => <MantineProvider forceColorScheme="dark"><PosicionesDiario versionAjustes={n} /></MantineProvider>;
    const r = render(ver(0));
    await abrirGestion(user);
    const casilla = () => screen.getAllByLabelText(/Activar cierre por condiciones del motor Warren/)[0];
    await user.click(casilla());
    const lecturas = () => fetchMock.mock.calls.filter(([u]) => String(u).startsWith('/api/posiciones/vista')).length;
    const antes = lecturas();
    r.rerender(ver(1));
    await waitFor(() => expect(lecturas()).toBeGreaterThan(antes));
    await new Promise((k) => setTimeout(k, 50));
    expect(casilla()).toBeChecked();
    expect(screen.queryByText(/Plantilla cargada en este editor/)).not.toBeInTheDocument();
  });
  it('elige los activos del Diario con un solo selector', async () => {
    const user = userEvent.setup();
    render(
      <MantineProvider forceColorScheme="dark">
        <PosicionesDiario />
      </MantineProvider>,
    );
    await screen.findByRole('textbox', { name: 'Activos:' });
    const elegir = async (alcance: string) => {
      await user.click(screen.getByRole('textbox', { name: 'Activos:' }));
      await user.click(await screen.findByRole('option', { name: alcance }));
    };
    const ultima = () => String(fetchMock.mock.calls.filter(([u]) => String(u).startsWith('/api/posiciones/vista')).at(-1)?.[0]);
    const guardado = () => JSON.parse(window.localStorage.getItem('warren.posiciones') ?? '{}');
    expect(screen.queryByRole('textbox', { name: 'Sectores (vacío = todos):' })).not.toBeInTheDocument();
    expect(screen.queryByRole('textbox', { name: 'Tickers (vacío = todos):' })).not.toBeInTheDocument();
    await elegir('Por sector');
    await user.click(await screen.findByRole('textbox', { name: 'Sectores (vacío = todos):' }));
    await user.click(await screen.findByRole('option', { name: 'Energía' }));
    await waitFor(() => expect(ultima()).toContain('sectores=Energ%C3%ADa'));
    expect(screen.queryByRole('textbox', { name: 'Tickers (vacío = todos):' })).not.toBeInTheDocument();
    // Con favoritos el sector ya no cuenta, pero se recuerda para cuando vuelvas.
    await elegir('Solo favoritos');
    await waitFor(() => expect(ultima()).toContain('usar_favoritos=true'));
    expect(ultima()).not.toContain('sectores=');
    expect(guardado()).toMatchObject({ alcance: 'Solo favoritos', sectores: ['Energía'] });
    await elegir('Por sector');
    await waitFor(() => expect(ultima()).toContain('sectores=Energ%C3%ADa'));
    expect(ultima()).not.toContain('usar_favoritos');
  });

  it('filtra el Diario por portafolio, y la lista solo sale si hay algo que separar', async () => {
    const user = userEvent.setup();
    const original = fetchMock.getMockImplementation()!;
    let opciones: { value: string; label: string }[] = [];
    fetchMock.mockImplementation(async (...a: Parameters<typeof original>) => {
      const r = (await original(...a)) as Response;
      if (!String(a[0]).startsWith('/api/posiciones/vista')) return r;
      const c = await r.json();
      return new Response(JSON.stringify({ ...c, diario: { ...c.diario, opciones_portafolios: opciones } }), {
        status: 200,
        headers: { 'Content-Type': 'application/json' },
      });
    });
    const pantalla = (
      <MantineProvider forceColorScheme="dark">
        <PosicionesDiario />
      </MantineProvider>
    );
    const { unmount } = render(pantalla);
    await screen.findByRole('textbox', { name: 'Activos:' });
    expect(screen.queryByRole('textbox', { name: 'Portafolio:' })).not.toBeInTheDocument();
    unmount();
    opciones = [{ value: 'ninguno', label: 'Sin portafolio' }, { value: 'p1', label: '💾 Jubilación' }];
    render(pantalla);
    const lista = await screen.findByRole('textbox', { name: 'Portafolio:' });
    expect(lista).toHaveValue('Todas las operaciones');
    await user.click(lista);
    await user.click(await screen.findByRole('option', { name: '💾 Jubilación' }));
    const ultima = () => String(fetchMock.mock.calls.filter(([u]) => String(u).startsWith('/api/posiciones/vista')).at(-1)?.[0]);
    await waitFor(() => expect(ultima()).toContain('portafolio=p1'));
    expect(JSON.parse(window.localStorage.getItem('warren.posiciones') ?? '{}').portafolio).toBe('p1');
  });

  it('alterna entre las operaciones y los portafolios cerrados, donde siempre hay uno elegido', async () => {
    const user = userEvent.setup();
    const original = fetchMock.getMockImplementation()!;
    let cerrados: unknown[] = [];
    fetchMock.mockImplementation(async (...a: Parameters<typeof original>) => {
      if (String(a[0]).includes('/como-va')) return new Response('{}', { status: 200, headers: { 'Content-Type': 'application/json' } });
      const r = (await original(...a)) as Response;
      if (!String(a[0]).startsWith('/api/posiciones/vista')) return r;
      const c = await r.json();
      return new Response(JSON.stringify({ ...c, diario: { ...c.diario, portafolios_cerrados: cerrados } }), {
        status: 200,
        headers: { 'Content-Type': 'application/json' },
      });
    });
    const pantalla = (
      <MantineProvider forceColorScheme="dark">
        <PosicionesDiario />
      </MantineProvider>
    );
    const operaciones = () => screen.queryByRole('table', { name: 'Operaciones cerradas' });
    const portafolios = () => screen.queryByRole('table', { name: 'Portafolios cerrados' });
    const { unmount } = render(pantalla);
    await screen.findByRole('table', { name: 'Operaciones cerradas' });
    expect(screen.queryByRole('radio', { name: 'Portafolios' })).toBeNull(); // Sin ninguno no hay portafolios que ver.
    expect(screen.getByRole('radio', { name: 'Depósitos y retiros' })).toBeInTheDocument();
    unmount();
    const uno = { id: 'p1', nombre: 'Uno', cerrado: '2026-12-23T10:00:00-05:00', desde: '2026-11-03', hasta: '2026-12-22', dias: 49, capital: 10000, ganancia: 640, operaciones: 7, ganadoras: 5, perdedoras: 2 };
    // El primero no tiene operaciones en el Diario: también se puede elegir (aquí se empieza por el que se pulsó).
    window.localStorage.setItem('warren.posiciones.portafolio', JSON.stringify('p1'));
    window.localStorage.setItem('warren.posiciones', JSON.stringify({ tipo: 'Solo reales', motivos: ['TP'] }));
    cerrados = [{ ...uno, id: 'p0', nombre: 'Vacío', desde: null, dias: null, ganancia: null, operaciones: 0 }, uno, { ...uno, id: 'p2', nombre: 'Dos' }];
    render(pantalla);
    await screen.findByRole('table', { name: 'Operaciones cerradas' });
    expect(portafolios()).toBeNull();
    const consulta = () => new URL(String(fetchMock.mock.calls.filter(([u]) => String(u).startsWith('/api/posiciones/vista')).at(-1)?.[0]), 'http://x').searchParams;
    const ultima = () => consulta().get('portafolio');
    expect(ultima()).toBeNull();
    await user.click(screen.getByRole('radio', { name: 'Portafolios' }));
    expect(portafolios()).toBeInTheDocument();
    expect(operaciones()).toBeNull();
    expect(screen.getByRole('button', { name: 'Uno', pressed: true })).toBeInTheDocument();
    await waitFor(() => expect(ultima()).toBe('p1'));
    // Los filtros son de las operaciones: aquí ni salen ni cuentan.
    expect(screen.queryByRole('textbox', { name: 'Tipo de operación:' })).toBeNull();
    expect(consulta().get('tipo')).toBe('Todas');
    expect(consulta().getAll('motivos')).toEqual([]);
    await user.dblClick(screen.getByRole('button', { name: 'Dos' }));
    expect(screen.getByRole('button', { name: 'Dos', pressed: true })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Uno', pressed: false })).toBeInTheDocument();
    await waitFor(() => expect(ultima()).toBe('p2'));
    // Al recargar la página sigue ahí, y lo pide de primeras.
    cleanup();
    fetchMock.mockClear();
    render(pantalla);
    expect(await screen.findByRole('button', { name: 'Dos', pressed: true })).toBeInTheDocument();
    const vistas = fetchMock.mock.calls.map(([u]) => String(u)).filter((u) => u.startsWith('/api/posiciones/vista'));
    expect(vistas.every((u) => u.includes('portafolio=p2'))).toBe(true);
    // Las operaciones siguen con su propio filtro.
    await user.click(screen.getByRole('radio', { name: 'Operaciones' }));
    expect(operaciones()).toBeInTheDocument();
    await waitFor(() => expect(ultima()).toBeNull());
    expect(screen.getByRole('textbox', { name: 'Tipo de operación:' })).toHaveValue('Solo reales');
    expect(consulta().get('tipo')).toBe('Solo reales');
    expect(JSON.parse(window.localStorage.getItem('warren.posiciones') ?? '{}').portafolio ?? '').toBe('');
  });

  it('recuerda los filtros del Diario de cuando iban por separado', () => {
    expect(alcanceGuardado({})).toBe('Todos los activos');
    expect(alcanceGuardado({ usarFavoritos: true, tickers: ['SMCI'] })).toBe('Solo favoritos');
    expect(alcanceGuardado({ usarFavoritos: false, tickers: ['SMCI'], sectores: ['Tecnología'] })).toBe('Activos específicos');
    expect(alcanceGuardado({ tickers: [], sectores: ['Tecnología'] })).toBe('Por sector');
    expect(alcanceGuardado({ alcance: 'Todos los activos', tickers: ['SMCI'] })).toBe('Todos los activos');
    expect(alcanceGuardado({ alcance: 'otro' })).toBe('Todos los activos');
    const f = { ...FILTROS_DIARIO_DEFECTO, tickers: ['SMCI'], sectores: ['Tecnología'] };
    expect(consultaDiario(f)).not.toMatch(/tickers|sectores/);
    expect(consultaDiario({ ...f, alcance: 'Activos específicos' })).toMatch(/tickers=SMCI$/);
  });
});
