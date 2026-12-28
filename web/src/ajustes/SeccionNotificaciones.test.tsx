import { act, render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MantineProvider } from '@mantine/core';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { BarraAjustes } from './BarraAjustes';

type Dic = Record<string, unknown>;

const MARCO_VALORES: Dic = {
  ntfy_alertar_senales: true,
  ntfy_alcance: 'General',
  ntfy_tipo_senal: 'Ambas',
  ntfy_tickers_especificos: [],
  ntfy_reglas_tickers: {},
  ntfy_sectores: [],
  ntfy_desac_alcance: 'General',
  ntfy_desac_tipo: 'Ambas',
  ntfy_desac_tickers: [],
  ntfy_desac_sectores: [],
  ntfy_diverg_alcance: 'General',
  ntfy_diverg_tipo: 'Ambas',
  ntfy_diverg_tickers: [],
  ntfy_diverg_sectores: [],
  ntfy_mov_activo: false,
  ntfy_mov_direccion: 'Ambas',
  ntfy_mov_alcance: 'Todos',
  ntfy_mov_tickers: [],
  ntfy_mov_sectores: [],
};

function json(cuerpo: unknown, status = 200): Response {
  return new Response(JSON.stringify(cuerpo), { status, headers: { 'Content-Type': 'application/json' } });
}

vi.setConfig({ testTimeout: 20000 });

describe('🔔 Notificaciones', () => {
  /** Servidor de mentira que recuerda lo guardado. */
  let srv: { config: Dic; generales: Dic; marcos: Record<string, Dic>; favoritos: string[]; tema: boolean; caido: boolean };
  let puts: { compartidos?: Dic; notificaciones?: Dic; marco_notificaciones?: string }[];

  beforeEach(() => {
    window.localStorage.clear();
    window.sessionStorage.clear();
    window.localStorage.setItem('warren.ajustes.secciones', JSON.stringify(['notif']));
    puts = [];
    srv = {
      config: { marco: '4h', capital: 25000, tickers: ['AAPL', 'NVDA'], favoritos_ejecucion: ['NVDA'] },
      generales: {
        ntfy_activo: true,
        ntfy_movil_senales: true,
        browser_notif_senales: true,
        ntfy_marcos_vigilados: ['5m', '4h'],
        ntfy_alertar_resumen: true,
        ntfy_alertar_desaceleracion: true,
        ntfy_aviso_divergencia: false,
        ntfy_alertar_posiciones: true,
        ntfy_pos_alcance: 'General',
        ntfy_pos_tickers: [],
        ntfy_pos_sectores: [],
        ntfy_mov_pct: { '5m': 1, '15m': 2, '1h': 3, '4h': 4, '1D': 5, '1W': 8 },
      },
      marcos: Object.fromEntries(['5m', '15m', '1h', '4h', '1D', '1W'].map((m) => [m, { ...MARCO_VALORES }])),
      favoritos: ['NVDA'],
      tema: true,
      caido: false,
    };
    vi.stubGlobal(
      'fetch',
      vi.fn(async (url: string, init?: RequestInit) => {
        if (url === '/api/config') return json({ marco_activo: srv.config.marco, config: srv.config });
        if (url === '/api/ajustes/macro') return json({ valores: {}, escenas: {}, etiquetas_modo: {}, etiquetas_sesgo: {} });
        if (url.startsWith('/api/ajustes/notificaciones/')) {
          if (srv.caido) return json({ detail: 'servidor ocupado' }, 500);
          const marco = url.split('/').pop()!;
          return json({
            marco,
            marco_vigente: '4h',
            ntfy_tema_configurado: srv.tema,
            deteccion_desaceleracion_activa: true,
            deteccion_divergencia_activa: true,
            marcos_sin_ajustes: [],
            tickers_radar: srv.config.tickers,
            tickers_disponibles: srv.config.tickers,
            tickers_posiciones: [],
            favoritos: srv.favoritos,
            generales: structuredClone(srv.generales),
            marco_valores: structuredClone(srv.marcos[marco]),
          });
        }
        if (url === '/api/ajustes/ntfy-tema') {
          srv.tema = true;
          return json({ ntfy_tema_configurado: true, aviso: '', mensaje: '✅ Topic de ntfy actualizado.' });
        }
        if (url === '/api/ajustes' && init?.method === 'PUT') {
          const c = JSON.parse(String(init.body));
          puts.push(c);
          for (const [k, v] of Object.entries((c.compartidos ?? {}) as Dic)) {
            srv.generales[k] = k === 'ntfy_mov_pct' ? { ...(srv.generales[k] as Dic), ...(v as Dic) } : v;
          }
          if (c.marco_notificaciones) Object.assign(srv.marcos[c.marco_notificaciones], c.notificaciones);
          return json({ guardado: true, claves: [], motor_avisado: true });
        }
        return json({ detail: 'no encontrado' }, 404);
      }),
    );
  });

  afterEach(() => vi.unstubAllGlobals());

  it('el móvil y el navegador ya no se eligen aquí: van en la cabecera', async () => {
    srv.generales.ntfy_movil_senales = false;
    srv.generales.browser_notif_senales = false;
    render(
      <MantineProvider>
        <BarraAjustes />
      </MantineProvider>,
    );
    expect(await screen.findByText(/Enciende 📱 o 🌐 en la cabecera/)).toBeInTheDocument();
    expect(screen.queryByRole('checkbox', { name: /Notificar en/ })).toBeNull();
  });

  const abrir = async () => {
    render(
      <MantineProvider defaultColorScheme="dark" forceColorScheme="dark">
        <BarraAjustes />
      </MantineProvider>,
    );
    return userEvent.setup();
  };
  const irA = async (user: ReturnType<typeof userEvent.setup>, marco: string) => {
    await user.click(within(screen.getByLabelText('Marco de las notificaciones')).getByText(new RegExp(`^${marco}( •)?$`)));
    await screen.findByText(`Alertar señales de COMPRA y VENTA en ${marco}`);
  };
  const radio = (nombre: string, valor: string) =>
    document.querySelector<HTMLInputElement>(`input[name^="${nombre}"][value="${valor}"]`)!;
  /** Otra pantalla (un Chunckie, el modo básico…) guarda y avisa. */
  const otraPantalla = async () => {
    await act(async () => {
      window.dispatchEvent(new CustomEvent('warren:config-actualizada'));
      await new Promise((r) => setTimeout(r, 30));
    });
  };
  const guardar = async (user: ReturnType<typeof userEvent.setup>) => {
    await user.click(screen.getByRole('button', { name: /Guardar Configuración/ }));
    await waitFor(() => expect(puts.length).toBeGreaterThan(0));
    await waitFor(() => expect(screen.queryByLabelText('Cambios sin guardar')).toBeNull());
  };

  it('🪜 el aviso de partes de portafolio ya no está aquí: va en cada portafolio', async () => {
    await abrir();
    await screen.findByLabelText('Alertar señales de COMPRA y VENTA en 4h');
    expect(screen.queryByLabelText(/Avisar cuando toca una parte/)).toBeNull();
  });

  it('con las señales apagadas se esconden sus opciones, y al encenderlas vuelven como estaban', async () => {
    const user = await abrir();
    const casilla = await screen.findByLabelText('Alertar señales de COMPRA y VENTA en 4h');
    await user.click(radio('ntfy_tipo_senal_', 'Solo COMPRA'));
    await user.click(casilla);
    expect(radio('ntfy_alc_senal_', 'General')).toBeNull();
    expect(radio('ntfy_tipo_senal_', 'Solo COMPRA')).toBeNull();
    await user.click(casilla);
    expect(radio('ntfy_alc_senal_', 'General')).toBeInTheDocument();
    expect(radio('ntfy_tipo_senal_', 'Solo COMPRA').checked).toBe(true);
  });

  it('guardar un cambio no deshace lo que otra pantalla cambió en ese marco mientras tanto', async () => {
    const user = await abrir();
    await screen.findByText('Alertar señales de COMPRA y VENTA en 4h');
    await user.click(radio('ntfy_tipo_senal_', 'Solo COMPRA'));
    srv.marcos['4h'].ntfy_desac_alcance = 'Solo favoritos';
    await otraPantalla();
    expect(radio('ntfy_alc_desac_', 'Solo favoritos').checked).toBe(true);
    expect(radio('ntfy_tipo_senal_', 'Solo COMPRA').checked).toBe(true);
    await guardar(user);
    expect(puts.at(-1)!.notificaciones).toEqual({ ntfy_tipo_senal: 'Solo COMPRA' });
    expect(srv.marcos['4h'].ntfy_desac_alcance).toBe('Solo favoritos');
  });

  it('el % mínimo de un marco no deshace el de otro cambiado desde otra pantalla', async () => {
    srv.marcos['4h'].ntfy_mov_activo = true;
    const user = await abrir();
    const campo = await screen.findByLabelText('Movimiento mínimo en 4h (%)');
    await user.clear(campo);
    await user.type(campo, '6');
    (srv.generales.ntfy_mov_pct as Dic)['1h'] = 9;
    await otraPantalla();
    await guardar(user);
    expect(srv.generales.ntfy_mov_pct).toMatchObject({ '1h': 9, '4h': 6 });
  });

  it('el stop editado y sin guardar tampoco deshace lo que cambió otra pantalla', async () => {
    window.localStorage.setItem('warren.ajustes.secciones', JSON.stringify(['riesgo']));
    srv.config.config_por_marco = { '4h': { ratio_rr: 2, metodo_sl: 'ATR + Piso mínimo', mult_atr_sl: 1.5 } };
    const user = await abrir();
    const mult = await screen.findByLabelText('Multiplicador ATR (SL)');
    await user.clear(mult);
    await user.type(mult, '2.5');
    srv.config = { ...srv.config, config_por_marco: { '4h': { ratio_rr: 3, metodo_sl: 'ATR + Piso mínimo', mult_atr_sl: 1.5 } } };
    await otraPantalla();
    await user.click(screen.getByRole('button', { name: /Guardar Configuración/ }));
    await waitFor(() => expect(puts).toEqual([{ compartidos: {}, stop: { mult_atr_sl: 2.5 }, marco_stop: '4h' }]));
  });

  it('un marco ya visto se vuelve a leer si otra pantalla lo cambió', async () => {
    const user = await abrir();
    await screen.findByText('Alertar señales de COMPRA y VENTA en 4h');
    await irA(user, '5m');
    await irA(user, '4h');
    srv.marcos['5m'].ntfy_tipo_senal = 'Solo VENTA';
    await otraPantalla();
    await irA(user, '5m');
    await waitFor(() => expect(radio('ntfy_tipo_senal_5m', 'Solo VENTA').checked).toBe(true));
  });

  it('con la sección cerrada también se entera, y conserva lo editado', async () => {
    const user = await abrir();
    await screen.findByText('Alertar señales de COMPRA y VENTA en 4h');
    await user.click(radio('ntfy_tipo_senal_', 'Solo COMPRA'));
    await user.click(screen.getByRole('button', { name: /🔔 Notificaciones/ }));
    srv.generales.ntfy_marcos_vigilados = ['5m', '1h', '4h'];
    srv.marcos['4h'].ntfy_mov_activo = true;
    await otraPantalla();
    await user.click(screen.getByRole('button', { name: /🔔 Notificaciones/ }));
    await waitFor(() => expect(screen.getByLabelText('⚡ Alertar movimientos fuertes de precio en 4h')).toBeChecked());
    await guardar(user);
    expect(puts).toEqual([{ compartidos: {}, notificaciones: { ntfy_tipo_senal: 'Solo COMPRA' }, marco_notificaciones: '4h' }]);
  });

  it('si no se pueden leer, no enseña valores inventados y deja reintentar', async () => {
    srv.caido = true;
    const user = await abrir();
    const boton = await screen.findByRole('button', { name: 'Reintentar' });
    expect(screen.queryByLabelText('Activar notificaciones')).toBeNull();
    srv.caido = false;
    await user.click(boton);
    expect(await screen.findByLabelText('Activar notificaciones')).toBeChecked();
  });

  it('el aviso de activo repetido no se arrastra a otro marco', async () => {
    srv.marcos['4h'].ntfy_alcance = 'Activos específicos';
    srv.marcos['4h'].ntfy_reglas_tickers = { NVDA: 'Solo COMPRA' };
    srv.marcos['5m'].ntfy_alcance = 'Activos específicos';
    const user = await abrir();
    await user.click(await screen.findByRole('textbox', { name: 'Solo VENTA:' }));
    await user.click((await screen.findAllByRole('option', { name: 'NVDA' })).at(-1)!);
    expect(await screen.findByText(/Ya asignado en otra caja: NVDA/)).toBeInTheDocument();
    await irA(user, '5m');
    expect(screen.queryByText(/Ya asignado en otra caja/)).toBeNull();
  });

  it('dice cuándo las señales no llegarán: sin activos, fuera del Radar o sin favoritos', async () => {
    srv.marcos['4h'].ntfy_alcance = 'Activos específicos';
    srv.marcos['5m'].ntfy_alcance = 'Activos específicos';
    srv.marcos['5m'].ntfy_reglas_tickers = { TSLA: 'Ambas', NVDA: 'Ambas' };
    srv.marcos['5m'].ntfy_tickers_especificos = ['TSLA', 'NVDA'];
    srv.favoritos = [];
    const user = await abrir();
    expect(await screen.findByText(/Elige al menos un activo para recibir estos avisos/)).toBeInTheDocument();
    await irA(user, '5m');
    expect(await screen.findByText(/Sin datos en vivo: TSLA\./)).toBeInTheDocument();
    await user.click(radio('ntfy_alc_senal_', 'Solo favoritos'));
    expect(await screen.findByText(/No tienes favoritos/)).toBeInTheDocument();
  });

  it('el % mínimo se puede escribir con decimales y nunca baja de 1', async () => {
    srv.marcos['4h'].ntfy_mov_activo = true;
    const user = await abrir();
    const campo = (await screen.findByLabelText('Movimiento mínimo en 4h (%)')) as HTMLInputElement;
    const escribir = async (t: string) => {
      await user.clear(campo);
      await user.type(campo, t);
      await user.tab();
      return Number(campo.value);
    };
    expect(await escribir('12.5')).toBe(12.5);
    expect(await escribir('2.3')).toBe(2.5);
    expect(await escribir('0.5')).toBe(1);
    expect(await escribir('15')).toBe(15);
    await guardar(user);
    expect((srv.generales.ntfy_mov_pct as Dic)['4h']).toBe(15);
  });

  it('el topic escrito y cancelado no se queda en el campo, y al guardarlo vale para todos los marcos', async () => {
    srv.tema = false;
    const user = await abrir();
    await screen.findByText('Alertar señales de COMPRA y VENTA en 4h');
    await irA(user, '5m');
    await user.click(screen.getByRole('button', { name: 'Cambiar el topic' }));
    await user.type(screen.getByLabelText(/Topic de ntfy/), 'secreto-1');
    await user.click(screen.getByRole('button', { name: '✕ Cancelar' }));
    await user.click(screen.getByRole('button', { name: 'Cambiar el topic' }));
    expect(screen.getByLabelText(/Topic de ntfy/)).toHaveValue('');
    await user.type(screen.getByLabelText(/Topic de ntfy/), 'secreto-2');
    await user.click(screen.getByRole('button', { name: '✓ Guardar' }));
    expect(await screen.findByText('configurado (oculto por seguridad)')).toBeInTheDocument();
    await irA(user, '4h');
    expect(screen.getByText('configurado (oculto por seguridad)')).toBeInTheDocument();
    expect(screen.queryByText(/Sin topic configurado/)).toBeNull();
  });
});
