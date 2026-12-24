import { useId, useState, type PointerEvent } from 'react';
import { Box, Group, Paper, Text } from '@mantine/core';
import { useElementSize } from '@mantine/hooks';
import { ANCHO_SIN_MEDIR, limites, marcas, separar, tinte } from './mapa';

export interface Serie {
  nombre: string;
  color: string;
  valores: number[];
  /** La que importa: más gruesa y con el fondo relleno. */
  principal?: boolean;
}

const IZQ = 52;
const ARRIBA = 8;
const ABAJO = 24;
const GLOBO = 210;
const pct = (v: number) => `${v > 0 ? '+' : ''}${v.toFixed(1)} %`;

interface Props {
  titulo: string;
  fechas: string[];
  series: Serie[];
  alto: number;
  /** Día señalado, común a todas las curvas de la sección. */
  cursor: number | null;
  onCursor: (i: number | null) => void;
}

/** Curvas en % sobre las mismas fechas, a todo el ancho, con un cursor que marca el día y un globo con sus valores. */
export function GraficoLineas({ titulo, fechas, series, alto, cursor, onCursor }: Props) {
  const { ref, width } = useElementSize();
  const id = useId();
  const [encima, setEncima] = useState(false);
  const an = width || ANCHO_SIN_MEDIR;
  // A la derecha, dónde acaba cada una: con su nombre si hay sitio.
  const conNombre = an >= 800;
  const ancho = an - IZQ - (conNombre ? 160 : 70);
  const plano = alto - ARRIBA - ABAJO;
  const n = fechas.length;
  const [y0, y1] = limites([0, ...series.flatMap((s) => s.valores)], 0.04);
  const px = (i: number) => (n > 1 ? (i / (n - 1)) * ancho : 0);
  const py = (v: number) => plano - ((v - y0) / (y1 - y0)) * plano;
  const mover = (e: PointerEvent<SVGSVGElement>) => {
    const caja = e.currentTarget.getBoundingClientRect();
    if (!caja.width || n < 1) return;
    const x = ((e.clientX - caja.left) / caja.width) * an - IZQ;
    setEncima(true);
    onCursor(Math.min(n - 1, Math.max(0, Math.round((x / ancho) * (n - 1)))));
  };
  // El 1 de enero de cada año.
  const anios = fechas.map((f, i) => ({ i, anio: f.slice(0, 4) })).filter(({ i, anio }) => i > 0 && anio !== fechas[i - 1].slice(0, 4));
  const dia = cursor !== null && cursor < n ? cursor : null;
  const linea = (s: Serie) => s.valores.map((v, i) => `${px(i).toFixed(1)},${py(v).toFixed(1)}`).join(' ');
  // La principal, la última: queda por encima.
  const orden = [...series].sort((a, b) => Number(Boolean(a.principal)) - Number(Boolean(b.principal)));
  // Todas del mismo ancho: solo se apartan hacia arriba o hacia abajo.
  const finales = separar(series.map((s) => ({ x: 500, y: py(s.valores[n - 1] ?? 0), w: 1000, h: 16 })), 0, 1000, plano + 8);
  const gris = 'var(--mantine-color-dimmed)';
  return (
    <div>
      <Text size="sm" fw={600} mb={4}>
        {titulo}
      </Text>
      <Box ref={ref} style={{ position: 'relative' }}>
        <svg
          viewBox={`0 0 ${an} ${alto}`}
          style={{ width: '100%', display: 'block' }}
          role="img"
          aria-label={`${titulo}: ${series.map((s) => `${s.nombre} acaba en ${s.valores[n - 1]?.toFixed(1)} %`).join('; ')}`}
          onPointerMove={mover}
          onPointerLeave={() => {
            setEncima(false);
            onCursor(null);
          }}
        >
          <defs>
            {orden.map((s, i) =>
              s.principal ? (
                <linearGradient key={s.nombre} id={`${id}-${i}`} gradientUnits="userSpaceOnUse" x1="0" x2="0" y1={py(0) > plano / 2 ? 0 : plano} y2={py(0)}>
                  <stop offset="0" stopColor={s.color} stopOpacity={0.32} />
                  <stop offset="1" stopColor={s.color} stopOpacity={0.02} />
                </linearGradient>
              ) : null,
            )}
          </defs>
          <g transform={`translate(${IZQ},${ARRIBA})`}>
            {marcas(y0, y1, Math.max(3, Math.round(plano / 45))).map((v) => (
              <g key={v}>
                <line x2={ancho} y1={py(v)} y2={py(v)} stroke={v === 0 ? gris : 'var(--mantine-color-default-border)'} strokeOpacity={v === 0 ? 0.7 : 0.6} />
                <text x={-10} y={py(v)} textAnchor="end" dominantBaseline="central" fontSize={12} fill={gris}>
                  {v} %
                </text>
              </g>
            ))}
            {anios.map(({ i, anio }) => (
              <g key={anio}>
                <line x1={px(i)} x2={px(i)} y2={plano} stroke="var(--mantine-color-default-border)" strokeOpacity={0.6} />
                <text x={px(i)} y={plano + 17} textAnchor="middle" fontSize={12} fill={gris}>
                  {anio}
                </text>
              </g>
            ))}
            {orden.map((s, i) => (
              <g key={s.nombre}>
                {s.principal ? <polygon points={`0,${py(0)} ${linea(s)} ${px(n - 1)},${py(0)}`} fill={`url(#${id}-${i})`} /> : null}
                <polyline points={linea(s)} fill="none" stroke={s.color} strokeWidth={s.principal ? 2 : 1.5} strokeOpacity={s.principal ? 1 : 0.85} strokeLinejoin="round" />
              </g>
            ))}
            {series.map((s, i) => (
              <g key={s.nombre}>
                <circle cx={ancho + 12} cy={finales[i].y} r={4} fill={s.color} />
                <text x={ancho + 22} y={finales[i].y} dominantBaseline="central" fontSize={12} fill={gris}>
                  {conNombre ? `${s.nombre} ` : ''}
                  <tspan fontWeight={700} fill="var(--mantine-color-text)">
                    {pct(s.valores[n - 1] ?? 0)}
                  </tspan>
                </text>
              </g>
            ))}
            {dia !== null ? (
              <>
                <line x1={px(dia)} x2={px(dia)} y2={plano} stroke={gris} strokeDasharray="3 3" />
                {orden.map((s) => (
                  <circle key={s.nombre} cx={px(dia)} cy={py(s.valores[dia])} r={4} fill={s.color} stroke="var(--mantine-color-body)" strokeWidth={2} />
                ))}
              </>
            ) : null}
          </g>
        </svg>
        {encima && dia !== null ? (
          <Paper
            withBorder
            shadow="md"
            p="xs"
            radius="md"
            w={GLOBO}
            style={{ position: 'absolute', top: 4, left: IZQ + px(dia) + (px(dia) > ancho / 2 ? -GLOBO - 14 : 14), pointerEvents: 'none', background: tinte('var(--mantine-color-body)', 92) }}
          >
            <Text size="xs" c="dimmed" mb={4}>
              {fechas[dia]}
            </Text>
            {[...series]
              .sort((a, b) => b.valores[dia] - a.valores[dia])
              .map((s) => (
                <Group key={s.nombre} justify="space-between" gap="xs" wrap="nowrap">
                  <Group gap={6} wrap="nowrap">
                    <Box w={8} h={8} style={{ borderRadius: 4, background: s.color, flexShrink: 0 }} />
                    <Text size="xs">{s.nombre}</Text>
                  </Group>
                  <Text size="xs" fw={700}>
                    {pct(s.valores[dia])}
                  </Text>
                </Group>
              ))}
          </Paper>
        ) : null}
      </Box>
    </div>
  );
}
