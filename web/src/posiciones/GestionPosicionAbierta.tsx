import { useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from 'react';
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
  obtenerPlanRadar,
} from '../api/cliente';
import type { AvisoParteEntrada, CondicionesCierre, DetallePosAbierta, ParamsRiesgoPos, PlanRadarResponse, PortafolioElegible } from '../api/tipos';
import { SalidaPosicion } from '../basico/SalidaPosicion';
import { EditorCondicionesCierre } from './EditorCondicionesCierre';
import { PlantillaCierre } from './PlantillaCierre';
import { TarjetaParteEntrada } from './TarjetaParteEntrada';
import { publicarCondicionesVivas } from './condicionesVivas';
import { SelectorPortafolio } from './SelectorPortafolio';
import { noCabeEn } from './portafolioElegible';
import { nivelesMal, seguirAlPrecio, textoNiveles } from './niveles';
import { CampoApalancamiento } from './CampoApalancamiento';
import { CampoComision } from './CampoComision';
import { comisionEnviada } from './comision';
import {
  CONDICIONES_CIERRE_DEFECTO,
  MOTIVOS_CIERRE_DEFECTO,
  fmtPrecio,
  fmtCuantas,
  fmtQty,
  fmtSignedUsd,
  validarCondicionesCierre,
} from './formato';
import { CampoCantidad } from '../util/CampoCantidad';
import { ahoraNy, motivoFueraDeMercado, cabenPar, cambioUsd, campoPrecio, clasePar, monedas, redondearCantidad, redondearPrecio } from '../util/pares';
import { BotonIA } from '../ia/BotonIA';

/** Precio de salida sugerido: al centavo, o con 4 decimales si vale menos de $1. */
const precioDeSalida = (p: number, tk: string) => (clasePar(tk) ? redondearPrecio(p, tk) : Math.max(0.0001, Number(p.toFixed(p >= 1 ? 2 : 4))));
/** Un precio guardado, tal como sale en su campo. */
const guardadoEn = (p: number, tk: string) => Number(p.toFixed(clasePar(tk) ? 12 : 4));

const valoresGuardados = (p: DetallePosAbierta) => ({
  id: p.id,
  px: guardadoEn(p.precio_entrada, p.ticker),
  sl: p.sl && p.sl > 0 ? guardadoEn(p.sl, p.ticker) : 0,
  tp: p.tp && p.tp > 0 ? guardadoEn(p.tp, p.ticker) : 0,
  cantidad: redondearCantidad(p.cantidad, p.ticker),
  nota: p.nota ?? '',
  portafolio: p.portafolio_id ?? '',
  comision: Math.round((p.comision ?? 0) * 100) / 100,
  apal: p.apalancamiento ?? 1,
  cond: JSON.stringify({ ...(p.condiciones_cierre ?? CONDICIONES_CIERRE_DEFECTO), marco_eval: '' }),
  // La entrada viene en hora de Nueva York («2026-12-26T12:57:57-05:00»).
  fecha: (p.entrada_ts ?? '').slice(0, 10),
  hora: (p.entrada_ts ?? '').slice(11, 16),
});
type ValoresGuardados = ReturnType<typeof valoresGuardados>;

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
  portafolios = [],
  diasBolsa = null,
  elegida,
  onCambiarElegida,
  aviso = null,
  onElegir,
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
  portafolios?: PortafolioElegible[];
  /** 🏛️ Festivos y cierres tempranos: la entrada corregida tiene que ser de mercado abierto. */
  diasBolsa?: { festivos?: string[]; cierres?: Record<string, string> } | null;
  /** La posición elegida, si la lleva quien la usa (al pulsar su fila en la tabla). */
  elegida?: string;
  onCambiarElegida?: (id: string) => void;
  /** El resultado de lo último que se hizo aquí, junto al selector. */
  aviso?: ReactNode;
  /** Al elegir otra posición a mano. */
  onElegir?: () => void;
  onEntreParte: (aviso: AvisoParteEntrada, acciones: number, precio: number) => Promise<string | null>;
  onDescartarParte: (aviso: AvisoParteEntrada) => void;
  /** `deshacer`: se borró una posición y se puede devolver. */
  onExito: (mensaje: string, deshacer?: boolean) => void;
  onError: (mensaje: string) => void;
}) {
  const [selPropio, setSelPropio] = useState<string>('');
  const selId = elegida ?? selPropio;
  const setSelId = useCallback((id: string) => (onCambiarElegida ? onCambiarElegida(id) : setSelPropio(id)), [onCambiarElegida]);
  const pos = useMemo(() => detalles.find((d) => d.id === selId) ?? null, [detalles, selId]);

  // Estado de cierre
  // Lo que se ve en el campo: si se borra queda vacío y cuenta como 0, no como el último número escrito.
  const [precioSalidaCampo, setPrecioSalida] = useState<number | string>(0);
  const precioSalida = Number(precioSalidaCampo) || 0;
  // true si el usuario escribió el precio de salida: entonces deja de seguir al precio actual.
  const precioTocadoRef = useRef(false);
  const [qtyCerrarCampo, setQtyCerrar] = useState<number | string>(1);
  const qtyCerrar = Number(qtyCerrarCampo) || 0;
  const [motivoCerrar, setMotivoCerrar] = useState<string>('Manual');
  const [comisionCerrar, setComisionCerrar] = useState<number | string>(0);
  const [notaCerrar, setNotaCerrar] = useState<string>('');
  const [confirmAtipico, setConfirmAtipico] = useState<boolean>(false);

  // Estado de edición
  const [pxEditCampo, setPxEdit] = useState<number | string>(0);
  const pxEdit = Number(pxEditCampo) || 0;
  const [slEditCampo, setSlEdit] = useState<number | string>(0);
  const slEdit = Number(slEditCampo) || 0;
  const [tpEditCampo, setTpEdit] = useState<number | string>(0);
  const tpEdit = Number(tpEditCampo) || 0;
  // Sin Stop u objetivo guardados, al corregir la entrada se proponen los de la app: `plan` se pide una vez por posición.
  const planRef = useRef<{ id: string; plan: PlanRadarResponse['plan'] | null } | null>(null);
  const proponerRef = useRef<() => void>(() => undefined);
  const pxRef = useRef(0);
  const tocadosRef = useRef({ sl: false, tp: false });
  const [propuesta, setPropuesta] = useState<{ marco: string; sl: number; tp: number; pasados: string } | null>(null);
  const [corrigeSl, setCorrigeSl] = useState<boolean>(false);
  const [qtyEditCampo, setQtyEdit] = useState<number | string>(1);
  const qtyEdit = Number(qtyEditCampo) || 0;
  const [notaEdit, setNotaEdit] = useState<string>('');
  const [comisionEdit, setComisionEdit] = useState<number | string>(0);
  const [apalEdit, setApalEdit] = useState(1);
  const [fechaEdit, setFechaEdit] = useState<string>('');
  const [horaEdit, setHoraEdit] = useState<string>('');
  const [portafolioEdit, setPortafolioEdit] = useState<string>('');
  const [condEdit, setCondEdit] = useState<CondicionesCierre>(CONDICIONES_CIERRE_DEFECTO);
  const [forzarRiesgo, setForzarRiesgo] = useState<boolean>(false);
  const [confirmarEliminar, setConfirmarEliminar] = useState<boolean>(false);
  const [tplPendienteAviso, setTplPendienteAviso] = useState<boolean>(false);
  const [ocupado, setOcupado] = useState<boolean>(false);

  useEffect(() => {
    if (selId && !detalles.some((d) => d.id === selId)) {
      setSelId('');
    }
  }, [detalles, selId, setSelId]);

  // Lo guardado, tal como lo enseñan los campos. Al guardar solo se manda lo que cambiaste.
  const guardado = useMemo(() => (pos ? valoresGuardados(pos) : null), [pos]);
  const sigPos = JSON.stringify(guardado);
  const previoRef = useRef<ValoresGuardados | null>(null);
  // Al elegir otra posición se rellena todo; si cambia la misma (al sumar una parte, por ejemplo), solo los campos cuyo valor
  // guardado cambió: lo que estés escribiendo en los demás se queda.
  useEffect(() => {
    const antes = previoRef.current;
    previoRef.current = guardado;
    if (!pos || !guardado) return;
    const otra = antes?.id !== guardado.id;
    const cambio = (k: keyof ValoresGuardados) => otra || antes?.[k] !== guardado[k];
    if (otra || (antes && guardado.cantidad < antes.cantidad)) {
      setPrecioSalida(precioDeSalida(pos.precio_actual ?? pos.precio_entrada, pos.ticker));
      precioTocadoRef.current = false;
      setMotivoCerrar('Manual');
      setNotaCerrar(guardado.nota);
      setConfirmAtipico(false);
    } else if (cambio('nota')) setNotaCerrar(guardado.nota);
    if (cambio('cantidad')) {
      setQtyCerrar(guardado.cantidad);
      setQtyEdit(guardado.cantidad);
    }
    if (cambio('px') || cambio('sl') || cambio('tp')) {
      if (otra) planRef.current = null;
      tocadosRef.current = { sl: false, tp: false };
      setPropuesta(null);
    }
    if (cambio('px')) {
      setPxEdit(guardado.px);
      pxRef.current = guardado.px;
    }
    if (cambio('sl')) {
      setSlEdit(guardado.sl);
      setCorrigeSl(false);
    }
    if (cambio('tp')) setTpEdit(guardado.tp);
    if (cambio('nota')) setNotaEdit(guardado.nota);
    if (cambio('comision')) setComisionEdit(guardado.comision);
    if (cambio('apal')) setApalEdit(guardado.apal);
    if (cambio('fecha')) setFechaEdit(guardado.fecha);
    if (cambio('hora')) setHoraEdit(guardado.hora);
    if (cambio('portafolio')) setPortafolioEdit(guardado.portafolio);
    if (cambio('cond')) {
      setCondEdit(JSON.parse(guardado.cond) as CondicionesCierre);
      setTplPendienteAviso(false);
    }
    setForzarRiesgo(false);
    setConfirmarEliminar(false);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [sigPos]);

  // El precio de salida sugerido sigue al precio actual en cada refresco mientras no lo hayas escrito tú (si no, en vivo se
  // cerraría con el precio de cuando elegiste la posición). Si cierras por un TP o SL ya tocado, es ese nivel, el de su hora.
  const nivelTocado =
    motivoCerrar === 'TP' && pos?.tp_tocado_ts ? pos.tp : motivoCerrar === 'SL' && pos?.sl_tocado_ts ? pos.sl : null;
  const precioSugerido = nivelTocado || pos?.precio_actual;
  useEffect(() => {
    if (precioTocadoRef.current) return;
    if (typeof precioSugerido === 'number' && precioSugerido > 0) setPrecioSalida(precioDeSalida(precioSugerido, pos?.ticker ?? ''));
  }, [precioSugerido, pos?.ticker]);

  // En Replay (ficticia), al avanzar o retroceder velas el precio sugerido pasa a ser el de la vela nueva,
  // aunque hubieras escrito otro en la vela anterior (pero una recarga en la misma vela no lo pisa).
  useEffect(() => {
    if (!modoReplay) return;
    precioTocadoRef.current = false;
    if (pos?.ficticia && typeof pos.precio_actual === 'number' && pos.precio_actual > 0) {
      setPrecioSalida(clasePar(pos.ticker) ? redondearPrecio(pos.precio_actual, pos.ticker) : Math.max(0.01, Number(pos.precio_actual.toFixed(2))));
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [modoReplay, replayTsIso]);

  // Al aplicar un Chunckie con condiciones desde el sidebar, reflejarlo en el editor de la posición seleccionada.
  useEffect(() => {
    if (!syncCondToken || !pos || !plantillaCondiciones?.activa) return;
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

  const ejecutar = async (fn: () => Promise<{ mensaje: string; deshacer?: boolean }>) => {
    setOcupado(true);
    try {
      const r = await fn();
      onExito(r.mensaje, r.deshacer);
    } catch (e) {
      onError(e instanceof Error ? e.message : 'No se pudo completar la acción.');
    } finally {
      setOcupado(false);
    }
  };

  if (!detalles.length) return null;

  // Un Stop más cerca de la entrada puede ser que lo vas subiendo o que el anterior estaba mal escrito: eso solo lo sabes tú.
  const lado = pos?.direccion === 'SHORT' ? -1 : 1;
  // Como al guardar: el objetivo, al otro lado de la entrada y del Stop; el Stop, sin pasar el precio de ahora si lo cambias
  // (puede estar ya en ganancias: breakeven o trailing).
  const niveles = pos
    ? nivelesMal({
        venta: pos.direccion === 'SHORT',
        entrada: pxEdit,
        sl: slEdit,
        tp: tpEdit,
        apertura: false,
        actual: guardado && slEdit !== guardado.sl ? pos.precio_actual ?? null : null,
        ticker: pos.ticker,
      })
    : {};
  // Al corregir la entrada, el Stop y el objetivo que no hayas cambiado se mueven lo mismo (como al registrar): siguen a la
  // entrada mientras valgan lo que daría moverlos desde lo guardado.
  const sigue = (nivel: number, guardadoNivel: number | undefined, px: number) =>
    Boolean(guardado && guardadoNivel && guardadoNivel > 0) && Math.abs(nivel - seguirAlPrecio(guardadoNivel ?? 0, guardado?.px ?? 0, px)) < 1e-9;
  /** Los de la app para la entrada escrita, a la misma distancia; solo en los que no tenías ni has tocado. Uno que el precio ya
   * pasó no se propone: el Stop no se admitiría y el objetivo avisaría al momento. */
  const proponerNiveles = () => {
    const plan = planRef.current?.plan;
    if (!pos || !guardado || !plan || planRef.current?.id !== pos.id) return;
    const px = pxRef.current;
    const ahora = pos.precio_actual ?? 0;
    const pasados: string[] = [];
    const nivel = (cual: 'sl' | 'tp') => {
      if (!(px > 0 && plan[cual] > 0)) return 0;
      const v = seguirAlPrecio(plan[cual], plan.precio_entrada, px);
      const n = clasePar(pos.ticker) ? redondearPrecio(v, pos.ticker) : Number(v.toFixed(v >= 1 ? 2 : 4));
      if (ahora > 0 && (cual === 'sl' ? ahora - n : n - ahora) * lado <= 0) {
        pasados.push(`${cual === 'sl' ? 'el Stop' : 'el objetivo'} (${fmtPrecio(n, pos.ticker)})`);
        return 0;
      }
      return n;
    };
    const libre = { sl: !guardado.sl && !tocadosRef.current.sl, tp: !guardado.tp && !tocadosRef.current.tp };
    const sl = libre.sl ? nivel('sl') : 0;
    const tp = libre.tp ? nivel('tp') : 0;
    if (libre.sl) setSlEdit(sl);
    if (libre.tp) setTpEdit(tp);
    setPropuesta(sl || tp || pasados.length ? { marco: plan.marco, sl, tp, pasados: pasados.join(' y ') } : null);
  };
  // La respuesta llega después: que use lo que haya entonces en pantalla.
  proponerRef.current = proponerNiveles;
  const pedirNiveles = () => {
    if (!pos || !guardado || (guardado.sl && guardado.tp)) return;
    if (planRef.current?.id === pos.id) {
      proponerNiveles();
      return;
    }
    const pedido: NonNullable<typeof planRef.current> = { id: pos.id, plan: null };
    planRef.current = pedido;
    obtenerPlanRadar(pos.ticker, pos.direccion, pos.ficticia)
      .then((res) => {
        if (planRef.current !== pedido) return;
        pedido.plan = res.plan;
        proponerRef.current();
      })
      .catch(() => {
        // Sin propuesta se puede guardar igual; se vuelve a pedir con el siguiente cambio.
        if (planRef.current === pedido) planRef.current = null;
      });
  };
  const quitarPropuesta = () => {
    if (propuesta?.sl) setSlEdit(0);
    if (propuesta?.tp) setTpEdit(0);
    tocadosRef.current = { sl: true, tp: true };
    setPropuesta(null);
  };
  const cambiarEntrada = (v: number | string) => {
    const antes = pxEdit || guardado?.px || 0;
    const ahora = Number(v) || 0;
    setPxEdit(v);
    pxRef.current = ahora;
    if (!guardado || ahora <= 0) return;
    if (ahora !== guardado.px || planRef.current) pedirNiveles();
    if (sigue(slEdit, guardado.sl, antes)) setSlEdit(Number(seguirAlPrecio(guardado.sl, guardado.px, ahora).toFixed(4)));
    if (sigue(tpEdit, guardado.tp, antes)) setTpEdit(Number(seguirAlPrecio(guardado.tp, guardado.px, ahora).toFixed(4)));
  };
  // Si el Stop se movió con la entrada, la distancia de antes se conserva: el +1R se mide desde el nuevo.
  const slSigueEntrada = Boolean(guardado && pxEdit !== guardado.px && slEdit !== guardado.sl && sigue(slEdit, guardado.sl, pxEdit));
  const slMasCerca = Boolean(guardado && guardado.sl > 0 && slEdit > 0 && (slEdit - guardado.sl) * lado > 1e-9 && (pxEdit - slEdit) * lado > 1e-9);

  const qtyTotal = pos ? redondearCantidad(pos.cantidad, pos.ticker) : 0;
  const esParcial = pos ? qtyCerrar > 0 && qtyCerrar < qtyTotal - (clasePar(pos.ticker) ? 1e-9 : 1e-6) : false;
  const pnlParcialEst = pos
    ? (pos.direccion === 'LONG' ? precioSalida - pos.precio_entrada : pos.precio_entrada - precioSalida) * qtyCerrar * cambioUsd(pos.ticker, precioSalida, pos.cambio_usd) -
      // 💸 Las comisiones: la parte de la de entrada que toca a lo que vendes y la de esta venta.
      ((pos.comision ?? 0) * (qtyTotal > 0 ? qtyCerrar / qtyTotal : 0) + (Number(comisionCerrar) || 0))
    : 0;
  const cierreAtipico = Boolean(
    pos && precioSalida > 0 && pos.precio_actual && pos.precio_actual > 0 && Math.abs(precioSalida - pos.precio_actual) / pos.precio_actual > 0.25,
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
          tenia: pos.cantidad,
          sl: pos.sl,
          precio: sig.precio,
          texto: `${(sig.texto ?? '').replace(/\.$/, '')}.`,
        }
      : null;

  const erroresCond = validarCondicionesCierre(condEdit);
  // 📅 La entrada no puede estar en el futuro (hora de Nueva York).
  const [hoyNy, horaNyAhora] = ahoraNy();
  // Una posición antigua sin fecha guardada no obliga a ponerla para cambiar lo demás.
  const sinFecha = !fechaEdit && !horaEdit && !guardado?.fecha;
  const fechaMal = sinFecha
    ? null
    : !fechaEdit
    ? 'Pon la fecha.'
    : fechaEdit > hoyNy || (fechaEdit === hoyNy && horaEdit > horaNyAhora)
      ? 'No puede estar en el futuro.'
      : // Solo si la cambiaste: la que ya tenía no se vuelve a juzgar.
        pos && (fechaEdit !== guardado?.fecha || horaEdit !== guardado?.hora)
        ? motivoFueraDeMercado(pos.ticker, fechaEdit, horaEdit, { ...diasBolsa, extendido: Boolean(paramsRiesgo?.horario_extendido) }) || null
        : null;
  const noCabeNuevo = portafolioEdit !== (pos?.portafolio_id ?? '') && noCabeEn(portafolios.find((p) => p.id === portafolioEdit), pxEdit * qtyEdit);
  const permitirFrac = Boolean(paramsRiesgo?.permitir_fraccionadas);

  const aplicarFraccion = (frac: number) => {
    if (!pos) return;
    if (frac >= 0.999) {
      setQtyCerrar(qtyTotal);
    } else if (clasePar(pos.ticker)) {
      setQtyCerrar(cabenPar(qtyTotal * frac, pos.ticker) || qtyTotal);
    } else if (!permitirFrac && qtyTotal >= 2) {
      setQtyCerrar(Math.max(1, Math.min(Math.floor(qtyTotal), Math.round(qtyTotal * frac))));
    } else {
      setQtyCerrar(Math.min(qtyTotal, Number(Math.max(0.0001, qtyTotal * frac).toFixed(4))));
    }
  };

  return (
    <Stack gap="xs">
      <Title order={5}>⚙️ Gestionar Posición Abierta</Title>
      {onCambiarElegida ? (
        // Elegida al pulsar su fila en la tabla: se cierra volviendo a pulsarla.
        <Text size="sm" fw={600}>
          {pos?.etiqueta_selector ?? ''}
        </Text>
      ) : (
        <Select
          label="Selecciona una posición abierta:"
          data={opciones}
          value={selId}
          onChange={(v) => {
            setSelId(v ?? '');
            onElegir?.();
          }}
          allowDeselect={false}
        />
      )}
      {aviso}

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
          {modoReplay || pos.ficticia ? null : (
            <Group>
              <BotonIA peticion={{ tipo: 'posicion', ticker: pos.ticker, posId: pos.id }} />
            </Group>
          )}

          {/* 🪜🏁 Plan de entrada y salida: el mismo estado que en las tarjetas del modo básico */}
          {pos.plan?.total ? (
            <Text size="sm" fw={600} c="teal">
              {pos.plan.en_curso_texto}
            </Text>
          ) : null}
          {parteAviso ? (
            <TarjetaParteEntrada
              key={`${parteAviso.id}-${parteAviso.parte}`}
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
                    min={0.0001}
                    step={0.05}
                    decimalScale={4}
                    {...campoPrecio(pos.ticker, precioSalida || pos.precio_entrada)}
                    value={precioSalidaCampo}
                    onChange={(v) => {
                      setPrecioSalida(v);
                      precioTocadoRef.current = true;
                      setConfirmAtipico(false);
                    }}
                    size="xs"
                  />
                  <CampoCantidad
                    ticker={pos.ticker}
                    label={clasePar(pos.ticker) === 'divisa' ? 'Lotes a cerrar' : 'Cant. a cerrar'}
                    min={0.0001}
                    max={qtyTotal}
                    step={qtyTotal >= 2 ? 1 : 0.1}
                    decimalScale={4}
                    value={qtyCerrarCampo}
                    onChange={(v) => setQtyCerrar(Number(v) > qtyTotal ? qtyTotal : v)}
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
                  <CampoComision
                    valor={comisionCerrar}
                    onChange={setComisionCerrar}
                    ayuda="Lo que te cobra el bróker por esta venta. Se resta de lo que ganes o pierdas con ella, además de la parte que le toque de la comisión de entrada."
                  />
                </SimpleGrid>

                {qtyTotal > 0.01 || clasePar(pos.ticker) ? (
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
                    ✂️ <b>Cierre parcial ({Math.round((qtyCerrar / qtyTotal) * 100)}%)</b>: cierras <b>{fmtCuantas(qtyCerrar, pos.ticker)}</b> · quedan{' '}
                    <b>{fmtCuantas(Math.max(0, qtyTotal - qtyCerrar), pos.ticker)}</b> abiertas · PnL parcial est.: <b>{fmtSignedUsd(pnlParcialEst)}</b>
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
                      ⚠️ El precio de salida ({fmtPrecio(precioSalida, pos.ticker)}) difiere un <b>{Math.round(desvAtipPct)}%</b> del precio actual de mercado (
                      {fmtPrecio(pos.precio_actual, pos.ticker)}).
                    </Alert>
                    <Checkbox
                      size="xs"
                      label={`Confirmar cierre a precio atípico (${fmtPrecio(precioSalida, pos.ticker)})`}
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
                        tenia: pos.cantidad,
                        comision_cierre: comisionEnviada(comisionCerrar),
                      }),
                    )
                  }
                >
                  {esParcial ? `✂️ Cerrar parcial ${pos.ticker} (${fmtQty(qtyCerrar, pos.ticker)}/${fmtQty(qtyTotal, pos.ticker)})` : `🔒 Cerrar ${pos.ticker}`}
                </Button>
              </Stack>
            </Paper>

            {/* Columna derecha: Editar niveles, condiciones, BE, Trailing y Eliminar */}
            <Paper withBorder p="sm" radius="md">
              <Stack gap="xs">
                <Text fw={700} size="sm">
                  ✏️ Ajustar entrada, niveles / Breakeven
                </Text>
                <SimpleGrid cols={{ base: 2, sm: 3 }} spacing="xs">
                  <TextInput
                    type="date"
                    label="Fecha entrada (NY)"
                    value={fechaEdit}
                    max={ahoraNy()[0]}
                    onChange={(e) => setFechaEdit(e.currentTarget.value)}
                    error={fechaMal}
                    size="xs"
                  />
                  <TextInput
                    type="time"
                    label="Hora entrada (NY)"
                    value={horaEdit}
                    onChange={(e) => setHoraEdit(e.currentTarget.value)}
                    error={!sinFecha && !horaEdit}
                    size="xs"
                  />
                  <NumberInput
                    label="Entrada ($)"
                    min={0.0001}
                    step={0.05}
                    decimalScale={4}
                    {...campoPrecio(pos.ticker, pxEdit || pos.precio_entrada)}
                    value={pxEditCampo}
                    onChange={cambiarEntrada}
                    size="xs"
                  />
                  <NumberInput
                    label="SL ($ · 0=sin)"
                    min={0}
                    step={0.05}
                    decimalScale={4}
                    {...campoPrecio(pos.ticker, pxEdit || pos.precio_entrada)}
                    value={slEditCampo}
                    onChange={(v) => {
                      tocadosRef.current.sl = true;
                      setSlEdit(v);
                    }}
                    allowNegative={false}
                    error={Boolean(niveles.sl)}
                    size="xs"
                  />
                  <NumberInput
                    label="TP ($ · 0=sin)"
                    min={0}
                    step={0.05}
                    decimalScale={4}
                    {...campoPrecio(pos.ticker, pxEdit || pos.precio_entrada)}
                    value={tpEditCampo}
                    onChange={(v) => {
                      tocadosRef.current.tp = true;
                      setTpEdit(v);
                    }}
                    allowNegative={false}
                    error={Boolean(niveles.tp)}
                    size="xs"
                  />
                  <CampoCantidad
                    ticker={pos.ticker}
                    label={clasePar(pos.ticker) === 'divisa' ? 'Lotes' : 'Cantidad'}
                    min={0.0001}
                    step={1}
                    decimalScale={4}
                    value={qtyEditCampo}
                    onChange={setQtyEdit}
                    size="xs"
                  />
                  <CampoComision
                    valor={comisionEdit}
                    onChange={setComisionEdit}
                    ayuda="Lo que te cobró el bróker por las compras de esta posición y aún no se ha restado. Se resta de lo que ganes o pierdas al cerrarla (al vender una parte, la que le toca)."
                  />
                  <CampoApalancamiento
                    valor={apalEdit}
                    onChange={setApalEdit}
                    ticker={pos.ticker}
                    precio={pxEdit}
                    sl={slEdit}
                    direccion={pos.direccion === 'SHORT' ? 'SHORT' : 'LONG'}
                    valorUsd={pxEdit * qtyEdit * cambioUsd(pos.ticker, pxEdit, paramsRiesgo?.cambios_usd?.[monedas(pos.ticker)[1]])}
                    bloqueado={portafolioEdit ? 'Las posiciones de un portafolio guardado van sin apalancamiento.' : null}
                    size="xs"
                  />
                </SimpleGrid>

                {guardado && pxEdit !== guardado.px && (slSigueEntrada || (tpEdit !== guardado.tp && sigue(tpEdit, guardado.tp, pxEdit))) ? (
                  <Text size="xs" c="dimmed">
                    ↕️ Al corregir la entrada, el Stop y el objetivo que no habías cambiado se han movido lo mismo, y el +1R se medirá desde ese Stop. Puedes
                    cambiarlos antes de actualizar.
                  </Text>
                ) : null}
                {!propuesta && !slEdit && !tpEdit && pxEdit > 0 ? (
                  <Group>
                    <Button
                      size="compact-xs"
                      variant="light"
                      onClick={() => {
                        tocadosRef.current = { sl: false, tp: false };
                        pedirNiveles();
                      }}
                    >
                      💡 Proponer Stop y objetivo
                    </Button>
                  </Group>
                ) : null}
                {propuesta ? (
                  <Text size="xs" c="dimmed" data-testid="niveles-propuestos">
                    {propuesta.sl || propuesta.tp ? (
                      <>
                        💡 {[propuesta.sl ? 'Stop' : '', propuesta.tp ? 'Objetivo' : ''].filter(Boolean).join(' y ')} propuestos por la app para esa entrada, con tus
                        ajustes de {propuesta.marco} y el mercado de ahora. Se guardan al pulsar 💾 Actualizar.{' '}
                        <Button size="compact-xs" variant="subtle" onClick={quitarPropuesta}>
                          Quitarlos
                        </Button>
                      </>
                    ) : null}
                    {propuesta.pasados ? ` No se propone ${propuesta.pasados}: el precio de ahora ya lo ha pasado.` : ''}
                  </Text>
                ) : null}
                {slMasCerca && !slSigueEntrada ? (
                  <Checkbox
                    size="xs"
                    label={`El Stop de ${fmtPrecio(pos.sl, pos.ticker)} estaba mal escrito: medir el +1R desde ${fmtPrecio(slEdit, pos.ticker)}`}
                    checked={corrigeSl}
                    onChange={(e) => setCorrigeSl(e.currentTarget.checked)}
                  />
                ) : null}

                <TextInput
                  label="Nota"
                  value={notaEdit}
                  onChange={(e) => setNotaEdit(e.currentTarget.value)}
                  size="xs"
                />

                {/* ⚖️ Una apalancada no puede ser de un portafolio guardado (son sin apalancar). */}
                {pos.ficticia || apalEdit > 1 ? null : (
                  <SelectorPortafolio
                    portafolios={portafolios}
                    ticker={pos.ticker}
                    direccion={pos.direccion}
                    valor={portafolioEdit}
                    marco={portafolioEdit === (pos.portafolio_id ?? '') ? undefined : pos.marco}
                    precio={pxEdit}
                    cantidad={qtyEdit}
                    yaEs={pos.portafolio_id}
                    onChange={setPortafolioEdit}
                  />
                )}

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

                {niveles.sl || niveles.tp ? (
                  <Text size="xs" c="orange" data-testid="niveles-mal">
                    {textoNiveles(niveles)}
                  </Text>
                ) : null}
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
                    disabled={erroresCond.length > 0 || Boolean(niveles.sl || niveles.tp) || pxEdit <= 0 || qtyEdit <= 0 || noCabeNuevo || Boolean(fechaMal) || (!sinFecha && !horaEdit)}
                    onClick={() =>
                      void ejecutar(() =>
                        editarPosicionAbierta(pos.id, {
                          precio_entrada: pxEdit !== guardado?.px ? pxEdit : undefined,
                          sl: slEdit !== guardado?.sl ? slEdit || null : undefined,
                          tp: tpEdit !== guardado?.tp ? tpEdit || null : undefined,
                          cantidad: qtyEdit !== guardado?.cantidad ? qtyEdit : undefined,
                          tenia: pos.cantidad,
                          entrada_ts: fechaEdit !== guardado?.fecha || horaEdit !== guardado?.hora ? `${fechaEdit}T${horaEdit}` : undefined,
                          nota: notaEdit !== guardado?.nota ? notaEdit : undefined,
                          comision: (Number(comisionEdit) || 0) !== guardado?.comision ? comisionEnviada(comisionEdit) ?? 0 : undefined,
                          apalancamiento: apalEdit !== guardado?.apal ? apalEdit : undefined,
                          condiciones_cierre:
                            JSON.stringify({ ...condEdit, marco_eval: '' }) !== guardado?.cond ? { ...condEdit, marco_eval: '' } : undefined,
                          portafolio_id: portafolioEdit !== guardado?.portafolio ? portafolioEdit || null : undefined,
                          precio_actual_ref: pos.precio_actual,
                          corrige_sl_inicial: (slMasCerca && corrigeSl) || slSigueEntrada,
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
                        const partes = [`Mover SL a ${fmtPrecio(n.sl, pos.ticker)} (${n.etiqueta})`];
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
                              {icono} {n.etiqueta} · {fmtPrecio(n.sl, pos.ticker)}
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
