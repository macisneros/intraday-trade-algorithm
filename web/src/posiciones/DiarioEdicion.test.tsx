import { useState } from 'react';
import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MantineProvider } from '@mantine/core';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { DetallePosCerrada } from '../api/tipos';
import { tema } from '../tema';
import { DiarioEdicion } from './DiarioEdicion';

/** 🛠️ Editar o limpiar operaciones cerradas: escenarios complicados que antes fallaban. */

const op = (id: string, extra: Partial<DetallePosCerrada> = {}): DetallePosCerrada => ({
  id, ticker: 'SMCI', direccion: 'LONG', ficticia: false, motivo_cierre: 'Manual', nota: '', salida_ts: '2026-12-23T12:47:00-05:00',
  pnl_usd_realizado: 237.4, precio_salida: 26.88, capital_cierre: 22560, etiqueta_selector: `op ${id}`, ...extra,
});

describe('DiarioEdicion', { timeout: 60000 }, () => {
  let envios: { url: string; cuerpo: Record<string, unknown> }[];
  let responde: () => [number, unknown];
  let poner: (detalles: DetallePosCerrada[], enTabla?: DetallePosCerrada[]) => void;
  const alPadre = vi.fn();
  const u = userEvent.setup();
  beforeEach(() => {
    envios = [];
    alPadre.mockReset();
    responde = () => [200, { mensaje: 'Actualizada' }];
    vi.stubGlobal('fetch', vi.fn(async (url: string, o?: RequestInit) => {
      envios.push({ url, cuerpo: JSON.parse(String(o?.body)) });
      const [status, cuerpo] = responde();
      return new Response(JSON.stringify(cuerpo), { status, headers: { 'Content-Type': 'application/json' } });
    }));
  });
  afterEach(() => vi.unstubAllGlobals());

  const abrir = async (detalles: DetallePosCerrada[], enTabla?: DetallePosCerrada[]) => {
    function Diario() {
      const [v, setV] = useState<[DetallePosCerrada[], DetallePosCerrada[]?]>([detalles, enTabla]);
      poner = (d, t) => act(() => setV([d, t]));
      return <DiarioEdicion detalles={v[0]} enTabla={v[1]} capitalCuenta={22797.4} onExito={alPadre} />;
    }
    render(<MantineProvider theme={tema} forceColorScheme="dark"><Diario /></MantineProvider>);
    await u.click(screen.getByText(/Editar o limpiar/));
  };
  const precio = () => screen.getByLabelText<HTMLInputElement>(/Precio de salida/);
  const capital = () => screen.getByLabelText<HTMLInputElement>(/Capital al cerrar/);
  const elegida = () => screen.getByRole<HTMLInputElement>('textbox', { name: /Operación cerrada/ }).value;
  const guardar = () => screen.getByRole<HTMLButtonElement>('button', { name: /Guardar cambios/ });
  const eliminar = () => screen.getByRole<HTMLButtonElement>('button', { name: /Eliminar seleccionadas/ });

  it('desde la tabla: a las marcadas se les cambia el motivo a la vez, y la pulsada se edita sola', async () => {
    function Tabla() {
      const [marcadas, setMarcadas] = useState<string[]>(['1', '2']);
      const [elegida, setElegida] = useState<string | null>(null);
      return (
        <>
          <button onClick={() => setElegida('2')}>pulsar 2</button>
          <DiarioEdicion
            detalles={[op('1'), op('2')]}
            capitalCuenta={22797.4}
            onExito={alPadre}
            elegida={elegida}
            onCambiarElegida={setElegida}
            marcadas={marcadas}
            onCambiarMarcadas={setMarcadas}
          />
        </>
      );
    }
    render(<MantineProvider theme={tema} forceColorScheme="dark"><Tabla /></MantineProvider>);
    expect(screen.queryByText(/Editar o limpiar/)).toBeNull();
    expect(screen.queryByText('✏️ Editar operación cerrada')).toBeNull();
    expect(screen.getByText('☑️ 2 operación(es) marcada(s)')).toBeInTheDocument();
    const aplicar = screen.getByRole('button', { name: /Aplicar a las 2/ });
    expect(aplicar).toBeDisabled();
    await u.click(screen.getByRole('textbox', { name: 'Motivo de cierre' }));
    await u.click(await screen.findByRole('option', { name: 'SL' }));
    await u.click(aplicar);
    await waitFor(() => expect(envios.map((e) => e.url)).toEqual(['/api/posiciones/cerradas/1', '/api/posiciones/cerradas/2']));
    expect(envios.every((e) => JSON.stringify(e.cuerpo) === JSON.stringify({ motivo_cierre: 'SL' }))).toBe(true);
    await u.click(screen.getByRole('button', { name: 'pulsar 2' }));
    expect(screen.getByText('op 2')).toBeInTheDocument();
    expect(screen.queryByRole('textbox', { name: /Operación cerrada/ })).toBeNull();
  });

  it('sin precio no deja guardar, y al escribirlo de nuevo se envía el que escribiste', async () => {
    await abrir([op('1')]);
    await u.click(precio());
    await u.keyboard('{End}' + '{Backspace}'.repeat(6));
    await u.tab();
    expect(precio().value).toBe('');
    expect(guardar()).toBeDisabled();
    expect(screen.getByText('Escribe el precio al que saliste.')).toBeInTheDocument();
    await u.click(precio());
    await u.keyboard('27.15');
    await u.click(guardar());
    expect(envios[0].cuerpo).toEqual({ motivo_cierre: 'Manual', nota: '', precio_salida: 27.15 });
  });

  it('la entrada también se corrige, y solo se envía si la cambiaste', async () => {
    await abrir([op('1', { precio_entrada: 130 })]);
    const entrada = screen.getByLabelText<HTMLInputElement>(/Precio de entrada/);
    expect(entrada.value).toBe('130');
    await u.clear(entrada);
    expect(guardar()).toBeDisabled();
    expect(screen.getByText('Escribe el precio al que entraste.')).toBeInTheDocument();
    await u.type(entrada, '103.5');
    await u.click(guardar());
    expect(envios[0].cuerpo).toEqual({ motivo_cierre: 'Manual', nota: '', precio_entrada: 103.5 });
  });

  it('las comisiones de apertura y cierre se corrigen, y solo se envían si las cambiaste', async () => {
    await abrir([op('1', { comision: 1, comision_cierre: 0 })]);
    const abrirCom = screen.getByLabelText<HTMLInputElement>('Comisión de apertura ($)');
    expect(abrirCom.value).toBe('$1');
    const cerrarCom = screen.getByLabelText<HTMLInputElement>('Comisión de cierre ($)');
    await u.clear(cerrarCom);
    await u.type(cerrarCom, '0.15');
    await u.click(guardar());
    expect(envios[0].cuerpo).toEqual({ motivo_cierre: 'Manual', nota: '', comision_cierre: 0.15 });
  });

  it('el apalancamiento se corrige, y solo se envía si lo cambiaste', async () => {
    await abrir([op('1')]);
    const campo = screen.getByLabelText<HTMLInputElement>('⚖️ Apalancamiento');
    expect(campo.value).toBe('×1');
    await u.clear(campo);
    await u.type(campo, '20');
    await u.click(guardar());
    expect(envios[0].cuerpo).toEqual({ motivo_cierre: 'Manual', nota: '', apalancamiento: 20 });
  });

  it('la fecha y hora de salida se corrigen, sin dejarla antes de la entrada', async () => {
    await abrir([op('1', { salida_ts: '2026-12-27T21:35:39-05:00', entrada_ts: '2026-12-21T09:44:00-05:00' })]);
    const fecha = screen.getByLabelText<HTMLInputElement>('Fecha de salida (NY)');
    const hora = screen.getByLabelText<HTMLInputElement>('Hora de salida (NY)');
    expect(hora.value).toBe('21:35');
    expect(fecha.value).toBe('2026-12-27');
    fireEvent.change(fecha, { target: { value: '2026-12-20' } });
    expect(screen.getByText(/No puede ser antes de la entrada/)).toBeInTheDocument();
    expect(guardar()).toBeDisabled();
    fireEvent.change(fecha, { target: { value: '2026-12-21' } });
    fireEvent.change(hora, { target: { value: '12:16' } });
    await u.click(guardar());
    expect(envios[0].cuerpo).toEqual({ motivo_cierre: 'Manual', nota: '', salida_ts: '2026-12-21T12:16' });
  });

  it('sin capital no dice que se ha guardado, salvo si nunca lo tuvo', async () => {
    await abrir([op('1')]);
    await u.clear(capital());
    expect(guardar()).toBeDisabled();
    expect(screen.getByText(/Escribe el capital que tenías/)).toBeInTheDocument();
    poner([op('2', { capital_cierre: null, precio_salida: null })]);
    await waitFor(() => expect(guardar()).toBeEnabled());
    await u.click(guardar());
    expect(envios[0].cuerpo).toEqual({ motivo_cierre: 'Manual', nota: '' });
  });

  it('si cambia lo que se va a borrar hay que volver a confirmar', async () => {
    await abrir([op('1'), op('2')]);
    await u.click(screen.getByLabelText(/Seleccionar todas las 2/));
    await u.click(screen.getByLabelText(/Confirmo eliminar/));
    expect(eliminar()).toBeEnabled();
    poner([op('1'), op('2'), op('3')]);
    expect(eliminar()).toHaveTextContent('(3)');
    expect(eliminar()).toBeDisabled();
    expect(screen.getByLabelText(/Confirmo eliminar/)).not.toBeChecked();
  });

  it('«Seleccionar todas» coge solo las que enseña la tabla con sus filtros', async () => {
    await abrir([op('1'), op('2'), op('3')], [op('2')]);
    await u.click(screen.getByLabelText(/Seleccionar todas las 1/));
    await u.click(screen.getByLabelText(/Confirmo eliminar/));
    await u.click(eliminar());
    expect(envios[0].cuerpo).toMatchObject({ ids: ['2'] });
  });

  it('si al guardar deja de cumplir los filtros, sigue en el formulario', async () => {
    await abrir([op('1'), op('2')]);
    responde = () => [200, { mensaje: 'Actualizada', detalle: op('1', { motivo_cierre: 'TP', etiqueta_selector: 'op 1 · TP' }) }];
    await u.click(guardar());
    await screen.findByText('Actualizada');
    poner([op('2')]);
    expect(elegida()).toBe('op 1 · TP');
    expect(screen.getByText(/ya no cumple los filtros/)).toBeInTheDocument();
    await u.type(screen.getByLabelText('Nota'), 'hola');
    await u.click(guardar());
    expect(envios[1]).toMatchObject({ url: '/api/posiciones/cerradas/1', cuerpo: { motivo_cierre: 'TP', nota: 'hola' } });
    // Al borrarla sí se pasa a otra.
    await u.click(screen.getByRole('button', { name: /Borrar cerrada/ }));
    await u.click(screen.getByRole('button', { name: 'Confirmar borrado' }));
    await waitFor(() => expect(elegida()).toBe('op 2'));
  });

  it('el resultado y los errores salen junto al botón', async () => {
    await abrir([op('1'), op('2')]);
    responde = () => [422, { detail: 'Precio de salida irreal' }];
    await u.click(guardar());
    expect(await screen.findByText('Precio de salida irreal')).toBeInTheDocument();
    expect(alPadre).not.toHaveBeenCalled();
    responde = () => [200, { mensaje: 'Eliminadas' }];
    await u.click(screen.getByLabelText(/Seleccionar todas/));
    await u.click(screen.getByLabelText(/Confirmo eliminar/));
    await u.click(eliminar());
    // No queda ninguna: la ventana desaparece y lo dice la pestaña.
    await waitFor(() => expect(alPadre).toHaveBeenCalledWith('Eliminadas'));
  });
});
