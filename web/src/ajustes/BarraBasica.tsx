import { useCallback, useEffect, useRef, useState, type ReactNode } from 'react';
import {
  Alert,
  Button,
  Divider,
  Group,
  Loader,
  NumberInput,
  SegmentedControl,
  Select,
  Stack,
  Switch,
  TagsInput,
  Text,
  Title,
} from '@mantine/core';
import {
  guardarAjustes,
  obtenerAvanzados,
  obtenerConfig,
  obtenerNotificacionesAjustes,
} from '../api/cliente';
import type { CambiosAjustes, NotificacionesAjustesResponse } from '../api/tipos';
import { useMarcoGlobal } from '../marco/useMarcoGlobal';
import { useModoInterfaz } from '../modo/useModoInterfaz';
import { leerCompartidos } from './campos';
import { mercadoEnHorario } from './horarioMercado';
import { avisarRecargaSenales } from '../basico/recargaSenales';
import { useHayCapaBloqueo } from '../util/useHayCapaBloqueo';
import { iniciarBloqueoUi, terminarAlCalmarse } from '../util/bloqueoUi';
import { DESCRIPCION_ESTILO, detectarEstilo, estiloParaMarco, resumenEstilo, type Estilo } from './estilos';

/**
 * ⚙️ Ajustes del modo básico: 4 preguntas (activos, dinero, cómo operas y avisos).
 * Guarda en los mismos sitios que el modo avanzado; lo que no aparece aquí sigue con sus valores guardados.
 */

type TipoTrading = 'day' | 'swing';

// Day trading: entrar y salir el mismo día · Swing: mantener días o semanas.
const MARCOS_TIPO: Record<TipoTrading, { value: string; label: string }[]> = {
  day: [
    { value: '5m', label: '⚡ Rápido (5m)' },
    { value: '15m', label: '🕒 Intradía (15m)' },
    { value: '1h', label: '📅 Varias horas (1h)' },
  ],
  swing: [
    { value: '4h', label: '🌙 Días (4h)' },
    { value: '1D', label: '📆 Semanas (1D)' },
    { value: '1W', label: '🗓️ Meses (1W)' },
  ],
};
// Marco al pasar de un tipo a otro.
const MARCO_INICIAL: Record<TipoTrading, string> = { day: '15m', swing: '1D' };
const AYUDA_TIPO: Record<TipoTrading, string> = {
  day: 'Abres y cierras la operación el mismo día. Más señales; hay que mirar el mercado a menudo.',
  swing: 'Mantienes la operación días o semanas (pasa noches abierta). Pocas señales; basta mirar una vez al día.',
};

const TIPOS: { value: string; label: string }[] = [
  { value: 'Solo COMPRA', label: 'Compras' },
  { value: 'Solo VENTA', label: 'Ventas' },
  { value: 'Ambas', label: 'Ambas' },
];

type Seccion = 'activos' | 'dinero' | 'estilo' | 'avisos';

const OPCIONES_OPS_DIA = [
  { value: '0', label: 'Sin tope' },
  { value: '3', label: '3 operaciones' },
  { value: '5', label: '5 operaciones' },
  { value: '8', label: '8 operaciones' },
  { value: '10', label: '10 operaciones' },
];
const OPCIONES_PAUSA = [
  { value: '0', label: 'No' },
  { value: '2', label: 'Tras 2 pérdidas' },
  { value: '3', label: 'Tras 3 pérdidas' },
];

/** Añade el valor guardado si no está en la lista (p. ej. uno elegido en el modo avanzado). */
function opcionesConActual(
  base: { value: string; label: string }[],
  actual: number,
  etiqueta: (n: number) => string,
): { value: string; label: string }[] {
  if (base.some((o) => o.value === String(actual))) return base;
  return [...base, { value: String(actual), label: etiqueta(actual) }].sort((a, b) => Number(a.value) - Number(b.value));
}

function Bloque({
  titulo,
  ayuda,
  children,
  bloqueado = false,
}: {
  titulo: string;
  ayuda: string;
  children: ReactNode;
  /** Atenuado y sin clics (sus controles además están deshabilitados) mientras una capa de carga bloquea. */
  bloqueado?: boolean;
}) {
  return (
    <Stack
      gap={6}
      aria-disabled={bloqueado || undefined}
      style={bloqueado ? { opacity: 0.45, pointerEvents: 'none', cursor: 'not-allowed', transition: 'opacity 120ms' } : { transition: 'opacity 120ms' }}
    >
      <Title order={5}>{titulo}</Title>
      <Text size="xs" c="dimmed">
        {ayuda}
      </Text>
      {children}
    </Stack>
  );
}

export function BarraBasica({ onGuardado }: { onGuardado?: () => void }) {
  const { marco, cambiar: cambiarMarco } = useMarcoGlobal();
  const { cambiar: cambiarModo } = useModoInterfaz();
  // Mientras se descargan velas no se cambia de modo (igual que el selector de la cabecera).
  // Con una capa de carga que bloquea la interfaz (cambio de modo, marco, estilo, velas…) no se cambia nada aquí.
  const hayCapaBloqueo = useHayCapaBloqueo();
  const [cargando, setCargando] = useState(true);
  const [error, setError] = useState<string | null>(null);
  // Resultado del último guardado, mostrado dentro de su sección (arriba del todo empujaría el contenido y
  // movería lo que estás viendo al guardar algo de más abajo, como los avisos).
  const [aviso, setAviso] = useState<{ seccion: Seccion; texto: string; error?: boolean } | null>(null);
  const [guardando, setGuardando] = useState(false);

  const [tickers, setTickers] = useState<string[]>([]);
  const [tickersOrig, setTickersOrig] = useState<string[]>([]);
  const [capital, setCapital] = useState<number>(25000);
  const [riesgo, setRiesgo] = useState<number>(0.5);
  const [dineroOrig, setDineroOrig] = useState<[number, number]>([25000, 0.5]);
  const [gestionActiva, setGestionActiva] = useState(true);
  // Disciplina: tope de operaciones al día y pausa tras pérdidas seguidas (se guardan al elegir).
  const [opsDia, setOpsDia] = useState(0);
  const [pausaN, setPausaN] = useState(0);
  const [pausaMin, setPausaMin] = useState(30);
  const [escalonarConProb, setEscalonarConProb] = useState(true);
  const [salidaEscalonada, setSalidaEscalonada] = useState(true);
  const [estiloActual, setEstiloActual] = useState<Estilo | 'Personalizado'>('Personalizado');
  // El estilo guardado es de la versión anterior (igual en todos los marcos): se avisa para actualizarlo.
  const [estiloAnterior, setEstiloAnterior] = useState(false);
  const [notif, setNotif] = useState<NotificacionesAjustesResponse | null>(null);
  const [horarioExtendido, setHorarioExtendido] = useState(false);
  // Se vuelve a mirar el reloj cada 30 s para que el aviso de «mercado cerrado» aparezca o se quite solo.
  const [reloj, setReloj] = useState(() => Date.now());

  // Lo que se está editando sin guardar: al recargar (tras guardar otra sección o cambiar de marco) no se pisa.
  const edicion = useRef({ tickers, tickersOrig, capital, riesgo, dineroOrig });
  edicion.current = { tickers, tickersOrig, capital, riesgo, dineroOrig };
  // Solo vale la respuesta de la última lectura (si cambias de marco rápido, la anterior se descarta).
  const lectura = useRef(0);

  const cargar = useCallback(async () => {
    const id = ++lectura.current;
    try {
      const [cfg, av, nt] = await Promise.all([obtenerConfig(), obtenerAvanzados(marco), obtenerNotificacionesAjustes(marco)]);
      if (id !== lectura.current) return;
      const comp = leerCompartidos(cfg.config ?? {});
      const tks = (comp.tickers as string[]) ?? [];
      const ed = edicion.current;
      const tickersSinGuardar = JSON.stringify(ed.tickers) !== JSON.stringify(ed.tickersOrig);
      if (!tickersSinGuardar) setTickers(tks);
      setTickersOrig(tks);
      const cap = Number(comp.capital) || 25000;
      const rp = Number(comp.riesgo_pct) || 0.5;
      const dineroSinGuardar = ed.capital !== ed.dineroOrig[0] || ed.riesgo !== ed.dineroOrig[1];
      if (!dineroSinGuardar) {
        setCapital(cap);
        setRiesgo(rp);
      }
      setDineroOrig([cap, rp]);
      setGestionActiva(comp.gestion_riesgo_activa !== false);
      setOpsDia(Math.max(0, Number(comp.limite_operaciones_dia) || 0));
      setPausaN(Math.max(0, Number(comp.pausa_perdidas_seguidas) || 0));
      setPausaMin(Math.max(5, Number(comp.pausa_minutos) || 30));
      setEscalonarConProb(comp.escalonar_con_probabilidad !== false);
      setSalidaEscalonada(comp.salida_escalonada !== false);
      setHorarioExtendido(comp.horario_extendido === true);
      const det = detectarEstilo(av.valores, marco);
      setEstiloActual(det.estilo);
      setEstiloAnterior(det.anterior);
      setNotif(nt);
      setError(null);
    } catch (e) {
      if (id === lectura.current) setError(e instanceof Error ? e.message : 'No se pudieron leer los ajustes.');
    } finally {
      if (id === lectura.current) setCargando(false);
    }
  }, [marco]);

  useEffect(() => {
    const id = window.setInterval(() => setReloj(Date.now()), 30_000);
    return () => window.clearInterval(id);
  }, []);

  useEffect(() => {
    void cargar();
    const onCfg = () => void cargar();
    window.addEventListener('warren:config-actualizada', onCfg);
    return () => window.removeEventListener('warren:config-actualizada', onCfg);
  }, [cargar]);

  const guardar = async (seccion: Seccion, cambios: CambiosAjustes, ok: string, alGuardar?: () => void) => {
    setGuardando(true);
    setAviso(null);
    try {
      await guardarAjustes(cambios);
      // Lo guardado pasa a ser el valor «original» antes de recargar, para no tomarlo por un cambio pendiente.
      alGuardar?.();
      setError(null);
      setAviso({ seccion, texto: ok });
      onGuardado?.();
      window.dispatchEvent(new CustomEvent('warren:config-actualizada'));
    } catch (e) {
      setAviso({ seccion, texto: e instanceof Error ? e.message : 'No se pudo guardar.', error: true });
    } finally {
      setGuardando(false);
    }
  };

  const mensaje = (seccion: Seccion) =>
    aviso?.seccion === seccion ? (
      <Alert color={aviso.error ? 'red' : 'teal'} variant="light" py={6} withCloseButton onClose={() => setAviso(null)}>
        {aviso.texto}
      </Alert>
    ) : null;

  if (cargando) return <Loader size="sm" my="md" />;

  const gen = notif?.generales ?? {};
  const mv = notif?.marco_valores ?? {};
  const vigilados = Array.isArray(gen.ntfy_marcos_vigilados) ? (gen.ntfy_marcos_vigilados as string[]) : [];
  const avisosOn = gen.ntfy_activo !== false && vigilados.includes(marco) && mv.ntfy_alertar_senales === true;
  const tipo = String(mv.ntfy_tipo_senal ?? 'Ambas');
  const movil = gen.ntfy_movil_senales === true;
  const alcance = String(mv.ntfy_alcance ?? 'General');
  const tickersCambiados = JSON.stringify(tickers) !== JSON.stringify(tickersOrig);
  const dineroCambiado = capital !== dineroOrig[0] || riesgo !== dineroOrig[1];
  const tipoTrading: TipoTrading = MARCOS_TIPO.swing.some((m) => m.value === marco) ? 'swing' : 'day';

  return (
    <Stack gap="lg">
      <Text size="sm" c="dimmed">
        Modo básico: lo esencial. El estilo que elijas aquí no toca los filtros del modo avanzado: cada modo
        guarda el suyo. Tus activos, el marco temporal, tu dinero, los avisos y lo que no aparece aquí (métodos
        de Stop, otros filtros…) son comunes a los dos.
      </Text>
      {error ? (
        <Alert color="red" variant="light">
          {error}
        </Alert>
      ) : null}

      <Bloque titulo="1. Tus activos" ayuda="Las acciones que la app vigila. Escribe un ticker (p. ej. AAPL) y pulsa Enter. Es la misma lista que «📡 Activos en Radar» del modo avanzado: cambiarla aquí la cambia allí.">
        <TagsInput
          value={tickers}
          onChange={(v) => setTickers(Array.from(new Set(v.map((t) => t.trim().toUpperCase()).filter(Boolean))))}
          splitChars={[',', ' ']}
          placeholder="AAPL"
          clearable
          aria-label="Tus activos"
        />
        {tickersCambiados ? (
          <Group gap="xs">
            <Button
              size="xs"
              loading={guardando}
              disabled={tickers.length === 0}
              onClick={() => void guardar('activos', { compartidos: { tickers } }, 'Activos guardados.', () => setTickersOrig(tickers))}
            >
              Guardar activos
            </Button>
            <Button size="xs" variant="subtle" onClick={() => setTickers(tickersOrig)}>
              Deshacer
            </Button>
          </Group>
        ) : null}
        {mensaje('activos')}
      </Bloque>

      <Divider />

      <Bloque
        titulo="2. Tu dinero"
        ayuda="Con esto la app calcula cuántas acciones comprar para que, si sale mal, solo pierdas el % que elijas. Son los mismos valores que «💼 Gestión de Riesgo» del modo avanzado: cambiarlos aquí los cambia allí."
      >
        {!gestionActiva ? (
          <Alert color="yellow" variant="light" p="xs">
            <Text size="xs">El cálculo de acciones y Stop está apagado en modo avanzado.</Text>
            <Button
              size="compact-xs"
              mt={6}
              onClick={() => void guardar('dinero', { compartidos: { gestion_riesgo_activa: true } }, 'Cálculo de acciones activado.')}
            >
              Activarlo
            </Button>
          </Alert>
        ) : null}
        <Group grow>
          <NumberInput
            label="Capital de tu cuenta ($)"
            value={capital}
            min={500}
            max={5_000_000}
            step={500}
            thousandSeparator=","
            onChange={(v) => setCapital(Number(v) || 0)}
          />
          <NumberInput
            label="Arriesgo por operación (%)"
            description="Recomendado: 0,5 % – 1 %"
            value={riesgo}
            min={0.1}
            max={15}
            step={0.1}
            decimalScale={2}
            onChange={(v) => setRiesgo(Number(v) || 0)}
          />
        </Group>
        {dineroCambiado ? (
          <Group gap="xs">
            <Button
              size="xs"
              loading={guardando}
              onClick={() =>
                void guardar('dinero', { compartidos: { capital, riesgo_pct: riesgo } }, 'Capital y riesgo guardados.', () =>
                  setDineroOrig([capital, riesgo]),
                )
              }
            >
              Guardar
            </Button>
            <Button
              size="xs"
              variant="subtle"
              onClick={() => {
                setCapital(dineroOrig[0]);
                setRiesgo(dineroOrig[1]);
              }}
            >
              Deshacer
            </Button>
          </Group>
        ) : null}
        <Group grow align="flex-start">
          <Select
            label="Máximo de operaciones al día"
            description="Para no sobreoperar"
            data={opcionesConActual(OPCIONES_OPS_DIA, opsDia, (n) => `${n} operaciones`)}
            value={String(opsDia)}
            allowDeselect={false}
            disabled={guardando}
            onChange={(v) => {
              if (v == null) return;
              const n = Number(v);
              setOpsDia(n);
              void guardar(
                'dinero',
                { compartidos: { limite_operaciones_dia: n } },
                n > 0 ? `Tope de ${n} operaciones al día guardado.` : 'Sin tope de operaciones al día.',
              );
            }}
          />
          <Select
            label="Pausa tras pérdidas seguidas"
            description={pausaN > 0 ? `Pausa de ${pausaMin} min desde la última pérdida` : 'Te avisa para parar un rato'}
            data={opcionesConActual(OPCIONES_PAUSA, pausaN, (n) => `Tras ${n} pérdidas`)}
            value={String(pausaN)}
            allowDeselect={false}
            disabled={guardando}
            onChange={(v) => {
              if (v == null) return;
              const n = Number(v);
              setPausaN(n);
              void guardar(
                'dinero',
                { compartidos: { pausa_perdidas_seguidas: n } },
                n > 0 ? `Pausa tras ${n} pérdidas seguidas guardada.` : 'Pausa tras pérdidas desactivada.',
              );
            }}
          />
        </Group>
        <Switch
          label="Contar la probabilidad al decidir cómo entrar"
          description="Si la probabilidad es baja o aún no está calculada, te sugiere entrar en partes. Apágalo para que solo cuente el gráfico."
          checked={escalonarConProb}
          disabled={guardando}
          onChange={(e) => {
            const v = e.currentTarget.checked;
            setEscalonarConProb(v);
            void guardar(
              'dinero',
              { compartidos: { escalonar_con_probabilidad: v } },
              v ? 'La probabilidad cuenta al decidir cómo entrar.' : 'La probabilidad ya no cuenta al decidir cómo entrar.',
            );
          }}
        />
        <Switch
          label="Sugerirme cómo salir por partes"
          description="Al llegar a +1R, vender una parte y subir el Stop a tu precio de entrada: así la operación ya no puede acabar en pérdida."
          checked={salidaEscalonada}
          disabled={guardando}
          onChange={(e) => {
            const v = e.currentTarget.checked;
            setSalidaEscalonada(v);
            void guardar(
              'dinero',
              { compartidos: { salida_escalonada: v } },
              v ? 'Te sugeriré cómo salir por partes.' : 'Ya no te sugeriré salir por partes.',
            );
          }}
        />
        {mensaje('dinero')}
      </Bloque>

      <Divider />

      <Bloque bloqueado={hayCapaBloqueo} titulo="3. Cómo operas" ayuda="Cuánto tiempo mantienes una operación, cada cuánto miras el mercado y cuántas señales quieres.">
        <SegmentedControl
          fullWidth
          size="xs"
          value={tipoTrading}
          onChange={(v) => {
            const t = v as TipoTrading;
            if (t !== tipoTrading) cambiarMarco(MARCO_INICIAL[t]);
          }}
          data={[
            { value: 'day', label: '☀️ Day trading' },
            { value: 'swing', label: '🌙 Swing trading' },
          ]}
          aria-label="Tipo de trading"
          disabled={hayCapaBloqueo}
        />
        <Text size="xs" c="dimmed">
          {AYUDA_TIPO[tipoTrading]}
        </Text>
        <SegmentedControl
          fullWidth
          size="xs"
          value={marco}
          onChange={(m) => cambiarMarco(m)}
          data={MARCOS_TIPO[tipoTrading]}
          aria-label="Marco temporal"
          disabled={hayCapaBloqueo}
        />
        <SegmentedControl
          fullWidth
          size="xs"
          value={estiloActual === 'Personalizado' ? '' : estiloActual}
          onChange={(v) => {
            const e = v as Estilo;
            setEstiloActual(e);
            setEstiloAnterior(false);
            // Capa con spinner (y selectores de la cabecera bloqueados) hasta que las pantallas recargan sus
            // señales con el estilo nuevo; «🎯 ¿Qué hago ahora?» no enseña las tarjetas del estilo anterior.
            const finBloqueo = iniciarBloqueoUi(`🎚️ Aplicando el estilo «${e}»…`);
            void guardar('estilo',
              { avanzados: estiloParaMarco(e, marco), marco_avanzados: marco },
              `Estilo «${e}» aplicado en ${marco}.`,
              avisarRecargaSenales,
            ).finally(() => terminarAlCalmarse(finBloqueo));
          }}
          data={['Prudente', 'Equilibrado', 'Agresivo']}
          disabled={hayCapaBloqueo}
          aria-label="Estilo"
        />
        <Text size="xs" c="dimmed">
          {estiloActual === 'Personalizado'
            ? `Personalizado: los ajustes técnicos de ${marco} se cambiaron a mano. Elige un estilo para volver a valores conocidos.`
            : DESCRIPCION_ESTILO[estiloActual]}
        </Text>
        {estiloActual !== 'Personalizado' ? (
          <Text size="xs" c="dimmed">
            {resumenEstilo(estiloActual, marco)}
          </Text>
        ) : null}
        {estiloActual !== 'Personalizado' && estiloAnterior ? (
          <Alert color="blue" variant="light" p="xs">
            <Group justify="space-between" gap="xs" wrap="nowrap">
              <Text size="xs">
                Hay una versión de «{estiloActual}» ajustada a {marco}. Tus ajustes de este marco son de la versión
                anterior (igual en todos los marcos).
              </Text>
              <Button
                size="compact-xs"
                variant="light"
                disabled={hayCapaBloqueo}
                onClick={() => {
                  const e = estiloActual;
                  setEstiloAnterior(false);
                  // Capa con spinner (y selectores de la cabecera bloqueados) hasta que las pantallas recargan sus
                  // señales con el estilo nuevo; «🎯 ¿Qué hago ahora?» no enseña las tarjetas del estilo anterior.
                  const finBloqueo = iniciarBloqueoUi(`🎚️ Actualizando el estilo «${e}»…`);
                  void guardar('estilo',
                    { avanzados: estiloParaMarco(e, marco), marco_avanzados: marco },
                    `Estilo «${e}» actualizado para ${marco}.`,
                    avisarRecargaSenales,
                  ).finally(() => terminarAlCalmarse(finBloqueo));
                }}
              >
                Actualizar
              </Button>
            </Group>
          </Alert>
        ) : null}
        {mensaje('estilo')}
      </Bloque>

      <Divider />

      <Bloque
        bloqueado={hayCapaBloqueo}
        titulo="4. Avisos"
        ayuda={`Te avisamos cuando aparezca una señal nueva en ${marco}. Son los mismos avisos que «🔔 Notificaciones» del modo avanzado: cambiarlos aquí los cambia allí.`}
      >
        <Switch
          checked={avisosOn}
          disabled={guardando || hayCapaBloqueo}
          label={`Avisarme de señales en ${marco}`}
          onChange={(e) => {
            const on = e.currentTarget.checked;
            void guardar('avisos',
              on
                ? {
                    compartidos: {
                      ntfy_activo: true,
                      browser_notif_senales: true,
                      ntfy_marcos_vigilados: Array.from(new Set([...vigilados, marco])),
                    },
                    notificaciones: { ntfy_alertar_senales: true },
                    marco_notificaciones: marco,
                  }
                : { notificaciones: { ntfy_alertar_senales: false }, marco_notificaciones: marco },
              on ? `Avisos de ${marco} activados.` : `Avisos de ${marco} apagados.`,
            );
          }}
        />
        {avisosOn && !mercadoEnHorario(horarioExtendido, new Date(reloj)) ? (
          <Alert color="blue" variant="light" py={6}>
            🌙 El mercado está cerrado ahora: no llegará ningún aviso ni resumen hasta que abra, a las{' '}
            {horarioExtendido ? '04:00 NY (horario extendido)' : '09:30 NY'}, de lunes a viernes. Entonces te llegará
            primero un resumen con las señales vigentes (si las hay) y después cada señal nueva.
            {horarioExtendido ? null : (
              <>
                {' '}
                Si quieres avisos también antes y después de la sesión (04:00–20:05 NY), activa «🌙 Incluir Horario
                Extendido» en ⚙️ Configuración del modo avanzado.
              </>
            )}
          </Alert>
        ) : null}
        {avisosOn ? (
          <>
            <SegmentedControl
              fullWidth
              size="xs"
              value={TIPOS.some((t) => t.value === tipo) ? tipo : 'Ambas'}
              disabled={guardando || hayCapaBloqueo}
              onChange={(v) =>
                void guardar('avisos',
                  { notificaciones: { ntfy_tipo_senal: v }, marco_notificaciones: marco },
                  'Tipo de aviso guardado.',
                )
              }
              data={TIPOS}
              aria-label="Tipo de señales"
            />
            {alcance !== 'General' ? (
              <Text size="xs" c="orange">
                Solo se avisa de {alcance === 'Solo favoritos' ? 'tus favoritos' : 'algunos activos'} (elegido en modo avanzado).
              </Text>
            ) : null}
            <Switch
              checked={movil}
              disabled={guardando || hayCapaBloqueo || !notif?.ntfy_tema_configurado}
              label="También en el móvil (ntfy)"
              description={notif?.ntfy_tema_configurado ? undefined : 'Primero configura tu topic de ntfy en modo avanzado.'}
              onChange={(e) =>
                void guardar('avisos',
                  { compartidos: { ntfy_movil_senales: e.currentTarget.checked } },
                  e.currentTarget.checked ? 'Avisos al móvil activados.' : 'Avisos al móvil apagados.',
                )
              }
            />
          </>
        ) : null}
        {mensaje('avisos')}
      </Bloque>

      <Divider />
      <Button variant="subtle" disabled={hayCapaBloqueo} onClick={() => cambiarModo('Avanzado')}>
        🧠 Pasar a modo avanzado
      </Button>
    </Stack>
  );
}
