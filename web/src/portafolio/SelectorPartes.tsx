import { useState } from 'react';
import { Box, Button, Popover, Select, Stack, Text } from '@mantine/core';
import { PARTES } from './partes';
import type { OpcionesPartes } from './seguimiento';
import { cuantasTexto } from '../util/pares';

/** `enTotal`: contando lo que ya lleva; si no, son compras desde ahora. `iguales` (con `enTotal`): lo que falta en partes
 * iguales; si no, la siguiente completa la parte empezada. */
export type Cambiar = (ticker: string, n: number, enTotal: boolean, iguales?: boolean) => void;
export type Opciones = (ticker: string, n: number) => OpcionesPartes | null;

/** Al cambiarlas con algo ya comprado, pregunta cómo contarlas. Sin elegir, se quedan como estaban. */
export function SelectorPartes({ ticker, valor, ocupado, cambiar, opciones }: { ticker: string; valor: number; ocupado: boolean; cambiar: Cambiar; opciones: Opciones }) {
  const [pide, setPide] = useState<{ n: number; o: OpcionesPartes } | null>(null);
  const elegir = (enTotal: boolean, iguales = false) => {
    if (pide) cambiar(ticker, pide.n, enTotal, iguales);
    setPide(null);
  };
  const compra = (n: number) => `${pide?.o.venta ? 'venta' : 'compra'}${n === 1 ? '' : 's'}`;
  return (
    <Popover opened={pide !== null} onChange={(v) => !v && setPide(null)} position="bottom" withArrow trapFocus transitionProps={{ duration: 0 }}>
      <Popover.Target>
        <Box w={104}>
          <Select
            size="xs"
            allowDeselect={false}
            disabled={ocupado}
            aria-label={`Partes de ${ticker}`}
            data={PARTES}
            value={String(valor)}
            // También al elegir las que ya tenía, que no es un cambio: así se puede pasar de una forma de contarlas a la otra.
            onOptionSubmit={(v) => {
              const o = opciones(ticker, Number(v));
              if (o) setPide({ n: Number(v), o });
              else if (Number(v) !== valor) cambiar(ticker, Number(v), false);
            }}
          />
        </Box>
      </Popover.Target>
      <Popover.Dropdown maw={320}>
        {pide ? (
          <Stack gap="xs">
            <Text size="sm">
              Ya hiciste {pide.o.hechas} {compra(pide.o.hechas)} de <b>{ticker}</b> y {pide.o.faltan === 1 ? 'falta' : 'faltan'} {cuantasTexto(pide.o.faltan, ticker)}. ¿Cómo lo repartimos?
            </Text>
            <Button size="xs" variant="light" h="auto" py={4} styles={{ label: { whiteSpace: 'normal', textAlign: 'left' } }} onClick={() => elegir(false)}>
              {pide.o.mas.compras} {compra(pide.o.mas.compras)} más · {pide.o.mas.cada}
              {pide.o.mas.compras > 1 ? ' cada una' : ''}
            </Button>
            <Button size="xs" variant="light" h="auto" py={4} styles={{ label: { whiteSpace: 'normal', textAlign: 'left' } }} onClick={() => elegir(true)}>
              {pide.n} en total, {pide.o.total.compras === 1 ? 'queda' : 'quedan'} {pide.o.total.compras} · {pide.o.total.cada}
              {pide.o.total.compras > 1 ? ' cada una' : ''}
            </Button>
            {pide.o.iguales ? (
              <Button size="xs" variant="light" h="auto" py={4} styles={{ label: { whiteSpace: 'normal', textAlign: 'left' } }} onClick={() => elegir(true, true)}>
                {pide.n} en total, {pide.o.iguales.compras === 1 ? 'queda' : 'quedan'} {pide.o.iguales.compras} iguales · {pide.o.iguales.cada}
                {pide.o.iguales.compras > 1 ? ' cada una' : ''}
              </Button>
            ) : null}
          </Stack>
        ) : null}
      </Popover.Dropdown>
    </Popover>
  );
}
