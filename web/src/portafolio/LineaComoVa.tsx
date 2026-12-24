import { Text, Tooltip } from '@mantine/core';
import type { ComoVa } from '../api/tipos';

const pct = (v: number) => `${v >= 0 ? '+' : ''}${v.toFixed(1)} %`;
const usd = (v: number) => `${v < 0 ? '-' : '+'}$${Math.abs(v).toLocaleString('en-US', { maximumFractionDigits: 0 })}`;
const color = (v: number) => (Math.abs(v) < 0.05 ? undefined : v > 0 ? 'teal.4' : 'red.4');
const dia = (iso: string) => iso.slice(5).split('-').reverse().join('/');
const Cifra = ({ v, children }: { v: number; children: string }) => (
  <Text span inherit fw={700} c={color(v)}>
    {children}
  </Text>
);
const spy = (v: number | null) => (v === null ? '' : ` · SPY ${pct(v)}`);

function Plan({ plan, iguales }: { plan: NonNullable<ComoVa['plan']>; iguales: boolean }) {
  if (plan.pct === null) return null;
  return (
    <>
      <Cifra v={plan.pct}>{pct(plan.pct)}</Cifra>
      {spy(plan.spy)}
      {iguales && plan.iguales !== null ? ` · Pesos iguales ${pct(plan.iguales)}` : ''}
    </>
  );
}

/** 📈 En la cabecera de un portafolio guardado: lo que llevas ganado con él o, si no has comprado, lo que habría hecho. */
export function ResumenComoVa({ va, objetivo }: { va: ComoVa | undefined; objetivo?: string }) {
  if (va?.real) {
    return (
      <Tooltip label="Lo que llevas ganado con las posiciones de este portafolio, abiertas y cerradas, sobre lo que pusiste en ellas. El SPY, con el mismo dinero y en las mismas fechas." multiline w={300} withArrow openDelay={300}>
        <Text size="sm" component="span">
          Tú <Cifra v={va.real.pct}>{`${usd(va.real.usd)} (${pct(va.real.pct)})`}</Cifra>
          {spy(va.real.spy)}
        </Text>
      </Tooltip>
    );
  }
  if (!va?.plan || va.plan.pct === null) return null;
  return (
    <Tooltip label={`Lo que habría hecho este reparto desde el cierre del ${dia(va.plan.desde)}, sin comisiones: no hay ninguna posición tuya en él.`} multiline w={300} withArrow openDelay={300}>
      <Text size="sm" component="span">
        Estimado <Plan plan={va.plan} iguales={objetivo !== 'iguales'} />
      </Text>
    </Tooltip>
  );
}

/** Dentro del portafolio: el reparto tal como se guardó, para compararlo con lo tuyo. */
export function DetalleComoVa({ va, objetivo }: { va: ComoVa | undefined; objetivo?: string }) {
  const plan = va?.plan;
  if (!plan) return null;
  return (
    <Text size="sm">
      📈{' '}
      {plan.dias === 0 ? (
        'Cómo va empieza a contar con el próximo cierre de la bolsa.'
      ) : plan.pct === null ? (
        `No se puede calcular cómo va: faltan los cierres de ${plan.faltan.join(', ')}.`
      ) : (
        <>
          Este reparto, desde el cierre del {dia(plan.desde)}: <Plan plan={plan} iguales={objetivo !== 'iguales'} />
          {plan.dias < 60 ? (
            <Text span size="xs" c="dimmed">
              {' '}
              ({plan.dias} {plan.dias === 1 ? 'día' : 'días'} de bolsa: todavía puede ser suerte)
            </Text>
          ) : null}
        </>
      )}
    </Text>
  );
}
