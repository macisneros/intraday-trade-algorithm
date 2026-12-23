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

  it('exporta con un enlace directo', () => {
    montar({});
    expect(screen.getByRole('link', { name: /Exportar/ })).toHaveAttribute('href', '/api/datos/exportar');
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
    fireEvent.click(screen.getByRole('button', { name: 'Traer lo elegido' }));

    expect(await screen.findByText('✅ Importado: Diario.')).toBeInTheDocument();
    expect(llamadas.find((l) => l.url === '/api/datos/importar')?.cuerpo).toEqual({
      contenido: 'seccion,clave,valor',
      secciones: ['diario'],
    });
    expect(onImportado).toHaveBeenCalledTimes(1);

    fireEvent.click(await screen.findByRole('button', { name: /Deshacer/ }));
    expect(await screen.findByText('↩️ Importación deshecha.')).toBeInTheDocument();
    await waitFor(() => expect(screen.queryByRole('button', { name: /Deshacer/ })).not.toBeInTheDocument());
  });

  it('avisa si el archivo no sirve', async () => {
    montar({ '/api/datos/analizar': { status: 422, cuerpo: { detail: 'Este archivo no es una exportación de la app.' } } });
    elegirArchivo('hola');
    expect(await screen.findByText('Este archivo no es una exportación de la app.')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Traer lo elegido' })).not.toBeInTheDocument();
  });
});
