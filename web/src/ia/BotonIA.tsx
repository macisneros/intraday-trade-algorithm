import { Button, Tooltip } from '@mantine/core';
import { pedirAnalisis, type PeticionAnalisis } from './pedirAnalisis';

const AYUDAS = {
  comparar: 'Abre el panel de IA para comparar varias entradas.',
  entrada: 'Abre el panel de IA para preguntarle si los datos apoyan entrar. No gasta nada hasta que pulses «Analizar» allí.',
  posicion: 'Abre el panel de IA para preguntarle si sigue en pie el motivo de esta operación. No gasta nada hasta que pulses «Analizar» allí.',
  diario: 'Abre el panel de IA para revisar tus operaciones cerradas: qué va bien, qué se repite y qué corregir. No gasta nada hasta que pulses «Analizar» allí.',
};

export function BotonIA({ peticion, texto = '🤖 Analizar con IA' }: { peticion: PeticionAnalisis; texto?: string }) {
  return (
    <Tooltip label={AYUDAS[peticion.tipo]} multiline w={280} withArrow openDelay={300}>
      <Button size="compact-xs" variant="light" color="teal" onClick={() => pedirAnalisis(peticion)}>
        {texto}
      </Button>
    </Tooltip>
  );
}
