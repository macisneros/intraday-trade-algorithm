import { act, cleanup, render, waitFor } from '@testing-library/react';
import { MantineProvider } from '@mantine/core';
import { afterEach, expect, it, vi } from 'vitest';
import { QueHagoAhora } from './QueHagoAhora';
import { GraficoEstructura } from '../grafico/GraficoEstructura';
import { estadoPeticiones } from '../replay/cargaReplay';

const oyentes = vi.hoisted(() => new Set<() => void>());
vi.mock('../api/useEventosWs', async () => {
  const { useEffect } = await import('react');
  return {
    useEventosWs: ({ onCuadroActualizado: cb }: { onCuadroActualizado?: () => void }) => {
      useEffect(() => {
        if (!cb) return;
        oyentes.add(cb);
        return () => void oyentes.delete(cb);
      });
      return 'conectado';
    },
  };
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

it.each([
  ['hoy', QueHagoAhora],
  ['grafico', GraficoEstructura],
] as const)('las velas nuevas no cortan la lectura en curso ni alargan el spinner: %s', async (pestana, Pantalla) => {
  const lecturas: { señal?: AbortSignal | null; responder: () => void }[] = [];
  vi.stubGlobal('fetch', vi.fn((url: string, o?: RequestInit) => {
    const r = () => new Response(JSON.stringify({ disponible: true, marco: '5m', motivo: '', columnas: [], favoritos: [], filas: [], basico_filas: [] }), { status: 200 });
    if (!url.startsWith('/api/radar/')) return Promise.resolve(new Response('{}', { status: 200 }));
    return new Promise<Response>((ok) => lecturas.push({ señal: o?.signal, responder: () => ok(r()) }));
  }));
  render(<MantineProvider><Pantalla /></MantineProvider>);
  await waitFor(() => expect(lecturas).toHaveLength(1));
  act(() => oyentes.forEach((f) => f()));
  expect(lecturas).toHaveLength(1);
  expect(lecturas[0].señal?.aborted).toBe(false);
  expect(estadoPeticiones(pestana).enCurso).toBeGreaterThan(0);
  await act(async () => lecturas[0].responder());
  // Al acabar se piden las nuevas, sin que ninguna capa las espere.
  await waitFor(() => expect(lecturas).toHaveLength(2));
  await waitFor(() => expect(estadoPeticiones(pestana).enCurso).toBe(0));
});
