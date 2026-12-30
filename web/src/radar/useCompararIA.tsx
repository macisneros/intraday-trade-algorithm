import { Button, Checkbox, CloseButton, Group, Text, Tooltip } from '@mantine/core';
import { useCallback, useMemo, useState, type ReactNode } from 'react';
import type { FilaRadar } from '../api/tipos';
import { direccionDe } from '../basico/semaforo';
import { costeDe } from '../ia/formato';
import { pedirAnalisis } from '../ia/pedirAnalisis';

/** Con más, en vez de uno a uno se dice cuántos hay. */
const MAX_A_LA_VISTA = 12;
type Lado = 'LONG' | 'SHORT';

/** La dirección que apunta la señal: su veredicto o, sin él, hacia dónde se inclina la confluencia. */
export function ladoDeSenal(fila: FilaRadar | undefined): Lado {
  const d = fila ? direccionDe(fila) : null;
  if (d) return d === 'VENTA' ? 'SHORT' : 'LONG';
  return Number(fila?.Confluencia) < 0 ? 'SHORT' : 'LONG';
}

/** 🤖 Analizar con IA desde las tablas: qué activos están marcados, comunes a Favoritos y al Cuadro. Solo se paga al confirmarlo en el panel «IA». */
export function useCompararIA(filas: FilaRadar[], enReplay: boolean) {
  const [activo, setActivo] = useState(false);
  /** Activo → la dirección elegida a mano, o null para seguir a su señal. */
  const [marcados, setMarcados] = useState<Record<string, Lado | null>>({});
  const elegidos = useMemo(
    () =>
      Object.entries(marcados).map(([ticker, aMano]) => ({
        ticker,
        direccion: aMano ?? ladoDeSenal(filas.find((f) => String(f.Ticker ?? '').toUpperCase() === ticker)),
      })),
    [marcados, filas],
  );
  const marcar = useCallback(
    (ticker: string) =>
      setMarcados((m) => {
        if (ticker in m) return Object.fromEntries(Object.entries(m).filter(([t]) => t !== ticker));
        return { ...m, [ticker]: null };
      }),
    [],
  );
  const cerrar = () => {
    setActivo(false);
    setMarcados({});
  };
  const visible = activo && !enReplay;

  const columna = useMemo(
    () =>
      visible
        ? {
            titulo: '🤖',
            ayuda: `Marca los activos que quieras: con uno, la IA analiza su entrada; con varios, las compara. Siguen marcados aunque cambies de página o de filtro, y valen para Favoritos y para el Cuadro.`,
            ajustada: true,
            celda: (ticker: string): ReactNode => (
              <Checkbox
                size="xs"
                aria-label={`Comparar ${ticker}`}
                checked={ticker in marcados}
                onChange={() => marcar(ticker)}
              />
            ),
          }
        : undefined,
    [visible, marcados, marcar],
  );

  const boton = (
    <Tooltip
      label={
        enReplay
          ? 'No disponible en ⏪ Replay: la IA mira los datos de ahora.'
          : 'Marca los activos que quieras, de uno a todos, y la IA te dice qué entrada se sostiene mejor, o que ninguna. No gasta nada hasta que lo confirmes en el panel.'
      }
      multiline
      w={280}
      withArrow
      openDelay={300}
    >
      <span style={{ display: 'flex' }}>
        <Button size="compact-xs" variant={visible ? 'filled' : 'light'} color="teal" disabled={enReplay} aria-pressed={visible} onClick={() => (visible ? cerrar() : setActivo(true))}>
          🤖 Analizar con IA
        </Button>
      </span>
    </Tooltip>
  );

  /** `tabla`: las filas de esa tabla que pasan sus filtros, de todas las páginas. */
  const barra = (tabla: FilaRadar[]) => {
    if (!visible) return null;
    const faltan = tabla.map((f) => String(f.Ticker ?? '').toUpperCase()).filter((t) => t && !(t in marcados));
    const n = elegidos.length;
    return (
      <Group gap="xs" mb={6} role="group" aria-label="Activos para la IA">
        {n > MAX_A_LA_VISTA ? (
          <Text size="xs" fw={600}>
            {n} marcados, cada uno en la dirección de su señal
          </Text>
        ) : (
          elegidos.map(({ ticker, direccion }) => (
            <Group key={ticker} gap={2} wrap="nowrap">
              <Button
                size="compact-xs"
                variant="default"
                title="Pulsa para cambiar entre compra y venta"
                onClick={() => setMarcados((m) => ({ ...m, [ticker]: direccion === 'LONG' ? 'SHORT' : 'LONG' }))}
              >
                {ticker} · {direccion === 'SHORT' ? 'Venta' : 'Compra'} ⇄
              </Button>
              <CloseButton size="xs" aria-label={`Quitar ${ticker} de los marcados`} onClick={() => marcar(ticker)} />
            </Group>
          ))
        )}
        {faltan.length ? (
          <Button size="compact-xs" variant="subtle" onClick={() => setMarcados((m) => ({ ...m, ...Object.fromEntries(faltan.map((t) => [t, null])) }))}>
            Marcar los {tabla.length} de la tabla
          </Button>
        ) : null}
        {n > 1 ? (
          <Button size="compact-xs" variant="subtle" color="gray" onClick={() => setMarcados({})}>
            Quitar todos
          </Button>
        ) : null}
        {n ? (
          <Button
            size="compact-xs"
            color="teal"
            onClick={() => {
              // Solo lo deja preparado en el panel: nada se paga desde la tabla, donde un clic de más es fácil.
              pedirAnalisis(n === 1 ? { tipo: 'entrada', ...elegidos[0] } : { tipo: 'comparar', activos: elegidos });
            }}
          >
            {n === 1 ? `Preparar ${elegidos[0].ticker}` : `Preparar los ${n}`}
          </Button>
        ) : null}
        <Text size="xs" c="dimmed">
          {n ? `Costará unos ${costeDe(n)}, solo si lo confirmas en el panel IA${n > 10 ? '. La respuesta trae los 10 mejores' : ''}.` : 'Marca uno, varios o todos.'}
        </Text>
      </Group>
    );
  };

  return { columna, boton, barra };
}
