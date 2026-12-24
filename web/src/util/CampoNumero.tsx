import { useEffect, useRef, useState, type FocusEvent } from 'react';
import { NumberInput, type NumberInputProps } from '@mantine/core';

type Props = Omit<NumberInputProps, 'value' | 'onChange'> & { value: number; onChange: (v: number) => void;
  /** Mientras se escribe un número fuera de `min`–`max`, usa ya el límite y lo dice encima del campo. */
  limitar?: boolean;
  /** El ajuste solo admite múltiplos de este número (0.5): mientras se escribe otro ya usa el más cercano. */
  multiplo?: number;
};

/**
 * Campo numérico de un ajuste que siempre tiene valor. Al borrarlo, el ajuste vuelve al valor que había al entrar en
 * el campo (y se ve al salir de él), en vez de quedarse con el último número a medias.
 */
export function CampoNumero({ value, onChange, onFocus, onBlur, limitar, multiplo, ...resto }: Props) {
  // Lo que se ve mientras se escribe algo que aún no es el número final: «», «-», «0.0»…
  const [texto, setTexto] = useState<string | number | null>(null);
  const alEntrar = useRef(value);
  // Si cambia desde fuera con el cursor dentro (un cierre suma al capital), borrar el campo vuelve al valor nuevo.
  const dado = useRef(value);
  useEffect(() => {
    if (value !== dado.current) alEntrar.current = dado.current = value;
  }, [value]);
  // Entrar y salir sin escribir no lo cambia, aunque esté fuera de los límites (un capital que las pérdidas dejaron muy bajo).
  const [tocado, setTocado] = useState(false);
  const dar = (n: number) => {
    dado.current = n;
    onChange(n);
  };

  const dentro = (n: number) => Math.min(Number(resto.max ?? Infinity), Math.max(Number(resto.min ?? -Infinity), n));
  const escrito = texto === null || texto === '' ? value : Number(texto);
  const limite = limitar && Number.isFinite(escrito) && dentro(escrito) !== escrito ? dentro(escrito) : null;

  const cambiar = (v: string | number) => {
    setTocado(true);
    if (limitar && typeof v === 'number' && dentro(v) !== v) {
      setTexto(v);
      if (dentro(v) !== value) dar(dentro(v));
      return;
    }
    if (typeof v === 'number') {
      const usar = multiplo ? Number((Math.round(v / multiplo) * multiplo).toFixed(6)) : v;
      setTexto(usar === v ? null : v);
      dar(usar);
      return;
    }
    setTexto(v);
    const n = v.trim() === '' ? NaN : Number(v);
    const nuevo = Number.isFinite(n) ? n : alEntrar.current;
    const usar = limitar ? dentro(nuevo) : nuevo;
    if (usar !== value) dar(usar);
  };

  return (
    <NumberInput
      {...resto}
      {...(limite !== null
        ? { error: `${escrito > limite ? 'Máximo' : 'Mínimo'} ${limite}${resto.suffix ?? ''}`, inputWrapperOrder: ['label', 'error', 'input'] }
        : {})}
      clampBehavior={tocado ? 'blur' : 'none'}
      value={texto ?? value}
      onChange={cambiar}
      onFocus={(e: FocusEvent<HTMLInputElement>) => {
        alEntrar.current = value;
        setTocado(false);
        onFocus?.(e);
      }}
      onBlur={(e: FocusEvent<HTMLInputElement>) => {
        if (texto !== null) {
          setTexto(null);
          if (dentro(value) !== value) dar(dentro(value));
        }
        onBlur?.(e);
      }}
    />
  );
}
