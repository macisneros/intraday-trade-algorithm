import { cleanup, render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MantineProvider } from '@mantine/core';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { GestionPosicionAbierta } from './GestionPosicionAbierta';
import { CONDICIONES_CIERRE_DEFECTO } from './formato';
import type { DetallePosAbierta } from '../api/tipos';
import { tema } from '../tema';

const parte = (k = {}) => ({ parte: 2, tipo: 'retroceso', acciones: 10.191, precio: 57.1, texto: 'Parte 2 pendiente', ...k });
const pos = (k: Partial<DetallePosAbierta> = {}, siguiente: unknown = parte()) =>
  ({
    id: 'a', ticker: 'INTC', direccion: 'LONG', ficticia: false, marco: '4h', precio_entrada: 57.95, precio_actual: 58, sl: 54.6, tp: 64.66,
    cantidad: 13.588, nota: '', en_breakeven: false, ultima_vela_ts: '2026-12-23T10:00:00-05:00', sl_tocado_ts: '', tp_tocado_ts: '', veredicto_motor: 'COMPRA',
    confluencia_motor: 7.9, impulso_motor: '-', impulso_pct_motor: null, condicion_marco: '4h', condiciones_cierre: CONDICIONES_CIERRE_DEFECTO,
    etiqueta_selector: `sel-${k.id ?? 'a'}`, puede_be: false, help_be: '', marco_trailing: '4h', niveles_trailing: [], en_ganancia: false,
    plan: { partes: 3, total: 33.97, en_curso_texto: 'x', siguiente, salida: null }, ...k,
  }) as unknown as DetallePosAbierta;

let envios: Record<string, unknown>[] = [];
beforeEach(() => {
  envios = [];
  vi.stubGlobal('fetch', vi.fn(async (_u: string, o?: RequestInit) => {
    envios.push(JSON.parse(String(o?.body ?? '{}')));
    return new Response(JSON.stringify({ mensaje: 'ok' }), { status: 200 });
  }));
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

const ui = (detalles: DetallePosAbierta[], k = {}) => (
  <MantineProvider theme={tema} forceColorScheme="dark">
    <GestionPosicionAbierta
      detalles={detalles}
      paramsRiesgo={{ permitir_fraccionadas: true } as never}
      onEntreParte={async () => 'NO SE PUDO'}
      onDescartarParte={() => {}}
      onExito={() => {}}
      onError={() => {}}
      {...k}
    />
  </MantineProvider>
);
type Usuario = ReturnType<typeof userEvent.setup>;
const elegir = async (u: Usuario, id = 'a') => {
  await u.click(screen.getByRole('textbox', { name: 'Selecciona una posición abierta:' }));
  await u.click(await screen.findByRole('option', { name: `sel-${id}`, hidden: true }));
};
const escribir = async (u: Usuario, campo: string, texto: string) => {
  await u.clear(screen.getByLabelText(campo));
  await u.type(screen.getByLabelText(campo), texto);
};
const actualizar = (u: Usuario) => u.click(screen.getByRole('button', { name: '💾 Actualizar' }));
const SL = 'SL ($ · 0=sin)';

describe('Gestionar posición abierta', () => {
  it('al guardar la nota no cambia ni la entrada ni el Stop, y al cambiar la cantidad dice cuántas había', async () => {
    const u = userEvent.setup();
    render(ui([pos({ precio_entrada: 57.5857, sl: 57.5857, cantidad: 23.779 })]));
    await elegir(u);
    expect(screen.getByLabelText('Entrada ($)')).toHaveValue('57.5857');
    await escribir(u, 'Nota', 'hola');
    await actualizar(u);
    for (const campo of ['precio_entrada', 'sl', 'tp', 'cantidad', 'condiciones_cierre', 'portafolio_id']) expect(envios[0]).not.toHaveProperty(campo);
    expect(envios[0]).toMatchObject({ nota: 'hola' });
    await escribir(u, 'Cantidad', '20');
    await actualizar(u);
    expect(envios[1]).toMatchObject({ cantidad: 20, tenia: 23.779, precio_actual_ref: 58 });
  });

  it('respeta las acciones de centavos y no deja restos al escribir todas las acciones', async () => {
    const u = userEvent.setup();
    render(ui([pos({ precio_entrada: 0.5231, precio_actual: 0.5348, sl: 0.5049, tp: 0.5595 })]));
    await elegir(u);
    expect(screen.getByLabelText(SL)).toHaveValue('0.5049');
    await escribir(u, 'Cant. a cerrar', '13.588');
    await u.click(screen.getByRole('button', { name: '🔒 Cerrar INTC' }));
    expect(envios[0]).toMatchObject({ precio_salida: 0.5348, cantidad_cerrar: 13.588, tenia: 13.588 });
  });

  it('conserva lo que estás escribiendo si la posición cambia, salvo el campo que cambió', async () => {
    const u = userEvent.setup();
    const r = render(ui([pos()]));
    await elegir(u);
    await escribir(u, SL, '55.5');
    await escribir(u, 'Nota', 'larga');
    r.rerender(ui([pos({ cantidad: 23.779, precio_entrada: 57.5857 })]));
    expect(screen.getByLabelText(SL)).toHaveValue('55.5');
    expect(screen.getByLabelText('Nota')).toHaveValue('larga');
    expect(screen.getByLabelText('Cantidad')).toHaveValue('23.779');
    expect(screen.getByLabelText('Cant. a cerrar')).toHaveValue('23.779');
    r.rerender(ui([pos({ cantidad: 23.779, precio_entrada: 57.5857, sl: 57.5857 })]));
    expect(screen.getByLabelText(SL)).toHaveValue('57.5857');
  });

  it('pregunta si el Stop estaba mal escrito solo al acercarlo a la entrada', async () => {
    const u = userEvent.setup();
    render(ui([pos({ sl: 45.6 })]));
    await elegir(u);
    const casilla = () => screen.queryByLabelText(/estaba mal escrito/);
    for (const [sl, sale] of [['44', false], ['58', false], ['54.6', true]] as const) {
      await escribir(u, SL, sl);
      expect(Boolean(casilla()), sl).toBe(sale);
    }
    await u.click(casilla()!);
    await actualizar(u);
    expect(envios[0]).toMatchObject({ sl: 54.6, corrige_sl_inicial: true });
  });

  it('la tarjeta de la parte no arrastra nada a otra posición y avisa si el precio pasó tu Stop', async () => {
    const u = userEvent.setup();
    render(ui([pos(), pos({ id: 'b', ticker: 'NVDA' }, parte({ precio: null }))], { limiteDiario: 'perdiste mucho' }));
    await elegir(u);
    await escribir(u, 'Precio real (INTC)', '54');
    expect(screen.getByText(/ya ha pasado tu Stop/)).toBeInTheDocument();
    await u.click(screen.getByLabelText(/Confirmo sumar/));
    await u.click(screen.getByRole('button', { name: /Entré/ }));
    await screen.findByText('NO SE PUDO');
    await elegir(u, 'b');
    expect(screen.queryByText('NO SE PUDO')).toBeNull();
    expect(screen.queryByText(/ya ha pasado tu Stop/)).toBeNull();
    expect(screen.getByLabelText(/Confirmo sumar/)).not.toBeChecked();
    expect(screen.getByLabelText('Precio real (NVDA)')).toHaveValue('0');
  });

  it('al cerrar por un objetivo ya tocado propone ese precio, el de su hora', async () => {
    const u = userEvent.setup();
    render(ui([pos({ tp_tocado_ts: '2026-12-23T09:50:00-05:00', precio_actual: 62 })]));
    await elegir(u);
    const motivo = async (m: string) => {
      await u.click(screen.getByRole('textbox', { name: 'Motivo de cierre' }));
      await u.click(await screen.findByRole('option', { name: m, hidden: true }));
    };
    await motivo('TP');
    expect(screen.getByLabelText('Precio salida ($)')).toHaveValue('64.66');
    await motivo('Manual');
    expect(screen.getByLabelText('Precio salida ($)')).toHaveValue('62');
  });

  it('sin objetivo no se inventa uno en «Cómo salir»', async () => {
    const u = userEvent.setup();
    const salida = { partes: 1, sin_objetivo: true, tramos: [{ parte: 1, r: 1, precio: 61.3, cuando: 'Todo en el objetivo +1R', acciones: 13.588, cerradas: 0, estado: 'pendiente', stop_despues: null, stop_despues_texto: '', stop_hecho: false }] };
    render(ui([pos({ tp: null, plan: { en_curso_texto: 'x', siguiente: null, salida } as never })]));
    await elegir(u);
    expect(screen.getByText(/sin objetivo/)).toBeInTheDocument();
    expect(screen.queryByText(/Todo en el objetivo/)).toBeNull();
  });

  it('sin Stop ni objetivo, al corregir la entrada propone los de la app, y se pueden quitar', async () => {
    const plan = { precio_entrada: 58, sl: 55, tp: 64, marco: '4h' };
    vi.stubGlobal('fetch', vi.fn(async (url: string, o?: RequestInit) => {
      if (String(url).includes('plan-radar')) return new Response(JSON.stringify({ plan }), { status: 200 });
      envios.push(JSON.parse(String(o?.body ?? '{}')));
      return new Response(JSON.stringify({ mensaje: 'ok' }), { status: 200 });
    }));
    const u = userEvent.setup();
    render(ui([pos({ sl: null, tp: null })]));
    await elegir(u);
    await escribir(u, 'Entrada ($)', '59');
    await screen.findByTestId('niveles-propuestos');
    expect(screen.getByLabelText(SL)).toHaveValue('56');
    expect(screen.getByLabelText('TP ($ · 0=sin)')).toHaveValue('65');
    await actualizar(u);
    expect(envios[0]).toMatchObject({ precio_entrada: 59, sl: 56, tp: 65 });
    // Con la entrada muy por encima del precio de ahora (58), ese Stop ya estaría pasado.
    await escribir(u, 'Entrada ($)', '62');
    expect(screen.getByLabelText(SL)).toHaveValue('0');
    expect(screen.getByTestId('niveles-propuestos')).toHaveTextContent('No se propone el Stop');
    // De vuelta en la entrada guardada, se quedan calculados para ella.
    await escribir(u, 'Entrada ($)', '57.95');
    expect(screen.getByLabelText(SL)).toHaveValue('54.95');
    await u.click(screen.getByRole('button', { name: 'Quitarlos' }));
    await escribir(u, 'Entrada ($)', '59');
    expect(screen.getByLabelText('TP ($ · 0=sin)')).toHaveValue('0');
    // Con la entrada guardada, el botón los trae igual.
    await escribir(u, 'Entrada ($)', '57.95');
    await u.click(screen.getByRole('button', { name: '💡 Proponer Stop y objetivo' }));
    expect(screen.getByLabelText(SL)).toHaveValue('54.95');
  });
});
