import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MantineProvider } from '@mantine/core';
import { beforeEach, describe, expect, it } from 'vitest';
import type { FilaRadar } from '../api/tipos';
import { GraficoReparto } from './GraficoReparto';
import { COLOR_SECTOR, GRIS, mosaico, partesDe, trozosDe } from './reparto';

const FILAS = [
  { Ticker: 'NVDA', Sector: 'Tecnología', 'Peso óptimo': 40, 'Monto $': 400 },
  { Ticker: 'XOM', Sector: 'Energía', 'Peso óptimo': 35, 'Monto $': 350 },
  { Ticker: 'AMD', Sector: 'Tecnología', 'Peso óptimo': 25, 'Monto $': 250 },
  { Ticker: 'KO', Sector: 'Consumo básico', 'Peso óptimo': 0, 'Monto $': 0 },
];

describe('reparto', () => {
  it('suma por sector y no cambia el color de un activo al cambiar los pesos', () => {
    expect(partesDe(FILAS, 'sector').map((p) => [p.nombre, p.peso, p.monto])).toEqual([
      ['Tecnología', 65, 650], ['Energía', 35, 350], ['Consumo básico', 0, 0],
    ]);
    const color = (filas: typeof FILAS) => Object.fromEntries(partesDe(filas, 'activo').map((p) => [p.nombre, p.color]));
    const otros = FILAS.map((f) => ({ ...f, 'Peso óptimo': { NVDA: 10, XOM: 20, AMD: 70, KO: 0 }[f.Ticker]! }));
    expect(color(otros)).toEqual(color(FILAS));
    // Sin dinero no se inventa.
    expect(partesDe([{ Ticker: 'A', 'Peso óptimo': 100 }], 'activo')[0]).toMatchObject({ monto: null });
  });

  it('la dona lleva siempre un trozo por activo; por sector, los suyos juntos y de su color', () => {
    const sectores = ['Tecnología', 'Energía', 'Otro'];
    const muchos = Array.from({ length: 20 }, (_, i) => ({ Ticker: `T${i}`, Sector: sectores[i % 3], 'Peso óptimo': (i + 1) / 2.1 }));
    for (const por of ['activo', 'sector'] as const) {
      const trozos = trozosDe(muchos, por);
      expect(new Set(trozos.map((p) => p.nombre)).size).toBe(20);
      expect(trozos.reduce((s, p) => s + p.peso, 0)).toBeCloseTo(100, 6);
      // Con más activos que colores, cada uno lleva el de su sector.
      for (const p of trozos) expect(p.color).toBe(COLOR_SECTOR[sectores[Number(p.nombre.slice(1)) % 3]] ?? GRIS);
    }
    const seguidos = trozosDe(muchos, 'sector').map((p) => p.grupo).filter((g, i, l) => g !== l[i - 1]);
    expect(seguidos).toHaveLength(3);
    expect(trozosDe(FILAS, 'sector').map((p) => [p.nombre, p.grupo])).toEqual([['NVDA', 'Tecnología'], ['AMD', 'Tecnología'], ['XOM', 'Energía']]);
  });

  it('el mosaico llena el hueco sin solaparse y con áreas proporcionales', () => {
    for (const valores of [[100], [50, 50], [40, 35, 25], [60, 20, 10, 5, 3, 1, 1], Array.from({ length: 30 }, (_, i) => 40 - i)]) {
      const cajas = mosaico(valores, 1000, 300);
      const total = valores.reduce((s, v) => s + v, 0);
      expect(cajas).toHaveLength(valores.length);
      cajas.forEach((c, i) => {
        expect((c.w * c.h) / 300_000).toBeCloseTo(valores[i] / total, 6);
        expect(Math.min(c.x, c.y)).toBeGreaterThanOrEqual(-1e-6);
        expect(c.x + c.w).toBeLessThanOrEqual(1000 + 1e-6);
        expect(c.y + c.h).toBeLessThanOrEqual(300 + 1e-6);
        for (const d of cajas.slice(i + 1)) {
          const solapan = c.x + c.w > d.x + 1e-6 && d.x + d.w > c.x + 1e-6 && c.y + c.h > d.y + 1e-6 && d.y + d.h > c.y + 1e-6;
          expect(solapan).toBe(false);
        }
      });
    }
    expect(mosaico([], 1000, 300)).toEqual([]);
  });
});

describe('GraficoReparto', () => {
  beforeEach(() => window.localStorage.clear());

  it('alterna entre dona, barras y mosaico, por activo o por sector, y lo recuerda', async () => {
    const user = userEvent.setup();
    const pintar = () =>
      render(
        <MantineProvider forceColorScheme="dark">
          <GraficoReparto filas={FILAS} />
        </MantineProvider>,
      );
    const { unmount } = pintar();
    expect(screen.getByRole('img', { name: /dona: NVDA: 40.0 % · \$400.00;/ })).toBeInTheDocument();
    expect(screen.getByText('3 activos')).toBeInTheDocument();
    expect(screen.getByText('Fuera del reparto (0 %): KO.')).toBeInTheDocument();
    await user.click(screen.getByText('📊 Barras'));
    expect(screen.getByRole('img', { name: /barras: NVDA: 40.0 %/ })).not.toHaveAccessibleName(/KO/);
    await user.click(screen.getByText('🧱 Mosaico'));
    await user.click(screen.getByText('Por sector'));
    expect(screen.getByRole('img', { name: /mosaico: Tecnología: 65.0 %/ })).toBeInTheDocument();
    unmount();
    pintar();
    expect(screen.getByRole('img', { name: /mosaico: Tecnología/ })).toBeInTheDocument();
    // Sin los meses (un guardado sin datos de ahora) no se ofrece la campana.
    expect(screen.queryByText('🔔 Campana')).toBeNull();
  });

  it('cada portafolio guardado recuerda su gráfico, sin cambiar los demás ni el de construir', async () => {
    const user = userEvent.setup();
    window.localStorage.setItem('warren.reparto.grafico', JSON.stringify('mosaico'));
    const ver = (id?: string) =>
      render(
        <MantineProvider forceColorScheme="dark">
          <GraficoReparto filas={FILAS} id={id} />
        </MantineProvider>,
      ).unmount;
    const grafico = (cual: RegExp) => expect(screen.getByRole('img', { name: cual })).toBeInTheDocument();
    // La primera vez, como estaba al construir.
    let cerrar = ver('a');
    grafico(/mosaico/);
    cerrar();
    cerrar = ver('b');
    await user.click(screen.getByText('📊 Barras'));
    cerrar();
    cerrar = ver();
    grafico(/mosaico/);
    await user.click(screen.getByText('🍩 Dona'));
    cerrar();
    cerrar = ver('a');
    grafico(/mosaico/);
    cerrar();
    cerrar = ver('b');
    grafico(/barras/);
    cerrar();
    // Uno visto en dona sin haber elegido nunca gráfico tampoco sigue al que se elija después.
    window.localStorage.clear();
    ver('c')();
    window.localStorage.setItem('warren.reparto.grafico', JSON.stringify('barras'));
    ver('c');
    grafico(/dona/);
  });

  it('por sector salen todos, cada uno con su color, sin «Otros»', () => {
    window.localStorage.setItem('warren.reparto.por', JSON.stringify('sector'));
    const sectores = [...Object.keys(COLOR_SECTOR), 'Sin sector'];
    const filas = sectores.map((s, i) => ({ Ticker: `T${i}`, Sector: s, 'Peso óptimo': 100 / sectores.length }));
    expect(new Set(partesDe(filas, 'sector').map((p) => p.color)).size).toBe(sectores.length);
    render(
      <MantineProvider forceColorScheme="dark">
        <GraficoReparto filas={filas} />
      </MantineProvider>,
    );
    expect(screen.getByText(`${sectores.length} sectores`)).toBeInTheDocument();
    for (const s of sectores) expect(screen.getByTitle(s)).toBeInTheDocument();
    expect(screen.queryByText(/Otros/)).toBeNull();
  });

  it('en la dona por sector se ve cada activo, y al pasar por uno dice cuánto pesa y de qué sector es', async () => {
    const user = userEvent.setup();
    window.localStorage.setItem('warren.reparto.por', JSON.stringify('sector'));
    render(
      <MantineProvider forceColorScheme="dark">
        <GraficoReparto filas={[...FILAS.slice(0, 3), { Ticker: 'MINI', Sector: 'Salud', 'Peso óptimo': 1, 'Monto $': 10 }]} />
      </MantineProvider>,
    );
    const dona = screen.getByRole('img', { name: /dona: Tecnología: 65.0 %/ });
    for (const t of ['NVDA', 'AMD', 'XOM']) expect(dona).toHaveTextContent(t);
    // En un trozo tan pequeño no cabe el nombre: sale al pasar por él.
    expect(dona).not.toHaveTextContent('MINI');
    await user.hover(dona.querySelectorAll('circle')[3]);
    expect(dona).toHaveTextContent(/MINI1.0 %Salud/);
    await user.hover(screen.getByTitle('Tecnología'));
    expect(dona).toHaveTextContent(/Tecnología65.0 %$/);
  });

  it('la campana enseña los meses de la cartera entera, en dinero si lo hay', async () => {
    const user = userEvent.setup();
    const meses = {
      bajo: -6.3, medio: 1.7, alto: 10.2, peor: -13, mejor: 15.7, desde: '2024-12-23', hasta: '2026-12-22',
      tramos: [{ desde: -20, hasta: -10, pct: 5 }, { desde: -10, hasta: 0, pct: 30 }, { desde: 0, hasta: 10, pct: 60 }, { desde: 10, hasta: 20, pct: 5 }],
    };
    const pintar = (filas: FilaRadar[], m?: typeof meses | null) => (
      <MantineProvider forceColorScheme="dark">
        <GraficoReparto filas={filas} meses={m} />
      </MantineProvider>
    );
    const { rerender } = render(pintar(FILAS, meses));
    await user.click(screen.getByText('🔔 Campana'));
    for (const texto of [
      'De -6.3 % a +10.2 %', 'De -$63 a +$102', '9 de cada 10. Lo típico: +1.7 % (+$17).', '1 de cada 20. El peor: -13.0 % (-$130).', '1 de cada 20. El mejor: +15.7 % (+$157).',
      '← Perdió: 35 de cada 100', 'Ganó: 65 de cada 100 →', '60 %',
    ]) expect(screen.getByText(texto)).toBeInTheDocument();
    expect(screen.queryByText('Por sector')).toBeNull();
    expect(screen.queryByText(/Fuera del reparto/)).toBeNull();
    rerender(pintar(FILAS.map((f) => ({ Ticker: f.Ticker, 'Peso óptimo': f['Peso óptimo'] })), meses));
    expect(screen.getByText('1 de cada 20. El peor: -13.0 %.')).toBeInTheDocument();
    expect(screen.queryByText(/\$/)).toBeNull();
    rerender(pintar(FILAS, null));
    expect(screen.getByText(/Falta medio año de cierres/)).toBeInTheDocument();
    // Sin ellos sale la dona, sin olvidar que aquí se eligió la campana.
    rerender(pintar(FILAS));
    expect(screen.getByRole('img', { name: /dona/ })).toBeInTheDocument();
    rerender(pintar(FILAS, meses));
    expect(screen.getByRole('img', { name: /Campana de la cartera/ })).toBeInTheDocument();
  });
});
