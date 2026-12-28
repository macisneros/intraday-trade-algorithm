import { useEffect, useState } from 'react';
import { Button, Group, Stack, Text, Tooltip } from '@mantine/core';
import type { BarridoResponse } from '../api/tipos';
import { useMarcoGlobal } from '../marco/useMarcoGlobal';
import { estiloPorProbabilidad, estiloVeredicto } from '../radar/formato';
import { pedirBarridoAlCambiar, posicionEnFranja } from './marcosBarrido';
import { pctProb } from './formato';

const ALTO = 56;
const puntaje = (n: number | null) => (n === null ? '—' : n.toFixed(1));

export interface EstadoFranja {
  estado: 'cola' | 'calculando' | 'listo' | 'error';
  res?: BarridoResponse & { hora: string; ajustes: number };
  error?: string;
}

interface Props {
  ticker: string;
  /** Justo antes de cambiar de marco con «↗ Ir a…». */
  antesDeIr?: () => void;
  /** Los otros marcos marcados, en el orden en que se enseñan (del más pequeño al más grande). */
  marcos: string[];
  franjas: Record<string, EstadoFranja>;
  /** Precio bajo el cursor en cualquier franja: se marca en todas las que lo incluyen. */
  cursor: number | null;
  onCursor: (precio: number | null) => void;
  usd: (n: number) => string;
  ajustes: number;
  /** Qué pasa con una franja vieja: «se actualiza solo» o «vuelve a barrer». */
  seArregla: string;
}

/** 👁️ Barrido de los otros marcos marcados: solo para mirar, cada uno con el rango automático de su marco. Para cambiar
 * algo de uno hay que pasar a ese marco («↗ Ir a…»). */
export function FranjasMarcos({ ticker, antesDeIr, marcos, franjas, cursor, onCursor, usd, ajustes, seArregla }: Props) {
  const { cambiar, guardando } = useMarcoGlobal();
  // Reloj para saber si la vela de cada franja ya cerró (cada 5 s basta: las de 5m duran 300).
  const [ahora, setAhora] = useState(() => Date.now() / 1000);
  useEffect(() => {
    const t = window.setInterval(() => setAhora(Date.now() / 1000), 5000);
    return () => window.clearInterval(t);
  }, []);
  if (!marcos.length) return null;
  return (
    <Stack gap={8} aria-label="Barrido de otros marcos (solo vista)">
      {marcos.map((m) => {
        const f = franjas[m] ?? { estado: 'cola' };
        const res = f.res?.disponible ? f.res : null;
        const puntos = res?.puntos ?? [];
        const otrosAjustes = Boolean(res && res.ajustes !== ajustes);
        const cerrada = Boolean(res && typeof res.cierra_en === 'number' && ahora >= res.cierra_en);
        const vieja = otrosAjustes || cerrada;
        const marcaCursor = posicionEnFranja(puntos, cursor);
        const marcaAhora = posicionEnFranja(puntos, res?.precio_actual ?? null);
        return (
          <Stack key={m} gap={4} style={{ opacity: 0.85 }}>
            <Group gap="xs" justify="space-between" wrap="nowrap">
              <Group gap={6} wrap="wrap">
                <Tooltip
                  label={`Solo vista: el barrido de ${m} con su propio rango automático. Para cambiar su rango o mover su vela, pasa a ${m}.`}
                  multiline
                  w={260}
                  withArrow
                  openDelay={250}
                >
                  <Text size="xs" fw={600} tabIndex={0} style={{ cursor: 'help' }}>
                    👁️ {m} · solo vista{res?.horario ? ` · ${res.horario}` : ''}
                  </Text>
                </Tooltip>
                {f.estado === 'cola' ? (
                  <Text size="xs" c="dimmed">⏳ en cola</Text>
                ) : f.estado === 'calculando' && !res ? (
                  <Text size="xs" c="dimmed">⏳ calculando…</Text>
                ) : null}
                {res
                  ? res.tramos.map((t) => (
                      <span key={t.desde} style={{ ...estiloPorProbabilidad(t.veredicto, t.prob), padding: '1px 6px', borderRadius: 4, fontSize: 11, opacity: vieja ? 0.5 : 1 }}>
                        {t.prob === null ? '' : `🎲 ${pctProb(t.prob)} · `}
                        {t.veredicto} · {t.desde === t.hasta ? usd(t.desde) : `${usd(t.desde)} a ${usd(t.hasta)}`}
                      </span>
                    ))
                  : null}
              </Group>
              <Tooltip label={`Cambia el Marco Temporal Global a ${m} para poder editar su barrido`} withArrow openDelay={250}>
                <Button size="compact-xs" variant="subtle" color="violet" disabled={guardando} onClick={() => {
                    antesDeIr?.();
                    pedirBarridoAlCambiar(ticker);
                    cambiar(m);
                  }}>
                  ↗ Ir a {m}
                </Button>
              </Tooltip>
            </Group>
            {f.estado === 'error' ? (
              <Text size="xs" c="red">{f.error}</Text>
            ) : f.res && !f.res.disponible ? (
              <Text size="xs" c="dimmed">{f.res.motivo}</Text>
            ) : null}
            {puntos.length ? (
              <>
                <div
                  style={{ position: 'relative', display: 'flex', gap: puntos.length > 80 ? 0 : 1, height: ALTO, opacity: vieja || f.estado === 'calculando' ? 0.45 : 1 }}
                  onMouseLeave={() => onCursor(null)}
                >
                  <div style={{ position: 'absolute', left: 0, right: 0, top: '50%', borderTop: '1px solid rgba(148,163,184,0.5)' }} />
                  {puntos.map((p, i) => {
                    const c = Math.max(-10, Math.min(10, p.confluencia ?? 0));
                    return (
                      <Tooltip
                        key={i}
                        withArrow
                        label={`${m} · ${usd(p.precio)} · ${p.veredicto} · confluencia ${puntaje(p.confluencia)}${p.falta_confirmar ? ' · pide confirmarse con otra vela' : ''}`}
                      >
                        <div
                          onMouseEnter={() => onCursor(p.precio)}
                          style={{ position: 'relative', flex: 1, minWidth: 0, height: '100%', background: 'rgba(255,255,255,0.03)', cursor: 'default' }}
                        >
                          <span
                            style={{
                              position: 'absolute',
                              left: 0,
                              right: 0,
                              height: `${Math.max(1.5, Math.abs(c) * 5)}%`,
                              [c >= 0 ? 'bottom' : 'top']: '50%',
                              background: p.veredicto.startsWith('ESPERAR') ? '#64748b' : estiloVeredicto(p.veredicto).backgroundColor,
                            }}
                          />
                        </div>
                      </Tooltip>
                    );
                  })}
                  {marcaAhora !== null ? (
                    <div
                      title={`Precio de ahora: ${usd(res!.precio_actual!)}`}
                      style={{ position: 'absolute', left: `${marcaAhora * 100}%`, bottom: 0, height: 8, borderLeft: '2px solid #e2e8f0', pointerEvents: 'none' }}
                    />
                  ) : null}
                  {marcaCursor !== null ? (
                    <div style={{ position: 'absolute', left: `${marcaCursor * 100}%`, top: 0, bottom: 0, borderLeft: '1px dashed #a78bfa', pointerEvents: 'none' }} />
                  ) : null}
                </div>
                <Group justify="space-between" gap="xs">
                  <Text size="xs" c="dimmed">{usd(puntos[0].precio)}</Text>
                  <Text size="xs" c={vieja ? 'orange' : 'dimmed'}>
                    {cerrada
                      ? `Es de la vela ${res!.horario}, que ya cerró: se barre sola la nueva con el precio en vivo.`
                      : otrosAjustes
                        ? `Cambiaron los ajustes o los datos: ${seArregla}.`
                        : `calculado a las ${f.res!.hora}`}
                  </Text>
                  <Text size="xs" c="dimmed">{usd(puntos[puntos.length - 1].precio)}</Text>
                </Group>
              </>
            ) : null}
          </Stack>
        );
      })}
    </Stack>
  );
}
