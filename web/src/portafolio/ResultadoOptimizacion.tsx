import type { ComponentProps, ReactNode } from 'react';
import { Alert, Group, Paper, SimpleGrid, Stack, Text, Tooltip } from '@mantine/core';
import type { OptimizacionResponse, PortafolioResponse } from '../api/tipos';
import { renderAyuda } from '../radar/AyudaMarkdown';
import { TablaRadar } from '../radar/TablaRadar';
import { esVenta, repartoDeAhora, type DatosActivos } from './ahora';
import { AYUDAS, COLS_COMPARACION, columnasPortafolio, fmtDinero, medida, sinDireccionUnica } from './formato';
import { GraficoReparto } from './GraficoReparto';
import { cuantas, lasMismas, tickersConPeso, type Partes } from './partes';
import { comprasSinProponer, seguir, type CompraPropuesta } from './seguimiento';

const pct = (v: number) => `${v >= 0 ? '+' : ''}${v.toFixed(1)} %`;

function Prueba({ p }: { p: NonNullable<OptimizacionResponse['prueba']> }) {
  const [a, b] = [p.optimo.rendimiento, p.iguales.rendimiento];
  const igual = Math.abs(a - b) < 0.05;
  const gana = a > b;
  return (
    <Alert color={igual ? 'gray' : gana ? 'teal' : 'orange'} variant="light" p="xs">
      <Text size="sm">
        🧪 <b>En los {p.dias} días que no vio, {igual ? 'dio lo mismo' : gana ? 'ganó el reparto óptimo' : 'ganó repartir por igual'}:</b>{' '}
        óptimo {pct(a)}, pesos iguales {pct(b)}.
      </Text>
      <Text size="xs" c="dimmed">
        Se optimizó con lo anterior al {p.desde} y se midió después (peor caída: {pct(p.optimo.caida)} y {pct(p.iguales.caida)}). Es más
        fiable que las cifras de arriba, que ya conocían el resultado.
      </Text>
    </Alert>
  );
}

/** Lo que hace falta para decidir o para comprar, pero no para ver un portafolio ya guardado. */
const SOLO_AL_CONSTRUIR = ['Precio', 'Precio al capturar', 'SL', 'TP', 'Riesgo $'];

/** ⚖️ El reparto óptimo y qué mejora. Lo usan el menú de optimizar y sus capturas. `accion` va junto al título.
 * El precio y el Stop son los de `ahora`; `capital`, el del portafolio guardado. */
export function ResultadoOptimizacion({
  r,
  ahora,
  capital = null,
  activos,
  partes = 1,
  seguimiento,
  accion,
  columna,
}: {
  r: OptimizacionResponse;
  ahora: PortafolioResponse | null;
  capital?: number | null;
  activos?: DatosActivos;
  /** En cuántas compras se entra: la tabla enseña lo de cada una. */
  partes?: Partes;
  /** Solo en los guardados: la tabla enseña el total, con lo que ya tienes y qué hacer para llegar a estos pesos. Pinta junto
   * al título lo que se puede hacer con lo que toca comprar o, si no toca nada o no se sabe, con todos sus activos. */
  seguimiento?: (compras: CompraPropuesta[]) => ReactNode;
  accion?: ReactNode;
  /** Columna de más junto al ticker, para cambiar algo de cada activo. */
  columna?: ComponentProps<typeof TablaRadar>['accion'];
}) {
  const n = seguimiento ? 1 : partes;
  const de = (f: { Ticker?: unknown }) => cuantas(n, String(f.Ticker));
  const mismas = lasMismas(n, tickersConPeso(r.filas));
  const porPartes = mismas !== 1;
  const { columnas: todas, filas, total, monto, sinLlegar, sobran } = repartoDeAhora(r, ahora, capital, activos, n);
  // Con la dirección con la que se guardó: el veredicto de ahora puede ser otro.
  const conLado = filas.map((f, i) => ({ ...f, Dirección: esVenta(r.filas[i]) ? 'Venta' : 'Compra' }));
  const conPosiciones = seguimiento && ahora ? seguir(conLado, ahora, monto, partes) : null;
  const compras = conPosiciones?.compras.length ? conPosiciones.compras : ahora ? comprasSinProponer(conLado, ahora, partes) : [];
  const enTabla = conPosiciones?.filas ?? filas;
  // Sin la señal: no decide el reparto. En los guardados, solo el reparto y qué falta: lo demás está en «Registrar compras».
  const fuera = ['Veredicto', 'Confluencia', ...(seguimiento ? SOLO_AL_CONSTRUIR : []), ...(conPosiciones ? ['Acciones'] : [])];
  const columnas = todas.filter((c) => !fuera.includes(c)).flatMap((c) =>
    conPosiciones && c === 'Peso óptimo' ? [c, 'Tienes', 'Qué hacer'] : [c],
  );
  // El gráfico es del portafolio entero, no de una parte.
  const enGrafico = porPartes ? filas.map((f) => ({ ...f, 'Monto $': typeof f['Monto $'] === 'number' ? f['Monto $'] * de(f) : null })) : filas;
  const optimo = r.comparacion[0] ?? {};
  // Si los límites solo dejan un reparto, los demás dan lo mismo: no se repiten.
  const otros = r.comparacion.slice(1).filter((o) => COLS_COMPARACION.some((id) => medida(o, id) !== medida(optimo, id)));
  // Puede ser lo mejor según el objetivo, pero ya no es repartir. En los guardados los pesos no se cambian.
  const casiTodo = seguimiento || r.sin_margen || optimo.Reparto !== '⚖️ Óptimo' || r.filas.length < 2 ? undefined : r.filas.find((f) => Number(f['Peso óptimo']) >= 90);
  return (
    <Stack gap="sm">
      <Group justify="space-between" wrap="wrap">
        <Text fw={600}>⚖️ Cuánto poner en cada activo</Text>
        {seguimiento ? seguimiento(compras) : accion}
      </Group>
      {r.sin_margen ? (
        <Alert color="yellow" variant="light" p="xs">
          <Text size="sm">{r.sin_margen}</Text>
        </Alert>
      ) : null}
      {casiTodo ? (
        <Alert color="yellow" variant="light" p="xs">
          <Text size="sm">
            El objetivo elegido pone {Number(casiTodo['Peso óptimo']) >= 99.95 ? 'todo' : 'casi todo'} en <b>{String(casiTodo.Ticker)}</b>: con estos límites es lo que mejor sale, pero no reparte el
            riesgo. Para que entren más, baja «Peso máx. por activo» o sube «Peso mín. por activo».
          </Text>
        </Alert>
      ) : null}
      <GraficoReparto filas={enGrafico} meses={r.meses} />
      <TablaRadar
        columnas={columnasPortafolio(sinDireccionUnica(columnas, enTabla), porPartes)}
        filas={enTabla}
        avisosTicker={ahora?.resultados}
        umbralEspacioPct={50}
        umbralEspacioAtr={1.5}
        etiqueta="Reparto óptimo"
        accion={columna}
        tickerAlGrafico
      />
      {total ? (
        <Text size="sm">
          {seguimiento ? 'Con todo comprado inviertes' : !porPartes ? 'Comprando esas acciones inviertes' : mismas ? 'En cada parte inviertes' : 'En la primera parte de cada uno inviertes'}{' '}
          <b>{fmtDinero(total.inversion)}</b>
          {seguimiento ? '' : ` de los ${fmtDinero(total.monto)} a repartir`}
          {total.riesgo !== null ? (
            <>
              {' '}
              y, si todas tocan su SL, pierdes <b>{fmtDinero(total.riesgo)}</b>
              {total.pct !== null ? ` (${total.pct.toFixed(2)}% de la cuenta)` : ''}
            </>
          ) : null}
          .{sobran ? ' Las acciones sueltas que faltan, en las últimas partes.' : ''}
        </Text>
      ) : null}
      {sinLlegar.length ? (
        <Alert color="yellow" variant="light" p="xs">
          <Text size="sm">
            No llega para una acción en cada parte de <b>{sinLlegar.join(', ')}</b>: compra las que tocan de una en una, o ponles menos partes.
          </Text>
        </Alert>
      ) : null}
      {ahora && !ahora.gestion_riesgo_activa && !seguimiento ? (
        <Text size="xs" c="dimmed">
          Activa 💼 Gestión de Riesgo para elegir en cuántas partes entrar y ver cuánto dinero, cuántas acciones, SL, TP y riesgo tocan a cada activo.
        </Text>
      ) : null}
      {r.avisos.map((a) => (
        <Alert key={a} color="yellow" variant="light" p="xs">
          <Text size="sm">{renderAyuda(a)}</Text>
        </Alert>
      ))}
      {r.dias ? (
        <>
          <Text fw={600} mt="xs">
            {optimo.Reparto === '⚖️ Óptimo' && !r.sin_margen ? '¿Mejora algo?' : 'Cómo habría ido'}{' '}
            <Text span size="xs" c="dimmed" fw={400}>
              {optimo.Reparto === '⚖️ Óptimo' && !r.sin_margen ? 'Cómo habría ido en' : 'En'} {r.dias} días, del {r.desde} al {r.hasta}
            </Text>
          </Text>
          <SimpleGrid cols={{ base: 2, md: 4 }} role="group" aria-label="Métricas del reparto">
            {COLS_COMPARACION.map((id) => (
              <Tooltip key={id} label={AYUDAS[id]} multiline w={300} withArrow openDelay={300}>
                <Paper withBorder p="xs" radius="md">
                  <Text size="xs" c="dimmed">
                    {id}
                  </Text>
                  <Text fw={700} size="lg">
                    {medida(optimo, id)}
                  </Text>
                  {otros.map((o) => (
                    <Text key={String(o.Reparto)} size="xs" c="dimmed">
                      {String(o.Reparto)}: {medida(o, id)}
                    </Text>
                  ))}
                </Paper>
              </Tooltip>
            ))}
          </SimpleGrid>
          {r.prueba ? <Prueba p={r.prueba} /> : null}
        </>
      ) : null}
    </Stack>
  );
}
