import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { MantineProvider } from '@mantine/core';
import { afterEach, describe, expect, it, vi } from 'vitest';
import type { VelaFantasmaResponse } from '../api/tipos';
import { PanelVelaFantasma } from './PanelVelaFantasma';

describe('PanelVelaFantasma', () => {
  afterEach(() => vi.unstubAllGlobals());

  it('si el rango del barrido se mueve y deja fuera tu precio, el slider llega hasta él', async () => {
    let base = 100;
    vi.stubGlobal('fetch', vi.fn(async (u: string) => {
      const cierre = Number(new URL(u, 'http://x').searchParams.get('cierre') ?? base);
      const comun = { disponible: true, motivo: '', ticker: 'AAPL', marco: '5m', time: 1300, horario: '14:55–15:00' };
      const cuerpo = u.includes('/barrido')
        ? { ...comun, precio_actual: base, prob_fuera: 0, paso: 1, tramos: [], puntos: [-1, 0, 1].map((k) => ({ precio: base + k, veredicto: 'VENTA', confluencia: -8, falta_confirmar: false })) }
        : { ...comun, en_vivo: true, open: 100, high: 101, low: 97, close: base, cierre, ultimo_cierre: 100, atr: 1, veredicto: 'VENTA', confluencia: -8, falta_confirmar: false, sl: null, tp: null, veredicto_actual: '', confluencia_actual: null, abajo: null, resumen_fila: {} };
      return new Response(JSON.stringify(cuerpo), { status: 200, headers: { 'Content-Type': 'application/json' } });
    }));
    const pinta = (vivo: VelaFantasmaResponse | null) => (
      <MantineProvider>
        <PanelVelaFantasma ticker="AAPL" marco="5m" version="1" enReplay={false} onVela={vi.fn()} onResultado={vi.fn()} verOficial onCerrar={vi.fn()} barridoAuto={1}
          seguir={{ puesto: true, posible: true, vivo, onCambiar: vi.fn() }} />
      </MantineProvider>
    );
    const { rerender } = render(pinta(null));
    const limites = () => ['aria-valuemin', 'aria-valuenow', 'aria-valuemax'].map((a) => screen.getByRole('slider').getAttribute(a));
    fireEvent.click(await screen.findByLabelText('Poner la vela fantasma en $101.00'));
    await waitFor(() => expect(limites()).toEqual(['99', '101', '101']));
    base = 98;
    rerender(pinta({ time: 1300 } as VelaFantasmaResponse));
    await waitFor(() => expect(limites()).toEqual(['97', '101', '101']));
  });
});
