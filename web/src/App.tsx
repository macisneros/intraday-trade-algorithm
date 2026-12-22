import { ActionIcon, Container, Drawer, Group, Loader, Stack, Tabs, Text, Title, Tooltip } from '@mantine/core';
import { Suspense, lazy, useCallback, useEffect, useRef, useState, type Dispatch, type ReactNode, type SetStateAction } from 'react';
import { TickerCacheProvider } from './cache/TickerCache';
import { EncabezadoGlobal } from './EncabezadoGlobal';
import { ErrorBoundary } from './ErrorBoundary';
import { SidebarNotificaciones } from './notificaciones/SidebarNotificaciones';
import { MarcoGlobalProvider, SelectorMarcoGlobal } from './marco/MarcoGlobal';
import { ModoInterfazProvider, SelectorModoInterfaz } from './modo/ModoInterfaz';
import { useModoInterfaz } from './modo/useModoInterfaz';
import { CapaCargaReplay } from './replay/CapaCargaReplay';
import { CapaCargaVelas } from './velas/CapaCargaVelas';
import { CapaCargaMarco } from './marco/CapaCargaMarco';
import { EVENTO_VER_GRAFICO } from './basico/seleccionGrafico';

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
function PanelPestana({
  activa,
  montada,
  nombre,
  versionAjustes,
  render,
}: {
  activa: boolean;
  montada: boolean;
  nombre: string;
  versionAjustes: number;
  render: (versionEfectiva: number) => ReactNode;
}) {
  const [versionEfectiva, setVersionEfectiva] = useState(versionAjustes);
  const versionRender = activa ? versionAjustes : versionEfectiva;
  useEffect(() => {
    if (activa && versionEfectiva !== versionAjustes) {
      setVersionEfectiva(versionAjustes);
    }
  }, [activa, versionAjustes, versionEfectiva]);
  if (!montada) return null;
  return (
    <div style={{ display: activa ? 'block' : 'none', paddingTop: 'var(--mantine-spacing-md)' }} aria-hidden={!activa}>
      <ErrorBoundary nombre={nombre}>
        <Suspense fallback={<Loader size="sm" my="md" />}>{render(versionRender)}</Suspense>
      </ErrorBoundary>
    </div>
  );
}

export function App() {
  const [versionAjustes, setVersionAjustes] = useState(0);
  const marcarCambio = useCallback(() => setVersionAjustes((v) => v + 1), []);
  return (
    <ModoInterfazProvider versionAjustes={versionAjustes} onCambiado={marcarCambio}>
      <AppContenido versionAjustes={versionAjustes} setVersionAjustes={setVersionAjustes} />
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
  const permitidas = basico ? PESTANAS_BASICO : PESTANAS_AVANZADO;
  const [pestana, setPestana] = useState<Pestana>(pestanaInicial);
  const [visitadas, setVisitadas] = useState<Set<Pestana>>(() => new Set([pestanaInicial()]));
  const [ajustesAbiertos, setAjustesAbiertos] = useState(false);
  const [ajustesMontados, setAjustesMontados] = useState(false);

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

  // «📈 Ver en el gráfico» desde una tarjeta del modo básico.
  const cambiarRef = useRef(cambiar);
  cambiarRef.current = cambiar;
  useEffect(() => {
    const abrir = () => cambiarRef.current('grafico');
    window.addEventListener(EVENTO_VER_GRAFICO, abrir);
    return () => window.removeEventListener(EVENTO_VER_GRAFICO, abrir);
  }, []);

  const abrirAjustes = () => {
    setAjustesMontados(true);
    setAjustesAbiertos(true);
  };

  const marcarAjustesCambiados = useCallback(() => setVersionAjustes((v) => v + 1), [setVersionAjustes]);

  // Al cambiar de modo, si la pestaña abierta no existe en ese modo se va a la primera que sí.
  const pestanaVisible: Pestana = permitidas.includes(pestana) ? pestana : permitidas[0];
  useEffect(() => {
    if (pestanaVisible !== pestana) {
      setPestana(pestanaVisible);
      setVisitadas((prev) => (prev.has(pestanaVisible) ? prev : new Set([...prev, pestanaVisible])));
    }
  }, [pestanaVisible, pestana]);

  return (
    <TickerCacheProvider versionAjustes={versionAjustes}>
      <MarcoGlobalProvider versionAjustes={versionAjustes} onCambiado={marcarAjustesCambiados}>
        <Container size="xl" py="lg">
          <Stack gap="md">
            <Group justify="space-between" align="center">
              <Group gap="sm" align="center">
                <Title order={3}>🤖 Warren Strategy</Title>
                <SelectorModoInterfaz />
              </Group>
              {/* Modo básico: el marco se elige en ⚙️ Ajustes → «Cómo operas». */}
              {basico ? null : (
                <Group gap={6} align="center">
                  <Text size="sm" fw={500}>
                    ⏱️ Marco
                  </Text>
                  <SelectorMarcoGlobal />
                </Group>
              )}
              <Tooltip label="Ajustes" position="bottom" withArrow>
                <ActionIcon size="md" radius="md" variant="default" aria-label="Ajustes" onClick={abrirAjustes} fz="md">
                  ⚙️
                </ActionIcon>
              </Tooltip>
            </Group>

            <EncabezadoGlobal
              versionAjustes={versionAjustes}
              onRefrescado={() => setVersionAjustes((v) => v + 1)}
              onIrAPosiciones={() => cambiar('posiciones')}
            />

            <Drawer
              opened={ajustesAbiertos}
              onClose={() => setAjustesAbiertos(false)}
              title={basico ? '⚙️ Ajustes (básico)' : '⚙️ Ajustes'}
              position="left"
              size="md"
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
              <Tabs value={pestanaVisible} onChange={cambiar} keepMounted={false}>
                {basico ? (
                  <Tabs.List>
                    <Tabs.Tab value="hoy">🎯 ¿Qué hago ahora?</Tabs.Tab>
                    <Tabs.Tab value="grafico">📈 Gráfico</Tabs.Tab>
                    <Tabs.Tab value="posiciones">💼 Mis operaciones</Tabs.Tab>
                  </Tabs.List>
                ) : (
                  <Tabs.List>
                    <Tabs.Tab value="radar">1️⃣ Radar y Decisión</Tabs.Tab>
                    <Tabs.Tab value="portafolio">2️⃣ Portafolio</Tabs.Tab>
                    <Tabs.Tab value="volumen">3️⃣ Volumen e Indicadores</Tabs.Tab>
                    <Tabs.Tab value="grafico">4️⃣ Gráfico y Estructura</Tabs.Tab>
                    <Tabs.Tab value="senales">5️⃣ Señales y Calibración</Tabs.Tab>
                    <Tabs.Tab value="posiciones">6️⃣ Posiciones y Diario</Tabs.Tab>
                  </Tabs.List>
                )}
              </Tabs>

              <PanelPestana
                activa={pestanaVisible === 'hoy'}
                montada={visitadas.has('hoy')}
                nombre="🎯 ¿Qué hago ahora?"
                versionAjustes={versionAjustes}
                render={(v) => <QueHagoAhora versionAjustes={v} />}
              />

              <PanelPestana
                activa={pestanaVisible === 'radar'}
                montada={visitadas.has('radar')}
                nombre="1️⃣ Radar y Decisión"
                versionAjustes={versionAjustes}
                render={(v) => <RadarDecision versionAjustes={v} />}
              />
              <PanelPestana
                activa={pestanaVisible === 'portafolio'}
                montada={visitadas.has('portafolio')}
                nombre="2️⃣ Portafolio"
                versionAjustes={versionAjustes}
                render={(v) => <Portafolio versionAjustes={v} onRadarCambiado={() => setVersionAjustes((n) => n + 1)} />}
              />
              <PanelPestana
                activa={pestanaVisible === 'volumen'}
                montada={visitadas.has('volumen')}
                nombre="3️⃣ Volumen e Indicadores"
                versionAjustes={versionAjustes}
                render={(v) => <VolumenIndicadores versionAjustes={v} />}
              />
              <PanelPestana
                activa={pestanaVisible === 'grafico'}
                montada={visitadas.has('grafico')}
                nombre="4️⃣ Gráfico y Estructura"
                versionAjustes={versionAjustes}
                render={(v) => <GraficoEstructura versionAjustes={v} />}
              />
              <PanelPestana
                activa={pestanaVisible === 'senales'}
                montada={visitadas.has('senales')}
                nombre="5️⃣ Señales y Calibración"
                versionAjustes={versionAjustes}
                render={(v) => <SenalesCalibracion versionAjustes={v} onConfigCambiada={marcarAjustesCambiados} />}
              />
              <PanelPestana
                activa={pestanaVisible === 'posiciones'}
                montada={visitadas.has('posiciones')}
                nombre={basico ? '💼 Mis operaciones' : '6️⃣ Posiciones y Diario'}
                versionAjustes={versionAjustes}
                render={(v) => (basico ? <MisOperaciones versionAjustes={v} /> : <PosicionesDiario versionAjustes={v} />)}
              />
            </div>
          </Stack>
        </Container>

        <SidebarNotificaciones />
      </MarcoGlobalProvider>
    </TickerCacheProvider>
  );
}
