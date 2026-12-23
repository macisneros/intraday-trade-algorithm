import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { estadoPeticiones, fijarPestanaVisible, pestanasQueEsperan, peticionInicio } from '../replay/cargaReplay';
import { terminarAlCalmarse } from '../util/bloqueoUi';
import { cambioMarcoAplicado, estaCargandoMarco, iniciarCambioMarco } from './cargaMarco';

describe('capas de carga: duran lo que tarda la pestaña a la vista', () => {
  beforeEach(() => {
    vi.useFakeTimers();
    vi.advanceTimersByTime(60_000);
    fijarPestanaVisible('radar');
  });
  afterEach(() => {
    vi.advanceTimersByTime(40_000);
    vi.useRealTimers();
    fijarPestanaVisible('');
  });

  it('sabe qué lecturas pintan cada pestaña', () => {
    expect(pestanasQueEsperan('/api/radar/5m?prob_despues=true&primeros=25')).toEqual(['radar']);
    expect(pestanasQueEsperan('/api/radar/5m?sin_heatmaps=true')).toEqual(['hoy', 'grafico']);
    expect(pestanasQueEsperan('/api/grafico/NVDA/5m?n_velas=120')).toEqual(['grafico']);
    expect(pestanasQueEsperan('/api/grafico/NVDA/5m/fantasma?cierre=1')).toEqual([]);
    expect(pestanasQueEsperan('/api/barrido/5m?tickers=NVDA')).toEqual([]);
    expect(pestanasQueEsperan('/api/config')).toBeNull();
  });

  it('una pestaña de detrás o algo de fondo no retiene la que se ve', () => {
    iniciarCambioMarco();
    const radar = peticionInicio('/api/radar/1h?prob_despues=true');
    const volumen = peticionInicio('/api/volumen/1h');
    const vela = peticionInicio('/api/grafico/NVDA/1h/fantasma');
    cambioMarcoAplicado();
    vi.advanceTimersByTime(1_000);
    expect(estaCargandoMarco()).toBe(true);
    radar();
    vi.advanceTimersByTime(300);
    expect(estaCargandoMarco()).toBe(false);
    // Al pasar a la que aún no tiene los datos del marco nuevo, la capa vuelve hasta que lleguen.
    fijarPestanaVisible('volumen');
    expect(estaCargandoMarco()).toBe(true);
    volumen();
    vi.advanceTimersByTime(300);
    expect(estaCargandoMarco()).toBe(false);
    vela();
  });

  it('la cubierta de una pestaña espera solo a sus lecturas', () => {
    const fin = vi.fn();
    const portafolio = peticionInicio('/api/portafolio?direccion=Ambas');
    const radar = peticionInicio('/api/radar/5m');
    terminarAlCalmarse(fin, 'portafolio');
    vi.advanceTimersByTime(1_000);
    expect(fin).not.toHaveBeenCalled();
    portafolio();
    vi.advanceTimersByTime(300);
    expect(fin).toHaveBeenCalledTimes(1);
    expect(estadoPeticiones().enCurso).toBe(1);
    radar();
    radar();
    expect(estadoPeticiones().enCurso).toBe(0);
  });
});
