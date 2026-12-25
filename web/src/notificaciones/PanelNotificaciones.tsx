import { useCallback, useEffect, useRef, useState } from 'react';
import { Alert, Badge, Button, Divider, Group, Loader, Paper, Stack, Text } from '@mantine/core';
import { borrarNotificaciones, marcarNotificacionesVistas, obtenerNotificaciones, obtenerSaludMotor } from '../api/cliente';
import {
  FECHAS_FILTRO,
  OTRO_DIA,
  type EstadoWs,
  type FechaFiltro,
  type FiltrosNotificacionesState,
  type NotificacionItem,
  type SaludMotorResumen,
} from '../api/tipos';
import { useEventosWs } from '../api/useEventosWs';
import { FiltrosNotificaciones } from './FiltrosNotificaciones';
import { TarjetaNotificacion } from './TarjetaNotificacion';
import {
  FILTROS_INICIALES,
  HORAS_BOLSA,
  coincideConFiltros,
  fusionarSinDuplicados,
  hayFiltrosActivos,
} from './formato';

const POR_PAGINA = 50;
const CLAVE_STORAGE_FILTROS = 'warren.web.notif.filtros';

function leerFiltrosGuardados(): FiltrosNotificacionesState {
  try {
    const raw = window.localStorage.getItem(CLAVE_STORAGE_FILTROS);
    if (!raw) return FILTROS_INICIALES;
    const parsed = JSON.parse(raw) as Partial<FiltrosNotificacionesState>;
    const fecha = FECHAS_FILTRO.includes(parsed.fecha as FechaFiltro) && (parsed.fecha !== OTRO_DIA || parsed.dia)
      ? (parsed.fecha as FechaFiltro)
      : 'Todas';
    return {
      tipos: Array.isArray(parsed.tipos) ? parsed.tipos.map(String) : [],
      marcos: Array.isArray(parsed.marcos) ? parsed.marcos.map(String) : [],
      activos: Array.isArray(parsed.activos) ? parsed.activos.map(String) : [],
      fecha,
      ...(fecha === OTRO_DIA ? { dia: parsed.dia, hora_desde: parsed.hora_desde || HORAS_BOLSA.desde, hora_hasta: parsed.hora_hasta || HORAS_BOLSA.hasta } : {}),
    };
  } catch {
    return FILTROS_INICIALES;
  }
}

function guardarFiltrosVisuales(filtros: FiltrosNotificacionesState): void {
  try {
    window.localStorage.setItem(CLAVE_STORAGE_FILTROS, JSON.stringify(filtros));
  } catch {
    // Entornos sin almacenamiento disponible.
  }
}

function etiquetaWs(estado: EstadoWs): { texto: string; color: string } {
  switch (estado) {
    case 'conectado':
      return { texto: 'En vivo', color: 'teal' };
    case 'reconectando':
      return { texto: 'Reconectando…', color: 'yellow' };
    case 'conectando':
      return { texto: 'Conectando…', color: 'gray' };
    default:
      return { texto: 'Sin conexión', color: 'red' };
  }
}

export interface PanelNotificacionesProps {
  wsHabilitado?: boolean;
  wsUrl?: string;
  persistirFiltros?: boolean;
  ahoraMs?: number;
  /** Cuando el panel vive dentro del sidebar derecho, no añade Paper extra alrededor. */
  enSidebar?: boolean;
  /** Si el sidebar capturó el visto_id antes de marcar vistas, se conserva para marcar ● Nueva. */
  vistoAlAbrir?: number | null;
  /** Se llama tras borrar o cargar para mantener sincronizado el contador de la pestaña. */
  onEstadoCambio?: (estado: { total: number; noVistas: number; vistoId: number }) => void;
  /** Se llama cuando llegan notificaciones nuevas por WebSocket con el panel abierto. */
  onNuevasRecibidas?: (items: NotificacionItem[]) => void;
  /** Se llama al abrir el activo de una notificación en el Gráfico. */
  onIr?: () => void;
  /** Los filtros de la última vez que se abrió, para seguir donde estabas tras ir a un activo. */
  filtrosIniciales?: FiltrosNotificacionesState;
  onFiltros?: (filtros: FiltrosNotificacionesState) => void;
}

export function PanelNotificaciones({
  wsHabilitado = true,
  wsUrl,
  persistirFiltros = false,
  ahoraMs,
  enSidebar = false,
  vistoAlAbrir = null,
  onEstadoCambio,
  onNuevasRecibidas,
  onIr,
  filtrosIniciales = FILTROS_INICIALES,
  onFiltros,
}: PanelNotificacionesProps) {
  const [filtros, setFiltros] = useState<FiltrosNotificacionesState>(() =>
    persistirFiltros ? leerFiltrosGuardados() : filtrosIniciales,
  );
  const [items, setItems] = useState<NotificacionItem[]>([]);
  const [totalHistorial, setTotalHistorial] = useState(0);
  const [totalFiltradas, setTotalFiltradas] = useState(0);
  const [vistoId, setVistoId] = useState(0);
  const [ultimoId, setUltimoId] = useState(0);
  const [activosDisponibles, setActivosDisponibles] = useState<string[]>([]);
  const [cargando, setCargando] = useState(true);
  const [cargandoMas, setCargandoMas] = useState(false);
  const [borrando, setBorrando] = useState(false);
  const [errorCarga, setErrorCarga] = useState<string | null>(null);
  const [saludMotor, setSaludMotor] = useState<SaludMotorResumen | null>(null);
  const [recargaSeq, setRecargaSeq] = useState(0);

  const filtrosRef = useRef(filtros);
  filtrosRef.current = filtros;

  // Seguimiento de ids vistos por WebSocket para evitar contar dos veces el mismo aviso.
  const idsGlobalesVistosRef = useRef<Set<number>>(new Set());

  const actualizarFiltros = useCallback(
    (nuevos: FiltrosNotificacionesState) => {
      setFiltros(nuevos);
      onFiltros?.(nuevos);
      if (persistirFiltros) {
        guardarFiltrosVisuales(nuevos);
      }
    },
    [persistirFiltros, onFiltros],
  );

  const quitarFiltros = useCallback(() => {
    actualizarFiltros(FILTROS_INICIALES);
  }, [actualizarFiltros]);

  // Carga inicial de salud del motor (sin bloquear si el motor está apagado).
  useEffect(() => {
    const ctrl = new AbortController();
    obtenerSaludMotor(ctrl.signal)
      .then((res) => {
        setSaludMotor({ activo: res.activo, sano: res.sano, motivo: res.motivo });
      })
      .catch(() => {
        // Si la API no responde, el error principal se muestra al cargar notificaciones.
      });
    return () => ctrl.abort();
  }, []);

  // Carga de notificaciones cada vez que cambian los filtros o se borra algo.
  useEffect(() => {
    const ctrl = new AbortController();
    setCargando(true);
    setErrorCarga(null);

    obtenerNotificaciones(
      {
        ...filtros,
        limite: POR_PAGINA,
        offset: 0,
      },
      ctrl.signal,
    )
      .then((res) => {
        setItems(res.items);
        setTotalHistorial(res.total_historial);
        setTotalFiltradas(res.total_filtradas);
        setVistoId(res.visto_id);
        setUltimoId(res.ultimo_id);
        setActivosDisponibles(res.activos_disponibles);
        idsGlobalesVistosRef.current = new Set(res.items.map((item) => item.id));
        onEstadoCambio?.({ total: res.total_historial, noVistas: res.no_vistas, vistoId: res.visto_id });
      })
      .catch((err: unknown) => {
        if (err instanceof DOMException && err.name === 'AbortError') return;
        setErrorCarga(
          err instanceof Error ? err.message : 'No se pudo cargar el historial de notificaciones.',
        );
      })
      .finally(() => {
        if (!ctrl.signal.aborted) {
          setCargando(false);
        }
      });

    return () => ctrl.abort();
  }, [filtros, recargaSeq, onEstadoCambio]);

  const cargarMas = useCallback(async () => {
    if (cargandoMas) return;
    setCargandoMas(true);
    try {
      const res = await obtenerNotificaciones({
        ...filtros,
        limite: POR_PAGINA,
        offset: items.length,
      });
      setItems((prev) => fusionarSinDuplicados(prev, res.items).lista);
      setTotalHistorial(res.total_historial);
      setTotalFiltradas(res.total_filtradas);
      setUltimoId(res.ultimo_id);
      setActivosDisponibles(res.activos_disponibles);
      for (const item of res.items) {
        idsGlobalesVistosRef.current.add(item.id);
      }
    } catch (err: unknown) {
      setErrorCarga(
        err instanceof Error ? err.message : 'No se pudieron cargar más notificaciones.',
      );
    } finally {
      setCargandoMas(false);
    }
  }, [cargandoMas, filtros, items.length]);

  const onNotificacionesNuevas = useCallback(
    (entrantes: NotificacionItem[]) => {
      if (entrantes.length === 0) return;

      const realmenteNuevas: NotificacionItem[] = [];
      for (const item of entrantes) {
        if (!idsGlobalesVistosRef.current.has(item.id)) {
          idsGlobalesVistosRef.current.add(item.id);
          realmenteNuevas.push(item);
        }
      }
      if (realmenteNuevas.length === 0) return;

      const maxNuevo = Math.max(...realmenteNuevas.map((i) => i.id));
      setUltimoId((prev) => Math.max(prev, maxNuevo));
      setTotalHistorial((prev) => prev + realmenteNuevas.length);
      setActivosDisponibles((prev) => {
        const set = new Set(prev);
        for (const item of realmenteNuevas) {
          for (const a of item.activos) {
            if (a.trim()) set.add(a.trim());
          }
        }
        return Array.from(set).sort();
      });

      const filtrosActuales = filtrosRef.current;
      const coincidentes = realmenteNuevas.filter((item) =>
        coincideConFiltros(item, filtrosActuales, ahoraMs),
      );
      if (coincidentes.length > 0) {
        setItems((prev) => fusionarSinDuplicados(prev, coincidentes).lista);
        setTotalFiltradas((prev) => prev + coincidentes.length);
      }
      // Igual que Streamlit: si llegan notificaciones mientras el panel está abierto, marcarlas como vistas.
      void marcarNotificacionesVistas().catch(() => {});
      onNuevasRecibidas?.(realmenteNuevas);
    },
    [ahoraMs, onNuevasRecibidas],
  );

  const estadoWs = useEventosWs({
    habilitado: wsHabilitado,
    url: wsUrl,
    onConectado: (ev) => {
      setSaludMotor(ev.salud);
    },
    onNotificacionesNuevas,
    onSaludMotor: (salud) => {
      setSaludMotor(salud);
    },
  });

  const ejecutarBorrado = useCallback(
    async (payload: Parameters<typeof borrarNotificaciones>[0]) => {
      if (borrando) return;
      setBorrando(true);
      setErrorCarga(null);
      try {
        const estado = await borrarNotificaciones(payload);
        onEstadoCambio?.({
          total: estado.total_historial,
          noVistas: estado.no_vistas,
          vistoId: estado.visto_id,
        });
        setRecargaSeq((s) => s + 1);
      } catch (err: unknown) {
        setErrorCarga(
          err instanceof Error ? err.message : 'No se pudieron borrar las notificaciones.',
        );
      } finally {
        setBorrando(false);
      }
    },
    [borrando, onEstadoCambio],
  );

  const borrarUna = useCallback(
    (id: number) => {
      void ejecutarBorrado({ ids: [id] });
    },
    [ejecutarBorrado],
  );

  const borrarTodas = useCallback(() => {
    const idMax = items[0]?.id ?? ultimoId;
    if (idMax > 0) void ejecutarBorrado({ hasta_id: idMax });
  }, [ejecutarBorrado, items, ultimoId]);

  const borrarFiltradas = useCallback(() => {
    void ejecutarBorrado({ filtro: filtros });
  }, [ejecutarBorrado, filtros]);

  const filtrando = hayFiltrosActivos(filtros);
  const cuenta = filtrando ? `${totalFiltradas} de ${totalHistorial}` : String(totalHistorial);
  const hayMas = items.length < totalFiltradas;
  const badgeWs = etiquetaWs(estadoWs);
  const vistoReferencia = vistoAlAbrir !== null ? vistoAlAbrir : vistoId;

  const contenido = (
    <Stack gap="sm">
      <Group justify="space-between" align="center" wrap="wrap" gap="xs">
        <Text fw={700} size="sm" data-testid="notif-encabezado">
          🔔 Historial de notificaciones ({cuenta})
        </Text>
        <Group gap={6}>
          <Badge size="xs" variant="dot" color={badgeWs.color}>
            {badgeWs.texto}
          </Badge>
          {saludMotor && (
            <Badge
              size="xs"
              variant="light"
              color={saludMotor.activo ? (saludMotor.sano ? 'green' : 'orange') : 'gray'}
            >
              {saludMotor.activo
                ? saludMotor.sano
                  ? 'Motor activo'
                  : 'Motor con aviso'
                : 'Motor apagado'}
            </Badge>
          )}
        </Group>
      </Group>

      {errorCarga && (
        <Alert color="red" variant="light" title="Error de conexión">
          {errorCarga}
        </Alert>
      )}

      {!cargando && totalHistorial === 0 && !filtrando ? (
        <Text size="sm" c="dimmed">
          Todavía no hay notificaciones. Aquí aparecerán las que se envíen desde ahora.
        </Text>
      ) : (
        <>
          <FiltrosNotificaciones
            filtros={filtros}
            activosDisponibles={activosDisponibles}
            onChange={actualizarFiltros}
            onQuitarFiltros={quitarFiltros}
            ocultarQuitarFiltros
          />

          {!filtrando ? (
            <Button
              variant="default"
              size="xs"
              fullWidth
              disabled={cargando || borrando || totalHistorial === 0}
              loading={borrando}
              onClick={borrarTodas}
            >
              🗑️ Borrar todas
            </Button>
          ) : (
            <Group grow gap="xs">
              <Button
                variant="default"
                size="xs"
                disabled={cargando || borrando || totalFiltradas === 0}
                loading={borrando}
                onClick={borrarFiltradas}
              >
                🗑️ Borrar {totalFiltradas === 1 ? 'esta' : 'estas'} {totalFiltradas}
              </Button>
              <Button variant="default" size="xs" onClick={quitarFiltros}>
                Quitar filtros
              </Button>
            </Group>
          )}

          <Divider color="rgba(250, 250, 250, 0.12)" />

          {cargando ? (
            <Group justify="center" py="lg">
              <Loader size="sm" />
              <Text size="sm" c="dimmed">
                Cargando notificaciones…
              </Text>
            </Group>
          ) : items.length === 0 ? (
            <Text size="sm" c="dimmed">
              {filtrando
                ? 'Ninguna notificación coincide con estos filtros.'
                : 'Todavía no hay notificaciones. Aquí aparecerán las que se envíen desde ahora.'}
            </Text>
          ) : (
            <Stack gap={0}>
              {items.map((item) => (
                <TarjetaNotificacion
                  key={item.id}
                  notificacion={item}
                  activosFiltro={filtros.activos}
                  esNueva={item.id > vistoReferencia}
                  ahoraMs={ahoraMs}
                  onBorrar={borrarUna}
                  borrando={borrando}
                  onIr={onIr}
                />
              ))}
            </Stack>
          )}

          {hayMas && !cargando && (
            <Button
              variant="default"
              size="xs"
              fullWidth
              loading={cargandoMas}
              onClick={cargarMas}
            >
              Ver más
            </Button>
          )}
        </>
      )}
    </Stack>
  );

  if (enSidebar) return contenido;
  return (
    <Paper className="notif-panel-superficie" p="md" radius="md" shadow="md">
      {contenido}
    </Paper>
  );
}
