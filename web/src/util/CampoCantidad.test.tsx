import { useState } from 'react';
import { MantineProvider } from '@mantine/core';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it, vi } from 'vitest';
import { CampoCantidad } from './CampoCantidad';

const visto = vi.fn();
function Campo({ ticker, de }: { ticker: string; de: number }) {
  const [v, setV] = useState<number | string>(de);
  return (
    <MantineProvider>
      <CampoCantidad ticker={ticker} value={v} onChange={(x) => { setV(x); visto(x); }} />
    </MantineProvider>
  );
}
const escribir = async (texto: string) => {
  const u = userEvent.setup();
  await u.clear(screen.getByRole('textbox'));
  await u.type(screen.getByRole('textbox'), texto);
};

describe('CampoCantidad', () => {
  it('en divisas se escribe en lotes y da unidades', async () => {
    render(<Campo ticker="EURUSD=X" de={10_000} />);
    expect(screen.getByRole('textbox', { name: 'Lotes' })).toHaveValue('0.1');
    await escribir('0.05');
    expect(screen.getByRole('textbox')).toHaveValue('0.05');
    expect(visto).toHaveBeenLastCalledWith(5000);
  });

  it('en criptos admite trozos muy pequeños, y en acciones no cambia nada', async () => {
    const { unmount } = render(<Campo ticker="BTC-USD" de={0.5} />);
    await escribir('0.00012345');
    expect(visto).toHaveBeenLastCalledWith(0.00012345);
    unmount();
    render(<Campo ticker="AAPL" de={3} />);
    await escribir('12');
    expect(visto).toHaveBeenLastCalledWith(12);
  });
});
