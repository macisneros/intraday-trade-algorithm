import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MantineProvider } from '@mantine/core';
import { afterEach, describe, expect, it, vi } from 'vitest';
import type { BarridoActivo, ColumnaRadar, FilaRadar } from '../api/tipos';
import { EVENTO_VER_BARRIDO, tomarPeticionBarrido } from '../grafico/pedirBarrido';
import { estiloPorProbabilidad } from './formato';
import { TablaRadar } from './TablaRadar';

const COLUMNAS: ColumnaRadar[] = [
  { id: 'Ticker', etiqueta: 'Ticker', ayuda: '', formato: null },
  { id: 'Veredicto', etiqueta: 'Veredicto', ayuda: '', formato: null },
  { id: 'ATR', etiqueta: 'ATR', ayuda: '', formato: null },
];
const filas = (tks: string[]): FilaRadar[] => tks.map((Ticker) => ({ Ticker, Veredicto: 'ESPERAR / NEUTRAL', ATR: 1 }));
const activo = (ticker: string, tramos: BarridoActivo['tramos'], cierraEn: number): BarridoActivo => ({
  ticker, disponible: true, motivo: '', horario: '10:30–10:35', cierra_en: cierraEn, en_vivo: true, precio_actual: 100, prob_fuera: 0.01, tramos,
});
const TRAMOS: Record<string, BarridoActivo['tramos']> = {
  AAPL: [{ veredicto: 'ESPERAR', desde: 98, hasta: 102, prob: 0.99, conf_min: null, conf_max: null }],
  ORCL: [{ veredicto: 'VENTA', desde: 98, hasta: 99.1, prob: 0.13, conf_min: null, conf_max: null }, { veredicto: 'ESPERAR', desde: 99.2, hasta: 102, prob: 0.86, conf_min: null, conf_max: null }],
  NVDA: [{ veredicto: 'ESPERAR', desde: 98, hasta: 100.2, prob: 0.58, conf_min: null, conf_max: null }, { veredicto: 'COMPRA', desde: 100.3, hasta: 102, prob: 0.41, conf_min: null, conf_max: null }],
};

function montar(marco = '5m', cierraEn = Date.now() / 1000 + 200) {
  const pedidos: string[] = [];
  vi.stubGlobal('fetch', vi.fn(async (u: string) => {
    const url = new URL(u, 'http://x');
    pedidos.push(`${url.pathname}?${url.searchParams.get('tickers')}`);
    const tks = (url.searchParams.get('tickers') ?? '').split(',');
    return new Response(JSON.stringify({ disponible: true, motivo: '', marco, horario: '10:30–10:35', en_replay: false, activos: tks.map((t) => activo(t, TRAMOS[t], cierraEn)) }), {
      status: 200, headers: { 'Content-Type': 'application/json' },
    });
  }));
  const comun = { columnas: COLUMNAS, umbralEspacioPct: 50, umbralEspacioAtr: 1.5 };
  const ui = (clave: string, enReplay = false) => (
    <MantineProvider>
      <section aria-label="fav"><TablaRadar {...comun} etiqueta="Favoritos" filas={filas(['ORCL'])} barrido={{ marco, clave, enReplay }} /></section>
      <section aria-label="cuadro"><TablaRadar {...comun} etiqueta="Cuadro" filas={filas(['AAPL', 'ORCL', 'NVDA'])} barrido={{ marco, clave }} paginar /></section>
    </MantineProvider>
  );
  const r = render(ui('1'));
  return { pedidos, otraClave: () => r.rerender(ui('2')), replay: (si: boolean) => r.rerender(ui('1', si)) };
}

describe('Barrido en las tablas del Radar', () => {
  afterEach(() => vi.unstubAllGlobals());

  it('cada tabla barre solo sus activos, ordena por probabilidad y abre el gráfico', async () => {
    const user = userEvent.setup();
    const { pedidos, otraClave } = montar();
    const fav = within(screen.getByRole('region', { name: 'fav' }));
    const cuadro = within(screen.getByRole('region', { name: 'cuadro' }));
    expect(cuadro.queryByText(/Si la vela cierra en/)).toBeNull();
    await user.click(cuadro.getByRole('button', { name: '📏 Barrer 3 activos' }));
    expect(await cuadro.findByText('🎲 41% · COMPRA · $100.30 o más')).toBeInTheDocument();
    expect(cuadro.getByText('🎲 13% · VENTA · $99.10 o menos')).toBeInTheDocument();
    expect(cuadro.getByText('Sin señal cerca')).toBeInTheDocument();
    expect(fav.queryByText(/Si la vela cierra en/)).toBeNull();
    await user.click(fav.getByRole('button', { name: '📏 Barrer 1 activo' }));
    expect(await fav.findByText('🎲 13% · VENTA · $99.10 o menos')).toBeInTheDocument();
    expect(pedidos).toEqual(['/api/barrido/5m?AAPL,ORCL,NVDA', '/api/barrido/5m?ORCL']);

    const orden = () => cuadro.getAllByRole('row').slice(1).map((f) => within(f).getAllByRole('cell')[0].textContent);
    expect(orden()).toEqual(['AAPL', 'ORCL', 'NVDA']);
    await user.click(cuadro.getByRole('button', { name: /Si la vela cierra en/ }));
    expect(orden()).toEqual(['NVDA', 'ORCL', 'AAPL']);

    const alPedir = vi.fn();
    window.addEventListener(EVENTO_VER_BARRIDO, alPedir);
    const celda = cuadro.getByRole('button', { name: 'Ver el barrido de NVDA en el gráfico' });
    expect(celda).toHaveStyle({ opacity: '1' });
    await user.click(celda);
    window.removeEventListener(EVENTO_VER_BARRIDO, alPedir);
    expect(alPedir).toHaveBeenCalledTimes(1);
    expect(tomarPeticionBarrido()).toBe('NVDA');

    // Con otros ajustes sigue a la vista, pero atenuado.
    otraClave();
    expect(cuadro.getByRole('button', { name: 'Ver el barrido de NVDA en el gráfico' })).toHaveStyle({ opacity: '0.45' });
  });

  it('en Replay no se puede barrer y se esconde lo barrido; al volver a vivo sigue ahí', async () => {
    const user = userEvent.setup();
    const { pedidos, replay } = montar();
    const fav = within(screen.getByRole('region', { name: 'fav' }));
    await user.click(fav.getByRole('button', { name: '📏 Barrer 1 activo' }));
    await fav.findByRole('button', { name: /barrido de ORCL/ });
    replay(true);
    expect(fav.getByRole('button', { name: '📏 Barrer 1 activo' })).toBeDisabled();
    expect(fav.queryByText(/Si la vela cierra en/)).toBeNull();
    replay(false);
    expect(fav.getByRole('button', { name: /barrido de ORCL/ })).toBeInTheDocument();
    expect(pedidos).toHaveLength(1);
  });

  it('se atenúa al cerrar la vela', async () => {
    const user = userEvent.setup();
    montar('5m', Date.now() / 1000 + 1.2);
    const fav = within(screen.getByRole('region', { name: 'fav' }));
    await user.click(fav.getByRole('button', { name: '📏 Barrer 1 activo' }));
    const celda = await fav.findByRole('button', { name: /barrido de ORCL/ });
    await waitFor(() => expect(celda).toHaveStyle({ opacity: '0.45' }), { timeout: 3000 });
  });

  it('pinta la señal con más fuerza cuanto más probable es', () => {
    const fondo = (p: number | null) => estiloPorProbabilidad('VENTA', p).backgroundColor;
    expect([null, 0.7, 0.69, 0.3, 0.29].map(fondo)).toEqual(['#ff1744', '#ff1744', '#ff174459', '#ff174459', 'transparent']);
    expect(estiloPorProbabilidad('ESPERAR / NEUTRAL', 0.1).backgroundColor).toBe('#2f3542');
  });

  it.each(['1D', '1W'])('en %s también hay botón', (marco) => {
    montar(marco);
    expect(screen.getAllByRole('button', { name: /Barrer/ }).length).toBeGreaterThan(0);
  });
});
