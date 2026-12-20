import { ActionIcon, Box, Group } from '@mantine/core';
import type { NotificacionItem } from '../api/tipos';
import { CuerpoNotificacion } from './CuerpoNotificacion';
import { formatearHoraNy, iconosCanales } from './formato';

export interface TarjetaNotificacionProps {
  notificacion: NotificacionItem;
  activosFiltro: string[];
  esNueva: boolean;
  ahoraMs?: number;
  onBorrar?: (id: number) => void;
  borrando?: boolean;
}

export function TarjetaNotificacion({
  notificacion,
  activosFiltro,
  esNueva,
  ahoraMs,
  onBorrar,
  borrando = false,
}: TarjetaNotificacionProps) {
  const canales = iconosCanales(notificacion.canales);
  const hora = formatearHoraNy(notificacion.creada, ahoraMs);

  return (
    <Box
      component="article"
      data-testid={`notif-item-${notificacion.id}`}
      py="xs"
      style={{ borderBottom: '1px solid rgba(250, 250, 250, 0.08)' }}
    >
      <Group justify="space-between" align="flex-start" gap="xs" wrap="nowrap">
        <div style={{ flex: 1, minWidth: 0 }}>
          <div className="notif-titulo">{notificacion.titulo}</div>
          <CuerpoNotificacion notificacion={notificacion} activosFiltro={activosFiltro} />
          <div className="notif-hora" style={{ marginTop: '0.25rem' }}>
            {esNueva && (
              <>
                <span className="notif-nueva">● Nueva</span>
                {' · '}
              </>
            )}
            {hora}
            {canales ? ` · ${canales}` : ''}
          </div>
        </div>
        {onBorrar && (
          <ActionIcon
            variant="subtle"
            color="gray"
            size="sm"
            aria-label={`Borrar notificación ${notificacion.id}`}
            title="Borrar esta notificación"
            disabled={borrando}
            onClick={() => onBorrar(notificacion.id)}
          >
            ✕
          </ActionIcon>
        )}
      </Group>
    </Box>
  );
}
