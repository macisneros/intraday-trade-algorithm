import { render, screen, waitFor } from '@testing-library/react';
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

describe('BarraAjustes', () => {
  let fetchMock: ReturnType<typeof vi.fn>;

  beforeEach(() => {
    fetchMock = vi.fn(async (url: string, init?: RequestInit) => {
      if (url === '/api/config') return json(CONFIG);
      if (url === '/api/ajustes' && init?.method === 'PUT') {
        const cuerpo = JSON.parse(String(init.body));
        return json({ guardado: true, claves: Object.keys({ ...cuerpo.compartidos, ...cuerpo.stop }), motor_avisado: true });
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
    const capital = await screen.findByLabelText('Capital de Cuenta ($)');
    expect(screen.getByRole('button', { name: /Guardar Configuración/ })).toBeDisabled();
    await user.clear(capital);
    await user.type(capital, '30000');
    expect(await screen.findByText('⚠️ Cambios sin guardar')).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: /Guardar Configuración/ }));
    await waitFor(() => expect(onGuardado).toHaveBeenCalled());
    const put = fetchMock.mock.calls.find(([u, i]) => u === '/api/ajustes' && i?.method === 'PUT');
    expect(JSON.parse(String(put![1].body))).toEqual({ compartidos: { capital: 30000 } });
    expect(await screen.findByText(/El motor reevaluará/)).toBeInTheDocument();
  });

  it('el stop se guarda en el marco elegido', async () => {
    const user = userEvent.setup();
    renderBarra();
    await screen.findByLabelText('Capital de Cuenta ($)');
    await user.click(screen.getByText('1h'));
    const mult = screen.getByLabelText('Multiplicador ATR (SL)');
    await user.clear(mult);
    await user.type(mult, '2.5');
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
});
