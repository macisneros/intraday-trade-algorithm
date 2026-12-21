import { useCallback, useEffect, useState } from 'react';
import { Badge, Button, Group, Paper, SegmentedControl, Select, Stack, Text } from '@mantine/core';
import { actualizarEstadoReplay, obtenerEstadoReplay } from './api/cliente';
import { MARCOS_TEMPORALES, type EstadoReplayResponse } from './api/tipos';

interface Props {
  marcoInicial: string;
  versionAjustes: number;
  onCambiado: () => void;
}

/**
 * Barra superior interactiva visible mientras ⏪ Modo Replay está activo.
 * Permite mover la fecha/hora NY, avanzar/retroceder vela a vela o saltar bloque, y salir a vivo.
 */
export function BarraReplay({ marcoInicial, versionAjustes, onCambiado }: Props) {
  const [marco, setMarco] = useState(marcoInicial || '5m');
  const [datos, setDatos] = useState<EstadoReplayResponse | null>(null);
  const [ocupado, setOcupado] = useState(false);

  const cargar = useCallback(async (m: string, signal?: AbortSignal) => {
    try {
      const r = await obtenerEstadoReplay(m, signal);
      if (!signal?.aborted) setDatos(r);
    } catch {
      // No bloquea si falla temporalmente.
    }
  }, []);

  useEffect(() => {
    const ctrl = new AbortController();
    void cargar(marco, ctrl.signal);
    return () => ctrl.abort();
  }, [cargar, marco, versionAjustes]);

  const aplicar = async (parcial: Parameters<typeof actualizarEstadoReplay>[0]) => {
    setOcupado(true);
    try {
      const r = await actualizarEstadoReplay({ ...parcial, marco });
      setDatos(r);
      window.dispatchEvent(new CustomEvent('warren:replay-cambiado'));
      onCambiado();
    } finally {
      setOcupado(false);
    }
  };

  if (!datos) return null;

  const idx = datos.indice_actual;
  const total = datos.total_instantes;
  const instantes = datos.instantes_iso;
  const horasDelDia = datos.es_intradia ? (datos.horas_por_fecha[datos.fecha_actual] ?? []) : [];

  const cambiarFecha = (fSel: string | null) => {
    if (!fSel) return;
    const candidatos = instantes.filter((iso) => iso.startsWith(fSel));
    if (!candidatos.length) return;
    const mismaHora = datos.hora_actual
      ? candidatos.find((iso) => iso.slice(11, 16) === datos.hora_actual)
      : undefined;
    void aplicar({ replay_ts_iso: mismaHora ?? candidatos[candidatos.length - 1] });
  };

  const cambiarHora = (hSel: string | null) => {
    if (!hSel || !datos.fecha_actual) return;
    const elegido = instantes.find((iso) => iso.startsWith(datos.fecha_actual) && iso.slice(11, 16) === hSel);
    if (elegido) void aplicar({ replay_ts_iso: elegido });
  };

  const moverA = (nuevoIdx: number) => {
    if (!instantes.length) return;
    const clamped = Math.max(0, Math.min(instantes.length - 1, nuevoIdx));
    void aplicar({ replay_ts_iso: instantes[clamped] });
  };

  const etiquetaTs = datos.es_intradia
    ? `${datos.fecha_actual} ${datos.hora_actual} NY`
    : datos.fecha_actual || '—';

  return (
    <Paper
      withBorder
      p="xs"
      radius="md"
      style={{ borderColor: 'rgba(132, 94, 247, 0.55)', backgroundColor: 'rgba(132, 94, 247, 0.08)' }}
    >
      <Stack gap={6}>
        <Group justify="space-between" align="center" wrap="wrap" gap="xs">
          <Group gap="xs" wrap="wrap" align="center">
            <Badge color="violet" variant="filled" size="sm">
              ⏪ MODO REPLAY
            </Badge>
            {datos.replay_operaciones_ficticias && (
              <Badge color="cyan" variant="light" size="sm">
                🧪 Backtesting activo
              </Badge>
            )}
            <Text size="xs">
              📍 Vela <b>{total > 0 ? `${idx + 1}/${total}` : '0/0'}</b> · <b>{etiquetaTs}</b>
            </Text>
          </Group>

          <Group gap="xs" wrap="wrap" align="center">
            <SegmentedControl
              size="xs"
              value={marco}
              onChange={setMarco}
              data={[...MARCOS_TEMPORALES]}
              aria-label="Marco de pasos Replay"
            />
            {datos.fechas_disponibles.length > 0 && (
              <Select
                size="xs"
                w={125}
                data={datos.fechas_disponibles}
                value={datos.fecha_actual || null}
                onChange={cambiarFecha}
                disabled={ocupado}
                allowDeselect={false}
                aria-label="Fecha Replay"
              />
            )}
            {datos.es_intradia && horasDelDia.length > 0 && (
              <Select
                size="xs"
                w={92}
                data={horasDelDia}
                value={datos.hora_actual || null}
                onChange={cambiarHora}
                disabled={ocupado}
                allowDeselect={false}
                aria-label="Hora NY Replay"
              />
            )}
            <Button.Group>
              <Button
                size="xs"
                variant="default"
                disabled={ocupado || idx <= 0}
                onClick={() => moverA(idx - 1)}
                title="Retroceder 1 vela"
              >
                ⏮️
              </Button>
              <Button
                size="xs"
                variant="default"
                disabled={ocupado || idx >= total - 1}
                onClick={() => moverA(idx + 1)}
                title="Avanzar 1 vela"
              >
                ⏭️
              </Button>
              <Button
                size="xs"
                variant="default"
                disabled={ocupado || idx >= total - 1}
                onClick={() => moverA(idx + datos.salto_velas)}
                title={`Avanzar ${datos.salto_velas} velas`}
              >
                {datos.etiqueta_salto}
              </Button>
            </Button.Group>
            <Button
              size="xs"
              color="red"
              variant="light"
              loading={ocupado}
              onClick={() => void aplicar({ modo_replay: false })}
            >
              ⏹️ Salir a vivo
            </Button>
          </Group>
        </Group>

        {datos.replay_operaciones_ficticias && total > 0 && idx >= total - 1 && (
          <Text size="xs" c="yellow">
            ⚠️ Estás en la última vela disponible del Replay: retrocede en Fecha/Hora NY (o pulsa ⏮️) antes de abrir una operación ficticia para poder avanzar velas y ver su PnL.
          </Text>
        )}
      </Stack>
    </Paper>
  );
}
