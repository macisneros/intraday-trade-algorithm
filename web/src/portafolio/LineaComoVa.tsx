import { Text, Tooltip } from '@mantine/core';
import type { ComoVa } from '../api/tipos';

// Lo que se quedaría en 0.0 va sin signo de pérdida.
const pct = (v: number) => `${v > -0.05 ? '+' : '-'}${Math.abs(v).toFixed(1)} %`;
const usd = (v: number) => `${v > -0.5 ? '+' : '-'}$${Math.abs(v).toLocaleString('en-US', { maximumFractionDigits: 0 })}`;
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
      <Tooltip label="Lo que llevas ganado con las posiciones de este portafolio, abiertas y cerradas. El %, sobre el capital del portafolio. El SPY, con el mismo dinero y en las mismas fechas." multiline w={300} withArrow openDelay={300}>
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

/** Lo que ya vendiste de cada activo, junto. */
function Ventas({ ventas }: { ventas: NonNullable<NonNullable<ComoVa['real']>['ventas']> }) {
  return (
    <Text size="sm">
      🧾 Ya vendiste{' '}
      {ventas.map((v, i) => (
        <span key={`${v.ticker}${v.venta}`}>
          {i ? ' · ' : ''}
          {v.acciones} {v.acciones === 1 ? 'acción' : 'acciones'} de {v.ticker}
          {v.venta ? ' (en corto)' : ''}: {v.usd < 0 ? 'perdiste' : 'ganaste'} <Cifra v={v.usd}>{`$${Math.abs(v.usd).toFixed(2)}`}</Cifra>
        </span>
      ))}
      . Cada venta, en el Diario de Posiciones.
    </Text>
  );
}

const MESES = ['Ene', 'Feb', 'Mar', 'Abr', 'May', 'Jun', 'Jul', 'Ago', 'Sep', 'Oct', 'Nov', 'Dic'];

/** «Este mes» o «Este año», con los anteriores en el globo; en uno cerrado no hay ninguno en curso y van todos en él. */
function Periodo({ titulo, v, antes }: { titulo: string; v?: number; antes: string[] }) {
  return (
    <>
      {' · '}
      <Tooltip label={antes.map((l) => <div key={l}>{l}</div>)} multiline maw={420} withArrow events={{ hover: true, focus: true, touch: true }}>
        <Text span inherit tabIndex={0} style={{ textDecoration: 'underline dotted', textUnderlineOffset: 4, cursor: 'help' }}>
          {titulo}
          {v === undefined ? null : <> <Cifra v={v}>{pct(v)}</Cifra></>}
        </Text>
      </Tooltip>
    </>
  );
}

/** Los meses anteriores, una línea por año. */
function mesesAntes(meses: { mes: string; pct: number }[]): string[] {
  const anos = [...new Set(meses.map((m) => m.mes.slice(0, 4)))];
  return anos.map((a) => `${a}: ${meses.filter((m) => m.mes.startsWith(a)).map((m) => `${MESES[Number(m.mes.slice(5)) - 1]} ${pct(m.pct)}`).join(' · ')}`);
}

/** Dentro del portafolio: tu rentabilidad (de dónde sale, en su globo), la de este mes y la de este año. Cada una solo sale
 * cuando ya hay otro mes u otro año: antes diría lo mismo que el total. */
function Rentabilidad({ real, cerrado }: { real: NonNullable<ComoVa['real']>; cerrado: boolean }) {
  const { meses = [], anos = [] } = real;
  const n = cerrado ? 0 : 1;
  return (
    <Text size="sm" w="fit-content">
      <Tooltip
        label={
          <>
            <div>
              {real.cerradas ? `${usd(real.vendido)} al vender` : 'Aún no has vendido nada'}
              {real.abiertas ? ` · ${usd(real.abierto)} en las abiertas` : ' · No queda nada abierto'}
            </div>
            Lo ganado o perdido sobre el capital del portafolio. Lo de las ventas ya es tuyo y se suma solo al dinero con el que trabaja; lo de las abiertas cambia con el precio hasta que las vendas. Sin dividendos ni comisiones.
          </>
        }
        multiline
        w={300}
        withArrow
        events={{ hover: true, focus: true, touch: true }}
      >
        <Text span inherit tabIndex={0} style={{ textDecoration: 'underline dotted', textUnderlineOffset: 4, cursor: 'help' }}>
          💵 Rentabilidad <Cifra v={real.pct}>{pct(real.pct)}</Cifra>
        </Text>
      </Tooltip>
      {meses.length > 1 ? <Periodo titulo={cerrado ? 'Por meses' : 'Este mes'} v={cerrado ? undefined : meses[0].pct} antes={mesesAntes(meses.slice(n))} /> : null}
      {anos.length > 1 ? <Periodo titulo={cerrado ? 'Por años' : 'Este año'} v={cerrado ? undefined : anos[0].pct} antes={anos.slice(n).map((a) => `${a.ano}: ${pct(a.pct)}`)} /> : null}
    </Text>
  );
}

export function DetalleComoVa({ va, objetivo, cerrado = false }: { va: ComoVa | undefined; objetivo?: string; cerrado?: boolean }) {
  return (
    <>
      {/* Hasta reiniciar la app, el servidor de antes no manda estas dos cifras. */}
      {va?.real && va.real.vendido !== undefined ? <Rentabilidad real={va.real} cerrado={cerrado} /> : null}
      {va?.real?.ventas?.length ? <Ventas ventas={va.real.ventas} /> : null}
      <DelReparto va={va} objetivo={objetivo} />
    </>
  );
}

/** El reparto tal como se guardó, para compararlo con lo tuyo. */
function DelReparto({ va, objetivo }: { va: ComoVa | undefined; objetivo?: string }) {
  const plan = va?.plan;
  if (!plan?.dias) return null; // Hasta el siguiente cierre de la bolsa no hay nada que contar.
  return (
    <Text size="sm">
      📈{' '}
      {plan.pct === null ? (
        `No se puede calcular cómo va: faltan los cierres de ${plan.faltan.join(', ')}.`
      ) : (
        <>
          Este reparto, {plan.hasta ? `del ${dia(plan.desde)} al ${dia(plan.hasta)}` : `desde el cierre del ${dia(plan.desde)}`}: <Plan plan={plan} iguales={objetivo !== 'iguales'} />
          {plan.dias < 60 ? (
            <Text span size="xs" c="dimmed">
              {' '}
              ({plan.dias} {plan.dias === 1 ? 'día' : 'días'} de bolsa: {plan.hasta ? '' : 'todavía '}puede ser suerte)
            </Text>
          ) : null}
        </>
      )}
    </Text>
  );
}
