import { useMemo } from 'react';
import { Alert, Button, Stack, Text, Title } from '@mantine/core';
import type { CandidatosPortafolio as Respuesta, FilaRadar, ParametrosOptimizar, ParametrosPortafolio, PortafolioResponse } from '../api/tipos';
import { TablaRadar } from '../radar/TablaRadar';
import { MenuTabla } from '../tablas/MenuTabla';
import { aplicarFiltrosYOrden } from '../tablas/motorFiltros';
import { useEstadoMenuTabla } from '../tablas/useEstadoMenuTabla';
import { usePagina } from '../util/usePagina';
import { columnasPortafolio, datoCriterio } from './formato';
import { MarcoAnalisis } from './MarcoAnalisis';
import { useAnalisis } from './useAnalisis';

const COLS_QUITAR = ['Ticker', 'Sector', 'Al quitarlo', 'Cambio de volatilidad', 'Correlación con el resto', 'Cambio de Sharpe', 'Rend. de más', 'Margen de error'];
const COLS_APORTE = ['Qué aporta', 'Cambio de volatilidad', 'Correlación', 'Cambio de Sharpe', 'Rend. de más', 'Margen de error'];

/** «Añadir activos» y «Excluir activos», para cambiarlas desde las filas. */
export interface Listas {
  elegidos: Pick<ParametrosPortafolio, 'a_mano' | 'excluidos'>;
  cambiar: (nuevo: Pick<ParametrosPortafolio, 'a_mano' | 'excluidos'>) => void;
}
const FUERA = 'Fuera del portafolio';
const valor = (f: FilaRadar, col: string) => f[col];
const sin = (lista: string[], t: string) => lista.filter((x) => x !== t);

function BotonFila({ texto, ticker, hecho, color, onClick }: { texto: string; ticker: string; hecho: boolean; color?: string; onClick: () => void }) {
  return (
    <Button size="compact-xs" variant="light" color={color} disabled={hecho} aria-label={`${texto} ${ticker}`} onClick={onClick}>
      {texto}
    </Button>
  );
}

/** Los que se quedaron fuera, con su motivo y, si se pudo calcular, qué cambiaría al ponerlos (delante, lo que más riesgo quita). */
function filasFuera(datos: PortafolioResponse, aportes: FilaRadar[]): FilaRadar[] {
  const dentro = new Set(datos.filas.map((f) => String(f.Ticker)));
  const fuera = new Map(datos.descartados.map(({ Motivo, ...f }) => [String(f.Ticker), { ...f, 'Por qué no está': Motivo } as FilaRadar]));
  const conAporte = aportes.filter((f) => !dentro.has(String(f.Ticker))).map((f) => ({ ...f, ...fuera.get(String(f.Ticker)) }) as FilaRadar);
  const vistos = new Set(conAporte.map((f) => String(f.Ticker)));
  return [...conAporte, ...[...fuera.values()].filter((f) => !vistos.has(String(f.Ticker)))];
}

/** Con su menú de filtros y orden; sin orden puesto, el de `filasFuera`. */
function Tabla({ datos, aportes, listas }: { datos: PortafolioResponse; aportes: FilaRadar[] | null; listas: Listas }) {
  const { elegidos, cambiar } = listas;
  const [menu, setMenu] = useEstadoMenuTabla('portafolio_fuera');
  const [, irAPagina] = usePagina(FUERA);
  const columnas = useMemo(
    () => columnasPortafolio(['Ticker', 'Sector', 'Por qué no está', ...(datos.columnas_criterio ?? []).map(datoCriterio), ...(aportes ? COLS_APORTE : [])]),
    [datos, aportes],
  );
  const filas = useMemo(
    () => filasFuera(datos, aportes ?? []).map((f) => ({ ...f, ...Object.fromEntries((datos.columnas_criterio ?? []).map((k) => [datoCriterio(k), f[k]])) }) as FilaRadar),
    [datos, aportes],
  );
  const vista = useMemo(() => {
    // Lo que aún se calcula y los criterios que ya no están elegidos no tienen datos: su filtro dejaría la tabla vacía.
    const conDato = <R extends { col: string }>(reglas: R[]) => reglas.filter((r) => filas.some((f) => (f[r.col] ?? null) !== null));
    return aplicarFiltrosYOrden(filas, { ord: conDato(menu.ord), flt: conDato(menu.flt) }, valor);
  }, [filas, menu]);
  return (
    <>
      <MenuTabla
        tablaKey="portafolio_fuera"
        columnas={columnas}
        filas={filas}
        obtenerValor={valor}
        estado={menu}
        onChange={(m) => {
          irAPagina(1);
          setMenu(m);
        }}
      />
      {vista.length ? (
        <TablaRadar
          key={JSON.stringify(menu)} // Con otros filtros u otro orden, desde la primera página.
          columnas={columnas}
          filas={vista}
          umbralEspacioPct={50}
          umbralEspacioAtr={1.5}
          etiqueta={FUERA}
          paginar
          deshabilitarOrdenCabecera
          accion={{
            ayuda: 'Lo mete en el portafolio, además de los que ya están. Es lo mismo que ponerlo arriba en «Añadir activos».',
            celda: (t) => (
              <BotonFila
                texto="Añadir"
                ticker={t}
                hecho={elegidos.a_mano.includes(t)}
                onClick={() => cambiar({ a_mano: [...sin(elegidos.a_mano, t), t], excluidos: sin(elegidos.excluidos, t) })}
              />
            ),
          }}
        />
      ) : (
        <Alert variant="light">Ningún activo cumple los filtros actuales.</Alert>
      )}
    </>
  );
}

/** Los de dentro sin los que mejoraría. */
function Quitar({ filas, datos, listas }: { filas: FilaRadar[]; datos: PortafolioResponse; listas: Listas }) {
  const { elegidos, cambiar } = listas;
  const dentro = new Set(datos.filas.map((f) => String(f.Ticker)));
  // Los que solo están porque se añadieron se quitan de esa lista: no hace falta excluirlos.
  const soloAnadido = (t: string) => Boolean(datos.a_mano?.includes(t));
  return (
    <>
      <Title order={6}>➖ Podrías quitar ({filas.length})</Title>
      <Text size="xs" c="dimmed">
        {filas.length
          ? 'Lo que cambiaría sin cada uno, con su dinero repartido entre los demás. Ve de uno en uno: al quitar uno, cambia lo que aportan los demás.'
          : 'Ninguno: sin cualquiera de ellos, el riesgo no bajaría.'}
      </Text>
      {filas.length ? (
        <TablaRadar
          columnas={columnasPortafolio(COLS_QUITAR)}
          filas={filas}
          umbralEspacioPct={50}
          umbralEspacioAtr={1.5}
          etiqueta="Podrías quitar"
          paginar
          deshabilitarOrdenCabecera
          accion={{
            ayuda: 'Lo quita del portafolio, sin que entre otro en su sitio. Para que vuelva, bórralo arriba de «Excluir activos» o, si lo habías añadido tú, añádelo otra vez.',
            celda: (t) => (
              <BotonFila
                texto="Excluir"
                ticker={t}
                color="red"
                hecho={!dentro.has(t) || elegidos.excluidos.includes(t) || (soloAnadido(t) && !elegidos.a_mano.includes(t))}
                onClick={() => cambiar({ a_mano: sin(elegidos.a_mano, t), excluidos: soloAnadido(t) ? elegidos.excluidos : [...elegidos.excluidos, t] })}
              />
            ),
          }}
        />
      ) : null}
    </>
  );
}

interface Props {
  datos: PortafolioResponse;
  prefs: Required<ParametrosOptimizar>;
  listas: Listas;
}

function ConAporte({ datos, prefs, listas }: Props) {
  const venta = datos.direccion === 'Solo ventas';
  const { r, viejo, cargando, error, reintentar } = useAnalisis<Respuesta>(
    'candidatos',
    datos,
    { periodo: prefs.periodo, tasa_libre: prefs.tasa_libre },
    { hacia: venta ? 'VENTA' : 'COMPRA' },
    // Los del Radar, y los que ya tienen datos: uno recién añadido tarda un poco en tenerlos.
    [datos.radar_por_sector.map((f) => f.Activos).sort(), datos.descartados.map((f) => f.Ticker).sort()],
  );
  return (
    <Stack gap="sm">
      <MarcoAnalisis
        texto="Qué cambiaría en tu portafolio al quitar o añadir un activo. Se basa en el pasado, que no se repite: no es recomendación de inversión."
        cargando={cargando}
        viejo={viejo}
        error={error}
        reintentar={reintentar}
        avisos={r?.avisos}
      >
        {r ? (
          <Text size="sm">
            Volatilidad de ahora: <b>{r.volatilidad.toFixed(1)} %</b> al año{' '}
            {r.hay_actual ? 'arriesgando lo mismo en cada activo hasta su Stop' : 'repartiendo lo mismo a cada activo'}.
          </Text>
        ) : null}
      </MarcoAnalisis>
      <Stack gap="sm" style={viejo ? { opacity: 0.5 } : undefined}>
        {r && datos.filas.length > 2 ? <Quitar filas={r.quitar} datos={datos} listas={listas} /> : null}
        {datos.descartados.length ? (
          <>
            <Title order={6}>➕ Fuera del portafolio ({datos.descartados.length})</Title>
            <Text size="xs" c="dimmed">
              Los activos de tu radar que no entraron, y qué cambiaría al poner un 10 % en cada uno como {venta ? 'venta' : 'compra'}, de más a menos riesgo que quita.
            </Text>
            {/* La lista no espera al cálculo ni depende de que salga bien. */}
            <Tabla datos={datos} aportes={error ? null : (r?.filas ?? [])} listas={listas} />
          </>
        ) : null}
      </Stack>
      {r ? (
        <Text size="xs" c="dimmed">
          El riesgo se estima bien con el histórico; el rendimiento, muy mal: por eso «rindió de más» o «de menos» solo sale si pasa de su
          margen de error. Con los cierres del {r.desde} al {r.hasta} ({r.dias} días).
        </Text>
      ) : null}
    </Stack>
  );
}

/** 🔄 Los de dentro que convendría quitar (con 3 o más) y los del Radar que no están: por qué, y qué cambiaría al sumar cada uno (con 2 o más dentro). */
export function CandidatosPortafolio({ datos, prefs, listas }: Props) {
  return datos.filas.length > 1 ? <ConAporte datos={datos} prefs={prefs} listas={listas} /> : <Tabla datos={datos} aportes={null} listas={listas} />;
}
