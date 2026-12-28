import { Fragment, useCallback, useEffect, useMemo, useRef, useState } from "react";
import { verEnGrafico } from "./seleccionGrafico";
import {
  Alert,
  Badge,
  Button,
  Card,
  Group,
  Loader,
  Modal,
  SimpleGrid,
  Stack,
  Text,
  Title,
  Tooltip,
} from "@mantine/core";
import { guardarAjustes, obtenerRadar, terminarEntradaApi } from "../api/cliente";
import { ConfirmarEntrada, type ObjetivoEntrada } from "./ConfirmarEntrada";
import { useModoInterfaz } from "../modo/useModoInterfaz";
import { EVENTO_POSICIONES_CAMBIADAS, EVENTO_RECARGA_SENALES } from "./recargaSenales";
import { CargaGrande } from "./CargaGrande";
import { SalidaPosicion } from "./SalidaPosicion";
import type { FilaRadar, PosicionBasico, RadarResponse } from "../api/tipos";
import { useEventosWs } from "../api/useEventosWs";
import { useMarcoGlobal } from "../marco/useMarcoGlobal";
import { PosicionRapida } from "../radar/PosicionRapida";
import {
  accionesTexto,
  conAcciones,
  direccionDe,
  esDesacelerando,
  explicarLuz,
  fuerzaSenal,
  leerProbExito,
  luzDeSenal,
  ordenarSenales,
  dinero,
  origenPosicion,
  texto,
  textoEv,
  toleranciaPlan,
  TEXTO_LUZ,
  type Luz,
} from "./semaforo";
import { clasePar, nombreTamano, redondearCantidad } from "../util/pares";
import { useRecargaVisible } from "../util/pestanaActiva";

const REFRESCO_MS = 60_000;
/** Señales sin operación que se ven sin desplegar el resto. */
const SENALES_A_LA_VISTA = 6;

const ZONA_NY = "America/New_York";

/** Sin nada que hacer: cuándo cierra la vela en curso, para que se vea que la app sigue mirando. */
function textoProximaVela(finMs: number | null | undefined, marco: string): string | null {
  if (!finMs) return null;
  const nombre = marco === "1D" ? "La vela de hoy" : marco === "1W" ? "La vela de esta semana" : `La vela de ${marco}`;
  if (finMs <= Date.now()) return `${nombre} acaba de cerrar: las señales nuevas llegan en unos minutos.`;
  const fin = new Date(finMs);
  const diaDe = (d: Date) => d.toLocaleDateString("en-CA", { timeZone: ZONA_NY });
  const dia = diaDe(fin) === diaDe(new Date()) ? "" : ` el ${fin.toLocaleDateString("es", { timeZone: ZONA_NY, weekday: "long" })}`;
  const hora = fin.toLocaleTimeString("es", { timeZone: ZONA_NY, hour: "2-digit", minute: "2-digit" });
  const vela = marco === "1D" || marco === "1W" ? nombre : `La vela actual de ${marco}`;
  return `${vela} cierra${dia} a las ${hora} (hora de Nueva York); entonces se vuelven a revisar las señales.`;
}
const COLOR_LUZ: Record<Luz, string> = {
  verde: "teal",
  amarillo: "yellow",
  rojo: "red",
};

/** Tarjeta con operación abierta: azul (como el 🔵 del gráfico), que no se confunde con el semáforo de la señal. */
const ESTILO_TOMADA = {
  borderColor: "var(--mantine-color-blue-6)",
  backgroundColor: "color-mix(in srgb, var(--mantine-color-blue-9) 16%, var(--mantine-color-dark-6))",
};

interface Tarjeta {
  fila: FilaRadar;
  ticker: string;
  direccion: "COMPRA" | "VENTA";
  desacelerando: boolean;
  luz: Luz;
  prob: ReturnType<typeof leerProbExito>;
}

function Dato({
  etiqueta,
  valor,
  ayuda,
}: {
  etiqueta: string;
  valor: string;
  ayuda: string;
}) {
  return (
    <Tooltip label={ayuda} multiline w={240} withArrow openDelay={250}>
      <div style={{ cursor: "help" }}>
        <Text size="xs" c="dimmed">
          {etiqueta}
        </Text>
        <Text size="sm" fw={600}>
          {valor}
        </Text>
      </div>
    </Tooltip>
  );
}

interface TramoEntrada {
  parte: number;
  tipo: "ahora" | "retroceso" | "confirmacion";
  pct: number;
  acciones: number;
  precio: number;
  cuando: string;
}

interface TramoSalida {
  parte: number;
  pct: number;
  acciones: number;
  r: number;
  precio: number;
  cuando: string;
  stop_despues: number | null;
  stop_despues_texto: string;
}

interface PlanSalida {
  partes: number;
  objetivo_r: number;
  tramos: TramoSalida[];
  asegurado_r_tras_1r: number;
  por_partes?: boolean;
}

interface PlanEntrada {
  partes: number;
  motivos: string[];
  tramos: TramoEntrada[];
  riesgo_max_usd: number;
  stop?: number;
  salida?: PlanSalida | null;
  por_partes?: boolean;
}

function leerPlanEntrada(valor: unknown): PlanEntrada | null {
  if (!valor || typeof valor !== "object") return null;
  const plan = valor as Partial<PlanEntrada>;
  return Array.isArray(plan.tramos) && plan.tramos.length > 0
    ? (plan as PlanEntrada)
    : null;
}

/** «Cómo entrar»: todo de una vez o en 2–3 partes, con el porqué. */
function ComoEntrar({ plan, ticker }: { plan: PlanEntrada; ticker: string }) {
  const titulo =
    plan.partes === 1 ? "Entra con todo de una vez" : `Entra en ${plan.partes} partes`;
  return (
    <Card withBorder radius="sm" padding="xs" bg="dark.6">
      <Stack gap={4}>
        <Tooltip
          label={
            plan.por_partes === false
              ? "Siempre todo de una vez: tienes «Entrar por partes» apagado en 💼 Gestión de Riesgo."
              : "Regla orientativa: si la señal no tiene motivos de cautela, todo de una vez; con 1 motivo, 2 partes; con 2 o más, 3 partes. El Stop y el total de acciones no cambian, así que nunca arriesgas más de lo previsto."
          }
          multiline
          w={300}
          withArrow
          openDelay={250}
        >
          <Text size="sm" fw={700} style={{ cursor: "help" }}>
            🪜 Cómo entrar: {titulo}
          </Text>
        </Tooltip>
        {plan.tramos.map((t) => (
          <Text size="sm" key={t.parte}>
            {plan.partes > 1 ? `${t.parte}. ` : ""}
            <b>{conAcciones(t.acciones, ticker)}</b> ({t.pct}%) · {t.cuando}
          </Text>
        ))}
        <Text size="xs">
          {plan.stop != null ? (
            <>
              Stop <b>{dinero(plan.stop, ticker)}</b>
              {plan.partes > 1 ? " para todas las partes" : ""} ·{" "}
            </>
          ) : null}
          Pérdida máxima <b>{dinero(plan.riesgo_max_usd)}</b>
          {plan.partes > 1 ? " si entran todas" : ""}
        </Text>
        {plan.motivos.length > 0 ? (
          <Text size="xs" c="dimmed">
            {plan.partes > 1 ? "Por qué escalonar" : "Motivos de cautela"}: {plan.motivos.join(", ")}.
          </Text>
        ) : (
          <Text size="xs" c="dimmed">
            La señal no tiene motivos de cautela.
          </Text>
        )}
        {plan.partes > 1 ? (
          <Text size="xs" c="dimmed">
            Si una parte no llega a entrar, no la persigas: te quedas con menos
            acciones y el mismo Stop.
          </Text>
        ) : null}
        {plan.salida && plan.salida.tramos?.length ? <ComoSalir salida={plan.salida} ticker={ticker} /> : null}
      </Stack>
    </Card>
  );
}

/** «Cómo salir»: todo en el objetivo o por partes, subiendo el Stop a breakeven al llegar a +1R. */
function ComoSalir({ salida, ticker }: { salida: PlanSalida; ticker: string }) {
  const titulo =
    salida.partes === 1 ? "todo en el objetivo" : `en ${salida.partes} partes`;
  return (
    <Stack gap={4} mt={4}>
      <Tooltip
        label={
          salida.por_partes === false
            ? "Siempre todo en el objetivo: tienes «Salir por partes» apagado en 💼 Gestión de Riesgo."
            : "Regla orientativa: con un objetivo pequeño sales de golpe; si es de +1.5R o más, vendes una parte en +1R y subes el Stop a breakeven, así la operación ya no puede acabar en pérdida. Las cantidades son sobre el total de acciones."
        }
        multiline
        w={300}
        withArrow
        openDelay={250}
      >
        <Text size="sm" fw={700} style={{ cursor: "help" }}>
          🏁 Cómo salir: {titulo}
        </Text>
      </Tooltip>
      {salida.tramos.map((t) => (
        <Text size="sm" key={t.parte}>
          {salida.partes > 1 ? `${t.parte}. ` : ""}
          <b>{conAcciones(t.acciones, ticker)}</b> ({t.pct}%) · {t.cuando} en{" "}
          <b>{dinero(t.precio, ticker)}</b>
          {t.stop_despues != null ? (
            <>
              {" "}
              → {t.stop_despues_texto}: <b>{dinero(t.stop_despues, ticker)}</b>
            </>
          ) : t.stop_despues_texto ? (
            <> ({t.stop_despues_texto})</>
          ) : null}
        </Text>
      ))}
      {salida.partes > 1 ? (
        <Text size="xs" c="dimmed">
          Al cobrar la primera parte aseguras al menos +{salida.asegurado_r_tras_1r.toFixed(2)}R aunque el
          resto vuelva al Stop.
        </Text>
      ) : null}
    </Stack>
  );
}

/** Contenido de una señal: en la tarjeta (resumen) o en «Ver detalles» (con «Cómo entrar» y «Cómo salir»). */
/** Tu operación abierta: acciones, precio medio, resultado, Stop y objetivo (no los de la señal). */
function DatosPosicion({ pos, marco }: { pos: PosicionBasico; marco: string }) {
  const origen = avisoOrigen(pos, marco);
  const pnl = typeof pos.pnl_usd === "number" ? pos.pnl_usd : null;
  const r = typeof pos.r_actual === "number" ? pos.r_actual : null;
  const resultado =
    pnl == null
      ? "—"
      : `${pnl >= 0 ? "+" : "−"}${dinero(Math.abs(pnl))}${r != null ? ` (${r >= 0 ? "+" : ""}${r.toFixed(2)}R)` : ""}`;
  const nivel = (v: number | null | undefined) => (v == null ? (pos.grupo ? "Varios" : "—") : dinero(v, pos.ticker));
  return (
    <>
      {origen ? (
        <Text size="xs" c="blue.3">
          {origen}
        </Text>
      ) : null}
      <SimpleGrid cols={3} spacing="xs">
        <Dato
          etiqueta={clasePar(pos.ticker) ? "Lo que tienes" : "Tus acciones"}
          valor={`${accionesTexto(Number(pos.cantidad), pos.ticker)}${pos.grupo ? ` (${pos.grupo} posiciones)` : ""}`}
          ayuda="Acciones que tienes abiertas ahora (sumando todas tus posiciones de este activo en esta dirección)."
        />
        <Dato
          etiqueta="Precio medio"
          valor={dinero(Number(pos.precio_entrada), pos.ticker)}
          ayuda="Precio medio de tus entradas (ponderado por acciones)."
        />
        <Dato
          etiqueta="Resultado ahora"
          valor={resultado}
          ayuda="Lo que ganas o pierdes ahora mismo con tus acciones abiertas, en dólares y en R (múltiplos de tu riesgo inicial)."
        />
        <Dato
          etiqueta="Tu Stop"
          valor={nivel(pos.sl)}
          ayuda="El Stop de tu posición (el que registraste o has ido subiendo), no el de la señal."
        />
        <Dato
          etiqueta="Tu objetivo"
          valor={nivel(pos.tp)}
          ayuda="El objetivo de tu posición, no el de la señal."
        />
      </SimpleGrid>
    </>
  );
}

function CuerpoSenal({
  t,
  conPlan,
  detalle,
  marco,
  posicion = null,
}: {
  t: Tarjeta;
  conPlan: boolean;
  detalle: boolean;
  marco: string;
  /** Con posición abierta en esta dirección, la tarjeta enseña tus números; los de la señal quedan en «Ver detalles». */
  posicion?: PosicionBasico | null;
}) {
  const f = t.fila;
  const espacio = String(f.Espacio ?? "");
  const obstaculoCerca = /cerca/i.test(espacio);
  const planEntrada = conPlan && detalle && !posicion ? leerPlanEntrada(f.Entrada_Plan) : null;
  const resultados = texto(f.Resultados);
  const datoProb = (
    <Dato
      etiqueta="Probabilidad de llegar al objetivo"
      valor={t.prob.pct != null ? `${Math.round(t.prob.pct)}%` : "—"}
      ayuda="Con qué frecuencia señales parecidas llegaron al objetivo antes de tocar el Stop."
    />
  );
  const datoStop = (
    <Dato
      etiqueta="Stop (salir si va mal)"
      valor={dinero(f.SL, t.ticker)}
      ayuda="Si el precio llega aquí, cierras con la pérdida prevista. No lo muevas en contra."
    />
  );
  const datoObjetivo = (
    <Dato
      etiqueta="Objetivo (salir ganando)"
      valor={dinero(f.TP, t.ticker)}
      ayuda="Precio donde recoges la ganancia prevista."
    />
  );
  const datoAcciones = (
    <Dato
      etiqueta={nombreTamano(t.ticker)}
      valor={texto(f.Acciones)}
      ayuda="Cuántas acciones comprar o vender en total según tu capital y tu riesgo. Si toca entrar escalonado, repártelas como indica «Cómo entrar» en «Ver detalles»."
    />
  );
  const datoPerdida = (
    <Dato
      etiqueta="Pérdida si toca el Stop"
      valor={dinero(f["Riesgo_$"])}
      ayuda="Lo máximo que perderías si el precio llega al Stop (según tu % de riesgo por operación)."
    />
  );
  return (
    <>
        <Text size="sm">{explicarLuz(t.prob, t.luz)}</Text>
        {t.desacelerando ? (
          <Text size="xs" c="orange">
            ⚠️ La tendencia está perdiendo fuerza: si ya estás dentro, protege
            la ganancia; mejor no entrar tarde.
          </Text>
        ) : null}
        {resultados !== "—" ? (
          <Text size="xs" c="orange">
            ⚠️ {resultados.replace("📅 Resultados", "📅 Presenta resultados")}:
            ese día el precio puede dar saltos bruscos que se saltan el Stop.
          </Text>
        ) : null}
        {obstaculoCerca ? (
          <Text size="xs" c="orange">
            ⚠️ Hay un obstáculo de precio cerca del objetivo: puede costar
            llegar.
          </Text>
        ) : null}
        {posicion && detalle ? (
          <>
            <Text size="xs" fw={700}>
              Tu operación
            </Text>
            <DatosPosicion pos={posicion} marco={marco} />
            <SalidaPosicion pos={posicion} />
            <Text size="xs" fw={700}>
              Señal de ahora
            </Text>
          </>
        ) : null}
        {posicion && !detalle ? (
          <DatosPosicion pos={posicion} marco={marco} />
        ) : detalle ? (
          <>
            <SimpleGrid cols={3} spacing="xs">
              {datoProb}
              <Dato
                etiqueta="Fiabilidad"
                valor={t.prob.fiabilidad ?? "—"}
                ayuda="Cuántas señales parecidas hay detrás de esa probabilidad: con pocas, el dato es poco fiable."
              />
              <Dato
                etiqueta="Fuerza de la señal"
                valor={fuerzaSenal(f.Confluencia)}
                ayuda="Cuántos indicadores y marcos coinciden en la misma dirección."
              />
            </SimpleGrid>
            {conPlan ? (
              <SimpleGrid cols={3} spacing="xs">
                <Dato
                  etiqueta={clasePar(t.ticker) ? "Distancia al Stop" : "Riesgo por acción"}
                  valor={dinero(f.R, t.ticker)}
                  ayuda="Distancia en dólares entre la entrada y el Stop: lo que pierdes por cada acción si sale mal."
                />
                {datoStop}
                {datoObjetivo}
                {datoAcciones}
                <Dato
                  etiqueta="Dinero a invertir"
                  valor={dinero(f["Inversion_$"])}
                  ayuda="Acciones × precio de entrada."
                />
                {datoPerdida}
              </SimpleGrid>
            ) : null}
          </>
        ) : (
          // Tarjeta: solo lo necesario para decidir; el resto está en «Ver detalles».
          <SimpleGrid cols={3} spacing="xs">
            {datoProb}
            {conPlan ? (
              <>
                {datoStop}
                {datoObjetivo}
                {datoAcciones}
                {datoPerdida}
              </>
            ) : null}
          </SimpleGrid>
        )}
        {planEntrada ? <ComoEntrar plan={planEntrada} ticker={t.ticker} /> : null}
        {detalle && textoEv(t.prob.ev) ? (
          <Text size="xs" c="dimmed">
            {textoEv(t.prob.ev)}
          </Text>
        ) : null}
    </>
  );
}

function CabeceraSenal({ t }: { t: Tarjeta }) {
  return (
    <Group justify="space-between" align="center" wrap="nowrap" style={{ flex: 1 }}>
      <Group gap="xs">
        <Title order={4}>{t.ticker}</Title>
        <Badge color={t.direccion === "COMPRA" ? "teal" : "red"} variant="filled">
          {t.direccion === "COMPRA" ? "Comprar" : "Vender"}
        </Badge>
      </Group>
      <Text fw={700} c={COLOR_LUZ[t.luz]}>
        {TEXTO_LUZ[t.luz]}
      </Text>
    </Group>
  );
}

function numeroDe(x: unknown): number | null {
  if (typeof x === "number") return Number.isFinite(x) ? x : null;
  const n = Number.parseFloat(String(x ?? "").replace(/[$,]/g, ""));
  return Number.isFinite(n) ? n : null;
}

/** Entrada que se confirma con «✅ Entré» (parte 1 del plan, o todo si es de una vez); null sin plan. */
function entradaDe(t: Tarjeta, conPlan: boolean): Extract<ObjetivoEntrada, { tipo: "nueva" }> | null {
  const plan = conPlan ? leerPlanEntrada(t.fila.Entrada_Plan) : null;
  const t1 = plan?.tramos[0];
  if (!plan || !t1 || !(t1.acciones > 0) || !(t1.precio > 0)) return null;
  return {
    tipo: "nueva",
    ticker: t.ticker,
    direccion: t.direccion,
    acciones: t1.acciones,
    precio: t1.precio,
    sl: numeroDe(t.fila.SL),
    tp: numeroDe(t.fila.TP),
    partes: plan.partes,
    accionesPartes: plan.tramos.map((x) => x.acciones),
    setup: String(t.fila.Setup ?? "-"),
    plan,
    salidaPorPartes: plan.salida ? plan.salida.por_partes !== false : undefined,
  };
}

/** De varias posiciones sumadas, la del plan de entrada: a esa se le suman las acciones. */
const delPlan = (pos: PosicionBasico) => pos.suyas?.[0] ?? pos;

/** «Abierta en 1D…» si la operación (o alguna de las sumadas) no es del marco que se está viendo; null si lo es. */
function avisoOrigen(pos: PosicionBasico, marco: string): string | null {
  const otras = (pos.suyas ?? [pos]).filter((p) => (p.marco ?? marco) !== marco);
  if (!otras.length) return null;
  const mixta = pos.suyas != null && otras.length < pos.suyas.length;
  return `🕒 ${mixta ? "Parte de ella está abierta" : "Abierta"} en ${origenPosicion(otras)}: se guía por ese marco, no por la señal de ${marco}.`;
}

/** Acciones de la señal según tengas o no posición abierta en el activo. */
interface AccionesSenal {
  posicion: PosicionBasico | null;
  contraria: PosicionBasico | null;
  /** Marco a la vista: el de las señales, que puede no ser el de tu operación. */
  marco: string;
  onEntre: (o: ObjetivoEntrada) => void;
  onTerminar: (pos: PosicionBasico) => void;
  onRegistrar: (ticker: string) => void;
}

/**
 * Acciones que puedes volver a añadir hasta las sugeridas: solo si redujiste la posición (tienes menos de las que
 * compraste), la hubieras completado o no. Si queda una parte pendiente del plan, la propone ella; 0 si no la hay o si
 * ya no conviene comprar más (`puede_anadir`).
 */
function accionesDisponibles(pos: PosicionBasico): number {
  const { compradas, total } = pos;
  if (typeof compradas !== "number" || typeof total !== "number" || pos.siguiente || pos.puede_anadir === false) return 0;
  const cantidad = Number(delPlan(pos).cantidad);
  const margen = toleranciaPlan(total);
  if (cantidad + margen >= compradas) return 0;
  const falta = total - cantidad;
  return falta > margen ? redondearCantidad(falta, pos.ticker) : 0;
}

/** «✅ En curso · …» y, si redujiste la posición, «+ Añadir acciones» al lado (en `resumen`, solo en «Ver detalles»). */
function LineaEnCurso({ a, antes, resumen = false }: { a: AccionesSenal; antes?: () => void; resumen?: boolean }) {
  const pos = a.posicion;
  if (!pos) return null;
  const disponibles = accionesDisponibles(pos);
  return (
    // Crece para que, si no cabe junto a los botones de la tarjeta, ocupe su propia línea entera.
    <Group justify="space-between" align="center" gap="xs" style={{ flex: "1 1 auto" }}>
      <Text size="sm" fw={600} c="teal">
        {pos.ficticia ? "🧪 " : ""}
        {disponibles
          ? clasePar(pos.ticker)
            ? `✅ En curso · puedes añadir ${accionesTexto(disponibles, pos.ticker)}`
            : `✅ En curso · ${accionesTexto(disponibles)} ${disponibles === 1 ? "acción disponible" : "acciones disponibles"}`
          : // En la tarjeta, sin el «(X de Y acc.)» final para que quepa junto a los botones; entero en el detalle.
            resumen
            ? pos.en_curso_texto.replace(/ \([^)]*\)$/, "")
            : pos.en_curso_texto}
      </Text>
      {resumen ? null : <BotonAnadir pos={pos} a={a} antes={antes} />}
    </Group>
  );
}

/** Lo que toca hacer en tu operación: avisos de salida y la parte pendiente con «✅ Entré» / «✋ No pondré más partes». */
function EstadoPosicion({
  ticker,
  a,
  antes,
  resumen = false,
}: {
  ticker: string;
  a: AccionesSenal;
  antes?: () => void;
  /** Tarjeta con «Ver detalles»: la parte pendiente solo sale aquí cuando el precio acaba de cumplir su condición. */
  resumen?: boolean;
}) {
  const pos = a.posicion;
  if (!pos) {
    return a.contraria ? (
      <Text size="xs" c="orange">
        ⚠️ Tienes una {a.contraria.direccion === "COMPRA" ? "compra" : "venta en corto"} abierta en {ticker}: esta
        señal va en contra de tu posición.
      </Text>
    ) : null;
  }
  // La parte «ahora» a medias no espera ningún precio: no es un aviso, así que tampoco sale en la tarjeta.
  const toca = pos.siguiente?.estado === "lista" && pos.siguiente.tipo !== "ahora";
  const sig = resumen && !toca ? null : pos.siguiente;
  if (!sig && !pos.aviso_1r && !pos.aviso_2r) return null;
  return (
    <Stack gap={6}>
      {pos.aviso_2r ? (
        <Alert color="green" variant="light" p="xs">
          <Text size="sm">🛡️ {pos.aviso_2r}</Text>
          <Text size="xs" c="dimmed">
            Hazlo en tu broker y regístralo en 💼 Mis operaciones.
          </Text>
        </Alert>
      ) : null}
      {pos.aviso_1r ? (
        <Alert color="green" variant="light" p="xs">
          <Text size="sm">🛡️ {pos.aviso_1r}</Text>
          <Text size="xs" c="dimmed">
            Hazlo en tu broker y regístralo en 💼 Mis operaciones.
          </Text>
        </Alert>
      ) : null}
      {sig ? (
        <Card
          withBorder
          radius="sm"
          padding="xs"
          bg="dark.6"
          style={sig.estado === "lista" ? { borderColor: "var(--mantine-color-teal-7)" } : undefined}
        >
          <Group justify="space-between" align="center" gap="xs" wrap="wrap">
            <Text size="sm" c={sig.estado === "lista" ? undefined : "dimmed"}>
              🪜 {sig.texto}
            </Text>
            <Group gap={6}>
              <Tooltip
                label={
                  sig.estado === "lista"
                    ? "Ya toca: pulsa cuando hayas entrado en tu broker y se suma a tu posición con el mismo Stop."
                    : "Su condición aún no se cumple, pero si ya entraste puedes confirmarlo: se suma a tu posición con el mismo Stop."
                }
                multiline
                w={260}
                withArrow
                openDelay={250}
              >
              <Button
                size="xs"
                color="teal"
                variant={sig.estado === "lista" ? "filled" : "light"}
                // Sin acciones que quepan en tu riesgo máximo con tu Stop no hay nada que confirmar (el texto lo dice).
                disabled={!(sig.acciones > 0)}
                onClick={() => {
                  antes?.();
                  a.onEntre({
                    tipo: "parte",
                    pos,
                    parte: sig.parte,
                    partes: Math.max(pos.partes, sig.parte),
                    acciones: sig.acciones,
                    precio: sig.precio ?? Number(pos.precio_entrada),
                  });
                }}
              >
                ✅ Entré
              </Button>
              </Tooltip>
              <Tooltip label="Ya no vas a poner más partes: la entrada se da por terminada con lo que llevas y no se te proponen más." multiline w={260} withArrow openDelay={250}>
                <Button size="xs" variant="subtle" color="gray" onClick={() => a.onTerminar(pos)}>
                  ✋ No pondré más partes
                </Button>
              </Tooltip>
            </Group>
          </Group>
        </Card>
      ) : null}
    </Stack>
  );
}

/**
 * «+ Añadir acciones»: solo si redujiste la posición (cerraste una parte). Mientras no la reduzcas, lo que falta
 * lo propone la parte pendiente del plan.
 */
function BotonAnadir({ pos, a, antes }: { pos: PosicionBasico; a: AccionesSenal; antes?: () => void }) {
  const falta = accionesDisponibles(pos);
  if (!falta) return null;
  return (
    <Tooltip
      label={`La señal sugería ${conAcciones(Number(pos.total), pos.ticker)} y ahora tienes ${accionesTexto(Number(delPlan(pos).cantidad), pos.ticker)}. Si vuelves a entrar con más en tu broker, pulsa aquí: se suman a tu posición con el mismo Stop.`}
      multiline
      w={260}
      withArrow
      openDelay={250}
    >
      <Button
        size="xs"
        variant="light"
        onClick={() => {
          antes?.();
          a.onEntre({
            tipo: "parte",
            pos,
            parte: null,
            partes: pos.partes,
            acciones: falta,
            precio: pos.precio_actual ?? Number(pos.precio_entrada),
          });
        }}
      >
        {clasePar(pos.ticker) ? "+ Añadir" : "+ Añadir acciones"}
      </Button>
    </Tooltip>
  );
}

/** Botón principal: «✅ Entré: N acc. a $P» con plan, «📝 Registrar operación» sin él y nada si ya estás dentro. */
function BotonEntrar({ t, conPlan, a, antes }: { t: Tarjeta; conPlan: boolean; a: AccionesSenal; antes?: () => void }) {
  if (a.posicion) return null;
  const e = entradaDe(t, conPlan);
  if (!e) {
    return (
      <Button
        size="xs"
        variant="light"
        onClick={() => {
          antes?.();
          a.onRegistrar(t.ticker);
        }}
      >
        📝 Registrar operación
      </Button>
    );
  }
  return (
    <Tooltip
      label="Pulsa cuando ya hayas entrado en tu broker: queda registrada con el Stop, el objetivo y el plan de partes, sin rellenar nada."
      multiline
      w={260}
      withArrow
      openDelay={250}
    >
      <Button
        size="xs"
        color="teal"
        variant="light"
        onClick={() => {
          antes?.();
          a.onEntre({ ...e, contraria: a.contraria });
        }}
      >
        ✅ Entré: {clasePar(t.ticker) ? accionesTexto(e.acciones, t.ticker) : `${accionesTexto(e.acciones)} acc.`} a {dinero(e.precio, t.ticker)}
      </Button>
    </Tooltip>
  );
}

/** Suma las posiciones abiertas del mismo activo y dirección en una sola (la del plan manda en las partes). */
function agruparPosiciones(lista: PosicionBasico[]): PosicionBasico[] {
  const grupos = new Map<string, PosicionBasico[]>();
  for (const p of lista) {
    const k = `${p.ticker}|${p.direccion}`;
    grupos.set(k, [...(grupos.get(k) ?? []), p]);
  }
  return [...grupos.values()].map((g) => {
    if (g.length === 1) return g[0];
    const principal = g.find((p) => p.siguiente) ?? g.find((p) => typeof p.compradas === "number") ?? g[0];
    const cantidad = g.reduce((s, p) => s + Number(p.cantidad || 0), 0);
    const medio =
      cantidad > 0
        ? g.reduce((s, p) => s + Number(p.cantidad || 0) * Number(p.precio_entrada || 0), 0) / cantidad
        : Number(principal.precio_entrada);
    const pnl = g.every((p) => typeof p.pnl_usd === "number")
      ? g.reduce((s, p) => s + Number(p.pnl_usd), 0)
      : null;
    const igual = (k: "sl" | "tp") => (g.every((p) => p[k] === g[0][k]) ? g[0][k] : null);
    return {
      ...principal,
      cantidad,
      precio_entrada: medio,
      pnl_usd: pnl,
      r_actual: null,
      // Cada posición tiene su propio plan de salida: no se puede sumar.
      salida: null,
      sl: igual("sl"),
      tp: igual("tp"),
      aviso_1r: g.map((p) => p.aviso_1r).find(Boolean) ?? null,
      aviso_2r: g.map((p) => p.aviso_2r).find(Boolean) ?? null,
      suyas: [principal, ...g.filter((p) => p !== principal)],
      grupo: g.length,
    };
  });
}

/** Señal del activo en este momento para una operación abierta sin señal en su dirección. */
interface SenalAhora {
  tipo: "contraria" | "neutral" | "fuera";
  texto: string;
}

const AYUDA_SENAL_AHORA: Record<SenalAhora["tipo"], string> = {
  contraria:
    "La señal de este momento va en dirección contraria a tu operación. Su tarjeta está justo al lado, con su propio plan.",
  neutral: "Ahora mismo este activo no da señal (o va y viene), pero tu operación sigue abierta: aquí la sigues viendo.",
  fuera: "Este activo ya no está en tu radar, pero tu operación sigue abierta: aquí la sigues viendo.",
};

/** Operación abierta sin señal en su dirección (neutral, intermitente o contraria): sigue a la vista con su gestión. */
function TarjetaPosicionSinSenal({ pos, a, senal }: { pos: PosicionBasico; a: AccionesSenal; senal: SenalAhora }) {
  return (
    <Card
      withBorder
      radius="md"
      padding="md"
      style={senal.tipo === "contraria" ? { ...ESTILO_TOMADA, borderColor: "var(--mantine-color-orange-7)" } : ESTILO_TOMADA}
    >
      <Stack gap="xs" style={{ flex: 1 }}>
        <Group justify="space-between" align="center" wrap="nowrap">
          <Group gap="xs">
            <Text fw={700} size="lg">
              {pos.ticker}
            </Text>
            <Badge color={pos.direccion === "COMPRA" ? "teal" : "red"} variant="outline">
              {pos.direccion === "COMPRA" ? "Compra" : "Venta en corto"}
            </Badge>
          </Group>
          <Tooltip label={AYUDA_SENAL_AHORA[senal.tipo]} multiline w={260} withArrow openDelay={250}>
            <Badge color={senal.tipo === "contraria" ? "orange" : "gray"} variant="light">
              {senal.tipo === "contraria"
                ? `⚠️ Señal ahora: ${senal.texto}`
                : senal.tipo === "neutral"
                  ? `Señal ahora: ${senal.texto}`
                  : "Fuera del radar"}
            </Badge>
          </Tooltip>
        </Group>
        <DatosPosicion pos={pos} marco={a.marco} />
        {/* Esta tarjeta no tiene «Ver detalles»: el plan de salida va aquí. */}
        <SalidaPosicion pos={pos} />
        {senal.tipo === "contraria" ? (
          <Text size="xs" c="orange">
            ⚠️ La señal de ahora va en contra de tu {pos.direccion === "COMPRA" ? "compra" : "venta en corto"}. Su
            tarjeta está justo al lado.
          </Text>
        ) : null}
        <EstadoPosicion ticker={pos.ticker} a={a} />
        <Group justify="flex-end" gap="xs" mt="auto">
          <LineaEnCurso a={a} />
          <Button size="xs" variant="subtle" onClick={() => verEnGrafico(pos.ticker)}>
            📈 Ver en el gráfico
          </Button>
        </Group>
      </Stack>
    </Card>
  );
}

function TarjetaSenal({
  t,
  conPlan,
  onDetalles,
  acciones,
}: {
  t: Tarjeta;
  conPlan: boolean;
  onDetalles: (ticker: string) => void;
  acciones: AccionesSenal;
}) {
  return (
    <Card
      withBorder
      radius="md"
      padding="md"
      style={acciones.posicion ? ESTILO_TOMADA : { borderColor: `var(--mantine-color-${COLOR_LUZ[t.luz]}-7)` }}
    >
      {/* Las tarjetas de una fila miden lo mismo: los botones van siempre abajo para que queden alineados. */}
      <Stack gap="xs" style={{ flex: 1 }}>
        <CabeceraSenal t={t} />
        <CuerpoSenal t={t} conPlan={conPlan} detalle={false} marco={acciones.marco} posicion={acciones.posicion} />
        <EstadoPosicion ticker={t.ticker} a={acciones} resumen />
        <Group justify="flex-end" gap="xs" mt="auto">
          <LineaEnCurso a={acciones} resumen />
          <Group justify="flex-end" gap="xs" ml="auto">
            <Tooltip
              label={
                acciones.posicion
                  ? "Abre tu operación completa: tus números, lo que te falta por entrar o puedes añadir (si lo hay) y la señal de ahora."
                  : "Abre la señal completa, con «Cómo entrar» (todo de una vez o por partes) y «Cómo salir»."
              }
              multiline
              w={260}
              withArrow
              openDelay={250}
            >
              <Button size="xs" variant="subtle" onClick={() => onDetalles(t.ticker)}>
                🔍 Ver detalles
              </Button>
            </Tooltip>
            <Button size="xs" variant="subtle" onClick={() => verEnGrafico(t.ticker)}>
              📈 Ver en el gráfico
            </Button>
            <BotonEntrar t={t} conPlan={conPlan} a={acciones} />
          </Group>
        </Group>
      </Stack>
    </Card>
  );
}

/** Pantalla principal del modo básico: una tarjeta por activo con señal y un semáforo claro. */
export function QueHagoAhora({
  versionAjustes = 0,
}: {
  versionAjustes?: number;
}) {
  const { marco, autoRefresh } = useMarcoGlobal();
  const [datos, setDatos] = useState<RadarResponse | null>(null);
  const [error, setError] = useState<string | null>(null);
  // true desde el inicio para no enseñar «0 con señal» antes de la primera carga.
  const [cargando, setCargando] = useState(true);
  // Recarga en segundo plano (auto-refresco): las tarjetas siguen visibles con un indicador pequeño.
  const [refrescando, setRefrescando] = useState(false);
  const [registrar, setRegistrar] = useState<string | null>(null);
  const abortRef = useRef<AbortController | null>(null);
  const [activando, setActivando] = useState(false);
  const [detalle, setDetalle] = useState<string | null>(null);
  const [verTodas, setVerTodas] = useState(false);
  const [confirmar, setConfirmar] = useState<ObjetivoEntrada | null>(null);
  const [aviso, setAviso] = useState<{ color: string; texto: string } | null>(null);

  // Las velas nuevas que llegan con una lectura en curso no la cortan (empezaría otra vez la espera): se piden al acabar.
  const enCursoRef = useRef(false);
  const otraVezRef = useRef(false);
  const cargarRef = useRef<(silencioso?: boolean, automatica?: boolean) => Promise<void>>(async () => {});
  const cargar = useCallback(
    async (silencioso = false, automatica = false) => {
      if (automatica && enCursoRef.current) {
        otraVezRef.current = true;
        return;
      }
      abortRef.current?.abort();
      const ctrl = new AbortController();
      abortRef.current = ctrl;
      enCursoRef.current = true;
      if (!silencioso) setCargando(true);
      else setRefrescando(true);
      try {
        const r = await obtenerRadar(marco, ctrl.signal, {
          sinHeatmaps: true,
          enSegundoPlano: automatica,
        });
        if (!ctrl.signal.aborted) {
          setDatos(r);
          setError(null);
        }
      } catch (e) {
        if (!ctrl.signal.aborted)
          setError(
            e instanceof Error
              ? e.message
              : "No se pudieron cargar las señales.",
          );
      } finally {
        if (!ctrl.signal.aborted) {
          enCursoRef.current = false;
          setCargando(false);
          setRefrescando(false);
          if (otraVezRef.current) {
            otraVezRef.current = false;
            void cargarRef.current(true, true);
          }
        }
      }
    },
    [marco],
  );

  cargarRef.current = cargar;

  useEffect(() => {
    void cargar();
    return () => abortRef.current?.abort();
  }, [cargar]);

  const activarPlan = async () => {
    setActivando(true);
    try {
      await guardarAjustes({ compartidos: { gestion_riesgo_activa: true } });
      window.dispatchEvent(new CustomEvent("warren:config-actualizada"));
      await cargar(true);
    } catch (e) {
      setError(e instanceof Error ? e.message : "No se pudo activar.");
    } finally {
      setActivando(false);
    }
  };

  // Oculta, no recarga sola: al volver a ella, una vez.
  const siVisible = useRecargaVisible(() => void cargar(true, true));
  useEffect(() => {
    if (!autoRefresh) return;
    const id = window.setInterval(() => siVisible(() => void cargar(true, true)), REFRESCO_MS);
    return () => window.clearInterval(id);
  }, [cargar, autoRefresh, siVisible]);

  useEventosWs({
    onCuadroActualizado: () => {
      if (autoRefresh) siVisible(() => void cargar(true, true));
    },
  });

  // Al volver al modo básico (cada modo tiene su propio estilo): carga visible, sin enseñar las tarjetas
  // del otro modo mientras llegan las nuevas.
  const { modo } = useModoInterfaz();
  const modoPrevioRef = useRef(modo);
  useEffect(() => {
    if (modoPrevioRef.current === modo) return;
    modoPrevioRef.current = modo;
    void cargar();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [modo]);

  // Cambio de estilo de trading (⚙️ Ajustes): mismas señales recalculadas, con el spinner grande.
  useEffect(() => {
    const onRecarga = () => void cargar();
    window.addEventListener(EVENTO_RECARGA_SENALES, onRecarga);
    return () => window.removeEventListener(EVENTO_RECARGA_SENALES, onRecarga);
  }, [cargar]);

  // Posición abierta, cerrada o cambiada (en cualquier pestaña): tarjetas al día sin esperar al auto-refresco.
  useEffect(() => {
    const onPosiciones = () => siVisible(() => void cargar(true));
    window.addEventListener(EVENTO_POSICIONES_CAMBIADAS, onPosiciones);
    return () => window.removeEventListener(EVENTO_POSICIONES_CAMBIADAS, onPosiciones);
  }, [cargar, siVisible]);

  useEffect(() => {
    if (!versionAjustes) return;
    void cargar(true);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [versionAjustes]);

  const filasBase = useMemo(
    () => datos?.basico_filas ?? datos?.filas ?? [],
    [datos],
  );
  const tarjetas = useMemo<Tarjeta[]>(() => {
    const lista: Tarjeta[] = [];
    for (const fila of filasBase) {
      const direccion = direccionDe(fila);
      if (!direccion) continue;
      const prob = leerProbExito(fila.Prob_1R);
      lista.push({
        fila,
        ticker: String(fila.Ticker ?? ""),
        direccion,
        desacelerando: esDesacelerando(fila),
        luz: luzDeSenal(prob),
        prob,
      });
    }
    return ordenarSenales(lista);
  }, [filasBase]);

  const sinSenal = filasBase.length - tarjetas.length;
  const posicionesBasico = useMemo(() => agruparPosiciones(datos?.posiciones_basico ?? []), [datos]);
  const accionesDe = (t: Pick<Tarjeta, "ticker" | "direccion">): AccionesSenal => ({
    posicion: posicionesBasico.find((p) => p.ticker === t.ticker && p.direccion === t.direccion) ?? null,
    contraria: posicionesBasico.find((p) => p.ticker === t.ticker && p.direccion !== t.direccion) ?? null,
    marco,
    onEntre: (o) => setConfirmar(o),
    onTerminar: (pos) => {
      terminarEntradaApi(pos.id)
        .then((r) => {
          setAviso({ color: "gray", texto: r.mensaje || `Entrada de ${pos.ticker} terminada.` });
          void cargar(true);
        })
        .catch((e: unknown) =>
          setAviso({ color: "red", texto: e instanceof Error ? e.message : "No se pudo terminar la entrada." }),
        );
    },
    onRegistrar: setRegistrar,
  });
  // Operaciones abiertas sin tarjeta de señal en su dirección: siguen visibles (señal neutral o intermitente).
  const posicionesSinSenal = posicionesBasico.filter(
    (p) => !tarjetas.some((t) => t.ticker === p.ticker && t.direccion === p.direccion),
  );
  const senalAhoraDe = (p: PosicionBasico): SenalAhora => {
    const contraria = tarjetas.find((t) => t.ticker === p.ticker && t.direccion !== p.direccion);
    if (contraria) return { tipo: "contraria", texto: texto(contraria.fila.Veredicto) };
    const fila = filasBase.find((f) => String(f.Ticker ?? "") === p.ticker);
    if (fila) {
      const v = texto(fila.Veredicto);
      return { tipo: "neutral", texto: v === "—" ? "sin señal" : v };
    }
    return { tipo: "fuera", texto: "" };
  };
  const tarjetaPosicion = (p: PosicionBasico) => (
    <TarjetaPosicionSinSenal key={`pos-${p.id}`} pos={p} a={accionesDe(p)} senal={senalAhoraDe(p)} />
  );
  // «Ver detalles» sigue la tarjeta actual: se actualiza con el auto-refresco y se cierra si la señal desaparece.
  const tarjetaDetalle = detalle ? tarjetas.find((t) => t.ticker === detalle) ?? null : null;
  const conPlan = datos?.gestion_riesgo_activa !== false;
  // Primero tus operaciones; después, las señales que no has tomado.
  const conOperacion = tarjetas.filter((t) => posicionesBasico.some((p) => p.ticker === t.ticker));
  const enContra = conOperacion.filter((t) => posicionesSinSenal.some((p) => p.ticker === t.ticker));
  const aFavor = conOperacion.filter((t) => !enContra.includes(t));
  const libres = tarjetas.filter((t) => !conOperacion.includes(t));
  const ocultas = Math.max(0, libres.length - SENALES_A_LA_VISTA);
  const aLaVista = verTodas ? libres : libres.slice(0, SENALES_A_LA_VISTA);
  const hayOperaciones = posicionesBasico.length > 0;
  const verdes = libres.filter((t) => t.luz === "verde" && !t.desacelerando).length;
  const proximaVela = datos?.modo_replay ? null : textoProximaVela(datos?.proxima_vela_ms, marco);
  const tarjetaSenal = (t: Tarjeta) => (
    <TarjetaSenal key={t.ticker} t={t} conPlan={conPlan} onDetalles={setDetalle} acciones={accionesDe(t)} />
  );

  // Primera carga o cambio de marco: no enseñar tarjetas viejas (de otro marco) mientras llegan las nuevas.
  if (cargando) {
    return (
      <Stack gap="md">
        <Title order={3}>🎯 ¿Qué hago ahora?</Title>
        <CargaGrande texto={`Cargando tus activos y señales del marco ${marco}…`} />
      </Stack>
    );
  }

  return (
    <Stack gap="md">
      <Group justify="space-between" align="baseline">
        <Title order={3}>🎯 ¿Qué hago ahora?</Title>
        <Group gap={6} align="center">
          {refrescando ? (
            <Tooltip label="Actualizando las señales…" withArrow>
              <Loader size="xs" />
            </Tooltip>
          ) : null}
          <Text size="sm" c="dimmed">
            Marco {marco} · {tarjetas.length} con señal · {sinSenal} sin señal
            (esperar)
          </Text>
        </Group>
      </Group>
      {error ? (
        <Alert color="red" variant="light">
          {error}
        </Alert>
      ) : null}
      {aviso ? (
        <Alert color={aviso.color} variant="light" withCloseButton onClose={() => setAviso(null)}>
          {aviso.texto}
        </Alert>
      ) : null}
      {datos && !datos.disponible ? (
        <Alert color="yellow" variant="light">
          {datos.motivo}
        </Alert>
      ) : null}
      {datos?.modo_replay ? (
        <Alert color="violet" variant="light">
          ⏪ Estás en Modo Replay: las señales son del momento elegido, no de
          ahora.
        </Alert>
      ) : null}
      {datos?.disponible && !conPlan ? (
        <Alert
          color="yellow"
          variant="light"
          title="Falta el plan de cada operación"
        >
          <Text size="sm">
            El cálculo de acciones, Stop y objetivo está apagado, así que las
            tarjetas solo dicen si la señal es buena.
          </Text>
          <Button
            size="xs"
            mt="xs"
            loading={activando}
            onClick={() => void activarPlan()}
          >
            Activar cálculo de acciones y Stop
          </Button>
        </Alert>
      ) : null}
      {datos?.limite_diario_alcanzado ? (
        <Alert
          color="red"
          variant="light"
          title="🛑 Has llegado a tu límite de hoy"
        >
          {(datos.limite_diario_motivos ?? []).join(" · ")}
          {(datos.limite_diario_motivos ?? []).length ? ". " : ""}
          Mejor no abrir más operaciones hoy.
        </Alert>
      ) : datos?.pausa_activa && datos.pausa_texto ? (
        <Alert color="yellow" variant="light" title="⏸️ Tómate una pausa">
          {datos.pausa_texto}. Después de varias pérdidas seguidas es fácil
          querer recuperar rápido: mejor esperar y volver con calma.
        </Alert>
      ) : null}
      {datos?.disponible && datos.en_horario_regular === false ? (
        <Alert color="gray" variant="light">
          🌙 Fuera del horario de mercado: las señales pueden cambiar en la
          apertura.
        </Alert>
      ) : null}
      {datos?.disponible ? (
        verdes > 0 ? (
          <Text size="sm">
            Hay <b>{verdes}</b>{" "}
            {verdes === 1 ? "buena oportunidad" : "buenas oportunidades"} ahora
            mismo.{" "}
            {hayOperaciones
              ? "Las tienes justo después de tus operaciones."
              : "Empieza por las de arriba."}
          </Text>
        ) : (
          <Text size="sm" c="dimmed">
            Ahora mismo no hay ninguna oportunidad{hayOperaciones ? " nueva" : ""} clara (🟢). Esperar también
            es una decisión.
            {proximaVela ? <> ⏱️ {proximaVela}</> : null}
          </Text>
        )
      ) : null}
      <SimpleGrid cols={{ base: 1, md: 2 }} spacing="md">
        {/* Primero las operaciones con la señal en contra, cada una con esa señal a su lado (una pareja por fila). */}
        {enContra.map((t) => (
          <Fragment key={t.ticker}>
            {posicionesSinSenal.filter((p) => p.ticker === t.ticker).map(tarjetaPosicion)}
            {tarjetaSenal(t)}
          </Fragment>
        ))}
        {posicionesSinSenal.filter((p) => !tarjetas.some((t) => t.ticker === p.ticker)).map(tarjetaPosicion)}
        {[...aFavor, ...aLaVista].map(tarjetaSenal)}
      </SimpleGrid>
      {ocultas > 0 ? (
        <Button variant="subtle" size="sm" aria-expanded={verTodas} onClick={() => setVerTodas((v) => !v)}>
          {verTodas ? "Ver menos" : ocultas === 1 ? "Ver la otra señal" : `Ver las otras ${ocultas} señales`}
        </Button>
      ) : null}
      <Text size="xs" c="dimmed">
        🟢 Buena oportunidad: gana a la larga (EV ≥ +0,10R) con fiabilidad media
        o mejor · 🟡 Dudosa: casi ni gana ni pierde, o hay pocas señales
        parecidas · 🔴 Mejor no: pierde a la larga (EV ≤ −0,10R). Análisis
        estadístico de señales pasadas; no es una recomendación de inversión.
      </Text>

      <ConfirmarEntrada
        objetivo={confirmar}
        datos={datos}
        marco={marco}
        onCerrar={() => setConfirmar(null)}
        onHecho={(msg) => {
          setConfirmar(null);
          setAviso({ color: "teal", texto: msg });
          void cargar(true);
        }}
      />

      <Modal
        opened={detalle != null && tarjetaDetalle != null}
        onClose={() => setDetalle(null)}
        title={tarjetaDetalle ? <CabeceraSenal t={tarjetaDetalle} /> : null}
        size="lg"
        styles={{ title: { flex: 1, marginRight: 12 } }}
      >
        {tarjetaDetalle ? (
          <Stack gap="xs">
            <CuerpoSenal t={tarjetaDetalle} conPlan={conPlan} detalle marco={marco} posicion={accionesDe(tarjetaDetalle).posicion} />
            <EstadoPosicion
              ticker={tarjetaDetalle.ticker}
              a={accionesDe(tarjetaDetalle)}
              antes={() => setDetalle(null)}
            />
            <Group justify="flex-end" gap="xs">
              <LineaEnCurso a={accionesDe(tarjetaDetalle)} antes={() => setDetalle(null)} />
              <Button
                size="xs"
                variant="subtle"
                onClick={() => {
                  setDetalle(null);
                  verEnGrafico(tarjetaDetalle.ticker);
                }}
              >
                📈 Ver en el gráfico
              </Button>
              <BotonEntrar
                t={tarjetaDetalle}
                conPlan={conPlan}
                a={accionesDe(tarjetaDetalle)}
                antes={() => setDetalle(null)}
              />
            </Group>
          </Stack>
        ) : null}
      </Modal>

      <Modal
        opened={registrar != null}
        onClose={() => setRegistrar(null)}
        title="📝 Registrar operación"
        size="lg"
      >
        {registrar && datos ? (
          <PosicionRapida
            key={registrar}
            tickerInicial={registrar}
            filas={datos.filas}
            gestionRiesgoActiva={datos.gestion_riesgo_activa ?? true}
            permitirFraccionadas={datos.permitir_fraccionadas ?? false}
            capitalCuenta={datos.capital_cuenta ?? 25000}
            exposicionMaxPct={datos.exposicion_max_pct ?? 50}
            capitalDisponible={datos.capital_disponible ?? null}
            enHorarioRegular={datos.en_horario_regular ?? true}
            motivoHorario={datos.motivo_horario ?? ""}
            limiteDiarioAlcanzado={datos.limite_diario_alcanzado ?? false}
            limiteDiarioMotivos={datos.limite_diario_motivos ?? []}
            modoReplay={datos.modo_replay ?? false}
            replayOperacionesFicticias={
              datos.replay_operaciones_ficticias ?? false
            }
            replayTsIso={datos.replay_ts_iso ?? ""}
            onRegistrada={() => {
              setRegistrar(null);
              void cargar(true);
            }}
          />
        ) : null}
      </Modal>
    </Stack>
  );
}
