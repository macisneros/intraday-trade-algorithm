import { act, cleanup, render, screen } from '@testing-library/react';
import { MantineProvider } from '@mantine/core';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { CapaCargaVelas } from './CapaCargaVelas';
import { iniciarEsperaVelas, terminarEsperaVelas } from './cargaVelas';

beforeEach(() => {
  vi.useFakeTimers();
  vi.stubGlobal('fetch', vi.fn(async () => new Response(JSON.stringify({ descargado_en: 1 }), { status: 200 })));
});
afterEach(() => {
  cleanup();
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

it('si no llegan velas quita el spinner y lo dice, hasta que lleguen', async () => {
  const onTerminado = vi.fn();
  render(
    <MantineProvider>
      <CapaCargaVelas onTerminado={onTerminado} />
    </MantineProvider>,
  );
  act(() => iniciarEsperaVelas(1));
  expect(screen.getByRole('status', { name: 'Descargando velas' })).toBeInTheDocument();
  await act(() => vi.advanceTimersByTimeAsync(63_000));
  expect(screen.queryByRole('status')).toBeNull();
  expect(screen.getByText(/No han llegado velas nuevas/)).toBeInTheDocument();
  expect(onTerminado).not.toHaveBeenCalled();
  act(() => terminarEsperaVelas());
  expect(screen.queryByText(/No han llegado velas nuevas/)).toBeNull();
  expect(onTerminado).toHaveBeenCalledTimes(1);
});
