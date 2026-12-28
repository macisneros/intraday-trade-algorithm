import { cleanup, render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MantineProvider } from '@mantine/core';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import type { ComoVa } from '../api/tipos';
import { CapturasPortafolio } from './CapturasPortafolio';
import DetalleCerrado from './DetalleCerrado';

const json = (d: unknown, status = 200) => new Response(JSON.stringify(d), { status, headers: { 'Content-Type': 'application/json' } });
const captura = (id: string, nombre: string, mas: object = {}) => ({
  id, nombre, nombre_defecto: 'x', fecha: '2026-12-15 10:00', capital: 1000, marco: '1D', direccion: 'Solo compras', max_por_sector: 1, incluir_indices: false,
  columnas: ['Ticker'], filas: [{ Ticker: 'KO', Dirección: 'Compra' }], gestion: null, gestion_activa: false, abiertas: [], vendidas: 0,
  optimizacion: {
    params: { objetivo: 'sharpe', periodo: '1y', tasa_libre: 4, peso_min: 0, peso_max: 100, max_sector: 100, volatilidad_max: 15, rendimiento_min: 10, confianza: 95 },
    resultado: { columnas: ['Ticker', 'Peso óptimo'], filas: [{ Ticker: 'KO', Dirección: 'Compra', 'Peso óptimo': 100 }], comparacion: [{ Reparto: '⚖️ Óptimo', Sharpe: 1 }], prueba: null, avisos: [], sin_margen: null, dias: 252, desde: '2025-12-15', hasta: '2026-12-15' },
  },
  ...mas,
});

const VA: ComoVa = {
  plan: { dias: 3, desde: '2026-12-15', hasta: '2026-12-18', pct: 2, iguales: 1, spy: 1, faltan: [] },
  real: { usd: 50, pct: 5, vendido: 50, abierto: 0, spy: 1, abiertas: 0, cerradas: 1, ventas: [], meses: [{ mes: '2026-12', pct: 2 }, { mes: '2026-11', pct: 3 }], anos: [{ ano: 2026, pct: 5 }] },
};
let capturas: Record<string, unknown>[];
let pedidos: string[];
let campana: object;
beforeEach(() => {
  campana = {};
  pedidos = [];
  vi.stubGlobal('fetch', vi.fn(async (url: string, init?: RequestInit) => {
    pedidos.push(url);
    if (url.endsWith('/cerrado')) {
      const c = capturas.find((x) => url.includes(`/${x.id}/`))!;
      if ((JSON.parse(String(init?.body)) as { cerrado: boolean }).cerrado) c.cerrado = '2026-12-24T18:00:00-05:00';
      else delete c.cerrado;
      return json({ ok: true });
    }
    if (url.endsWith('/campana')) return json(campana);
    if (url.includes('como-va')) {
      return json({ a: VA });
    }
    if (url.startsWith('/api/portafolio/ahora')) return json({ disponible: false, filas: [], descartados: [], posiciones: [] });
    const van = capturas.filter((c) => !url.includes('abiertos=true') || !c.cerrado);
    return json({ total: van.length, cerrados: capturas.filter((c) => c.cerrado).length, desde: 0, capturas: structuredClone(van) });
  }));
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  window.localStorage.clear();
});
const pintar = () => render(<MantineProvider><CapturasPortafolio version="1" refresco={null} gestionActiva={false} onTotal={() => undefined} /></MantineProvider>);

it('con posiciones abiertas no se puede cerrar y dice cuáles faltan', async () => {
  capturas = [captura('a', 'Uno', { abiertas: ['KO', 'PG'], vendidas: 1 }), captura('b', 'Nuevo')];
  const u = userEvent.setup();
  pintar();
  await u.click(await screen.findByRole('button', { name: 'Cerrar Uno' }));
  const caja = await screen.findByRole('dialog');
  expect(caja).toHaveTextContent('primero cierra en Posiciones lo que tiene abierto: KO, PG.');
  expect(within(caja).queryByRole('button', { name: 'Sí, cerrar' })).toBeNull();
  // Uno que nunca tuvo posiciones no tiene nada que cerrar.
  expect(screen.queryByRole('button', { name: 'Cerrar Nuevo' })).toBeNull();
  // Las cierras: al abrirlo otra vez ya se puede.
  capturas[0].abiertas = [];
  await u.click(within(caja).getByRole('button', { name: 'Entendido' }));
  await u.click(screen.getByRole('button', { name: 'Cerrar Uno' }));
  expect(await screen.findByRole('button', { name: 'Sí, cerrar' })).toBeInTheDocument();
});

it('al cerrarlo sale de la lista y dice dónde queda', async () => {
  capturas = [captura('a', 'Uno', { vendidas: 1 })];
  const u = userEvent.setup();
  pintar();
  await u.click(await screen.findByRole('button', { name: 'Cerrar Uno' }));
  await u.click(await screen.findByRole('button', { name: 'Sí, cerrar' }));
  expect(await screen.findByText(/No hay ninguno en marcha/)).toBeInTheDocument();
  expect(screen.getByText(/Lo tienes en Posiciones, en «Portafolios»/)).toHaveTextContent('Uno está cerrado');
  expect(screen.queryByRole('button', { name: 'Cerrar Uno' })).toBeNull();
});

it('el detalle de uno cerrado enseña su resultado, sin proponer nada', async () => {
  const uno = captura('a', 'Uno', { vendidas: 1, cerrado: '2026-12-24T18:00:00-05:00' });
  const { resultado } = uno.optimizacion;
  resultado.columnas.push('Monto $', 'Acciones');
  Object.assign(resultado.filas[0], { 'Monto $': 1000, Acciones: 14.4044 });
  capturas = [uno];
  render(<MantineProvider><DetalleCerrado id="a" va={VA} gestionActiva={false} /></MantineProvider>);
  expect(await screen.findByText(/^💵 Rentabilidad/)).toBeInTheDocument();
  expect(screen.getByText('Guardado el 2026-12-15 10:00 NY · Cerrado el 24/12/2026')).toBeInTheDocument();
  expect(screen.getByText('Por meses')).toBeInTheDocument();
  expect(screen.queryByText(/^Este mes/)).toBeNull();
  expect(screen.getByText(/Este reparto, del 15\/12 al 18\/12/)).toBeInTheDocument();
  expect(screen.getByText(/Capital del portafolio/)).toHaveTextContent('$1,000.00');
  for (const n of ['Cambiar el capital del portafolio', '📝 Registrar compras']) expect(screen.queryByRole('button', { name: n })).toBeNull();
  // ⏳ Su estrategia de entrada y 🔔 su aviso ya no se cambian: ni la general ni la de cada activo.
  expect(screen.queryByLabelText('Cambiar cuándo toca la siguiente parte')).toBeNull();
  expect(screen.queryByLabelText(/Avisar cuando toca una parte|Dejar de avisar/)).toBeNull();
  expect(screen.queryByText('Partes y entrada')).toBeNull();
  expect(screen.queryByText(/⏳ General/)).toBeNull();
  for (const t of ['Qué hacer', '📋 Activos elegidos', 'Sharpe']) expect(screen.queryByText(t)).toBeNull();
  const tabla = screen.getByRole('table', { name: 'Reparto óptimo' });
  expect(tabla).toHaveTextContent('KO');
  // Las acciones eran las que tocaban al guardarlo, no las que se compraron.
  expect(tabla).toHaveTextContent('Monto $');
  expect(tabla).not.toHaveTextContent('Acciones');
  expect(pedidos.some((p) => p.startsWith('/api/portafolio/ahora'))).toBe(false);
});

it('el detalle de uno cerrado ofrece la campana si se puede dar, con su dinero', async () => {
  capturas = [captura('a', 'Uno', { vendidas: 1, cerrado: '2026-12-24T18:00:00-05:00' })];
  const u = userEvent.setup();
  const ver = () => render(<MantineProvider><DetalleCerrado id="a" va={VA} gestionActiva={false} /></MantineProvider>);
  const { unmount } = ver();
  expect(await screen.findByText('🧱 Mosaico')).toBeInTheDocument();
  expect(screen.queryByText('🔔 Campana')).toBeNull();
  unmount();
  campana = { meses: { bajo: -6, medio: 2, alto: 9, peor: -13, mejor: 15, desde: '2024-12-17', hasta: '2026-12-18', tramos: [{ desde: -20, hasta: 0, pct: 40 }, { desde: 0, hasta: 20, pct: 60 }] } };
  ver();
  await u.click(await screen.findByText('🔔 Campana'));
  expect(screen.getByText('De -$60 a +$90')).toBeInTheDocument();
});

it('al recargar siguen abiertos los que estaban abiertos, y solo esos', async () => {
  capturas = [captura('a', 'Uno'), captura('b', 'Dos')];
  pintar();
  await userEvent.setup().click(await screen.findByRole('button', { name: /^Uno/ }));
  cleanup();
  pintar();
  expect(await screen.findByRole('button', { name: /^Uno/ })).toHaveAttribute('aria-expanded', 'true');
  expect(screen.getByRole('button', { name: /^Dos/ })).toHaveAttribute('aria-expanded', 'false');
});
