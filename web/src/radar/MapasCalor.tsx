import { memo, useEffect, useMemo, useRef, useState } from 'react';
import {
  ActionIcon,
  Alert,
  Badge,
  Button,
  Group,
  MultiSelect,
  Pagination,
  Paper,
  Select,
  SimpleGrid,
  Stack,
  Text,
} from '@mantine/core';
import { guardarAjustes, obtenerConfig } from '../api/cliente';
import type { FilaRadar } from '../api/tipos';
import { BarraGuardarCache, BotonCargarCache } from '../cache/TickerCache';
import { usePrecargarCache } from '../cache/useTickerCache';
import { SelectorSectores } from '../sectores/SelectorSectores';
import { filtrarPorSector, POR_SECTOR, useSectores } from '../sectores/sectores';
import { usePagina } from '../util/usePagina';

interface Props {
  colsEst: string[];
  filasEst: FilaRadar[];
  colsInd: string[];
  filasInd: FilaRadar[];
  favoritos: string[];
  tickersCacheFallback?: string[];
  /** Aún faltan activos por calcular: sus filtros y su orden necesitan todos. */
  calculando?: boolean;
}

const MODOS_FILAS = ['Todos los activos', 'Solo favoritos', POR_SECTOR, 'Activos en específico'] as const;
const CRITERIOS_ORDEN = [
  'Sin ordenamiento',
  'Mayor cantidad de métricas en verde',
  'Menor cantidad de métricas en verde',
  'Mayor cantidad de métricas en rojo',
  'Menor cantidad de métricas en rojo',
  'Mayor cantidad de métricas en gris',
  'Menor cantidad de métricas en gris',
] as const;
const ESTADOS_OPCIONES = [
  { value: 'LONG_ALCISTA', label: 'LONG / ALCISTA' },
  { value: 'NEUTRAL', label: 'NEUTRAL' },
  { value: 'SHORT_BAJISTA', label: 'SHORT / BAJISTA' },
] as const;
const ORDEN_CANONICO = ['LONG_ALCISTA', 'NEUTRAL', 'SHORT_BAJISTA'] as const;
const ETIQUETA_ESTADO: Record<string, string> = {
  LONG_ALCISTA: 'LONG / ALCISTA',
  NEUTRAL: 'NEUTRAL',
  SHORT_BAJISTA: 'SHORT / BAJISTA',
};
const TAMANOS = ['10', '25', '50', 'Ver todas las filas'] as const;
const CLAVE_TAM_HM = 'warren.pag.hm_tab1';

function leerTamanoHm(): string {
  try {
    const v = window.localStorage.getItem(CLAVE_TAM_HM);
    if (v && (TAMANOS as readonly string[]).includes(v)) return v;
  } catch {
    // Ignorado.
  }
  return '25';
}

type CatEstado = 'LONG_ALCISTA' | 'NEUTRAL' | 'SHORT_BAJISTA';

function categorizar(val: unknown): CatEstado {
  const txt = String(val ?? '').trim().toUpperCase();
  if (!txt || txt === '-' || txt === '—') return 'NEUTRAL';
  const partes = txt.split(/[,/|]/).map((p) => p.trim());
  if (partes.some((p) => p === 'LONG' || p === 'ALCISTA')) return 'LONG_ALCISTA';
  if (partes.some((p) => p === 'SHORT' || p === 'BAJISTA')) return 'SHORT_BAJISTA';
  return 'NEUTRAL';
}

function textoCelda(val: unknown): { texto: string; clase: 'verde' | 'gris' | 'rojo' } {
  const txt = String(val ?? 'NEUTRAL').trim().toUpperCase();
  if (txt === 'LONG') return { texto: '▲ LONG', clase: 'verde' };
  if (txt === 'ALCISTA') return { texto: '▲ ALCISTA', clase: 'verde' };
  if (txt === 'SHORT') return { texto: '▼ SHORT', clase: 'rojo' };
  if (txt === 'BAJISTA') return { texto: '▼ BAJISTA', clase: 'rojo' };
  return { texto: 'NEUTRAL', clase: 'gris' };
}

function TablaHeatmap({ titulo, cols, filas }: { titulo: string; cols: string[]; filas: FilaRadar[] }) {
  return (
    <Paper withBorder p="sm" radius="md" style={{ overflowX: 'auto' }}>
      <Text fw={700} size="sm" mb="xs">
        {titulo}
      </Text>
      <table className="hm-tabla" aria-label={titulo}>
        <thead>
          <tr>
            <th className="hm-th-tk">Ticker</th>
            {cols.map((c) => (
              <th key={c}>{c}</th>
            ))}
          </tr>
        </thead>
        <tbody>
          {filas.map((f, i) => (
            <tr key={`${String(f.Ticker)}-${i}`}>
              <td className="hm-tk">{String(f.Ticker ?? '')}</td>
              {cols.map((c) => {
                const { texto, clase } = textoCelda(f[c]);
                return (
                  <td key={c} className={`hm-celda ${clase}`}>
                    {texto}
                  </td>
                );
              })}
            </tr>
          ))}
        </tbody>
      </table>
    </Paper>
  );
}

export const MapasCalor = memo(function MapasCalor({ colsEst, filasEst, colsInd, filasInd, favoritos, tickersCacheFallback, calculando = false }: Props) {
  const [modo, setModo] = useState<string>('Todos los activos');
  const [especificos, setEspecificos] = useState<string[]>([]);
  const [sectores, setSectores] = useState<string[]>([]);
  const mapaSectores = useSectores(modo === POR_SECTOR);
  const [orden, setOrden] = useState<string>('Sin ordenamiento');
  const [borrador, setBorrador] = useState<string[]>([]);
  const [subconjuntos, setSubconjuntos] = useState<string[][]>([]);
  const [pagina, setPagina] = usePagina('mapas_calor');
  const [tamano, setTamano] = useState<string>(leerTamanoHm);
  const cargadoCfgRef = useRef(false);

  // Carga inicial desde user_config.csv (para compartir filtros con Chunckies y Streamlit).
  useEffect(() => {
    const cargar = (signal?: AbortSignal) => {
      obtenerConfig(signal)
        .then((r) => {
          if (signal?.aborted) return;
          const c = r.config ?? {};
          if (typeof c.filtro_filas_modo === 'string' && (MODOS_FILAS as readonly string[]).includes(c.filtro_filas_modo)) {
            setModo(c.filtro_filas_modo);
          }
          if (Array.isArray(c.filtro_filas_especificos)) {
            setEspecificos(c.filtro_filas_especificos.map(String));
          }
          if (Array.isArray(c.filtro_filas_sectores)) {
            setSectores(c.filtro_filas_sectores.map(String));
          }
          if (typeof c.hm_orden_metricas === 'string' && (CRITERIOS_ORDEN as readonly string[]).includes(c.hm_orden_metricas)) {
            setOrden(c.hm_orden_metricas);
          }
          if (Array.isArray(c.hm_subconjuntos_estados)) {
            const subs = c.hm_subconjuntos_estados.filter((s): s is string[] => Array.isArray(s) && s.length > 0);
            setSubconjuntos(subs);
          }
          cargadoCfgRef.current = true;
        })
        .catch(() => {
          cargadoCfgRef.current = true;
        });
    };
    const ctrl = new AbortController();
    cargar(ctrl.signal);
    const onCfg = () => cargar();
    window.addEventListener('warren:config-actualizada', onCfg);
    return () => {
      ctrl.abort();
      window.removeEventListener('warren:config-actualizada', onCfg);
    };
  }, []);

  const persistirFiltros = (parcial: {
    modo?: string;
    especificos?: string[];
    sectores?: string[];
    orden?: string;
    subconjuntos?: string[][];
  }) => {
    if (!cargadoCfgRef.current) return;
    const m = parcial.modo ?? modo;
    const e = parcial.especificos ?? especificos;
    const o = parcial.orden ?? orden;
    const s = parcial.subconjuntos ?? subconjuntos;
    void guardarAjustes({
      compartidos: {
        filtro_filas_modo: m,
        filtro_filas_especificos: e,
        filtro_filas_sectores: parcial.sectores ?? sectores,
        hm_orden_metricas: o,
        hm_subconjuntos_estados: s,
        hm_filtro_estados_activo: s.length > 0,
      },
    }).catch(() => {});
  };

  const mapaInd = useMemo(() => {
    const m = new Map<string, FilaRadar>();
    for (const f of filasInd) m.set(String(f.Ticker ?? '').toUpperCase(), f);
    return m;
  }, [filasInd]);

  const disponibles = useMemo(
    () => filasEst.map((f) => String(f.Ticker ?? '').toUpperCase()).filter(Boolean),
    [filasEst],
  );

  usePrecargarCache('tab1_heatmaps_esp', {
    opciones: disponibles,
    disabled: calculando || modo !== 'Activos en específico',
    onAplicar: (tks) => {
      // Si ya estaban puestos (al recargar), no es un cambio de filtro: sigues en tu página.
      if (tks.join() === especificos.join()) return;
      setEspecificos(tks);
      setPagina(1);
      persistirFiltros({ especificos: tks });
    },
  });

  const agregarSubgrupo = () => {
    const ordenado = ORDEN_CANONICO.filter((e) => borrador.includes(e));
    if (!ordenado.length) return;
    const clave = ordenado.join('|');
    if (!subconjuntos.some((s) => s.join('|') === clave)) {
      const nuevos = [...subconjuntos, ordenado];
      setSubconjuntos(nuevos);
      setPagina(1);
      persistirFiltros({ subconjuntos: nuevos });
    }
    setBorrador([]);
  };

  const paresFiltrados = useMemo(() => {
    const favSet = new Set(favoritos.map((t) => t.toUpperCase()));
    const espSet = new Set(especificos.map((t) => t.toUpperCase()));

    let pares = filasEst
      .map((est) => {
        const tk = String(est.Ticker ?? '').toUpperCase();
        const ind = mapaInd.get(tk);
        return ind ? { tk, est, ind } : null;
      })
      .filter((x): x is { tk: string; est: FilaRadar; ind: FilaRadar } => Boolean(x));

    if (modo === 'Solo favoritos') {
      const ordenFav = favoritos.map((t) => t.toUpperCase());
      const porTk = new Map(pares.filter((p) => favSet.has(p.tk)).map((p) => [p.tk, p]));
      pares = ordenFav.map((t) => porTk.get(t)).filter((x): x is { tk: string; est: FilaRadar; ind: FilaRadar } => Boolean(x));
    } else if (modo === 'Activos en específico') {
      const ordenEsp = especificos.map((t) => t.toUpperCase());
      const porTk = new Map(pares.filter((p) => espSet.has(p.tk)).map((p) => [p.tk, p]));
      pares = ordenEsp.map((t) => porTk.get(t)).filter((x): x is { tk: string; est: FilaRadar; ind: FilaRadar } => Boolean(x));
    } else if (modo === POR_SECTOR && mapaSectores) {
      const delSector = new Set(filtrarPorSector(pares.map((p) => p.tk), sectores, mapaSectores));
      pares = pares.filter((p) => delSector.has(p.tk));
    }

    if (subconjuntos.length > 0) {
      const clavesObj = new Set(subconjuntos.map((s) => s.join('|')));
      pares = pares.filter(({ est, ind }) => {
        const cats = new Set<CatEstado>();
        for (const c of colsEst) {
          const cat = categorizar(est[c]);
          if (cat) cats.add(cat);
        }
        for (const c of colsInd) {
          const cat = categorizar(ind[c]);
          if (cat) cats.add(cat);
        }
        if (!cats.size) return false;
        const claveFila = ORDEN_CANONICO.filter((e) => cats.has(e)).join('|');
        return clavesObj.has(claveFila);
      });
    }

    if (orden !== 'Sin ordenamiento') {
      const contar = (est: FilaRadar, ind: FilaRadar, objetivo: CatEstado) => {
        let n = 0;
        for (const c of colsEst) if (categorizar(est[c]) === objetivo) n += 1;
        for (const c of colsInd) if (categorizar(ind[c]) === objetivo) n += 1;
        return n;
      };
      const objetivo: CatEstado = orden.includes('verde')
        ? 'LONG_ALCISTA'
        : orden.includes('rojo')
          ? 'SHORT_BAJISTA'
          : 'NEUTRAL';
      const desc = orden.startsWith('Mayor');
      pares = [...pares].sort((a, b) => {
        const ca = contar(a.est, a.ind, objetivo);
        const cb = contar(b.est, b.ind, objetivo);
        return desc ? cb - ca : ca - cb;
      });
    }

    return pares;
  }, [filasEst, mapaInd, favoritos, especificos, modo, sectores, mapaSectores, subconjuntos, colsEst, colsInd, orden]);

  const porPagina = tamano === 'Ver todas las filas' ? Math.max(1, paresFiltrados.length) : Number(tamano);
  const totalPaginas = Math.max(1, Math.ceil(paresFiltrados.length / porPagina));
  const paginaSegura = Math.min(pagina, totalPaginas);
  const visibles = paresFiltrados.slice((paginaSegura - 1) * porPagina, paginaSegura * porPagina);

  const aviso = calculando
    ? '⏳ Calculando…'
    : modo === 'Solo favoritos' && favoritos.length === 0
      ? 'Todavía no hay favoritos marcados para mostrar en los mapas de calor.'
      : modo === 'Activos en específico' && especificos.length === 0
        ? 'Selecciona al menos un activo en el filtro de los mapas de calor.'
        : modo === POR_SECTOR && !mapaSectores
          ? '⏳ Cargando sectores…'
          : modo === POR_SECTOR && sectores.length === 0
            ? 'Selecciona al menos un sector en el filtro de los mapas de calor.'
        : paresFiltrados.length === 0
          ? 'No hay filas que coincidan con los filtros seleccionados en los mapas de calor.'
          : null;

  return (
    <Stack gap="sm">
      <Group gap="xs" align="flex-end" wrap="wrap">
        <Select
          label="Mostrar filas de:"
          size="xs"
          w={185}
          data={[...MODOS_FILAS]}
          value={modo}
          onChange={(v) => {
            if (v) {
              setModo(v);
              setPagina(1);
              persistirFiltros({ modo: v });
            }
          }}
          allowDeselect={false}
        />
        {modo === POR_SECTOR && (
          <SelectorSectores
            tickers={disponibles}
            sectores={sectores}
            onCambio={(v) => {
              setSectores(v);
              setPagina(1);
              persistirFiltros({ sectores: v });
            }}
            ariaLabel="Sectores de los mapas de calor"
            w={240}
          />
        )}
        {modo === 'Activos en específico' && (
          <Group gap={4} align="flex-end" wrap="nowrap">
            <MultiSelect
              label="Activos:"
              size="xs"
              w={240}
              data={disponibles}
              value={especificos}
              onChange={(v) => {
                setEspecificos(v);
                setPagina(1);
                persistirFiltros({ especificos: v });
              }}
              searchable
              placeholder="Elige activos…"
            />
            <BotonCargarCache
              opciones={disponibles}
              tickersFallback={tickersCacheFallback}
              onCargar={(tks) => {
                setEspecificos(tks);
                setPagina(1);
                persistirFiltros({ especificos: tks });
              }}
              ariaLabel="Cargar activos de mapas de calor desde caché"
            />
          </Group>
        )}
        <Select
          label="Orden:"
          size="xs"
          w={260}
          data={[...CRITERIOS_ORDEN]}
          value={orden}
          onChange={(v) => {
            if (v) {
              setOrden(v);
              setPagina(1);
              persistirFiltros({ orden: v });
            }
          }}
          allowDeselect={false}
        />
        <Group gap={4} align="flex-end" wrap="nowrap">
          <MultiSelect
            label="Filtrar por combinación de estados:"
            size="xs"
            w={240}
            data={[...ESTADOS_OPCIONES]}
            value={borrador}
            onChange={setBorrador}
            placeholder="Ej: LONG / ALCISTA"
          />
          <Button
            size="xs"
            variant="light"
            disabled={borrador.length === 0}
            onClick={agregarSubgrupo}
            aria-label="Agregar subgrupo de estados"
          >
            ➕
          </Button>
        </Group>
      </Group>

      {subconjuntos.length > 0 && (
        <Group gap={6} wrap="wrap">
          {subconjuntos.map((sub, idx) => (
            <Badge
              key={sub.join('|')}
              size="sm"
              variant="light"
              rightSection={
                <ActionIcon
                  size="xs"
                  variant="transparent"
                  color="gray"
                  aria-label={`Quitar subgrupo ${idx + 1}`}
                  onClick={() => {
                    const nuevos = subconjuntos.filter((_, j) => j !== idx);
                    setSubconjuntos(nuevos);
                    persistirFiltros({ subconjuntos: nuevos });
                  }}
                >
                  ✕
                </ActionIcon>
              }
            >
              {sub.map((e) => ETIQUETA_ESTADO[e]).join(' + ')}
            </Badge>
          ))}
          <Button
            size="compact-xs"
            variant="subtle"
            onClick={() => {
              setSubconjuntos([]);
              persistirFiltros({ subconjuntos: [] });
            }}
          >
            Limpiar
          </Button>
        </Group>
      )}

      {aviso ? (
        <Alert color="blue" variant="light">
          {aviso}
        </Alert>
      ) : (
        <>
          {paresFiltrados.length > 10 && (
            <Group justify="space-between" wrap="wrap">
              <Text size="xs" c="dimmed">
                {paresFiltrados.length} filas
              </Text>
              <Group gap="xs">
                {totalPaginas > 1 && (
                  <Pagination size="sm" total={totalPaginas} value={paginaSegura} onChange={setPagina} />
                )}
                <Select
                  size="xs"
                  w={150}
                  data={[...TAMANOS]}
                  value={tamano}
                  onChange={(v) => {
                    const nuevo = v ?? '25';
                    setTamano(nuevo);
                    setPagina(1);
                    try {
                      window.localStorage.setItem(CLAVE_TAM_HM, nuevo);
                    } catch {
                      // Ignorado.
                    }
                  }}
                  allowDeselect={false}
                  aria-label="Filas por página en mapas de calor"
                />
              </Group>
            </Group>
          )}

          <SimpleGrid cols={{ base: 1, lg: 2 }} spacing="sm">
            <TablaHeatmap
              titulo="Matriz de Votos de Estrategias"
              cols={colsEst}
              filas={visibles.map((v) => v.est)}
            />
            <TablaHeatmap
              titulo="Matriz de Salud de Indicadores"
              cols={colsInd}
              filas={visibles.map((v) => v.ind)}
            />
          </SimpleGrid>

          <BarraGuardarCache
            tickersVisibles={visibles.map((p) => p.tk)}
            tickersCompletos={paresFiltrados.map((p) => p.tk)}
            origen="Mapas de calor"
            tickersCacheFallback={tickersCacheFallback}
          />
        </>
      )}
    </Stack>
  );
});
