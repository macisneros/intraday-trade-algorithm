import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MantineProvider } from '@mantine/core';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { Portafolio } from './Portafolio';

vi.mock('../api/useEventosWs', () => ({ useEventosWs: () => 'conectado' }));

const RESPUESTA = {
  disponible: true, motivo: '', direccion: 'Solo compras', marco: '4h', marco_interfaz: '4h', max_por_sector: 1,
  incluir_indices: false, gestion_riesgo_activa: true, capital: 1000, n_sectores_total: 11,
  resumen: { n_activos: 1, n_candidatos: 3, sectores_cubiertos: ['Tecnología'], riesgo_total: 5, riesgo_pct_cuenta: 0.5, inversion_total: 200, concentrados: [], pct_por_sector: {}, supera_capital: false, sectores_mixtos: [] },
  columnas: ['Ticker', 'Sector', 'Veredicto', 'Confluencia', 'Riesgo $'],
  filas: [{ Ticker: 'NVDA', Sector: 'Tecnología', Veredicto: 'COMPRA', Confluencia: 6.5, 'Riesgo $': 5 }],
  descartados: [{ Ticker: 'AMD', Sector: 'Tecnología', Veredicto: 'COMPRA', Confluencia: 3, Motivo: 'Ya hay 1 de Tecnología con más Confluencia' }],
  radar_por_sector: [{ Sector: 'Tecnología', Activos: 'NVDA, AMD', N: 2 }],
  sectores_faltantes: ['Energía'],
  sugerencias: [{ ticker: 'XLE', sector: 'Energía' }],
};

function json(c: unknown, status = 200) {
  return new Response(JSON.stringify(c), { status, headers: { 'Content-Type': 'application/json' } });
}

describe('Portafolio', () => {
  let fetchMock: ReturnType<typeof vi.fn>;
  beforeEach(() => {
    window.localStorage.clear();
    fetchMock = vi.fn(async (url: string) => {
      if (url.startsWith('/api/portafolio')) return json(RESPUESTA);
      return json({}, 404);
    });
    vi.stubGlobal('fetch', fetchMock);
  });
  afterEach(() => vi.unstubAllGlobals());

  it('muestra KPIs, tabla y pide de nuevo al cambiar la dirección', async () => {
    const user = userEvent.setup();
    render(
      <MantineProvider forceColorScheme="dark">
        <Portafolio />
      </MantineProvider>,
    );
    expect(await screen.findByText('NVDA')).toBeInTheDocument();
    expect(screen.getByText('1 de 11')).toBeInTheDocument();
    expect(screen.getAllByText('$5.00').length).toBe(2); // KPI de riesgo total y celda de la tabla
    expect(screen.getByText('0.50% de la cuenta')).toBeInTheDocument();
    expect(screen.getByText('Solo 1 sector con veredicto: la diversificación es baja.')).toBeInTheDocument();
    expect(fetchMock.mock.calls[0][0]).toContain('direccion=Solo+compras');
    await user.click(screen.getByText('Solo ventas'));
    await waitFor(() => expect(fetchMock.mock.calls.some(([u]) => String(u).includes('direccion=Solo+ventas'))).toBe(true));
    expect(JSON.parse(window.localStorage.getItem('warren.portafolio') ?? '{}').direccion).toBe('Solo ventas');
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
