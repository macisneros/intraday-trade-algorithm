import { Tooltip } from '@mantine/core';
import { CampoNumero } from '../util/CampoNumero';

interface CampoProps {
  titulo: string;
  ayuda: string;
  valor: number;
  max: number;
  min?: number;
  paso?: number;
  onCambio: (v: number) => void;
}

export function CampoPct({ titulo, ayuda, valor, max, min = 0, paso = 1, onCambio }: CampoProps) {
  return (
    <Tooltip label={ayuda} multiline w={300} withArrow openDelay={300}>
      <CampoNumero limitar label={titulo} w={150} suffix=" %" min={min} max={max} step={paso} decimalScale={2} value={valor} onChange={onCambio} />
    </Tooltip>
  );
}
