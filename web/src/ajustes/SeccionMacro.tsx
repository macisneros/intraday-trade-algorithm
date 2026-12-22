import type { ReactNode } from 'react';
import {
  ActionIcon,
  Button,
  Checkbox,
  Divider,
  Group,
  MultiSelect,
  NumberInput,
  Paper,
  Select,
  Stack,
  Switch,
  Text,
  TextInput,
  Tooltip,
} from '@mantine/core';
import type { EventoMacro, MacroResponse } from '../api/tipos';
import { BotonCargarCache } from '../cache/TickerCache';
import { usePrecargarCache } from '../cache/useTickerCache';
import { cambiosDeEscena, type Valores } from './campos';

interface Props {
  valores: Valores;
  meta: MacroResponse;
  onCambio: (parcial: Valores) => void;
  errores: Record<string, string>;
}

const FILA_NUEVA: EventoMacro = { activo: false, hora_ny: '08:30', evento: 'Dato Macro', impacto: 'ALTO', activos: 'TODOS', todo_el_dia: false };

function Ayuda({ texto, children }: { texto?: string; children: ReactNode }) {
  if (!texto) return <>{children}</>;
  return (
    <Tooltip label={texto} multiline w={300} withArrow openDelay={400} position="right">
      <div>{children}</div>
    </Tooltip>
  );
}

export function SeccionMacro({ valores: v, meta, onCambio, errores }: Props) {
  const activo = Boolean(v.contexto_macro_activo);
  const deshab = !activo;
  const escena = String(v.escena_macro ?? 'Día normal');
  const pausa = Boolean(v.pausa_inmediata_noticia);
  const alcance = String(v.alcance_pausa_noticia ?? 'Todos los activos');
  const tickersPausa = (v.tickers_pausa_noticia as string[] | undefined) ?? [];
  const eventos = (v.eventos_macro as EventoMacro[] | undefined) ?? [];
  const activas = eventos.filter((e) => e.activo).length;
  const todoDia = eventos.filter((e) => e.activo && e.todo_el_dia).length;
  const hayEventosOModo = activas > 0 || v.modo_macro === 'EVENTO_PROXIMO';
  const hayReduccion = hayEventosOModo || pausa;
  const opcionesPausa = [...new Set([...meta.activos_disponibles, ...tickersPausa])];
  usePrecargarCache('macro_tickers_pausa', {
    opciones: opcionesPausa,
    disabled: deshab || !pausa || alcance !== 'Solo activos indicados',
    onAplicar: (tks) => onCambio({ tickers_pausa_noticia: tks }),
  });
  const setEvento = (i: number, parcial: Partial<EventoMacro>) =>
    onCambio({ eventos_macro: eventos.map((e, j) => (j === i ? { ...e, ...parcial } : e)) });

  return (
    <Stack gap="xs">
      <Ayuda texto="Si está desactivado, el contexto macro y las pausas no modifican ningún puntaje (multiplicador fijo en 1.00) y se deshabilita la vista Contexto.">
        <Switch label="Activar contexto macro" checked={activo} onChange={(e) => onCambio({ contexto_macro_activo: e.currentTarget.checked })} />
      </Ayuda>
      <Ayuda texto="Elige una situación habitual, 'Automático' para que el entorno y la dirección salgan de SPY, QQQ y el VIX en cada evaluación, o 'Personalizado' para ajustarlos manualmente.">
        <Select
          label="Escena del mercado"
          data={Object.keys(meta.escenas)}
          value={escena}
          onChange={(x) => x && onCambio(cambiosDeEscena(x, meta.escenas))}
          allowDeselect={false}
          disabled={deshab}
        />
      </Ayuda>
      {escena === 'Automático' ? (
        <Paper withBorder p="xs" radius="sm">
          <Stack gap={4}>
            <Text size="xs">
              🤖 <b>Modo automático:</b> en cada vela se mira SPY y QQQ (cierre frente a su media de 20 días, pendiente de
              esa media y movimiento de hoy de más de ±0,4 %) y el VIX del cierre anterior. Resultado: <b>tendencia
              alcista</b> (apetito de riesgo, favorece compras), <b>tendencia bajista</b> (defensivo, favorece ventas),{' '}
              <b>rango</b> (día normal) o <b>volatilidad alta</b> (VIX ≥ 25 o rango de SPY ≥ 1,5× su ATR diario:
              defensivo). Además, la volatilidad alta o una señal contra el día cuentan como motivo para entrar por
              partes.
            </Text>
            <Text size="xs" c={meta.automatico ? undefined : 'dimmed'}>
              {meta.automatico
                ? <>Ahora: <b>{meta.automatico.titulo}</b> → {meta.etiquetas_modo[meta.automatico.modo_macro] ?? meta.automatico.modo_macro} /{' '}
                    {meta.etiquetas_sesgo[meta.automatico.sesgo_macro] ?? meta.automatico.sesgo_macro}</>
                : 'Aún no hay velas suficientes de SPY: mientras tanto se evalúa como un día normal.'}
            </Text>
          </Stack>
        </Paper>
      ) : null}
      {escena === 'Personalizado' ? (
        <>
          <Select
            label="Entorno del día"
            description="Normal: sin ajuste extra | Apetito de riesgo / Cautela: modula el peso macro | Evento próximo: cerca de un dato o noticia."
            data={Object.entries(meta.etiquetas_modo).map(([value, label]) => ({ value, label }))}
            value={String(v.modo_macro ?? 'NORMAL')}
            onChange={(x) => x && onCambio({ modo_macro: x })}
            allowDeselect={false}
            disabled={deshab}
          />
          <Select
            label="Dirección macro preferida"
            description="Favorece compras (Alcista), ventas (Bajista) o sin preferencia (Neutral)."
            data={Object.entries(meta.etiquetas_sesgo).map(([value, label]) => ({ value, label }))}
            value={String(v.sesgo_macro ?? 'NEUTRAL')}
            onChange={(x) => x && onCambio({ sesgo_macro: x })}
            allowDeselect={false}
            disabled={deshab}
          />
        </>
      ) : null}
      {deshab ? (
        <Text size="xs" c="dimmed">
          ⏸️ Contexto macro desactivado (multiplicador fijo en 1.00).
        </Text>
      ) : null}

      <Divider label={<b>Aviso rápido de noticia</b>} labelPosition="left" />
      <Ayuda texto="Actívalo si sale una noticia repentina y quieres frenar señales al instante.">
        <Switch label="Pausar señales ahora por noticia" checked={pausa} disabled={deshab} onChange={(e) => onCambio({ pausa_inmediata_noticia: e.currentTarget.checked })} />
      </Ayuda>
      <Select
        label="¿A quién afecta esta pausa?"
        description="Elige si frena todo el panel o solo los tickers seleccionados."
        data={['Todos los activos', 'Solo activos indicados']}
        value={alcance}
        onChange={(x) => x && onCambio({ alcance_pausa_noticia: x })}
        allowDeselect={false}
        disabled={deshab || !pausa}
      />
      {pausa && alcance === 'Solo activos indicados' ? (
        <Group gap={6} align="flex-end" wrap="nowrap">
          <MultiSelect
            label="Activos pausados por noticia"
            data={opcionesPausa}
            value={tickersPausa}
            onChange={(x) => onCambio({ tickers_pausa_noticia: x })}
            placeholder="Selecciona uno o más tickers..."
            searchable
            disabled={deshab}
            error={errores.tickers_pausa_noticia}
            style={{ flex: 1 }}
          />
          <BotonCargarCache
            opciones={opcionesPausa}
            disabled={deshab}
            onCargar={(tks) => onCambio({ tickers_pausa_noticia: tks })}
            ariaLabel="Cargar activos pausados desde caché"
          />
        </Group>
      ) : null}

      <Divider label={<b>Horario de datos y noticias programadas</b>} labelPosition="left" />
      <Ayuda texto="Si está activo, bloquea las señales (ESPERAR (EVENTO MACRO)) durante la ventana de cualquier evento marcado como Activa abajo o en modo Evento próximo.">
        <Switch label="Pausar señales cerca de eventos programados" checked={Boolean(v.bloquear_evento_macro)} disabled={deshab} onChange={(e) => onCambio({ bloquear_evento_macro: e.currentTarget.checked })} />
      </Ayuda>
      {!deshab && Boolean(v.bloquear_evento_macro) && !hayEventosOModo ? (
        <Text size="xs" c="dimmed">
          ℹ️ Marca al menos un evento como <b>Activa</b> abajo para que esta pausa actúe.
        </Text>
      ) : null}
      <Text size="xs" c="dimmed">
        Hora de referencia (NY): {meta.hora_ny}
      </Text>
      <Stack gap={6} aria-label="Eventos programados" role="list">
        {eventos.map((e, i) => (
          <Paper key={i} withBorder p={6} radius="sm" role="listitem">
            <Group gap={6} wrap="nowrap" align="center">
              <Checkbox size="xs" label="Activa" aria-label={`Activa fila ${i + 1}`} checked={e.activo} disabled={deshab} onChange={(x) => setEvento(i, { activo: x.currentTarget.checked })} />
              <TextInput size="xs" w={64} placeholder="Hora NY" aria-label={`Hora NY fila ${i + 1}`} value={e.hora_ny} disabled={deshab} onChange={(x) => setEvento(i, { hora_ny: x.currentTarget.value })} />
              <Select size="xs" w={84} aria-label={`Impacto fila ${i + 1}`} data={['ALTO', 'MEDIO', 'BAJO']} value={e.impacto} allowDeselect={false} disabled={deshab} onChange={(x) => x && setEvento(i, { impacto: x })} />
              <Checkbox size="xs" label="Todo el día" aria-label={`Todo el día fila ${i + 1}`} checked={e.todo_el_dia} disabled={deshab} onChange={(x) => setEvento(i, { todo_el_dia: x.currentTarget.checked })} />
              <ActionIcon ml="auto" variant="subtle" color="red" size="sm" aria-label={`Quitar fila ${i + 1}`} disabled={deshab} onClick={() => onCambio({ eventos_macro: eventos.filter((_, j) => j !== i) })}>
                ✕
              </ActionIcon>
            </Group>
            <Group gap={6} wrap="nowrap" mt={4}>
              <TextInput size="xs" style={{ flex: 3 }} placeholder="Evento" aria-label={`Evento fila ${i + 1}`} value={e.evento} disabled={deshab} onChange={(x) => setEvento(i, { evento: x.currentTarget.value })} />
              <Tooltip label="Usa TODOS o tickers separados por coma (ej: SPY, QQQ, AAPL)." withArrow>
                <TextInput size="xs" style={{ flex: 2 }} placeholder="Activos" aria-label={`Activos fila ${i + 1}`} value={e.activos} disabled={deshab} onChange={(x) => setEvento(i, { activos: x.currentTarget.value.toUpperCase() })} />
              </Tooltip>
            </Group>
          </Paper>
        ))}
      </Stack>
      {errores.eventos_macro ? (
        <Text size="xs" c="red">
          {errores.eventos_macro}
        </Text>
      ) : null}
      <Group justify="space-between">
        <Button size="compact-xs" variant="light" disabled={deshab} onClick={() => onCambio({ eventos_macro: [...eventos, { ...FILA_NUEVA }] })}>
          ➕ Agregar evento
        </Button>
        <Text size="xs" c="dimmed">
          Activas: {activas} (todo el día: {todoDia}). Guarda con 💾 Guardar.
        </Text>
      </Group>
      <NumberInput
        label="Minutos antes y después del evento"
        min={5}
        max={60}
        step={5}
        allowDecimal={false}
        disabled={deshab || !hayEventosOModo}
        value={Number(v.ventana_macro_min ?? 15)}
        onChange={(x) => {
          if (typeof x === 'number' && Number.isFinite(x)) onCambio({ ventana_macro_min: x });
        }}
        error={errores.ventana_macro_min}
      />
      <NumberInput
        label="Fuerza de señal durante evento"
        description="0.20 = muy cauteloso, 1.00 = normal, 1.20 = refuerza la confluencia."
        min={0.2}
        max={1.2}
        step={0.05}
        decimalScale={2}
        disabled={deshab || !hayReduccion}
        value={Number(v.mult_evento_macro ?? 0.65)}
        onChange={(x) => {
          if (typeof x === 'number' && Number.isFinite(x)) onCambio({ mult_evento_macro: x });
        }}
        error={errores.mult_evento_macro}
      />
      <Tooltip label="Vuelve a 'Día normal' y desactiva la pausa inmediata y el bloqueo de eventos." withArrow>
        <Button
          variant="default"
          fullWidth
          disabled={deshab}
          onClick={() =>
            onCambio({
              ...cambiosDeEscena('Día normal', meta.escenas),
              modo_macro: 'NORMAL',
              sesgo_macro: 'NEUTRAL',
              pausa_inmediata_noticia: false,
              bloquear_evento_macro: false,
            })
          }
        >
          🔄 Restablecer Normal
        </Button>
      </Tooltip>
    </Stack>
  );
}
