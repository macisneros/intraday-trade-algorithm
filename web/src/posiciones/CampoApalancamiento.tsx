import { NumberInput, Text, Tooltip } from '@mantine/core';
import { textoPrecio } from '../util/pares';
import { formatoUsd } from '../ajustes/campos';
import { liquidacion } from './apalancamiento';

/** ⚖️ Apalancamiento de una orden nueva: con ×N la operación retiene de tu capital solo su valor ÷ N (el margen). El riesgo
 * y el tamaño que pide tu Stop no cambian; solo caben más acciones en tu capital libre. */
export function CampoApalancamiento({
  valor,
  onChange,
  ticker,
  precio,
  sl,
  direccion,
  valorUsd,
  bloqueado,
  size = 'sm',
}: {
  valor: number;
  onChange: (v: number) => void;
  ticker: string;
  precio: number;
  sl: number;
  direccion: 'LONG' | 'SHORT';
  /** Lo que vale la operación entera, en dólares. */
  valorUsd: number;
  /** Por qué no se puede apalancar (una posición de portafolio), o null. */
  bloqueado?: string | null;
  size?: 'xs' | 'sm';
}) {
  const liq = valor > 1 ? liquidacion(precio, valor, direccion, ticker) : null;
  // Si el Stop está más allá de ese precio (o no hay Stop), el bróker cerraría antes que tu Stop.
  const stopTarde = liq !== null && (!(sl > 0) || (direccion === 'LONG' ? sl <= liq : sl >= liq));
  return (
    <Tooltip
      label={bloqueado ?? 'Con ×N tu capital solo retiene el valor ÷ N (el margen). El riesgo con tu Stop es el mismo; si el precio va en contra un 100 % ÷ N, se pierde todo el margen.'}
      multiline
      w={320}
      withArrow
    >
      <div>
        <NumberInput
          label="⚖️ Apalancamiento"
          prefix="×"
          min={1}
          max={1000}
          step={1}
          allowNegative={false}
          value={valor}
          onChange={(v) => onChange(Math.min(1000, Math.max(1, Number(v) || 1)))}
          disabled={Boolean(bloqueado)}
          size={size}
          // Debajo del campo, para que quede a la altura de los demás.
          inputWrapperOrder={['label', 'input', 'description', 'error']}
          description={
            valor > 1 && valorUsd > 0 ? `Retiene ${formatoUsd(valorUsd / valor)} de ${formatoUsd(valorUsd)}` : undefined
          }
        />
        {liq !== null ? (
          <Text size="xs" c={stopTarde ? 'orange' : 'dimmed'} mt={2}>
            {stopTarde
              ? `⚠️ Se pierde todo el margen hacia ${textoPrecio(liq, ticker)}, antes que tu Stop.`
              : `Todo el margen se pierde hacia ${textoPrecio(liq, ticker)}.`}
          </Text>
        ) : null}
      </div>
    </Tooltip>
  );
}
