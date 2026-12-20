import { useEffect, useRef, useState } from 'react';
import type {
  EstadoWs,
  EventoWs,
  EventoWsConectado,
  EventoWsCuadroActualizado,
  NotificacionItem,
  SaludMotorResumen,
} from './tipos';

export interface OpcionesEventosWs {
  habilitado?: boolean;
  url?: string;
  reconexionMsInicial?: number;
  onConectado?: (evento: EventoWsConectado) => void;
  onNotificacionesNuevas?: (items: NotificacionItem[], ultimoId: number) => void;
  onSaludMotor?: (salud: SaludMotorResumen) => void;
  onCuadroActualizado?: (evento: EventoWsCuadroActualizado) => void;
}

export function construirUrlWsEventos(): string {
  const proto = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
  return `${proto}//${window.location.host}/ws/eventos`;
}

export function useEventosWs(opciones: OpcionesEventosWs): EstadoWs {
  const {
    habilitado = true,
    url,
    reconexionMsInicial = 1500,
    onConectado,
    onNotificacionesNuevas,
    onSaludMotor,
    onCuadroActualizado,
  } = opciones;

  const [estado, setEstado] = useState<EstadoWs>(habilitado ? 'conectando' : 'sin_conexion');

  const callbacksRef = useRef({ onConectado, onNotificacionesNuevas, onSaludMotor, onCuadroActualizado });
  callbacksRef.current = { onConectado, onNotificacionesNuevas, onSaludMotor, onCuadroActualizado };

  useEffect(() => {
    if (!habilitado || typeof WebSocket === 'undefined') {
      setEstado('sin_conexion');
      return;
    }

    let activo = true;
    let ws: WebSocket | null = null;
    let timerReconexion: number | null = null;
    let intento = 0;

    const destino = url ?? construirUrlWsEventos();

    const conectar = () => {
      if (!activo) return;
      setEstado(intento === 0 ? 'conectando' : 'reconectando');
      try {
        ws = new WebSocket(destino);
      } catch {
        programarReconexion();
        return;
      }

      ws.onopen = () => {
        if (!activo) return;
        intento = 0;
        setEstado('conectado');
      };

      ws.onmessage = (ev) => {
        if (!activo) return;
        try {
          const data = JSON.parse(String(ev.data)) as EventoWs;
          if (!data || typeof data !== 'object' || !('tipo' in data)) return;
          if (data.tipo === 'conectado') {
            callbacksRef.current.onConectado?.(data);
          } else if (data.tipo === 'notificaciones_nuevas') {
            callbacksRef.current.onNotificacionesNuevas?.(data.items ?? [], data.ultimo_id);
          } else if (data.tipo === 'cuadro_actualizado') {
            callbacksRef.current.onCuadroActualizado?.(data);
          } else if (data.tipo === 'salud_motor') {
            callbacksRef.current.onSaludMotor?.({
              activo: data.activo,
              sano: data.sano,
              motivo: data.motivo,
            });
          }
        } catch {
          // Ignora tramas malformadas sin tumbar el canal.
        }
      };

      ws.onerror = () => {
        // El cierre subsecuente disparará la reconexión controlada.
      };

      ws.onclose = () => {
        if (!activo) return;
        programarReconexion();
      };
    };

    const programarReconexion = () => {
      if (!activo) return;
      setEstado('reconectando');
      const espera = Math.min(10000, reconexionMsInicial * Math.pow(2, intento));
      intento += 1;
      timerReconexion = window.setTimeout(conectar, espera);
    };

    conectar();

    return () => {
      activo = false;
      if (timerReconexion !== null) {
        window.clearTimeout(timerReconexion);
      }
      if (ws && (ws.readyState === WebSocket.OPEN || ws.readyState === WebSocket.CONNECTING)) {
        ws.close();
      }
    };
  }, [habilitado, url, reconexionMsInicial]);

  return estado;
}
