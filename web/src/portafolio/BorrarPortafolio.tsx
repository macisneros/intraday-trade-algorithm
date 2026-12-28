import { useState } from 'react';
import { ActionIcon, Button, Group, Popover, Stack, Text, Tooltip } from '@mantine/core';
import { eliminarCapturasPortafolio } from '../api/cliente';
import type { CapturaPortafolio } from '../api/tipos';

/** 🗑️ Elimina un portafolio guardado, después de confirmarlo. */
export function BorrarPortafolio({ c, conPosiciones, onEliminado }: { c: Pick<CapturaPortafolio, 'id' | 'nombre'>; conPosiciones: boolean; onEliminado: () => void }) {
  const [abierto, setAbierto] = useState(false);
  const [borrando, setBorrando] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const eliminar = async () => {
    setBorrando(true);
    setError(null);
    try {
      await eliminarCapturasPortafolio([c.id]);
      onEliminado();
    } catch (e) {
      setError(e instanceof Error ? e.message : 'No se pudo eliminar.');
      setBorrando(false);
    }
  };

  return (
    <Popover opened={abierto} onChange={setAbierto} position="bottom-end" withArrow trapFocus>
      <Popover.Target>
        <Tooltip label="Eliminar" withArrow openDelay={300} disabled={abierto}>
          <ActionIcon
            variant="subtle"
            color="red"
            mr={6}
            aria-label={`Eliminar ${c.nombre}`}
            onClick={() => {
              setError(null);
              setAbierto(!abierto);
            }}
          >
            🗑️
          </ActionIcon>
        </Tooltip>
      </Popover.Target>
      <Popover.Dropdown maw={320}>
        <Stack gap="xs">
          <Text size="sm">
            ¿Eliminar <b>{c.nombre}</b>? No se puede deshacer.{conPosiciones ? ' Tus posiciones no se borran.' : ''}
          </Text>
          {error ? (
            <Text size="xs" c="red">
              {error}
            </Text>
          ) : null}
          <Group gap="xs" justify="flex-end">
            <Button size="compact-xs" variant="default" disabled={borrando} onClick={() => setAbierto(false)}>
              Cancelar
            </Button>
            <Button size="compact-xs" color="red" loading={borrando} onClick={() => void eliminar()}>
              Sí, eliminar
            </Button>
          </Group>
        </Stack>
      </Popover.Dropdown>
    </Popover>
  );
}
