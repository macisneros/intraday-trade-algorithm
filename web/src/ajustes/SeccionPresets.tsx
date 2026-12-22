import { useCallback, useEffect, useMemo, useState } from 'react';
import { useHayCapaBloqueo } from '../util/useHayCapaBloqueo';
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
import { useMarcoGlobal } from '../marco/useMarcoGlobal';
import { limpiarCondicionesVivas, useCondicionesVivas } from '../posiciones/condicionesVivas';
import {
  CONDICIONES_CIERRE_DEFECTO,
  resumirCondicionesCierre,
  validarCondicionesCierre,
} from '../posiciones/formato';

interface Props {
  valoresVivos?: Record<string, unknown>;
  onAplicado: () => void;
}

export function SeccionPresets({ valoresVivos, onAplicado }: Props) {
  const { marco: marcoDestino } = useMarcoGlobal();
  // Con una capa de carga que bloquea la interfaz no se aplican ni deshacen Chunckies.
  const hayCapaBloqueo = useHayCapaBloqueo();
  const condViva = useCondicionesVivas();
  const [datos, setDatos] = useState<PresetsResponse | null>(null);
  const [cargando, setCargando] = useState(true);
  const [ocupado, setOcupado] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [feedback, setFeedback] = useState<{ color: string; texto: string } | null>(null);
  const [seleccionados, setSeleccionados] = useState<string[]>([]);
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
      setPuedeDeshacer(Boolean(r.puede_deshacer));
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
    const onRefrescar = () => void cargar();
    window.addEventListener('warren:plantilla-condiciones-actualizada', onRefrescar);
    window.addEventListener('warren:config-actualizada', onRefrescar);
    return () => {
      ctrl.abort();
      window.removeEventListener('warren:plantilla-condiciones-actualizada', onRefrescar);
      window.removeEventListener('warren:config-actualizada', onRefrescar);
    };
  }, [cargar]);

  const condEfectiva = useMemo(
    () => ({
      ...(condViva ?? datos?.condiciones_cierre_actual ?? CONDICIONES_CIERRE_DEFECTO),
      marco_eval: '',
    }),
    [condViva, datos?.condiciones_cierre_actual],
  );
  const erroresCondPos = useMemo(
    () => (nuevasSecciones.includes('condiciones_pos') ? validarCondicionesCierre(condEfectiva) : []),
    [nuevasSecciones, condEfectiva],
  );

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
    if (!seleccionados.length || hayCapaBloqueo) return;
    setOcupado(true);
    setFeedback(null);
    try {
      const r = await aplicarPresetsApi({
        nombres: seleccionados,
        marco: marcoDestino,
        activar_secciones: activarSecciones,
      });
      limpiarCondicionesVivas();
      setPuedeDeshacer(true);
      await cargar();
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
    if (hayCapaBloqueo) return;
    setOcupado(true);
    setFeedback(null);
    try {
      const r = await deshacerPresetApi();
      limpiarCondicionesVivas();
      setPuedeDeshacer(false);
      await cargar();
      setFeedback({ color: 'blue', texto: r.mensaje });
      onAplicado();
    } catch (e) {
      setFeedback({ color: 'red', texto: e instanceof Error ? e.message : 'No se pudo deshacer.' });
    } finally {
      setOcupado(false);
    }
  };

  const nombreDuplicado = useMemo(() => {
    const nom = nuevoNombre.trim().toLowerCase();
    if (!nom || editandoNombre) return null;
    return datos?.presets.find((p) => p.nombre.toLowerCase() === nom)?.nombre ?? null;
  }, [nuevoNombre, editandoNombre, datos]);

  const guardar = async () => {
    const nom = (editandoNombre ?? nuevoNombre).trim();
    if (!nom || !nuevasSecciones.length || nombreDuplicado || erroresCondPos.length > 0) return;
    setOcupado(true);
    setFeedback(null);
    const eraEdicion = Boolean(editandoNombre);
    try {
      await guardarPresetApi({
        nombre: nom,
        secciones: nuevasSecciones,
        marco: marcoDestino,
        valores_vivos: {
          ...(valoresVivos ?? {}),
          condiciones_cierre_default: condEfectiva,
        },
        actualizar: eraEdicion,
      });
      setNuevoNombre('');
      setNuevasSecciones([]);
      setEditandoNombre(null);
      await cargar();
      setFeedback({
        color: 'green',
        texto: `✅ Chunckie «${nom}» ${eraEdicion ? 'actualizado' : 'guardado'} con tu configuración actual (${marcoDestino}).`,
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
        Guarda o compone capas parciales de tu configuración («Chunckies») en el marco activo (<b>{marcoDestino}</b>). Al
        aplicar varios en orden, prevalece el último cuando comparten sección.
      </Text>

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
            disabled={
              hayCapaBloqueo || !seleccionados.length || (editandoNombre !== null && seleccionados.includes(editandoNombre))
            }
            onClick={() => void aplicar()}
          >
            ⚡ Aplicar {seleccionados.length || ''} Chunckie{seleccionados.length === 1 ? '' : 's'} en {marcoDestino}
          </Button>
          {puedeDeshacer && (
            <Button size="xs" variant="default" loading={ocupado} disabled={hayCapaBloqueo} onClick={() => void deshacer()}>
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
        error={
          nombreDuplicado
            ? `El nombre «${nombreDuplicado}» ya existe. Elige otro o pulsa ✏️ para actualizarlo.`
            : undefined
        }
      />
      <Group grow gap="xs">
        <Button
          size="compact-xs"
          variant="default"
          onClick={() => setNuevasSecciones(opcionesSecciones.map((o) => o.value))}
        >
          Todas
        </Button>
        <Button size="compact-xs" variant="default" onClick={() => setNuevasSecciones([])}>
          Limpiar
        </Button>
      </Group>
      <MultiSelect
        size="xs"
        label="Secciones a incluir (captura tu configuración actual)"
        placeholder="Elige una o más secciones…"
        data={opcionesSecciones}
        value={nuevasSecciones}
        onChange={setNuevasSecciones}
        searchable
        clearable
      />
      {nuevasSecciones.includes('condiciones_pos') ? (
        erroresCondPos.length > 0 ? (
          <Alert color="red" variant="light" p="xs">
            <Text size="xs">
              ⚠️ Las reglas activas de cierre en <b>6️⃣ Posiciones</b> tienen un error: {erroresCondPos[0]}
            </Text>
          </Alert>
        ) : condEfectiva.activa ? (
          <Text size="xs" c="dimmed">
            ⚡ Capturará: <b>{resumirCondicionesCierre(condEfectiva)}</b>
          </Text>
        ) : (
          <Alert color="yellow" variant="light" p="xs">
            <Text size="xs">
              ⚠️ Capturará: <b>Desactivada</b>. Marca primero las reglas en <b>6️⃣ Posiciones</b> (Registrar posición o
              Gestionar posición abierta).
            </Text>
          </Alert>
        )
      ) : null}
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
          disabled={!nuevoNombre.trim() || !nuevasSecciones.length || Boolean(nombreDuplicado) || erroresCondPos.length > 0}
          onClick={() => void guardar()}
        >
          💾 {editandoNombre ? 'Actualizar Chunckie' : 'Guardar Chunckie'}
        </Button>
      </Group>
    </Stack>
  );
}
