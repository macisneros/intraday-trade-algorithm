import { useRef, useState, type FocusEvent } from 'react';
import { NumberInput, type NumberInputProps } from '@mantine/core';

type Props = Omit<NumberInputProps, 'value' | 'onChange'> & { value: number; onChange: (v: number) => void };

/**
 * Campo numérico de un ajuste que siempre tiene valor. Al borrarlo, el ajuste vuelve al valor que había al entrar en
 * el campo (y se ve al salir de él), en vez de quedarse con el último número a medias.
 */
export function CampoNumero({ value, onChange, onFocus, onBlur, ...resto }: Props) {
  // Lo que se ve mientras se escribe algo que aún no es el número final: «», «-», «0.0»…
  const [texto, setTexto] = useState<string | null>(null);
  const alEntrar = useRef(value);

  const cambiar = (v: string | number) => {
    if (typeof v === 'number') {
      setTexto(null);
      onChange(v);
      return;
    }
    setTexto(v);
    const n = v.trim() === '' ? NaN : Number(v);
    const nuevo = Number.isFinite(n) ? n : alEntrar.current;
    if (nuevo !== value) onChange(nuevo);
  };

  return (
    <NumberInput
      {...resto}
      value={texto ?? value}
      onChange={cambiar}
      onFocus={(e: FocusEvent<HTMLInputElement>) => {
        alEntrar.current = value;
        onFocus?.(e);
      }}
      onBlur={(e: FocusEvent<HTMLInputElement>) => {
        if (texto !== null) {
          setTexto(null);
          const dentro = Math.min(Number(resto.max ?? Infinity), Math.max(Number(resto.min ?? -Infinity), value));
          if (dentro !== value) onChange(dentro);
        }
        onBlur?.(e);
      }}
    />
  );
}
