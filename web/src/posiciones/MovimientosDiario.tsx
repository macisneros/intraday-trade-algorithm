import { useCallback, useEffect, useState, type ReactNode } from 'react';
import { Accordion, ActionIcon, Button, Group, Paper, Popover, SimpleGrid, Stack, Table, Text, TextInput, Tooltip } from '@mantine/core';
import { apuntarMovimientoCapital, borrarMovimientoCapital, notaMovimientoCapital, obtenerMovimientosCapital } from '../api/cliente';
import type { CapitalSinApuntar, MovimientoCapital, MovimientosCapitalResponse } from '../api/tipos';
import { avisarPosicionesCambiadas, EVENTO_POSICIONES_CAMBIADAS } from '../basico/recargaSenales';
import { fmtDinero } from '../portafolio/formato';
import { CurvaGanancia } from './CurvaGanancia';

const COLUMNAS: [string, string][] = [
  ['Fecha', 'Cuándo lo apuntaste (hora de Nueva York).'],
  [
    'Tipo',
    'Depósito: dinero que metiste en la cuenta. Retiro: dinero que sacaste. Ajuste: corregiste el capital (✏️ Corregir o 🏁 Capital inicial), p. ej. para cuadrarlo con tu bróker. Se hacen en 💼 Gestión de Riesgo. Un 🔄 reinicio de la cuenta no sale aquí: solo aplica sus cambios.',
  ],
  ['Monto', 'Cuánto subió o bajó el capital. No cuenta como ganancia ni como pérdida: el % de la tarjeta «Capital» y de la curva lo deja fuera.'],
  ['Capital', 'El capital de 💼 Gestión de Riesgo justo después.'],
  ['Nota', 'Para qué fue, si lo quieres recordar. Se guarda al salir del campo.'],
  [
    'Opciones',
    '🗑️ Borrarlo: deshace lo que movió del capital (devuelve un retiro, quita un depósito o deshace un ajuste). Uno apuntado después (📝) solo se quita de la lista: tu capital ya lo llevaba.',
  ],
];

const sube = (m: MovimientoCapital) => m.tipo === 'deposito' || ((m.tipo === 'ajuste' || m.tipo === 'reinicio') && !m.baja);
const conSigno = (m: MovimientoCapital) => (sube(m) ? m.monto : -m.monto);
const usdSigno = (v: number) => `${v < 0 ? '−' : '+'}${fmtDinero(Math.abs(v))}`;

/** 💵 La curva de esta vista: solo lo que metiste, sacaste o corregiste, acumulado desde $0 (sin operaciones). */
function curvaMovimientos(lista: MovimientoCapital[]) {
  const orden = [...lista].sort((a, b) => a.ts.localeCompare(b.ts));
  let acum = 0;
  return [
    { etiqueta: 'Inicio', acumulado: 0, detalle: 'Antes de tu primer depósito, retiro o corrección' },
    ...orden.map((m) => {
      acum = Math.round((acum + conSigno(m)) * 100) / 100;
      return {
        etiqueta: TIPO[m.tipo],
        acumulado: acum,
        fecha: m.ts.slice(0, 10),
        movimiento: conSigno(m),
        detalle: [`${TIPO[m.tipo]}: ${usdSigno(conSigno(m))}`, `${m.ts.slice(0, 16).replace('T', ' ')} NY`, ...(m.nota ? [m.nota] : [])].join(' · '),
      };
    }),
  ];
}
const TIPO = {
  deposito: '➕ Depósito',
  retiro: '➖ Retiro',
  ajuste: '✏️ Ajuste',
  reinicio: '🔄 Reinicio',
} as const;

const fechaCorta = (iso: string) => `${iso.slice(8, 10)}/${iso.slice(5, 7)}`;

/** 📝 Los cambios del capital que nadie apuntó: se dicen y se dejan escritos como depósito, retiro o corrección, sin tocar el capital. */
function SinApuntar({
  huecos,
  capitalAhora,
  desactivado,
  alApuntar,
}: {
  huecos: CapitalSinApuntar[];
  capitalAhora: number;
  desactivado: boolean;
  alApuntar: (r: MovimientosCapitalResponse) => void;
}) {
  const [nota, setNota] = useState<Record<string, string>>({});
  const [enviando, setEnviando] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  if (!huecos.length) return null;
  const apuntar = async (h: CapitalSinApuntar, tipo: 'deposito' | 'retiro' | 'ajuste' | 'nada') => {
    setError(null);
    setEnviando(h.desde);
    try {
      alApuntar(await apuntarMovimientoCapital(h.desde, tipo, nota[h.desde] ?? ''));
    } catch (e) {
      setError(e instanceof Error ? e.message : 'No se pudo apuntar.');
    } finally {
      setEnviando(null);
    }
  };
  return (
    <Paper withBorder p="xs" radius="md" style={{ borderColor: 'var(--mantine-color-yellow-7)' }}>
      <Stack gap={6}>
        {huecos.map((h) => {
          const sube = h.monto > 0;
          const cuando = h.hasta ? `entre tus cierres del ${fechaCorta(h.desde)} y del ${fechaCorta(h.hasta)}` : `después de tu último cierre (${fechaCorta(h.desde)})`;
          return (
            <Stack key={h.desde} gap={4}>
              <Text size="xs">
                📝 {cuando}, tu capital {sube ? 'subió' : 'bajó'} <b>{fmtDinero(Math.abs(h.monto))}</b> sin que lo explique ninguna operación ni
                movimiento apuntado: es el «⚖️ Ajuste» de la curva. Dime qué fue y lo apunto, sin cambiar tu capital, o quítalo si no pasó nada.
              </Text>
              <Group gap="xs" wrap="wrap">
                <TextInput
                  size="xs"
                  placeholder="Nota (opcional), p. ej. comisión"
                  maxLength={200}
                  value={nota[h.desde] ?? ''}
                  onChange={(e) => {
                    const v = e.currentTarget.value;
                    setNota((n) => ({ ...n, [h.desde]: v }));
                  }}
                  aria-label={`Nota del cambio del capital del ${h.fecha}`}
                  style={{ flex: 1, minWidth: 180 }}
                />
                <Tooltip label={sube ? 'Dinero que metiste en la cuenta.' : 'Dinero que sacaste de la cuenta (también una comisión o un cargo).'} withArrow multiline w={260}>
                  <Button size="compact-xs" variant="light" disabled={desactivado} loading={enviando === h.desde} onClick={() => void apuntar(h, sube ? 'deposito' : 'retiro')}>
                    {sube ? '➕ Fue un depósito' : '➖ Fue un retiro'}
                  </Button>
                </Tooltip>
                <Tooltip label="El capital estaba mal apuntado: cuenta desde el principio, como ✏️ Corregir." withArrow multiline w={260}>
                  <Button size="compact-xs" variant="light" color="gray" disabled={desactivado} loading={enviando === h.desde} onClick={() => void apuntar(h, 'ajuste')}>
                    ✏️ Fue una corrección
                  </Button>
                </Tooltip>
                <Tooltip
                  label={
                    h.hasta
                      ? 'No pasó nada: el capital que guardaron tus cierres de después estaba mal. Lo quito de ellos sin cambiar tu capital de ahora (si había otro aviso igual al revés tras tu último cierre, desaparece también).'
                      : `No pasó nada: deshago este cambio y tu capital vuelve a ${fmtDinero(capitalAhora - h.monto)}, lo que dejó tu último cierre.`
                  }
                  withArrow
                  multiline
                  w={300}
                >
                  <Button size="compact-xs" variant="light" color="red" disabled={desactivado} loading={enviando === h.desde} onClick={() => void apuntar(h, 'nada')}>
                    🧹 No pasó nada
                  </Button>
                </Tooltip>
              </Group>
            </Stack>
          );
        })}
        {error ? (
          <Text size="xs" c="red">
            {error}
          </Text>
        ) : null}
      </Stack>
    </Paper>
  );
}

/** 💵 Depósitos, retiros y ajustes de la cuenta, en el Diario: plegados o, con `enVista`, en su propia vista del selector. */
export function MovimientosDiario({
  desactivado = false,
  enVista = false,
  selector = null,
}: {
  desactivado?: boolean;
  enVista?: boolean;
  /** En su vista: el selector del Diario, que va debajo de sus tarjetas y su curva, como en las otras vistas. */
  selector?: ReactNode;
}) {
  const [lista, setLista] = useState<MovimientoCapital[] | null>(null);
  const [huecos, setHuecos] = useState<CapitalSinApuntar[]>([]);
  const [capitalAhora, setCapitalAhora] = useState(0);
  const [error, setError] = useState<string | null>(null);
  const recibir = (r: MovimientosCapitalResponse) => {
    // 🔄 Los reinicios no dejan fila: solo aplican sus cambios.
    setLista(r.movimientos.filter((m) => m.tipo !== 'reinicio'));
    setHuecos(r.sin_apuntar ?? []);
    setCapitalAhora(r.capital ?? 0);
  };

  const cargar = useCallback(async () => {
    try {
      recibir(await obtenerMovimientosCapital());
    } catch {
      setLista((l) => l ?? []);
    }
  }, []);

  useEffect(() => {
    void cargar();
    const onCambio = () => void cargar();
    window.addEventListener(EVENTO_POSICIONES_CAMBIADAS, onCambio);
    return () => window.removeEventListener(EVENTO_POSICIONES_CAMBIADAS, onCambio);
  }, [cargar]);

  const borrar = async (m: MovimientoCapital) => {
    setError(null);
    try {
      recibir(await borrarMovimientoCapital(m.id));
      window.dispatchEvent(new CustomEvent('warren:config-actualizada'));
      avisarPosicionesCambiadas();
    } catch (e) {
      setError(e instanceof Error ? e.message : 'No se pudo borrar.');
    }
  };

  const guardarNota = async (m: MovimientoCapital, nota: string) => {
    if (nota.trim() === (m.nota ?? '')) return;
    try {
      recibir(await notaMovimientoCapital(m.id, nota));
    } catch (e) {
      setError(e instanceof Error ? e.message : 'No se pudo guardar la nota.');
    }
  };

  const apuntados = (r: MovimientosCapitalResponse) => {
    recibir(r);
    // La curva del Diario deja de enseñar el «⚖️ Ajuste».
    avisarPosicionesCambiadas();
  };
  const avisoHuecos = <SinApuntar huecos={huecos} capitalAhora={capitalAhora} desactivado={desactivado} alApuntar={apuntados} />;

  if (enVista && lista && !lista.length) {
    return (
      <>
        {selector}
        {avisoHuecos}
        <Text size="sm" c="dimmed">
          Aún no has hecho depósitos, retiros ni correcciones del capital. Se hacen con ➕ Depositar, ➖ Retirar y ✏️ Corregir en 💼 Gestión de Riesgo.
        </Text>
      </>
    );
  }
  if (!lista?.length) return enVista ? <>{selector}</> : huecos.length ? avisoHuecos : null;
  const metido = lista.reduce((acc, m) => acc + conSigno(m), 0);
  const suma = (f: (m: MovimientoCapital) => boolean) => lista.filter(f).reduce((acc, m) => acc + conSigno(m), 0);
  const tarjetas: [string, number, string][] = [
    ['Depósitos', suma((m) => m.tipo === 'deposito'), 'Todo lo que metiste en la cuenta.'],
    ['Retiros', suma((m) => m.tipo === 'retiro'), 'Todo lo que sacaste de la cuenta.'],
    [
      'Correcciones',
      suma((m) => m.tipo === 'ajuste'),
      'Lo que subiste o bajaste el capital con ✏️ Corregir y 🏁 Capital inicial, en neto. Una corrección mueve la curva del Diario en su fecha; la del capital inicial, desde el principio.',
    ],
    ['Neto', metido, 'Depósitos menos retiros, más correcciones. No es ganancia ni pérdida: no cuenta en el % de tu capital.'],
  ];
  const titulo = `💵 Depósitos, retiros y ajustes (${lista.length}) · ${metido >= 0 ? 'subió' : 'bajó'} ${fmtDinero(Math.abs(metido))} en total`;

  const contenido = (
    <>
      {enVista ? null : avisoHuecos}
      {error ? (
        <Text size="xs" c="red" mb="xs">
          {error}
        </Text>
      ) : null}
      <Table.ScrollContainer minWidth={600} type="native">
        <Table striped withTableBorder withColumnBorders fz="xs" className="tabla-radar" aria-label="Depósitos y retiros">
          <Table.Thead>
            <Table.Tr>
              {COLUMNAS.map(([c, ayuda]) => (
                <Table.Th key={c}>
                  <Tooltip label={ayuda} multiline w={300} withArrow openDelay={250}>
                    <span>{c}</span>
                  </Tooltip>
                </Table.Th>
              ))}
            </Table.Tr>
          </Table.Thead>
          <Table.Tbody>
            {lista.map((m) => (
              <Table.Tr key={m.id}>
                <Table.Td>{m.ts.slice(0, 16).replace('T', ' ')}</Table.Td>
                <Table.Td>
                  {TIPO[m.tipo]}
                  {m.apuntado ? (
                    <Tooltip label="Apuntado después: tu capital ya lo llevaba, así que apuntarlo no lo cambió. La fecha es la del cierre anterior, porque no se sabe cuándo fue." withArrow multiline w={280}>
                      <span> 📝</span>
                    </Tooltip>
                  ) : null}
                </Table.Td>
                <Table.Td c={sube(m) ? 'teal' : 'orange'}>
                  {sube(m) ? '+' : '−'}
                  {fmtDinero(m.monto)}
                </Table.Td>
                <Table.Td>{m.despues === undefined ? '-' : fmtDinero(m.despues)}</Table.Td>
                <Table.Td>
                  <TextInput
                    key={`${m.id}:${m.nota}`}
                    size="xs"
                    variant="unstyled"
                    placeholder="Añadir nota"
                    maxLength={200}
                    defaultValue={m.nota}
                    aria-label={`Nota del ${TIPO[m.tipo]} del ${m.ts.slice(0, 10)}`}
                    onBlur={(e) => void guardarNota(m, e.currentTarget.value)}
                  />
                </Table.Td>
                <Table.Td>
                  <Popover withArrow width={260} position="left">
                    <Popover.Target>
                      <ActionIcon
                        size="sm"
                        variant="subtle"
                        color="red"
                        disabled={desactivado}
                        aria-label={`Borrar ${TIPO[m.tipo]} del ${m.ts.slice(0, 10)}`}
                      >
                        🗑️
                      </ActionIcon>
                    </Popover.Target>
                    <Popover.Dropdown>
                      <Text size="xs" mb="xs">
                        {m.apuntado
                          ? 'Se quitará de la lista sin cambiar tu capital, y la curva volverá a enseñarlo como «⚖️ Ajuste».'
                          : sube(m)
                            ? `Se quitarán ${fmtDinero(m.monto)} de tu capital.`
                            : `Se devolverán ${fmtDinero(m.monto)} a tu capital.`}
                      </Text>
                      <Group justify="flex-end">
                        <Button size="compact-xs" color="red" onClick={() => void borrar(m)}>
                          Borrar
                        </Button>
                      </Group>
                    </Popover.Dropdown>
                  </Popover>
                </Table.Td>
              </Table.Tr>
            ))}
          </Table.Tbody>
        </Table>
      </Table.ScrollContainer>
    </>
  );

  if (enVista) {
    return (
      <Stack gap="xs">
        {/* Solo lo que metiste, sacaste o corregiste: nada de operaciones. */}
        <SimpleGrid cols={{ base: 2, md: 4 }}>
          {tarjetas.map(([nombre, valor, ayuda]) => (
            <Paper key={nombre} withBorder p="xs" radius="md">
              <Tooltip label={ayuda} multiline w={280} withArrow openDelay={250}>
                <Text size="xs" c="dimmed">
                  {nombre}
                </Text>
              </Tooltip>
              <Text fw={700} size="xl">
                {Math.abs(valor) < 0.005 ? fmtDinero(0) : usdSigno(valor)}
              </Text>
            </Paper>
          ))}
        </SimpleGrid>
        <CurvaGanancia puntos={curvaMovimientos(lista)} deMovimientos />
        {selector}
        {avisoHuecos}
        <Text fw={700} size="sm">
          {titulo}
        </Text>
        {contenido}
      </Stack>
    );
  }
  return (
    <Accordion variant="contained">
      <Accordion.Item value="movimientos" bg="var(--item-filled-color)">
        <Accordion.Control>{titulo}</Accordion.Control>
        <Accordion.Panel>{contenido}</Accordion.Panel>
      </Accordion.Item>
    </Accordion>
  );
}
