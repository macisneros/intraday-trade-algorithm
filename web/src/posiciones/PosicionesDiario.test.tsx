import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MantineProvider } from '@mantine/core';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { PosicionesDiario } from './PosicionesDiario';
import { cssAObjeto, ordenarPor, sinEscapes, valorOrden } from './formato';

vi.mock('../api/useEventosWs', () => ({ useEventosWs: () => 'conectado' }));

const VISTA = {
  marco: '5m',
  gestion_riesgo_activa: true,
  titulo_alertas: '🚨 Toques de SL / TP detectados (barrido de velas post-entrada)',
  alertas: [{ id: 't1', nivel: 'error', texto: '🚨 **AAPL (LONG)** cruzó tu **SL (\\$336.50)**.' }],
  kpis: [{ titulo: 'Posiciones Abiertas', valor: '2', delta: '⚠️ 1 alerta(s) SL/TP', delta_mala: true }],
  abiertas: [
    { id: 't1', fila: { Ticker: 'AAPL', 'PnL $': '+$80.30', Estado: '🚨 SL tocado' }, estilos: { 'PnL $': 'color: #4caf50; font-weight: 700;' } },
    { id: 't2', fila: { Ticker: 'NVDA', 'PnL $': '-$1,200.00', Estado: 'Abierta' }, estilos: {} },
  ],
  aviso_eod: null,
  diario: {
    total: 1, n_filtradas: 1, rango_txt: 'Todo (2026-12-07 → 2026-12-09)', rango_invertido: false, fecha_min: '2026-12-07', fecha_max: '2026-12-09',
    ganancia_bruta: '+$10.00', perdida_bruta: '$0.00', ganancia_neta: '+$10.00',
    metricas: [{ titulo: 'Win Rate', valor: '100.0%', delta: null, delta_mala: false }],
    curva: [{ etiqueta: 'Inicio', acumulado: 0, detalle: 'Inicio' }, { etiqueta: '#1 SKYD', acumulado: 10, detalle: '#1 SKYD' }],
    filas: [{ id: 'c1', fila: { 'Salida NY': '09/12 14:23', Ticker: 'SKYD', 'PnL $': '+$10.00' }, estilos: {} }],
    setups: [], opciones_tickers: ['SKYD'], opciones_motivos: ['Manual'], favoritos: ['AAPL'],
  },
};

describe('formato de posiciones', () => {
  it('convierte estilos, quita escapes y ordena celdas con formato', () => {
    expect(cssAObjeto('background-color: #7a1c1c; font-weight: 700;')).toEqual({ backgroundColor: '#7a1c1c', fontWeight: '700' });
    expect(sinEscapes('SL (\\$336.50)')).toBe('SL ($336.50)');
    expect(valorOrden('-$1,200.00')).toBe(-1200);
    expect(valorOrden('+1.33R')).toBe(1.33);
    expect(ordenarPor(VISTA.abiertas, 'PnL $', 'asc').map((f) => f.id)).toEqual(['t2', 't1']);
  });
});

describe('PosicionesDiario', () => {
  let fetchMock: ReturnType<typeof vi.fn>;
  beforeEach(() => {
    window.localStorage.clear();
    fetchMock = vi.fn(async () => new Response(JSON.stringify(VISTA), { status: 200, headers: { 'Content-Type': 'application/json' } }));
    vi.stubGlobal('fetch', fetchMock);
  });
  afterEach(() => vi.unstubAllGlobals());

  it('muestra alertas, KPIs, abiertas y diario, y filtra por periodo', async () => {
    const user = userEvent.setup();
    render(
      <MantineProvider forceColorScheme="dark">
        <PosicionesDiario />
      </MantineProvider>,
    );
    expect(await screen.findByText(/cruzó tu/)).toHaveTextContent('SL ($336.50)');
    expect(screen.getByText('⚠️ 1 alerta(s) SL/TP')).toBeInTheDocument();
    const abiertas = screen.getByRole('table', { name: 'Posiciones abiertas' });
    expect(within(abiertas).getByText('+$80.30')).toHaveStyle({ color: '#4caf50' });
    expect(screen.getByRole('table', { name: 'Operaciones cerradas' })).toHaveTextContent('SKYD');
    expect(screen.getByRole('img', { name: 'Ganancia neta acumulada' })).toBeInTheDocument();
    await user.click(screen.getByLabelText('⭐ Filtrar por Favoritos'));
    await waitFor(() => expect(fetchMock.mock.calls.some(([u]) => String(u).includes('usar_favoritos=true'))).toBe(true));
    expect(JSON.parse(window.localStorage.getItem('warren.posiciones') ?? '{}').usarFavoritos).toBe(true);
  });
});
