import { Badge, Button, Container, Drawer, Group, ScrollArea, Stack, Tabs, Text, Title } from '@mantine/core';
import { useState } from 'react';
import { BarraAjustes } from './ajustes/BarraAjustes';
import { GraficoEstructura } from './grafico/GraficoEstructura';
import { VolumenIndicadores } from './volumen/VolumenIndicadores';
import { SenalesCalibracion } from './senales/SenalesCalibracion';
import { PanelNotificaciones } from './notificaciones/PanelNotificaciones';
import { PESTANAS_PENDIENTES } from './pendientes/descripciones';
import { PestanaPendiente } from './pendientes/PestanaPendiente';
import { Portafolio } from './portafolio/Portafolio';
import { RadarDecision } from './radar/RadarDecision';

const CLAVE_PESTANA = 'warren.pestana';
const PESTANAS = ['radar', 'portafolio', 'volumen', 'grafico', 'senales', 'posiciones', 'notificaciones'] as const;
const ANCHAS: readonly string[] = ['radar', 'portafolio', 'volumen', 'grafico', 'senales', 'posiciones'];
type Pestana = (typeof PESTANAS)[number];

function pestanaInicial(): Pestana {
  try {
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
    <Container size={ANCHAS.includes(pestana) ? 'xl' : 'sm'} py="lg">
      <Stack gap="md">
        <Group justify="space-between" align="center">
          <div>
            <Title order={3}>🤖 Warren Strategy</Title>
            <Text size="xs" c="dimmed">
              Modo solo lectura
            </Text>
          </div>
          <Group gap="xs">
            <Badge variant="outline" color="gray" size="sm">
              Vista previa React
            </Badge>
            <Button size="xs" variant="light" onClick={() => setAjustesAbiertos(true)}>
              ⚙️ Ajustes
            </Button>
          </Group>
        </Group>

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
            <Tabs.Tab value="notificaciones">🔔 Notificaciones</Tabs.Tab>
          </Tabs.List>
          <Tabs.Panel value="radar" pt="md">
            <RadarDecision versionAjustes={versionAjustes} />
          </Tabs.Panel>
          <Tabs.Panel value="portafolio" pt="md">
            <Portafolio versionAjustes={versionAjustes} onRadarCambiado={() => setVersionAjustes((v) => v + 1)} />
          </Tabs.Panel>
          <Tabs.Panel value="volumen" pt="md">
            <VolumenIndicadores versionAjustes={versionAjustes} />
          </Tabs.Panel>
          <Tabs.Panel value="grafico" pt="md">
            <GraficoEstructura versionAjustes={versionAjustes} />
          </Tabs.Panel>
          <Tabs.Panel value="senales" pt="md">
            <SenalesCalibracion />
          </Tabs.Panel>
          {(['posiciones'] as const).map((id) => (
            <Tabs.Panel key={id} value={id} pt="md">
              <PestanaPendiente {...PESTANAS_PENDIENTES[id]} />
            </Tabs.Panel>
          ))}
          <Tabs.Panel value="notificaciones" pt="md">
            <PanelNotificaciones />
          </Tabs.Panel>
        </Tabs>
      </Stack>
    </Container>
  );
}
