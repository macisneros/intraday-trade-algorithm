import { MantineProvider } from '@mantine/core';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { useState } from 'react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { TickerCacheProvider } from '../cache/TickerCache';
import { MenuTabla } from './MenuTabla';
import { columnasUtiles } from './columnasUtiles';
import { aplicarFiltrosYOrden, detectarTipoColumna, extraerValorNumerico, valoresUnicosColumna, type EstadoMenuTabla } from './motorFiltros';

interface FilaEjemplo {
  Ticker: string;
  Veredicto: string;
  Confluencia: number;
  Precio: string;
}

const FILAS: FilaEjemplo[] = [
  { Ticker: 'AAPL', Veredicto: 'COMPRA', Confluencia: 4.5, Precio: '$210.50' },
  { Ticker: 'NVDA', Veredicto: 'COMPRA', Confluencia: 8.2, Precio: '$140.00' },
  { Ticker: 'TSLA', Veredicto: 'VENTA', Confluencia: -6.1, Precio: '$260.00' },
  { Ticker: 'MSFT', Veredicto: 'ESPERAR', Confluencia: 0.4, Precio: '$415.20' },
];

const COLUMNAS = [
  { id: 'Ticker', etiqueta: 'Ticker' },
  { id: 'Veredicto', etiqueta: 'Veredicto' },
  { id: 'Confluencia', etiqueta: 'Confluencia' },
  { id: 'Precio', etiqueta: 'Precio' },
];

function Harness({ inicial = { ord: [], flt: [] } }: { inicial?: EstadoMenuTabla }) {
  const [estado, setEstado] = useState<EstadoMenuTabla>(inicial);
  const vis = aplicarFiltrosYOrden(FILAS, estado, (f, c) => f[c as keyof FilaEjemplo]);
  return (
    <MantineProvider>
      <TickerCacheProvider>
        <MenuTabla
          tablaKey="prueba"
          columnas={COLUMNAS}
          filas={FILAS}
          obtenerValor={(f, c) => f[c as keyof FilaEjemplo]}
          estado={estado}
          onChange={setEstado}
        />
        <div data-testid="resultado">{vis.map((f) => f.Ticker).join(',')}</div>
      </TickerCacheProvider>
    </MantineProvider>
  );
}

describe('motorFiltros y MenuTabla', () => {
  beforeEach(() => {
    vi.restoreAllMocks();
    vi.spyOn(globalThis, 'fetch').mockImplementation((input) => {
      const url = typeof input === 'string' ? input : input instanceof Request ? input.url : String(input);
      if (url.includes('/api/cache-tickers')) {
        return Promise.resolve(new Response(JSON.stringify({ tickers: ['NVDA', 'TSLA'] }), { status: 200 }));
      }
      if (url.includes('/api/config')) {
        return Promise.resolve(new Response(JSON.stringify({ config: { cache_precargada: false } }), { status: 200 }));
      }
      return Promise.resolve(new Response('{}', { status: 200 }));
    });
  });

  it('la precarga no repite un filtro ya puesto: al recargar no te saca de tu página', async () => {
    vi.spyOn(globalThis, 'fetch').mockImplementation(() =>
      Promise.resolve(new Response(JSON.stringify({ tickers: ['NVDA', 'TSLA'], cache_precargada: true }), { status: 200 })),
    );
    const alAbrir = async (val: string[]) => {
      const onChange = vi.fn();
      const { unmount } = render(
        <MantineProvider>
          <TickerCacheProvider>
            <MenuTabla
              tablaKey="prueba"
              columnas={COLUMNAS}
              filas={FILAS}
              obtenerValor={(f, c) => f[c as keyof FilaEjemplo]}
              estado={{ ord: [], flt: [{ col: 'Ticker', op: 'contiene', val }] }}
              onChange={onChange}
              autofiltroCache
            />
          </TickerCacheProvider>
        </MantineProvider>,
      );
      await new Promise((r) => setTimeout(r, 60));
      unmount();
      return onChange.mock.calls.length;
    };
    expect(await alAbrir(['AAPL'])).toBe(1);
    expect(await alAbrir(['NVDA', 'TSLA'])).toBe(0);
  });

  it('cada menú ofrece solo lo útil, y una regla guardada con algo quitado sigue actuando', async () => {
    const user = userEvent.setup();
    const cols = [...COLUMNAS, { id: 'SL', etiqueta: 'SL' }, { id: 'Regimen', etiqueta: 'Régimen' }];
    const ids = (para: 'filtro' | 'orden', tabla = 'tab1_ejecucion') => columnasUtiles(tabla, cols, para).map((c) => c.id);
    expect(ids('filtro')).toEqual(['Ticker', 'Veredicto', 'Confluencia', 'Regimen']);
    expect(ids('orden')).toEqual(['Ticker', 'Veredicto', 'Confluencia']);
    expect(ids('orden', 'otra')).toHaveLength(cols.length);
    const onChange = vi.fn();
    render(
      <MantineProvider>
        <TickerCacheProvider>
          <MenuTabla tablaKey="tab1_ejecucion" columnas={cols} filas={FILAS} obtenerValor={(f, c) => f[c as keyof FilaEjemplo]} estado={{ ord: [], flt: [{ col: 'Precio', op: '>=', val: 200 }] }} onChange={onChange} />
        </TickerCacheProvider>
      </MantineProvider>,
    );
    expect(screen.getByText('🔎 Precio >= 200')).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: 'Quitar filtro 1' }));
    expect(onChange).toHaveBeenCalledWith({ ord: [], flt: [] });
  });

  it('Prob. Éxito y Espacio van por número, y un sí o no se filtra por lo que se elige', () => {
    const filas = [
      { t: 'A', Prob_1R: '⏳ Muestra baja (1/20)', Espacio: 'Cerca: 0.12R (Máx. semana)', operada: true },
      { t: 'B', Prob_1R: '33% (N=16 · 🟠 baja) · EV -0.34R', Espacio: 'Libre', operada: false },
      { t: 'C', Prob_1R: '60% (N=10 · 🔴 muy baja) · EV +0.20R', Espacio: '1.2R (Mín. semana)', operada: false },
      { t: 'D', Prob_1R: '⏳ Muestra baja (9/20)', Espacio: 'Libre', operada: false },
    ];
    const valor = (f: (typeof filas)[number], c: string) => f[c as keyof typeof f];
    const ver = (estado: Partial<EstadoMenuTabla>) => aplicarFiltrosYOrden(filas, { ord: [], flt: [], ...estado }, valor).map((f) => f.t).join('');
    expect(detectarTipoColumna(filas, valor, 'Prob_1R')).toBe('numerico');
    expect(ver({ flt: [{ col: 'Prob_1R', op: '>=', val: 50 }] })).toBe('C');
    expect(ver({ ord: [{ col: 'Prob_1R', asc: true }] })).toBe('BCAD'); // Sin calcular, al final.
    expect(ver({ ord: [{ col: 'Prob_1R', asc: false }] })).toBe('CBAD');
    expect(ver({ flt: [{ col: 'Espacio', op: '>=', val: 1 }] })).toBe('BCD');
    expect(ver({ flt: [{ col: 'Espacio', op: 'es', val: ['Libre'] }] })).toBe('BD'); // Una guardada de antes.
    expect(ver({ ord: [{ col: 'Espacio', asc: false }] })).toBe('BDCA');
    expect(valoresUnicosColumna(filas, valor, 'operada')).toEqual(['No', 'Sí']);
    expect(ver({ flt: [{ col: 'operada', op: 'es', val: ['Sí'] }] })).toBe('A');
  });

  it('extrae valores numéricos desde strings con formato de moneda o porcentaje', () => {
    expect(extraerValorNumerico('$210.50')).toBeCloseTo(210.5);
    expect(extraerValorNumerico('+3.25%')).toBeCloseTo(3.25);
    expect(extraerValorNumerico('5 (51.4%)')).toBeCloseTo(5);
    expect(extraerValorNumerico('COMPRA')).toBeNull();
  });

  it('aplica múltiples filtros numéricos y categóricos y ordenamiento multinivel', () => {
    const res = aplicarFiltrosYOrden(
      FILAS,
      {
        flt: [
          { col: 'Veredicto', op: 'es', val: ['COMPRA', 'VENTA'] },
          { col: 'Precio', op: '<=', val: 250 },
        ],
        ord: [{ col: 'Confluencia', asc: false }],
      },
      (f, c) => f[c as keyof FilaEjemplo],
    );
    expect(res.map((r) => r.Ticker)).toEqual(['NVDA', 'AAPL']);
  });

  it('permite agregar reglas de orden y filtro desde MenuTabla, alternar dirección y limpiar', async () => {
    const user = userEvent.setup();
    render(<Harness />);

    expect(screen.getByTestId('resultado').textContent).toBe('AAPL,NVDA,TSLA,MSFT');

    // Abre el panel de filtros y ordenamiento
    await user.click(screen.getByRole('button', { name: 'Filtros y ordenamiento (prueba)' }));

    // Agrega orden por Confluencia (selecciona Confluencia y agrega orden)
    const colOrd = screen.getByRole('textbox', { name: 'Columna de orden (prueba)' });
    await user.click(colOrd);
    await user.click(await screen.findByRole('option', { name: 'Confluencia' }));
    await user.click(screen.getByRole('button', { name: 'Agregar orden (prueba)' }));

    await waitFor(() => {
      expect(screen.getByTestId('resultado').textContent).toBe('NVDA,AAPL,MSFT,TSLA');
    });

    // Al hacer clic en el chip de orden alterna a ascendente
    await user.click(screen.getByText('↓ Confluencia'));
    await waitFor(() => {
      expect(screen.getByTestId('resultado').textContent).toBe('TSLA,MSFT,AAPL,NVDA');
    });

    // Botón 📋 en columna Ticker carga caché y aplica filtro
    await user.click(screen.getByRole('button', { name: 'Cargar tickers de caché en filtro (prueba)' }));
    await user.click(screen.getByRole('button', { name: 'Agregar filtro (prueba)' }));

    await waitFor(() => {
      expect(screen.getByTestId('resultado').textContent).toBe('TSLA,NVDA');
    });

    // Limpiar todo restaura todas las filas
    await user.click(screen.getByRole('button', { name: 'Limpiar todo' }));
    await waitFor(() => {
      expect(screen.getByTestId('resultado').textContent).toBe('AAPL,NVDA,TSLA,MSFT');
    });
  });
});
