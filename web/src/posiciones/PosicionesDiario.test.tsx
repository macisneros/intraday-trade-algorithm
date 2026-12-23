import { cleanup, render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MantineProvider } from '@mantine/core';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { CurvaGanancia, PosicionesDiario } from './PosicionesDiario';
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
        fila: { 'Salida NY': '09/12 14:23', Ticker: 'SKYD', 'PnL $': '+$10.00' },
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

    await user.click(screen.getByRole('button', { name: /Editar o limpiar operaciones cerradas/ }));
    const campo = await screen.findByLabelText('Capital al cerrar ($)');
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
    expect(tabla).toHaveTextContent('SKYD');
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
    expect(await opciones('Columna de filtro (pos_cerradas)')).not.toContain('Ticker');
    expect(await opciones('Columna de orden (pos_cerradas)')).toContain('Ticker');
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
    await user.click(screen.getByLabelText(/Confirmo borrar permanentemente 1 posición/));
    expect(btnDel).toBeEnabled();
    await user.click(btnDel);
    await waitFor(() =>
      expect(
        fetchMock.mock.calls.some(([u, o]) => String(u) === '/api/posiciones/abiertas/eliminar' && o?.method === 'POST'),
      ).toBe(true),
    );

    // Flat EOD con confirmación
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

  it('permite registrar una nueva posición ficticia calculando tamaño desde monto', async () => {
    const user = userEvent.setup();
    render(
      <MantineProvider forceColorScheme="dark">
        <PosicionesDiario />
      </MantineProvider>,
    );
    await screen.findByText('➕ Registrar Nueva Posición');
    await user.click(screen.getByText('➕ Registrar Nueva Posición'));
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
  });

  it('un SL o TP borrado cuenta como «sin SL/TP», no como lo último que se escribió', async () => {
    const user = userEvent.setup();
    render(
      <MantineProvider forceColorScheme="dark">
        <PosicionesDiario />
      </MantineProvider>,
    );
    await user.click(await screen.findByText('➕ Registrar Nueva Posición'));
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
    await screen.findByText('🛠️ Editar o limpiar operaciones cerradas');
    await user.click(screen.getByText('🛠️ Editar o limpiar operaciones cerradas'));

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
    await screen.findByText('⚙️ Gestionar Posición Abierta');

    // Seleccionar AAPL en el selector de Gestionar Posición Abierta
    await user.click(screen.getByRole('textbox', { name: 'Selecciona una posición abierta:' }));
    await user.click(await screen.findByText(/AAPL · LONG/));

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
      expect(body.sl).toBe(336.5);
    });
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
