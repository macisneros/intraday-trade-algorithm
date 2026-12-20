import { useState } from 'react';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MantineProvider } from '@mantine/core';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { BarraGuardarCache, BotonCargarCache, TickerCacheProvider } from './TickerCache';
import { usePrecargarCache } from './useTickerCache';

function json(cuerpo: unknown): Response {
  return new Response(JSON.stringify(cuerpo), {
    status: 200,
    headers: { 'Content-Type': 'application/json' },
  });
}

function CampoConPrecarga({ opciones }: { opciones: string[] }) {
  const [valor, setValor] = useState<string[]>([]);
  usePrecargarCache('campo_demo', {
    opciones,
    onAplicar: setValor,
  });
  return (
    <div>
      <span data-testid="valor-campo">{valor.join(',')}</span>
      <button type="button" onClick={() => setValor(['MANUAL'])}>
        Editar manual
      </button>
      <BotonCargarCache opciones={opciones} onCargar={setValor} />
    </div>
  );
}

describe('TickerCache', () => {
  let fetchMock: ReturnType<typeof vi.fn>;

  beforeEach(() => {
    fetchMock = vi.fn(async (url: string, init?: RequestInit) => {
      if (url === '/api/cache-tickers' && (!init?.method || init.method === 'GET')) {
        return json({ tickers: ['NVDA', 'AAPL', 'ZZZZ'], origen: 'Radar', cache_precargada: true });
      }
      if (url === '/api/cache-tickers' && init?.method === 'PUT') {
        const body = JSON.parse(String(init.body)) as { tickers: string[]; origen: string };
        return json({ guardado: true, tickers: body.tickers, origen: body.origen, total: body.tickers.length });
      }
      return json({ detail: 'no encontrado' });
    });
    vi.stubGlobal('fetch', fetchMock);
  });

  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it('precarga campos compatibles, respeta edición manual y permite guardar Primeros N', async () => {
    const user = userEvent.setup();
    render(
      <MantineProvider defaultColorScheme="dark" forceColorScheme="dark">
        <TickerCacheProvider>
          <CampoConPrecarga opciones={['NVDA', 'AAPL', 'MSFT', 'META']} />
          <BarraGuardarCache tickersVisibles={['MSFT', 'META', 'NVDA']} origen="Cuadro Detallado" />
        </TickerCacheProvider>
      </MantineProvider>,
    );

    // Precarga automática al montar (filtra ZZZZ que no está en opciones)
    await waitFor(() => {
      expect(screen.getByTestId('valor-campo')).toHaveTextContent('NVDA,AAPL');
    });
    expect(screen.getByText(/Memoria caché \(3\)/)).toBeInTheDocument();

    // Edición manual se conserva
    await user.click(screen.getByRole('button', { name: 'Editar manual' }));
    expect(screen.getByTestId('valor-campo')).toHaveTextContent('MANUAL');

    // Cambiar modo a «Primeros N» = 2 y guardar en caché -> re-precarga el campo con MSFT,META
    await user.click(screen.getByRole('textbox', { name: 'Modo caché (Cuadro Detallado)' }));
    await user.click(await screen.findByRole('option', { name: 'Primeros N' }));
    const numInput = screen.getByLabelText('Cantidad N caché (Cuadro Detallado)');
    await user.clear(numInput);
    await user.type(numInput, '2');
    await user.click(screen.getByRole('button', { name: 'Guardar en caché (Cuadro Detallado)' }));

    await waitFor(() => {
      const put = fetchMock.mock.calls.find(([u, i]) => u === '/api/cache-tickers' && i?.method === 'PUT');
      expect(put).toBeTruthy();
      expect(JSON.parse(String(put![1].body))).toEqual({ tickers: ['MSFT', 'META'], origen: 'Cuadro Detallado' });
    });
    await waitFor(() => {
      expect(screen.getByTestId('valor-campo')).toHaveTextContent('MSFT,META');
    });
  });
});
