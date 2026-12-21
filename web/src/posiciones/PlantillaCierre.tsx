import { useState } from 'react';
import { Button, Group, Text } from '@mantine/core';
import { guardarPlantillaCondicionesApi } from '../api/cliente';
import type { CondicionesCierre } from '../api/tipos';
import { limpiarCondicionesVivas } from './condicionesVivas';
import { mismasCondiciones, resumirCondicionesCierre } from './formato';

/**
 * Botones de la plantilla por defecto de condiciones de cierre, como en Streamlit:
 * - `alta`: «⭐ Guardar como plantilla por defecto» o «🚫 Desactivar plantilla por defecto».
 * - `edicion`: «⭐ Guardar como plantilla» y «📥 Cargar plantilla».
 */
export function PlantillaCierre({
  modo,
  condiciones,
  plantilla,
  hayErrores,
  onCargar,
  onGuardada,
}: {
  modo: 'alta' | 'edicion';
  condiciones: CondicionesCierre;
  plantilla: CondicionesCierre | undefined;
  hayErrores: boolean;
  onCargar?: (c: CondicionesCierre) => void;
  onGuardada: (mensaje: string, plantilla: CondicionesCierre) => void;
}) {
  const [ocupado, setOcupado] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const tplActiva = Boolean(plantilla?.activa);
  const resumenTpl = resumirCondicionesCierre(plantilla ? { ...plantilla, marco_eval: '' } : plantilla);

  const guardar = async () => {
    setOcupado(true);
    setError(null);
    try {
      const r = await guardarPlantillaCondicionesApi({ ...condiciones, marco_eval: '' });
      limpiarCondicionesVivas();
      window.dispatchEvent(new CustomEvent('warren:plantilla-condiciones-actualizada'));
      onGuardada(r.mensaje, r.condiciones);
    } catch (e) {
      setError(e instanceof Error ? e.message : 'No se pudo guardar la plantilla.');
    } finally {
      setOcupado(false);
    }
  };

  if (modo === 'alta') {
    if (!condiciones.activa && !tplActiva) return null;
    return (
      <Group gap="xs" wrap="wrap">
        {condiciones.activa ? (
          <Button
            size="xs"
            variant="light"
            loading={ocupado}
            disabled={hayErrores}
            title="Guarda estas reglas del motor Warren para pre-cargarlas en nuevas posiciones y capturarlas en 🧩 Chunckies."
            onClick={() => void guardar()}
          >
            ⭐ Guardar como plantilla por defecto
          </Button>
        ) : (
          <Button
            size="xs"
            variant="default"
            loading={ocupado}
            title="Deja de precargar el cierre condicional automáticamente en nuevas posiciones."
            onClick={() => void guardar()}
          >
            🚫 Desactivar plantilla por defecto
          </Button>
        )}
        {tplActiva ? (
          <Text size="xs" c="dimmed">
            📌 Plantilla por defecto activa: <b>{resumenTpl}</b>
          </Text>
        ) : null}
        {error ? (
          <Text size="xs" c="red">
            {error}
          </Text>
        ) : null}
      </Group>
    );
  }

  const mostrarCargar = Boolean(plantilla && tplActiva && !mismasCondiciones(condiciones, plantilla));
  const mostrarGuardar = condiciones.activa;
  if (!mostrarCargar && !mostrarGuardar) return null;
  return (
    <>
      {mostrarCargar ? (
        <Text size="xs" c="dimmed">
          📌 Plantilla activa en sesión: <b>{resumenTpl}</b>
        </Text>
      ) : null}
      <Group grow gap="xs">
        {mostrarGuardar ? (
          <Button
            size="xs"
            variant="light"
            loading={ocupado}
            disabled={hayErrores}
            title="Guarda estas reglas como plantilla por defecto y para capturarlas en 🧩 Chunckies."
            onClick={() => void guardar()}
          >
            ⭐ Guardar como plantilla
          </Button>
        ) : null}
        {mostrarCargar && plantilla ? (
          <Button
            size="xs"
            variant="default"
            title={`Carga la plantilla activa (${resumenTpl}) en este editor.`}
            onClick={() => onCargar?.({ ...plantilla, marco_eval: '' })}
          >
            📥 Cargar plantilla
          </Button>
        ) : null}
      </Group>
      {error ? (
        <Text size="xs" c="red">
          {error}
        </Text>
      ) : null}
    </>
  );
}
