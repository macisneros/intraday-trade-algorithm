import { memo, useMemo, useState, type ReactNode } from 'react';
import { Group, Pagination, Select, Table, Text, Tooltip, UnstyledButton } from '@mantine/core';
import type { ColumnaRadar, FilaRadar } from '../api/tipos';
import { renderAyuda } from './AyudaMarkdown';
import { estiloCelda, formatearCelda, ordenarFilas, type DireccionOrden } from './formato';

interface Props {
  columnas: ColumnaRadar[];
  filas: FilaRadar[];
  umbralEspacioPct: number;
  umbralEspacioAtr: number;
  paginar?: boolean;
  etiqueta: string;
  /** Orden controlado desde fuera (p. ej. para ordenar dos tablas a la vez). */
  orden?: { col: string | null; dir: DireccionOrden };
  onOrden?: (orden: { col: string | null; dir: DireccionOrden }) => void;
  /** Cuando MenuTabla controla el orden multinivel, bloquea el clic en cabecera (igual que Streamlit). */
  deshabilitarOrdenCabecera?: boolean;
  /** Filas que se ven atenuadas (p. ej. mientras se recalculan). */
  atenuarFila?: (fila: FilaRadar) => boolean;
  /** Pie opcional que recibe las filas visibles en la página actual y todas las filas ordenadas. */
  pieTabla?: (visibles: FilaRadar[], ordenadas: FilaRadar[]) => ReactNode;
}

const TAMANOS_PAGINA = ['10', '25', '50', 'Todos'];

function clavePaginacion(etiqueta: string): string {
  return `warren.pag.${etiqueta.trim().toLowerCase()}`;
}

function leerTamanoGuardado(etiqueta: string): string {
  try {
    const v = window.localStorage.getItem(clavePaginacion(etiqueta));
    if (v && TAMANOS_PAGINA.includes(v)) return v;
  } catch {
    // Entornos sin almacenamiento local.
  }
  return '25';
}

export const TablaRadar = memo(function TablaRadar({
  columnas,
  filas,
  umbralEspacioPct,
  umbralEspacioAtr,
  paginar = false,
  etiqueta,
  orden: ordenExterno,
  onOrden,
  deshabilitarOrdenCabecera = false,
  atenuarFila,
  pieTabla,
}: Props) {
  const [ordenInterno, setOrdenInterno] = useState<{ col: string | null; dir: DireccionOrden }>({ col: null, dir: 'desc' });
  const orden = ordenExterno ?? ordenInterno;
  const [pagina, setPagina] = useState(1);
  const [tamano, setTamano] = useState<string>(() => leerTamanoGuardado(etiqueta));

  const cambiarTamano = (nuevo: string) => {
    setTamano(nuevo);
    setPagina(1);
    try {
      window.localStorage.setItem(clavePaginacion(etiqueta), nuevo);
    } catch {
      // Ignorado.
    }
  };

  // Con orden externo o MenuTabla, las filas ya llegan ordenadas desde fuera.
  const ordenadas = useMemo(
    () => (ordenExterno || deshabilitarOrdenCabecera ? filas : ordenarFilas(filas, orden.col, orden.dir)),
    [filas, orden, ordenExterno, deshabilitarOrdenCabecera],
  );
  const porPagina = tamano === 'Todos' ? Math.max(1, ordenadas.length) : Number(tamano);
  const totalPaginas = paginar ? Math.max(1, Math.ceil(ordenadas.length / porPagina)) : 1;
  const paginaSegura = Math.min(pagina, totalPaginas);
  const visibles = paginar ? ordenadas.slice((paginaSegura - 1) * porPagina, paginaSegura * porPagina) : ordenadas;

  const alternarOrden = (col: string) => {
    if (deshabilitarOrdenCabecera) return;
    const nuevo: { col: string | null; dir: DireccionOrden } =
      orden.col !== col ? { col, dir: 'desc' } : orden.dir === 'desc' ? { col, dir: 'asc' } : { col: null, dir: 'desc' };
    if (onOrden) onOrden(nuevo);
    else setOrdenInterno(nuevo);
    setPagina(1);
  };

  return (
    <div>
      <Table.ScrollContainer minWidth={900} type="native">
        <Table
          striped
          highlightOnHover
          withTableBorder
          withColumnBorders
          stickyHeader
          fz="xs"
          className="tabla-radar"
          aria-label={etiqueta}
        >
          <Table.Thead>
            <Table.Tr>
              {columnas.map((c) => {
                const flecha = !deshabilitarOrdenCabecera && orden.col === c.id ? (orden.dir === 'desc' ? ' ↓' : ' ↑') : '';
                return (
                  <Table.Th key={c.id} className={c.id === 'Ticker' ? 'col-fija' : undefined}>
                    <Tooltip
                      label={renderAyuda(c.ayuda || c.etiqueta)}
                      multiline
                      w={320}
                      withArrow
                      openDelay={250}
                      events={{ hover: true, focus: true, touch: true }}
                    >
                      {deshabilitarOrdenCabecera ? (
                        <span className="th-orden" style={{ cursor: 'default' }}>
                          {c.etiqueta}
                        </span>
                      ) : (
                        <UnstyledButton onClick={() => alternarOrden(c.id)} className="th-orden">
                          {c.etiqueta}
                          {flecha}
                        </UnstyledButton>
                      )}
                    </Tooltip>
                  </Table.Th>
                );
              })}
            </Table.Tr>
          </Table.Thead>
          <Table.Tbody>
            {visibles.map((fila, i) => (
              <Table.Tr key={`${String(fila.Ticker)}-${i}`} style={atenuarFila?.(fila) ? { opacity: 0.45 } : undefined}>
                {columnas.map((c) => (
                  <Table.Td
                    key={c.id}
                    className={c.id === 'Ticker' ? 'col-fija' : undefined}
                    style={estiloCelda(c.id, fila[c.id], umbralEspacioPct, umbralEspacioAtr)}
                  >
                    {formatearCelda(fila[c.id], c.formato)}
                  </Table.Td>
                ))}
              </Table.Tr>
            ))}
          </Table.Tbody>
        </Table>
      </Table.ScrollContainer>
      {paginar && ordenadas.length > 10 && (
        <Group justify="space-between" mt="xs">
          <Text size="xs" c="dimmed">
            {ordenadas.length} activos
          </Text>
          <Group gap="xs">
            {totalPaginas > 1 && (
              <Pagination size="sm" total={totalPaginas} value={paginaSegura} onChange={setPagina} />
            )}
            <Select
              size="xs"
              w={100}
              data={TAMANOS_PAGINA}
              value={tamano}
              onChange={(v) => cambiarTamano(v ?? '25')}
              aria-label="Activos por página"
              allowDeselect={false}
            />
          </Group>
        </Group>
      )}
      {pieTabla ? pieTabla(visibles, ordenadas) : null}
    </div>
  );
});
