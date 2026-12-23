import { useEffect, useRef, useState } from 'react';
import { Button, Group, NumberInput, Stack, Text, Tooltip, UnstyledButton } from '@mantine/core';
import { obtenerBarrido } from '../api/cliente';
import type { BarridoResponse, RangoBarrido } from '../api/tipos';
import { estiloPorProbabilidad, estiloVeredicto } from '../radar/formato';
import { pctProb } from './formato';

const MAX_PASOS = 300;
const SEG_POR_PRECIO = 0.07;
const ALTO = 96;
const usd = (n: number) => `$${n.toFixed(2)}`;
const puntaje = (n: number | null) => (n === null ? '—' : n.toFixed(1));

interface Props {
  ticker: string;
  marco: string;
  /** Lo que se ve en los campos hasta que llega el rango automático. */
  sugerido: RangoBarrido;
  /** Rango automático con el precio de ahora: los campos lo siguen (sin barrer) mientras no los toques. */
  automatico: RangoBarrido | null;
  /** Vela en curso ahora: un barrido de otra vela ya no vale. */
  vela: number | null;
  /** Precio que tiene puesto la vela fantasma. */
  precio: number;
  onElegir: (precio: number) => void;
  /** Rango escrito (el último válido), para que el slider tenga los mismos límites; null al cerrar. */
  onRango: (rango: { desde: number; hasta: number } | null) => void;
}

/** 📏 Prueba de una vez todos los cierres de un rango y enseña dónde cambian el veredicto y la confluencia.
 * Barre al abrirse, con el mismo rango automático que las tablas del Radar (centrado en el precio actual y casi sin
 * dejar nada fuera), y lo sigue usando en cada «Barrer» hasta que escribas tú algún número; «↻ Automático» vuelve a él. Mientras tanto los campos se ponen al día solos con el
 * precio, pero solo se barre al pulsar. */
export function BarridoFantasma({ ticker, marco, sugerido, automatico, vela, precio, onElegir, onRango }: Props) {
  const [desde, setDesde] = useState<number | string>(sugerido.desde);
  const [hasta, setHasta] = useState<number | string>(sugerido.hasta);
  const [paso, setPaso] = useState<number | string>(sugerido.paso);
  const [aMano, setAMano] = useState(false);
  const aManoRef = useRef(false);
  const marcarAMano = (si: boolean) => {
    aManoRef.current = si;
    setAMano(si);
  };
  // Con el cursor en un campo no se cambia: estás a punto de escribir.
  const [enCampo, setEnCampo] = useState(false);
  const [res, setRes] = useState<(BarridoResponse & { hora: string }) | null>(null);
  const [cargando, setCargando] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const ctrlRef = useRef<AbortController | null>(null);
  useEffect(() => () => ctrlRef.current?.abort(), []);

  const numeros = typeof desde === 'number' && typeof hasta === 'number' && typeof paso === 'number' ? { desde, hasta, paso } : null;
  const pasos = numeros && numeros.paso > 0 ? Math.floor((numeros.hasta - numeros.desde) / numeros.paso + 1e-6) : 0;
  // «Hasta» siempre se prueba, aunque el paso no caiga justo en él.
  const cuantos = numeros ? pasos + 1 + (numeros.hasta - (numeros.desde + pasos * numeros.paso) >= 0.005 ? 1 : 0) : 0;
  const problema = !numeros
    ? 'Escribe los tres números.'
    : numeros.desde <= 0 || numeros.hasta <= numeros.desde
      ? '«Hasta» debe ser mayor que «Desde».'
      : numeros.paso < 0.01
        ? 'El paso mínimo es $0.01.'
        : pasos > MAX_PASOS
          ? `Son ${cuantos} precios y el máximo es ${MAX_PASOS}: sube el paso o acorta el rango.`
          : null;

  const valido = problema === null;
  useEffect(() => {
    if (valido && typeof desde === 'number' && typeof hasta === 'number') onRango({ desde, hasta });
  }, [valido, desde, hasta, onRango]);
  useEffect(() => () => onRango(null), [onRango]);

  const barrer = async (auto = !aMano) => {
    if (!auto && (!numeros || problema)) return;
    if (auto) marcarAMano(false);
    ctrlRef.current?.abort();
    const ctrl = new AbortController();
    ctrlRef.current = ctrl;
    setCargando(true);
    setError(null);
    try {
      const r = await obtenerBarrido(ticker, marco, auto ? null : numeros, ctrl.signal);
      // Si escribiste algo mientras barría, se respeta.
      if (auto && !aManoRef.current && r.puntos.length) {
        setDesde(r.puntos[0].precio);
        setHasta(r.puntos[r.puntos.length - 1].precio);
        if (r.paso !== null) setPaso(r.paso);
      }
      setRes({ ...r, hora: new Date().toLocaleTimeString('es', { hour: '2-digit', minute: '2-digit', second: '2-digit', hour12: false }) });
    } catch (e) {
      if ((e as Error).name !== 'AbortError') setError(e instanceof Error ? e.message : 'No se pudo calcular el barrido.');
    } finally {
      if (ctrlRef.current === ctrl) setCargando(false);
    }
  };

  useEffect(() => {
    void barrer();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => {
    if (!automatico || aMano || enCampo || cargando) return;
    setDesde(automatico.desde);
    setHasta(automatico.hasta);
    setPaso(automatico.paso);
    // Al cambiar el rango o al soltar el campo; al terminar de barrer se queda el recién barrido.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [automatico?.desde, automatico?.hasta, automatico?.paso, aMano, enCampo]);

  const puntos = res?.disponible ? res.puntos : [];
  const vieja = puntos.length > 0 && res!.time !== vela;
  const cercano = puntos.reduce((m, p, i) => (Math.abs(p.precio - precio) < Math.abs(puntos[m].precio - precio) ? i : m), 0);
  const dentro = puntos.length > 0 && precio >= puntos[0].precio - 0.005 && precio <= puntos[puntos.length - 1].precio + 0.005;
  const campo = (etiqueta: string, valor: number | string, poner: (v: number | string) => void, minimo = 0.01) => (
    <NumberInput
      size="xs"
      w={96}
      hideControls
      decimalScale={2}
      min={minimo}
      prefix="$"
      label={etiqueta}
      aria-label={`${etiqueta} (barrido)`}
      value={valor}
      onChange={(v) => {
        if (v === valor) return;
        marcarAMano(true);
        poner(v);
      }}
      onFocus={() => setEnCampo(true)}
      onBlur={() => setEnCampo(false)}
      onKeyDown={(e) => {
        if (e.key === 'Enter') void barrer();
      }}
    />
  );

  return (
    <Stack gap={6} aria-label="Barrido de precios" role="group">
      <Group gap="xs" align="flex-end" wrap="wrap">
        {campo('Desde', desde, setDesde)}
        {campo('Hasta', hasta, setHasta)}
        {campo('Paso', paso, setPaso)}
        <Button size="xs" color="violet" loading={cargando} disabled={aMano && Boolean(problema)} onClick={() => void barrer()}>
          Barrer
        </Button>
        {aMano ? (
          <Tooltip label="Pone el rango según el precio de ahora y barre" withArrow>
            <Button size="xs" variant="light" color="violet" disabled={cargando} onClick={() => void barrer(true)}>
              ↻ Automático
            </Button>
          </Tooltip>
        ) : null}
        <Text size="xs" c={problema ? 'orange' : 'dimmed'} pb={7}>
          {problema ?? `${cuantos} precios · unos ${Math.max(1, Math.round(cuantos * SEG_POR_PRECIO))} s`}
        </Text>
      </Group>
      {error ? (
        <Text size="xs" c="red">{error}</Text>
      ) : res && !res.disponible ? (
        <Text size="xs" c="dimmed">{res.motivo}</Text>
      ) : null}
      {puntos.length ? (
        <>
          <Group gap={6} wrap="wrap" aria-label="Tramos del barrido" style={{ opacity: vieja ? 0.45 : 1 }}>
            {res!.tramos.map((t) => (
              <span key={t.desde} style={{ ...estiloPorProbabilidad(t.veredicto, t.prob), padding: '2px 8px', borderRadius: 4, fontSize: 12 }}>
                {t.prob === null ? '' : `🎲 ${pctProb(t.prob)} · `}
                {t.veredicto} · {t.desde === t.hasta ? usd(t.desde) : `${usd(t.desde)} a ${usd(t.hasta)}`} · conf.{' '}
                {t.conf_min === t.conf_max ? puntaje(t.conf_min) : `${puntaje(t.conf_min)} a ${puntaje(t.conf_max)}`}
              </span>
            ))}
            {typeof res!.prob_fuera === 'number' && res!.prob_fuera >= 0.005 ? (
              <Text size="xs" c="dimmed">🎲 {pctProb(res!.prob_fuera)} · fuera del rango</Text>
            ) : null}
          </Group>
          {!vieja && typeof res!.prob_fuera === 'number' && typeof res!.precio_actual === 'number' ? (
            <Text size="xs" c="dimmed">
              🎲 Probabilidad de que la vela cierre ahí desde {usd(res!.precio_actual)}, según lo que se suelen mover tus activos en el tiempo que le queda. No
              adivina la dirección ni si la operación ganará.
            </Text>
          ) : null}
          <div style={{ position: 'relative', display: 'flex', gap: puntos.length > 80 ? 0 : 1, height: ALTO, opacity: vieja ? 0.45 : 1 }}>
            <div style={{ position: 'absolute', left: 0, right: 0, top: '50%', borderTop: '1px solid rgba(148,163,184,0.5)' }} />
            {puntos.map((p, i) => {
              const c = Math.max(-10, Math.min(10, p.confluencia ?? 0));
              const alto = Math.max(1.5, Math.abs(c) * 5);
              const aqui = dentro && i === cercano;
              return (
                <Tooltip
                  key={p.precio}
                  withArrow
                  label={`${usd(p.precio)} · ${p.veredicto} · confluencia ${puntaje(p.confluencia)}${p.falta_confirmar ? ' · pide confirmarse con otra vela' : ''}`}
                >
                  <UnstyledButton
                    aria-label={`Poner la vela fantasma en ${usd(p.precio)}`}
                    onClick={() => onElegir(p.precio)}
                    style={{
                      position: 'relative',
                      flex: 1,
                      minWidth: 0,
                      height: '100%',
                      background: aqui ? 'rgba(167,139,250,0.25)' : 'rgba(255,255,255,0.03)',
                    }}
                  >
                    <span
                      style={{
                        position: 'absolute',
                        left: 0,
                        right: 0,
                        height: `${alto}%`,
                        [c >= 0 ? 'bottom' : 'top']: '50%',
                        background: p.veredicto.startsWith('ESPERAR') ? '#64748b' : estiloVeredicto(p.veredicto).backgroundColor,
                      }}
                    />
                  </UnstyledButton>
                </Tooltip>
              );
            })}
          </div>
          <Group justify="space-between" gap="xs">
            <Text size="xs" c="dimmed">{usd(puntos[0].precio)}</Text>
            <Text size="xs" c={vieja ? 'orange' : 'dimmed'}>
              {vieja
                ? `Es de la vela ${res!.horario}, que ya cerró: vuelve a barrer.`
                : `Altura = confluencia (−10 a +10) · calculado a las ${res!.hora}; cambia mientras avanza la vela.`}
            </Text>
            <Text size="xs" c="dimmed">{usd(puntos[puntos.length - 1].precio)}</Text>
          </Group>
        </>
      ) : null}
    </Stack>
  );
}
