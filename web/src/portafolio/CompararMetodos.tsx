import { useState } from 'react';
import { Alert, Button, Text } from '@mantine/core';
import type { ComparacionMetodos, FilaRadar, ParametrosOptimizar, PortafolioResponse } from '../api/tipos';
import { TablaRadar } from '../radar/TablaRadar';
import { columnasPortafolio } from './formato';
import { MapaRiesgo } from './MapaRiesgo';
import { MarcoAnalisis } from './MarcoAnalisis';
import { nombreReparto } from './optimizar';
import { TablaConOrden } from './TablaConOrden';
import { useAnalisis } from './useAnalisis';

const COLS = ['Nº', 'Método', 'Rend. no visto', 'Sharpe no visto', 'Rend. anual', 'Volatilidad', 'Sharpe', 'Caída máx.', 'Diversificación'];

const medida = (f: object, id: string) => Number((f as FilaRadar)[id]);

/** 📊 Todos los métodos de ⚖️ Optimizar de una vez. */
export function CompararMetodos({ datos, prefs }: { datos: PortafolioResponse; prefs: Required<ParametrosOptimizar> }) {
  const [verPesos, setVerPesos] = useState(false);
  // El objetivo elegido no cambia la comparación: están todos.
  const { r, viejo, cargando, error, reintentar } = useAnalisis<ComparacionMetodos>('comparar', datos, { ...prefs, objetivo: 'sharpe' });
  const filas = (r?.filas ?? []).map((f, i) => ({ ...f, 'Nº': i + 1, Método: nombreReparto(f.clave) }));
  const conNoVisto = Boolean(r?.dias_no_vistos);
  const tickers = Object.keys(r?.filas[0]?.pesos ?? {});
  return (
    <MarcoAnalisis
      texto="Todos los métodos de ⚖️ Optimizar a la vez, con los mismos activos y tus mismos límites. Se basa en el pasado, que no se repite: no es recomendación de inversión."
      cargando={cargando}
      viejo={viejo}
      error={error}
      reintentar={reintentar}
      avisos={r?.avisos}
    >
      {r ? (
        <>
          {r.sin_margen ? (
            <Alert color="yellow" variant="light" p="xs">
              <Text size="sm">{r.sin_margen}</Text>
            </Alert>
          ) : null}
          <MapaRiesgo
            metodos={filas.map((f) => ({ clave: f.clave, nombre: f.Método, numero: f['Nº'], x: medida(f, 'Volatilidad'), y: medida(f, 'Rend. anual') }))}
            frontera={r.frontera}
            activos={r.activos}
          />
          <TablaConOrden
            tablaKey="portafolio_metodos"
            columnas={columnasPortafolio(COLS.filter((c) => conNoVisto || !c.includes('no visto')))}
            filas={filas as unknown as FilaRadar[]}
            etiqueta="Comparación de métodos"
          />
          <Text size="xs" c="dimmed">
            Histórico del {r.desde} al {r.hasta} ({r.dias} días).
            {conNoVisto
              ? ` Fíjate sobre todo en «no visto»: son los últimos ${r.dias_no_vistos} días, que no se usaron para elegir los pesos. Son pocos, así que diferencias pequeñas no dicen nada.`
              : ''}
          </Text>
          <Button size="compact-xs" variant="default" w="fit-content" onClick={() => setVerPesos((v) => !v)} aria-expanded={verPesos}>
            {verPesos ? 'Ocultar los pesos ▴' : 'Ver los pesos de cada método ▾'}
          </Button>
          {verPesos ? (
            <TablaRadar
              columnas={[
                ...columnasPortafolio(['Ticker']),
                ...filas.map((f) => ({ id: f.clave, etiqueta: f.Método, ayuda: `Parte del dinero que pone en cada activo «${f.Método}».`, formato: '%.1f %' })),
              ]}
              filas={tickers.map((t) => ({ Ticker: t, ...Object.fromEntries(filas.map((f) => [f.clave, f.pesos[t]])) })) as FilaRadar[]}
              umbralEspacioPct={50}
              umbralEspacioAtr={1.5}
              etiqueta="Pesos de cada método"
              deshabilitarOrdenCabecera
            />
          ) : null}
        </>
      ) : null}
    </MarcoAnalisis>
  );
}
