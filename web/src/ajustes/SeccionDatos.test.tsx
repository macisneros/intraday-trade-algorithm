import { MantineProvider } from '@mantine/core';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { SeccionDatos } from './SeccionDatos';

const ANALISIS = {
  exportado: '2026-12-23 10:00 NY',
  puede_deshacer: false,
  secciones: [
    { id: 'diario', etiqueta: '📒 Diario de operaciones cerradas', detalle: '3 nuevas (de 3 en el archivo)', cambia: true },
    { id: 'capital', etiqueta: '💰 Capital de la cuenta', detalle: 'Pasa de $10,000.00 a $31,000.00', cambia: true },
    { id: 'senales', etiqueta: '📹 Señales grabadas', detalle: 'Ya lo tienes todo', cambia: false },
    {
      id: 'activos',
      etiqueta: '📡 Activos en Radar y favoritos',
      detalle: 'Activos: salen 2',
      cambia: true,
      modos: {
        anadir: { detalle: 'Ya los tienes todos', cambia: false },
        reemplazar: { detalle: 'Activos: salen 2', cambia: true },
      },
    },
  ],
};

function montar(respuestas: Record<string, { status?: number; cuerpo: unknown }>) {
  const llamadas: { url: string; cuerpo: unknown }[] = [];
  vi.stubGlobal(
    'fetch',
    vi.fn((url: string, init?: RequestInit) => {
      llamadas.push({ url, cuerpo: init?.body ? JSON.parse(String(init.body)) : undefined });
      const r = respuestas[url] ?? { cuerpo: {} };
      return Promise.resolve(new Response(JSON.stringify(r.cuerpo), { status: r.status ?? 200 }));
    }),
  );
  const onImportado = vi.fn();
  render(
    <MantineProvider>
      <SeccionDatos onImportado={onImportado} />
    </MantineProvider>,
  );
  return { llamadas, onImportado };
}

function elegirArchivo(texto = 'seccion,clave,valor') {
  // jsdom no implementa File.text().
  const archivo = Object.assign(new File([texto], 'warren.csv', { type: 'text/csv' }), { text: () => Promise.resolve(texto) });
  fireEvent.change(screen.getByLabelText('Archivo para importar'), { target: { files: [archivo] } });
}

describe('SeccionDatos', () => {
  afterEach(() => vi.unstubAllGlobals());

  it('pregunta en un pop-up qué exportar y descarga solo lo elegido', async () => {
    montar({
      '/api/datos/partes': {
        cuerpo: {
          nombre: 'warren_2026-12-23',
          secciones: [
            { id: 'diario', etiqueta: '📒 Diario de operaciones cerradas', detalle: '4 operaciones', bytes: 4096 },
            { id: 'ajustes', etiqueta: '⚙️ Ajustes', detalle: '', bytes: 500 },
            { id: 'senales', etiqueta: '📹 Señales grabadas', detalle: '900 señales', bytes: 3 * 1024 * 1024 },
          ],
        },
      },
    });
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: /Exportar/ }));
    expect(await screen.findByText('⬇️ ¿Qué quieres exportar?')).toBeInTheDocument();
    expect(await screen.findByText('900 señales · 3.0 MB')).toBeInTheDocument();
    expect(screen.getByText('menos de 1 KB')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('checkbox', { name: /Señales/ }));
    const enlace = screen.getByRole('link', { name: 'Exportar (4 KB)' });
    const partes = '/api/datos/exportar?secciones=diario&secciones=ajustes';
    expect(enlace).toHaveAttribute('href', `${partes}&nombre=warren_2026-12-23`);
    // El nombre propuesto se puede cambiar.
    const campo = screen.getByLabelText('Nombre del archivo');
    expect(campo).toHaveValue('warren_2026-12-23');
    fireEvent.change(campo, { target: { value: 'mi cuenta' } });
    expect(enlace).toHaveAttribute('href', `${partes}&nombre=mi+cuenta`);
    // «Todo» marca y desmarca de una vez; sin nada elegido no hay descarga.
    fireEvent.click(screen.getByRole('checkbox', { name: 'Todo' }));
    fireEvent.click(screen.getByRole('checkbox', { name: 'Todo' }));
    expect(screen.queryByRole('link', { name: /Exportar/ })).not.toBeInTheDocument();
  });

  it('pregunta qué traer, importa solo lo elegido y deja deshacer', async () => {
    const { llamadas, onImportado } = montar({
      '/api/datos/analizar': { cuerpo: ANALISIS },
      '/api/datos/importar': { cuerpo: { mensaje: '✅ Importado: Diario.', puede_deshacer: true, recargando_velas: false } },
      '/api/datos/deshacer': { cuerpo: { mensaje: '↩️ Importación deshecha.', puede_deshacer: false, recargando_velas: false } },
    });
    elegirArchivo();
    const diario = await screen.findByRole('checkbox', { name: /Diario/ });
    expect(diario).toBeChecked();
    expect(screen.getByRole('checkbox', { name: /Señales/ })).toBeDisabled();
    expect(screen.getByText('Pasa de $10,000.00 a $31,000.00')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('checkbox', { name: /Capital/ }));
    fireEvent.click(screen.getByRole('button', { name: 'Importar' }));

    expect(await screen.findByText('✅ Importado: Diario.')).toBeInTheDocument();
    expect(llamadas.find((l) => l.url === '/api/datos/importar')?.cuerpo).toEqual({
      contenido: 'seccion,clave,valor',
      secciones: ['diario'],
      modo_activos: 'anadir',
    });
    expect(onImportado).toHaveBeenCalledTimes(1);

    fireEvent.click(await screen.findByRole('button', { name: /Deshacer/ }));
    expect(await screen.findByText('↩️ Importación deshecha.')).toBeInTheDocument();
    await waitFor(() => expect(screen.queryByRole('button', { name: /Deshacer/ })).not.toBeInTheDocument());
  });

  it('deja elegir entre añadir y reemplazar los activos', async () => {
    const { llamadas } = montar({
      '/api/datos/analizar': { cuerpo: ANALISIS },
      '/api/datos/importar': { cuerpo: { mensaje: 'ok', puede_deshacer: true, recargando_velas: false } },
    });
    elegirArchivo();
    // Añadiendo no entra ninguno nuevo: no viene marcado.
    expect(await screen.findByRole('checkbox', { name: /Activos/ })).not.toBeChecked();
    expect(screen.getByText('Ya los tienes todos')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('radio', { name: 'Reemplazar los míos' }));
    expect(screen.getByRole('checkbox', { name: /Activos/ })).toBeChecked();
    expect(screen.getByText('Activos: salen 2')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Importar' }));
    await waitFor(() =>
      expect(llamadas.find((l) => l.url === '/api/datos/importar')?.cuerpo).toMatchObject({
        secciones: ['diario', 'capital', 'activos'],
        modo_activos: 'reemplazar',
      }),
    );
  });

  it('avisa si el archivo no sirve', async () => {
    montar({ '/api/datos/analizar': { status: 422, cuerpo: { detail: 'Este archivo no es una exportación de la app.' } } });
    elegirArchivo('hola');
    expect(await screen.findByText('Este archivo no es una exportación de la app.')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Importar' })).not.toBeInTheDocument();
  });
});
