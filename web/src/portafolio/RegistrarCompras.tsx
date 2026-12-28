import { useMemo, useState } from 'react';
import { Alert, Button, Checkbox, Group, Modal, NumberInput, Stack, Table, Text, TextInput, Tooltip } from '@mantine/core';
import { ErrorApi, registrarComprasPortafolio } from '../api/cliente';
import { avisarPosicionesCambiadas } from '../basico/recargaSenales';
import { accionesDeMonto } from '../posiciones/planEntrada';
import { MILES_CON_COMA } from '../tema';
import { fmtDinero } from './formato';
import type { CompraPropuesta, Seguimiento } from './seguimiento';
import { nivelesMal as reglaNiveles } from '../posiciones/niveles';
import { ahoraNy, clasePar, motivoFueraDeMercado, redondearCantidad, redondearPrecio, textoPrecio } from '../util/pares';
import type { DiasBolsa } from '../api/tipos';
import { comisionEnviada } from '../posiciones/comision';

type Suyo = Pick<Seguimiento, 'libre' | 'vender'> | null;

type Campo = 'acciones' | 'precio' | 'sl' | 'tp' | 'dinero';
/** De `acciones` y `dinero` se escribe una, y la otra sale de ella. */
type Fila = Omit<CompraPropuesta, Campo> & {
  marcada: boolean;
  /** La app aún no sabía su Stop, y no lo has tocado. */
  sinStop: boolean;
  /** Has cambiado su Stop u objetivo: en una que se suma a una posición abierta, pasan a ser los de ella. */
  tocaStop: boolean;
  /** Cuál de los dos escribiste tú: ese se queda como lo dejaste al cambiar el precio; el otro sigue al precio. */
  tocados: { sl: boolean; tp: boolean };
  /** El Stop y el objetivo que propuso la app y el precio del que salen: con otro precio pagado se cuentan siempre desde aquí. */
  baseStop: { sl: number | null; tp: number | null; precio: number };
} & Record<Campo, number | string>;
type Columna = { id: Campo | 'ticker'; titulo: string; ayuda: string };
const AYUDA_COMISION = 'Lo que te cobró el bróker por esta compra, en dólares (0 si nada). Se resta de lo que ganes o pierdas al cerrar la posición.';

const COLUMNAS: Columna[] = [
  { id: 'ticker', titulo: 'Activo', ayuda: 'Símbolo del activo y, si entras por partes, cuál le toca. Cada activo va a su ritmo.' },
  { id: 'acciones', titulo: 'Acciones', ayuda: 'Las que compraste. Si la app sabe cuántas tocan, vienen puestas: cámbialas si fueron otras.' },
  { id: 'precio', titulo: 'Precio pagado', ayuda: 'A cuánto compraste. Viene el último precio: cámbialo por el de tu bróker.' },
  { id: 'sl', titulo: 'Stop', ayuda: 'Stop Loss. La app te avisa si el precio lo toca. Vacío, no avisa. Si se suma a una posición que ya tienes, viene el suyo: si lo cambias, pasa a ser el de la posición.' },
  { id: 'tp', titulo: 'Objetivo', ayuda: 'Take Profit. La app te avisa si el precio lo toca. Vacío, no avisa. Si se suma a una posición que ya tienes, viene el suyo: si lo cambias, pasa a ser el de la posición.' },
  { id: 'dinero', titulo: 'Dinero', ayuda: 'Acciones por precio pagado.' },
];
/** Con acciones fraccionadas se compra por dinero: se escribe él, y las acciones van al final, calculadas. */
const [TICKER, , ...RESTO] = COLUMNAS.slice(0, -1);
const COLUMNAS_DINERO: Columna[] = [
  TICKER,
  { id: 'dinero', titulo: 'Dinero', ayuda: 'Lo que gastaste. Si la app sabe cuánto toca, viene puesto: cámbialo si fue otra cantidad.' },
  ...RESTO,
  { id: 'acciones', titulo: 'Acciones', ayuda: 'Dinero entre precio pagado. Pueden variar unas milésimas de las de tu bróker, que redondea el precio.' },
];
const valor = (v: number | string) => Number(v) || 0;
const redondo = (v: number | null, ticker = '') => (v === null ? '' : clasePar(ticker) ? redondearPrecio(v, ticker) : Number(v.toFixed(2)) || v);
/** El Stop y el objetivo que propone la app salen del precio de ahora: si pagaste otro, se mueven lo mismo, para que sigan a la
 * misma distancia de tu entrada (si no, un Stop puede quedar al otro lado de tu precio). No si los cambiaste tú o se suma a
 * una posición abierta, que lleva los suyos. */
function moverStop(f: Fila, ahora: number): Partial<Fila> {
  const { sl, tp, precio } = f.baseStop;
  if (f.suma || !(precio > 0) || !(ahora > 0)) return {};
  const mover = (v: number | null) => (v === null || !(v > 0) ? '' : redondo(Math.max(0.01, v + ahora - precio), f.ticker));
  return { ...(f.tocados.sl ? {} : { sl: mover(sl) }), ...(f.tocados.tp ? {} : { tp: mover(tp) }) };
}
const detalle = (f: Fila) => (f.parte ? `Parte ${f.parte.n} de ${f.parte.de}` : f.suma ? 'Se suma a lo que ya tienes' : '');

/** 📝 Pop-up con las compras que tocan, ya rellenas (o con sus activos sin las acciones, si no se sabe): se marcan las que ya se hicieron y se apuntan como posiciones del portafolio. */
function PopUp({ id, compras, libre, suyo, conGestion, fraccionadas, bolsa, marcadas = false, onCerrar, onHecho }: { id: string; compras: CompraPropuesta[]; libre: number | null; suyo: Suyo; conGestion: boolean; fraccionadas: boolean; bolsa?: DiasBolsa | null; /** Abierto desde la compra de un activo: ya viene marcada. */ marcadas?: boolean; onCerrar: () => void; onHecho: (texto: string) => void }) {
  const stopDe = (c: CompraPropuesta) => ({ sl: redondo(c.sl, c.ticker), tp: redondo(c.tp, c.ticker), sinStop: c.sl === null && c.tp === null });
  // Se fijan al abrir: si llega otro precio mientras escribes, no se pisa lo tuyo.
  const [filas, setFilas] = useState<Fila[]>(() =>
    compras.map((c) => {
      const precio = redondo(c.precio, c.ticker);
      // Con un solo activo no hay nada que elegir: va marcado.
      return { ...c, marcada: marcadas || compras.length === 1, tocaStop: false, tocados: { sl: false, tp: false }, baseStop: { sl: c.sl, tp: c.tp, precio: valor(precio) }, acciones: c.acciones ?? '', precio, ...stopDe(c), dinero: redondo((c.acciones ?? 0) * valor(precio)) || '' };
    }),
  );
  // Abierto con la 💼 Gestión de Riesgo aún apagada, no los traía: se ponen en cuanto llegan.
  const [vistas, setVistas] = useState(compras);
  if (compras !== vistas) {
    setVistas(compras);
    setFilas((fs) =>
      fs.map((f) => {
        const c = f.sinStop ? compras.find((x) => x.ticker === f.ticker && x.venta === f.venta) : undefined;
        // Si ya escribiste otro precio, el Stop y el objetivo se mueven con él.
        if (!c) return f;
        const nueva = { ...f, ...stopDe(c), baseStop: { sl: c.sl, tp: c.tp, precio: valor(redondo(c.precio, c.ticker)) } };
        return { ...nueva, ...moverStop(nueva, valor(f.precio)) };
      }),
    );
  }
  const [verStop, setVerStop] = useState(false);
  // 📅 Sin marcar, la compra va con la hora de ahora; marcada, con la que escribas (hora de Nueva York).
  const [conFecha, setConFecha] = useState(false);
  const [fecha, setFecha] = useState(() => ahoraNy()[0]);
  const [hora, setHora] = useState(() => ahoraNy()[1]);
  const [hoyNy, ahoraHoraNy] = ahoraNy();
  const problemaFecha = !conFecha
    ? null
    : !fecha || !hora
      ? 'Pon la fecha y la hora.'
      : fecha > hoyNy || (fecha === hoyNy && hora > ahoraHoraNy)
        ? 'La fecha y la hora no pueden estar en el futuro.'
        : // El mercado de cada activo marcado tenía que estar abierto entonces.
          ([...new Set(filas.filter((f) => f.marcada).map((f) => motivoFueraDeMercado(f.ticker, fecha, hora, bolsa)).filter(Boolean))].join(' ') || null);
  const conStop = conGestion && verStop;
  // 💸 Lo que cobró el bróker por cada compra (por activo y dirección), 0 si nada.
  const [comisiones, setComisiones] = useState<Record<string, number | string>>({});
  const [enviando, setEnviando] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const cambiar = (i: number, p: Partial<Fila>) =>
    setFilas((fs) =>
      fs.map((f, j) => (j === i ? { ...f, ...p, ...(p.precio !== undefined ? moverStop(f, valor(p.precio)) : {}) } : f)),
    );

  const van = filas.filter((f) => f.marcada);
  // Con un solo activo, sin casillas: va siempre.
  const unaSola = filas.length === 1;
  const deDinero = (f: Fila) =>
    clasePar(f.ticker) ? (valor(f.precio) > 0 ? redondearCantidad(valor(f.dinero) / valor(f.precio), f.ticker) : 0) : accionesDeMonto(valor(f.dinero), valor(f.precio), false);
  const acciones = (f: Fila) => (fraccionadas ? deDinero(f) : valor(f.acciones));
  const dinero = (f: Fila) => (fraccionadas ? valor(f.dinero) : valor(f.acciones) * valor(f.precio));
  const falta = van.some((f) => !(acciones(f) > 0 && valor(f.precio) > 0));
  // El Stop y el objetivo, al lado que toca de tu precio (como al registrar en Posiciones). En una que se suma a una posición
  // abierta sin cambiarlos se quedan los suyos, que ya valían.
  const nivelesMal = (f: Fila): Partial<Record<'sl' | 'tp', string>> =>
    !conGestion || (f.suma && !f.tocaStop)
      ? {}
      : f.suma
        ? // Se cambian en una posición abierta: su Stop puede estar ya en ganancias; solo no puede pasar el precio de ahora.
          reglaNiveles({ venta: f.venta, entrada: valor(f.precio), sl: valor(f.sl), tp: 0, apertura: false, actual: f.baseStop.precio || null, ticker: f.ticker })
        : reglaNiveles({ venta: f.venta, entrada: valor(f.precio), sl: valor(f.sl), tp: valor(f.tp), ticker: f.ticker });
  const malos = van.flatMap((f) => Object.values(nivelesMal(f)).map((m) => `${f.ticker}${f.venta ? ' (venta)' : ''}: ${m}.`));
  const total = van.reduce((s, f) => s + dinero(f), 0);
  const deCuenta = libre !== null && total > libre + 0.01 ? total - libre : 0;
  // Unos centavos por haber pagado algo más que el último precio no cuentan.
  const deSuyo = suyo && total > suyo.libre * 1.01 + 0.01 ? total - suyo.libre : 0;
  const seVaDe = Math.max(deCuenta, deSuyo);
  const columnas = (fraccionadas ? COLUMNAS_DINERO : COLUMNAS).filter((c) => conStop || (c.id !== 'sl' && c.id !== 'tp'));
  const calculada = columnas[columnas.length - 1].id; // Lo que sale solo va al final.
  const registrar = async () => {
    setEnviando(true);
    setError(null);
    try {
      const r = await registrarComprasPortafolio(
        id,
        van.map((f) => ({
          ticker: f.ticker,
          venta: f.venta,
          tenia: f.tenia,
          acciones: acciones(f),
          precio: valor(f.precio),
          sl: (conGestion && valor(f.sl)) || null,
          tp: (conGestion && valor(f.tp)) || null,
          cambia_stop: conGestion && f.suma && f.tocaStop,
          // Solo si la hubo.
          ...((com) => (com ? { comision: com } : {}))(comisionEnviada(comisiones[`${f.ticker}-${f.venta}`] ?? 0)),
        })),
        conFecha ? `${fecha}T${hora}` : null,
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
    if (!f.marcada) return f[campo] === '' ? '-' : campo === 'acciones' ? f.acciones : campo !== 'dinero' && clasePar(f.ticker) ? textoPrecio(valor(f[campo]), f.ticker) : fmtDinero(valor(f[campo]));
    return (
      <NumberInput
        size="xs"
        hideControls
        min={0}
        decimalScale={campo === 'dinero' ? 2 : clasePar(f.ticker) ? 12 : 4}
        {...(campo === 'dinero' ? MILES_CON_COMA : {})}
        prefix={campo === 'acciones' ? undefined : '$'}
        aria-label={`${COLUMNAS.find((c) => c.id === campo)?.titulo} de ${f.ticker}`}
        value={f[campo]}
        allowNegative={false}
        error={esStop ? Boolean(nivelesMal(f)[campo as 'sl' | 'tp']) : !(valor(f[campo]) > 0)}
        // Tal como se escribe: a medias, «0» y «0.» aún no son un número válido, pero no se borran.
        onChange={(v) =>
          // Solo cuenta como tuyo si cambia de verdad (al entrar y salir del campo puede llegar el mismo valor).
          cambiar(i, {
            [campo]: v,
            ...(esStop && valor(v) !== valor(f[campo]) ? { sinStop: false, tocaStop: true, tocados: { ...f.tocados, [campo]: true } } : {}),
          })
        }
      />
    );
  };

  return (
    <Modal opened onClose={onCerrar} title="📝 Registrar compras" size={conStop ? 'xl' : 'lg'}>
      <Stack gap="sm">
        <Text size="sm">{unaSola ? 'Pon lo que compraste en tu bróker y lo que pagaste.' : 'Marca lo que ya compraste en tu bróker y pon lo que pagaste.'} La app no compra nada.</Text>
        <Table fz="sm" verticalSpacing="xs" aria-label="Compras del portafolio">
          <Table.Thead>
            <Table.Tr>
              {unaSola ? null : (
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
              )}
              {columnas.flatMap((c) => [
                ...(c.id === calculada
                  ? [
                      <Table.Th key="comision">
                        <Tooltip label={AYUDA_COMISION} multiline w={260} withArrow openDelay={250} events={{ hover: true, focus: true, touch: true }}>
                          <span>Comisión</span>
                        </Tooltip>
                      </Table.Th>,
                    ]
                  : []),
                <Table.Th key={c.id} ta={c.id === calculada ? 'right' : undefined}>
                  <Tooltip label={c.ayuda} multiline w={260} withArrow openDelay={250} events={{ hover: true, focus: true, touch: true }}>
                    <span>{c.titulo}</span>
                  </Tooltip>
                </Table.Th>,
              ])}
            </Table.Tr>
          </Table.Thead>
          <Table.Tbody>
            {filas.map((f, i) => (
              // Sin marcar, se marca pulsando en cualquier sitio de la fila.
              <Table.Tr key={`${f.ticker}-${f.venta}`} h={56} c={f.marcada ? undefined : 'dimmed'} style={f.marcada ? undefined : { cursor: 'pointer' }} onClick={f.marcada ? undefined : () => cambiar(i, { marcada: true })}>
                {unaSola ? null : (
                  <Table.Td onClick={(e) => e.stopPropagation()}>
                    <Checkbox size="xs" aria-label={`Ya compré ${f.ticker}`} checked={f.marcada} onChange={(e) => cambiar(i, { marcada: e.currentTarget.checked })} />
                  </Table.Td>
                )}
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
                  c.id === 'ticker' || c.id === calculada ? [] : [
                    <Table.Td key={c.id} w={c.id === 'acciones' ? 110 : 125}>
                      {celda(f, i, c.id)}
                    </Table.Td>,
                  ],
                )}
                <Table.Td w={100} onClick={(e) => e.stopPropagation()}>
                  {f.marcada ? (
                    <NumberInput
                      size="xs"
                      hideControls
                      min={0}
                      decimalScale={2}
                      prefix="$"
                      allowNegative={false}
                      aria-label={`Comisión de ${f.ticker}`}
                      value={comisiones[`${f.ticker}-${f.venta}`] ?? 0}
                      onChange={(v) => setComisiones((c) => ({ ...c, [`${f.ticker}-${f.venta}`]: v }))}
                    />
                  ) : (
                    '-'
                  )}
                </Table.Td>
                <Table.Td ta="right" style={{ whiteSpace: 'nowrap' }}>
                  {fraccionadas ? acciones(f) || '-' : dinero(f) ? fmtDinero(dinero(f)) : '-'}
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
        <Group gap="sm" align="flex-end" wrap="wrap">
          <Tooltip
            label="Si las compraste antes, pon cuándo. Sin marcar, se apuntan con la hora de ahora. Es la misma para todas las compras de esta vez."
            multiline
            w={280}
            withArrow
            openDelay={250}
          >
            <Checkbox size="xs" label="📅 Poner fecha y hora de la compra" checked={conFecha} onChange={(e) => setConFecha(e.currentTarget.checked)} pb={6} />
          </Tooltip>
          {conFecha ? (
            <>
              <TextInput type="date" size="xs" label="Fecha (NY)" aria-label="Fecha de la compra (NY)" value={fecha} max={hoyNy} onChange={(e) => setFecha(e.currentTarget.value)} w={150} />
              <TextInput type="time" size="xs" label="Hora (NY)" aria-label="Hora de la compra (NY)" value={hora} onChange={(e) => setHora(e.currentTarget.value)} w={110} />
            </>
          ) : null}
        </Group>
        {problemaFecha ? (
          <Text size="xs" c="orange">
            {problemaFecha}
          </Text>
        ) : null}
        {malos.length ? (
          <Text size="xs" c="orange" data-testid="niveles-mal">
            {malos.join(' ')}
            {conStop ? '' : ' Cámbialo con ✏️ Cambiar Stop y objetivo.'}
          </Text>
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
          {conGestion ? (
            <Button size="compact-xs" variant="subtle" onClick={() => setVerStop(!verStop)}>
              {conStop ? 'Ocultar Stop y objetivo' : filas.some((f) => f.sl !== '' || f.tp !== '') ? '✏️ Cambiar Stop y objetivo' : '✏️ Poner Stop y objetivo'}
            </Button>
          ) : (
            <span />
          )}
          <Group gap="xs">
            <Button size="xs" variant="default" disabled={enviando} onClick={onCerrar}>
              Cancelar
            </Button>
            <Button size="xs" loading={enviando} disabled={!van.length || falta || seVaDe > 0 || Boolean(problemaFecha) || malos.length > 0} onClick={() => void registrar()}>
              {van.length ? `Registrar ${van.length} ${van.length === 1 ? 'compra' : 'compras'}` : 'Marca alguna compra'}
            </Button>
          </Group>
        </Group>
      </Stack>
    </Modal>
  );
}

/** `conGestion`: con 💼 Gestión de Riesgo apagada no hay Stop ni objetivo. `alDia`: false mientras `compras` aún no cuenta lo que se acaba de registrar. `libre`: lo que queda del capital de la cuenta; `suyo`, del
 * capital del portafolio, con lo que hay que vender de él. `fraccionadas`: se escribe el dinero en vez de las acciones.
 * `solo`: la compra de un activo pulsada en «Qué hacer»: el pop-up se abre solo con ella; `cerrarSolo`, al terminar. */
export function RegistrarCompras({
  id,
  compras,
  libre,
  suyo,
  conGestion,
  fraccionadas,
  bolsa = null,
  alDia,
  onHecho,
  solo = null,
  cerrarSolo,
}: {
  id: string;
  compras: CompraPropuesta[];
  libre: number | null;
  suyo: Suyo;
  conGestion: boolean;
  fraccionadas: boolean;
  /** 🏛️ Festivos, cierres tempranos y horario, para avisar al momento si esa fecha y hora eran de mercado cerrado. */
  bolsa?: DiasBolsa | null;
  alDia: boolean;
  onHecho: (texto: string) => void;
  solo?: CompraPropuesta | null;
  cerrarSolo?: () => void;
}) {
  const [abierto, setAbierto] = useState(false);
  // La misma lista mientras sea la misma compra: el pop-up recoge el Stop si llega después, comparando con ella.
  const soloEn = useMemo(() => (solo ? [solo] : []), [solo]);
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
          fraccionadas={fraccionadas}
          bolsa={bolsa}
          onCerrar={() => setAbierto(false)}
          onHecho={(t) => {
            setAbierto(false);
            onHecho(t);
          }}
        />
      ) : null}
      {solo && !abierto ? (
        <PopUp
          key={`${solo.ticker}-${solo.venta}`}
          id={id}
          compras={soloEn}
          libre={libre}
          suyo={suyo}
          conGestion={conGestion}
          fraccionadas={fraccionadas}
          bolsa={bolsa}
          marcadas
          onCerrar={() => cerrarSolo?.()}
          onHecho={(t) => {
            cerrarSolo?.();
            onHecho(t);
          }}
        />
      ) : null}
    </>
  );
}
