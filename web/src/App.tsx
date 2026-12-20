import { Badge, Container, Group, Stack, Text, Title } from '@mantine/core';
import { PanelNotificaciones } from './notificaciones/PanelNotificaciones';

export function App() {
  return (
    <Container size="sm" py="lg">
      <Stack gap="md">
        <Group justify="space-between" align="center">
          <div>
            <Title order={3}>Warren Strategy</Title>
            <Text size="xs" c="dimmed">
              Panel de notificaciones · modo solo lectura
            </Text>
          </div>
          <Badge variant="outline" color="gray" size="sm">
            Notificaciones
          </Badge>
        </Group>

        <PanelNotificaciones />
      </Stack>
    </Container>
  );
}
