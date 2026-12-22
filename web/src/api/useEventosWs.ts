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

/**
 * Una sola conexión por URL compartida por todas las pantallas que escuchan (cabecera, Radar, notificaciones,
 * Replay…), en vez de abrir una cada una. Se abre con el primer suscriptor y se cierra con el último.
 */
interface Suscriptor {
  callbacks: { current: Pick<OpcionesEventosWs, 'onConectado' | 'onNotificacionesNuevas' | 'onSaludMotor' | 'onCuadroActualizado'> };
  setEstado: (e: EstadoWs) => void;
}

interface ConexionCompartida {
  suscriptores: Set<Suscriptor>;
  estado: EstadoWs;
  ultimoConectado: EventoWsConectado | null;
  cerrar: () => void;
}

const conexiones = new Map<string, ConexionCompartida>();

function abrirConexion(destino: string, reconexionMsInicial: number): ConexionCompartida {
  let activo = true;
  let ws: WebSocket | null = null;
  let timerReconexion: number | null = null;
  let intento = 0;

  const con: ConexionCompartida = {
    suscriptores: new Set(),
    estado: 'conectando',
    ultimoConectado: null,
    cerrar: () => {
      activo = false;
      if (timerReconexion !== null) window.clearTimeout(timerReconexion);
      if (ws && (ws.readyState === WebSocket.OPEN || ws.readyState === WebSocket.CONNECTING)) ws.close();
    },
  };

  const fijarEstado = (e: EstadoWs) => {
    con.estado = e;
    for (const s of con.suscriptores) s.setEstado(e);
  };
  const cadaUno = (fn: (cb: Suscriptor['callbacks']['current']) => void) => {
    for (const s of Array.from(con.suscriptores)) {
      try {
        fn(s.callbacks.current);
      } catch {
        // Un suscriptor con error no impide avisar a los demás.
      }
    }
  };

  const programarReconexion = () => {
    if (!activo) return;
    fijarEstado('reconectando');
    const espera = Math.min(10000, reconexionMsInicial * Math.pow(2, intento));
    intento += 1;
    timerReconexion = window.setTimeout(conectar, espera);
  };

  function conectar() {
    if (!activo) return;
    fijarEstado(intento === 0 ? 'conectando' : 'reconectando');
    try {
      ws = new WebSocket(destino);
    } catch {
      programarReconexion();
      return;
    }
    ws.onopen = () => {
      if (!activo) return;
      intento = 0;
      fijarEstado('conectado');
    };
    ws.onmessage = (ev) => {
      if (!activo) return;
      let data: EventoWs;
      try {
        data = JSON.parse(String(ev.data)) as EventoWs;
      } catch {
        return; // Ignora tramas malformadas sin tumbar el canal.
      }
      if (!data || typeof data !== 'object' || !('tipo' in data)) return;
      if (data.tipo === 'conectado') {
        con.ultimoConectado = data;
        cadaUno((cb) => cb.onConectado?.(data as EventoWsConectado));
      } else if (data.tipo === 'notificaciones_nuevas') {
        cadaUno((cb) => cb.onNotificacionesNuevas?.(data.items ?? [], data.ultimo_id));
      } else if (data.tipo === 'cuadro_actualizado') {
        cadaUno((cb) => cb.onCuadroActualizado?.(data as EventoWsCuadroActualizado));
      } else if (data.tipo === 'salud_motor') {
        const salud: SaludMotorResumen = { activo: data.activo, sano: data.sano, motivo: data.motivo };
        cadaUno((cb) => cb.onSaludMotor?.(salud));
      }
    };
    ws.onerror = () => {
      // El cierre subsecuente disparará la reconexión controlada.
    };
    ws.onclose = () => {
      if (!activo) return;
      programarReconexion();
    };
  }

  conectar();
  return con;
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
    const destino = url ?? construirUrlWsEventos();
    let con = conexiones.get(destino);
    if (!con) {
      con = abrirConexion(destino, reconexionMsInicial);
      conexiones.set(destino, con);
    }
    const yo: Suscriptor = { callbacks: callbacksRef, setEstado };
    con.suscriptores.add(yo);
    setEstado(con.estado);
    // Quien se suscribe con la conexión ya abierta recibe también el último «conectado» (salud del motor).
    if (con.ultimoConectado) callbacksRef.current.onConectado?.(con.ultimoConectado);
    const actual = con;
    return () => {
      actual.suscriptores.delete(yo);
      if (actual.suscriptores.size === 0) {
        actual.cerrar();
        if (conexiones.get(destino) === actual) conexiones.delete(destino);
      }
    };
  }, [habilitado, url, reconexionMsInicial]);

  return estado;
}
