import { act, render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MantineProvider } from '@mantine/core';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { BarraAjustes } from './BarraAjustes';

/** 🔧 Ajustes Avanzados: escenarios que se cruzan con el guardado (automático o no) y con los otros marcos. */

type Val = Record<string, unknown>;

const BASE: Val = {
  usar_umbral_personalizado: true,
  umbral_veredicto: 7,
  filtros_combustible_activos: true,
  rvol_min_senal: 1.1,
  rvol_min_ruptura: 1.25,
  rango_orb_min_pct: 0.25,
  exigir_alineacion_mtf: true,
  mtf_modo_seleccion: 'Manual',
  marcos_consenso_mtf: ['1h'],
  consenso_mtf_estricto: true,
  ponderacion_personalizada_activa: true,
  peso_estrategias: 0.05,
  peso_indicadores: 0,
  peso_flujo: 0,
};

function json(cuerpo: unknown, status = 200): Response {
  return new Response(JSON.stringify(cuerpo), { status, headers: { 'Content-Type': 'application/json' } });
}

// Pinta la barra entera en cada prueba: con el equipo cargado tarda.
vi.setConfig({ testTimeout: 60000 });

describe('🔧 Ajustes Avanzados', () => {
  let servidor: Record<string, Val>;
  let auto: boolean;
  let puts: Val[];
  let rechazar: (cuerpo: Val) => Record<string, string> | null;
  let caido: Set<string>;

  beforeEach(() => {
    window.localStorage.clear();
    window.sessionStorage.clear();
    window.localStorage.setItem('warren.ajustes.secciones', JSON.stringify(['avanzados']));
    servidor = Object.fromEntries(['5m', '15m', '1h', '4h', '1D', '1W'].map((m) => [m, { ...BASE }]));
    auto = false;
    puts = [];
    rechazar = () => null;
    caido = new Set();
    vi.stubGlobal(
      'fetch',
      vi.fn(async (url: string, init?: RequestInit) => {
        if (url === '/api/config') {
          return json({
            marco_activo: '5m',
            marcos_validos: Object.keys(servidor),
            ntfy_tema_configurado: true,
            config: { marco: '5m', capital: 25000, tickers: ['AAPL'], auto_guardar_config: auto, config_por_marco: {} },
          });
        }
        if (url === '/api/ajustes/macro') return json({ valores: {}, escenas: {}, etiquetas_modo: {}, etiquetas_sesgo: {}, hora_ny: '' });
        if (url.startsWith('/api/ajustes/avanzados/')) {
          const m = url.split('/').pop()!;
          if (caido.has(m)) return json({ detail: `no se pudo leer ${m}` }, 500);
          return json({ marco: m, marco_vigente: '5m', marcos_superiores: ['1h'], valores: servidor[m] });
        }
        if (url === '/api/ajustes' && init?.method === 'PUT') {
          const cuerpo = JSON.parse(String(init.body)) as Val;
          puts.push(cuerpo);
          const errores = rechazar(cuerpo);
          if (errores) return json({ detail: { errores } }, 422);
          if (cuerpo.avanzados) Object.assign(servidor[String(cuerpo.marco_avanzados)], cuerpo.avanzados);
          return json({ guardado: true, claves: [], motor_avisado: true });
        }
        return json({ detail: 'no encontrado' }, 404);
      }),
    );
  });

  afterEach(() => {
    vi.unstubAllGlobals();
  });

  const abrir = async () => {
    const user = userEvent.setup();
    render(
      <MantineProvider defaultColorScheme="dark" forceColorScheme="dark">
        <BarraAjustes onGuardado={vi.fn()} />
      </MantineProvider>,
    );
    const marcos = await screen.findByLabelText('Marco de los ajustes avanzados');
    await waitFor(() => expect(screen.getByLabelText('RVOL Mínimo para Ruptura')).toBeEnabled());
    return { user, marcos };
  };
  const guardar = async (user: ReturnType<typeof userEvent.setup>) =>
    user.click(screen.getByRole('button', { name: /Guardar Configuración/ }));

  it('las flechas de RVOL para ruptura parten de su valor por defecto y dan siempre un valor que se puede guardar', async () => {
    const { user } = await abrir();
    await user.click(screen.getByLabelText('RVOL Mínimo para Ruptura'));
    await user.keyboard('{ArrowUp}');
    await guardar(user);
    await waitFor(() => expect(puts).toHaveLength(1));
    expect(puts[0].avanzados).toEqual({ rvol_min_ruptura: 1.3 });
  });

  it('un valor a medias o fuera de sus límites se ajusta solo, sin errores', async () => {
    const { user } = await abrir();
    const umbral = screen.getByLabelText('Umbral confluencia para Señal (±)');
    await user.clear(umbral);
    await user.type(umbral, '5.2');
    await user.tab();
    expect(umbral).toHaveValue('5.25');
    await user.clear(umbral);
    await user.type(umbral, '12');
    expect(screen.getByText('Máximo 10')).toBeInTheDocument();
    await user.tab();
    expect(umbral).toHaveValue('10');
    await user.clear(umbral);
    await user.type(umbral, '5.75');
    await guardar(user);
    await waitFor(() => expect(puts).toHaveLength(1));
    expect(puts[0].avanzados).toEqual({ umbral_veredicto: 5.75 });
  });

  it('en Manual siempre queda un marco para el consenso', async () => {
    const { user } = await abrir();
    const casilla = (m: string) => screen.getByRole('checkbox', { name: m });
    expect(casilla('1h')).toBeChecked();
    expect(casilla('1h')).toBeDisabled();
    await user.click(casilla('4h'));
    expect(casilla('1h')).toBeEnabled();
    await user.click(casilla('1h'));
    expect(casilla('4h')).toBeDisabled();
    await guardar(user);
    await waitFor(() => expect(puts).toHaveLength(1));
    expect(puts[0].avanzados).toEqual({ marcos_consenso_mtf: ['4h'] });
  });

  it('con los tres pesos a 0 dice que se usa la ponderación estándar', async () => {
    const { user } = await abrir();
    const peso = screen.getByLabelText('Peso Estrategias');
    await user.clear(peso);
    await user.type(peso, '0');
    expect(screen.getByText(/Con los tres a 0 se usa la ponderación estándar/)).toBeInTheDocument();
    expect(screen.queryByText(/se normalizarán automáticamente/)).toBeNull();
  });

  it('un error de un marco se enseña en ese marco y dice cuál es', async () => {
    rechazar = (c) => (c.marco_avanzados === '15m' ? { rvol_min_senal: 'no vale' } : null);
    const { user, marcos } = await abrir();
    await user.click(within(marcos).getByText('15m'));
    await user.click(await screen.findByLabelText('RVOL Mínimo para Señal'));
    await user.keyboard('{ArrowUp}');
    await user.click(within(marcos).getByText('1h'));
    await guardar(user);
    expect(await screen.findByText(/^En 15m: /)).toBeInTheDocument();
    expect(screen.queryByText('no vale')).toBeNull();
    await user.click(within(marcos).getByText('15m •'));
    expect(await screen.findByText('no vale')).toBeInTheDocument();
  });

  it('con guardado automático, el aviso de un fallo se quita cuando el siguiente guardado sale bien', async () => {
    auto = true;
    let fallar = true;
    rechazar = () => (fallar ? { rvol_min_senal: 'no vale' } : null);
    const { user } = await abrir();
    await user.click(screen.getByLabelText('RVOL Mínimo para Señal'));
    await user.keyboard('{ArrowUp}');
    expect(await screen.findByText(/^En 5m: /, {}, { timeout: 4000 })).toBeInTheDocument();
    fallar = false;
    await user.keyboard('{ArrowUp}');
    await waitFor(() => expect(servidor['5m'].rvol_min_senal).toBe(1.2), { timeout: 4000 });
    await waitFor(() => expect(screen.queryByText(/^En 5m: /)).toBeNull());
  });

  it('si no se pueden leer los de un marco no enseña controles apagados, y el error no se queda al volver a otro', async () => {
    caido.add('1h');
    const { user, marcos } = await abrir();
    await user.click(within(marcos).getByText('1h'));
    expect(await screen.findByText(/no se pudo leer 1h/)).toBeInTheDocument();
    expect(screen.queryByLabelText('Exigir alineación MTF en señales')).toBeNull();
    await user.click(within(marcos).getByText('5m'));
    await waitFor(() => expect(screen.queryByText(/no se pudo leer 1h/)).toBeNull());
    expect(screen.getByLabelText('Exigir alineación MTF en señales')).toBeChecked();
    // Al volver a intentarlo, si ya responde, se ven.
    caido.clear();
    await user.click(within(marcos).getByText('1h'));
    await waitFor(() => expect(screen.getByLabelText('Exigir alineación MTF en señales')).toBeChecked());
  });

  it('si otra ventana cambia el mismo marco, al guardar no se deshace lo suyo', async () => {
    const { user } = await abrir();
    await user.click(screen.getByLabelText('RVOL Mínimo para Señal'));
    await user.keyboard('{ArrowUp}');
    servidor['5m'].umbral_veredicto = 4;
    act(() => {
      window.dispatchEvent(new CustomEvent('warren:config-actualizada'));
    });
    await waitFor(() => expect(screen.getByLabelText('Umbral confluencia para Señal (±)')).toHaveValue('4'));
    await guardar(user);
    await waitFor(() => expect(puts).toHaveLength(1));
    expect(puts[0].avanzados).toEqual({ rvol_min_senal: 1.15 });
  });

  it('«Ignorar saltos entre sesiones en indicadores» solo sale en 5m–1h, sigue al maestro y se guarda', async () => {
    servidor['5m'].chasing_chop_activo = false;
    servidor['5m'].ignorar_saltos_indicadores = false;
    const { user, marcos } = await abrir();
    const casilla = screen.getByLabelText('Ignorar saltos entre sesiones en indicadores');
    expect(casilla).toBeDisabled();

    await user.click(screen.getByLabelText('Activar mercado lateral, anti-chasing y saltos'));
    expect(casilla).toBeEnabled();
    await user.click(casilla);
    await guardar(user);
    await waitFor(() => expect(puts).toHaveLength(1));
    expect(puts[0].avanzados).toEqual({
      chasing_chop_activo: true,
      ignorar_saltos_indicadores: true,
    });

    await user.click(within(marcos).getByText('1h'));
    await waitFor(() => expect(screen.getByLabelText('Ignorar saltos entre sesiones en indicadores')).toBeInTheDocument());

    await user.click(within(marcos).getByText('4h'));
    await waitFor(() => expect(screen.queryByLabelText('Ignorar saltos entre sesiones en indicadores')).toBeNull());
  });
});
