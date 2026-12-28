import { useCallback, useEffect, useRef, useState, type ChangeEvent, type FocusEvent } from 'react';
import { ActionIcon, Badge, Button, Checkbox, Group, Loader, Menu, Paper, Select, Stack, Text, TextInput, Tooltip } from '@mantine/core';
import { ErrorApi, guardarAjustes, obtenerMacro, recuperarEventoMacro } from '../api/cliente';
import type { EventoMacro, MacroResponse } from '../api/tipos';
import { simboloYahoo } from '../util/pares';

const FILA_NUEVA: EventoMacro = { activo: false, hora_ny: '08:30', evento: 'Dato Macro', impacto: 'ALTO', activos: 'TODOS', todo_el_dia: false, fecha: '' };
// Por encima del panel lateral (styles/notificaciones.css).
const Z = 440;

const MAX_EVENTOS = 50;

/** Una fila con su número propio (`k`), para seguirla aunque la tabla se reordene. No se guarda. */
type Fila = EventoMacro & { k: number };
type CampoTexto = 'evento' | 'fecha' | 'hora_ny' | 'activos';
/** Campo en el que se está escribiendo: hasta salir de él vale lo de `antes`. */
type Foco = { k: number; campo: CampoTexto; antes: string; el: HTMLInputElement };
const CAMPOS = ['activo', 'hora_ny', 'evento', 'impacto', 'activos', 'todo_el_dia', 'fecha'] as const;

let ultimaK = 0;
const huella = (e: EventoMacro) => JSON.stringify([...CAMPOS.map((c) => e[c] ?? ''), e.auto_id ?? '']);
const iguales = (a: EventoMacro[], b: EventoMacro[]) => a.length === b.length && a.every((e, i) => huella(e) === huella(b[i]));
const filasDe = (m: MacroResponse) => (m.valores.eventos_macro as EventoMacro[] | undefined) ?? [];
const sinK = (f: Fila): EventoMacro => Object.fromEntries(Object.entries(f).filter(([c]) => c !== 'k')) as unknown as EventoMacro;

/** Da a cada fila recién leída el número que ya tenía aquí: por su `auto_id`, por ser igual o, si solo cambiaron
 * algunas de las tuyas, por su orden. */
function numerar(nuevas: EventoMacro[], base: Fila[], borrador: Fila[]): Fila[] {
  const enBase = new Set(base.map((f) => f.k));
  const libres = [...base, ...borrador.filter((f) => !enBase.has(f.k))];
  const tomar = (vale: (f: Fila) => boolean) => {
    const i = libres.findIndex(vale);
    return i < 0 ? undefined : libres.splice(i, 1)[0].k;
  };
  const ks = nuevas.map((e) => tomar((f) => (e.auto_id ? f.auto_id === e.auto_id : huella(f) === huella(e))));
  const sinPareja = nuevas.flatMap((e, i) => (ks[i] === undefined && !e.auto_id ? [i] : []));
  const mias = libres.filter((f) => enBase.has(f.k) && !f.auto_id);
  if (sinPareja.length === mias.length) sinPareja.forEach((i, j) => (ks[i] = mias[j].k));
  return nuevas.map((e, i) => ({ ...e, k: ks[i] ?? ++ultimaK }));
}

/**
 * Lo que hay sin guardar sobre la tabla recién leída. De cada fila solo manda lo que tocaste aquí: lo demás toma lo
 * nuevo, y las que ya no están se van. Las que aparecieron entretanto van al final, para no mover la fila en la que
 * estás escribiendo.
 */
function reaplicar(borrador: Fila[], base: Fila[], nuevas: Fila[]): Fila[] {
  const antes = new Map(base.map((f) => [f.k, f]));
  const ahora = new Map(nuevas.map((f) => [f.k, f]));
  const enBorrador = new Set(borrador.map((f) => f.k));
  const filas = borrador.flatMap((f) => {
    const previa = antes.get(f.k);
    const nueva = ahora.get(f.k);
    if (!previa) return [f];
    const tocado = CAMPOS.filter((c) => (f[c] ?? '') !== (previa[c] ?? ''));
    if (!nueva) return tocado.length ? [f] : [];
    return [{ ...nueva, ...Object.fromEntries(tocado.map((c) => [c, f[c]])) }];
  });
  return [...filas, ...nuevas.filter((f) => !antes.has(f.k) && !enBorrador.has(f.k))];
}

/** «930», «9.30» o «9» → «09:30», «09:30», «09:00». Null si no es una hora. */
function horaEscrita(texto: string): string | null {
  const m = /^(\d{1,2})\s*[:.,h]?\s*(\d{2})?$/.exec(texto.trim());
  if (!m || Number(m[1]) > 23 || Number(m[2] ?? 0) > 59) return null;
  return `${m[1].padStart(2, '0')}:${m[2] ?? '00'}`;
}

/** Hoy (naranja) o en los próximos 2 días (amarillo). Sin color si no está activo o si su hora ya pasó. */
function cercania(e: EventoMacro, ahoraNy: string): { texto: string; color: string } | null {
  if (!e.activo || !e.fecha) return null;
  const hoy = ahoraNy.slice(0, 10);
  const dias = Math.round((Date.parse(e.fecha) - Date.parse(hoy)) / 86_400_000);
  if (dias === 0) {
    const paso = !e.todo_el_dia && e.hora_ny.padStart(5, '0') < ahoraNy.slice(11, 16);
    return paso ? { texto: 'Hoy, ya pasó', color: 'gray' } : { texto: 'Hoy', color: 'orange' };
  }
  if (dias < 0) return { texto: 'Ya pasó', color: 'gray' };
  if (dias === 1) return { texto: 'Mañana', color: 'yellow' };
  return dias === 2 ? { texto: 'En 2 días', color: 'yellow' } : null;
}

/** Tabla de eventos programados. Se guarda sola: las casillas al momento y los textos al salir del campo. */
export function PanelEventos({ onGuardado }: { onGuardado?: () => void }) {
  const [meta, setMeta] = useState<MacroResponse | null>(null);
  const [eventos, setEventos] = useState<Fila[]>([]);
  /** Con `k`, es de esa fila y sale en su tarjeta. */
  const [error, setError] = useState<{ texto: string; k?: number } | null>(null);
  const [guardando, setGuardando] = useState(false);
  const borradorRef = useRef<Fila[]>([]);
  const baseRef = useRef<Fila[]>([]);
  const focoRef = useRef<Foco | null>(null);
  const guardandoRef = useRef(false);
  const avisoPropioRef = useRef(false);

  const editar = useCallback((lista: Fila[]) => {
    borradorRef.current = lista;
    setEventos(lista);
  }, []);

  /** El campo en el que se escribe ahora mismo, si sigue ahí. */
  const enFoco = useCallback(() => {
    const f = focoRef.current;
    if (f && (document.activeElement !== f.el || f.el.disabled)) focoRef.current = null;
    return focoRef.current;
  }, []);

  /** Lo que ya se puede guardar: todo menos lo que está a medio escribir. */
  const terminado = useCallback((): Fila[] => {
    const f = enFoco();
    return borradorRef.current.map((e) => (f && e.k === f.k ? { ...e, [f.campo]: f.antes } : e));
  }, [enFoco]);

  /** Tabla recién leída. Con algo sin guardar se conserva, sumando los eventos que la app agregó entretanto. */
  const recibir = useCallback(
    (m: MacroResponse) => {
      const nuevas = numerar(filasDe(m), baseRef.current, borradorRef.current);
      const foco = enFoco();
      const previa = foco && baseRef.current.find((e) => e.k === foco.k);
      const nueva = foco && nuevas.find((e) => e.k === foco.k);
      if (foco && previa && nueva && foco.antes === (previa[foco.campo] ?? '')) foco.antes = nueva[foco.campo] ?? '';
      const editado = !iguales(borradorRef.current, baseRef.current);
      const lista = editado ? reaplicar(borradorRef.current, baseRef.current, nuevas) : nuevas;
      baseRef.current = nuevas;
      setMeta(m);
      editar(lista);
    },
    [editar, enFoco],
  );

  const cargar = useCallback(async () => {
    // Durante un guardado no: la lectura podría ser anterior a él. Al terminar ya se relee.
    if (guardandoRef.current) return;
    try {
      const m = await obtenerMacro();
      if (guardandoRef.current) return;
      if (iguales(borradorRef.current, baseRef.current)) setError(null);
      recibir(m);
    } catch (e) {
      setError({ texto: e instanceof Error ? e.message : 'No se pudieron leer los eventos.' });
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
    if (guardandoRef.current) return;
    if (iguales(terminado(), baseRef.current)) {
      setError(null);
      return;
    }
    guardandoRef.current = true;
    setGuardando(true);
    setError(null);
    let cambio = false;
    let enviada: Fila[] = [];
    try {
      // Lo que se edite mientras se guarda sale en la vuelta siguiente.
      while (!iguales(terminado(), baseRef.current)) {
        // Releer antes de enviar: un evento que la app acabe de agregar no debe contar como quitado.
        recibir(await obtenerMacro());
        enviada = terminado();
        await guardarAjustes({ compartidos: { eventos_macro: enviada.map(sinK) } });
        cambio = true;
        baseRef.current = enviada;
        recibir(await obtenerMacro());
      }
    } catch (e) {
      const texto = (e instanceof ErrorApi ? e.errores.eventos_macro : undefined) ?? (e instanceof Error ? e.message : 'No se pudo guardar.');
      const deFila = /^fila (\d+): (.*)$/s.exec(texto);
      const k = deFila ? enviada[Number(deFila[1]) - 1]?.k : undefined;
      setError(deFila && k !== undefined ? { texto: deFila[2].charAt(0).toUpperCase() + deFila[2].slice(1), k } : { texto });
    } finally {
      guardandoRef.current = false;
      setGuardando(false);
    }
    if (cambio) avisar();
  };

  // Con el panel abierto, «Hoy», «Mañana» y lo que la app corrija siguen al día, y se reintenta lo que no se pudo
  // guardar. No mientras escribes en un campo.
  const alMinuto = useRef(() => {});
  useEffect(() => {
    alMinuto.current = () => {
      if (enFoco()) return;
      void (iguales(borradorRef.current, baseRef.current) ? cargar() : guardar());
    };
  });
  useEffect(() => {
    const t = window.setInterval(() => alMinuto.current(), 60_000);
    return () => window.clearInterval(t);
  }, []);

  const recuperar = async (ev: EventoMacro) => {
    setError(null);
    try {
      await recuperarEventoMacro(ev.auto_id ?? '');
    } catch (e) {
      setError({ texto: e instanceof Error ? e.message : 'No se pudo recuperar el evento.' });
      return;
    }
    await cargar();
    avisar();
  };

  if (!meta) return error ? <Text size="xs" c="red">{error.texto}</Text> : <Loader size="sm" />;

  const deshab = !meta.valores.contexto_macro_activo;
  const quitados = meta.eventos_quitados ?? [];
  const activas = eventos.filter((e) => e.activo).length;
  const enRadar = new Set(meta.activos_disponibles);
  /** Con tickers sueltos y ninguno en el Radar (p. ej. «APPL»), el evento no haría nada. */
  const sinActivos = (e: EventoMacro) => {
    const tks = e.activos.toUpperCase().split(/[\s,;]+/).filter(Boolean);
    return e.activo && tks.length > 0 && !tks.some((t) => ['TODOS', 'TODO', 'TODAS', 'ALL'].includes(t) || enRadar.has(t));
  };
  const setEvento = (k: number, parcial: Partial<EventoMacro>) =>
    editar(borradorRef.current.map((e) => (e.k === k ? { ...e, ...parcial } : e)));
  const cambiarYa = (lista: Fila[]) => {
    editar(lista);
    void guardar();
  };
  const setYa = (k: number, parcial: Partial<EventoMacro>) => {
    setEvento(k, parcial);
    void guardar();
  };
  /** Al salir de un campo: la hora se completa, y una hora o una fecha a medias vuelve a la que había. */
  const alSalir = (e: Fila, campo: CampoTexto, el: HTMLInputElement) => {
    const antes = focoRef.current?.el === el ? focoRef.current.antes : (baseRef.current.find((b) => b.k === e.k)?.[campo] ?? '');
    focoRef.current = null;
    if (campo === 'hora_ny') setEvento(e.k, { hora_ny: horaEscrita(el.value) ?? antes });
    // Sin el día o el año el navegador da "", que es «todos los días».
    if (campo === 'fecha' && (el.validity?.badInput || (el.value && Number(el.value.slice(0, 4)) < 2000))) {
      el.value = antes;
      setEvento(e.k, { fecha: antes });
    }
    if (campo === 'activos') setEvento(e.k, { activos: el.value.replace(/[^\s,;]+/g, (t) => (simboloYahoo(t) === t.toUpperCase() ? t : simboloYahoo(t))) });
    void guardar();
  };
  const campoTexto = (e: Fila, campo: CampoTexto) => ({
    size: 'xs',
    value: e[campo] ?? '',
    onFocus: (x: FocusEvent<HTMLInputElement>) => {
      focoRef.current = { k: e.k, campo, antes: e[campo] ?? '', el: x.currentTarget };
    },
    onChange: (x: ChangeEvent<HTMLInputElement>) => setEvento(e.k, { [campo]: x.currentTarget.value }),
    onBlur: (x: FocusEvent<HTMLInputElement>) => alSalir(e, campo, x.currentTarget),
  });
  const lleno = eventos.length >= MAX_EVENTOS;
  const errorSuelto = error && !eventos.some((e) => e.k === error.k) ? error.texto : '';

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
        <Button
          size="compact-xs"
          variant="light"
          disabled={deshab || lleno}
          onClick={() => cambiarYa([{ ...FILA_NUEVA, k: ++ultimaK }, ...borradorRef.current])}
        >
          ➕ Agregar evento{lleno ? ` (máx. ${MAX_EVENTOS})` : ''}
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
      {errorSuelto ? (
        <Text size="xs" c="red" role="alert">
          {errorSuelto}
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
            key={e.k}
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
                <Checkbox size="xs" aria-label={`Activa fila ${i + 1}`} checked={e.activo} disabled={deshab} onChange={(x) => setYa(e.k, { activo: x.currentTarget.checked })} />
              </Tooltip>
              <TextInput {...campoTexto(e, 'evento')} style={{ flex: 1 }} placeholder="Evento" aria-label={`Evento fila ${i + 1}`} maxLength={120} disabled={deshab} />
              {e.auto_id ? (
                <Tooltip label="La agregó la app. Si la editas, se queda como la dejes; si la quitas, puedes recuperarla arriba." multiline w={240} withArrow zIndex={Z}>
                  <Badge size="xs" variant="light" color="blue" tt="none" style={{ flexShrink: 0 }}>
                    🤖 App
                  </Badge>
                </Tooltip>
              ) : null}
              <ActionIcon variant="subtle" color="red" size="sm" aria-label={`Quitar fila ${i + 1}`} disabled={deshab} onClick={() => cambiarYa(borradorRef.current.filter((f) => f.k !== e.k))}>
                ✕
              </ActionIcon>
            </Group>
            <Group gap={6} wrap="nowrap" mt={4} align="center">
              <Tooltip label="Día del evento (hora de Nueva York). Vacía: cuenta todos los días." multiline w={240} withArrow openDelay={400} zIndex={Z}>
                <TextInput {...campoTexto(e, 'fecha')} w={128} type="date" aria-label={`Fecha fila ${i + 1}`} disabled={deshab} />
              </Tooltip>
              <Tooltip label="Hora de Nueva York (HH:MM)." withArrow openDelay={400} zIndex={Z}>
                <TextInput {...campoTexto(e, 'hora_ny')} w={62} placeholder="Hora NY" aria-label={`Hora NY fila ${i + 1}`} disabled={deshab || e.todo_el_dia} />
              </Tooltip>
              <Checkbox size="xs" label="Todo el día" aria-label={`Todo el día fila ${i + 1}`} checked={e.todo_el_dia} disabled={deshab} onChange={(x) => setYa(e.k, { todo_el_dia: x.currentTarget.checked })} />
            </Group>
            <Group gap={6} wrap="nowrap" mt={4} align="center">
              <Tooltip label="ALTO y MEDIO: ese día se sugiere entrar por partes y no se compra otra parte alrededor de la hora. BAJO: solo avisa." multiline w={260} withArrow openDelay={400} zIndex={Z}>
                <Select size="xs" w={84} aria-label={`Impacto fila ${i + 1}`} data={['ALTO', 'MEDIO', 'BAJO']} value={e.impacto} allowDeselect={false} disabled={deshab} comboboxProps={{ zIndex: Z }} onChange={(x) => x && setYa(e.k, { impacto: x })} />
              </Tooltip>
              <Tooltip
                label={
                  (sinActivos(e) ? '⚠️ Ninguno está en tu Radar: no afecta a ninguna señal. ' : '') +
                  (e.auto_id && e.activos === 'TODOS' && meta.eventos_sensibles?.[e.auto_id]
                    ? `Afecta a todo el mercado. De tu Radar suelen moverse más: ${meta.eventos_sensibles[e.auto_id]}. `
                    : '') + 'Usa TODOS o tickers separados por coma (ej: SPY, QQQ, AAPL).'
                }
                multiline
                w={280}
                withArrow
                zIndex={Z}
              >
                <TextInput {...campoTexto(e, 'activos')} style={{ flex: 1 }} styles={{ input: { textTransform: 'uppercase' } }} placeholder="Activos" aria-label={`Activos fila ${i + 1}`} maxLength={400} disabled={deshab} error={sinActivos(e)} />
              </Tooltip>
              {cerca ? (
                <Text size="xs" fw={700} c={resaltado ? `${cerca.color}.5` : 'dimmed'} style={{ whiteSpace: 'nowrap' }}>
                  {cerca.texto}
                </Text>
              ) : null}
            </Group>
            {error?.k === e.k ? (
              <Text size="xs" c="red" role="alert" mt={4}>
                {error.texto}
              </Text>
            ) : null}
          </Paper>
          );
        })}
      </Stack>
    </Stack>
  );
}
