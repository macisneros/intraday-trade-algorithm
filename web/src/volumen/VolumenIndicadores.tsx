import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { Alert, Divider, Group, Loader, Pagination, SegmentedControl, Select, Stack, Text, TextInput, Title } from '@mantine/core';
import { obtenerVolumen } from '../api/cliente';
import { MARCOS_TEMPORALES, type VolumenResponse } from '../api/tipos';
import { useEventosWs } from '../api/useEventosWs';
import { BarraGuardarCache } from '../cache/TickerCache';
import { ordenarFilas, type DireccionOrden } from '../radar/formato';
import { TablaRadar } from '../radar/TablaRadar';
import { MenuTabla } from '../tablas/MenuTabla';
import { aplicarFiltrosYOrden } from '../tablas/motorFiltros';
import { useEstadoMenuTabla } from '../tablas/useEstadoMenuTabla';
import { filtrarVolumen } from './formato';

const CLAVE_PREFS = 'warren.volumen';
const REFRESCO_MS = 60_000;
const TAMANOS = ['10', '25', '50', 'Todos'];

interface Prefs {
  marco: string;
  tamano: string;
}

function prefsIniciales(): Prefs {
  try {
    const p = JSON.parse(window.localStorage.getItem(CLAVE_PREFS) ?? '{}') as Partial<Prefs>;
    return {
      marco: (MARCOS_TEMPORALES as readonly string[]).includes(String(p.marco)) ? String(p.marco) : '5m',
      tamano: TAMANOS.includes(String(p.tamano)) ? String(p.tamano) : '25',
    };
  } catch {
    return { marco: '5m', tamano: '25' };
  }
}

export function VolumenIndicadores({ versionAjustes = 0 }: { versionAjustes?: number }) {
  const [prefs, setPrefs] = useState<Prefs>(prefsIniciales);
  const [datos, setDatos] = useState<VolumenResponse | null>(null);
  const [cargando, setCargando] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [busqueda, setBusqueda] = useState('');
  const [regimen, setRegimen] = useState<string | null>(null);
  const [orden, setOrden] = useState<{ col: string | null; dir: DireccionOrden }>({ col: null, dir: 'desc' });
  const [menuVol, setMenuVol] = useEstadoMenuTabla('tab2_vol_diag');
  const [pagina, setPagina] = useState(1);
  const abortRef = useRef<AbortController | null>(null);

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
      abortRef.current?.abort();
      const ctrl = new AbortController();
      abortRef.current = ctrl;
      if (!silencioso) setCargando(true);
      try {
        const r = await obtenerVolumen(prefs.marco, ctrl.signal);
        if (!ctrl.signal.aborted) {
          setDatos(r);
          setError(null);
        }
      } catch (e) {
        if ((e as Error).name !== 'AbortError') setError(e instanceof Error ? e.message : 'No se pudo cargar.');
      } finally {
        if (!ctrl.signal.aborted) setCargando(false);
      }
    },
    [prefs.marco],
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
    void cargar(true);
    const id = window.setTimeout(() => void cargar(true), 5000);
    return () => window.clearTimeout(id);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [versionAjustes]);

  const regimenes = useMemo(
    () => [...new Set((datos?.filas ?? []).map((f) => String(f.Regimen ?? '')).filter((r) => r && r !== '-'))].sort(),
    [datos],
  );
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
    const base = filtrarVolumen(datos?.filas ?? [], busqueda, regimen);
    const trasMenu = aplicarFiltrosYOrden(base, menuVol, (f, col) => f[col]);
    return orden.col ? ordenarFilas(trasMenu, orden.col, orden.dir) : trasMenu;
  }, [datos, busqueda, regimen, menuVol, orden]);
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
          <TextInput
            label="Buscar activo"
            placeholder="Ticker…"
            value={busqueda}
            onChange={(e) => {
              setBusqueda(e.currentTarget.value);
              setPagina(1);
            }}
            w={160}
          />
          <Select
            label="Régimen"
            placeholder="Todos"
            data={regimenes}
            value={regimen}
            onChange={(v) => {
              setRegimen(v);
              setPagina(1);
            }}
            clearable
            w={200}
          />
          {cargando ? <Loader size="xs" mb={10} /> : null}
        </Group>
        <SegmentedControl
          size="xs"
          data={[...MARCOS_TEMPORALES]}
          value={prefs.marco}
          onChange={(m) => {
            cambiar({ marco: m });
            setPagina(1);
          }}
          aria-label="Marco temporal"
        />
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
