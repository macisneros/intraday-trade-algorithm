import { MantineProvider } from '@mantine/core';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { SeccionDatos } from './SeccionDatos';

const POR_DESHACER = { desde: '2026-12-24T03:10:00-05:00', partes: 'Diario de operaciones cerradas' };
const ANALISIS = {
  exportado: '2026-12-23 10:00 NY',
  aviso: '',
  capital: { actual: 10000, sumar: false },
  deshacer: null,
  secciones: [
    { id: 'diario', etiqueta: '📒 Diario de operaciones cerradas', detalle: '3 nuevas (de 3 en el archivo)', cambia: true, propuesta: true },
    { id: 'capital', etiqueta: '💰 Capital de la cuenta', detalle: 'Pasa de $10,000.00 a $31,000.00', cambia: true, propuesta: true },
    { id: 'senales', etiqueta: '📹 Señales grabadas', detalle: 'Ya lo tienes todo', cambia: false, propuesta: false },
    {
      id: 'activos',
      etiqueta: '📡 Activos en Radar',
      detalle: 'Salen 2',
      cambia: true,
      propuesta: false,
      modos: {
        anadir: { detalle: 'Ya los tienes todos', cambia: false },
        reemplazar: { detalle: 'Salen 2', cambia: true, sin_favoritos: '1 deja de ser favorito' },
      },
    },
    {
      id: 'favoritos',
      etiqueta: '⭐ Favoritos',
      detalle: 'Entra 1',
      cambia: true,
      propuesta: false,
      modos: { anadir: { detalle: '1 no está en tu Radar', cambia: false }, reemplazar: { detalle: 'Sale 1', cambia: true } },
      con_activos: {
        anadir: { anadir: { detalle: 'Entra 1', cambia: true }, reemplazar: { detalle: 'Entra 1 y sale 1', cambia: true } },
        reemplazar: { anadir: { detalle: 'Entran 3', cambia: true }, reemplazar: { detalle: 'Entran 3 y sale 1', cambia: true } },
      },
    },
  ],
};

function montar(respuestas: Record<string, { status?: number; cuerpo: unknown }>) {
  const llamadas: { url: string; metodo: string; cuerpo: unknown }[] = [];
  vi.stubGlobal(
    'fetch',
    vi.fn((url: string, init?: RequestInit) => {
      llamadas.push({ url, metodo: init?.method ?? 'GET', cuerpo: init?.body ? JSON.parse(String(init.body)) : undefined });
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

function elegirArchivo(bytes: Uint8Array = new TextEncoder().encode('seccion,clave,valor')) {
  // jsdom no implementa File.arrayBuffer().
  const archivo = Object.assign(new File([], 'warren.csv', { type: 'text/csv' }), { arrayBuffer: () => Promise.resolve(bytes.slice().buffer) });
  fireEvent.change(screen.getByLabelText('Archivo para importar'), { target: { files: [archivo] } });
}

describe('SeccionDatos', () => {
  afterEach(() => vi.unstubAllGlobals());

  it('pregunta en un pop-up qué exportar y descarga solo lo elegido', async () => {
    montar({
      '/api/datos/partes': {
        cuerpo: {
          nombre: 'warren_2026-12-23_14-58-42',
          secciones: [
            { id: 'diario', etiqueta: '📒 Diario de operaciones cerradas', detalle: '4 operaciones', bytes: 4096 },
            { id: 'ajustes', etiqueta: '⚙️ Ajustes', detalle: '', bytes: 500 },
            { id: 'senales', etiqueta: '📹 Señales grabadas', detalle: '900 señales', bytes: 3 * 1024 * 1024,
              periodos: {
                todo: { detalle: '900 señales', bytes: 3 * 1024 * 1024 }, '1a': { detalle: '300 señales', bytes: 1024 * 1024 }, '3m': { detalle: '80 señales', bytes: 200 * 1024 },
              },
            },
          ],
        },
      },
    });
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: /Exportar/ }));
    expect(await screen.findByText('⬇️ ¿Qué quieres exportar?')).toBeInTheDocument();
    expect(await screen.findByText('900 señales · 3.0 MB')).toBeInTheDocument();
    expect(screen.getByText('menos de 1 KB')).toBeInTheDocument();
    // Las señales se pueden recortar por fecha, y se ve cuánto ocuparían.
    expect(screen.getByText('Señales: ¿de cuándo?')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('radio', { name: 'Últimos 3 meses' }));
    expect(screen.getByText('80 señales · 200 KB')).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Exportar (204 KB)' }).getAttribute('href')).toContain('secciones=senales&periodo=3m&nombre=');
    // Sin ellas, no se pregunta ni cuenta.
    fireEvent.click(screen.getByRole('checkbox', { name: /Señales/ }));
    expect(screen.queryByText('Señales: ¿de cuándo?')).toBeNull();
    const enlace = screen.getByRole('link', { name: 'Exportar (4 KB)' });
    const partes = '/api/datos/exportar?secciones=diario&secciones=ajustes';
    expect(enlace).toHaveAttribute('href', `${partes}&nombre=warren_2026-12-23_14-58-42`);
    // El nombre propuesto se puede cambiar.
    const campo = screen.getByLabelText('Nombre del archivo');
    expect(campo).toHaveValue('warren_2026-12-23_14-58-42');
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
      '/api/datos/importar': { cuerpo: { mensaje: '✅ Importado: Diario.', deshacer: POR_DESHACER, recargando_velas: false } },
      '/api/datos/deshacer': { cuerpo: { mensaje: '↩️ Importación deshecha.', deshacer: null, recargando_velas: false } },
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
      modo_favoritos: 'anadir',
      sumar_capital: false,
    });
    expect(onImportado).toHaveBeenCalledTimes(1);

    // Dice de cuál es y pide confirmarlo.
    fireEvent.click(await screen.findByRole('button', { name: /Deshacer la importación del 24 dic/ }));
    expect(await screen.findByText(/Se quita lo que trajiste el 24 dic.*Diario de operaciones cerradas/)).toBeInTheDocument();
    expect(llamadas.some((l) => l.url === '/api/datos/deshacer' && l.metodo === 'POST')).toBe(false);
    fireEvent.click(screen.getByRole('button', { name: 'Deshacer' }));
    expect(await screen.findByText('↩️ Importación deshecha.')).toBeInTheDocument();
    await waitFor(() => expect(screen.queryByRole('button', { name: /Deshacer/ })).not.toBeInTheDocument());
  });

  it('al volver a abrir la app se sigue pudiendo deshacer la última importación', async () => {
    montar({ '/api/datos/deshacer': { cuerpo: { deshacer: POR_DESHACER } } });
    fireEvent.click(await screen.findByRole('button', { name: /Deshacer la importación del 24 dic/ }));
    fireEvent.click(await screen.findByRole('button', { name: 'Cancelar' }));
    await waitFor(() => expect(screen.queryByText('↩️ ¿Deshacer la importación?')).toBeNull());
    expect(screen.getByRole('button', { name: /Deshacer la importación/ })).toBeInTheDocument();
  });

  it('deja elegir entre añadir y reemplazar los activos, y aparte los favoritos', async () => {
    const { llamadas } = montar({
      '/api/datos/analizar': { cuerpo: ANALISIS },
      '/api/datos/importar': { cuerpo: { mensaje: 'ok', deshacer: POR_DESHACER, recargando_velas: false } },
    });
    elegirArchivo();
    // Añadiendo no entra ninguno nuevo: no viene marcado.
    expect(await screen.findByRole('checkbox', { name: /Activos/ })).not.toBeChecked();
    expect(screen.getByText('Ya los tienes todos')).toBeInTheDocument();
    expect(screen.getByText('1 no está en tu Radar')).toBeInTheDocument();
    const [activos, favoritos] = screen.getAllByRole('radio', { name: 'Reemplazar los míos' });
    fireEvent.click(activos);
    expect(screen.getByRole('checkbox', { name: /Activos/ })).toBeChecked();
    expect(screen.getByRole('checkbox', { name: /Favoritos/ })).not.toBeChecked();
    // Lo que pasa con cada uno depende de si se trae también el otro.
    expect(screen.getByText('Salen 2 · 1 deja de ser favorito')).toBeInTheDocument();
    expect(screen.getByText('Entran 3')).toBeInTheDocument();
    fireEvent.click(favoritos);
    expect(screen.getByText('Salen 2')).toBeInTheDocument();
    expect(screen.getByText('Entran 3 y sale 1')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Importar' }));
    await waitFor(() =>
      expect(llamadas.find((l) => l.url === '/api/datos/importar')?.cuerpo).toMatchObject({
        secciones: ['diario', 'capital', 'activos', 'favoritos'],
        modo_activos: 'reemplazar',
        modo_favoritos: 'reemplazar',
      }),
    );
  });

  it('al traer operaciones se elige si cambian tu capital', async () => {
    const [diario, capital] = ANALISIS.secciones;
    const cuerpo = {
      ...ANALISIS,
      capital: { actual: 25100, sumar: true },
      secciones: [
        { ...diario, id: 'operaciones', etiqueta: '💼 Posiciones abiertas', suma: -20 },
        { ...diario, suma: 50 },
        { ...capital, detalle: 'Pasa de $25,100.00 a $25,050.00', propuesta: false },
      ],
    };
    const { llamadas } = montar({
      '/api/datos/analizar': { cuerpo },
      '/api/datos/importar': { cuerpo: { mensaje: 'ok', deshacer: POR_DESHACER, recargando_velas: false } },
    });
    elegirArchivo();
    expect(await screen.findByText('Tu capital pasa de $25,100.00 a $25,130.00.')).toBeInTheDocument();
    expect(screen.getAllByRole('radio')).toHaveLength(2);
    // Solo cuentan las operaciones que se traen.
    fireEvent.click(screen.getByRole('checkbox', { name: /Posiciones/ }));
    expect(screen.getByText('Tu capital pasa de $25,100.00 a $25,150.00.')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('radio', { name: 'No cambiar mi capital' }));
    expect(screen.getByText('Tu capital se queda en $25,100.00.')).toBeInTheDocument();
    // Sumar y usar el del archivo se excluyen.
    fireEvent.click(screen.getByRole('checkbox', { name: /Capital/ }));
    expect(screen.getByText('Tu capital será el del archivo.')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('radio', { name: 'Sumar a mi capital' }));
    expect(screen.getByRole('checkbox', { name: /Capital/ })).not.toBeChecked();
    fireEvent.click(screen.getByRole('button', { name: 'Importar' }));
    await waitFor(() =>
      expect(llamadas.find((l) => l.url === '/api/datos/importar')?.cuerpo).toMatchObject({
        secciones: ['diario'],
        sumar_capital: true,
      }),
    );
  });

  it('avisa si los portafolios van sin sus operaciones, al exportar y al importar', async () => {
    const parte = (id: string, etiqueta: string, enlazadas?: number) => ({
      id, etiqueta, detalle: 'x', bytes: 10, cambia: true, propuesta: true, ...(enlazadas ? { enlazadas } : {}),
    });
    const secciones = [parte('operaciones', '📌 Posiciones abiertas', 1), parte('diario', '📒 Diario', 2), { ...parte('portafolios', '💾 Portafolios guardados'), cerrados: 2 }];
    montar({
      '/api/datos/partes': { cuerpo: { nombre: 'w', secciones } },
      '/api/datos/analizar': { cuerpo: { ...ANALISIS, secciones } },
    });
    const pulsar = (name: RegExp) => fireEvent.click(screen.getByRole('checkbox', { name }));
    const aviso = () => screen.queryByText(/de estos portafolios|como nuevos/)?.textContent;
    const probar = () => {
      expect(aviso()).toBeUndefined();
      pulsar(/Posiciones/);
      expect(aviso()).toContain('1 operación de estos portafolios no va incluida');
      expect(aviso()).toContain('marca «📌 Posiciones abiertas».');
      pulsar(/Diario/);
      expect(aviso()).toContain('Irán como nuevos, sin operaciones, ganancias ni capital.');
      expect(screen.getByText(/Los 2 cerrados van cerrados/)).toBeInTheDocument();
      expect(aviso()).toContain('«📌 Posiciones abiertas» y «📒 Diario»');
      // Sin los portafolios no hay nada que avisar.
      pulsar(/Portafolios/);
      expect(aviso()).toBeUndefined();
    };
    fireEvent.click(screen.getByRole('button', { name: /Exportar/ }));
    await screen.findByText('⬇️ ¿Qué quieres exportar?');
    probar();
    fireEvent.click(screen.getByRole('button', { name: 'Cancelar' }));
    elegirArchivo();
    await screen.findByText('⬆️ ¿Qué quieres traer?');
    probar();
  });

  it.each([
    ['UTF-8', [0xc3, 0xb3, 0xc3, 0xb1]],
    ['Excel de Windows', [0xf3, 0xf1]],
    ['Excel de Mac', [0x97, 0x96]],
  ])('lee bien los acentos de un archivo guardado en %s', async (_, letras) => {
    const { llamadas } = montar({ '/api/datos/analizar': { cuerpo: { ...ANALISIS, aviso: '⚠️ 2 datos dañados.' } } });
    elegirArchivo(new Uint8Array([...new TextEncoder().encode('seccion,clave,valor: '), ...letras]));
    expect(await screen.findByText('⚠️ 2 datos dañados.')).toBeInTheDocument();
    expect(llamadas.find((l) => l.url === '/api/datos/analizar')?.cuerpo).toEqual({ contenido: 'seccion,clave,valor: óñ' });
  });

  it('avisa si el archivo no sirve', async () => {
    montar({ '/api/datos/analizar': { status: 422, cuerpo: { detail: 'Este archivo no es una exportación de la app.' } } });
    elegirArchivo(new TextEncoder().encode('hola'));
    expect(await screen.findByText('Este archivo no es una exportación de la app.')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Importar' })).not.toBeInTheDocument();
  });
});
