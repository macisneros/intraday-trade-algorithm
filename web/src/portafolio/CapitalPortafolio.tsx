import { useRef, useState } from 'react';
import { ActionIcon, Group, NumberInput, Text, Tooltip } from '@mantine/core';
import { cambiarCapitalPortafolio } from '../api/cliente';
import { MILES_CON_COMA } from '../tema';
import { fmtDinero } from './formato';

/** Los mismos límites que el capital de 💼 Gestión de Riesgo. */
const [MIN, MAX] = [1, 5_000_000];

/** 💰 El dinero con el que trabaja un portafolio guardado, y ✏️ para cambiarlo: Intro o salir del campo lo guarda y Escape lo
 * deja como estaba. `ganado`: lo que dejaron sus ventas, que se suma a él. Entre los dos tienen que llegar para lo `invertido`
 * en sus posiciones abiertas. `fijo`: solo se enseña (en uno cerrado). */
export function CapitalPortafolio({ id, capital, ganado, invertido, fijo = false, onCambio }: { id: string; capital: number | null; ganado: number; invertido: number; fijo?: boolean; onCambio: () => Promise<void> }) {
  const [valor, setValor] = useState<number | string | null>(null);
  const [error, setError] = useState<string | null>(null);
  // Guardando o ya cerrado: el campo pierde el foco al desaparecer y no debe guardar otra vez.
  const ocupado = useRef(false);

  const minimo = Math.max(0, invertido - ganado);
  const cerrar = () => {
    ocupado.current = true;
    setError(null);
    setValor(null);
  };
  const guardar = async () => {
    if (ocupado.current) return;
    // Vacío o igual, no cambia nada.
    if (valor === '' || Number(valor) === capital) {
      cerrar();
      return;
    }
    const n = Number(valor);
    if (!(n >= MIN && n <= MAX)) {
      setError(`Entre ${fmtDinero(MIN)} y ${fmtDinero(MAX)}.`);
      return;
    }
    if (n < minimo - 0.01) {
      setError(`No puede ser menos de ${fmtDinero(minimo)}: es lo que necesitan las posiciones que ya tiene.`);
      return;
    }
    ocupado.current = true;
    try {
      await cambiarCapitalPortafolio(id, n);
      await onCambio();
      cerrar();
    } catch (e) {
      setError(e instanceof Error ? e.message : 'No se pudo cambiar el capital.');
      ocupado.current = false;
    }
  };

  return (
    <Group gap={6} align="center">
      <Tooltip
        label="El dinero con el que trabaja este portafolio: con él se calculan «Monto $» y «Qué hacer». Se copió de 💼 Gestión de Riesgo al guardarlo y, desde entonces, cambiar uno no cambia el otro. Lo que ganas o pierdes al vender sus posiciones se suma aparte, solo. Si lo cambias, la rentabilidad que ya llevabas se queda como estaba."
        multiline
        w={300}
        withArrow
        openDelay={300}
        disabled={fijo}
      >
        <Text size="sm">
          💰 Capital del portafolio{valor === null ? <>: <b>{capital ? fmtDinero(capital) : 'sin poner'}</b></> : null}
        </Text>
      </Tooltip>
      {fijo ? null : valor === null ? (
        <ActionIcon
          variant="subtle"
          color="gray"
          size="sm"
          aria-label="Cambiar el capital del portafolio"
          onClick={() => {
            ocupado.current = false;
            setValor(capital ?? '');
          }}
        >
          ✏️
        </ActionIcon>
      ) : (
        <NumberInput
          aria-label="Capital del portafolio"
          size="xs"
          w={150}
          prefix="$"
          hideControls
          allowNegative={false}
          decimalScale={2}
          {...MILES_CON_COMA}
          value={valor}
          error={error}
          autoFocus
          onChange={(v) => {
            setError(null);
            setValor(v);
          }}
          onBlur={() => void guardar()}
          onKeyDown={(e) => {
            if (e.key === 'Enter') void guardar();
            if (e.key === 'Escape') cerrar();
          }}
        />
      )}
    </Group>
  );
}
