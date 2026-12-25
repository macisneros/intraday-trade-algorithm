import { useState } from 'react';
import { Box, Button, Popover, Select, Stack, Text } from '@mantine/core';
import { PARTES } from './partes';
import type { OpcionesPartes } from './seguimiento';

/** `enTotal`: contando las compras que ya lleva; si no, son compras desde ahora. */
export type Cambiar = (ticker: string, n: number, enTotal: boolean) => void;
export type Opciones = (ticker: string, n: number) => OpcionesPartes | null;

/** Al cambiarlas con algo ya comprado, pregunta cómo contarlas. Sin elegir, se quedan como estaban. */
export function SelectorPartes({ ticker, valor, ocupado, cambiar, opciones }: { ticker: string; valor: number; ocupado: boolean; cambiar: Cambiar; opciones: Opciones }) {
  const [pide, setPide] = useState<{ n: number; o: OpcionesPartes } | null>(null);
  const elegir = (enTotal: boolean) => {
    if (pide) cambiar(ticker, pide.n, enTotal);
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
            onChange={(v) => {
              if (!v) return;
              const o = opciones(ticker, Number(v));
              if (o) setPide({ n: Number(v), o });
              else cambiar(ticker, Number(v), false);
            }}
          />
        </Box>
      </Popover.Target>
      <Popover.Dropdown maw={320}>
        {pide ? (
          <Stack gap="xs">
            <Text size="sm">
              Ya hiciste {pide.o.hechas} {compra(pide.o.hechas)} de <b>{ticker}</b> y {pide.o.faltan === 1 ? 'falta' : 'faltan'} {Number(pide.o.faltan.toFixed(4))}{' '}
              {pide.o.faltan === 1 ? 'acción' : 'acciones'}. ¿Cómo lo repartimos?
            </Text>
            <Button size="xs" variant="light" onClick={() => elegir(false)}>
              {pide.o.mas.compras} {compra(pide.o.mas.compras)} más · {pide.o.mas.cada}
              {pide.o.mas.compras > 1 ? ' cada una' : ''}
            </Button>
            <Button size="xs" variant="light" onClick={() => elegir(true)}>
              {pide.n} en total, {pide.o.total.compras === 1 ? 'queda' : 'quedan'} {pide.o.total.compras} · {pide.o.total.cada}
              {pide.o.total.compras > 1 ? ' cada una' : ''}
            </Button>
          </Stack>
        ) : null}
      </Popover.Dropdown>
    </Popover>
  );
}
