import { MantineProvider } from '@mantine/core';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, expect, it, vi } from 'vitest';
import type { PortafolioCerrado } from '../api/tipos';
import { PortafoliosCerrados } from './PortafoliosCerrados';

afterEach(() => {
  vi.unstubAllGlobals();
  window.localStorage.clear();
  window.sessionStorage.clear();
});
const F = { id: 'p1', nombre: 'Uno', cerrado: '2026-12-23T10:00:00-05:00', desde: '2026-11-03', hasta: '2026-12-22', dias: 49, capital: 10000, ganancia: 640, operaciones: 7, ganadoras: 5, perdedoras: 2 };
const ui = (elegido: string, onElegir: (id: string) => void, filas: PortafolioCerrado[] = [F]) => (
  <MantineProvider>
    <PortafoliosCerrados filas={filas} elegido={elegido} gestionActiva={false} onElegir={onElegir} />
  </MantineProvider>
);

it('enseña cada portafolio cerrado y al pulsarlo lo elige, sin quitarlo si ya lo estaba', async () => {
  vi.stubGlobal('fetch', vi.fn(async () => new Response(JSON.stringify({ p1: { plan: null, real: { usd: 640, pct: 6.4, spy: 3.1 } } }), { status: 200, headers: { 'Content-Type': 'application/json' } })));
  const onElegir = vi.fn();
  const { rerender } = render(ui('', onElegir));
  expect(await screen.findByText('+$640.00 (+6.4 %)')).toBeInTheDocument();
  for (const t of ['03/11/26 → 22/12/26 (49 días)', '$10,000.00', '+3.1 %', '7 (5G / 2P)']) expect(screen.getByText(t)).toBeInTheDocument();
  const u = userEvent.setup();
  await u.click(screen.getByRole('button', { name: 'Uno' }));
  expect(onElegir.mock.calls).toEqual([['p1']]);
  rerender(ui('p1', onElegir));
  await u.click(screen.getByText('$10,000.00'));
  expect(onElegir).toHaveBeenLastCalledWith('p1');
});

it('si no se puede comparar con el SPY, el resto se ve igual; sin ninguno no sale nada', async () => {
  vi.stubGlobal('fetch', vi.fn(async () => new Response('{}', { status: 500 })));
  const { rerender } = render(ui('', () => {}, [{ ...F, ganancia: -5 }]));
  expect(await screen.findByText('-')).toBeInTheDocument();
  expect(screen.getByText('-$5.00')).toBeInTheDocument();
  rerender(ui('', () => {}, []));
  expect(screen.queryByText('🏁 Portafolios cerrados')).toBeNull();
});

it('sin operaciones en el Diario también se elige (sus tarjetas salen a cero)', async () => {
  vi.stubGlobal('fetch', vi.fn(async () => new Response('{}', { status: 200, headers: { 'Content-Type': 'application/json' } })));
  const onElegir = vi.fn();
  render(ui('', onElegir, [{ ...F, desde: null, dias: null, ganancia: null, operaciones: 0, ganadoras: 0, perdedoras: 0 }]));
  await userEvent.setup().click(screen.getByText('Uno'));
  expect(onElegir).toHaveBeenCalledWith('p1');
  expect(screen.getByText('22/12/26')).toBeInTheDocument();
});

it('se puede reabrir y borrar, pero no renombrar, sin que la fila se elija', async () => {
  const pedidos: string[] = [];
  vi.stubGlobal('fetch', vi.fn(async (url: string, init?: RequestInit) => {
    if (init?.method && init.method !== 'GET') pedidos.push(`${init.method} ${url} ${String(init.body)}`);
    return new Response('{}', { status: 200, headers: { 'Content-Type': 'application/json' } });
  }));
  const onElegir = vi.fn();
  const alCambiar = vi.fn();
  window.addEventListener('warren:posiciones-cambiadas', alCambiar);
  render(ui('', onElegir));
  const u = userEvent.setup();
  expect(screen.queryByRole('button', { name: /Cambiar el nombre/ })).toBeNull();
  await u.click(await screen.findByRole('button', { name: 'Reabrir Uno' }));
  await u.click(await screen.findByRole('button', { name: 'Sí, reabrir' }));
  await u.click(screen.getByRole('button', { name: 'Eliminar Uno' }));
  await u.click(await screen.findByRole('button', { name: 'Sí, eliminar' }));
  await vi.waitFor(() => expect(alCambiar).toHaveBeenCalledTimes(2));
  window.removeEventListener('warren:posiciones-cambiadas', alCambiar);
  expect(pedidos).toEqual([
    'PUT /api/portafolio/capturas/p1/cerrado {"cerrado":false}',
    'POST /api/portafolio/capturas/eliminar {"ids":["p1"]}',
  ]);
  expect(onElegir).not.toHaveBeenCalled();
});

it('se pagina, se ordena por lo que llega después y al filtrar elige uno de los que quedan', async () => {
  const filas = Array.from({ length: 12 }, (_, i) => ({ ...F, id: `p${i}`, nombre: `Porta ${i}`, ganancia: i * 10 - 50 }));
  const real = Object.fromEntries(filas.map((f, i) => [f.id, { plan: null, real: { usd: f.ganancia, pct: (i * 7) % 12, spy: 1 } }]));
  let llegar = () => {};
  const listo = new Promise<void>((r) => (llegar = r));
  vi.stubGlobal('fetch', vi.fn(async () => {
    await listo;
    return new Response(JSON.stringify(real), { status: 200, headers: { 'Content-Type': 'application/json' } });
  }));
  const nombres = () => screen.queryAllByRole('button', { name: /^Porta/ }).map((b) => b.textContent);
  const onElegir = vi.fn();
  const u = userEvent.setup();
  const { unmount } = render(ui('p0', onElegir, filas));
  expect(nombres()).toHaveLength(10);
  await u.click(screen.getByRole('button', { name: '2' }));
  expect(nombres()).toEqual(['Porta 10', 'Porta 11']);
  expect(onElegir).not.toHaveBeenCalled(); // Pasar de página no cambia de portafolio.
  unmount();
  window.localStorage.setItem('warren.tc.portafolios_cerrados', JSON.stringify({ ord: [{ col: 'pct', asc: false }], flt: [{ col: 'ganancia', op: '>', val: 0 }] }));
  render(ui('p0', onElegir, filas));
  expect(nombres()).toEqual([]);
  expect(onElegir).not.toHaveBeenCalled();
  llegar();
  await screen.findByText('6 de 12 portafolios');
  // 7·i mód. 12 de los que ganan (6 a 11): 6, 1, 8, 3, 10, 5.
  expect(nombres()).toEqual(['Porta 10', 'Porta 8', 'Porta 6', 'Porta 11', 'Porta 9', 'Porta 7']);
  expect(onElegir.mock.calls).toEqual([['p10']]);
});

it('en el menú solo está lo que sirve para comparar', async () => {
  vi.stubGlobal('fetch', vi.fn(async () => new Response('{}', { status: 200, headers: { 'Content-Type': 'application/json' } })));
  const u = userEvent.setup();
  render(ui('p1', () => {}));
  await u.click(screen.getByRole('button', { name: 'Filtros y ordenamiento (portafolios_cerrados)' }));
  await u.click(screen.getByRole('textbox', { name: 'Columna de orden (portafolios_cerrados)' }));
  const orden = (await screen.findAllByRole('option')).map((o) => o.textContent);
  expect(orden).toEqual(['Portafolio', 'Terminó', 'Duró (días)', 'Ganancia ($)', 'Ganancia (%)', 'Diferencia con el SPY (%)']);
});

it('al recargar sigue abierto el detalle que estaba abierto', async () => {
  vi.stubGlobal('fetch', vi.fn(async () => new Response('{"capturas":[]}', { status: 200, headers: { 'Content-Type': 'application/json' } })));
  const { unmount } = render(ui('', () => {}));
  await userEvent.setup().click(screen.getByRole('button', { name: 'Ver el detalle de Uno' }));
  unmount();
  render(ui('', () => {}));
  expect(screen.getByRole('button', { name: 'Ocultar el detalle de Uno' })).toBeInTheDocument();
});
