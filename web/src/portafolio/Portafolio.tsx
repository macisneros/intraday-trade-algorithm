import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  Accordion,
  Alert,
  Button,
  Group,
  Input,
  Loader,
  MultiSelect,
  Paper,
  SegmentedControl,
  Select,
  Stack,
  Switch,
  Text,
  Title,
  Tooltip,
} from '@mantine/core';
import { obtenerPortafolio } from '../api/cliente';
import type { CapturaPortafolio, FilaRadar, ParametrosOptimizar, ParametrosPortafolio, PortafolioResponse } from '../api/tipos';
import { useEventosWs } from '../api/useEventosWs';
import { useMarcoGlobal } from '../marco/useMarcoGlobal';
import { renderAyuda } from '../radar/AyudaMarkdown';
import { ActivosAMano, ExcluirActivos } from './ActivosAMano';
import { CandidatosPortafolio } from './CandidatosPortafolio';
import { cantidadesDe, INDICES, leerCantidades, radarDe } from './cantidades';
import { CantidadPorSector } from './CantidadPorSector';
import { CapturasPortafolio } from './CapturasPortafolio';
import { CargarConfiguracion } from './CargarConfiguracion';
import { CompararMetodos } from './CompararMetodos';
import { AYUDA_CRITERIO, criterioDe, gruposCriterio, leerCriterios, porQueNo } from './criterios';
import { guardarPrefs, leerPrefs, prefsEfectivas } from './optimizar';
import { OptimizarPortafolio } from './OptimizarPortafolio';
import { cambiosDesde, type Calculado } from './cambios';
import { cuantas, esPartesDe, partesDeCaptura } from './partes';
import { PruebaHistorica } from './PruebaHistorica';
import { RadiografiaRiesgo } from './RadiografiaRiesgo';
import { esListaTextos, usePersistente } from '../util/usePersistente';
import { avisosPortafolio } from './formato';

const CLAVE_PREFS = 'warren.portafolio';
const REFRESCO_MS = 60_000;
const CONSTRUIR = '💼 Construir portafolio';
const esVista = (v: unknown): v is 'optimizar' | 'guardados' => v === 'optimizar' || v === 'guardados';
const AYUDA_MAX = 'Cuántos activos puede aportar cada sector. Si hay más, decide «Elegir por».';
const AYUDA_MODO = '«Mismo máximo»: el mismo límite para todos los sectores. «Sector por sector»: tú dices cuántos entran de cada uno.';
const AYUDA_INDICES =
  'SPY, QQQ, DIA, IWM y similares no son un sector: siguen al mercado entero (QQQ, sobre todo a la ' +
  'tecnología). Desactivados, no entran en el portafolio.';

const DEFECTO: ParametrosPortafolio = { max_por_sector: 1, por_sector: false, cantidades: {}, criterio: 'parecidos', incluir_indices: false, a_mano: [], excluidos: [] };

const ANALISIS = [
  { id: 'comparar', titulo: '📊 Comparar métodos', Panel: CompararMetodos },
  { id: 'radiografia', titulo: '🔍 Radiografía del riesgo', Panel: RadiografiaRiesgo },
  { id: 'prueba', titulo: '🧪 Prueba histórica contra el SPY', Panel: PruebaHistorica },
];

/** Lo que se eligió para armar un portafolio guardado, con sus mismos activos: van todos a mano y sin criterio, que con el
 * radar o los datos de hoy elegiría otros. */
const eleccionDe = (c: CapturaPortafolio): ParametrosPortafolio => ({
  max_por_sector: c.max_por_sector,
  por_sector: Boolean(c.por_sector),
  cantidades: leerCantidades(c.por_sector),
  criterio: '',
  incluir_indices: c.incluir_indices,
  a_mano: c.filas.map((f) => String(f.Ticker)),
  excluidos: [],
});

function prefsIniciales(): ParametrosPortafolio {
  try {
    const p = JSON.parse(window.localStorage.getItem(CLAVE_PREFS) ?? '{}') as Partial<ParametrosPortafolio>;
    return {
      max_por_sector: [1, 2, 3, 4, 5].includes(Number(p.max_por_sector)) ? Number(p.max_por_sector) : 1,
      por_sector: Boolean(p.por_sector),
      cantidades: leerCantidades(p.cantidades),
      criterio: p.criterio === undefined ? DEFECTO.criterio : leerCriterios(p.criterio).join(','),
      incluir_indices: Boolean(p.incluir_indices),
      a_mano: esListaTextos(p.a_mano) ? p.a_mano : [],
      excluidos: esListaTextos(p.excluidos) ? p.excluidos : [],
    };
  } catch {
    return DEFECTO;
  }
}

/** Sin criterio solo quedan los añadidos a mano, aunque aún se vea la lectura anterior. */
function soloAMano(d: PortafolioResponse, aMano: string[]): PortafolioResponse {
  if (d.criterio === '') return d;
  const dejar = (filas: FilaRadar[]) => filas.filter((f) => aMano.includes(String(f.Ticker)));
  const filas = dejar(d.filas);
  const sectores = [...new Set(filas.map((f) => String(f.Sector)))].filter((s) => s !== INDICES && s !== 'Sin sector');
  return {
    ...d,
    filas,
    captura: d.captura ? { ...d.captura, filas: dejar(d.captura.filas) } : d.captura,
    descartados: [],
    resumen: { n_activos: filas.length, sectores_cubiertos: sectores },
    nota_criterio: '',
  };
}

/** «**5** de 10 activos», con el número en grande. */
function Total({ n, resto }: { n: number; resto: string }) {
  return (
    <Text size="lg">
      <Text span fz={30} fw={700} lh={1.2} c="blue.4">
        {n}
      </Text>{' '}
      {resto}
    </Text>
  );
}

interface Props {
  versionAjustes?: number;
}

export function Portafolio({ versionAjustes = 0 }: Props) {
  const { marco, autoRefresh } = useMarcoGlobal();
  const [prefs, setPrefs] = useState<ParametrosPortafolio>(prefsIniciales);
  const [recibidos, setDatos] = useState<PortafolioResponse | null>(null);
  const [cargando, setCargando] = useState(true);
  const [error, setError] = useState<string | null>(null);
  // Sube cada vez que se guarda una captura, para que salga en el registro.
  const [nCapturas, setNCapturas] = useState(0);
  // Qué se ve: el portafolio que se está armando o los 💾 guardados. El otro queda montado, para no recalcular al volver.
  const [vista, setVista] = usePersistente<'optimizar' | 'guardados'>('warren.portafolio.vista', 'optimizar', esVista);
  const enGuardados = vista === 'guardados';
  const [totalGuardados, setTotalGuardados] = useState(0);
  const guardados = `💾 Portafolios${totalGuardados ? ` (${totalGuardados})` : ''}`;
  // Secciones abiertas, recordadas en el navegador.
  const [abiertas, setAbiertas] = usePersistente<string[]>('warren.portafolio.abiertas', [], esListaTextos);
  // Lo elegido en ⚖️ Optimizar vale para todos los análisis.
  const [prefsOpt, setPrefsOpt] = useState<Required<ParametrosOptimizar>>(leerPrefs);
  const cambiarOpt = (parcial: Partial<ParametrosOptimizar>) => {
    const nuevo = { ...prefsOpt, ...parcial };
    setPrefsOpt(nuevo);
    guardarPrefs(nuevo);
  };
  // En cuántas partes se entra en cada activo: el que no sale, de una vez.
  const [deCadaUno, setDeCadaUno] = usePersistente<Record<string, number>>('warren.portafolio.partes_activo', {}, esPartesDe);
  const alCapturar = useCallback(() => setNCapturas((n) => n + 1), []);
  const abortRef = useRef<AbortController | null>(null);
  // Petición en curso: una recarga automática no la corta (en Replay, un instante nuevo tarda unos segundos).
  const enCursoRef = useRef(false);

  const cargar = useCallback(
    async (silencioso = false) => {
      if (silencioso && enCursoRef.current) return;
      abortRef.current?.abort();
      const ctrl = new AbortController();
      abortRef.current = ctrl;
      enCursoRef.current = true;
      if (!silencioso) setCargando(true);
      try {
        const r = await obtenerPortafolio(marco, prefs, ctrl.signal, silencioso);
        if (ctrl.signal.aborted) return;
        setDatos(r);
        setError(null);
      } catch (e) {
        if ((e as Error).name !== 'AbortError') setError(e instanceof Error ? e.message : 'No se pudo cargar.');
      } finally {
        if (abortRef.current === ctrl) enCursoRef.current = false;
        if (!ctrl.signal.aborted) setCargando(false);
      }
    },
    [marco, prefs],
  );

  useEffect(() => {
    void cargar();
    return () => {
      abortRef.current?.abort();
    };
  }, [cargar]);

  useEffect(() => {
    if (!autoRefresh) return;
    const id = window.setInterval(() => void cargar(true), REFRESCO_MS);
    return () => window.clearInterval(id);
  }, [cargar, autoRefresh]);

  useEffect(() => {
    if (!versionAjustes) return;
    void cargar(false);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [versionAjustes]);

  useEventosWs({
    onCuadroActualizado: () => {
      if (autoRefresh) void cargar(true);
    },
  });

  const cambiar = useCallback((parcial: Partial<ParametrosPortafolio>) => {
    setPrefs((prev) => {
      const nuevo = { ...prev, ...parcial };
      try {
        window.localStorage.setItem(CLAVE_PREFS, JSON.stringify(nuevo));
      } catch {
        // Ignorado.
      }
      return nuevo;
    });
  }, []);

  const criterios = leerCriterios(prefs.criterio);
  const sinCriterio = criterios.length === 0;
  const datos = useMemo<PortafolioResponse | null>(
    () => (recibidos && sinCriterio ? soloAMano(recibidos, prefs.a_mano) : recibidos),
    [recibidos, sinCriterio, prefs.a_mano],
  );
  // El que sale del radar se olvida: si vuelve, ni se mete solo en el portafolio ni se queda fuera sin que se sepa por qué.
  useEffect(() => {
    const enRadar = new Set(recibidos?.disponible ? radarDe(recibidos).flatMap((g) => g.items) : []);
    if (enRadar.size && [...prefs.a_mano, ...prefs.excluidos].some((t) => !enRadar.has(t)))
      cambiar({ a_mano: prefs.a_mano.filter((t) => enRadar.has(t)), excluidos: prefs.excluidos.filter((t) => enRadar.has(t)) });
  }, [recibidos, prefs.a_mano, prefs.excluidos, cambiar]);
  // Lo que había antes de cargar la configuración de un guardado, para poder volver.
  const [cargada, setCargada] = useState<{ captura: CapturaPortafolio; antes: () => void } | null>(null);
  const enRadar = recibidos?.disponible ? radarDe(recibidos).flatMap((g) => g.items) : [];
  const faltan = cargada && enRadar.length ? cargada.captura.filas.map((f) => String(f.Ticker)).filter((t) => !enRadar.includes(t)) : [];
  const [calculado, setCalculado] = useState<Calculado | null>(null);
  // Con la lectura de sus activos ya aquí: antes faltarían algunos.
  const cambios = cargada && calculado && !cargando && !error ? cambiosDesde(cargada.captura, calculado, faltan) : null;
  const cargarConfiguracion = (c: CapturaPortafolio) => {
    const nueva = eleccionDe(c);
    setCargada({
      captura: c,
      antes: () => {
        cambiar(prefs);
        cambiarOpt(prefsOpt);
        setDeCadaUno(deCadaUno);
      },
    });
    // El capital no va aquí: al construir es siempre el de 💼 Gestión de Riesgo, que no se toca.
    cambiar(nueva);
    if (c.optimizacion) {
      cambiarOpt(c.optimizacion.params);
      const partes = partesDeCaptura(c.optimizacion);
      setDeCadaUno(Object.fromEntries(nueva.a_mano.map((t) => [t, cuantas(partes, t)])));
    }
  };
  const sinDatos = (datos?.a_mano_sin_datos ?? []).filter((t) => prefs.a_mano.includes(t));
  const r = datos?.resumen ?? {};
  const sectores = r.sectores_cubiertos ?? [];
  const gestion = datos?.gestion_riesgo_activa ?? true;
  // Con 0 o 1 activos no hay nada que repartir ni que comparar: se ve lo mismo, y solo cambia lo que hay que hacer.
  const suficientes = (datos?.filas.length ?? 0) > 1;
  const avisos = useMemo(() => (datos?.disponible && suficientes ? avisosPortafolio(datos) : []), [datos, suficientes]);
  // `criterio` vacío: aún no ha llegado la lectura con el que se acaba de elegir.
  const leyendo = !sinCriterio && datos?.criterio === '';
  const excluyes = !sinCriterio && prefs.excluidos.length ? ` Ahora excluyes ${prefs.excluidos.join(', ')}.` : '';
  const faltaAlgo = sinCriterio
    ? datos?.filas.length
      ? `Solo entra **${String(datos.filas[0].Ticker)}** y hacen falta al menos 2 activos: añade otro en «Añadir activos» o elige un criterio en «Elegir por».`
      : 'Elige al menos un criterio en «Elegir por», o pon activos en «Añadir activos».'
    : datos?.filas.length
      ? `Solo entra **${String(datos.filas[0].Ticker)}** y hacen falta al menos 2 activos: ${prefs.por_sector ? 'sube la cantidad de algún sector' : 'sube «Máx. por sector»'}, añade otro en «Añadir activos» o pon más activos en el radar.`
      : prefs.por_sector
        ? 'No entra ningún activo: pon al menos 1 en algún sector.'
        : 'Ningún activo de tu radar puede entrar. Si solo tienes índices, activa «Incluir índices»; si no, añade activos al radar.';

  return (
    <Stack gap="md">
      <Group justify="space-between" align="flex-start" gap="md" wrap="wrap">
        <div style={{ flex: '1 1 360px' }}>
          <Title order={4}>{enGuardados ? guardados : CONSTRUIR}</Title>
          <Text size="sm" c="dimmed">
            {enGuardados
              ? 'Los que guardes en 💼 Construir portafolio, con lo que te falta comprar y cómo va cada uno.'
              : 'Elige activos de tu radar repartidos por sectores, mira cuánto poner en cada uno y guárdalo en 💾 Portafolios. Todos cuentan como compra. Solo propone: no abre posiciones. No es recomendación de inversión.'}
          </Text>
        </div>
        <Group gap="sm">
          {totalGuardados && !enGuardados ? <CargarConfiguracion onCargar={cargarConfiguracion} /> : null}
          <Button variant="default" onClick={() => setVista(enGuardados ? 'optimizar' : 'guardados')}>
            {enGuardados ? CONSTRUIR : guardados}
          </Button>
        </Group>
      </Group>

      <Stack gap="md" style={enGuardados ? { display: 'none' } : undefined}>
        {cargada ? (
          <Alert color={cambios ? 'yellow' : 'green'} variant="light" p="xs" withCloseButton closeButtonLabel="Cerrar" onClose={() => setCargada(null)}>
            <Group gap="sm">
              <Text size="sm">
                Configuración de «{cargada.captura.nombre}» cargada, con sus mismos activos en «Añadir activos». Si pones algo en «Elegir por», entrarán más.
                {!cambios && faltan.length ? ` ${faltan.join(', ')} ya no ${faltan.length === 1 ? 'está' : 'están'} en tu radar y no ${faltan.length === 1 ? 'entra' : 'entran'}.` : ''}
              </Text>
              <Button
                size="compact-xs"
                variant="default"
                onClick={() => {
                  cargada.antes();
                  setCargada(null);
                }}
              >
                ↩️ Deshacer
              </Button>
            </Group>
            {cambios ? (
              <Stack gap={2} mt={6} data-testid="cambios-guardado">
                <Text size="sm" fw={600}>
                  ⚠️ El reparto no es igual al que guardaste
                </Text>
                {cambios.pesos.length ? <Text size="sm">{cambios.pesos.join(' · ')}</Text> : null}
                {cambios.motivos.length ? (
                  <Text size="sm" c="dimmed">
                    Por qué: {cambios.motivos.join(' ')}
                  </Text>
                ) : null}
              </Stack>
            ) : null}
          </Alert>
        ) : null}
        <Group align="flex-end" gap="md" wrap="wrap">
          <Tooltip label={AYUDA_MODO} multiline w={300} withArrow openDelay={300}>
            <Input.Wrapper label="Activos de cada sector" labelElement="div">
              <SegmentedControl
                aria-label="Activos de cada sector"
                display="flex"
                value={prefs.por_sector ? 'sector' : 'igual'}
                onChange={(v) => cambiar({ por_sector: v === 'sector' })}
                data={[
                  { value: 'igual', label: 'Mismo máximo' },
                  { value: 'sector', label: 'Sector por sector' },
                ]}
              />
            </Input.Wrapper>
          </Tooltip>
          {prefs.por_sector ? null : (
            <Tooltip label={AYUDA_MAX} multiline w={300} withArrow openDelay={300}>
              <Select
                label="Máx. por sector"
                w={130}
                allowDeselect={false}
                value={String(prefs.max_por_sector)}
                onChange={(v) => v && cambiar({ max_por_sector: Number(v) })}
                data={['1', '2', '3', '4', '5']}
              />
            </Tooltip>
          )}
          <Tooltip label={renderAyuda(AYUDA_CRITERIO)} multiline w={420} withArrow openDelay={500}>
            <MultiSelect
              label="Elegir por"
              miw={260}
              maw={560}
              maxDropdownHeight={460}
              placeholder={criterios.length ? undefined : 'Elige un criterio…'}
              value={criterios}
              onChange={(v) => cambiar({ criterio: v.join(',') })}
              data={gruposCriterio(criterios)}
              renderOption={({ option }) => {
                const motivo = porQueNo(option.value, criterios);
                return (
                  <div>
                    <Text size="sm">
                      {criterios.includes(option.value) ? '✓ ' : ''}
                      {option.label}
                    </Text>
                    {motivo ? <Text size="xs">{motivo}</Text> : null}
                  </div>
                );
              }}
            />
          </Tooltip>
          {/* Añadir uno excluido lo deja de excluir. */}
          <ActivosAMano datos={datos} elegidos={prefs.a_mano} cambiar={(a_mano) => cambiar({ a_mano, excluidos: prefs.excluidos.filter((t) => !a_mano.includes(t)) })} />
          <ExcluirActivos datos={datos} anadidos={prefs.a_mano} elegidos={prefs.excluidos} cambiar={(excluidos) => cambiar({ excluidos })} />
          {/* Sector por sector, los índices llevan su propia cantidad. */}
          {prefs.por_sector ? null : (
            <Tooltip label={AYUDA_INDICES} multiline w={300} withArrow openDelay={300}>
              <Switch
                label="Incluir índices"
                checked={prefs.incluir_indices}
                onChange={(e) => cambiar({ incluir_indices: e.currentTarget.checked })}
                mb={8}
              />
            </Tooltip>
          )}
          {cargando ? <Loader size="xs" mb={10} /> : null}
          {cargando && criterios.some((k) => criterioDe(k)?.yahoo) ? (
            <Text size="xs" c="dimmed" mb={10}>
              Los datos de las empresas se piden a Yahoo una vez por semana: la primera puede tardar un poco.
            </Text>
          ) : null}
        </Group>
        {prefs.por_sector ? (
          <CantidadPorSector
            cantidades={cantidadesDe(prefs, recibidos?.radar_por_sector ?? [])}
            cambiar={(sector, n) => cambiar({ cantidades: { ...prefs.cantidades, [sector]: n } })}
          />
        ) : null}
        {error ? (
          <Alert color="red" variant="light" title="No se pudo cargar el portafolio">
            {error}
          </Alert>
        ) : null}
        {datos && !datos.disponible ? (
          <Alert color="blue" variant="light">
            {datos.motivo}
          </Alert>
        ) : null}

        {datos?.disponible ? (
          <>
            {datos.nota_criterio ? (
              <Alert color="yellow" variant="light" p="xs">
                <Text size="sm">{datos.nota_criterio}</Text>
              </Alert>
            ) : null}
            {sinDatos.length ? (
              <Alert color="yellow" variant="light" p="xs">
                <Text size="sm">
                  {sinDatos.join(', ')} todavía no {sinDatos.length === 1 ? 'tiene' : 'tienen'} datos: {sinDatos.length === 1 ? 'entrará' : 'entrarán'} en cuanto lleguen.
                </Text>
              </Alert>
            ) : null}
            {datos.modo_replay ? (
              <Alert color="violet" variant="light" py={6}>
                <Text size="xs">
                  ⏪ <b>Modo Replay:</b> el portafolio usa los veredictos del instante{' '}
                  <b>{datos.replay_ts_iso ? datos.replay_ts_iso.replace('T', ' ').slice(0, 16) + ' NY' : 'actual'}</b>.
                </Text>
              </Alert>
            ) : null}
            {avisos.map((a) => (
              <Alert key={a} color="yellow" variant="light" p="xs">
                <Text size="sm">{renderAyuda(a)}</Text>
              </Alert>
            ))}

            <Paper withBorder p="md" radius="sm">
              <Stack gap="xs">
                <Title order={5}>⚖️ Optimizar portafolio</Title>
                <Tooltip
                  label={`${sectores.length ? `${sectores.join(' · ')}. ` : ''}Sectores distintos no siempre se mueven distinto: en una caída general del mercado, las compras de todos los sectores suelen bajar juntas.`}
                  multiline
                  w={320}
                  withArrow
                  openDelay={300}
                  position="bottom-start"
                >
                  <Group gap="xl" w="fit-content" data-testid="totales-portafolio">
                    <Total n={datos.filas.length} resto={`de ${recibidos?.resumen.n_candidatos ?? datos.filas.length} activos`} />
                    <Total n={sectores.length} resto={`de ${datos.n_sectores_total} sectores`} />
                  </Group>
                </Tooltip>
                {suficientes ? (
                  <OptimizarPortafolio datos={datos} prefs={prefsOpt} cambiar={cambiarOpt} partes={deCadaUno} cambiarPartes={setDeCadaUno} onCapturada={alCapturar} onCalculado={setCalculado} />
                ) : leyendo ? (
                  <Loader size="xs" />
                ) : (
                  <Alert color="blue" variant="light">
                    {renderAyuda(faltaAlgo + excluyes)}
                  </Alert>
                )}
              </Stack>
            </Paper>

            <Accordion variant="separated" multiple value={abiertas} onChange={setAbiertas}>
              {datos.descartados.length || datos.filas.length > 2 ? (
                <Accordion.Item value="candidatos">
                  <Accordion.Control>🔄 Qué añadir o quitar</Accordion.Control>
                  <Accordion.Panel>
                    {abiertas.includes('candidatos') ? <CandidatosPortafolio datos={datos} prefs={prefsEfectivas(prefsOpt, datos)} listas={{ elegidos: prefs, cambiar }} /> : null}
                  </Accordion.Panel>
                </Accordion.Item>
              ) : null}
              {suficientes
                ? ANALISIS.map(({ id, titulo, Panel }) => (
                    <Accordion.Item key={id} value={id}>
                      <Accordion.Control>{titulo}</Accordion.Control>
                      {/* Solo se calcula con la sección abierta. */}
                      <Accordion.Panel>{abiertas.includes(id) ? <Panel datos={datos} prefs={prefsEfectivas(prefsOpt, datos)} /> : null}</Accordion.Panel>
                    </Accordion.Item>
                  ))
                : null}
            </Accordion>
          </>
        ) : null}
      </Stack>

      <div style={enGuardados ? undefined : { display: 'none' }}>
        <CapturasPortafolio version={`${nCapturas}|${versionAjustes}`} refresco={datos} gestionActiva={gestion} onTotal={setTotalGuardados} />
      </div>
    </Stack>
  );
}
