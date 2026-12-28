import { act } from 'react';
import { MantineProvider } from '@mantine/core';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { MarcoContext } from '../marco/useMarcoGlobal';
import { EVENTO_POSICIONES_CAMBIADAS } from '../basico/recargaSenales';
import { GraficoEstructura } from './GraficoEstructura';
let ws: { onCuadroActualizado?: (e: unknown) => void } = {};
vi.mock('../api/useEventosWs', () => ({ useEventosWs: (o: typeof ws) => { ws = o; return 'conectado'; } }));
vi.mock('./GraficoVelas', () => ({ GraficoVelas: ({ datos, vivo }: { datos: { ticker: string; marco: string }; vivo?: { close: number } | null }) => <div data-testid="grafico">{`${datos.ticker} ${datos.marco}${vivo ? ` vivo ${vivo.close}` : ''}`}</div> }));
const json = (c: unknown, s = 200) => new Response(JSON.stringify(c), { status: s, headers: { 'Content-Type': 'application/json' } });
const pausa = (ms = 80) => act(async () => { await new Promise((r) => setTimeout(r, ms)); });
const HOY = '2026-12-24';
let atrasado: boolean, avisoRango: string, tks: string[], id: string, malo: (u: string) => boolean, espera: (u: string) => number, lista: { tickers: string[]; activo: string }, urls: string[], ultima: number, sesiones: (m: string) => string[], vivoTime: number, sinMotor: boolean;
const radar = (m: string) => ({ disponible: true, marco: m, motivo: '', datos_id: id, favoritos: [], umbral_espacio_pct: 50, umbral_espacio_atr: 1.5,
  columnas: ['Ticker', 'Veredicto', 'RVOL'].map((c) => ({ id: c, etiqueta: c, ayuda: '', formato: null })), filas: tks.map((Ticker) => ({ Ticker, Veredicto: m === '5m' ? 'COMPRA' : 'VENTA', RVOL: 1 })) });
const graf = (t: string, m: string) => ({ disponible: true, motivo: '', ticker: t, marco: m, es_swing: ['4h', '1D', '1W'].includes(m), aviso_rango: avisoRango, datos_id: atrasado ? 'a' : id, velas: [{ time: ultima, open: 1, high: 1, low: 1, close: 1, volume: 1 }], series: {}, squeeze_on: [], orb_high: null, orb_low: null,
  niveles_clave: [], niveles_htf: [], niveles_htf_disponible: true, perfil: null, posiciones: [], ultimo_cierre: 1, ultima_alcista: true, cierre_vela_ms: null, avisos: [],
  sesiones_disponibles: sesiones(m), horas_por_sesion: Object.fromEntries(sesiones(m).map((s) => [s, m === '5m' ? ['09:30', '09:35', '10:05'] : m === '1h' ? ['09:30', '10:30'] : []])) });
beforeEach(() => {
  window.localStorage.clear(); atrasado = false; avisoRango = ''; tks = ['AAPL', 'ORCL']; id = 'a'; malo = () => false; espera = () => 0; lista = { tickers: [], activo: '' }; urls = []; ultima = 1000; vivoTime = 1300; sinMotor = false; sesiones = () => [HOY, '2026-12-23'];
  Object.defineProperty(HTMLElement.prototype, 'offsetParent', { configurable: true, get: () => document.body });
  vi.stubGlobal('fetch', vi.fn(async (u: string, i?: RequestInit) => {
    const url = String(u); urls.push(url);
    if (espera(url)) await new Promise((r, j) => { const t = setTimeout(r, espera(url)); i?.signal?.addEventListener('abort', () => { clearTimeout(t); j(new DOMException('x', 'AbortError')); }); });
    if (malo(url)) return json({ detail: 'fallo' }, 500);
    const r = /\/api\/radar\/([^?]+)/.exec(url); if (r) return json(radar(r[1]));
    if (url.includes('lista-personalizada')) return json(lista);
    const f = /\/api\/grafico\/([^/]+)\/([^/?]+)\/fantasma/.exec(url);
    if (f) return json({ disponible: true, motivo: '', ticker: f[1], marco: f[2], time: vivoTime, horario: '10:05–10:10', en_vivo: true, sin_motor: sinMotor, open: 1, high: 1, low: 1, close: 7, cierre: 7, ultimo_cierre: 1, atr: 1, veredicto: 'COMPRA', confluencia: 1, falta_confirmar: false, sl: null, tp: null, veredicto_actual: '', confluencia_actual: null, abajo: null, antiguedad_seg: 1, resumen_fila: { Veredicto: 'COMPRA' }, espacio_usd: null, r_espacio: null });
    const g = /\/api\/grafico\/([^/]+)\/([^/?]+)/.exec(url); if (g) return json(graf(g[1], g[2]));
    return json({});
  }));
});
afterEach(() => vi.unstubAllGlobals());
const prefs = (p: object) => window.localStorage.setItem('warren.grafico', JSON.stringify(p));
const ui = (marco = '5m') => <MantineProvider><MarcoContext.Provider value={{ marco, autoRefresh: true, cambiar: () => {}, guardando: false, error: null }}><GraficoEstructura /></MarcoContext.Provider></MantineProvider>;
const g = () => screen.queryByTestId('grafico')?.textContent ?? 'NADA';
const evento = () => act(async () => { window.dispatchEvent(new Event(EVENTO_POSICIONES_CAMBIADAS)); });

it('una lectura fallida del Radar no borra el gráfico', async () => {
  prefs({ ticker: 'ORCL' }); render(ui()); await waitFor(() => expect(g()).toBe('ORCL 5m'));
  malo = (u) => u.includes('/radar/'); await evento(); await pausa(); expect(g()).toBe('ORCL 5m');
});
it('Hasta sesión de 5m no quita el precio en vivo ni la fantasma en 4h', async () => {
  prefs({ ticker: 'ORCL', hastaFecha: '2026-12-23' }); render(ui('4h')); await waitFor(() => expect(g()).toBe('ORCL 4h')); await pausa();
  expect([!!screen.queryByLabelText('Precio en vivo'), !!screen.queryByText('👻 Vela fantasma')]).toEqual([true, true]);
});
it('si falla el gráfico del activo nuevo no se queda el del anterior', async () => {
  const u = userEvent.setup(); prefs({ ticker: 'AAPL' }); render(ui()); await waitFor(() => expect(g()).toBe('AAPL 5m'));
  malo = (x) => x.includes('/grafico/ORCL'); await u.click(screen.getByRole('textbox', { name: 'Selecciona el Activo:' })); await u.click(await screen.findByRole('option', { name: 'ORCL' })); await pausa();
  expect(g()).not.toContain('AAPL');
});
it('la lista personalizada no se edita hasta que llega la guardada, y después se conserva todo', async () => {
  const u = userEvent.setup(); lista = { tickers: ['AAPL'], activo: 'AAPL' }; espera = (x) => (x.endsWith('lista-personalizada') ? 500 : 0);
  render(ui()); await waitFor(() => expect(g()).toBe('AAPL 5m')); await u.click(screen.getByText('⚙️ Opciones')); await u.click(screen.getByText('Lista personalizada'));
  const campo = () => screen.getByRole('textbox', { name: 'Lista de activos para graficar:' });
  expect(campo()).toBeDisabled(); await waitFor(() => expect(campo()).toBeEnabled(), { timeout: 2000 });
  await u.click(campo()); await u.click(await screen.findByRole('option', { name: 'ORCL' })); await pausa();
  expect(JSON.parse(window.localStorage.getItem('warren.grafico')!).lista).toEqual(['AAPL', 'ORCL']);
});
it('al volver a la pestaña no dice En vivo con un precio viejo', async () => {
  vi.useFakeTimers({ shouldAdvanceTime: true }); try {
    prefs({ ticker: 'ORCL', enVivo: true }); render(ui()); await waitFor(() => expect(g()).toContain('vivo 7'));
    Object.defineProperty(document, 'hidden', { configurable: true, get: () => true });
    await act(async () => { await vi.advanceTimersByTimeAsync(3600_000); });
    const n = urls.length; Object.defineProperty(document, 'hidden', { configurable: true, get: () => false });
    await act(async () => { document.dispatchEvent(new Event('visibilitychange')); await vi.advanceTimersByTimeAsync(500); });
    const pidio = urls.slice(n).some((x) => x.includes('fantasma')); expect(pidio || !document.body.textContent?.includes('● En vivo')).toBe(true);
  } finally { vi.useRealTimers(); }
});
it('una cripto con la bolsa cerrada pide el gráfico con cada vela nueva; un activo de bolsa, no', async () => {
  vi.useFakeTimers({ shouldAdvanceTime: true }); try {
    tks = ['BTC-USD', 'ORCL']; sinMotor = true; prefs({ ticker: 'BTC-USD', enVivo: true });
    const pedidos = () => urls.filter((x) => /\/grafico\/[^/]+\/5m(\?|$)/.test(x)).length;
    const { unmount } = render(ui()); await waitFor(() => expect(g()).toContain('vivo 7')); await act(async () => { await vi.advanceTimersByTimeAsync(100); });
    let n = pedidos(); await act(async () => { await vi.advanceTimersByTimeAsync(13_100); }); expect(pedidos() - n).toBe(0);
    n = pedidos(); vivoTime = 1600; await act(async () => { await vi.advanceTimersByTimeAsync(13_100); }); expect(pedidos() - n).toBe(1);
    unmount(); sinMotor = false; prefs({ ticker: 'ORCL', enVivo: true }); render(ui()); await waitFor(() => expect(g()).toContain('ORCL 5m vivo 7')); await act(async () => { await vi.advanceTimersByTimeAsync(100); });
    n = pedidos(); vivoTime = 1900; await act(async () => { await vi.advanceTimersByTimeAsync(13_100); }); expect(pedidos() - n).toBe(0);
  } finally { vi.useRealTimers(); }
});
it('si la vela en vivo ya cerró, el texto no queda vacío', async () => {
  vivoTime = 900; prefs({ ticker: 'ORCL', enVivo: true }); render(ui()); await waitFor(() => expect(g()).toBe('ORCL 5m')); await pausa();
  const p = [...document.querySelectorAll('p')].map((x) => x.textContent); expect(p).not.toContain('');
});
it('al cambiar de marco la tabla no enseña la señal del otro', async () => {
  prefs({ ticker: 'ORCL' }); const { rerender } = render(ui()); await waitFor(() => expect(g()).toBe('ORCL 5m')); espera = (x) => (x.includes('/radar/4h') ? 500 : 0);
  rerender(ui('4h')); await waitFor(() => expect(g()).toBe('ORCL 4h')); const t = screen.queryByRole('table')?.textContent; expect(t ?? '').not.toContain('COMPRA');
});
it('una hora que no existe en 1h pasa a la de la vela que la contiene, a la vista y en el filtro', async () => {
  prefs({ ticker: 'ORCL', desdeFecha: HOY, desdeHora: '10:05' }); render(ui('1h')); await waitFor(() => expect(g()).toBe('ORCL 1h')); await pausa();
  expect(document.body.textContent).toContain(`📅 ${HOY} 09:30`);
  expect(decodeURIComponent(urls.filter((x) => x.includes('/grafico/ORCL/1h')).at(-1)!)).toContain('desde_hora=09:30');
});
it('si el gráfico llega de una publicación anterior a la del Radar, se vuelve a pedir una sola vez', async () => {
  prefs({ ticker: 'ORCL' }); render(ui()); await waitFor(() => expect(g()).toBe('ORCL 5m')); await pausa();
  const n = urls.length; atrasado = true; id = 'b'; await act(async () => { ws.onCuadroActualizado?.({}); }); await pausa(300);
  expect(urls.slice(n).filter((x) => x.includes('/grafico/ORCL/5m'))).toHaveLength(2);
});
it('avisa si no hay velas en la ventana elegida', async () => {
  avisoRango = 'No hay velas'; prefs({ ticker: 'ORCL', desdeFecha: HOY }); render(ui()); expect(await screen.findByText('No hay velas')).toBeInTheDocument();
});
it('ventana de hoy en 5m aguanta pasar por 4h', async () => {
  sesiones = (m) => (m === '4h' ? ['2026-12-23', '2026-12-22'] : [HOY, '2026-12-23']); prefs({ ticker: 'ORCL', desdeFecha: HOY });
  const { rerender } = render(ui()); await waitFor(() => expect(g()).toBe('ORCL 5m')); rerender(ui('4h')); await waitFor(() => expect(g()).toBe('ORCL 4h')); await pausa(); rerender(ui()); await waitFor(() => expect(g()).toBe('ORCL 5m')); await pausa();
  expect(document.body.textContent).toContain(`📅 ${HOY}`);
});
it('cada publicación pide el gráfico una vez y sin spinner', async () => {
  prefs({ ticker: 'ORCL' }); render(ui()); await waitFor(() => expect(g()).toBe('ORCL 5m')); await pausa();
  const n = urls.length; id = 'b'; espera = (x) => (x.includes('/radar/') ? 30 : 120); let spin = false; const iv = setInterval(() => { spin ||= !!document.querySelector('.mantine-Loader-root'); }, 5);
  await act(async () => { ws.onCuadroActualizado?.({}); }); await pausa(500); clearInterval(iv);
  const k = urls.slice(n).filter((x) => x.includes('/grafico/ORCL/5m')).length; expect([k, spin]).toEqual([1, false]);
});
it('la casilla Precio en vivo no desaparece mientras carga otro activo', async () => {
  const u = userEvent.setup(); prefs({ ticker: 'AAPL', enVivo: true }); render(ui()); await waitFor(() => expect(g()).toContain('AAPL 5m')); espera = (x) => (x.includes('/ORCL/') ? 300 : 0);
  await u.click(screen.getByRole('textbox', { name: 'Selecciona el Activo:' })); await u.click(await screen.findByRole('option', { name: 'ORCL' })); await pausa(50); expect(screen.queryByLabelText('Precio en vivo')).not.toBeNull();
});
it('ventana Hasta quita la fila de la fantasma', async () => {
  const u = userEvent.setup(); prefs({ ticker: 'ORCL' }); render(ui()); await waitFor(() => expect(g()).toBe('ORCL 5m')); await u.click(screen.getByText('👻 Vela fantasma')); await waitFor(() => expect(screen.getAllByRole('row')).toHaveLength(3));
  await u.click(screen.getByText('⚙️ Opciones')); await u.click(screen.getByRole('textbox', { name: 'Hasta sesión' })); await u.click(await screen.findByRole('option', { name: '2026-12-23' })); await pausa(); expect(screen.getAllByRole('row')).toHaveLength(2);
});
it('volver a marcar Precio en vivo no enseña el precio de antes', async () => {
  const u = userEvent.setup(); prefs({ ticker: 'ORCL', enVivo: true }); render(ui()); await waitFor(() => expect(g()).toContain('vivo 7')); await u.click(screen.getByLabelText('Precio en vivo')); expect(g()).toBe('ORCL 5m');
  espera = (x) => (x.includes('fantasma') ? 400 : 0); await u.click(screen.getByLabelText('Precio en vivo')); expect(g()).toBe('ORCL 5m');
});
