import { useCallback, useEffect, useMemo, useState } from 'react';
import {
  ActionIcon,
  Alert,
  Badge,
  Button,
  Checkbox,
  Divider,
  Group,
  Loader,
  MultiSelect,
  Paper,
  SegmentedControl,
  Stack,
  Switch,
  Text,
  TextInput,
} from '@mantine/core';
import {
  aplicarPresetsApi,
  deshacerPresetApi,
  eliminarPresetApi,
  guardarPresetApi,
  obtenerPresets,
} from '../api/cliente';
import type { PresetsResponse } from '../api/tipos';
import { MARCOS } from './campos';

interface Props {
  marcoInicial: string;
  onAplicado: () => void;
}

export function SeccionPresets({ marcoInicial, onAplicado }: Props) {
  const [datos, setDatos] = useState<PresetsResponse | null>(null);
  const [cargando, setCargando] = useState(true);
  const [ocupado, setOcupado] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [feedback, setFeedback] = useState<{ color: string; texto: string } | null>(null);
  const [seleccionados, setSeleccionados] = useState<string[]>([]);
  const [marcoDestino, setMarcoDestino] = useState<string>(marcoInicial || '5m');
  const [activarSecciones, setActivarSecciones] = useState(true);
  const [puedeDeshacer, setPuedeDeshacer] = useState(false);
  const [editandoNombre, setEditandoNombre] = useState<string | null>(null);
  const [nuevoNombre, setNuevoNombre] = useState('');
  const [nuevasSecciones, setNuevasSecciones] = useState<string[]>([]);

  const cargar = useCallback(async (signal?: AbortSignal) => {
    setCargando(true);
    try {
      const r = await obtenerPresets(signal);
      setDatos(r);
      setSeleccionados((prev) => prev.filter((n) => r.presets.some((p) => p.nombre === n)));
      setError(null);
    } catch (e) {
      if ((e as Error).name !== 'AbortError') {
        setError(e instanceof Error ? e.message : 'No se pudieron cargar los presets.');
      }
    } finally {
      setCargando(false);
    }
  }, []);

  useEffect(() => {
    const ctrl = new AbortController();
    void cargar(ctrl.signal);
    return () => ctrl.abort();
  }, [cargar]);

  const opcionesSecciones = useMemo(() => {
    const mapa = datos?.secciones_disponibles ?? {};
    return Object.entries(mapa).map(([value, label]) => ({ value, label }));
  }, [datos]);

  const etiquetaSec = useCallback(
    (id: string) => (datos?.secciones_disponibles[id] ?? id).split(' (', 1)[0],
    [datos],
  );

  // Vista previa de las secciones afectadas y solapamientos de los Chunckies elegidos.
  const vistaPrevia = useMemo(() => {
    if (!datos || !seleccionados.length) return null;
    const porNom = new Map(datos.presets.map((p) => [p.nombre, p]));
    const vistas: string[] = [];
    const solapadas: string[] = [];
    const claves = new Set<string>();
    for (const nom of seleccionados) {
      const p = porNom.get(nom);
      if (!p) continue;
      for (const s of p.secciones) {
        if (vistas.includes(s)) {
          if (!solapadas.includes(s)) solapadas.push(s);
        } else {
          vistas.push(s);
        }
      }
      for (const k of Object.keys(p.datos ?? {})) claves.add(k);
    }
    return { secciones: vistas, solapadas, nClaves: claves.size };
  }, [datos, seleccionados]);

  const alternarSel = (nombre: string) => {
    setSeleccionados((prev) => (prev.includes(nombre) ? prev.filter((x) => x !== nombre) : [...prev, nombre]));
  };

  const aplicar = async () => {
    if (!seleccionados.length) return;
    setOcupado(true);
    setFeedback(null);
    try {
      const r = await aplicarPresetsApi({
        nombres: seleccionados,
        marco: marcoDestino,
        activar_secciones: activarSecciones,
      });
      setPuedeDeshacer(true);
      setFeedback({
        color: 'green',
        texto: `✅ ${r.mensaje}${r.motor_avisado ? ' El motor reevaluará en unos segundos.' : ''}`,
      });
      onAplicado();
    } catch (e) {
      setFeedback({ color: 'red', texto: e instanceof Error ? e.message : 'No se pudieron aplicar.' });
    } finally {
      setOcupado(false);
    }
  };

  const deshacer = async () => {
    setOcupado(true);
    setFeedback(null);
    try {
      const r = await deshacerPresetApi();
      setPuedeDeshacer(false);
      setFeedback({ color: 'blue', texto: r.mensaje });
      onAplicado();
    } catch (e) {
      setFeedback({ color: 'red', texto: e instanceof Error ? e.message : 'No se pudo deshacer.' });
    } finally {
      setOcupado(false);
    }
  };

  const guardar = async () => {
    const nom = (editandoNombre ?? nuevoNombre).trim();
    if (!nom || !nuevasSecciones.length) return;
    setOcupado(true);
    setFeedback(null);
    try {
      await guardarPresetApi({ nombre: nom, secciones: nuevasSecciones, marco: marcoDestino });
      setNuevoNombre('');
      setNuevasSecciones([]);
      setEditandoNombre(null);
      await cargar();
      setFeedback({
        color: 'green',
        texto: `✅ Chunckie «${nom}» ${editandoNombre ? 'actualizado' : 'guardado'} desde la configuración actual (${marcoDestino}).`,
      });
    } catch (e) {
      setFeedback({ color: 'red', texto: e instanceof Error ? e.message : 'No se pudo guardar.' });
    } finally {
      setOcupado(false);
    }
  };

  const eliminar = async (nombre: string) => {
    setOcupado(true);
    setFeedback(null);
    try {
      await eliminarPresetApi(nombre);
      if (editandoNombre === nombre) {
        setEditandoNombre(null);
        setNuevoNombre('');
        setNuevasSecciones([]);
      }
      await cargar();
      setFeedback({ color: 'blue', texto: `🗑️ Chunckie «${nombre}» eliminado.` });
    } catch (e) {
      setFeedback({ color: 'red', texto: e instanceof Error ? e.message : 'No se pudo eliminar.' });
    } finally {
      setOcupado(false);
    }
  };

  if (cargando && !datos) return <Loader size="xs" />;

  return (
    <Stack gap="xs">
      <Text size="xs" c="dimmed">
        Guarda o compone capas parciales de tu configuración («Chunckies»). Al aplicar varios en orden, prevalece el último cuando comparten sección.
      </Text>

      <SegmentedControl
        size="xs"
        value={marcoDestino}
        onChange={setMarcoDestino}
        data={MARCOS.map((m) => ({ value: m, label: m }))}
        aria-label="Marco de los presets"
      />

      {error && (
        <Alert color="red" variant="light" p="xs">
          <Text size="xs">{error}</Text>
        </Alert>
      )}
      {feedback && (
        <Alert color={feedback.color} variant="light" p="xs" withCloseButton onClose={() => setFeedback(null)}>
          <Text size="xs">{feedback.texto}</Text>
        </Alert>
      )}

      {datos && datos.presets.length > 0 ? (
        <Stack gap={6}>
          {datos.presets.map((p) => (
            <Paper key={p.nombre} withBorder p="xs" radius="sm">
              <Group justify="space-between" align="flex-start" wrap="nowrap" gap="xs">
                <Checkbox
                  size="xs"
                  disabled={editandoNombre === p.nombre}
                  label={
                    <div>
                      <Text size="xs" fw={600}>
                        {p.nombre}
                      </Text>
                      <Group gap={4} mt={2}>
                        {p.secciones.map((s) => (
                          <Badge key={s} size="xs" variant="light" color="gray">
                            {etiquetaSec(s)}
                          </Badge>
                        ))}
                      </Group>
                      {p.actualizado_en && (
                        <Text size="10px" c="dimmed" mt={2}>
                          Actualizado: {p.actualizado_en}
                        </Text>
                      )}
                    </div>
                  }
                  checked={seleccionados.includes(p.nombre)}
                  onChange={() => alternarSel(p.nombre)}
                />
                <Group gap={2} wrap="nowrap">
                  <ActionIcon
                    size="xs"
                    variant="subtle"
                    color="blue"
                    aria-label={`Editar Chunckie ${p.nombre}`}
                    title="Cargar para actualizar este Chunckie"
                    disabled={ocupado}
                    onClick={() => {
                      setEditandoNombre(p.nombre);
                      setNuevoNombre(p.nombre);
                      setNuevasSecciones([...p.secciones]);
                    }}
                  >
                    ✏️
                  </ActionIcon>
                  <ActionIcon
                    size="xs"
                    variant="subtle"
                    color="red"
                    aria-label={`Eliminar Chunckie ${p.nombre}`}
                    disabled={ocupado}
                    onClick={() => void eliminar(p.nombre)}
                  >
                    🗑️
                  </ActionIcon>
                </Group>
              </Group>
            </Paper>
          ))}

          {vistaPrevia && (
            <Paper withBorder p="xs" radius="sm" bg="rgba(77,171,247,0.06)">
              <Text size="xs" fw={600}>
                Vista previa ({vistaPrevia.nClaves} parámetro(s))
              </Text>
              <Text size="xs" c="dimmed">
                Secciones: {vistaPrevia.secciones.map(etiquetaSec).join(' · ')}
              </Text>
              {vistaPrevia.solapadas.length > 0 && (
                <Text size="xs" c="yellow" mt={2}>
                  ⚠️ Solapamiento en {vistaPrevia.solapadas.map(etiquetaSec).join(' · ')} (prevalece el último elegido).
                </Text>
              )}
            </Paper>
          )}

          <Switch
            size="xs"
            label="Activar automáticamente secciones apagadas"
            checked={activarSecciones}
            onChange={(e) => setActivarSecciones(e.currentTarget.checked)}
          />
          <Button
            size="xs"
            variant="light"
            loading={ocupado}
            disabled={!seleccionados.length || Boolean(editandoNombre)}
            onClick={() => void aplicar()}
          >
            ⚡ Aplicar {seleccionados.length || ''} Chunckie{seleccionados.length === 1 ? '' : 's'} en {marcoDestino}
          </Button>
          {puedeDeshacer && (
            <Button size="xs" variant="default" loading={ocupado} onClick={() => void deshacer()}>
              ↩️ Deshacer último cambio
            </Button>
          )}
        </Stack>
      ) : (
        <Text size="xs" c="dimmed">
          Todavía no tienes Chunckies guardados.
        </Text>
      )}

      <Divider label={editandoNombre ? `Actualizar «${editandoNombre}»` : 'Crear nuevo Chunckie'} labelPosition="left" />
      <TextInput
        size="xs"
        label="Nombre del Chunckie"
        placeholder="Ej: Scalping 5m agresivo"
        disabled={Boolean(editandoNombre)}
        value={nuevoNombre}
        onChange={(e) => setNuevoNombre(e.currentTarget.value)}
      />
      <MultiSelect
        size="xs"
        label="Secciones a incluir (desde tu config guardada)"
        placeholder="Elige una o más secciones…"
        data={opcionesSecciones}
        value={nuevasSecciones}
        onChange={setNuevasSecciones}
        searchable
        clearable
      />
      <Group grow gap="xs">
        {editandoNombre && (
          <Button
            size="xs"
            variant="default"
            onClick={() => {
              setEditandoNombre(null);
              setNuevoNombre('');
              setNuevasSecciones([]);
            }}
          >
            ❌ Cancelar
          </Button>
        )}
        <Button
          size="xs"
          loading={ocupado}
          disabled={!nuevoNombre.trim() || !nuevasSecciones.length}
          onClick={() => void guardar()}
        >
          💾 {editandoNombre ? 'Actualizar Chunckie' : 'Guardar Chunckie'}
        </Button>
      </Group>
    </Stack>
  );
}
