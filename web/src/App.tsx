import { Badge, Button, Container, Drawer, Group, ScrollArea, Stack, Tabs, Text, Title } from '@mantine/core';
import { useState } from 'react';
import { BarraAjustes } from './ajustes/BarraAjustes';
import { TickerCacheProvider } from './cache/TickerCache';
import { EncabezadoGlobal } from './EncabezadoGlobal';
import { ErrorBoundary } from './ErrorBoundary';
import { GraficoEstructura } from './grafico/GraficoEstructura';
import { VolumenIndicadores } from './volumen/VolumenIndicadores';
import { SenalesCalibracion } from './senales/SenalesCalibracion';
import { PosicionesDiario } from './posiciones/PosicionesDiario';
import { SidebarNotificaciones } from './notificaciones/SidebarNotificaciones';
import { Portafolio } from './portafolio/Portafolio';
import { RadarDecision } from './radar/RadarDecision';
import { MarcoGlobalProvider, SelectorMarcoGlobal } from './marco/MarcoGlobal';

const CLAVE_PESTANA = 'warren.pestana';
const PESTANAS = ['radar', 'portafolio', 'volumen', 'grafico', 'senales', 'posiciones'] as const;
type Pestana = (typeof PESTANAS)[number];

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

export function App() {
  const [pestana, setPestana] = useState<Pestana>(pestanaInicial);
  const [ajustesAbiertos, setAjustesAbiertos] = useState(false);
  const [versionAjustes, setVersionAjustes] = useState(0);

  const cambiar = (valor: string | null) => {
    const p = (valor ?? 'radar') as Pestana;
    setPestana(p);
    try {
      window.localStorage.setItem(CLAVE_PESTANA, p);
    } catch {
      // Ignorado.
    }
  };

  return (
    <TickerCacheProvider versionAjustes={versionAjustes}>
      <MarcoGlobalProvider versionAjustes={versionAjustes} onCambiado={() => setVersionAjustes((v) => v + 1)}>
        <Container size="xl" py="lg">
          <Stack gap="md">
            <Group justify="space-between" align="center">
              <Title order={3}>🤖 Warren Strategy</Title>
              <Group gap={6} align="center">
                <Text size="sm" fw={500}>
                  ⏱️ Marco
                </Text>
                <SelectorMarcoGlobal />
              </Group>
              <Group gap="xs">
                <Badge variant="outline" color="gray" size="sm">
                  React + FastAPI
                </Badge>
                <Button size="xs" variant="light" onClick={() => setAjustesAbiertos(true)}>
                  ⚙️ Ajustes
                </Button>
              </Group>
            </Group>

            <EncabezadoGlobal
              versionAjustes={versionAjustes}
              onRefrescado={() => setVersionAjustes((v) => v + 1)}
              onIrAPosiciones={() => cambiar('posiciones')}
            />

            <Drawer
              opened={ajustesAbiertos}
              onClose={() => setAjustesAbiertos(false)}
              title="⚙️ Ajustes"
              position="left"
              size="md"
              scrollAreaComponent={ScrollArea.Autosize}
            >
              <BarraAjustes onGuardado={() => setVersionAjustes((v) => v + 1)} />
            </Drawer>

            <Tabs value={pestana} onChange={cambiar} keepMounted={false}>
              <Tabs.List>
                <Tabs.Tab value="radar">1️⃣ Radar y Decisión</Tabs.Tab>
                <Tabs.Tab value="portafolio">2️⃣ Portafolio</Tabs.Tab>
                <Tabs.Tab value="volumen">3️⃣ Volumen e Indicadores</Tabs.Tab>
                <Tabs.Tab value="grafico">4️⃣ Gráfico y Estructura</Tabs.Tab>
                <Tabs.Tab value="senales">5️⃣ Señales y Calibración</Tabs.Tab>
                <Tabs.Tab value="posiciones">6️⃣ Posiciones y Diario</Tabs.Tab>
              </Tabs.List>
              <Tabs.Panel value="radar" pt="md">
                <ErrorBoundary nombre="1️⃣ Radar y Decisión">
                  <RadarDecision versionAjustes={versionAjustes} />
                </ErrorBoundary>
              </Tabs.Panel>
              <Tabs.Panel value="portafolio" pt="md">
                <ErrorBoundary nombre="2️⃣ Portafolio">
                  <Portafolio versionAjustes={versionAjustes} onRadarCambiado={() => setVersionAjustes((v) => v + 1)} />
                </ErrorBoundary>
              </Tabs.Panel>
              <Tabs.Panel value="volumen" pt="md">
                <ErrorBoundary nombre="3️⃣ Volumen e Indicadores">
                  <VolumenIndicadores versionAjustes={versionAjustes} />
                </ErrorBoundary>
              </Tabs.Panel>
              <Tabs.Panel value="grafico" pt="md">
                <ErrorBoundary nombre="4️⃣ Gráfico y Estructura">
                  <GraficoEstructura versionAjustes={versionAjustes} />
                </ErrorBoundary>
              </Tabs.Panel>
              <Tabs.Panel value="senales" pt="md">
                <ErrorBoundary nombre="5️⃣ Señales y Calibración">
                  <SenalesCalibracion versionAjustes={versionAjustes} />
                </ErrorBoundary>
              </Tabs.Panel>
              <Tabs.Panel value="posiciones" pt="md">
                <ErrorBoundary nombre="6️⃣ Posiciones y Diario">
                  <PosicionesDiario versionAjustes={versionAjustes} />
                </ErrorBoundary>
              </Tabs.Panel>
            </Tabs>
          </Stack>
        </Container>

        <SidebarNotificaciones />
      </MarcoGlobalProvider>
    </TickerCacheProvider>
  );
}
