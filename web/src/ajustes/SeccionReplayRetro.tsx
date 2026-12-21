import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  Alert,
  Badge,
  Button,
  Checkbox,
  Divider,
  Group,
  Loader,
  MultiSelect,
  Paper,
  Progress,
  Radio,
  Select,
  Stack,
  Switch,
  Text,
} from '@mantine/core';
import {
  actualizarEstadoReplay,
  cancelarGrabacionRetroApi,
  descartarResultadoRetroApi,
  iniciarGrabacionRetroApi,
  obtenerEstadoReplay,
} from '../api/cliente';
import type { EstadoReplayResponse } from '../api/tipos';
import { useEventosWs } from '../api/useEventosWs';
import { BotonCargarCache } from '../cache/TickerCache';
import { useMarcoGlobal } from '../marco/useMarcoGlobal';
import { cancelarPasoReplay, iniciarPasoReplay, pasoReplayAplicado } from '../replay/cargaReplay';

interface Props {
  tickersRadar: string[];
  favoritos: string[];
  onCambioReplay: () => void;
}

const ALCANCES = ['Todos los activos', 'Favoritos', 'Activos específicos'] as const;
const DIRECCIONES = ['Ambos', 'Compras', 'Ventas'] as const;

export function SeccionReplayRetro({ tickersRadar, favoritos, onCambioReplay }: Props) {
  const { marco } = useMarcoGlobal();
  const [datos, setDatos] = useState<EstadoReplayResponse | null>(null);
  const [cargando, setCargando] = useState(true);
  const [ocupado, setOcupado] = useState(false);
  const [feedback, setFeedback] = useState<{ color: string; texto: string } | null>(null);

  // Parámetros del barrido retrospectivo
  const [alcance, setAlcance] = useState<string>('Todos los activos');
  const [tickersSel, setTickersSel] = useState<string[]>([]);
  const [direccion, setDireccion] = useState<string>('Ambos');
  const [desdeFecha, setDesdeFecha] = useState<string>('');
  const [desdeHora, setDesdeHora] = useState<string>('');
  const ultimoTsReplayRef = useRef<string>('');
  const horaSincronizadaRef = useRef<string>('');
  const [definirFin, setDefinirFin] = useState(false);
  const [hastaFecha, setHastaFecha] = useState<string>('');
  const [hastaHora, setHastaHora] = useState<string>('');
  const [inicializado, setInicializado] = useState(false);
  const eraEnCursoRef = useRef(false);

  const cargar = useCallback(async (m: string, signal?: AbortSignal) => {
    try {
      const r = await obtenerEstadoReplay(m, signal);
      if (signal?.aborted) return;
      const terminoAhora = eraEnCursoRef.current && !r.en_curso;
      eraEnCursoRef.current = Boolean(r.en_curso);
      setDatos(r);
      if (!inicializado) {
        setAlcance(r.grabar_retro_alcance || 'Todos los activos');
        setTickersSel(r.grabar_retro_tickers ?? []);
        setDireccion(r.grabar_direccion || 'Ambos');
        setInicializado(true);
      }
      // Como en Streamlit, la grabación empieza en la vela actual del Replay: «Desde fecha / Hora NY»
      // siguen a la barra de Replay cada vez que cambia su instante (y se pueden cambiar a mano después).
      const tsReplay = r.modo_replay ? String(r.replay_ts_iso || '') : '';
      if (tsReplay && tsReplay !== ultimoTsReplayRef.current && r.fecha_actual && r.fechas_disponibles.includes(r.fecha_actual)) {
        ultimoTsReplayRef.current = tsReplay;
        setDesdeFecha(r.fecha_actual);
        if (r.es_intradia && r.hora_actual) {
          horaSincronizadaRef.current = r.hora_actual;
          setDesdeHora(r.hora_actual);
        }
      }
      if (r.fechas_disponibles.length > 0) {
        setDesdeFecha((prev) => (prev && r.fechas_disponibles.includes(prev) ? prev : r.fecha_actual || r.fechas_disponibles[0]));
        setHastaFecha((prev) => (prev && r.fechas_disponibles.includes(prev) ? prev : r.fechas_disponibles[0]));
      }
      if (terminoAhora) {
        // Refrescar 5️⃣ Señales y Calibración automáticamente cuando termina la grabación retrospectiva.
        onCambioReplay();
      }
    } catch (e) {
      if ((e as Error).name !== 'AbortError') {
        setFeedback({ color: 'red', texto: e instanceof Error ? e.message : 'No se pudo cargar Modo Replay.' });
      }
    } finally {
      setCargando(false);
    }
  }, [inicializado, onCambioReplay]);

  useEffect(() => {
    const ctrl = new AbortController();
    void cargar(marco, ctrl.signal);
    const onReplay = (ev: Event) => {
      const det = (ev as CustomEvent<{ origen?: string }>).detail;
      if (det?.origen === 'seccion') return;
      void cargar(marco);
    };
    const onCfg = () => void cargar(marco);
    window.addEventListener('warren:replay-cambiado', onReplay);
    window.addEventListener('warren:config-actualizada', onCfg);
    return () => {
      ctrl.abort();
      window.removeEventListener('warren:replay-cambiado', onReplay);
      window.removeEventListener('warren:config-actualizada', onCfg);
    };
  }, [cargar, marco]);

  // Refresco automático cuando llegan nuevas velas (p. ej. al activar/desactivar Horario Extendido o cambiar historial).
  useEventosWs({
    onCuadroActualizado: () => {
      void cargar(marco);
    },
  });

  // Refresco automático cada 2s mientras haya una grabación retrospectiva en curso.
  useEffect(() => {
    if (!datos?.en_curso) return;
    const id = window.setInterval(() => {
      void cargar(marco);
    }, 2000);
    return () => window.clearInterval(id);
  }, [datos?.en_curso, cargar, marco]);

  const horasDesde = useMemo(
    () => (datos?.es_intradia && desdeFecha ? (datos.horas_por_fecha[desdeFecha] ?? []) : []),
    [datos, desdeFecha],
  );
  const horasHasta = useMemo(
    () => (datos?.es_intradia && hastaFecha ? (datos.horas_por_fecha[hastaFecha] ?? []) : []),
    [datos, hastaFecha],
  );

  const primeraHoraPrevRef = useRef<string>('');
  useEffect(() => {
    const primera = horasDesde[0] ?? '';
    if (!primera) return;
    const sigueReplay = desdeHora !== '' && desdeHora === horaSincronizadaRef.current && horasDesde.includes(desdeHora);
    if (
      !horasDesde.includes(desdeHora) ||
      (!sigueReplay && primeraHoraPrevRef.current && desdeHora === primeraHoraPrevRef.current && primera !== primeraHoraPrevRef.current)
    ) {
      setDesdeHora(primera);
    }
    primeraHoraPrevRef.current = primera;
  }, [horasDesde, desdeHora]);

  const ultimaHoraPrevRef = useRef<string>('');
  useEffect(() => {
    const ultima = horasHasta[horasHasta.length - 1] ?? '';
    if (!ultima) return;
    if (!horasHasta.includes(hastaHora) || (ultimaHoraPrevRef.current && hastaHora === ultimaHoraPrevRef.current && ultima !== ultimaHoraPrevRef.current)) {
      setHastaHora(ultima);
    }
    ultimaHoraPrevRef.current = ultima;
  }, [horasHasta, hastaHora]);

  // Si la grabación retrospectiva paso a paso está activa en Replay, sincronizar el fin opcional.
  useEffect(() => {
    if (!datos?.modo_replay || !datos.grabar_retro_activo) return;
    const finIso = definirFin ? (resolverIso(hastaFecha, hastaHora, true) ?? '') : '';
    if (finIso === (datos.retro_fin_ts_iso ?? '')) return;
    void actualizarEstadoReplay({ retro_fin_ts_iso: finIso, marco }).then(setDatos).catch(() => {});
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [definirFin, hastaFecha, hastaHora, datos?.modo_replay, datos?.grabar_retro_activo]);

  const actualizarReplay = async (parcial: Parameters<typeof actualizarEstadoReplay>[0]) => {
    setOcupado(true);
    setFeedback(null);
    try {
      const r = await actualizarEstadoReplay({ ...parcial, marco });
      setDatos(r);
      window.dispatchEvent(new CustomEvent('warren:replay-cambiado', { detail: { origen: 'seccion' } }));
      onCambioReplay();
    } catch (e) {
      cancelarPasoReplay();
      setFeedback({ color: 'red', texto: e instanceof Error ? e.message : 'No se pudo actualizar Modo Replay.' });
    } finally {
      setOcupado(false);
    }
  };

  const resolverIso = (fecha: string, hora: string, tomarUltimo: boolean): string | null => {
    if (!datos || !fecha) return null;
    const delDia = datos.instantes_iso.filter((iso) => iso.startsWith(fecha));
    if (!delDia.length) return null;
    if (datos.es_intradia && hora) {
      const exacto = delDia.find((iso) => iso.slice(11, 16) === hora);
      if (exacto) return exacto;
    }
    return tomarUltimo ? delDia[delDia.length - 1] : delDia[0];
  };

  // Como en Streamlit, «Desde fecha / Hora NY» es la vela del Replay: cambiarlos aquí mueve también
  // la barra morada (y las pestañas) a ese instante.
  const moverReplayA = async (iso: string | null) => {
    if (!iso || !datos?.modo_replay || iso === datos.replay_ts_iso) return;
    ultimoTsReplayRef.current = iso;
    if (datos.es_intradia) horaSincronizadaRef.current = iso.slice(11, 16);
    iniciarPasoReplay();
    await actualizarReplay({ replay_ts_iso: iso });
    pasoReplayAplicado();
  };

  const cambiarDesdeFecha = (f: string) => {
    setDesdeFecha(f);
    if (!datos?.modo_replay) return;
    // Misma hora si existe ese día; si no, la última vela del día (igual que la barra de Replay).
    const delDia = datos.instantes_iso.filter((iso) => iso.startsWith(f));
    if (!delDia.length) return;
    const iso = (datos.es_intradia && desdeHora ? delDia.find((x) => x.slice(11, 16) === desdeHora) : undefined) ?? delDia[delDia.length - 1];
    if (datos.es_intradia) setDesdeHora(iso.slice(11, 16));
    void moverReplayA(iso);
  };

  const cambiarDesdeHora = (h: string) => {
    setDesdeHora(h);
    if (!datos?.modo_replay) return;
    void moverReplayA(resolverIso(desdeFecha, h, false));
  };

  const iniciarRetro = async () => {
    const desdeIso = resolverIso(desdeFecha, desdeHora, false) ?? datos?.replay_ts_iso ?? null;
    if (!desdeIso) {
      setFeedback({ color: 'yellow', texto: 'No hay velas disponibles para iniciar la grabación retrospectiva.' });
      return;
    }
    const hastaIso = definirFin ? resolverIso(hastaFecha, hastaHora, true) : null;
    setOcupado(true);
    setFeedback(null);
    try {
      const r = await iniciarGrabacionRetroApi({
        marco,
        desde_ts_iso: desdeIso,
        hasta_ts_iso: hastaIso,
        incluir_desde: true,
        alcance,
        tickers: tickersSel,
        direccion,
      });
      setFeedback({
        color: 'blue',
        texto: `📼 Grabación retrospectiva iniciada (${r.velas_estimadas} velas hasta ${r.etiqueta_destino}).`,
      });
      await cargar(marco);
    } catch (e) {
      setFeedback({ color: 'red', texto: e instanceof Error ? e.message : 'No se pudo iniciar la grabación.' });
    } finally {
      setOcupado(false);
    }
  };

  const cancelarRetro = async () => {
    setOcupado(true);
    try {
      await cancelarGrabacionRetroApi();
      setFeedback({ color: 'blue', texto: '⏹️ Grabación retrospectiva cancelada. Las señales ya grabadas se conservan.' });
      await cargar(marco);
      onCambioReplay();
    } catch (e) {
      setFeedback({ color: 'red', texto: e instanceof Error ? e.message : 'No se pudo cancelar.' });
    } finally {
      setOcupado(false);
    }
  };

  const descartarResultado = async () => {
    try {
      await descartarResultadoRetroApi();
      await cargar(marco);
      onCambioReplay();
    } catch {
      // Ignorado.
    }
  };

  if (cargando && !datos) return <Loader size="xs" />;

  const opcionesTickers = Array.from(new Set([...tickersRadar, ...tickersSel]));
  const trabajo = datos?.trabajo_retro ?? null;
  const estadoTrabajo = trabajo?.estado ?? '';
  const enCurso = Boolean(datos?.en_curso);
  const terminado = !enCurso && ['completado', 'cancelado', 'error'].includes(estadoTrabajo);
  const hechas = trabajo?.velas_hechas ?? 0;
  const totalV = trabajo?.velas_total ?? 0;
  const pct = totalV > 0 ? Math.min(100, Math.round((hechas / totalV) * 100)) : 0;

  return (
    <Stack gap="xs">
      <Text size="xs" c="dimmed">
        Congela todos los marcos en un instante pasado sin fuga de datos futuros para practicar o grabar señales retrospectivas (marco activo: <b>{marco}</b>).
      </Text>

      <Switch
        label="⏪ Activar Modo Replay"
        checked={Boolean(datos?.modo_replay)}
        disabled={ocupado}
        onChange={(e) => {
          const activar = e.currentTarget.checked;
          if (!activar) {
            void actualizarReplay({ modo_replay: false });
            return;
          }
          // Al activar, la barra de Replay arranca en la vela elegida en «Desde fecha / Hora NY».
          const iso = resolverIso(desdeFecha, desdeHora, false);
          if (iso) {
            ultimoTsReplayRef.current = iso;
            if (datos?.es_intradia) horaSincronizadaRef.current = iso.slice(11, 16);
          }
          void actualizarReplay(iso ? { modo_replay: true, replay_ts_iso: iso } : { modo_replay: true });
        }}
      />

      {datos?.modo_replay && (
        <Stack gap={6}>
          <Switch
            size="xs"
            label="📼 Grabar señales retrospectivas (paso a paso)"
            checked={Boolean(datos.grabar_retro_activo)}
            disabled={ocupado || (enCurso && !datos.grabar_retro_activo)}
            onChange={(e) =>
              void actualizarReplay({
                grabar_retro_activo: e.currentTarget.checked,
                grabar_retro_alcance: alcance,
                grabar_retro_tickers: tickersSel,
                grabar_direccion: direccion,
                retro_fin_ts_iso: definirFin ? (resolverIso(hastaFecha, hastaHora, true) ?? '') : '',
              })
            }
          />
          {datos.grabar_retro_activo && (
            <>
              <Text size="xs" c="teal">
                📼 Grabando al avanzar velas
                {datos.retro_max_ts_iso
                  ? ` · Máx. grabada: ${datos.retro_max_ts_iso.replace('T', ' ').slice(0, 16)} NY`
                  : ''}
                {datos.retro_fin_ts_iso
                  ? ` · Fin: ${datos.retro_fin_ts_iso.replace('T', ' ').slice(0, 16)} NY`
                  : ' · Sin fin (al salir completará hasta el presente)'}
              </Text>
              <Checkbox
                size="xs"
                label="🔴 Volver a en vivo al salir de la grabación"
                checked={Boolean(datos.retro_volver_vivo)}
                disabled={ocupado}
                onChange={(e) => void actualizarReplay({ retro_volver_vivo: e.currentTarget.checked })}
              />
            </>
          )}
          <Checkbox
            size="xs"
            label="🧪 Habilitar operaciones ficticias (Backtesting)"
            checked={Boolean(datos.replay_operaciones_ficticias)}
            disabled={ocupado}
            onChange={(e) => void actualizarReplay({ replay_operaciones_ficticias: e.currentTarget.checked })}
          />
          <Text size="xs" c="dimmed">
            📍 Vela actual: <b>{datos.indice_actual + 1}/{datos.total_instantes}</b> ·{' '}
            <b>{datos.es_intradia ? `${datos.fecha_actual} ${datos.hora_actual} NY` : datos.fecha_actual || '—'}</b>
          </Text>
          <Text size="xs" c="dimmed">
            Usa la barra morada superior de Modo Replay para cambiar fecha/hora y avanzar vela por vela mientras ves las pestañas.
          </Text>
        </Stack>
      )}

      {feedback && (
        <Alert color={feedback.color} variant="light" p="xs" withCloseButton onClose={() => setFeedback(null)}>
          <Text size="xs">{feedback.texto}</Text>
        </Alert>
      )}

      <Divider label="📼 Grabación retrospectiva" labelPosition="left" />
      <Text size="xs" c="dimmed">
        Recorre un rango histórico en segundo plano ({datos?.n_senales_guardadas ?? 0} señales guardadas en historial). Si el motor está activo, lo ejecuta el motor sin bloquear la app.
      </Text>

      {enCurso && trabajo && (
        <Paper withBorder p="xs" radius="sm" bg="rgba(77, 171, 247, 0.08)">
          <Stack gap={6}>
            <Group justify="space-between" gap="xs">
              <Text size="xs" fw={600}>
                📼 Grabando {trabajo.marco ?? marco} → {trabajo.etiqueta_destino ?? 'el presente'}
              </Text>
              <Badge size="xs" color={trabajo.en_motor ? 'teal' : 'blue'} variant="light">
                {trabajo.en_motor ? 'En motor' : 'Segundo plano'}
              </Badge>
            </Group>
            <Progress value={totalV > 0 ? pct : 100} animated striped size="sm" />
            <Text size="xs" c="dimmed">
              Velas: <b>{hechas}{totalV > 0 ? `/${totalV}` : ''}</b> · Señales nuevas: <b>{trabajo.senales_nuevas ?? 0}</b>
              {trabajo.ultimo_ts_iso ? ` · Última: ${trabajo.ultimo_ts_iso.replace('T', ' ').slice(0, 16)} NY` : ''}
            </Text>
            <Button size="xs" color="red" variant="light" loading={ocupado} onClick={() => void cancelarRetro()}>
              ⏹️ Cancelar grabación retrospectiva
            </Button>
          </Stack>
        </Paper>
      )}

      {terminado && trabajo && (
        <Alert
          color={estadoTrabajo === 'completado' ? 'green' : estadoTrabajo === 'error' ? 'red' : 'blue'}
          variant="light"
          p="xs"
        >
          <Stack gap={4}>
            <Text size="xs">
              {estadoTrabajo === 'completado'
                ? `✅ Grabación completada (${trabajo.marco ?? marco} hasta ${trabajo.etiqueta_destino ?? 'el presente'}): ${hechas} vela(s), ${trabajo.senales_nuevas ?? 0} señal(es) nueva(s).`
                : estadoTrabajo === 'cancelado'
                  ? `⏹️ Grabación cancelada: ${hechas} vela(s), ${trabajo.senales_nuevas ?? 0} señal(es) conservadas.`
                  : `❌ Error en grabación: ${trabajo.error ?? 'error desconocido'}.`}
            </Text>
            <Button size="compact-xs" variant="subtle" onClick={() => void descartarResultado()}>
              Cerrar aviso
            </Button>
          </Stack>
        </Alert>
      )}

      <Radio.Group
        label="Activos a grabar:"
        value={alcance}
        onChange={(v) => {
          setAlcance(v);
          void actualizarEstadoReplay({ grabar_retro_alcance: v, marco }).catch(() => {});
        }}
        size="xs"
        name="retro_alcance"
      >
        <Stack gap={4} mt={4}>
          {ALCANCES.map((op) => (
            <Radio key={op} value={op} label={op} size="xs" />
          ))}
        </Stack>
      </Radio.Group>

      {alcance === 'Favoritos' && (
        <Text size="xs" c={favoritos.length === 0 ? 'yellow' : 'dimmed'}>
          {favoritos.length > 0 ? `⭐ ${favoritos.length} favorito(s): ${favoritos.slice(0, 6).join(', ')}` : '⚠️ Sin favoritos en el Radar.'}
        </Text>
      )}

      {alcance === 'Activos específicos' && (
        <Group gap={6} align="flex-end" wrap="nowrap">
          <MultiSelect
            size="xs"
            label="Activos específicos:"
            data={opcionesTickers}
            value={tickersSel}
            onChange={(v) => {
              setTickersSel(v);
              void actualizarEstadoReplay({ grabar_retro_tickers: v, marco }).catch(() => {});
            }}
            searchable
            placeholder="Elige activos o pulsa 📋…"
            style={{ flex: 1 }}
          />
          <BotonCargarCache
            opciones={opcionesTickers}
            onCargar={(tks) => {
              setTickersSel(tks);
              void actualizarEstadoReplay({ grabar_retro_tickers: tks, marco }).catch(() => {});
            }}
            ariaLabel="Cargar activos retrospectiva desde caché"
          />
        </Group>
      )}

      <Radio.Group
        label="Dirección:"
        value={direccion}
        onChange={(v) => {
          setDireccion(v);
          void actualizarEstadoReplay({ grabar_direccion: v, marco }).catch(() => {});
        }}
        size="xs"
        name="retro_dir"
      >
        <Group gap="sm" mt={4}>
          {DIRECCIONES.map((d) => (
            <Radio key={d} value={d} label={d} size="xs" />
          ))}
        </Group>
      </Radio.Group>

      <Group gap="xs" wrap="nowrap">
        <Select
          size="xs"
          label="Desde fecha"
          data={datos?.fechas_disponibles ?? []}
          value={desdeFecha || null}
          onChange={(v) => v && cambiarDesdeFecha(v)}
          allowDeselect={false}
          style={{ flex: 1 }}
        />
        {datos?.es_intradia && (
          <Select
            size="xs"
            label="Hora NY"
            data={horasDesde}
            value={desdeHora || null}
            onChange={(v) => v && cambiarDesdeHora(v)}
            allowDeselect={false}
            w={92}
          />
        )}
      </Group>

      <Checkbox
        size="xs"
        label="⏱️ Definir fecha/hora fin (si no, graba hasta el presente)"
        checked={definirFin}
        onChange={(e) => setDefinirFin(e.currentTarget.checked)}
      />

      {definirFin && (
        <Group gap="xs" wrap="nowrap">
          <Select
            size="xs"
            label="Hasta fecha"
            data={datos?.fechas_disponibles ?? []}
            value={hastaFecha || null}
            onChange={(v) => v && setHastaFecha(v)}
            allowDeselect={false}
            style={{ flex: 1 }}
          />
          {datos?.es_intradia && (
            <Select
              size="xs"
              label="Hora NY"
              data={horasHasta}
              value={hastaHora || null}
              onChange={(v) => v && setHastaHora(v)}
              allowDeselect={false}
              w={92}
            />
          )}
        </Group>
      )}

      <Button
        size="xs"
        variant="light"
        color="violet"
        loading={ocupado}
        disabled={enCurso || !datos?.total_instantes}
        onClick={() => void iniciarRetro()}
      >
        ▶️ Iniciar grabación retrospectiva ({marco})
      </Button>
    </Stack>
  );
}
