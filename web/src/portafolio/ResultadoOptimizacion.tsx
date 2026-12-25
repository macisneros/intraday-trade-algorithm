import type { ComponentProps, ReactNode } from 'react';
import { Alert, Group, Paper, SimpleGrid, Stack, Text, Tooltip } from '@mantine/core';
import type { OptimizacionResponse, PortafolioResponse } from '../api/tipos';
import { renderAyuda } from '../radar/AyudaMarkdown';
import { TablaRadar } from '../radar/TablaRadar';
import { esVenta, repartoDeAhora, type DatosActivos } from './ahora';
import { AYUDAS, COLS_COMPARACION, columnasPortafolio, fmtDinero, medida, sinDireccionUnica } from './formato';
import { GraficoReparto } from './GraficoReparto';
import type { Partes } from './partes';
import { comprasSinProponer, opcionesPartes, seguir, type CompraPropuesta, type OpcionesPartes, type Seguimiento } from './seguimiento';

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

/** Son de cada compra, no del reparto: se ven en «Registrar compras». */
const DE_CADA_COMPRA = ['Precio', 'Precio al capturar', 'SL', 'TP', 'Riesgo $'];

/** ⚖️ El reparto óptimo y qué mejora. Lo usan el menú de optimizar y sus capturas. `accion` va junto al título.
 * El precio y el Stop son los de `ahora`; `capital`, el dinero que se reparte. */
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
  /** En cuántas compras se entra en cada activo de un guardado: cuenta para «Qué hacer». */
  partes?: Partes;
  /** Solo en los guardados: la tabla enseña el total, con lo que ya tienes y qué hacer para llegar a estos pesos. Pinta junto
   * al título lo que se puede hacer con lo que toca comprar o, si no se sabe cuánto, con todos sus activos; con todo comprado, nada. `suyo`: cómo va el portafolio, null si no se sabe. */
  seguimiento?: (compras: CompraPropuesta[], suyo: Seguimiento | null) => ReactNode;
  accion?: ReactNode;
  /** Columna de más, para cambiar algo de cada activo. `opciones`: las formas de contar unas partes nuevas. */
  columna?: (opciones: (ticker: string, n: number) => OpcionesPartes | null) => NonNullable<ComponentProps<typeof TablaRadar>['accion']>;
}) {
  const { columnas: todas, filas, total, monto } = repartoDeAhora(r, ahora, capital, activos);
  // Con la dirección con la que se guardó: el veredicto de ahora puede ser otro.
  const conLado = filas.map((f, i) => ({ ...f, Dirección: esVenta(r.filas[i]) ? 'Venta' : 'Compra' }));
  const conPosiciones = seguimiento && ahora ? seguir(conLado, ahora, monto, partes) : null;
  const compras = conPosiciones?.completo ? [] : conPosiciones?.compras.length ? conPosiciones.compras : ahora ? comprasSinProponer(conLado, ahora, partes) : [];
  const enTabla = conPosiciones?.filas ?? filas;
  const deMas = columna?.((t, n) => (conPosiciones && ahora ? opcionesPartes(conLado, ahora, monto, partes, t, n) : null));
  // Sin la señal, que no decide el reparto. Al construir, el dinero de cada uno ya está junto al gráfico. Las acciones solo si no hay otro sitio donde verlas: un guardado sin datos de ahora.
  const fuera = ['Veredicto', 'Confluencia', ...DE_CADA_COMPRA, ...(seguimiento ? [] : ['Monto $']), ...(!seguimiento || conPosiciones ? ['Acciones'] : [])];
  // Lo que quieres tener, lo que tienes y lo que falta; detrás, los datos de cada activo.
  const columnas = todas.filter((c) => !fuera.includes(c)).flatMap((c) =>
    conPosiciones && c === (todas.includes('Monto $') ? 'Monto $' : 'Peso óptimo') ? [c, 'Tienes', 'Qué hacer'] : [c],
  );
  const optimo = r.comparacion[0] ?? {};
  // Si los límites solo dejan un reparto, los demás dan lo mismo: no se repiten.
  const otros = r.comparacion.slice(1).filter((o) => COLS_COMPARACION.some((id) => medida(o, id) !== medida(optimo, id)));
  // Puede ser lo mejor según el objetivo, pero ya no es repartir. En los guardados los pesos no se cambian.
  const casiTodo = seguimiento || r.sin_margen || optimo.Reparto !== '⚖️ Óptimo' || r.filas.length < 2 ? undefined : r.filas.find((f) => Number(f['Peso óptimo']) >= 90);
  return (
    <Stack gap="sm">
      <Group justify="space-between" wrap="wrap">
        <Text fw={600}>⚖️ Cuánto poner en cada activo</Text>
        {seguimiento ? seguimiento(compras, conPosiciones) : accion}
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
      <GraficoReparto filas={filas} meses={r.meses} />
      <TablaRadar
        columnas={columnasPortafolio(sinDireccionUnica(columnas, enTabla))}
        filas={enTabla}
        avisosTicker={ahora?.resultados}
        umbralEspacioPct={50}
        umbralEspacioAtr={1.5}
        etiqueta="Reparto óptimo"
        // Donde toca vender no hay partes que elegir.
        accion={deMas && conPosiciones ? { ...deMas, celda: (t) => (conPosiciones.pasados.includes(t) ? '-' : deMas.celda(t)) } : deMas}
        tickerAlGrafico
      />
      {total ? (
        <Text size="sm">
          {seguimiento ? 'Al completarlo tendrás invertidos' : 'En total inviertes'}{' '}
          <b>{fmtDinero(total.inversion)}</b>
          {seguimiento ? '' : ` de los ${fmtDinero(total.monto)} a repartir`}
          {total.riesgo !== null ? (
            <>
              {' '}
              y, si todas tocan su SL, pierdes <b>{fmtDinero(total.riesgo)}</b>
              {total.pct !== null ? ` (${total.pct.toFixed(2)}% de la cuenta)` : ''}
            </>
          ) : null}
          .
        </Text>
      ) : null}
      {conPosiciones?.deMas ? (
        <Text size="sm" c="yellow">
          Has puesto <b>{fmtDinero(conPosiciones.deMas)}</b> más que el capital de este portafolio ({fmtDinero(monto)}). Si es a propósito, súbelo arriba con ✏️.
        </Text>
      ) : null}
      {conPosiciones?.noCabe && !conPosiciones.deMas ? (
        <Text size="sm" c="yellow">
          Las compras están ajustadas a los <b>{fmtDinero(conPosiciones.libre)}</b> que le quedan por invertir a este portafolio; para llegar a todos los pesos harían falta <b>{fmtDinero(conPosiciones.noCabe)}</b>.{' '}
          {conPosiciones.vender.length ? `Cuando vendas lo que sobra de ${conPosiciones.vender.join(', ')} y lo apuntes en Posiciones, subirán solas.` : 'Si quieres llegar, sube su capital arriba con ✏️.'}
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
