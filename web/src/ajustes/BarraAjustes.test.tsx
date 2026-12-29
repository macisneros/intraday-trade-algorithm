import { cleanup, render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MantineProvider } from '@mantine/core';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { BarraAjustes } from './BarraAjustes';

const CONFIG = {
  marco_activo: '4h',
  marcos_validos: ['5m', '15m', '1h', '4h', '1D', '1W'],
  ntfy_tema_configurado: true,
  config: {
    marco: '4h',
    capital: 25000,
    riesgo_pct: 0.5,
    gestion_riesgo_activa: true,
    exposicion_max_pct: 50,
    tickers: ['AAPL', 'NVDA'],
    periodo: '10d',
    ratio_rr: 2,
    metodo_sl: 'ATR + Piso mínimo',
    mult_atr_sl: 1.5,
    config_por_marco: { '4h': { ratio_rr: 2, metodo_sl: 'ATR + Piso mínimo', mult_atr_sl: 1.5 } },
  },
};

const AVANZADOS = (marco: string) => ({
  marco,
  marco_vigente: '4h',
  gestion_riesgo_activa: true,
  marcos_superiores: marco === '15m' ? ['1h', '4h'] : ['1D', '1W'],
  valores: {
    usar_umbral_personalizado: false,
    umbral_veredicto: 7,
    filtros_combustible_activos: false,
    rvol_min_senal: 0.5,
    rvol_min_ruptura: 0.8,
    rango_orb_min_pct: 0.05,
    chasing_chop_activo: true,
    filtro_regimen_chop: true,
    filtro_anti_chasing: true,
    max_ext_vwap_atr: 2.5,
    etiqueta_neutral_lateral: false,
    ignorar_saltos_indicadores: false,
    moduladores_confluencia_activos: true,
    mod_confluencia_regimen: true,
    mod_confluencia_setup: true,
    mod_confluencia_rvol: true,
    mod_confluencia_ext_espacio: true,
    espacio_niveles_activo: true,
    filtro_espacio_niveles: true,
    espacio_min_tp_pct: 50,
    espacio_incluir_orb: true,
    espacio_solo_con_veredicto: false,
    filtro_calidad_vela: true,
    exigir_alineacion_mtf: false,
    mtf_modo_seleccion: 'Automático',
    marcos_consenso_mtf: ['5m', '15m', '1h'],
    consenso_mtf_estricto: true,
    ponderacion_personalizada_activa: false,
    peso_estrategias: 0.5,
    peso_indicadores: 0.3,
    peso_flujo: 0.2,
    busqueda_direccional_1d: false,
    modo_busqueda_1d: 'Solo compras',
    deteccion_agotamiento_activa: true,
    deteccion_desaceleracion_activa: true,
    sensibilidad_desaceleracion: 'Balanceada',
    absorcion_impulso_activa: true,
    pausa_sana_impulso_activa: true,
    desac_al_bajar_umbral: false,
    desac_umbral_bajar: 7,
    desac_salida_personalizada_activa: false,
    desac_salida_por_confluencia: true,
    desac_umbral_confluencia_salida: 2,
    desac_salida_por_impulso: true,
    desac_umbral_impulso_salida: 20,
    deteccion_divergencia_activa: true,
    confirmacion_senales_activa: false,
    confirmacion_entrada_activa: false,
    confirmacion_entrada_velas: 2,
    confirmacion_quiebre_activa: false,
    confirmacion_quiebre_velas: 2,
    histeresis_activa: false,
    histeresis_umbral_mantener: 4,
  },
});

const MACRO = {
  valores: {
    contexto_macro_activo: true,
    escena_macro: 'Día normal',
    modo_macro: 'NORMAL',
    sesgo_macro: 'NEUTRAL',
    pausa_inmediata_noticia: false,
    alcance_pausa_noticia: 'Todos los activos',
    tickers_pausa_noticia: [],
    bloquear_evento_macro: false,
    ventana_macro_min: 15,
    mult_evento_macro: 0.65,
    eventos_macro: [{ activo: false, hora_ny: '08:30', evento: 'Dato Macro', impacto: 'ALTO', activos: 'TODOS', todo_el_dia: false }],
  },
  escenas: {
    'Día normal': ['NORMAL', 'NEUTRAL', false],
    'Mercado alcista': ['RIESGO_ON', 'ALCISTA', false],
    'Mercado defensivo': ['RIESGO_OFF', 'BAJISTA', false],
    'Pausa por noticia / dato': ['EVENTO_PROXIMO', 'NEUTRAL', true],
    Personalizado: [null, null, null],
  },
  etiquetas_modo: { NORMAL: 'Normal', RIESGO_ON: 'Apetito de riesgo', RIESGO_OFF: 'Cautela / Defensivo', EVENTO_PROXIMO: 'Evento próximo' },
  etiquetas_sesgo: { NEUTRAL: 'Neutral', ALCISTA: 'Alcista', BAJISTA: 'Bajista' },
  hora_ny: '2026-12-20 10:00 NY',
  activos_disponibles: ['AAPL', 'NVDA'],
};

const NOTIF = (marco: string) => ({
  marco,
  marco_vigente: '4h',
  ntfy_tema_configurado: true,
  deteccion_desaceleracion_activa: true,
  deteccion_divergencia_activa: true,
  marcos_sin_ajustes: [],
  tickers_radar: ['AAPL', 'NVDA'],
  tickers_disponibles: ['AAPL', 'NVDA'],
  tickers_posiciones: [],
  favoritos: ['NVDA'],
  generales: {
    ntfy_activo: true,
    ntfy_movil_senales: true,
    browser_notif_senales: false,
    ntfy_marcos_vigilados: ['5m', '4h'],
    ntfy_alertar_desaceleracion: true,
    ntfy_aviso_divergencia: false,
    ntfy_alertar_posiciones: true,
    ntfy_pos_alcance: 'General',
    ntfy_pos_tickers: [],
    ntfy_mov_pct: { '5m': 1, '15m': 2, '1h': 3, '4h': 4, '1D': 5, '1W': 8 },
  },
  marco_valores: {
    ntfy_alertar_senales: true,
    ntfy_alcance: 'General',
    ntfy_tipo_senal: 'Ambas',
    ntfy_tickers_especificos: [],
    ntfy_reglas_tickers: {},
    ntfy_desac_alcance: 'General',
    ntfy_desac_tipo: 'Ambas',
    ntfy_desac_tickers: [],
    ntfy_diverg_alcance: 'General',
    ntfy_diverg_tipo: 'Ambas',
    ntfy_diverg_tickers: [],
    ntfy_mov_activo: false,
    ntfy_mov_direccion: 'Ambas',
    ntfy_mov_alcance: 'Todos',
    ntfy_mov_tickers: [],
  },
});

const ALERTAS = {
  ntfy_alertas_precio: true,
  ntfy_movil_alertas: true,
  browser_notif_alertas: false,
  activas: [{ id: 'alerta_1', ticker: 'NVDA', condicion: '>=', precio_objetivo: 150, nivel: 'EMA 9' }],
  disparadas: [],
  pausadas_ids: [],
  opciones_ticker: ['AAPL', 'NVDA'],
  ticker_seleccionado: 'NVDA',
  precio_actual: 120,
  niveles_rapidos: [{ nombre: 'EMA 9', precio: 125, condicion: '>=', etiqueta: 'EMA 9 (>= $125.00)' }],
};

/** Lo que cambia de la configuración en una prueba: `config` y campos sueltos de la respuesta. */
let otraConfig: { config?: Record<string, unknown>; [k: string]: unknown } = {};

function json(cuerpo: unknown, status = 200): Response {
  return new Response(JSON.stringify(cuerpo), { status, headers: { 'Content-Type': 'application/json' } });
}

function renderBarra(onGuardado = vi.fn()) {
  render(
    <MantineProvider defaultColorScheme="dark" forceColorScheme="dark">
      <BarraAjustes onGuardado={onGuardado} />
    </MantineProvider>,
  );
  return onGuardado;
}

// La barra completa tarda en pintarse: con el equipo cargado pasa de los 5 s por defecto.
vi.setConfig({ testTimeout: 20000 });

describe('BarraAjustes', () => {
  let fetchMock: ReturnType<typeof vi.fn>;

  beforeEach(() => {
    // Cada prueba empieza con las secciones por defecto (se recuerdan en el navegador).
    window.localStorage.clear();
    window.sessionStorage.clear();
    otraConfig = {};
    fetchMock = vi.fn(async (url: string, init?: RequestInit) => {
      if (url === '/api/config') return json({ ...CONFIG, ...otraConfig, config: { ...CONFIG.config, ...otraConfig.config } });
      if (url === '/api/ajustes/macro') return json(MACRO);
      if (url.startsWith('/api/sectores')) {
        return json({ sectores: { AAPL: 'Tecnología', NVDA: 'Sin sector', XOM: 'Energía' }, descargando: false, ejemplos: { Tecnología: ['XLK', 'MSFT', 'NVDA'], Energía: ['XLE', 'XOM'] } });
      }
      if (url.startsWith('/api/ajustes/avanzados/')) return json(AVANZADOS(url.split('/').pop()!));
      if (url.startsWith('/api/ajustes/notificaciones/')) return json(NOTIF(url.split('/').pop()!));
      if (url.startsWith('/api/ajustes/alertas') && (!init?.method || init.method === 'GET')) return json(ALERTAS);
      if (url === '/api/ajustes/alertas' && init?.method === 'POST') {
        return json({ alerta: { id: 'alerta_nueva', ticker: 'NVDA', condicion: '>=', precio_objetivo: 125 } });
      }
      if (url === '/api/ajustes' && init?.method === 'PUT') {
        const cuerpo = JSON.parse(String(init.body));
        return json({ guardado: true, claves: Object.keys({ ...cuerpo.compartidos, ...cuerpo.stop, ...cuerpo.notificaciones }), motor_avisado: true });
      }
      if (url === '/api/capital/movimientos' && init?.method === 'POST') {
        const cuerpo = JSON.parse(String(init.body));
        return json({ ok: true, movimientos: [], capital: cuerpo.capital });
      }
      if (url === '/api/ajustes/validar-tickers') {
        const { tickers } = JSON.parse(String(init?.body));
        return json(tickers.map((t: string) => ({ ticker: t, valido: t !== 'ZZZZ', motivo: t === 'ZZZZ' ? 'sin datos recientes' : 'ok' })));
      }
      return json({ detail: 'no encontrado' }, 404);
    });
    vi.stubGlobal('fetch', fetchMock);
  });

  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it('solo envía lo que cambió y avisa al guardar', async () => {
    const user = userEvent.setup();
    const onGuardado = renderBarra();
    const riesgo = await screen.findByLabelText('Riesgo Máximo por Operación (%)');
    expect(screen.getByRole('button', { name: /Guardar Configuración/ })).toBeDisabled();
    await user.clear(riesgo);
    await user.type(riesgo, '1.5');
    const aviso = await screen.findByLabelText('Cambios sin guardar');
    expect(within(aviso).getByText('✏️ Cambios sin guardar')).toBeInTheDocument();
    expect(within(aviso).getByText('Generales')).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: /Guardar Configuración/ }));
    await waitFor(() => expect(onGuardado).toHaveBeenCalled());
    const put = fetchMock.mock.calls.find(([u, i]) => u === '/api/ajustes' && i?.method === 'PUT');
    expect(JSON.parse(String(put![1].body))).toEqual({ compartidos: { riesgo_pct: 1.5 } });
    expect(await screen.findByText(/El motor reevaluará/)).toBeInTheDocument();
  });

  it('📡 Activos en Radar dice qué sectores cubre y añade ejemplos de los que faltan', async () => {
    const user = userEvent.setup();
    renderBarra();
    const bloque = await screen.findByTestId('sectores-radar');
    await waitFor(() => expect(bloque).toHaveTextContent('Por sector · 1 de 2'));
    expect(bloque).toHaveTextContent('Tecnología (1): AAPL');
    expect(bloque).toHaveTextContent('Sin sector (1): NVDA');
    expect(bloque).toHaveTextContent('Sin activos: Energía');
    await user.click(within(bloque).getByRole('textbox', { name: 'Activos de los sectores que faltan' }));
    // Solo los de sectores sin activos.
    expect(screen.queryByText('XLK · Tecnología')).toBeNull();
    await user.click(await screen.findByText('XOM · Energía'));
    await user.click(within(bloque).getByRole('button', { name: 'Añadir los elegidos al radar' }));
    await waitFor(() => expect(bloque).toHaveTextContent('Por sector · 2 de 2'));
    expect(bloque).toHaveTextContent('✅ Agregados: XOM');
    expect(screen.getByText('📡 Activos en Radar (3)')).toBeInTheDocument();
    // Se guarda como cualquier otro cambio.
    await user.click(screen.getByRole('button', { name: /Guardar Configuración/ }));
    await waitFor(() => {
      const put = fetchMock.mock.calls.find(([u, i]) => u === '/api/ajustes' && i?.method === 'PUT');
      expect(JSON.parse(String(put?.[1].body))).toEqual({ compartidos: { tickers: ['AAPL', 'NVDA', 'XOM'] } });
    });
  });

  it('un campo borrado no cambia el ajuste: vuelve el valor que tenía', async () => {
    const user = userEvent.setup();
    renderBarra();
    const riesgo = await screen.findByLabelText('Riesgo Máximo por Operación (%)');
    const antes = (riesgo as HTMLInputElement).value;
    await user.type(riesgo, '{Backspace}'.repeat(10));
    expect(riesgo).toHaveValue('');
    expect(screen.getByRole('button', { name: /Guardar Configuración/ })).toBeDisabled();
    await user.tab();
    expect(riesgo).toHaveValue(antes);
    expect(screen.queryByLabelText('Cambios sin guardar')).not.toBeInTheDocument();
  });

  /** Elige una opción de un desplegable que se llama como otros («Tipo», «Unidad»). */
  const elegir = async (user: ReturnType<typeof userEvent.setup>, campo: HTMLElement, opcion: string) => {
    await user.click(campo);
    const lista = document.getElementById(campo.getAttribute('aria-controls')!)!;
    await user.click(within(lista).getByRole('option', { name: opcion, hidden: true }));
  };
  const enviado = (n = 0) => {
    const puts = fetchMock.mock.calls.filter(([u, i]) => u === '/api/ajustes' && i?.method === 'PUT');
    return puts[n] ? JSON.parse(String(puts[n][1].body)) : null;
  };

  it('el capital no se escribe a mano: ✏️ Corregir lo apunta como ajuste', async () => {
    otraConfig = { config: { capital: 300 } };
    const user = userEvent.setup();
    renderBarra();
    const capital = await screen.findByLabelText('Capital de Cuenta ($)');
    expect(capital).toHaveValue('$300.00');
    expect(capital).toHaveAttribute('readonly');
    await user.click(screen.getByRole('button', { name: '✏️ Corregir' }));
    const correcto = screen.getByLabelText('Capital correcto');
    await user.clear(correcto);
    await user.type(correcto, '320');
    expect(screen.getByText(/Se apuntará como ajuste de \+/)).toHaveTextContent('$20.00');
    await user.click(screen.getByRole('button', { name: 'Corregir' }));
    await waitFor(() => {
      const post = fetchMock.mock.calls.find(([u, i]) => u === '/api/capital/movimientos' && i?.method === 'POST');
      expect(JSON.parse(String(post![1].body))).toEqual({ tipo: 'ajuste', capital: 320, nota: '' });
    });
    expect(enviado()).toBeNull();
  });

  it('al cambiar la unidad del tope diario pasa a su equivalente, y se mide con el capital del inicio del día', async () => {
    otraConfig = {
      capital_sumado_hoy: 5000,
      config: { limite_perdida_diaria_activo: true, limite_perdida_diaria_tipo: '$', limite_perdida_diaria_valor: 500 },
    };
    const user = userEvent.setup();
    renderBarra();
    const unidad = await screen.findByRole('textbox', { name: 'Unidad' });
    const tope = screen.getByLabelText('Tope diario de pérdida');
    expect(screen.getByText(/Freno diario efectivo/)).toHaveTextContent(/\$500\.00$/);
    await elegir(user, unidad, '%');
    expect(tope).toHaveValue('2.5');
    expect(screen.getByText(/Freno diario efectivo/)).toHaveTextContent('$500.00 (sobre los $20,000.00 con los que empezaste el día)');
    await user.clear(tope);
    await user.type(tope, '400');
    await user.tab();
    expect(tope).toHaveValue('100');
    await elegir(user, unidad, '$');
    expect(tope).toHaveValue('20000');
  });

  it('un piso o un delta en $ que no cabe en % vuelve al de por defecto', async () => {
    otraConfig = { config: { config_por_marco: { '4h': { ...CONFIG.config.config_por_marco['4h'], piso_sl_pct: 150, tipo_piso_sl: '$', delta_sl_valor: 1.5, tipo_delta_sl: '$' } } } };
    const user = userEvent.setup();
    renderBarra();
    await screen.findByLabelText('Capital de Cuenta ($)');
    const [piso, delta] = screen.getAllByRole('textbox', { name: 'Tipo' });
    await elegir(user, piso, '%');
    await elegir(user, delta, '%');
    expect(screen.getByLabelText('Piso Mínimo SL (%)')).toHaveValue('0.2');
    expect(screen.getByLabelText('Delta de Seguridad SL')).toHaveValue('1.5');
  });

  it('un error del guardado automático usa el nombre del ajuste y se quita al guardarse bien', async () => {
    otraConfig = { config: { auto_guardar_config: true } };
    const normal = fetchMock.getMockImplementation()!;
    let falla = true;
    fetchMock.mockImplementation(async (url: string, init?: RequestInit) =>
      url === '/api/ajustes' && init?.method === 'PUT' && falla
        ? json({ detail: { errores: { riesgo_pct: 'debe estar entre 0.1 y 15' } } }, 422)
        : normal(url, init),
    );
    const user = userEvent.setup();
    renderBarra();
    const riesgo = await screen.findByLabelText('Riesgo Máximo por Operación (%)');
    await user.clear(riesgo);
    await user.type(riesgo, '1');
    expect(await screen.findByText('Riesgo por operación (%): debe estar entre 0.1 y 15', {}, { timeout: 3000 })).toBeInTheDocument();
    falla = false;
    await user.type(riesgo, '.2');
    await waitFor(() => expect(enviado(1)).toEqual({ compartidos: { riesgo_pct: 1.2 } }), { timeout: 3000 });
    await waitFor(() => expect(screen.queryByText(/debe estar entre 0.1 y 15/)).toBeNull());
  });

  it('entrar y salir por partes son dos interruptores, y sin entrada por partes sobra el de la probabilidad', async () => {
    const user = userEvent.setup();
    renderBarra();
    expect(await screen.findByLabelText('Entrar por partes')).toBeChecked();
    expect(screen.getByLabelText('Salir por partes')).toBeChecked();
    await user.click(screen.getByLabelText('Salir por partes'));
    expect(screen.getByLabelText('Contar la probabilidad al escalonar')).toBeInTheDocument();
    await user.click(screen.getByLabelText('Entrar por partes'));
    expect(screen.queryByLabelText('Contar la probabilidad al escalonar')).toBeNull();
    await user.click(screen.getByRole('button', { name: /Guardar Configuración/ }));
    await waitFor(() => expect(enviado(0)).toEqual({ compartidos: { entrada_por_partes: false, salida_por_partes: false } }));
  });

  it('el stop se guarda en el marco elegido', async () => {
    const user = userEvent.setup();
    renderBarra();
    await screen.findByLabelText('Capital de Cuenta ($)');
    await user.click(within(screen.getByLabelText('Marco del stop')).getByText('1h'));
    const mult = screen.getByLabelText('Multiplicador ATR (SL)');
    await user.clear(mult);
    await user.type(mult, '2.5');
    expect(await screen.findByLabelText('Cambios sin guardar')).toHaveTextContent(/Propios de 1h.*Multiplicador ATR del stop: .* → 2\.5/);
    await user.click(screen.getByRole('button', { name: /Guardar Configuración/ }));
    await waitFor(() => {
      const put = fetchMock.mock.calls.find(([u, i]) => u === '/api/ajustes' && i?.method === 'PUT');
      expect(put).toBeTruthy();
      expect(JSON.parse(String(put![1].body))).toEqual({ compartidos: {}, stop: { mult_atr_sl: 2.5 }, marco_stop: '1h' });
    });
  });

  it('valida los tickers antes de agregarlos y permite descartar', async () => {
    const user = userEvent.setup();
    renderBarra();
    const input = await screen.findByLabelText('Agregar tickers');
    await user.type(input, 'coin, zzzz, aapl{Enter}');
    expect(await screen.findByText(/Agregados: COIN/)).toBeInTheDocument();
    expect(screen.getByText(/ZZZZ \(sin datos recientes\)/)).toBeInTheDocument();
    expect(screen.getByText('📡 Activos en Radar (3)')).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: /Descartar cambios/ }));
    expect(screen.getByText('📡 Activos en Radar (2)')).toBeInTheDocument();
  });

  it('quitar todos los activos vacía el Radar al guardar, y se puede deshacer aunque se recargue', async () => {
    const user = userEvent.setup();
    renderBarra();
    await screen.findByLabelText('Agregar tickers');
    const lista = () => screen.queryAllByRole('button', { name: /^Quitar [A-Z]+$/ }).map((b) => b.getAttribute('aria-label')!.slice(7));
    const antes = lista();
    expect(antes).toHaveLength(2);
    // Uno a uno también se puede llegar a cero.
    await user.click(screen.getByRole('button', { name: `Quitar ${antes[1]}` }));
    await user.click(screen.getByRole('button', { name: `Quitar ${antes[0]}` }));
    expect(lista()).toEqual([]);
    await user.click(screen.getByRole('button', { name: `↩️ ${antes[0]}` }));
    await user.click(screen.getByRole('button', { name: `↩️ ${antes[1]}` }));
    expect(lista()).toEqual(antes);

    await user.click(screen.getByRole('button', { name: '🧹 Quitar todos' }));
    expect(screen.getByText('📡 Activos en Radar (0)')).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: /Guardar Configuración/ }));
    await waitFor(() => {
      const put = fetchMock.mock.calls.find(([u, i]) => u === '/api/ajustes' && i?.method === 'PUT');
      expect(JSON.parse(String(put?.[1].body))).toEqual({ compartidos: { tickers: [] } });
    });

    // Al recargar, con el Radar ya vacío, «Deshacer» devuelve los de antes en su orden.
    cleanup();
    const normal = fetchMock.getMockImplementation()!;
    fetchMock.mockImplementation(async (url: string, init?: RequestInit) =>
      url === '/api/config' ? json({ ...CONFIG, config: { ...CONFIG.config, tickers: [] } }) : normal(url, init),
    );
    renderBarra();
    await screen.findByText('📡 Activos en Radar (0)');
    await user.click(screen.getByRole('button', { name: '↩️ 2 activos' }));
    expect(lista()).toEqual(antes);
  });

  it('al deshacer, el activo vuelve con su marca de favorito; al agregarlo a mano, sin ella', async () => {
    const user = userEvent.setup();
    const normal = fetchMock.getMockImplementation()!;
    let guardado: Record<string, unknown> = { ...CONFIG.config, favoritos_ejecucion: ['NVDA'] };
    fetchMock.mockImplementation(async (url: string, init?: RequestInit) => {
      if (url === '/api/config') return json({ ...CONFIG, config: guardado });
      if (url === '/api/ajustes' && init?.method === 'PUT') {
        guardado = { ...guardado, ...JSON.parse(String(init.body)).compartidos };
      }
      return normal(url, init);
    });
    const puts = () => fetchMock.mock.calls.filter(([u, i]) => u === '/api/ajustes' && i?.method === 'PUT').map(([, i]) => JSON.parse(String(i?.body)).compartidos);
    renderBarra();
    const input = await screen.findByLabelText('Agregar tickers');

    // Sin guardar entre medias no queda ningún cambio pendiente.
    await user.click(screen.getByRole('button', { name: '🧹 Quitar todos' }));
    await user.click(screen.getByRole('button', { name: '↩️ 2 activos' }));
    expect(screen.queryByLabelText('Cambios sin guardar')).not.toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: '🧹 Quitar todos' }));
    await user.click(screen.getByRole('button', { name: /Guardar Configuración/ }));
    await waitFor(() => expect(puts()).toEqual([{ tickers: [], favoritos_ejecucion: [] }]));
    await waitFor(() => expect(screen.queryByLabelText('Cambios sin guardar')).not.toBeInTheDocument());
    await user.click(screen.getByRole('button', { name: '↩️ 2 activos' }));
    await user.click(screen.getByRole('button', { name: /Guardar Configuración/ }));
    await waitFor(() => expect(puts()).toHaveLength(2));
    expect(puts()[1]).toEqual({ tickers: CONFIG.config.tickers, favoritos_ejecucion: ['NVDA'] });
    await waitFor(() => expect(screen.queryByLabelText('Cambios sin guardar')).not.toBeInTheDocument());

    await user.click(screen.getByRole('button', { name: 'Quitar NVDA' }));
    await user.type(input, 'nvda{Enter}');
    await screen.findByRole('button', { name: 'Quitar NVDA' });
    await user.click(screen.getByRole('button', { name: /Guardar Configuración/ }));
    await waitFor(() => expect(puts()).toHaveLength(3));
    expect(puts()[2]).toEqual({ favoritos_ejecucion: [] });
  });

  it('deshacer tras vaciar y agregar devuelve los de antes con el nuevo detrás', async () => {
    const user = userEvent.setup();
    renderBarra();
    const input = await screen.findByLabelText('Agregar tickers');
    const lista = () => screen.queryAllByRole('button', { name: /^Quitar [A-Z]+$/ }).map((b) => b.getAttribute('aria-label')!.slice(7));
    const antes = lista();
    await user.click(screen.getByRole('button', { name: '🧹 Quitar todos' }));
    await user.type(input, 'coin{Enter}');
    await user.click(await screen.findByRole('button', { name: '↩️ 2 activos' }));
    expect(lista()).toEqual([...antes, 'COIN']);
    // Uno suelto sigue volviendo como siempre.
    await user.click(screen.getByRole('button', { name: `Quitar ${antes[0]}` }));
    await user.click(screen.getByRole('button', { name: `↩️ ${antes[0]}` }));
    expect(lista()).toEqual([antes[1], 'COIN', antes[0]]);
    expect(screen.getByRole('button', { name: '↩️ Deshacer' })).toBeDisabled();
  });

  it('los ajustes avanzados se guardan en su marco y respetan los interruptores', async () => {
    const user = userEvent.setup();
    renderBarra();
    await user.click(await screen.findByText('🔧 Ajustes Avanzados'));
    const marcos = await screen.findByLabelText('Marco de los ajustes avanzados');
    await waitFor(() => expect(screen.getByLabelText('Umbral confluencia para Señal (±)')).toBeDisabled());
    expect(screen.getByText(/Marcos superiores para/)).toHaveTextContent('1D, 1W');
    await user.click(within(marcos).getByText('15m'));
    await waitFor(() => expect(screen.getByText(/Marcos superiores para/)).toHaveTextContent('1h, 4h'));
    expect(screen.queryByLabelText('Detectar absorción por volumen (5m)')).not.toBeInTheDocument();
    await user.click(screen.getByLabelText('Personalizar umbral de confluencia'));
    const umbral = screen.getByLabelText('Umbral confluencia para Señal (±)');
    expect(umbral).toBeEnabled();
    await user.clear(umbral);
    await user.type(umbral, '5.5');
    expect(screen.getByText('Umbral activo: ±5.5 (personalizado).')).toBeInTheDocument();
    expect(within(marcos).getByText('15m •')).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: /Guardar Configuración/ }));
    await waitFor(() => {
      const put = fetchMock.mock.calls.find(([u, i]) => u === '/api/ajustes' && i?.method === 'PUT');
      expect(put).toBeTruthy();
      expect(JSON.parse(String(put![1].body))).toEqual({
        compartidos: {},
        avanzados: { usar_umbral_personalizado: true, umbral_veredicto: 5.5 },
        marco_avanzados: '15m',
      });
    });
  });

  it('el contexto macro sigue la escena y se guarda como compartido', async () => {
    const user = userEvent.setup();
    renderBarra();
    await user.click(await screen.findByText('🌐 Contexto Macro y Eventos'));
    const ventana = await screen.findByLabelText('Minutos antes y después del evento');
    expect(ventana).toBeDisabled();
    await user.click(screen.getByRole('textbox', { name: 'Escena del mercado' }));
    await user.click(await screen.findByRole('option', { name: 'Pausa por noticia / dato' }));
    expect(screen.getByLabelText('Pausar señales cerca de eventos programados')).toBeChecked();
    expect(ventana).toBeEnabled();
    expect(screen.queryByLabelText('Activa fila 1')).not.toBeInTheDocument(); // la tabla vive en la pestaña Eventos
    await user.click(screen.getByRole('button', { name: /Guardar Configuración/ }));
    await waitFor(() => {
      const put = fetchMock.mock.calls.find(([u, i]) => u === '/api/ajustes' && i?.method === 'PUT');
      expect(put).toBeTruthy();
      expect(JSON.parse(String(put![1].body))).toEqual({
        compartidos: {
          escena_macro: 'Pausa por noticia / dato',
          modo_macro: 'EVENTO_PROXIMO',
          bloquear_evento_macro: true,
        },
      });
    });
  });

  it('guarda notificaciones por marco y grabación de señales', async () => {
    const user = userEvent.setup();
    renderBarra();

    // 🔔 Notificaciones (marco 4h vigilado)
    await user.click(await screen.findByText('🔔 Notificaciones'));
    const movChk = await screen.findByLabelText('⚡ Alertar movimientos fuertes de precio en 4h');
    await user.click(movChk);

    // 📹 Grabar señales
    await user.click(screen.getByText('📹 Grabar señales'));
    await user.click(await screen.findByLabelText('🔴 Grabar señales en vivo'));

    await user.click(screen.getByRole('button', { name: /Guardar Configuración/ }));
    await waitFor(() => {
      const put = fetchMock.mock.calls.find(([u, i]) => u === '/api/ajustes' && i?.method === 'PUT');
      expect(put).toBeTruthy();
      const body = JSON.parse(String(put![1].body));
      expect(body.compartidos.grabar_senales).toBe(true);
      expect(body.notificaciones).toEqual({ ntfy_mov_activo: true });
      expect(body.marco_notificaciones).toBe('4h');
    });
  });

  it('avisa y graba por sector, diciendo qué activos entran', async () => {
    const user = userEvent.setup();
    renderBarra();
    await user.click(await screen.findByText('📹 Grabar señales'));
    await user.click(await screen.findByRole('textbox', { name: 'Activos a grabar en vivo' }));
    await user.click(await screen.findByRole('option', { name: 'Por sector' }));
    expect(await screen.findByText('⚠️ Elige al menos un sector.')).toBeInTheDocument();
    await user.click(await screen.findByRole('textbox', { name: 'Sectores a grabar en vivo' }));
    await user.click(await screen.findByRole('option', { name: 'Tecnología (1)' }));
    expect(screen.getByText(/2 activo\(s\): AAPL, NVDA\. Aún sin sector conocido, incluidos para no perder nada: NVDA/)).toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: /Notificaciones/ }));
    const porSector = await waitFor(() => {
      const radio = document.querySelector<HTMLInputElement>('input[name^="ntfy_alc_senal_"][value="Por sector"]');
      expect(radio).toBeTruthy();
      return radio!;
    });
    await user.click(porSector);
    await user.click(await screen.findByRole('textbox', { name: /^Sectores \(\d+[mhDW]\)$/ }));
    await user.click((await screen.findAllByRole('option', { name: 'Tecnología (1)' })).at(-1)!);
    await user.click(screen.getByRole('button', { name: /Guardar Configuración/ }));
    await waitFor(() => {
      const put = fetchMock.mock.calls.find(([u, i]) => u === '/api/ajustes' && i?.method === 'PUT');
      expect(put).toBeTruthy();
      const cuerpo = JSON.parse(String(put![1].body));
      expect(cuerpo.compartidos).toEqual({ grabar_vivo_alcance: 'Por sector', grabar_vivo_sectores: ['Tecnología'] });
      expect(cuerpo.notificaciones).toEqual({ ntfy_alcance: 'Por sector', ntfy_sectores: ['Tecnología'] });
    });
  });

  it('permite ver alertas activas y crear alerta rápida en 🎯 Alertas', async () => {
    const user = userEvent.setup();
    renderBarra();
    await user.click(await screen.findByText('🎯 Alertas'));
    expect(await screen.findByText(/150\.00/)).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: '⚡ Crear' }));
    await waitFor(() => {
      const post = fetchMock.mock.calls.find(([u, i]) => u === '/api/ajustes/alertas' && i?.method === 'POST');
      expect(post).toBeTruthy();
    });
  });

  it('guarda automáticamente y oculta el botón Guardar Configuración cuando el autoguardado está activado', async () => {
    const user = userEvent.setup();
    renderBarra();
    const swAuto = await screen.findByLabelText('💾 Guardar configuración automáticamente');
    expect(screen.getByRole('button', { name: /Guardar Configuración/ })).toBeInTheDocument();
    await user.click(swAuto);
    expect(screen.queryByRole('button', { name: /Guardar Configuración/ })).not.toBeInTheDocument();

    await waitFor(
      () => {
        const put = fetchMock.mock.calls.find(([u, i]) => u === '/api/ajustes' && i?.method === 'PUT');
        expect(put).toBeTruthy();
        expect(JSON.parse(String(put![1].body))).toEqual({
          compartidos: { auto_guardar_config: true },
        });
      },
      { timeout: 2500 },
    );
  });

  it('recuerda las secciones que cerraste al volver a abrir la barra', async () => {
    const user = userEvent.setup();
    renderBarra();
    const riesgo = await screen.findByRole('button', { name: '💼 Gestión de Riesgo' });
    expect(riesgo).toHaveAttribute('aria-expanded', 'true');
    await user.click(riesgo);
    expect(riesgo).toHaveAttribute('aria-expanded', 'false');
    cleanup();
    renderBarra();
    expect(await screen.findByRole('button', { name: '💼 Gestión de Riesgo' })).toHaveAttribute('aria-expanded', 'false');
  });
});
