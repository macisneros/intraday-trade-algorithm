import { describe, expect, it } from 'vitest';
import type { GraficoResponse, PosicionGrafico } from '../api/tipos';
import { puntosVale, resumenVale, sueltosVale, valeEnCurso } from './vale';

const vela = (time: number, close: number) => ({ time, open: close, high: close, low: close, close, volume: 1 });
const niveles = [{ nombre: 'máx. de ayer', valor: 27.09 }, { nombre: 'mín. de ayer', valor: 26 }];
const grafico = (posiciones: Partial<PosicionGrafico>[] = [], extra: Partial<GraficoResponse> = {}) =>
  ({
    ticker: 'SMCI', marco: '5m', velas: [vela(0, 26.5), vela(300, 26.86), vela(600, 27.2)], ultimo_cierre: 26.86,
    posiciones: posiciones.map((p) => ({ direccion: 'LONG', ficticia: false, entrada: 26.86, sl: 26.6, tp: null, cantidad: 10, id: 'a', desde_ts: 310, ...p })),
    vale: {
      direccion: 'COMPRA', dias: [{ time: 0, niveles }], ahora: niveles, propuestos: { a: 26.5 },
      stops: [0, 300, 600].map((time) => ({ time, compra: 0.2, venta: 0.4 })),
    },
    ...extra,
  }) as unknown as GraficoResponse;

describe('¿Vale la pena?', () => {
  it('con tu operación: lo que queda hasta el freno entre lo que hay hasta tu Stop', () => {
    const d = grafico([{}]);
    const p = puntosVale(d);
    expect(p.map((x) => x.time)).toEqual([300, 600]);
    expect(p[0].value).toBeCloseTo(0.23 / 0.26);
    expect(p[1].value).toBeNull(); // por encima de todos los niveles
    const r = resumenVale(d, null)!;
    expect(r.texto).toBe('Con tu operación, a $26.86: hasta el máx. de ayer ($27.09) quedan $0.23 y hasta tu Stop ($26.60) hay $0.26. 0.88: arriesgas más de lo que queda por ganar.');
    expect([r.alerta, r.sinStop]).toEqual([true, false]);
    expect(resumenVale(d, { close: 26.55 })!.texto).toContain('ya pasó tu Stop');
  });

  it('perdiendo va bajo cero, hacia el Stop: acercarse a él no es que compense más', () => {
    const d = grafico([{ entrada: 27, desde_ts: 10 }]);
    // $26.50 ya pasó el Stop; $26.86 lleva $0.14 de los $0.40; $27.20 no tiene nivel delante.
    expect(puntosVale(d).map((x) => x.value)).toEqual([-1, expect.closeTo(-0.35), null]);
    expect(valeEnCurso(d, 26.8)).toBeCloseTo(-0.5);
    const r = resumenVale(d, { close: 26.65 })!;
    expect(r.texto).toContain('vas perdiendo, el precio está $0.35 en contra de tu entrada ($27.00), y hasta tu Stop ($26.60) hay $0.05: llevas el 88% del camino.');
    expect(r.alerta).toBe(true);
    expect(sueltosVale(grafico([{}])).map((x) => x.time)).toEqual([300]);
  });

  it('manda tu objetivo si está antes, y sin Stop se usa el que habría propuesto la app', () => {
    const r = resumenVale(grafico([{ sl: null, tp: 27 }]), null)!;
    expect(r.texto).toContain('hasta tu objetivo ($27.00) quedan $0.14 y hasta el Stop que habría propuesto la app ($26.50)');
    expect(r.sinStop).toBe(true);
  });

  it('sin operación se mide como si entraras, también en corto', () => {
    expect(puntosVale(grafico()).map((x) => x.value)).toEqual([expect.closeTo(0.59 / 0.2), expect.closeTo(0.23 / 0.2), null]);
    // Con el objetivo de la app a 2 veces el Stop, un nivel más lejano no cuenta.
    const conObjetivo = grafico();
    conObjetivo.vale!.objetivo_r = 2;
    expect(puntosVale(conObjetivo).map((x) => x.value)).toEqual([expect.closeTo(2), expect.closeTo(0.23 / 0.2), expect.closeTo(2)]);
    expect(resumenVale(conObjetivo, { close: 26.5 })!.texto).toContain('camino libre');
    const corto = grafico();
    corto.vale!.direccion = 'VENTA';
    expect(valeEnCurso(corto, 26.4)).toBeCloseTo(1);
    expect(resumenVale(corto, null)!.texto).toContain('Si vendieras en corto');
  });
});
