import { Alert, Button, Group, Text } from '@mantine/core';
import type { FilaRadar, ParametrosOptimizar, PortafolioResponse, RadiografiaPortafolio, Solvencia } from '../api/tipos';
import { TablaRadar } from '../radar/TablaRadar';
import { columnasPortafolio } from './formato';
import { MapaCorrelaciones } from './MapaCorrelaciones';
import { MarcoAnalisis } from './MarcoAnalisis';
import { nombreReparto, sinOpiniones } from './optimizar';
import { TablaConOrden } from './TablaConOrden';
import { useAnalisis } from './useAnalisis';

const COLS_RESUMEN = ['Reparto', 'Beta', 'Si el SPY cae 10 %', 'Movido por el mercado', 'Volatilidad', 'Riesgo quitado', 'Apuestas distintas'];
const SIN_PARAMS = {};

/** 🔍 De qué depende el riesgo del portafolio y si sus empresas pueden pagar sus deudas. */
export function RadiografiaRiesgo({ datos, prefs }: { datos: PortafolioResponse; prefs: Required<ParametrosOptimizar> }) {
  const { r, viejo, cargando, error, reintentar } = useAnalisis<RadiografiaPortafolio>('radiografia', datos, sinOpiniones(prefs));
  // Aparte: la primera vez pide los balances a Yahoo y tarda unos segundos más.
  const balances = useAnalisis<{ solvencia: Record<string, Solvencia> }>('solvencia', datos, SIN_PARAMS);
  const z = balances.r?.solvencia ?? {};
  // En Replay no hay: serían los balances de ahora, no los de entonces.
  const conZ = !datos.modo_replay;
  const filas = (r?.filas ?? []).map((f) => {
    const s = z[String(f.Ticker)];
    return { ...f, 'Altman Z': s?.z ?? null, Solvencia: s?.zona ?? (balances.cargando ? '…' : 'Sin datos'), Balance: s?.ejercicio ?? '' };
  });
  const hayVentas = filas.some((f) => (f as FilaRadar).Dirección === 'Venta');
  const enPeligro = filas.filter((f) => f.Solvencia.startsWith('🔴') && (f as FilaRadar).Dirección !== 'Venta').map((f) => String((f as FilaRadar).Ticker));
  return (
    <MarcoAnalisis
      texto="Cuánto depende este portafolio del mercado, qué activos son casi la misma apuesta y si sus empresas pueden pagar sus deudas (Altman Z). «Óptimo» es el reparto que saldría ahora con lo que tienes elegido en ⚖️ Optimizar."
      cargando={cargando}
      viejo={viejo}
      error={error}
      reintentar={reintentar}
      avisos={r?.avisos}
    >
      {r ? (
        <>
          <TablaRadar
            columnas={columnasPortafolio(COLS_RESUMEN)}
            filas={r.resumen.map((f) => ({ ...f, Reparto: nombreReparto(f.clave) })) as unknown as FilaRadar[]}
            umbralEspacioPct={50}
            umbralEspacioAtr={1.5}
            etiqueta="Riesgo de cada reparto"
            deshabilitarOrdenCabecera
          />
          {r.grupos.map((g) => (
            <Alert key={g.tickers.join()} color="yellow" variant="light" p="xs">
              <Text size="sm">
                <b>{g.tickers.join(', ')}</b> {g.sectores.length > 1 ? `son de sectores distintos (${g.sectores.join(', ')}) pero ` : ''}se mueven casi igual (
                {g.correlacion.toFixed(2)}): cuentan casi como una sola apuesta.
              </Text>
            </Alert>
          ))}
          {conZ && enPeligro.length ? (
            <Alert color="red" variant="light" p="xs">
              <Text size="sm">
                Según su último balance, riesgo de no poder pagar sus deudas: <b>{enPeligro.join(', ')}</b>.
              </Text>
            </Alert>
          ) : null}
          <TablaConOrden
            tablaKey="portafolio_riesgo"
            columnas={columnasPortafolio([
              'Ticker',
              'Sector',
              ...(hayVentas ? ['Dirección'] : []),
              'Beta',
              'Movido por el mercado',
              'Volatilidad',
              ...(conZ ? ['Altman Z', 'Solvencia', 'Balance'] : []),
            ])}
            filas={filas as unknown as FilaRadar[]}
            etiqueta="Riesgo de cada activo"
          />
          {conZ && balances.error ? (
            <Group gap="sm">
              <Text size="xs" c="dimmed">
                No se pudieron mirar los balances: {balances.error}
              </Text>
              <Button size="compact-xs" variant="default" onClick={balances.reintentar}>
                Reintentar
              </Button>
            </Group>
          ) : null}
          <MapaCorrelaciones c={r.correlaciones} />
          <Text size="xs" c="dimmed">
            Con los cierres del {r.desde} al {r.hasta} ({r.dias} días). En una caída fuerte del mercado, los activos suelen parecerse más
            entre sí de lo que se ve aquí.
          </Text>
        </>
      ) : null}
    </MarcoAnalisis>
  );
}
