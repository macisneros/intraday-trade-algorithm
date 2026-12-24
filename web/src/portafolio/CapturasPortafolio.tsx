import { memo, useCallback, useEffect, useRef, useState } from 'react';
import { Accordion, ActionIcon, Alert, Badge, Button, Group, Loader, Pagination, Stack, Text, Tooltip } from '@mantine/core';
import { cambiarPartesPortafolio, enlazarPosicionPortafolio, obtenerCapturasPortafolio, obtenerComoVa, obtenerPortafolioAhora } from '../api/cliente';
import type { CapturaPortafolio, CapturasPortafolioResponse, ComoVa, GestionPortafolio, PortafolioResponse, PosicionEnlazable } from '../api/tipos';
import { TablaRadar } from '../radar/TablaRadar';
import { usePagina } from '../util/usePagina';
import { BorrarPortafolio } from './BorrarPortafolio';
import { esVenta, filasDeAhora, riesgoDesigual } from './ahora';
import { textoCantidades } from './cantidades';
import { columnasCriterios, criterioDe } from './criterios';
import { COLS_GESTION, columnasPortafolio, fmtDinero, sinDireccionUnica } from './formato';
import { avisarPosicionesCambiadas, EVENTO_POSICIONES_CAMBIADAS } from '../basico/recargaSenales';
import { DetalleComoVa, ResumenComoVa } from './LineaComoVa';
import { CapitalPortafolio } from './CapitalPortafolio';
import { NombrePortafolio } from './NombrePortafolio';
import { nombreObjetivo, textoParametros } from './optimizar';
import { lasMismas, partesDeCaptura, tickersConPeso } from './partes';
import { RegistrarCompras } from './RegistrarCompras';
import { ResultadoOptimizacion } from './ResultadoOptimizacion';
import { columnaPartes } from './SelectorPartes';

const POR_PAGINA = 10;
const COLS_CAPTURA = [
  'Ticker', 'Sector', 'Dirección', 'Precio', 'Precio al capturar', ...COLS_GESTION, 'Peso del riesgo',
];

/** De cuándo es lo que se ve en una captura. */
function origenDatos(c: CapturaPortafolio, ahora: PortafolioResponse | null): string {
  if (!ahora) return 'Todo es del momento en que lo guardaste: ahora mismo no hay datos al día.';
  const estan = new Set(ahora.filas.map((f) => String(f.Ticker)));
  const faltan = c.filas.map((f) => String(f.Ticker)).filter((t) => !estan.has(t));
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

/** 🔗 Las posiciones abiertas de estos activos: pulsar una dice si es de este portafolio o no. */
function Enlaces({ posiciones, enlazar }: { posiciones: PosicionEnlazable[]; enlazar: (p: PosicionEnlazable) => Promise<void> }) {
  const [enviando, setEnviando] = useState<string | null>(null);
  if (!posiciones.length) return null;
  const pulsar = async (p: PosicionEnlazable) => {
    setEnviando(p.id);
    await enlazar(p);
    setEnviando(null);
  };
  return (
    <Group gap={6}>
      <Text size="sm">🔗 Tus posiciones de estos activos:</Text>
      {posiciones.map((p) => (
        <Tooltip key={p.id} label={p.suya ? 'Es de este portafolio. Pulsa para quitarla de él; la posición no se borra.' : 'No cuenta en este portafolio. Pulsa para añadirla a él.'} multiline w={260} withArrow openDelay={300}>
          <Button size="compact-xs" radius="xl" variant={p.suya ? 'light' : 'default'} aria-pressed={p.suya} loading={enviando === p.id} disabled={enviando !== null && enviando !== p.id} onClick={() => void pulsar(p)}>
            {p.suya ? '✓ ' : ''}
            {p.ticker} · {Number(p.acciones.toFixed(4))}
          </Button>
        </Tooltip>
      ))}
    </Group>
  );
}

function Captura({
  c,
  refresco,
  va,
  gestionActiva,
  cambios,
  onCambio,
}: {
  c: CapturaPortafolio;
  refresco: unknown;
  va: ComoVa | undefined;
  /** Sube cada vez que cambia alguna posición. */
  cambios: number;
  gestionActiva: boolean;
  /** Cambió algo de lo guardado. */
  onCambio: () => Promise<void>;
}) {
  // undefined = aún no se sabe; null = no hay datos de ahora.
  const [ahora, setAhora] = useState<PortafolioResponse | null | undefined>(undefined);
  useEffect(() => {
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
  const enlazar = async (p: PosicionEnlazable) => {
    setError(null);
    try {
      await enlazarPosicionPortafolio(c.id, p.id, !p.suya);
    } catch (e) {
      setError(e instanceof Error ? e.message : 'No se pudo cambiar.');
    }
    avisarPosicionesCambiadas();
  };
  const [error, setError] = useState<string | null>(null);
  const [poniendo, setPoniendo] = useState(false);
  const ponerPartes = async (ticker: string, n: number) => {
    setError(null);
    setPoniendo(true);
    try {
      await cambiarPartesPortafolio(c.id, ticker, n);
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
  const partes = c.optimizacion ? partesDeCaptura(c.optimizacion) : 1;
  const dentro = tickersConPeso(optimo?.filas ?? []);
  const mismas = lasMismas(partes, dentro);
  // Con datos de ahora, la tabla del reparto ya lo lleva todo.
  const enReparto = Boolean(optimo && ahora);
  const comparacion = (optimo?.comparacion ?? []).map((f) => (f.Reparto === 'Actual' ? { ...f, Reparto: 'Mismo riesgo' } : f));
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
            <b>{nombreObjetivo(c.optimizacion.params.objetivo)}</b> · {textoParametros(c.optimizacion.params)}
            {mismas === 1 ? '' : mismas ? ` · Entrar en ${mismas} partes` : ' · Entrar por partes'}
          </Text>
          <CapitalPortafolio id={c.id} capital={capital} onCambio={onCambio} />
          <DetalleComoVa va={va} objetivo={c.optimizacion.params.objetivo} />
          <Enlaces posiciones={ahora?.posiciones ?? []} enlazar={enlazar} />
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
          <ResultadoOptimizacion r={{ ...optimo, comparacion }} ahora={ahora} capital={capital} activos={{ filas, criterios: columnasCriterios(criterios) }} seguimiento={(compras) => <RegistrarCompras id={c.id} compras={compras} libre={ahora?.gestion_riesgo_activa ? (ahora.capital_libre ?? null) : null} alDia={!ahora || registrado !== ahora} onHecho={(t) => { setHecho(t); setRegistrado(ahora); avisarPosicionesCambiadas(); window.dispatchEvent(new CustomEvent('warren:config-actualizada')); }} />} partes={partes} columna={ahora ? columnaPartes(partes, dentro, (t, n) => void ponerPartes(t, n), poniendo) : undefined} />
          {enReparto ? null : (
            <Text fw={600} mt="xs">
              📋 Activos elegidos
            </Text>
          )}
        </>
      ) : null}
      <Text size="xs" c="dimmed">
        {origenDatos(c, ahora)} {c.por_sector ? `Por sector: ${textoCantidades(c.por_sector)}` : `Máx. por sector: ${c.max_por_sector}`}
        {criterios.length ? ` · Elegidos por: ${criterios.map((k) => criterioDe(k)?.label).join(' + ')}` : ''}
        {c.a_mano?.length ? ` · Añadidos: ${c.a_mano.join(', ')}` : ''}
        {c.excluidos?.length ? ` · Excluidos: ${c.excluidos.join(', ')}` : ''}
        {c.por_sector ? '' : ` · Índices: ${c.incluir_indices ? 'incluidos' : 'no'}`}
      </Text>
      {gestion && !optimo ? <LineaGestion g={gestion} /> : null}
      {enReparto ? null : (
        <TablaRadar
          columnas={columnasPortafolio(sinDireccionUnica(columnas, filas))}
          filas={filas}
          umbralEspacioPct={50}
          umbralEspacioAtr={1.5}
          etiqueta={c.nombre}
          tickerAlGrafico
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
}: {
  version: string;
  refresco: unknown;
  gestionActiva: boolean;
  onTotal: (n: number) => void;
}) {
  const [pagina, setPagina] = usePagina('capturas_portafolio');
  const [datos, setDatos] = useState<CapturasPortafolioResponse | null>(null);
  const [error, setError] = useState<string | null>(null);
  const abortRef = useRef<AbortController | null>(null);

  const cargar = useCallback(async () => {
    abortRef.current?.abort();
    const ctrl = new AbortController();
    abortRef.current = ctrl;
    try {
      const r = await obtenerCapturasPortafolio(POR_PAGINA, (pagina - 1) * POR_PAGINA, ctrl.signal);
      setDatos(r);
      onTotal(r.total);
      setError(null);
    } catch (e) {
      if ((e as Error).name !== 'AbortError') setError(e instanceof Error ? e.message : 'No se pudieron cargar.');
    }
  }, [pagina, onTotal]);

  useEffect(() => {
    void cargar();
    return () => abortRef.current?.abort();
  }, [cargar, version]);

  // 📈 Cómo va cada uno: aparte, para no retener la lista mientras se calcula.
  const [van, setVan] = useState<Record<string, ComoVa>>({});
  // Al registrar o enlazar aquí, o al cambiar cualquier posición en otra pestaña.
  const [cambios, setCambios] = useState(0);
  useEffect(() => {
    const alCambiar = () => setCambios((n) => n + 1);
    window.addEventListener(EVENTO_POSICIONES_CAMBIADAS, alCambiar);
    return () => window.removeEventListener(EVENTO_POSICIONES_CAMBIADAS, alCambiar);
  }, []);
  const ids = (datos?.capturas ?? []).filter((c) => c.optimizacion).map((c) => c.id).join(',');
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
  }, [ids, refresco, cambios]);

  const [abiertas, setAbiertas] = useState<string[]>([]);
  const [renombrando, setRenombrando] = useState<string | null>(null);
  const paginas = Math.ceil((datos?.total ?? 0) / POR_PAGINA);
  return (
    <Stack gap="xs">
      {error ? (
        <Alert color="red" variant="light" p="xs">
          {error}
        </Alert>
      ) : null}
      {datos && !datos.total ? (
        <Text size="sm" c="dimmed">
          Todavía no hay ninguno.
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
                    onListo={(cambiado) => {
                      setRenombrando(null);
                      if (!cambiado) return;
                      void cargar();
                      avisarPosicionesCambiadas(); // Sus posiciones dicen de qué portafolio son.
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
