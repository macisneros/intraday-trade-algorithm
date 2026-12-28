import type { ParteEntradaPos, HorarioMercadoPos, PlanEntradaRadar } from '../api/tipos';
import { cabenPar, clasePar, ocupaUsd, pasoPrecio, redondearPrecio, textoPrecio } from '../util/pares';


/** 🪜 El mismo plan contado desde el precio y el Stop escritos. Es la regla de `reajustar_plan`
 * (nucleo/entrada_escalonada.py), que es la que se guarda: si cambia allí, cambia aquí. */
export function ajustarPlanEntrada(plan: PlanEntradaRadar, precio: number, sl: number, compra: boolean, ticker = ''): PlanEntradaRadar {
  const usd = (v: number) => textoPrecio(v, ticker);
  const centavos = (v: number) => (clasePar(ticker) ? redondearPrecio(v, ticker) : Math.round(v * 100) / 100);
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
        if (Math.abs(nivel - t.precio) < pasoPrecio(precio, ticker) / 2) return t;
        return { ...t, precio: centavos(nivel), cuando: `Si retrocede a ${usd(centavos(nivel))}` };
      }
      if (t.tipo === 'confirmacion')
        return { ...t, precio: centavos(precio), cuando: `Si la siguiente vela cierra por ${compra ? 'encima' : 'debajo'} de ${usd(precio)}` };
      return { ...t, precio: centavos(precio) };
    }),
  };
}

/** Acciones que da un monto, como las calcula el servidor (`calcular_cantidad_desde_monto`). */
export function accionesDeMonto(monto: number, precio: number, enteras: boolean, ticker = '', apalancamiento?: number, cambio?: number | null, orden?: number | null): number {
  if (monto <= 0 || precio <= 0) return 0;
  const coste = ocupaUsd(ticker, precio, 1, apalancamiento, cambio, orden);
  if (clasePar(ticker)) return cabenPar(monto / coste, ticker);
  return enteras ? Math.floor(monto / coste + 1e-9) : Math.round((monto / coste) * 1e4) / 1e4;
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

/** La señal del activo si la operación no va a su favor ('NINGUNA' si ahora no tiene): el plan por partes es de la señal,
 * así que en esos casos no hay. */
export function senalEnContra(veredicto: string | undefined, direccion: 'LONG' | 'SHORT'): 'COMPRA' | 'VENTA' | 'NINGUNA' | null {
  const v = veredicto?.trim().toUpperCase();
  if (!v) return null;
  const senal = v.startsWith('COMPRA') ? 'COMPRA' : v.startsWith('VENTA') ? 'VENTA' : 'NINGUNA';
  return senal === (direccion === 'LONG' ? 'COMPRA' : 'VENTA') ? null : senal;
}

/** Lo que pasa de la parte 1 se toma de las siguientes, por orden. Si las compras ahora, cada acción arriesga hasta el Stop
 * desde tu precio en vez de desde el de su parte: la diferencia (en la moneda del precio), cuántas son, de qué partes y el
 * precio que esperaba la primera de ellas que era mejor. null sin Stop o sin acciones de más. */
export function riesgoDeMas(plan: PlanEntradaRadar, cantidad: number, sl: number) {
  const ahora = plan.tramos[0]?.precio ?? 0;
  if (!(sl > 0) || !(ahora > 0)) return null;
  let sobra = cantidad - plan.tramos[0].acciones;
  if (sobra <= 1e-9) return null;
  let usd = 0;
  let acciones = 0;
  let precio = 0;
  const partes: number[] = [];
  for (const t of plan.tramos.slice(1)) {
    if (sobra <= 1e-9) break;
    const n = Math.min(sobra, t.acciones);
    sobra -= n;
    const mas = Math.abs(ahora - sl) - Math.abs(t.precio - sl);
    if (mas <= 1e-9) continue;
    usd += n * mas;
    acciones += n;
    partes.push(t.parte);
    if (!precio) precio = t.precio;
  }
  return usd > 0 ? { usd, acciones, partes, precio } : null;
}

/** 🪜 Acciones que proponer para la parte que le falta a una posición: las que caben en tu riesgo máximo con su Stop o,
 * si no cabe ninguna, las del plan (para que no quede vacío: el formulario dice por qué no cabe y cómo registrarla igual). */
export const accionesDeParte = (sig: Pick<ParteEntradaPos, 'acciones' | 'del_plan'>): number => (sig.acciones > 0 ? sig.acciones : (sig.del_plan ?? 0));
