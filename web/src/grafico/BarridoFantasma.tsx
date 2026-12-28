import { useEffect, useRef, useState } from 'react';
import { Button, Checkbox, Group, NumberInput, Stack, Switch, Text, Tooltip, UnstyledButton } from '@mantine/core';
import { obtenerBarrido } from '../api/cliente';
import { MARCOS_TEMPORALES, type BarridoResponse, type RangoBarrido, type VelaFantasmaResponse } from '../api/tipos';
import { esListaTextos, usePersistente } from '../util/usePersistente';
import { FranjasMarcos, type EstadoFranja } from './FranjasMarcos';
import { CLAVE_MARCOS_BARRIDO, colaMarcos, posicionEnFranja, zonasDeAcuerdo } from './marcosBarrido';
import { estiloPorProbabilidad, estiloVeredicto } from '../radar/formato';
import { pctProb, totalesPorVeredicto } from './formato';
import { clasePar, decimalesPrecio, pasoPrecio, textoPrecio } from '../util/pares';

const MAX_PASOS = 300;
const SEG_POR_PRECIO = 0.07;
const ALTO = 96;
// Siguiendo el precio en vivo: sin resultado nuevo en este tiempo se avisa, y un barrido sin respuesta se da por perdido.
const AVISO_ATRASO_MS = 30_000;
const MAX_ESPERA_MS = 60_000;
// Si al cerrar una vela Yahoo aún no da la nueva, se vuelve a pedir pasado este tiempo.
const REPETIR_AL_CERRAR_MS = 15_000;
// Hasta cuándo vale el precio en vivo del barrido de la cabecera para los demás marcos.
const PRECIO_COMUN_MS = 20_000;
const puntaje = (n: number | null) => (n === null ? '—' : n.toFixed(1));
const horaDe = () => new Date().toLocaleTimeString('es', { hour: '2-digit', minute: '2-digit', second: '2-digit', hour12: false });

/** Barrer solo cada vez que se lee el «Precio en vivo». */
export interface SeguirVivo {
  /** Interruptor puesto. */
  puesto: boolean;
  /** «Precio en vivo» está marcado. */
  posible: boolean;
  /** Última lectura del precio en vivo (un objeto nuevo en cada una); null si no la hay. */
  vivo: VelaFantasmaResponse | null;
  onCambiar: (puesto: boolean) => void;
}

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
  /** null si ahora no puede haber precio en vivo. */
  seguir?: SeguirVivo | null;
  /** Cambia con cada cambio de ajustes: lo barrido con otros ya no vale. */
  ajustes?: number;
}

/** 📏 Prueba de una vez todos los cierres de un rango y enseña dónde cambian el veredicto y la confluencia.
 * Barre al abrirse, con el mismo rango automático que las tablas del Radar (centrado en el precio actual y casi sin
 * dejar nada fuera), y lo sigue usando en cada «Barrer» hasta que escribas tú algún número; «↻ Automático» vuelve a él.
 * Con «Seguir el precio en vivo» barre solo en cada lectura, con el rango automático de ese momento; sin él, los campos se
 * ponen al día con el precio pero solo se barre al pulsar. */
export function BarridoFantasma({ ticker, marco, sugerido, automatico, vela, precio, onElegir, onRango, seguir = null, ajustes = 0 }: Props) {
  const usd = (n: number) => (clasePar(ticker) ? textoPrecio(n, ticker) : `$${n.toFixed(2)}`);
  // Lo mínimo que se mueve su precio: un centavo en la bolsa.
  const minimo = pasoPrecio(precio, ticker);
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
  const enCampoRef = useRef(false);
  const marcarEnCampo = (si: boolean) => {
    enCampoRef.current = si;
    setEnCampo(si);
  };
  const vivo = seguir?.vivo ?? null;
  const siguiendo = Boolean(seguir?.puesto && seguir.posible && vivo);
  const [res, setRes] = useState<(BarridoResponse & { hora: string; ts: number; ajustes: number }) | null>(null);
  // Los últimos intentos de ponerlo al día fallaron o tardan demasiado.
  const [atrasado, setAtrasado] = useState(false);
  const [cargando, setCargando] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const ctrlRef = useRef<AbortController | null>(null);
  /** Cuándo empezó el barrido en marcha; 0 = ninguno. */
  const ocupadoRef = useRef(0);
  // Si llega un barrido nuevo a mitad de un clic, vale el precio que se pulsó.
  const pulsadoRef = useRef<number | null>(null);
  // 👁️ Los otros marcos marcados: solo vista, cada uno con su rango automático.
  const [marcados, setMarcados] = usePersistente<string[]>(CLAVE_MARCOS_BARRIDO, [], esListaTextos);
  const otros = colaMarcos(marco, marcados);
  const [franjas, setFranjas] = useState<Record<string, EstadoFranja>>({});
  const ctrlOtrosRef = useRef<Record<string, AbortController>>({});
  const [cursor, setCursor] = useState<number | null>(null);
  // Reloj para saber qué franjas son de una vela que ya cerró (cada 5 s, como sus avisos).
  const [reloj, setReloj] = useState(() => Date.now() / 1000);
  // Cuándo se pidió por última vez cada marco al cerrar su vela: si Yahoo aún da la vela de antes, no se insiste cada 5 s.
  const pedidoAlCerrarRef = useRef<Record<string, number>>({});
  useEffect(() => {
    const t = window.setInterval(() => setReloj(Date.now() / 1000), 5000);
    return () => window.clearInterval(t);
  }, []);
  const cortarOtros = (lista?: string[]) => {
    for (const m of lista ?? Object.keys(ctrlOtrosRef.current)) {
      ctrlOtrosRef.current[m]?.abort();
      delete ctrlOtrosRef.current[m];
    }
  };
  useEffect(
    () => () => {
      ctrlRef.current?.abort();
      cortarOtros();
    },
    [],
  );

  /** El precio en vivo del último barrido de la cabecera, si es de hace poco: todos los marcos parten de él. */
  const resRef = useRef(res);
  resRef.current = res;
  const precioReciente = () => {
    const r = resRef.current;
    return r?.disponible && r.precio_actual && Date.now() - r.ts < PRECIO_COMUN_MS ? r.precio_actual : null;
  };

  /** Barre esos marcos a la vez, cada uno en un proceso auxiliar; cada franja sale en cuanto llega. Se envían del más
   * pequeño al más grande, así que suelen llegar en ese orden. */
  const barrerOtros = async (lista: string[], precio: number | null = precioReciente()) => {
    if (!lista.length) return;
    cortarOtros(lista);
    setFranjas((prev) => {
      const sig = { ...prev };
      for (const m of lista) sig[m] = { ...prev[m], estado: prev[m]?.res ? 'calculando' : 'cola' };
      return sig;
    });
    await Promise.allSettled(
      lista.map(async (m) => {
        const ctrl = new AbortController();
        ctrlOtrosRef.current[m] = ctrl;
        setFranjas((prev) => ({ ...prev, [m]: { ...prev[m], estado: 'calculando' } }));
        try {
          const r = await obtenerBarrido(ticker, m, null, ctrl.signal, true, precio);
          if (ctrl.signal.aborted) return;
          setFranjas((prev) => ({ ...prev, [m]: { estado: 'listo', res: { ...r, ajustes, hora: horaDe() } } }));
        } catch (e) {
          if ((e as Error).name === 'AbortError' || ctrl.signal.aborted) return;
          setFranjas((prev) => ({ ...prev, [m]: { ...prev[m], estado: 'error', error: e instanceof Error ? e.message : `No se pudo barrer ${m}.` } }));
        } finally {
          if (ctrlOtrosRef.current[m] === ctrl) delete ctrlOtrosRef.current[m];
        }
      }),
    );
  };

  const alternarMarco = (m: string, si: boolean) => {
    // El de la cabecera también se guarda: al pasar a otro marco, este se queda marcado como solo vista.
    const nuevos = MARCOS_TEMPORALES.filter((x) => x === marco || (x === m ? si : marcados.includes(x)));
    setMarcados(nuevos);
    if (si) {
      // El de la cabecera ya está (o se está barriendo): solo falta el nuevo.
      void barrerOtros([m]);
    } else {
      cortarOtros([m]);
      setFranjas((prev) => {
        const sig = { ...prev };
        delete sig[m];
        return sig;
      });
    }
  };

  const numeros = typeof desde === 'number' && typeof hasta === 'number' && typeof paso === 'number' ? { desde, hasta, paso } : null;
  const pasos = numeros && numeros.paso > 0 ? Math.floor((numeros.hasta - numeros.desde) / numeros.paso + 1e-6) : 0;
  // «Hasta» siempre se prueba, aunque el paso no caiga justo en él.
  const cuantos = numeros ? pasos + 1 + (numeros.hasta - (numeros.desde + pasos * numeros.paso) >= minimo / 2 ? 1 : 0) : 0;
  const problema = !numeros
    ? 'Escribe los tres números.'
    : numeros.desde <= 0 || numeros.hasta <= numeros.desde
      ? '«Hasta» debe ser mayor que «Desde».'
      : numeros.paso < minimo * (1 - 1e-9)
        ? `El paso mínimo es ${usd(minimo)}.`
        : pasos > MAX_PASOS
          ? `Son ${cuantos} precios y el máximo es ${MAX_PASOS}: sube el paso o acorta el rango.`
          : null;

  const valido = problema === null;
  useEffect(() => {
    if (valido && typeof desde === 'number' && typeof hasta === 'number') onRango({ desde, hasta });
  }, [valido, desde, hasta, onRango]);
  useEffect(() => () => onRango(null), [onRango]);

  /** `solo`: lo lanza el precio en vivo. No parpadea nada y, si falla, se queda lo que había hasta la siguiente lectura. */
  const barrer = async (auto = !aMano, solo = false) => {
    if (!auto && (!numeros || problema)) return;
    if (auto) marcarAMano(false);
    ctrlRef.current?.abort();
    // Lo que quedaba de la ronda anterior ya no vale: se empieza otra vez por el marco de la cabecera.
    cortarOtros();
    const ctrl = new AbortController();
    ctrlRef.current = ctrl;
    ocupadoRef.current = Date.now();
    setCargando(!solo);
    if (!solo) setError(null);
    try {
      const r = await obtenerBarrido(ticker, marco, auto ? null : numeros, ctrl.signal);
      if (ctrl.signal.aborted || (solo && (aManoRef.current || enCampoRef.current))) return;
      setAtrasado(solo && !r.disponible);
      if (solo && !r.disponible) return;
      setError(null);
      // Si escribiste algo mientras barría, se respeta.
      if (auto && !aManoRef.current && r.puntos.length) {
        setDesde(r.puntos[0].precio);
        setHasta(r.puntos[r.puntos.length - 1].precio);
        if (r.paso !== null) setPaso(r.paso);
      }
      setRes({ ...r, ts: Date.now(), ajustes, hora: horaDe() });
      // Primero el de la cabecera, solo; después los demás marcados, todos a la vez. La siguiente lectura del precio en
      // vivo espera a que termine la ronda.
      if (r.disponible && otros.length) {
        setCargando(false);
        // Con el mismo precio en vivo que acaba de usar la cabecera; cada uno, con su rango.
        await barrerOtros(otros, r.precio_actual ?? null);
      }
    } catch (e) {
      if ((e as Error).name === 'AbortError' || ctrl.signal.aborted) return;
      if (solo) setAtrasado(true);
      else setError(e instanceof Error ? e.message : 'No se pudo calcular el barrido.');
    } finally {
      if (ctrlRef.current === ctrl) {
        ocupadoRef.current = 0;
        setCargando(false);
      }
    }
  };

  useEffect(() => {
    void barrer();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // En cada lectura del precio en vivo. Si aún está barriendo, se salta esa y se hace en la siguiente.
  useEffect(() => {
    if (!siguiendo || aManoRef.current || enCampoRef.current) return;
    if (res && Date.now() - res.ts > AVISO_ATRASO_MS && ocupadoRef.current && Date.now() - ocupadoRef.current > AVISO_ATRASO_MS) setAtrasado(true);
    if (!ocupadoRef.current || Date.now() - ocupadoRef.current > MAX_ESPERA_MS) void barrer(true, true);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [siguiendo, vivo]);

  // 🕯️ Al cerrar la vela de la cabecera se vuelve a barrer solo, con la vela nueva y el precio en vivo (salvo con un rango
  // escrito a mano o el cursor en un campo: entonces lo dice y esperas tú).
  useEffect(() => {
    if (!res?.disponible || res.time === vela || aManoRef.current || enCampoRef.current) return;
    if ((res.time ?? 0) > (vela ?? 0)) return;
    const antes = pedidoAlCerrarRef.current[marco] ?? 0;
    if (Date.now() - antes < REPETIR_AL_CERRAR_MS) return;
    pedidoAlCerrarRef.current[marco] = Date.now();
    if (!ocupadoRef.current || Date.now() - ocupadoRef.current > MAX_ESPERA_MS) void barrer(true, true);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [vela, res?.time, reloj]);

  // 🕯️ Lo mismo con los otros marcos: el que tenga la vela cerrada se vuelve a barrer solo (si la cabecera está barriendo,
  // ya los barrerá al terminar).
  useEffect(() => {
    if (ocupadoRef.current) return;
    const ahora = Date.now();
    const cerrados = otros.filter((m) => {
      const f = franjas[m];
      const r = f?.res;
      if (f?.estado !== 'listo' || typeof r?.cierra_en !== 'number' || reloj < r.cierra_en) return false;
      return ahora - (pedidoAlCerrarRef.current[m] ?? 0) >= REPETIR_AL_CERRAR_MS;
    });
    if (!cerrados.length) return;
    for (const m of cerrados) pedidoAlCerrarRef.current[m] = ahora;
    void barrerOtros(cerrados);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [reloj]);

  // Con ajustes nuevos, el que estuviera en marcha ya no vale.
  const ajustesRef = useRef(ajustes);
  useEffect(() => {
    if (ajustesRef.current === ajustes) return;
    ajustesRef.current = ajustes;
    if (siguiendo && !aManoRef.current && !enCampoRef.current) void barrer(true, true);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [ajustes]);

  useEffect(() => {
    // Siguiendo el precio en vivo, los campos son los del último barrido.
    if (!automatico || aMano || enCampo || cargando || siguiendo) return;
    setDesde(automatico.desde);
    setHasta(automatico.hasta);
    setPaso(automatico.paso);
    // Al cambiar el rango o al soltar el campo; al terminar de barrer se queda el recién barrido.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [automatico?.desde, automatico?.hasta, automatico?.paso, aMano, enCampo, siguiendo]);

  const puntos = res?.disponible ? res.puntos : [];
  const totales = res?.disponible ? totalesPorVeredicto(res.tramos) : [];
  const marcaCursor = posicionEnFranja(puntos, cursor);
  // ✅ Dónde coinciden todos los marcos marcados (el de la cabecera y los otros ya barridos con estos ajustes).
  // Las de una vela que ya cerró tampoco cuentan (lo dice su franja).
  const segundos = reloj;
  const conRes = otros.filter((m) => {
    const r = franjas[m]?.res;
    return r?.disponible && r.ajustes === ajustes && !(typeof r.cierra_en === 'number' && segundos >= r.cierra_en);
  });
  const faltan = otros.filter((m) => !conRes.includes(m) && !(franjas[m]?.res && !franjas[m]!.res!.disponible) && franjas[m]?.estado !== 'error');
  const zonas = res?.disponible && conRes.length ? zonasDeAcuerdo([res, ...conRes.map((m) => franjas[m]!.res!)]) : [];
  // El barrido que sigue el precio puede ver la vela nueva antes que la fantasma.
  const otraVela = puntos.length > 0 && res!.time !== vela && !(siguiendo && (res!.time ?? 0) > (vela ?? 0));
  const otrosAjustes = puntos.length > 0 && res!.ajustes !== ajustes;
  // Solo cuenta mientras se sigue el precio: con un rango tuyo, o sin seguirlo, no se está intentando.
  const sinPonerAlDia = atrasado && siguiendo && !aMano && !enCampo;
  const vieja = otraVela || otrosAjustes || sinPonerAlDia;
  const seArregla = seguir?.puesto && seguir.posible && !aMano ? 'se actualiza solo' : 'vuelve a barrer';
  const cercano = puntos.reduce((m, p, i) => (Math.abs(p.precio - precio) < Math.abs(puntos[m].precio - precio) ? i : m), 0);
  const dentro = puntos.length > 0 && precio >= puntos[0].precio - minimo / 2 && precio <= puntos[puntos.length - 1].precio + minimo / 2;
  const campo = (etiqueta: string, valor: number | string, poner: (v: number | string) => void) => (
    <NumberInput
      size="xs"
      w={96}
      hideControls
      decimalScale={clasePar(ticker) ? decimalesPrecio(precio, ticker) : 2}
      min={minimo}
      prefix={usd(1).startsWith('$') ? '$' : undefined}
      label={etiqueta}
      aria-label={`${etiqueta} (barrido)`}
      value={valor}
      onChange={(v) => {
        if (v === valor) return;
        marcarAMano(true);
        poner(v);
      }}
      onFocus={() => marcarEnCampo(true)}
      onBlur={() => marcarEnCampo(false)}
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
          {!siguiendo ? '' : aMano ? ' · en pausa: el rango es tuyo' : enCampo ? ' · en pausa mientras estás en el campo' : ''}
        </Text>
        {seguir ? (
          <Tooltip
            label={
              seguir.posible
                ? 'Vuelve a barrer solo cada vez que llega un precio nuevo (unos 13 s), con el rango automático de ese momento. Si escribes tu propio rango, se pausa hasta que pulses «↻ Automático».'
                : 'Marca «Precio en vivo», arriba, para que el barrido se actualice solo.'
            }
            multiline
            w={280}
            withArrow
            openDelay={300}
          >
            <div style={{ marginLeft: 'auto', paddingBottom: 6 }}>
              <Switch
                size="xs"
                color="violet"
                label="Seguir el precio en vivo"
                disabled={!seguir.posible}
                checked={seguir.puesto && seguir.posible}
                onChange={(e) => {
                  const si = e.currentTarget.checked;
                  if (si) marcarAMano(false);
                  seguir.onCambiar(si);
                }}
              />
            </div>
          </Tooltip>
        ) : null}
      </Group>
      <Group gap="xs" wrap="wrap" aria-label="Marcos del barrido">
        <Tooltip
          label="Marca otros marcos para ver su barrido debajo, cada uno con su propio rango automático. Solo se pueden mirar: para cambiar uno, pasa a ese marco. Primero se barre el de la cabecera y luego los demás a la vez."
          multiline
          w={300}
          withArrow
          openDelay={250}
        >
          <Text size="xs" c="dimmed" tabIndex={0} style={{ cursor: 'help' }}>
            Marcos:
          </Text>
        </Tooltip>
        {MARCOS_TEMPORALES.map((m) => (
          <Checkbox
            key={m}
            size="xs"
            color="violet"
            label={m}
            aria-label={`Barrer también ${m}`}
            checked={m === marco || marcados.includes(m)}
            disabled={m === marco}
            title={m === marco ? 'El marco de la cabecera: el único que se puede editar' : undefined}
            onChange={(e) => alternarMarco(m, e.currentTarget.checked)}
          />
        ))}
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
          {totales.length ? (
            <Group gap={6} wrap="wrap" aria-label="Probabilidad total por veredicto" style={{ opacity: vieja ? 0.45 : 1 }}>
              <Text size="xs" c="dimmed">🎲 En total:</Text>
              {totales.map((t) => (
                <span key={t.veredicto} style={{ ...estiloPorProbabilidad(t.veredicto, t.prob), padding: '2px 8px', borderRadius: 4, fontSize: 12 }}>
                  {t.veredicto} · {pctProb(t.prob)}
                </span>
              ))}
            </Group>
          ) : null}
          {!vieja && res!.aviso_salto ? (
            <Text size="xs" c="orange" aria-label="Aviso de salto con la bolsa cerrada">
              {res!.aviso_salto}
            </Text>
          ) : null}
          {!vieja && typeof res!.prob_fuera === 'number' && typeof res!.precio_actual === 'number' ? (
            <Text size="xs" c="dimmed">
              🎲 Probabilidad de que la vela cierre ahí desde {usd(res!.precio_actual)}, según lo que se suelen mover tus activos en el tiempo que le queda. No
              adivina la dirección ni si la operación ganará.
            </Text>
          ) : null}
          <div style={{ position: 'relative', display: 'flex', gap: puntos.length > 80 ? 0 : 1, height: ALTO, opacity: vieja ? 0.45 : 1 }} onMouseLeave={() => setCursor(null)}>
            <div style={{ position: 'absolute', left: 0, right: 0, top: '50%', borderTop: '1px solid rgba(148,163,184,0.5)' }} />
            {puntos.map((p, i) => {
              const c = Math.max(-10, Math.min(10, p.confluencia ?? 0));
              const alto = Math.max(1.5, Math.abs(c) * 5);
              const aqui = dentro && i === cercano;
              return (
                <Tooltip
                  // Por posición: al llegar otro barrido, el globo sigue abierto y se pone al día.
                  key={i}
                  withArrow
                  label={`${usd(p.precio)} · ${p.veredicto} · confluencia ${puntaje(p.confluencia)}${p.falta_confirmar ? ' · pide confirmarse con otra vela' : ''}`}
                >
                  <UnstyledButton
                    aria-label={`Poner la vela fantasma en ${usd(p.precio)}`}
                    onMouseEnter={() => setCursor(p.precio)}
                    onPointerDown={() => {
                      pulsadoRef.current = p.precio;
                    }}
                    onPointerLeave={() => {
                      pulsadoRef.current = null;
                    }}
                    onClick={() => {
                      onElegir(pulsadoRef.current ?? p.precio);
                      pulsadoRef.current = null;
                    }}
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
            {otros.length && marcaCursor !== null ? (
              <div style={{ position: 'absolute', left: `${marcaCursor * 100}%`, top: 0, bottom: 0, borderLeft: '1px dashed #a78bfa', pointerEvents: 'none' }} />
            ) : null}
          </div>
          <Group justify="space-between" gap="xs">
            <Text size="xs" c="dimmed">{usd(puntos[0].precio)}</Text>
            <Text size="xs" c={vieja ? 'orange' : 'dimmed'}>
              {otraVela
                ? `Es de la vela ${res!.horario}, que ya cerró: ${aMano || enCampo ? 'vuelve a barrer (con tu rango no se hace solo)' : 'se barre sola la nueva con el precio en vivo'}.`
                : otrosAjustes
                  ? `Cambiaron los ajustes o los datos: ${seArregla}.`
                  : sinPonerAlDia
                    ? `No se pudo actualizar: es de las ${res!.hora}. Se reintenta solo.`
                    : `Altura = confluencia (−10 a +10) · calculado a las ${res!.hora}; cambia mientras avanza la vela.`}
            </Text>
            <Text size="xs" c="dimmed">{usd(puntos[puntos.length - 1].precio)}</Text>
          </Group>
        </>
      ) : null}
      <FranjasMarcos
        ticker={ticker}
        // «↗ Ir a…»: el marco que deja la cabecera sigue marcado, ahora como solo vista.
        antesDeIr={() => setMarcados(MARCOS_TEMPORALES.filter((x) => x === marco || marcados.includes(x)))}
        marcos={otros}
        seArregla={seArregla} franjas={franjas} cursor={cursor} onCursor={setCursor} usd={usd} ajustes={ajustes} />
      {res?.disponible && otros.length ? (
        <Text size="xs" c={zonas.length ? 'teal' : 'dimmed'} aria-label="Zona de acuerdo">
          {zonas.length
            ? zonas.map((z) => `✅ Coinciden en ${z.direccion} de ${usd(z.desde)} a ${usd(z.hasta)}`).join(' · ') + ` (${[marco, ...conRes].join(', ')})`
            : conRes.length
              ? `Ningún precio en el que ${[marco, ...conRes].join(', ')} den a la vez COMPRA o VENTA dentro de sus rangos.`
              : ''}
          {faltan.length ? `${zonas.length || conRes.length ? ' · ' : ''}⏳ falta ${faltan.join(', ')}` : ''}
        </Text>
      ) : null}
    </Stack>
  );
}
