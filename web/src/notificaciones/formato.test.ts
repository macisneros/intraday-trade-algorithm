import { describe, expect, it } from 'vitest';
import type { NotificacionItem } from '../api/tipos';
import {
  FILTROS_INICIALES,
  coincideConFiltros,
  dividirSegmentosResaltados,
  formatearHoraNy,
  fusionarSinDuplicados,
  iconosCanales,
  parsearBloquesCuerpo,
} from './formato';

describe('notificaciones/formato', () => {
  it('formatea los iconos de canal igual que Streamlit', () => {
    expect(iconosCanales(['navegador', 'movil'])).toBe('🌐 📱');
    expect(iconosCanales(['navegador', 'sin_movil'])).toBe('🌐 📵');
    expect(iconosCanales(['sin_movil', 'movil'])).toBe('📱');
    expect(iconosCanales([])).toBe('');
  });

  it('formatea fecha y hora en America/New_York (Hoy vs fecha completa)', () => {
    // 2026-04-15 14:30 UTC == 10:30 America/New_York (EDT)
    const ts = Date.UTC(2026, 3, 15, 14, 30, 0) / 1000;
    const mismoDia = Date.UTC(2026, 3, 15, 18, 0, 0);
    const otroDia = Date.UTC(2026, 3, 16, 15, 0, 0);

    expect(formatearHoraNy(ts, mismoDia)).toBe('Hoy 10:30 NY');
    expect(formatearHoraNy(ts, otroDia)).toBe('15/04/2026 10:30 NY');
  });

  it('colapsa bloques de más de 8 líneas a 6 visibles y abre si el activo filtrado queda oculto', () => {
    const tickers = ['NVDA', 'AAPL', 'MSFT', 'AMD', 'META', 'TSLA', 'GOOGL', 'AMZN', 'PLTR', 'MU'];
    const mensaje = tickers.map((t) => `${t} COMPRA · +3.10`).join('\n');

    // Exactamente 8 líneas no colapsa
    const ocho = parsearBloquesCuerpo(
      { mensaje: tickers.slice(0, 8).join('\n'), activos: tickers.slice(0, 8) },
      [],
    );
    expect(ocho[0].visibles).toHaveLength(8);
    expect(ocho[0].ocultas).toHaveLength(0);

    // 10 líneas colapsa en 6 visibles + 4 ocultas, cerrado sin filtro
    const sinFiltro = parsearBloquesCuerpo({ mensaje, activos: tickers }, []);
    expect(sinFiltro[0].visibles).toHaveLength(6);
    expect(sinFiltro[0].ocultas).toHaveLength(4);
    expect(sinFiltro[0].abiertoPorFiltro).toBe(false);

    // Filtrar por un activo en las líneas ocultas (PLTR) abre automáticamente
    const conFiltroOculto = parsearBloquesCuerpo({ mensaje, activos: tickers }, ['PLTR']);
    expect(conFiltroOculto[0].abiertoPorFiltro).toBe(true);

    // Filtrar por un activo en las líneas visibles (NVDA) mantiene cerrado
    const conFiltroVisible = parsearBloquesCuerpo({ mensaje, activos: tickers }, ['NVDA']);
    expect(conFiltroVisible[0].abiertoPorFiltro).toBe(false);
  });

  it('reconoce encabezados de grupo en formato nuevo y formato antiguo en una línea', () => {
    const mensaje = [
      'NVDA COMPRA · +3.10',
      '',
      'Terminadas en esta vela (2):',
      'AAPL (COMPRA → ESPERAR)',
      'MSFT (VENTA → ESPERAR)',
      '',
      'Ya no vigentes con estos ajustes: AMD, META',
      '',
      'Siguen vigentes, pero ya no se avisan: TSLA, PLTR',
    ].join('\n');

    const bloques = parsearBloquesCuerpo(
      { mensaje, activos: ['NVDA', 'AAPL', 'MSFT', 'AMD', 'META', 'TSLA', 'PLTR'] },
      [],
    );

    expect(bloques).toHaveLength(4);
    expect(bloques[0].encabezado).toBeNull();
    expect(bloques[1].encabezado).toBe('Terminadas en esta vela (2):');
    expect(bloques[1].visibles).toEqual(['AAPL (COMPRA → ESPERAR)', 'MSFT (VENTA → ESPERAR)']);
    expect(bloques[2].encabezado).toBe('Ya no vigentes con estos ajustes:');
    expect(bloques[2].visibles).toEqual(['AMD, META']);
    expect(bloques[3].encabezado).toBe('Siguen vigentes, pero ya no se avisan:');
    expect(bloques[3].visibles).toEqual(['TSLA, PLTR']);
  });

  it('resalta el activo filtrado sin partir coincidencias parciales', () => {
    const segs = dividirSegmentosResaltados('AAPL y A suben · AAPL', ['A'], true);
    const resaltados = segs.filter((s) => s.resaltado).map((s) => s.texto);
    expect(resaltados).toEqual(['A']);
  });

  it('fusiona notificaciones entrantes sin duplicar y filtra por tipo, marco, activo y fecha NY', () => {
    const base: NotificacionItem = {
      id: 1,
      creada: Date.UTC(2026, 3, 15, 14, 30, 0) / 1000,
      titulo: 'Warren Strategy · NVDA',
      mensaje: 'COMPRA en (5m)',
      canales: ['movil'],
      tipo: 'Señales',
      activo: 'NVDA',
      activos: ['NVDA'],
      marco: '5m',
    };
    const nueva: NotificacionItem = { ...base, id: 2, activo: 'AAPL', activos: ['AAPL'] };

    const res = fusionarSinDuplicados([base], [base, nueva, nueva]);
    expect(res.nuevos.map((x) => x.id)).toEqual([2]);
    expect(res.lista.map((x) => x.id)).toEqual([2, 1]);

    const ahoraMismoDia = Date.UTC(2026, 3, 15, 16, 0, 0);
    expect(coincideConFiltros(base, { ...FILTROS_INICIALES, fecha: 'Hoy' }, ahoraMismoDia)).toBe(
      true,
    );
    expect(
      coincideConFiltros(
        base,
        { ...FILTROS_INICIALES, marcos: ['1h'] },
        ahoraMismoDia,
      ),
    ).toBe(false);
    expect(
      coincideConFiltros(
        base,
        { ...FILTROS_INICIALES, tipos: ['Señales'], activos: ['NVDA'] },
        ahoraMismoDia,
      ),
    ).toBe(true);
    // «Otro día», con horas de NY (el aviso es de las 10:30), las dos incluidas.
    const ese = (dia: string, hora_desde = '', hora_hasta = '') =>
      coincideConFiltros(base, { ...FILTROS_INICIALES, fecha: 'Otro día', dia, hora_desde, hora_hasta });
    expect([ese('2026-04-15'), ese('2026-04-14'), ese('2026-04-15', '10:30', '10:30'), ese('2026-04-15', '10:31'), ese('2026-04-15', '', '10:29')]).toEqual([
      true, false, true, false, false,
    ]);
  });
});
