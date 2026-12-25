import { useState } from 'react';
import { Select, Text } from '@mantine/core';
import type { PortafolioElegible } from '../api/tipos';
import { fmtDinero } from '../portafolio/formato';
import { nombreObjetivo } from '../portafolio/optimizar';
import { marcoEn, noCabeEn, portafoliosCon } from './portafolioElegible';

/** 💾 De qué portafolio guardado es la posición. Solo sale si alguno lleva ese activo en esa dirección, y no deja elegir los que no tienen
 * capital para ella. */
export function SelectorPortafolio({
  portafolios,
  ticker,
  direccion,
  valor,
  marco,
  precio,
  cantidad,
  yaEs,
  onChange,
}: {
  portafolios: PortafolioElegible[];
  ticker: string;
  direccion: 'LONG' | 'SHORT';
  valor: string;
  /** El de la posición, para avisar si cambia al elegir portafolio. */
  marco?: string;
  precio: number;
  cantidad: number;
  /** El portafolio del que ya es: ahí ya cuenta. */
  yaEs?: string;
  onChange: (id: string) => void;
}) {
  // Al abrir la lista se explica por qué hay portafolios apagados.
  const [abierta, setAbierta] = useState(false);
  const coste = precio * cantidad;
  const opciones = portafoliosCon(portafolios, ticker, direccion);
  // El que ya tiene sale siempre, para poder quitárselo.
  const actual = portafolios.find((p) => p.id === valor);
  if (actual && !opciones.includes(actual)) opciones.push(actual);
  if (!opciones.length) return null;
  const sinSitio = (p: PortafolioElegible | undefined) => p?.id !== yaEs && noCabeEn(p, coste);
  const apagados = opciones.filter(sinSitio);
  /** Qué ajustar para que quepa en alguno de esos. */
  const ajustar = (ps: PortafolioElegible[]) => {
    const caben = Math.max(...ps.map((p) => p.libre ?? 0)) / precio;
    const max = caben >= 1 ? Math.floor(caben) : Math.floor(caben * 1e4) / 1e4;
    return max > 0 ? `Baja la cantidad a ${max} ${max === 1 ? 'acción' : 'acciones'} o menos, o sube antes el capital del portafolio.` : 'Sube antes el capital del portafolio.';
  };
  const motivo =
    abierta && !actual && apagados.length
      ? `Esta posición cuesta ${fmtDinero(coste)} y es más de lo que ${apagados.length < opciones.length ? 'les queda por invertir a los apagados' : opciones.length > 1 ? 'les queda por invertir a tus portafolios' : 'le queda por invertir a tu portafolio'}. ${ajustar(apagados)}`
      : null;
  const nuevo = marco ? marcoEn(actual, marco) : marco;
  return (
    <Select
      label="💾 Portafolio guardado (opcional)"
      description={motivo ? <Text span size="xs" c="yellow">⚠️ {motivo}</Text> : nuevo !== marco ? `Se vigilará en ${nuevo}, el marco del portafolio.` : undefined}
      onDropdownOpen={() => setAbierta(true)}
      placeholder="Ninguno"
      data={opciones.map((p) => ({ value: p.id, label: `${p.etiqueta} · ${nombreObjetivo(p.objetivo)}${sinSitio(p) ? ` · No cabe: le quedan ${fmtDinero(p.libre ?? 0)}` : ''}`, disabled: sinSitio(p) }))}
      error={actual && sinSitio(actual) ? `No cabe: son ${fmtDinero(coste)} y le quedan ${fmtDinero(actual.libre ?? 0)} de su capital por invertir. ${ajustar([actual])}` : undefined}
      value={valor || null}
      onChange={(v) => onChange(v ?? '')}
      clearable
      clearButtonProps={{ 'aria-label': 'Quitar del portafolio' }}
      size="xs"
    />
  );
}
