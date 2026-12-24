import { useState } from 'react';
import { MantineProvider, NumberInput } from '@mantine/core';
import { act, render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it } from 'vitest';
import { MILES_CON_COMA, tema } from '../tema';
import { CampoNumero } from './CampoNumero';

function Prueba({ inicial, min, max, limitar, multiplo }: { inicial: number; min?: number; max?: number; limitar?: boolean; multiplo?: number }) {
  const [v, setV] = useState(inicial);
  return (
    <MantineProvider>
      <CampoNumero label="Campo" value={v} onChange={setV} min={min} max={max} decimalScale={2} limitar={limitar} multiplo={multiplo} />
      <output>{v}</output>
      <button onClick={() => setV(25100)}>desde fuera</button>
    </MantineProvider>
  );
}

it('en toda la app la coma vale como decimal, salvo donde separa los miles', async () => {
  const user = userEvent.setup();
  const dichos: Record<string, unknown> = {};
  const di = (k: string) => (v: unknown) => (dichos[k] = v);
  const Tasa = () => {
    const [v, setV] = useState(0);
    return <CampoNumero label="Tasa" suffix=" %" decimalScale={2} value={v} onChange={(n) => { setV(n); di('tasa')(n); }} />;
  };
  render(
    <MantineProvider theme={tema}>
      <Tasa />
      <NumberInput label="Precio" prefix="$" onChange={di('precio')} />
      <NumberInput label="Acciones" allowDecimal={false} onChange={di('acciones')} />
      <NumberInput label="Capital" {...MILES_CON_COMA} onChange={di('capital')} />
    </MantineProvider>,
  );
  await user.clear(screen.getByLabelText('Tasa'));
  await user.type(screen.getByLabelText('Tasa'), '4,5');
  await user.type(screen.getByLabelText('Precio'), '100,50');
  await user.type(screen.getByLabelText('Acciones'), '12');
  await user.type(screen.getByLabelText('Capital'), '25,000.5');
  expect(dichos).toEqual({ tasa: 4.5, precio: 100.5, acciones: 12, capital: 25000.5 });
});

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

  it('con `limitar` nunca da un número fuera de los límites, y lo dice', async () => {
    const user = userEvent.setup();
    render(<Prueba inicial={4} min={1} max={50} limitar />);
    const campo = screen.getByLabelText('Campo');
    await user.clear(campo);
    await user.type(campo, '60');
    expect(campo).toHaveValue('60');
    expect(screen.getByText('Máximo 50')).toBeInTheDocument();
    expect(screen.getByRole('status').textContent).toBe('50');
    await user.type(campo, '{Backspace}');
    expect(screen.queryByText('Máximo 50')).toBeNull();
    expect(screen.getByRole('status').textContent).toBe('6');
    await user.clear(campo);
    await user.type(campo, '0');
    expect(screen.getByText('Mínimo 1')).toBeInTheDocument();
    expect(screen.getByRole('status').textContent).toBe('1');
    await user.tab();
    expect(campo).toHaveValue('1');
    expect(screen.queryByText('Mínimo 1')).toBeNull();
  });

  it('entrar y salir sin escribir no cambia un valor fuera de los límites', async () => {
    const user = userEvent.setup();
    render(<Prueba inicial={300} min={500} />);
    await user.click(screen.getByLabelText('Campo'));
    await user.tab();
    expect(screen.getByRole('status').textContent).toBe('300');
    // Escribiendo sí se respetan.
    await user.type(screen.getByLabelText('Campo'), '{Backspace}');
    await user.tab();
    expect(screen.getByRole('status').textContent).toBe('500');
  });

  it('con `multiplo` usa el más cercano, y al salir se ve', async () => {
    const user = userEvent.setup();
    render(<Prueba inicial={2} min={0.5} max={10} multiplo={0.5} />);
    const campo = screen.getByLabelText('Campo');
    await user.clear(campo);
    await user.type(campo, '2.3');
    expect(campo).toHaveValue('2.3');
    expect(screen.getByRole('status').textContent).toBe('2.5');
    await user.tab();
    expect(campo).toHaveValue('2.5');
    await user.clear(campo);
    await user.type(campo, '0.1');
    await user.tab();
    expect(screen.getByRole('status').textContent).toBe('0.5');
  });

  it('si el valor cambia desde fuera con el cursor dentro, borrarlo vuelve al nuevo', async () => {
    const user = userEvent.setup();
    render(<Prueba inicial={25000} />);
    const campo = screen.getByLabelText('Campo');
    await user.click(campo);
    // Sin quitar el cursor del campo.
    act(() => screen.getByText('desde fuera').dispatchEvent(new MouseEvent('click', { bubbles: true })));
    expect(campo).toHaveValue('25100');
    await user.clear(campo);
    await user.tab();
    expect(screen.getByRole('status').textContent).toBe('25100');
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
