import { describe, expect, it } from 'vitest';
import type { PortafolioResponse } from '../api/tipos';
import { avisosPortafolio, fmtDinero } from './formato';

function datos(resumen: PortafolioResponse['resumen'], extra: Partial<PortafolioResponse> = {}): PortafolioResponse {
  return {
    disponible: true, motivo: '', direccion: 'Solo compras', marco: '4h', marco_interfaz: '4h', max_por_sector: 1,
    incluir_indices: false, gestion_riesgo_activa: true, capital: 1000, n_sectores_total: 11, resumen,
    columnas: [], filas: [], descartados: [], radar_por_sector: [], sectores_faltantes: [], sugerencias: [], ...extra,
  };
}

describe('portafolio', () => {
  it('formatea dinero', () => {
    expect(fmtDinero(1234.5)).toBe('$1,234.50');
    expect(fmtDinero(null)).toBe('-');
  });

  it('avisa de poca diversificación, concentración y capital insuficiente', () => {
    const a = avisosPortafolio(
      datos({ n_activos: 2, sectores_cubiertos: ['Tecnología'], concentrados: ['Tecnología'], pct_por_sector: { Tecnología: 80 }, supera_capital: true, inversion_total: 5000 }),
    );
    expect(a[0]).toBe('Solo 1 sector con veredicto: la diversificación es baja.');
    expect(a[1]).toBe('**Tecnología** concentra el 80% del riesgo del portafolio.');
    expect(a[2]).toContain('Abrir todo requiere $5,000.00, más que tu capital ($1,000.00)');
  });

  it('sin activos no hay avisos', () => {
    expect(avisosPortafolio(datos({ n_activos: 0 }))).toEqual([]);
  });
});
