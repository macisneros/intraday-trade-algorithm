import { useEffect, useMemo, useRef, useState } from 'react';
import {
  Alert,
  Button,
  Checkbox,
  Group,
  NumberInput,
  Paper,
  Select,
  SimpleGrid,
  Stack,
  Text,
  TextInput,
  Title,
  Tooltip,
} from '@mantine/core';
import {
  aplicarTrailingSlApi,
  cerrarPosicionApi,
  editarPosicionAbierta,
  eliminarPosicionesAbiertasApi,
  moverSlBreakevenApi,
} from '../api/cliente';
import type { AvisoParteEntrada, CondicionesCierre, DetallePosAbierta, ParamsRiesgoPos } from '../api/tipos';
import { SalidaPosicion } from '../basico/SalidaPosicion';
import { EditorCondicionesCierre } from './EditorCondicionesCierre';
import { PlantillaCierre } from './PlantillaCierre';
import { TarjetaParteEntrada } from './TarjetaParteEntrada';
import { publicarCondicionesVivas } from './condicionesVivas';
import {
  CONDICIONES_CIERRE_DEFECTO,
  MOTIVOS_CIERRE_DEFECTO,
  fmtPrecio,
  fmtQty,
  fmtSignedUsd,
  validarCondicionesCierre,
} from './formato';

export function GestionPosicionAbierta({
  detalles,
  paramsRiesgo,
  motivosValidos = MOTIVOS_CIERRE_DEFECTO,
  plantillaCondiciones,
  modoReplay = false,
  replayTsIso = '',
  syncCondToken = 0,
  ocupadoParte = false,
  limiteDiario = null,
  onEntreParte,
  onDescartarParte,
  onExito,
  onError,
}: {
  detalles: DetallePosAbierta[];
  plantillaCondiciones?: CondicionesCierre;
  paramsRiesgo?: ParamsRiesgoPos;
  motivosValidos?: string[];
  modoReplay?: boolean;
  replayTsIso?: string;
  syncCondToken?: number;
  ocupadoParte?: boolean;
  limiteDiario?: string | null;
  onEntreParte: (aviso: AvisoParteEntrada, acciones: number, precio: number) => Promise<string | null>;
  onDescartarParte: (aviso: AvisoParteEntrada) => void;
  onExito: (mensaje: string) => void;
  onError: (mensaje: string) => void;
}) {
  const [selId, setSelId] = useState<string>('');
  const pos = useMemo(() => detalles.find((d) => d.id === selId) ?? null, [detalles, selId]);

  // Estado de cierre
  const [precioSalida, setPrecioSalida] = useState<number>(0);
  // true si el usuario escribió el precio de salida: entonces deja de seguir al precio actual.
  const precioTocadoRef = useRef(false);
  const [qtyCerrar, setQtyCerrar] = useState<number>(1);
  const [motivoCerrar, setMotivoCerrar] = useState<string>('Manual');
  const [notaCerrar, setNotaCerrar] = useState<string>('');
  const [confirmAtipico, setConfirmAtipico] = useState<boolean>(false);

  // Estado de edición
  const [pxEdit, setPxEdit] = useState<number>(0);
  const [slEdit, setSlEdit] = useState<number>(0);
  const [tpEdit, setTpEdit] = useState<number>(0);
  const [qtyEdit, setQtyEdit] = useState<number>(1);
  const [notaEdit, setNotaEdit] = useState<string>('');
  const [condEdit, setCondEdit] = useState<CondicionesCierre>(CONDICIONES_CIERRE_DEFECTO);
  const [forzarRiesgo, setForzarRiesgo] = useState<boolean>(false);
  const [confirmarEliminar, setConfirmarEliminar] = useState<boolean>(false);
  const [tplPendienteAviso, setTplPendienteAviso] = useState<boolean>(false);
  const [ocupado, setOcupado] = useState<boolean>(false);

  useEffect(() => {
    if (selId && !detalles.some((d) => d.id === selId)) {
      setSelId('');
    }
  }, [detalles, selId]);

  // Solo reinicia los campos editables si cambió de posición o cambiaron valores persistidos (evita borrar ediciones cada 60s).
  const sigPos = pos
    ? JSON.stringify([
        pos.id,
        pos.precio_entrada,
        pos.sl ?? null,
        pos.tp ?? null,
        pos.cantidad,
        pos.nota ?? '',
        pos.condiciones_cierre ?? null,
        pos.en_breakeven,
      ])
    : '';
  useEffect(() => {
    if (!pos) return;
    const pDef = Math.max(0.01, Number((pos.precio_actual ?? pos.precio_entrada).toFixed(2)));
    setPrecioSalida(pDef);
    precioTocadoRef.current = false;
    setQtyCerrar(Number(pos.cantidad.toFixed(4)));
    setMotivoCerrar('Manual');
    setNotaCerrar(pos.nota ?? '');
    setConfirmAtipico(false);

    setPxEdit(Math.max(0.01, Number(pos.precio_entrada.toFixed(2))));
    setSlEdit(pos.sl && pos.sl > 0 ? Number(pos.sl.toFixed(2)) : 0);
    setTpEdit(pos.tp && pos.tp > 0 ? Number(pos.tp.toFixed(2)) : 0);
    setQtyEdit(Number(pos.cantidad.toFixed(4)));
    setNotaEdit(pos.nota ?? '');
    setCondEdit({ ...(pos.condiciones_cierre ?? CONDICIONES_CIERRE_DEFECTO), marco_eval: '' });
    setForzarRiesgo(false);
    setConfirmarEliminar(false);
    setTplPendienteAviso(false);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [sigPos]);

  // El precio de salida sugerido sigue al precio actual en cada refresco mientras no lo hayas escrito tú
  // (si no, en vivo se cerraría con el precio de cuando elegiste la posición).
  const precioActual = pos?.precio_actual;
  useEffect(() => {
    if (precioTocadoRef.current) return;
    if (typeof precioActual === 'number' && precioActual > 0) {
      setPrecioSalida(Math.max(0.01, Number(precioActual.toFixed(2))));
    }
  }, [precioActual]);

  // En Replay (ficticia), al avanzar o retroceder velas el precio sugerido pasa a ser el de la vela nueva,
  // aunque hubieras escrito otro en la vela anterior (pero una recarga en la misma vela no lo pisa).
  useEffect(() => {
    if (!modoReplay) return;
    precioTocadoRef.current = false;
    if (pos?.ficticia && typeof pos.precio_actual === 'number' && pos.precio_actual > 0) {
      setPrecioSalida(Math.max(0.01, Number(pos.precio_actual.toFixed(2))));
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [modoReplay, replayTsIso]);

  // Al aplicar un Chunckie con condiciones desde el sidebar, reflejarlo en el editor de la posición seleccionada.
  useEffect(() => {
    if (!syncCondToken || !pos || !plantillaCondiciones) return;
    setCondEdit({ ...plantillaCondiciones, marco_eval: '' });
    setTplPendienteAviso(true);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [syncCondToken]);

  const opciones = useMemo(
    () => [
      { value: '', label: '— Ninguna posición seleccionada —' },
      ...detalles.map((d) => ({ value: d.id, label: d.etiqueta_selector })),
    ],
    [detalles],
  );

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

  if (!detalles.length) return null;

  const qtyTotal = pos ? Number(pos.cantidad.toFixed(4)) : 0;
  const esParcial = pos ? qtyCerrar < qtyTotal - 1e-6 : false;
  const pnlParcialEst = pos
    ? (pos.direccion === 'LONG' ? precioSalida - pos.precio_entrada : pos.precio_entrada - precioSalida) * qtyCerrar
    : 0;
  const cierreAtipico = Boolean(
    pos && pos.precio_actual && pos.precio_actual > 0 && Math.abs(precioSalida - pos.precio_actual) / pos.precio_actual > 0.25,
  );
  const desvAtipPct =
    pos && pos.precio_actual && pos.precio_actual > 0
      ? (Math.abs(precioSalida - pos.precio_actual) / pos.precio_actual) * 100
      : 0;

  const sig = pos?.plan?.siguiente ?? null;
  const parteAviso: AvisoParteEntrada | null =
    pos && pos.plan && sig
      ? {
          id: pos.id,
          ticker: pos.ticker,
          direccion: pos.direccion,
          ficticia: pos.ficticia,
          parte: sig.parte,
          partes: pos.plan.partes,
          acciones: sig.acciones,
          precio: sig.precio,
          texto: `${(sig.texto ?? '').replace(/\.$/, '')}.`,
        }
      : null;

  const erroresCond = validarCondicionesCierre(condEdit);
  const permitirFrac = Boolean(paramsRiesgo?.permitir_fraccionadas);

  const aplicarFraccion = (frac: number) => {
    if (!pos) return;
    if (frac >= 0.999) {
      setQtyCerrar(qtyTotal);
    } else if (!permitirFrac && qtyTotal >= 2) {
      setQtyCerrar(Math.max(1, Math.min(Math.floor(qtyTotal), Math.round(qtyTotal * frac))));
    } else {
      setQtyCerrar(Math.min(qtyTotal, Number(Math.max(0.01, qtyTotal * frac).toFixed(2))));
    }
  };

  return (
    <Stack gap="xs">
      <Title order={5}>⚙️ Gestionar Posición Abierta</Title>
      <Select
        label="Selecciona una posición abierta:"
        data={opciones}
        value={selId}
        onChange={(v) => setSelId(v ?? '')}
        allowDeselect={false}
      />

      {!pos ? (
        <Text size="xs" c="dimmed">
          Selecciona una posición abierta arriba si deseas cerrarla, editar niveles o aplicar Trailing Stop.
        </Text>
      ) : (
        <Stack gap="sm">
          {pos.ficticia ? (
            <Alert color="violet" variant="light" py={6}>
              🧪 <b>Operación Ficticia (Backtesting)</b> — Al cerrar o editar esta posición se conservará su marca de ficticia.
            </Alert>
          ) : null}

          <Text size="xs" c="dimmed">
            📡 <b>Motor ({pos.condicion_marco || pos.marco})</b>: <b>{pos.veredicto_motor}</b> · Confluencia:{' '}
            <b>{pos.confluencia_motor !== null ? `${pos.confluencia_motor >= 0 ? '+' : ''}${pos.confluencia_motor.toFixed(2)}` : '-'}</b> · Impulso:{' '}
            <b>{pos.impulso_pct_motor !== null ? `${Math.round(pos.impulso_pct_motor)}% (${pos.impulso_motor})` : pos.impulso_motor}</b>
            {pos.condicion_cumplida
              ? ' · ⚡ Condición cumplida'
              : pos.condicion_activa
                ? ` · ✅ Regla activa: ${pos.condicion_resumen}`
                : ' · Sin cierre condicional'}
          </Text>

          {/* 🪜🏁 Plan de entrada y salida: el mismo estado que en las tarjetas del modo básico */}
          {pos.plan?.total ? (
            <Text size="sm" fw={600} c="teal">
              {pos.plan.en_curso_texto}
            </Text>
          ) : null}
          {parteAviso ? (
            <TarjetaParteEntrada
              aviso={parteAviso}
              ocupado={ocupadoParte}
              limiteDiario={limiteDiario}
              onEntre={onEntreParte}
              onDescartar={onDescartarParte}
            />
          ) : null}
          {pos.plan ? <SalidaPosicion pos={pos.plan} /> : null}

          <SimpleGrid cols={{ base: 1, lg: 2 }} spacing="md">
            {/* Columna izquierda: Cerrar posición */}
            <Paper withBorder p="sm" radius="md">
              <Stack gap="xs">
                <Text fw={700} size="sm">
                  🔒 Cerrar posición (total o parcial)
                </Text>
                <SimpleGrid cols={{ base: 1, sm: 3 }} spacing="xs">
                  <NumberInput
                    label="Precio salida ($)"
                    min={0.01}
                    step={0.05}
                    decimalScale={2}
                    value={precioSalida}
                    onChange={(v) => {
                      if (typeof v === 'number' && Number.isFinite(v)) {
                        setPrecioSalida(v);
                        precioTocadoRef.current = true;
                        setConfirmAtipico(false);
                      }
                    }}
                    size="xs"
                  />
                  <NumberInput
                    label="Cant. a cerrar"
                    min={0.0001}
                    max={qtyTotal}
                    step={qtyTotal >= 2 ? 1 : 0.1}
                    decimalScale={2}
                    value={qtyCerrar}
                    onChange={(v) => {
                      if (typeof v === 'number' && Number.isFinite(v)) setQtyCerrar(Math.min(qtyTotal, v));
                    }}
                    size="xs"
                  />
                  <Select
                    label="Motivo de cierre"
                    data={motivosValidos}
                    value={motivoCerrar}
                    onChange={(v) => v && setMotivoCerrar(v)}
                    allowDeselect={false}
                    size="xs"
                  />
                </SimpleGrid>

                {qtyTotal > 0.01 ? (
                  <Group grow gap="xs">
                    <Button size="xs" variant="default" onClick={() => aplicarFraccion(0.25)}>
                      ✂️ 25%
                    </Button>
                    <Button size="xs" variant="default" title="Un tercio de la posición" onClick={() => aplicarFraccion(1 / 3)}>
                      ✂️ 33%
                    </Button>
                    <Button size="xs" variant="default" onClick={() => aplicarFraccion(0.5)}>
                      ✂️ 50%
                    </Button>
                    <Button size="xs" variant="default" onClick={() => aplicarFraccion(1)}>
                      100%
                    </Button>
                  </Group>
                ) : null}

                {esParcial ? (
                  <Text size="xs" c="dimmed">
                    ✂️ <b>Cierre parcial ({Math.round((qtyCerrar / qtyTotal) * 100)}%)</b>: cierras <b>{fmtQty(qtyCerrar)}</b> acc · quedan{' '}
                    <b>{fmtQty(Math.max(0, qtyTotal - qtyCerrar))}</b> acc abiertas · PnL parcial est.: <b>{fmtSignedUsd(pnlParcialEst)}</b>
                  </Text>
                ) : null}

                <TextInput
                  label="Nota de cierre (opcional)"
                  value={notaCerrar}
                  onChange={(e) => setNotaCerrar(e.currentTarget.value)}
                  size="xs"
                />

                {cierreAtipico ? (
                  <Stack gap={6}>
                    <Alert color="orange" variant="light" py={6}>
                      ⚠️ El precio de salida ({fmtPrecio(precioSalida)}) difiere un <b>{Math.round(desvAtipPct)}%</b> del precio actual de mercado (
                      {fmtPrecio(pos.precio_actual)}).
                    </Alert>
                    <Checkbox
                      size="xs"
                      label={`Confirmar cierre a precio atípico (${fmtPrecio(precioSalida)})`}
                      checked={confirmAtipico}
                      onChange={(e) => setConfirmAtipico(e.currentTarget.checked)}
                    />
                  </Stack>
                ) : null}

                <Button
                  size="xs"
                  loading={ocupado}
                  disabled={(cierreAtipico && !confirmAtipico) || precioSalida <= 0 || qtyCerrar <= 0}
                  onClick={() =>
                    void ejecutar(() =>
                      cerrarPosicionApi(pos.id, {
                        precio_salida: precioSalida,
                        motivo_cierre: motivoCerrar,
                        salida_ts:
                          motivoCerrar === 'TP' && pos.tp_tocado_ts
                            ? pos.tp_tocado_ts
                            : motivoCerrar === 'SL' && pos.sl_tocado_ts
                              ? pos.sl_tocado_ts
                              : modoReplay && pos.ficticia && replayTsIso
                                ? replayTsIso
                                : null,
                        nota: notaCerrar,
                        cantidad_cerrar: qtyCerrar,
                      }),
                    )
                  }
                >
                  {esParcial ? `✂️ Cerrar parcial ${pos.ticker} (${fmtQty(qtyCerrar)}/${fmtQty(qtyTotal)})` : `🔒 Cerrar ${pos.ticker}`}
                </Button>
              </Stack>
            </Paper>

            {/* Columna derecha: Editar niveles, condiciones, BE, Trailing y Eliminar */}
            <Paper withBorder p="sm" radius="md">
              <Stack gap="xs">
                <Text fw={700} size="sm">
                  ✏️ Ajustar entrada, niveles / Breakeven
                </Text>
                <SimpleGrid cols={{ base: 2, sm: 4 }} spacing="xs">
                  <NumberInput
                    label="Entrada ($)"
                    min={0.01}
                    step={0.05}
                    decimalScale={2}
                    value={pxEdit}
                    onChange={(v) => {
                      if (typeof v === 'number' && Number.isFinite(v)) setPxEdit(v);
                    }}
                    size="xs"
                  />
                  <NumberInput
                    label="SL ($ · 0=sin)"
                    min={0}
                    step={0.05}
                    decimalScale={2}
                    value={slEdit}
                    onChange={(v) => {
                      if (typeof v === 'number' && Number.isFinite(v)) setSlEdit(v);
                    }}
                    size="xs"
                  />
                  <NumberInput
                    label="TP ($ · 0=sin)"
                    min={0}
                    step={0.05}
                    decimalScale={2}
                    value={tpEdit}
                    onChange={(v) => {
                      if (typeof v === 'number' && Number.isFinite(v)) setTpEdit(v);
                    }}
                    size="xs"
                  />
                  <NumberInput
                    label="Cantidad"
                    min={0.0001}
                    step={1}
                    decimalScale={2}
                    value={qtyEdit}
                    onChange={(v) => {
                      if (typeof v === 'number' && Number.isFinite(v)) setQtyEdit(v);
                    }}
                    size="xs"
                  />
                </SimpleGrid>

                <TextInput
                  label="Nota"
                  value={notaEdit}
                  onChange={(e) => setNotaEdit(e.currentTarget.value)}
                  size="xs"
                />

                <EditorCondicionesCierre
                  valor={condEdit}
                  onChange={(nuevo) => {
                    setCondEdit(nuevo);
                    publicarCondicionesVivas(nuevo);
                  }}
                  direccion={pos.direccion}
                  desaceleracionActiva={paramsRiesgo?.desaceleracion_activa ?? true}
                />
                {tplPendienteAviso ? (
                  <Text size="xs" c="yellow">
                    ⚡ Plantilla cargada en este editor — pulsa <b>💾 Actualizar</b> para guardarla en <b>{pos.ticker}</b>.
                  </Text>
                ) : null}
                <PlantillaCierre
                  modo="edicion"
                  condiciones={condEdit}
                  plantilla={plantillaCondiciones}
                  hayErrores={erroresCond.length > 0}
                  onCargar={(nuevo) => {
                    setCondEdit(nuevo);
                    setTplPendienteAviso(true);
                    publicarCondicionesVivas(nuevo);
                  }}
                  onGuardada={(m) => onExito(m)}
                />

                <Checkbox
                  size="xs"
                  label="Forzar actualización superando límites de Gestión de Riesgo / Capital"
                  checked={forzarRiesgo}
                  onChange={(e) => setForzarRiesgo(e.currentTarget.checked)}
                />

                <Group grow gap="xs">
                  <Tooltip label={pos.help_be} multiline w={280}>
                    <Button
                      size="xs"
                      variant="light"
                      disabled={!pos.puede_be || ocupado}
                      onClick={() => void ejecutar(() => moverSlBreakevenApi(pos.id, pos.ultima_vela_ts || null))}
                    >
                      🛡️ SL a BE
                    </Button>
                  </Tooltip>
                  <Button
                    size="xs"
                    loading={ocupado}
                    disabled={erroresCond.length > 0 || pxEdit <= 0 || qtyEdit <= 0}
                    onClick={() =>
                      void ejecutar(() =>
                        editarPosicionAbierta(pos.id, {
                          precio_entrada: Math.abs(pxEdit - pos.precio_entrada) > 1e-4 ? pxEdit : undefined,
                          sl: slEdit > 0 ? slEdit : null,
                          tp: tpEdit > 0 ? tpEdit : null,
                          cantidad: qtyEdit,
                          nota: notaEdit,
                          en_breakeven: slEdit > 0 && Math.abs(slEdit - pxEdit) < 1e-4,
                          condiciones_cierre: { ...condEdit, marco_eval: '' },
                          ignorar_limites_riesgo: forzarRiesgo,
                          ts_referencia: pos.ultima_vela_ts || null,
                        }),
                      )
                    }
                  >
                    💾 Actualizar
                  </Button>
                  <Button
                    size="xs"
                    variant="light"
                    color="red"
                    disabled={ocupado}
                    onClick={() => setConfirmarEliminar((prev) => !prev)}
                  >
                    🗑️ Eliminar
                  </Button>
                </Group>

                {confirmarEliminar ? (
                  <Alert color="red" variant="light" py={6}>
                    <Group justify="space-between" align="center" gap="xs">
                      <Text size="xs">¿Borrar {pos.ticker} sin registrarla en el diario?</Text>
                      <Group gap="xs">
                        <Button size="xs" variant="default" onClick={() => setConfirmarEliminar(false)}>
                          Cancelar
                        </Button>
                        <Button
                          size="xs"
                          color="red"
                          loading={ocupado}
                          onClick={() =>
                            void ejecutar(async () => {
                              const r = await eliminarPosicionesAbiertasApi([pos.id], true);
                              setSelId('');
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

                {/* Trailing Stop sugerido */}
                {pos.niveles_trailing.length > 0 ? (
                  <Stack gap={6} mt={4}>
                    <Text size="xs" c="dimmed">
                      📈 <b>Trailing Stop sugerido ({pos.marco_trailing})</b> — mueve el SL a favor en un clic:
                    </Text>
                    <Group gap="xs" wrap="wrap">
                      {pos.niveles_trailing.map((n) => {
                        const icono = n.bloquea_ganancia ? '🔒' : '📈';
                        const partes = [`Mover SL a ${fmtPrecio(n.sl)} (${n.etiqueta})`];
                        if (n.r_protegido !== null) partes.push(`${n.r_protegido >= 0 ? '+' : ''}${n.r_protegido.toFixed(2)}R`);
                        if (n.pnl_protegido_usd !== null) {
                          partes.push(
                            n.pnl_protegido_usd >= 0
                              ? `protege ${fmtSignedUsd(n.pnl_protegido_usd)}`
                              : `riesgo max ${fmtSignedUsd(n.pnl_protegido_usd)}`,
                          );
                        }
                        return (
                          <Tooltip key={n.id} label={partes.join(' · ')} multiline w={260}>
                            <Button
                              size="xs"
                              variant="light"
                              color={n.bloquea_ganancia ? 'teal' : 'blue'}
                              disabled={ocupado}
                              onClick={() =>
                                void ejecutar(() =>
                                  aplicarTrailingSlApi(pos.id, {
                                    nuevo_sl: n.sl,
                                    precio_actual_ref: pos.precio_actual,
                                    ts_referencia: pos.ultima_vela_ts || null,
                                  }),
                                )
                              }
                            >
                              {icono} {n.etiqueta} · {fmtPrecio(n.sl)}
                            </Button>
                          </Tooltip>
                        );
                      })}
                    </Group>
                  </Stack>
                ) : (
                  <Text size="xs" c="dimmed">
                    📈 <b>Trailing Stop ({pos.marco_trailing})</b>:{' '}
                    {pos.en_ganancia
                      ? 'ningún nivel dinámico (+1R, SuperTrend, EMAs, vela) mejora tu SL actual.'
                      : 'disponible cuando la posición vaya a favor.'}
                  </Text>
                )}
              </Stack>
            </Paper>
          </SimpleGrid>
        </Stack>
      )}
    </Stack>
  );
}
