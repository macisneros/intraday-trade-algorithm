import { Fragment, memo, useEffect, useMemo, useState, type ReactNode } from 'react';
import { createPortal } from 'react-dom';
import { Button, Group, Pagination, Select, Table, Text, Tooltip, UnstyledButton } from '@mantine/core';
import type { ColumnaRadar, FilaRadar } from '../api/tipos';
import { verActivoEnGrafico } from '../grafico/pedirActivo';
import { renderAyuda } from './AyudaMarkdown';
import { senalMasProbable } from './barridoTabla';
import { CeldaBarrido } from './CeldaBarrido';
import { estiloCelda, celdaDe, ordenarFilas, type DireccionOrden } from './formato';
import { clavePaginacion, leerTamanoGuardado, TAMANOS_PAGINA } from './paginacion';
import { useBarridoTabla } from './useBarridoTabla';
import { usePagina } from '../util/usePagina';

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
  /** 📏 Botón de barrido propio de esta tabla: marco de las filas y clave que cambia con los ajustes. En ⏪ Replay
   * no se puede barrer: la vela ya no se mueve. */
  barrido?: { marco: string; clave: string; enReplay?: boolean };
  /** Otro botón junto al de barrer, y lo que va debajo de los dos, encima de la tabla. */
  junto?: ReactNode;
  encima?: ReactNode;
  /** Dónde van los botones de barrer y `junto`, si no es encima de la tabla (null: ese sitio aún no se ha pintado). */
  ranura?: HTMLElement | null;
  /** Pie opcional que recibe las filas visibles en la página actual y todas las filas ordenadas. */
  pieTabla?: (visibles: FilaRadar[], ordenadas: FilaRadar[]) => ReactNode;
  /** Avisa de los activos de la página a la vista cada vez que cambian. */
  onVisibles?: (tickers: string[]) => void;
  /** ⚠️ junto al ticker, con este texto al pasar el cursor. */
  avisosTicker?: Record<string, string>;
  /** El nombre del activo se puede pulsar y lo abre en el Gráfico. */
  tickerAlGrafico?: boolean;
  /** Algo más que explicar en la ayuda de la cabecera «Ticker» (p. ej. lo que hace la ⭐). */
  ayudaTicker?: string;
  /** Columna junto al ticker («Acción» si no dice otra cosa), con lo que se puede hacer en cada fila. `tras`: la
   * columna detrás de la que va, si está. */
  /** `ajustada`: la columna no ocupa más de lo que necesita su contenido (el espacio de sobra va a las demás). */
  accion?: { titulo?: string; ayuda: string; tras?: string; ajustada?: boolean; celda: (ticker: string) => ReactNode };
  /** Algo más dentro de una celda, detrás de su valor. */
  enCelda?: (columna: string, ticker: string) => ReactNode;
  /** Lo que dice el valor de una celda al pasar el cursor; null, nada. */
  globo?: (columna: string, fila: FilaRadar) => string | null;
  /** Lo que se enseña en una celda en vez de su valor (que sigue siendo con el que se ordena y se filtra); null, su valor. */
  textoCelda?: (columna: string, fila: FilaRadar) => ReactNode | null;
  /** El valor de una celda se puede pulsar y hace eso (`titulo`: lo que hace); null, no. */
  alPulsar?: (columna: string, fila: FilaRadar) => { titulo: string; hacer: () => void } | null;
}

const AYUDA_BARRIDO =
  '📏 La señal más probable de cada activo si la vela en curso cerrara a otro precio: a qué precio tendría que cerrar y ' +
  'con qué probabilidad 🎲 (según lo que se movieron tus activos a esa hora). Es la probabilidad de que salga la señal, ' +
  '**no de que ganes**, y no adivina la dirección. Color relleno: 70 % o más; a medias: de 30 % a 70 %; solo el borde: menos de 30 %. Pasa el cursor para ver todos los tramos; pulsa una celda para abrir su barrido en ' +
  'Gráfico, y esta cabecera para ordenar las filas a la vista. Se atenúa cuando la vela cierra.';
// Yahoo tarda unos 5 s aunque sean pocos activos; después, el cálculo repartido entre procesos.
const segundosBarrido = (n: number) => Math.round(5 + n * 0.3);

/** Una columna tan ancha como su contenido, sin partirlo. */
const AJUSTADA = { width: '1%', whiteSpace: 'nowrap' } as const;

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
  junto,
  encima,
  ranura,
  pieTabla,
  onVisibles,
  avisosTicker,
  tickerAlGrafico = false,
  ayudaTicker,
  accion,
  enCelda,
  globo,
  alPulsar,
  textoCelda,
}: Props) {
  const enCeldaDe = (fila: FilaRadar, c: ColumnaRadar) => textoCelda?.(c.id, fila) ?? celdaDe(fila, c.id, c.formato);
  const [ordenInterno, setOrdenInterno] = useState<{ col: string | null; dir: DireccionOrden }>({ col: null, dir: 'desc' });
  const orden = ordenExterno ?? ordenInterno;
  const [pagina, setPagina] = usePagina(etiqueta);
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

  const claveVisibles = visibles.map((f) => String(f.Ticker ?? '').toUpperCase()).join(',');
  useEffect(() => {
    onVisibles?.(claveVisibles ? claveVisibles.split(',') : []);
  }, [claveVisibles, onVisibles]);

  const conBarrido = Boolean(barrido);
  const bar = useBarridoTabla(barrido?.marco ?? '', barrido?.clave ?? '');
  const [ordenBarrido, setOrdenBarrido] = useState<DireccionOrden | null>(null);
  const enReplay = Boolean(barrido?.enReplay);
  const verColumna = conBarrido && bar.hay && !enReplay;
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
  const trasAccion = columnas.some((c) => c.id === accion?.tras) ? accion?.tras : 'Ticker';

  const alternarOrden = (col: string) => {
    if (deshabilitarOrdenCabecera) return;
    const nuevo: { col: string | null; dir: DireccionOrden } =
      orden.col !== col ? { col, dir: 'desc' } : orden.dir === 'desc' ? { col, dir: 'asc' } : { col: null, dir: 'desc' };
    if (onOrden) onOrden(nuevo);
    else setOrdenInterno(nuevo);
    setPagina(1);
  };

  const botones = conBarrido ? (
    <Group gap="xs" mb={ranura === undefined ? 6 : 0} wrap="wrap">
      <Tooltip
        label={
          enReplay
            ? 'No disponible en ⏪ Replay: el barrido necesita una vela que aún se mueva.'
            : 'Prueba, en cada activo a la vista de esta tabla, a qué precio tendría que cerrar la vela en curso para dar otra señal, y con qué probabilidad.'
        }
        multiline
        w={280}
        withArrow
        openDelay={300}
      >
        <span style={{ display: 'flex' }}>
          <Button size="compact-xs" variant="light" color="violet" disabled={enReplay} loading={bar.cargando && !enReplay} onClick={() => void bar.barrer(visibles.map(tickerDe).filter(Boolean))}>
            📏 Barrer {visibles.length} {visibles.length === 1 ? 'activo' : 'activos'}
          </Button>
        </span>
      </Tooltip>
      {junto}
      {enReplay ? null : (
        <Text size="xs" c={bar.error ? 'orange' : 'dimmed'}>
          {bar.error ?? (bar.cargando ? `Calculando… unos ${segundosBarrido(visibles.length)} s` : bar.info)}
        </Text>
      )}
    </Group>
  ) : null;

  return (
    <div>
      {ranura === undefined ? botones : ranura ? createPortal(botones, ranura) : null}
      {encima}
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
                      label={renderAyuda(`${c.ayuda || c.etiqueta}${tickerAlGrafico && c.id === 'Ticker' ? ' Pulsa un nombre para verlo en Gráfico.' : ''}${ayudaTicker && c.id === 'Ticker' ? ` ${ayudaTicker}` : ''}`)}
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
                  {accion && c.id === trasAccion ? (
                    <Table.Th style={accion.ajustada ? AJUSTADA : undefined}>
                      <Tooltip label={accion.ayuda} multiline w={320} withArrow openDelay={250} events={{ hover: true, focus: true, touch: true }}>
                        <span className="th-orden" style={{ cursor: 'default' }}>
                          {accion.titulo ?? 'Acción'}
                        </span>
                      </Tooltip>
                    </Table.Th>
                  ) : null}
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
                    {tickerAlGrafico && c.id === 'Ticker' && tickerDe(fila) ? (
                      <button type="button" className="ticker-enlace" title={`Ver ${tickerDe(fila)} en el gráfico`} onClick={() => verActivoEnGrafico(tickerDe(fila))}>
                        {enCeldaDe(fila, c)}
                      </button>
                    ) : alPulsar?.(c.id, fila) ? (
                      <BotonCelda pulsar={alPulsar(c.id, fila)!} globo={globo?.(c.id, fila) ?? null}>
                        {enCeldaDe(fila, c)}
                      </BotonCelda>
                    ) : globo?.(c.id, fila) ? (
                      <Tooltip label={globo(c.id, fila)} multiline maw={280} withArrow events={{ hover: true, focus: true, touch: true }}>
                        <span tabIndex={0} style={{ textDecoration: 'underline dotted', textUnderlineOffset: 4, cursor: 'help' }}>
                          {enCeldaDe(fila, c)}
                        </span>
                      </Tooltip>
                    ) : (
                      enCeldaDe(fila, c)
                    )}
                    {enCelda?.(c.id, tickerDe(fila))}
                    {c.id === 'Ticker' && avisosTicker?.[tickerDe(fila)] ? (
                      <Tooltip label={avisosTicker[tickerDe(fila)]} multiline maw={300} withArrow events={{ hover: true, focus: true, touch: true }}>
                        <span role="img" aria-label={avisosTicker[tickerDe(fila)]} tabIndex={0} style={{ marginLeft: 4, cursor: 'help' }}>
                          ⚠️
                        </span>
                      </Tooltip>
                    ) : null}
                  </Table.Td>
                  {accion && c.id === trasAccion ? <Table.Td style={accion.ajustada ? AJUSTADA : undefined}>{accion.celda(tickerDe(fila))}</Table.Td> : null}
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

/** Valor de una celda que se puede pulsar, con lo que dice al pasar el cursor si lo tiene. */
function BotonCelda({ pulsar, globo, children }: { pulsar: { titulo: string; hacer: () => void }; globo: string | null; children: ReactNode }) {
  return (
    <Tooltip label={globo ? `${globo} · ${pulsar.titulo}` : pulsar.titulo} multiline maw={280} withArrow events={{ hover: true, focus: true, touch: true }}>
      <button type="button" className="ticker-enlace" aria-label={pulsar.titulo} onClick={pulsar.hacer}>
        {children}
      </button>
    </Tooltip>
  );
}
