import { cloneElement } from 'react';
import type * as React from 'react';
import { MantineProvider } from '@mantine/core';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { FilaRadar, PosicionBasico } from '../api/tipos';
import { PosicionRapida } from './PosicionRapida';

const plan = (ticker: string, precio: number, cantidad = 10) => ({
  plan: {
    ticker, direccion: 'LONG', precio_entrada: precio, cantidad, sl: precio - 5, tp: precio + 10, setup: 'T', marco: '5m',
    entrada_ts: '2026-12-23T11:00:00-05:00',
  },
  plan_entrada: {
    partes: 3,
    motivos: ['x'],
    tramos: [
      { parte: 1, tipo: 'ahora', pct: 40, acciones: 4, precio, cuando: 'Ahora' },
      { parte: 2, tipo: 'retroceso', pct: 30, acciones: 3, precio: precio - 2.5, cuando: 'Si retrocede' },
      { parte: 3, tipo: 'confirmacion', pct: 30, acciones: 3, precio, cuando: 'Si la siguiente vela cierra por encima' },
    ],
  },
  capital_disponible: 20000,
});
const filas = (...tks: string[]) => tks.map((t) => ({ Ticker: t, Veredicto: 'COMPRA' }) as unknown as FilaRadar);
const json = (d: unknown, status = 200) =>
  new Response(JSON.stringify(d), { status, headers: { 'Content-Type': 'application/json' } });

let planes: (url: string) => Response;
let posts: Record<string, unknown>[];

beforeEach(() => {
  posts = [];
  vi.stubGlobal(
    'fetch',
    vi.fn(async (url: string, init?: RequestInit) => {
      if (String(url).includes('plan-radar')) return planes(String(url));
      if (init?.method === 'POST') posts.push(JSON.parse(String(init.body)));
      return json({ mensaje: 'ok' });
    }),
  );
});
afterEach(() => vi.unstubAllGlobals());

const ui = (f: FilaRadar[], abiertas: PosicionBasico[] = []) => (
  <MantineProvider forceColorScheme="dark">
    <PosicionRapida
      filas={f}
      gestionRiesgoActiva
      permitirFraccionadas
      capitalCuenta={25000}
      exposicionMaxPct={100}
      capitalDisponible={20000}
      enHorarioRegular
      motivoHorario=""
      limiteDiarioAlcanzado={false}
      limiteDiarioMotivos={[]}
      conPlanEntrada
      abiertas={abiertas}
    />
  </MantineProvider>
);
const val = (l: string) => (screen.getByLabelText(l, { selector: 'input' }) as HTMLInputElement).value;
const acciones = () => (screen.getByRole('textbox', { name: 'Acciones' }) as HTMLInputElement).value;
const boton = () => screen.getByRole('button', { name: /(en KO|en PG|⏳)/ });

describe('PosicionRapida', () => {
  it('si no llegan los datos del activo nuevo no deja registrar con los del anterior', async () => {
    const u = userEvent.setup();
    planes = (url) => (url.includes('PG') ? json({ detail: 'x' }, 500) : json(plan('KO', 100)));
    render(ui(filas('KO', 'PG')));
    await waitFor(() => expect(boton()).toBeEnabled());
    await u.click(screen.getByRole('textbox', { name: 'Activo a operar:' }));
    await u.click(await screen.findByRole('option', { name: /PG/ }));
    expect(await screen.findByText(/No se pudieron cargar los datos de PG/)).toBeInTheDocument();
    expect(boton()).toBeDisabled();
    planes = () => json(plan('PG', 175));
    await u.click(screen.getByRole('button', { name: 'Reintentar' }));
    await waitFor(() => expect(boton()).toBeEnabled());
    expect(val('SL ($ · 0=sin SL)')).toBe('170.00');
  });

  it('sigue al Radar hasta que escribes algo', async () => {
    const u = userEvent.setup();
    planes = () => json(plan('KO', 100));
    const { rerender } = render(ui(filas('KO')));
    await waitFor(() => expect(val('Entrada ($)')).toBe('100.00'));
    planes = () => json(plan('KO', 102));
    rerender(ui(filas('KO')));
    await waitFor(() => expect(val('Entrada ($)')).toBe('102.00'));
    const sl = screen.getByLabelText('SL ($ · 0=sin SL)', { selector: 'input' });
    await u.clear(sl);
    await u.type(sl, '99');
    planes = () => json(plan('KO', 105));
    rerender(ui(filas('KO')));
    await new Promise((r) => setTimeout(r, 50));
    expect(val('Entrada ($)')).toBe('102.00');
    expect(Number(val('SL ($ · 0=sin SL)'))).toBe(99);
  });

  it('al sumar a una entrada a medias propone lo que falta', async () => {
    const u = userEvent.setup();
    planes = () => json(plan('KO', 100));
    const a = {
      id: 'a', ticker: 'KO', direccion: 'COMPRA', ficticia: false, cantidad: 4, precio_entrada: 100, partes: 3,
      en_curso_texto: '', siguiente: { parte: 2, acciones: 3 },
    };
    render(ui(filas('KO'), [a as unknown as PosicionBasico]));
    await waitFor(() => expect(acciones()).toBe('4'));
    await u.click(screen.getByLabelText(/Sumar a la que tengo/));
    expect(acciones()).toBe('3');
    // Avisa de que cuenta como la parte que le falta, por si era una operación nueva.
    expect(screen.getByText((_, el) => el?.tagName === 'P' && /la parte 2 de esa operación, la que le falta/.test(el.textContent ?? ''))).toBeInTheDocument();
    await u.click(boton());
    await waitFor(() => expect(posts).toHaveLength(1));
    expect(posts[0]).toMatchObject({ promediar_pos_id: 'a', parte_plan: 2, cantidad: 3 });
  });

  it('al sumar, el Stop y el objetivo de la posición se mueven con su precio medio y pasan a ser los suyos', async () => {
    const u = userEvent.setup();
    planes = () => json(plan('KO', 100));
    const a = { id: 'a', ticker: 'KO', direccion: 'COMPRA', ficticia: false, cantidad: 4, precio_entrada: 100, partes: 1, en_curso_texto: '', siguiente: null, sl: 93, tp: 120 };
    render(ui(filas('KO'), [a as unknown as PosicionBasico]));
    await waitFor(() => expect(acciones()).toBe('4'));
    await u.click(screen.getByLabelText(/Sumar a la que tengo/));
    const sl = screen.getByLabelText('SL ($ · 0=sin SL)', { selector: 'input' }) as HTMLInputElement;
    expect([sl.value, sl.disabled]).toEqual(['93.00', false]);
    // 4 a $100 + 4 a $104: el precio medio sube $2, y el Stop y el objetivo con él.
    const e = screen.getByLabelText('Entrada ($)', { selector: 'input' });
    await u.clear(e);
    await u.type(e, '104');
    expect(val('SL ($ · 0=sin SL)')).toBe('95.00');
    expect(val('TP ($ · 0=sin TP)')).toBe('122.00');
    await u.click(boton());
    await waitFor(() => expect(posts).toHaveLength(1));
    expect(posts[0]).toMatchObject({ promediar_pos_id: 'a', sl: 95, tp: 122, cambia_niveles: true });
  });

  it('si la parte que falta ya no cabe en tu riesgo, propone la del plan y dice por qué', async () => {
    const u = userEvent.setup();
    planes = () => json(plan('KO', 100));
    const a = {
      id: 'a', ticker: 'KO', direccion: 'COMPRA', ficticia: false, cantidad: 4, precio_entrada: 100, partes: 3,
      en_curso_texto: '', siguiente: { parte: 2, acciones: 0, por_riesgo: true, del_plan: 3 },
    };
    render(ui(filas('KO'), [a as unknown as PosicionBasico]));
    await waitFor(() => expect(acciones()).toBe('4'));
    await u.click(screen.getByLabelText(/Sumar a la que tengo/));
    expect(acciones()).toBe('3');
    expect(screen.getByText((_, el) => el?.tagName === 'P' && /ya no cabe ninguna acción más en tu riesgo máximo/.test(el.textContent ?? ''))).toBeInTheDocument();
  });

  it('al sumar a una que ya entró entera, esta es una operación nueva y manda sus partes', async () => {
    const u = userEvent.setup();
    planes = () => json(plan('KO', 100));
    const a = { id: 'a', ticker: 'KO', direccion: 'COMPRA', ficticia: false, cantidad: 10, precio_entrada: 100, partes: 3, en_curso_texto: '', siguiente: null };
    render(ui(filas('KO'), [a as unknown as PosicionBasico]));
    await waitFor(() => expect(acciones()).toBe('4'));
    await u.click(screen.getByLabelText(/Sumar a la que tengo/));
    expect(acciones()).toBe('4');
    await u.click(boton());
    await waitFor(() => expect(posts).toHaveLength(1));
    expect(posts[0]).toMatchObject({ promediar_pos_id: 'a', parte_plan: null, cantidad: 4 });
    expect((posts[0].plan_entrada as { tramos: unknown[] }).tramos).toHaveLength(3);
    expect(screen.queryByText((_, el) => el?.tagName === 'P' && /de esa operación, la que le falta/.test(el.textContent ?? ''))).toBeNull();
  });

  it('sin capital libre no propone acciones', async () => {
    planes = () => json({ ...plan('KO', 100, 0), plan_entrada: null, capital_disponible: 0 });
    render(ui(filas('KO')));
    await waitFor(() => expect(val('Entrada ($)')).toBe('100.00'));
    expect(acciones()).toBe('0');
    expect(boton()).toBeDisabled();
  });

  it('contra la señal dice por qué no hay partes', async () => {
    planes = () => json({ ...plan('KO', 100), plan_entrada: null });
    render(ui([{ Ticker: 'KO', Veredicto: 'VENTA' } as unknown as FilaRadar]));
    expect((await screen.findByText('Sin entrada por partes')).parentElement).toHaveTextContent('la señal de KO es de VENTA');
  });

  it('sin señal también lo dice', async () => {
    planes = () => json({ ...plan('KO', 100), plan_entrada: null });
    render(ui([{ Ticker: 'KO', Veredicto: 'ESPERAR / NEUTRAL' } as unknown as FilaRadar]));
    expect((await screen.findByText('Sin entrada por partes')).parentElement).toHaveTextContent('KO no tiene señal ahora');
  });

  it('con «Entrar por partes» apagado no habla de partes, tampoco contra la señal', async () => {
    planes = () => json({ ...plan('KO', 100), entrada_por_partes: false, plan_entrada: null });
    render(ui([{ Ticker: 'KO', Veredicto: 'VENTA' } as unknown as FilaRadar]));
    await waitFor(() => expect(val('Entrada ($)')).toBe('100.00'));
    expect(screen.queryByText(/🪜/)).toBeNull();
  });

  it('al apagar «Entrar por partes» con algo escrito quita las partes y respeta lo tuyo', async () => {
    const u = userEvent.setup();
    const p = plan('KO', 100);
    planes = () => json(p);
    const { rerender } = render(ui(filas('KO')));
    await waitFor(() => expect(acciones()).toBe('4'));
    const sl = screen.getByLabelText('SL ($ · 0=sin SL)', { selector: 'input' });
    await u.clear(sl);
    await u.type(sl, '93');
    const deUna = { ...p.plan_entrada, partes: 1, por_partes: false, tramos: [{ ...p.plan_entrada.tramos[0], acciones: 10 }] };
    planes = () => json({ ...p, entrada_por_partes: false, plan_entrada: deUna });
    rerender(ui([{ Ticker: 'KO', Veredicto: 'COMPRA', Entrada_Plan: deUna } as unknown as FilaRadar]));
    await waitFor(() => expect(acciones()).toBe('10'));
    expect(screen.queryByText(/🪜/)).toBeNull();
    expect(Number(val('SL ($ · 0=sin SL)'))).toBe(93);
  });
});

type P = Partial<React.ComponentProps<typeof PosicionRapida>>;
const uiCon = (f: FilaRadar[], p: P = {}) => (
  <MantineProvider forceColorScheme="dark">
    <PosicionRapida filas={f} gestionRiesgoActiva permitirFraccionadas capitalCuenta={25000} exposicionMaxPct={100}
      capitalDisponible={20000} enHorarioRegular motivoHorario="" limiteDiarioAlcanzado={false} limiteDiarioMotivos={[]}
      conPlanEntrada abiertas={[]} {...p} />
  </MantineProvider>
);
const inp = (l: string) => screen.getByLabelText(l, { selector: 'input' }) as HTMLInputElement;
const listo = () => waitFor(() => expect(boton()).toBeEnabled());
const pausa = (ms = 60) => new Promise((r) => setTimeout(r, ms));
const E = 'Entrada ($)', SL = 'SL ($ · 0=sin SL)';
const elegir = async (u: ReturnType<typeof userEvent.setup>, campo: string, op: RegExp) => {
  await u.click(screen.getByRole('textbox', { name: campo }));
  await u.click(await screen.findByRole('option', { name: op }));
};
const segunDir = (url: string) => {
  const d = plan('KO', 100);
  if (url.includes('SHORT')) { d.plan.direccion = 'SHORT'; d.plan.sl = 105; d.plan.tp = 90; return json({ ...d, plan_entrada: null }); }
  return json(d);
};
const POS = { id: 'a', ticker: 'KO', direccion: 'COMPRA', ficticia: false, cantidad: 4, precio_entrada: 100, partes: 3, en_curso_texto: '', siguiente: { parte: 2, acciones: 3 } } as unknown as PosicionBasico;

describe('PosicionRapida: lo que escribes, sumar y los límites', () => {
  it('la dirección elegida a mano aguanta la siguiente lectura del Radar', async () => {
    const u = userEvent.setup(); planes = segunDir;
    const { rerender } = render(uiCon(filas('KO'))); await listo();
    await elegir(u, 'Dir.', /SHORT/); await listo(); expect(val(SL)).toBe('105.00');
    rerender(uiCon(filas('KO'))); await pausa(); await listo();
    expect(boton()).toHaveTextContent('SHORT');
  });
  it('lo escrito mientras llega una lectura no se pisa', async () => {
    const u = userEvent.setup(); planes = segunDir;
    const { rerender } = render(uiCon(filas('KO'))); await listo();
    const orig = globalThis.fetch;
    vi.stubGlobal('fetch', vi.fn(async (url: string, i?: RequestInit) => { if (String(url).includes('plan-radar')) await pausa(400); return orig(url, i); }));
    rerender(uiCon(filas('KO')));
    await u.clear(inp(SL)); await u.type(inp(SL), '97'); await pausa(600);
    expect(Number(val(SL))).toBe(97);
  });
  it('forzar límites se apaga al cambiar de activo', async () => {
    const u = userEvent.setup(); planes = (url) => json(plan(url.includes('PG') ? 'PG' : 'KO', 100));
    render(uiCon(filas('KO', 'PG'), { limiteDiarioAlcanzado: true, limiteDiarioMotivos: ['x'] }));
    await u.click(screen.getByLabelText(/Confirmo tomar posición en KO/)); await u.click(screen.getByLabelText(/Forzar registro/));
    await listo(); await elegir(u, 'Activo a operar:', /PG/); await pausa();
    expect([screen.getByLabelText(/Confirmo tomar posición en PG/), screen.getByLabelText(/Forzar registro/)].map((x) => (x as HTMLInputElement).checked)).toEqual([false, false]);
  });
  it('forzar límites se apaga después de registrar', async () => {
    const u = userEvent.setup(); planes = segunDir;
    render(uiCon(filas('KO'))); await listo();
    await u.click(screen.getByLabelText(/Forzar registro/)); await u.click(boton()); await waitFor(() => expect(posts).toHaveLength(1)); await pausa();
    expect(screen.getByLabelText(/Forzar registro/)).not.toBeChecked();
  });
  it('al sumar manda las acciones que tenías, para no sumar dos veces', async () => {
    const u = userEvent.setup(); planes = segunDir;
    render(uiCon(filas('KO'), { abiertas: [POS] })); await listo();
    await u.click(screen.getByLabelText(/Sumar a la que tengo/)); await u.click(boton()); await waitFor(() => expect(posts).toHaveLength(1));
    expect(posts[0].tenia).toBe(4);
  });
  it('al sumar, el precio sigue al mercado', async () => {
    const u = userEvent.setup(); planes = segunDir;
    const { rerender } = render(uiCon(filas('KO'), { abiertas: [POS] })); await listo();
    await u.click(screen.getByLabelText(/Sumar a la que tengo/));
    planes = () => json(plan('KO', 103)); rerender(uiCon(filas('KO'), { abiertas: [POS] })); await pausa();
    expect(val(E)).toBe('103.00');
  });
  it('al dejar de sumar se conserva lo que escribiste', async () => {
    const u = userEvent.setup(); planes = segunDir;
    render(uiCon(filas('KO'), { abiertas: [POS] })); await listo();
    await u.clear(inp(E)); await u.type(inp(E), '101.37');
    await u.click(screen.getByLabelText(/Sumar a la que tengo/)); await u.click(screen.getByLabelText(/Sumar a la que tengo/)); await pausa();
    expect(val(E)).toBe('101.37');
  });
  it('si la señal se da la vuelta con algo escrito, no guarda el plan de la señal vieja', async () => {
    const u = userEvent.setup(); planes = segunDir;
    const { rerender } = render(uiCon(filas('KO'))); await listo();
    await u.clear(inp(SL)); await u.type(inp(SL), '96');
    rerender(uiCon([{ Ticker: 'KO', Veredicto: 'VENTA' } as unknown as FilaRadar])); await pausa();
    expect(screen.queryByText('Sin entrada por partes')).not.toBeNull();
    await u.click(boton()); await waitFor(() => expect(posts).toHaveLength(1)); expect(posts[0].plan_entrada).toBeNull();
  });
  it('si tu activo sale un momento de la lista, no cambia a otro con lo que escribías', async () => {
    const u = userEvent.setup(); planes = (url) => json(plan(url.includes('PG') ? 'PG' : 'KO', url.includes('PG') ? 175 : 100));
    const { rerender } = render(uiCon(filas('KO', 'PG'))); await listo();
    await u.clear(inp(E)); await u.type(inp(E), '101.37');
    rerender(uiCon(filas('PG'))); await pausa(); rerender(uiCon(filas('KO', 'PG'))); await pausa();
    expect([boton().textContent, val(E)]).toEqual([expect.stringContaining('KO'), '101.37']);
  });
  it('ver el tamaño en $ y volver no cambia las acciones', async () => {
    const u = userEvent.setup();
    const d = plan('KO', 175.15); d.plan_entrada.tramos[0].acciones = 4.868; planes = () => json(d);
    const orig = globalThis.fetch;
    vi.stubGlobal('fetch', vi.fn(async (url: string, i?: RequestInit) => {
      if (!String(url).includes('calcular-tamano')) return orig(url, i);
      const q = new URL('http://x' + url).searchParams; const c = Math.round((Number(q.get('monto_usd')) / Number(q.get('precio_entrada'))) * 1e4) / 1e4;
      return json({ cantidad: c, caption: null, error: null });
    }));
    render(uiCon(filas('KO'))); await listo(); expect(acciones()).toBe('4.868');
    await u.click(screen.getByText('Monto ($)')); await pausa(); await u.click(screen.getByText('Acciones')); await pausa();
    expect(acciones()).toBe('4.868');
  });
  it('sin gestión ni fraccionadas, lo que se ve es lo que se registra', async () => {
    const u = userEvent.setup(); planes = () => json({ ...plan('KO', 100), plan_entrada: null });
    render(uiCon(filas('KO'), { gestionRiesgoActiva: false, permitirFraccionadas: false })); await listo();
    await u.click(screen.getByText('Monto ($)'));
    const m = screen.getByRole('textbox', { name: 'Monto ($)' }); await u.clear(m); await u.type(m, '460');
    await u.click(screen.getByText('Acciones')); await pausa(); const visto = Number(acciones());
    await u.click(boton()); await waitFor(() => expect(posts).toHaveLength(1)); expect(posts[0].cantidad).toBe(visto);
  });
  it('pasar por los campos sin escribir no congela el precio', async () => {
    const u = userEvent.setup(); planes = segunDir;
    const { rerender } = render(uiCon(filas('KO'))); await listo();
    await u.click(inp(E)); for (let i = 0; i < 4; i++) await u.tab();
    planes = () => json(plan('KO', 104)); rerender(uiCon(filas('KO'))); await pausa();
    expect(val(E)).toBe('104.00');
  });
  it('si la señal se da la vuelta sin tocar nada, lo dice', async () => {
    planes = segunDir; const { rerender } = render(uiCon(filas('KO'))); await listo();
    const s = plan('KO', 100); s.plan.direccion = 'SHORT'; s.plan.sl = 105; s.plan.tp = 90; planes = () => json(s);
    rerender(uiCon([{ Ticker: 'KO', Veredicto: 'VENTA' } as unknown as FilaRadar])); await pausa(); await listo();
    expect(boton()).toHaveTextContent('SHORT');
  });
  it('un fallo al calcular el monto no deja la cantidad vieja a la vista', async () => {
    const u = userEvent.setup(); planes = segunDir; const orig = globalThis.fetch;
    vi.stubGlobal('fetch', vi.fn(async (url: string, i?: RequestInit) => (String(url).includes('calcular-tamano') ? json({ detail: 'x' }, 500) : orig(url, i))));
    render(uiCon(filas('KO'))); await listo(); await u.click(screen.getByText('Monto ($)'));
    const m = screen.getByRole('textbox', { name: 'Monto ($)' }); await u.clear(m); await u.type(m, '2000'); await pausa();
    expect(screen.getByText(/Inversión/).textContent).toContain('2,000.00');
  });
  it('borrar las acciones al salir del campo sin capital no inventa 1', async () => {
    const u = userEvent.setup(); planes = () => json({ ...plan('KO', 100, 0), plan_entrada: null, capital_disponible: 0 });
    render(uiCon(filas('KO'), { permitirFraccionadas: false })); await waitFor(() => expect(val(E)).toBe('100.00'));
    await u.click(screen.getByRole('textbox', { name: 'Acciones' })); await u.tab(); expect(acciones()).toBe('0');
  });
  it('al sumar con la parte 2 y tocar ya la 3, propone las acciones de la 3', async () => {
    const u = userEvent.setup(); planes = segunDir;
    const { rerender } = render(uiCon(filas('KO'), { abiertas: [POS] })); await listo(); await u.click(screen.getByLabelText(/Sumar a la que tengo/));
    rerender(uiCon(filas('KO'), { abiertas: [{ ...POS, cantidad: 7, siguiente: { parte: 3, acciones: 5 } } as unknown as PosicionBasico] })); await pausa();
    await u.click(boton()); await waitFor(() => expect(posts).toHaveLength(1));
    expect([posts[0].parte_plan, posts[0].cantidad]).toEqual([3, 5]);
  });

  it('al sumar tras escribir otra cantidad, sigue la parte que toca y al desmarcar la devuelve', async () => {
    const u = userEvent.setup();
    planes = segunDir;
    const { rerender } = render(uiCon(filas('KO'), { abiertas: [POS] }));
    await listo();
    const campo = screen.getByRole('textbox', { name: 'Acciones' });
    await u.clear(campo);
    await u.type(campo, '7');
    await u.click(screen.getByLabelText(/Sumar a la que tengo/));
    expect(acciones()).toBe('3');
    rerender(uiCon(filas('KO'), { abiertas: [{ ...POS, cantidad: 7, siguiente: { parte: 3, acciones: 5 } } as unknown as PosicionBasico] }));
    await waitFor(() => expect(acciones()).toBe('5'));
    await u.click(screen.getByLabelText(/Sumar a la que tengo/));
    expect(acciones()).toBe('7');
  });

  it('si borras la posición a la que ibas a sumar, vuelve a ser una nueva y se va el aviso de antes', async () => {
    const u = userEvent.setup();
    planes = segunDir;
    const { rerender } = render(uiCon(filas('KO'), { abiertas: [] }));
    await listo();
    const nuevas = acciones();
    await u.click(boton());
    expect(await screen.findByText('ok')).toBeInTheDocument();
    rerender(uiCon(filas('KO'), { abiertas: [POS] }));
    expect(screen.getByText('ok')).toBeInTheDocument();
    await u.click(screen.getByLabelText(/Sumar a la que tengo/));
    expect(acciones()).toBe('3');
    rerender(uiCon(filas('KO'), { abiertas: [] }));
    await waitFor(() => expect(acciones()).toBe(nuevas));
    expect(screen.queryByLabelText(/Sumar a la que tengo/)).toBeNull();
    expect(screen.queryByText('ok')).toBeNull();
    await waitFor(() => expect(boton()).toBeEnabled());
    await u.click(boton());
    await waitFor(() => expect(posts).toHaveLength(2));
    expect(posts[1]).toMatchObject({ promediar_pos_id: null, parte_plan: null, tenia: null });
  });

  it('una divisa se registra en lotes, con sus decimales y el margen que retiene, aunque la bolsa esté cerrada', async () => {
    const u = userEvent.setup();
    vi.useFakeTimers({ toFake: ['Date'], now: new Date('2026-12-22T03:00:00Z') });
    try {
      const p = plan('EURUSD=X', 1.0725, 20_000);
      Object.assign(p.plan, { sl: 1.07012, tp: 1.07726 });
      planes = () => json({ ...p, plan_entrada: null, apalancamiento_divisas: 30, cambio_usd: 1 });
      const base = ui(filas('EURUSD=X'));
      render(<MantineProvider forceColorScheme="dark">{cloneElement(base.props.children, { enHorarioRegular: false, motivoHorario: 'Bolsa cerrada' })}</MantineProvider>);
      const registrar = await screen.findByRole('button', { name: /en EURUSD=X/ });
      await waitFor(() => expect(registrar).toBeEnabled());
      expect(val('Entrada')).toBe('1.0725');
      expect(val('SL (0=sin SL)')).toBe('1.07012');
      expect(screen.getByRole('textbox', { name: 'Lotes' })).toHaveValue('0.2');
      expect(screen.getByText(/Retiene de tu capital/)).toHaveTextContent('715.00');
      expect(screen.queryByText(/Bolsa cerrada/)).not.toBeInTheDocument();
      await u.click(registrar);
      await waitFor(() => expect(posts).toHaveLength(1));
      expect(posts[0]).toMatchObject({ ticker: 'EURUSD=X', cantidad: 20_000, precio_entrada: 1.0725, sl: 1.07012, tp: 1.07726 });
    } finally {
      vi.useRealTimers();
    }
  });
});
