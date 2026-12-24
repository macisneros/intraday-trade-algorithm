import { useEffect, useState } from 'react';
import { Button, Group, Text, Tooltip } from '@mantine/core';

interface Props {
  etiqueta: string;
  ayuda: string;
  desactivado: boolean;
  guardar: () => Promise<unknown>;
}

/** 📸 Guarda en las capturas lo que tiene al lado y dice dónde quedó. */
export function BotonCaptura({ etiqueta, ayuda, desactivado, guardar }: Props) {
  const [guardando, setGuardando] = useState(false);
  const [aviso, setAviso] = useState<{ color: string; texto: string } | null>(null);

  useEffect(() => {
    if (aviso?.color !== 'green') return;
    const id = window.setTimeout(() => setAviso(null), 6000);
    return () => window.clearTimeout(id);
  }, [aviso]);

  const alPulsar = async () => {
    setGuardando(true);
    setAviso(null);
    try {
      await guardar();
      setAviso({ color: 'green', texto: '✅ Guardado en 💾 Portafolios' });
    } catch (e) {
      setAviso({ color: 'red', texto: e instanceof Error ? e.message : 'No se pudo guardar el portafolio.' });
    } finally {
      setGuardando(false);
    }
  };

  return (
    <Group gap="xs" wrap="nowrap">
      {aviso ? (
        <Text size="xs" c={aviso.color}>
          {aviso.texto}
        </Text>
      ) : null}
      <Tooltip label={ayuda} multiline w={300} withArrow openDelay={300}>
        <span>
          <Button size="xs" variant="light" loading={guardando} disabled={desactivado} onClick={() => void alPulsar()}>
            {etiqueta}
          </Button>
        </span>
      </Tooltip>
    </Group>
  );
}
