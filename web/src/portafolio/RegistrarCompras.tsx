import { useState } from 'react';
import { Alert, Button, Checkbox, Group, Modal, NumberInput, Stack, Table, Text, Tooltip } from '@mantine/core';
import { ErrorApi, registrarComprasPortafolio } from '../api/cliente';
import { avisarPosicionesCambiadas } from '../basico/recargaSenales';
import { fmtDinero } from './formato';
import type { CompraPropuesta, Seguimiento } from './seguimiento';

type Suyo = Pick<Seguimiento, 'libre' | 'vender'> | null;

type Campo = 'acciones' | 'precio' | 'sl' | 'tp';
type Fila = Omit<CompraPropuesta, Campo> & { marcada: boolean } & Record<Campo, number | string>;

const COLUMNAS: { id: Campo | 'ticker' | 'dinero'; titulo: string; ayuda: string }[] = [
  { id: 'ticker', titulo: 'Activo', ayuda: 'Símbolo del activo y, si entras por partes, cuál le toca. Cada activo va a su ritmo.' },
  { id: 'acciones', titulo: 'Acciones', ayuda: 'Las que compraste. Si la app sabe cuántas tocan, vienen puestas: cámbialas si fueron otras.' },
  { id: 'precio', titulo: 'Precio pagado', ayuda: 'A cuánto compraste. Viene el último precio: cámbialo por el de tu bróker.' },
  { id: 'sl', titulo: 'Stop', ayuda: 'Stop Loss. La app te avisa si el precio lo toca. Vacío, no avisa.' },
  { id: 'tp', titulo: 'Objetivo', ayuda: 'Take Profit. La app te avisa si el precio lo toca. Vacío, no avisa.' },
  { id: 'dinero', titulo: 'Dinero', ayuda: 'Acciones por precio pagado.' },
];
const valor = (v: number | string) => Number(v) || 0;
const redondo = (v: number | null) => (v === null ? '' : Number(v.toFixed(2)) || v);
const detalle = (f: Fila) => (f.parte ? `Parte ${f.parte.n} de ${f.parte.de}` : f.suma ? 'Se suma a lo que ya tienes' : '');

/** 📝 Pop-up con las compras que tocan, ya rellenas (o con sus activos sin las acciones, si no se sabe): se marcan las que ya se hicieron y se apuntan como posiciones del portafolio. */
function PopUp({ id, compras, libre, suyo, conGestion, onCerrar, onHecho }: { id: string; compras: CompraPropuesta[]; libre: number | null; suyo: Suyo; conGestion: boolean; onCerrar: () => void; onHecho: (texto: string) => void }) {
  // Se fijan al abrir: si llega otro precio mientras escribes, no se pisa lo tuyo.
  const [filas, setFilas] = useState<Fila[]>(() => compras.map((c) => ({ ...c, marcada: false, acciones: c.acciones ?? '', precio: redondo(c.precio), sl: redondo(c.sl), tp: redondo(c.tp) })));
  const [verStop, setVerStop] = useState(false);
  const conStop = conGestion && verStop;
  const [enviando, setEnviando] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const cambiar = (i: number, p: Partial<Fila>) => setFilas((fs) => fs.map((f, j) => (j === i ? { ...f, ...p } : f)));

  const van = filas.filter((f) => f.marcada);
  const falta = van.some((f) => !(valor(f.acciones) > 0 && valor(f.precio) > 0));
  const dinero = (f: Fila) => valor(f.acciones) * valor(f.precio);
  const total = van.reduce((s, f) => s + dinero(f), 0);
  const deCuenta = libre !== null && total > libre + 0.01 ? total - libre : 0;
  // Unos centavos por haber pagado algo más que el último precio no cuentan.
  const deSuyo = suyo && total > suyo.libre * 1.01 + 0.01 ? total - suyo.libre : 0;
  const seVaDe = Math.max(deCuenta, deSuyo);
  const columnas = COLUMNAS.filter((c) => conStop || (c.id !== 'sl' && c.id !== 'tp'));
  const registrar = async () => {
    setEnviando(true);
    setError(null);
    try {
      const r = await registrarComprasPortafolio(
        id,
        van.map(({ ticker, venta, acciones, precio, sl, tp, tenia }) => ({ ticker, venta, tenia, acciones: valor(acciones), precio: valor(precio), sl: (conGestion && valor(sl)) || null, tp: (conGestion && valor(tp)) || null })),
      );
      onHecho([r.mensaje, r.aviso].filter(Boolean).join(' '));
    } catch (e) {
      setError(e instanceof ErrorApi ? e.message : 'No llegó la respuesta de la app. Puedes volver a pulsar: lo que ya se haya apuntado no se repite.');
      setEnviando(false);
      // Puede que sí se apuntara, o que otra pestaña cambiara las posiciones.
      avisarPosicionesCambiadas();
    }
  };

  const celda = (f: Fila, i: number, campo: Campo) => {
    const esStop = campo === 'sl' || campo === 'tp';
    if (esStop && f.suma) return 'El que ya tiene';
    if (!f.marcada) return f[campo] === '' ? '-' : campo === 'acciones' ? f.acciones : fmtDinero(valor(f[campo]));
    return (
      <NumberInput
        size="xs"
        hideControls
        min={0}
        decimalScale={4}
        prefix={campo === 'acciones' ? undefined : '$'}
        aria-label={`${COLUMNAS.find((c) => c.id === campo)?.titulo} de ${f.ticker}`}
        value={f[campo]}
        error={!esStop && !(valor(f[campo]) > 0)}
        // Tal como se escribe: a medias, «0» y «0.» aún no son un número válido, pero no se borran.
        onChange={(v) => cambiar(i, { [campo]: v })}
      />
    );
  };

  return (
    <Modal opened onClose={onCerrar} title="📝 Registrar compras" size={conStop ? 'xl' : 'lg'}>
      <Stack gap="sm">
        <Text size="sm">Marca lo que ya compraste en tu bróker y pon lo que pagaste. La app no compra nada.</Text>
        <Table fz="sm" verticalSpacing="xs" aria-label="Compras del portafolio">
          <Table.Thead>
            <Table.Tr>
              <Table.Th w={36}>
                <Checkbox
                  size="xs"
                  aria-label="Marcar todas"
                  checked={van.length === filas.length}
                  indeterminate={van.length > 0 && van.length < filas.length}
                  onChange={(e) => {
                    const marcada = e.currentTarget.checked;
                    setFilas((fs) => fs.map((f) => ({ ...f, marcada })));
                  }}
                />
              </Table.Th>
              {columnas.map((c) => (
                <Table.Th key={c.id} ta={c.id === 'dinero' ? 'right' : undefined}>
                  <Tooltip label={c.ayuda} multiline w={260} withArrow openDelay={250} events={{ hover: true, focus: true, touch: true }}>
                    <span>{c.titulo}</span>
                  </Tooltip>
                </Table.Th>
              ))}
            </Table.Tr>
          </Table.Thead>
          <Table.Tbody>
            {filas.map((f, i) => (
              // Sin marcar, se marca pulsando en cualquier sitio de la fila.
              <Table.Tr key={`${f.ticker}-${f.venta}`} h={56} c={f.marcada ? undefined : 'dimmed'} style={f.marcada ? undefined : { cursor: 'pointer' }} onClick={f.marcada ? undefined : () => cambiar(i, { marcada: true })}>
                <Table.Td onClick={(e) => e.stopPropagation()}>
                  <Checkbox size="xs" aria-label={`Ya compré ${f.ticker}`} checked={f.marcada} onChange={(e) => cambiar(i, { marcada: e.currentTarget.checked })} />
                </Table.Td>
                <Table.Td>
                  <Text size="sm" fw={700} c="var(--mantine-color-text)">
                    {f.ticker}
                    {f.venta ? ' (venta)' : ''}
                  </Text>
                  {detalle(f) ? (
                    <Text size="xs" c="dimmed">
                      {detalle(f)}
                    </Text>
                  ) : null}
                </Table.Td>
                {columnas.flatMap((c) =>
                  c.id === 'ticker' || c.id === 'dinero' ? [] : [
                    <Table.Td key={c.id} w={c.id === 'acciones' ? 110 : 125}>
                      {celda(f, i, c.id)}
                    </Table.Td>,
                  ],
                )}
                <Table.Td ta="right" style={{ whiteSpace: 'nowrap' }}>
                  {dinero(f) ? fmtDinero(dinero(f)) : '-'}
                </Table.Td>
              </Table.Tr>
            ))}
          </Table.Tbody>
        </Table>
        {seVaDe ? (
          <Alert color="red" variant="light" p="xs">
            {deSuyo >= deCuenta
              ? `Son ${fmtDinero(deSuyo)} más de lo que le queda a este portafolio (${fmtDinero(suyo?.libre ?? 0)}): el resto de su capital ya está invertido.${suyo?.vender.length ? ` Vende antes lo que sobra de ${suyo.vender.join(', ')} y apúntalo en Posiciones.` : ' Para registrarla, sube antes el capital del portafolio.'}`
              : `Son ${fmtDinero(deCuenta)} más de lo que te queda libre (${fmtDinero(libre ?? 0)}): el resto de tu capital ya está en tus posiciones abiertas.`}
          </Alert>
        ) : null}
        {error ? (
          <Alert color="red" variant="light" p="xs">
            {error}
          </Alert>
        ) : null}
        <Group justify="space-between">
          <Text size="sm">Total de lo marcado</Text>
          <Text size="sm" fw={700} data-testid="total-compras">
            {fmtDinero(total)}
          </Text>
        </Group>
        <Group justify="space-between">
          {conGestion && filas.some((f) => !f.suma) ? (
            <Button size="compact-xs" variant="subtle" onClick={() => setVerStop(!verStop)}>
              {conStop ? 'Ocultar Stop y objetivo' : filas.some((f) => !f.suma && (f.sl !== '' || f.tp !== '')) ? '✏️ Cambiar Stop y objetivo' : '✏️ Poner Stop y objetivo'}
            </Button>
          ) : (
            <span />
          )}
          <Group gap="xs">
            <Button size="xs" variant="default" disabled={enviando} onClick={onCerrar}>
              Cancelar
            </Button>
            <Button size="xs" loading={enviando} disabled={!van.length || falta || seVaDe > 0} onClick={() => void registrar()}>
              {van.length ? `Registrar ${van.length} ${van.length === 1 ? 'compra' : 'compras'}` : 'Marca alguna compra'}
            </Button>
          </Group>
        </Group>
      </Stack>
    </Modal>
  );
}

/** `conGestion`: con 💼 Gestión de Riesgo apagada no hay Stop ni objetivo. `alDia`: false mientras `compras` aún no cuenta lo que se acaba de registrar. `libre`: lo que queda del capital de la cuenta; `suyo`, del
 * capital del portafolio, con lo que hay que vender de él. */
export function RegistrarCompras({
  id,
  compras,
  libre,
  suyo,
  conGestion,
  alDia,
  onHecho,
}: {
  id: string;
  compras: CompraPropuesta[];
  libre: number | null;
  suyo: Suyo;
  conGestion: boolean;
  alDia: boolean;
  onHecho: (texto: string) => void;
}) {
  const [abierto, setAbierto] = useState(false);
  return (
    <>
      {compras.length ? (
        <Button size="xs" variant="light" disabled={!alDia} onClick={() => setAbierto(true)}>
          📝 Registrar compras
        </Button>
      ) : null}
      {abierto ? (
        <PopUp
          id={id}
          compras={compras}
          libre={libre}
          suyo={suyo}
          conGestion={conGestion}
          onCerrar={() => setAbierto(false)}
          onHecho={(t) => {
            setAbierto(false);
            onHecho(t);
          }}
        />
      ) : null}
    </>
  );
}
