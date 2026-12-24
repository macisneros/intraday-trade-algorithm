import { describe, expect, it } from 'vitest';
import { columnasCriterios, CRITERIOS, gruposCriterio, leerCriterios, porQueNo } from './criterios';

describe('criterios de Portafolio', () => {
  it('no deja juntar los que repiten o chocan, ni más de tres', () => {
    expect(porQueNo('sharpe', ['tendencia'])).toBe('Repite «Mejor tendencia»');
    expect(porQueNo('tendencia', ['sharpe'])).toBe('Repite «Mejor Sharpe»');
    expect(porQueNo('per', ['tamano'])).toBe('Choca con «Más grandes»');
    expect(porQueNo('crecimiento', ['per'])).toBeNull();
    // Uno ya elegido siempre se puede quitar.
    expect(porQueNo('per', ['per', 'crecimiento', 'roe'])).toBeNull();
    expect(porQueNo('sharpe', ['per', 'crecimiento', 'roe'])).toBe('Máximo 3');
    const apagados = gruposCriterio(['dividendo']).flatMap((g) => g.items).filter((o) => o.disabled).map((o) => o.value);
    expect(apagados).toEqual(['solvencia', 'crecimiento']);
  });

  it('con cualquiera elegido queda sitio para otros', () => {
    for (const c of CRITERIOS) expect(CRITERIOS.filter((o) => o !== c && !porQueNo(o.value, [c.value])).length).toBeGreaterThan(5);
  });

  it('lee lo guardado sin lo que no vale', () => {
    expect(leerCriterios('per,tamano,otro,per,roe')).toEqual(['per', 'roe']);
    expect(leerCriterios('')).toEqual([]);
    expect(columnasCriterios(['per'])).toEqual(['PER']);
    expect(columnasCriterios(['per', 'roe'])).toEqual(['Puesto medio', 'PER', 'ROE']);
  });
});
