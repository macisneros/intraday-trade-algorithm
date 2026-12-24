import { Box, Group, Text, Tooltip } from '@mantine/core';
import type { RadiografiaPortafolio } from '../api/tipos';
import { tinte } from './mapa';

const NARANJA = '#e76624';
const AZUL = '#338ced';
/** Naranja si se mueven a la vez, azul si van al revés. */
const fondo = (v: number) => tinte(v >= 0 ? NARANJA : AZUL, Math.round(6 + Math.abs(v) * 74));
const frase = (v: number) =>
  Math.abs(v) < 0.2 ? 'casi nada que ver' : v < 0 ? 'suelen ir al revés' : v < 0.5 ? 'se parecen un poco' : v < 0.7 ? 'se parecen bastante' : 'casi la misma apuesta';

/** Cuánto se parece cada pareja de activos, una sola vez: media tabla y sin la diagonal. */
export function MapaCorrelaciones({ c }: { c: RadiografiaPortafolio['correlaciones'] }) {
  const n = c.tickers.length;
  if (n < 2) return null;
  const columnas = c.tickers.slice(0, -1);
  return (
    <div>
      <Group justify="space-between" gap="sm" wrap="wrap" mb={8}>
        <Tooltip label="Cuánto se mueven a la vez: 1 es igual, 0 nada que ver y -1 al revés. Los parecidos salen juntos." multiline w={300} withArrow openDelay={300}>
          <Text size="sm" fw={600} w="fit-content">
            Qué activos se mueven igual
          </Text>
        </Tooltip>
        <Group gap={8} wrap="nowrap">
          <Text size="xs" c="dimmed">
            Al revés
          </Text>
          <Box w={140} h={8} style={{ borderRadius: 4, background: `linear-gradient(90deg, ${fondo(-1)}, ${fondo(0)}, ${fondo(1)})` }} />
          <Text size="xs" c="dimmed">
            Igual
          </Text>
        </Group>
      </Group>
      <Box style={{ overflowX: 'auto' }}>
        <table aria-label="Correlaciones entre activos" style={{ width: '100%', tableLayout: 'fixed', borderCollapse: 'separate', borderSpacing: 3, minWidth: 64 + columnas.length * 52 }}>
          <tbody>
            {c.tickers.slice(1).map((t, k) => (
              <tr key={t}>
                <th scope="row" style={{ width: 64, textAlign: 'left', fontSize: 13, fontWeight: 600 }}>
                  {t}
                </th>
                {columnas.map((otro, j) =>
                  j <= k ? (
                    <td
                      key={otro}
                      title={`${t} y ${otro}: ${c.valores[k + 1][j].toFixed(2)}, ${frase(c.valores[k + 1][j])}`}
                      style={{ background: fondo(c.valores[k + 1][j]), textAlign: 'center', fontSize: 13, fontWeight: 600, height: 36, borderRadius: 6 }}
                    >
                      {c.valores[k + 1][j].toFixed(2)}
                    </td>
                  ) : (
                    <td key={otro} />
                  ),
                )}
              </tr>
            ))}
            <tr>
              <td />
              {columnas.map((t) => (
                <th key={t} scope="col" title={`Correlación de cada activo con ${t}`} style={{ textAlign: 'center', fontSize: 13, fontWeight: 600, paddingTop: 4 }}>
                  {t}
                </th>
              ))}
            </tr>
          </tbody>
        </table>
      </Box>
    </div>
  );
}
