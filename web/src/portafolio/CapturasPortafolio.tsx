import { memo, useCallback, useEffect, useRef, useState } from 'react';
import { Accordion, ActionIcon, Alert, Badge, Button, Group, Loader, Pagination, Stack, Text, Tooltip } from '@mantine/core';
import { cambiarPartesPortafolio, enlazarPosicionPortafolio, obtenerCapturasPortafolio, obtenerComoVa, obtenerPortafolioAhora, volverAComprarPortafolio } from '../api/cliente';
import type { CapturaPortafolio, CapturasPortafolioResponse, ComoVa, GestionPortafolio, MesesReparto, PortafolioResponse, PosicionEnlazable } from '../api/tipos';
import { TablaRadar } from '../radar/TablaRadar';
import { usePagina } from '../util/usePagina';
import { esListaTextos, usePersistente } from '../util/usePersistente';
import { AvisosPortafolio } from './AvisosPortafolio';
import { BorrarPortafolio } from './BorrarPortafolio';
import { esVenta, filasDeAhora, riesgoDesigual } from './ahora';
import { textoCantidades } from './cantidades';
import { columnasCriterios, criterioDe } from './criterios';
import { COLS_GESTION, columnasPortafolio, fmtDinero, sinDireccionUnica } from './formato';
import { avisarPosicionesCambiadas, EVENTO_POSICIONES_CAMBIADAS } from '../basico/recargaSenales';
import { DelReparto, Rentabilidad, ResumenComoVa } from './LineaComoVa';
import { CapitalPortafolio } from './CapitalPortafolio';
import { CosteEsperar, EntradaActivo, EstrategiaEntrada } from './EstrategiaEntrada';
import { CerrarPortafolio } from './CerrarPortafolio';
import { columnaPartes } from './columnaPartes';
import { NombrePortafolio } from './NombrePortafolio';
import { nombreObjetivo, textoParametros } from './optimizar';
import { lasMismas, partesDeCaptura, tickersConPeso } from './partes';
import { RegistrarCompras } from './RegistrarCompras';
import { ResultadoOptimizacion } from './ResultadoOptimizacion';
import { cuantasTexto } from '../util/pares';

const POR_PAGINA = 10;
const COLS_CAPTURA = [
  'Ticker', 'Sector', 'Dirección', 'Precio', 'Precio al capturar', ...COLS_GESTION, 'Peso del riesgo',
];

/** De cuándo es lo que se ve en una captura. */
function fueraDelRadar(c: CapturaPortafolio, ahora: PortafolioResponse): string[] {
  const estan = new Set(ahora.filas.map((f) => String(f.Ticker)));
  return c.filas.map((f) => String(f.Ticker)).filter((t) => !estan.has(t));
}

function origenDatos(c: CapturaPortafolio, ahora: PortafolioResponse | null): string {
  if (c.cerrado) return 'Todo es del momento en que lo guardaste.';
  if (!ahora) return 'Todo es del momento en que lo guardaste: ahora mismo no hay datos al día.';
  const faltan = fueraDelRadar(c, ahora);
  const salvo = faltan.length ? `, salvo ${faltan.join(', ')}, que ya no ${faltan.length === 1 ? 'está' : 'están'} en tu radar` : '';
  return `Precios${c.optimizacion ? '' : ' y Gestión de Riesgo'} de ahora en ${c.marco}${salvo}.`;
}

/** Solo en los que se guardaron sin reparto: los demás trabajan con su propio capital. */
function LineaGestion({ g }: { g: GestionPortafolio }) {
  const pct = (v: number | null) => (v === null ? '-' : `${Number(v.toFixed(2))}%`);
  const datos = [
    ['Capital', fmtDinero(g.capital)],
    ['Riesgo por operación', pct(g.riesgo_pct)],
    ['Objetivo', g.ratio_rr === null ? '-' : `+${g.ratio_rr}R`],
    ['Riesgo total', `${fmtDinero(g.riesgo_total)} (${pct(g.riesgo_pct_cuenta)} de la cuenta)`],
    ['Capital necesario', fmtDinero(g.inversion_total)],
  ];
  return (
    <Text size="sm">
      💼{' '}
      {datos.map(([titulo, valor], i) => (
        <span key={titulo}>
          {i ? ' · ' : ''}
          {titulo}: <b>{valor}</b>
        </span>
      ))}
    </Text>
  );
}

const etiquetaPosicion = (p: PosicionEnlazable) => `${p.ticker} · ${cuantasTexto(p.acciones, p.ticker)}`;

/** ➕ Tus posiciones abiertas de estos activos que no son de este portafolio, para añadirlas con una pulsación. */
function Enlaces({ posiciones, enlazar }: { posiciones: PosicionEnlazable[]; enlazar: (p: PosicionEnlazable) => Promise<void> }) {
  const [enviando, setEnviando] = useState<string | null>(null);
  const pulsar = async (p: PosicionEnlazable) => {
    setEnviando(p.id);
    await enlazar(p);
    setEnviando(null);
  };
  const otras = posiciones.filter((p) => !p.suya);
  if (!otras.length) return null;
  return (
    <Group gap={6}>
      <Text size="sm">➕ Otras posiciones tuyas de estos activos, sin contar aquí:</Text>
      {otras.map((p) => (
        <Tooltip key={p.id} label="No cuenta en este portafolio. Pulsa para añadirla a él." multiline w={260} withArrow openDelay={300}>
          <Button size="compact-xs" radius="xl" variant="default" loading={enviando === p.id} disabled={enviando !== null && enviando !== p.id} onClick={() => void pulsar(p)}>
            {etiquetaPosicion(p)}
          </Button>
        </Tooltip>
      ))}
    </Group>
  );
}

export function Captura({
  c,
  meses,
  refresco,
  va,
  gestionActiva,
  cambios,
  onCambio,
}: {
  c: CapturaPortafolio;
  /** 🔔 La campana de uno cerrado; la de los demás viene con los datos de ahora. */
  meses?: MesesReparto | null;
  refresco: unknown;
  va: ComoVa | undefined;
  /** Sube cada vez que cambia alguna posición. */
  cambios: number;
  gestionActiva: boolean;
  /** Cambió algo de lo guardado. */
  onCambio: () => Promise<void>;
}) {
  // undefined = aún no se sabe; null = no hay datos de ahora.
  const [deAhora, setAhora] = useState<PortafolioResponse | null | undefined>(undefined);
  // 🏁 Uno cerrado ya no sigue a los precios ni propone nada.
  const cerrado = Boolean(c.cerrado);
  const ahora = cerrado ? null : deAhora;
  useEffect(() => {
    if (c.cerrado) return;
    const ctrl = new AbortController();
    const de = (venta: boolean) => c.filas.filter((f) => esVenta(f) === venta).map((f) => String(f.Ticker));
    obtenerPortafolioAhora(c.marco, de(false), de(true), c.id, ctrl.signal)
      .then((r) => {
        if (!ctrl.signal.aborted) setAhora((r.disponible && r.filas.length) || r.posiciones?.length ? r : null);
      })
      // Si falla, se queda lo último que se supo; la primera vez, lo de la captura.
      .catch(() => {
        if (!ctrl.signal.aborted) setAhora((v) => v ?? null);
      });
    return () => ctrl.abort();
  }, [c, refresco, cambios]);
  const [hecho, setHecho] = useState<string | null>(null);
  // Lo que se veía al registrar: hasta que llegue lo nuevo, lo que propone comprar ya está comprado.
  const [registrado, setRegistrado] = useState<PortafolioResponse | null>(null);
  const [noEnlazada, setNoEnlazada] = useState<string | null>(null);
  const enlazar = async (p: PosicionEnlazable) => {
    setNoEnlazada(null);
    try {
      await enlazarPosicionPortafolio(c.id, p.id, true);
    } catch (e) {
      setNoEnlazada(e instanceof Error ? e.message : 'No se pudo añadir.');
    }
    avisarPosicionesCambiadas();
  };
  const [error, setError] = useState<string | null>(null);
  const [poniendo, setPoniendo] = useState(false);
  const cambiar = async (pedir: () => Promise<unknown>) => {
    setError(null);
    setPoniendo(true);
    try {
      await pedir();
      await onCambio();
    } catch (e) {
      setError(e instanceof Error ? e.message : 'No se pudo cambiar.');
    }
    setPoniendo(false);
  };

  if (ahora === undefined) return <Loader size="xs" />;
  const optimo = c.optimizacion?.resultado;
  // Sin el suyo solo están los primeros, que se guardaron sin decir el capital.
  const capital = c.capital ?? ahora?.capital ?? null;
  // Lo que ganaron o perdieron sus ventas también es dinero suyo.
  const ganado = cerrado ? 0 : (ahora?.ganado ?? 0);
  const dinero = capital === null ? null : Math.max(0, capital + ganado);
  const partes = c.optimizacion ? partesDeCaptura(c.optimizacion) : 1;
  const dentro = tickersConPeso(optimo?.filas ?? []);
  // ⏳ Solo las compras esperan a la siguiente parte: las ventas en corto no.
  const compran = tickersConPeso((optimo?.filas ?? []).filter((f) => String(f.Dirección ?? 'Compra') !== 'Venta'));
  const mismas = lasMismas(partes, dentro);
  // Con datos de ahora, la tabla del reparto ya lo lleva todo; en uno cerrado ya no hay nada más que mirar de sus activos.
  const enReparto = Boolean(optimo && (ahora || cerrado));
  const gestion = gestionActiva ? (ahora?.gestion ?? c.gestion) : null;
  const filas = ahora ? filasDeAhora(c.filas, ahora) : c.filas;
  const criterios = (c.criterio ?? '').split(',').filter((k) => criterioDe(k));
  const ids = [...COLS_CAPTURA.slice(0, 2), ...columnasCriterios(criterios), ...COLS_CAPTURA.slice(2)];
  // Con reparto, el precio y la gestión de cada activo no se enseñan: solo en las que se guardaron sin él.
  const columnas = ids.filter((k) => filas.some((f) => k in f) && (optimo ? !k.startsWith('Precio') && !COLS_GESTION.includes(k) : gestion || !COLS_GESTION.includes(k)));
  return (
    <Stack gap="xs">
      {c.optimizacion && optimo ? (
        <>
          <Text size="sm">
            Cómo se calculó: <b>{nombreObjetivo(c.optimizacion.params.objetivo)}</b> · {textoParametros(c.optimizacion.params)}
            {mismas === 1 ? '' : mismas ? ` · Entrar en ${mismas} partes` : ' · Entrar por partes'}
          </Text>
          <Group gap="4px 32px">
            <CapitalPortafolio id={c.id} capital={capital} ganado={ganado} invertido={(ahora?.posiciones ?? []).reduce((s, p) => s + (p.suya ? (p.coste ?? 0) : 0), 0)} fijo={cerrado} onCambio={onCambio} />
            <Rentabilidad va={va} cerrado={cerrado} />
            {ahora ? <EstrategiaEntrada id={c.id} estrategia={ahora.estrategia} fijo={cerrado} onCambio={onCambio} /> : null}
            <CosteEsperar c={ahora?.coste_espera} />
          </Group>
          <DelReparto va={va} objetivo={c.optimizacion.params.objetivo} />
          <Enlaces posiciones={ahora?.posiciones ?? []} enlazar={enlazar} />
          {noEnlazada ? (
            <Alert color="red" variant="light" p="xs" withCloseButton closeButtonLabel="Cerrar" onClose={() => setNoEnlazada(null)}>
              {noEnlazada}
            </Alert>
          ) : null}
          {hecho ? (
            <Alert color="green" variant="light" p="xs" withCloseButton closeButtonLabel="Cerrar" onClose={() => setHecho(null)}>
              {hecho}
            </Alert>
          ) : null}
          {c.optimizacion.params.objetivo === 'mismo_riesgo' && ahora && riesgoDesigual(optimo, ahora) ? (
            <Alert color="yellow" variant="light" p="xs">
              <Text size="sm">Los Stops han cambiado desde que lo guardaste: con estos pesos ya no pierdes lo mismo en cada activo.</Text>
            </Alert>
          ) : null}
          {/* Sin los datos del criterio con el que se eligieron: todos los guardados llevan las mismas columnas. */}
          <ResultadoOptimizacion id={c.id} r={optimo} ahora={ahora} meses={cerrado ? meses : ahora?.meses} cerrado={cerrado} capital={dinero} activos={{ filas, criterios: [] }} seguimiento={(compras, suyo, solo, cerrarSolo) => cerrado ? null : <RegistrarCompras id={c.id} compras={compras} suyo={suyo} solo={solo} cerrarSolo={cerrarSolo} libre={ahora?.gestion_riesgo_activa ? (ahora.capital_libre ?? null) : null} conGestion={Boolean(ahora?.gestion_riesgo_activa)} fraccionadas={Boolean(ahora?.fraccionadas)} bolsa={ahora?.bolsa} alDia={!ahora || registrado !== ahora} onHecho={(t) => { setHecho(t); setRegistrado(ahora); avisarPosicionesCambiadas(); window.dispatchEvent(new CustomEvent('warren:config-actualizada')); }} />} partes={partes} columna={ahora ? (opciones) => columnaPartes(partes, dentro, (t, n, enTotal, iguales) => void cambiar(() => cambiarPartesPortafolio(c.id, t, n, enTotal, iguales)), opciones, poniendo, (t) => compran.includes(t) ? <EntradaActivo id={c.id} ticker={t} estrategia={ahora.estrategia} ocupado={poniendo} onCambio={onCambio} /> : null) : undefined} volver={(t) => void cambiar(() => volverAComprarPortafolio(c.id, t))} />
          {enReparto ? null : (
            <Text fw={600} mt="xs">
              📋 Activos elegidos
            </Text>
          )}
        </>
      ) : null}
      {/* Con reparto, solo si algo no está al día: cómo se eligieron ya no hace falta. */}
      {optimo ? (
        !cerrado && (!ahora || fueraDelRadar(c, ahora).length) ? (
          <Text size="xs" c="dimmed">
            {origenDatos(c, ahora)}
          </Text>
        ) : null
      ) : (
        <Text size="xs" c="dimmed">
          {origenDatos(c, ahora)} {c.por_sector ? `Por sector: ${textoCantidades(c.por_sector)}` : `Máx. por sector: ${c.max_por_sector}`}
          {criterios.length ? ` · Elegidos por: ${criterios.map((k) => criterioDe(k)?.label).join(' + ')}` : ''}
          {c.a_mano?.length ? ` · Añadidos: ${c.a_mano.join(', ')}` : ''}
          {c.excluidos?.length ? ` · Excluidos: ${c.excluidos.join(', ')}` : ''}
          {c.por_sector ? '' : ` · Índices: ${c.incluir_indices ? 'incluidos' : 'no'}`}
        </Text>
      )}
      {gestion && !optimo ? <LineaGestion g={gestion} /> : null}
      {enReparto ? null : (
        <TablaRadar
          columnas={columnasPortafolio(sinDireccionUnica(columnas, filas))}
          filas={filas}
          umbralEspacioPct={50}
          umbralEspacioAtr={1.5}
          etiqueta={c.nombre}
          tickerAlGrafico
          deshabilitarOrdenCabecera
        />
      )}
      {error ? (
        <Text size="xs" c="red">
          {error}
        </Text>
      ) : null}
    </Stack>
  );
}

/** 📸 Registro de los portafolios que se fueron generando. Se guardan con su botón; `version` cambia cuando puede haber
 * nuevos y `refresco`, cuando puede haber otros datos: los precios y la
 * 💼 Gestión de Riesgo se ven como están ahora, y esta solo si está activada (`gestionActiva`). El título lo pone la
 * pestaña, con cuántos hay (`onTotal`). */
export const CapturasPortafolio = memo(function CapturasPortafolio({
  version,
  refresco,
  gestionActiva,
  onTotal,
  onRenombrado,
}: {
  version: string;
  refresco: unknown;
  gestionActiva: boolean;
  onTotal: (n: number, cerrados: number) => void;
  onRenombrado?: (id: string, nombre: string) => void;
}) {
  const [pagina, setPagina] = usePagina('capturas_portafolio');
  const [datos, setDatos] = useState<CapturasPortafolioResponse | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [cambios, setCambios] = useState(0);
  const abortRef = useRef<AbortController | null>(null);

  const cargar = useCallback(async () => {
    abortRef.current?.abort();
    const ctrl = new AbortController();
    abortRef.current = ctrl;
    try {
      const r = await obtenerCapturasPortafolio(POR_PAGINA, (pagina - 1) * POR_PAGINA, ctrl.signal, true);
      setDatos(r);
      onTotal(r.total, r.cerrados ?? 0);
      setError(null);
    } catch (e) {
      if ((e as Error).name !== 'AbortError') setError(e instanceof Error ? e.message : 'No se pudieron cargar.');
    }
  }, [pagina, onTotal]);

  useEffect(() => {
    void cargar();
    return () => abortRef.current?.abort();
  }, [cargar, version, cambios]);

  // 📈 Cómo va cada uno: aparte, para no retener la lista mientras se calcula.
  const [van, setVan] = useState<Record<string, ComoVa>>({});
  // Al registrar o enlazar aquí, o al cambiar cualquier posición en otra pestaña.
  useEffect(() => {
    const alCambiar = () => setCambios((n) => n + 1);
    window.addEventListener(EVENTO_POSICIONES_CAMBIADAS, alCambiar);
    return () => window.removeEventListener(EVENTO_POSICIONES_CAMBIADAS, alCambiar);
  }, []);
  const ids = (datos?.capturas ?? []).filter((c) => c.optimizacion).map((c) => c.id).join(',');
  // Su rentabilidad es sobre su capital: al cambiarlo, se pide otra vez.
  const capitales = (datos?.capturas ?? []).map((c) => c.capital ?? '').join(',');
  useEffect(() => {
    if (!ids) return;
    const ctrl = new AbortController();
    obtenerComoVa(ids.split(','), ctrl.signal)
      .then((r) => {
        if (!ctrl.signal.aborted) setVan(r);
      })
      // Si falla, se queda lo último que se supo.
      .catch(() => undefined);
    return () => ctrl.abort();
  }, [ids, capitales, refresco, cambios]);

  const [abiertas, setAbiertas] = usePersistente('warren.portafolio.guardados_abiertos', [], esListaTextos);
  const [renombrando, setRenombrando] = useState<string | null>(null);
  const [cerrado, setCerrado] = useState<string | null>(null);
  const paginas = Math.ceil((datos?.total ?? 0) / POR_PAGINA);
  return (
    <Stack gap="xs">
      {error ? (
        <Alert color="red" variant="light" p="xs">
          {error}
        </Alert>
      ) : null}
      {cerrado ? (
        <Alert color="green" variant="light" p="xs" withCloseButton closeButtonLabel="Cerrar aviso" onClose={() => setCerrado(null)}>
          🏁 <b>{cerrado}</b> está cerrado. Lo tienes en Posiciones, en «Portafolios» del Diario.
        </Alert>
      ) : null}
      {datos && !datos.total ? (
        <Text size="sm" c="dimmed">
          {datos.cerrados ? 'No hay ninguno en marcha. Los que cerraste están en el Diario de Posiciones.' : 'Todavía no hay ninguno.'}
        </Text>
      ) : null}
      {datos?.total ? (
        <Accordion variant="separated" multiple value={abiertas} onChange={setAbiertas}>
          {datos.capturas.map((c) => (
            <Accordion.Item key={c.id} value={c.id}>
              <Group gap={0} wrap="nowrap">
                {renombrando === c.id ? (
                  <NombrePortafolio
                    c={c}
                    onListo={(nombre) => {
                      setRenombrando(null);
                      if (nombre === null) return;
                      void cargar();
                      onRenombrado?.(c.id, nombre);
                    }}
                  />
                ) : (
                  <>
                    <Accordion.Control>
                      <Group gap="xs" wrap="wrap">
                        <Text size="sm" fw={600}>
                          {c.nombre}
                        </Text>
                        {c.nombre === c.nombre_defecto ? null : (
                          <Text size="sm" c="dimmed">
                            {c.fecha} NY
                          </Text>
                        )}
                        <Badge variant="light" color={c.optimizacion ? 'orange' : 'gray'} tt="none">
                          {c.optimizacion ? `⚖️ ${nombreObjetivo(c.optimizacion.params.objetivo)}` : '📋 Activos'}
                        </Badge>
                        <ResumenComoVa va={van[c.id]} objetivo={c.optimizacion?.params.objetivo} />
                        {c.direccion === 'Solo compras' ? null : <Text size="sm">{c.direccion}</Text>}
                        <Text size="sm" c="dimmed">
                          {c.filas.length} {c.filas.length === 1 ? 'activo' : 'activos'}: {c.filas.map((f) => String(f.Ticker)).join(', ')}
                        </Text>
                      </Group>
                    </Accordion.Control>
                    <Tooltip label="Cambiar el nombre" withArrow openDelay={300}>
                      <ActionIcon variant="subtle" color="gray" mx={6} aria-label={`Cambiar el nombre de ${c.nombre}`} onClick={() => setRenombrando(c.id)}>
                        ✏️
                      </ActionIcon>
                    </Tooltip>
                    {c.cerrado ? null : <AvisosPortafolio c={c} onCambio={() => void cargar()} />}
                    {c.abiertas?.length || c.vendidas ? <CerrarPortafolio c={c} onAbrir={() => void cargar()} onCambio={() => { setCerrado(c.nombre); void cargar(); }} /> : null}
                    <BorrarPortafolio c={c} conPosiciones={Boolean(van[c.id]?.real)} onEliminado={() => void cargar()} />
                  </>
                )}
              </Group>
              <Accordion.Panel>
                {/* Solo se calcula con la captura abierta. */}
                {abiertas.includes(c.id) ? (
                  <Captura c={c} refresco={refresco} va={van[c.id]} gestionActiva={gestionActiva} cambios={cambios} onCambio={cargar} />
                ) : null}
              </Accordion.Panel>
            </Accordion.Item>
          ))}
        </Accordion>
      ) : null}
      {datos && paginas > 1 ? (
        <Group justify="flex-end">
          <Pagination size="sm" total={paginas} value={Math.floor(datos.desde / POR_PAGINA) + 1} onChange={setPagina} />
        </Group>
      ) : null}
    </Stack>
  );
});
