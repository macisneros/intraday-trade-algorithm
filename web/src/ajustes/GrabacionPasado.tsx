import { useCallback, useEffect, useRef, useState } from 'react';
import { Alert, Badge, Button, Checkbox, Group, Loader, Paper, Progress, Stack, Text, Tooltip } from '@mantine/core';
import {
  actualizarEstadoReplay,
  cancelarGrabacionRetroApi,
  descartarResultadoRetroApi,
  iniciarGrabacionRetroApi,
  obtenerEstadoReplay,
  obtenerVelasParaGrabar,
} from '../api/cliente';
import type { EstadoReplayResponse, VelasParaGrabar } from '../api/tipos';
import { useEventosWs } from '../api/useEventosWs';
import { useMarcoGlobal } from '../marco/useMarcoGlobal';
import { isoDe, type Instante } from '../replay/instantes';
import { SelectorInstante } from '../replay/SelectorInstante';
import { useHayCapaBloqueo } from '../util/useHayCapaBloqueo';
import { QueGrabar, type Grabar } from './QueGrabar';

interface Props {
  tickersRadar: string[];
  favoritos: string[];
  onGrabado: () => void;
}

const MARCOS_RETRO = ['5m', '15m', '1h', '4h', '1D', '1W'] as const;
const ESTADOS_ACTIVOS = new Set(['pendiente', 'preparando', 'en_curso']);
const ESTADOS_FINALES = new Set(['completado', 'cancelado', 'error']);
const SIN_FECHA: Instante = { fecha: '', hora: '' };

/** Ese día o, si los marcos marcados ahora no lo tienen, el anterior más cercano que sí. */
const diaCercano = (v: VelasParaGrabar, fecha: string) => v.fechas_disponibles.find((f) => f <= fecha) ?? v.fechas_disponibles.at(-1) ?? '';

/** «Desde»: lo que elegiste y, si no, la vela del Replay o la primera del último día que miraste en él. */
function desdeEfectivo(v: VelasParaGrabar, d: EstadoReplayResponse, elegido: Instante): Instante {
  const fecha = diaCercano(v, elegido.fecha || d.fecha_actual || v.fechas_disponibles[0] || '');
  const horas = v.horas_por_fecha[fecha] ?? [];
  if (horas.includes(elegido.hora)) return { fecha, hora: elegido.hora };
  const enReplay = d.modo_replay && fecha === d.fecha_actual && horas.includes(d.hora_actual);
  return { fecha, hora: enReplay ? d.hora_actual : (horas[0] ?? '') };
}

/** «Hasta»: sin fecha, el presente; sin hora, la última vela de ese día. */
function hastaEfectivo(v: VelasParaGrabar, elegido: Instante): Instante {
  if (!elegido.fecha) return SIN_FECHA;
  const fecha = diaCercano(v, elegido.fecha);
  const horas = v.horas_por_fecha[fecha] ?? [];
  return { fecha, hora: horas.includes(elegido.hora) ? elegido.hora : (horas[horas.length - 1] ?? '') };
}

/** Los marcos marcados que no llegan tan atrás como «Desde». */
function empiezanDespues(v: VelasParaGrabar, desde: Instante, hasta: Instante): string[] {
  return Object.entries(v.primeras).flatMap(([m, iso]) => {
    const dia = iso.slice(0, 10);
    if (dia <= desde.fecha) return [];
    return [hasta.fecha && dia > hasta.fecha ? `${m} no se grabará: sus velas empiezan el ${dia}.` : `${m} empieza el ${dia}: no hay velas antes.`];
  });
}

/** 📼 Grabar las señales que habrían salido en un rango de velas pasadas, en segundo plano. */
export function GrabacionPasado({ tickersRadar, favoritos, onGrabado }: Props) {
  const { marco } = useMarcoGlobal();
  // Con una capa de carga que bloquea la interfaz no se inicia una grabación.
  const hayCapaBloqueo = useHayCapaBloqueo();
  const [datos, setDatos] = useState<EstadoReplayResponse | null>(null);
  const [ocupado, setOcupado] = useState(false);
  const [feedback, setFeedback] = useState<{ color: string; texto: string } | null>(null);
  // Error al LEER el estado (p. ej. la app se estaba reiniciando): se reintenta y se quita solo al volver.
  const [errorCarga, setErrorCarga] = useState<string | null>(null);

  /** null = el marco global. */
  const [marcosElegidos, setMarcosElegidos] = useState<string[] | null>(null);
  const [que, setQue] = useState<Grabar | null>(null);
  const [desdeElegido, setDesde] = useState<Instante>(SIN_FECHA);
  const [hastaElegido, setHasta] = useState<Instante>(SIN_FECHA);
  /** Los días y horas de los marcos marcados (`de`), que no dependen del de la cabecera. */
  const [velas, setVelas] = useState<(VelasParaGrabar & { de: string }) | null>(null);
  const [errorVelas, setErrorVelas] = useState<string | null>(null);
  const marcosSel = marcosElegidos ?? [marco];
  const deMarcos = marcosSel.join(',');
  const activosPrevRef = useRef<Set<string>>(new Set());

  const cargar = useCallback(
    async (m: string, signal?: AbortSignal) => {
      try {
        const r = await obtenerEstadoReplay(m, signal);
        if (signal?.aborted) return;
        const lista = r.trabajos_retro ?? (r.trabajo_retro ? [r.trabajo_retro] : []);
        const activosAhora = new Set(
          lista.filter((t) => ESTADOS_ACTIVOS.has(t.estado)).map((t) => String(t.id ?? t.marco ?? '')),
        );
        const terminoAlguno = [...activosPrevRef.current].some((id) => !activosAhora.has(id));
        activosPrevRef.current = activosAhora;
        setDatos(r);
        setErrorCarga(null);
        setQue(
          (prev) =>
            prev ?? {
              alcance: r.grabar_retro_alcance || 'Todos los activos',
              tickers: r.grabar_retro_tickers ?? [],
              sectores: r.grabar_retro_sectores ?? [],
              direccion: r.grabar_retro_direccion || 'Ambos',
            },
        );
        // Señales y Calibración se pone al día sola cuando termina una grabación.
        if (terminoAlguno) onGrabado();
      } catch (e) {
        if ((e as Error).name !== 'AbortError') setErrorCarga(e instanceof Error ? e.message : 'No se pudieron leer las velas.');
      }
    },
    [onGrabado],
  );

  const cargarVelas = useCallback(
    async (signal?: AbortSignal) => {
      if (!deMarcos) return; // Sin ninguno marcado se queda lo que había.
      try {
        const r = await obtenerVelasParaGrabar(deMarcos.split(','), signal);
        if (signal?.aborted) return;
        setVelas({ ...r, de: deMarcos });
        setErrorVelas(null);
      } catch (e) {
        if (!signal?.aborted) setErrorVelas(e instanceof Error ? e.message : 'No se pudieron leer las velas.');
      }
    },
    [deMarcos],
  );
  useEffect(() => {
    const ctrl = new AbortController();
    void cargarVelas(ctrl.signal);
    const releer = () => void cargarVelas(ctrl.signal);
    window.addEventListener('warren:config-actualizada', releer);
    return () => {
      ctrl.abort();
      window.removeEventListener('warren:config-actualizada', releer);
    };
  }, [cargarVelas]);

  // Mientras no se pueda leer el estado (API reiniciándose), reintentar cada 3 s.
  useEffect(() => {
    if (!errorCarga && !errorVelas) return;
    const id = window.setInterval(() => {
      void cargar(marco);
      void cargarVelas();
    }, 3000);
    return () => window.clearInterval(id);
  }, [errorCarga, errorVelas, cargar, cargarVelas, marco]);

  useEffect(() => {
    const ctrl = new AbortController();
    void cargar(marco, ctrl.signal);
    const releer = () => void cargar(marco);
    window.addEventListener('warren:replay-cambiado', releer);
    window.addEventListener('warren:config-actualizada', releer);
    return () => {
      ctrl.abort();
      window.removeEventListener('warren:replay-cambiado', releer);
      window.removeEventListener('warren:config-actualizada', releer);
    };
  }, [cargar, marco]);

  // Al llegar velas nuevas (p. ej. al activar el Horario Extendido o cambiar el historial).
  useEventosWs({
    onCuadroActualizado: () => {
      void cargar(marco);
      void cargarVelas();
    },
  });

  // Cada 2 s mientras haya una grabación en curso.
  useEffect(() => {
    if (!datos?.en_curso) return;
    const id = window.setInterval(() => void cargar(marco), 2000);
    return () => window.clearInterval(id);
  }, [datos?.en_curso, cargar, marco]);

  if (!datos || !que || !velas) {
    return errorCarga || errorVelas ? (
      <Text size="xs" c="red">
        {errorCarga ?? errorVelas}
      </Text>
    ) : (
      <Loader size="xs" />
    );
  }

  const todosTrabajos = datos.trabajos_retro ?? (datos.trabajo_retro ? [datos.trabajo_retro] : []);
  const trabajosActivos = todosTrabajos.filter((t) => ESTADOS_ACTIVOS.has(t.estado));
  const trabajosTerminados = todosTrabajos.filter((t) => ESTADOS_FINALES.has(t.estado));
  const enCurso = new Set(datos.marcos_en_curso ?? trabajosActivos.map((t) => String(t.marco ?? '')).filter(Boolean));
  const marcosParaIniciar = MARCOS_RETRO.filter((m) => marcosSel.includes(m) && !enCurso.has(m));
  const desde = desdeEfectivo(velas, datos, desdeElegido);
  const hasta = hastaEfectivo(velas, hastaElegido);
  const alDia = velas.de === deMarcos;
  const cortos = alDia ? empiezanDespues(velas, desde, hasta) : [];

  const cambiarQue = (p: Partial<Grabar>) => {
    setQue({ ...que, ...p });
    void actualizarEstadoReplay({
      marco,
      ...(p.alcance !== undefined && { grabar_retro_alcance: p.alcance }),
      ...(p.tickers && { grabar_retro_tickers: p.tickers }),
      ...(p.sectores && { grabar_retro_sectores: p.sectores }),
      ...(p.direccion !== undefined && { grabar_retro_direccion: p.direccion }),
    }).catch(() => {});
  };

  const iniciar = async () => {
    const desdeIso = isoDe(velas, desde, 'primera');
    if (!desdeIso) {
      setFeedback({ color: 'yellow', texto: 'No hay velas disponibles para grabar.' });
      return;
    }
    setOcupado(true);
    setFeedback(null);
    try {
      const r = await iniciarGrabacionRetroApi({
        marco: marcosParaIniciar[0],
        marcos: marcosParaIniciar,
        desde_ts_iso: desdeIso,
        hasta_ts_iso: isoDe(velas, hasta, 'ultima'),
        incluir_desde: true,
        ...que,
      });
      const iniciados = r.marcos?.length ? r.marcos : marcosParaIniciar;
      const detalle = r.velas_por_marco
        ? iniciados.map((m) => `${m}: ${r.velas_por_marco?.[m] ?? 0}`).join(' · ')
        : `${r.velas_estimadas} velas`;
      setFeedback({ color: 'blue', texto: `📼 Grabación iniciada en ${iniciados.join(', ')} (${detalle} hasta ${r.etiqueta_destino}).` });
      await cargar(marco);
    } catch (e) {
      setFeedback({ color: 'red', texto: e instanceof Error ? e.message : 'No se pudo iniciar la grabación.' });
    } finally {
      setOcupado(false);
    }
  };

  const cancelarRetro = async (idTrabajo?: string, marcoEtq?: string) => {
    setOcupado(true);
    try {
      await cancelarGrabacionRetroApi(idTrabajo);
      setFeedback({
        color: 'blue',
        texto: marcoEtq
          ? `⏹️ Grabación de ${marcoEtq} cancelada. Las señales ya grabadas se conservan.`
          : '⏹️ Grabaciones canceladas. Las señales ya grabadas se conservan.',
      });
      await cargar(marco);
      onGrabado();
    } catch (e) {
      setFeedback({ color: 'red', texto: e instanceof Error ? e.message : 'No se pudo cancelar.' });
    } finally {
      setOcupado(false);
    }
  };

  const descartarResultado = async (idTrabajo?: string) => {
    try {
      await descartarResultadoRetroApi(idTrabajo);
      await cargar(marco);
    } catch {
      // Ignorado.
    }
  };

  return (
    <Stack gap="xs">
      <Tooltip
        label="Cada marco se graba con sus propios Ajustes Avanzados y su Stop, y se pueden grabar varios a la vez."
        multiline
        w={300}
        withArrow
        openDelay={400}
      >
        <Group gap="sm" role="group" aria-label="Marcos a grabar del pasado">
          {MARCOS_RETRO.map((m) => (
            <Checkbox
              key={m}
              size="xs"
              label={enCurso.has(m) ? `${m} ⏳` : m}
              checked={marcosSel.includes(m)}
              onChange={(e) => {
                const on = e.currentTarget.checked;
                setMarcosElegidos(MARCOS_RETRO.filter((x) => (x === m ? on : marcosSel.includes(x))));
              }}
            />
          ))}
        </Group>
      </Tooltip>
      <QueGrabar cual="del pasado" valor={que} onCambio={cambiarQue} tickersRadar={tickersRadar} favoritos={favoritos} />
      <SelectorInstante etiqueta="Desde" datos={velas} valor={desde} onCambio={setDesde} />
      <SelectorInstante etiqueta="Hasta" datos={velas} valor={hasta} onCambio={setHasta} sinFecha="El presente" />
      {cortos.map((texto) => (
        <Text key={texto} size="xs" c="dimmed">
          {texto}
        </Text>
      ))}

      <Button
        size="xs"
        variant="light"
        color="violet"
        loading={ocupado}
        disabled={hayCapaBloqueo || marcosParaIniciar.length === 0 || !alDia || !velas.fechas_disponibles.length}
        onClick={() => void iniciar()}
      >
        {marcosParaIniciar.length > 0
          ? `▶️ Grabar (${marcosParaIniciar.join(', ')})`
          : marcosSel.length === 0
            ? 'Elige al menos un marco'
            : '⏳ Grabando…'}
      </Button>

      {feedback && (
        <Alert color={feedback.color} variant="light" p="xs" withCloseButton onClose={() => setFeedback(null)}>
          <Text size="xs">{feedback.texto}</Text>
        </Alert>
      )}

      {trabajosActivos.length > 0 && (
        <Stack gap="xs">
          {trabajosActivos.map((t, idx) => {
            const hechasT = t.velas_hechas ?? 0;
            const totalT = t.velas_total ?? 0;
            const pctT = totalT > 0 ? Math.min(100, Math.round((hechasT / totalT) * 100)) : 0;
            const marcoT = t.marco ?? marco;
            return (
              <Paper key={t.id ?? `${marcoT}-${idx}`} withBorder p="xs" radius="sm" bg="rgba(77, 171, 247, 0.08)">
                <Stack gap={6}>
                  <Group justify="space-between" gap="xs">
                    <Text size="xs" fw={600}>
                      📼 Grabando {marcoT} → {t.etiqueta_destino ?? 'el presente'}
                    </Text>
                    <Badge size="xs" color={t.en_motor ? 'teal' : 'blue'} variant="light">
                      {t.en_motor ? 'En motor' : 'Segundo plano'}
                    </Badge>
                  </Group>
                  <Progress value={totalT > 0 ? pctT : 100} animated striped size="sm" />
                  <Text size="xs" c="dimmed">
                    Velas: <b>{hechasT}{totalT > 0 ? `/${totalT}` : ''}</b> · Señales nuevas: <b>{t.senales_nuevas ?? 0}</b>
                    {t.ultimo_ts_iso ? ` · Última: ${t.ultimo_ts_iso.replace('T', ' ').slice(0, 16)} NY` : ''}
                  </Text>
                  <Button
                    size="xs"
                    color="red"
                    variant="light"
                    loading={ocupado}
                    onClick={() => void cancelarRetro(t.id, marcoT)}
                  >
                    ⏹️ Cancelar {marcoT}
                  </Button>
                </Stack>
              </Paper>
            );
          })}
          {trabajosActivos.length > 1 && (
            <Button size="xs" color="red" variant="outline" loading={ocupado} onClick={() => void cancelarRetro()}>
              ⏹️ Cancelar todas ({trabajosActivos.length})
            </Button>
          )}
        </Stack>
      )}

      {trabajosTerminados.map((t, idx) => {
        const estadoT = t.estado ?? '';
        const hechasT = t.velas_hechas ?? 0;
        const marcoT = t.marco ?? marco;
        return (
          <Alert
            key={t.id ?? `fin-${marcoT}-${idx}`}
            color={estadoT === 'completado' ? 'green' : estadoT === 'error' ? 'red' : 'blue'}
            variant="light"
            p="xs"
          >
            <Stack gap={4}>
              <Text size="xs">
                {estadoT === 'completado'
                  ? `✅ Grabación completada (${marcoT} hasta ${t.etiqueta_destino ?? 'el presente'}): ${hechasT} vela(s), ${t.senales_nuevas ?? 0} señal(es) nueva(s).`
                  : estadoT === 'cancelado'
                    ? `⏹️ Grabación de ${marcoT} cancelada: ${hechasT} vela(s), ${t.senales_nuevas ?? 0} señal(es) conservadas.`
                    : `❌ Error en grabación (${marcoT}): ${t.error ?? 'error desconocido'}.`}
              </Text>
              <Button size="compact-xs" variant="subtle" onClick={() => void descartarResultado(t.id)}>
                Cerrar aviso
              </Button>
            </Stack>
          </Alert>
        );
      })}
    </Stack>
  );
}
