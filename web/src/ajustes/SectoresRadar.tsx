import { useState } from 'react';
import { Alert, Button, Group, Loader, MultiSelect, Stack, Text, Tooltip } from '@mantine/core';
import { ejemplosPorSector, sectorDe, useSectores } from '../sectores/sectores';
import { COLOR_FEEDBACK, type Feedback } from './feedback';

/** 🏷️ Qué sectores cubren los activos del Radar, cuáles faltan y ejemplos para añadirlos. */
export function SectoresRadar({ tickers, agregar }: { tickers: string[]; agregar: (tks: string[]) => Promise<Feedback> }) {
  const mapa = useSectores(tickers.length > 0, tickers);
  const [elegidos, setElegidos] = useState<string[]>([]);
  const [anadiendo, setAnadiendo] = useState(false);
  const [aviso, setAviso] = useState<Feedback>(null);

  if (!tickers.length) return null;
  if (!mapa) return <Loader size="xs" />;
  const ejemplos = ejemplosPorSector();
  const grupos = new Map<string, string[]>(Object.keys(ejemplos).map((s) => [s, []]));
  for (const t of tickers) {
    const s = sectorDe(mapa, t);
    grupos.set(s, [...(grupos.get(s) ?? []), t]);
  }
  const faltan = [...grupos].filter(([, tks]) => !tks.length).map(([s]) => s);
  const total = Object.keys(ejemplos).length;
  const opciones = faltan.flatMap((s) => ejemplos[s].filter((t) => !tickers.includes(t)).map((t) => ({ value: t, label: `${t} · ${s}` })));
  const validos = elegidos.filter((t) => opciones.some((o) => o.value === t));

  const anadir = async () => {
    setAnadiendo(true);
    setAviso(await agregar(validos));
    setElegidos([]);
    setAnadiendo(false);
  };

  return (
    <Stack gap={4} data-testid="sectores-radar">
      <Text size="sm" fw={600}>
        🏷️ Por sector{total ? ` · ${total - faltan.length} de ${total}` : ''}
      </Text>
      {[...grupos].map(([s, tks]) =>
        tks.length ? (
          <Text key={s} size="xs">
            <b>
              {s} ({tks.length}):
            </b>{' '}
            {tks.join(', ')}
          </Text>
        ) : null,
      )}
      {faltan.length ? (
        <Text size="xs" c="dimmed">
          Sin activos: {faltan.join(', ')}
        </Text>
      ) : null}
      {opciones.length ? (
        <Group gap="xs" align="flex-end" wrap="nowrap">
          <Tooltip
            label="Ejemplos líquidos de cada sector que falta: su ETF (XLF, XLE…) y dos acciones grandes; en materias primas, bonos y cripto, tres ETF. Son ejemplos para cubrir sectores, no una recomendación."
            multiline
            w={300}
            withArrow
            openDelay={300}
          >
            <MultiSelect
              aria-label="Activos de los sectores que faltan"
              placeholder={validos.length ? undefined : 'Añadir de los que faltan…'}
              data={opciones}
              value={validos}
              onChange={setElegidos}
              searchable
              style={{ flex: 1 }}
            />
          </Tooltip>
          <Button onClick={() => void anadir()} loading={anadiendo} disabled={!validos.length} aria-label="Añadir los elegidos al radar">
            ➕
          </Button>
        </Group>
      ) : null}
      {aviso ? (
        <Alert color={COLOR_FEEDBACK[aviso.nivel]} variant="light" p="xs" withCloseButton onClose={() => setAviso(null)}>
          <Text size="xs">{aviso.texto}</Text>
        </Alert>
      ) : null}
    </Stack>
  );
}
