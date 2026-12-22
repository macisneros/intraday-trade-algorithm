import { Box, Center, Loader, Stack, Text } from '@mantine/core';
import { useCargaMarco } from '../marco/cargaMarco';
import { useCargaReplay } from '../replay/cargaReplay';
import { useBloqueoUi } from '../util/bloqueoUi';
import { useEsperandoVelas } from '../velas/cargaVelas';

/**
 * Spinner grande y centrado de las pestañas del modo básico mientras llegan sus datos.
 * Si ya hay una capa de carga encima (cambio de marco, velas, Replay o escáner), solo guarda el hueco:
 * así no se ven dos spinners a la vez.
 */
export function CargaGrande({ texto }: { texto: string }) {
  const hayCapa = [useCargaMarco(), useEsperandoVelas(), useCargaReplay(), Boolean(useBloqueoUi())].some(Boolean);
  if (hayCapa) return <Box h={150} aria-hidden />;
  return (
    <Center py={60} role="status" aria-label={texto}>
      <Stack align="center" gap="xs">
        <Loader size="lg" />
        <Text size="sm" c="dimmed">
          {texto}
        </Text>
      </Stack>
    </Center>
  );
}
