import { useCallback, useEffect, useRef, useState } from 'react';
import { marcarNotificacionesVistas, obtenerConfig, obtenerEstadoReplay, obtenerNotificaciones } from '../api/cliente';
import type { NotificacionItem } from '../api/tipos';
import { useEventosWs } from '../api/useEventosWs';
import { PanelNotificaciones } from './PanelNotificaciones';
import { ToastsNotificaciones } from './ToastsNotificaciones';
import { inferirTono, registrarDesbloqueoAudio, reproducirTono } from './sonidos';

const MAX_TOASTS = 6;

export interface SidebarNotificacionesProps {
  wsHabilitado?: boolean;
  wsUrl?: string;
}

/**
 * Pestaña vertical fija en el borde derecho del navegador que abre un sidebar deslizable
 * con el historial de notificaciones (igual que `ui/panel_notificaciones.py` en Streamlit).
 */
export function SidebarNotificaciones({ wsHabilitado = true, wsUrl }: SidebarNotificacionesProps) {
  const [abierto, setAbierto] = useState(false);
  const [noVistas, setNoVistas] = useState(0);
  const [vistoId, setVistoId] = useState(0);
  const [vistoAlAbrir, setVistoAlAbrir] = useState<number | null>(null);
  const [toasts, setToasts] = useState<NotificacionItem[]>([]);
  const idsContadosRef = useRef<Set<number>>(new Set());
  const idsToastRef = useRef<Set<number>>(new Set());
  // Como en Streamlit: sin elección guardada, el navegador no avisa (se activa en 🔔 Notificaciones / 🎯 Alertas).
  const prefsBrowserRef = useRef({
    senales: false,
    alertas: false,
    sonidoSenales: true,
    sonidoAlertas: true,
  });
  // En Modo Replay no se muestran avisos en el navegador (Streamlit los pausa); siguen en el historial.
  const replayRef = useRef(false);

  useEffect(() => {
    registrarDesbloqueoAudio();
  }, []);

  // Carga preferencias de avisos en navegador desde /api/config.
  const cargarPrefsBrowser = useCallback((signal?: AbortSignal) => {
    obtenerConfig(signal)
      .then((res) => {
        const c = res.config ?? {};
        prefsBrowserRef.current = {
          senales: c.ntfy_activo !== false && c.browser_notif_senales === true,
          alertas: c.ntfy_alertas_precio !== false && c.browser_notif_alertas === true,
          sonidoSenales: c.browser_sonido_senales !== false,
          sonidoAlertas: c.browser_sonido_alertas !== false,
        };
      })
      .catch(() => {
        // Mantiene valores por defecto si aún no hay config.
      });
  }, []);

  // Permite disparar un aviso de prueba (toast + tono) desde Ajustes > Notificaciones.
  useEffect(() => {
    const onPrueba = (ev: Event) => {
      const det = (ev as CustomEvent<{ titulo?: string; mensaje?: string }>).detail ?? {};
      const item: NotificacionItem = {
        id: -Date.now(),
        creada: Date.now() / 1000,
        tipo: 'Prueba',
        marco: '',
        activo: '',
        activos: [],
        titulo: det.titulo ?? '🔔 Aviso de prueba (Warren Strategy)',
        mensaje: det.mensaje ?? 'Las notificaciones y el sonido del navegador están funcionando correctamente.',
        canales: ['navegador'],
      };
      setToasts((prev) => [item, ...prev].slice(0, MAX_TOASTS));
      reproducirTono('test');
    };
    window.addEventListener('warren:toast-prueba', onPrueba);
    return () => window.removeEventListener('warren:toast-prueba', onPrueba);
  }, []);

  const cargarReplay = useCallback((signal?: AbortSignal) => {
    obtenerEstadoReplay(undefined, signal)
      .then((r) => {
        replayRef.current = Boolean(r.modo_replay);
      })
      .catch(() => {
        // Sin API todavía: se asume en vivo.
      });
  }, []);

  useEffect(() => {
    const ctrl = new AbortController();
    cargarPrefsBrowser(ctrl.signal);
    cargarReplay(ctrl.signal);
    const onCfg = () => {
      cargarPrefsBrowser();
      cargarReplay();
    };
    const onReplay = () => cargarReplay();
    window.addEventListener('warren:config-actualizada', onCfg);
    window.addEventListener('warren:replay-cambiado', onReplay);
    return () => {
      ctrl.abort();
      window.removeEventListener('warren:config-actualizada', onCfg);
      window.removeEventListener('warren:replay-cambiado', onReplay);
    };
  }, [cargarPrefsBrowser, cargarReplay]);

  const despacharToasts = useCallback((entrantes: NotificacionItem[]) => {
    const prefs = prefsBrowserRef.current;
    if (replayRef.current) return;
    const paraMostrar: NotificacionItem[] = [];
    for (const item of entrantes) {
      if (idsToastRef.current.has(item.id)) continue;
      const esPrecio = (item.tipo || '').toLowerCase() === 'precio';
      const habilitado = esPrecio ? prefs.alertas : prefs.senales;
      if (!habilitado) continue;
      idsToastRef.current.add(item.id);
      paraMostrar.push(item);
    }
    if (paraMostrar.length === 0) return;

    setToasts((prev) => {
      const vistos = new Set(prev.map((t) => t.id));
      const combinados = [...paraMostrar.filter((t) => !vistos.has(t.id)), ...prev];
      return combinados.slice(0, MAX_TOASTS);
    });

    const primera = paraMostrar[0];
    const esPrecio = (primera.tipo || '').toLowerCase() === 'precio';
    const conSonido = esPrecio ? prefs.sonidoAlertas : prefs.sonidoSenales;
    if (conSonido) {
      reproducirTono(inferirTono(primera.titulo, primera.mensaje, primera.tipo));
    }
    if (
      typeof window !== 'undefined' &&
      'Notification' in window &&
      window.Notification.permission === 'granted' &&
      typeof document !== 'undefined' &&
      document.hidden
    ) {
      try {
        new window.Notification(primera.titulo, {
          body: primera.mensaje.slice(0, 240),
          tag: `warren-${primera.id}`,
        });
      } catch {
        // Ignorado si el navegador bloquea Notification().
      }
    }
  }, []);

  // Carga inicial ligera para mostrar el contador "(N)" en la pestaña del borde derecho.
  useEffect(() => {
    const ctrl = new AbortController();
    obtenerNotificaciones({ limite: 1, offset: 0 }, ctrl.signal)
      .then((res) => {
        setNoVistas(res.no_vistas);
        setVistoId(res.visto_id);
        for (const it of res.items) idsContadosRef.current.add(it.id);
      })
      .catch(() => {
        // Sin API todavía: la pestaña sigue disponible igualmente.
      });
    return () => ctrl.abort();
  }, []);

  // Cerrar con Escape cuando está abierto.
  useEffect(() => {
    if (!abierto) return;
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') setAbierto(false);
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [abierto]);

  // Mientras el sidebar está cerrado, escucha WebSocket para incrementar el contador en vivo y mostrar toasts.
  const onNuevasCerrado = useCallback(
    (entrantes: NotificacionItem[]) => {
      let nuevas = 0;
      const recien: NotificacionItem[] = [];
      for (const item of entrantes) {
        if (!idsContadosRef.current.has(item.id)) {
          idsContadosRef.current.add(item.id);
          nuevas += 1;
          recien.push(item);
        }
      }
      if (nuevas > 0) {
        setNoVistas((prev) => prev + nuevas);
        despacharToasts(recien);
      }
    },
    [despacharToasts],
  );

  useEventosWs({
    habilitado: wsHabilitado && !abierto,
    url: wsUrl,
    onNotificacionesNuevas: onNuevasCerrado,
    onCuadroActualizado: () => cargarPrefsBrowser(),
  });

  const alternar = () => {
    if (abierto) {
      setAbierto(false);
      return;
    }
    // Conserva el visto_id previo durante esta apertura para que sigan marcadas como "● Nueva".
    setVistoAlAbrir(vistoId);
    setAbierto(true);
    setNoVistas(0);
    marcarNotificacionesVistas()
      .then((est) => {
        setVistoId(est.visto_id);
        setNoVistas(est.no_vistas);
      })
      .catch(() => {
        // Ignorado: si falla el POST, el panel igual muestra el historial.
      });
  };

  const onEstadoCambio = useCallback(
    (estado: { total: number; noVistas: number; vistoId: number }) => {
      setVistoId((prev) => Math.max(prev, estado.vistoId));
      if (!abierto) setNoVistas(estado.noVistas);
    },
    [abierto],
  );

  return (
    <>
      <button
        type="button"
        className={`notif-pestana-borde${abierto ? ' abierta' : ''}`}
        aria-expanded={abierto}
        aria-controls="warren-notif-sidebar"
        onClick={alternar}
      >
        {abierto ? (
          '✕ Cerrar'
        ) : (
          <>
            Notificaciones
            {noVistas > 0 ? <span className="notif-pestana-nuevas"> ({noVistas})</span> : null}
          </>
        )}
      </button>

      {abierto && (
        <aside
          id="warren-notif-sidebar"
          className="notif-sidebar-derecho"
          aria-label="Historial de notificaciones"
        >
          <PanelNotificaciones
            enSidebar
            wsHabilitado={wsHabilitado}
            wsUrl={wsUrl}
            vistoAlAbrir={vistoAlAbrir}
            onEstadoCambio={onEstadoCambio}
            onNuevasRecibidas={despacharToasts}
          />
        </aside>
      )}

      <ToastsNotificaciones
        toasts={toasts}
        sidebarAbierto={abierto}
        onCerrar={(id) => setToasts((prev) => prev.filter((t) => t.id !== id))}
        onCerrarTodos={() => setToasts([])}
      />
    </>
  );
}
