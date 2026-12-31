import { Container, Drawer, Group, Loader, Stack, Tabs, Text, Title } from '@mantine/core';
import { Suspense, lazy, useCallback, useEffect, useLayoutEffect, useRef, useState, type Dispatch, type ReactNode, type SetStateAction } from 'react';
import { TickerCacheProvider } from './cache/TickerCache';
import { SelectorCuenta } from './cuentas/SelectorCuenta';
import { EncabezadoGlobal } from './EncabezadoGlobal';
import { ErrorBoundary } from './ErrorBoundary';
import { SidebarEventos } from './eventos/SidebarEventos';
import { SidebarIA } from './ia/SidebarIA';
import { BotonesCanales } from './notificaciones/BotonesCanales';
import { SidebarNotificaciones } from './notificaciones/SidebarNotificaciones';
import { MarcoGlobalProvider, SelectorMarcoGlobal } from './marco/MarcoGlobal';
import { useMarcoGlobal } from './marco/useMarcoGlobal';
import { MARCOS_PORTAFOLIO } from './portafolio/marcos';
import { ModoInterfazProvider, SelectorModoInterfaz } from './modo/ModoInterfaz';
import { useModoInterfaz } from './modo/useModoInterfaz';
import { CapaCargaReplay } from './replay/CapaCargaReplay';
import { fijarPestanaVisible } from './replay/cargaReplay';
import { CapaCargaVelas } from './velas/CapaCargaVelas';
import { CapaCargaMarco } from './marco/CapaCargaMarco';
import { CapaBloqueoUi } from './util/CapaBloqueoUi';
import { terminarAlCalmarse } from './util/bloqueoUi';
import { PestanaActivaContext } from './util/pestanaActiva';
import { EVENTO_VER_GRAFICO } from './basico/seleccionGrafico';
import { EVENTO_VER_ACTIVO } from './grafico/pedirActivo';
import { EVENTO_VER_BARRIDO } from './grafico/pedirBarrido';

const BarraBasica = lazy(() => import('./ajustes/BarraBasica').then((m) => ({ default: m.BarraBasica })));
const MisOperaciones = lazy(() => import('./basico/MisOperaciones').then((m) => ({ default: m.MisOperaciones })));
const QueHagoAhora = lazy(() => import('./basico/QueHagoAhora').then((m) => ({ default: m.QueHagoAhora })));
const BarraAjustes = lazy(() => import('./ajustes/BarraAjustes').then((m) => ({ default: m.BarraAjustes })));
const RadarDecision = lazy(() => import('./radar/RadarDecision').then((m) => ({ default: m.RadarDecision })));
const Portafolio = lazy(() => import('./portafolio/Portafolio').then((m) => ({ default: m.Portafolio })));
const VolumenIndicadores = lazy(() => import('./volumen/VolumenIndicadores').then((m) => ({ default: m.VolumenIndicadores })));
const GraficoEstructura = lazy(() => import('./grafico/GraficoEstructura').then((m) => ({ default: m.GraficoEstructura })));
const SenalesCalibracion = lazy(() => import('./senales/SenalesCalibracion').then((m) => ({ default: m.SenalesCalibracion })));
const PosicionesDiario = lazy(() => import('./posiciones/PosicionesDiario').then((m) => ({ default: m.PosicionesDiario })));

const CLAVE_PESTANA = 'warren.pestana';
const PESTANAS = ['radar', 'portafolio', 'volumen', 'grafico', 'senales', 'posiciones', 'hoy'] as const;
type Pestana = (typeof PESTANAS)[number];
// Modo básico: solo 3 pestañas («¿Qué hago ahora?», Gráfico y Mis operaciones).
const PESTANAS_BASICO: readonly Pestana[] = ['hoy', 'grafico', 'posiciones'];
const PESTANAS_AVANZADO: readonly Pestana[] = ['radar', 'portafolio', 'volumen', 'grafico', 'senales', 'posiciones'];
const PESTANAS_INTRADIA = PESTANAS_AVANZADO.filter((p) => p !== 'portafolio');
// El número de cada pestaña sale de su sitio entre las que se ven: los textos las citan por su nombre, nunca por el número.
const NOMBRES: Record<Pestana, string> = {
  hoy: '¿Qué hago ahora?',
  radar: 'Radar y Decisión',
  portafolio: 'Portafolio',
  volumen: 'Volumen e Indicadores',
  grafico: 'Gráfico y Estructura',
  senales: 'Señales y Calibración',
  posiciones: 'Posiciones y Diario',
};

function pestanaInicial(): Pestana {
  try {
    const qp = new URLSearchParams(window.location.search).get('tab');
    const idx = qp ? Number(qp) : NaN;
    if (Number.isInteger(idx) && idx >= 1 && idx <= PESTANAS.length) return PESTANAS[idx - 1];
    const p = window.localStorage.getItem(CLAVE_PESTANA);
    if (p && (PESTANAS as readonly string[]).includes(p)) return p as Pestana;
  } catch {
    // Sin almacenamiento local.
  }
  return 'radar';
}

/**
 * Monta cada pestaña la primera vez que se visita y la mantiene viva al cambiar de tab (cambio instantáneo),
 * pero solo propaga cambios de `versionAjustes` cuando la pestaña está activa (evita tormenta de recargas).
 */
/** Avisa (tras montarse junto a la pestaña, ya resuelto su código) de que la pestaña empezó a cargar sus datos. */
function AlMontar({ onMontado }: { onMontado: () => void }) {
  useEffect(() => {
    onMontado();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);
  return null;
}

const MAX_INICIO_MS = 30_000;

/** Spinner que cubre toda la pestaña (no bloquea la cabecera ni las demás pestañas). */
function CubiertaCargaPestana({ nombre }: { nombre: string }) {
  return (
    <div
      role="status"
      aria-label={`Cargando ${nombre}`}
      style={{
        position: 'absolute',
        inset: 0,
        zIndex: 50,
        minHeight: 320,
        // Mismo fondo que la página (body en styles/notificaciones.css): tapa la pestaña sin verse como un recuadro.
        backgroundColor: '#13141a',
      }}
    >
      <div style={{ display: 'flex', justifyContent: 'center', paddingTop: 100 }}>
        <Stack align="center" gap="xs">
          <Loader size="lg" />
          <Text size="sm" c="dimmed">
            Cargando {nombre}…
          </Text>
        </Stack>
      </div>
    </div>
  );
}

function PanelPestana({
  id,
  activa,
  montada,
  nombre,
  versionAjustes,
  render,
  cubrirAlIniciar = false,
}: {
  id: Pestana;
  activa: boolean;
  montada: boolean;
  nombre: string;
  versionAjustes: number;
  render: (versionEfectiva: number) => ReactNode;
  /** Primera vez que se abre: spinner que cubre la pestaña hasta que termina de cargar sus datos. */
  cubrirAlIniciar?: boolean;
}) {
  const [versionEfectiva, setVersionEfectiva] = useState(versionAjustes);
  const versionRender = activa ? versionAjustes : versionEfectiva;
  useEffect(() => {
    if (activa && versionEfectiva !== versionAjustes) {
      setVersionEfectiva(versionAjustes);
    }
  }, [activa, versionAjustes, versionEfectiva]);
  // La pestaña se monta debajo de la cubierta (para que, al quitarla, ya esté entera) y la cubierta se quita
  // cuando terminan las lecturas que pintan esa pestaña. Una pestaña ya montada (p. ej. en el modo básico) no
  // vuelve a cubrirse.
  const [lista, setLista] = useState(false);
  const yaMontadaRef = useRef(false);
  const alMontarPestana = useCallback(() => {
    if (yaMontadaRef.current) return;
    yaMontadaRef.current = true;
    if (!cubrirAlIniciar) {
      setLista(true);
      return;
    }
    let hecho = false;
    const quitar = () => {
      if (hecho) return;
      hecho = true;
      setLista(true);
    };
    terminarAlCalmarse(quitar, id);
    // Por si algo queda colgado: nunca dejar la pestaña tapada.
    window.setTimeout(quitar, MAX_INICIO_MS);
  }, [cubrirAlIniciar, id]);
  if (!montada) return null;
  const tapada = cubrirAlIniciar && !lista;
  return (
    <div
      style={{
        display: activa ? 'block' : 'none',
        paddingTop: 'var(--mantine-spacing-md)',
        position: 'relative',
        minHeight: tapada ? 320 : undefined,
      }}
      aria-hidden={!activa}
    >
      {tapada ? <CubiertaCargaPestana nombre={nombre} /> : null}
      <ErrorBoundary nombre={nombre}>
        <PestanaActivaContext.Provider value={activa}>
          <Suspense fallback={cubrirAlIniciar ? null : <Loader size="sm" my="md" />}>
            {render(versionRender)}
            <AlMontar onMontado={alMontarPestana} />
          </Suspense>
        </PestanaActivaContext.Provider>
      </ErrorBoundary>
    </div>
  );
}

export function App() {
  const [versionAjustes, setVersionAjustes] = useState(0);
  const marcarCambio = useCallback(() => setVersionAjustes((v) => v + 1), []);
  return (
    <ModoInterfazProvider versionAjustes={versionAjustes} onCambiado={marcarCambio}>
      <TickerCacheProvider versionAjustes={versionAjustes}>
        <MarcoGlobalProvider versionAjustes={versionAjustes} onCambiado={marcarCambio}>
          <AppContenido versionAjustes={versionAjustes} setVersionAjustes={setVersionAjustes} />
        </MarcoGlobalProvider>
      </TickerCacheProvider>
    </ModoInterfazProvider>
  );
}

function AppContenido({
  versionAjustes,
  setVersionAjustes,
}: {
  versionAjustes: number;
  setVersionAjustes: Dispatch<SetStateAction<number>>;
}) {
  const { basico } = useModoInterfaz();
  const { marco } = useMarcoGlobal();
  const conPortafolio = MARCOS_PORTAFOLIO.includes(marco);
  const permitidas = basico ? PESTANAS_BASICO : conPortafolio ? PESTANAS_AVANZADO : PESTANAS_INTRADIA;
  const [pestana, setPestana] = useState<Pestana>(pestanaInicial);
  const [visitadas, setVisitadas] = useState<Set<Pestana>>(() => new Set([pestanaInicial()]));
  const [ajustesAbiertos, setAjustesAbiertos] = useState(false);
  const [ajustesMontados, setAjustesMontados] = useState(false);
  const [huecoReplay, setHuecoReplay] = useState<HTMLElement | null>(null);

  const cambiar = (valor: string | null) => {
    const p = (valor ?? 'radar') as Pestana;
    setPestana(p);
    setVisitadas((prev) => (prev.has(p) ? prev : new Set([...prev, p])));
    try {
      window.localStorage.setItem(CLAVE_PESTANA, p);
      const idx = PESTANAS.indexOf(p);
      if (idx >= 0) {
        const url = new URL(window.location.href);
        url.searchParams.set('tab', String(idx + 1));
        window.history.replaceState(null, '', url.toString());
      }
    } catch {
      // Ignorado.
    }
  };

  // «📈 Ver en el gráfico» desde una tarjeta del modo básico, y el 📏 Barrido desde las tablas del Radar.
  const cambiarRef = useRef(cambiar);
  cambiarRef.current = cambiar;
  // El título de una notificación, que se puede pulsar desde cualquier sitio: con los ajustes abiertos o la página bajada.
  const verActivoRef = useRef(() => {});
  verActivoRef.current = () => {
    setAjustesAbiertos(false);
    if (pestana === 'grafico') return;
    cambiar('grafico');
    window.scrollTo(0, 0);
  };
  useEffect(() => {
    const abrir = () => cambiarRef.current('grafico');
    window.addEventListener(EVENTO_VER_GRAFICO, abrir);
    window.addEventListener(EVENTO_VER_BARRIDO, abrir);
    const verActivo = () => verActivoRef.current();
    window.addEventListener(EVENTO_VER_ACTIVO, verActivo);
    return () => {
      window.removeEventListener(EVENTO_VER_ACTIVO, verActivo);
      window.removeEventListener(EVENTO_VER_GRAFICO, abrir);
      window.removeEventListener(EVENTO_VER_BARRIDO, abrir);
    };
  }, []);

  const alternarAjustes = () => {
    setAjustesMontados(true);
    setAjustesAbiertos((x) => !x);
  };

  const marcarAjustesCambiados = useCallback(() => setVersionAjustes((v) => v + 1), [setVersionAjustes]);

  // Al cambiar de modo o de marco, si la pestaña abierta no existe ahí se va a la primera que sí.
  const pestanaVisible: Pestana = permitidas.includes(pestana) ? pestana : permitidas[0];
  useLayoutEffect(() => fijarPestanaVisible(pestanaVisible), [pestanaVisible]);
  useEffect(() => {
    if (pestanaVisible !== pestana) {
      setPestana(pestanaVisible);
      setVisitadas((prev) => (prev.has(pestanaVisible) ? prev : new Set([...prev, pestanaVisible])));
    }
  }, [pestanaVisible, pestana]);

  return (
    <>
      {/* Avanzado: todo el ancho (tablas y gráfico), dejando sitio a las pestañas de los bordes. */}
      <Container size="xl" fluid={!basico} px={basico ? undefined : { base: 'md', lg: 56 }} py="lg">
        <Stack gap="md">
          <Group justify="space-between" align="center">
            <Group gap="sm" align="center">
              <Title order={3}>🤖 Warren Strategy</Title>
              <SelectorCuenta />
              <SelectorModoInterfaz />
            </Group>
            {/* Modo básico: el marco se elige en ⚙️ Ajustes → «Cómo operas». */}
            <Group gap="md" align="center">
              {basico ? null : (
                <Group gap={6} align="center">
                  <Text size="sm" fw={500}>
                    ⏱️ Marco
                  </Text>
                  <SelectorMarcoGlobal />
                </Group>
              )}
              <Group gap={6} align="center">
                <BotonesCanales versionAjustes={versionAjustes} />
                {/* ⏪ Replay lo pinta EncabezadoGlobal, que sabe si ya está activado. */}
                <span ref={setHuecoReplay} style={{ display: 'contents' }} />
              </Group>
            </Group>
          </Group>

          <EncabezadoGlobal
            versionAjustes={versionAjustes}
            conReplay={!basico}
            huecoReplay={huecoReplay}
            onRefrescado={() => setVersionAjustes((v) => v + 1)}
            onIrAPosiciones={() => cambiar('posiciones')}
          />

          <Drawer
            opened={ajustesAbiertos}
            onClose={() => setAjustesAbiertos(false)}
            title={basico ? '⚙️ Ajustes (básico)' : '⚙️ Ajustes'}
            position="left"
            size="md"
            withCloseButton={false}
            keepMounted
            trapFocus={false}
            lockScroll={false}
            styles={{
              content: { overflowAnchor: 'none', overscrollBehavior: 'contain' },
              body: { overflowAnchor: 'none', overscrollBehavior: 'contain' },
            }}
          >
            {ajustesMontados ? (
              <Suspense fallback={<Loader size="sm" my="md" />}>
                {basico ? (
                  <BarraBasica onGuardado={() => setVersionAjustes((v) => v + 1)} />
                ) : (
                  <BarraAjustes onGuardado={() => setVersionAjustes((v) => v + 1)} />
                )}
              </Suspense>
            ) : null}
          </Drawer>

          <div style={{ position: 'relative' }}>
            <CapaCargaReplay />
            <CapaCargaVelas onTerminado={marcarAjustesCambiados} />
            <CapaCargaMarco />
            <CapaBloqueoUi />
            <Tabs value={pestanaVisible} onChange={cambiar} keepMounted={false}>
              {basico ? (
                <Tabs.List>
                  <Tabs.Tab value="hoy">🎯 ¿Qué hago ahora?</Tabs.Tab>
                  <Tabs.Tab value="grafico">📈 Gráfico</Tabs.Tab>
                  <Tabs.Tab value="posiciones">💼 Mis operaciones</Tabs.Tab>
                </Tabs.List>
              ) : (
                <Tabs.List>
                  {permitidas.map((p, i) => (
                    <Tabs.Tab key={p} value={p}>
                      {`${i + 1}️⃣ ${NOMBRES[p]}`}
                    </Tabs.Tab>
                  ))}
                </Tabs.List>
              )}
            </Tabs>

            <PanelPestana
              id="hoy"
              activa={pestanaVisible === 'hoy'}
              cubrirAlIniciar
              montada={visitadas.has('hoy')}
              nombre="🎯 ¿Qué hago ahora?"
              versionAjustes={versionAjustes}
              render={(v) => <QueHagoAhora versionAjustes={v} />}
            />

            <PanelPestana
              id="radar"
              activa={pestanaVisible === 'radar'}
              cubrirAlIniciar
              montada={visitadas.has('radar')}
              nombre={NOMBRES.radar}
              versionAjustes={versionAjustes}
              render={(v) => <RadarDecision versionAjustes={v} />}
            />
            <PanelPestana
              id="portafolio"
              activa={pestanaVisible === 'portafolio'}
              cubrirAlIniciar
              montada={visitadas.has('portafolio')}
              nombre={NOMBRES.portafolio}
              versionAjustes={versionAjustes}
              render={(v) => <Portafolio versionAjustes={v} />}
            />
            <PanelPestana
              id="volumen"
              activa={pestanaVisible === 'volumen'}
              cubrirAlIniciar
              montada={visitadas.has('volumen')}
              nombre={NOMBRES.volumen}
              versionAjustes={versionAjustes}
              render={(v) => <VolumenIndicadores versionAjustes={v} />}
            />
            <PanelPestana
              id="grafico"
              activa={pestanaVisible === 'grafico'}
              cubrirAlIniciar
              montada={visitadas.has('grafico')}
              nombre={NOMBRES.grafico}
              versionAjustes={versionAjustes}
              render={(v) => <GraficoEstructura versionAjustes={v} />}
            />
            <PanelPestana
              id="senales"
              activa={pestanaVisible === 'senales'}
              cubrirAlIniciar
              montada={visitadas.has('senales')}
              nombre={NOMBRES.senales}
              versionAjustes={versionAjustes}
              render={(v) => <SenalesCalibracion versionAjustes={v} onConfigCambiada={marcarAjustesCambiados} />}
            />
            <PanelPestana
              id="posiciones"
              activa={pestanaVisible === 'posiciones'}
              cubrirAlIniciar
              montada={visitadas.has('posiciones')}
              nombre={basico ? '💼 Mis operaciones' : NOMBRES.posiciones}
              versionAjustes={versionAjustes}
              render={(v) => (basico ? <MisOperaciones versionAjustes={v} /> : <PosicionesDiario versionAjustes={v} />)}
            />
          </div>
        </Stack>
      </Container>

      {/* Pestaña vertical «Ajustes» en el borde izquierdo, por donde sale su cajón. */}
      <button
        type="button"
        className={`notif-pestana-borde ajustes-pestana-borde${ajustesAbiertos ? ' ajustes-abierta' : ''}`}
        aria-label={ajustesAbiertos ? 'Cerrar ajustes' : 'Ajustes'}
        title={ajustesAbiertos ? 'Cerrar' : 'Ajustes'}
        aria-expanded={ajustesAbiertos}
        onClick={alternarAjustes}
      >
        {ajustesAbiertos ? '✕' : '⚙️'}
      </button>
      {basico ? null : <SidebarEventos onGuardado={marcarAjustesCambiados} />}
      <SidebarIA sinEventos={basico} />
      <SidebarNotificaciones />
    </>
  );
}
