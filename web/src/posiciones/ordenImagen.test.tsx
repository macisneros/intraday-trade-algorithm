import { MantineProvider } from '@mantine/core';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { OrdenLeida } from '../api/tipos';
import { RegistrarPosicion } from './RegistrarPosicion';
import { camposDeOrden, dudasDeOrden, momentoNy } from './ordenImagen';

vi.mock('./ordenImagen', async (original) => ({ ...(await original<object>()), prepararImagen: async () => ({ imagen: 'x'.repeat(40), tipo: 'image/png' }) }));

const ORDEN: OrdenLeida = {
  ticker: 'KO', clase: 'bolsa', lado: 'compra', efecto: 'no_se_ve', estado: 'ejecutada', unidad: 'unidades', precio: 61.23, cantidad: 12, importe: null,
  stop: 60, objetivo: null, comision: 1.5, apalancamiento: null, moneda: 'USD', fecha: '2026-12-23', hora: '10:31', zona: 'NY',
};

describe('ordenImagen', () => {
  it('pasa la hora a Nueva York y los lotes a unidades', () => {
    expect(momentoNy({ ...ORDEN, hora: '16:31', zona: '+01:00' }, 'local')).toEqual(['2026-12-23', '10:31']);
    expect(momentoNy({ ...ORDEN, zona: '' }, 'NY')).toEqual(['2026-12-23', '10:31']);
    expect(camposDeOrden({ ...ORDEN, ticker: 'EUR/USD', cantidad: 0.2, unidad: 'lotes' })).toMatchObject({ ticker: 'EURUSD=X', cantidad: 20000 });
    expect(camposDeOrden({ ...ORDEN, cantidad: null, importe: 122.46 }).cantidad).toBe(2);
  });

  it('pide confirmar cierres, ventas y órdenes sin ejecutar', () => {
    const texto = (o: Partial<OrdenLeida>, suyas: object[] = []) => dudasDeOrden({ ...ORDEN, ...o }, suyas as never[]).join(' ');
    expect(texto({})).toBe('');
    expect(texto({ efecto: 'cierra' })).toContain('orden de cierre');
    expect(texto({ lado: 'venta' })).toContain('SHORT');
    expect(texto({ lado: 'venta' }, [{ ticker: 'KO', direccion: 'LONG' }])).toContain('contraria');
    expect(texto({ estado: 'pendiente' })).toContain('pendiente');
  });
});

describe('Registrar desde una imagen', () => {
  let posts: { url: string; cuerpo: Record<string, unknown> }[];
  let leida: OrdenLeida;
  /** Lo que la API no deja pasar sin permiso, en orden. */
  let frenos: string[];
  beforeEach(() => {
    posts = [];
    leida = ORDEN;
    frenos = [];
    URL.createObjectURL = () => 'blob:x';
    URL.revokeObjectURL = () => undefined;
    vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      if (init?.method === 'POST') posts.push({ url, cuerpo: JSON.parse(String(init.body)) });
      const freno = url.endsWith('/api/posiciones') ? frenos.shift() : undefined;
      if (freno) return new Response(JSON.stringify({ detail: 'No cabe' }), { status: 422, headers: { 'X-Motivo': freno } });
      const body = url.includes('/ia/estado') ? { activada: true, cuenta: 'propia' } : url.includes('leer-orden') ? { ordenes: [leida] } : { mensaje: 'ok' };
      return new Response(JSON.stringify(body), { status: 200, headers: { 'Content-Type': 'application/json' } });
    }));
  });
  afterEach(() => vi.unstubAllGlobals());

  const abrir = async (abiertas: object[] = []) => {
    const u = userEvent.setup();
    const registrada = vi.fn();
    render(<MantineProvider env="test"><RegistrarPosicion abiertas={abiertas as never} tickersRadar={[]} tickersCache={[]} enPopUp onExito={() => {}} onRegistrada={registrada} onError={() => {}} /></MantineProvider>);
    await u.click(screen.getByLabelText(/Desde una imagen/));
    expect(screen.queryByLabelText('Ticker')).toBeNull();
    fireEvent.change(screen.getByLabelText('Imagen de la orden'), { target: { files: [new File(['x'], 'o.png', { type: 'image/png' })] } });
    expect(posts).toHaveLength(0);
    await u.click(await screen.findByRole('button', { name: /Registrar posición/ }));
    return { u, registrada };
  };
  const pulsar = async (u: ReturnType<typeof userEvent.setup>, name: string | RegExp) => u.click(await screen.findByRole('button', { name }));

  it('solo pregunta por las condiciones si no hay nada más', async () => {
    const { u, registrada } = await abrir();
    await pulsar(u, 'Registrar sin condiciones');
    await waitFor(() => expect(registrada).toHaveBeenCalledOnce());
    expect(posts[1].cuerpo).toMatchObject({ ticker: 'KO', direccion: 'LONG', precio_entrada: 61.23, cantidad: 12, sl: 60, tp: null, comision: 1.5, setup: '-', entrada_ts: '2026-12-23T10:31:00' });
    expect(posts[1].cuerpo.condiciones_cierre).toMatchObject({ activa: false });
  });

  it('cada restricción sale en su pop-up y se reintenta con tu permiso', async () => {
    frenos = ['fuera_mercado', 'riesgo'];
    const { u, registrada } = await abrir();
    await pulsar(u, 'Registrar sin condiciones');
    await screen.findByText('🕒 Operación fuera de mercado');
    await pulsar(u, 'Registrar igualmente');
    await screen.findByText('💼 Supera tu Gestión de Riesgo');
    await pulsar(u, 'Registrar igualmente');
    await waitFor(() => expect(registrada).toHaveBeenCalledOnce());
    expect(posts.at(-1)?.cuerpo).toMatchObject({ permitir_fuera_mercado: true, ignorar_limites_riesgo: true });
  });

  it('con el activo ya abierto pregunta, y al cancelar no registra ni vuelve a pagar', async () => {
    const { u, registrada } = await abrir([{ id: 'a', ticker: 'KO', direccion: 'LONG', ficticia: false, cantidad: 5, precio_entrada: 60, etiqueta_selector: 'KO 5' }]);
    await pulsar(u, 'Cancelar');
    expect(posts).toHaveLength(1);
    await pulsar(u, /Registrar posición$/);
    await pulsar(u, /Sumar a: KO 5/);
    await waitFor(() => expect(registrada).toHaveBeenCalledOnce());
    expect(posts.map((p) => p.url)).toEqual(['/api/ia/leer-orden', '/api/posiciones']);
    expect(posts[1].cuerpo).toMatchObject({ promediar_pos_id: 'a', tenia: 5 });
  });

  it('el apalancamiento sale siempre: el de la imagen o, si no se ve, el que pongas', async () => {
    const { u, registrada } = await abrir();
    expect(await screen.findByText(/No sale en la imagen/)).toBeTruthy();
    const campo = screen.getByLabelText('⚖️ Apalancamiento');
    await u.clear(campo);
    await u.type(campo, '{End}20');
    await pulsar(u, 'Registrar sin condiciones');
    await waitFor(() => expect(registrada).toHaveBeenCalledOnce());
    expect(Number(posts[1].cuerpo.apalancamiento)).toBeGreaterThanOrEqual(20);
  });

  it('pide solo lo que no se ve', async () => {
    leida = { ...ORDEN, cantidad: null };
    const { u, registrada } = await abrir();
    await u.type(await screen.findByLabelText('Cantidad'), '7');
    expect(screen.queryByLabelText('Activo')).toBeNull();
    await pulsar(u, 'Continuar');
    await pulsar(u, 'Registrar sin condiciones');
    await waitFor(() => expect(registrada).toHaveBeenCalledOnce());
    expect(posts[1].cuerpo).toMatchObject({ cantidad: 7 });
  });
});
