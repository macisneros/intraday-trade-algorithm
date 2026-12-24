import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MantineProvider } from '@mantine/core';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { EventoMacro } from '../api/tipos';
import { PanelEventos } from './PanelEventos';

const api = vi.hoisted(() => ({ obtenerMacro: vi.fn(), guardarAjustes: vi.fn(), recuperarEventoMacro: vi.fn() }));
vi.mock('../api/cliente', async (original) => ({ ...(await original<object>()), ...api }));

const ev = (evento: string, extra: Partial<EventoMacro> = {}): EventoMacro => ({
  activo: true, hora_ny: '08:30', evento, impacto: 'ALTO', activos: 'TODOS', todo_el_dia: false, fecha: '2027-01-13', auto_id: '', ...extra,
});
const IPC = ev('IPC', { auto_id: 'ipc|2027-01-13' });
const FED = ev('Fed', { auto_id: 'fed|2027-01-12', fecha: '2027-01-12', hora_ny: '14:00' });

let servidor: EventoMacro[];
let horaNy: string;
const enviado = () => api.guardarAjustes.mock.calls.at(-1)![0].compartidos.eventos_macro as EventoMacro[];
const campo = (nombre: string) => screen.getByLabelText(nombre) as HTMLInputElement;
const nombres = () => screen.getAllByLabelText(/^Evento fila/).map((x) => (x as HTMLInputElement).value);
const otraPantallaGuardo = () => act(async () => void window.dispatchEvent(new CustomEvent('warren:config-actualizada')));

async function abrir() {
  render(
    <MantineProvider>
      <PanelEventos />
    </MantineProvider>,
  );
  await screen.findByText('📅 Eventos programados');
}

describe('PanelEventos', () => {
  beforeEach(() => {
    servidor = [IPC];
    horaNy = '2027-01-11 10:00 NY';
    api.obtenerMacro.mockImplementation(async () => ({
      valores: { contexto_macro_activo: true, eventos_macro: servidor.map((e) => ({ ...e })) },
      activos_disponibles: ['AAPL', 'NVDA'],
      hora_ny: horaNy,
    }));
    api.guardarAjustes.mockImplementation(async (p: { compartidos: { eventos_macro: EventoMacro[] } }) => {
      servidor = p.compartidos.eventos_macro;
    });
  });
  afterEach(() => {
    cleanup();
    vi.useRealTimers();
    vi.clearAllMocks();
  });

  it('lo que escribes sigue en su fila si la app agrega otro evento mientras tanto', async () => {
    await abrir();
    fireEvent.change(campo('Evento fila 1'), { target: { value: 'IPC de enero' } });
    servidor = [FED, IPC];
    await otraPantallaGuardo();
    expect(nombres()).toEqual(['IPC de enero', 'Fed']);
    fireEvent.blur(campo('Evento fila 1'));
    await waitFor(() => expect(api.guardarAjustes).toHaveBeenCalled());
    expect(enviado().map((e) => e.evento)).toEqual(['IPC de enero', 'Fed']);
  });

  it('al guardar uno, los que corrigió la app no vuelven a su hora vieja', async () => {
    servidor = [FED, IPC];
    await abrir();
    fireEvent.change(campo('Evento fila 2'), { target: { value: 'Mi IPC' } });
    servidor = [{ ...FED, hora_ny: '14:30' }, IPC];
    fireEvent.blur(campo('Evento fila 2'));
    await waitFor(() => expect(api.guardarAjustes).toHaveBeenCalled());
    expect(enviado().map((e) => [e.evento, e.hora_ny])).toEqual([['Fed', '14:30'], ['Mi IPC', '08:30']]);
  });

  it('el error sale en su tarjeta y se va al dejarla como estaba', async () => {
    const { ErrorApi } = await import('../api/cliente');
    api.guardarAjustes.mockRejectedValueOnce(
      Object.assign(Object.create(ErrorApi.prototype), { errores: { eventos_macro: 'fila 2: activos con formato inválido: S&P' } }),
    );
    servidor = [FED, IPC];
    await abrir();
    fireEvent.change(campo('Activos fila 2'), { target: { value: 'S&P' } });
    fireEvent.blur(campo('Activos fila 2'));
    const aviso = await screen.findByRole('alert');
    expect(aviso).toHaveTextContent(/^activos con formato inválido: S&P$/i);
    expect(screen.getAllByRole('listitem')[1]).toContainElement(aviso);
    fireEvent.change(campo('Activos fila 2'), { target: { value: 'TODOS' } });
    fireEvent.blur(campo('Activos fila 2'));
    await waitFor(() => expect(screen.queryByRole('alert')).toBeNull());
  });

  it('dice cuál ya pasó y cuál no afecta a ningún activo del Radar', async () => {
    servidor = [ev('Viejo', { fecha: '2027-01-05' }), ev('Errata', { activos: 'APPL' }), ev('Bien', { activos: 'aapl, spy' }), ev('Todos')];
    await abrir();
    expect(screen.getByText('Ya pasó')).toBeInTheDocument();
    const conError = screen.getAllByLabelText(/^Activos fila/).map((x) => x.getAttribute('aria-invalid') === 'true');
    expect(conError).toEqual([false, true, false, false]);
  });

  it('abierto durante horas, «Hoy» se pone al día solo, salvo mientras escribes', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    await abrir();
    expect(screen.getByText('En 2 días')).toBeInTheDocument();
    horaNy = '2027-01-13 07:00 NY';
    campo('Evento fila 1').focus();
    await act(async () => void (await vi.advanceTimersByTimeAsync(61_000)));
    expect(screen.getByText('En 2 días')).toBeInTheDocument();
    campo('Evento fila 1').blur();
    await act(async () => void (await vi.advanceTimersByTimeAsync(61_000)));
    expect(screen.getByText('Hoy')).toBeInTheDocument();
  });

  it('una fecha a medio borrar no convierte el evento en uno de todos los días', async () => {
    await abrir();
    const fecha = campo('Fecha fila 1');
    act(() => fecha.focus());
    // El navegador da "" con el día o el año sin rellenar, y lo marca como mal escrito.
    fireEvent.change(fecha, { target: { value: '' } });
    Object.defineProperty(fecha, 'validity', { configurable: true, value: { badInput: true } });
    await act(async () => fecha.blur());
    expect(fecha).toHaveValue('2027-01-13');
    act(() => fecha.focus());
    Object.defineProperty(fecha, 'validity', { configurable: true, value: { badInput: false } });
    fireEvent.change(fecha, { target: { value: '0027-01-13' } });
    await act(async () => fecha.blur());
    expect(fecha).toHaveValue('2027-01-13');
    expect(api.guardarAjustes).not.toHaveBeenCalled();
    // Vaciarla entera sí vale.
    act(() => fecha.focus());
    fireEvent.change(fecha, { target: { value: '' } });
    await act(async () => fecha.blur());
    await waitFor(() => expect(servidor[0].fecha).toBe(''));
  });

  it('la hora admite «930» o «9.30», y una imposible vuelve a la que había', async () => {
    const user = userEvent.setup();
    await abrir();
    const escribir = async (texto: string) => {
      await user.clear(campo('Hora NY fila 1'));
      if (texto) await user.type(campo('Hora NY fila 1'), texto);
      await user.tab();
      return campo('Hora NY fila 1').value;
    };
    expect(await escribir('930')).toBe('09:30');
    expect(await escribir('14.05')).toBe('14:05');
    expect(await escribir('8')).toBe('08:00');
    expect(await escribir('25:00')).toBe('08:00');
    expect(await escribir('')).toBe('08:00');
    await waitFor(() => expect(servidor[0].hora_ny).toBe('08:00'));
    expect(screen.queryByRole('alert')).toBeNull();
  });

  it('lo que escribes mientras se guarda otro campo no se envía a medias ni se cambia solo', async () => {
    const user = userEvent.setup();
    // Como el servidor: deja los activos en limpio.
    api.guardarAjustes.mockImplementation(async (p: { compartidos: { eventos_macro: EventoMacro[] } }) => {
      servidor = p.compartidos.eventos_macro.map((e) => ({ ...e, activos: e.activos.split(/[\s,]+/).filter(Boolean).join(', ') || 'TODOS' }));
    });
    await abrir();
    await user.type(campo('Evento fila 1'), ' de enero');
    let soltar = () => {};
    api.obtenerMacro.mockImplementationOnce(async () => {
      await new Promise<void>((r) => (soltar = r));
      return { valores: { contexto_macro_activo: true, eventos_macro: servidor }, activos_disponibles: ['AAPL', 'NVDA'], hora_ny: horaNy };
    });
    await user.clear(campo('Activos fila 1'));
    await user.type(campo('Activos fila 1'), 'AAPL, ');
    soltar();
    await waitFor(() => expect(servidor[0].evento).toBe('IPC de enero'));
    await act(async () => void (await new Promise((r) => setTimeout(r, 30))));
    expect(api.guardarAjustes.mock.calls.map((x) => x[0].compartidos.eventos_macro[0].activos)).toEqual(['TODOS']);
    await user.type(campo('Activos fila 1'), 'NVDA');
    await user.tab();
    await waitFor(() => expect(servidor[0].activos).toBe('AAPL, NVDA'));
  });

  it('si la tabla se reordena, el cursor sigue en su evento', async () => {
    servidor = [IPC, FED];
    const user = userEvent.setup();
    await abrir();
    await user.click(campo('Evento fila 1'));
    servidor = [FED, IPC];
    await otraPantallaGuardo();
    expect(nombres()).toEqual(['Fed', 'IPC']);
    await user.keyboard('!');
    await user.tab();
    await waitFor(() => expect(servidor.map((e) => e.evento)).toEqual(['Fed', 'IPC!']));
  });

  it('con algo a medio escribir, lo que otra ventana quitó no vuelve y lo que cambió se queda', async () => {
    const mio = ev('Mío', { fecha: '2027-01-15' });
    const otro = ev('Otro', { fecha: '2027-01-16' });
    servidor = [FED, IPC, mio, otro];
    await abrir();
    fireEvent.change(campo('Evento fila 2'), { target: { value: 'IPC de enero' } });
    servidor = [{ ...IPC, hora_ny: '09:00' }, { ...mio, impacto: 'BAJO' }];
    await otraPantallaGuardo();
    fireEvent.blur(campo('Evento fila 2'));
    await waitFor(() => expect(api.guardarAjustes).toHaveBeenCalled());
    expect(enviado().map((e) => [e.evento, e.hora_ny, e.impacto])).toEqual([['IPC de enero', '09:00', 'ALTO'], ['Mío', '08:30', 'BAJO']]);
  });

  it('si falla la conexión lo dice y lo vuelve a intentar solo', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    await abrir();
    api.guardarAjustes.mockRejectedValueOnce(new Error('Sin conexión'));
    await act(async () => void fireEvent.click(campo('Activa fila 1')));
    expect(await screen.findByRole('alert')).toHaveTextContent('Sin conexión');
    await act(async () => void (await vi.advanceTimersByTimeAsync(61_000)));
    expect(servidor[0].activo).toBe(false);
    expect(screen.queryByRole('alert')).toBeNull();
  });

  it('después de marcar una casilla «Hoy» también se pone al día', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    await abrir();
    const casilla = campo('Todo el día fila 1');
    act(() => casilla.focus());
    await act(async () => void fireEvent.click(casilla));
    horaNy = '2027-01-13 07:00 NY';
    await act(async () => void (await vi.advanceTimersByTimeAsync(61_000)));
    expect(screen.getByText('Hoy')).toBeInTheDocument();
  });

  it('escribir en minúsculas en medio de los activos no manda el cursor al final', async () => {
    servidor = [ev('IPC', { activos: 'NVDA' })];
    const user = userEvent.setup();
    await abrir();
    await user.type(campo('Activos fila 1'), 'aapl, ', { initialSelectionStart: 0, initialSelectionEnd: 0 });
    expect(campo('Activos fila 1').value.toUpperCase()).toBe('AAPL, NVDA');
  });

  it('con 50 eventos no deja agregar otro que no se podría guardar', async () => {
    servidor = Array.from({ length: 50 }, (_, i) => ev(`E${i}`));
    await abrir();
    expect(screen.getByRole('button', { name: /Agregar evento/ })).toBeDisabled();
  });
});
