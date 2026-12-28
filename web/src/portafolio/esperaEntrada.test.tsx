import { describe, expect, it, vi, afterEach } from 'vitest';
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { MantineProvider } from '@mantine/core';
import { conEspera, explicarEstrategia, textoEstrategia, ultimoCambio } from './esperaEntrada';
import { CosteEsperar, EntradaActivo, EstrategiaEntrada } from './EstrategiaEntrada';
import { ACCIONES_QUE_HACER, type Seguimiento } from './seguimiento';

const compra = (ticker: string) => ({ ticker, venta: false, precio: 100, sl: null, tp: null, suma: true, tenia: 10, acciones: 5, parte: { n: 2, de: 3 } });
const seguimiento = (): Seguimiento => ({
  filas: [
    { Ticker: 'NVDA', Dirección: 'Compra', 'Qué hacer': 'Comprar 5 · $500.00' },
    { Ticker: 'XOM', Dirección: 'Compra', 'Qué hacer': 'Comprar 3 · $300.00' },
  ],
  compras: [compra('NVDA'), compra('XOM')],
  completo: false,
  deMas: 0,
  libre: 800,
  vender: [],
  pasados: [],
  salidos: [],
  faltan: {},
  noCabe: 0,
});

describe('⏳ espera de la siguiente parte', () => {
  it('la compra que espera dice cuándo toca y no se puede apuntar', () => {
    const s = conEspera(seguimiento(), { NVDA: { espera: true, forzada: false, dias: 2, texto: '⏳ Siguiente parte si baja a $97.00' } })!;
    expect(s.filas[0]['Qué hacer']).toBe('⏳ Siguiente parte si baja a $97.00');
    expect(s.filas[0][ACCIONES_QUE_HACER]).toBe('Cuando toque: Comprar 5 · $500.00');
    expect(s.compras.map((c) => c.ticker)).toEqual(['XOM']);
    expect(s.completo).toBe(false);
  });

  it('si todas esperan no hay nada que apuntar; la que esperó demasiado se propone igual', () => {
    const e = { espera: true, forzada: false, dias: 1, texto: '⏳ Espera: la señal está en VENTA' };
    expect(conEspera(seguimiento(), { NVDA: e, XOM: e })!.completo).toBe(true);
    const s = conEspera(seguimiento(), { NVDA: { espera: false, forzada: true, dias: 30, texto: '⌛ Llevas 30 días esperando: toca igual' } })!;
    expect(s.compras).toHaveLength(2);
    expect(s.filas[0]['Qué hacer']).toBe('Comprar 5 · $500.00 · ⌛ Llevas 30 días esperando: toca igual');
  });

  it('textos de la estrategia y de su último cambio', () => {
    expect(textoEstrategia(null)).toBe('Cuando quieras');
    expect(textoEstrategia({ modo: 'baja', dias: 7, pct: 3, referencia: 'maximo', max_espera: 30, primera: true })).toBe('Si baja 3 % desde el máximo · como mucho 30 días · también la primera');
    const cambios = [
      { ts: '2026-12-10T10:00:00-05:00', modo: 'baja' as const },
      { ts: '2026-12-12T10:00:00-05:00', modo: 'libre' as const },
    ];
    expect(ultimoCambio({ modo: 'libre', dias: 7, pct: 3, referencia: 'compra', max_espera: 0, primera: false, cambios })).toBe('Cambiaste de «si baja un %» a «cuando quieras» el 12/12/2026 (2 cambios en total).');
  });
});

describe('⏳ pop-up de la estrategia', () => {
  afterEach(() => vi.unstubAllGlobals());

  it('guarda la estrategia elegida', async () => {
    const fetchMock = vi.fn(async () => new Response(JSON.stringify({ ok: true }), { status: 200, headers: { 'Content-Type': 'application/json' } }));
    vi.stubGlobal('fetch', fetchMock);
    const onCambio = vi.fn(async () => {});
    render(
      <MantineProvider>
        <EstrategiaEntrada id="p1" estrategia={{ modo: 'dias', dias: 5, pct: 3, referencia: 'compra', max_espera: 0, primera: false }} onCambio={onCambio} />
      </MantineProvider>,
    );
    expect(screen.getByText('Cada 5 días')).toBeTruthy();
    fireEvent.click(screen.getByLabelText('Cambiar cuándo toca la siguiente parte'));
    fireEvent.change(await screen.findByLabelText('Cada cuántos días'), { target: { value: '10' } });
    fireEvent.click(screen.getByRole('button', { name: 'Guardar' }));
    await waitFor(() => expect(onCambio).toHaveBeenCalled());
    const [url, init] = fetchMock.mock.calls[0] as unknown as [string, RequestInit];
    expect(url).toBe('/api/portafolio/capturas/p1/entrada');
    expect(JSON.parse(String(init.body))).toMatchObject({ modo: 'dias', dias: 10 });
  });

  it('cada activo puede llevar la suya o volver a la general', async () => {
    const fetchMock = vi.fn(async () => new Response(JSON.stringify({ ok: true }), { status: 200, headers: { 'Content-Type': 'application/json' } }));
    vi.stubGlobal('fetch', fetchMock);
    const onCambio = vi.fn(async () => {});
    const general = { modo: 'dias' as const, dias: 5, pct: 3, referencia: 'compra' as const, max_espera: 0, primera: false };
    const { rerender } = render(
      <MantineProvider>
        <EntradaActivo id="p1" ticker="NVDA" estrategia={general} onCambio={onCambio} />
      </MantineProvider>,
    );
    // Sin la suya, sigue la general.
    fireEvent.click(screen.getByRole('button', { name: 'Cuándo toca la siguiente parte de NVDA' }));
    expect(await screen.findByText(/Este activo sigue la estrategia general/)).toBeTruthy();
    fireEvent.click(screen.getByRole('textbox', { name: 'Estrategia' }));
    fireEvent.click(await screen.findByRole('option', { name: 'Si baja un %' }));
    fireEvent.click(screen.getByRole('button', { name: 'Guardar' }));
    await waitFor(() => expect(onCambio).toHaveBeenCalled());
    const cuerpo = (n: number) => JSON.parse(String((fetchMock.mock.calls[n] as unknown as [string, RequestInit])[1].body));
    expect(cuerpo(0)).toMatchObject({ modo: 'baja', pct: 3, ticker: 'NVDA' });
    // Con la suya, se ve en su botón; «Como la general» se la quita.
    rerender(
      <MantineProvider>
        <EntradaActivo id="p1" ticker="NVDA" estrategia={{ ...general, activos: { NVDA: { ...general, modo: 'baja' } } }} onCambio={onCambio} />
      </MantineProvider>,
    );
    expect(screen.getByText(/Si baja 3 % desde tu última compra/)).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Cuándo toca la siguiente parte de NVDA' }));
    fireEvent.click(await screen.findByRole('textbox', { name: 'Estrategia' }));
    fireEvent.click(await screen.findByRole('option', { name: /Como la general/ }));
    fireEvent.click(screen.getByRole('button', { name: 'Guardar' }));
    await waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(2));
    expect(cuerpo(1)).toMatchObject({ ticker: 'NVDA', general: true });
    cleanup();
    // Salen todas, también la que ya es la general.
    render(
      <MantineProvider>
        <EntradaActivo id="p1" ticker="NVDA" estrategia={{ ...general, modo: 'libre' }} onCambio={onCambio} />
      </MantineProvider>,
    );
    fireEvent.click(screen.getByRole('button', { name: 'Cuándo toca la siguiente parte de NVDA' }));
    fireEvent.click(await screen.findByRole('textbox', { name: 'Estrategia' }));
    const opciones = (await screen.findAllByRole('option')).map((o) => o.textContent);
    expect(opciones.slice(0, 2)).toEqual(['Como la general (cuando quieras)', 'Cuando quieras']);
    // En un activo también se puede esperar a un precio.
    expect(opciones).toContain('Si llega a un precio');
    expect(opciones).toHaveLength(13);
  });

  it('se combinan condiciones, y la general no ofrece esperar a un precio', async () => {
    const fetchMock = vi.fn(async () => new Response(JSON.stringify({ ok: true }), { status: 200, headers: { 'Content-Type': 'application/json' } }));
    vi.stubGlobal('fetch', fetchMock);
    const onCambio = vi.fn(async () => {});
    render(
      <MantineProvider>
        <EstrategiaEntrada id="p1" estrategia={{ modo: 'baja', dias: 7, pct: 5, referencia: 'compra', max_espera: 0, primera: false }} onCambio={onCambio} />
      </MantineProvider>,
    );
    fireEvent.click(screen.getByLabelText('Cambiar cuándo toca la siguiente parte'));
    fireEvent.click(await screen.findByRole('textbox', { name: 'Estrategia' }));
    expect((await screen.findAllByRole('option')).map((o) => o.textContent)).not.toContain('Si llega a un precio');
    fireEvent.click(screen.getByRole('button', { name: /Combinar con otra condición/ }));
    fireEvent.click(screen.getByRole('radio', { name: 'Toca cuando se cumplen todas' }));
    // La explicación dice cómo queda.
    expect(screen.getByText(/se cumplen todas de estas: 1\) el precio baja un 5 %.*2\) pasan 7 días/)).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Guardar' }));
    await waitFor(() => expect(onCambio).toHaveBeenCalled());
    const [, init] = fetchMock.mock.calls[0] as unknown as [string, RequestInit];
    expect(JSON.parse(String(init.body))).toMatchObject({ modo: 'baja', pct: 5, union: 'y', mas: [{ modo: 'dias', dias: 7 }] });
  });

  it('los números se escriben libremente y se llevan a sus límites al salir del campo o al guardar', async () => {
    const fetchMock = vi.fn(async () => new Response(JSON.stringify({ ok: true }), { status: 200, headers: { 'Content-Type': 'application/json' } }));
    vi.stubGlobal('fetch', fetchMock);
    const onCambio = vi.fn(async () => {});
    render(
      <MantineProvider>
        <EstrategiaEntrada id="p1" estrategia={{ modo: 'media', ema: 50, dias: 7, pct: 3, referencia: 'compra', max_espera: 0, primera: false }} onCambio={onCambio} />
      </MantineProvider>,
    );
    fireEvent.click(screen.getByLabelText('Cambiar cuándo toca la siguiente parte'));
    const media = await screen.findByRole('textbox', { name: 'Media de cuántos días' });
    // Al escribir «20» pasa por «2», que está por debajo del mínimo (5): no se corrige hasta salir.
    fireEvent.change(media, { target: { value: '2' } });
    expect(media).toHaveValue('2');
    fireEvent.change(media, { target: { value: '20' } });
    expect(media).toHaveValue('20');
    // Uno fuera de sus límites se guarda en el límite.
    fireEvent.change(screen.getByRole('textbox', { name: /Si no toca en tantos días/ }), { target: { value: '900' } });
    fireEvent.click(screen.getByRole('button', { name: 'Guardar' }));
    await waitFor(() => expect(onCambio).toHaveBeenCalled());
    const [, init] = fetchMock.mock.calls[0] as unknown as [string, RequestInit];
    expect(JSON.parse(String(init.body))).toMatchObject({ modo: 'media', ema: 20, max_espera: 365 });
  });

  it('explica cada estrategia en frases y la resume en el botón', () => {
    const e = { modo: 'atr' as const, atr: 2, dias: 7, pct: 3, referencia: 'maximo' as const, max_espera: 30, primera: false, union: 'o' as const, mas: [{ modo: 'rsi' as const, rsi: 25, dias: 7, pct: 3, referencia: 'compra' as const }] };
    expect(textoEstrategia(e)).toBe('Si baja 2 ATR desde el máximo o con el RSI bajo 25 · como mucho 30 días');
    expect(explicarEstrategia(e)).toContain('cumple cualquiera de estas: 1) el precio baja 2 veces su ATR diario');
    expect(explicarEstrategia(e)).toContain('Si no toca en 30 días, se propone igual');
    expect(explicarEstrategia(null)).toContain('se propone enseguida');
  });

  it('📏 dice lo que ahorró entrar por partes', () => {
    render(
      <MantineProvider>
        <CosteEsperar c={{ ahorro: 100, pct: -5, activos: [{ ticker: 'NVDA', compras: 2, primera: 100, media: 95, ahorro: 100, pct: -5, de_golpe: 2000 }] }} />
      </MantineProvider>,
    );
    expect(screen.getByText(/te ahorraste/).textContent).toContain('$100.00');
  });
});
