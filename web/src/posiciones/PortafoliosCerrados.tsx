import { Fragment, lazy, Suspense, useCallback, useEffect, useMemo, useState } from 'react';
import { ActionIcon, Alert, Button, Group, Loader, Pagination, Select, Table, Text, Tooltip } from '@mantine/core';
import { obtenerComoVa } from '../api/cliente';
import type { ComoVa, PortafolioCerrado } from '../api/tipos';
import { avisarPosicionesCambiadas } from '../basico/recargaSenales';
import { BorrarPortafolio } from '../portafolio/BorrarPortafolio';
import { CerrarPortafolio } from '../portafolio/CerrarPortafolio';
import { MenuTabla } from '../tablas/MenuTabla';
import { aplicarFiltrosYOrden } from '../tablas/motorFiltros';
import { useEstadoMenuTabla } from '../tablas/useEstadoMenuTabla';
import { usePagina } from '../util/usePagina';
import { esListaTextos, usePersistente } from '../util/usePersistente';

// Trae el reparto y sus gráficos: solo al abrir uno.
const DetalleCerrado = lazy(() => import('../portafolio/DetalleCerrado'));

const COLUMNAS: [string, string][] = [
  [
    'Portafolio',
    'Portafolios guardados que diste por cerrados. Las tarjetas, el análisis y la curva de encima son solo del que está en azul: pulsa otro para ver los suyos. La flecha abre su reparto y su detalle.',
  ],
  ['Duró', 'Desde tu primera compra hasta tu última venta. Si ya no tiene operaciones en el Diario, el día en que lo cerraste.'],
  ['Capital', 'El dinero con el que trabajaba el portafolio.'],
  [
    'Ganancia',
    'Lo que ganaste o perdiste con todas sus ventas, y qué % es de su capital. Ya está contado en la Ganancia Neta del Diario: aquí solo se junta.',
  ],
  ['SPY', 'Lo que habría dado el mismo dinero en el SPY, en las mismas fechas.'],
  ['Operaciones', 'Posiciones que cerraste en él: G = ganadoras, P = perdedoras. Una vendida por partes cuenta como una sola.'],
  ['Opciones', '↩️ Reabrirlo, y vuelve a Portafolio, donde puedes cambiarlo · 🗑️ Eliminarlo. Sus operaciones no se borran del Diario.'],
];
// Lo que sirve para buscar o comparar portafolios; el capital y las operaciones se ven, pero no están en el menú.
const EN_EL_MENU = [
  { id: 'nombre', etiqueta: 'Portafolio' },
  { id: 'hasta', etiqueta: 'Terminó' },
  { id: 'dias', etiqueta: 'Duró (días)' },
  { id: 'ganancia', etiqueta: 'Ganancia ($)' },
  { id: 'pct', etiqueta: 'Ganancia (%)' },
  { id: 'ventaja', etiqueta: 'Diferencia con el SPY (%)' },
];
const DE_COMO_VA = ['pct', 'ventaja'];
const TAMANOS = ['5', '10', '25', '50'];
const esTamano = (v: unknown): v is string => TAMANOS.includes(v as string);
const fecha = (iso: string) => `${iso.slice(8, 10)}/${iso.slice(5, 7)}/${iso.slice(2, 4)}`;
const pct = (v: number) => `${v > -0.05 ? '+' : '-'}${Math.abs(v).toFixed(1)} %`;
const dinero = (v: number) => `$${Math.abs(v).toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
const color = (v: number) => (Math.abs(v) < 0.005 ? undefined : v > 0 ? 'teal.4' : 'red.4');
const dias = (n: number) => (n === 0 ? 'el mismo día' : n === 1 ? '1 día' : `${n} días`);

/** 🏁 El histórico de portafolios: los ya cerrados, uno por fila, que solo están aquí. Los % son los mismos que enseña Portafolio (`como-va`). */
export function PortafoliosCerrados({
  filas,
  elegido,
  gestionActiva,
  sinTitulo = false,
  onElegir,
}: {
  filas: PortafolioCerrado[];
  elegido: string;
  gestionActiva: boolean;
  /** Con el selector de encima, que ya lo dice. */
  sinTitulo?: boolean;
  onElegir: (id: string) => void;
}) {
  const [abiertos, setAbiertos] = usePersistente('warren.posiciones.cerrados_abiertos', [], esListaTextos);
  const [va, setVa] = useState<Record<string, ComoVa> | null>(null);
  // Se vuelve a pedir si entra o sale alguno, o si se corrige una de sus ventas.
  const clave = filas.map((f) => `${f.id}:${f.ganancia}:${f.capital}`).join('|');
  useEffect(() => {
    if (!clave) return;
    const ctrl = new AbortController();
    obtenerComoVa(
      clave.split('|').map((x) => x.split(':')[0]),
      ctrl.signal,
    )
      .then((r) => !ctrl.signal.aborted && setVa(r))
      .catch(() => !ctrl.signal.aborted && setVa({}));
    return () => ctrl.abort();
  }, [clave]);
  const [menu, setMenu] = useEstadoMenuTabla('portafolios_cerrados');
  const [pagina, setPagina] = usePagina('portafolios_cerrados');
  const [tamano, setTamano] = usePersistente('warren.pag.portafolios_cerrados', '10', esTamano);
  const valor = useCallback(
    (f: PortafolioCerrado, col: string) => {
      const real = va?.[f.id]?.real;
      if (col === 'pct') return real?.pct ?? null;
      if (col === 'ventaja') return typeof real?.spy === 'number' ? real.pct - real.spy : null;
      return f[col as keyof PortafolioCerrado];
    },
    [va],
  );
  // El % y el SPY llegan después: hasta entonces no se sabe cuáles cumplen.
  const esperando = va === null && [...menu.flt, ...menu.ord].some((r) => DE_COMO_VA.includes(r.col));
  const vista = useMemo(() => (esperando ? [] : aplicarFiltrosYOrden(filas, menu, valor)), [esperando, filas, menu, valor]);
  const paginas = Math.max(1, Math.ceil(vista.length / Number(tamano)));
  const pag = Math.min(pagina, paginas);
  const enPagina = vista.slice((pag - 1) * Number(tamano), pag * Number(tamano));
  // Si un filtro esconde el elegido, pasa a serlo el primero que se ve: lo de encima es siempre de uno de la tabla.
  const otro = elegido && !vista.some((f) => f.id === elegido) ? vista[0]?.id : undefined;
  useEffect(() => {
    if (otro) onElegir(otro);
  }, [otro, onElegir]);
  if (!filas.length) return null;
  return (
    <>
      {sinTitulo ? null : (
        <Text fw={700} size="sm">
          🏁 Portafolios cerrados
        </Text>
      )}
      <MenuTabla
        tablaKey="portafolios_cerrados"
        columnas={EN_EL_MENU}
        filas={filas}
        obtenerValor={valor}
        estado={menu}
        onChange={(m) => {
          setMenu(m);
          setPagina(1);
        }}
      />
      {esperando ? <Loader size="xs" /> : null}
      {!esperando && !vista.length ? <Alert variant="light">Ningún portafolio cerrado cumple los filtros de columna actuales.</Alert> : null}
      {enPagina.length ? (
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
              {enPagina.map((f) => {
                const real = va?.[f.id]?.real;
                const puesto = f.id === elegido;
                const abierto = abiertos.includes(f.id);
                // También sin operaciones: sus tarjetas salen a cero.
                const elegir = () => onElegir(f.id);
                return (
                  <Fragment key={f.id}>
                    <Table.Tr onClick={elegir} style={{ cursor: 'pointer' }} bg={puesto ? 'var(--mantine-color-blue-light)' : undefined}>
                      <Table.Td>
                        <Group gap={6} wrap="nowrap">
                          <ActionIcon
                            variant="subtle"
                            color="gray"
                            size="sm"
                            aria-expanded={abierto}
                            aria-label={`${abierto ? 'Ocultar' : 'Ver'} el detalle de ${f.nombre}`}
                            onClick={(e) => {
                              e.stopPropagation();
                              setAbiertos(abierto ? abiertos.filter((x) => x !== f.id) : [...abiertos, f.id]);
                            }}
                          >
                            {abierto ? '▾' : '▸'}
                          </ActionIcon>
                          {/* El clic sube a la fila; el botón deja usarla con el teclado. */}
                          <Button variant="transparent" size="compact-xs" px={0} aria-pressed={puesto}>
                            {f.nombre}
                          </Button>
                        </Group>
                      </Table.Td>
                      <Table.Td>{f.desde && f.dias !== null ? `${fecha(f.desde)} → ${fecha(f.hasta)} (${dias(f.dias)})` : fecha(f.hasta)}</Table.Td>
                      <Table.Td>{f.capital === null ? '-' : dinero(f.capital)}</Table.Td>
                      <Table.Td>
                        {f.ganancia === null ? (
                          '-'
                        ) : (
                          <Text span inherit fw={700} c={color(f.ganancia)}>
                            {`${f.ganancia < 0 ? '-' : '+'}${dinero(f.ganancia)}${real ? ` (${pct(real.pct)})` : ''}`}
                          </Text>
                        )}
                      </Table.Td>
                      <Table.Td>{typeof real?.spy === 'number' ? pct(real.spy) : va ? '-' : '…'}</Table.Td>
                      <Table.Td>{f.operaciones ? `${f.operaciones} (${f.ganadoras}G / ${f.perdedoras}P)` : '-'}</Table.Td>
                      {/* También lo que se pulsa en sus ventanas de confirmación llega hasta aquí: que no elija la fila. */}
                      <Table.Td onClick={(e) => e.stopPropagation()} style={{ cursor: 'default' }}>
                        <Group gap={0} wrap="nowrap">
                          <CerrarPortafolio c={f} />
                          <BorrarPortafolio c={f} conPosiciones={f.operaciones > 0} onEliminado={avisarPosicionesCambiadas} />
                        </Group>
                      </Table.Td>
                    </Table.Tr>
                    {abierto ? (
                      <Table.Tr>
                        <Table.Td colSpan={COLUMNAS.length} style={{ whiteSpace: 'normal' }}>
                          <Suspense fallback={<Loader size="xs" />}>
                            <DetalleCerrado id={f.id} va={va?.[f.id]} gestionActiva={gestionActiva} />
                          </Suspense>
                        </Table.Td>
                      </Table.Tr>
                    ) : null}
                  </Fragment>
                );
              })}
            </Table.Tbody>
          </Table>
        </Table.ScrollContainer>
      ) : null}
      <Group justify="flex-end" gap="xs">
        <Text size="xs" c="dimmed">
          {vista.length < filas.length && !esperando ? `${vista.length} de ` : ''}
          {filas.length} {filas.length === 1 ? 'portafolio' : 'portafolios'}
        </Text>
        {paginas > 1 ? <Pagination size="sm" total={paginas} value={pag} onChange={setPagina} /> : null}
        <Select
          size="xs"
          w={80}
          data={TAMANOS}
          value={tamano}
          onChange={(v) => {
            setTamano(v ?? '10');
            setPagina(1);
          }}
          aria-label="Portafolios por página"
          allowDeselect={false}
        />
      </Group>
    </>
  );
}
