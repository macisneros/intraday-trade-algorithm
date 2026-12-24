import { ActionIcon, Button, Group, Select, Stack, Text, Tooltip } from '@mantine/core';
import type { Opinion, ParametrosOptimizar } from '../api/tipos';
import { CampoNumero } from '../util/CampoNumero';
import { CampoPct } from './CampoPct';
import { CONFIANZAS, LIMITES } from './optimizar';

interface Props {
  tickers: string[];
  prefs: Required<ParametrosOptimizar>;
  cambiar: (parcial: Partial<ParametrosOptimizar>) => void;
}

const MAX = 50;

/** 🧠 Lo que tú crees que hará cada activo, para Black-Litterman. */
export function EditorOpiniones({ tickers, prefs, cambiar }: Props) {
  const lista = prefs.opiniones;
  const poner = (i: number, parcial: Partial<Opinion>) =>
    cambiar({ opiniones: lista.map((o, k) => (k === i ? { ...o, ...parcial } : o)) });
  // Una opinión de un activo que ya no está en el portafolio se conserva por si vuelve.
  const opciones = (actual: string, sin = '') =>
    [...new Set([...(actual ? [actual] : []), ...tickers])].filter((t) => t !== sin).sort((a, b) => a.localeCompare(b));
  return (
    <Stack gap="xs">
      <Text fw={600} size="sm">
        🧠 Tus opiniones
      </Text>
      <Text size="xs" c="dimmed">
        Di cuánto crees que subirá o bajará el precio de un activo en un año, o cuánto más que otro. Los demás se quedan en lo que les
        toca por su riesgo.
      </Text>
      {lista.map((o, i) => (
        <Group key={i} align="flex-end" gap="xs" wrap="wrap">
          <Select
            label="Activo"
            w={110}
            searchable
            allowDeselect={false}
            data={opciones(o.activo, o.contra)}
            value={o.activo}
            onChange={(v) => v && poner(i, { activo: v })}
          />
          <CampoNumero
            limitar
            label="Rendirá"
            w={110}
            suffix=" %"
            min={-100}
            max={500}
            step={1}
            decimalScale={1}
            value={o.rendimiento}
            onChange={(v) => poner(i, { rendimiento: v })}
          />
          <Select
            label="Comparado con"
            w={150}
            searchable
            allowDeselect={false}
            data={[{ value: '', label: 'nadie: al año' }, ...opciones(o.contra, o.activo).map((t) => ({ value: t, label: `más que ${t}` }))]}
            value={o.contra}
            onChange={(v) => poner(i, { contra: v ?? '' })}
          />
          <Tooltip label="Lo seguro que estás: con más confianza, tu opinión mueve más el reparto." multiline w={260} withArrow openDelay={300}>
            <Select
              label="Confianza"
              w={110}
              allowDeselect={false}
              data={CONFIANZAS}
              value={String(o.confianza)}
              onChange={(v) => v && poner(i, { confianza: Number(v) })}
            />
          </Tooltip>
          <ActionIcon
            variant="subtle"
            color="gray"
            mb={4}
            aria-label={`Quitar la opinión sobre ${o.activo}`}
            onClick={() => cambiar({ opiniones: lista.filter((_, k) => k !== i) })}
          >
            🗑️
          </ActionIcon>
        </Group>
      ))}
      <Group align="flex-end" gap="sm">
        <Button
          variant="default"
          size="xs"
          mb={2}
          disabled={!tickers.length || lista.length >= MAX}
          onClick={() => {
            const libre = tickers.find((t) => !lista.some((o) => o.activo === t)) ?? tickers[0];
            cambiar({ opiniones: [...lista, { activo: libre, contra: '', rendimiento: 10, confianza: 50 }] });
          }}
        >
          ➕ Añadir opinión
        </Button>
        <CampoPct
          titulo="Prima del mercado"
          ayuda="Lo que se espera que la bolsa rinda al año por encima de la tasa libre de riesgo. Lo habitual es entre 4 % y 6 %."
          valor={prefs.prima_mercado}
          max={LIMITES.prima_mercado[1]}
          onCambio={(v) => cambiar({ prima_mercado: v })}
        />
      </Group>
    </Stack>
  );
}
