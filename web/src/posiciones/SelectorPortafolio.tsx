import { Select } from '@mantine/core';
import type { PortafolioElegible } from '../api/tipos';
import { nombreObjetivo } from '../portafolio/optimizar';
import { marcoEn, portafoliosCon } from './portafolioElegible';

/** 💾 De qué portafolio guardado es la posición. Solo sale si alguno lleva ese activo en esa dirección. */
export function SelectorPortafolio({
  portafolios,
  ticker,
  direccion,
  valor,
  marco,
  onChange,
}: {
  portafolios: PortafolioElegible[];
  ticker: string;
  direccion: 'LONG' | 'SHORT';
  valor: string;
  /** El de la posición, para avisar si cambia al elegir portafolio. */
  marco?: string;
  onChange: (id: string) => void;
}) {
  const opciones = portafoliosCon(portafolios, ticker, direccion);
  // El que ya tiene sale siempre, para poder quitárselo.
  const actual = portafolios.find((p) => p.id === valor);
  if (actual && !opciones.includes(actual)) opciones.push(actual);
  if (!opciones.length) return null;
  const nuevo = marco ? marcoEn(actual, marco) : marco;
  return (
    <Select
      label="💾 Portafolio guardado (opcional)"
      description={nuevo !== marco ? `Se vigilará en ${nuevo}, el marco del portafolio.` : undefined}
      placeholder="Ninguno"
      data={opciones.map((p) => ({ value: p.id, label: `${p.etiqueta} · ${nombreObjetivo(p.objetivo)}` }))}
      value={valor || null}
      onChange={(v) => onChange(v ?? '')}
      clearable
      clearButtonProps={{ 'aria-label': 'Quitar del portafolio' }}
      size="xs"
    />
  );
}
