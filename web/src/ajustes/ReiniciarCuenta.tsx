import { useEffect, useState } from 'react';
import { ActionIcon, Button, Checkbox, Group, Modal, NumberInput, Stack, Text, TextInput, Tooltip } from '@mantine/core';
import { obtenerMovimientosCapital, reiniciarCuenta } from '../api/cliente';
import { avisarPosicionesCambiadas } from '../basico/recargaSenales';
import { fmtDinero } from '../portafolio/formato';
import { MILES_CON_COMA } from '../tema';
import { ahoraNy } from '../util/pares';

/**
 * 🔄 Reiniciar la cuenta, en un pop-up que abre su icono: con qué capital empieza de nuevo, desde qué momento (vacío,
 * ahora) y si se borra de verdad todo lo de antes de ese momento (con su casilla de «lo entiendo»). Desde ahí cuentan la
 * curva, la tarjeta «Capital» y el SPY del Diario; se deshace borrando el reinicio en «Depósitos y retiros» (salvo lo borrado).
 */
export function ReiniciarCuenta({ capital, disabled = false, alTerminar }: { capital: number; disabled?: boolean; alTerminar: (texto: string) => void }) {
  const [abierto, setAbierto] = useState(false);
  const [monto, setMonto] = useState<number | string>(capital);
  // Si ya escribiste el capital, elegir el momento no lo pisa: solo se propone mientras no lo hayas tocado.
  const [montoEscrito, setMontoEscrito] = useState(false);
  const [fecha, setFecha] = useState('');
  const [hora, setHora] = useState('');
  const [nota, setNota] = useState('');
  // El capital que había en el punto elegido, para proponerlo y decir cuánto cambia el de ahora.
  const [capitalEn, setCapitalEn] = useState<number | null>(null);
  const [despuesDe, setDespuesDe] = useState(0);
  const [borrarAntes, setBorrarAntes] = useState(false);
  const [entiendo, setEntiendo] = useState(false);
  const [enviando, setEnviando] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const [hoyNy, ahoraHoraNy] = ahoraNy();
  const punto = fecha && hora ? `${fecha}T${hora}:00` : null;
  const aMedias = !!fecha !== !!hora;
  const futuro = !!punto && (fecha > hoyNy || (fecha === hoyNy && hora >= ahoraHoraNy));
  useEffect(() => {
    setCapitalEn(null);
    if (!abierto || !punto || futuro) return;
    const ctl = new AbortController();
    obtenerMovimientosCapital(ctl.signal, punto)
      .then((r) => {
        if (r.capital_en == null) return;
        setCapitalEn(r.capital_en);
        setDespuesDe(r.despues_de ?? capital - r.capital_en);
        if (!montoEscrito) setMonto(r.capital_en);
      })
      .catch(() => undefined);
    return () => ctl.abort();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [abierto, punto, futuro]);

  const abrir = () => {
    setMonto(capital);
    setMontoEscrito(false);
    setFecha('');
    setHora('');
    setNota('');
    setBorrarAntes(false);
    setEntiendo(false);
    setError(null);
    setAbierto(true);
  };
  const n = Number(monto);
  // Desde el pasado, ese es el capital de entonces: el de ahora queda en él más lo que pasó después.
  const ahoraTras = punto && capitalEn != null ? Math.round((n + despuesDe) * 100) / 100 : n;
  const cuando = punto ? `el ${fecha} a las ${hora} NY` : 'ahora';
  const bloqueado = !(n >= 1) || ahoraTras < 1 || aMedias || futuro || (!!punto && capitalEn == null) || (borrarAntes && !entiendo);

  const confirmar = async () => {
    setEnviando(true);
    setError(null);
    try {
      const r = await reiniciarCuenta(n, nota, punto ?? undefined, borrarAntes);
      const b = r.borrado;
      const borrado = b
        ? ` 🗑️ Borrado: ${b.operaciones} operación(es) cerrada(s), ${b.movimientos} movimiento(s) y ${b.portafolios} portafolio(s).${
            b.con_abiertas.length ? ` Se quedan, porque aún tienen posiciones abiertas: ${b.con_abiertas.join(', ')}.` : ''
          }`
        : '';
      alTerminar(`✅ Cuenta reiniciada con ${fmtDinero(n)}: el Diario cuenta desde ${punto ? `el ${fecha} ${hora} NY` : 'ahora'}. Tu capital: ${fmtDinero(r.capital)}.${borrado}`);
      setAbierto(false);
      // La barra relee el capital, y el Diario su lista y su curva.
      window.dispatchEvent(new CustomEvent('warren:config-actualizada'));
      avisarPosicionesCambiadas();
    } catch (e) {
      setError(e instanceof Error ? e.message : 'No se pudo reiniciar.');
    } finally {
      setEnviando(false);
    }
  };

  return (
    <>
      <Tooltip label="🔄 Reiniciar cuenta" withArrow>
        <ActionIcon variant="light" color="red" size="md" aria-label="Reiniciar cuenta" disabled={disabled} onClick={abrir}>
          🔄
        </ActionIcon>
      </Tooltip>
      <Modal opened={abierto} onClose={() => !enviando && setAbierto(false)} title="🔄 Reiniciar cuenta" centered size="md">
        <Stack gap="sm">
          <NumberInput
            size="xs"
            label="Capital inicial"
            description={montoEscrito ? 'El que escribiste: elegir el momento no lo cambia.' : punto ? 'Viene con el que tenías en ese momento.' : 'Viene con tu capital de ahora.'}
            prefix="$"
            min={1}
            decimalScale={2}
            {...MILES_CON_COMA}
            value={monto}
            onChange={(v) => {
              setMonto(v);
              setMontoEscrito(true);
            }}
            data-autofocus
          />
          <Stack gap={4}>
            <Group gap="xs" align="flex-end">
              <TextInput type="date" size="xs" label="Desde (fecha, NY)" aria-label="Fecha del reinicio (NY)" value={fecha} max={hoyNy} onChange={(e) => setFecha(e.currentTarget.value)} w={160} />
              <TextInput type="time" size="xs" label="Hora (NY)" aria-label="Hora del reinicio (NY)" value={hora} onChange={(e) => setHora(e.currentTarget.value)} w={110} />
              {fecha || hora ? (
                <Button size="compact-xs" variant="subtle" color="gray" onClick={() => (setFecha(''), setHora(''))}>
                  Desde ahora
                </Button>
              ) : null}
            </Group>
            <Text size="xs" c={futuro || aMedias ? 'red' : 'dimmed'}>
              {futuro ? 'El punto de reinicio tiene que ser del pasado.' : aMedias ? 'Pon la fecha y la hora, o ninguna.' : 'Vacíos: desde ahora. Solo cuentan los cierres de después de ese momento.'}
            </Text>
          </Stack>
          <Checkbox
            size="xs"
            label={`🗑️ Borrar todo lo de antes de ${punto ? 'ese momento' : 'ahora'}`}
            checked={borrarAntes}
            onChange={(e) => {
              setBorrarAntes(e.currentTarget.checked);
              setEntiendo(false);
            }}
          />
          {borrarAntes ? (
            <Stack gap={4} pl="md">
              <Text size="xs" c="red">
                Se borran de verdad las operaciones cerradas (reales y ficticias), los depósitos, retiros y correcciones y los portafolios guardados de antes de {punto ? `${fecha} ${hora} NY` : 'ahora'}. Tu
                capital no cambia por ello, y los portafolios que aún tienen posiciones abiertas se quedan. Exporta antes una copia en 📦 Exportar e importar si la quieres guardar.
              </Text>
              <Checkbox size="xs" color="red" label="Entiendo que lo borrado no se puede recuperar" checked={entiendo} onChange={(e) => setEntiendo(e.currentTarget.checked)} />
            </Stack>
          ) : null}
          <TextInput size="xs" label="Nota (opcional)" placeholder="p. ej. empiezo otra etapa" maxLength={200} value={nota} onChange={(e) => setNota(e.currentTarget.value)} />
          <Text size="xs" c={ahoraTras < 1 && n >= 1 ? 'red' : 'orange'}>
            La curva, la tarjeta «Capital» y la comparación con el SPY del Diario empezarán {cuando} con {n >= 1 ? fmtDinero(n) : 'ese capital'}
            {punto && capitalEn != null ? ` (entonces tenías ${fmtDinero(capitalEn)})` : ''}
            {n >= 1 && Math.abs(ahoraTras - capital) >= 0.005 ? `; tu capital de ahora pasa de ${fmtDinero(capital)} a ${fmtDinero(ahoraTras)}` : ''}.{' '}
            {borrarAntes ? '' : 'Tus operaciones de antes siguen en el Diario y en sus demás tarjetas, pero ya no cuentan para la curva. '}No deja fila en «Depósitos y retiros»: solo aplica sus cambios, y un reinicio nuevo sustituye a este.
          </Text>
          {error ? (
            <Text size="xs" c="red">
              {error}
            </Text>
          ) : null}
          <Group gap="xs" justify="flex-end">
            <Button size="xs" variant="subtle" color="gray" disabled={enviando} onClick={() => setAbierto(false)}>
              Cancelar
            </Button>
            <Button size="xs" color={borrarAntes ? 'red' : undefined} loading={enviando} disabled={bloqueado} onClick={() => void confirmar()}>
              {borrarAntes ? 'Reiniciar y borrar' : 'Reiniciar'}
            </Button>
          </Group>
        </Stack>
      </Modal>
    </>
  );
}
