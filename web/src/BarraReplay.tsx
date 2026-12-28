import { useCallback, useEffect, useRef, useState } from 'react';
import { Badge, Button, Checkbox, Group, Paper, Select, Stack, Text, Tooltip, Transition } from '@mantine/core';
import { actualizarEstadoReplay, obtenerEstadoReplay } from './api/cliente';
import type { EstadoReplayResponse } from './api/tipos';
import { useEventosWs } from './api/useEventosWs';
import { useMarcoGlobal } from './marco/useMarcoGlobal';
import { cancelarPasoReplay, iniciarPasoReplay, pasoReplayAplicado, useCargaReplay } from './replay/cargaReplay';
import { isoDe } from './replay/instantes';
import { SelectorInstante } from './replay/SelectorInstante';

interface Props {
  versionAjustes: number;
  posRealesAbiertasN?: number;
  posRealesAbiertasTickers?: string[];
  posFicticiasAbiertasN?: number;
  onCambiado: () => void;
}

/**
 * Barra superior interactiva visible mientras ⏪ Modo Replay está activo.
 * Permite mover la fecha/hora NY, avanzar/retroceder vela a vela o saltar bloque, y salir a vivo.
 */
const CONTROLES_CON_FLECHAS =
  '[role="slider"],[role="radio"],[role="radiogroup"],[role="listbox"],[role="option"],[role="menu"],[role="menuitem"],[role="combobox"],[role="spinbutton"]';

export function BarraReplay({
  versionAjustes,
  posRealesAbiertasN = 0,
  posRealesAbiertasTickers = [],
  posFicticiasAbiertasN = 0,
  onCambiado,
}: Props) {
  const { marco } = useMarcoGlobal();
  const [datos, setDatos] = useState<EstadoReplayResponse | null>(null);
  const [guardando, setOcupado] = useState(false);
  // Error del último paso (mover vela, cambiar fecha/hora o salir a vivo): se muestra en la barra.
  const [errorPaso, setErrorPaso] = useState<string | null>(null);
  // Mientras se carga la vela nueva tampoco se puede dar otro paso (botones y teclado).
  const cargandoVela = useCargaReplay();
  const ocupado = guardando || cargandoVela;
  // Cuando la barra queda fuera de la vista (al bajar por la página) aparece una versión compacta flotante.
  const barraRef = useRef<HTMLDivElement | null>(null);
  const [fueraDeVista, setFueraDeVista] = useState(false);

  const cargar = useCallback(async (m: string, signal?: AbortSignal) => {
    try {
      const r = await obtenerEstadoReplay(m, signal);
      if (!signal?.aborted) setDatos(r);
    } catch {
      // No bloquea si falla temporalmente.
    }
  }, []);

  useEffect(() => {
    const ctrl = new AbortController();
    void cargar(marco, ctrl.signal);
    return () => ctrl.abort();
  }, [cargar, marco, versionAjustes]);

  useEventosWs({
    onCuadroActualizado: () => {
      void cargar(marco);
    },
  });

  const aplicar = async (parcial: Parameters<typeof actualizarEstadoReplay>[0]) => {
    setOcupado(true);
    setErrorPaso(null);
    // Bloquea las pestañas con un indicador de carga hasta que muestren la nueva vela.
    iniciarPasoReplay();
    try {
      const r = await actualizarEstadoReplay({ ...parcial, marco });
      setDatos(r);
      window.dispatchEvent(new CustomEvent('warren:replay-cambiado', { detail: { origen: 'barra' } }));
      onCambiado();
      pasoReplayAplicado();
    } catch (e) {
      cancelarPasoReplay();
      const detalle = e instanceof Error ? e.message : 'error desconocido';
      setErrorPaso(
        parcial.modo_replay === false
          ? `No se pudo salir a vivo: ${detalle}.`
          : `No se pudo mover el Replay: ${detalle}. Sigues en la vela anterior.`,
      );
    } finally {
      setOcupado(false);
    }
  };

  /** Lo que se elige sin moverse de vela: operaciones ficticias y grabar al avanzar. */
  const guardarOpcion = async (parcial: Parameters<typeof actualizarEstadoReplay>[0]) => {
    setOcupado(true);
    setErrorPaso(null);
    try {
      setDatos(await actualizarEstadoReplay({ ...parcial, marco }));
      window.dispatchEvent(new CustomEvent('warren:replay-cambiado', { detail: { origen: 'barra' } }));
      onCambiado();
    } catch (e) {
      setErrorPaso(e instanceof Error ? e.message : 'No se pudo guardar.');
    } finally {
      setOcupado(false);
    }
  };

  useEffect(() => {
    const el = barraRef.current;
    if (!el || typeof IntersectionObserver === 'undefined') return;
    const obs = new IntersectionObserver(([e]) => setFueraDeVista(!e.isIntersecting), { threshold: 0 });
    obs.observe(el);
    return () => obs.disconnect();
  }, [datos !== null]); // eslint-disable-line react-hooks/exhaustive-deps

  // Atajos de teclado: ← retrocede 1 vela, → avanza 1 vela, Mayús+→ avanza el salto (p. ej. +1h).
  const moverRef = useRef<(delta: number) => void>(() => {});
  useEffect(() => {
    const onKey = (ev: KeyboardEvent) => {
      if (ev.key !== 'ArrowLeft' && ev.key !== 'ArrowRight') return;
      if (ev.altKey || ev.ctrlKey || ev.metaKey) return;
      if (ev.defaultPrevented) return;
      const t = ev.target as HTMLElement | null;
      if (t && (t.isContentEditable || ['INPUT', 'TEXTAREA', 'SELECT'].includes(t.tagName))) return;
      // Controles que ya usan las flechas (deslizadores, listas, radios, menús): ahí la flecha es suya.
      if (t?.closest?.(CONTROLES_CON_FLECHAS)) return;
      ev.preventDefault();
      // En las pestañas (foco tras hacer clic en una) la flecha mueve el Replay y NO cambia de pestaña:
      // se escucha en captura y se detiene antes de que llegue a las pestañas de Mantine.
      if (t?.closest?.('[role="tab"],[role="tablist"]')) ev.stopPropagation();
      moverRef.current(ev.key === 'ArrowLeft' ? -1 : ev.shiftKey ? 0 : 1);
    };
    window.addEventListener('keydown', onKey, true);
    return () => window.removeEventListener('keydown', onKey, true);
  }, []);

  if (!datos) return null;

  const idx = datos.indice_actual;
  const total = datos.total_instantes;
  const instantes = datos.instantes_iso;
  const horasDelDia = datos.es_intradia ? (datos.horas_por_fecha[datos.fecha_actual] ?? []) : [];

  const cambiarFecha = (fSel: string | null) => {
    if (!fSel) return;
    const candidatos = instantes.filter((iso) => iso.startsWith(fSel));
    if (!candidatos.length) return;
    const mismaHora = datos.hora_actual ? candidatos.find((iso) => iso.slice(11, 16) === datos.hora_actual) : undefined;
    void aplicar({ replay_ts_iso: mismaHora ?? candidatos[candidatos.length - 1] });
  };

  const cambiarHora = (hSel: string | null) => {
    if (!hSel || !datos.fecha_actual) return;
    const elegido = instantes.find((iso) => iso.startsWith(datos.fecha_actual) && iso.slice(11, 16) === hSel);
    if (elegido) void aplicar({ replay_ts_iso: elegido });
  };

  const moverA = (nuevoIdx: number) => {
    if (!instantes.length) return;
    const clamped = Math.max(0, Math.min(instantes.length - 1, nuevoIdx));
    void aplicar({ replay_ts_iso: instantes[clamped] });
  };

  // delta 0 = salto largo (Mayús+→).
  moverRef.current = (delta: number) => {
    if (ocupado) return;
    const paso = delta === 0 ? datos.salto_velas : delta;
    if ((paso < 0 && idx <= 0) || (paso > 0 && idx >= total - 1)) return;
    moverA(idx + paso);
  };

  const grabando = Boolean(datos.grabar_retro_activo);
  const fin = datos.retro_fin_ts_iso ?? '';
  const etiquetaTs = datos.es_intradia ? `${datos.fecha_actual} ${datos.hora_actual} NY` : datos.fecha_actual || '—';

  return (
    <>
      <Transition mounted={fueraDeVista} transition="slide-down" duration={150}>
        {(estilos) => (
          <Paper
            withBorder
            shadow="md"
            p={6}
            radius="md"
            role="toolbar"
            aria-label="Replay compacto"
            style={{
              ...estilos,
              position: 'fixed',
              top: 8,
              left: '50%',
              transform: `${estilos.transform ?? ''} translateX(-50%)`,
              zIndex: 300,
              borderColor: 'rgba(132, 94, 247, 0.7)',
              backgroundColor: 'var(--mantine-color-body)',
              backgroundImage: 'linear-gradient(rgba(132, 94, 247, 0.14), rgba(132, 94, 247, 0.14))',
            }}
          >
            <Group gap="xs" wrap="nowrap" align="center">
              <Badge color="violet" variant="filled" size="sm">
                ⏪ REPLAY
              </Badge>
              {errorPaso && (
                <Text size="xs" c="red" title={errorPaso} style={{ whiteSpace: 'nowrap' }}>
                  ⚠️ Error
                </Text>
              )}
              <Text size="xs" style={{ whiteSpace: 'nowrap' }}>
                <b>{etiquetaTs}</b> · {total > 0 ? `${idx + 1}/${total}` : '0/0'}
              </Text>
              <Button.Group>
                <Button
                  size="xs"
                  variant="default"
                  disabled={ocupado || idx <= 0}
                  onClick={() => moverA(idx - 1)}
                  title="Retroceder 1 vela (←)"
                >
                  ⏮️
                </Button>
                <Button
                  size="xs"
                  variant="default"
                  disabled={ocupado || idx >= total - 1}
                  onClick={() => moverA(idx + 1)}
                  title="Avanzar 1 vela (→)"
                >
                  ⏭️
                </Button>
                <Button
                  size="xs"
                  variant="default"
                  disabled={ocupado || idx >= total - 1}
                  onClick={() => moverA(idx + datos.salto_velas)}
                  title={`Avanzar ${datos.salto_velas} velas (Mayús + →)`}
                >
                  {datos.etiqueta_salto}
                </Button>
              </Button.Group>
              <Button
                size="xs"
                color="red"
                variant="light"
                disabled={ocupado}
                onClick={() => void aplicar({ modo_replay: false })}
                title="Salir de Modo Replay y volver a vivo"
              >
                ⏹️ Salir a vivo
              </Button>
              {ocupado ? (
                <Text size="xs" c="dimmed">
                  ⏳
                </Text>
              ) : null}
            </Group>
          </Paper>
        )}
      </Transition>
      <Paper
        ref={barraRef}
        withBorder
        p="xs"
        radius="md"
        style={{ borderColor: 'rgba(132, 94, 247, 0.55)', backgroundColor: 'rgba(132, 94, 247, 0.08)' }}
      >
        <Stack gap={6}>
          <Group justify="space-between" align="center" wrap="wrap" gap="xs">
            <Group gap="xs" wrap="wrap" align="center">
              <Badge color="violet" variant="filled" size="sm">
                ⏪ MODO REPLAY
              </Badge>
              {datos.replay_operaciones_ficticias && (
                <Badge color="cyan" variant="light" size="sm">
                  🧪 Backtesting activo
                </Badge>
              )}
              <Text size="xs">
                📍 Vela <b>{total > 0 ? `${idx + 1}/${total}` : '0/0'}</b> · <b>{etiquetaTs}</b>
              </Text>
            </Group>

            <Group gap="xs" wrap="wrap" align="center">
              {datos.fechas_disponibles.length > 0 && (
                <Select
                  size="xs"
                  w={125}
                  data={datos.fechas_disponibles}
                  value={datos.fecha_actual || null}
                  onChange={cambiarFecha}
                  disabled={ocupado}
                  allowDeselect={false}
                  aria-label="Fecha Replay"
                />
              )}
              {datos.es_intradia && horasDelDia.length > 0 && (
                <Select
                  size="xs"
                  w={92}
                  data={horasDelDia}
                  value={datos.hora_actual || null}
                  onChange={cambiarHora}
                  disabled={ocupado}
                  allowDeselect={false}
                  aria-label="Hora NY Replay"
                />
              )}
              <Button.Group>
                <Button
                  size="xs"
                  variant="default"
                  disabled={ocupado || idx <= 0}
                  onClick={() => moverA(idx - 1)}
                  title="Retroceder 1 vela (←)"
                >
                  ⏮️
                </Button>
                <Button
                  size="xs"
                  variant="default"
                  disabled={ocupado || idx >= total - 1}
                  onClick={() => moverA(idx + 1)}
                  title="Avanzar 1 vela (→)"
                >
                  ⏭️
                </Button>
                <Button
                  size="xs"
                  variant="default"
                  disabled={ocupado || idx >= total - 1}
                  onClick={() => moverA(idx + datos.salto_velas)}
                  title={`Avanzar ${datos.salto_velas} velas (Mayús + →)`}
                >
                  {datos.etiqueta_salto}
                </Button>
              </Button.Group>
              <Button size="xs" color="red" variant="light" loading={ocupado} onClick={() => void aplicar({ modo_replay: false })}>
                ⏹️ Salir a vivo
              </Button>
            </Group>
          </Group>

          <Group gap="md" align="center">
            <Checkbox
              size="xs"
              label="🧪 Operaciones ficticias"
              checked={Boolean(datos.replay_operaciones_ficticias)}
              disabled={ocupado}
              onChange={(e) => void guardarOpcion({ replay_operaciones_ficticias: e.currentTarget.checked })}
            />
            <Tooltip
              label="Guarda las señales de cada vela por la que pasas, con los activos y la dirección de «📼 Del pasado» en ⚙️ Ajustes → 📹 Grabar señales. Al salir a vivo se graban también las velas que falten hasta la fecha que pongas o hasta el presente."
              multiline
              w={320}
              withArrow
              openDelay={400}
            >
              <div>
                <Checkbox
                  size="xs"
                  label="📼 Grabar señales al avanzar"
                  checked={grabando}
                  disabled={ocupado}
                  onChange={(e) => void guardarOpcion({ grabar_retro_activo: e.currentTarget.checked })}
                />
              </div>
            </Tooltip>
            {grabando && (
              <>
                {datos.retro_max_ts_iso && (
                  <Text size="xs" c="teal">
                    Grabado hasta {datos.retro_max_ts_iso.replace('T', ' ').slice(0, 16)} NY
                  </Text>
                )}
                <Checkbox
                  size="xs"
                  label="🔴 Al salir, grabar en vivo"
                  checked={Boolean(datos.retro_volver_vivo)}
                  disabled={ocupado}
                  onChange={(e) => void guardarOpcion({ retro_volver_vivo: e.currentTarget.checked })}
                />
              </>
            )}
          </Group>
          {grabando && (
            <Group>
              <SelectorInstante
                etiqueta="Grabar hasta"
                datos={datos}
                valor={{ fecha: fin.slice(0, 10), hora: fin.slice(11, 16) }}
                onCambio={(v) => void guardarOpcion({ retro_fin_ts_iso: isoDe(datos, v, 'ultima') ?? '' })}
                sinFecha="El presente"
              />
            </Group>
          )}

          {errorPaso && (
            <Text size="xs" c="red" role="alert">
              ⚠️ {errorPaso}
            </Text>
          )}
          {posRealesAbiertasN > 0 && (
            <Text size="xs" c="orange">
              ⚠️ Tienes <b>{posRealesAbiertasN}</b> posición(es) abierta(s) reales (<b>{posRealesAbiertasTickers.join(', ')}</b>): su
              monitoreo en vivo de SL/TP está pausado durante Replay; al volver a <b>⏹️ Salir a vivo</b> se barrerán todas las velas
              posteriores a la entrada.
            </Text>
          )}
          {datos.replay_operaciones_ficticias && posFicticiasAbiertasN > 0 && (
            <Text size="xs" c="cyan">
              🧪 {posFicticiasAbiertasN} posición(es) ficticia(s) abierta(s) en evaluación paso a paso.
            </Text>
          )}
          {datos.replay_operaciones_ficticias && total > 0 && idx >= total - 1 && (
            <Text size="xs" c="yellow">
              ⚠️ Estás en la última vela disponible del Replay: retrocede en Fecha/Hora NY (o pulsa ⏮️) antes de abrir una operación
              ficticia para poder avanzar velas y ver su PnL.
            </Text>
          )}
          <Text size="xs" c="dimmed">
            ⌨️ Atajos: ← / → una vela · Mayús + → {datos.etiqueta_salto}. Al bajar por la página, la barra sigue arriba en versión compacta.
          </Text>
        </Stack>
      </Paper>
    </>
  );
}
