import { useCallback, useEffect, useMemo, useState } from 'react';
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
  SegmentedControl,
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
import { MARCOS_TEMPORALES, type EstadoReplayResponse } from '../api/tipos';
import { BotonCargarCache } from '../cache/TickerCache';

interface Props {
  marcoInicial: string;
  tickersRadar: string[];
  favoritos: string[];
  onCambioReplay: () => void;
}

const ALCANCES = ['Todos los activos', 'Favoritos', 'Activos específicos'] as const;
const DIRECCIONES = ['Ambos', 'Compras', 'Ventas'] as const;

export function SeccionReplayRetro({ marcoInicial, tickersRadar, favoritos, onCambioReplay }: Props) {
  const [marco, setMarco] = useState(marcoInicial || '5m');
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
  const [definirFin, setDefinirFin] = useState(false);
  const [hastaFecha, setHastaFecha] = useState<string>('');
  const [hastaHora, setHastaHora] = useState<string>('');
  const [inicializado, setInicializado] = useState(false);

  const cargar = useCallback(async (m: string, signal?: AbortSignal) => {
    try {
      const r = await obtenerEstadoReplay(m, signal);
      if (signal?.aborted) return;
      setDatos(r);
      if (!inicializado) {
        setAlcance(r.grabar_retro_alcance || 'Todos los activos');
        setTickersSel(r.grabar_retro_tickers ?? []);
        setDireccion(r.grabar_direccion || 'Ambos');
        setInicializado(true);
      }
      if (r.fechas_disponibles.length > 0) {
        setDesdeFecha((prev) => (prev && r.fechas_disponibles.includes(prev) ? prev : r.fecha_actual || r.fechas_disponibles[0]));
        setHastaFecha((prev) => (prev && r.fechas_disponibles.includes(prev) ? prev : r.fechas_disponibles[0]));
      }
    } catch (e) {
      if ((e as Error).name !== 'AbortError') {
        setFeedback({ color: 'red', texto: e instanceof Error ? e.message : 'No se pudo cargar Modo Replay.' });
      }
    } finally {
      setCargando(false);
    }
  }, [inicializado]);

  useEffect(() => {
    const ctrl = new AbortController();
    void cargar(marco, ctrl.signal);
    return () => ctrl.abort();
  }, [cargar, marco]);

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

  useEffect(() => {
    if (horasDesde.length > 0 && !horasDesde.includes(desdeHora)) {
      setDesdeHora(horasDesde[0]);
    }
  }, [horasDesde, desdeHora]);

  useEffect(() => {
    if (horasHasta.length > 0 && !horasHasta.includes(hastaHora)) {
      setHastaHora(horasHasta[horasHasta.length - 1]);
    }
  }, [horasHasta, hastaHora]);

  const actualizarReplay = async (parcial: Parameters<typeof actualizarEstadoReplay>[0]) => {
    setOcupado(true);
    setFeedback(null);
    try {
      const r = await actualizarEstadoReplay({ ...parcial, marco });
      setDatos(r);
      window.dispatchEvent(new CustomEvent('warren:replay-cambiado'));
      onCambioReplay();
    } catch (e) {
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
        Congela todos los marcos en un instante pasado sin fuga de datos futuros para practicar o grabar señales retrospectivas.
      </Text>

      <SegmentedControl
        size="xs"
        value={marco}
        onChange={setMarco}
        data={[...MARCOS_TEMPORALES]}
        aria-label="Marco de Replay"
      />

      <Switch
        label="⏪ Activar Modo Replay"
        checked={Boolean(datos?.modo_replay)}
        disabled={ocupado}
        onChange={(e) => void actualizarReplay({ modo_replay: e.currentTarget.checked })}
      />

      {datos?.modo_replay && (
        <Stack gap={6}>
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

      <Radio.Group label="Activos a grabar:" value={alcance} onChange={setAlcance} size="xs" name="retro_alcance">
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
            onChange={setTickersSel}
            searchable
            placeholder="Elige activos o pulsa 📋…"
            style={{ flex: 1 }}
          />
          <BotonCargarCache
            opciones={opcionesTickers}
            onCargar={setTickersSel}
            ariaLabel="Cargar activos retrospectiva desde caché"
          />
        </Group>
      )}

      <Radio.Group label="Dirección:" value={direccion} onChange={setDireccion} size="xs" name="retro_dir">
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
          onChange={(v) => v && setDesdeFecha(v)}
          allowDeselect={false}
          style={{ flex: 1 }}
        />
        {datos?.es_intradia && (
          <Select
            size="xs"
            label="Hora NY"
            data={horasDesde}
            value={desdeHora || null}
            onChange={(v) => v && setDesdeHora(v)}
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
