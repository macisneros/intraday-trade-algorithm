import { Button, Group, Text, Tooltip } from '@mantine/core';
import type { PlanEntradaRadar } from '../api/tipos';
import { accionesTexto } from '../basico/semaforo';

/** «🪜 2 partes: 22.73 ahora · 22.73 si retrocede a $156.32» con un botón para poner el total (o volver a la parte 1);
 * si la señal no pide partes, «🪜 Todo de una vez» y por qué; y si vas contra ella (`contra`), que por eso no hay plan. */
export function PlanEntradaLinea({
  plan,
  cantidad,
  onUsar,
  contra = null,
}: {
  plan: PlanEntradaRadar | null;
  cantidad: number;
  onUsar: (acciones: number) => void;
  contra?: { ticker: string; senal: 'COMPRA' | 'VENTA' } | null;
}) {
  if (!plan && contra)
    return (
      <Tooltip
        label="Las partes salen de la señal, así que solo hay plan si operas a su favor. Si prefieres ir por partes, pon menos acciones: podrás sumar el resto en Posiciones."
        multiline
        w={300}
        withArrow
        openDelay={250}
      >
        <Text size="xs" c="dimmed" w="fit-content" style={{ cursor: 'help' }}>
          🪜 <b>Sin entrada por partes</b>: la señal de {contra.ticker} es de {contra.senal}
        </Text>
      </Tooltip>
    );
  if (!plan) return null;
  if (plan.partes < 2) {
    const motivos = plan.motivos.join(', ');
    return (
      <Tooltip
        label={`${motivos ? `Hay motivos de cautela (${motivos}), pero son muy pocas acciones para repartir.` : 'La señal no tiene motivos de cautela, así que no hace falta repartir la entrada.'} Si prefieres ir por partes, pon menos acciones: podrás sumar el resto en Posiciones.`}
        multiline
        w={300}
        withArrow
        openDelay={250}
      >
        <Text size="xs" c="dimmed" w="fit-content" style={{ cursor: 'help' }}>
          🪜 <b>Todo de una vez</b>: {motivos ? 'muy pocas acciones para repartir' : 'sin motivos de cautela'}
        </Text>
      </Tooltip>
    );
  }
  const total = plan.tramos.reduce((s, t) => s + t.acciones, 0);
  const parte1 = plan.tramos[0].acciones;
  const conTodo = cantidad + 0.01 >= total;
  return (
    <Group gap="xs" wrap="wrap">
      <Tooltip
        label={`Motivos de cautela: ${plan.motivos.join(', ') || 'ninguno'}. Viene puesta la parte 1; las siguientes se confirman en Posiciones. Si pones otra cantidad, el plan se adapta a las acciones que compres.`}
        multiline
        w={300}
        withArrow
        openDelay={250}
      >
        <Text size="xs" c="dimmed" style={{ cursor: 'help' }}>
          🪜 <b>{plan.partes} partes</b>:{' '}
          {plan.tramos
            .map((t) => `${accionesTexto(t.acciones)} ${t.tipo === 'ahora' ? 'ahora' : t.cuando.charAt(0).toLowerCase() + t.cuando.slice(1)}`)
            .join(' · ')}
        </Text>
      </Tooltip>
      <Button size="compact-xs" variant="light" onClick={() => onUsar(conTodo ? parte1 : total)}>
        {conTodo ? `Usar parte 1 (${accionesTexto(parte1)})` : `Usar todo (${accionesTexto(total)})`}
      </Button>
    </Group>
  );
}
