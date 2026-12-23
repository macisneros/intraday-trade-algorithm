import { useCallback, useMemo, useState } from 'react';
import {
  Accordion,
  Alert,
  Button,
  Checkbox,
  Group,
  MultiSelect,
  NumberInput,
  Pagination,
  Select,
  Stack,
  Table,
  Text,
  TextInput,
  Tooltip,
} from '@mantine/core';
import { escanearPreMarketApi, guardarAjustes, obtenerConfig } from '../api/cliente';
import { iniciarBloqueoUi } from '../util/bloqueoUi';
import type { FilaRadar, PreMarketResponse } from '../api/tipos';
import { BarraGuardarCache, BotonCargarCache } from '../cache/TickerCache';
import { usePrecargarCache } from '../cache/useTickerCache';
import { MenuTabla } from '../tablas/MenuTabla';
import { COL_SECTOR, useSectorEnMenu } from '../sectores/useSectorEnMenu';
import { aplicarFiltrosYOrden } from '../tablas/motorFiltros';
import { renderAyuda } from '../radar/AyudaMarkdown';
import { useEstadoMenuTabla } from '../tablas/useEstadoMenuTabla';
import { esTextoONulo, usePersistente } from '../util/usePersistente';

const UNIVERSOS = [
  'Radar + Líderes líquidos (~35)',
  'Solo Radar actual',
  'Solo favoritos',
] as const;

const DIRECCIONES_GAP = ['Todos', 'Gap Up (+)', 'Gap Down (-)'] as const;
const PREFIJOS_REC = ['🔥', '🎯', '🔄'];
const TAMANOS_PRE = ['10', '25', '50', 'Todos'];
const CLAVE_TAM_PRE = 'warren.pag.premarket_scan';

function leerTamanoPre(): string {
  try {
    const v = window.localStorage.getItem(CLAVE_TAM_PRE);
    if (v && TAMANOS_PRE.includes(v)) return v;
  } catch {
    // Ignorado.
  }
  return '25';
}

function formatearCeldaPre(col: string, val: unknown): string {
  if (val === null || val === undefined || val === '') return '—';
  if (typeof val === 'number') {
    if (col === 'Precio_Pre' || col === 'Cierre_Ayer') return `$${val.toFixed(2)}`;
    if (col === 'Gap_%') return `${val >= 0 ? '+' : ''}${val.toFixed(2)}%`;
    if (col === 'Vol_Pre') return Math.round(val).toLocaleString('en-US');
    if (col === 'Vol_Pre_%_1D') return `${val.toFixed(2)}%`;
    if (col === 'Pos_Rango_Pre_%') return `${val.toFixed(0)}%`;
    if (col === 'Score_Gap') return val.toFixed(2);
  }
  return String(val);
}

/** Ya se filtran encima de la tabla, que además acota la lista de «Enviar gappers al Radar». */
const FILTROS_DE_ARRIBA = ['Gap_%', 'Vol_Pre'];
const esDireccionGap = (v: unknown): v is string => (DIRECCIONES_GAP as readonly unknown[]).includes(v);
const esMinimo = (v: unknown): v is number => typeof v === 'number' && Number.isFinite(v) && v >= 0;

export function SeccionPreMarket({ onRadarCambiado }: { onRadarCambiado?: () => void } = {}) {
  const [abierto, setAbierto] = usePersistente<string | null>('warren.premarket.abierto', null, esTextoONulo);
  const [universo, setUniverso] = useState<string>(UNIVERSOS[0]);
  const [extras, setExtras] = useState<string>('');
  // Se recuerdan al recargar, como los filtros del menú de la tabla.
  const [dirGap, setDirGap] = usePersistente<string>('warren.premarket.dir_gap', 'Todos', esDireccionGap);
  const [gapMin, setGapMin] = usePersistente<number>('warren.premarket.gap_min', 0, esMinimo);
  const [volMin, setVolMin] = usePersistente<number>('warren.premarket.vol_min', 0, esMinimo);
  const [soloRec, setSoloRec] = useState<boolean>(false);
  const [datos, setDatos] = useState<PreMarketResponse | null>(null);
  const [cargando, setCargando] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [selEnviar, setSelEnviar] = useState<string[]>([]);
  const [enviandoRadar, setEnviandoRadar] = useState(false);
  const [msgEnviar, setMsgEnviar] = useState<string | null>(null);
  const [menuPre, setMenuPre] = useEstadoMenuTabla('premarket_scan');
  const [pagina, setPagina] = useState(1);
  const [tamano, setTamano] = useState(leerTamanoPre);

  usePrecargarCache('premarket_extra', {
    onAplicar: (tks) => setExtras(tks.join(', ')),
  });

  const escanear = async () => {
    // Bloquea la interfaz (pestañas y selectores de la cabecera) mientras dura el escaneo.
    const finBloqueo = iniciarBloqueoUi('🌅 Escaneando el Pre-Market…');
    setCargando(true);
    setError(null);
    try {
      const r = await escanearPreMarketApi({ universo_modo: universo, tickers_extra: extras });
      setDatos(r);
    } catch (e) {
      setError(e instanceof Error ? e.message : 'No se pudo ejecutar el escáner Pre-Market.');
    } finally {
      setCargando(false);
      finBloqueo();
    }
  };

  const filtradasBase = useMemo(() => {
    const src = datos?.filas ?? [];
    return src.filter((f: FilaRadar) => {
      // Activos sin operaciones antes de las 09:30: solo se ven sin filtros de gap/volumen/lectura.
      if (f.Sin_Pre) return dirGap === 'Todos' && !(gapMin > 0) && !(volMin > 0) && !soloRec;
      const gap = typeof f['Gap_%'] === 'number' ? f['Gap_%'] : Number(f['Gap_%'] ?? 0);
      const vol = typeof f.Vol_Pre === 'number' ? f.Vol_Pre : Number(f.Vol_Pre ?? 0);
      const lectura = String(f.Lectura_Pre ?? '');
      if (dirGap === 'Gap Up (+)' && gap < 0) return false;
      if (dirGap === 'Gap Down (-)' && gap >= 0) return false;
      if (gapMin > 0 && Math.abs(gap) < gapMin) return false;
      if (volMin > 0 && vol < volMin) return false;
      if (soloRec && !PREFIJOS_REC.some((p) => lectura.startsWith(p))) return false;
      return true;
    });
  }, [datos, dirGap, gapMin, volMin, soloRec]);

  const sector = useSectorEnMenu(datos?.filas, (f) => f.Ticker);
  const valorPre = useCallback((f: FilaRadar, col: string) => (col === COL_SECTOR ? sector.de(f.Ticker) : f[col]), [sector]);
  const vista = useMemo(
    () => aplicarFiltrosYOrden(filtradasBase, sector.reglas(menuPre), valorPre),
    [filtradasBase, menuPre, sector, valorPre],
  );
  const porPag = tamano === 'Todos' ? Math.max(1, vista.length) : Number(tamano);
  const totalPag = Math.max(1, Math.ceil(vista.length / porPag));
  const pagSegura = Math.min(pagina, totalPag);
  const pagVista = vista.slice((pagSegura - 1) * porPag, pagSegura * porPag);

  const colsMenu = useMemo(
    () => (datos?.columnas ?? []).map((c) => ({ id: c.id, etiqueta: c.etiqueta })),
    [datos],
  );
  const candidatosEnviar = useMemo(() => {
    const enRadar = new Set((datos?.tickers_radar ?? []).map((t) => t.toUpperCase()));
    return Array.from(
      new Set(
        filtradasBase
          .filter((f) => !f.Sin_Pre)
          .map((f) => String(f.Ticker ?? '').toUpperCase())
          .filter((tk) => tk && !enRadar.has(tk)),
      ),
    );
  }, [datos, filtradasBase]);

  usePrecargarCache('premarket_enviar', {
    opciones: candidatosEnviar,
    disabled: !candidatosEnviar.length,
    onAplicar: (tks) => setSelEnviar(tks),
  });

  const enviarAlRadar = async () => {
    const visiblesSel = selEnviar.filter((t) => candidatosEnviar.includes(t));
    if (!visiblesSel.length) return;
    setEnviandoRadar(true);
    setMsgEnviar(null);
    try {
      const cfg = await obtenerConfig();
      const actuales = Array.isArray(cfg.config.tickers) ? (cfg.config.tickers as string[]) : [];
      const combinados = Array.from(new Set([...actuales, ...visiblesSel]));
      await guardarAjustes({ compartidos: { tickers: combinados } });
      window.dispatchEvent(new CustomEvent('warren:config-actualizada'));
      const agregados = [...visiblesSel];
      setSelEnviar([]);
      setDatos((prev) =>
        prev
          ? {
              ...prev,
              tickers_radar: combinados,
              filas: prev.filas.map((f) =>
                agregados.includes(String(f.Ticker ?? '').toUpperCase()) ? { ...f, En_Radar: '✅' } : f,
              ),
            }
          : prev,
      );
      setMsgEnviar(`✅ Enviados a 📡 Activos en Radar: ${agregados.join(', ')}.`);
      onRadarCambiado?.();
    } catch (e) {
      setError(e instanceof Error ? e.message : 'No se pudieron enviar al Radar.');
    } finally {
      setEnviandoRadar(false);
    }
  };

  return (
    <Accordion variant="separated" value={abierto} onChange={setAbierto}>
      <Accordion.Item value="premarket">
        <Accordion.Control>
          🌅 Escáner Pre-Market de Gappers (04:00–09:29 NY)
          {datos ? ` · ${vista.length} resultado(s) (${datos.hora_ny})` : ''}
        </Accordion.Control>
        <Accordion.Panel>
          {abierto === 'premarket' ? (
          <Stack gap="sm">
            {datos && !datos.horario_extendido && (
              <Alert color="blue" variant="light" py={6}>
                💡 Consejo: habilita <b>🌙 Incluir Horario Extendido (Pre / Post)</b> en <b>⚙️ Ajustes</b> para
                incluir velas de pre y post-market en todo el tablero.
              </Alert>
            )}

            <Group align="flex-end" gap="sm" wrap="wrap">
              <Select
                size="xs"
                label="Universo a escanear"
                w={240}
                data={[...UNIVERSOS]}
                value={universo}
                onChange={(v) => v && setUniverso(v)}
                allowDeselect={false}
              />
              <Group gap={4} align="flex-end" wrap="nowrap" style={{ flex: 1, minWidth: 220 }}>
                <TextInput
                  size="xs"
                  label="Tickers adicionales (opcional)"
                  placeholder="Ej: IONQ, RKLB, HOOD"
                  value={extras}
                  onChange={(e) => setExtras(e.currentTarget.value)}
                  style={{ flex: 1 }}
                />
                <BotonCargarCache
                  onCargar={(tks) => setExtras(tks.join(', '))}
                  ariaLabel="Cargar tickers adicionales Pre-Market desde caché"
                />
              </Group>
              <Button size="xs" loading={cargando} onClick={() => void escanear()}>
                🔄 Escanear Pre-Market
              </Button>
            </Group>

            <Group align="flex-end" gap="sm" wrap="wrap">
              <Select
                size="xs"
                label="Dirección del Gap"
                w={150}
                data={[...DIRECCIONES_GAP]}
                value={dirGap}
                onChange={(v) => v && setDirGap(v)}
                allowDeselect={false}
              />
              <NumberInput
                size="xs"
                label="|Gap %| mínimo"
                w={120}
                min={0}
                max={50}
                step={0.25}
                decimalScale={2}
                value={gapMin}
                onChange={(v) => setGapMin(typeof v === 'number' ? v : 0)}
              />
              <NumberInput
                size="xs"
                label="Vol. Pre mínimo"
                w={140}
                min={0}
                max={50_000_000}
                step={10_000}
                value={volMin}
                onChange={(v) => setVolMin(typeof v === 'number' ? v : 0)}
              />
              <Checkbox
                size="xs"
                label="Solo recomendados (🔥 / 🎯 / 🔄)"
                checked={soloRec}
                onChange={(e) => setSoloRec(e.currentTarget.checked)}
                mb={6}
              />
            </Group>

            {error && (
              <Alert color="red" variant="light">
                {error}
              </Alert>
            )}
            {datos && datos.sin_velas_extra.length > 0 && (
              <Text size="xs" c="yellow">
                ⚠️ Sin velas pre-market para adicionales: {datos.sin_velas_extra.join(', ')}.
              </Text>
            )}
            {datos && datos.motivo && (
              <Alert color="blue" variant="light">
                {datos.motivo}
              </Alert>
            )}

            {datos && datos.filas.length > 0 && (
              <>
                <MenuTabla
                  tablaKey="premarket_scan"
                  columnas={sector.columnas(colsMenu)}
                  filas={filtradasBase}
                  obtenerValor={valorPre}
                  estado={menuPre}
                  sinFiltro={FILTROS_DE_ARRIBA}
                  onChange={setMenuPre}
                  autofiltroCache
                />
                {vista.length === 0 ? (
                  <Alert variant="light">Ningún gapper cumple los filtros actuales.</Alert>
                ) : (
                  <Table.ScrollContainer minWidth={1000} type="native">
                    <Table
                      striped
                      highlightOnHover
                      withTableBorder
                      withColumnBorders
                      fz="xs"
                      className="tabla-radar"
                      aria-label="Escáner Pre-Market"
                    >
                      <Table.Thead>
                        <Table.Tr>
                          {datos.columnas.map((c) => (
                            <Table.Th key={c.id}>
                              <Tooltip
                                label={renderAyuda(c.ayuda || c.etiqueta)}
                                multiline
                                w={320}
                                withArrow
                                openDelay={250}
                                events={{ hover: true, focus: true, touch: true }}
                              >
                                <span tabIndex={0} aria-label={c.ayuda ? `${c.etiqueta}: ${c.ayuda}` : c.etiqueta}>
                                  {c.etiqueta}
                                </span>
                              </Tooltip>
                            </Table.Th>
                          ))}
                        </Table.Tr>
                      </Table.Thead>
                      <Table.Tbody>
                        {pagVista.map((fila, idx) => (
                          <Table.Tr key={`${String(fila.Ticker ?? idx)}-${idx}`}>
                            {datos.columnas.map((c) => {
                              const raw = fila[c.id];
                              const gapVal = c.id === 'Gap_%' && typeof raw === 'number' ? raw : null;
                              const style =
                                gapVal !== null
                                  ? { color: gapVal >= 0 ? '#00e676' : '#ff5252', fontWeight: 700 }
                                  : undefined;
                              return (
                                <Table.Td key={c.id} style={style}>
                                  {formatearCeldaPre(c.id, raw)}
                                </Table.Td>
                              );
                            })}
                          </Table.Tr>
                        ))}
                      </Table.Tbody>
                    </Table>
                  </Table.ScrollContainer>
                )}
                {vista.length > 10 && (
                  <Group justify="space-between">
                    <Text size="xs" c="dimmed">
                      {vista.filter((f) => !f.Sin_Pre).length} gappers
                      {vista.some((f) => f.Sin_Pre) ? ` · ${vista.filter((f) => f.Sin_Pre).length} sin operaciones pre-market` : ''}
                    </Text>
                    <Group gap="xs">
                      {totalPag > 1 && <Pagination size="sm" total={totalPag} value={pagSegura} onChange={setPagina} />}
                      <Select
                        size="xs"
                        w={100}
                        data={TAMANOS_PRE}
                        value={tamano}
                        onChange={(v) => {
                          const nuevo = v ?? '25';
                          setTamano(nuevo);
                          setPagina(1);
                          try {
                            window.localStorage.setItem(CLAVE_TAM_PRE, nuevo);
                          } catch {
                            // Ignorado.
                          }
                        }}
                        aria-label="Gappers por página"
                        allowDeselect={false}
                      />
                    </Group>
                  </Group>
                )}
                <BarraGuardarCache
                  tickersVisibles={pagVista.map((f) => String(f.Ticker ?? '').toUpperCase()).filter(Boolean)}
                  tickersCompletos={vista.map((f) => String(f.Ticker ?? '').toUpperCase()).filter(Boolean)}
                  origen="Escáner Pre-Market"
                />
                {candidatosEnviar.length > 0 && (
                  <Group gap="xs" align="flex-end" wrap="wrap">
                    <MultiSelect
                      size="xs"
                      label="Enviar gappers al Radar:"
                      placeholder="Selecciona tickers para agregar al Radar…"
                      data={candidatosEnviar}
                      value={selEnviar.filter((t) => candidatosEnviar.includes(t))}
                      onChange={setSelEnviar}
                      searchable
                      clearable
                      style={{ flex: 1, minWidth: 240 }}
                    />
                    <BotonCargarCache
                      opciones={candidatosEnviar}
                      onCargar={setSelEnviar}
                      ariaLabel="Cargar gappers desde caché"
                    />
                    <Button
                      size="xs"
                      variant="light"
                      loading={enviandoRadar}
                      disabled={selEnviar.filter((t) => candidatosEnviar.includes(t)).length === 0}
                      onClick={() => void enviarAlRadar()}
                    >
                      ➕ Enviar al Radar ({selEnviar.filter((t) => candidatosEnviar.includes(t)).length})
                    </Button>
                  </Group>
                )}
                {msgEnviar && (
                  <Alert color="teal" variant="light" py={6} withCloseButton onClose={() => setMsgEnviar(null)}>
                    {msgEnviar}
                  </Alert>
                )}
              </>
            )}
          </Stack>
          ) : null}
        </Accordion.Panel>
      </Accordion.Item>
    </Accordion>
  );
}
