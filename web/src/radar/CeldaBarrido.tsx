import { Stack, Text, Tooltip, UnstyledButton } from '@mantine/core';
import { pctProb } from '../grafico/formato';
import { verBarridoEnGrafico } from '../grafico/pedirBarrido';
import { senalMasProbable, textoTramo } from './barridoTabla';
import { estiloPorProbabilidad } from './formato';
import type { ResultadoBarrido } from './useBarridoTabla';
import { clasePar, textoPrecio } from '../util/pares';

/** La señal más probable del activo; el resto de tramos, al pasar el cursor; su barrido completo, al pulsar. */
export function CeldaBarrido({ res }: { res: ResultadoBarrido | null }) {
  if (!res) return null;
  const { a, caducado } = res;
  if (!a.disponible || !a.tramos.length) {
    return (
      <Tooltip label={a.motivo || 'Sin datos'} multiline maw={280} withArrow>
        <Text span size="xs" c="dimmed">—</Text>
      </Tooltip>
    );
  }
  const mejor = senalMasProbable(a);
  const detalle = (
    <Stack gap={2}>
      {caducado ? <Text size="xs" fw={700}>{caducado}: vuelve a barrer.</Text> : null}
      {a.tramos.map((t) => (
        <Text key={t.desde} size="xs">
          {t.prob === null ? '' : `🎲 ${pctProb(t.prob)} · `}
          {t.veredicto} · {textoTramo(a, t)}
        </Text>
      ))}
      {a.precio_actual !== null ? (
        <Text size="xs">
          Desde {clasePar(a.ticker) ? textoPrecio(a.precio_actual, a.ticker) : `$${a.precio_actual.toFixed(2)}`}{a.en_vivo ? '' : ' (último cierre)'} · vela {a.horario}
        </Text>
      ) : null}
      <Text size="xs" fs="italic">Pulsa para ver su barrido en Gráfico.</Text>
    </Stack>
  );
  return (
    <Tooltip label={detalle} multiline maw={340} withArrow openDelay={200} events={{ hover: true, focus: true, touch: false }}>
      <UnstyledButton
        aria-label={`Ver el barrido de ${a.ticker} en el gráfico`}
        onClick={() => verBarridoEnGrafico(a.ticker)}
        style={{ fontSize: 'inherit', whiteSpace: 'nowrap', opacity: caducado ? 0.45 : 1 }}
      >
        {mejor ? (
          <span style={{ ...estiloPorProbabilidad(mejor.veredicto, mejor.prob), padding: '2px 8px', borderRadius: 4 }}>
            {mejor.prob === null ? '' : `🎲 ${pctProb(mejor.prob)} · `}
            {mejor.veredicto} · {textoTramo(a, mejor)}
          </span>
        ) : (
          <Text span size="xs" c="dimmed">Sin señal cerca</Text>
        )}
      </UnstyledButton>
    </Tooltip>
  );
}
