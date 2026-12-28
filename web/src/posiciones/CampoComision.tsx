import { NumberInput } from '@mantine/core';

/** 💸 Lo que te cobró el bróker por esta compra, en dólares (0 si nada): se resta del resultado al cerrar la operación. */
export function CampoComision({ valor, onChange, size = 'xs', ayuda, etiqueta = 'Comisión ($)' }: { valor: number | string; onChange: (v: number | string) => void; size?: 'xs' | 'sm'; ayuda?: string; etiqueta?: string }) {
  return (
    <NumberInput
      label={etiqueta}
      title={ayuda ?? "Lo que te cobró el bróker por esta compra. Se resta de lo que ganes o pierdas al cerrar la operación (al vender una parte, la que le toca)."}
      size={size}
      min={0}
      step={0.5}
      decimalScale={2}
      allowNegative={false}
      prefix="$"
      value={valor}
      onChange={onChange}
    />
  );
}

