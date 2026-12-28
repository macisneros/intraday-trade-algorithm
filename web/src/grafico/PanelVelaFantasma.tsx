import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { ActionIcon, Badge, Button, Group, Loader, NumberInput, Paper, Slider, Stack, Text, Tooltip } from '@mantine/core';
import { obtenerVelaFantasma } from '../api/cliente';
import type { VelaFantasmaResponse } from '../api/tipos';
import { BarridoFantasma, type SeguirVivo } from './BarridoFantasma';
import { hayBarridoPedido, olvidarBarridoPedido } from './marcosBarrido';
import { esMarcoDias, type VelaSupuesta } from './formato';
import { clasePar, decimalesPrecio, pasoPrecio, redondearPrecio, textoPrecio } from '../util/pares';

const SEGUIR_MS = 10_000;

/** Lo que la vela fantasma aporta a la tabla resumen. */
export interface ResultadoFantasma {
  res: VelaFantasmaResponse;
  precio: number;
  /** El resultado ya es el de ese precio. */
  alDia: boolean;
}

interface Props {
  ticker: string;
  marco: string;
  /** Cambia con cada publicación de velas o cambio de ajustes. */
  version: string;
  enReplay: boolean;
  onVela: (vela: VelaSupuesta | null) => void;
  /** Para su fila en la tabla resumen de arriba. */
  onResultado: (r: ResultadoFantasma | null) => void;
  /** La primera fila de la tabla va en vivo: aquí se recuerda el veredicto de la última vela cerrada. */
  verOficial: boolean;
  onCerrar: () => void;
  /** Se entró desde el barrido del Radar: el 📏 Barrido sigue puesto en todos los activos (cambia con cada entrada); 0 = no. */
  barridoAuto?: number;
  onQuitarBarridoAuto?: () => void;
  /** 📏 El barrido se repite solo con el «Precio en vivo». */
  seguir?: SeguirVivo | null;
  /** Cambia con cada cambio de ajustes. */
  ajustes?: number;
}

const conf = (n: number | null) => (n === null ? '' : ` (${n.toFixed(1)})`);

/** 👻 Tú pones el cierre; el resto de la vela en curso lo trae Yahoo. Muestra el veredicto que daría. No guarda nada. */
export function PanelVelaFantasma({ ticker, marco, version, enReplay, onVela, onResultado, verOficial, onCerrar, barridoAuto = 0, onQuitarBarridoAuto, seguir = null, ajustes = 0 }: Props) {
  const esPar = clasePar(ticker) !== '';
  const redondo = (n: number) => (esPar ? redondearPrecio(n, ticker) : Math.round(n * 100) / 100);
  const enTexto = (n: number) => (esPar ? textoPrecio(n, ticker) : `$${n.toFixed(2)}`);
  // Lo último que contestó la API: la vela en curso y el veredicto.
  const [res, setRes] = useState<VelaFantasmaResponse | null>(null);
  // Precio que pusiste tú; null = sigue el de Yahoo.
  const [cierre, setCierre] = useState<number | null>(null);
  const [cargando, setCargando] = useState(false);
  const [error, setError] = useState<string | null>(null);
  // Abierto solo si se llegó a este marco con «↗ Ir a…» desde el barrido de otro.
  const [barridoAMano, setBarridoAMano] = useState(() => hayBarridoPedido(ticker));
  useEffect(() => olvidarBarridoPedido(), []);
  // En ⏪ Replay no: la vela ya no se mueve.
  const barrido = !enReplay && (barridoAMano || barridoAuto > 0);
  const barridoRef = useRef(barrido);
  barridoRef.current = barrido;
  // Con el barrido abierto, el slider tiene sus mismos límites (o llega hasta tu precio, si el rango se movió y lo dejó fuera).
  const [rango, setRango] = useState<{ desde: number; hasta: number } | null>(null);
  const caja = useRef<HTMLDivElement | null>(null);
  const ctrlRef = useRef<AbortController | null>(null);
  const cierreRef = useRef<number | null>(null);
  const velaRef = useRef<number | null>(null);

  const fijarCierre = (c: number | null) => {
    cierreRef.current = c;
    setCierre(c);
  };

  /** Trae la vela en curso y su veredicto. Si sigue siendo la misma vela, tu precio se conserva. */
  const calcular = useCallback(
    async (callado = false) => {
      ctrlRef.current?.abort();
      const ctrl = new AbortController();
      ctrlRef.current = ctrl;
      setCargando(!callado);
      try {
        let r = await obtenerVelaFantasma(ticker, marco, cierreRef.current, ctrl.signal, barridoRef.current);
        if (r.disponible && velaRef.current !== null && r.time !== velaRef.current && cierreRef.current !== null) {
          fijarCierre(null); // la vela real ya cerró: tu precio era para esa, empieza la siguiente
          r = await obtenerVelaFantasma(ticker, marco, null, ctrl.signal, barridoRef.current);
        }
        velaRef.current = r.disponible ? r.time : null;
        setRes(r);
        setError(null);
      } catch (e) {
        if ((e as Error).name !== 'AbortError') setError(e instanceof Error ? e.message : 'No se pudo calcular.');
      } finally {
        if (ctrlRef.current === ctrl) setCargando(false);
      }
    },
    [ticker, marco],
  );

  // Al abrir y cada vez que la gráfica se actualiza (velas nuevas o ajustes).
  useEffect(() => {
    void calcular();
  }, [version, calcular]);
  useEffect(() => () => ctrlRef.current?.abort(), []);

  // La vela se pone al día sola, también con tu precio puesto (solo con la pestaña a la vista).
  const espera = useRef<number | undefined>(undefined);
  useEffect(() => {
    if (enReplay) return;
    const id = window.setInterval(() => {
      if (!document.hidden && caja.current?.offsetParent && espera.current === undefined) void calcular(true);
    }, SEGUIR_MS);
    return () => window.clearInterval(id);
  }, [enReplay, calcular]);

  // Tu precio: se calcula al parar de moverlo.
  useEffect(() => () => window.clearTimeout(espera.current), []);
  const mover = (c: number) => {
    if (!Number.isFinite(c) || c <= 0) return;
    fijarCierre(redondo(c));
    window.clearTimeout(espera.current);
    espera.current = window.setTimeout(() => {
      espera.current = undefined;
      void calcular();
    }, 300);
  };

  const real = useMemo<VelaSupuesta | null>(
    () =>
      res?.disponible && res.time !== null && res.open !== null && res.high !== null && res.low !== null && res.close !== null
        ? { time: res.time, open: res.open, high: res.high, low: res.low, close: res.close, abajo: res.abajo }
        : null,
    [res],
  );
  const precio = cierre ?? real?.close ?? null;
  // La vela se dibuja al instante; el veredicto llega después.
  useEffect(() => {
    if (!real || precio === null) onVela(null);
    else onVela({ time: real.time, open: real.open, high: Math.max(real.high, precio), low: Math.min(real.low, precio), close: precio, abajo: real.abajo });
  }, [real, precio, onVela]);
  useEffect(() => () => onVela(null), [onVela]);

  const disponible = Boolean(res?.disponible && real && precio !== null);
  const margen = Math.max((res?.atr ?? 0) * 2, (real?.close ?? 0) * 0.002, esPar ? 0 : 0.05);
  const centro = res?.ultimo_cierre ?? real?.close ?? 0;
  /** Lo mínimo que se mueve su precio: un centavo en la bolsa. */
  const minimo = pasoPrecio(centro, ticker);
  // Un paso, con los decimales del precio y no con los suyos.
  const pasoDe = (n: number) => Math.max(minimo, Number(n.toFixed(decimalesPrecio(centro, ticker))));
  const paso = pasoDe(margen / 40);
  const alDia = typeof res?.cierre === 'number' && precio !== null && Math.abs(res.cierre - precio) < minimo / 2;

  const listo = alDia && !cargando;
  useEffect(() => {
    onResultado(disponible && res && precio !== null ? { res, precio, alDia: listo } : null);
  }, [disponible, res, precio, listo, onResultado]);
  useEffect(() => () => onResultado(null), [onResultado]);

  return (
    <Paper ref={caja} withBorder px="xs" py={6} radius="md" aria-label="Vela fantasma" style={{ borderColor: 'var(--mantine-color-violet-7)' }}>
      <Stack gap={4}>
        <Group gap="md" wrap="wrap" align="center">
          <Text size="sm" fw={600}>
            👻 {ticker}{res?.horario ? ` · ${res.horario}` : ''}
          </Text>
          {disponible ? (
            <>
              <Group gap={4} wrap="nowrap">
                <ActionIcon variant="default" size="md" aria-label="Bajar el cierre" onClick={() => mover(precio! - paso)}>
                  −
                </ActionIcon>
                <NumberInput
                  size="xs"
                  w={96}
                  hideControls
                  decimalScale={decimalesPrecio(centro, ticker)}
                  min={minimo}
                  prefix={enTexto(1).startsWith('$') ? '$' : undefined}
                  aria-label="Cierre de la vela fantasma"
                  value={precio!}
                  onChange={(x) => {
                    // A medio teclear («3», «34»…) el número aún no es un precio de este activo: se ignora.
                    if (typeof x === 'number' && Math.abs(x - precio!) >= minimo / 2 && Math.abs(x / centro - 1) <= 0.2) mover(x);
                  }}
                />
                <ActionIcon variant="default" size="md" aria-label="Subir el cierre" onClick={() => mover(precio! + paso)}>
                  +
                </ActionIcon>
              </Group>
              <Slider
                style={{ flex: 1, minWidth: 180 }}
                color="violet"
                size="sm"
                min={redondo(Math.min(rango?.desde ?? centro - margen, precio!))}
                max={redondo(Math.max(rango?.hasta ?? centro + margen, precio!))}
                step={minimo}
                value={precio!}
                onChange={mover}
                label={enTexto}
                thumbLabel="Mover el cierre"
              />
              {cierre !== null ? (
                <Button
                  size="compact-xs"
                  variant="subtle"
                  color="violet"
                  onClick={() => {
                    fijarCierre(null);
                    window.clearTimeout(espera.current);
                    espera.current = undefined;
                    void calcular();
                  }}
                >
                  ↺ Precio actual
                </Button>
              ) : (
                <Tooltip
                  label="Pon el precio al que crees que cerrará. La apertura, el máximo, el mínimo y el volumen los trae Yahoo y se ponen al día solos."
                  multiline
                  w={260}
                  withArrow
                  openDelay={300}
                >
                  <Badge size="sm" variant="light" color={res!.en_vivo ? 'teal' : 'gray'} tt="none">
                    {res!.en_vivo ? 'Sigue el precio' : 'Desde el último cierre'}
                  </Badge>
                </Tooltip>
              )}
              <Tooltip
                label={
                  enReplay
                    ? 'No disponible en ⏪ Replay: el barrido necesita una vela que aún se mueva.'
                    : 'Prueba de una vez todos los cierres de un rango: enseña en qué precio cambia el veredicto y cuánto cambia la confluencia.'
                }
                multiline
                w={260}
                withArrow
                openDelay={300}
              >
                <span>
                  <Button size="compact-xs" variant={barrido ? 'filled' : 'light'} color="violet" aria-expanded={barrido} disabled={enReplay} onClick={() => {
                      setBarridoAMano(!barrido);
                      onQuitarBarridoAuto?.();
                    }}>
                    📏 Barrido
                  </Button>
                </span>
              </Tooltip>
            </>
          ) : null}
          {cargando && !disponible ? <Loader size="xs" color="violet" /> : null}
          <ActionIcon variant="subtle" color="gray" size="sm" ml="auto" aria-label="Cerrar vela fantasma" onClick={onCerrar}>
            ✕
          </ActionIcon>
        </Group>
        {error ? (
          <Text size="xs" c="red">{error}</Text>
        ) : res && !res.disponible ? (
          <Text size="xs" c="dimmed">{res.motivo}</Text>
        ) : null}
        {disponible && ((res!.sl !== null && res!.tp !== null) || (verOficial && res!.veredicto_actual)) ? (
          <Text size="xs" c="dimmed" style={{ opacity: listo ? 1 : 0.45 }}>
            {[
              res!.sl !== null && res!.tp !== null ? `Si cierra ahí: Stop ${enTexto(res!.sl)} · Objetivo ${enTexto(res!.tp)}` : '',
              verOficial && res!.veredicto_actual ? `${esMarcoDias(marco) ? 'En el Radar ahora' : 'Con la última vela cerrada'}: ${res!.veredicto_actual}${conf(res!.confluencia_actual)}` : '',
            ]
              .filter(Boolean)
              .join('  ·  ')}
          </Text>
        ) : null}
        {disponible && alDia && res!.falta_confirmar ? (
          <Text size="xs" c="yellow">
            El puntaje llega al umbral, pero la señal pide confirmarse con otra vela.
          </Text>
        ) : null}
        {disponible && barrido ? (
          <BarridoFantasma
            key={barridoAuto}
            ticker={ticker}
            marco={marco}
            sugerido={{ desde: redondo(precio! - margen), hasta: redondo(precio! + margen), paso: pasoDe(margen / 10) }}
            automatico={res!.rango_barrido ?? null}
            vela={res!.time}
            precio={precio!}
            onElegir={mover}
            onRango={setRango}
            seguir={seguir}
            ajustes={ajustes}
          />
        ) : null}
      </Stack>
    </Paper>
  );
}
