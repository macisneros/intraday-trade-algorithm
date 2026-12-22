import { useCallback, useEffect, useMemo, useRef, useState } from "react";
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
import { guardarAjustes, obtenerRadar } from "../api/cliente";
import { useModoInterfaz } from "../modo/useModoInterfaz";
import { EVENTO_RECARGA_SENALES } from "./recargaSenales";
import { CargaGrande } from "./CargaGrande";
import type { FilaRadar, RadarResponse } from "../api/tipos";
import { useEventosWs } from "../api/useEventosWs";
import { useMarcoGlobal } from "../marco/useMarcoGlobal";
import { PosicionRapida } from "../radar/PosicionRapida";
import {
  direccionDe,
  esDesacelerando,
  explicarLuz,
  fuerzaSenal,
  leerProbExito,
  luzDeSenal,
  dinero,
  texto,
  textoEv,
  TEXTO_LUZ,
  type Luz,
} from "./semaforo";

const REFRESCO_MS = 60_000;
const ORDEN_LUZ: Record<Luz, number> = { verde: 0, amarillo: 1, rojo: 2 };
const COLOR_LUZ: Record<Luz, string> = {
  verde: "teal",
  amarillo: "yellow",
  rojo: "red",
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
}

interface PlanEntrada {
  partes: number;
  motivos: string[];
  tramos: TramoEntrada[];
  riesgo_max_usd: number;
  stop?: number;
  salida?: PlanSalida | null;
}

function leerPlanEntrada(valor: unknown): PlanEntrada | null {
  if (!valor || typeof valor !== "object") return null;
  const plan = valor as Partial<PlanEntrada>;
  return Array.isArray(plan.tramos) && plan.tramos.length > 0
    ? (plan as PlanEntrada)
    : null;
}

function accionesTexto(n: number): string {
  return Number.isInteger(n) ? String(n) : n.toFixed(n >= 1 ? 2 : 4);
}

/** «Cómo entrar»: todo de una vez o en 2–3 partes, con el porqué. */
function ComoEntrar({ plan }: { plan: PlanEntrada }) {
  const titulo =
    plan.partes === 1 ? "Entra con todo de una vez" : `Entra en ${plan.partes} partes`;
  return (
    <Card withBorder radius="sm" padding="xs" bg="dark.6">
      <Stack gap={4}>
        <Tooltip
          label="Regla orientativa: si la señal no tiene motivos de cautela, todo de una vez; con 1 motivo, 2 partes; con 2 o más, 3 partes. El Stop y el total de acciones no cambian, así que nunca arriesgas más de lo previsto."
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
            <b>{accionesTexto(t.acciones)} acciones</b> ({t.pct}%) · {t.cuando}
          </Text>
        ))}
        <Text size="xs">
          {plan.stop != null ? (
            <>
              Stop <b>{dinero(plan.stop)}</b>
              {plan.partes > 1 ? " para todas las partes" : ""} ·{" "}
            </>
          ) : null}
          Pérdida máxima <b>{dinero(plan.riesgo_max_usd)}</b>
          {plan.partes > 1 ? " si entran todas" : ""}
        </Text>
        {plan.motivos.length > 0 ? (
          <Text size="xs" c="dimmed">
            Por qué escalonar: {plan.motivos.join(", ")}.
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
        {plan.salida && plan.salida.tramos?.length ? <ComoSalir salida={plan.salida} /> : null}
      </Stack>
    </Card>
  );
}

/** «Cómo salir»: todo en el objetivo o por partes, subiendo el Stop a breakeven al llegar a +1R. */
function ComoSalir({ salida }: { salida: PlanSalida }) {
  const titulo =
    salida.partes === 1 ? "todo en el objetivo" : `en ${salida.partes} partes`;
  return (
    <Stack gap={4} mt={4}>
      <Tooltip
        label="Regla orientativa: con un objetivo pequeño sales de golpe; si es de +1.5R o más, vendes una parte en +1R y subes el Stop a breakeven, así la operación ya no puede acabar en pérdida. Las cantidades son sobre el total de acciones."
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
          <b>{accionesTexto(t.acciones)} acciones</b> ({t.pct}%) · {t.cuando} en{" "}
          <b>{dinero(t.precio)}</b>
          {t.stop_despues != null ? (
            <>
              {" "}
              → {t.stop_despues_texto}: <b>{dinero(t.stop_despues)}</b>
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
function CuerpoSenal({
  t,
  conPlan,
  detalle,
}: {
  t: Tarjeta;
  conPlan: boolean;
  detalle: boolean;
}) {
  const f = t.fila;
  const espacio = String(f.Espacio ?? "");
  const obstaculoCerca = /cerca/i.test(espacio);
  const planEntrada = conPlan && detalle ? leerPlanEntrada(f.Entrada_Plan) : null;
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
      valor={dinero(f.SL)}
      ayuda="Si el precio llega aquí, cierras con la pérdida prevista. No lo muevas en contra."
    />
  );
  const datoObjetivo = (
    <Dato
      etiqueta="Objetivo (salir ganando)"
      valor={dinero(f.TP)}
      ayuda="Precio donde recoges la ganancia prevista."
    />
  );
  const datoAcciones = (
    <Dato
      etiqueta="Acciones"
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
        {detalle ? (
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
                  etiqueta="Riesgo por acción"
                  valor={dinero(f.R)}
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
        {planEntrada ? <ComoEntrar plan={planEntrada} /> : null}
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

function TarjetaSenal({
  t,
  conPlan,
  onRegistrar,
  onDetalles,
}: {
  t: Tarjeta;
  conPlan: boolean;
  onRegistrar: (ticker: string) => void;
  onDetalles: (ticker: string) => void;
}) {
  return (
    <Card
      withBorder
      radius="md"
      padding="md"
      style={{ borderColor: `var(--mantine-color-${COLOR_LUZ[t.luz]}-7)` }}
    >
      <Stack gap="xs">
        <CabeceraSenal t={t} />
        <CuerpoSenal t={t} conPlan={conPlan} detalle={false} />
        <Group justify="flex-end">
          <Tooltip
            label="Abre la señal completa, con «Cómo entrar» (todo de una vez o por partes) y «Cómo salir»."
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
          <Button size="xs" variant="light" onClick={() => onRegistrar(t.ticker)}>
            📝 Registrar operación
          </Button>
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

  const cargar = useCallback(
    async (silencioso = false) => {
      abortRef.current?.abort();
      const ctrl = new AbortController();
      abortRef.current = ctrl;
      if (!silencioso) setCargando(true);
      else setRefrescando(true);
      try {
        const r = await obtenerRadar(marco, ctrl.signal, { sinHeatmaps: true });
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
          setCargando(false);
          setRefrescando(false);
        }
      }
    },
    [marco],
  );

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

  useEffect(() => {
    if (!autoRefresh) return;
    const id = window.setInterval(() => void cargar(true), REFRESCO_MS);
    return () => window.clearInterval(id);
  }, [cargar, autoRefresh]);

  useEventosWs({
    onCuadroActualizado: () => {
      if (autoRefresh) void cargar(true);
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
    return lista.sort(
      (a, b) =>
        Number(a.desacelerando) - Number(b.desacelerando) ||
        ORDEN_LUZ[a.luz] - ORDEN_LUZ[b.luz] ||
        (b.prob.ev ?? -9) - (a.prob.ev ?? -9),
    );
  }, [filasBase]);

  const sinSenal = filasBase.length - tarjetas.length;
  // «Ver detalles» sigue la tarjeta actual: se actualiza con el auto-refresco y se cierra si la señal desaparece.
  const tarjetaDetalle = detalle ? tarjetas.find((t) => t.ticker === detalle) ?? null : null;
  const conPlan = datos?.gestion_riesgo_activa !== false;
  const verdes = tarjetas.filter(
    (t) => t.luz === "verde" && !t.desacelerando,
  ).length;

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
            mismo. Empieza por las de arriba.
          </Text>
        ) : (
          <Text size="sm" c="dimmed">
            Ahora mismo no hay ninguna oportunidad clara (🟢). Esperar también
            es una decisión.
          </Text>
        )
      ) : null}
      <SimpleGrid cols={{ base: 1, md: 2 }} spacing="md">
        {tarjetas.map((t) => (
          <TarjetaSenal
            key={t.ticker}
            t={t}
            conPlan={conPlan}
            onRegistrar={setRegistrar}
            onDetalles={setDetalle}
          />
        ))}
      </SimpleGrid>
      <Text size="xs" c="dimmed">
        🟢 Buena oportunidad: gana a la larga (EV ≥ +0,10R) con fiabilidad media
        o mejor · 🟡 Dudosa: casi ni gana ni pierde, o hay pocas señales
        parecidas · 🔴 Mejor no: pierde a la larga (EV ≤ −0,10R). Análisis
        estadístico de señales pasadas; no es una recomendación de inversión.
      </Text>

      <Modal
        opened={detalle != null && tarjetaDetalle != null}
        onClose={() => setDetalle(null)}
        title={tarjetaDetalle ? <CabeceraSenal t={tarjetaDetalle} /> : null}
        size="lg"
        styles={{ title: { flex: 1, marginRight: 12 } }}
      >
        {tarjetaDetalle ? (
          <Stack gap="xs">
            <CuerpoSenal t={tarjetaDetalle} conPlan={conPlan} detalle />
            <Group justify="flex-end">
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
              <Button
                size="xs"
                variant="light"
                onClick={() => {
                  setDetalle(null);
                  setRegistrar(tarjetaDetalle.ticker);
                }}
              >
                📝 Registrar operación
              </Button>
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
