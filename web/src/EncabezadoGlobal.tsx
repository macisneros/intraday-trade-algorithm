import { useCallback, useEffect, useState } from 'react';
import { Alert, Badge, Button, Group, Stack, Text } from '@mantine/core';
import { obtenerEstadoGlobal, refrescarDatosAhoraApi } from './api/cliente';
import type { EstadoGlobalResponse } from './api/tipos';
import { useEventosWs } from './api/useEventosWs';
import { BarraReplay } from './BarraReplay';

interface Props {
  versionAjustes: number;
  onRefrescado: () => void;
  onIrAPosiciones: () => void;
}

function formatearHoraDescarga(epochSeg: number | null): string {
  if (!epochSeg) return '—';
  return new Date(epochSeg * 1000).toLocaleTimeString('es', {
    timeZone: 'America/New_York',
    hour: '2-digit',
    minute: '2-digit',
    second: '2-digit',
  });
}

/**
 * Barra de estado global + botón de refresco manual (cuando auto_refresh está apagado) +
 * banners transversales (límite de pérdida diaria, alertas de posiciones abiertas y riesgo simultáneo).
 */
export function EncabezadoGlobal({ versionAjustes, onRefrescado, onIrAPosiciones }: Props) {
  const [estado, setEstado] = useState<EstadoGlobalResponse | null>(null);
  const [refrescando, setRefrescando] = useState(false);
  const [msgRefresco, setMsgRefresco] = useState<string | null>(null);

  const cargar = useCallback(async (signal?: AbortSignal) => {
    try {
      const r = await obtenerEstadoGlobal(signal);
      if (!signal?.aborted) setEstado(r);
    } catch {
      // No bloquea la pantalla si el backend aún está arrancando.
    }
  }, []);

  useEffect(() => {
    const ctrl = new AbortController();
    void cargar(ctrl.signal);
    const id = window.setInterval(() => void cargar(), 60_000);
    return () => {
      ctrl.abort();
      window.clearInterval(id);
    };
  }, [cargar, versionAjustes]);

  useEventosWs({
    onCuadroActualizado: () => void cargar(),
    onSaludMotor: () => void cargar(),
  });

  const ejecutarRefresco = async () => {
    setRefrescando(true);
    setMsgRefresco(null);
    try {
      const r = await refrescarDatosAhoraApi();
      setMsgRefresco(r.mensaje);
      await cargar();
      onRefrescado();
    } catch (e) {
      setMsgRefresco(e instanceof Error ? e.message : 'No se pudieron actualizar los datos.');
    } finally {
      setRefrescando(false);
    }
  };

  if (!estado) return null;

  const lim = estado.limite_diario ?? {};
  const mostrarRefrescoManual = !estado.auto_refresh && !estado.modo_replay;

  return (
    <Stack gap="xs">
      <Group justify="space-between" align="center" wrap="wrap" gap="xs">
        <Group gap="xs" wrap="wrap">
          <Badge
            size="xs"
            variant="dot"
            color={estado.motor.activo ? (estado.motor.sano ? 'green' : 'orange') : 'gray'}
          >
            {estado.motor.activo
              ? estado.motor.sano
                ? 'Motor activo'
                : `Motor con aviso${estado.motor.motivo ? `: ${estado.motor.motivo}` : ''}`
              : 'Motor detenido'}
          </Badge>
          <Text size="xs" c="dimmed">
            Última descarga: <b>{formatearHoraDescarga(estado.descargado_en)} NY</b>
          </Text>
          {estado.modo_replay && (
            <Badge size="xs" color="violet" variant="filled">
              ⏪ MODO REPLAY{estado.replay_ts_iso ? ` · ${estado.replay_ts_iso.replace('T', ' ').slice(0, 16)} NY` : ''}
            </Badge>
          )}
        </Group>

        <Group gap="xs">
          {msgRefresco && (
            <Text size="xs" c="teal">
              {msgRefresco}
            </Text>
          )}
          <Button
            size="compact-xs"
            variant={mostrarRefrescoManual ? 'filled' : 'subtle'}
            loading={refrescando}
            onClick={() => void ejecutarRefresco()}
          >
            🔄 Actualizar Datos Ahora
          </Button>
        </Group>
      </Group>

      {estado.modo_replay && (
        <BarraReplay
          marcoInicial={estado.marco}
          versionAjustes={versionAjustes}
          onCambiado={() => {
            void cargar();
            onRefrescado();
          }}
        />
      )}

      {!estado.modo_replay && lim.alcanzado && (
        <Alert color="red" variant="light" py={6}>
          🛑 <b>Límite de pérdida diaria alcanzado:</b> {(lim.motivos ?? []).join(' · ')}. Las nuevas entradas
          requieren confirmación explícita en <b>6️⃣ Posiciones y Diario</b>.
        </Alert>
      )}
      {!estado.modo_replay && !lim.alcanzado && lim.alerta_preventiva && (
        <Alert color="orange" variant="light" py={6}>
          ⚠️ <b>Cerca del límite diario de pérdida ({Math.round(lim.pct_consumido ?? 0)}% consumido):</b> llevas{' '}
          <b>-${(lim.perdida_hoy_usd ?? 0).toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}</b>{' '}
          hoy · margen restante:{' '}
          <b>${(lim.restante_usd ?? 0).toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}</b>.
        </Alert>
      )}

      {estado.alertas_posiciones.length > 0 && (
        <Alert color="red" variant="light" py={6}>
          <Group justify="space-between" align="center" wrap="wrap" gap="xs">
            <span>
              🚨 <b>Alerta de posición abierta:</b> {estado.alertas_posiciones.join(' · ')}.
            </span>
            <Button size="compact-xs" color="red" variant="light" onClick={onIrAPosiciones}>
              Ir a 6️⃣ Posiciones
            </Button>
          </Group>
        </Alert>
      )}

      {estado.avisos_riesgo.length > 0 && (
        <Alert color="yellow" variant="light" py={6}>
          {estado.avisos_riesgo.map((av, idx) => (
            <div key={idx}>{av}</div>
          ))}
        </Alert>
      )}
    </Stack>
  );
}
