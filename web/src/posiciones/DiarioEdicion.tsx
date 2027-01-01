import { useEffect, useState } from 'react';
import { CampoComision } from './CampoComision';
import { comisionEnviada } from './comision';
import { ahoraNy } from '../util/pares';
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
  Tooltip,
} from '@mantine/core';
import { editarPosicionCerradaApi, eliminarPosicionesCerradasApi } from '../api/cliente';
import type { DetallePosCerrada } from '../api/tipos';
import { MOTIVOS_CIERRE_DEFECTO } from './formato';
import { MILES_CON_COMA } from '../tema';
import { campoPrecio } from '../util/pares';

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

/** ⚖️ Con cuánto apalancamiento se abrió. */
function CampoApal({ valor, onChange, bloqueado, vacio }: { valor: number | string; onChange: (v: number | string) => void; bloqueado: boolean; vacio?: string }) {
  return (
    <Tooltip
      label={
        bloqueado
          ? 'Las posiciones de un portafolio guardado van sin apalancamiento.'
          : 'Con 20:1 escribe 20; sin apalancar, 1. Solo cambia lo que retuvo de tu capital («Monto $»), en todas las ventas de esa posición. Tu ganancia, el % y el R quedan igual.'
      }
      multiline
      w={300}
      withArrow
    >
      <NumberInput label="⚖️ Apalancamiento" prefix="×" min={1} max={1000} allowNegative={false} placeholder={vacio} value={valor} onChange={onChange} disabled={bloqueado} size="xs" />
    </Tooltip>
  );
}

export function DiarioEdicion({
  detalles,
  enTabla = detalles,
  capitalCuenta,
  motivosValidos = MOTIVOS_CIERRE_DEFECTO,
  elegida,
  onCambiarElegida,
  marcadas,
  onCambiarMarcadas,
  onExito,
}: {
  detalles: DetallePosCerrada[];
  /** Las que cumplen también los filtros de la tabla: son las que coge «Seleccionar todas». */
  enTabla?: DetallePosCerrada[];
  /** El de 💼 Gestión de Riesgo. */
  capitalCuenta?: number;
  motivosValidos?: string[];
  /** Desde la tabla: la operación cuya fila se pulsó (se edita sola, sin selector) y las marcadas con su casilla (se
   * borran o se editan a la vez). Con ellas no hay desplegable: sale lo que toca, debajo de la tabla. */
  elegida?: string | null;
  onCambiarElegida?: (id: string | null) => void;
  marcadas?: string[];
  onCambiarMarcadas?: (ids: string[]) => void;
  /** Recarga el Diario. Con mensaje, si esta ventana va a desaparecer y no puede enseñarlo ella. */
  onExito: (mensaje: string) => void;
}) {
  const desdeTabla = onCambiarElegida !== undefined;
  const [selPropio, setSelPropio] = useState<string>(detalles[0]?.id ?? '');
  const selId = desdeTabla ? (elegida ?? '') : selPropio;
  const setSelId = desdeTabla ? (id: string) => onCambiarElegida(id || null) : setSelPropio;
  // ✏️ A todas las marcadas a la vez: motivo y nota (precios y capital son de cada una).
  const [motivoLote, setMotivoLote] = useState<string | null>(null);
  const [cambiarNotaLote, setCambiarNotaLote] = useState(false);
  const [notaLote, setNotaLote] = useState('');
  const [apalLote, setApalLote] = useState<number | string>('');
  const [motivo, setMotivo] = useState<string>('Manual');
  const [nota, setNota] = useState<string>('');
  // Lo que se ve en cada campo: si se borra queda vacío y no deja guardar, en vez de contar como 0.
  const [precioCampo, setPrecioSalida] = useState<number | string>('');
  const precioSalida = Number(precioCampo) || 0;
  const [entradaCampo, setPrecioEntrada] = useState<number | string>('');
  const precioEntrada = Number(entradaCampo) || 0;
  const [capitalCampo, setCapital] = useState<number | string>('');
  const [comAbrir, setComAbrir] = useState<number | string>(0);
  const [fechaSal, setFechaSal] = useState('');
  const [horaSal, setHoraSal] = useState('');
  const [comCerrar, setComCerrar] = useState<number | string>(0);
  const [apalCampo, setApal] = useState<number | string>(1);
  const apal = Math.max(1, Number(apalCampo) || 1);
  const capital = Number(capitalCampo) || 0;
  const [confirmarUna, setConfirmarUna] = useState<boolean>(false);

  const [restarUna, setRestarUna] = useState<boolean>(false);
  const [restarLote, setRestarLote] = useState<boolean>(false);

  const [bulkSel, setBulkSel] = useState<string[]>([]);
  const [bulkAll, setBulkAll] = useState<boolean>(false);
  // Las que se confirmaron: si cambian (otro filtro, un cierre nuevo), hay que volver a confirmar.
  const [confirmadas, setConfirmadas] = useState<string | null>(null);
  const [ocupado, setOcupado] = useState<boolean>(false);
  const [aviso, setAviso] = useState<{ donde: 'una' | 'lote'; ok: boolean; texto: string } | null>(null);
  // La que se acaba de guardar: si con el cambio deja de cumplir los filtros, sigue aquí y no se pasa a otra sin avisar.
  const [guardada, setGuardada] = useState<DetallePosCerrada | null>(null);

  const deLaLista = detalles.find((d) => d.id === selId);
  const fuera = !deLaLista && guardada?.id === selId ? guardada : null;
  const sel = deLaLista ?? fuera ?? (desdeTabla ? null : detalles[0]) ?? null;

  useEffect(() => {
    if (desdeTabla) {
      // La que se borró (o ya no está) deja de estar elegida.
      if (selId && !detalles.some((d) => d.id === selId) && guardada?.id !== selId) onCambiarElegida?.(null);
      return;
    }
    if (detalles.length && !detalles.some((d) => d.id === selId) && guardada?.id !== selId) {
      setSelPropio(detalles[0].id);
    }
    const idsValidos = new Set(detalles.map((d) => d.id));
    setBulkSel((prev) => prev.filter((id) => idsValidos.has(id)));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [detalles, selId, guardada, desdeTabla]);

  const sigSel = sel ? `${sel.id}|${sel.motivo_cierre ?? ''}|${sel.nota ?? ''}|${sel.precio_entrada ?? ''}|${sel.precio_salida ?? ''}|${sel.capital_cierre ?? ''}|${sel.comision ?? 0}|${sel.comision_cierre ?? 0}|${sel.salida_ts ?? ''}|${sel.apalancamiento ?? 1}` : '';
  useEffect(() => {
    if (!sel) return;
    setMotivo(sel.motivo_cierre || 'Manual');
    setNota(sel.nota || '');
    setPrecioEntrada(sel.precio_entrada ?? '');
    setPrecioSalida(sel.precio_salida ?? '');
    setCapital(sel.capital_cierre ?? '');
    setComAbrir(sel.comision ?? 0);
    setFechaSal((sel.salida_ts ?? '').slice(0, 10));
    setHoraSal((sel.salida_ts ?? '').slice(11, 16));
    setComCerrar(sel.comision_cierre ?? 0);
    setApal(sel.apalancamiento ?? 1);
    setConfirmarUna(false);
    setRestarUna(false);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [sigSel]);

  if (!detalles.length || (!sel && !desdeTabla)) return null;

  const opcionesCerradas = detalles.map((d) => ({ value: d.id, label: d.etiqueta_selector, }));
  const opcionesEditar = fuera ? [{ value: fuera.id, label: fuera.etiqueta_selector }, ...opcionesCerradas] : opcionesCerradas;
  const opcionesMotivos = !sel || motivosValidos.includes(sel.motivo_cierre)
    ? motivosValidos
    : [...motivosValidos, sel.motivo_cierre];
  const idsBorrar = desdeTabla ? (marcadas ?? []).filter((id) => detalles.some((d) => d.id === id)) : bulkAll ? enTabla.map((d) => d.id) : bulkSel;
  const claveBorrar = idsBorrar.join('|');
  const bulkConfirm = idsBorrar.length > 0 && confirmadas === claveBorrar;
  // Lo que nunca tuvo guardado puede seguir vacío.
  const faltaPrecio = Boolean(sel) && precioSalida <= 0 && !(precioCampo === '' && sel?.precio_salida == null);
  const faltaEntrada = Boolean(sel) && precioEntrada <= 0 && !(entradaCampo === '' && sel?.precio_entrada == null);
  // 📅 La salida: nunca en el futuro ni antes de la entrada (hora de Nueva York); la bolsa cerrada la dice la app al guardar.
  const salidaCambiada = Boolean(sel) && (fechaSal !== (sel?.salida_ts ?? '').slice(0, 10) || horaSal !== (sel?.salida_ts ?? '').slice(11, 16));
  const [hoyNy, horaNy] = ahoraNy();
  const entradaSel = (sel?.entrada_ts ?? '').slice(0, 16);
  const salidaMal = !salidaCambiada
    ? null
    : !fechaSal || !horaSal
      ? 'Pon la fecha y la hora.'
      : fechaSal > hoyNy || (fechaSal === hoyNy && horaSal > horaNy)
        ? 'No puede estar en el futuro.'
        : entradaSel && `${fechaSal}T${horaSal}` < entradaSel
          ? `No puede ser antes de la entrada (${entradaSel.slice(8, 10)}/${entradaSel.slice(5, 7)} ${entradaSel.slice(11, 16)}).`
          : null;
  const faltaCapital = Boolean(sel) && !sel?.ficticia && capital < 1 && !(capitalCampo === '' && sel?.capital_cierre == null);

  const ejecutar = async (donde: 'una' | 'lote', fn: () => Promise<{ mensaje: string }>, borradas: string[] = []) => {
    setOcupado(true);
    setAviso(null);
    try {
      const r = await fn();
      const quedan = detalles.some((d) => !borradas.includes(d.id));
      if (quedan) setAviso({ donde, ok: true, texto: r.mensaje });
      // Si era la única, el Diario puede quedarse sin nada que enseñar, tampoco esta ventana.
      onExito(quedan && detalles.length > 1 ? '' : r.mensaje);
    } catch (e) {
      setAviso({ donde, ok: false, texto: e instanceof Error ? e.message : 'No se pudo completar la acción.', });
    } finally {
      setOcupado(false);
    }
  };
  const verAviso = (donde: 'una' | 'lote') =>
    aviso?.donde === donde ? (
      <Alert color={aviso.ok ? 'green' : 'red'} variant="light" py={6} withCloseButton onClose={() => setAviso(null)}>
        <Text size="xs">{aviso.texto}</Text>
      </Alert>
    ) : null;

  const ayudaCapital =
    sel?.capital_cierre == null
                        ? 'El de tu cuenta justo antes de este cierre. Con él se calcula también el de los demás que no lo tienen.'
                        : 'El de tu cuenta justo antes de este cierre. Si lo corriges, también se corrigen los siguientes.';
  const campos = sel
    ? {
        motivo: (
          <Select
            label="Motivo de cierre"
            data={opcionesMotivos}
            value={motivo}
            onChange={(v) => v && setMotivo(v)}
            allowDeselect={false}
            size="xs"
          />
        ),
        entrada: (
          <NumberInput
            label="Precio de entrada ($)"
            value={entradaCampo}
            min={0}
            step={0.01}
            decimalScale={4}
            {...campoPrecio(sel.ticker, sel.precio_entrada ?? 0)}
            allowNegative={false}
            onChange={setPrecioEntrada}
            error={faltaEntrada ? 'Escribe el precio al que entraste.' : undefined}
            size="xs"
          />
        ),
        salida: (
          <NumberInput
            label="Precio de salida ($)"
            value={precioCampo}
            min={0}
            step={0.01}
            decimalScale={4}
            {...campoPrecio(sel.ticker, sel.precio_entrada ?? 0)}
            allowNegative={false}
            onChange={setPrecioSalida}
            error={faltaPrecio ? 'Escribe el precio al que saliste.' : undefined}
            size="xs"
          />
        ),
        capital: sel.ficticia ? null : (
          <NumberInput
            label={
              desdeTabla ? (
                // En fila no cabe la explicación debajo: va en su globo.
                <Tooltip label={ayudaCapital} multiline w={300} withArrow>
                  <span>Capital al cerrar ($) ⓘ</span>
                </Tooltip>
              ) : (
                'Capital al cerrar ($)'
              )
                    }
            description={desdeTabla ? undefined : ayudaCapital}
                    value={capitalCampo}
                    min={0}
                    decimalScale={2}
                    allowNegative={false}
                    {...MILES_CON_COMA}
                    onChange={setCapital}
                    error={faltaCapital ? 'Escribe el capital que tenías, de $1 o más.' : undefined}
                    size="xs"
                  />
        ),
        salidaTs: (
          <>
            <TextInput
              type="date"
              label="Fecha de salida (NY)"
              title="Cuándo cerraste. Si la cambias, la operación pasa a su sitio en el Diario y se recalcula el capital que guardó cada cierre desde ahí (el de ahora no cambia)."
              value={fechaSal}
              max={hoyNy}
              onChange={(e) => setFechaSal(e.currentTarget.value)}
              error={salidaMal}
              size="xs"
            />
            <TextInput
              type="time"
              label="Hora de salida (NY)"
              title="Hora de Nueva York a la que cerraste."
              value={horaSal}
              onChange={(e) => setHoraSal(e.currentTarget.value)}
              error={salidaCambiada && !horaSal}
              size="xs"
            />
          </>
        ),
        comisiones: (
          <>
            <CampoComision
              valor={comAbrir}
              onChange={setComAbrir}
              etiqueta="Comisión de apertura ($)"
              ayuda="La parte de la comisión de compra que se restó de esta operación (al vender por partes, la que le tocó). Si la cambias, se recalculan su ganancia y tu capital."
            />
            <CampoComision
              valor={comCerrar}
              onChange={setComCerrar}
              etiqueta="Comisión de cierre ($)"
              ayuda="Lo que te cobró el bróker por esta venta. Si la cambias, se recalculan su ganancia y tu capital."
            />
          </>
        ),
        apalancamiento: (
          <CampoApal
            valor={apalCampo}
            onChange={setApal}
            bloqueado={Boolean(sel.portafolio_id)}
          />
        ),
        nota:
                <TextInput
                  label="Nota"
                  value={nota}
                  onChange={(e) => setNota(e.currentTarget.value)}
                  size="xs" />,
        botones: (
          <>
                  <Button
                    size="xs"
                    loading={ocupado}
                    disabled={faltaEntrada || faltaPrecio || faltaCapital || Boolean(salidaMal)}
                    onClick={() =>
                      void ejecutar('una', async () => {
                        const r = await editarPosicionCerradaApi(sel.id, {
                          motivo_cierre: motivo,
                          nota,
                          // Solo si lo cambiaste: con otro precio se recalcula la ganancia.
                          ...(precioEntrada > 0 && precioEntrada !== sel.precio_entrada ? { precio_entrada: precioEntrada } : {}),
                          ...(precioSalida > 0 && precioSalida !== sel.precio_salida ? { precio_salida: precioSalida } : {}),
                          ...(!sel.ficticia && capital > 0 && capital !== sel.capital_cierre ? { capital_cierre: capital } : {}),
                          ...(salidaCambiada ? { salida_ts: `${fechaSal}T${horaSal}` } : {}),
                          // 💸 Solo si las cambiaste: recalculan la ganancia y el capital.
                          ...((Number(comAbrir) || 0) !== (sel.comision ?? 0) ? { comision: comisionEnviada(comAbrir) ?? 0 } : {}),
                          ...((Number(comCerrar) || 0) !== (sel.comision_cierre ?? 0) ? { comision_cierre: comisionEnviada(comCerrar) ?? 0 } : {}),
                          ...(apal !== (sel.apalancamiento ?? 1) ? { apalancamiento: apal } : {}),
                        });
                        setSelId(sel.id);
                        setGuardada(r.detalle ?? null);
                        return r;
                      })
                    }
                  >
                    💾 Guardar cambios
                  </Button>
                  <Button
                    size="xs"
                    variant="light"
                    color="red"
                    disabled={ocupado}
                    onClick={() => setConfirmarUna((prev) => !prev)}>
                    🗑️ Borrar cerrada
                  </Button>
          </>
        ),
      }
    : null;
  const panelUna = sel ? (
    <Paper withBorder p="sm" radius="md">
      <Stack gap="xs">
        {desdeTabla ? (
          <Group gap="xs" wrap="wrap">
            <Text fw={700} size="sm">
              ✏️ Editar operación cerrada
            </Text>
            <Text size="sm" fw={600} c="dimmed">
              {sel.etiqueta_selector}
              {fuera ? ' · con el cambio ya no cumple los filtros del Diario, por eso no sale en la tabla' : ''}
            </Text>
                </Group>
        ) : (
          <>
            <Text fw={700} size="sm">
              ✏️ Editar operación cerrada
            </Text>
            <Select
              label="Operación cerrada:"
              data={opcionesEditar}
              value={sel.id}
              onChange={(v) => {
                if (!v) return;
                setSelId(v);
                setAviso(null);
              }}
              allowDeselect={false}
              size="xs"
              description={fuera ? 'Con el cambio ya no cumple los filtros del Diario, por eso no sale en la tabla.' : undefined}
            />
          </>
        )}
        {desdeTabla && campos ? (
          // Compacto: los datos en una fila y la nota con los botones en otra.
          <>
            <SimpleGrid cols={{ base: 2, md: 4 }} spacing="xs">
              {campos.motivo}
              {campos.entrada}
              {campos.salida}
              {campos.capital}
              {campos.salidaTs}
              {campos.comisiones}
              {campos.apalancamiento}
            </SimpleGrid>
            <Group gap="xs" align="flex-end" wrap="wrap">
              <div style={{ flex: '1 1 260px' }}>{campos.nota}</div>
              {campos.botones}
            </Group>
          </>
        ) : campos ? (
          <>
            {campos.motivo}
            <Group grow gap="xs" align="flex-start">
              {campos.entrada}
              {campos.salida}
            </Group>
            {campos.capital}
            <Group grow gap="xs" align="flex-start">
              {campos.salidaTs}
            </Group>
            <Group grow gap="xs" align="flex-start">
              {campos.comisiones}
            </Group>
            {campos.apalancamiento}
            {campos.nota}
            <Group grow gap="xs">
              {campos.botones}
            </Group>
          </>
        ) : null}
                {verAviso('una')}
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
                            void ejecutar(
                              'una',
                              async () => {
                                const r = await eliminarPosicionesCerradasApi([sel.id], true, restarUna);
                                setConfirmarUna(false);
                                setGuardada(null);
                                return r;
                              },
                              [sel.id],
                            )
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
  ) : null;
  const panelLote = (

            <Paper withBorder p="sm" radius="md">
              <Stack gap="xs">
                <Text fw={700} size="sm">
                  🧹 Limpiar operaciones de prueba / en lote
                </Text>
                <MultiSelect
                  label="Selecciona operaciones a eliminar:"
                  data={opcionesCerradas}
                  value={bulkSel}
                  onChange={setBulkSel}
                  disabled={bulkAll}
                  searchable
                  clearable
                  size="xs"
                />
                <Checkbox
                  size="xs"
                  label={`Seleccionar todas las ${enTabla.length} operación(es) de la tabla, con sus filtros`}
                  checked={bulkAll}
                  onChange={(e) => setBulkAll(e.currentTarget.checked)}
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
                    onChange={(e) => setConfirmadas(e.currentTarget.checked ? claveBorrar : null)}
                  />
                ) : null}
                <Button
                  size="xs"
                  color="red"
                  variant="light"
                  loading={ocupado}
                  disabled={!idsBorrar.length || !bulkConfirm}
                  onClick={() =>
                    void ejecutar(
                      'lote',
                      async () => {
                        const r = await eliminarPosicionesCerradasApi(idsBorrar, true, restarLote);
                        setBulkSel([]);
                        setBulkAll(false);
                        setConfirmadas(null);
                        setRestarLote(false);
                        return r;
                      },
                      idsBorrar,
                    )
                  }
                >
                  🧹 Eliminar seleccionadas ({idsBorrar.length})
                </Button>
                {verAviso('lote')}
              </Stack>
            </Paper>
  );
  const marcadaEnPortafolio = detalles.some((d) => d.portafolio_id && idsBorrar.includes(d.id));
  const panelMarcadas = (
    <Paper withBorder p="sm" radius="md">
      <Stack gap="xs">
        <Group justify="space-between" gap="xs">
          <Text fw={700} size="sm">
            ☑️ {idsBorrar.length} operación(es) marcada(s)
          </Text>
          <Group gap="xs">
            {enTabla.length > idsBorrar.length ? (
              <Button size="compact-xs" variant="subtle" onClick={() => onCambiarMarcadas?.(enTabla.map((d) => d.id))}>
                Marcar las {enTabla.length} de la tabla, con sus filtros
              </Button>
            ) : null}
            <Button size="compact-xs" variant="subtle" color="gray" onClick={() => onCambiarMarcadas?.([])}>
              Desmarcar
            </Button>
          </Group>
        </Group>
        <SimpleGrid cols={{ base: 1, md: 2 }} spacing="md">
          <Stack gap="xs">
            <Text size="xs" fw={600}>
              ✏️ Cambiar a todas
            </Text>
            <Select
              label="Motivo de cierre"
              placeholder="Sin cambiar"
              data={motivosValidos}
              value={motivoLote}
              onChange={setMotivoLote}
              clearable
              size="xs"
            />
            <CampoApal valor={apalLote} onChange={setApalLote} bloqueado={marcadaEnPortafolio} vacio="Sin cambiar" />
            <Checkbox
              size="xs"
              label="Cambiar también la nota"
              checked={cambiarNotaLote}
              onChange={(e) => setCambiarNotaLote(e.currentTarget.checked)}
            />
            {cambiarNotaLote ? (
              <TextInput label="Nota" placeholder="Vacía la borra" value={notaLote} onChange={(e) => setNotaLote(e.currentTarget.value)} size="xs" />
            ) : null}
            <Button
              size="xs"
              loading={ocupado}
              disabled={!idsBorrar.length || (!motivoLote && !cambiarNotaLote && !(Number(apalLote) >= 1 && !marcadaEnPortafolio))}
              onClick={() =>
                void ejecutar('lote', async () => {
                  // De una en una, con el mismo PATCH que al editar una sola.
                  for (const id of idsBorrar) {
                    await editarPosicionCerradaApi(id, {
                      ...(motivoLote ? { motivo_cierre: motivoLote } : {}),
                      ...(cambiarNotaLote ? { nota: notaLote } : {}),
                      ...(Number(apalLote) >= 1 && !marcadaEnPortafolio ? { apalancamiento: Number(apalLote) } : {}),
                    });
                  }
                  setMotivoLote(null);
                  setCambiarNotaLote(false);
                  setNotaLote('');
                  setApalLote('');
                  return {
                    mensaje: `✏️ Cambiaste ${idsBorrar.length} operación(es) cerrada(s).`,
                  };
                })
              }
            >
              💾 Aplicar a las {idsBorrar.length}
            </Button>
          </Stack>
          <Stack gap="xs">
            <Text size="xs" fw={600}>
              🗑️ Borrar
            </Text>
            <PreguntaCapital
              borrar={detalles.filter((d) => idsBorrar.includes(d.id))}
              capital={capitalCuenta}
              restar={restarLote}
              onChange={setRestarLote}
            />
            <Checkbox
              size="xs"
              label={`Confirmo eliminar permanentemente ${idsBorrar.length} operación(es) cerrada(s)`}
              checked={bulkConfirm}
              onChange={(e) => setConfirmadas(e.currentTarget.checked ? claveBorrar : null)}
            />
            <Button
              size="xs"
              color="red"
              variant="light"
              loading={ocupado}
              disabled={!idsBorrar.length || !bulkConfirm}
              onClick={() =>
                void ejecutar(
                  'lote',
                  async () => {
                    const r = await eliminarPosicionesCerradasApi(idsBorrar, true, restarLote);
                    onCambiarMarcadas?.([]);
                    setConfirmadas(null);
                    setRestarLote(false);
                    return r;
                  },
                  idsBorrar,
                )
              }
            >
              🗑️ Borrar las {idsBorrar.length}
            </Button>
          </Stack>
        </SimpleGrid>
        {verAviso('lote')}
      </Stack>
    </Paper>
  );

  if (desdeTabla) {
    // Sin desplegable: la pulsada y, si hay marcadas, lo que se puede hacer con todas. Los avisos de lo último que se hizo se
    // quedan aunque ya no haya ninguna elegida ni marcada.
    return (
      <Stack gap="sm">
        {panelUna}
        {idsBorrar.length ? panelMarcadas : verAviso('lote')}
        {!sel ? verAviso('una') : null}
      </Stack>
    );
  }

  return (
    <Accordion variant="contained">
      <Accordion.Item value="editar-diario">
        <Accordion.Control>🛠️ Editar o limpiar operaciones cerradas</Accordion.Control>
        <Accordion.Panel>
          <SimpleGrid cols={{ base: 1, md: 2 }} spacing="md">
            {panelUna}
            {panelLote}
          </SimpleGrid>
        </Accordion.Panel>
      </Accordion.Item>
    </Accordion>
  );
}
