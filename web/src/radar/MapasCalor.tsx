import { memo, useCallback, useMemo, useState } from 'react';
import { Alert, Group, Pagination, Paper, Select, SimpleGrid, Stack, Text } from '@mantine/core';
import type { FilaRadar } from '../api/tipos';
import { BarraGuardarCache } from '../cache/TickerCache';
import { usePrecargarCache } from '../cache/useTickerCache';
import { COL_SECTOR, useSectorEnMenu } from '../sectores/useSectorEnMenu';
import { MenuTabla } from '../tablas/MenuTabla';
import { aplicarFiltrosYOrden, type EstadoMenuTabla } from '../tablas/motorFiltros';
import { useEstadoMenuTabla } from '../tablas/useEstadoMenuTabla';
import { usePagina } from '../util/usePagina';
import { columnasMapas, enSuOrden, filasMapas, soloFavoritos, tickersElegidos, type FilaMapa } from './menuMapas';

interface Props {
  colsEst: string[];
  filasEst: FilaRadar[];
  colsInd: string[];
  filasInd: FilaRadar[];
  /** Veredicto y confluencia de cada activo. */
  resumen: FilaRadar[];
  favoritos: string[];
  tickersCacheFallback?: string[];
  /** Aún faltan activos por calcular: sus filtros y su orden necesitan todos. */
  calculando?: boolean;
}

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

export const MapasCalor = memo(function MapasCalor({ colsEst, filasEst, colsInd, filasInd, resumen, favoritos, tickersCacheFallback, calculando = false }: Props) {
  const [menu, setMenu] = useEstadoMenuTabla('mapas_calor');
  const [pagina, setPagina] = usePagina('mapas_calor');
  const [tamano, setTamano] = useState<string>(leerTamanoHm);

  const filas = useMemo(
    () => filasMapas({ colsEst, filasEst, colsInd, filasInd }, resumen, favoritos),
    [colsEst, filasEst, colsInd, filasInd, resumen, favoritos],
  );
  const sector = useSectorEnMenu(filas, (f) => f.tk);
  const valor = useCallback((f: FilaMapa, col: string) => (col === COL_SECTOR ? sector.de(f.tk) : f.valores[col]), [sector]);
  const columnas = useMemo(() => sector.columnas(columnasMapas(colsEst, colsInd)), [sector, colsEst, colsInd]);
  const paresFiltrados = useMemo(
    () => aplicarFiltrosYOrden(enSuOrden(filas, menu, favoritos), sector.reglas(menu), valor),
    [filas, menu, favoritos, sector, valor],
  );
  const cambiarMenu = (m: EstadoMenuTabla) => {
    setMenu(m);
    setPagina(1);
  };

  // Con activos elegidos uno a uno, una caché nueva los sustituye.
  usePrecargarCache('tab1_heatmaps_esp', {
    opciones: filas.map((f) => f.tk),
    disabled: calculando,
    onAplicar: (tks) => {
      const elegidos = tickersElegidos(menu);
      // Si ya estaban puestos (al recargar), no es un cambio de filtro: sigues en tu página.
      if (!elegidos || tks.join() === elegidos.join()) return;
      cambiarMenu({ ...menu, flt: menu.flt.map((r) => (r.col === 'Ticker' && r.op === 'es' ? { ...r, val: tks } : r)) });
    },
  });

  const porPagina = tamano === 'Ver todas las filas' ? Math.max(1, paresFiltrados.length) : Number(tamano);
  const totalPaginas = Math.max(1, Math.ceil(paresFiltrados.length / porPagina));
  const paginaSegura = Math.min(pagina, totalPaginas);
  const visibles = paresFiltrados.slice((paginaSegura - 1) * porPagina, paginaSegura * porPagina);

  const aviso = calculando
    ? '⏳ Calculando…'
    : soloFavoritos(menu) && favoritos.length === 0
      ? 'Todavía no hay favoritos marcados para mostrar en los mapas de calor.'
      : paresFiltrados.length === 0
        ? 'No hay filas que coincidan con los filtros seleccionados en los mapas de calor.'
        : null;

  return (
    <Stack gap="sm">
      <MenuTabla
        tablaKey="mapas_calor"
        columnas={columnas}
        filas={filas}
        obtenerValor={valor}
        estado={menu}
        onChange={cambiarMenu}
        tickersCacheFallback={tickersCacheFallback}
      />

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
