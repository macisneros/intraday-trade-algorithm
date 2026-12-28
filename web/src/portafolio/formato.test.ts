import { describe, expect, it } from 'vitest';
import type { PortafolioResponse } from '../api/tipos';
import { avisosPortafolio, fmtDinero, sectoresYTipos } from './formato';

function datos(resumen: PortafolioResponse['resumen'], extra: Partial<PortafolioResponse> = {}): PortafolioResponse {
  return {
    disponible: true, motivo: '', direccion: 'Solo compras', marco: '4h', marco_interfaz: '4h', max_por_sector: 1,
    incluir_indices: false, gestion_riesgo_activa: true, capital: 1000, n_sectores_total: 11, resumen,
    columnas: [], filas: [], descartados: [], radar_por_sector: [], ...extra,
  };
}

describe('portafolio', () => {
  it('formatea dinero', () => {
    expect(fmtDinero(1234.5)).toBe('$1,234.50');
    expect(fmtDinero(null)).toBe('-');
  });

  it('avisa de poca diversificación y de concentración', () => {
    const a = avisosPortafolio(
      datos({ n_activos: 2, sectores_cubiertos: ['Tecnología'], concentrados: ['Tecnología'], pct_por_sector: { Tecnología: 80 }, supera_capital: true, inversion_total: 5000 }),
    );
    expect(a[0]).toBe('Solo 1 sector: la diversificación es baja.');
    expect(a[1]).toBe('**Tecnología** concentra el 80% del riesgo si arriesgas lo mismo en cada activo.');
    // Lo que cuesta depende del reparto: lo dice ⚖️ Optimizar.
    expect(a).toHaveLength(2);
  });

  it('sin activos no hay avisos', () => {
    expect(avisosPortafolio(datos({ n_activos: 0 }))).toEqual([]);
  });
});

describe('sectoresYTipos', () => {
  it('cuenta aparte los sectores de empresas y los tipos de activo', () => {
    const filas = ['Tecnología', 'Cripto', 'Índices', 'Energía', 'Tecnología', 'Sin sector'].map((Sector) => ({ Ticker: 'X', Sector }));
    expect(sectoresYTipos(filas)).toEqual({ sectores: ['Energía', 'Tecnología'], tipos: ['Acciones', 'Índices', 'Cripto'] });
    expect(sectoresYTipos([{ Ticker: 'BTC-USD', Sector: 'Cripto' }])).toEqual({ sectores: [], tipos: ['Cripto'] });
  });
});
