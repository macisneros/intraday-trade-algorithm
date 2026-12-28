import { NumberInput, type NumberInputProps } from '@mantine/core';
import { useState } from 'react';

import { clasePar, LOTE, nombreTamano } from './pares';

type Props = Omit<NumberInputProps, 'value' | 'onChange'> & {
  ticker: string;
  value: number | string;
  onChange: (cantidad: number | string) => void;
};

/** Cuánto se compra o se vende. En divisas se escribe en lotes, pero lo que da son siempre unidades, como en las acciones. */
export function CampoCantidad({ ticker, value, onChange, label = nombreTamano(ticker), ...resto }: Props) {
  const cls = clasePar(ticker);
  const lotes = cls === 'divisa';
  // Lo que se ve mientras se escribe: «0.» aún no es un número y se perdería al pasarlo a unidades.
  const [escrito, setEscrito] = useState<{ de: number | string; texto: number | string } | null>(null);
  if (!lotes) {
    const propios = cls ? { decimalScale: cls === 'cripto' ? 8 : 4, min: 0, step: 0.01 } : {};
    return <NumberInput label={label} {...resto} {...propios} value={value} onChange={onChange} />;
  }
  const propio = value === '' ? '' : Number((Number(value) / LOTE).toFixed(4));
  return (
    <NumberInput
      {...resto}
      label={label}
      min={0}
      max={typeof resto.max === 'number' ? resto.max / LOTE : undefined}
      step={0.01}
      decimalScale={2}
      value={escrito && escrito.de === value ? escrito.texto : propio}
      onChange={(v) => {
        const unidades = v === '' ? '' : Math.round(Number(v) * LOTE);
        setEscrito({ de: unidades, texto: v });
        onChange(unidades);
      }}
    />
  );
}
