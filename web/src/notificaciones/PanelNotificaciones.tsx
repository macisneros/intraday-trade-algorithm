import { useCallback, useEffect, useRef, useState } from 'react';
import { Alert, Badge, Button, Divider, Group, Loader, Paper, Stack, Text } from '@mantine/core';
import { obtenerNotificaciones, obtenerSaludMotor } from '../api/cliente';
import {
  FECHAS_FILTRO,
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
  coincideConFiltros,
  fusionarSinDuplicados,
  hayFiltrosActivos,
} from './formato';

const POR_PAGINA = 50;
const CLAVE_STORAGE_FILTROS = 'warren.web.notif.filtros';

export const FILTROS_INICIALES: FiltrosNotificacionesState = {
  tipos: [],
  marcos: [],
  activos: [],
  fecha: 'Todas',
};

function leerFiltrosGuardados(): FiltrosNotificacionesState {
  try {
    const raw = window.localStorage.getItem(CLAVE_STORAGE_FILTROS);
    if (!raw) return FILTROS_INICIALES;
    const parsed = JSON.parse(raw) as Partial<FiltrosNotificacionesState>;
    const fecha = FECHAS_FILTRO.includes(parsed.fecha as FechaFiltro)
      ? (parsed.fecha as FechaFiltro)
      : 'Todas';
    return {
      tipos: Array.isArray(parsed.tipos) ? parsed.tipos.map(String) : [],
      marcos: Array.isArray(parsed.marcos) ? parsed.marcos.map(String) : [],
      activos: Array.isArray(parsed.activos) ? parsed.activos.map(String) : [],
      fecha,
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
}

export function PanelNotificaciones({
  wsHabilitado = true,
  wsUrl,
  persistirFiltros = true,
  ahoraMs,
}: PanelNotificacionesProps) {
  const [filtros, setFiltros] = useState<FiltrosNotificacionesState>(() =>
    persistirFiltros ? leerFiltrosGuardados() : FILTROS_INICIALES,
  );
  const [items, setItems] = useState<NotificacionItem[]>([]);
  const [totalHistorial, setTotalHistorial] = useState(0);
  const [totalFiltradas, setTotalFiltradas] = useState(0);
  const [vistoId, setVistoId] = useState(0);
  const [activosDisponibles, setActivosDisponibles] = useState<string[]>([]);
  const [cargando, setCargando] = useState(true);
  const [cargandoMas, setCargandoMas] = useState(false);
  const [errorCarga, setErrorCarga] = useState<string | null>(null);
  const [saludMotor, setSaludMotor] = useState<SaludMotorResumen | null>(null);

  const filtrosRef = useRef(filtros);
  filtrosRef.current = filtros;

  // Seguimiento de ids vistos por WebSocket para evitar contar dos veces el mismo aviso.
  const idsGlobalesVistosRef = useRef<Set<number>>(new Set());

  const actualizarFiltros = useCallback(
    (nuevos: FiltrosNotificacionesState) => {
      setFiltros(nuevos);
      if (persistirFiltros) {
        guardarFiltrosVisuales(nuevos);
      }
    },
    [persistirFiltros],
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

  // Carga de notificaciones cada vez que cambian los filtros.
  useEffect(() => {
    const ctrl = new AbortController();
    setCargando(true);
    setErrorCarga(null);

    obtenerNotificaciones(
      {
        tipos: filtros.tipos,
        marcos: filtros.marcos,
        activos: filtros.activos,
        fecha: filtros.fecha,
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
        setActivosDisponibles(res.activos_disponibles);
        for (const item of res.items) {
          idsGlobalesVistosRef.current.add(item.id);
        }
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
  }, [filtros]);

  const cargarMas = useCallback(async () => {
    if (cargandoMas) return;
    setCargandoMas(true);
    try {
      const res = await obtenerNotificaciones({
        tipos: filtros.tipos,
        marcos: filtros.marcos,
        activos: filtros.activos,
        fecha: filtros.fecha,
        limite: POR_PAGINA,
        offset: items.length,
      });
      setItems((prev) => fusionarSinDuplicados(prev, res.items).lista);
      setTotalHistorial(res.total_historial);
      setTotalFiltradas(res.total_filtradas);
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
    },
    [ahoraMs],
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

  const filtrando = hayFiltrosActivos(filtros);
  const cuenta = filtrando ? `${totalFiltradas} de ${totalHistorial}` : String(totalHistorial);
  const hayMas = items.length < totalFiltradas;
  const badgeWs = etiquetaWs(estadoWs);

  return (
    <Paper className="notif-panel-superficie" p="md" radius="md" shadow="md">
      <Stack gap="md">
        <Group justify="space-between" align="center" wrap="wrap" gap="xs">
          <Text fw={700} size="md" data-testid="notif-encabezado">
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
            />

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
                    esNueva={item.id > vistoId}
                    ahoraMs={ahoraMs}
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
    </Paper>
  );
}
