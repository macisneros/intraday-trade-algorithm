import { cleanup, render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MantineProvider } from '@mantine/core';
import { afterEach, expect, it } from 'vitest';
import type { ComoVa } from '../api/tipos';
import { Rentabilidad } from './LineaComoVa';

afterEach(cleanup);

const pinta = (real: object) => {
  const va = { plan: null, real: { usd: 42, pct: 4.2, vendido: 10, abierto: 32, spy: null, abiertas: 1, cerradas: 1, ...real } } as ComoVa;
  render(<MantineProvider><Rentabilidad va={va} cerrado={false} /></MantineProvider>);
  return screen.getByText(/^💵 Rentabilidad/).parentElement!;
};

it('enseña este mes y este año, y los anteriores al pasar el cursor', async () => {
  const linea = pinta({
    meses: [{ mes: '2027-02', pct: 1.2 }, { mes: '2027-01', pct: -0.4 }, { mes: '2026-12', pct: 3.4 }],
    anos: [{ ano: 2027, pct: 0.8 }, { ano: 2026, pct: 3.4 }],
  });
  expect(linea).toHaveTextContent('💵 Rentabilidad +4.2 % · Este mes +1.2 % · Este año +0.8 %');
  const u = userEvent.setup();
  await u.hover(screen.getByText(/^Este mes/));
  expect(await screen.findByText('2027: Ene -0.4 %')).toBeInTheDocument();
  expect(screen.getByText('2026: Dic +3.4 %')).toBeInTheDocument();
  await u.hover(screen.getByText(/^Este año/));
  expect(await screen.findByText('2026: +3.4 %')).toBeInTheDocument();
  await u.hover(screen.getByText(/^💵 Rentabilidad/));
  expect(await screen.findByText('+$10 al vender · +$32 en las abiertas')).toBeInTheDocument();
});

it('lo que ganaste o perdiste al vender cada activo está en su globo', async () => {
  pinta({ ventas: [{ ticker: 'LLY', venta: false, acciones: 20.5, usd: -14.04 }, { ticker: 'KO', venta: true, acciones: 1, usd: 1088 }, { ticker: 'PG', venta: false, acciones: 1.5554, usd: 0 }] });
  await userEvent.setup().hover(screen.getByText(/^💵 Rentabilidad/));
  expect(await screen.findByText('LLY: vendiste 20.5 acciones, -$14.04')).toBeInTheDocument();
  for (const t of ['KO: recompraste 1 acción, +$1,088.00', 'PG: vendiste 1.5554 acciones, $0.00']) expect(screen.getByText(t)).toBeInTheDocument();
});

it('mientras dirían lo mismo que el total, no salen', () => {
  expect(pinta({ meses: [{ mes: '2026-12', pct: 4.2 }], anos: [{ ano: 2026, pct: 4.2 }] })).toHaveTextContent(/^💵 Rentabilidad \+4.2 %$/);
  cleanup();
  // El segundo mes del mismo año solo añade el mes.
  expect(pinta({ meses: [{ mes: '2026-12', pct: 1 }, { mes: '2026-11', pct: 3.2 }], anos: [{ ano: 2026, pct: 4.2 }] })).toHaveTextContent(/Este mes \+1.0 %$/);
  cleanup();
  // El servidor de antes de reiniciar no los manda.
  expect(pinta({})).toHaveTextContent(/^💵 Rentabilidad \+4.2 %$/);
});

it('lo que se queda en cero va sin signo de pérdida', () => {
  const linea = pinta({ pct: -0.04, meses: [{ mes: '2027-01', pct: -0.02 }, { mes: '2026-12', pct: -0.06 }] });
  expect(linea).toHaveTextContent('💵 Rentabilidad +0.0 % · Este mes +0.0 %');
});
