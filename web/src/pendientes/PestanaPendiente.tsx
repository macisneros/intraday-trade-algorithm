import { Alert, List, Paper, Stack, Text, Title } from '@mantine/core';

import type { DescripcionPestana } from './descripciones';

/** Pestaña aún no migrada: muestra qué tendrá y dónde usarla mientras tanto. */
export function PestanaPendiente({ titulo, resumen, contenido }: DescripcionPestana) {
  return (
    <Stack gap="md">
      <div>
        <Title order={4}>{titulo}</Title>
        <Text size="sm" c="dimmed">
          {resumen}
        </Text>
      </div>
      <Alert color="yellow" variant="light" title="🚧 En construcción en la app React">
        Por ahora úsala en la app Streamlit, donde funciona completa. Aquí aparecerá con lo mismo:
      </Alert>
      <Paper withBorder p="md" radius="md">
        <List size="sm" spacing={6}>
          {contenido.map((c) => (
            <List.Item key={c}>{c}</List.Item>
          ))}
        </List>
      </Paper>
    </Stack>
  );
}
