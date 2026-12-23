import { useState } from 'react';
import { MantineProvider } from '@mantine/core';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it } from 'vitest';
import { CampoNumero } from './CampoNumero';

function Prueba({ inicial, min, max }: { inicial: number; min?: number; max?: number }) {
  const [v, setV] = useState(inicial);
  return (
    <MantineProvider>
      <CampoNumero label="Campo" value={v} onChange={setV} min={min} max={max} decimalScale={2} />
      <output>{v}</output>
    </MantineProvider>
  );
}

describe('CampoNumero', () => {
  it('borrado tecla a tecla se ve vacío y al salir vuelve el valor que tenía', async () => {
    const user = userEvent.setup();
    render(<Prueba inicial={25000} />);
    const campo = screen.getByLabelText('Campo');
    await user.type(campo, '{Backspace}'.repeat(5));
    expect(campo).toHaveValue('');
    expect(screen.getByRole('status')).toHaveTextContent('25000');
    await user.tab();
    expect(campo).toHaveValue('25000');
  });

  it('vaciarlo y escribir otro número guarda el nuevo, con decimales', async () => {
    const user = userEvent.setup();
    render(<Prueba inicial={25000} />);
    const campo = screen.getByLabelText('Campo');
    await user.type(campo, `${'{Backspace}'.repeat(5)}1.05`);
    expect(campo).toHaveValue('1.05');
    expect(screen.getByRole('status')).toHaveTextContent('1.05');
    // Lo que se ve es lo que se guarda, también al quitar solo el último decimal.
    await user.type(campo, '{Backspace}');
    expect(campo).toHaveValue('1');
    expect(screen.getByRole('status').textContent).toBe('1');
  });

  it('respeta el mínimo al salir del campo', async () => {
    const user = userEvent.setup();
    render(<Prueba inicial={1.5} min={0.25} max={6} />);
    const campo = screen.getByLabelText('Campo');
    await user.clear(campo);
    await user.type(campo, '0.0');
    await user.tab();
    expect(screen.getByRole('status').textContent).toBe('0.25');
    expect(campo).toHaveValue('0.25');
  });
});
