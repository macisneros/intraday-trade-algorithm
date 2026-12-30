import { useEffect, useMemo, useRef, useState } from 'react';
import {
  BaselineSeries,
  CandlestickSeries,
  ColorType,
  CrosshairMode,
  HistogramSeries,
  LineSeries,
  createChart,
  type AutoscaleInfo,
  type IChartApi,
  type IPriceLine,
  type ISeriesApi,
  type LineWidth,
  type UTCTimestamp,
} from 'lightweight-charts';
import type { GraficoResponse, VelaGrafico } from '../api/tipos';
import { COLOR_PERDIENDO, colorVale, leyendaVale, puntosVale, textoVale, valeEnCurso } from './vale';
import { COLOR_OPERACION, colorOperacion, marcasOperacion, operacionVisible, pctEnCurso, pctOperacion, puntosOperacion, textoConUsd, textoEje } from './operacion';
import {
  COLORES,
  COLOR_ATR,
  barrasSqueeze,
  barrasVolumen,
  capasExtra,
  colorFuerza,
  colorRvol,
  coloresPerfil,
  confluenciaExtra,
  decimalesAtr,
  esMarcoDias,
  lineasDePrecio,
  puntosSqueeze,
  sinCompararConSpy,
  sinVelasDesde,
  textoAtr,
  textoFuerza,
  textoRvol,
  type GraficoInferior,
  type SenalGrafico,
  type VelaSupuesta,
} from './formato';
import { clasePar, decimalesPrecio, pasoPrecio, textoPrecio } from '../util/pares';

export interface CapasGrafico {
  vwap: boolean;
  bandas: boolean;
  ema9: boolean;
  ema21: boolean;
  supertrend: boolean;
}

interface Props {
  datos: GraficoResponse;
  capas: CapasGrafico;
  inferior: GraficoInferior;
  nivelesHtf: boolean;
  perfil: boolean;
  /** Modo básico: solo líneas de tus operaciones y de la señal actual. */
  basico?: boolean;
  senal?: SenalGrafico | null;
  /** 👻 Vela supuesta, detrás de la última real. */
  fantasma?: VelaSupuesta | null;
  /** Vela en curso («Precio en vivo»). */
  vivo?: VelaSupuesta | null;
  /** Velas visibles al abrir un activo o marco (como las 120 de Streamlit). */
  velasVisibles?: number;
}

type Serie = ISeriesApi<'Line'> | ISeriesApi<'Histogram'> | ISeriesApi<'Candlestick'> | ISeriesApi<'Baseline'>;

const t = (s: number) => s as UTCTimestamp;

function fmtVol(v: number): string {
  if (v >= 1e9) return `${(v / 1e9).toFixed(2)}B`;
  if (v >= 1e6) return `${(v / 1e6).toFixed(2)}M`;
  if (v >= 1e3) return `${(v / 1e3).toFixed(1)}K`;
  return String(Math.round(v));
}

/** Velas que aún no cierran, en el gráfico inferior: cada una en sus series, encima de las cerradas. */
function pintarExtras(s: Record<string, Serie>, inferior: GraficoInferior, datos: GraficoResponse, vivo: VelaSupuesta | null, fantasma: VelaSupuesta | null) {
  for (const capa of capasExtra(inferior, datos, vivo, fantasma)) {
    const serie = s[capa.clave];
    if (!serie) continue;
    if (capa.tipo === 'linea') serie.applyOptions({ color: capa.color });
    serie.setData(capa.puntos.map((p) => ({ ...p, time: t(p.time) })));
  }
}

/** Panel inferior: solo existe la serie que se ve (así el eje muestra su propio formato). */
function montarInferior(
  chart: IChartApi,
  s: Record<string, Serie>,
  inferior: GraficoInferior,
  datos: GraficoResponse,
  vivo: VelaSupuesta | null,
  fantasma: VelaSupuesta | null,
) {
  for (const clave of [
    ...Object.keys(s).filter((c) => c.startsWith('x')),
    'volumen',
    'squeeze',
    'squeezeOn',
    'votosAlcTotal',
    'votosEstLong',
    'votosBajTotal',
    'votosEstShort',
    'confRaw',
    'confEmaPos',
    'confEmaNeg',
    'atr',
    'rvol',
    'fuerza',
    'operacion',
    'vale',
  ]) {
    if (s[clave]) {
      chart.removeSeries(s[clave]);
      delete s[clave];
    }
  }
  if (inferior === 'volumen') {
    s.volumen = chart.addSeries(HistogramSeries, { priceFormat: { type: 'volume' }, priceLineVisible: false, lastValueVisible: false }, 1);
    s.volumen.setData(barrasVolumen(datos.velas).map((b) => ({ ...b, time: t(b.time) })));
  } else if (inferior === 'squeeze') {
    s.squeeze = chart.addSeries(HistogramSeries, { priceLineVisible: false, lastValueVisible: false }, 1);
    s.squeeze.setData(barrasSqueeze(datos.series.squeeze_mom ?? []).map((b) => ({ ...b, time: t(b.time) })));
    s.squeezeOn = chart.addSeries(
      LineSeries,
      { lineVisible: false, pointMarkersVisible: true, pointMarkersRadius: 2, priceLineVisible: false, lastValueVisible: false, crosshairMarkerVisible: false },
      1,
    );
    s.squeezeOn.setData(puntosSqueeze(datos.squeeze_on).map((b) => ({ ...b, time: t(b.time) })));
  } else if (inferior === 'votos') {
    const votos = datos.votos ?? [];
    const fmtVotos = {
      type: 'custom' as const,
      minMove: 1,
      formatter: (p: number) => String(Math.abs(Math.round(p))),
    };
    const escalaVotos = () => ({ priceRange: { minValue: -10, maxValue: 10 } });
    // Total alcista (verde) debajo de estrategias LONG (azul) -> apilado visual idéntico a Streamlit
    s.votosAlcTotal = chart.addSeries(
      HistogramSeries,
      { color: '#2ca02c', priceFormat: fmtVotos, autoscaleInfoProvider: escalaVotos, priceLineVisible: false, lastValueVisible: false },
      1,
    );
    s.votosAlcTotal.setData(votos.map((v) => ({ time: t(v.time), value: v.alcistas, color: '#2ca02c' })));
    s.votosEstLong = chart.addSeries(
      HistogramSeries,
      { color: '#3b82f6', priceFormat: fmtVotos, priceLineVisible: false, lastValueVisible: false },
      1,
    );
    s.votosEstLong.setData(votos.map((v) => ({ time: t(v.time), value: v.est_long, color: '#3b82f6' })));
    // Total bajista (rojo) debajo de estrategias SHORT (azul)
    s.votosBajTotal = chart.addSeries(
      HistogramSeries,
      { color: '#d9534f', priceFormat: fmtVotos, priceLineVisible: false, lastValueVisible: false },
      1,
    );
    s.votosBajTotal.setData(votos.map((v) => ({ time: t(v.time), value: -v.bajistas, color: '#d9534f' })));
    s.votosEstShort = chart.addSeries(
      HistogramSeries,
      { color: '#3b82f6', priceFormat: fmtVotos, priceLineVisible: false, lastValueVisible: false },
      1,
    );
    s.votosEstShort.setData(votos.map((v) => ({ time: t(v.time), value: -v.est_short, color: '#3b82f6' })));
    s.votosAlcTotal.createPriceLine({ price: 0, color: '#facc15', lineWidth: 2, lineStyle: 0, axisLabelVisible: false, title: '' });
  } else if (inferior === 'confluencia') {
    const conf = datos.confluencia;
    const pts = conf?.puntos ?? [];
    const limY = Math.max(10.5, (conf?.umbral ?? 7) + 1);
    s.confRaw = chart.addSeries(
      LineSeries,
      {
        color: 'rgba(148,163,184,0.65)',
        lineWidth: 1,
        priceLineVisible: false,
        lastValueVisible: false,
        autoscaleInfoProvider: () => ({ priceRange: { minValue: -limY, maxValue: limY } }),
      },
      1,
    );
    s.confRaw.setData(pts.map((p) => ({ time: t(p.time), value: p.conf })));
    s.confEmaPos = chart.addSeries(
      LineSeries,
      { color: '#22c55e', lineWidth: 3, priceLineVisible: false, lastValueVisible: true },
      1,
    );
    s.confEmaPos.setData(pts.map((p) => (p.ema >= 0 ? { time: t(p.time), value: p.ema } : { time: t(p.time) })));
    s.confEmaNeg = chart.addSeries(
      LineSeries,
      { color: '#ef4444', lineWidth: 3, priceLineVisible: false, lastValueVisible: true },
      1,
    );
    s.confEmaNeg.setData(pts.map((p) => (p.ema < 0 ? { time: t(p.time), value: p.ema } : { time: t(p.time) })));
    s.confRaw.createPriceLine({ price: 0, color: '#facc15', lineWidth: 2, lineStyle: 0, axisLabelVisible: false, title: '' });
    if (conf && conf.umbral > 0) {
      s.confRaw.createPriceLine({ price: conf.umbral, color: '#94a3b8', lineWidth: 1, lineStyle: 2, axisLabelVisible: true, title: `+${conf.umbral}` });
      s.confRaw.createPriceLine({ price: -conf.umbral, color: '#94a3b8', lineWidth: 1, lineStyle: 2, axisLabelVisible: true, title: `-${conf.umbral}` });
    }
  }
  // El eje, con el formato de cada panel (también las capas de las velas que aún no cierran).
  const decAtr = decimalesAtr(datos.velas.at(-1)?.close ?? 0, datos.ticker);
  const propio = (formatter: (v: number) => string) => ({ priceFormat: { type: 'custom' as const, minMove: 0.01, formatter } });
  const formato =
    inferior === 'atr'
      ? { priceFormat: { type: 'price' as const, precision: decAtr, minMove: 10 ** -decAtr } }
      : inferior === 'rvol'
        ? propio(textoRvol)
        : inferior === 'fuerza'
          ? propio(textoFuerza)
          : inferior === 'operacion'
            ? propio((v) => textoEje(operacionVisible(datos), v, datos.ticker))
            : inferior === 'vale'
              ? propio(textoVale)
              : {};
  if (inferior === 'rvol' || inferior === 'fuerza') {
    const color = inferior === 'rvol' ? colorRvol : colorFuerza;
    const barras = chart.addSeries(HistogramSeries, { ...formato, priceLineVisible: false, lastValueVisible: true }, 1);
    s[inferior] = barras;
    barras.setData((datos.series[inferior] ?? []).map((p) => ({ time: t(p.time), value: p.value, color: color(p.value) })));
    // Lo normal a esa hora (1x), o igual que el mercado (0).
    barras.createPriceLine({ price: inferior === 'rvol' ? 1 : 0, color: '#94a3b8', lineWidth: 1, lineStyle: 2, axisLabelVisible: false, title: '' });
  }
  if (inferior === 'operacion') {
    const p = operacionVisible(datos);
    const puntos = puntosOperacion(datos);
    const niveles = p && p.cerrada_ts == null ? [p.sl, p.tp].map((v) => (typeof v === 'number' && v > 0 ? pctOperacion(p, v) : null)) : [null, null];
    const linea = chart.addSeries(
      BaselineSeries,
      {
        ...formato,
        baseValue: { type: 'price', price: 0 },
        topLineColor: COLOR_OPERACION.gana,
        topFillColor1: 'rgba(38,166,154,0.30)',
        topFillColor2: 'rgba(38,166,154,0.04)',
        bottomLineColor: COLOR_OPERACION.pierde,
        bottomFillColor1: 'rgba(239,83,80,0.04)',
        bottomFillColor2: 'rgba(239,83,80,0.30)',
        lineWidth: 2,
        priceLineVisible: false,
        lastValueVisible: true,
        // Recién abierta aún no hay línea que trazar.
        pointMarkersVisible: puntos.length < 3,
        // Siempre a la vista el 0 (tu entrada), el Stop y el objetivo.
        autoscaleInfoProvider: (original: () => AutoscaleInfo | null) => {
          const base = original();
          const vistos = [0, ...niveles.filter((v): v is number => v !== null)];
          if (base?.priceRange) vistos.push(base.priceRange.minValue, base.priceRange.maxValue);
          return { ...base, priceRange: { minValue: Math.min(...vistos), maxValue: Math.max(...vistos) } };
        },
      },
      1,
    );
    s.operacion = linea;
    linea.setData(puntos.map((a) => ({ time: t(a.time), value: a.value })));
    linea.createPriceLine({ price: 0, color: '#94a3b8', lineWidth: 1, lineStyle: 2, axisLabelVisible: false, title: '' });
    if (niveles[0] !== null) linea.createPriceLine({ price: niveles[0], color: '#ff5252', lineWidth: 1, lineStyle: 2, axisLabelVisible: true, title: 'Stop' });
    if (niveles[1] !== null) linea.createPriceLine({ price: niveles[1], color: '#00e676', lineWidth: 1, lineStyle: 2, axisLabelVisible: true, title: 'Objetivo' });
  }
  if (inferior === 'vale') {
    const puntos = puntosVale(datos);
    const linea = chart.addSeries(
      BaselineSeries,
      {
        ...formato,
        baseValue: { type: 'price', price: 1 },
        topLineColor: COLOR_OPERACION.gana,
        topFillColor1: 'rgba(38,166,154,0.30)',
        topFillColor2: 'rgba(38,166,154,0.04)',
        bottomLineColor: COLOR_OPERACION.pierde,
        bottomFillColor1: 'rgba(239,83,80,0.04)',
        bottomFillColor2: 'rgba(239,83,80,0.30)',
        lineWidth: 2,
        priceLineVisible: false,
        // Sin dato en la última vela, la etiqueta sería de otra anterior.
        lastValueVisible: puntos.at(-1)?.value != null,
        // Siempre a la vista el 1 (queda lo mismo por ganar que por perder).
        autoscaleInfoProvider: (original: () => AutoscaleInfo | null) => {
          const base = original();
          return { ...base, priceRange: { minValue: Math.min(0, (base?.priceRange?.minValue ?? 0) * 1.1), maxValue: Math.max(1.5, base?.priceRange?.maxValue ?? 0) } };
        },
      },
      1,
    );
    s.vale = linea;
    // Donde no hay dato la línea se corta: la librería uniría los puntos de los lados, y cada tramo lleva el color del
    // punto del que sale.
    const nada = 'rgba(0,0,0,0)';
    const corte = { topLineColor: nada, topFillColor1: nada, topFillColor2: nada, bottomLineColor: nada, bottomFillColor1: nada, bottomFillColor2: nada };
    const perdiendo = { bottomLineColor: COLOR_PERDIENDO, bottomFillColor1: 'rgba(251,146,60,0.04)', bottomFillColor2: 'rgba(251,146,60,0.30)' };
    linea.setData(
      puntos.map((a, i) => {
        if (a.value === null) return { time: t(a.time) };
        const sigue = i + 1 >= puntos.length || puntos[i + 1].value !== null;
        return { time: t(a.time), value: a.value, ...(!sigue ? corte : a.value < 0 ? perdiendo : {}) };
      }),
    );
    if (puntos.some((a) => a.value !== null && a.value < 0))
      linea.createPriceLine({ price: -1, color: '#ff5252', lineWidth: 1, lineStyle: 2, axisLabelVisible: true, title: 'Stop' });
    linea.createPriceLine({ price: 1, color: '#94a3b8', lineWidth: 1, lineStyle: 2, axisLabelVisible: false, title: '' });
  }
  if (inferior === 'atr') {
    s.atr = chart.addSeries(LineSeries, { color: COLOR_ATR, lineWidth: 2, priceLineVisible: false, lastValueVisible: true, ...formato }, 1);
    s.atr.setData((datos.series.atr ?? []).map((p) => ({ time: t(p.time), value: p.value })));
  }
  const comun = { priceLineVisible: false, lastValueVisible: false, crosshairMarkerVisible: false } as const;
  for (const capa of capasExtra(inferior, datos, null, null)) {
    if (capa.tipo === 'barra') {
      s[capa.clave] = chart.addSeries(HistogramSeries, { ...formato, color: capa.color, priceLineVisible: false, lastValueVisible: false }, 1);
    } else if (capa.tipo === 'punto') {
      s[capa.clave] = chart.addSeries(LineSeries, { ...comun, ...formato, lineVisible: false, pointMarkersVisible: true, pointMarkersRadius: capa.clave.startsWith('xOper') ? 4 : 2 }, 1);
    } else {
      const ancho: LineWidth = capa.clave.startsWith('xEma') ? 3 : capa.clave.startsWith('xAtr') || capa.clave.startsWith('xOper') || capa.clave.startsWith('xVale') ? 2 : 1;
      s[capa.clave] = chart.addSeries(LineSeries, { ...comun, ...formato, color: capa.color, lineWidth: ancho, lineStyle: capa.guiones ? 2 : 0 }, 1);
    }
  }
  pintarExtras(s, inferior, datos, vivo, fantasma);
  if (chart.paneSize(0).height >= 60) {
    chart.panes()[1]?.setHeight(130);
  }
}

function aplicarRangoVisible(chart: IChartApi, datos: GraficoResponse, velasVisibles: number): void {
  if (!datos.velas.length) return;
  // Si el usuario arrastró el eje de precios, lightweight-charts desactiva el autoajuste y el nuevo
  // activo quedaría fuera de la vista (otro rango de precio); como en TradingView, se vuelve a ajustar.
  chart.panes().forEach((_, i) => chart.priceScale('right', i).applyOptions({ autoScale: true }));
  if (datos.rango_desde_ts && datos.rango_hasta_ts) {
    const iFrom = datos.velas.findIndex((v) => v.time >= datos.rango_desde_ts!);
    let iTo = datos.velas.length - 1;
    for (let k = datos.velas.length - 1; k >= 0; k -= 1) {
      if (datos.velas[k].time <= datos.rango_hasta_ts!) {
        iTo = k;
        break;
      }
    }
    if (iFrom >= 0 && iTo >= iFrom) {
      chart.timeScale().setVisibleLogicalRange({ from: Math.max(0, iFrom - 1), to: iTo + 2 });
    }
  } else {
    const n = datos.velas.length;
    chart.timeScale().setVisibleLogicalRange({ from: Math.max(0, n - velasVisibles), to: n + 3 });
  }
}

export function GraficoVelas({ datos: publicados, capas, inferior, nivelesHtf, perfil, basico = false, senal = null, fantasma = null, vivo = null, velasVisibles = 120 }: Props) {
  // En 1D y 1W la vela en curso ya está publicada a medias: se quita y en su sitio va la de en vivo o la fantasma.
  const enCurso = esMarcoDias(publicados.marco) ? (vivo?.time ?? fantasma?.time ?? null) : null;
  const datos = useMemo(() => (enCurso === null ? publicados : sinVelasDesde(publicados, enCurso)), [publicados, enCurso]);
  const senalSl = senal?.sl ?? null;
  const senalTp = senal?.tp ?? null;
  const senalDir = senal?.direccion ?? null;
  const contenedor = useRef<HTMLDivElement | null>(null);
  const chartRef = useRef<IChartApi | null>(null);
  const series = useRef<Record<string, Serie>>({});
  const lineas = useRef<IPriceLine[]>([]);
  const claveVista = useRef<string>('');
  const pendienteAlturaRef = useRef(false);
  const pendienteVistaRef = useRef(false);
  const velasVisiblesRef = useRef(velasVisibles);
  velasVisiblesRef.current = velasVisibles;
  const inferiorRef = useRef<GraficoInferior>(inferior);
  const datosRef = useRef<GraficoResponse>(datos);
  datosRef.current = datos;
  const extrasRef = useRef({ vivo, fantasma });
  extrasRef.current = { vivo, fantasma };
  const [vela, setVela] = useState<VelaGrafico | null>(null);
  const [, setRedibujo] = useState(0);

  // Crear el gráfico una vez.
  useEffect(() => {
    if (!contenedor.current) return;
    const chart = createChart(contenedor.current, {
      autoSize: true,
      layout: {
        background: { type: ColorType.Solid, color: COLORES.fondo },
        textColor: '#d1d4dc',
        fontSize: 11,
        panes: { separatorColor: '#2a2e39', enableResize: true },
      },
      grid: {
        vertLines: { color: 'rgba(255,255,255,0.06)', style: 1 },
        horzLines: { color: 'rgba(255,255,255,0.06)', style: 1 },
      },
      crosshair: { mode: CrosshairMode.Normal },
      rightPriceScale: { borderColor: '#2a2e39' },
      timeScale: { borderColor: '#2a2e39', timeVisible: true, secondsVisible: false, rightOffset: 4 },
    });
    chartRef.current = chart;
    const s = series.current;
    s.velas = chart.addSeries(CandlestickSeries, {
      upColor: COLORES.alcista,
      downColor: COLORES.bajista,
      borderVisible: false,
      wickUpColor: COLORES.alcista,
      wickDownColor: COLORES.bajista,
    });
    // En sus propias series: al llegar velas nuevas las cerradas se repintan y estas no se tocan.
    s.vivo = chart.addSeries(CandlestickSeries, {
      upColor: COLORES.alcista,
      downColor: COLORES.bajista,
      borderVisible: false,
      wickUpColor: COLORES.alcista,
      wickDownColor: COLORES.bajista,
    });
    s.fantasma = chart.addSeries(CandlestickSeries, {
      upColor: 'rgba(38,166,154,0.25)',
      downColor: 'rgba(239,83,80,0.25)',
      borderUpColor: '#c4b5fd',
      borderDownColor: '#c4b5fd',
      wickUpColor: '#c4b5fd',
      wickDownColor: '#c4b5fd',
      priceLineColor: '#a78bfa',
      priceLineStyle: 2,
    });
    const linea = (color: string, ancho: LineWidth, estilo = 0) =>
      chart.addSeries(LineSeries, {
        color,
        lineWidth: ancho,
        lineStyle: estilo,
        priceLineVisible: false,
        lastValueVisible: false,
        crosshairMarkerVisible: false,
        visible: false,
      });
    s.vwap = linea(COLORES.vwap, 2);
    s.vwapSup = linea(COLORES.vwapBanda, 1, 2);
    s.vwapInf = linea(COLORES.vwapBanda, 1, 2);
    s.ema9 = linea(COLORES.ema9, 1);
    s.ema21 = linea(COLORES.ema21, 1);
    s.stAlc = linea(COLORES.stAlcista, 2, 1);
    s.stBaj = linea(COLORES.stBajista, 2, 1);

    const redibujar = () => setRedibujo((n) => n + 1);
    chart.timeScale().subscribeVisibleLogicalRangeChange(redibujar);
    chart.subscribeCrosshairMove((param) => {
      const d = (param.seriesData.get(s.vivo) ?? param.seriesData.get(s.velas) ?? param.seriesData.get(s.fantasma)) as { open: number; high: number; low: number; close: number } | undefined;
      if (!d || param.time === undefined) {
        setVela(null);
        return;
      }
      setVela({ time: Number(param.time), open: d.open, high: d.high, low: d.low, close: d.close, volume: 0 });
    });
    const obs = new ResizeObserver(() => {
      const el = contenedor.current;
      const visible = Boolean(el && el.clientWidth > 0 && el.clientHeight >= 60);
      if (visible && chartRef.current) {
        if (pendienteAlturaRef.current) {
          pendienteAlturaRef.current = false;
          chartRef.current.panes()[1]?.setHeight(130);
        }
        if (pendienteVistaRef.current && datosRef.current.velas.length) {
          pendienteVistaRef.current = false;
          const d = datosRef.current;
          claveVista.current = `${d.ticker}|${d.marco}|${d.rango_desde_ts ?? ''}|${d.rango_hasta_ts ?? ''}`;
          aplicarRangoVisible(chartRef.current, d, velasVisiblesRef.current);
        }
      }
      redibujar();
    });
    obs.observe(contenedor.current);
    return () => {
      obs.disconnect();
      chart.remove();
      chartRef.current = null;
      series.current = {};
      lineas.current = [];
    };
  }, []);

  // Datos, líneas de niveles y vista.
  useEffect(() => {
    const chart = chartRef.current;
    const s = series.current;
    if (!chart || !s.velas) return;
    const serie = (clave: keyof GraficoResponse['series']) => (datos.series[clave] ?? []).map((p) => ({ time: t(p.time), value: p.value }));
    const cierre = datos.velas[datos.velas.length - 1]?.close ?? 0;
    // Los decimales de la escala: dos en la bolsa; en criptos y divisas, los suyos.
    const priceFormat = { type: 'price' as const, precision: decimalesPrecio(cierre, datos.ticker), minMove: pasoPrecio(cierre, datos.ticker) };
    for (const serie of [s.velas, s.vivo, s.fantasma, s.vwap, s.vwapSup, s.vwapInf, s.ema9, s.ema21, s.stAlc, s.stBaj]) serie?.applyOptions({ priceFormat });
    s.velas.setData(datos.velas.map((v) => ({ time: t(v.time), open: v.open, high: v.high, low: v.low, close: v.close })));
    s.vwap.setData(serie('vwap'));
    s.vwapSup.setData(serie('vwap_sup'));
    s.vwapInf.setData(serie('vwap_inf'));
    s.ema9.setData(serie('ema9'));
    s.ema21.setData(serie('ema21'));
    s.stAlc.setData(serie('supertrend_alcista'));
    s.stBaj.setData(serie('supertrend_bajista'));
    montarInferior(chart, s, inferiorRef.current, datos, extrasRef.current.vivo, extrasRef.current.fantasma);
    const el = contenedor.current;
    const visible = Boolean(el && el.clientWidth > 0 && el.clientHeight >= 60);
    if (!visible) {
      pendienteAlturaRef.current = true;
    } else {
      pendienteAlturaRef.current = false;
    }
    chart.applyOptions({ timeScale: { timeVisible: !['1D', '1W'].includes(datos.marco) } });

    const velas = s.velas as ISeriesApi<'Candlestick'>;
    for (const l of lineas.current) velas.removePriceLine(l);
    lineas.current = lineasDePrecio(datos, {
      nivelesHtf,
      perfil,
      basico,
      senal: senalDir ? { direccion: senalDir, sl: senalSl, tp: senalTp } : null,
    }).map((l) =>
      velas.createPriceLine({
        price: l.precio,
        color: l.color,
        lineStyle: l.estilo,
        lineWidth: l.ancho as LineWidth,
        lineVisible: l.lineaVisible,
        axisLabelVisible: true,
        title: l.titulo,
      }),
    );

    // Al cambiar de activo, marco o ventana Desde/Hasta se ajusta el zoom; si la pestaña está oculta
    // (`display: none`, ancho 0), se difiere al ResizeObserver al volver a mostrarse para evitar barSpacing=0.5px.
    const clave = `${datos.ticker}|${datos.marco}|${datos.rango_desde_ts ?? ''}|${datos.rango_hasta_ts ?? ''}`;
    if (claveVista.current !== clave && datos.velas.length) {
      if (visible) {
        claveVista.current = clave;
        pendienteVistaRef.current = false;
        aplicarRangoVisible(chart, datos, velasVisibles);
      } else {
        pendienteVistaRef.current = true;
      }
    }
    setRedibujo((x) => x + 1);
  }, [datos, nivelesHtf, perfil, basico, senalDir, senalSl, senalTp, velasVisibles]);

  // Vela en curso: la línea del último precio pasa a ser la suya.
  useEffect(() => {
    const s = series.current;
    if (!s.vivo) return;
    s.vivo.setData(vivo ? [{ time: t(vivo.time), open: vivo.open, high: vivo.high, low: vivo.low, close: vivo.close }] : []);
    s.velas.applyOptions({ priceLineVisible: !vivo, lastValueVisible: !vivo });
  }, [vivo]);

  // 👻 Vela fantasma.
  useEffect(() => {
    const s = series.current.fantasma;
    if (!s) return;
    s.setData(fantasma ? [{ time: t(fantasma.time), open: fantasma.open, high: fantasma.high, low: fantasma.low, close: fantasma.close }] : []);
  }, [fantasma]);

  // Las dos, también en el gráfico inferior.
  useEffect(() => {
    if (series.current.velas) pintarExtras(series.current, inferiorRef.current, datosRef.current, vivo, fantasma);
  }, [vivo, fantasma]);

  // Capas visibles y gráfico inferior.
  useEffect(() => {
    const s = series.current;
    if (!s.velas) return;
    s.vwap.applyOptions({ visible: capas.vwap });
    s.vwapSup.applyOptions({ visible: capas.bandas && !datos.es_swing });
    s.vwapInf.applyOptions({ visible: capas.bandas && !datos.es_swing });
    s.ema9.applyOptions({ visible: capas.ema9 });
    s.ema21.applyOptions({ visible: capas.ema21 });
    s.stAlc.applyOptions({ visible: capas.supertrend });
    s.stBaj.applyOptions({ visible: capas.supertrend });
  }, [capas, datos.es_swing]);

  // Cambio de gráfico inferior (sin tocar el zoom).
  useEffect(() => {
    if (inferiorRef.current === inferior) return;
    inferiorRef.current = inferior;
    if (chartRef.current && series.current.velas) {
      montarInferior(chartRef.current, series.current, inferior, datosRef.current, extrasRef.current.vivo, extrasRef.current.fantasma);
      const el = contenedor.current;
      if (!el || el.clientWidth === 0 || el.clientHeight < 60) {
        pendienteAlturaRef.current = true;
      }
    }
  }, [inferior]);

  // Perfil de volumen: barras horizontales pegadas al borde derecho de las velas (como en Streamlit).
  let barrasPerfil: { top: number; alto: number; ancho: number; color: string }[] = [];
  const velasSerie = series.current.velas as ISeriesApi<'Candlestick'> | undefined;
  const chart = chartRef.current;
  if (perfil && datos.perfil && velasSerie && chart && datos.perfil.centros.length > 1) {
    const p = datos.perfil;
    const maxVol = Math.max(...p.volumen);
    const anchoArea = chart.timeScale().width();
    const paso = Math.abs(p.centros[1] - p.centros[0]);
    const colores = coloresPerfil(p);
    barrasPerfil = p.centros
      .map((c, i) => {
        const y1 = velasSerie.priceToCoordinate(c + paso / 2);
        const y2 = velasSerie.priceToCoordinate(c - paso / 2);
        if (y1 === null || y2 === null || maxVol <= 0) return null;
        return { top: Math.min(y1, y2), alto: Math.max(1, Math.abs(y2 - y1) * 0.9), ancho: (p.volumen[i] / maxVol) * anchoArea * 0.25, color: colores[i] };
      })
      .filter((b): b is { top: number; alto: number; ancho: number; color: string } => b !== null);
  }
  const anchoPrecios = chart ? chart.priceScale('right').width() : 0;
  const altoPanelPrincipal = chart?.panes()[0]?.getHeight();
  const ultCerrada = datos.velas[datos.velas.length - 1];
  const ult = vivo ? { ...vivo, volume: 0 } : ultCerrada;
  const mostrada = vela ?? (ult ? { ...ult } : null);
  // La leyenda sobre una vela que aún no cierra: primero la de en vivo.
  const abierta = !mostrada ? null : vivo?.time === mostrada.time ? vivo : fantasma?.time === mostrada.time ? fantasma : null;
  const volMostrado = !mostrada
    ? 0
    : abierta
      ? ((abierta === vivo ? abierta.abajo?.volumen : abierta.abajo?.volumen_estimado) ?? 0)
      : (datos.velas.find((v) => v.time === mostrada.time)?.volume ?? 0);
  const votoMostrado =
    inferior === 'votos' && mostrada ? (abierta?.abajo?.votos ?? (datos.votos ?? []).find((v) => v.time === mostrada.time) ?? null) : null;
  const confMostrada =
    inferior === 'confluencia' && mostrada
      ? (confluenciaExtra(datos, abierta) ?? (datos.confluencia?.puntos ?? []).find((p) => p.time === mostrada.time) ?? null)
      : null;

  const valorDe = (clave: 'atr' | 'rvol' | 'fuerza') =>
    inferior === clave && mostrada
      ? ((abierta ? abierta.abajo?.[clave] : (datos.series[clave] ?? []).find((p) => p.time === mostrada.time)?.value) ?? null)
      : null;
  const atrMostrado = valorDe('atr');
  const rvolMostrado = valorDe('rvol');
  const fuerzaMostrada = valorDe('fuerza');

  const operacion = inferior === 'operacion' ? operacionVisible(datos) : null;
  const operMostrada =
    !operacion || !mostrada
      ? null
      : abierta
        ? pctEnCurso(operacion, abierta)
        : (puntosOperacion(datos).find((p) => p.time === mostrada.time)?.value ?? null);

  const valeMostrado =
    inferior !== 'vale' || !mostrada
      ? null
      : abierta
        ? valeEnCurso(datos, abierta.close)
        : (puntosVale(datos).find((p) => p.time === mostrada.time)?.value ?? null);

  // Sobre la vela del punto amarillo, también lo que valía.
  const maximoMostrado = operacion && mostrada ? (marcasOperacion(datos, vivo ?? null).maximo.find((p) => p.time === mostrada.time)?.value ?? null) : null;

  const enPrecio = (v: number) => textoPrecio(v, datos.ticker).replace(/[$,]/g, '');

  return (
    <div className="grafico-velas" style={{ position: 'relative' }}>
      <div ref={contenedor} style={{ height: 640, width: '100%' }} data-testid="grafico-velas" />
      {mostrada ? (
        <div className="grafico-leyenda">
          <b>{datos.ticker}</b> · {datos.marco} &nbsp; A <span>{enPrecio(mostrada.open)}</span> Máx <span>{enPrecio(mostrada.high)}</span>{' '}
          Mín <span>{enPrecio(mostrada.low)}</span> C{' '}
          <span style={{ color: mostrada.close >= mostrada.open ? COLORES.alcista : COLORES.bajista }}>{enPrecio(mostrada.close)}</span>
          {clasePar(datos.ticker) === 'divisa' ? null : (
            <>
              {' '}Vol <span>{fmtVol(volMostrado)}</span>
            </>
          )}
          {votoMostrado ? (
            <>
              {' · '}
              <span style={{ color: '#2ca02c' }}>
                ▲ {votoMostrado.alcistas} (Est: {votoMostrado.lst_est_long} | Ind: {votoMostrado.lst_ind_alc})
              </span>
              {' · '}
              <span style={{ color: '#d9534f' }}>
                ▼ {votoMostrado.bajistas} (Est: {votoMostrado.lst_est_short} | Ind: {votoMostrado.lst_ind_baj})
              </span>
            </>
          ) : null}
          {atrMostrado !== null && mostrada ? (
            <>
              {' · '}
              <span style={{ color: COLOR_ATR }}>ATR {textoAtr(atrMostrado, mostrada.close, datos.ticker)}</span>
            </>
          ) : null}
          {rvolMostrado !== null ? (
            <>
              {' · '}
              <span style={{ color: colorRvol(rvolMostrado) }}>RVOL {textoRvol(rvolMostrado)}</span>
            </>
          ) : null}
          {fuerzaMostrada !== null ? (
            <>
              {' · '}
              <span style={{ color: colorFuerza(fuerzaMostrada) }}>
                {sinCompararConSpy(datos.ticker) ? 'Lleva' : 'Frente al SPY'} {textoFuerza(fuerzaMostrada)}
              </span>
            </>
          ) : null}
          {valeMostrado !== null ? (
            <>
              {' · '}
              <span style={{ color: colorVale(valeMostrado) }}>{leyendaVale(valeMostrado)}</span>
            </>
          ) : null}
          {operacion && operMostrada !== null ? (
            <>
              {' · '}
              <span style={{ color: colorOperacion(operMostrada) }}>Tu operación {textoConUsd(operacion, operMostrada, datos.ticker)}</span>
              {maximoMostrado !== null ? (
                <span style={{ color: COLOR_OPERACION.maximo }}> · Máximo {textoConUsd(operacion, maximoMostrado, datos.ticker)}</span>
              ) : null}
            </>
          ) : null}
          {confMostrada ? (
            <>
              {' · '}
              <span>Conf {confMostrada.conf.toFixed(2)}</span>
              {' · '}
              <span style={{ color: confMostrada.ema >= 0 ? '#22c55e' : '#ef4444' }}>
                EMA {datos.confluencia?.periodo_ema ?? 9}: {confMostrada.ema.toFixed(2)}
              </span>
            </>
          ) : null}
        </div>
      ) : null}
      {barrasPerfil.length ? (
        <div
          className="grafico-perfil"
          style={{ right: anchoPrecios, height: altoPanelPrincipal ? `${altoPanelPrincipal}px` : '100%' }}
          aria-hidden
        >
          {barrasPerfil.map((b, i) => (
            <div key={i} style={{ position: 'absolute', right: 0, top: b.top, height: b.alto, width: b.ancho, background: b.color }} />
          ))}
        </div>
      ) : null}
    </div>
  );
}
