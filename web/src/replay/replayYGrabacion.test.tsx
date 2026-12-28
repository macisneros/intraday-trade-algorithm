import { MantineProvider } from '@mantine/core';
import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { GrabacionPasado } from '../ajustes/GrabacionPasado';
import { EncabezadoGlobal } from '../EncabezadoGlobal';

const json = (c: unknown, status = 200) => new Response(JSON.stringify(c), { status, headers: { 'Content-Type': 'application/json' } });

const DIAS = ['2026-12-21', '2026-12-22'];
const HORAS = ['09:30', '12:00', '15:55'];

let replay: Record<string, unknown>;
let falla = false;
const pedidos: { url: string; metodo: string; cuerpo: Record<string, unknown> }[] = [];
const enviados = (url: string) => pedidos.filter((p) => p.url === url && p.metodo !== 'GET').map((p) => p.cuerpo);

beforeEach(() => {
  falla = false;
  pedidos.length = 0;
  replay = {
    marco: '5m',
    es_intradia: true,
    modo_replay: false,
    replay_ts_iso: '2026-12-22T12:00:00-05:00',
    replay_operaciones_ficticias: false,
    grabar_retro_activo: false,
    retro_fin_ts_iso: '',
    fecha_actual: '2026-12-22',
    hora_actual: '12:00',
    indice_actual: 4,
    total_instantes: 6,
    instantes_iso: DIAS.flatMap((d) => HORAS.map((h) => `${d}T${h}:00-05:00`)),
    fechas_disponibles: [...DIAS].reverse(),
    horas_por_fecha: Object.fromEntries(DIAS.map((d) => [d, HORAS])),
    salto_velas: 12,
    etiqueta_salto: '+1h',
    grabar_retro_alcance: 'Todos los activos',
    grabar_retro_tickers: [],
    grabar_retro_sectores: [],
    grabar_retro_direccion: 'Compras',
    n_senales_guardadas: 0,
    en_curso: false,
    marcos_en_curso: [],
    trabajo_retro: null,
    trabajos_retro: [],
  };
  vi.stubGlobal(
    'fetch',
    vi.fn(async (url: string, init?: RequestInit) => {
      const cuerpo = init?.body ? JSON.parse(String(init.body)) : {};
      pedidos.push({ url, metodo: init?.method ?? 'GET', cuerpo });
      if (url.startsWith('/api/replay/estado')) {
        if (init?.method === 'PUT') {
          if (falla) return json({ detail: 'Hay una grabación en curso.' }, 409);
          replay = { ...replay, ...cuerpo };
        }
        return json(replay);
      }
      if (url.startsWith('/api/replay/retro/velas')) {
        // Como el servidor: 5m solo tiene esos dos días; 1D llega mucho más atrás.
        const marcos = decodeURIComponent(url.split('marcos=')[1]).split(',');
        const con5m = marcos.includes('5m') || marcos.includes('1h');
        const antes = marcos.includes('1D') ? ['2025-03-03', '2025-03-04'] : [];
        return json({
          es_intradia: con5m,
          instantes_iso: [...antes.map((d) => `${d}T00:00:00-05:00`), ...DIAS.flatMap((d) => (con5m ? HORAS : ['00:00']).map((h) => `${d}T${h}:00-05:00`))],
          fechas_disponibles: [...antes, ...DIAS].reverse(),
          horas_por_fecha: con5m ? Object.fromEntries(DIAS.map((d) => [d, HORAS])) : {},
          primeras: Object.fromEntries(marcos.map((m) => [m, m === '1D' ? '2025-03-03T00:00:00-05:00' : `${DIAS[0]}T09:30:00-05:00`])),
        });
      }
      if (url === '/api/replay/retro/iniciar')
        return json({ ok: true, iniciado: true, marcos: cuerpo.marcos, velas_estimadas: 5, velas_por_marco: { '5m': 5 }, etiqueta_destino: 'el presente', trabajo_retro: null });
      if (url.startsWith('/api/estado-global'))
        return json({
          motor: { activo: true, sano: true },
          modo_replay: replay.modo_replay,
          auto_refresh: true,
          limite_diario: {},
          alertas_posiciones: [],
          avisos_riesgo: [],
        });
      return json({});
    }),
  );
});
afterEach(() => vi.unstubAllGlobals());

const pintar = (hijo: React.ReactNode) => render(<MantineProvider forceColorScheme="dark">{hijo}</MantineProvider>);

describe('Modo Replay desde la cabecera', () => {
  it('su botón va en el hueco que se le da', async () => {
    const hueco = document.body.appendChild(document.createElement('div'));
    pintar(<EncabezadoGlobal versionAjustes={0} conReplay huecoReplay={hueco} onRefrescado={() => {}} onIrAPosiciones={() => {}} />);
    expect(hueco).toContainElement(await screen.findByRole('button', { name: '⏪ Replay' }));
    hueco.remove();
  });

  const cabecera = (conReplay = true) =>
    pintar(<EncabezadoGlobal versionAjustes={0} conReplay={conReplay} onRefrescado={() => {}} onIrAPosiciones={() => {}} />);

  it('el botón entra en Replay y la barra trae lo que solo sirve dentro', async () => {
    const user = userEvent.setup();
    cabecera();
    await user.click(await screen.findByRole('button', { name: '⏪ Replay' }));
    expect(enviados('/api/replay/estado')).toEqual([{ modo_replay: true, marco: '5m' }]);
    await user.click(await screen.findByRole('checkbox', { name: '🧪 Operaciones ficticias' }));
    await waitFor(() => expect(enviados('/api/replay/estado').at(-1)).toEqual({ replay_operaciones_ficticias: true, marco: '5m' }));
    expect(screen.queryByRole('button', { name: '⏪ Replay' })).toBeNull();
    expect(screen.queryByRole('textbox', { name: 'Grabar hasta' })).toBeNull();

    // Grabar al avanzar enseña hasta cuándo y qué hacer al salir.
    await user.click(await screen.findByRole('checkbox', { name: '📼 Grabar señales al avanzar' }));
    expect(await screen.findByRole('checkbox', { name: '🔴 Al salir, grabar en vivo' })).toBeInTheDocument();
    await user.click(screen.getByRole('textbox', { name: 'Grabar hasta' }));
    await user.click(await screen.findByRole('option', { name: '2026-12-22', hidden: false }));
    await waitFor(() => expect(enviados('/api/replay/estado').at(-1)).toEqual({ retro_fin_ts_iso: '2026-12-22T15:55:00-05:00', marco: '5m' }));
  });

  it('si no se puede activar lo dice, y en modo básico no sale el botón', async () => {
    const user = userEvent.setup();
    falla = true;
    const { unmount } = cabecera();
    const boton = await screen.findByRole('button', { name: '⏪ Replay' });
    await waitFor(() => expect(boton).toBeEnabled()); // Hasta que se va la capa de carga de antes.
    await user.click(boton);
    expect(await screen.findByRole('alert')).toHaveTextContent('Hay una grabación en curso.');
    unmount();
    cabecera(false);
    await screen.findByText(/Descarga:/);
    expect(screen.queryByRole('button', { name: '⏪ Replay' })).toBeNull();
  });
});

describe('Grabar señales del pasado', () => {
  it('graba el rango elegido con sus activos y su dirección, sin mover el Replay', async () => {
    const user = userEvent.setup();
    pintar(<GrabacionPasado tickersRadar={['AAPL', 'NVDA']} favoritos={[]} onGrabado={() => {}} />);
    expect(await screen.findByRole('textbox', { name: 'Dirección a grabar del pasado' })).toHaveValue('Solo compras');
    await user.click(screen.getByRole('textbox', { name: 'Dirección a grabar del pasado' }));
    await user.click(await screen.findByRole('option', { name: 'Solo ventas' }));
    expect(enviados('/api/replay/estado')).toEqual([{ marco: '5m', grabar_retro_direccion: 'Ventas' }]);

    // Desde: el día en el que quedó el Replay, desde su primera vela; hasta: el presente.
    const desde = screen.getByRole('textbox', { name: 'Desde' });
    expect(desde).toHaveValue('2026-12-22');
    expect(screen.getByRole('textbox', { name: 'Desde: hora NY' })).toHaveValue('09:30');
    expect(screen.getByRole('textbox', { name: 'Hasta' })).toHaveValue('');
    await user.click(desde);
    await user.click(await screen.findByRole('option', { name: '2026-12-21' }));
    const marcos = within(screen.getByRole('group', { name: 'Marcos a grabar del pasado' }));
    await user.click(marcos.getByRole('checkbox', { name: '1h' }));
    const grabar = screen.getByRole('button', { name: '▶️ Grabar (5m, 1h)' });
    await waitFor(() => expect(grabar).toBeEnabled()); // Hasta tener los días de los marcos marcados.
    await user.click(grabar);
    await waitFor(() => expect(enviados('/api/replay/retro/iniciar')).toHaveLength(1));
    expect(enviados('/api/replay/retro/iniciar')[0]).toMatchObject({
      marcos: ['5m', '1h'],
      desde_ts_iso: '2026-12-21T09:30:00-05:00',
      hasta_ts_iso: null,
      alcance: 'Todos los activos',
      direccion: 'Ventas',
    });
    expect(enviados('/api/replay/estado')).toHaveLength(1);
    expect(await screen.findByText(/Grabación iniciada en 5m, 1h/)).toBeInTheDocument();
  });

  it('los días y las horas son los de los marcos marcados, y dice cuál empieza más tarde', async () => {
    const user = userEvent.setup();
    pintar(<GrabacionPasado tickersRadar={['AAPL']} favoritos={[]} onGrabado={() => {}} />);
    await screen.findByRole('textbox', { name: 'Desde: hora NY' });
    const marcos = within(screen.getByRole('group', { name: 'Marcos a grabar del pasado' }));
    await user.click(marcos.getByRole('checkbox', { name: '1D' }));
    await user.click(screen.getByRole('textbox', { name: 'Desde' }));
    await user.click(await screen.findByRole('option', { name: '2025-03-04' }));
    // De ese día solo hay 1D: no se elige hora. 5m se graba desde donde tiene velas.
    expect(screen.queryByRole('textbox', { name: 'Desde: hora NY' })).toBeNull();
    expect(screen.getByText('5m empieza el 2026-12-21: no hay velas antes.')).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: '▶️ Grabar (5m, 1D)' }));
    await waitFor(() => expect(enviados('/api/replay/retro/iniciar')[0]).toMatchObject({ marcos: ['5m', '1D'], desde_ts_iso: '2025-03-04T00:00:00-05:00' }));
    // Si «Hasta» queda antes de sus velas, no se graba.
    await user.click(screen.getByRole('textbox', { name: 'Hasta' }));
    await user.click(await screen.findByRole('option', { name: '2025-03-04', hidden: false }));
    expect(screen.getByText('5m no se grabará: sus velas empiezan el 2026-12-21.')).toBeInTheDocument();
    // Sin 1D, esos días ya no están: el más cercano que hay.
    await user.click(marcos.getByRole('checkbox', { name: '1D' }));
    await waitFor(() => expect(screen.getByRole('textbox', { name: 'Desde' })).toHaveValue('2026-12-21'));
    expect(screen.queryByText(/no hay velas antes/)).toBeNull();
  });

  it('dentro del Replay propone empezar en su vela, y enseña las que se están grabando', async () => {
    replay = {
      ...replay,
      modo_replay: true,
      en_curso: true,
      marcos_en_curso: ['5m'],
      trabajos_retro: [{ id: 'a', marco: '5m', estado: 'en_curso', velas_total: 10, velas_hechas: 4, senales_nuevas: 2 }],
    };
    pintar(<GrabacionPasado tickersRadar={['AAPL']} favoritos={[]} onGrabado={() => {}} />);
    expect(await screen.findByRole('textbox', { name: 'Desde: hora NY' })).toHaveValue('12:00');
    expect(screen.getByRole('button', { name: '⏳ Grabando…' })).toBeDisabled();
    expect(screen.getByText('4/10')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: '⏹️ Cancelar 5m' })).toBeEnabled();
  });
});
