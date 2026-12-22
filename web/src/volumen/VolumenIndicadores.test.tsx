import { render, screen, waitFor, within } from '@testing-library/react';
import { MantineProvider } from '@mantine/core';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { VolumenIndicadores } from './VolumenIndicadores';
import { filtrarVolumen } from './formato';

vi.mock('../api/useEventosWs', () => ({ useEventosWs: () => 'conectado' }));

const DATOS = {
  disponible: true, marco: '5m', motivo: '', datos_id: 'x', umbral_espacio_pct: 50, umbral_espacio_atr: 1.5,
  columnas_escaner: [
    { id: 'Ticker', etiqueta: 'Ticker', ayuda: '', formato: null },
    { id: 'RVOL_Actual', etiqueta: 'RVOL actual', ayuda: '', formato: '%.2f' },
  ],
  columnas_diagnostico: [
    { id: 'Ticker', etiqueta: 'Ticker', ayuda: '', formato: null },
    { id: 'Regimen', etiqueta: 'Régimen', ayuda: '', formato: null },
    { id: 'Cierre_Vela_%', etiqueta: 'Cierre Vela %', ayuda: '', formato: '%.0f%%' },
  ],
  filas: [
    { Ticker: 'AAPL', RVOL_Actual: 1.2, Regimen: 'TENDENCIA', 'Cierre_Vela_%': 80 },
    { Ticker: 'NVDA', RVOL_Actual: 3.4, Regimen: 'RANGO', 'Cierre_Vela_%': 20 },
  ],
};

function tickers(tabla: HTMLElement) {
  return within(tabla).getAllByRole('row').slice(1).map((r) => within(r).getAllByRole('cell')[0].textContent);
}

describe('VolumenIndicadores', () => {
  beforeEach(() => {
    window.localStorage.clear();
    vi.stubGlobal('fetch', vi.fn(async () => new Response(JSON.stringify(DATOS), { status: 200, headers: { 'Content-Type': 'application/json' } })));
  });
  afterEach(() => vi.unstubAllGlobals());

  it('muestra las dos tablas y el orden del menú se aplica a las dos', async () => {
    // El clic en la cabecera está desactivado (el orden lo lleva el menú de la tabla, como en Streamlit).
    window.localStorage.setItem('warren.tc.tab2_vol_diag', JSON.stringify({ ord: [{ col: 'RVOL_Actual', asc: false }], flt: [] }));
    render(
      <MantineProvider forceColorScheme="dark">
        <VolumenIndicadores />
      </MantineProvider>,
    );
    const escaner = await screen.findByRole('table', { name: 'Escáner de volumen' });
    const diag = screen.getByRole('table', { name: 'Diagnóstico numérico' });
    expect(within(diag).getByText('80%')).toBeInTheDocument();
    await waitFor(() => expect(tickers(escaner)).toEqual(['NVDA', 'AAPL']));
    expect(tickers(diag)).toEqual(['NVDA', 'AAPL']);
  });

  it('filtra por ticker y régimen', () => {
    expect(filtrarVolumen(DATOS.filas, 'nv', null).map((f) => f.Ticker)).toEqual(['NVDA']);
    expect(filtrarVolumen(DATOS.filas, '', 'TENDENCIA').map((f) => f.Ticker)).toEqual(['AAPL']);
  });
});
