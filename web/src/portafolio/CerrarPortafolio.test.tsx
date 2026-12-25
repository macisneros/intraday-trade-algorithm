import { cleanup, render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MantineProvider } from '@mantine/core';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { CapturasPortafolio } from './CapturasPortafolio';

const json = (d: unknown, status = 200) => new Response(JSON.stringify(d), { status, headers: { 'Content-Type': 'application/json' } });
const captura = (id: string, nombre: string, mas: object = {}) => ({
  id, nombre, nombre_defecto: 'x', fecha: '2026-12-15 10:00', capital: 1000, marco: '1D', direccion: 'Solo compras', max_por_sector: 1, incluir_indices: false,
  columnas: ['Ticker'], filas: [{ Ticker: 'KO', Dirección: 'Compra' }], gestion: null, gestion_activa: false, abiertas: [], vendidas: 0,
  optimizacion: {
    params: { objetivo: 'sharpe', periodo: '1y', tasa_libre: 4, peso_min: 0, peso_max: 100, max_sector: 100, volatilidad_max: 15, rendimiento_min: 10, confianza: 95 },
    resultado: { columnas: ['Ticker', 'Peso óptimo'], filas: [{ Ticker: 'KO', Dirección: 'Compra', 'Peso óptimo': 100 }], comparacion: [{ Reparto: '⚖️ Óptimo', Sharpe: 1 }], prueba: null, avisos: [], sin_margen: null, dias: 0, desde: '2025-12-15', hasta: '2026-12-15' },
  },
  ...mas,
});

let capturas: Record<string, unknown>[];
let pedidos: string[];
beforeEach(() => {
  pedidos = [];
  vi.stubGlobal('fetch', vi.fn(async (url: string, init?: RequestInit) => {
    pedidos.push(url);
    if (url.endsWith('/cerrado')) {
      const c = capturas.find((x) => url.includes(`/${x.id}/`))!;
      if ((JSON.parse(String(init?.body)) as { cerrado: boolean }).cerrado) c.cerrado = '2026-12-24T18:00:00-05:00';
      else delete c.cerrado;
      capturas.sort((a, b) => Number(Boolean(a.cerrado)) - Number(Boolean(b.cerrado)));
      return json({ ok: true });
    }
    if (url.includes('como-va')) {
      const real = { usd: 50, pct: 5, vendido: 50, abierto: 0, spy: 1, abiertas: 0, cerradas: 1, ventas: [], meses: [{ mes: '2026-12', pct: 2 }, { mes: '2026-11', pct: 3 }], anos: [{ ano: 2026, pct: 5 }] };
      return json({ a: { plan: { dias: 3, desde: '2026-12-15', hasta: '2026-12-18', pct: 2, iguales: 1, spy: 1, faltan: [] }, real } });
    }
    if (url.startsWith('/api/portafolio/ahora')) return json({ disponible: false, filas: [], descartados: [], posiciones: [] });
    return json({ total: capturas.length, desde: 0, capturas: structuredClone(capturas) });
  }));
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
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

it('cerrado pasa al final con su resultado, sin proponer nada, y se puede reabrir', async () => {
  capturas = [captura('a', 'Uno', { vendidas: 1 }), captura('b', 'Dos', { vendidas: 1 })];
  const u = userEvent.setup();
  pintar();
  await u.click(await screen.findByRole('button', { name: 'Cerrar Uno' }));
  await u.click(await screen.findByRole('button', { name: 'Sí, cerrar' }));
  expect(await screen.findByText('🏁 Cerrados')).toBeInTheDocument();
  const cabecera = screen.getByText('Uno').closest('button')!;
  expect(cabecera).toHaveTextContent('🏁 Cerrado el 24/12/2026');
  expect(screen.getByText('Dos').compareDocumentPosition(screen.getByText('Uno')) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  pedidos = [];
  await u.click(cabecera);
  expect(await screen.findByText(/^💵 Rentabilidad/)).toBeInTheDocument();
  expect(screen.getByText('Por meses')).toBeInTheDocument();
  expect(screen.queryByText(/^Este mes/)).toBeNull();
  expect(screen.getByText(/Este reparto, del 15\/12 al 18\/12/)).toBeInTheDocument();
  expect(screen.getByText(/Capital del portafolio/)).toHaveTextContent('$1,000.00');
  for (const n of ['Cambiar el capital del portafolio', '📝 Registrar compras']) expect(screen.queryByRole('button', { name: n })).toBeNull();
  expect(screen.queryByText('Qué hacer')).toBeNull();
  expect(pedidos.some((p) => p.startsWith('/api/portafolio/ahora'))).toBe(false);

  await u.click(screen.getByRole('button', { name: 'Reabrir Uno' }));
  await u.click(await screen.findByRole('button', { name: 'Sí, reabrir' }));
  await waitFor(() => expect(screen.queryByText('🏁 Cerrados')).toBeNull());
  expect(await screen.findByRole('button', { name: 'Cambiar el capital del portafolio' })).toBeInTheDocument();
});
