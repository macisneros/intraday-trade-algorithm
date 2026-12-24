import { Box, Group, Text, Tooltip } from '@mantine/core';
import { useElementSize } from '@mantine/hooks';
import type { ComparacionMetodos } from '../api/tipos';
import { agrupar, ANCHO_SIN_MEDIR, colocar, limites, marcas, separar, tinte } from './mapa';

export interface Metodo {
  clave: string;
  nombre: string;
  /** El mismo número que en la tabla. */
  numero: number;
  x: number;
  y: number;
}

const AL = 380;
const IZQ = 52;
const ABAJO = 44;
const ARRIBA = 10;
const ALTO = AL - ABAJO - ARRIBA;
const ALTO_ETIQUETA = 24;
const ALTO_NOMBRE = 18;
const FONDO = 'var(--mantine-color-body)';
const LINEA = 'var(--mantine-color-default-border)';
const SUAVE = 'var(--mantine-color-dimmed)';
const TEXTO = 'var(--mantine-color-text)';
const GRIS = '#8a8a8a';
const AZUL = '#338ced';
const NARANJA = '#e76624';
const VERDE = '#00a888';
const color = (clave: string) => (clave === 'actual' ? NARANJA : clave === 'iguales' ? VERDE : AZUL);
const pct = (v: number) => `${v.toFixed(1)} %`;
const detalle = (m: Metodo) => `${m.numero}. ${m.nombre}: rendimiento ${pct(m.y)} · volatilidad ${pct(m.x)}`;

/** Volatilidad (abajo) contra rendimiento (izquierda) de cada método, con la frontera eficiente y los activos sueltos. */
export function MapaRiesgo({ metodos, frontera, activos }: { metodos: Metodo[]; frontera: ComparacionMetodos['frontera']; activos: ComparacionMetodos['activos'] }) {
  const { ref, width } = useElementSize();
  const an = width || ANCHO_SIN_MEDIR;
  const ancho = an - IZQ - 12;
  // El tamaño lo dan los métodos: un activo muy volátil los dejaría a todos amontonados en una esquina.
  const [mx0, mx1] = limites(metodos.map((m) => m.x), 0.4);
  const [my0, my1] = limites(metodos.map((m) => m.y), 0.4);
  const dentro = activos.filter((a) => a.x >= mx0 && a.x <= mx1 && a.y >= my0 && a.y <= my1);
  const fuera = activos.filter((a) => !dentro.includes(a));
  const [x0, x1] = limites([...metodos, ...dentro].map((m) => m.x), 0.06);
  const [y0, y1] = limites([...metodos, ...dentro].map((m) => m.y), 0.1);
  const px = (x: number) => ((x - x0) / (x1 - x0)) * ancho;
  const py = (y: number) => ALTO - ((y - y0) / (y1 - y0)) * ALTO;
  // Los que dan casi lo mismo comparten etiqueta, en vez de apartarse a sitios que no son el suyo.
  const reales = metodos.map((m) => ({ x: px(m.x), y: py(m.y) }));
  const grupos = agrupar(reales, 14).map((g) => {
    const suyos = g.map((i) => metodos[i]);
    const texto = suyos.map((m) => m.numero).join(' · ');
    const medio = (eje: 'x' | 'y') => g.reduce((s, i) => s + reales[i][eje], 0) / g.length;
    // De color propio si alguno lo tiene: «Pesos iguales» no se pierde entre los demás.
    const tono = suyos.map((m) => color(m.clave)).find((c) => c !== AZUL) ?? AZUL;
    return { suyos, texto, tono, x: medio('x'), y: medio('y'), w: Math.max(ALTO_ETIQUETA, texto.length * 6.4 + 16), h: ALTO_ETIQUETA };
  });
  const sitios = separar(grupos, 4, ancho, ALTO);
  // Los activos que no caben van en el borde, con una flecha hacia donde están y sus cifras.
  const nombres = dentro.map((a) => {
    const w = a.ticker.length * 9 + 22;
    return { x: px(a.x) + (px(a.x) > ancho - 60 ? -1 : 1) * (w / 2 - 6), y: py(a.y), w, h: ALTO_NOMBRE };
  });
  const avisos = fuera.map((a) => {
    const texto = an < 700 ? a.ticker : `${a.ticker}: rendimiento ${pct(a.y)} · volatilidad ${pct(a.x)}`;
    const [x, y] = [px(a.x), py(a.y)];
    return { ...a, texto, izquierda: x < ancho / 2, giro: (Math.atan2(y < 0 ? -1 : y > ALTO ? 1 : 0, x < 0 ? -1 : x > ancho ? 1 : 0) * 180) / Math.PI, caja: { x, y, w: texto.length * 6.6 + 26, h: ALTO_NOMBRE } };
  });
  const bordes = colocar(avisos.map((a) => a.caja), [...sitios, ...nombres], ancho, ALTO);
  return (
    <div>
      <Box ref={ref}>
        <svg viewBox={`0 0 ${an} ${AL}`} style={{ width: '100%', display: 'block' }} role="img" aria-label="Mapa de volatilidad y rendimiento de cada método. Los mismos datos están en la tabla.">
          <defs>
            <clipPath id="mapa-riesgo-dentro">
              <rect width={ancho} height={ALTO} />
            </clipPath>
          </defs>
          <g transform={`translate(${IZQ},${ARRIBA})`}>
            {marcas(y0, y1, 6).map((v) => (
              <g key={`y${v}`}>
                <line x2={ancho} y1={py(v)} y2={py(v)} stroke={v === 0 ? SUAVE : LINEA} strokeOpacity={v === 0 ? 0.7 : 0.6} />
                <text x={-10} y={py(v)} textAnchor="end" dominantBaseline="central" fontSize={12} fill={SUAVE}>
                  {v} %
                </text>
              </g>
            ))}
            {marcas(x0, x1, Math.max(4, Math.round(ancho / 140))).map((v) => (
              <g key={`x${v}`}>
                <line x1={px(v)} x2={px(v)} y2={ALTO} stroke={LINEA} strokeOpacity={0.6} />
                <text x={px(v)} y={ALTO + 17} textAnchor="middle" fontSize={12} fill={SUAVE}>
                  {v} %
                </text>
              </g>
            ))}
            <text y={ALTO + 37} fontSize={12} fill={SUAVE}>
              ↖ Mejor: más rendimiento con menos riesgo
            </text>
            <text x={ancho} y={ALTO + 37} textAnchor="end" fontSize={12} fill={SUAVE}>
              Volatilidad (riesgo) →
            </text>
            <g clipPath="url(#mapa-riesgo-dentro)">
              <polyline points={frontera.map((p) => `${px(p.x)},${py(p.y)}`).join(' ')} fill="none" stroke={AZUL} strokeOpacity={0.55} strokeWidth={2} strokeLinejoin="round" strokeLinecap="round" />
            </g>
            {dentro.map((a) => {
              const alFinal = px(a.x) > ancho - 60;
              return (
                <Tooltip.Floating key={a.ticker} label={`${a.ticker} solo: rendimiento ${pct(a.y)} · volatilidad ${pct(a.x)}`}>
                  <g>
                    <circle cx={px(a.x)} cy={py(a.y)} r={14} fill="transparent" />
                    <circle cx={px(a.x)} cy={py(a.y)} r={4} fill={GRIS} />
                    <text x={px(a.x) + (alFinal ? -9 : 9)} y={py(a.y)} textAnchor={alFinal ? 'end' : 'start'} dominantBaseline="central" fontSize={12} fill={SUAVE}>
                      {a.ticker}
                    </text>
                  </g>
                </Tooltip.Floating>
              );
            })}
            {avisos.map((a, i) => {
              const { x, y, w } = bordes[i];
              const lado = a.izquierda ? -1 : 1;
              return (
                <Tooltip.Floating key={a.ticker} label={`${a.ticker} solo, fuera del mapa: rendimiento ${pct(a.y)} · volatilidad ${pct(a.x)}`}>
                  <g>
                    <rect x={x - w / 2} y={y - ALTO_NOMBRE / 2} width={w} height={ALTO_NOMBRE} fill="transparent" />
                    <path d="M-5,-5 L5,0 L-5,5 Z" fill={GRIS} transform={`translate(${x + lado * (w / 2 - 7)},${y}) rotate(${a.giro})`} />
                    <text x={x + lado * (w / 2 - 18)} y={y} textAnchor={a.izquierda ? 'start' : 'end'} dominantBaseline="central" fontSize={12} fill={SUAVE}>
                      {a.texto}
                    </text>
                  </g>
                </Tooltip.Floating>
              );
            })}
            {grupos.map((g, i) =>
              Math.hypot(sitios[i].x - g.x, sitios[i].y - g.y) > 3 ? (
                <g key={`l${g.texto}`}>
                  <line x1={g.x} y1={g.y} x2={sitios[i].x} y2={sitios[i].y} stroke={g.tono} strokeOpacity={0.6} />
                  <circle cx={g.x} cy={g.y} r={3} fill={g.tono} />
                </g>
              ) : null,
            )}
            {grupos.map((g, i) => (
              <Tooltip.Floating key={g.texto} label={g.suyos.map((m) => <div key={m.clave}>{detalle(m)}</div>)}>
                <g>
                  {[FONDO, tinte(g.tono, 28)].map((relleno) => (
                    <rect key={relleno} x={sitios[i].x - g.w / 2} y={sitios[i].y - g.h / 2} width={g.w} height={g.h} rx={g.h / 2} stroke={g.tono} strokeWidth={1.5} style={{ fill: relleno }} />
                  ))}
                  <text x={sitios[i].x} y={sitios[i].y} textAnchor="middle" dominantBaseline="central" fontSize={12} fontWeight={700} fill={TEXTO} pointerEvents="none">
                    {g.texto}
                  </text>
                </g>
              </Tooltip.Floating>
            ))}
          </g>
        </svg>
      </Box>
      <Group gap="md" wrap="wrap" mt={4}>
        {[
          { texto: 'Método (su número está en la tabla)', c: AZUL, hay: metodos.some((m) => color(m.clave) === AZUL) },
          { texto: 'Mismo riesgo', c: NARANJA, hay: metodos.some((m) => m.clave === 'actual') },
          { texto: 'Pesos iguales', c: VERDE, hay: true },
          { texto: 'Un solo activo', c: GRIS, hay: dentro.length > 0 },
          { texto: 'Flecha: un activo que queda más allá del mapa', c: GRIS, hay: fuera.length > 0, flecha: true },
          { texto: 'Frontera eficiente: lo máximo que rindió cada nivel de riesgo', c: tinte(AZUL, 55), hay: frontera.length > 1, linea: true },
        ]
          .filter((l) => l.hay)
          .map((l) => (
            <Group key={l.texto} gap={6}>
              <Box w={l.linea ? 16 : 10} h={l.linea ? 2 : 10} style={{ borderRadius: l.flecha ? 0 : 5, background: l.c, clipPath: l.flecha ? 'polygon(0 0, 100% 50%, 0 100%)' : undefined }} />
              <Text size="xs" c="dimmed">
                {l.texto}
              </Text>
            </Group>
          ))}
      </Group>
    </div>
  );
}
