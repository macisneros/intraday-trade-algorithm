import { ActionIcon, Button, Group } from '@mantine/core';
import type { NotificacionItem } from '../api/tipos';
import { CuerpoNotificacion } from './CuerpoNotificacion';
import { formatearHoraNy } from './formato';
import { inferirTono, type TonoNotificacion } from './sonidos';
import { TituloNotificacion } from './TituloNotificacion';

const COLOR_BORDE_TONO: Record<TonoNotificacion, string> = {
  buy: '#00c853',
  sell: '#ff5252',
  urgent: '#ff1744',
  warning: '#ffb300',
  price: '#4dabf7',
  test: '#8ab4f8',
};

export interface PropsToasts {
  toasts: NotificacionItem[];
  sidebarAbierto: boolean;
  onCerrar: (id: number) => void;
  onCerrarTodos: () => void;
}

/**
 * Pila fija de avisos flotantes del navegador (tarjetas con borde por tono, cuerpo colapsable y botón ✕).
 * Se desplaza a la izquierda cuando el sidebar derecho de notificaciones está abierto.
 */
export function ToastsNotificaciones({ toasts, sidebarAbierto, onCerrar, onCerrarTodos }: PropsToasts) {
  if (toasts.length === 0) return null;

  return (
    <div
      className={`notif-toast-stack${sidebarAbierto ? ' con-sidebar' : ''}`}
      role="region"
      aria-label="Avisos recientes"
      aria-live="polite"
    >
      {toasts.length > 1 && (
        <Group justify="flex-end" className="notif-toast-header">
          <Button size="compact-xs" variant="default" onClick={onCerrarTodos}>
            Cerrar todos ({toasts.length})
          </Button>
        </Group>
      )}
      {toasts.map((item) => {
        const tono = inferirTono(item.titulo, item.mensaje, item.tipo);
        const colorBorde = COLOR_BORDE_TONO[tono];
        return (
          <div
            key={item.id}
            className="notif-toast-card"
            data-testid={`notif-toast-${item.id}`}
            style={{ borderLeftColor: colorBorde }}
          >
            <Group justify="space-between" align="flex-start" gap="xs" wrap="nowrap">
              <div style={{ flex: 1, minWidth: 0 }}>
                <TituloNotificacion notificacion={item} onIr={() => onCerrar(item.id)} />
                <CuerpoNotificacion notificacion={item} activosFiltro={[]} />
                <div className="notif-hora" style={{ marginTop: '0.2rem' }}>
                  {formatearHoraNy(item.creada)}
                </div>
              </div>
              <ActionIcon
                size="xs"
                variant="subtle"
                color="gray"
                aria-label={`Cerrar aviso ${item.id}`}
                onClick={() => onCerrar(item.id)}
              >
                ✕
              </ActionIcon>
            </Group>
          </div>
        );
      })}
    </div>
  );
}
