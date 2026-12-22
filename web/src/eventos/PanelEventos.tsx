import { useCallback, useEffect, useRef, useState } from 'react';
import { ActionIcon, Badge, Button, Checkbox, Group, Loader, Menu, Paper, Select, Stack, Text, TextInput, Tooltip } from '@mantine/core';
import { ErrorApi, guardarAjustes, obtenerMacro, recuperarEventoMacro } from '../api/cliente';
import type { EventoMacro, MacroResponse } from '../api/tipos';

const FILA_NUEVA: EventoMacro = { activo: false, hora_ny: '08:30', evento: 'Dato Macro', impacto: 'ALTO', activos: 'TODOS', todo_el_dia: false, fecha: '' };
// Por encima del panel lateral (styles/notificaciones.css).
const Z = 440;

const iguales = (a: EventoMacro[], b: EventoMacro[]) => JSON.stringify(a) === JSON.stringify(b);
const filasDe = (m: MacroResponse) => (m.valores.eventos_macro as EventoMacro[] | undefined) ?? [];

/** Hoy (naranja) o en los próximos 2 días (amarillo). Sin color si no está activo o si su hora ya pasó. */
function cercania(e: EventoMacro, ahoraNy: string): { texto: string; color: string } | null {
  if (!e.activo || !e.fecha) return null;
  const hoy = ahoraNy.slice(0, 10);
  const dias = Math.round((Date.parse(e.fecha) - Date.parse(hoy)) / 86_400_000);
  if (dias === 0) {
    const paso = !e.todo_el_dia && e.hora_ny.padStart(5, '0') < ahoraNy.slice(11, 16);
    return paso ? { texto: 'Hoy, ya pasó', color: 'gray' } : { texto: 'Hoy', color: 'orange' };
  }
  if (dias === 1) return { texto: 'Mañana', color: 'yellow' };
  return dias === 2 ? { texto: 'En 2 días', color: 'yellow' } : null;
}

/** Tabla de eventos programados. Se guarda sola: las casillas al momento y los textos al salir del campo. */
export function PanelEventos({ onGuardado }: { onGuardado?: () => void }) {
  const [meta, setMeta] = useState<MacroResponse | null>(null);
  const [eventos, setEventos] = useState<EventoMacro[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [guardando, setGuardando] = useState(false);
  const borradorRef = useRef<EventoMacro[]>([]);
  const baseRef = useRef<EventoMacro[]>([]);
  const guardandoRef = useRef(false);
  const avisoPropioRef = useRef(false);

  const editar = useCallback((lista: EventoMacro[]) => {
    borradorRef.current = lista;
    setEventos(lista);
  }, []);

  /** Tabla recién leída. Con algo sin guardar se conserva, sumando los eventos que la app agregó entretanto. */
  const recibir = useCallback(
    (m: MacroResponse) => {
      const nuevas = filasDe(m);
      const conocidos = new Set(baseRef.current.map((e) => e.auto_id).filter(Boolean));
      const enBorrador = new Set(borradorRef.current.map((e) => e.auto_id).filter(Boolean));
      const editado = !iguales(borradorRef.current, baseRef.current);
      const agregados = nuevas.filter((e) => e.auto_id && !conocidos.has(e.auto_id) && !enBorrador.has(e.auto_id));
      baseRef.current = nuevas;
      setMeta(m);
      editar(editado ? [...agregados, ...borradorRef.current] : nuevas);
    },
    [editar],
  );

  const cargar = useCallback(async () => {
    // Durante un guardado no: la lectura podría ser anterior a él. Al terminar ya se relee.
    if (guardandoRef.current) return;
    try {
      const m = await obtenerMacro();
      if (!guardandoRef.current) recibir(m);
    } catch (e) {
      setError(e instanceof Error ? e.message : 'No se pudieron leer los eventos.');
    }
  }, [recibir]);

  useEffect(() => {
    void cargar();
    const onCfg = () => {
      if (!avisoPropioRef.current) void cargar();
    };
    window.addEventListener('warren:config-actualizada', onCfg);
    return () => window.removeEventListener('warren:config-actualizada', onCfg);
  }, [cargar]);

  // Primera descarga del día: releer cada 5 s hasta que lleguen las fechas.
  useEffect(() => {
    if (!meta?.calendario_cargando) return;
    const t = window.setTimeout(() => void cargar(), 5000);
    return () => window.clearTimeout(t);
  }, [meta, cargar]);

  const avisar = () => {
    avisoPropioRef.current = true;
    try {
      window.dispatchEvent(new CustomEvent('warren:config-actualizada'));
    } finally {
      avisoPropioRef.current = false;
    }
    onGuardado?.();
  };

  const guardar = async () => {
    if (guardandoRef.current || iguales(borradorRef.current, baseRef.current)) return;
    guardandoRef.current = true;
    setGuardando(true);
    setError(null);
    let cambio = false;
    try {
      // Lo que se edite mientras se guarda sale en la vuelta siguiente.
      while (!iguales(borradorRef.current, baseRef.current)) {
        // Releer antes de enviar: un evento que la app acabe de agregar no debe contar como quitado.
        recibir(await obtenerMacro());
        const enviada = borradorRef.current;
        await guardarAjustes({ compartidos: { eventos_macro: enviada } });
        cambio = true;
        baseRef.current = enviada;
        recibir(await obtenerMacro());
      }
    } catch (e) {
      const campo = e instanceof ErrorApi ? e.errores.eventos_macro : undefined;
      setError(campo ?? (e instanceof Error ? e.message : 'No se pudo guardar.'));
    } finally {
      guardandoRef.current = false;
      setGuardando(false);
    }
    if (cambio) avisar();
  };

  const recuperar = async (ev: EventoMacro) => {
    setError(null);
    try {
      await recuperarEventoMacro(ev.auto_id ?? '');
    } catch (e) {
      setError(e instanceof Error ? e.message : 'No se pudo recuperar el evento.');
      return;
    }
    await cargar();
    avisar();
  };

  if (!meta) return error ? <Text size="xs" c="red">{error}</Text> : <Loader size="sm" />;

  const deshab = !meta.valores.contexto_macro_activo;
  const quitados = meta.eventos_quitados ?? [];
  const activas = eventos.filter((e) => e.activo).length;
  const setEvento = (i: number, parcial: Partial<EventoMacro>) =>
    editar(borradorRef.current.map((e, j) => (j === i ? { ...e, ...parcial } : e)));
  const cambiarYa = (lista: EventoMacro[]) => {
    editar(lista);
    void guardar();
  };
  const setYa = (i: number, parcial: Partial<EventoMacro>) => {
    setEvento(i, parcial);
    void guardar();
  };
  const alSalir = () => void guardar();

  return (
    <Stack gap="xs">
      <Text fw={700} size="sm">
        📅 Eventos programados
      </Text>
      <Text size="xs" c="dimmed">
        {meta.calendario_cargando
          ? '⏳ Buscando las próximas fechas importantes…'
          : 'La app agrega sola las fechas de los próximos 45 días. Puedes editarlas o quitarlas.'}
      </Text>
      <Text size="xs" c="dimmed">
        Hora de referencia (NY): {meta.hora_ny}
      </Text>
      {deshab ? (
        <Text size="xs" c="yellow">
          ⏸️ El contexto macro está apagado: estos eventos no cuentan. Actívalo en ⚙️ Ajustes → 🌐 Contexto Macro.
        </Text>
      ) : null}
      <Group justify="space-between">
        <Button size="compact-xs" variant="light" disabled={deshab} onClick={() => cambiarYa([{ ...FILA_NUEVA }, ...borradorRef.current])}>
          ➕ Agregar evento
        </Button>
        {quitados.length ? (
          <Menu withinPortal position="bottom-end" zIndex={Z}>
            <Menu.Target>
              <Button size="compact-xs" variant="subtle" disabled={deshab || guardando}>
                ↩️ Recuperar quitados ({quitados.length})
              </Button>
            </Menu.Target>
            <Menu.Dropdown>
              {quitados.map((e) => (
                <Menu.Item key={e.auto_id} onClick={() => void recuperar(e)}>
                  {e.evento} · {(e.fecha ?? '').split('-').reverse().slice(0, 2).join('/')}
                  {e.todo_el_dia ? '' : ` ${e.hora_ny}`}
                </Menu.Item>
              ))}
            </Menu.Dropdown>
          </Menu>
        ) : null}
      </Group>
      {error ? (
        <Text size="xs" c="red" role="alert">
          {error}
        </Text>
      ) : null}
      <Text size="xs" c="dimmed">
        Activos: {activas} · {guardando ? 'Guardando…' : 'Se guarda solo'}
      </Text>
      <Stack gap={6} aria-label="Eventos programados" role="list">
        {eventos.map((e, i) => {
          const cerca = cercania(e, meta.hora_ny);
          const resaltado = cerca && cerca.color !== 'gray';
          return (
          <Paper
            key={i}
            withBorder
            p={6}
            radius="sm"
            role="listitem"
            style={
              resaltado
                ? {
                    borderColor: `var(--mantine-color-${cerca.color}-6)`,
                    backgroundColor: `var(--mantine-color-${cerca.color}-light)`,
                  }
                : undefined
            }
          >
            <Group gap={6} wrap="nowrap" align="center">
              <Tooltip label="Solo las filas activas cuentan." withArrow openDelay={400} zIndex={Z}>
                <Checkbox size="xs" aria-label={`Activa fila ${i + 1}`} checked={e.activo} disabled={deshab} onChange={(x) => setYa(i, { activo: x.currentTarget.checked })} />
              </Tooltip>
              <TextInput size="xs" style={{ flex: 1 }} placeholder="Evento" aria-label={`Evento fila ${i + 1}`} value={e.evento} disabled={deshab} onChange={(x) => setEvento(i, { evento: x.currentTarget.value })} onBlur={alSalir} />
              {e.auto_id ? (
                <Tooltip label="La agregó la app. Si la editas, se queda como la dejes; si la quitas, puedes recuperarla arriba." multiline w={240} withArrow zIndex={Z}>
                  <Badge size="xs" variant="light" color="blue" tt="none" style={{ flexShrink: 0 }}>
                    🤖 App
                  </Badge>
                </Tooltip>
              ) : null}
              <ActionIcon variant="subtle" color="red" size="sm" aria-label={`Quitar fila ${i + 1}`} disabled={deshab} onClick={() => cambiarYa(borradorRef.current.filter((_, j) => j !== i))}>
                ✕
              </ActionIcon>
            </Group>
            <Group gap={6} wrap="nowrap" mt={4} align="center">
              <Tooltip label="Día del evento (hora de Nueva York). Vacía: cuenta todos los días." multiline w={240} withArrow openDelay={400} zIndex={Z}>
                <TextInput size="xs" w={128} type="date" aria-label={`Fecha fila ${i + 1}`} value={e.fecha ?? ''} disabled={deshab} onChange={(x) => setEvento(i, { fecha: x.currentTarget.value })} onBlur={alSalir} />
              </Tooltip>
              <Tooltip label="Hora de Nueva York (HH:MM)." withArrow openDelay={400} zIndex={Z}>
                <TextInput size="xs" w={62} placeholder="Hora NY" aria-label={`Hora NY fila ${i + 1}`} value={e.hora_ny} disabled={deshab || e.todo_el_dia} onChange={(x) => setEvento(i, { hora_ny: x.currentTarget.value })} onBlur={alSalir} />
              </Tooltip>
              <Checkbox size="xs" label="Todo el día" aria-label={`Todo el día fila ${i + 1}`} checked={e.todo_el_dia} disabled={deshab} onChange={(x) => setYa(i, { todo_el_dia: x.currentTarget.checked })} />
              {cerca ? (
                <Text size="xs" fw={700} c={resaltado ? `${cerca.color}.5` : 'dimmed'} ml="auto" ta="right" lh={1.1}>
                  {cerca.texto}
                </Text>
              ) : null}
            </Group>
            <Group gap={6} wrap="nowrap" mt={4} align="center">
              <Tooltip label="ALTO y MEDIO: ese día se sugiere entrar por partes y no se compra otra parte alrededor de la hora. BAJO: solo avisa." multiline w={260} withArrow openDelay={400} zIndex={Z}>
                <Select size="xs" w={84} aria-label={`Impacto fila ${i + 1}`} data={['ALTO', 'MEDIO', 'BAJO']} value={e.impacto} allowDeselect={false} disabled={deshab} comboboxProps={{ zIndex: Z }} onChange={(x) => x && setYa(i, { impacto: x })} />
              </Tooltip>
              <Tooltip
                label={
                  (e.auto_id && e.activos === 'TODOS' && meta.eventos_sensibles?.[e.auto_id]
                    ? `Afecta a todo el mercado. De tu Radar suelen moverse más: ${meta.eventos_sensibles[e.auto_id]}. `
                    : '') + 'Usa TODOS o tickers separados por coma (ej: SPY, QQQ, AAPL).'
                }
                multiline
                w={280}
                withArrow
                zIndex={Z}
              >
                <TextInput size="xs" style={{ flex: 1 }} placeholder="Activos" aria-label={`Activos fila ${i + 1}`} value={e.activos} disabled={deshab} onChange={(x) => setEvento(i, { activos: x.currentTarget.value.toUpperCase() })} onBlur={alSalir} />
              </Tooltip>
            </Group>
          </Paper>
          );
        })}
      </Stack>
    </Stack>
  );
}
