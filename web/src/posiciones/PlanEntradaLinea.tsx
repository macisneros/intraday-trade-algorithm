import { Button, Group, Text, Tooltip } from '@mantine/core';
import type { PlanEntradaRadar } from '../api/tipos';
import { accionesTexto } from '../basico/semaforo';
import { fmtDinero } from '../portafolio/formato';
import { cambioUsd, clasePar, textoPrecio } from '../util/pares';
import { riesgoDeMas } from './planEntrada';

/** «🪜 2 partes: 22.73 ahora · 22.73 si retrocede a $156.32» con un botón para poner el total (o volver a la parte 1);
 * si la señal no pide partes, «🪜 Todo de una vez» y por qué; y si vas contra ella o no hay señal (`contra`), que por eso no hay plan.
 * Con «Entrar por partes» apagado no sale nada: los motivos de cautela siguen en el Radar.
 * Con `dinero` (el tamaño se define por «Monto ($)»), cada parte va en dólares (lo que retiene a su precio) en vez de en acciones.
 * Con `sl`, si pones más acciones que la parte 1, avisa de lo que arriesgas de más por comprar ahora las de las partes que
 * esperaban un precio mejor (el retroceso, más cerca del Stop): `riesgoDeMas`. */
export function PlanEntradaLinea({
  plan,
  cantidad,
  onUsar,
  contra = null,
  ticker = '',
  dinero,
  sl = 0,
  cambio,
}: {
  plan: PlanEntradaRadar | null;
  cantidad: number;
  onUsar: (acciones: number) => void;
  contra?: { ticker: string; senal: 'COMPRA' | 'VENTA' | 'NINGUNA' } | null;
  ticker?: string;
  dinero?: (precio: number, acciones: number) => number;
  sl?: number;
  /** Dólares por unidad de la moneda del precio (divisas); sin él, el que conoce la app. */
  cambio?: number | null;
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
          🪜 <b>Sin entrada por partes</b>: {contra.senal === 'NINGUNA' ? `${contra.ticker} no tiene señal ahora` : `la señal de ${contra.ticker} es de ${contra.senal}`}
        </Text>
      </Tooltip>
    );
  if (!plan || plan.por_partes === false) return null;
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
  const conTodo = cantidad + (clasePar(ticker) ? total * 1e-6 : 0.01) >= total;
  const texto = (acciones: number, precio: number) => (dinero && precio > 0 ? fmtDinero(dinero(precio, acciones)) : accionesTexto(acciones, ticker));
  const totalTexto = dinero ? fmtDinero(plan.tramos.reduce((s, t) => s + (t.precio > 0 ? dinero(t.precio, t.acciones) : 0), 0)) : accionesTexto(total, ticker);
  const deMas = riesgoDeMas(plan, cantidad, sl);
  const avisoDeMas = deMas && deMas.usd * cambioUsd(ticker, plan.tramos[0].precio, cambio) >= 0.01 ? deMas : null;
  return (
    <>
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
            .map((t) => `${texto(t.acciones, t.precio)} ${t.tipo === 'ahora' ? 'ahora' : t.cuando.charAt(0).toLowerCase() + t.cuando.slice(1)}`)
            .join(' · ')}
        </Text>
      </Tooltip>
      <Button size="compact-xs" variant="light" onClick={() => onUsar(conTodo ? parte1 : total)}>
        {conTodo ? `Usar parte 1 (${texto(parte1, plan.tramos[0].precio)})` : `Usar todo (${totalTexto})`}
      </Button>
    </Group>
    {avisoDeMas ? (
      <Text size="xs" c="orange" data-testid="riesgo-de-mas">
        ⚠️ {accionesTexto(avisoDeMas.acciones, ticker)} {clasePar(ticker) ? '' : avisoDeMas.acciones === 1 ? 'acción ' : 'acciones '}
        {avisoDeMas.partes.length === 1 ? `eran de la parte ${avisoDeMas.partes[0]}` : `eran de las partes ${avisoDeMas.partes.join(' y ')}`}
        {avisoDeMas.precio ? `, que esperaba${avisoDeMas.partes.length === 1 ? '' : 'n'} ${textoPrecio(avisoDeMas.precio, ticker)}` : ''}: compradas ahora, si toca el Stop pierdes{' '}
        <b>{fmtDinero(avisoDeMas.usd * cambioUsd(ticker, plan.tramos[0].precio, cambio))}</b> más que esperando.
      </Text>
    ) : null}
    </>
  );
}

