import { Loader, Paper, Stack, Text } from '@mantine/core';
import type { ReactNode } from 'react';

/**
 * Capa que bloquea las pestañas mientras algo carga (vela del ⏪ Replay, velas nuevas, cambio de marco).
 * Cubre solo el contenido (pestañas y paneles); el indicador se queda a la vista aunque la página sea larga.
 */
export function CapaBloqueo({
  etiqueta,
  texto,
  detalle,
  color,
  colorLoader,
}: {
  etiqueta: string;
  texto: ReactNode;
  detalle?: ReactNode;
  /** Color del borde de la tarjeta (CSS). */
  color?: string;
  /** Color de Mantine del spinner. */
  colorLoader?: string;
}) {
  return (
    <div
      role="status"
      aria-live="polite"
      aria-label={etiqueta}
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
      <div style={{ position: 'sticky', top: '40vh', display: 'flex', justifyContent: 'center', paddingTop: 80 }}>
        <Paper
          withBorder
          shadow="md"
          radius="md"
          px="lg"
          py="md"
          maw={360}
          style={color ? { borderColor: color } : undefined}
        >
          <Stack gap={8} align="center">
            <Loader color={colorLoader} size="md" />
            <Text size="sm" ta="center">
              {texto}
            </Text>
            {detalle ? (
              <Text size="xs" c="dimmed" ta="center">
                {detalle}
              </Text>
            ) : null}
          </Stack>
        </Paper>
      </div>
    </div>
  );
}
