import { useRef, useState } from 'react';
import { ActionIcon, Group, NumberInput, Text, Tooltip } from '@mantine/core';
import { cambiarCapitalPortafolio } from '../api/cliente';
import { MILES_CON_COMA } from '../tema';
import { fmtDinero } from './formato';

/** Los mismos límites que el capital de 💼 Gestión de Riesgo. */
const [MIN, MAX] = [1, 5_000_000];

/** 💰 El dinero con el que trabaja un portafolio guardado, y ✏️ para cambiarlo: Intro o salir del campo lo guarda y Escape lo
 * deja como estaba. */
export function CapitalPortafolio({ id, capital, onCambio }: { id: string; capital: number | null; onCambio: () => Promise<void> }) {
  const [valor, setValor] = useState<number | string | null>(null);
  const [error, setError] = useState<string | null>(null);
  // Guardando o ya cerrado: el campo pierde el foco al desaparecer y no debe guardar otra vez.
  const ocupado = useRef(false);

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
        label="El dinero con el que trabaja este portafolio: con él se calculan «Monto $» y «Qué hacer». Se copió de 💼 Gestión de Riesgo al guardarlo y, desde entonces, cambiar uno no cambia el otro."
        multiline
        w={300}
        withArrow
        openDelay={300}
      >
        <Text size="sm">
          💰 Capital del portafolio{valor === null ? <>: <b>{capital ? fmtDinero(capital) : 'sin poner'}</b></> : null}
        </Text>
      </Tooltip>
      {valor === null ? (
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
