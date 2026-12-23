import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MantineProvider } from '@mantine/core';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { EstadisticasLaboratorio, LaboratorioResponse, SenalHistorial } from '../api/tipos';
import { SenalesCalibracion } from './SenalesCalibracion';
import { FILTROS_VACIOS, filtrarSenales, kpisSenales, resumenPorSetup } from './formato';

vi.mock('../api/useEventosWs', () => ({ useEventosWs: () => 'conectado' }));

function senal(p: Partial<SenalHistorial>): SenalHistorial {
  return {
    id: 'a', fecha_ny: '2026-12-18', hora_ny: '10:00', ticker: 'AAPL', marco: '5m', veredicto: 'COMPRA', origen: 'En vivo',
    precio_senal: 100, precio_actual: 101, var_pct: 1, max_favor_pct: 2, max_contra_pct: 0.5, estado: 'A favor', confluencia: 7.5,
    setup: 'Ruptura', regimen: 'TENDENCIA', espacio: 'Libre', objetivo_r: '+2R', metodo_r: 'ATR', rvol: 1.5, contexto_macro: '',
    ajustes_avanzados: '', operada: false, nota: '', ...p,
  };
}

const FILAS = [
  senal({ id: 'a' }),
  senal({ id: 'b', ticker: 'NVDA', veredicto: 'VENTA', estado: 'En contra', var_pct: -2, max_favor_pct: 0.4, max_contra_pct: 3, setup: 'Squeeze', origen: 'Retrospectiva', operada: true, nota: 'entré tarde' }),
  senal({ id: 'c', ticker: 'MSFT', estado: 'Reciente', var_pct: null, setup: 'Ruptura' }),
];

const SIN_MUESTRA: EstadisticasLaboratorio = {
  n: 0, ganadas: 0, perdidas: 0, pct_acierto: null, ic_inf: null, ic_sup: null, exp_r: null, total_r: 0, peor_racha: 0, max_caida_r: 0, factor_beneficio: null,
};
const LABORATORIO: LaboratorioResponse = {
  marco: '5m', fuente: 'combinado', etiqueta_r: '+2R', metodo_sl_corto: 'ATR + Piso', velas_disponibles: true, n_historial: 0, n_velas: 0,
  min_muestra_fiable: 20, objetivo_r: 2, equilibrio_pct: 33.3, filtros: { direccion: 'AMBAS', conf_min: 0, prob_min: 0, activos: [], tramos: {} },
  hay_filtros: false, todas: SIN_MUESTRA, filtradas: SIN_MUESTRA, conclusion: '', desglose: {}, nombres_factor: {}, nombres_tramo: {}, activos: [],
};

describe('formato de señales', () => {
  it('KPIs y resumen por setup como en Streamlit', () => {
    expect(kpisSenales(FILAS)).toEqual({ registradas: '3', aFavor: '1/2 (50%)', varProm: '-0.50%', mfeProm: '+1.20%' });
    expect(resumenPorSetup(FILAS)).toEqual([
      { Setup: 'Ruptura', Señales: 2, 'A favor (%)': '100.0%', 'Var % prom.': '+1.00%', 'Máx. a favor prom.': '+2.00%', 'Máx. en contra prom.': '-0.50%' },
      { Setup: 'Squeeze', Señales: 1, 'A favor (%)': '0.0%', 'Var % prom.': '-2.00%', 'Máx. a favor prom.': '+0.40%', 'Máx. en contra prom.': '-3.00%' },
    ]);
  });

  it('filtra por texto (ticker o nota), origen y operadas', () => {
    expect(filtrarSenales(FILAS, { ...FILTROS_VACIOS, busqueda: 'tarde' }).map((s) => s.id)).toEqual(['b']);
    expect(filtrarSenales(FILAS, { ...FILTROS_VACIOS, origen: 'En vivo' }).map((s) => s.id)).toEqual(['a', 'c']);
    expect(filtrarSenales(FILAS, { ...FILTROS_VACIOS, soloOperadas: true }).map((s) => s.id)).toEqual(['b']);
  });
});

describe('SenalesCalibracion', () => {
  let fetchMock: ReturnType<typeof vi.fn>;
  beforeEach(() => {
    fetchMock = vi.fn(async (url: string, init?: RequestInit) => {
      const json = (c: unknown) => new Response(JSON.stringify(c), { status: 200, headers: { 'Content-Type': 'application/json' } });
      if (url === '/api/senales') return json({ disponible: true, motivo: '', grabacion_en_vivo: true, velas_disponibles: true, filas: FILAS });
      if (url === '/api/senales/laboratorio') return json(LABORATORIO);
      if (url.endsWith('/detalle'))
        return json({ id: 'a', etiqueta: 'x', con_snapshot: true, macro_activo: false, texto_macro: '', eventos: [], texto_ajustes: '- **Umbral confluencia:** 5.0 (personalizado)' });
      if (init?.method === 'PATCH') return json({ id: 'a', guardado: true });
      return json({});
    });
    vi.stubGlobal('fetch', fetchMock);
  });
  afterEach(() => vi.unstubAllGlobals());

  it('muestra KPIs y guarda Operada al marcarla', async () => {
    const user = userEvent.setup();
    render(
      <MantineProvider forceColorScheme="dark">
        <SenalesCalibracion />
      </MantineProvider>,
    );
    const tabla = await screen.findByRole('table', { name: 'Señales registradas' });
    expect(screen.getByText('1/2 (50%)')).toBeInTheDocument();
    // El orden va solo por el menú: las cabeceras no son botones.
    expect(within(within(tabla).getAllByRole('row')[0]).queryByRole('button')).not.toBeInTheDocument();
    expect(screen.getByText(/Grabación en vivo activa/)).toBeInTheDocument();
    expect(within(tabla).getByText('📼 Retrospectiva')).toBeInTheDocument();
    await user.click(screen.getByLabelText('Operada AAPL 2026-12-18 10:00'));
    await waitFor(() => {
      const llamada = fetchMock.mock.calls.find(([, init]) => (init as RequestInit | undefined)?.method === 'PATCH');
      expect(llamada?.[0]).toBe('/api/senales/a');
      expect(JSON.parse(String((llamada?.[1] as RequestInit).body))).toEqual({ operada: true });
    });
    expect(screen.getByLabelText('Operada AAPL 2026-12-18 10:00')).toBeChecked();
  });

  it('renderiza curva y tabla de calibración aunque el backend envíe prob_emp_pct sin tasa_empirica_pct', async () => {
    fetchMock.mockImplementation(async (url: string) => {
      const json = (c: unknown) => new Response(JSON.stringify(c), { status: 200, headers: { 'Content-Type': 'application/json' } });
      if (url === '/api/senales') return json({ disponible: true, motivo: '', grabacion_en_vivo: false, velas_disponibles: true, filas: FILAS });
      if (url === '/api/senales/laboratorio') return json(LABORATORIO);
      if (url.startsWith('/api/senales/calibracion')) {
        return json({
          marco: '5m',
          solo_marco: true,
          fuente: 'Historial + Velas',
          objetivo_r: 2,
          etiqueta_r: '+2R',
          metodo_sl: 'ATR + Piso mínimo',
          metodo_sl_corto: 'ATR + Piso',
          gestion_riesgo_activa: true,
          equilibrio_pct: 33.3,
          suficiente: true,
          min_muestras: 20,
          n_total: 25,
          exitos_total: 12,
          tasa_base_pct: 48.0,
          bins: [
            { rango: '0.0–3.0', lo: 0, hi: 3, n: 10, exitos: 4, prob_emp_pct: 40.0, prob_calibrada_pct: 42.5, ic_inf_pct: 16.8, ic_sup_pct: 68.7, score_medio: 1.8 },
            { rango: '5.0–7.0', lo: 5, hi: 7, n: 15, exitos: 8, prob_emp_pct: 53.3, prob_calibrada_pct: 51.0, ic_inf_pct: 30.1, ic_sup_pct: 75.2, score_medio: 6.1 },
          ],
          activos_disponibles: ['AAPL', 'NVDA'],
          conteo_activos: { AAPL: 10, NVDA: 15 },
          conteo_veredictos: { COMPRA: 14, VENTA: 11 },
          ajustes_disponibles: [
            { valor: '', etiqueta: '⚙️ Configuración actual (25 señal(es))', es_actual: true },
            { valor: 'Umbral 5.0', etiqueta: 'Umbral 5.0 — 25 señal(es) · ✅ = actual', es_actual: true },
          ],
          configs_1r_grabadas: [{ clave: 'ATR + Piso', etiqueta: 'ATR + Piso — 25 señal(es)', sl_cfg: { metodo_sl: 'ATR + Piso mínimo' } }],
          velas_disponibles: true,
          n_velas_resueltas: 20,
          excluidas_config: {},
        });
      }
      return json({});
    });

    render(
      <MantineProvider forceColorScheme="dark">
        <SenalesCalibracion />
      </MantineProvider>,
    );
    const tablaCal = await screen.findByRole('table', { name: 'Tabla de calibración' });
    expect(within(tablaCal).getByText('40.0%')).toBeInTheDocument();
    expect(within(tablaCal).getByText('51.0%')).toBeInTheDocument();
    expect(screen.getByRole('img', { name: 'Curva de calibración +2R' })).toBeInTheDocument();
  });
});
