import { Alert, Checkbox, NumberInput, Select, SimpleGrid, Stack, Text } from '@mantine/core';
import type { CondicionesCierre } from '../api/tipos';
import { advertenciasCondicionesCierre, validarCondicionesCierre } from './formato';

const OPC_LOGICA = [
  { value: 'O', label: 'O (la primera que se cumpla)' },
  { value: 'Y', label: 'Y (todas a la vez)' },
];

export function EditorCondicionesCierre({
  valor,
  onChange,
  direccion,
  desaceleracionActiva = true,
}: {
  valor: CondicionesCierre;
  onChange: (nuevo: CondicionesCierre) => void;
  direccion: 'LONG' | 'SHORT';
  desaceleracionActiva?: boolean;
}) {
  const dir = direccion === 'SHORT' ? 'SHORT' : 'LONG';
  const etqDesac = dir === 'LONG' ? 'COMPRA DESACELERANDO' : 'VENTA DESACELERANDO';
  const etqContra = dir === 'LONG' ? 'Señal contraria (VENTA)' : 'Señal contraria (COMPRA)';
  const errores = validarCondicionesCierre(valor);
  const avisos = advertenciasCondicionesCierre(valor);

  const actualizar = (parcial: Partial<CondicionesCierre>) => {
    onChange({ ...valor, marco_eval: '', ...parcial });
  };

  return (
    <Stack gap="xs">
      <Checkbox
        label="⚡ Activar cierre por condiciones del motor Warren"
        checked={valor.activa}
        onChange={(e) => actualizar({ activa: e.currentTarget.checked })}
      />
      {valor.activa ? (
        <Stack gap="xs" pl="sm" style={{ borderLeft: '2px solid rgba(255,255,255,0.12)' }}>
          <Select
            label="Combinación de reglas"
            data={OPC_LOGICA}
            value={valor.logica}
            onChange={(v) => (v === 'Y' || v === 'O') && actualizar({ logica: v })}
            allowDeselect={false}
            size="xs"
          />

          <SimpleGrid cols={{ base: 1, sm: 2 }}>
            <Checkbox
              label={`Veredicto ${etqDesac}`}
              checked={valor.en_desacelerando}
              onChange={(e) => actualizar({ en_desacelerando: e.currentTarget.checked })}
              size="xs"
            />
            <Checkbox
              label="Veredicto NEUTRAL"
              checked={valor.en_neutral}
              onChange={(e) => actualizar({ en_neutral: e.currentTarget.checked })}
              size="xs"
            />
            <Checkbox
              label={etqContra}
              checked={valor.en_senal_contraria}
              onChange={(e) => actualizar({ en_senal_contraria: e.currentTarget.checked })}
              size="xs"
            />
            <Checkbox
              label="Quiebre brusco de tendencia"
              checked={valor.en_quiebre_brusco}
              onChange={(e) => actualizar({ en_quiebre_brusco: e.currentTarget.checked })}
              size="xs"
            />
          </SimpleGrid>

          <SimpleGrid cols={{ base: 1, sm: 2 }}>
            <Stack gap={4}>
              <Checkbox
                label="Confluencia a favor < umbral"
                checked={valor.usar_confluencia_min}
                onChange={(e) => actualizar({ usar_confluencia_min: e.currentTarget.checked })}
                size="xs"
              />
              <NumberInput
                label="Umbral Confluencia (Score)"
                min={-10}
                max={20}
                step={0.25}
                decimalScale={2}
                disabled={!valor.usar_confluencia_min}
                value={valor.confluencia_min}
                onChange={(v) => actualizar({ confluencia_min: typeof v === 'number' ? v : 4.0 })}
                size="xs"
              />
            </Stack>
            <Stack gap={4}>
              <Checkbox
                label="Impulso % < umbral"
                checked={valor.usar_impulso_min}
                onChange={(e) => actualizar({ usar_impulso_min: e.currentTarget.checked })}
                size="xs"
              />
              <NumberInput
                label="Umbral Impulso (%)"
                min={1}
                max={100}
                step={5}
                decimalScale={0}
                disabled={!valor.usar_impulso_min}
                value={valor.impulso_min}
                onChange={(v) => actualizar({ impulso_min: typeof v === 'number' ? v : 40 })}
                size="xs"
              />
            </Stack>
          </SimpleGrid>

          <Checkbox
            label="Solo activar si la posición está en ganancia"
            checked={valor.solo_en_ganancia}
            onChange={(e) => actualizar({ solo_en_ganancia: e.currentTarget.checked })}
            size="xs"
          />
          <Text size="xs" c="dimmed">
            🔔 Al cumplirse en vivo, la app prepara el cierre automático (pantalla + ntfy) esperando tu confirmación.
          </Text>

          {errores.map((err) => (
            <Alert key={err} color="red" variant="light" py={6}>
              ⚠️ {err}
            </Alert>
          ))}
          {avisos.map((av) => (
            <Alert key={av} color="blue" variant="light" py={6}>
              ℹ️ {av}
            </Alert>
          ))}
          {!desaceleracionActiva && (valor.en_desacelerando || valor.en_quiebre_brusco || valor.usar_impulso_min) ? (
            <Text size="xs" c="dimmed">
              ℹ️ DESACELERANDO, Impulso % y Quiebre brusco dependen de Detección de Desaceleración (actívala en Ajustes Avanzados para recibir esas métricas).
            </Text>
          ) : null}
        </Stack>
      ) : null}
    </Stack>
  );
}
