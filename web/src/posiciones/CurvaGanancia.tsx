import { useState } from 'react';
import { Group, Text, Tooltip } from '@mantine/core';
import type { VistaPosiciones } from '../api/tipos';

const W = 900;
const H = 220;
const PAD = { l: 78, r: 12, t: 12, b: 28 };
const COLOR_SPY = '#338ced';
/** 💵 Depósitos, retiros y correcciones: mueven el capital, no lo ganado operando. */
const COLOR_MOVIMIENTO = '#fab005';
/** Hasta aquí se escribe el nombre de cada operación; con más, solo unas cuantas fechas. */
const MAX_NOMBRES = 12;
const N_FECHAS = 7;
/** Con más, los puntos se pisarían: solo se dibuja el que tienes debajo del cursor. */
const MAX_PUNTOS = 40;
/** Los que se pueden señalar bien. Con más operaciones el globo va por día, semana o mes; la línea las sigue dibujando todas. */
const MAX_TRAMOS = 150;
const MAX_LISTA_DIA = 8;

const MESES = ['ene', 'feb', 'mar', 'abr', 'may', 'jun', 'jul', 'ago', 'sep', 'oct', 'nov', 'dic'];

function fechaCorta(iso: string | undefined, conAnio: boolean): string {
  const [a, m, d] = (iso ?? '').split('-').map(Number);
  if (!a || !m || !d || !MESES[m - 1]) return '';
  return `${d} ${MESES[m - 1]}${conAnio ? ` ${String(a).slice(2)}` : ''}`;
}

type Punto = VistaPosiciones['diario']['curva'][number];

/** Textos del eje: cada operación si caben; si no, unas pocas fechas repartidas y sin repetir. */
function etiquetasEje(puntos: Punto[]): { i: number; texto: string }[] {
  if (puntos.length <= MAX_NOMBRES) return puntos.map((p, i) => ({ i, texto: p.etiqueta }));
  const anios = new Set(puntos.map((p) => p.fecha?.slice(0, 4)).filter(Boolean));
  const ultimo = puntos.length - 1;
  const salida: { i: number; texto: string }[] = [];
  for (let k = 0; k < N_FECHAS; k++) {
    // El primer punto es «Inicio», que no tiene fecha: se usa la de la primera operación.
    const i = Math.round((k * ultimo) / (N_FECHAS - 1));
    const texto = fechaCorta(puntos[Math.max(1, i)].fecha, anios.size > 1);
    if (texto && !salida.some((e) => e.texto === texto)) salida.push({ i, texto });
  }
  return salida;
}

/** Lunes de la semana de esa fecha. */
function lunes(iso: string): string {
  const d = new Date(`${iso}T00:00:00Z`);
  d.setUTCDate(d.getUTCDate() - ((d.getUTCDay() + 6) % 7));
  return d.toISOString().slice(0, 10);
}

type Nivel = { clave: (fecha: string) => string; titulo: (fecha: string) => string; lista: boolean };

/** De más a menos detalle. */
const NIVELES: Nivel[] = [
  { clave: (f) => f, titulo: (f) => fechaCorta(f, true), lista: true },
  { clave: lunes, titulo: (f) => `Semana del ${fechaCorta(lunes(f), true)}`, lista: false },
  { clave: (f) => f.slice(0, 7), titulo: (f) => fechaCorta(f, true).replace(/^\d+ /, ''), lista: false },
];

function agrupar(puntos: Punto[], nivel: Nivel): [number, number][] {
  const tramos: [number, number][] = [];
  let actual = '';
  puntos.forEach((p, i) => {
    const clave = p.fecha ? nivel.clave(p.fecha) : '';
    if (clave && clave === actual) tramos[tramos.length - 1][1] = i;
    else tramos.push([i, i]);
    actual = clave;
  });
  return tramos;
}

/** Tramos que se señalan con el cursor, [primero, último]: cada operación o, si no caben, cada día, semana o mes. */
function tramosDe(puntos: Punto[]): { tramos: [number, number][]; nivel: Nivel } {
  if (puntos.length - 1 <= MAX_TRAMOS) return { tramos: puntos.map((_, i) => [i, i]), nivel: NIVELES[0] };
  const opciones = NIVELES.map((nivel) => ({ nivel, tramos: agrupar(puntos, nivel) }));
  return opciones.find((o) => o.tramos.length - 1 <= MAX_TRAMOS) ?? opciones[opciones.length - 1];
}

/** Curva del Diario: capital de la cuenta o ganancia neta acumulada (verde si se ganó operando, roja si no). */
export function CurvaGanancia({
  puntos,
  parcial = false,
  conSpy = false,
  delPortafolio = false,
  deMovimientos = false,
}: {
  puntos: Punto[];
  /** 💵 Solo depósitos, retiros y correcciones: lo movido en neto, desde $0. */
  deMovimientos?: boolean;
  parcial?: boolean;
  /** 💾 La curva es la del capital de un portafolio guardado, no la de la cuenta. */
  delPortafolio?: boolean;
  /** Añade lo que tendrías en el SPY, si viene en los puntos. */
  conSpy?: boolean;
}) {
  const [activo, setActivo] = useState<number | null>(null);
  if (puntos.length < 2) return null;
  // 💰 Si cada cierre guarda su capital, la curva va en capital y parte del que tenías; si no, desde $0.
  const enCapital = puntos.every((p) => p.capital != null);
  const ys = puntos.map((p) => (enCapital ? (p.capital as number) : p.acumulado));
  const spy = conSpy && enCapital && puntos.every((p) => p.spy != null) ? puntos.map((p) => p.spy as number) : null;
  const base = enCapital ? ys[0] : 0;
  const menor = Math.min(base, ...ys, ...(spy ?? []));
  const mayor = Math.max(base, ...ys, ...(spy ?? []));
  // Sin ganar ni perder nada no hay altura que repartir: la línea va por el centro y no pegada arriba.
  const plana = mayor - menor < 0.005;
  const yMin = plana ? base - 1 : menor;
  const yMax = plana ? base + 1 : mayor;
  const rango = yMax - yMin;
  const ultimo = puntos.length - 1;
  const paso = (W - PAD.l - PAD.r) / ultimo;
  const x = (i: number) => PAD.l + i * paso;
  const y = (v: number) => PAD.t + ((yMax - v) * (H - PAD.t - PAD.b)) / rango;
  // El color lo da lo ganado operando (lo que metas o saques de la cuenta no cuenta).
  const positivo = puntos[ultimo].acumulado >= 0;
  const color = positivo ? '#00c853' : '#ff1744';
  const trazo = (vs: number[]) => vs.map((v, i) => `${i ? 'L' : 'M'}${x(i).toFixed(1)},${y(v).toFixed(1)}`).join(' ');
  const linea = trazo(ys);
  const area = `${linea} L${x(ultimo).toFixed(1)},${y(base).toFixed(1)} L${x(0).toFixed(1)},${y(base).toFixed(1)} Z`;
  const usd2 = (v: number) =>
    `${v < 0 ? '-' : ''}$${Math.abs(v).toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
  // Con centavos, como en el globo: el tope y el suelo son el capital exacto de un punto.
  const fmt = usd2;
  const conSigno = (v: number) => `${v < 0 ? '' : '+'}${usd2(v)}`;
  const entre = (a: number, b: number) => Math.round((puntos[b].acumulado - puntos[a].acumulado) * 100) / 100;
  const { tramos, nivel } = tramosDe(puntos);
  /** Lo que dice el globo: el detalle de la operación o, si el tramo junta varias, su resumen. */
  const lineas = (a: number, b: number): string[] => {
    if (a === b) return puntos[b].detalle.split(' · ');
    const juntas = puntos.slice(a, b + 1);
    const ops = juntas
      .map((p, k) => ({ p, pnl: entre(a + k - 1, a + k), texto: `${p.etiqueta}: ${conSigno(entre(a + k - 1, a + k))}` }))
      .filter((o) => o.p.movimiento == null);
    const porPnl = [...ops].sort((p, q) => q.pnl - p.pnl);
    const detalle = nivel.lista
      ? [...ops.slice(0, MAX_LISTA_DIA).map((o) => o.texto), ...(ops.length > MAX_LISTA_DIA ? [`y ${ops.length - MAX_LISTA_DIA} más`] : [])]
      : ops.length
        ? [`${ops.filter((o) => o.pnl > 0).length} ganadoras`, `La mejor, ${porPnl[0].texto}`, `La peor, ${porPnl[ops.length - 1].texto}`]
        : [];
    return [
      `${nivel.titulo(puntos[b].fecha ?? '')}: ${ops.length} operaciones, ${conSigno(entre(a - 1, b))}`,
      ...detalle,
      // Lo que metiste, sacaste o corregiste entre esas operaciones.
      ...juntas.filter((p) => p.movimiento != null).map((p) => `${p.etiqueta}: ${conSigno(p.movimiento as number)}`),
    ];
  };
  const denso = puntos.length > MAX_PUNTOS;
  const radioHover = Math.max(4, Math.min(18, paso / 2));
  const eje = etiquetasEje(puntos);
  return (
    <div>
      {spy ? (
        <Group gap="md" justify="flex-end">
          <Text size="xs" c="dimmed">
            <span style={{ color }}>━</span> Tu cuenta
          </Text>
          <Text size="xs" c="dimmed">
            <span style={{ color: COLOR_SPY }}>╍</span> El mismo dinero en el SPY
          </Text>
        </Group>
      ) : null}
      <svg viewBox={`0 0 ${W} ${H}`} width="100%" role="img" aria-label={enCapital ? 'Capital de la cuenta' : deMovimientos ? 'Depósitos, retiros y correcciones acumulados' : 'Ganancia neta acumulada'}>
        <line x1={PAD.l} x2={W - PAD.r} y1={y(base)} y2={y(base)} stroke="rgba(160,170,185,0.5)" strokeDasharray="3 4" />
        {(plana ? [base] : [yMax, yMin]).map((v) => (
          <text key={v} x={PAD.l - 6} y={y(v) + 4} textAnchor="end" fontSize="11" fill="#9aa0a6">
            {fmt(v)}
          </text>
        ))}
        <path d={area} fill={positivo ? 'rgba(0,200,83,0.14)' : 'rgba(255,23,68,0.14)'} />
        {spy ? <path d={trazo(spy)} fill="none" stroke={COLOR_SPY} strokeWidth={2} strokeDasharray="7 5" data-testid="linea-spy" /> : null}
        <path d={linea} fill="none" stroke={color} strokeWidth={denso ? 2 : 2.4} strokeLinejoin="round" />
        {tramos.map(([a, i]) => (
          <Tooltip
            key={i}
            multiline
            withArrow
            events={{ hover: true, focus: true, touch: true }}
            label={
              <>
                <Text size="sm" fw={700}>
                  {enCapital
                    ? `${delPortafolio ? 'Capital del portafolio' : parcial && i > 0 ? 'Capital solo con estas operaciones' : 'Capital'}: ${usd2(ys[i])}`
                    : `${deMovimientos ? 'Movido en neto' : 'Acumulado'}: ${conSigno(puntos[i].acumulado)}`}
                </Text>
                {spy ? <Text size="xs">{`Con el SPY tendrías: ${usd2(spy[i])}`}</Text> : null}
                {enCapital && i > 0 && puntos[i].movimiento == null ? (
                  <Text size="xs">{`Ganado hasta aquí: ${conSigno(puntos[i].acumulado)}${puntos[i].acumulado_pct ? ` (${puntos[i].acumulado_pct} ${delPortafolio ? 'del portafolio' : 'de la cuenta'})` : ''}`}</Text>
                ) : null}
                {lineas(a, i).map((l, k) => (
                  <Text key={k} size="xs">
                    {l}
                  </Text>
                ))}
              </>
            }
          >
            <g
              style={{ cursor: 'pointer' }}
              data-testid="punto-curva"
              onMouseEnter={denso ? () => setActivo(i) : undefined}
              onMouseLeave={denso ? () => setActivo((v) => (v === i ? null : v)) : undefined}
            >
              {/* Zona amplia e invisible: no hace falta acertar justo en el punto. Con muchos, toda su franja vertical. */}
              {denso ? (
                <rect x={x(a) - paso / 2} y={PAD.t} width={paso * (i - a + 1)} height={H - PAD.t - PAD.b} fill="transparent" />
              ) : (
                <circle cx={x(i)} cy={y(ys[i])} r={radioHover} fill="transparent" />
              )}
              {puntos[i].movimiento != null ? (
                // 💵 Un depósito, retiro o corrección: hueco y de otro color, para no confundirlo con una operación.
                !denso || activo === i ? (
                  <circle cx={x(i)} cy={y(ys[i])} r={4} fill="#1a1b1e" stroke={COLOR_MOVIMIENTO} strokeWidth={2} data-testid="punto-movimiento" />
                ) : null
              ) : !denso || activo === i ? (
                <circle cx={x(i)} cy={y(ys[i])} r={4} fill={color} />
              ) : null}
            </g>
          </Tooltip>
        ))}
        {eje.map(({ i, texto }) => (
          <text key={i} x={x(i)} y={H - 8} textAnchor={i === 0 ? 'start' : i === ultimo ? 'end' : 'middle'} fontSize="10" fill="#9aa0a6">
            {texto}
          </text>
        ))}
      </svg>
    </div>
  );
}
