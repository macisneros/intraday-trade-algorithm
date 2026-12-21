import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { Alert, Divider, Group, Loader, Pagination, Select, Stack, Text, Title } from '@mantine/core';
import { obtenerVolumen } from '../api/cliente';
import { type VolumenResponse } from '../api/tipos';
import { useMarcoGlobal } from '../marco/useMarcoGlobal';
import { useEventosWs } from '../api/useEventosWs';
import { BarraGuardarCache } from '../cache/TickerCache';
import { ordenarFilas, type DireccionOrden } from '../radar/formato';
import { TablaRadar } from '../radar/TablaRadar';
import { MenuTabla } from '../tablas/MenuTabla';
import { aplicarFiltrosYOrden } from '../tablas/motorFiltros';
import { useEstadoMenuTabla } from '../tablas/useEstadoMenuTabla';

const CLAVE_PREFS = 'warren.volumen';
const REFRESCO_MS = 60_000;
const TAMANOS = ['10', '25', '50', 'Todos'];

interface Prefs {
  tamano: string;
}

function prefsIniciales(): Prefs {
  try {
    const p = JSON.parse(window.localStorage.getItem(CLAVE_PREFS) ?? '{}') as Partial<Prefs>;
    return {
      tamano: TAMANOS.includes(String(p.tamano)) ? String(p.tamano) : '25',
    };
  } catch {
    return { tamano: '25' };
  }
}

export function VolumenIndicadores({ versionAjustes = 0 }: { versionAjustes?: number }) {
  const [prefs, setPrefs] = useState<Prefs>(prefsIniciales);
  const { marco } = useMarcoGlobal();
  const [datos, setDatos] = useState<VolumenResponse | null>(null);
  const [cargando, setCargando] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [orden, setOrden] = useState<{ col: string | null; dir: DireccionOrden }>({ col: null, dir: 'desc' });
  const [menuVol, setMenuVol] = useEstadoMenuTabla('tab2_vol_diag');
  const [pagina, setPagina] = useState(1);
  const abortRef = useRef<AbortController | null>(null);
  // Petición en curso: una recarga automática no la corta (en Replay, un instante nuevo tarda unos segundos).
  const enCursoRef = useRef(false);

  const cambiar = (parcial: Partial<Prefs>) =>
    setPrefs((prev) => {
      const nuevo = { ...prev, ...parcial };
      try {
        window.localStorage.setItem(CLAVE_PREFS, JSON.stringify(nuevo));
      } catch {
        // Ignorado.
      }
      return nuevo;
    });

  const cargar = useCallback(
    async (silencioso = false) => {
      if (silencioso && enCursoRef.current) return;
      abortRef.current?.abort();
      const ctrl = new AbortController();
      abortRef.current = ctrl;
      enCursoRef.current = true;
      if (!silencioso) setCargando(true);
      try {
        const r = await obtenerVolumen(marco, ctrl.signal);
        if (!ctrl.signal.aborted) {
          setDatos(r);
          setError(null);
        }
      } catch (e) {
        if ((e as Error).name !== 'AbortError') setError(e instanceof Error ? e.message : 'No se pudo cargar.');
      } finally {
        if (abortRef.current === ctrl) enCursoRef.current = false;
        if (!ctrl.signal.aborted) setCargando(false);
      }
    },
    [marco],
  );

  useEffect(() => {
    void cargar();
    const id = window.setInterval(() => void cargar(true), REFRESCO_MS);
    return () => {
      window.clearInterval(id);
      abortRef.current?.abort();
    };
  }, [cargar]);
  useEventosWs({ onCuadroActualizado: () => void cargar(true) });
  // Tras guardar ajustes: ahora y otra vez cuando el motor ya reevaluó (~3 s).
  useEffect(() => {
    if (!versionAjustes) return;
    // Con indicador de carga: tras avanzar en Replay se ve que está recalculando.
    void cargar(false);
    const id = window.setTimeout(() => void cargar(true), 5000);
    return () => window.clearTimeout(id);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [versionAjustes]);

  const colsMenuVol = useMemo(() => {
    if (!datos) return [];
    const vistos = new Set<string>();
    const salida: { id: string; etiqueta: string }[] = [];
    for (const c of [...datos.columnas_escaner, ...datos.columnas_diagnostico]) {
      if (!vistos.has(c.id)) {
        vistos.add(c.id);
        salida.push({ id: c.id, etiqueta: c.etiqueta });
      }
    }
    return salida;
  }, [datos]);

  // Un solo filtro, orden y paginación para las dos tablas (mismos activos y mismo orden, como en Streamlit).
  const vista = useMemo(() => {
    const trasMenu = aplicarFiltrosYOrden(datos?.filas ?? [], menuVol, (f, col) => f[col]);
    return orden.col ? ordenarFilas(trasMenu, orden.col, orden.dir) : trasMenu;
  }, [datos, menuVol, orden]);
  const porPagina = prefs.tamano === 'Todos' ? Math.max(1, vista.length) : Number(prefs.tamano);
  const totalPaginas = Math.max(1, Math.ceil(vista.length / porPagina));
  const paginaSegura = Math.min(pagina, totalPaginas);
  const pag = vista.slice((paginaSegura - 1) * porPagina, paginaSegura * porPagina);
  const cambiarOrden = (o: { col: string | null; dir: DireccionOrden }) => {
    setOrden(o);
    setPagina(1);
  };

  const tabla = (columnas: VolumenResponse['columnas_escaner'], etiqueta: string) =>
    datos ? (
      <TablaRadar
        columnas={columnas}
        filas={pag}
        umbralEspacioPct={datos.umbral_espacio_pct}
        umbralEspacioAtr={datos.umbral_espacio_atr}
        etiqueta={etiqueta}
        orden={orden}
        onOrden={cambiarOrden}
      />
    ) : null;

  return (
    <Stack gap="sm">
      <Group justify="space-between" align="flex-end">
        <Group align="flex-end" gap="sm">
          {cargando ? <Loader size="xs" mb={10} /> : null}
        </Group>
      </Group>
      <Text size="xs" c="dimmed">
        El filtro, el orden (clic en una columna) y la página se aplican a las dos tablas a la vez. El escáner usa siempre las
        velas de 5m de la última sesión; el diagnóstico, las del marco elegido.
      </Text>

      {error ? (
        <Alert color="red" variant="light" title="No se pudo cargar">
          {error}
        </Alert>
      ) : null}
      {datos && !datos.disponible ? (
        <Alert color="blue" variant="light">
          {datos.motivo}
        </Alert>
      ) : null}

      {datos?.disponible ? (
        <>
          <MenuTabla
            tablaKey="tab2_vol_diag"
            columnas={colsMenuVol}
            filas={datos.filas}
            obtenerValor={(f, col) => f[col]}
            estado={menuVol}
            onChange={(nuevo) => {
              setMenuVol(nuevo);
              setPagina(1);
            }}
            autofiltroCache
          />
          <Title order={4}>📊 Escáner de volumen y flujo institucional (apertura y RVOL)</Title>
          {vista.length ? tabla(datos.columnas_escaner, 'Escáner de volumen') : <Alert variant="light">Ningún activo cumple los filtros actuales.</Alert>}
          <Divider my="xs" />
          <Title order={4}>🔢 Diagnóstico numérico</Title>
          {vista.length ? tabla(datos.columnas_diagnostico, 'Diagnóstico numérico') : <Alert variant="light">Ningún activo cumple los filtros actuales.</Alert>}
          {vista.length ? (
            <BarraGuardarCache
              tickersVisibles={pag.map((f) => String(f.Ticker ?? '').toUpperCase()).filter(Boolean)}
              tickersCompletos={vista.map((f) => String(f.Ticker ?? '').toUpperCase()).filter(Boolean)}
              origen="Volumen e Indicadores"
            />
          ) : null}
          {vista.length > 10 ? (
            <Group justify="space-between" mt="xs">
              <Text size="xs" c="dimmed">
                {vista.length} activos
              </Text>
              <Group gap="xs">
                {totalPaginas > 1 ? <Pagination size="sm" total={totalPaginas} value={paginaSegura} onChange={setPagina} /> : null}
                <Select
                  size="xs"
                  w={100}
                  data={TAMANOS}
                  value={prefs.tamano}
                  onChange={(v) => {
                    cambiar({ tamano: v ?? '25' });
                    setPagina(1);
                  }}
                  aria-label="Activos por página"
                  allowDeselect={false}
                />
              </Group>
            </Group>
          ) : null}
        </>
      ) : null}
    </Stack>
  );
}
