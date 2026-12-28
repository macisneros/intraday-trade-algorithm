import { useState } from 'react';
import { ActionIcon, Alert, Button, Checkbox, Group, Modal, NumberInput, Paper, SegmentedControl, Select, Stack, Text, Tooltip } from '@mantine/core';
import { cambiarEntradaPortafolio } from '../api/cliente';
import type { CondicionEntrada, CosteEspera, EstrategiaEntrada as Estrategia } from '../api/tipos';
import { fmtDinero } from './formato';
import { completa, explicarEstrategia, MODOS, POR_DEFECTO, textoEstrategia, ultimoCambio } from './esperaEntrada';

type Editable = Omit<Estrategia, 'cambios' | 'activos'>;
const GENERAL = 'general';
/** Las condiciones que se pueden añadir a la primera. */
const MAX_MAS = 11;
const NUMEROS = ['dias', 'pct', 'referencia', 'atr', 'sube_pct', 'precio', 'ema', 'soporte_dias', 'soporte_pct', 'rsi', 'dia_mes', 'resultados_dias'] as const;
const condicion = (c: CondicionEntrada): CondicionEntrada => {
  const t = completa(c);
  return { modo: t.modo, ...Object.fromEntries(NUMEROS.map((k) => [k, t[k]])) } as CondicionEntrada;
};
const editable = (x: Estrategia | null | undefined): Editable => {
  const a = { ...POR_DEFECTO, ...(x ?? {}) };
  return { ...condicion(a), mas: (a.mas ?? []).map(condicion), union: a.union ?? 'o', max_espera: a.max_espera, primera: a.primera };
};
/** Los límites de cada número (los de `NUMEROS` en `nucleo/estrategia_entrada.py`): [mínimo, máximo, entero]. */
const LIMITES: Record<Exclude<(typeof NUMEROS)[number], 'referencia'>, [number, number, boolean]> = {
  dias: [1, 365, true], pct: [0.5, 50, false], atr: [0.5, 10, false], sube_pct: [0.5, 100, false], precio: [0, 1e9, false], ema: [5, 200, true],
  soporte_dias: [5, 250, true], soporte_pct: [0, 10, false], rsi: [5, 50, false], dia_mes: [1, 28, true], resultados_dias: [1, 60, true],
}; // prettier-ignore
/** Mientras se escribe vale cualquier número (al escribir «20» pasa por «2»); se lleva a sus límites al salir y al guardar. */
const escrito = (v: string | number): number | null => {
  const n = typeof v === 'number' ? v : Number(String(v).replace(',', '.'));
  return v === '' || !Number.isFinite(n) ? null : n;
};
const enLimites = (c: CondicionEntrada): CondicionEntrada => {
  const t = completa(c);
  return { ...c, ...Object.fromEntries(Object.entries(LIMITES).map(([k, [min, max, entero]]) => [k, limitar(t[k as keyof typeof LIMITES] as number, min, max, entero)])) };
};
const limitar = (v: string | number, min: number, max: number, entero = false) => {
  const n = Number(v);
  const x = Number.isFinite(n) ? Math.max(min, Math.min(max, n)) : min;
  return entero ? Math.round(x) : x;
};

/** Los números de una condición según su modo. */
function CamposCondicion({ c, cambiar }: { c: CondicionEntrada; cambiar: (c: CondicionEntrada) => void }) {
  const t = completa(c);
  const num = (label: string, k: (typeof NUMEROS)[number], min: number, max: number, extra: Partial<Parameters<typeof NumberInput>[0]> = {}) => (
    <NumberInput
      label={label}
      min={min}
      max={max}
      value={t[k] as number}
      onChange={(v) => {
        const n = escrito(v);
        if (n !== null) cambiar({ ...c, [k]: n });
      }}
      onBlur={() => cambiar({ ...c, [k]: limitar(t[k] as number, min, max, extra.allowDecimal === false) })}
      {...extra}
    />
  );
  const referencia = (
    <Select
      label="Desde dónde"
      data={[
        { value: 'compra', label: 'Desde el precio de tu última compra' },
        { value: 'maximo', label: 'Desde lo más alto que llegó después de tu última compra' },
      ]}
      value={t.referencia}
      allowDeselect={false}
      onChange={(v) => v && cambiar({ ...c, referencia: v as CondicionEntrada['referencia'] })}
      description="Si sube mucho y no vuelve, «desde lo más alto» te deja comprar en el primer retroceso en vez de esperar una bajada que quizá no llegue."
    />
  );
  switch (t.modo) {
    case 'dias':
      return num('Cada cuántos días', 'dias', 1, 365, { allowDecimal: false });
    case 'dia_mes':
      return num('Qué día del mes', 'dia_mes', 1, 28, { allowDecimal: false, description: 'Del 1 al 28, para que exista en todos los meses.' });
    case 'baja':
      return (
        <>
          {num('Cuánto tiene que bajar', 'pct', 0.5, 50, { suffix: ' %', step: 0.5, decimalScale: 2 })}
          {referencia}
        </>
      );
    case 'atr':
      return (
        <>
          {num('Cuántos ATR tiene que bajar', 'atr', 0.5, 10, { step: 0.5, decimalScale: 2, description: 'El ATR es lo que suele moverse en un día (ATR de 14 velas diarias).' })}
          {referencia}
        </>
      );
    case 'precio':
      return num('Precio al que tiene que bajar', 'precio', 0, 1e9, { prefix: '$', decimalScale: 6, step: 1, description: 'Toca cuando el precio de ahora es este o menos.' });
    case 'sube':
      return num('Cuánto tiene que subir', 'sube_pct', 0.5, 100, { suffix: ' %', step: 0.5, decimalScale: 2, description: 'Desde el precio de tu última compra.' });
    case 'media':
      return num('Media de cuántos días', 'ema', 5, 200, { allowDecimal: false, description: 'EMA de los cierres diarios: 20 es la del último mes, 50 la de unos meses, 200 la del año.' });
    case 'soporte':
      return (
        <>
          {num('Mínimo de cuántos días', 'soporte_dias', 5, 250, { allowDecimal: false })}
          {num('Como mucho por encima del mínimo', 'soporte_pct', 0, 10, { suffix: ' %', step: 0.5, decimalScale: 2 })}
        </>
      );
    case 'rsi':
      return num('El RSI de 14 días tiene que bajar de', 'rsi', 5, 50, { decimalScale: 1, description: 'Por debajo de 30 se suele hablar de sobreventa.' });
    case 'resultados':
      return num('No comprar si presenta resultados en', 'resultados_dias', 1, 60, { allowDecimal: false, suffix: ' días' });
    default:
      return null;
  }
}

/** El pop-up para elegir la estrategia. Con `general` es la de un activo: puede seguir la general (`guardar(null)`) y esperar a un precio. */
function PopUpEstrategia({
  abierto,
  cerrar,
  titulo,
  inicial,
  general,
  guardar: enviar,
}: {
  abierto: boolean;
  cerrar: () => void;
  titulo: string;
  inicial: Estrategia | null | undefined;
  general?: Estrategia | null;
  guardar: (e: Editable | null) => Promise<void>;
}) {
  const [e, setE] = useState<Editable>(() => editable(inicial ?? general));
  const [comoGeneral, setComoGeneral] = useState(Boolean(general) && !inicial);
  const [error, setError] = useState<string | null>(null);
  const [guardando, setGuardando] = useState(false);
  const deActivo = Boolean(general);
  const modos = MODOS.filter((m) => deActivo || !m.deActivo);
  const mas = e.mas ?? [];
  const guardar = async () => {
    const sinPrecio = [e, ...mas].some((c) => c.modo === 'precio' && !((c.precio ?? 0) > 0));
    if (!comoGeneral && e.modo !== 'libre' && sinPrecio) {
      setError('Escribe el precio al que tiene que bajar.');
      return;
    }
    setGuardando(true);
    setError(null);
    try {
      await enviar(comoGeneral ? null : { ...enLimites(e), mas: e.modo === 'libre' ? [] : mas.map(enLimites), max_espera: limitar(e.max_espera, 0, 365, true) } as Editable);
      cerrar();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'No se pudo cambiar la estrategia.');
    }
    setGuardando(false);
  };
  const ayuda = MODOS.find((m) => m.value === e.modo)?.ayuda;
  const cambiarMas = (i: number, c: CondicionEntrada | null) => setE({ ...e, mas: c ? mas.map((x, j) => (j === i ? c : x)) : mas.filter((_, j) => j !== i) });
  const activa = !comoGeneral && e.modo !== 'libre';
  return (
    <Modal opened={abierto} onClose={cerrar} title={titulo} size="lg">
      <Stack gap="sm">
        <Select
          label="Estrategia"
          data={[...(general ? [{ value: GENERAL, label: `Como la general (${textoEstrategia(general).toLowerCase()})` }] : []), ...modos.map((m) => ({ value: m.value, label: m.label }))]}
          value={comoGeneral ? GENERAL : e.modo}
          allowDeselect={false}
          maxDropdownHeight={360}
          onChange={(v) => {
            if (!v) return;
            setComoGeneral(v === GENERAL);
            if (v !== GENERAL) setE({ ...e, modo: v as Estrategia['modo'] });
          }}
          description={comoGeneral ? 'Este activo sigue la estrategia general del portafolio, y cambia con ella.' : ayuda}
        />
        {comoGeneral ? null : <CamposCondicion c={e} cambiar={(c) => setE({ ...e, ...c })} />}
        {activa ? (
          <>
            {mas.length ? (
              <SegmentedControl
                fullWidth
                size="xs"
                value={e.union ?? 'o'}
                onChange={(v) => setE({ ...e, union: v as 'o' | 'y' })}
                data={[
                  { value: 'o', label: 'Toca cuando se cumple cualquiera' },
                  { value: 'y', label: 'Toca cuando se cumplen todas' },
                ]}
                aria-label="Cómo se combinan las condiciones"
              />
            ) : null}
            {mas.map((c, i) => (
              <Paper key={i} withBorder p="xs">
                <Stack gap="xs">
                  <Group gap="xs" align="flex-end" wrap="nowrap">
                    <Select
                      style={{ flex: 1 }}
                      label={`${e.union === 'y' ? 'Y además' : 'O bien'} (condición ${i + 2})`}
                      data={modos.filter((m) => m.value !== 'libre').map((m) => ({ value: m.value, label: m.label }))}
                      value={c.modo}
                      allowDeselect={false}
                      maxDropdownHeight={360}
                      onChange={(v) => v && cambiarMas(i, { ...c, modo: v as CondicionEntrada['modo'] })}
                      description={MODOS.find((m) => m.value === c.modo)?.ayuda}
                    />
                    <ActionIcon variant="subtle" color="red" mb={4} aria-label={`Quitar la condición ${i + 2}`} onClick={() => cambiarMas(i, null)}>
                      ✖
                    </ActionIcon>
                  </Group>
                  <CamposCondicion c={c} cambiar={(x) => cambiarMas(i, x)} />
                </Stack>
              </Paper>
            ))}
            {mas.length < MAX_MAS ? (
              <Button variant="light" size="xs" onClick={() => setE({ ...e, mas: [...mas, condicion({ ...POR_DEFECTO, modo: e.modo === 'dias' ? 'baja' : 'dias' })] })} style={{ alignSelf: 'flex-start' }}>
                ➕ Combinar con otra condición
              </Button>
            ) : null}
            <NumberInput
              label="Si no toca en tantos días, proponerla igual"
              description="Para no quedarte a medias con el dinero parado. 0 = esperar siempre."
              min={0}
              max={365}
              allowDecimal={false}
              suffix=" días"
              value={e.max_espera}
              onChange={(v) => {
                const n = escrito(v);
                if (n !== null) setE({ ...e, max_espera: n });
              }}
              onBlur={() => setE({ ...e, max_espera: limitar(e.max_espera, 0, 365, true) })}
            />
            <Checkbox
              label="Esperar también para la primera compra"
              description="Sin compras, se cuenta desde que guardaste el portafolio y se mide desde el precio que tenía entonces."
              checked={e.primera}
              onChange={(ev) => setE({ ...e, primera: ev.currentTarget.checked })}
            />
            <Alert color="gray" variant="light" p="xs">
              <Text size="xs">{explicarEstrategia(e)}</Text>
            </Alert>
            <Text size="xs" c="dimmed">
              Todo se mide desde tu última compra de cada activo, así que cambiar de estrategia y volver no reinicia nada. Una compra de menos de un cuarto de parte no vuelve a empezar la espera: las pequeñas se van sumando hasta llegar a ese cuarto. Si se cumple de sobra (baja el triple de lo pedido, o pasan
              varios plazos), toca una sola parte: la siguiente se mide desde esa compra. Nada se compra solo: tú compras en tu bróker y lo apuntas con «📝 Registrar compras».
            </Text>
          </>
        ) : null}
        {error ? (
          <Alert color="red" variant="light" p="xs">
            {error}
          </Alert>
        ) : null}
        <Group justify="flex-end">
          <Button variant="default" onClick={cerrar}>
            Cancelar
          </Button>
          <Button loading={guardando} onClick={() => void guardar()}>
            Guardar
          </Button>
        </Group>
      </Stack>
    </Modal>
  );
}

/** ⏳ Cuándo se propone la siguiente parte de los activos de un portafolio guardado, y ✏️ para cambiarlo en su pop-up. Es la
 * general: un activo con la suya (columna «Partes y entrada») la sigue en su lugar. `fijo`: solo se enseña (en uno cerrado). */
export function EstrategiaEntrada({ id, estrategia, fijo = false, onCambio }: { id: string; estrategia: Estrategia | null | undefined; fijo?: boolean; onCambio: () => Promise<void> }) {
  const [abierto, setAbierto] = useState(false);
  const cambio = ultimoCambio(estrategia);
  const propias = Object.keys(estrategia?.activos ?? {});
  return (
    <Group gap={6} align="center">
      <Tooltip
        label={`Cuándo se propone en «Qué hacer» la siguiente parte de cada activo. ${explicarEstrategia(estrategia)} Cada activo puede llevar la suya en la tabla, en «Partes y entrada».${propias.length ? ` Con la suya: ${propias.join(', ')}.` : ''}${cambio ? ` ${cambio}` : ''}`}
        multiline
        w={300}
        withArrow
        openDelay={300}
      >
        <Text size="sm">
          ⏳ Siguiente parte: <b>{textoEstrategia(estrategia)}</b>
          {propias.length ? <Text span size="xs" c="dimmed">{` · ${propias.length === 1 ? `${propias[0]} con la suya` : `${propias.length} activos con la suya`}`}</Text> : null}
        </Text>
      </Tooltip>
      {fijo ? null : (
        <ActionIcon variant="subtle" color="gray" size="sm" aria-label="Cambiar cuándo toca la siguiente parte" onClick={() => setAbierto(true)}>
          ✏️
        </ActionIcon>
      )}
      {abierto ? (
        <PopUpEstrategia
          abierto
          cerrar={() => setAbierto(false)}
          titulo="⏳ Cuándo toca la siguiente parte"
          inicial={estrategia}
          guardar={async (e) => {
            await cambiarEntradaPortafolio(id, e);
            await onCambio();
          }}
        />
      ) : null}
    </Group>
  );
}

/** ⏳ La estrategia de un activo en la tabla del reparto: la suya o «General», y al pulsarla, su pop-up. */
export function EntradaActivo({ id, ticker, estrategia, ocupado = false, onCambio }: { id: string; ticker: string; estrategia: Estrategia | null | undefined; ocupado?: boolean; onCambio: () => Promise<void> }) {
  const [abierto, setAbierto] = useState(false);
  const suya = estrategia?.activos?.[ticker] ?? null;
  const cambio = suya ? ultimoCambio(suya, estrategia?.modo ?? 'libre') : null;
  return (
    <>
      <Tooltip
        label={
          <Stack gap={4}>
            <Text size="xs" fw={600}>
              {suya ? `${ticker} lleva su propia estrategia: ${textoEstrategia(suya).toLowerCase()}.` : `${ticker} sigue la general del portafolio: ${textoEstrategia(estrategia).toLowerCase()}.`}
            </Text>
            <Text size="xs">{explicarEstrategia(suya ?? estrategia)}</Text>
            {cambio ? (
              <Text size="xs" c="dimmed">
                {cambio}
              </Text>
            ) : null}
            <Text size="xs" c="dimmed">
              Pulsa para cambiarla.
            </Text>
          </Stack>
        }
        multiline
        w={340}
        withArrow
        openDelay={200}
      >
        <Button size="compact-xs" variant={suya ? 'light' : 'subtle'} color={suya ? 'violet' : 'gray'} disabled={ocupado} onClick={() => setAbierto(true)} aria-label={`Cuándo toca la siguiente parte de ${ticker}`} maw={220}>
          <Text span size="xs" truncate>
            ⏳ {suya ? textoEstrategia(suya) : 'General'}
          </Text>
        </Button>
      </Tooltip>
      {abierto ? (
        <PopUpEstrategia
          abierto
          cerrar={() => setAbierto(false)}
          titulo={`⏳ Cuándo toca la siguiente parte de ${ticker}`}
          inicial={suya}
          general={estrategia ?? editable(null)}
          guardar={async (e) => {
            await cambiarEntradaPortafolio(id, e, ticker);
            await onCambio();
          }}
        />
      ) : null}
    </>
  );
}

const pct = (v: number) => `${v > 0 ? '+' : ''}${v.toFixed(1)} %`;

/** 📏 Lo que pagaste de media en los activos comprados en varias veces, frente a haberlo comprado todo en tu primera compra. */
export function CosteEsperar({ c }: { c: CosteEspera | null | undefined }) {
  if (!c?.activos.length) return null;
  const ahorro = c.ahorro >= 0;
  const detalle = c.activos
    .map((a) => `${a.ticker}: ${a.compras} compras, media ${fmtDinero(a.media)} frente a ${fmtDinero(a.primera)} de la primera (${pct(a.pct)})`)
    .join(' · ');
  return (
    <Tooltip label={`${detalle}. Sirve para saber si entrar por partes y esperar te está ayudando.`} multiline w={340} withArrow openDelay={300}>
      <Text size="sm" c={Math.abs(c.ahorro) < 0.01 ? undefined : ahorro ? 'teal' : 'orange'}>
        📏 Entrar por partes: {ahorro ? 'te ahorraste' : 'pagaste de más'} <b>{fmtDinero(Math.abs(c.ahorro))}</b> ({pct(c.pct)}) frente a comprarlo todo en tu primera compra
      </Text>
    </Tooltip>
  );
}
