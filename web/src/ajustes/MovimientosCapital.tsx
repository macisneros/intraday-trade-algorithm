import { useState } from 'react';
import { Button, Group, NumberInput, Stack, Text, TextInput } from '@mantine/core';
import { corregirCapital, nuevoMovimientoCapital } from '../api/cliente';
import { avisarPosicionesCambiadas } from '../basico/recargaSenales';
import { fmtDinero } from '../portafolio/formato';
import { MILES_CON_COMA } from '../tema';
import { ReiniciarCuenta } from './ReiniciarCuenta';

type Tipo = 'deposito' | 'retiro' | 'ajuste';

/**
 * 💵 El capital de la cuenta y cómo cambiarlo: meter o sacar dinero, o corregirlo (✏️, p. ej. para cuadrarlo con el
 * bróker). No se escribe a mano: cada cambio queda apuntado en el Diario, donde se puede borrar (lo deshace), y no cuenta
 * como ganancia ni como pérdida. 🔄 Reiniciar cuenta, con solo su icono, abre su propio pop-up (`ReiniciarCuenta.tsx`).
 */
export function MovimientosCapital({ capital, disabled = false }: { capital: number; disabled?: boolean }) {
  const [tipo, setTipo] = useState<Tipo | null>(null);
  const [monto, setMonto] = useState<number | string>('');
  const [nota, setNota] = useState('');
  const [enviando, setEnviando] = useState(false);
  const [aviso, setAviso] = useState<{ texto: string; color: string } | null>(null);
  const abrir = (t: Tipo) => {
    setTipo(t);
    setMonto(t === 'ajuste' ? capital : '');
    setNota('');
    setAviso(null);
  };
  const cambia = Number(monto) >= 1 && Math.abs(Number(monto) - capital) >= 0.005;

  const confirmar = async () => {
    const n = Number(monto);
    if (!tipo || !(n > 0)) return;
    setEnviando(true);
    try {
      const r =
        tipo === 'ajuste' ? await corregirCapital(n, nota) : await nuevoMovimientoCapital(tipo, n, nota);
      const hecho =
        tipo === 'ajuste' ? 'Corregido' : `${tipo === 'deposito' ? 'Depositaste' : 'Retiraste'} ${fmtDinero(n)}`;
      setAviso({ texto: `✅ ${hecho}. Tu capital: ${fmtDinero(r.capital)}.`, color: 'teal' });
      setTipo(null);
      // La barra relee el capital, y el Diario su lista y su curva.
      window.dispatchEvent(new CustomEvent('warren:config-actualizada'));
      avisarPosicionesCambiadas();
    } catch (e) {
      setAviso({ texto: e instanceof Error ? e.message : 'No se pudo apuntar.', color: 'red' });
    } finally {
      setEnviando(false);
    }
  };

  return (
    <Stack gap={6}>
      <TextInput
        label="Capital de Cuenta ($)"
        readOnly
        variant="filled"
        disabled={disabled}
        value={fmtDinero(capital)}
        description="Cambia con cada operación cerrada y con estos botones."
      />
      <Group gap={6} wrap="nowrap">
        <Button size="compact-xs" variant={tipo === 'deposito' ? 'filled' : 'light'} color="teal" disabled={disabled || enviando} onClick={() => abrir('deposito')}>
          ➕ Depositar
        </Button>
        <Button size="compact-xs" variant={tipo === 'retiro' ? 'filled' : 'light'} color="orange" disabled={disabled || enviando} onClick={() => abrir('retiro')}>
          ➖ Retirar
        </Button>
        <Button size="compact-xs" variant={tipo === 'ajuste' ? 'filled' : 'light'} color="gray" disabled={disabled || enviando} onClick={() => abrir('ajuste')}>
          ✏️ Corregir
        </Button>
        <ReiniciarCuenta capital={capital} disabled={disabled || enviando} alTerminar={(texto) => (setTipo(null), setAviso({ texto, color: 'teal' }))} />
      </Group>
      {tipo ? (
        <Stack gap={6}>
          <NumberInput
            size="xs"
            label={tipo === 'ajuste' ? 'Capital correcto' : tipo === 'deposito' ? 'Cuánto metes' : 'Cuánto sacas'}
            prefix="$"
            min={tipo === 'ajuste' ? 1 : 0.01}
            decimalScale={2}
            {...MILES_CON_COMA}
            value={monto}
            onChange={setMonto}
            data-autofocus
          />
          {tipo === 'ajuste' && Number(monto) > 0 && Math.abs(Number(monto) - capital) >= 0.005 ? (
            <Text size="xs" c="dimmed">
              Se apuntará como ajuste de {Number(monto) > capital ? '+' : '−'}
              {fmtDinero(Math.abs(Number(monto) - capital))}.
            </Text>
          ) : null}
          <TextInput size="xs" label="Nota (opcional)" placeholder={tipo === 'ajuste' ? 'p. ej. cuadrar con el bróker' : 'p. ej. ahorro del mes'} maxLength={200} value={nota} onChange={(e) => setNota(e.currentTarget.value)} />
          <Group gap="xs">
            <Button
              size="compact-xs"
              loading={enviando}
              disabled={
                !(Number(monto) > 0) ||
                (tipo === 'ajuste' && !cambia)
              }
              onClick={() => void confirmar()}
            >
              {tipo === 'ajuste' ? 'Corregir' : tipo === 'deposito' ? 'Depositar' : 'Retirar'}
            </Button>
            <Button size="compact-xs" variant="subtle" color="gray" disabled={enviando} onClick={() => setTipo(null)}>
              Cancelar
            </Button>
          </Group>
        </Stack>
      ) : null}
      {aviso ? (
        <Text size="xs" c={aviso.color}>
          {aviso.texto}
        </Text>
      ) : null}
      <Text size="xs" c="dimmed">
        Quedan apuntados en el Diario y no cuentan como ganancia ni como pérdida. ✏️ Corregir es para cuadrarlo, por ejemplo con tu bróker: se apunta como ajuste. 🔄 Reiniciar cuenta la empieza de cero, desde ahora o desde el momento que elijas.
      </Text>
    </Stack>
  );
}
