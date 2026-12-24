import type { ReactNode } from 'react';
import { Alert, Button, Group, Loader, Stack, Text } from '@mantine/core';
import { renderAyuda } from '../radar/AyudaMarkdown';

interface Props {
  /** Qué es, en una o dos frases. */
  texto: string;
  controles?: ReactNode;
  cargando: boolean;
  /** Lo que se ve es de antes del último cambio: se atenúa. */
  viejo: boolean;
  error: string | null;
  reintentar: () => void;
  avisos?: string[];
  children: ReactNode;
}

/** Lo común de cada análisis: explicación, opciones, carga, error y avisos. */
export function MarcoAnalisis({ texto, controles, cargando, viejo, error, reintentar, avisos = [], children }: Props) {
  return (
    <Stack gap="sm">
      <Text size="xs" c="dimmed">
        {texto}
      </Text>
      {controles || cargando ? (
        <Group align="flex-end" gap="sm" wrap="wrap">
          {controles}
          {cargando ? (
            <Group gap={6} mb={8}>
              <Loader size="xs" />
              <Text size="xs" c="dimmed">
                Calculando…
              </Text>
            </Group>
          ) : null}
        </Group>
      ) : null}
      {error ? (
        <Alert color="red" variant="light" p="xs">
          <Group justify="space-between" gap="sm">
            <Text size="sm">{error}</Text>
            <Button size="compact-xs" variant="default" onClick={reintentar}>
              Reintentar
            </Button>
          </Group>
        </Alert>
      ) : null}
      {error ? null : (
        <Stack gap="sm" style={viejo ? { opacity: 0.5 } : undefined}>
          {children}
          {avisos.map((a) => (
            <Alert key={a} color="yellow" variant="light" p="xs">
              <Text size="sm">{renderAyuda(a)}</Text>
            </Alert>
          ))}
        </Stack>
      )}
    </Stack>
  );
}
