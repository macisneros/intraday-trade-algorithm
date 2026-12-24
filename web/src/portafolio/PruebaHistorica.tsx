import { useState } from 'react';
import { Alert, Select, Text, Tooltip } from '@mantine/core';
import type { FilaRadar, ParametrosOptimizar, PortafolioResponse, PruebaHistoricaResponse } from '../api/tipos';
import { TablaRadar } from '../radar/TablaRadar';
import { usePersistente } from '../util/usePersistente';
import { CampoPct } from './CampoPct';
import { columnasPortafolio } from './formato';
import { GraficoLineas } from './GraficoLineas';
import { MarcoAnalisis } from './MarcoAnalisis';
import { nombreReparto, sinOpiniones } from './optimizar';
import { useAnalisis } from './useAnalisis';

const COLS = ['Reparto', 'Ganancia al año', 'Ganancia total', 'Volatilidad', 'Sharpe', 'Caída máx.', 'Beta', 'Rotación al año', 'Comisiones'];
const SERIES = [
  { clave: 'optimo', color: '#338ced' },
  { clave: 'iguales', color: '#00a888' },
  // La referencia, en gris: lo que se compara son los otros dos.
  { clave: 'spy', color: '#a3a3a3' },
] as const;
const pct = (v: number) => `${v >= 0 ? '+' : ''}${v.toFixed(1)} %`;

interface Opciones {
  cada: 'mes' | 'trimestre';
  coste: number;
}
const esOpciones = (v: unknown): v is Opciones => {
  const o = v as Opciones | null;
  return (o?.cada === 'mes' || o?.cada === 'trimestre') && Number.isFinite(o.coste) && o.coste >= 0 && o.coste <= 5;
};

function Resumen({ r }: { r: PruebaHistoricaResponse }) {
  const anual = (clave: string) => Number(r.filas.find((f) => f.clave === clave)?.['Ganancia al año'] ?? 0);
  const [o, i, s] = [anual('optimo'), anual('iguales'), anual('spy')];
  const [aSpy, aIguales] = [o > s, o > i];
  return (
    <Alert color={aSpy && aIguales ? 'teal' : aSpy || aIguales ? 'yellow' : 'orange'} variant="light" p="xs">
      <Text size="sm">
        <b>
          {aSpy ? 'Ganó más que el SPY' : 'No ganó más que el SPY'} {aSpy === aIguales ? (aSpy ? 'y que' : 'ni que') : aIguales ? 'pero sí más que' : 'pero no más que'} repartir por igual
        </b>
        : óptimo {pct(o)} al año, SPY {pct(s)}, pesos iguales {pct(i)}. Ganó al SPY en {r.meses_ganados} de {r.meses} meses.
      </Text>
      <Text size="xs" c="dimmed">
        La comparación justa es con «Pesos iguales»: hoy ya sabemos qué activos aguantaron estos años, y esa ventaja la tienen los dos, pero
        no el SPY.
      </Text>
    </Alert>
  );
}

/** 🧪 Qué habría pasado siguiendo el optimizador todos estos años, contra el SPY. */
export function PruebaHistorica({ datos, prefs }: { datos: PortafolioResponse; prefs: Required<ParametrosOptimizar> }) {
  const [op, setOp] = usePersistente<Opciones>('warren.portafolio.prueba', { cada: 'trimestre', coste: 0.05 }, esOpciones);
  const [cursor, setCursor] = useState<number | null>(null);
  const { r, viejo, cargando, error, reintentar } = useAnalisis<PruebaHistoricaResponse>('prueba', datos, sinOpiniones(prefs), { ...op });
  const series = (que: 'curvas' | 'caidas') => (r ? SERIES.map((s) => ({ nombre: nombreReparto(s.clave), color: s.color, valores: r[que][s.clave], principal: s.clave === 'optimo' })) : []);
  const filas = (r?.filas ?? []).map((f) => ({ ...f, Reparto: nombreReparto(f.clave) }));
  return (
    <MarcoAnalisis
      texto={`Repite el pasado con «${nombreReparto(prefs.objetivo)}»: cada cierto tiempo vuelve a calcular los pesos usando solo los días anteriores y paga comisiones. Los activos son los de este portafolio. Usa hasta 5 años, que se piden a Yahoo una vez al día. El pasado no se repite: no es recomendación de inversión.`}
      controles={
        <>
          <Tooltip label="Cada cuánto se vuelven a calcular los pesos y se ajusta el portafolio." multiline w={280} withArrow openDelay={300}>
            <Select
              label="Reajustar cada"
              w={140}
              allowDeselect={false}
              data={[
                { value: 'mes', label: 'Mes' },
                { value: 'trimestre', label: 'Trimestre' },
              ]}
              value={op.cada}
              onChange={(v) => v && setOp({ ...op, cada: v as Opciones['cada'] })}
            />
          </Tooltip>
          <CampoPct
            titulo="Coste por operar"
            ayuda="Comisión y diferencia entre compra y venta, en % de lo que se mueve en cada ajuste."
            valor={op.coste}
            max={5}
            paso={0.01}
            onCambio={(v) => setOp({ ...op, coste: v })}
          />
        </>
      }
      cargando={cargando}
      viejo={viejo}
      error={error}
      reintentar={reintentar}
      avisos={r?.avisos}
    >
      {r ? (
        <>
          <Resumen r={r} />
          <GraficoLineas titulo="Ganancia acumulada" fechas={r.fechas} series={series('curvas')} alto={320} cursor={cursor} onCursor={setCursor} />
          <GraficoLineas titulo="Caída desde el máximo" fechas={r.fechas} series={series('caidas')} alto={180} cursor={cursor} onCursor={setCursor} />
          <TablaRadar
            columnas={columnasPortafolio(COLS)}
            filas={filas as unknown as FilaRadar[]}
            umbralEspacioPct={50}
            umbralEspacioAtr={1.5}
            etiqueta="Prueba histórica"
            deshabilitarOrdenCabecera
          />
          <Text size="xs" c="dimmed">
            Del {r.desde} al {r.hasta}, con {r.cambios} {r.cambios === 1 ? 'ajuste' : 'ajustes'}.
            {r.ventas.length ? ` ${r.ventas.join(', ')} ${r.ventas.length === 1 ? 'cuenta' : 'cuentan'} como venta todo el tiempo.` : ''}
          </Text>
        </>
      ) : null}
    </MarcoAnalisis>
  );
}
