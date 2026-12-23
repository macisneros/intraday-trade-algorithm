import { useCallback, useEffect, useState } from 'react';
import {
  ActionIcon,
  Alert,
  Button,
  Checkbox,
  Divider,
  Group,
  Loader,
  Paper,
  Select,
  Stack,
  Switch,
  Text,
} from '@mantine/core';
import {
  borrarAlertaPrecio,
  crearAlertaPrecio,
  editarAlertaPrecio,
  obtenerAlertasPrecio,
  reactivarAlertaPrecio,
} from '../api/cliente';
import type { AlertaPrecioItem, AlertasPrecioResponse } from '../api/tipos';
import { CampoNumero } from '../util/CampoNumero';

interface Props {
  activasOn: boolean;
  movilOn: boolean;
  navegadorOn: boolean;
  marcoRef: string;
  replayActivo?: boolean;
  onCambioInterruptor: (
    clave: 'ntfy_alertas_precio' | 'ntfy_movil_alertas' | 'browser_notif_alertas',
    valor: boolean,
  ) => void;
  onListaCambiada?: () => void;
}

export function SeccionAlertas({
  activasOn,
  movilOn,
  navegadorOn,
  marcoRef,
  replayActivo = false,
  onCambioInterruptor,
  onListaCambiada,
}: Props) {
  const [estado, setEstado] = useState<AlertasPrecioResponse | null>(null);
  const [ticker, setTicker] = useState<string>('');
  const [condicion, setCondicion] = useState<'>=' | '<='>('>=');
  const [precioObj, setPrecioObj] = useState<number>(100);
  const [nivelRapido, setNivelRapido] = useState<string | null>(null);
  const [cargando, setCargando] = useState(true);
  const [ocupado, setOcupado] = useState(false);
  const [aviso, setAviso] = useState<{ nivel: 'success' | 'warning' | 'error'; texto: string } | null>(null);

  const [editId, setEditId] = useState<string | null>(null);
  const [editEsActiva, setEditEsActiva] = useState(true);
  const [editCond, setEditCond] = useState<'>=' | '<='>('>=');
  const [editPrecio, setEditPrecio] = useState<number>(100);
  const [editPausar, setEditPausar] = useState(false);

  const cargar = useCallback(
    async (tk?: string) => {
      try {
        const res = await obtenerAlertasPrecio(tk || undefined, marcoRef);
        setEstado(res);
        setTicker((prev) => prev || res.ticker_seleccionado);
        if (res.niveles_rapidos.length > 0) {
          setNivelRapido((prev) =>
            prev && res.niveles_rapidos.some((n) => n.etiqueta === prev) ? prev : res.niveles_rapidos[0].etiqueta,
          );
        } else {
          setNivelRapido(null);
        }
      } catch (e) {
        setAviso({
          nivel: 'error',
          texto: e instanceof Error ? e.message : 'No se pudieron leer las alertas.',
        });
      } finally {
        setCargando(false);
      }
    },
    [marcoRef],
  );

  useEffect(() => {
    void cargar(ticker || undefined);
  }, [cargar, ticker]);

  useEffect(() => {
    const onCfg = () => void cargar(ticker || undefined);
    window.addEventListener('warren:config-actualizada', onCfg);
    return () => window.removeEventListener('warren:config-actualizada', onCfg);
  }, [cargar, ticker]);

  const deshab = !activasOn;

  const crear = async () => {
    if (!ticker || ocupado) return;
    setOcupado(true);
    setAviso(null);
    try {
      await crearAlertaPrecio({ ticker, condicion, precio_objetivo: precioObj });
      await cargar(ticker);
      setAviso({ nivel: 'success', texto: `✅ Alerta creada: ${ticker} ${condicion} $${precioObj.toFixed(2)}` });
      onListaCambiada?.();
    } catch (e) {
      setAviso({ nivel: 'warning', texto: e instanceof Error ? e.message : 'No se pudo crear la alerta.' });
    } finally {
      setOcupado(false);
    }
  };

  const crearRapida = async () => {
    if (!estado || !nivelRapido || ocupado) return;
    const niv = estado.niveles_rapidos.find((n) => n.etiqueta === nivelRapido);
    if (!niv) return;
    setOcupado(true);
    setAviso(null);
    try {
      await crearAlertaPrecio({
        ticker,
        condicion: niv.condicion,
        precio_objetivo: niv.precio,
        nivel: niv.nombre,
      });
      await cargar(ticker);
      setAviso({ nivel: 'success', texto: `⚡ Alerta rápida creada: ${ticker} · ${niv.etiqueta}` });
      onListaCambiada?.();
    } catch (e) {
      setAviso({ nivel: 'warning', texto: e instanceof Error ? e.message : 'No se pudo crear la alerta rápida.' });
    } finally {
      setOcupado(false);
    }
  };

  const abrirEdicion = (a: AlertaPrecioItem, esActiva: boolean) => {
    if (editId === a.id) {
      setEditId(null);
      return;
    }
    setEditId(a.id);
    setEditEsActiva(esActiva);
    setEditCond(a.condicion === '<=' ? '<=' : '>=');
    setEditPrecio(Number(a.precio_objetivo));
    setEditPausar(Boolean(estado?.pausadas_ids.includes(a.id)));
    setAviso(null);
  };

  const guardarEdicion = async (id: string) => {
    if (ocupado) return;
    setOcupado(true);
    setAviso(null);
    try {
      await editarAlertaPrecio(id, {
        condicion: editCond,
        precio_objetivo: editPrecio,
        mantener_pausada: editEsActiva ? editPausar : false,
      });
      setEditId(null);
      await cargar(ticker);
      onListaCambiada?.();
    } catch (e) {
      setAviso({ nivel: 'warning', texto: e instanceof Error ? e.message : 'No se pudo actualizar la alerta.' });
    } finally {
      setOcupado(false);
    }
  };

  const reactivar = async (id: string) => {
    if (ocupado) return;
    setOcupado(true);
    setAviso(null);
    try {
      await reactivarAlertaPrecio(id);
      await cargar(ticker);
      onListaCambiada?.();
    } catch (e) {
      setAviso({ nivel: 'warning', texto: e instanceof Error ? e.message : 'No se pudo reactivar.' });
    } finally {
      setOcupado(false);
    }
  };

  const borrar = async (id: string) => {
    if (ocupado) return;
    setOcupado(true);
    setAviso(null);
    try {
      await borrarAlertaPrecio(id);
      if (editId === id) setEditId(null);
      await cargar(ticker);
      onListaCambiada?.();
    } catch (e) {
      setAviso({ nivel: 'error', texto: e instanceof Error ? e.message : 'No se pudo borrar.' });
    } finally {
      setOcupado(false);
    }
  };

  const pausadas = new Set(estado?.pausadas_ids ?? []);

  return (
    <Stack gap="xs">
      {replayActivo && (
        <Alert color="violet" variant="light" p="xs">
          <Text size="xs">⏪ En Modo Replay no se disparan alertas del replay; las alertas de precio en vivo siguen activas.</Text>
        </Alert>
      )}
      <Switch
        label="Activar alertas"
        checked={activasOn}
        onChange={(e) => onCambioInterruptor('ntfy_alertas_precio', e.currentTarget.checked)}
      />
      <Checkbox
        label="📱 Notificar en la app móvil"
        checked={movilOn}
        disabled={deshab}
        onChange={(e) => onCambioInterruptor('ntfy_movil_alertas', e.currentTarget.checked)}
      />
      <Checkbox
        label="🌐 Notificar alertas en el navegador"
        checked={navegadorOn}
        disabled={deshab}
        onChange={(e) => onCambioInterruptor('browser_notif_alertas', e.currentTarget.checked)}
      />
      {activasOn && !movilOn && !navegadorOn && (
        <Text size="xs" c="dimmed">
          ℹ️ Activa al menos un canal (app móvil o navegador) para recibir alertas.
        </Text>
      )}

      {cargando && !estado ? (
        <Loader size="xs" />
      ) : (
        <>
          <Group gap="xs" wrap="nowrap">
            <Select
              label="Ticker"
              data={estado?.opciones_ticker ?? ['SPY']}
              value={ticker}
              onChange={(v) => v && setTicker(v)}
              searchable
              allowDeselect={false}
              disabled={deshab}
              size="xs"
              style={{ flex: 1.4 }}
            />
            <Select
              label="Condición"
              data={['>=', '<=']}
              value={condicion}
              onChange={(v) => v && setCondicion(v as '>=' | '<=')}
              allowDeselect={false}
              disabled={deshab}
              size="xs"
              style={{ flex: 1 }}
            />
          </Group>

          {estado?.precio_actual !== null && estado?.precio_actual !== undefined && (
            <Text size="xs" c="dimmed">
              Precio actual de <b>{ticker}</b>: <b>${estado.precio_actual.toFixed(2)}</b>
            </Text>
          )}

          <Group gap="xs" align="flex-end" wrap="nowrap">
            <CampoNumero
              label="Precio Obj. ($)"
              min={0.01}
              step={0.5}
              decimalScale={2}
              fixedDecimalScale
              value={precioObj}
              onChange={(v) => setPrecioObj(Number(v) || 0.01)}
              disabled={deshab}
              size="xs"
              style={{ flex: 1.5 }}
            />
            <Button size="xs" disabled={deshab || ocupado} loading={ocupado} onClick={() => void crear()}>
              ➕ Crear
            </Button>
          </Group>

          {estado && estado.niveles_rapidos.length > 0 ? (
            <Stack gap={4}>
              <Text size="xs" c="dimmed">
                ⚡ Alerta rápida a nivel clave ({ticker} · {marcoRef}):
              </Text>
              <Group gap="xs" wrap="nowrap">
                <Select
                  aria-label="Nivel clave"
                  data={estado.niveles_rapidos.map((n) => n.etiqueta)}
                  value={nivelRapido}
                  onChange={setNivelRapido}
                  allowDeselect={false}
                  disabled={deshab}
                  size="xs"
                  style={{ flex: 1 }}
                />
                <Button size="xs" variant="light" disabled={deshab || ocupado || !nivelRapido} onClick={() => void crearRapida()}>
                  ⚡ Crear
                </Button>
              </Group>
            </Stack>
          ) : (
            <Text size="xs" c="dimmed">
              ⚡ Alertas rápidas: disponibles cuando el motor publique datos del ticker.
            </Text>
          )}

          {aviso && (
            <Alert
              color={aviso.nivel === 'success' ? 'green' : aviso.nivel === 'warning' ? 'yellow' : 'red'}
              variant="light"
              p="xs"
              withCloseButton
              onClose={() => setAviso(null)}
            >
              <Text size="xs">{aviso.texto}</Text>
            </Alert>
          )}

          <Divider label="Activas" labelPosition="left" />
          {(estado?.activas ?? []).length === 0 ? (
            <Text size="xs" c="dimmed">
              Sin alertas activas.
            </Text>
          ) : (
            <Stack gap={6}>
              {(estado?.activas ?? []).map((a) => (
                <Paper key={a.id} withBorder p={6} radius="sm">
                  <Group justify="space-between" gap="xs" wrap="nowrap">
                    <Text size="xs" style={{ flex: 1 }}>
                      <code>{a.ticker}</code>{' '}
                      <b>
                        {a.condicion} ${Number(a.precio_objetivo).toFixed(2)}
                      </b>
                      {a.nivel ? ` · ${a.nivel}` : ''}
                      {pausadas.has(a.id) ? ' (pausada)' : ''}
                    </Text>
                    <Group gap={4} wrap="nowrap">
                      <ActionIcon
                        size="sm"
                        variant="subtle"
                        aria-label={`Editar alerta ${a.ticker}`}
                        disabled={deshab || ocupado}
                        onClick={() => abrirEdicion(a, true)}
                      >
                        ✏️
                      </ActionIcon>
                      <ActionIcon
                        size="sm"
                        variant="subtle"
                        color="red"
                        aria-label={`Borrar alerta ${a.ticker}`}
                        disabled={deshab || ocupado}
                        onClick={() => void borrar(a.id)}
                      >
                        🗑️
                      </ActionIcon>
                    </Group>
                  </Group>
                  {editId === a.id && (
                    <Stack gap={6} mt={6}>
                      <Group gap={6} wrap="nowrap">
                        <Select
                          label="Cond."
                          data={['>=', '<=']}
                          value={editCond}
                          onChange={(v) => v && setEditCond(v as '>=' | '<=')}
                          allowDeselect={false}
                          size="xs"
                          w={72}
                        />
                        <CampoNumero
                          label="Precio ($)"
                          min={0.01}
                          step={0.5}
                          decimalScale={2}
                          fixedDecimalScale
                          value={editPrecio}
                          onChange={(v) => setEditPrecio(Number(v) || 0.01)}
                          size="xs"
                          style={{ flex: 1 }}
                        />
                      </Group>
                      <Checkbox
                        size="xs"
                        label="Mantener en Activas sin disparar ahora"
                        checked={editPausar}
                        onChange={(e) => setEditPausar(e.currentTarget.checked)}
                      />
                      <Group grow gap={6}>
                        <Button size="xs" loading={ocupado} onClick={() => void guardarEdicion(a.id)}>
                          💾 Guardar
                        </Button>
                        <Button size="xs" variant="default" onClick={() => setEditId(null)}>
                          Cancelar
                        </Button>
                      </Group>
                    </Stack>
                  )}
                </Paper>
              ))}
            </Stack>
          )}

          <Divider label="Disparadas" labelPosition="left" />
          {(estado?.disparadas ?? []).length === 0 ? (
            <Text size="xs" c="dimmed">
              Sin alertas disparadas.
            </Text>
          ) : (
            <Stack gap={6}>
              {(estado?.disparadas ?? []).map((d) => (
                <Paper key={d.id} withBorder p={6} radius="sm">
                  <Group justify="space-between" gap="xs" wrap="nowrap">
                    <Text size="xs" c="dimmed" style={{ flex: 1 }}>
                      <s>
                        <code>{d.ticker}</code> {d.condicion} ${Number(d.precio_objetivo).toFixed(2)}
                      </s>
                      {d.disparada_en ? ` · ${d.disparada_en}` : ''}
                    </Text>
                    <Group gap={4} wrap="nowrap">
                      <ActionIcon
                        size="sm"
                        variant="subtle"
                        aria-label={`Editar alerta disparada ${d.ticker}`}
                        disabled={deshab || ocupado}
                        onClick={() => abrirEdicion(d, false)}
                      >
                        ✏️
                      </ActionIcon>
                      <ActionIcon
                        size="sm"
                        variant="subtle"
                        color="teal"
                        aria-label={`Reactivar alerta ${d.ticker}`}
                        title="Validar y reactivar alerta (1x)"
                        disabled={deshab || ocupado}
                        onClick={() => void reactivar(d.id)}
                      >
                        ↺
                      </ActionIcon>
                      <ActionIcon
                        size="sm"
                        variant="subtle"
                        color="red"
                        aria-label={`Borrar alerta disparada ${d.ticker}`}
                        disabled={deshab || ocupado}
                        onClick={() => void borrar(d.id)}
                      >
                        🗑️
                      </ActionIcon>
                    </Group>
                  </Group>
                  {editId === d.id && (
                    <Stack gap={6} mt={6}>
                      <Group gap={6} wrap="nowrap">
                        <Select
                          label="Cond."
                          data={['>=', '<=']}
                          value={editCond}
                          onChange={(v) => v && setEditCond(v as '>=' | '<=')}
                          allowDeselect={false}
                          size="xs"
                          w={72}
                        />
                        <CampoNumero
                          label="Precio ($)"
                          min={0.01}
                          step={0.5}
                          decimalScale={2}
                          fixedDecimalScale
                          value={editPrecio}
                          onChange={(v) => setEditPrecio(Number(v) || 0.01)}
                          size="xs"
                          style={{ flex: 1 }}
                        />
                      </Group>
                      <Group grow gap={6}>
                        <Button size="xs" loading={ocupado} onClick={() => void guardarEdicion(d.id)}>
                          💾 Guardar
                        </Button>
                        <Button size="xs" variant="default" onClick={() => setEditId(null)}>
                          Cancelar
                        </Button>
                      </Group>
                    </Stack>
                  )}
                </Paper>
              ))}
            </Stack>
          )}
        </>
      )}
    </Stack>
  );
}
