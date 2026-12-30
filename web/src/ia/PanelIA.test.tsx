import { MantineProvider } from '@mantine/core';
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { AnalisisIA, EstadoIA } from '../api/tipos';
import { SidebarIA } from './SidebarIA';
import { comoAcabo } from './formato';
import { pedirAnalisis } from './pedirAnalisis';

const nada = { objetivo: 0, stop: 0 };
const ESTADO: EstadoIA = { activada: true, tope: 5, gastado: 0.02, modelo: 'Claude Opus 5.6', cuenta: 'propia', aciertos: { a_favor: nada, dudosa: nada, en_contra: nada } };
const ANALISIS: AnalisisIA = {
  id: 1, creado: 1798650000, tipo: 'entrada', ticker: 'SMCI', marco: '5m', direccion: 'LONG', motivo: '', a_fondo: false, datos: {}, dialogo: [],
  respuesta: { conclusion: 'en_contra', seguridad: 'media', resumen: 'Los marcos mayores no acompañan.', razones: ['Confluencia −6.97'], en_contra: 'x', invalida: 'y', falta: [] },
  seguimiento: { precio: 26.02 }, modelo: 'claude-opus-5-6', coste: 0.018,
};
let estado = ESTADO;
const peticiones: { url: string; metodo: string; cuerpo: Record<string, unknown> }[] = [];

beforeEach(() => {
  estado = ESTADO;
  peticiones.length = 0;
  vi.stubGlobal('fetch', async (url: string, init?: RequestInit) => {
    const metodo = init?.method ?? 'GET';
    if (metodo !== 'GET') peticiones.push({ url, metodo, cuerpo: JSON.parse(String(init?.body ?? '{}')) });
    if (url.endsWith('/clave')) estado = { ...estado, cuenta: 'propia' };
    const cuerpo = url.includes('/historial')
      ? { analisis: [], total: 0, activos: [], estado }
      : url.endsWith('/analizar')
        ? { analisis: ANALISIS, repetido: false, estado }
        : estado;
    return { ok: true, status: 200, json: async () => cuerpo } as Response;
  });
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

const pintar = () => render(<MantineProvider><SidebarIA sinEventos={false} /></MantineProvider>);

describe('panel de IA', () => {
  it('el botón de una pantalla solo lo prepara; se pide al pulsar «Analizar»', async () => {
    pintar();
    pedirAnalisis({ tipo: 'entrada', ticker: 'SMCI', direccion: 'SHORT' });
    const boton = await screen.findByRole('button', { name: 'Analizar' });
    await waitFor(() => expect((boton as HTMLButtonElement).disabled).toBe(false));
    expect(peticiones).toHaveLength(0);
    fireEvent.click(boton);
    expect(await screen.findByText('Los marcos mayores no acompañan.')).toBeTruthy();
    expect(peticiones).toHaveLength(1);
    expect(peticiones[0].cuerpo).toMatchObject({ tipo: 'entrada', ticker: 'SMCI', direccion: 'SHORT', a_fondo: false });
    expect(screen.getByText('En contra')).toBeTruthy();
  });

  it('una comparación tampoco se pide hasta confirmarla en el panel', async () => {
    const activos = [{ ticker: 'PG', direccion: 'SHORT' as const }, { ticker: 'SNDK', direccion: 'SHORT' as const }];
    pintar();
    pedirAnalisis({ tipo: 'comparar', activos });
    const boton = await screen.findByRole('button', { name: 'Comparar los 2' });
    await waitFor(() => expect((boton as HTMLButtonElement).disabled).toBe(false));
    expect(peticiones).toHaveLength(0);
    fireEvent.click(boton);
    await waitFor(() => expect(peticiones).toHaveLength(1));
    expect(peticiones[0].cuerpo).toMatchObject({ tipo: 'comparar', activos });
  });

  it('sin clave la pide, y tras guardarla vacía el campo', async () => {
    estado = { ...ESTADO, cuenta: 'ninguna' };
    pintar();
    fireEvent.click(screen.getByRole('button', { name: 'Análisis con IA' }));
    const campo = (await screen.findByLabelText(/Tu clave de la Consola/)) as HTMLInputElement;
    expect(campo.type).toBe('password');
    fireEvent.change(campo, { target: { value: 'sk-ant-prueba' } });
    fireEvent.click(screen.getByRole('button', { name: 'Comprobar y guardar' }));
    await waitFor(() => expect(peticiones.map((p) => p.url)).toEqual(['/api/ia/clave', '/api/ia/ajustes']));
    // Ya conectada, los ajustes se pliegan y la clave no queda en la pantalla.
    await waitFor(() => expect(screen.queryByLabelText(/Tu clave de la Consola/)).toBeNull());
  });
});

describe('cómo acabó', () => {
  it('dice lo que hizo el precio y tu operación', () => {
    expect(comoAcabo(ANALISIS)).toEqual([]);
    expect(comoAcabo({ ...ANALISIS, seguimiento: { precio: 1, pct: -0.58, resultado: 'stop' }, tu_operacion: { estado: 'cerrada', pct: 1.2 } })).toEqual([
      'Después, la compra tocó su Stop (-0.58 %).',
      'Tu operación acabó en +1.20 %.',
    ]);
  });
});
