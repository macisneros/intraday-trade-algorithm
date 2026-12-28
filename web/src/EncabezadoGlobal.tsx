import { useCallback, useEffect, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import { Alert, Badge, Button, Group, Stack, Text, Tooltip } from '@mantine/core';
import { actualizarEstadoReplay, obtenerEstadoGlobal, refrescarDatosAhoraApi } from './api/cliente';
import type { EstadoGlobalResponse } from './api/tipos';
import { useEventosWs } from './api/useEventosWs';
import { BarraReplay } from './BarraReplay';
import { useMarcoGlobal } from './marco/useMarcoGlobal';
import { renderAyuda } from './radar/AyudaMarkdown';
import { iniciarBloqueoUi, terminarAlCalmarse } from './util/bloqueoUi';
import { useHayCapaBloqueo } from './util/useHayCapaBloqueo';

interface Props {
  versionAjustes: number;
  /** Modo avanzado: ofrece entrar en ⏪ Modo Replay. */
  conReplay?: boolean;
  /** Dónde va su botón: en la fila del marco, junto a 📱 y 🌐. */
  huecoReplay?: HTMLElement | null;
  onRefrescado: () => void;
  onIrAPosiciones: () => void;
}

function formatearHoraDescarga(epochSeg: number | null): string {
  if (!epochSeg) return '—';
  const fecha = new Date(epochSeg * 1000);
  const hora = fecha.toLocaleTimeString('es', {
    timeZone: 'America/New_York',
    hour: '2-digit',
    minute: '2-digit',
    second: '2-digit',
  });
  const fmtDia = (d: Date) =>
    d.toLocaleDateString('en-CA', { timeZone: 'America/New_York' });
  const diaDesc = fmtDia(fecha);
  const diaHoy = fmtDia(new Date());
  return diaDesc === diaHoy ? hora : `${diaDesc} ${hora}`;
}

function formatearCuentaRegresiva(segundos: number): string {
  const total = Math.max(0, Math.round(segundos));
  const mins = Math.floor(total / 60);
  const segs = total % 60;
  return `${String(mins).padStart(2, '0')}:${String(segs).padStart(2, '0')}`;
}

function calcularProximoCierre(ahoraSeg: number, intervaloSeg: number, bufferSeg: number): { horaNy: string; restante: string } {
  const intervalo = Math.max(1, Math.floor(intervaloSeg));
  const buffer = Math.max(0, Math.min(Math.floor(bufferSeg), intervalo - 1));
  const slotActual = Math.floor((ahoraSeg - buffer) / intervalo);
  const proxSeg = (slotActual + 1) * intervalo + buffer;
  const horaNy = new Date(proxSeg * 1000).toLocaleTimeString('es', {
    timeZone: 'America/New_York',
    hour: '2-digit',
    minute: '2-digit',
    second: '2-digit',
  });
  return {
    horaNy,
    restante: formatearCuentaRegresiva(Math.max(0, proxSeg - ahoraSeg)),
  };
}

/**
 * Barra de estado global + botón de refresco manual (cuando auto_refresh está apagado) +
 * banners transversales (límite de pérdida diaria, alertas de posiciones abiertas y riesgo simultáneo).
 */
export function EncabezadoGlobal({ versionAjustes, conReplay = false, huecoReplay = null, onRefrescado, onIrAPosiciones }: Props) {
  const [estado, setEstado] = useState<EstadoGlobalResponse | null>(null);
  const [ahoraSeg, setAhoraSeg] = useState(() => Date.now() / 1000);
  const [refrescando, setRefrescando] = useState(false);
  const [msgRefresco, setMsgRefresco] = useState<string | null>(null);
  const { marco } = useMarcoGlobal();
  const hayCapaBloqueo = useHayCapaBloqueo();
  const [errorReplay, setErrorReplay] = useState<string | null>(null);

  // Solo en Replay las tablas esperan a esta barra (necesita el Cuadro entero).
  const enReplayRef = useRef(false);
  const cargar = useCallback(async (signal?: AbortSignal) => {
    try {
      const r = await obtenerEstadoGlobal(signal, enReplayRef.current);
      enReplayRef.current = Boolean(r.modo_replay);
      if (!signal?.aborted) setEstado(r);
    } catch {
      // No bloquea la pantalla si el backend aún está arrancando.
    }
  }, []);

  const autoActivo = Boolean(estado ? estado.auto_refresh && !estado.modo_replay : true);

  useEffect(() => {
    const ctrl = new AbortController();
    void cargar(ctrl.signal);
    return () => {
      ctrl.abort();
    };
  }, [cargar, versionAjustes]);

  useEffect(() => {
    if (!autoActivo) return;
    const id = window.setInterval(() => void cargar(), 60_000);
    return () => window.clearInterval(id);
  }, [cargar, autoActivo]);

  useEffect(() => {
    if (!autoActivo) return;
    const id = window.setInterval(() => setAhoraSeg(Date.now() / 1000), 1000);
    return () => window.clearInterval(id);
  }, [autoActivo]);

  useEffect(() => {
    const onCfg = () => void cargar();
    window.addEventListener('warren:config-actualizada', onCfg);
    return () => window.removeEventListener('warren:config-actualizada', onCfg);
  }, [cargar]);

  useEventosWs({
    onCuadroActualizado: () => {
      if (autoActivo) void cargar();
    },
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

  // Empieza en la vela en la que lo dejaste la última vez o, si nunca lo usaste, en la última. Las pestañas y los
  // selectores de la cabecera quedan bloqueados hasta que las pantallas cargan esa vela.
  const entrarEnReplay = async () => {
    setErrorReplay(null);
    const finBloqueo = iniciarBloqueoUi('⏪ Activando el Modo Replay…');
    try {
      await actualizarEstadoReplay({ modo_replay: true, marco });
      window.dispatchEvent(new CustomEvent('warren:replay-cambiado'));
      await cargar();
      onRefrescado();
    } catch (e) {
      setErrorReplay(e instanceof Error ? e.message : 'No se pudo activar el Modo Replay.');
    } finally {
      terminarAlCalmarse(finBloqueo);
    }
  };

  if (!estado) return null;

  const lim = estado.limite_diario ?? {};
  const ofrecerReplay = conReplay && !estado.modo_replay;
  const mostrarRefrescoManual = !estado.auto_refresh && !estado.modo_replay;
  const prox = calcularProximoCierre(
    ahoraSeg,
    estado.sync_intervalo_seg ?? 300,
    estado.sync_buffer_seg ?? 15,
  );
  const autoTexto = estado.modo_replay
    ? 'Pausado (Replay)'
    : estado.auto_refresh
      ? `Alineado (${prox.horaNy} NY · en ${prox.restante})`
      : 'Pausado';
  const desfase = estado.desfase_velas_5m ?? 0;

  const botonReplay = ofrecerReplay ? (
    <>
      {errorReplay ? (
        <Text size="xs" c="red" role="alert">
          ⚠️ {errorReplay}
        </Text>
      ) : null}
      <Tooltip
        label="Lleva toda la app a una fecha pasada, sin ver lo que vino después, para practicar vela a vela. Las notificaciones y la grabación en vivo quedan en pausa."
        multiline
        w={300}
        withArrow
        openDelay={400}
      >
        <Button size="xs" h={30} px="sm" variant="default" disabled={hayCapaBloqueo} onClick={() => void entrarEnReplay()}>
          ⏪ Replay
        </Button>
      </Tooltip>
    </>
  ) : null;

  return (
    <Stack gap="xs">
      {huecoReplay ? createPortal(botonReplay, huecoReplay) : botonReplay}
      <Group justify="space-between" align="center" wrap="wrap" gap="xs">
        <Group gap="xs" wrap="wrap" align="center">
          {!(estado.motor.activo && estado.motor.sano) && (
            <Badge
              size="xs"
              variant="dot"
              color={estado.motor.activo ? 'orange' : 'red'}
            >
              {estado.motor.activo
                ? `Motor con aviso${estado.motor.motivo ? `: ${estado.motor.motivo}` : ''}`
                : 'Motor detenido'}
            </Badge>
          )}
          <Text size="xs" c="dimmed">
            🕒 Descarga: <b>{formatearHoraDescarga(estado.descargado_en)} NY</b>
            {estado.ultima_vela ? (
              <>
                {' · '}Última vela: <b>{estado.ultima_vela}</b>
              </>
            ) : null}
            {' · '}Auto-refresco: <b>{autoTexto}</b>
            {autoActivo && estado.datos_retrasados && desfase > 0 ? (
              <Text span c="orange" fw={600}>
                {' · '}⚠️ Desfase Yahoo ({desfase} {desfase === 1 ? 'vela' : 'velas'} 5m)
              </Text>
            ) : autoActivo && estado.mercado_abierto === false ? (
              <> · Mercado cerrado</>
            ) : null}
            {estado.macro_txt ? (
              <>
                {' · '}Macro: <b>{estado.macro_txt}</b>
              </>
            ) : null}
          </Text>
          {estado.grabar_activo && !estado.modo_replay && (
            <Badge size="xs" color="red" variant="filled">
              🔴 GRABANDO SEÑALES{estado.grabar_resumen ? ` · ${estado.grabar_resumen}` : ''}
            </Badge>
          )}
          {estado.grabar_retro_activo && estado.modo_replay && (
            <Badge size="xs" color="grape" variant="filled">
              📼 GRABANDO RETROSPECTIVA
            </Badge>
          )}
          {estado.trabajo_retro_en_curso && (
            <Badge size="xs" color="indigo" variant="light">
              📼 Grabación retrospectiva en curso…
            </Badge>
          )}
          {estado.modo_replay && (
            <Badge size="xs" color="violet" variant="filled">
              ⏪ MODO REPLAY{estado.replay_ts_iso ? ` · ${estado.replay_ts_iso.replace('T', ' ').slice(0, 16)} NY` : ''}
            </Badge>
          )}
        </Group>

        {(msgRefresco || mostrarRefrescoManual) && (
          <Group gap="xs">
            {msgRefresco && (
              <Text size="xs" c="teal">
                {msgRefresco}
              </Text>
            )}
            {mostrarRefrescoManual && (
              <Button
                size="compact-xs"
                variant="filled"
                loading={refrescando}
                onClick={() => void ejecutarRefresco()}
              >
                🔄 Actualizar Datos Ahora
              </Button>
            )}
          </Group>
        )}
      </Group>

      {estado.modo_replay && (
        <BarraReplay
          versionAjustes={versionAjustes}
          posRealesAbiertasN={estado.pos_reales_abiertas_n ?? 0}
          posRealesAbiertasTickers={estado.pos_reales_abiertas_tickers ?? []}
          posFicticiasAbiertasN={estado.pos_ficticias_abiertas_n ?? 0}
          onCambiado={() => {
            void cargar();
            onRefrescado();
          }}
        />
      )}

      {estado.aviso_macro_auto ? (
        <Alert color="blue" variant="light" py={6}>
          {renderAyuda(estado.aviso_macro_auto)}
        </Alert>
      ) : null}
      {estado.aviso_macro ? (
        <Alert color="yellow" variant="light" py={6}>
          {renderAyuda(estado.aviso_macro)}
        </Alert>
      ) : null}

      {!estado.modo_replay && lim.alcanzado && (
        <Alert color="red" variant="light" py={6}>
          🛑 <b>Límite diario alcanzado:</b> {(lim.motivos ?? []).join(' · ')}. Las nuevas entradas
          requieren confirmación explícita en <b>Posiciones y Diario</b>.
        </Alert>
      )}
      {!estado.modo_replay && !lim.alcanzado && lim.pausa_activa && lim.pausa_texto ? (
        <Alert color="yellow" variant="light" py={6}>
          ⏸️ <b>Pausa sugerida:</b> {lim.pausa_texto}. Respira, revisa qué pasó y vuelve con la cabeza fría.
        </Alert>
      ) : null}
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
              {estado.modo_replay && estado.replay_operaciones_ficticias ? (
                <>
                  🧪 <b>Alerta en posición ficticia (Replay):</b>{' '}
                </>
              ) : (
                <>
                  🚨 <b>Alerta de posición abierta:</b>{' '}
                </>
              )}
              {estado.alertas_posiciones.join(' · ')}.
            </span>
            <Button size="compact-xs" color="red" variant="light" onClick={onIrAPosiciones}>
              Ir a Posiciones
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
