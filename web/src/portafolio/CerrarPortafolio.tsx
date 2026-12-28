import { useState } from 'react';
import { ActionIcon, Button, Group, Popover, Stack, Text, Tooltip } from '@mantine/core';
import { cerrarPortafolio } from '../api/cliente';
import type { CapturaPortafolio } from '../api/tipos';
import { avisarPosicionesCambiadas } from '../basico/recargaSenales';

/** 🏁 Da por terminado un portafolio (o, si ya lo está, lo reabre). Con posiciones abiertas no se puede: dice cuáles faltan.
 * `onAbrir`: por si se cerró alguna en otra ventana. */
export function CerrarPortafolio({ c, onAbrir, onCambio }: { c: Pick<CapturaPortafolio, 'id' | 'nombre' | 'cerrado' | 'abiertas'>; onAbrir?: () => void; onCambio?: () => void }) {
  const [abierto, setAbierto] = useState(false);
  const [enviando, setEnviando] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const cerrado = Boolean(c.cerrado);
  const quedan = c.abiertas ?? [];

  const enviar = async () => {
    setEnviando(true);
    setError(null);
    try {
      await cerrarPortafolio(c.id, !cerrado);
      setAbierto(false);
      onCambio?.();
      avisarPosicionesCambiadas(); // el Diario enseña los cerrados
    } catch (e) {
      setError(e instanceof Error ? e.message : 'No se pudo guardar.');
    }
    setEnviando(false);
  };

  return (
    <Popover opened={abierto} onChange={setAbierto} position="bottom-end" withArrow trapFocus transitionProps={{ duration: 0 }}>
      <Popover.Target>
        <Tooltip label={cerrado ? 'Reabrir' : 'Cerrar portafolio'} withArrow openDelay={300} disabled={abierto}>
          <ActionIcon
            variant="subtle"
            color="gray"
            mr={6}
            aria-label={`${cerrado ? 'Reabrir' : 'Cerrar'} ${c.nombre}`}
            onClick={() => {
              setError(null);
              if (!abierto) onAbrir?.();
              setAbierto(!abierto);
            }}
          >
            {cerrado ? '↩️' : '🏁'}
          </ActionIcon>
        </Tooltip>
      </Popover.Target>
      <Popover.Dropdown maw={320}>
        <Stack gap="xs">
          {quedan.length && !cerrado ? (
            <Text size="sm">
              Para cerrar <b>{c.nombre}</b>, primero cierra en Posiciones lo que tiene abierto: <b>{quedan.join(', ')}</b>.
            </Text>
          ) : (
            <Text size="sm">
              {cerrado ? '¿Reabrir' : '¿Cerrar'} <b>{c.nombre}</b>?{' '}
              {cerrado ? 'Volverá a Portafolio y a proponer compras.' : 'Pasa con su resultado final a «Portafolios», en el Diario de Posiciones. Desde ahí puedes reabrirlo.'}
            </Text>
          )}
          {error ? (
            <Text size="xs" c="red">
              {error}
            </Text>
          ) : null}
          <Group gap="xs" justify="flex-end">
            <Button size="compact-xs" variant="default" disabled={enviando} onClick={() => setAbierto(false)}>
              {quedan.length && !cerrado ? 'Entendido' : 'Cancelar'}
            </Button>
            {quedan.length && !cerrado ? null : (
              <Button size="compact-xs" loading={enviando} onClick={() => void enviar()}>
                {cerrado ? 'Sí, reabrir' : 'Sí, cerrar'}
              </Button>
            )}
          </Group>
        </Stack>
      </Popover.Dropdown>
    </Popover>
  );
}
