import { useMemo, useState, type CSSProperties } from 'react';
import { Box, Group, SegmentedControl, Stack, Text, Tooltip } from '@mantine/core';
import { useElementSize } from '@mantine/hooks';
import type { FilaRadar, MesesReparto } from '../api/tipos';
import { usePersistente } from '../util/usePersistente';
import { CampanaMeses } from './CampanaMeses';
import { fmtDinero } from './formato';
import { ANCHO_SIN_MEDIR, tinte } from './mapa';
import { mosaico, partesDe, trozosDe, type Parte, type Trozo } from './reparto';

type Tipo = 'dona' | 'barras' | 'mosaico' | 'campana';
const TIPOS: { value: Tipo; label: string }[] = [
  { value: 'dona', label: '🍩 Dona' },
  { value: 'barras', label: '📊 Barras' },
  { value: 'mosaico', label: '🧱 Mosaico' },
  { value: 'campana', label: '🔔 Campana' },
];
type Por = 'activo' | 'sector';
const esTipo = (v: unknown): v is Tipo => TIPOS.some((t) => t.value === v);
const esPor = (v: unknown): v is Por => v === 'activo' || v === 'sector';

const pct = (v: number) => `${v.toFixed(1)} %`;
const detalle = (p: Parte) =>
  [`${p.nombre}: ${pct(p.peso)}`, p.monto !== null ? fmtDinero(p.monto) : ''].filter(Boolean).join(' · ');
const Monto = ({ p }: { p: Parte }) =>
  p.monto !== null ? (
    <Text span size="xs" c="dimmed" style={{ whiteSpace: 'nowrap' }}>
      {fmtDinero(p.monto)}
    </Text>
  ) : null;

const LADO = 440;
const GROSOR = 56;
const RADIO = (LADO - GROSOR) / 2;
const VUELTA = 2 * Math.PI * RADIO;
const HUECO_FICHAS = 12;
const ANCHO_FICHA = 324;
// Las que quepan, con un máximo de tres por fila.
const COLUMNAS = `repeat(auto-fit, minmax(max(190px, calc((100% - ${2 * HUECO_FICHAS}px) / 3)), 1fr))`;

const LETRA = 14;

/** El anillo, con un trozo por activo, y, llenando el resto del ancho, una ficha por activo o por sector. Al pasar por uno se
 * atenúan los demás. */
function Dona({ fichas, trozos, titulo }: { fichas: Parte[]; trozos: Trozo[]; titulo: string }) {
  const [sobre, setSobre] = useState<{ ficha: string; activo?: string } | null>(null);
  // Con muchas fichas, más bajas para que no pasen del alto de la dona.
  const bajas = fichas.length > 9;
  const minimas = fichas.length > 15;
  const inicios = trozos.map((_, i) => trozos.slice(0, i).reduce((s, p) => s + p.peso, 0));
  const ficha = fichas.find((p) => p.nombre === sobre?.ficha);
  const activo = sobre?.activo ? trozos.find((p) => p.nombre === sobre.activo) : undefined;
  const elegido = ficha && (activo ?? ficha);
  const estilo = (encendido: boolean): CSSProperties => ({ opacity: elegido && !encendido ? 0.35 : 1, transition: 'opacity 120ms' });
  return (
    <Group gap={48} align="center" justify="center" wrap="wrap">
      <svg viewBox={`0 0 ${LADO} ${LADO}`} style={{ width: LADO, maxWidth: '100%' }} role="img" aria-label={`Reparto en dona: ${fichas.map(detalle).join('; ')}`}>
        {trozos.map((p, i) => {
          const largo = (p.peso / 100) * VUELTA;
          // Entre activos del mismo sector, una raya más fina que entre sectores.
          const hueco = trozos.length < 2 ? 0 : trozos[(i + 1) % trozos.length].grupo === p.grupo ? 1.5 : 4;
          const angulo = ((inicios[i] + p.peso / 2) / 100) * 2 * Math.PI;
          return (
            <g key={p.nombre} onPointerEnter={() => setSobre({ ficha: p.grupo, activo: p.nombre })} onPointerLeave={() => setSobre(null)} style={estilo(activo ? activo.nombre === p.nombre : ficha?.nombre === p.grupo)}>
              <circle
                cx={LADO / 2}
                cy={LADO / 2}
                r={RADIO}
                fill="none"
                stroke={p.color}
                strokeWidth={GROSOR}
                strokeDasharray={`${Math.max(largo - hueco, 0.5)} ${VUELTA}`}
                strokeDashoffset={-(inicios[i] / 100) * VUELTA}
                transform={`rotate(-90 ${LADO / 2} ${LADO / 2})`}
                pointerEvents="stroke"
              />
              {/* Si no cabe, el nombre sale al pasar por encima. */}
              {largo * 0.9 > p.nombre.length * LETRA * 0.68 ? (
                <text x={LADO / 2 + RADIO * Math.sin(angulo)} y={LADO / 2 - RADIO * Math.cos(angulo)} textAnchor="middle" dominantBaseline="central" fontSize={LETRA} fontWeight={700} fill="#141414" pointerEvents="none">
                  {p.nombre}
                </text>
              ) : null}
            </g>
          );
        })}
        <text x={LADO / 2} y={LADO / 2 - (elegido ? 24 : 0)} textAnchor="middle" dominantBaseline="central" fontSize={elegido ? 20 : 24} fill="var(--mantine-color-dimmed)" pointerEvents="none">
          {elegido ? elegido.nombre : titulo}
        </text>
        {elegido ? (
          <text x={LADO / 2} y={LADO / 2 + 18} textAnchor="middle" dominantBaseline="central" fontSize={44} fontWeight={700} fill="var(--mantine-color-text)" pointerEvents="none">
            {pct(elegido.peso)}
          </text>
        ) : null}
        {ficha && activo && activo.grupo !== activo.nombre ? (
          <text x={LADO / 2} y={LADO / 2 + 56} textAnchor="middle" dominantBaseline="central" fontSize={16} fill="var(--mantine-color-dimmed)" pointerEvents="none">
            {ficha.nombre}
          </text>
        ) : null}
      </svg>
      <Box style={{ flex: '1 1 260px', maxWidth: Math.min(fichas.length, 3) * (ANCHO_FICHA + HUECO_FICHAS) - HUECO_FICHAS, display: 'grid', gap: HUECO_FICHAS, gridTemplateColumns: COLUMNAS }}>
        {fichas.map((p) => (
          <Box
            key={p.nombre}
            onPointerEnter={() => setSobre({ ficha: p.nombre })}
            onPointerLeave={() => setSobre(null)}
            style={{ ...estilo(ficha === p), padding: bajas ? '7px 16px' : '14px 18px', borderRadius: 8, background: tinte(p.color, 9), border: `1px solid ${tinte(p.color, 30)}` }}
          >
            {minimas ? (
              <Group justify="space-between" align="baseline" wrap="nowrap" gap="xs">
                <Text fw={600} size="sm" truncate title={p.nombre}>
                  {p.nombre}
                </Text>
                <Group align="baseline" wrap="nowrap" gap="xs">
                  <Monto p={p} />
                  <Text fz={18} fw={700} lh={1.3} style={{ whiteSpace: 'nowrap' }}>
                    {pct(p.peso)}
                  </Text>
                </Group>
              </Group>
            ) : (
              <>
                <Text fw={600} size={bajas ? 'sm' : undefined} truncate title={p.nombre}>
                  {p.nombre}
                </Text>
                <Group justify="space-between" align="baseline" wrap="nowrap" gap="xs">
                  <Text fz={bajas ? 22 : 28} fw={700} lh={1.3} style={{ whiteSpace: 'nowrap' }}>
                    {pct(p.peso)}
                  </Text>
                  <Monto p={p} />
                </Group>
              </>
            )}
            <Box mt={bajas ? 4 : 8} style={{ height: 5, borderRadius: 3, background: tinte(p.color, 20) }}>
              <Box style={{ height: '100%', width: `${p.peso}%`, borderRadius: 3, background: p.color }} />
            </Box>
          </Box>
        ))}
      </Box>
    </Group>
  );
}

function Barras({ partes }: { partes: Parte[] }) {
  const visibles = partes.filter((p) => p.peso > 0);
  const maximo = Math.max(...visibles.map((p) => p.peso), 1);
  // Las mayúsculas en negrita ocupan más que un `ch`.
  const letras = Math.min(24, Math.max(...visibles.map((p) => p.nombre.length), 4) * 1.35) + 1;
  // Sitio para la cifra, que va pegada al final de su barra.
  const cifra = visibles.some((p) => p.monto !== null) ? 180 : 80;
  // Con muchos activos, algo más finas para que quepan en pantalla.
  const grosor = visibles.length > 10 ? 26 : 38;
  return (
    <Stack gap={10} role="img" aria-label={`Reparto en barras: ${visibles.map(detalle).join('; ')}`}>
      {visibles.map((p) => (
        <Tooltip.Floating key={p.nombre} label={detalle(p)}>
          <Group gap="sm" wrap="nowrap">
            <Text fw={600} w={`${letras}ch`} truncate style={{ flexShrink: 0 }}>
              {p.nombre}
            </Text>
            <Group gap={10} wrap="nowrap" align="center" style={{ flex: 1, minWidth: 0 }}>
              <Box
                style={{
                  width: `calc((100% - ${cifra}px) * ${p.peso / maximo})`,
                  minWidth: 3,
                  height: grosor,
                  flexShrink: 0,
                  borderRadius: '2px 6px 6px 2px',
                  background: `linear-gradient(90deg, ${tinte(p.color, 45)}, ${p.color})`,
                }}
              />
              <Text fw={700} style={{ whiteSpace: 'nowrap' }}>
                {pct(p.peso)}
              </Text>
              <Monto p={p} />
            </Group>
          </Group>
        </Tooltip.Floating>
      ))}
    </Stack>
  );
}

const ALTO_M = 240;

function Mosaico({ partes }: { partes: Parte[] }) {
  const { ref, width } = useElementSize();
  const ancho = width || ANCHO_SIN_MEDIR;
  const visibles = partes.filter((p) => p.peso > 0);
  const cajas = mosaico(visibles.map((p) => p.peso), ancho, ALTO_M);
  return (
    <Box ref={ref} role="img" aria-label={`Reparto en mosaico: ${visibles.map(detalle).join('; ')}`} style={{ position: 'relative', height: ALTO_M, overflow: 'hidden' }}>
      {visibles.map((p, i) => {
        const c = cajas[i];
        const cabe = c.w > 56 && c.h > 44;
        const grande = c.w > 150 && c.h > 90;
        return (
          <Tooltip.Floating key={p.nombre} label={detalle(p)}>
            <Box
              style={{
                position: 'absolute',
                left: c.x + 2,
                top: c.y + 2,
                width: Math.max(c.w - 4, 1),
                height: Math.max(c.h - 4, 1),
                background: `linear-gradient(160deg, ${tinte(p.color, 38)}, ${tinte(p.color, 16)})`,
                border: `1px solid ${tinte(p.color, 60)}`,
                borderRadius: 8,
                overflow: 'hidden',
                padding: cabe ? (grande ? '12px 16px' : '4px 8px') : 0,
              }}
            >
              {cabe ? (
                <>
                  <Text size={grande ? 'md' : 'xs'} fw={600} truncate>
                    {p.nombre}
                  </Text>
                  <Text fz={grande ? 26 : 13} fw={700} lh={1.2} truncate>
                    {pct(p.peso)}
                  </Text>
                  {grande ? <Monto p={p} /> : null}
                </>
              ) : null}
            </Box>
          </Tooltip.Floating>
        );
      })}
    </Box>
  );
}

/** Clave de un portafolio guardado, o la de construir. La primera vez que se ve uno guardado se queda con lo que había puesto al
 * construir, y desde entonces va por su cuenta. */
function claveDe(clave: string, inicial: string, id: string | undefined): string {
  if (!id) return clave;
  const suya = `${clave}.${id}`;
  try {
    if (window.localStorage.getItem(suya) === null) window.localStorage.setItem(suya, window.localStorage.getItem(clave) ?? JSON.stringify(inicial));
  } catch {
    // Sin almacenamiento: solo se recuerda mientras la página siga abierta.
  }
  return suya;
}

/** Cómo queda repartido el dinero, en el gráfico que elijas: cada portafolio guardado (`id`) recuerda el suyo en el navegador. Sin `meses` (un guardado sin datos de ahora) no hay campana. */
export function GraficoReparto({ filas, meses, id }: { filas: FilaRadar[]; meses?: MesesReparto | null; id?: string }) {
  const [claves] = useState(() => [claveDe('warren.reparto.grafico', 'dona', id), claveDe('warren.reparto.por', 'activo', id)]);
  const [elegido, setTipo] = usePersistente<Tipo>(claves[0], 'dona', esTipo);
  const [por, setPor] = usePersistente<Por>(claves[1], 'activo', esPor);
  const tipo = elegido === 'campana' && meses === undefined ? 'dona' : elegido;
  const partes = useMemo(() => partesDe(filas, por), [filas, por]);
  const dentro = partes.filter((p) => p.peso > 0).length;
  const fuera = partes.filter((p) => p.peso <= 0).map((p) => p.nombre);
  const nombres = por === 'activo' ? ['activo', 'activos'] : ['sector', 'sectores'];
  return (
    <Stack gap="sm">
      <Group gap="sm" wrap="wrap">
        <SegmentedControl size="xs" data={TIPOS.filter((t) => t.value !== 'campana' || meses !== undefined)} value={tipo} onChange={(v) => setTipo(v as Tipo)} aria-label="Tipo de gráfico" />
        {/* La campana es de la cartera entera. */}
        {tipo === 'campana' ? null : (
          <SegmentedControl
            size="xs"
            data={[
              { value: 'activo', label: 'Por activo' },
              { value: 'sector', label: 'Por sector' },
            ]}
            value={por}
            onChange={(v) => setPor(v as Por)}
            aria-label="Agrupar el gráfico"
          />
        )}
      </Group>
      {tipo === 'dona' ? <Dona fichas={partes.filter((p) => p.peso > 0)} trozos={trozosDe(filas, por)} titulo={`${dentro} ${dentro === 1 ? nombres[0] : nombres[1]}`} /> : null}
      {tipo === 'barras' ? <Barras partes={partes} /> : null}
      {tipo === 'mosaico' ? <Mosaico partes={partes} /> : null}
      {tipo === 'campana' && meses ? <CampanaMeses m={meses} monto={partes.reduce((s, p) => s + (p.monto ?? 0), 0) || null} /> : null}
      {tipo === 'campana' && !meses ? (
        <Text size="sm" c="dimmed">
          Falta medio año de cierres en común de todos estos activos: hace falta para ver cómo le fue a la cartera cada mes.
        </Text>
      ) : null}
      {fuera.length && tipo !== 'campana' ? (
        <Text size="xs" c="dimmed">
          Fuera del reparto (0 %): {fuera.join(', ')}.
        </Text>
      ) : null}
    </Stack>
  );
}
