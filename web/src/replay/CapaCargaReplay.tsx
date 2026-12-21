import { Loader, Paper, Stack, Text } from '@mantine/core';
import { useCargaReplay } from './cargaReplay';

/**
 * Capa que bloquea las pestañas mientras el ⏪ Modo Replay carga la siguiente vela.
 * Cubre solo el contenido (pestañas y paneles): la cabecera, ⚙️ Ajustes y las notificaciones siguen usables.
 */
export function CapaCargaReplay() {
  const cargando = useCargaReplay();
  if (!cargando) return null;
  return (
    <div
      role="status"
      aria-live="polite"
      aria-label="Cargando la siguiente vela del Replay"
      style={{
        position: 'absolute',
        inset: 0,
        zIndex: 100,
        minHeight: 240,
        backgroundColor: 'rgba(16, 17, 19, 0.55)',
        backdropFilter: 'blur(1.5px)',
        borderRadius: 'var(--mantine-radius-md)',
        cursor: 'wait',
      }}
    >
      {/* El indicador se queda a la vista aunque la página sea larga. */}
      <div style={{ position: 'sticky', top: '40vh', display: 'flex', justifyContent: 'center', paddingTop: 80 }}>
        <Paper withBorder shadow="md" radius="md" px="lg" py="md" style={{ borderColor: 'rgba(132, 94, 247, 0.6)' }}>
          <Stack gap={8} align="center">
            <Loader color="violet" size="md" />
            <Text size="sm">⏪ Cargando la siguiente vela…</Text>
          </Stack>
        </Paper>
      </div>
    </div>
  );
}
