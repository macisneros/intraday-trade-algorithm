import { useCallback, useEffect, useRef, useState } from 'react';
import {
  Alert,
  Badge,
  Group,
  Loader,
  Paper,
  SegmentedControl,
  SimpleGrid,
  Stack,
  Text,
  TextInput,
  Title,
} from '@mantine/core';
import { obtenerRadar } from '../api/cliente';
import { MARCOS_TEMPORALES, type RadarResponse } from '../api/tipos';
import { useEventosWs } from '../api/useEventosWs';
import { FILTROS_VEREDICTO, filtrarFilas, type FiltroVeredicto } from './formato';
import { TablaRadar } from './TablaRadar';

const CLAVE_MARCO = 'warren.radar.marco';
const REFRESCO_MS = 60_000;

function marcoInicial(): string {
  try {
    const guardado = window.localStorage.getItem(CLAVE_MARCO);
    if (guardado && (MARCOS_TEMPORALES as readonly string[]).includes(guardado)) return guardado;
  } catch {
    // Sin almacenamiento local: se usa el marco por defecto.
  }
  return '5m';
}

function horaNy(epochSeg: number | null): string {
  if (!epochSeg) return '';
  return new Date(epochSeg * 1000).toLocaleString('es', {
    timeZone: 'America/New_York',
    weekday: 'short',
    hour: '2-digit',
    minute: '2-digit',
  });
}

function formatearUsd(valor: number): string {
  return valor.toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 });
}

function Kpi({ titulo, valor, delta, colorDelta }: { titulo: string; valor: string; delta?: string | null; colorDelta?: string }) {
  return (
    <Paper withBorder p="xs" radius="md">
      <Text size="xs" c="dimmed">
        {titulo}
      </Text>
      <Text fw={700} size="xl">
        {valor}
      </Text>
      {delta ? (
        <Text size="xs" c={colorDelta ?? 'dimmed'}>
          {delta}
        </Text>
      ) : null}
    </Paper>
  );
}

export function RadarDecision({ versionAjustes = 0 }: { versionAjustes?: number }) {
  const [marco, setMarco] = useState<string>(marcoInicial);
  const [datos, setDatos] = useState<RadarResponse | null>(null);
  const [cargando, setCargando] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [busqueda, setBusqueda] = useState('');
  const [filtroVer, setFiltroVer] = useState<FiltroVeredicto>('Todos');
  const abortRef = useRef<AbortController | null>(null);

  const cargar = useCallback(
    async (silencioso = false) => {
      abortRef.current?.abort();
      const ctrl = new AbortController();
      abortRef.current = ctrl;
      if (!silencioso) setCargando(true);
      try {
        const r = await obtenerRadar(marco, ctrl.signal);
        if (!ctrl.signal.aborted) {
          setDatos(r);
          setError(null);
        }
      } catch (e) {
        if (!ctrl.signal.aborted) setError(e instanceof Error ? e.message : 'Error al cargar el radar.');
      } finally {
        if (!ctrl.signal.aborted) setCargando(false);
      }
    },
    [marco],
  );

  useEffect(() => {
    void cargar();
    const id = window.setInterval(() => void cargar(true), REFRESCO_MS);
    return () => {
      window.clearInterval(id);
      abortRef.current?.abort();
    };
  }, [cargar]);

  useEventosWs({ onCuadroActualizado: () => void cargar(true) });

  // Tras guardar ajustes: ahora y otra vez cuando el motor ya reevaluó (~3 s).
  useEffect(() => {
    if (!versionAjustes) return;
    void cargar(true);
    const id = window.setTimeout(() => void cargar(true), 5000);
    return () => window.clearTimeout(id);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [versionAjustes]);

  const cambiarMarco = (m: string) => {
    setMarco(m);
    try {
      window.localStorage.setItem(CLAVE_MARCO, m);
    } catch {
      // Ignorado.
    }
  };

  const k = datos?.kpis;
  const filasFiltradas = datos ? filtrarFilas(datos.filas, busqueda, filtroVer) : [];
  const filasFav = datos
    ? datos.favoritos
        .map((tk) => datos.filas.find((f) => String(f.Ticker) === tk))
        .filter((f): f is NonNullable<typeof f> => Boolean(f))
    : [];

  return (
    <Stack gap="md">
      <Group justify="space-between" align="flex-end" wrap="wrap">
        <SegmentedControl
          value={marco}
          onChange={cambiarMarco}
          data={MARCOS_TEMPORALES.map((m) => ({ label: m, value: m }))}
          aria-label="Marco temporal"
        />
        <Group gap="xs">
          {cargando && <Loader size="xs" />}
          {datos?.descargado_en ? (
            <Text size="xs" c="dimmed">
              Velas: {horaNy(datos.descargado_en)} NY
            </Text>
          ) : null}
          {datos && (
            <Badge variant="dot" color={datos.motor_activo ? 'green' : 'red'} size="sm">
              {datos.motor_activo ? 'Motor activo' : 'Motor detenido'}
            </Badge>
          )}
        </Group>
      </Group>

      {error && (
        <Alert color="red" variant="light" title="No se pudo cargar el radar">
          {error}
        </Alert>
      )}

      {k && (
        <SimpleGrid cols={{ base: 2, sm: 5 }} spacing="xs">
          <Kpi titulo="Marco" valor={k.marco} />
          <Kpi
            titulo="🟢 Compras"
            valor={String(k.compras)}
            delta={k.compras_desacelerando > 0 ? `${k.compras_desacelerando} desacelerando` : null}
            colorDelta="orange"
          />
          <Kpi
            titulo="🔴 Ventas"
            valor={String(k.ventas)}
            delta={k.ventas_desacelerando > 0 ? `${k.ventas_desacelerando} desacelerando` : null}
            colorDelta="orange"
          />
          <Kpi titulo="Líder RVOL" valor={`${k.lider_rvol} ${k.rvol_top.toFixed(1)}x`} />
          <Kpi
            titulo="Riesgo / op."
            valor={k.gestion_riesgo_activa ? `$${formatearUsd(k.riesgo_por_op)}` : 'Off'}
            delta={k.riesgo_delta}
            colorDelta={k.riesgo_alto ? 'red' : 'dimmed'}
          />
        </SimpleGrid>
      )}

      {datos && !datos.disponible && (
        <Alert color="yellow" variant="light" title={`Radar ${datos.marco} no disponible`}>
          {datos.motivo}
        </Alert>
      )}

      {datos?.disponible && datos.mostrar_favoritos && (
        <Stack gap="xs">
          <Title order={4}>⭐ Favoritos</Title>
          {filasFav.length === 0 ? (
            <Alert color="blue" variant="light">
              Todavía no hay favoritos
            </Alert>
          ) : (
            <TablaRadar
              etiqueta="Favoritos"
              columnas={datos.columnas}
              filas={filasFav}
              umbralEspacioPct={datos.umbral_espacio_pct}
              umbralEspacioAtr={datos.umbral_espacio_atr}
            />
          )}
        </Stack>
      )}

      {datos?.disponible && datos.mostrar_cuadro && (
        <Stack gap="xs">
          <Title order={4}>Cuadro Detallado de Ejecución y Sizing</Title>
          {datos.aviso_capital &&
            (datos.aviso_capital.nivel === 'warning' ? (
              <Alert color="orange" variant="light">
                {datos.aviso_capital.texto}
              </Alert>
            ) : (
              <Text size="xs" c="dimmed">
                {datos.aviso_capital.texto}
              </Text>
            ))}
          {datos.posiciones_en_radar && (
            <Text size="xs" c="dimmed">
              {datos.posiciones_en_radar}
            </Text>
          )}
          <Group gap="xs" wrap="wrap">
            <TextInput
              size="xs"
              placeholder="Buscar activo…"
              value={busqueda}
              onChange={(e) => setBusqueda(e.currentTarget.value)}
              aria-label="Buscar activo"
              w={180}
            />
            <SegmentedControl
              size="xs"
              value={filtroVer}
              onChange={(v) => setFiltroVer(v as FiltroVeredicto)}
              data={[...FILTROS_VEREDICTO]}
              aria-label="Filtrar por veredicto"
            />
          </Group>
          {filasFiltradas.length === 0 ? (
            <Alert color="blue" variant="light">
              Ningún activo cumple los filtros actuales en el cuadro de ejecución.
            </Alert>
          ) : (
            <TablaRadar
              etiqueta="Cuadro Detallado de Ejecución y Sizing"
              columnas={datos.columnas}
              filas={filasFiltradas}
              umbralEspacioPct={datos.umbral_espacio_pct}
              umbralEspacioAtr={datos.umbral_espacio_atr}
              paginar
            />
          )}
        </Stack>
      )}
      <Text size="xs" c="dimmed">
        Solo lectura. No es recomendación de inversión.
      </Text>
    </Stack>
  );
}
