/** Cálculos del mapa de riesgo y de las curvas, sin dibujar nada. */

export interface Punto {
  x: number;
  y: number;
}

/** Marcas redondas (1, 2 o 5 por una potencia de 10) que caben entre dos valores. */
export function marcas(min: number, max: number, cuantas = 5): number[] {
  const bruto = (max - min) / cuantas;
  if (!(bruto > 0) || !Number.isFinite(bruto)) return [min];
  const base = 10 ** Math.floor(Math.log10(bruto));
  const paso = [1, 2, 5, 10].map((k) => k * base).find((p) => p >= bruto) ?? 10 * base;
  const salida: number[] = [];
  for (let k = Math.ceil(min / paso - 1e-9); k * paso <= max + paso * 1e-9; k++) salida.push(Number((k * paso).toPrecision(12)));
  return salida;
}

/** Los límites que abarcan esos valores con un margen a cada lado. */
export function limites(valores: number[], margen: number): [number, number] {
  const [a, b] = valores.reduce(([p, q], v) => [Math.min(p, v), Math.max(q, v)], [Infinity, -Infinity]);
  const aire = Math.max((b - a) * margen, 1);
  return [a - aire, b + aire];
}

export interface Caja {
  /** El centro. */
  x: number;
  y: number;
  w: number;
  h: number;
}

/** Aparta las etiquetas que se tapan, por el lado más corto, sin salirse del recuadro. */
export function separar(cajas: Caja[], aire: number, ancho: number, alto: number): Caja[] {
  const p = cajas.map((c, i) => ({ ...c, x: c.x + i * 1e-3, y: c.y + i * 1e-3 }));
  for (let vuelta = 0; vuelta < 300; vuelta++) {
    let movido = false;
    for (let i = 0; i < p.length; i++) {
      for (let j = i + 1; j < p.length; j++) {
        const [a, b] = [p[i], p[j]];
        const sobraX = (a.w + b.w) / 2 + aire - Math.abs(b.x - a.x);
        const sobraY = (a.h + b.h) / 2 + aire - Math.abs(b.y - a.y);
        if (sobraX <= 0 || sobraY <= 0) continue;
        // Si en ese lado no caben todas, tras varias vueltas se prueba también por el otro.
        const corto = sobraX < sobraY;
        const eje = corto === (vuelta < 60 || vuelta % 2 === 0) ? 'x' : 'y';
        const empuje = ((eje === 'x' ? sobraX : sobraY) / 2 + 0.05) * (b[eje] >= a[eje] ? 1 : -1);
        a[eje] -= empuje;
        b[eje] += empuje;
        movido = true;
      }
    }
    for (const c of p) {
      c.x = Math.min(ancho - c.w / 2, Math.max(c.w / 2, c.x));
      c.y = Math.min(alto - c.h / 2, Math.max(c.h / 2, c.y));
    }
    if (!movido) break;
  }
  return p;
}

/** Pone cada caja en el sitio libre más cercano, sin mover las que ya están: en su fila si cabe, y si no más arriba o más abajo. */
export function colocar(cajas: Caja[], ocupado: Caja[], ancho: number, alto: number): Caja[] {
  const puestas = [...ocupado];
  return cajas.map((c) => {
    const x = Math.min(ancho - c.w / 2, Math.max(c.w / 2, c.x));
    const y = Math.min(alto - c.h / 2, Math.max(c.h / 2, c.y));
    const libre = (v: number) => v >= c.h / 2 && v <= alto - c.h / 2 && !puestas.some((o) => Math.abs(o.x - x) < (o.w + c.w) / 2 && Math.abs(o.y - v) < (o.h + c.h) / 2);
    let sitio = y;
    for (let d = 0; d <= alto; d += 2) {
      const v = [y + d, y - d].find(libre);
      if (v !== undefined) {
        sitio = v;
        break;
      }
    }
    const caja = { ...c, x, y: sitio };
    puestas.push(caja);
    return caja;
  });
}

/** Junta los puntos que caen casi en el mismo sitio: sus posiciones en la lista, por grupos. */
export function agrupar(puntos: Punto[], distancia: number): number[][] {
  const grupos: number[][] = [];
  puntos.forEach((q, i) => {
    const g = grupos.find(([k]) => Math.hypot(puntos[k].x - q.x, puntos[k].y - q.y) <= distancia);
    if (g) g.push(i);
    else grupos.push([i]);
  });
  return grupos;
}

/** Ancho con el que se dibuja hasta saber el de la pantalla. */
export const ANCHO_SIN_MEDIR = 900;

/** Un color rebajado: `n` % de él y el resto transparente. */
export const tinte = (color: string, n: number) => `color-mix(in srgb, ${color} ${n}%, transparent)`;
