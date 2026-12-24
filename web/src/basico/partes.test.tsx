import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MantineProvider } from '@mantine/core';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { tema } from '../tema';
import { PanelSenalGrafico } from './PanelSenalGrafico';
import { QueHagoAhora } from './QueHagoAhora';
import type { PosicionGrafico } from '../api/tipos';

vi.mock('../api/useEventosWs', () => ({ useEventosWs: () => 'conectado' }));

/** 🪜 Operaciones por partes del modo básico: escenarios complicados que antes fallaban. */

const tramos = [
  { parte: 1, tipo: 'ahora', pct: 50, acciones: 5.905, precio: 123.35, cuando: 'Ahora' },
  { parte: 2, tipo: 'retroceso', pct: 50, acciones: 5.905, precio: 120, cuando: 'Si retrocede a $120.00' },
];
const fila = (Veredicto = 'COMPRA') => ({
  Ticker: 'WMT', Veredicto, Confluencia: 8, Prob_1R: '⏳', SL: '$113.71', TP: '$142.64', Acciones: '11.81',
  Entrada_Plan: { partes: 2, motivos: ['x'], tramos, riesgo_max_usd: 100, stop: 113.71 },
});
const posicion = (extra = {}) => ({
  id: 'p1', ticker: 'WMT', direccion: 'COMPRA', ficticia: false, marco: '5m', cantidad: 5.905, precio_entrada: 123.35, partes: 2,
  en_curso_texto: '✅ En curso · llevas 5.905 de 11.81 acc.', compradas: 5.905, total: 11.81, sl: 113.71, tp: 142.64, pnl_usd: 5,
  r_actual: 0.1, precio_actual: 120, salida: null, puede_anadir: true,
  siguiente: { parte: 2, tipo: 'retroceso', acciones: 5.905, precio: 120, estado: 'lista', texto: 'Toca la parte 2 de WMT' }, ...extra,
});

describe('operaciones por partes', { timeout: 60000 }, () => {
  let radar: Record<string, unknown>;
  let envios: { url: string; cuerpo: Record<string, unknown> }[];
  let responde: (url: string) => [number, unknown];
  beforeEach(() => {
    window.localStorage.clear();
    envios = [];
    responde = () => [200, { mensaje: 'Registrada' }];
    radar = {
      disponible: true, marco: '5m', motivo: '', columnas: [], favoritos: [], filas: [fila()], basico_filas: [fila()],
      posiciones_basico: [], en_horario_regular: true, permitir_fraccionadas: true, gestion_riesgo_activa: true,
    };
    vi.stubGlobal('fetch', vi.fn(async (url: string, o?: RequestInit) => {
      let [estado, cuerpo]: [number, unknown] = [200, url.startsWith('/api/radar/') ? radar : {}];
      if (o?.body) {
        envios.push({ url, cuerpo: JSON.parse(String(o.body)) });
        [estado, cuerpo] = responde(url);
      }
      return new Response(JSON.stringify(cuerpo), { status: estado, headers: { 'Content-Type': 'application/json' } });
    }));
  });
  afterEach(() => vi.unstubAllGlobals());

  const u = userEvent.setup();
  const lecturas = () => vi.mocked(fetch).mock.calls.filter(([url]) => String(url).startsWith('/api/radar/')).length;
  const montar = async () => {
    render(<MantineProvider theme={tema} forceColorScheme="dark"><QueHagoAhora /></MantineProvider>);
    await waitFor(() => expect(screen.getAllByText('WMT').length).toBeGreaterThan(0));
  };
  const abrir = async (nombre: RegExp = /✅ Entré/) => {
    await u.click(screen.getByRole('button', { name: nombre }));
    return within(await screen.findByRole('dialog'));
  };
  const confirmar = () => screen.getByRole<HTMLButtonElement>('button', { name: '✅ Confirmar' });

  it('al borrar el precio y escribirlo de nuevo se registra el que escribiste', async () => {
    await montar();
    const d = await abrir();
    const precio = d.getByLabelText<HTMLInputElement>('Precio');
    await u.click(precio);
    await u.keyboard('{End}' + '{Backspace}'.repeat(8));
    expect(precio.value).toBe('');
    expect(confirmar()).toBeDisabled();
    await u.keyboard('123.40');
    await u.clear(d.getByLabelText('Acciones'));
    await u.type(d.getByLabelText('Acciones'), '0.05');
    await u.click(confirmar());
    expect(envios[0].cuerpo).toMatchObject({ precio_entrada: 123.4, cantidad: 0.05 });
  });

  it('una parte más avisa del límite diario y dice cuántas acciones tenías', async () => {
    Object.assign(radar, { limite_diario_alcanzado: true, limite_diario_motivos: ['tope'], posiciones_basico: [posicion()] });
    await montar();
    await abrir();
    expect(confirmar()).toBeDisabled();
    await u.click(screen.getByLabelText('Lo sé, registrar igualmente'));
    await u.click(confirmar());
    expect(envios[0].cuerpo).toMatchObject({ promediar_pos_id: 'p1', parte_plan: 2, tenia: 5.905 });
  });

  it('si la parte ya estaba apuntada no deja repetirla y pone las tarjetas al día', async () => {
    radar.posiciones_basico = [posicion()];
    responde = () => [409, { detail: 'Tu operación de WMT ha cambiado' }];
    await montar();
    await abrir();
    const antes = lecturas();
    await u.click(confirmar());
    expect(await screen.findByText(/ha cambiado/)).toBeInTheDocument();
    expect(confirmar()).toBeDisabled();
    expect(screen.queryByRole('button', { name: 'Registrar de todos modos' })).toBeNull();
    await waitFor(() => expect(lecturas()).toBeGreaterThan(antes));
  });

  it('con las fraccionadas apagadas enseña las acciones que registra', async () => {
    Object.assign(radar, { permitir_fraccionadas: false, posiciones_basico: [posicion()] });
    await montar();
    const d = await abrir();
    expect(d.getByLabelText<HTMLInputElement>('Acciones').value).toBe('5.905');
    await u.click(confirmar());
    expect(envios[0].cuerpo.cantidad).toBe(5.905);
  });

  it('avisa si el precio de la parte ya pasó el Stop', async () => {
    radar.posiciones_basico = [posicion()];
    await montar();
    const d = await abrir();
    expect(screen.queryByText(/ya ha pasado tu Stop/)).toBeNull();
    await u.clear(d.getByLabelText('Precio'));
    await u.type(d.getByLabelText('Precio'), '113');
    expect(screen.getByText(/ya ha pasado tu Stop/)).toBeInTheDocument();
  });

  it('una operación de otro marco lo dice y no viene marcada para cerrarla', async () => {
    Object.assign(radar, { basico_filas: [fila('VENTA')], posiciones_basico: [posicion({ marco: '1D', siguiente: null })] });
    await montar();
    expect(screen.getByText(/Abierta en 1D: se guía por ese marco, no por la señal de 5m/)).toBeInTheDocument();
    await abrir();
    expect(screen.getByRole('checkbox')).not.toBeChecked();
    await u.click(confirmar());
    expect(envios.map((e) => e.url)).toEqual(['/api/posiciones']);
  });

  it('con una del marco y otra de un portafolio, solo ofrece cerrar la del marco', async () => {
    Object.assign(radar, {
      basico_filas: [fila('VENTA')],
      posiciones_basico: [posicion({ id: 'p2', marco: '1D', de_portafolio: true, cantidad: 50, compradas: null, siguiente: null }), posicion({ cantidad: 4 })],
    });
    await montar();
    await abrir(/✅ Entré: /);
    expect(screen.getByRole('checkbox')).toBeChecked();
    expect(screen.getByText(/Cerré mi compra de WMT \(4 acc\.\)/)).toBeInTheDocument();
    await u.click(confirmar());
    expect(envios.map((e) => e.url)).toEqual(['/api/posiciones/p1/cerrar', '/api/posiciones']);
  });

  it('si se cierra la contraria y se rechaza la nueva, avisa y se puede volver a intentar', async () => {
    Object.assign(radar, { basico_filas: [fila('VENTA')], posiciones_basico: [posicion({ siguiente: null })] });
    responde = (url) => (url.endsWith('/cerrar') ? [200, {}] : [422, { detail: 'Excede el Riesgo Máx.' }]);
    await montar();
    await abrir();
    const antes = lecturas();
    await u.click(confirmar());
    expect(await screen.findByText(/Excede el Riesgo Máx\. Tu operación anterior sí ha quedado cerrada/)).toBeInTheDocument();
    await waitFor(() => expect(lecturas()).toBeGreaterThan(antes));
    await u.click(screen.getByRole('button', { name: 'Cancelar' }));
    // Aunque la tarjeta aún no se hubiera enterado, que ya esté cerrada no impide entrar.
    responde = (url) => (url.endsWith('/cerrar') ? [404, { detail: 'Posición abierta no encontrada.' }] : [201, { mensaje: 'Registrada' }]);
    await abrir();
    await u.click(confirmar());
    expect(await screen.findByText('Registrada')).toBeInTheDocument();
  });

  it('«+ Añadir acciones» solo sale si conviene, también con varias posiciones del activo', async () => {
    radar.posiciones_basico = [posicion({ cantidad: 2, siguiente: null, puede_anadir: false })];
    await montar();
    expect(screen.queryByText(/disponibles/)).toBeNull();
    radar.posiciones_basico = [posicion({ cantidad: 2, siguiente: null }), posicion({ id: 'p2', cantidad: 50, compradas: null, total: null, siguiente: null })];
    window.dispatchEvent(new Event('warren:posiciones-cambiadas'));
    expect(await screen.findByText(/9\.81 acciones disponibles/)).toBeInTheDocument();
  });

  it('el gráfico mide la R con lo que arriesgaste al entrar', () => {
    const p: PosicionGrafico = { id: 'x', direccion: 'LONG', ficticia: false, entrada: 100, cantidad: 5, sl: 101, tp: 130, riesgo_unitario: 5, marco: '5m' };
    render(
      <MantineProvider forceColorScheme="dark">
        <PanelSenalGrafico ticker="WMT" marco="5m" fila={null} seg={null} precio={110} swing={false} posiciones={[p, { ...p, id: 'y', sl: 100 }]} onCambiarMarco={() => {}} />
      </MantineProvider>,
    );
    expect(screen.getAllByText(/\+2,0R/)).toHaveLength(2);
  });
});
