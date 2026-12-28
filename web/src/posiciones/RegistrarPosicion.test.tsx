import { MantineProvider } from '@mantine/core';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { RegistrarPosicion } from './RegistrarPosicion';
import { CONDICIONES_CIERRE_DEFECTO } from './formato';
import { ajustarPlanEntrada } from './planEntrada';

type Resp = { ms?: number; status?: number; body: unknown };
const plan = (tk: string, px: number, extra: object = {}, acc = [4.868, 3.651, 3.651]) => ({
  plan: { ticker: tk, direccion: 'LONG', precio_entrada: px, cantidad: acc.reduce((a, b) => a + b, 0), sl: px - 10, tp: px + 20, setup: 'T', marco: '1W', veredicto: 'COMPRA', confluencia: 6, entrada_ts: '2026-12-23T15:55:00-05:00', ...extra },
  plan_entrada: { partes: 3, motivos: ['x'], tramos: [
    { parte: 1, tipo: 'ahora', pct: 40, acciones: acc[0], precio: px, cuando: 'Ahora' },
    { parte: 2, tipo: 'retroceso', pct: 30, acciones: acc[1], precio: px - 5, cuando: `Si retrocede a $${px - 5}` },
    { parte: 3, tipo: 'confirmacion', pct: 30, acciones: acc[2], precio: px, cuando: `Si la siguiente vela cierra por encima de $${px}` }] },
  capital_disponible: 20000, tope_exposicion: 20000,
});
const horario = (en = true) => ({ en_horario_regular: en, es_fin_de_semana: false, hora_ny_txt: '', motivo: 'fuera', ultimo_dia_habil: '2026-12-24', fecha_default: '2026-12-23', hora_default: '11:00' });
const params = { capital: 22792, riesgo_pct: 0.005, exposicion_max_pct: 100, gestion_riesgo_activa: true, permitir_fraccionadas: true, capital_disponible_real: 20661, capital_disponible_ficticia: 22792 };
const abierta = (id: string, tk: string, q: number, px: number) => ({ id, ticker: tk, direccion: 'LONG', ficticia: false, cantidad: q, precio_entrada: px, etiqueta_selector: `${tk} ${id}` });
let planes: (url: string) => Resp;
let posts: Record<string, unknown>[];
let creada: object;
beforeEach(() => {
  posts = [];
  creada = { mensaje: 'ok' };
  vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = String(input);
    let r: Resp = { body: {} };
    if (url.includes('plan-radar')) r = planes(url);
    else if (url.includes('calcular-tamano')) {
      const q = new URL(url, 'http://x').searchParams; const m = Number(q.get('monto_usd')); const p = Number(q.get('precio_entrada'));
      r = { body: { cantidad: Number((m / p).toFixed(4)), inversion_real: m, sobrante_usd: 0, solo_enteras: false, error: null, caption: 'cap' } };
    } else if (init?.method === 'POST') { posts.push(JSON.parse(String(init.body))); r = { body: creada }; }
    if (r.ms) await new Promise((k) => setTimeout(k, r.ms));
    return new Response(JSON.stringify(r.body), { status: r.status ?? 200, headers: { 'Content-Type': 'application/json' } });
  }));
});
afterEach(() => vi.unstubAllGlobals());
const ui = (p: object = {}) => (
  <MantineProvider forceColorScheme="dark"><RegistrarPosicion abiertas={[]} tickersRadar={[{ ticker: 'PG', veredicto: 'COMPRA' }, { ticker: 'WMT', veredicto: 'COMPRA' }]} tickersCache={[]} paramsRiesgo={params as never} horarioMercado={horario() as never} defaultAbierto onExito={() => {}} onError={() => {}} {...p} /></MantineProvider>
);
const val = (l: string) => (screen.getByLabelText(l, { selector: 'input' }) as HTMLInputElement).value;
const estado = () => ({ px: val('Precio entrada ($)'), sl: val('SL ($ · 0=sin SL)'), tp: val('TP ($ · 0=sin TP)') });
const elegir = async (u: ReturnType<typeof userEvent.setup>, tk: string) => { await u.click(screen.getByRole('textbox', { name: 'Activo del radar:' })); await u.click(await screen.findByRole('option', { name: new RegExp(tk) })); };
const boton = () => screen.getByRole('button', { name: /(Abrir posición|Promediar en|Registrar posición manual)/ });
const cargado = (px: string) => waitFor(() => expect(val('Precio entrada ($)')).toBe(px));
const escribir = async (u: ReturnType<typeof userEvent.setup>, campo: string, v: string) => {
  const el = screen.getByLabelText(campo, { selector: 'input' });
  await u.clear(el);
  await u.type(el, v);
};
const enviado = async (u: ReturnType<typeof userEvent.setup>) => {
  await waitFor(() => expect(boton()).toBeEnabled());
  await u.click(boton());
  await waitFor(() => expect(posts).toHaveLength(1));
  return posts[0];
};

describe('ajustarPlanEntrada', () => {
  // Los mismos casos que en tests/test_partes_registro.py: es la misma regla en los dos sitios.
  const base = plan('PG', 100, {}, [4, 3, 3]).plan_entrada as never as Parameters<typeof ajustarPlanEntrada>[0];
  const p = { ...base, tramos: base.tramos.map((t) => (t.tipo === 'retroceso' ? { ...t, precio: 97.5 } : t)) };
  it.each([
    [100, 95, [100, 97.5, 100]],
    [100.4, 95, [100.4, 97.5, 100.4]],
    [97, 95, [97, 96, 97]],
    [100, 98, [100, 99, 100]],
    [97, 0, [97, 94.5, 97]],
  ])('precio %s con Stop %s', (precio, sl, espera) => {
    expect(ajustarPlanEntrada(p, precio, sl, true).tramos.map((t) => t.precio)).toEqual(espera);
  });
});

describe('RegistrarPosicion', () => {
  it('al cambiar de activo no se puede registrar con los datos del anterior', async () => {
    const u = userEvent.setup();
    planes = (url) => (url.includes('WMT') ? { ms: 300, body: plan('WMT', 95) } : { body: plan('PG', 175.15) });
    render(ui());
    await cargado('175.15');
    await elegir(u, 'WMT');
    expect(boton()).toBeDisabled();
    expect(estado()).toEqual({ px: '', sl: '', tp: '' });
    expect(await enviado(u)).toMatchObject({ ticker: 'WMT', precio_entrada: 95, sl: 85, tp: 115, cantidad: 4.868 });
  });

  it('si la carga falla lo dice, bloquea el botón y deja reintentar', async () => {
    const u = userEvent.setup();
    let falla = true;
    planes = (url) => (url.includes('WMT') && falla ? { status: 500, body: { detail: 'x' } } : { body: plan(url.includes('WMT') ? 'WMT' : 'PG', 95) });
    render(ui());
    await cargado('95');
    await elegir(u, 'WMT');
    expect(await screen.findByText(/No se pudieron cargar los datos de WMT/)).toBeInTheDocument();
    expect(boton()).toBeDisabled();
    falla = false;
    await u.click(screen.getByRole('button', { name: 'Reintentar' }));
    await cargado('95');
    expect(boton()).toBeEnabled();
  });

  it('sigue al mercado, menos en lo que escribiste, y no cambia de dirección a medias', async () => {
    const u = userEvent.setup();
    planes = () => ({ body: plan('PG', 175.15) });
    const { rerender } = render(ui({ version: 1 }));
    await cargado('175.15');
    planes = () => ({ body: plan('PG', 180, { entrada_ts: '2026-12-24T11:00:00-05:00' }) });
    rerender(ui({ version: 2 }));
    await cargado('180');
    await escribir(u, 'SL ($ · 0=sin SL)', '171');
    planes = (url) => ({ body: url.includes('LONG') ? plan('PG', 182) : plan('PG', 182, { direccion: 'SHORT', sl: 190 }) });
    rerender(ui({ version: 3, marcoGlobal: '5m' }));
    await cargado('182');
    expect(val('SL ($ · 0=sin SL)')).toBe('171');
  });

  it('con algo escrito, el plan se queda como lo viste aunque el mercado pida otro', async () => {
    const u = userEvent.setup();
    const deUna = (px: number) => {
      const r = plan('PG', px, {}, [40, 30, 30]);
      return { ...r, plan_entrada: { partes: 1, motivos: [], tramos: [{ ...r.plan_entrada.tramos[0], pct: 100, acciones: 100 }] } };
    };
    planes = () => ({ body: plan('PG', 100, {}, [40, 30, 30]) });
    const { rerender } = render(ui({ version: 1, paramsRiesgo: { ...params, capital_disponible_real: 99999 } }));
    await cargado('100');
    // Sin escribir nada sigue al mercado.
    planes = () => ({ body: deUna(101) });
    rerender(ui({ version: 2 }));
    await cargado('101');
    expect(val('Cantidad')).toBe('100');
    planes = () => ({ body: plan('PG', 100, {}, [40, 30, 30]) });
    rerender(ui({ version: 3 }));
    await cargado('100');
    await escribir(u, 'Cantidad', '40');
    planes = () => ({ body: deUna(102) });
    rerender(ui({ version: 4 }));
    await cargado('102');
    expect(screen.getByText(/3 partes/)).toBeInTheDocument();
    // La señal se da la vuelta y vuelve: sin plan mientras tanto, y luego el mismo.
    planes = () => ({ body: { ...plan('PG', 103), plan_entrada: null } });
    rerender(ui({ version: 5 }));
    await cargado('103');
    expect(screen.queryByText(/3 partes/)).toBeNull();
    planes = () => ({ body: deUna(104) });
    rerender(ui({ version: 6 }));
    await cargado('104');
    const r = await enviado(u);
    expect(r).toMatchObject({ cantidad: 40, precio_entrada: 104 });
    expect((r.plan_entrada as { tramos: { acciones: number }[] }).tramos.map((t) => t.acciones)).toEqual([40, 30, 30]);
  });

  it('a mano, un activo sin señal dice por qué no hay partes', async () => {
    const u = userEvent.setup();
    const r = plan('PG', 100);
    planes = () => ({ body: { ...r, plan: { ...r.plan, veredicto: 'ESPERAR / NEUTRAL' }, plan_entrada: null } });
    render(ui());
    await cargado('100');
    await u.click(screen.getByLabelText(/Entrada manual/));
    await u.type(screen.getByLabelText('Ticker', { selector: 'input' }), 'PG');
    await cargado('100');
    expect((await screen.findByText('Sin entrada por partes')).parentElement).toHaveTextContent('PG no tiene señal ahora');
  });

  it('a mano, un activo que no está en el Radar lo dice al terminar de escribirlo', async () => {
    const u = userEvent.setup();
    planes = () => ({ body: plan('PG', 100) });
    render(ui());
    await cargado('100');
    await u.click(screen.getByLabelText(/Entrada manual/));
    const campo = screen.getByLabelText('Ticker', { selector: 'input' });
    await u.type(campo, 'TEST');
    expect(screen.queryByText(/no está en el Radar/)).toBeNull();
    expect(await screen.findByText('TEST no está en el Radar')).toBeInTheDocument();
    await u.clear(campo);
    await u.type(campo, 'WMT');
    await new Promise((r) => setTimeout(r, 600));
    expect(screen.queryByText(/no está en el Radar/)).toBeNull();
  });

  it('con «Entrar por partes» apagado no habla de partes, tampoco contra la señal ni al apagarlo a medias', async () => {
    const u = userEvent.setup();
    const r = plan('PG', 100, {}, [40, 30, 30]);
    const apagada = { ...r, entrada_por_partes: false, plan_entrada: { partes: 1, motivos: ['mercado lateral'], por_partes: false, tramos: [{ ...r.plan_entrada.tramos[0], acciones: 100 }] } };
    planes = () => ({ body: r });
    const { rerender } = render(ui());
    await cargado('100');
    expect(screen.getByText(/3 partes/)).toBeInTheDocument();
    await escribir(u, 'SL ($ · 0=sin SL)', '91');
    planes = () => ({ body: apagada });
    rerender(ui({ version: 2 }));
    await waitFor(() => expect(screen.queryByText(/🪜/)).toBeNull());
    expect(val('Cantidad')).toBe('100');
    expect(val('SL ($ · 0=sin SL)')).toBe('91');
    planes = () => ({ body: { ...apagada, plan: { ...r.plan, precio_entrada: 101, veredicto: 'VENTA' }, plan_entrada: null } });
    rerender(ui({ version: 3 }));
    await cargado('101');
    expect(screen.queryByText(/🪜/)).toBeNull();
  });

  it('cambiar la dirección y enseguida el activo no mezcla los datos de los dos', async () => {
    const u = userEvent.setup();
    planes = (url) =>
      url.includes('SHORT')
        ? { ms: 200, body: { ...plan('PG', 175.15, { direccion: 'SHORT', sl: 184, tp: 160 }), plan_entrada: null } }
        : { body: url.includes('WMT') ? plan('WMT', 95) : plan('PG', 175.15) };
    render(ui());
    await cargado('175.15');
    await u.click(screen.getByRole('textbox', { name: 'Dirección' }));
    await u.click(await screen.findByRole('option', { name: 'SHORT' }));
    await elegir(u, 'WMT');
    await cargado('95');
    await new Promise((r) => setTimeout(r, 300));
    expect(await enviado(u)).toMatchObject({ ticker: 'WMT', direccion: 'LONG', sl: 85, tp: 115 });
  });

  it('el plan se cuenta desde tu precio y tu Stop', async () => {
    const u = userEvent.setup();
    planes = () => ({ body: plan('PG', 175.15) });
    render(ui());
    await cargado('175.15');
    await escribir(u, 'Precio entrada ($)', '169');
    await escribir(u, 'SL ($ · 0=sin SL)', '165');
    expect(screen.getByText(/3 partes/).parentElement).toHaveTextContent(/retrocede a \$167\.00/);
    const r = await enviado(u);
    expect((r.plan_entrada as { tramos: { precio: number }[] }).tramos.map((t) => t.precio)).toEqual([169, 167, 169]);
  });

  it('al promediar una entrada a medias propone lo que falta y confirma esa parte', async () => {
    const u = userEvent.setup();
    planes = () => ({ body: plan('PG', 175.15) });
    const medias = { ...abierta('a', 'PG', 4.868, 175), plan: { siguiente: { parte: 2, acciones: 3.651 } } };
    render(ui({ abiertas: [medias] }));
    await cargado('175.15');
    await u.click(screen.getByLabelText('➕ Promediar con posición abierta'));
    expect(val('Cantidad')).toBe('3.651');
    expect(await enviado(u)).toMatchObject({ promediar_pos_id: 'a', parte_plan: 2, cantidad: 3.651 });
  });

  it('al promediar, el Stop y el objetivo de la posición se mueven con su precio medio, y lo que escribes se queda', async () => {
    const u = userEvent.setup();
    planes = () => ({ body: plan('PG', 175.15) });
    render(ui({ abiertas: [{ ...abierta('a', 'PG', 4, 170), sl: 160, tp: 190 }] }));
    await cargado('175.15');
    await u.click(screen.getByLabelText('➕ Promediar con posición abierta'));
    await escribir(u, 'Cantidad', '4');
    // 4 a $170 + 4 a $180: el precio medio sube $5, y el Stop y el objetivo con él.
    await escribir(u, 'Precio entrada ($)', '180');
    expect(estado()).toEqual({ px: '180', sl: '165', tp: '195' });
    await escribir(u, 'SL ($ · 0=sin SL)', '158');
    await escribir(u, 'Precio entrada ($)', '182');
    expect(estado()).toEqual({ px: '182', sl: '158', tp: '196' });
    expect(await enviado(u)).toMatchObject({ promediar_pos_id: 'a', sl: 158, tp: 196, cambia_niveles: true });
  });

  it('la comisión empieza en 0 y se manda si la pones', async () => {
    const u = userEvent.setup();
    planes = () => ({ body: plan('PG', 175.15) });
    render(ui());
    await cargado('175.15');
    expect(val('Comisión ($)')).toBe('$0');
    await escribir(u, 'Comisión ($)', '1.5');
    expect(await enviado(u)).toMatchObject({ ticker: 'PG', comision: 1.5 });
  });

  it('en festivo o tras un cierre temprano ofrece la casilla de fuera de mercado', async () => {
    const u = userEvent.setup();
    planes = () => ({ body: plan('PG', 175.15) });
    const h = { ...horario(false), fecha_default: '2026-12-24', hora_default: '14:00', festivos: ['2026-12-25'], cierres: { '2026-12-24': '13:00' } };
    render(ui({ horarioMercado: h }));
    await u.click(screen.getByLabelText('Entrada manual (ticker y fecha/hora)'));
    await u.type(screen.getByLabelText('Ticker'), 'PG');
    expect(screen.getByText(/cerró antes \(09:30–13:00 NY\)/)).toBeInTheDocument();
    expect(screen.getByLabelText(/Habilitar operación fuera de mercado/)).toBeInTheDocument();
    expect(boton()).toBeDisabled();
  });

  it('si la fecha puesta no es la de hoy, lo dice hasta que la cambias', async () => {
    const u = userEvent.setup();
    planes = () => ({ body: { plan: null, plan_entrada: null } });
    const con = (hoy: string, p: object = {}) => ui({ horarioMercado: { ...horario(false), fecha_default: '2026-12-24', hora_default: '12:55', hora_ny_txt: `${hoy} 08:00 NY`, festivos: ['2026-12-25'], cierres: { '2026-12-24': '13:00' }, ...p } });
    const { rerender } = render(con('2026-12-25'));
    expect(screen.queryByText(/es la última sesión/)).toBeNull();
    await u.click(screen.getByRole('radio', { name: /Entrada manual/ }));
    expect(screen.getByText('Hoy la bolsa está cerrada: es la última sesión.')).toBeInTheDocument();
    rerender(con('2026-12-26', { es_fin_de_semana: true }));
    expect(screen.getByText('Hoy la bolsa está cerrada: es la última sesión.')).toBeInTheDocument();
    rerender(con('2026-12-28'));
    expect(screen.getByText('La bolsa aún no ha abierto: es la última sesión.')).toBeInTheDocument();
    // En la sesión de hoy no hay nada que decir.
    rerender(con('2026-12-24'));
    expect(screen.queryByText(/es la última sesión/)).toBeNull();
    // Con una fecha tuya, tampoco.
    rerender(con('2026-12-25'));
    fireEvent.change(screen.getByLabelText('Fecha entrada (NY)'), { target: { value: '2026-12-22' } });
    expect(screen.queryByText(/es la última sesión/)).toBeNull();
  });

  it('sin capital libre no propone acciones', async () => {
    planes = () => ({ body: { ...plan('PG', 175.15, { cantidad: 0 }), plan_entrada: null, capital_disponible: 0 } });
    render(ui());
    await cargado('175.15');
    expect(val('Cantidad')).toBe('');
    expect(boton()).toBeDisabled();
  });

  it('la nota no se queda para la siguiente y las partes muy pequeñas no se redondean', async () => {
    const u = userEvent.setup();
    planes = () => ({ body: plan('PG', 5000, {}, [0.0092, 0.0069, 0.0069]) });
    render(ui());
    await waitFor(() => expect(val('Cantidad')).toBe('0.0092'));
    await u.type(screen.getByLabelText('Nota (opcional)'), 'nota de PG');
    expect(await enviado(u)).toMatchObject({ cantidad: 0.0092, nota: 'nota de PG' });
    await waitFor(() => expect(val('Nota (opcional)')).toBe(''));
  });

  it('las condiciones de cierre vuelven a la plantilla en la siguiente posición, y otra plantilla no pisa lo tuyo', async () => {
    const u = userEvent.setup();
    planes = (url) => ({ body: plan(url.includes('WMT') ? 'WMT' : 'PG', url.includes('WMT') ? 90 : 100) });
    const base = { ...CONDICIONES_CIERRE_DEFECTO };
    const r = render(ui({ condDefault: base }));
    await cargado('100');
    const activa = () => (screen.getByLabelText(/Activar cierre por condiciones/) as HTMLInputElement).checked;
    await u.click(screen.getByLabelText(/Activar cierre por condiciones/));
    await u.click(screen.getByLabelText('Veredicto NEUTRAL'));
    r.rerender(ui({ condDefault: { ...base, impulso_min: 55 } }));
    expect(activa()).toBe(true);
    expect((await enviado(u)).condiciones_cierre).toMatchObject({ activa: true, en_neutral: true, impulso_min: 40 });
    await waitFor(() => expect(activa()).toBe(false));
    // Un Chunckie que cambia la plantilla sí la lleva al formulario.
    await u.click(screen.getByLabelText(/Activar cierre por condiciones/));
    r.rerender(ui({ condDefault: { ...base, activa: true, en_quiebre_brusco: true }, syncCondToken: 1 }));
    await waitFor(() => expect(screen.getByLabelText('Quiebre brusco de tendencia')).toBeChecked());
  });
  it('si quitas del Radar el activo elegido pasa a otro', async () => {
    planes = (url) => ({ body: url.includes('WMT') ? plan('WMT', 95) : plan('PG', 175.15) });
    const { rerender } = render(ui());
    await cargado('175.15');
    rerender(ui({ tickersRadar: [{ ticker: 'WMT', veredicto: 'COMPRA' }] }));
    await cargado('95');
    expect(boton()).toHaveTextContent('WMT');
  });

  it('un monto escrito no se pierde al pasar enseguida a acciones', async () => {
    const u = userEvent.setup();
    planes = () => ({ body: plan('PG', 175.15) });
    render(ui());
    await cargado('175.15');
    await u.click(screen.getByLabelText('Monto ($)'));
    await escribir(u, 'Inversión ($)', '2000');
    await u.click(screen.getByLabelText('Acciones'));
    expect(val('Cantidad')).toBe('11.4188');
  });

  it('de radar a manual y vuelta no arrastra los datos de uno al otro', async () => {
    const u = userEvent.setup();
    planes = () => ({ ms: 100, body: plan('PG', 175.15) });
    render(ui());
    await cargado('175.15');
    await u.click(screen.getByLabelText('Entrada manual (ticker y fecha/hora)'));
    expect(estado()).toEqual({ px: '100', sl: '0', tp: '0' });
    await u.click(screen.getByLabelText('Desde señal / radar'));
    expect(boton()).toBeDisabled();
    await cargado('175.15');
    expect(boton()).toBeEnabled();
  });

  const aMano = async (u: ReturnType<typeof userEvent.setup>, tk: string) => {
    await u.click(screen.getByLabelText('Entrada manual (ticker y fecha/hora)'));
    await u.type(screen.getByLabelText('Ticker'), tk);
  };

  it('a mano también ofrece las partes si el activo está en el Radar, sin cambiar la dirección', async () => {
    const u = userEvent.setup();
    planes = () => ({ body: plan('PG', 175.15) });
    render(ui({ marcoGlobal: '1W' }));
    await cargado('175.15');
    await aMano(u, 'PG');
    await cargado('175.15');
    expect(screen.getByText(/3 partes/)).toBeInTheDocument();
    expect(val('Cantidad')).toBe('4.868');
    const r = await enviado(u);
    expect(r).toMatchObject({ origen: 'manual', ticker: 'PG', direccion: 'LONG', cantidad: 4.868, sl: 165.15, marco: '1W', entrada_ts: '2026-12-23T11:00:00' });
    expect((r.plan_entrada as { tramos: unknown[] }).tramos).toHaveLength(3);
    expect(vi.mocked(fetch).mock.calls.map(([x]) => String(x)).filter((x) => x.includes('plan-radar')).some((x) => x.includes('direccion=LONG'))).toBe(true);
  });

  it('contra la señal dice por qué no hay partes; a favor, no', async () => {
    const u = userEvent.setup();
    planes = (url) => ({ body: url.includes('direccion=SHORT') ? { ...plan('PG', 175.15, { direccion: 'SHORT', sl: 184.51, tp: 156.43 }), plan_entrada: null } : plan('PG', 175.15) });
    const { rerender } = render(ui({ marcoGlobal: '1W' }));
    await cargado('175.15');
    await aMano(u, 'PG');
    await cargado('175.15');
    expect(screen.queryByText('Sin entrada por partes')).toBeNull();
    await u.click(screen.getByRole('textbox', { name: 'Dirección' }));
    await u.click(await screen.findByRole('option', { name: 'SHORT' }));
    expect((await screen.findByText('Sin entrada por partes')).parentElement).toHaveTextContent('🪜 Sin entrada por partes: la señal de PG es de COMPRA');
    // Sin 💼 Gestión de Riesgo nunca hay partes: no hay nada que explicar.
    rerender(ui({ marcoGlobal: '1W', paramsRiesgo: { ...params, gestion_riesgo_activa: false } }));
    expect(screen.queryByText('Sin entrada por partes')).toBeNull();
  });

  it('a mano respeta lo escrito, y sin señal que valga vuelve a los valores de partida', async () => {
    const u = userEvent.setup();
    planes = () => ({ body: plan('PG', 175.15) });
    render(ui({ marcoGlobal: '1W' }));
    await cargado('175.15');
    await u.click(screen.getByLabelText('Entrada manual (ticker y fecha/hora)'));
    // Por debajo de las dos entradas (175.15 y 100): un Stop por encima de la entrada no deja registrar.
    await escribir(u, 'SL ($ · 0=sin SL)', '95');
    await u.type(screen.getByLabelText('Ticker'), 'PG');
    await cargado('175.15');
    expect(val('SL ($ · 0=sin SL)')).toBe('95');
    // Una compra de hace un mes: la señal de hoy no vale.
    await u.clear(screen.getByLabelText('Fecha entrada (NY)'));
    await u.type(screen.getByLabelText('Fecha entrada (NY)'), '2026-11-20');
    await cargado('100');
    expect(screen.queryByText(/3 partes/)).toBeNull();
    expect(estado()).toEqual({ px: '100', sl: '95', tp: '0' });
    expect((await enviado(u)).plan_entrada).toBeNull();
  });

  it('a mano, un activo de fuera del Radar no hereda los datos de otro', async () => {
    const u = userEvent.setup();
    planes = () => ({ body: plan('PG', 175.15) });
    render(ui());
    await cargado('175.15');
    await aMano(u, 'PG');
    await cargado('175.15');
    await u.type(screen.getByLabelText('Ticker'), 'R');
    expect(estado()).toEqual({ px: '100', sl: '0', tp: '0' });
    expect(screen.queryByText(/3 partes/)).toBeNull();
    expect(boton()).toBeEnabled();
  });

  it('al registrar lo dice junto al botón con los datos de la posición, hasta que empiezas otra', async () => {
    const u = userEvent.setup();
    planes = () => ({ body: plan('PG', 175.15) });
    creada = { mensaje: '📌 Posición PG (LONG) abierta', posicion: { cantidad: 4.868, precio_entrada: 175.15, marco: '1W', entrada_ts: '2026-12-23T15:55:00-05:00' } };
    const onExito = vi.fn();
    render(ui({ marcoGlobal: '1W', onExito }));
    await cargado('175.15');
    await aMano(u, 'PG');
    await cargado('175.15');
    await enviado(u);
    expect(await screen.findByText('✅ Posición registrada')).toBeInTheDocument();
    expect(screen.getByText('📌 Posición PG (LONG) abierta')).toBeInTheDocument();
    expect(screen.getByText('Inversión: $852.63 · Marco: 1W · Entrada: 2026-12-23 15:55 NY · 🪜 Parte 1 de 3')).toBeInTheDocument();
    // Sin repetirlo arriba de la página.
    expect(onExito).toHaveBeenCalledWith('');
    await u.type(screen.getByLabelText('Ticker'), 'W');
    expect(screen.queryByText('✅ Posición registrada')).toBeNull();
  });

  it('a mano, la hora sigue a la última vela hasta que la cambias', async () => {
    const u = userEvent.setup();
    planes = () => ({ body: plan('PG', 175.15) });
    const { rerender } = render(ui());
    await u.click(screen.getByLabelText('Entrada manual (ticker y fecha/hora)'));
    rerender(ui({ horarioMercado: { ...horario(), hora_default: '12:30' } }));
    await waitFor(() => expect(val('Hora entrada (NY)')).toBe('12:30'));
    await u.clear(screen.getByLabelText('Hora entrada (NY)'));
    await u.type(screen.getByLabelText('Hora entrada (NY)'), '10:15');
    rerender(ui({ horarioMercado: { ...horario(), hora_default: '12:35' } }));
    expect(val('Hora entrada (NY)')).toBe('10:15');
  });

  it.each([
    ['XAUUSD', '2026-12-25T19:30:00Z', '2026-12-23'],
    ['EURUSD=X', '2026-12-26T17:00:00Z', '2026-12-23'],
    ['BTC-USD', '2026-12-26T17:00:00Z', '2026-12-26'],
  ])('a mano, %s del Radar trae su precio aunque su mercado esté cerrado', async (tk, ahora, dia) => {
    const u = userEvent.setup();
    vi.useFakeTimers({ toFake: ['Date'], now: new Date(ahora) });
    try {
      planes = () => ({ body: { plan: { ticker: tk, direccion: 'LONG', precio_entrada: 3644.8, cantidad: 2, sl: 3630, tp: 3670, setup: '-', marco: '5m', veredicto: 'NEUTRAL' }, plan_entrada: null, capital_disponible: 20000 } });
      render(ui({ tickersRadar: [{ ticker: tk, veredicto: 'NEUTRAL' }], horarioMercado: { ...horario(false), festivos: ['2026-12-25'] } }));
      await u.click(screen.getByLabelText('Entrada manual (ticker y fecha/hora)'));
      await u.type(screen.getByLabelText('Ticker'), tk);
      await waitFor(() => expect((screen.getByLabelText(/^Precio entrada/) as HTMLInputElement).value).toMatch(/^3644\.8/));
      expect(screen.getByLabelText('Fecha entrada (NY)')).toHaveValue(dia);
    } finally {
      vi.useRealTimers();
    }
  });
});
