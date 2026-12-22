import { Fragment, memo, useMemo, useState, type ReactNode } from 'react';
import { Button, Group, Pagination, Select, Table, Text, Tooltip, UnstyledButton } from '@mantine/core';
import type { ColumnaRadar, FilaRadar } from '../api/tipos';
import { MARCOS_FANTASMA } from '../grafico/formato';
import { renderAyuda } from './AyudaMarkdown';
import { senalMasProbable } from './barridoTabla';
import { CeldaBarrido } from './CeldaBarrido';
import { estiloCelda, formatearCelda, ordenarFilas, type DireccionOrden } from './formato';
import { useBarridoTabla } from './useBarridoTabla';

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
  /** 📏 Botón de barrido propio de esta tabla: marco de las filas y clave que cambia con los ajustes o el Replay. */
  barrido?: { marco: string; clave: string };
  /** Pie opcional que recibe las filas visibles en la página actual y todas las filas ordenadas. */
  pieTabla?: (visibles: FilaRadar[], ordenadas: FilaRadar[]) => ReactNode;
}

const AYUDA_BARRIDO =
  '📏 La señal más probable de cada activo si la vela en curso cerrara a otro precio: a qué precio tendría que cerrar y ' +
  'con qué probabilidad 🎲 (según lo que se movieron tus activos a esa hora). Es la probabilidad de que salga la señal, ' +
  '**no de que ganes**, y no adivina la dirección. Color relleno: 70 % o más; a medias: de 30 % a 70 %; solo el borde: menos de 30 %. Pasa el cursor para ver todos los tramos; pulsa una celda para abrir su barrido en ' +
  '4️⃣ Gráfico, y esta cabecera para ordenar las filas a la vista. Se atenúa cuando la vela cierra.';
// Yahoo tarda unos 5 s aunque sean pocos activos; después, el cálculo repartido entre procesos.
const segundosBarrido = (n: number) => Math.round(5 + n * 0.3);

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
  barrido,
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

  const conBarrido = Boolean(barrido && MARCOS_FANTASMA.includes(barrido.marco));
  const bar = useBarridoTabla(barrido?.marco ?? '', barrido?.clave ?? '');
  const [ordenBarrido, setOrdenBarrido] = useState<DireccionOrden | null>(null);
  const verColumna = conBarrido && bar.hay;
  const tickerDe = (f: FilaRadar) => String(f.Ticker ?? '').toUpperCase();
  // Dentro de la página: ordenar todo cambiaría qué activos están a la vista, y los demás no se barrieron.
  const enPantalla = useMemo(() => {
    if (!verColumna || !ordenBarrido) return visibles;
    const valor = (f: FilaRadar) => {
      const r = bar.de(tickerDe(f));
      return r ? (senalMasProbable(r.a)?.prob ?? 0) : -1;
    };
    return [...visibles].sort((a, b) => (ordenBarrido === 'desc' ? valor(b) - valor(a) : valor(a) - valor(b)));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [visibles, verColumna, ordenBarrido, bar.de]);
  // Junto al veredicto, para compararlos de un vistazo.
  const posVeredicto = columnas.findIndex((c) => c.id === 'Veredicto');
  const trasColumna = posVeredicto >= 0 ? posVeredicto : columnas.length - 1;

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
      {conBarrido ? (
        <Group gap="xs" mb={6} wrap="wrap">
          <Tooltip
            label="Prueba, en cada activo a la vista de esta tabla, a qué precio tendría que cerrar la vela en curso para dar otra señal, y con qué probabilidad."
            multiline
            w={280}
            withArrow
            openDelay={300}
          >
            <Button size="compact-xs" variant="light" color="violet" loading={bar.cargando} onClick={() => void bar.barrer(visibles.map(tickerDe).filter(Boolean))}>
              📏 Barrer {visibles.length} {visibles.length === 1 ? 'activo' : 'activos'}
            </Button>
          </Tooltip>
          <Text size="xs" c={bar.error ? 'orange' : 'dimmed'}>
            {bar.error ?? (bar.cargando ? `Calculando… unos ${segundosBarrido(visibles.length)} s` : bar.info)}
          </Text>
        </Group>
      ) : null}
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
              {columnas.map((c, ic) => {
                const flecha = !deshabilitarOrdenCabecera && orden.col === c.id ? (orden.dir === 'desc' ? ' ↓' : ' ↑') : '';
                return (
                  <Fragment key={c.id}>
                  <Table.Th className={c.id === 'Ticker' ? 'col-fija' : undefined}>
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
                  {verColumna && ic === trasColumna ? (
                    <Table.Th>
                      <Tooltip label={renderAyuda(AYUDA_BARRIDO)} multiline w={320} withArrow openDelay={250} events={{ hover: true, focus: true, touch: true }}>
                        <UnstyledButton
                          className="th-orden"
                          onClick={() => setOrdenBarrido((o) => (o === null ? 'desc' : o === 'desc' ? 'asc' : null))}
                        >
                          📏 Si la vela cierra en…{ordenBarrido === 'desc' ? ' ↓' : ordenBarrido === 'asc' ? ' ↑' : ''}
                        </UnstyledButton>
                      </Tooltip>
                    </Table.Th>
                  ) : null}
                  </Fragment>
                );
              })}
            </Table.Tr>
          </Table.Thead>
          <Table.Tbody>
            {enPantalla.map((fila, i) => (
              <Table.Tr key={`${String(fila.Ticker)}-${i}`} style={atenuarFila?.(fila) ? { opacity: 0.45 } : undefined}>
                {columnas.map((c, ic) => (
                  <Fragment key={c.id}>
                  <Table.Td
                    className={c.id === 'Ticker' ? 'col-fija' : undefined}
                    style={estiloCelda(c.id, fila[c.id], umbralEspacioPct, umbralEspacioAtr)}
                  >
                    {formatearCelda(fila[c.id], c.formato)}
                  </Table.Td>
                  {verColumna && ic === trasColumna ? (
                    <Table.Td>
                      <CeldaBarrido res={bar.de(tickerDe(fila))} />
                    </Table.Td>
                  ) : null}
                  </Fragment>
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
