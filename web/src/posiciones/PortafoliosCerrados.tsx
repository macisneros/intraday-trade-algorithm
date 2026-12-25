import { useEffect, useState } from 'react';
import { Button, Table, Text, Tooltip } from '@mantine/core';
import { obtenerComoVa } from '../api/cliente';
import type { ComoVa, PortafolioCerrado } from '../api/tipos';

const COLUMNAS: [string, string][] = [
  ['Portafolio', 'Portafolios guardados que diste por cerrados. Pulsa uno para ver solo sus operaciones en el Diario; púlsalo otra vez para volver a ver todas.'],
  ['Duró', 'Desde tu primera compra hasta tu última venta.'],
  ['Capital', 'El dinero con el que trabajaba el portafolio.'],
  ['Ganancia', 'Lo que ganaste o perdiste con todas sus ventas, y qué % es de su capital. Ya está contado en la Ganancia Neta del Diario: aquí solo se junta.'],
  ['SPY', 'Lo que habría dado el mismo dinero en el SPY, en las mismas fechas.'],
  ['Operaciones', 'Posiciones que cerraste en él: G = ganadoras, P = perdedoras. Una vendida por partes cuenta como una sola.'],
];
const fecha = (iso: string) => `${iso.slice(8, 10)}/${iso.slice(5, 7)}/${iso.slice(2, 4)}`;
const pct = (v: number) => `${v > -0.05 ? '+' : '-'}${Math.abs(v).toFixed(1)} %`;
const dinero = (v: number) => `$${Math.abs(v).toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
const color = (v: number) => (Math.abs(v) < 0.005 ? undefined : v > 0 ? 'teal.4' : 'red.4');
const dias = (n: number) => (n === 0 ? 'el mismo día' : n === 1 ? '1 día' : `${n} días`);

/** 🏁 Los portafolios guardados ya cerrados, uno por fila. Los % son los mismos que enseña Portafolio (`como-va`). */
export function PortafoliosCerrados({ filas, elegido, onElegir }: { filas: PortafolioCerrado[]; elegido: string; onElegir: (id: string) => void }) {
  const [va, setVa] = useState<Record<string, ComoVa> | null>(null);
  // Se vuelve a pedir si entra o sale alguno, o si se corrige una de sus ventas.
  const clave = filas.map((f) => `${f.id}:${f.ganancia}:${f.capital}`).join('|');
  useEffect(() => {
    if (!clave) return;
    const ctrl = new AbortController();
    obtenerComoVa(clave.split('|').map((x) => x.split(':')[0]), ctrl.signal)
      .then((r) => !ctrl.signal.aborted && setVa(r))
      .catch(() => !ctrl.signal.aborted && setVa({}));
    return () => ctrl.abort();
  }, [clave]);
  if (!filas.length) return null;
  return (
    <>
      <Text fw={700} size="sm">
        🏁 Portafolios cerrados
      </Text>
      <Table.ScrollContainer minWidth={700} type="native">
        <Table striped highlightOnHover withTableBorder withColumnBorders fz="xs" className="tabla-radar" aria-label="Portafolios cerrados">
          <Table.Thead>
            <Table.Tr>
              {COLUMNAS.map(([c, ayuda]) => (
                <Table.Th key={c}>
                  <Tooltip label={ayuda} multiline w={300} withArrow openDelay={250}>
                    <span>{c}</span>
                  </Tooltip>
                </Table.Th>
              ))}
            </Table.Tr>
          </Table.Thead>
          <Table.Tbody>
            {filas.map((f) => {
              const real = va?.[f.id]?.real;
              const puesto = f.id === elegido;
              return (
                <Table.Tr key={f.id} onClick={() => onElegir(puesto ? '' : f.id)} style={{ cursor: 'pointer' }} bg={puesto ? 'var(--mantine-color-blue-light)' : undefined}>
                  <Table.Td>
                    {/* El clic sube a la fila; el botón deja usarla con el teclado. */}
                    <Button variant="transparent" size="compact-xs" px={0} aria-pressed={puesto}>
                      {f.nombre}
                    </Button>
                  </Table.Td>
                  <Table.Td>{`${fecha(f.desde)} → ${fecha(f.hasta)} (${dias(f.dias)})`}</Table.Td>
                  <Table.Td>{f.capital === null ? '-' : dinero(f.capital)}</Table.Td>
                  <Table.Td>
                    <Text span inherit fw={700} c={color(f.ganancia)}>
                      {`${f.ganancia < 0 ? '-' : '+'}${dinero(f.ganancia)}${real ? ` (${pct(real.pct)})` : ''}`}
                    </Text>
                  </Table.Td>
                  <Table.Td>{typeof real?.spy === 'number' ? pct(real.spy) : va ? '-' : '…'}</Table.Td>
                  <Table.Td>{`${f.operaciones} (${f.ganadoras}G / ${f.perdedoras}P)`}</Table.Td>
                </Table.Tr>
              );
            })}
          </Table.Tbody>
        </Table>
      </Table.ScrollContainer>
    </>
  );
}
