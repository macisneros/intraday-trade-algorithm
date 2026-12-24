import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MantineProvider } from '@mantine/core';
import { afterEach, describe, expect, it, vi } from 'vitest';
import type { VelaFantasmaResponse } from '../api/tipos';
import { BarridoFantasma, type SeguirVivo } from './BarridoFantasma';

const PUNTOS = [
  { precio: 99, veredicto: 'VENTA', confluencia: -8.5, falta_confirmar: false },
  { precio: 100, veredicto: 'ESPERAR / NEUTRAL', confluencia: 1, falta_confirmar: false },
  { precio: 101, veredicto: 'COMPRA', confluencia: 7.5, falta_confirmar: false },
  { precio: 102, veredicto: 'COMPRA', confluencia: 9, falta_confirmar: false },
];

const TRAMOS = [
  { veredicto: 'VENTA', desde: 99, hasta: 99.4, prob: 0.12, conf_min: -8.5, conf_max: -8.5 },
  { veredicto: 'ESPERAR / NEUTRAL', desde: 99.41, hasta: 100.7, prob: 0.55, conf_min: 1, conf_max: 1 },
  { veredicto: 'COMPRA', desde: 100.71, hasta: 102, prob: 0.27, conf_min: 7.5, conf_max: 9 },
];

describe('BarridoFantasma', () => {
  afterEach(() => vi.unstubAllGlobals());

  it('se abre con el rango automático, barre el que escribas, muestra dónde cambia el veredicto y lleva la vela al precio elegido', async () => {
    const fetchMock = vi.fn(
      async () =>
        new Response(JSON.stringify({ disponible: true, motivo: '', ticker: 'AAPL', marco: '5m', time: 1300, horario: '14:55–15:00', precio_actual: 100.2, prob_fuera: 0.06, paso: 1, tramos: TRAMOS, puntos: PUNTOS }), {
          status: 200,
          headers: { 'Content-Type': 'application/json' },
        }),
    );
    vi.stubGlobal('fetch', fetchMock);
    const onElegir = vi.fn();
    const onRango = vi.fn();
    const pinta = (vela: number, automatico: { desde: number; hasta: number; paso: number } | null = null) => (
      <MantineProvider>
        <BarridoFantasma ticker="AAPL" marco="5m" sugerido={{ desde: 98, hasta: 102, paso: 0.5 }} automatico={automatico} vela={vela} precio={100} onElegir={onElegir} onRango={onRango} />
      </MantineProvider>
    );
    const user = userEvent.setup();
    const { rerender, unmount } = render(pinta(1300));
    const urls = () => fetchMock.mock.calls.map((c) => String((c as unknown[])[0]));
    // Al abrirse, y en cada «Barrer» sin haber escrito nada, el rango lo pone el servidor.
    await waitFor(() => expect(screen.getByLabelText('Desde (barrido)')).toHaveValue('$99'));
    expect(screen.getByText('4 precios · unos 1 s')).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: 'Barrer' }));
    await waitFor(() => expect(urls()).toEqual(['/api/grafico/AAPL/5m/barrido', '/api/grafico/AAPL/5m/barrido']));
    await waitFor(() => expect(screen.getByRole('button', { name: 'Barrer' })).toBeEnabled());
    expect(screen.queryByRole('button', { name: '↻ Automático' })).not.toBeInTheDocument();

    const desde = screen.getByLabelText('Desde (barrido)');
    await user.clear(desde);
    await user.type(desde, '98');
    const paso = screen.getByLabelText('Paso (barrido)');
    await user.clear(paso);
    await user.type(paso, '0.01');
    expect(screen.getByText(/el máximo es 300/)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Barrer' })).toBeDisabled();
    await user.clear(paso);
    await user.type(paso, '1');
    expect(onRango).toHaveBeenLastCalledWith({ desde: 98, hasta: 102 });
    await user.click(screen.getByRole('button', { name: 'Barrer' }));

    const tramos = within(await screen.findByLabelText('Tramos del barrido'));
    await waitFor(() => expect(urls()[2]).toBe('/api/grafico/AAPL/5m/barrido?desde=98&hasta=102&paso=1'));
    expect(tramos.getByText('🎲 12% · VENTA · $99.00 a $99.40 · conf. -8.5')).toBeInTheDocument();
    expect(tramos.getByText('🎲 27% · COMPRA · $100.71 a $102.00 · conf. 7.5 a 9.0')).toBeInTheDocument();
    expect(tramos.getByText('🎲 6% · fuera del rango')).toBeInTheDocument();
    expect(screen.getByText(/cierre ahí desde \$100.20/)).toBeInTheDocument();
    await user.click(screen.getByLabelText('Poner la vela fantasma en $101.00'));
    expect(onElegir).toHaveBeenCalledWith(101);

    // Con un rango propio (aunque no sea válido) se puede volver al automático, y «Barrer» lo sigue usando.
    await user.clear(paso);
    await user.click(screen.getByRole('button', { name: '↻ Automático' }));
    await waitFor(() => expect(screen.queryByRole('button', { name: '↻ Automático' })).not.toBeInTheDocument());
    expect(desde).toHaveValue('$99');
    expect(paso).toHaveValue('$1');
    await user.click(screen.getByRole('button', { name: 'Barrer' }));
    await waitFor(() => expect(urls().slice(3)).toEqual(['/api/grafico/AAPL/5m/barrido', '/api/grafico/AAPL/5m/barrido']));

    // Sin tocarlos, los campos siguen al precio sin barrer; con el cursor dentro o un número tuyo, no cambian.
    await waitFor(() => expect(screen.getByRole('button', { name: 'Barrer' })).toBeEnabled());
    rerender(pinta(1300, { desde: 99.5, hasta: 102.5, paso: 0.25 }));
    await waitFor(() => expect(desde).toHaveValue('$99.5'));
    expect(paso).toHaveValue('$0.25');
    expect(onRango).toHaveBeenLastCalledWith({ desde: 99.5, hasta: 102.5 });
    await user.click(desde);
    rerender(pinta(1300, { desde: 100, hasta: 103, paso: 0.25 }));
    expect(desde).toHaveValue('$99.5');
    await user.click(document.body);
    await waitFor(() => expect(desde).toHaveValue('$100'));
    await user.clear(desde);
    await user.type(desde, '97');
    await user.click(document.body);
    rerender(pinta(1300, { desde: 101, hasta: 104, paso: 0.25 }));
    expect(desde).toHaveValue('$97');
    expect(screen.getByRole('button', { name: '↻ Automático' })).toBeInTheDocument();
    expect(urls()).toHaveLength(5);

    rerender(pinta(1600));
    await waitFor(() => expect(screen.getByText(/ya cerró: vuelve a barrer/)).toBeInTheDocument());
    unmount();
    expect(onRango).toHaveBeenLastCalledWith(null);
  });

  it('siguiendo el precio en vivo barre solo en cada lectura, se pausa con un rango propio y se puede quitar', async () => {
    let n = 0;
    const fetchMock = vi.fn(async () => {
      n += 1;
      // Cada barrido trae el rango del precio de ese momento.
      return new Response(
        JSON.stringify({ disponible: true, motivo: '', ticker: 'AAPL', marco: '5m', time: 1300, horario: '14:55–15:00', precio_actual: 100.2, prob_fuera: 0.06, paso: 1, tramos: TRAMOS, puntos: PUNTOS.map((p) => ({ ...p, precio: p.precio + n })) }),
        { status: 200, headers: { 'Content-Type': 'application/json' } },
      );
    });
    vi.stubGlobal('fetch', fetchMock);
    const onCambiar = vi.fn();
    const lectura = () => ({ time: 1300 }) as VelaFantasmaResponse;
    const pinta = (seguir: Partial<SeguirVivo>, automatico: { desde: number; hasta: number; paso: number } | null = null, vela = 1300) => (
      <MantineProvider>
        <BarridoFantasma ticker="AAPL" marco="5m" sugerido={{ desde: 98, hasta: 102, paso: 0.5 }} automatico={automatico} vela={vela} precio={100} onElegir={vi.fn()} onRango={vi.fn()}
          seguir={{ puesto: true, posible: true, vivo: null, onCambiar, ...seguir }} />
      </MantineProvider>
    );
    const user = userEvent.setup();
    let v = lectura();
    const { rerender } = render(pinta({ vivo: v }));
    const desde = screen.getByLabelText('Desde (barrido)');
    // Al abrirse, uno solo aunque ya haya precio en vivo.
    await waitFor(() => expect(desde).toHaveValue('$100'));
    expect(fetchMock).toHaveBeenCalledTimes(1);

    // Cada lectura nueva, con su rango; pintar de nuevo la misma no barre.
    v = lectura();
    rerender(pinta({ vivo: v }));
    await waitFor(() => expect(desde).toHaveValue('$101'));
    rerender(pinta({ vivo: v }, { desde: 50, hasta: 60, paso: 1 }));
    expect(desde).toHaveValue('$101');
    expect(fetchMock).toHaveBeenCalledTimes(2);

    // Con un rango escrito por ti no se toca hasta volver al automático.
    await user.clear(desde);
    await user.type(desde, '97');
    await user.click(document.body);
    rerender(pinta({ vivo: lectura() }));
    expect(screen.getByText(/en pausa: el rango es tuyo/)).toBeInTheDocument();
    expect(fetchMock).toHaveBeenCalledTimes(2);
    expect(desde).toHaveValue('$97');
    await user.click(screen.getByRole('button', { name: '↻ Automático' }));
    await waitFor(() => expect(desde).toHaveValue('$102'));
    rerender(pinta({ vivo: lectura() }));
    await waitFor(() => expect(desde).toHaveValue('$103'));

    // Quitado, o sin «Precio en vivo», solo barre al pulsar.
    await user.click(screen.getByLabelText('Seguir el precio en vivo'));
    expect(onCambiar).toHaveBeenLastCalledWith(false);
    rerender(pinta({ puesto: false, vivo: lectura() }));
    rerender(pinta({ puesto: false, vivo: lectura() }));
    rerender(pinta({ posible: false }));
    expect(screen.getByLabelText('Seguir el precio en vivo')).toBeDisabled();
    expect(fetchMock).toHaveBeenCalledTimes(4);
  });

  describe('siguiendo el precio en vivo, cuando algo va mal', () => {
    let base = 100;
    let modo: 'bien' | 'falla' | 'colgado' = 'bien';
    let n = 0;
    const lectura = () => ({ time: 1300 }) as VelaFantasmaResponse;
    const onElegir = vi.fn();
    const pinta = (seguir: Partial<SeguirVivo> = {}, ajustes = 0) => (
      <MantineProvider>
        <BarridoFantasma ticker="AAPL" marco="5m" sugerido={{ desde: 98, hasta: 102, paso: 1 }} automatico={null} vela={1300} precio={100} onElegir={onElegir} onRango={vi.fn()}
          ajustes={ajustes} seguir={{ puesto: true, posible: true, vivo: null, onCambiar: vi.fn(), ...seguir }} />
      </MantineProvider>
    );
    const abrir = async () => {
      base = 100;
      modo = 'bien';
      n = 0;
      vi.stubGlobal('fetch', vi.fn(async (_u: string, o?: RequestInit) => {
        n += 1;
        if (modo === 'colgado') return new Promise<Response>((_, no) => o?.signal?.addEventListener('abort', () => no(new DOMException('', 'AbortError'))));
        if (modo === 'falla') return new Response('{"detail":"fallo"}', { status: 500 });
        return new Response(
          JSON.stringify({ disponible: true, motivo: '', ticker: 'AAPL', marco: '5m', time: 1300, horario: '14:55–15:00', precio_actual: base, prob_fuera: 0, paso: 1, tramos: [], puntos: [-1, 0, 1].map((k) => ({ ...PUNTOS[0], precio: base + k })) }),
          { status: 200, headers: { 'Content-Type': 'application/json' } },
        );
      }));
      const r = render(pinta());
      await screen.findByText(/calculado a las/);
      return r;
    };
    const desde = () => screen.getByLabelText('Desde (barrido)');
    afterEach(() => vi.restoreAllMocks());

    it('si falla, avisa de que es viejo y se repone solo', async () => {
      const { rerender } = await abrir();
      modo = 'falla';
      rerender(pinta({ vivo: lectura() }));
      expect(await screen.findByText(/No se pudo actualizar: es de las .* Se reintenta solo/)).toBeInTheDocument();
      modo = 'bien';
      rerender(pinta({ vivo: lectura() }));
      expect(await screen.findByText(/calculado a las/)).toBeInTheDocument();
    });

    it('si se queda colgado, avisa y acaba lanzando otro', async () => {
      const { rerender } = await abrir();
      const inicio = Date.now();
      modo = 'colgado';
      rerender(pinta({ vivo: lectura() }));
      const reloj = vi.spyOn(Date, 'now');
      reloj.mockReturnValue(inicio + 20_000);
      rerender(pinta({ vivo: lectura() }));
      expect(screen.getByText(/calculado a las/)).toBeInTheDocument();
      reloj.mockReturnValue(inicio + 40_000);
      rerender(pinta({ vivo: lectura() }));
      expect(await screen.findByText(/No se pudo actualizar/)).toBeInTheDocument();
      expect(n).toBe(2);
      modo = 'bien';
      base = 105;
      reloj.mockReturnValue(inicio + 70_000);
      rerender(pinta({ vivo: lectura() }));
      await waitFor(() => expect(desde()).toHaveValue('$104'));
      expect(screen.getByText(/calculado a las/)).toBeInTheDocument();
    });

    it('al cambiar los ajustes barre de nuevo, o avisa si no sigue el precio', async () => {
      const { rerender } = await abrir();
      modo = 'colgado';
      const vivo = lectura();
      rerender(pinta({ vivo }));
      modo = 'bien';
      base = 105;
      // El que estaba en marcha llevaba los ajustes viejos: se cambia por otro.
      rerender(pinta({ vivo }, 1));
      await waitFor(() => expect(desde()).toHaveValue('$104'));
      expect(n).toBe(3);
      rerender(pinta({ vivo, puesto: false }, 2));
      expect(screen.getByText('Cambiaron los ajustes o los datos: vuelve a barrer.')).toBeInTheDocument();
      expect(n).toBe(3);
    });

    it('el globo de una barra sigue abierto y al día, y el clic elige el precio que se pulsó', async () => {
      const user = userEvent.setup();
      const { rerender } = await abrir();
      const barra = screen.getByLabelText('Poner la vela fantasma en $101.00');
      await user.hover(barra);
      expect(await screen.findByRole('tooltip')).toHaveTextContent('$101.00');
      fireEvent.pointerDown(barra);
      base = 105;
      rerender(pinta({ vivo: lectura() }));
      await waitFor(() => expect(screen.getByRole('tooltip')).toHaveTextContent('$106.00'));
      fireEvent.click(barra);
      expect(onElegir).toHaveBeenLastCalledWith(101);
      fireEvent.click(barra);
      expect(onElegir).toHaveBeenLastCalledWith(106);
    });

    it('con el cursor en un campo dice que está en pausa', async () => {
      const user = userEvent.setup();
      const { rerender } = await abrir();
      await user.click(desde());
      rerender(pinta({ vivo: lectura() }));
      expect(screen.getByText(/en pausa mientras estás en el campo/)).toBeInTheDocument();
      expect(n).toBe(1);
      await user.click(document.body);
      expect(screen.queryByText(/en pausa/)).not.toBeInTheDocument();
      rerender(pinta({ vivo: lectura() }));
      await waitFor(() => expect(n).toBe(2));
    });
  });
});
