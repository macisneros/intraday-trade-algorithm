import { useCallback, useEffect, useRef, useState } from 'react';
import {
  marcarNotificacionesVistas,
  obtenerConfig,
  obtenerNotificaciones,
  registrarCanalNavegador,
} from '../api/cliente';
import type { NotificacionItem } from '../api/tipos';
import { useEventosWs } from '../api/useEventosWs';
import { verActivoEnGrafico } from '../grafico/pedirActivo';
import { EVENTO_PANEL_DERECHO, avisarPanelDerecho } from '../util/panelDerecho';
import { PanelNotificaciones } from './PanelNotificaciones';
import { ToastsNotificaciones } from './ToastsNotificaciones';
import { FILTROS_INICIALES, activoUnico } from './formato';
import { inferirTono, registrarDesbloqueoAudio, reproducirTono } from './sonidos';
import { fijarAvisosTitulo } from '../grafico/tituloPestana';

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
  const [filtros, setFiltros] = useState(FILTROS_INICIALES);
  const idsContadosRef = useRef<Set<number>>(new Set());
  const idsToastRef = useRef<Set<number>>(new Set());
  // Como en Streamlit: sin elección guardada, el navegador no avisa (se activa en 🔔 Notificaciones / 🎯 Alertas).
  const prefsBrowserRef = useRef({
    senales: false,
    alertas: false,
    sonidoSenales: true,
    sonidoAlertas: true,
  });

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
      setToasts((prev) => [item, ...prev]);
      reproducirTono('test');
    };
    window.addEventListener('warren:toast-prueba', onPrueba);
    return () => window.removeEventListener('warren:toast-prueba', onPrueba);
  }, []);

  // Las notificaciones de Replay nunca se generan; todas las que llegan por WS/SQLite son del motor
  // en vivo y deben seguir mostrándose aunque el usuario esté inspeccionando Modo Replay.
  useEffect(() => {
    const ctrl = new AbortController();
    cargarPrefsBrowser(ctrl.signal);
    const onCfg = () => cargarPrefsBrowser();
    window.addEventListener('warren:config-actualizada', onCfg);
    return () => {
      ctrl.abort();
      window.removeEventListener('warren:config-actualizada', onCfg);
    };
  }, [cargarPrefsBrowser]);

  const despacharToasts = useCallback((entrantes: NotificacionItem[]) => {
    const prefs = prefsBrowserRef.current;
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
      return [...paraMostrar.filter((t) => !vistos.has(t.id)), ...prev];
    });

    // Registrar canal `navegador` (🌐) en SQLite igual que Streamlit.
    const idsPositivos = paraMostrar.map((it) => it.id).filter((id) => id > 0);
    if (idsPositivos.length > 0) {
      void registrarCanalNavegador(idsPositivos).catch(() => {});
    }

    // Buscar el primer evento con sonido habilitado en ráfagas (no solo paraMostrar[0]).
    const paraSonido = paraMostrar.find((item) => {
      const esPrecio = (item.tipo || '').toLowerCase() === 'precio';
      return esPrecio ? prefs.sonidoAlertas : prefs.sonidoSenales;
    });
    if (paraSonido) {
      reproducirTono(inferirTono(paraSonido.titulo, paraSonido.mensaje, paraSonido.tipo));
    }
    if (typeof window !== 'undefined' && 'Notification' in window) {
      if (window.Notification.permission === 'default') {
        void window.Notification.requestPermission().catch(() => {});
      }
      if (window.Notification.permission === 'granted') {
        for (const item of paraMostrar) {
          try {
            const n = new window.Notification(item.titulo, {
              body: item.mensaje.slice(0, 240),
              tag: `warren-${item.id}`,
            });
            n.onclick = () => {
              window.focus();
              n.close();
              const ticker = activoUnico(item);
              if (!ticker) return;
              setToasts((prev) => prev.filter((t) => t.id !== item.id));
              setAbierto(false);
              verActivoEnGrafico(ticker);
            };
          } catch {
            // Ignorado si el navegador bloquea Notification().
          }
        }
      }
    }
  }, []);

  // 🏷️ Las que no has visto, también en el título de la pestaña del navegador.
  useEffect(() => fijarAvisosTitulo(noVistas), [noVistas]);
  useEffect(() => () => fijarAvisosTitulo(0), []);

  // Carga inicial + sondeo ligero cada 20s cuando está cerrado (igual que Streamlit) para mantener exacto el contador.
  useEffect(() => {
    if (abierto) return;
    const ctrl = new AbortController();
    const leerContador = (sig?: AbortSignal) => {
      obtenerNotificaciones({ limite: 1, offset: 0 }, sig)
        .then((res) => {
          setNoVistas(res.no_vistas);
          setVistoId(res.visto_id);
          for (const it of res.items) idsContadosRef.current.add(it.id);
        })
        .catch(() => {
          // Sin API todavía: la pestaña sigue disponible igualmente.
        });
    };
    leerContador(ctrl.signal);
    const id = window.setInterval(() => leerContador(ctrl.signal), 20_000);
    return () => {
      ctrl.abort();
      window.clearInterval(id);
    };
  }, [abierto]);

  // Solo un panel derecho a la vez: al abrirse Eventos, este se cierra.
  useEffect(() => {
    const onOtro = (ev: Event) => {
      if ((ev as CustomEvent<string>).detail !== 'notificaciones') setAbierto(false);
    };
    window.addEventListener(EVENTO_PANEL_DERECHO, onOtro);
    return () => window.removeEventListener(EVENTO_PANEL_DERECHO, onOtro);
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
    avisarPanelDerecho('notificaciones');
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

  // Cerrar un aviso flotante cuenta como haberlo visto: baja el contador y el «(N)» del título.
  const verAvisos = (ids: number[]) => {
    if (!ids.length) return;
    marcarNotificacionesVistas(ids)
      .then((est) => {
        if (!abierto) setNoVistas(est.no_vistas);
      })
      .catch(() => {
        // Si falla, el contador se corrige en la siguiente lectura.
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
            // Se cierra: taparía las últimas velas.
            onIr={() => setAbierto(false)}
            filtrosIniciales={filtros}
            onFiltros={setFiltros}
          />
        </aside>
      )}

      <ToastsNotificaciones
        toasts={toasts}
        sidebarAbierto={abierto}
        onCerrar={(id) => {
          setToasts((prev) => prev.filter((t) => t.id !== id));
          verAvisos([id]);
        }}
        onCerrarTodos={() => {
          verAvisos(toasts.map((t) => t.id));
          setToasts([]);
        }}
      />
    </>
  );
}
