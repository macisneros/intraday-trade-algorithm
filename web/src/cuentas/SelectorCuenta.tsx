import { ActionIcon, Alert, Badge, Button, Checkbox, Divider, Group, Loader, Menu, Modal, NumberInput, Overlay, Stack, Text, TextInput, Tooltip } from '@mantine/core';
import { useCallback, useEffect, useState } from 'react';
import { activarCuenta, cambiarCuenta, crearCuenta, ErrorApi, obtenerCuentas } from '../api/cliente';
import { MILES_CON_COMA } from '../tema';
import type { Cuenta, CuentasResponse } from './cuentaActual';

const MAX_NOMBRE = 30;
/** Lo que se espera a que la app vuelva a arrancar antes de decir que algo falla. */
const MAX_ESPERA_MS = 60_000;

const texto = (e: unknown) => (e instanceof Error ? e.message : 'error desconocido');
const abiertas = (n: number | null) => (n === null ? 'posiciones sin leer' : n === 1 ? '1 abierta' : `${n} abiertas`);

/** Espera a que la app esté ya con esa cuenta. Mientras arranca no responde: es lo normal. */
async function esperarCuenta(id: string): Promise<void> {
  const limite = Date.now() + MAX_ESPERA_MS;
  while (Date.now() < limite) {
    await new Promise((listo) => window.setTimeout(listo, 500));
    try {
      if ((await obtenerCuentas()).actual === id) return;
    } catch {
      // Todavía arrancando.
    }
  }
  throw new Error('la app tarda demasiado en volver a arrancar. Mira la ventana en la que la abriste');
}

/** 💼 Con qué cuenta se trabaja: cambiar, crear, renombrar y archivar. */
export function SelectorCuenta({ recargar = () => window.location.reload() }: { recargar?: () => void }) {
  const [datos, setDatos] = useState<CuentasResponse | null>(null);
  const [abierto, setAbierto] = useState<'nueva' | 'gestionar' | null>(null);
  const [cambiando, setCambiando] = useState('');
  const [error, setError] = useState('');

  const leer = useCallback(() => {
    obtenerCuentas()
      .then(setDatos)
      .catch((e) => {
        // Con una API anterior a las cuentas no hay nada que elegir.
        if (e instanceof ErrorApi && e.status !== 404) setError(e.message);
      });
  }, []);
  useEffect(leer, [leer]);

  const ir = async (c: Pick<Cuenta, 'id' | 'nombre'>) => {
    setAbierto(null);
    setError('');
    setCambiando(c.nombre);
    try {
      await activarCuenta(c.id);
      await esperarCuenta(c.id);
      recargar();
    } catch (e) {
      setCambiando('');
      setError(`No se pudo cambiar de cuenta: ${texto(e)}.`);
    }
  };

  const mensaje = error ? (
    <Text size="xs" c="red" maw={280} lineClamp={2} title={error}>
      ⚠️ {error}
    </Text>
  ) : null;
  if (!datos) return mensaje;
  const actual = datos.cuentas.find((c) => c.id === datos.actual);
  const vivas = datos.cuentas.filter((c) => !c.archivada);

  return (
    <>
      <Menu position="bottom-start" withinPortal shadow="md" onOpen={leer}>
        <Menu.Target>
          <Tooltip label="Cuenta con la que trabajas. Cada una tiene sus posiciones, Diario, capital, Radar, ajustes y avisos." multiline w={260} withArrow>
            <Button size="xs" variant="default" aria-label="Cuenta">
              💼 {actual?.nombre ?? 'Cuenta'} ▾
            </Button>
          </Tooltip>
        </Menu.Target>
        <Menu.Dropdown>
          {vivas.map((c) => (
            <Menu.Item
              key={c.id}
              disabled={c.id !== datos.actual && !datos.puede_cambiar}
              onClick={() => (c.id === datos.actual ? undefined : void ir(c))}
              rightSection={
                <Text size="xs" c="dimmed">
                  {abiertas(c.abiertas)}
                </Text>
              }
            >
              {c.id === datos.actual ? '✓ ' : ''}
              {c.nombre}
            </Menu.Item>
          ))}
          {datos.puede_cambiar ? null : <Menu.Label>Para cambiar, abre la app con iniciar.sh o iniciar.bat</Menu.Label>}
          <Menu.Divider />
          <Menu.Item onClick={() => setAbierto('nueva')}>➕ Nueva cuenta</Menu.Item>
          <Menu.Item onClick={() => setAbierto('gestionar')}>✏️ Renombrar o archivar</Menu.Item>
        </Menu.Dropdown>
      </Menu>
      {mensaje}
      <Modal opened={abierto === 'nueva'} onClose={() => setAbierto(null)} title="➕ Nueva cuenta" zIndex={450}>
        <NuevaCuenta
          deAhora={actual?.nombre ?? 'esta'}
          puedeAbrir={datos.puede_cambiar}
          onCreada={(r, nombre) => {
            setDatos(r);
            if (r.creada && r.puede_cambiar) void ir({ id: r.creada, nombre });
            else setAbierto(null);
          }}
        />
      </Modal>
      <Modal opened={abierto === 'gestionar'} onClose={() => setAbierto(null)} title="💼 Cuentas" zIndex={450}>
        <Stack gap="sm">
          {datos.cuentas.map((c) => (
            <FilaCuenta key={c.id} cuenta={c} esActual={c.id === datos.actual} onCambiada={setDatos} />
          ))}
          <Text size="xs" c="dimmed">
            Una cuenta archivada no se vigila ni avisa, pero conserva su Diario y puedes recuperarla cuando quieras.
          </Text>
        </Stack>
      </Modal>
      {cambiando ? (
        <Overlay fixed zIndex={1000} backgroundOpacity={0.85} blur={3} center>
          <Stack align="center" gap="xs" role="status">
            <Loader />
            <Text>Abriendo la cuenta «{cambiando}»…</Text>
          </Stack>
        </Overlay>
      ) : null}
    </>
  );
}

function NuevaCuenta({ deAhora, puedeAbrir, onCreada }: { deAhora: string; puedeAbrir: boolean; onCreada: (r: CuentasResponse, nombre: string) => void }) {
  const [nombre, setNombre] = useState('');
  const [capital, setCapital] = useState<number | string>('');
  const [copiar, setCopiar] = useState(true);
  const [ocupado, setOcupado] = useState(false);
  const [error, setError] = useState('');
  const monto = Number(capital);

  const crear = async () => {
    setOcupado(true);
    setError('');
    try {
      onCreada(await crearCuenta(nombre.trim(), monto, copiar), nombre.trim());
    } catch (e) {
      setError(texto(e));
    } finally {
      setOcupado(false);
    }
  };

  return (
    <Stack gap="sm">
      <TextInput label="Nombre" placeholder="Swing" value={nombre} maxLength={MAX_NOMBRE} onChange={(e) => setNombre(e.currentTarget.value)} data-autofocus />
      <NumberInput label="Capital inicial ($)" placeholder="10,000" value={capital} onChange={setCapital} min={0} decimalScale={2} allowNegative={false} {...MILES_CON_COMA} />
      <Checkbox
        label={`Copiar el Radar, los ajustes y los Chunckies de «${deAhora}»`}
        description="Sin sus operaciones, alertas de precio ni portafolios. Sin marcar, empieza con los ajustes de fábrica."
        checked={copiar}
        onChange={(e) => setCopiar(e.currentTarget.checked)}
      />
      <Text size="xs" c="dimmed">
        Se vigila aunque tengas otra abierta y sus avisos llegan al móvil con su nombre. Los del navegador se ven al abrirla.
      </Text>
      {error ? <Alert color="red">{error}</Alert> : null}
      <Button onClick={() => void crear()} loading={ocupado} disabled={!nombre.trim() || !(monto >= 1)}>
        {puedeAbrir ? 'Crear y abrir' : 'Crear'}
      </Button>
    </Stack>
  );
}

function FilaCuenta({ cuenta, esActual, onCambiada }: { cuenta: Cuenta; esActual: boolean; onCambiada: (r: CuentasResponse) => void }) {
  const [nombre, setNombre] = useState(cuenta.nombre);
  const [ocupado, setOcupado] = useState(false);
  const [error, setError] = useState('');
  const limpio = nombre.trim();
  const cambiado = limpio !== '' && limpio !== cuenta.nombre;

  const guardar = async (cambios: { nombre?: string; archivada?: boolean }) => {
    setOcupado(true);
    setError('');
    try {
      onCambiada(await cambiarCuenta(cuenta.id, cambios));
    } catch (e) {
      setError(texto(e));
    } finally {
      setOcupado(false);
    }
  };

  // La principal y la que está abierta no se archivan.
  const archivable = cuenta.id !== 'principal' && !esActual;
  return (
    <Stack gap={4}>
      <Group gap="xs" wrap="nowrap">
        <TextInput
          style={{ flex: 1 }}
          size="xs"
          aria-label={`Nombre de ${cuenta.nombre}`}
          value={nombre}
          maxLength={MAX_NOMBRE}
          onChange={(e) => setNombre(e.currentTarget.value)}
          onKeyDown={(e) => (e.key === 'Enter' && cambiado ? void guardar({ nombre: limpio }) : undefined)}
        />
        {cambiado ? (
          <Tooltip label="Guardar el nombre">
            <ActionIcon variant="light" color="teal" loading={ocupado} aria-label={`Guardar el nombre de ${cuenta.nombre}`} onClick={() => void guardar({ nombre: limpio })}>
              ✓
            </ActionIcon>
          </Tooltip>
        ) : null}
        {esActual ? <Badge variant="light">Abierta</Badge> : null}
        {archivable ? (
          <Button size="xs" variant="default" loading={ocupado} onClick={() => void guardar({ archivada: !cuenta.archivada })}>
            {cuenta.archivada ? 'Recuperar' : 'Archivar'}
          </Button>
        ) : null}
      </Group>
      {error ? (
        <Text size="xs" c="red">
          {error}
        </Text>
      ) : null}
      <Divider />
    </Stack>
  );
}
