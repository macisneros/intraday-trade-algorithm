import { Box, SimpleGrid, Stack, Text, Tooltip } from '@mantine/core';
import { useElementSize } from '@mantine/hooks';
import type { MesesReparto } from '../api/tipos';
import { fmtDinero } from './formato';
import { ANCHO_SIN_MEDIR, marcas, tinte } from './mapa';

const ALTO = 300;
const ARRIBA = 50;
const COLORES = { malos: '#e76624', normal: '#338ced', buenos: '#00a888' };
const ZONAS = Object.entries(COLORES);
const SUAVE = 'var(--mantine-color-dimmed)';
/** «7 %» encima de cada barra. */
const veces = (v: number) => (v < 0.5 ? '<1 %' : `${Math.round(v)} %`);
const signo = (v: number, dec = 1) => `${v > 0 ? '+' : ''}${v.toFixed(dec)} %`;

/** 🔔 Cuánto habría subido o bajado la cartera entera en un mes, con todos los meses del histórico: cuanto más ancha, más te juegas. */
export function CampanaMeses({ m, monto }: { m: MesesReparto; monto: number | null }) {
  const { ref, width } = useElementSize();
  const an = width || ANCHO_SIN_MEDIR;
  const [x0, x1] = [m.tramos[0].desde, m.tramos[m.tramos.length - 1].hasta];
  const techo = Math.max(...m.tramos.map((t) => t.pct));
  const px = (v: number) => 24 + ((v - x0) / (x1 - x0)) * (an - 48);
  const py = (v: number) => ARRIBA + (1 - v / techo) * ALTO;
  const dinero = (v: number) => (monto ? `${v > 0 ? '+' : v < 0 ? '-' : ''}${fmtDinero(Math.round(Math.abs((monto * v) / 100))).replace(/\.\d+$/, '')}` : '');
  const cifra = (v: number) => `${signo(v)}${monto ? ` (${dinero(v)})` : ''}`;
  // Cada barra cambia de color justo en el límite, aunque caiga en medio de ella.
  const cortes = [px(x0), px(m.bajo), px(m.alto), px(x1)];
  const resumen = `En un mes, 9 de cada 10 veces quedó entre ${cifra(m.bajo)} y ${cifra(m.alto)}. El peor: ${cifra(m.peor)}.`;
  const base = ARRIBA + ALTO;
  const alto = base + (monto ? 66 : 48);
  const barra = (px(x1) - px(x0)) / m.tramos.length;
  const conCifra = barra >= 34;
  // La línea de lo típico no tapa la cifra de su barra.
  const suya = m.tramos.find((t) => m.medio >= t.desde && m.medio < t.hasta) ?? m.tramos[0];
  // Los tramos siempre se cortan en el 0.
  const perdio = Math.round(m.tramos.filter((t) => t.hasta <= 0).reduce((s, t) => s + t.pct, 0));
  const fichas = [
    { color: COLORES.malos, titulo: 'Meses muy malos', cifra: `Peor que ${signo(m.bajo)}`, monto: `Peor que ${dinero(m.bajo)}`, detalle: `1 de cada 20. El peor: ${cifra(m.peor)}.` },
    { color: COLORES.normal, titulo: 'Lo habitual', cifra: `De ${signo(m.bajo)} a ${signo(m.alto)}`, monto: `De ${dinero(m.bajo)} a ${dinero(m.alto)}`, detalle: `9 de cada 10. Lo típico: ${cifra(m.medio)}.` },
    { color: COLORES.buenos, titulo: 'Meses muy buenos', cifra: `Mejor que ${signo(m.alto)}`, monto: `Mejor que ${dinero(m.alto)}`, detalle: `1 de cada 20.${m.mejor === undefined ? '' : ` El mejor: ${cifra(m.mejor)}.`}` },
  ];
  return (
    <Stack gap="sm">
      <div>
        <Text fw={600}>Cuánto habría ganado o perdido tu cartera en un mes</Text>
        <Text size="xs" c="dimmed">
          Cuanto más alta la barra, más veces acabó ahí. Cuanto más ancho el dibujo, más te juegas.
        </Text>
      </div>
      <Box ref={ref}>
        <svg viewBox={`0 0 ${an} ${alto}`} style={{ width: '100%', display: 'block' }} role="img" aria-label={`Campana de la cartera. ${resumen} Lo típico: ${cifra(m.medio)}.`}>
          <defs>
            {ZONAS.map(([id], i) => (
              <clipPath key={id} id={`campana-${id}`}>
                <rect x={cortes[i]} width={Math.max(cortes[i + 1] - cortes[i], 0)} height={alto} />
              </clipPath>
            ))}
          </defs>
          {ZONAS.map(([id, color]) => (
            <g key={id} clipPath={`url(#campana-${id})`} fill={color}>
              {m.tramos.map((t) => (t.pct > 0 ? <rect key={t.desde} x={px(t.desde) + 1.5} y={py(t.pct)} width={px(t.hasta) - px(t.desde) - 3} height={base - py(t.pct)} rx={3} /> : null))}
            </g>
          ))}
          {conCifra
            ? m.tramos.map((t) =>
                t.pct > 0 ? (
                  <text key={t.desde} x={(px(t.desde) + px(t.hasta)) / 2} y={py(t.pct) - 7} textAnchor="middle" fontSize={12} fill={SUAVE}>
                    {veces(t.pct)}
                  </text>
                ) : null,
              )
            : null}
          <line x1={px(x0)} x2={px(x1)} y1={base} y2={base} stroke="var(--mantine-color-default-border)" />
          <g stroke="var(--mantine-color-text)" strokeOpacity={0.7} strokeDasharray="6 4">
            <line x1={px(m.medio)} x2={px(m.medio)} y1={22} y2={py(suya.pct) - (conCifra ? 22 : 0)} />
            <line x1={px(m.medio)} x2={px(m.medio)} y1={py(suya.pct)} y2={base} />
          </g>
          <text x={px(m.medio)} y={14} textAnchor="middle" fontSize={13} fontWeight={600} fill="var(--mantine-color-text)">
            Lo típico: {cifra(m.medio)}
          </text>
          {marcas(x0, x1, Math.max(4, Math.round(an / 110))).map((v) => (
            <g key={v} fill={SUAVE} textAnchor="middle" fontSize={12}>
              <text x={px(v)} y={base + 18}>
                {signo(v, Number.isInteger(v) ? 0 : 1)}
              </text>
              {monto ? (
                <text x={px(v)} y={base + 36}>
                  {dinero(v)}
                </text>
              ) : null}
            </g>
          ))}
          {x0 < 0 && x1 > 0 ? (
            <g fontSize={13} fontWeight={600} fill="var(--mantine-color-text)">
              {px(0) > 190 ? (
                <text x={px(0) - 12} y={alto - 6} textAnchor="end">
                  ← Perdió: {perdio} de cada 100
                </text>
              ) : null}
              {an - px(0) > 190 ? (
                <text x={px(0) + 12} y={alto - 6}>
                  Ganó: {100 - perdio} de cada 100 →
                </text>
              ) : null}
            </g>
          ) : null}
          {m.tramos.map((t) => (
            <Tooltip.Floating key={t.desde} label={`Entre ${signo(t.desde)} y ${signo(t.hasta)}: ${t.pct.toFixed(1)} % de las veces`}>
              <rect x={px(t.desde)} y={ARRIBA} width={px(t.hasta) - px(t.desde)} height={ALTO} fill="transparent" />
            </Tooltip.Floating>
          ))}
        </svg>
      </Box>
      <SimpleGrid cols={{ base: 1, sm: 3 }} spacing="sm">
        {fichas.map((f) => (
          <Box key={f.titulo} style={{ padding: '12px 16px', borderRadius: 8, background: tinte(f.color, 9), border: `1px solid ${tinte(f.color, 30)}` }}>
            <Text size="sm" fw={600} style={{ color: f.color }}>
              {f.titulo}
            </Text>
            <Text fz={20} fw={700} lh={1.4}>
              {f.cifra}
            </Text>
            {monto ? <Text size="sm">{f.monto}</Text> : null}
            <Text size="sm" c="dimmed">
              {f.detalle}
            </Text>
          </Box>
        ))}
      </SimpleGrid>
      <Text size="xs" c="dimmed">
        Con este reparto, del {m.desde} al {m.hasta}. Un mes son 21 días de bolsa seguidos, empezando cualquier día. Es lo que habría pasado, no una predicción: puede venir un mes peor.
      </Text>
    </Stack>
  );
}
