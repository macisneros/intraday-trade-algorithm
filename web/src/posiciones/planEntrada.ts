import type { HorarioMercadoPos, PlanEntradaRadar } from '../api/tipos';

const usd = (v: number) => `$${v.toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
const centavos = (v: number) => Math.round(v * 100) / 100;

/** 🪜 El mismo plan contado desde el precio y el Stop escritos. Es la regla de `reajustar_plan`
 * (nucleo/entrada_escalonada.py), que es la que se guarda: si cambia allí, cambia aquí. */
export function ajustarPlanEntrada(plan: PlanEntradaRadar, precio: number, sl: number, compra: boolean): PlanEntradaRadar {
  if (precio <= 0) return plan;
  const signo = compra ? -1 : 1;
  const r = sl > 0 ? (precio - sl) * -signo : null;
  if (r !== null && r <= 0) return plan;
  const antes = plan.tramos.find((t) => t.tipo === 'ahora')?.precio;
  return {
    ...plan,
    tramos: plan.tramos.map((t) => {
      if (t.tipo === 'retroceso') {
        const mejora = (t.precio - precio) * signo;
        let nivel = t.precio;
        if (r === null) {
          if (mejora <= 0 && antes) nivel = precio + (t.precio - antes);
        } else if (mejora < 0.105 * r || r - mejora < 0.175 * r) nivel = precio + signo * 0.5 * r;
        if (Math.abs(nivel - t.precio) < 0.005) return t;
        return { ...t, precio: centavos(nivel), cuando: `Si retrocede a ${usd(centavos(nivel))}` };
      }
      if (t.tipo === 'confirmacion')
        return { ...t, precio: centavos(precio), cuando: `Si la siguiente vela cierra por ${compra ? 'encima' : 'debajo'} de ${usd(precio)}` };
      return { ...t, precio: centavos(precio) };
    }),
  };
}

/** Acciones que da un monto, como las calcula el servidor (`calcular_cantidad_desde_monto`). */
export function accionesDeMonto(monto: number, precio: number, enteras: boolean): number {
  if (monto <= 0 || precio <= 0) return 0;
  return enteras ? Math.floor(monto / precio + 1e-9) : Math.round((monto / precio) * 1e4) / 1e4;
}

const MINUTOS_MARCO: Record<string, number> = { '1h': 60, '4h': 240, '1D': 1440, '1W': 10080 };

/** Si esa fecha y hora (NY) son de hace como mucho una vela de su marco, contando desde la última publicada: la misma
 * regla que `_senal_de_ahora_vale` (api/rutas/posiciones.py). */
export function esEntradaDeAhora(fecha: string, hora: string, horario: HorarioMercadoPos | undefined, marco: string): boolean {
  const ultima = Date.parse(`${horario?.fecha_default}T${horario?.hora_default}:00Z`);
  const entrada = Date.parse(`${fecha}T${hora.slice(0, 5)}:00Z`);
  if (Number.isNaN(entrada)) return false;
  return Number.isNaN(ultima) || ultima - entrada <= (MINUTOS_MARCO[marco] ?? 15) * 60_000;
}

/** La señal del activo si la operación va contra ella: el plan por partes es de la señal, así que en ese caso no hay. */
export function senalEnContra(veredicto: string | undefined, direccion: 'LONG' | 'SHORT'): 'COMPRA' | 'VENTA' | null {
  const contraria = direccion === 'LONG' ? 'VENTA' : 'COMPRA';
  return veredicto?.trim().toUpperCase().startsWith(contraria) ? contraria : null;
}
