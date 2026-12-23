import { useEffect, useMemo, useState } from 'react';
import {
  Accordion,
  Alert,
  Button,
  Checkbox,
  Group,
  MultiSelect,
  NumberInput,
  Paper,
  SegmentedControl,
  Select,
  SimpleGrid,
  Stack,
  Text,
  TextInput,
} from '@mantine/core';
import { editarPosicionCerradaApi, eliminarPosicionesCerradasApi } from '../api/cliente';
import type { DetallePosCerrada } from '../api/tipos';
import { MOTIVOS_CIERRE_DEFECTO } from './formato';

const usd = (n: number) => n.toLocaleString('en-US', { style: 'currency', currency: 'USD' });

/** Si al borrar esas operaciones su resultado sale también de tu capital. Las ficticias no lo tocan: no se pregunta. */
function PreguntaCapital({
  borrar,
  capital,
  restar,
  onChange,
}: {
  borrar: DetallePosCerrada[];
  capital: number | undefined;
  restar: boolean;
  onChange: (restar: boolean) => void;
}) {
  const reales = borrar.filter((d) => !d.ficticia && d.pnl_usd_realizado);
  if (!reales.length || capital === undefined) return null;
  const suma = reales.reduce((t, d) => t + (d.pnl_usd_realizado ?? 0), 0);
  return (
    <Stack gap={2} align="flex-start">
      <SegmentedControl
        size="xs"
        aria-label="Qué hacer con tu capital"
        data={[
          { value: 'no', label: 'No cambiar mi capital' },
          { value: 'restar', label: 'Restar de mi capital' },
        ]}
        value={restar ? 'restar' : 'no'}
        onChange={(v) => onChange(v === 'restar')}
      />
      <Text size="xs" c="dimmed">
        {restar ? `Tu capital pasa de ${usd(capital)} a ${usd(capital - suma)}.` : `Tu capital se queda en ${usd(capital)}.`}
      </Text>
    </Stack>
  );
}

export function DiarioEdicion({
  detalles,
  capitalCuenta,
  motivosValidos = MOTIVOS_CIERRE_DEFECTO,
  onExito,
  onError,
}: {
  detalles: DetallePosCerrada[];
  /** El de 💼 Gestión de Riesgo. */
  capitalCuenta?: number;
  motivosValidos?: string[];
  onExito: (mensaje: string) => void;
  onError: (mensaje: string) => void;
}) {
  const [selId, setSelId] = useState<string>(detalles[0]?.id ?? '');
  const [motivo, setMotivo] = useState<string>('Manual');
  const [nota, setNota] = useState<string>('');
  const [precioSalida, setPrecioSalida] = useState<number>(0);
  const [capital, setCapital] = useState<number | ''>('');
  const [confirmarUna, setConfirmarUna] = useState<boolean>(false);

  const [restarUna, setRestarUna] = useState<boolean>(false);
  const [restarLote, setRestarLote] = useState<boolean>(false);

  const [bulkSel, setBulkSel] = useState<string[]>([]);
  const [bulkAll, setBulkAll] = useState<boolean>(false);
  const [bulkConfirm, setBulkConfirm] = useState<boolean>(false);
  const [ocupado, setOcupado] = useState<boolean>(false);

  const sel = useMemo(() => detalles.find((d) => d.id === selId) ?? detalles[0] ?? null, [detalles, selId]);

  useEffect(() => {
    if (detalles.length && !detalles.some((d) => d.id === selId)) {
      setSelId(detalles[0].id);
    }
    const idsValidos = new Set(detalles.map((d) => d.id));
    setBulkSel((prev) => prev.filter((id) => idsValidos.has(id)));
  }, [detalles, selId]);

  const sigSel = sel ? `${sel.id}|${sel.motivo_cierre ?? ''}|${sel.nota ?? ''}|${sel.precio_salida ?? ''}|${sel.capital_cierre ?? ''}` : '';
  useEffect(() => {
    if (!sel) return;
    setMotivo(sel.motivo_cierre || 'Manual');
    setNota(sel.nota || '');
    setPrecioSalida(sel.precio_salida ?? 0);
    setCapital(sel.capital_cierre ?? '');
    setConfirmarUna(false);
    setRestarUna(false);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [sigSel]);

  if (!detalles.length || !sel) return null;

  const opcionesCerradas = detalles.map((d) => ({ value: d.id, label: d.etiqueta_selector }));
  const opcionesMotivos = motivosValidos.includes(sel.motivo_cierre)
    ? motivosValidos
    : [...motivosValidos, sel.motivo_cierre];
  const idsBorrar = bulkAll ? detalles.map((d) => d.id) : bulkSel;

  const ejecutar = async (fn: () => Promise<{ mensaje: string }>) => {
    setOcupado(true);
    try {
      const r = await fn();
      onExito(r.mensaje);
    } catch (e) {
      onError(e instanceof Error ? e.message : 'No se pudo completar la acción.');
    } finally {
      setOcupado(false);
    }
  };

  return (
    <Accordion variant="contained">
      <Accordion.Item value="editar-diario">
        <Accordion.Control>🛠️ Editar o limpiar operaciones cerradas</Accordion.Control>
        <Accordion.Panel>
          <SimpleGrid cols={{ base: 1, md: 2 }} spacing="md">
            <Paper withBorder p="sm" radius="md">
              <Stack gap="xs">
                <Text fw={700} size="sm">
                  ✏️ Editar operación cerrada
                </Text>
                <Select
                  label="Operación cerrada:"
                  data={opcionesCerradas}
                  value={sel.id}
                  onChange={(v) => v && setSelId(v)}
                  allowDeselect={false}
                  size="xs"
                />
                <Select
                  label="Motivo de cierre"
                  data={opcionesMotivos}
                  value={motivo}
                  onChange={(v) => v && setMotivo(v)}
                  allowDeselect={false}
                  size="xs"
                />
                <NumberInput
                  label="Precio de salida ($)"
                  value={precioSalida}
                  min={0.01}
                  step={0.01}
                  decimalScale={4}
                  onChange={(v) => setPrecioSalida(Number(v) || 0)}
                  size="xs"
                />
                {sel.ficticia ? null : (
                  <NumberInput
                    label="Capital al cerrar ($)"
                    description="El de tu cuenta justo antes de este cierre. Si lo corriges, también se corrigen los siguientes."
                    value={capital}
                    min={1}
                    decimalScale={2}
                    thousandSeparator=","
                    onChange={(v) => setCapital(v === '' ? '' : Number(v) || '')}
                    size="xs"
                  />
                )}
                <TextInput
                  label="Nota"
                  value={nota}
                  onChange={(e) => setNota(e.currentTarget.value)}
                  size="xs"
                />
                <Group grow gap="xs">
                  <Button
                    size="xs"
                    loading={ocupado}
                    onClick={() =>
                      void ejecutar(() =>
                        editarPosicionCerradaApi(sel.id, {
                          motivo_cierre: motivo,
                          nota,
                          // Solo si lo cambiaste: con otro precio se recalcula la ganancia.
                          ...(precioSalida > 0 && precioSalida !== sel.precio_salida ? { precio_salida: precioSalida } : {}),
                          ...(!sel.ficticia && capital !== '' && capital !== (sel.capital_cierre ?? '') ? { capital_cierre: capital } : {}),
                        }),
                      )
                    }
                  >
                    💾 Guardar cambios
                  </Button>
                  <Button
                    size="xs"
                    variant="light"
                    color="red"
                    disabled={ocupado}
                    onClick={() => setConfirmarUna((prev) => !prev)}
                  >
                    🗑️ Borrar cerrada
                  </Button>
                </Group>
                {confirmarUna ? (
                  <Alert color="red" variant="light" py={6}>
                    <PreguntaCapital borrar={[sel]} capital={capitalCuenta} restar={restarUna} onChange={setRestarUna} />
                    <Group justify="space-between" align="center" gap="xs">
                      <Text size="xs">¿Eliminar permanentemente esta operación cerrada de {sel.ticker}?</Text>
                      <Group gap="xs">
                        <Button size="xs" variant="default" onClick={() => setConfirmarUna(false)}>
                          Cancelar
                        </Button>
                        <Button
                          size="xs"
                          color="red"
                          loading={ocupado}
                          onClick={() =>
                            void ejecutar(async () => {
                              const r = await eliminarPosicionesCerradasApi([sel.id], true, restarUna);
                              setConfirmarUna(false);
                              return r;
                            })
                          }
                        >
                          Confirmar borrado
                        </Button>
                      </Group>
                    </Group>
                  </Alert>
                ) : null}
              </Stack>
            </Paper>

            <Paper withBorder p="sm" radius="md">
              <Stack gap="xs">
                <Text fw={700} size="sm">
                  🧹 Limpiar operaciones de prueba / en lote
                </Text>
                <MultiSelect
                  label="Selecciona operaciones a eliminar:"
                  data={opcionesCerradas}
                  value={bulkSel}
                  onChange={(v) => {
                    setBulkSel(v);
                    setBulkConfirm(false);
                  }}
                  disabled={bulkAll}
                  searchable
                  clearable
                  size="xs"
                />
                <Checkbox
                  size="xs"
                  label={`Seleccionar todas las ${detalles.length} operación(es) del filtro actual`}
                  checked={bulkAll}
                  onChange={(e) => {
                    setBulkAll(e.currentTarget.checked);
                    setBulkConfirm(false);
                  }}
                />
                <PreguntaCapital
                  borrar={detalles.filter((d) => idsBorrar.includes(d.id))}
                  capital={capitalCuenta}
                  restar={restarLote}
                  onChange={setRestarLote}
                />
                {idsBorrar.length > 0 ? (
                  <Checkbox
                    size="xs"
                    label={`Confirmo eliminar permanentemente ${idsBorrar.length} operación(es) cerrada(s)`}
                    checked={bulkConfirm}
                    onChange={(e) => setBulkConfirm(e.currentTarget.checked)}
                  />
                ) : null}
                <Button
                  size="xs"
                  color="red"
                  variant="light"
                  loading={ocupado}
                  disabled={!idsBorrar.length || !bulkConfirm}
                  onClick={() =>
                    void ejecutar(async () => {
                      const r = await eliminarPosicionesCerradasApi(idsBorrar, true, restarLote);
                      setBulkSel([]);
                      setBulkAll(false);
                      setBulkConfirm(false);
                      setRestarLote(false);
                      return r;
                    })
                  }
                >
                  🧹 Eliminar seleccionadas ({idsBorrar.length})
                </Button>
              </Stack>
            </Paper>
          </SimpleGrid>
        </Accordion.Panel>
      </Accordion.Item>
    </Accordion>
  );
}
