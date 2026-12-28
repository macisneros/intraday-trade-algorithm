import type { ParteEntradaPos } from '../api/tipos';

/** 🪜 Por qué la parte que le falta a la posición no cabe entera en tu riesgo máximo, y qué hacer. */
export function NotaRiesgoParte({ sig }: { sig: Pick<ParteEntradaPos, 'acciones' | 'del_plan'> }) {
  return sig.acciones > 0 ? (
    <> Con el Stop de la posición solo caben <b>{sig.acciones}</b> en tu riesgo máximo por operación (el plan pedía {sig.del_plan}).</>
  ) : (
    <>
      {' '}
      Con el Stop de la posición ya no cabe ninguna acción más en tu riesgo máximo por operación: se proponen las {sig.del_plan} del plan, pero para registrarlas
      sube el Stop de la posición o marca «Forzar registro superando límites».
    </>
  );
}
