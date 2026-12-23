import { useState } from 'react';
import { Alert, Button, Checkbox, FileButton, Group, Stack, Text } from '@mantine/core';
import { analizarImportacion, deshacerImportacion, importarDatos, obtenerEstadoGlobal } from '../api/cliente';
import type { AnalisisImportacion, ResultadoImportacion } from '../api/tipos';
import { avisarPosicionesCambiadas } from '../basico/recargaSenales';
import { limpiarCondicionesVivas } from '../posiciones/condicionesVivas';
import { useHayCapaBloqueo } from '../util/useHayCapaBloqueo';
import { iniciarEsperaVelas } from '../velas/cargaVelas';

/** 📦 Pasar la información de la app a otra instancia: un CSV con todo, y al importarlo se elige qué traer. */
export function SeccionDatos({ onImportado }: { onImportado: () => void }) {
  const hayCapaBloqueo = useHayCapaBloqueo();
  const [archivo, setArchivo] = useState<{ nombre: string; contenido: string; analisis: AnalisisImportacion } | null>(null);
  const [elegidas, setElegidas] = useState<string[]>([]);
  const [puedeDeshacer, setPuedeDeshacer] = useState(false);
  const [ocupado, setOcupado] = useState(false);
  const [feedback, setFeedback] = useState<{ color: string; texto: string } | null>(null);

  const conEspera = async (accion: () => Promise<void>) => {
    setOcupado(true);
    setFeedback(null);
    try {
      await accion();
    } catch (e) {
      setFeedback({ color: 'red', texto: e instanceof Error ? e.message : 'No se pudo completar.' });
    } finally {
      setOcupado(false);
    }
  };

  const abrir = (f: File | null) => {
    if (!f) return;
    void conEspera(async () => {
      setArchivo(null);
      const contenido = await f.text();
      if (!contenido.trim()) throw new Error('El archivo está vacío.');
      const analisis = await analizarImportacion(contenido);
      setArchivo({ nombre: f.name, contenido, analisis });
      setElegidas(analisis.secciones.filter((s) => s.cambia).map((s) => s.id));
      setPuedeDeshacer(analisis.puede_deshacer);
    });
  };

  const terminar = (r: ResultadoImportacion) => {
    setArchivo(null);
    setPuedeDeshacer(r.puede_deshacer);
    setFeedback({ color: 'green', texto: r.mensaje });
    limpiarCondicionesVivas();
    if (r.recargando_velas) {
      iniciarEsperaVelas(null);
      obtenerEstadoGlobal()
        .then((eg) => iniciarEsperaVelas(eg.descargado_en ?? null))
        .catch(() => {});
    }
    onImportado();
    avisarPosicionesCambiadas();
  };

  const hayCambios = archivo?.analisis.secciones.some((s) => s.cambia) ?? false;

  return (
    <Stack gap="xs">
      <Text size="xs" c="dimmed">
        Lleva tu información a otra instancia de la app en un CSV. Incluye tus operaciones y tu capital; no incluye tu
        tema de ntfy.
      </Text>
      <Group grow gap="xs">
        <Button size="xs" variant="default" component="a" href="/api/datos/exportar" download>
          ⬇️ Exportar
        </Button>
        <FileButton onChange={abrir} accept=".csv,text/csv" inputProps={{ 'aria-label': 'Archivo para importar' }}>
          {(props) => (
            <Button size="xs" variant="default" loading={ocupado && !archivo} {...props}>
              ⬆️ Importar
            </Button>
          )}
        </FileButton>
      </Group>

      {feedback && (
        <Alert color={feedback.color} variant="light" p="xs" withCloseButton onClose={() => setFeedback(null)}>
          <Text size="xs">{feedback.texto}</Text>
        </Alert>
      )}

      {archivo && (
        <Stack gap="xs">
          <Text size="xs">
            <b>{hayCambios ? '¿Qué quieres traer?' : 'Aquí ya tienes todo lo de este archivo.'}</b>{' '}
            <Text span size="xs" c="dimmed">
              {archivo.nombre}
              {archivo.analisis.exportado ? ` · exportado el ${archivo.analisis.exportado}` : ''}
            </Text>
          </Text>
          {hayCambios && (
            <Checkbox.Group value={elegidas} onChange={setElegidas}>
              <Stack gap={8}>
                {archivo.analisis.secciones.map((s) => (
                  <Checkbox
                    key={s.id}
                    size="xs"
                    value={s.id}
                    label={s.etiqueta}
                    description={s.detalle}
                    disabled={!s.cambia || ocupado}
                  />
                ))}
              </Stack>
            </Checkbox.Group>
          )}
          <Group grow gap="xs">
            <Button size="xs" variant="default" disabled={ocupado} onClick={() => setArchivo(null)}>
              {hayCambios ? 'Cancelar' : 'Cerrar'}
            </Button>
            {hayCambios && (
              <Button
                size="xs"
                loading={ocupado}
                disabled={!elegidas.length || hayCapaBloqueo}
                onClick={() => void conEspera(async () => terminar(await importarDatos(archivo.contenido, elegidas)))}
              >
                Traer lo elegido
              </Button>
            )}
          </Group>
        </Stack>
      )}

      {puedeDeshacer && !archivo && (
        <Button
          size="xs"
          variant="default"
          loading={ocupado}
          disabled={hayCapaBloqueo}
          onClick={() => void conEspera(async () => terminar(await deshacerImportacion()))}
        >
          ↩️ Deshacer la importación
        </Button>
      )}
    </Stack>
  );
}
