import type { NotificacionItem } from '../api/tipos';
import { verActivoEnGrafico } from '../grafico/pedirActivo';
import { activoUnico } from './formato';

/** Título de la notificación: si es de un solo activo, al pulsarlo se abre en el Gráfico. */
export function TituloNotificacion({ notificacion, onIr }: { notificacion: NotificacionItem; onIr?: () => void }) {
  const { titulo } = notificacion;
  const ticker = activoUnico(notificacion);
  if (!ticker) return <div className="notif-titulo">{titulo}</div>;
  return (
    <button
      type="button"
      className="notif-titulo notif-titulo-enlace"
      title={`Ver ${ticker} en el gráfico`}
      onClick={() => {
        verActivoEnGrafico(ticker);
        onIr?.();
      }}
    >
      {titulo}
    </button>
  );
}
