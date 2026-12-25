import { useState } from 'react';
import { MantineProvider } from '@mantine/core';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { expect, it } from 'vitest';
import type { CondicionesCierre } from '../api/tipos';
import { EditorCondicionesCierre } from './EditorCondicionesCierre';
import { CONDICIONES_CIERRE_DEFECTO, resumirCondicionesCierre, validarCondicionesCierre } from './formato';

const base: CondicionesCierre = { ...CONDICIONES_CIERRE_DEFECTO, activa: true, usar_confluencia_min: true, usar_impulso_min: true };
let ultimo: CondicionesCierre;
function Editor() {
  const [v, setV] = useState(base);
  ultimo = v;
  return <EditorCondicionesCierre valor={v} onChange={setV} direccion="LONG" />;
}

it.each([
  ['Umbral Confluencia (Score)', 'confluencia_min', '0.5', 0.5],
  ['Umbral Confluencia (Score)', 'confluencia_min', '-2', -2],
  ['Umbral Confluencia (Score)', 'confluencia_min', '35', 10],
  ['Umbral Impulso (%)', 'impulso_min', '25', 25],
  ['Umbral Impulso (%)', 'impulso_min', '250', 100],
  ['Umbral Impulso (%)', 'impulso_min', '', 40],
] as const)('%s (%s): borrar con el teclado y escribir «%s» deja %s', async (campo, clave, texto, espera) => {
  const u = userEvent.setup();
  render(<MantineProvider><Editor /></MantineProvider>);
  const el = screen.getByLabelText(campo);
  await u.click(el);
  await u.keyboard('{End}{Backspace>5/}');
  expect(el).toHaveValue('');
  if (texto) await u.keyboard(texto);
  await u.tab();
  expect(ultimo[clave]).toBe(espera);
  expect(el).toHaveValue(String(espera));
});

it('el resumen no redondea el umbral y uno que nunca se cumpliría no vale', () => {
  const con = (n: number) => resumirCondicionesCierre({ ...base, en_senal_contraria: false, usar_impulso_min: false, confluencia_min: n });
  // Los mismos casos que en tests/test_cierre_por_condiciones.py.
  expect([4, 3.25, -0.5, 10].map(con)).toEqual(['Score<4.0', 'Score<3.25', 'Score<-0.5', 'Score<10.0']);
  expect(validarCondicionesCierre({ ...base, confluencia_min: -10 })).toHaveLength(1);
});
