import { useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from 'react';
import {
  Accordion,
  ActionIcon,
  Alert,
  Badge,
  Box,
  Button,
  Checkbox,
  Divider,
  Group,
  Loader,
  NumberInput,
  Paper,
  Progress,
  SegmentedControl,
  Select,
  Stack,
  Switch,
  Text,
  TextInput,
  Tooltip,
} from '@mantine/core';
import {
  ErrorApi,
  copiarMarcoApi,
  guardarAjustes,
  obtenerAvanzados,
  obtenerConfig,
  obtenerEstadoGlobal,
  obtenerEstadoReplay,
  obtenerMacro,
  obtenerNotificacionesAjustes,
  restablecerAjustesApi,
  validarTickers,
} from '../api/cliente';
import type { AvanzadosMarco, MacroResponse, NotificacionesAjustesResponse } from '../api/tipos';
import { SeccionMacro } from './SeccionMacro';
import { MAX_LINEAS_CAMBIOS, lineasDeCambios, type LineaCambio } from './cambiosPendientes';
import { SeccionAvanzados } from './SeccionAvanzados';
import { SeccionVistas } from './SeccionVistas';
import { SeccionNotificaciones } from './SeccionNotificaciones';
import { SeccionAlertas } from './SeccionAlertas';
import { SeccionGrabacion } from './SeccionGrabacion';
import { SeccionReplayRetro } from './SeccionReplayRetro';
import { SeccionPresets } from './SeccionPresets';
import {
  MARCOS,
  METODOS_SL,
  PERIODOS,
  camposDeMetodo,
  diferencias,
  formatoUsd,
  leerCompartidos,
  leerStop,
  separarTickers,
  type Valores,
} from './campos';
import { esListaTextos, usePersistente } from '../util/usePersistente';
import { useMarcoGlobal } from '../marco/useMarcoGlobal';

interface Props {
  /** Se llama tras guardar, para que las pantallas vuelvan a pedir sus datos. */
  onGuardado?: () => void;
}

type Feedback = { nivel: 'success' | 'warning' | 'error' | 'info'; texto: string } | null;

const COLOR_FEEDBACK = { success: 'green', warning: 'yellow', error: 'red', info: 'blue' } as const;

function num(v: unknown, def = 0): number {
  const n = typeof v === 'number' ? v : Number(v);
  return Number.isFinite(n) ? n : def;
}

function Campo({ ayuda, children }: { ayuda?: string; children: ReactNode }) {
  if (!ayuda) return <>{children}</>;
  return (
    <Tooltip label={ayuda} multiline w={300} withArrow openDelay={400} position="right">
      <div>{children}</div>
    </Tooltip>
  );
}

export function BarraAjustes({ onGuardado }: Props) {
  const [config, setConfig] = useState<Valores | null>(null);
  const [capAbierto, setCapAbierto] = useState({ invertido: 0, n: 0 });
  const [error, setError] = useState<string | null>(null);
  const [compartidos, setCompartidos] = useState<Valores>({});
  const [stopPorMarco, setStopPorMarco] = useState<Record<string, Valores>>({});
  const [marcoStop, setMarcoStop] = useState<string>('5m');
  const [guardando, setGuardando] = useState(false);
  const [feedback, setFeedback] = useState<Feedback>(null);
  const [erroresCampo, setErroresCampo] = useState<Record<string, string>>({});
  const [textoTickers, setTextoTickers] = useState('');
  const [validandoTk, setValidandoTk] = useState(false);
  const [feedbackTk, setFeedbackTk] = useState<Feedback>(null);
  const [borradosTk, setBorradosTk] = useState<string[]>([]);
  const [tickersSinDatos, setTickersSinDatos] = useState<string[]>([]);
  const [copiarOrigen, setCopiarOrigen] = useState<string>('5m');
  const [copiarDestino, setCopiarDestino] = useState<string>('15m');
  const [confirmarReset, setConfirmarReset] = useState(false);
  const [conservarTkReset, setConservarTkReset] = useState(true);
  const [ocupadoUtil, setOcupadoUtil] = useState(false);
  const [marcoAvz, setMarcoAvz] = useState<string>('5m');
  const [avzOriginal, setAvzOriginal] = useState<Record<string, AvanzadosMarco>>({});
  const [avzEditado, setAvzEditado] = useState<Record<string, Valores>>({});
  const [errorAvz, setErrorAvz] = useState<string | null>(null);
  const [macro, setMacro] = useState<MacroResponse | null>(null);
  const [macroEdit, setMacroEdit] = useState<Valores>({});
  const [abiertos, setAbiertos] = usePersistente<string[]>('warren.ajustes.secciones', ['cfg', 'radar', 'riesgo'], esListaTextos);
  const [marcoNtfy, setMarcoNtfy] = useState<string>('5m');
  const [ntfyOriginal, setNtfyOriginal] = useState<Record<string, NotificacionesAjustesResponse>>({});
  const [ntfyGenOriginal, setNtfyGenOriginal] = useState<Valores | null>(null);
  const [ntfyGenEdit, setNtfyGenEdit] = useState<Valores>({});
  const [ntfyEditado, setNtfyEditado] = useState<Record<string, Valores>>({});
  const [errorNtfy, setErrorNtfy] = useState<string | null>(null);
  const [replayActivo, setReplayActivo] = useState(false);
  const { marco: marcoGlobal } = useMarcoGlobal();
  const marcoGlobalPrevio = useRef<string | null>(null);

  const primeraCarga = useRef(true);
  const autoGuardarFalloSigRef = useRef<string | null>(null);

  const cargar = useCallback(async () => {
    try {
      const [r, m] = await Promise.all([obtenerConfig(), obtenerMacro()]);
      obtenerEstadoGlobal()
        .then((eg) => setTickersSinDatos(eg.tickers_sin_datos ?? []))
        .catch(() => {});
      setMacro(m);
      setMacroEdit(m.valores as Valores);
      setConfig(r.config);
      setCapAbierto({ invertido: r.capital_invertido ?? 0, n: r.n_abiertas ?? 0 });
      setCompartidos(leerCompartidos(r.config));
      setStopPorMarco({});
      setAvzOriginal({});
      setAvzEditado({});
      setNtfyOriginal({});
      setNtfyGenOriginal(null);
      setNtfyGenEdit({});
      setNtfyEditado({});
      if (primeraCarga.current) {
        // Al abrir, el stop que se ve es el del marco que tiene Streamlit; luego se respeta tu elección.
        const marcoIni = String(r.config.marco ?? r.marco_activo ?? '5m');
        setMarcoStop(marcoIni);
        setMarcoAvz(marcoIni);
        setMarcoNtfy(marcoIni);
        primeraCarga.current = false;
      }
      setErroresCampo({});
      setError(null);
    } catch (e) {
      setError(e instanceof Error ? e.message : 'No se pudo leer la configuración.');
    }
  }, []);

  useEffect(() => {
    void cargar();
  }, [cargar]);

  // ⏪ Modo Replay: como en Streamlit, mientras está activo las notificaciones quedan en pausa.
  useEffect(() => {
    const ctrl = new AbortController();
    const leer = (signal?: AbortSignal) =>
      obtenerEstadoReplay(undefined, signal)
        .then((r) => setReplayActivo(Boolean(r.modo_replay)))
        .catch(() => {});
    void leer(ctrl.signal);
    const onReplay = () => void leer();
    window.addEventListener('warren:replay-cambiado', onReplay);
    return () => {
      ctrl.abort();
      window.removeEventListener('warren:replay-cambiado', onReplay);
    };
  }, []);

  // Al cambiar el ⏱️ Marco Temporal Global, las secciones por marco pasan a mostrar ese marco (como Streamlit).
  // Sin recargar: así no se pierden cambios aún sin guardar de otros marcos.
  useEffect(() => {
    if (marcoGlobalPrevio.current !== null && marcoGlobalPrevio.current !== marcoGlobal) {
      setMarcoStop(marcoGlobal);
      setMarcoAvz(marcoGlobal);
      setMarcoNtfy(marcoGlobal);
    }
    marcoGlobalPrevio.current = marcoGlobal;
  }, [marcoGlobal]);

  // 🔧 Ajustes Avanzados: se leen del marco elegido al abrir la sección.
  const avzAbierta = abiertos.includes('avanzados');
  useEffect(() => {
    if (!config || !avzAbierta || avzOriginal[marcoAvz]) return;
    let vivo = true;
    obtenerAvanzados(marcoAvz)
      .then((r) => {
        if (vivo) {
          setAvzOriginal((prev) => ({ ...prev, [marcoAvz]: r }));
          setErrorAvz(null);
        }
      })
      .catch((e) => vivo && setErrorAvz(e instanceof Error ? e.message : 'No se pudieron leer los ajustes avanzados.'));
    return () => {
      vivo = false;
    };
  }, [config, avzAbierta, marcoAvz, avzOriginal]);

  // 🔔 Notificaciones: se leen al abrir la sección o cambiar de marco.
  const notifAbierta = abiertos.includes('notif');
  useEffect(() => {
    if (!config || !notifAbierta || ntfyOriginal[marcoNtfy]) return;
    let vivo = true;
    obtenerNotificacionesAjustes(marcoNtfy)
      .then((r) => {
        if (!vivo) return;
        setNtfyOriginal((prev) => ({ ...prev, [marcoNtfy]: r }));
        setNtfyGenOriginal((prev) => prev ?? (r.generales as Valores));
        setNtfyGenEdit((prev) => (Object.keys(prev).length ? prev : (r.generales as Valores)));
        setErrorNtfy(null);
      })
      .catch((e) => vivo && setErrorNtfy(e instanceof Error ? e.message : 'No se pudieron leer las notificaciones.'));
    return () => {
      vivo = false;
    };
  }, [config, notifAbierta, marcoNtfy, ntfyOriginal]);

  const originalCompartidos = useMemo(() => (config ? leerCompartidos(config) : {}), [config]);
  const stopActual = useMemo(
    () => stopPorMarco[marcoStop] ?? (config ? leerStop(config, marcoStop) : {}),
    [stopPorMarco, marcoStop, config],
  );

  const cambiosCompartidos = useMemo(
    () => ({
      ...diferencias(originalCompartidos, compartidos),
      ...(macro ? diferencias(macro.valores as Valores, macroEdit) : {}),
      ...(ntfyGenOriginal ? diferencias(ntfyGenOriginal, ntfyGenEdit) : {}),
    }),
    [originalCompartidos, compartidos, macro, macroEdit, ntfyGenOriginal, ntfyGenEdit],
  );
  const cambiosStop = useMemo(() => {
    const salida: Record<string, Valores> = {};
    if (!config) return salida;
    for (const [m, valores] of Object.entries(stopPorMarco)) {
      const d = diferencias(leerStop(config, m), valores);
      if (Object.keys(d).length) salida[m] = d;
    }
    return salida;
  }, [stopPorMarco, config]);
  const cambiosAvz = useMemo(() => {
    const salida: Record<string, Valores> = {};
    for (const [m, valores] of Object.entries(avzEditado)) {
      const orig = avzOriginal[m];
      if (!orig) continue;
      const d = diferencias(orig.valores as Valores, valores);
      if (Object.keys(d).length) salida[m] = d;
    }
    return salida;
  }, [avzEditado, avzOriginal]);
  const cambiosNtfy = useMemo(() => {
    const salida: Record<string, Valores> = {};
    for (const [m, valores] of Object.entries(ntfyEditado)) {
      const orig = ntfyOriginal[m];
      if (!orig) continue;
      const d = diferencias(orig.marco_valores as Valores, valores);
      if (Object.keys(d).length) salida[m] = d;
    }
    return salida;
  }, [ntfyEditado, ntfyOriginal]);
  // Detalle de «✏️ Cambios sin guardar»: por marco (stop, avanzados, notificaciones) y generales.
  const detalleCambios = useMemo(() => {
    const marcos: { marco: string; lineas: LineaCambio[] }[] = [];
    for (const m of MARCOS) {
      const lineas = [
        ...(cambiosStop[m] && config ? lineasDeCambios(leerStop(config, m), cambiosStop[m]) : []),
        ...(cambiosAvz[m] ? lineasDeCambios((avzOriginal[m]?.valores as Valores) ?? {}, cambiosAvz[m]) : []),
        ...(cambiosNtfy[m] ? lineasDeCambios((ntfyOriginal[m]?.marco_valores as Valores) ?? {}, cambiosNtfy[m]) : []),
      ];
      if (lineas.length) marcos.push({ marco: m, lineas });
    }
    const origGen: Valores = {
      ...originalCompartidos,
      ...((macro?.valores as Valores | undefined) ?? {}),
      ...(ntfyGenOriginal ?? {}),
    };
    return { marcos, generales: lineasDeCambios(origGen, cambiosCompartidos) };
  }, [cambiosStop, cambiosAvz, cambiosNtfy, cambiosCompartidos, config, avzOriginal, ntfyOriginal, originalCompartidos, macro, ntfyGenOriginal]);
  const hayCambios =
    Object.keys(cambiosCompartidos).length > 0 ||
    Object.keys(cambiosStop).length > 0 ||
    Object.keys(cambiosAvz).length > 0 ||
    Object.keys(cambiosNtfy).length > 0;
  const valoresAvz: Valores = avzEditado[marcoAvz] ?? ((avzOriginal[marcoAvz]?.valores as Valores | undefined) ?? {});
  const setA = (clave: string, valor: unknown) =>
    setAvzEditado((prev) => ({ ...prev, [marcoAvz]: { ...valoresAvz, [clave]: valor } }));

  const valoresNtfyMarco: Valores =
    ntfyEditado[marcoNtfy] ?? ((ntfyOriginal[marcoNtfy]?.marco_valores as Valores | undefined) ?? {});
  const setNtfyMarco = (parcial: Valores) =>
    setNtfyEditado((prev) => ({ ...prev, [marcoNtfy]: { ...valoresNtfyMarco, ...parcial } }));
  const setNtfyGen = (parcial: Valores) => setNtfyGenEdit((prev) => ({ ...prev, ...parcial }));

  const setC = (clave: string, valor: unknown) => setCompartidos((prev) => ({ ...prev, [clave]: valor }));
  const setS = (clave: string, valor: unknown) =>
    setStopPorMarco((prev) => ({ ...prev, [marcoStop]: { ...stopActual, [clave]: valor } }));

  const firmaCambios = useMemo(
    () =>
      hayCambios
        ? JSON.stringify({
            c: cambiosCompartidos,
            s: cambiosStop,
            a: cambiosAvz,
            n: cambiosNtfy,
          })
        : '',
    [hayCambios, cambiosCompartidos, cambiosStop, cambiosAvz, cambiosNtfy],
  );

  const guardar = useCallback(
    async (silencioso = false) => {
      if (!hayCambios) return;
      setGuardando(true);
      if (!silencioso) setFeedback(null);
      setErroresCampo({});
      try {
        const marcos = MARCOS.filter((m) => cambiosStop[m] || cambiosAvz[m] || cambiosNtfy[m]);
        let motorAvisado = false;
        if (marcos.length === 0) {
          motorAvisado = (await guardarAjustes({ compartidos: cambiosCompartidos })).motor_avisado;
        } else {
          for (const [i, m] of marcos.entries()) {
            const r = await guardarAjustes({
              compartidos: i === 0 ? cambiosCompartidos : {},
              ...(cambiosStop[m] ? { stop: cambiosStop[m], marco_stop: m } : {}),
              ...(cambiosAvz[m] ? { avanzados: cambiosAvz[m], marco_avanzados: m } : {}),
              ...(cambiosNtfy[m] ? { notificaciones: cambiosNtfy[m], marco_notificaciones: m } : {}),
            });
            motorAvisado = motorAvisado || r.motor_avisado;
          }
        }
        autoGuardarFalloSigRef.current = null;
        await cargar();
        if (!silencioso) {
          setFeedback({
            nivel: 'success',
            texto: motorAvisado
              ? '✅ Configuración guardada. El motor reevaluará en unos segundos.'
              : '✅ Configuración guardada.',
          });
        }
        window.dispatchEvent(new CustomEvent('warren:config-actualizada'));
        onGuardado?.();
      } catch (e) {
        autoGuardarFalloSigRef.current = firmaCambios;
        if (e instanceof ErrorApi && Object.keys(e.errores).length) setErroresCampo(e.errores);
        setFeedback({ nivel: 'error', texto: e instanceof Error ? e.message : 'No se pudo guardar.' });
      } finally {
        setGuardando(false);
      }
    },
    [hayCambios, cambiosCompartidos, cambiosStop, cambiosAvz, cambiosNtfy, cargar, onGuardado, firmaCambios],
  );

  // 💾 Guardado automático cuando el interruptor está activo (o al apagarlo para que el cambio persista).
  const autoGuardarOn = Boolean(compartidos.auto_guardar_config);
  const apagandoAutoGuardar = Boolean(originalCompartidos.auto_guardar_config) && !autoGuardarOn;
  useEffect(() => {
    if (!config || !hayCambios || guardando) return;
    if (!autoGuardarOn && !apagandoAutoGuardar) return;
    if (autoGuardarFalloSigRef.current === firmaCambios) return;
    const esperaMs = apagandoAutoGuardar ? 150 : 500;
    const id = window.setTimeout(() => {
      void guardar(true);
    }, esperaMs);
    return () => window.clearTimeout(id);
  }, [config, hayCambios, guardando, autoGuardarOn, apagandoAutoGuardar, firmaCambios, guardar]);

  const descartar = () => {
    if (!config) return;
    setCompartidos(leerCompartidos(config));
    setStopPorMarco({});
    setAvzEditado({});
    setNtfyEditado({});
    if (ntfyGenOriginal) setNtfyGenEdit(ntfyGenOriginal);
    if (macro) setMacroEdit(macro.valores as Valores);
    setErroresCampo({});
    setFeedback({ nivel: 'success', texto: '✅ Cambios descartados: se restauró la última configuración guardada.' });
  };

  const tickers = (compartidos.tickers as string[]) ?? [];

  const agregarTickers = async () => {
    const { validos, invalidos } = separarTickers(textoTickers);
    const nuevos = validos.filter((t) => !tickers.includes(t));
    const repetidos = validos.filter((t) => tickers.includes(t));
    if (!nuevos.length) {
      setFeedbackTk({
        nivel: 'info',
        texto: invalidos.length
          ? `Formato inválido: ${invalidos.join(', ')}`
          : repetidos.length
            ? `Ya están en el radar: ${repetidos.join(', ')}`
            : 'Escribe uno o más tickers.',
      });
      return;
    }
    setValidandoTk(true);
    try {
      const res = await validarTickers(nuevos);
      const ok = res.filter((r) => r.valido).map((r) => r.ticker);
      const malos = res.filter((r) => !r.valido).map((r) => `${r.ticker} (${r.motivo})`);
      if (ok.length) setC('tickers', [...tickers, ...ok]);
      const partes = [];
      if (ok.length) partes.push(`✅ Agregados: ${ok.join(', ')}`);
      if (malos.length || invalidos.length) partes.push(`No agregados: ${[...malos, ...invalidos].join(', ')}`);
      if (repetidos.length) partes.push(`Ya estaban: ${repetidos.join(', ')}`);
      setFeedbackTk({ nivel: malos.length || invalidos.length ? 'warning' : 'success', texto: partes.join(' · ') });
      setTextoTickers('');
    } catch (e) {
      setFeedbackTk({ nivel: 'error', texto: e instanceof Error ? e.message : 'No se pudieron comprobar.' });
    } finally {
      setValidandoTk(false);
    }
  };

  if (error && !config) {
    return (
      <Alert color="red" variant="light" title="No se pudo leer la configuración">
        {error}
      </Alert>
    );
  }
  if (!config) return <Loader size="sm" />;

  const deshabRiesgo = !compartidos.gestion_riesgo_activa;
  const deshabLimite = deshabRiesgo || !compartidos.limite_perdida_diaria_activo;
  const capital = num(compartidos.capital, 25000);
  const riesgoPct = num(compartidos.riesgo_pct, 0.5);
  const ratio = num(stopActual.ratio_rr, 2);
  const exposicion = num(compartidos.exposicion_max_pct, 50);
  const metodo = String(stopActual.metodo_sl ?? METODOS_SL[0]);
  const vis = camposDeMetodo(metodo);
  const err = (k: string) => erroresCampo[k];
  const marcoVigente = String(config.marco ?? '5m');

  return (
    <Stack gap="sm">
      <Accordion multiple value={abiertos} onChange={setAbiertos} variant="separated">
        <Accordion.Item value="cfg">
          <Accordion.Control>⚙️ Configuración</Accordion.Control>
          <Accordion.Panel>
            <Stack gap="xs">
              <Text size="xs" c="dimmed">
                ⏱️ Marco Temporal Global: <b>{marcoVigente}</b> (se cambia arriba, junto al título). Los ajustes por marco se
                abren en ese marco.
              </Text>
              <Switch
                label="🔁 Actualizar automáticamente"
                checked={Boolean(compartidos.auto_refresh)}
                onChange={(e) => setC('auto_refresh', e.currentTarget.checked)}
              />
              <Campo ayuda="Guarda cualquier cambio automáticamente al instante sin necesidad de pulsar «💾 Guardar Configuración».">
                <Switch
                  label="💾 Guardar configuración automáticamente"
                  checked={Boolean(compartidos.auto_guardar_config)}
                  onChange={(e) => setC('auto_guardar_config', e.currentTarget.checked)}
                />
              </Campo>
              <Campo ayuda="Evalúa solo velas cerradas en 5m, 15m, 1h y 4h: descarta la vela aún en formación para evitar volumen parcial y repintado.">
                <Switch
                  label="🕯️ Solo velas cerradas"
                  checked={Boolean(compartidos.solo_velas_cerradas)}
                  onChange={(e) => setC('solo_velas_cerradas', e.currentTarget.checked)}
                />
              </Campo>
              <NumberInput
                label="⏱️ Margen post-cierre (seg)"
                description="Espera tras cada cierre de vela de 5m antes de descargar de Yahoo Finance."
                min={5}
                max={60}
                step={5}
                allowDecimal={false}
                disabled={!compartidos.auto_refresh}
                value={num(compartidos.sync_buffer_seg, 15)}
                onChange={(v) => setC('sync_buffer_seg', num(v, 15))}
                error={err('sync_buffer_seg')}
              />
              <Campo ayuda="Activa datos de pre-mercado y post-mercado (04:00–20:00 NY) en lugar de solo sesión regular (09:30–15:59 NY).">
                <Switch
                  label="🌙 Incluir Horario Extendido (Pre / Post)"
                  checked={Boolean(compartidos.horario_extendido)}
                  onChange={(e) => setC('horario_extendido', e.currentTarget.checked)}
                />
              </Campo>
              <Campo ayuda="Los campos de tickers con botón 📋 vienen rellenos por defecto con los tickers de la memoria caché. Puedes editarlos después; se vuelven a rellenar cuando guardas una caché nueva.">
                <Switch
                  label="📋 Tickers precargados (caché)"
                  checked={Boolean(compartidos.cache_precargada)}
                  onChange={(e) => setC('cache_precargada', e.currentTarget.checked)}
                />
              </Campo>
              <Select
                label="Historial Intradía (5m)"
                data={[...PERIODOS]}
                value={String(compartidos.periodo)}
                onChange={(v) => v && setC('periodo', v)}
                allowDeselect={false}
                error={err('periodo')}
              />
              <Divider label="Copiar ajustes entre marcos" labelPosition="left" />
              <Group gap="xs" align="flex-end" wrap="nowrap">
                <Select
                  size="xs"
                  label="Origen"
                  data={[...MARCOS]}
                  value={copiarOrigen}
                  onChange={(v) => v && setCopiarOrigen(v)}
                  allowDeselect={false}
                  style={{ flex: 1 }}
                />
                <Select
                  size="xs"
                  label="Destino"
                  data={[...MARCOS]}
                  value={copiarDestino}
                  onChange={(v) => v && setCopiarDestino(v)}
                  allowDeselect={false}
                  style={{ flex: 1 }}
                />
                <Button
                  size="xs"
                  variant="light"
                  disabled={copiarOrigen === copiarDestino || ocupadoUtil}
                  loading={ocupadoUtil}
                  onClick={async () => {
                    setOcupadoUtil(true);
                    try {
                      const r = await copiarMarcoApi(copiarOrigen, copiarDestino);
                      await cargar();
                      setFeedback({ nivel: 'success', texto: r.mensaje });
                      window.dispatchEvent(new CustomEvent('warren:config-actualizada'));
                      onGuardado?.();
                    } catch (e) {
                      setFeedback({ nivel: 'error', texto: e instanceof Error ? e.message : 'No se pudo copiar.' });
                    } finally {
                      setOcupadoUtil(false);
                    }
                  }}
                >
                  📋 Copiar
                </Button>
              </Group>

              <Divider label="Restablecer valores por defecto" labelPosition="left" />
              <Checkbox
                size="xs"
                label="Conservar mis activos en Radar"
                checked={conservarTkReset}
                onChange={(e) => setConservarTkReset(e.currentTarget.checked)}
              />
              <Checkbox
                size="xs"
                label="Confirmo restablecer la configuración a valores de fábrica"
                checked={confirmarReset}
                onChange={(e) => setConfirmarReset(e.currentTarget.checked)}
              />
              <Button
                size="xs"
                color="red"
                variant="light"
                disabled={!confirmarReset || ocupadoUtil}
                loading={ocupadoUtil}
                onClick={async () => {
                  setOcupadoUtil(true);
                  try {
                    const r = await restablecerAjustesApi({ confirmar: true, conservar_tickers: conservarTkReset });
                    setConfirmarReset(false);
                    await cargar();
                    setFeedback({ nivel: 'success', texto: r.mensaje });
                    window.dispatchEvent(new CustomEvent('warren:config-actualizada'));
                    onGuardado?.();
                  } catch (e) {
                    setFeedback({ nivel: 'error', texto: e instanceof Error ? e.message : 'No se pudo restablecer.' });
                  } finally {
                    setOcupadoUtil(false);
                  }
                }}
              >
                ♻️ Restablecer valores por defecto
              </Button>
            </Stack>
          </Accordion.Panel>
        </Accordion.Item>

        <Accordion.Item value="radar">
          <Accordion.Control>📡 Activos en Radar ({tickers.length})</Accordion.Control>
          <Accordion.Panel>
            <Stack gap="xs">
              <Group gap="xs" align="flex-end" wrap="nowrap">
                <TextInput
                  label="Agregar tickers"
                  placeholder="Ej: COIN, PLTR, SMCI"
                  value={textoTickers}
                  onChange={(e) => setTextoTickers(e.currentTarget.value)}
                  onKeyDown={(e) => {
                    if (e.key === 'Enter') void agregarTickers();
                  }}
                  style={{ flex: 1 }}
                />
                <Button onClick={() => void agregarTickers()} loading={validandoTk} aria-label="Validar y agregar ticker(s)">
                  ➕
                </Button>
              </Group>
              {feedbackTk && (
                <Alert color={COLOR_FEEDBACK[feedbackTk.nivel]} variant="light" p="xs">
                  <Text size="xs">{feedbackTk.texto}</Text>
                </Alert>
              )}
              {tickersSinDatos.filter((t) => tickers.includes(t)).length > 0 && (
                <Alert color="yellow" variant="light" p="xs">
                  <Stack gap={4}>
                    <Text size="xs">
                      ⚠️ Sin datos recientes: <b>{tickersSinDatos.filter((t) => tickers.includes(t)).join(', ')}</b>
                    </Text>
                    <Button
                      size="compact-xs"
                      color="yellow"
                      variant="light"
                      onClick={() => {
                        const quitar = tickersSinDatos.filter((t) => tickers.includes(t));
                        const restantes = tickers.filter((t) => !quitar.includes(t));
                        if (restantes.length >= 1) {
                          setBorradosTk((prev) => [...prev, ...quitar]);
                          setC('tickers', restantes);
                        }
                      }}
                    >
                      🧹 Quitar sin datos ({tickersSinDatos.filter((t) => tickers.includes(t)).length})
                    </Button>
                  </Stack>
                </Alert>
              )}
              <Group grow gap="xs">
                <Button
                  size="compact-xs"
                  variant="default"
                  disabled={tickers.length <= 1}
                  onClick={() => setC('tickers', [...tickers].sort())}
                >
                  🔤 A–Z
                </Button>
                <Button
                  size="compact-xs"
                  variant="default"
                  disabled={borradosTk.filter((t) => !tickers.includes(t)).length === 0}
                  onClick={() => {
                    const pendientes = borradosTk.filter((t) => !tickers.includes(t));
                    if (!pendientes.length) return;
                    const ultimo = pendientes[pendientes.length - 1];
                    setBorradosTk((prev) => prev.filter((x) => x !== ultimo));
                    setC('tickers', [...tickers, ultimo]);
                  }}
                >
                  {(() => {
                    const pend = borradosTk.filter((t) => !tickers.includes(t));
                    return pend.length ? `↩️ ${pend[pend.length - 1]}` : '↩️ Deshacer';
                  })()}
                </Button>
              </Group>
              <Group gap={6}>
                {tickers.map((t) => (
                  <Badge
                    key={t}
                    variant="light"
                    color="gray"
                    rightSection={
                      <ActionIcon
                        size="xs"
                        variant="transparent"
                        color="gray"
                        aria-label={`Quitar ${t}`}
                        disabled={tickers.length <= 1}
                        onClick={() => {
                          setBorradosTk((prev) => [...prev.filter((x) => x !== t), t]);
                          setC('tickers', tickers.filter((x) => x !== t));
                        }}
                      >
                        ✕
                      </ActionIcon>
                    }
                  >
                    {t}
                  </Badge>
                ))}
              </Group>
              {err('tickers') && (
                <Text size="xs" c="red">
                  {err('tickers')}
                </Text>
              )}
            </Stack>
          </Accordion.Panel>
        </Accordion.Item>

        <Accordion.Item value="vistas">
          <Accordion.Control>👁️ Vistas</Accordion.Control>
          <Accordion.Panel>
            {abiertos.includes('vistas') ? (
              <SeccionVistas
                vistas={(compartidos.vistas as Record<string, boolean>) ?? {}}
                gestionRiesgoActiva={Boolean(compartidos.gestion_riesgo_activa)}
                contextoMacroActivo={Boolean(macroEdit.contexto_macro_activo ?? true)}
                onCambio={(v) => setC('vistas', v)}
              />
            ) : null}
          </Accordion.Panel>
        </Accordion.Item>

        <Accordion.Item value="riesgo">
          <Accordion.Control>💼 Gestión de Riesgo</Accordion.Control>
          <Accordion.Panel>
            <Stack gap="xs">
              <Campo ayuda="Si está desactivado, la plataforma funciona solo para análisis técnico: no calcula Acciones/Inversión/SL/TP, no cancela señales por capital y deshabilita su vista.">
                <Switch
                  label="Activar gestión de riesgo"
                  checked={Boolean(compartidos.gestion_riesgo_activa)}
                  onChange={(e) => setC('gestion_riesgo_activa', e.currentTarget.checked)}
                />
              </Campo>
              <NumberInput
                label="Capital de Cuenta ($)"
                min={500}
                max={5_000_000}
                step={500}
                thousandSeparator=","
                prefix="$"
                disabled={deshabRiesgo}
                value={capital}
                onChange={(v) => setC('capital', num(v, capital))}
                error={err('capital')}
              />
              <NumberInput
                label="Riesgo Máximo por Operación (%)"
                min={0.1}
                max={15}
                step={0.1}
                decimalScale={2}
                suffix="%"
                disabled={deshabRiesgo}
                value={riesgoPct}
                onChange={(v) => setC('riesgo_pct', num(v, riesgoPct))}
                error={err('riesgo_pct')}
              />
              {!deshabRiesgo && riesgoPct > 2 && (
                <Alert color="yellow" variant="light" p="xs">
                  <Text size="xs">
                    ⚠️ Arriesgar más de 2% por operación puede reducir rápido tu cuenta en una racha negativa.
                  </Text>
                </Alert>
              )}
              <NumberInput
                label="Exposición Máx. por Operación (%)"
                description="Porcentaje máximo de tu efectivo que puedes invertir en una sola operación (10% a 100%)."
                min={10}
                max={100}
                step={5}
                suffix="%"
                disabled={deshabRiesgo}
                value={exposicion}
                onChange={(v) => setC('exposicion_max_pct', num(v, exposicion))}
                error={err('exposicion_max_pct')}
              />
              <Campo ayuda="Calcula cantidades decimales de acciones (2 decimales si ≥ 1 acción, 4 si < 1) para aprovechar al máximo tu riesgo o tope de inversión.">
                <Switch
                  label="Permitir acciones fraccionadas"
                  disabled={deshabRiesgo}
                  checked={Boolean(compartidos.permitir_fraccionadas)}
                  onChange={(e) => setC('permitir_fraccionadas', e.currentTarget.checked)}
                />
              </Campo>
              {!deshabRiesgo ? (
                <Text size="xs" c="dimmed">
                  Riesgo: <b>{formatoUsd((capital * riesgoPct) / 100)}</b> · Objetivo ({ratio.toFixed(1)}x):{' '}
                  <b>{formatoUsd(((capital * riesgoPct) / 100) * ratio)}</b> · Tope/op:{' '}
                  <b>{formatoUsd((capital * exposicion) / 100, 0)}</b>
                </Text>
              ) : null}
              {!deshabRiesgo ? (
                <BloqueCapital
                  capital={capital}
                  invertido={capAbierto.invertido}
                  nAbiertas={capAbierto.n}
                  topeOp={(capital * exposicion) / 100}
                  riesgoMayorQueTope={riesgoPct >= exposicion}
                />
              ) : (
                <Text size="xs" c="dimmed">
                  ⏸️ Gestión de riesgo desactivada (solo análisis técnico).
                </Text>
              )}

              <Divider label="Stop Loss y R:R (propios de cada marco)" labelPosition="left" />
              <SegmentedControl
                size="xs"
                value={marcoStop}
                onChange={setMarcoStop}
                data={MARCOS.map((m) => ({
                  value: m,
                  label: cambiosStop[m] ? `${m} •` : m,
                }))}
                aria-label="Marco del stop"
              />
              <NumberInput
                label={`Ratio Riesgo / Beneficio (R:R) · ${marcoStop}`}
                description="Objetivo en múltiplos de R (0.5 a 10.0 en pasos de 0.5). También fija el +R de la Prob. de Éxito."
                min={0.5}
                max={10}
                step={0.5}
                decimalScale={1}
                fixedDecimalScale
                disabled={deshabRiesgo}
                value={ratio}
                onChange={(v) => setS('ratio_rr', num(v, ratio))}
                error={err('ratio_rr')}
              />
              <Select
                label="Método de Stop Loss"
                data={[...METODOS_SL]}
                value={metodo}
                onChange={(v) => v && setS('metodo_sl', v)}
                allowDeselect={false}
                disabled={deshabRiesgo}
              />
              {vis.multAtr && (
                <NumberInput
                  label="Multiplicador ATR (SL)"
                  min={0.25}
                  max={6}
                  step={0.05}
                  decimalScale={2}
                  disabled={deshabRiesgo}
                  value={num(stopActual.mult_atr_sl, 1.5)}
                  onChange={(v) => setS('mult_atr_sl', num(v, 1.5))}
                  error={err('mult_atr_sl')}
                />
              )}
              {vis.pctFijo && (
                <NumberInput
                  label="Distancia Fija SL (%)"
                  min={0.05}
                  max={10}
                  step={0.05}
                  decimalScale={2}
                  suffix="%"
                  disabled={deshabRiesgo}
                  value={num(stopActual.sl_pct_fijo, 0.5)}
                  onChange={(v) => setS('sl_pct_fijo', num(v, 0.5))}
                  error={err('sl_pct_fijo')}
                />
              )}
              {vis.lookback && (
                <NumberInput
                  label="Velas de Referencia (Lookback)"
                  min={5}
                  max={100}
                  step={1}
                  allowDecimal={false}
                  disabled={deshabRiesgo}
                  value={num(stopActual.lookback_estructura_sl, 20)}
                  onChange={(v) => setS('lookback_estructura_sl', num(v, 20))}
                  error={err('lookback_estructura_sl')}
                />
              )}
              {vis.multRango && (
                <NumberInput
                  label={vis.etiquetaMultRango}
                  min={0.25}
                  max={4}
                  step={0.05}
                  decimalScale={2}
                  disabled={deshabRiesgo}
                  value={num(stopActual.mult_rango_sl, 1)}
                  onChange={(v) => setS('mult_rango_sl', num(v, 1))}
                  error={err('mult_rango_sl')}
                />
              )}
              {vis.piso && (
                <Group gap="xs" align="flex-start" wrap="nowrap">
                  <NumberInput
                    label={stopActual.tipo_piso_sl === '$' ? 'Piso Mínimo SL ($)' : 'Piso Mínimo SL (%)'}
                    description="Piso mínimo aplicado a la distancia del Stop Loss."
                    min={0}
                    max={10000}
                    step={stopActual.tipo_piso_sl === '$' ? 0.1 : 0.05}
                    decimalScale={2}
                    disabled={deshabRiesgo}
                    value={num(stopActual.piso_sl_pct, 0.2)}
                    onChange={(v) => setS('piso_sl_pct', num(v, 0))}
                    error={err('piso_sl_pct')}
                    style={{ flex: 3 }}
                  />
                  <Select
                    label="Tipo"
                    data={['%', '$']}
                    value={String(stopActual.tipo_piso_sl ?? '%')}
                    onChange={(v) => v && setS('tipo_piso_sl', v)}
                    allowDeselect={false}
                    disabled={deshabRiesgo}
                    style={{ flex: 1 }}
                  />
                </Group>
              )}
              <Group gap="xs" align="flex-start" wrap="nowrap">
                <NumberInput
                  label="Delta de Seguridad SL"
                  description="Margen extra sumado a la distancia base del Stop Loss."
                  min={0}
                  max={10000}
                  step={stopActual.tipo_delta_sl === '$' ? 0.1 : 0.05}
                  decimalScale={2}
                  disabled={deshabRiesgo}
                  value={num(stopActual.delta_sl_valor, 0)}
                  onChange={(v) => setS('delta_sl_valor', num(v, 0))}
                  error={err('delta_sl_valor')}
                  style={{ flex: 3 }}
                />
                <Select
                  label="Tipo"
                  data={['%', '$']}
                  value={String(stopActual.tipo_delta_sl ?? '%')}
                  onChange={(v) => v && setS('tipo_delta_sl', v)}
                  allowDeselect={false}
                  disabled={deshabRiesgo}
                  style={{ flex: 1 }}
                />
              </Group>

              <Divider label="🛑 Límite de Pérdida Diaria" labelPosition="left" />
              <Campo ayuda="Muestra un aviso global y exige confirmación antes de registrar nuevas posiciones si alcanzas tu tope de pérdida diaria o racha de pérdidas hoy.">
                <Switch
                  label="Activar freno de pérdida diaria"
                  disabled={deshabRiesgo}
                  checked={Boolean(compartidos.limite_perdida_diaria_activo)}
                  onChange={(e) => setC('limite_perdida_diaria_activo', e.currentTarget.checked)}
                />
              </Campo>
              <Group gap="xs" align="flex-start" wrap="nowrap">
                <NumberInput
                  label="Tope diario de pérdida"
                  min={0.1}
                  max={1_000_000}
                  step={compartidos.limite_perdida_diaria_tipo === '$' ? 50 : 0.5}
                  decimalScale={2}
                  disabled={deshabLimite}
                  value={num(compartidos.limite_perdida_diaria_valor, 2)}
                  onChange={(v) => setC('limite_perdida_diaria_valor', num(v, 2))}
                  error={err('limite_perdida_diaria_valor')}
                  style={{ flex: 3 }}
                />
                <Select
                  label="Unidad"
                  data={['%', '$']}
                  value={String(compartidos.limite_perdida_diaria_tipo ?? '%')}
                  onChange={(v) => v && setC('limite_perdida_diaria_tipo', v)}
                  allowDeselect={false}
                  disabled={deshabLimite}
                  style={{ flex: 1 }}
                />
              </Group>
              <NumberInput
                label="Máx. pérdidas seguidas hoy (0 = sin tope)"
                min={0}
                max={20}
                step={1}
                allowDecimal={false}
                disabled={deshabLimite}
                value={num(compartidos.limite_perdidas_seguidas, 0)}
                onChange={(v) => setC('limite_perdidas_seguidas', num(v, 0))}
                error={err('limite_perdidas_seguidas')}
              />
              <Switch
                label="Incluir PnL flotante de posiciones abiertas"
                disabled={deshabLimite}
                checked={Boolean(compartidos.limite_perdida_incluir_flotante)}
                onChange={(e) => setC('limite_perdida_incluir_flotante', e.currentTarget.checked)}
              />
              {!deshabLimite && (
                <Text size="xs" c="dimmed">
                  Freno diario efectivo:{' '}
                  <b>
                    {formatoUsd(
                      compartidos.limite_perdida_diaria_tipo === '$'
                        ? num(compartidos.limite_perdida_diaria_valor, 2)
                        : (capital * num(compartidos.limite_perdida_diaria_valor, 2)) / 100,
                    )}
                  </b>
                </Text>
              )}
            </Stack>
          </Accordion.Panel>
        </Accordion.Item>

        <Accordion.Item value="macro">
          <Accordion.Control>🌐 Contexto Macro y Eventos</Accordion.Control>
          <Accordion.Panel>
            {abiertos.includes('macro') && macro ? (
              <SeccionMacro
                valores={macroEdit}
                meta={macro}
                onCambio={(parcial) => setMacroEdit((prev) => ({ ...prev, ...parcial }))}
                errores={erroresCampo}
              />
            ) : null}
          </Accordion.Panel>
        </Accordion.Item>

        <Accordion.Item value="avanzados">
          <Accordion.Control>🔧 Ajustes Avanzados</Accordion.Control>
          <Accordion.Panel>
            {errorAvz ? (
              <Alert color="red" variant="light" p="xs">
                <Text size="xs">{errorAvz}</Text>
              </Alert>
            ) : null}
            {avzAbierta ? (
              <SeccionAvanzados
                marco={marcoAvz}
                onMarco={setMarcoAvz}
                marcosConCambios={Object.keys(cambiosAvz)}
                valores={valoresAvz}
                onCambio={setA}
                marcosSuperiores={avzOriginal[marcoAvz]?.marcos_superiores ?? []}
                gestionRiesgo={Boolean(compartidos.gestion_riesgo_activa)}
                errores={erroresCampo}
                cargando={!avzOriginal[marcoAvz] && !errorAvz}
              />
            ) : null}
          </Accordion.Panel>
        </Accordion.Item>

        <Accordion.Item value="notif">
          <Accordion.Control>🔔 Notificaciones</Accordion.Control>
          <Accordion.Panel>
            {errorNtfy ? (
              <Alert color="red" variant="light" p="xs">
                <Text size="xs">{errorNtfy}</Text>
              </Alert>
            ) : null}
            {notifAbierta ? (
              <SeccionNotificaciones
                marco={marcoNtfy}
                onMarco={setMarcoNtfy}
                marcosConCambios={Object.keys(cambiosNtfy)}
                generales={ntfyGenEdit}
                onCambioGeneral={setNtfyGen}
                valoresMarco={valoresNtfyMarco}
                onCambioMarco={setNtfyMarco}
                meta={ntfyOriginal[marcoNtfy] ?? null}
                errores={erroresCampo}
                cargando={!ntfyOriginal[marcoNtfy] && !errorNtfy}
                replayActivo={replayActivo}
              />
            ) : null}
          </Accordion.Panel>
        </Accordion.Item>

        <Accordion.Item value="alertas">
          <Accordion.Control>🎯 Alertas</Accordion.Control>
          <Accordion.Panel>
            {abiertos.includes('alertas') ? (
              <SeccionAlertas
                activasOn={Boolean(compartidos.ntfy_alertas_precio)}
                movilOn={Boolean(compartidos.ntfy_movil_alertas)}
                navegadorOn={Boolean(compartidos.browser_notif_alertas)}
                sonidoAlertasOn={Boolean(compartidos.browser_sonido_alertas ?? true)}
                marcoRef={marcoVigente}
                onCambioInterruptor={(k, v) => setC(k, v)}
                onListaCambiada={() => onGuardado?.()}
              />
            ) : null}
          </Accordion.Panel>
        </Accordion.Item>

        <Accordion.Item value="grabacion">
          <Accordion.Control>📹 Registro de Señales</Accordion.Control>
          <Accordion.Panel>
            {abiertos.includes('grabacion') ? (
              <SeccionGrabacion
                grabarSenales={Boolean(compartidos.grabar_senales)}
                alcanceVivo={String(compartidos.grabar_vivo_alcance ?? 'Todos los activos')}
                tickersVivo={(compartidos.grabar_vivo_tickers as string[]) ?? []}
                direccion={String(compartidos.grabar_direccion ?? 'Ambos')}
                tickersRadar={tickers}
                favoritos={(config.favoritos_ejecucion as string[]) ?? []}
                onCambio={(parcial) => setCompartidos((prev) => ({ ...prev, ...parcial }))}
              />
            ) : null}
          </Accordion.Panel>
        </Accordion.Item>

        <Accordion.Item value="replay">
          <Accordion.Control>⏪ Modo Replay y Retrospectiva</Accordion.Control>
          <Accordion.Panel>
            {abiertos.includes('replay') ? (
              <SeccionReplayRetro
                marcoInicial={marcoVigente}
                tickersRadar={tickers}
                favoritos={(config.favoritos_ejecucion as string[]) ?? []}
                onCambioReplay={() => {
                  void cargar();
                  onGuardado?.();
                }}
              />
            ) : null}
          </Accordion.Panel>
        </Accordion.Item>

        <Accordion.Item value="presets">
          <Accordion.Control>🧩 Presets (Chunckies)</Accordion.Control>
          <Accordion.Panel>
            {abiertos.includes('presets') ? (
              <SeccionPresets
                marcoInicial={marcoVigente}
                onAplicado={() => {
                  void cargar();
                  window.dispatchEvent(new CustomEvent('warren:config-actualizada'));
                  onGuardado?.();
                }}
              />
            ) : null}
          </Accordion.Panel>
        </Accordion.Item>
      </Accordion>

      {(!autoGuardarOn || hayCambios || feedback) && (
        <Paper withBorder p="xs" radius="md" className="pie-ajustes">
          <Stack gap="xs">
            {hayCambios &&
              (autoGuardarOn ? (
                <Text size="xs" c="teal">
                  💾 Guardando cambios automáticamente…
                </Text>
              ) : (
                <AvisoCambiosPendientes detalle={detalleCambios} />
              ))}
            {feedback && (
              <Alert color={COLOR_FEEDBACK[feedback.nivel]} variant="light" p="xs" withCloseButton onClose={() => setFeedback(null)}>
                <Text size="xs">{feedback.texto}</Text>
              </Alert>
            )}
            {!autoGuardarOn && (
              <Stack gap="xs">
                <Button fullWidth disabled={!hayCambios} loading={guardando} onClick={() => void guardar()}>
                  💾 Guardar Configuración
                </Button>
                <Button fullWidth variant="default" disabled={!hayCambios || guardando} onClick={descartar}>
                  ↩️ Descartar cambios
                </Button>
              </Stack>
            )}
          </Stack>
        </Paper>
      )}
    </Stack>
  );
}

/** «💰 Disponible» e «Invertido» con su barra y avisos, igual que la barra lateral de Streamlit. */
function BloqueCapital({
  capital,
  invertido,
  nAbiertas,
  topeOp,
  riesgoMayorQueTope,
}: {
  capital: number;
  invertido: number;
  nAbiertas: number;
  topeOp: number;
  riesgoMayorQueTope: boolean;
}) {
  const cap = Math.max(0, capital);
  const disponible = Math.max(0, cap - invertido);
  const deficit = Math.max(0, invertido - cap);
  const pctInv = cap > 0 ? (invertido / cap) * 100 : 0;
  const pctDisp = cap > 0 ? (disponible / cap) * 100 : 0;
  return (
    <Stack gap={4}>
      <Text size="xs" c="dimmed">
        💰 Disponible: <b>{formatoUsd(disponible)}</b> ({pctDisp.toFixed(1)}%) · Invertido: <b>{formatoUsd(invertido)}</b> ({nAbiertas}{' '}
        pos.)
      </Text>
      <Progress value={Math.min(100, Math.max(0, pctInv))} size="sm" aria-label="Capital invertido" />
      {deficit > 0.01 ? (
        <Alert color="red" variant="light" p="xs">
          <Text size="xs">
            🚨 Capital invertido ({formatoUsd(invertido)}) supera tu Capital de Cuenta ({formatoUsd(cap)}) por {formatoUsd(deficit)}.
          </Text>
        </Alert>
      ) : disponible <= 0.01 && nAbiertas > 0 ? (
        <Alert color="yellow" variant="light" p="xs">
          <Text size="xs">⛔ Sin capital disponible para abrir nuevas operaciones.</Text>
        </Alert>
      ) : disponible < topeOp ? (
        <Text size="xs" c="dimmed">
          Tope efectivo próxima op.: <b>{formatoUsd(disponible)}</b> (limitado por disponible)
        </Text>
      ) : null}
      {riesgoMayorQueTope ? (
        <Alert color="yellow" variant="light" p="xs">
          <Text size="xs">
            ⚠️ Tu riesgo máximo es mayor o igual que tu exposición máxima por operación; el tamaño de la posición quedará limitado
            por el tope de inversión.
          </Text>
        </Alert>
      ) : null}
    </Stack>
  );
}

/** «✏️ Cambios sin guardar» con cada ajuste distinto (máx. 25 líneas), como en la barra lateral de Streamlit. */
function AvisoCambiosPendientes({ detalle }: { detalle: { marcos: { marco: string; lineas: LineaCambio[] }[]; generales: LineaCambio[] } }) {
  let restantes = MAX_LINEAS_CAMBIOS;
  const bloques: { titulo: string; lineas: LineaCambio[]; extra: number }[] = [];
  const agregar = (titulo: string, lineas: LineaCambio[]) => {
    if (!lineas.length) return;
    const visibles = lineas.slice(0, Math.max(restantes, 0));
    restantes -= visibles.length;
    bloques.push({ titulo, lineas: visibles, extra: lineas.length - visibles.length });
  };
  for (const { marco, lineas } of detalle.marcos) agregar(`Propios de ${marco}`, lineas);
  agregar('Generales', detalle.generales);
  return (
    <Alert color="yellow" variant="light" p="xs" aria-label="Cambios sin guardar">
      <Stack gap={4}>
        <Text size="xs" fw={700}>
          ✏️ Cambios sin guardar
        </Text>
        {bloques.map((b) => (
          <div key={b.titulo}>
            <Text size="xs" fw={700}>
              {b.titulo}
            </Text>
            <Box component="ul" m={0} pl="md">
              {b.lineas.map((l, i) => (
                <li key={i}>
                  <Text size="xs" component="span">
                    {l.nombre}: <b>{l.antes}</b> → <b>{l.ahora}</b>
                  </Text>
                </li>
              ))}
              {b.extra > 0 ? (
                <li>
                  <Text size="xs" component="span">
                    … y {b.extra} más
                  </Text>
                </li>
              ) : null}
            </Box>
          </div>
        ))}
        <Text size="xs" fs="italic" c="dimmed">
          Si no guardas, se descartan al recargar la página.
        </Text>
      </Stack>
    </Alert>
  );
}
