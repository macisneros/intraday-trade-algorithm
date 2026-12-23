import { useState } from 'react';
import { Alert, Button, Checkbox, FileButton, Group, Modal, SegmentedControl, Stack, Text, TextInput } from '@mantine/core';
import {
  analizarImportacion,
  deshacerImportacion,
  importarDatos,
  obtenerEstadoGlobal,
  obtenerPartesExportables,
} from '../api/cliente';
import type { AnalisisImportacion, ModoActivos, ParteExportable, ResultadoImportacion } from '../api/tipos';
import { avisarPosicionesCambiadas } from '../basico/recargaSenales';
import { limpiarCondicionesVivas } from '../posiciones/condicionesVivas';
import { useHayCapaBloqueo } from '../util/useHayCapaBloqueo';
import { iniciarEsperaVelas } from '../velas/cargaVelas';

/** Lo que se está eligiendo en el pop-up: qué exportar o qué traer de un archivo. */
type Consulta =
  | { tipo: 'exportar'; partes: ParteExportable[] }
  | { tipo: 'importar'; nombre: string; contenido: string; analisis: AnalisisImportacion };

function peso(bytes: number): string {
  if (bytes < 1024) return 'menos de 1 KB';
  const kb = bytes / 1024;
  return kb < 1024 ? `${Math.round(kb)} KB` : `${(kb / 1024).toFixed(1)} MB`;
}

/** 📦 Pasar información de la app a otra instancia con un CSV: al exportar y al importar se elige qué. */
export function SeccionDatos({ onImportado }: { onImportado: () => void }) {
  const hayCapaBloqueo = useHayCapaBloqueo();
  const [consulta, setConsulta] = useState<Consulta | null>(null);
  const [elegidas, setElegidas] = useState<string[]>([]);
  const [nombre, setNombre] = useState('');
  const [modoActivos, setModoActivos] = useState<ModoActivos>('anadir');
  const [puedeDeshacer, setPuedeDeshacer] = useState(false);
  const [ocupado, setOcupado] = useState<'exportar' | 'importar' | 'deshacer' | null>(null);
  const [feedback, setFeedback] = useState<{ color: string; texto: string } | null>(null);

  const conEspera = async (que: 'exportar' | 'importar' | 'deshacer', accion: () => Promise<void>) => {
    setOcupado(que);
    setFeedback(null);
    try {
      await accion();
    } catch (e) {
      setFeedback({ color: 'red', texto: e instanceof Error ? e.message : 'No se pudo completar.' });
    } finally {
      setOcupado(null);
    }
  };

  const preguntarExportar = () =>
    void conEspera('exportar', async () => {
      const { nombre: propuesto, secciones: partes } = await obtenerPartesExportables();
      setNombre(propuesto);
      setElegidas(partes.map((p) => p.id));
      setConsulta({ tipo: 'exportar', partes });
    });

  const abrirArchivo = (f: File | null) => {
    if (!f) return;
    void conEspera('importar', async () => {
      const contenido = await f.text();
      if (!contenido.trim()) throw new Error('El archivo está vacío.');
      const analisis = await analizarImportacion(contenido);
      // Los activos empiezan en «Añadir»: si no falta ninguno, no vienen marcados.
      setModoActivos('anadir');
      setElegidas(analisis.secciones.filter((s) => s.modos?.anadir.cambia ?? s.cambia).map((s) => s.id));
      setPuedeDeshacer(analisis.puede_deshacer);
      setConsulta({ tipo: 'importar', nombre: f.name, contenido, analisis });
    });
  };

  const cerrar = () => {
    if (ocupado) return;
    setConsulta(null);
    setFeedback(null);
  };

  const terminar = (r: ResultadoImportacion) => {
    setConsulta(null);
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

  const exportando = consulta?.tipo === 'exportar';
  const opciones =
    consulta?.tipo === 'exportar'
      ? consulta.partes.map((p) => ({
          id: p.id,
          etiqueta: p.etiqueta,
          detalle: [p.detalle, peso(p.bytes)].filter(Boolean).join(' · '),
          disponible: true,
          conModos: false,
        }))
      : (consulta?.analisis.secciones ?? []).map((s) => ({
          ...s,
          detalle: s.modos?.[modoActivos].detalle ?? s.detalle,
          disponible: s.cambia,
          conModos: Boolean(s.modos) && s.cambia,
        }));
  const cambiarModoActivos = (id: string, modo: ModoActivos) => {
    setModoActivos(modo);
    // Elegir cómo traerlos es querer traerlos.
    setElegidas((prev) => (prev.includes(id) ? prev : [...prev, id]));
  };
  const disponibles = opciones.filter((o) => o.disponible).map((o) => o.id);
  const total =
    consulta?.tipo === 'exportar'
      ? consulta.partes.filter((p) => elegidas.includes(p.id)).reduce((s, p) => s + p.bytes, 0)
      : 0;

  const aviso = feedback && (
    <Alert color={feedback.color} variant="light" p="xs" withCloseButton onClose={() => setFeedback(null)}>
      <Text size="xs">{feedback.texto}</Text>
    </Alert>
  );

  return (
    <Stack gap="xs">
      <Text size="xs" c="dimmed">
        Lleva tu información a otra instancia de la app en un CSV. Tu tema de ntfy nunca se incluye.
      </Text>
      <Group grow gap="xs">
        <Button
          size="xs"
          variant="default"
          loading={ocupado === 'exportar'}
          disabled={ocupado !== null}
          onClick={preguntarExportar}
        >
          ⬇️ Exportar
        </Button>
        <FileButton onChange={abrirArchivo} accept=".csv,text/csv" inputProps={{ 'aria-label': 'Archivo para importar' }}>
          {(props) => (
            <Button
              size="xs"
              variant="default"
              loading={ocupado === 'importar' && !consulta}
              disabled={ocupado !== null}
              {...props}
            >
              ⬆️ Importar
            </Button>
          )}
        </FileButton>
      </Group>
      {puedeDeshacer && (
        <Button
          size="xs"
          variant="default"
          loading={ocupado === 'deshacer'}
          disabled={hayCapaBloqueo || ocupado !== null}
          onClick={() => void conEspera('deshacer', async () => terminar(await deshacerImportacion()))}
        >
          ↩️ Deshacer la importación
        </Button>
      )}
      {!consulta && aviso}

      <Modal
        opened={consulta !== null}
        onClose={cerrar}
        title={exportando ? '⬇️ ¿Qué quieres exportar?' : '⬆️ ¿Qué quieres traer?'}
        size="sm"
      >
        <Stack gap="sm">
          {consulta?.tipo === 'importar' && (
            <Text size="xs" c="dimmed">
              {consulta.nombre}
              {consulta.analisis.exportado ? ` · exportado el ${consulta.analisis.exportado}` : ''}
            </Text>
          )}
          {disponibles.length > 1 && (
            <Checkbox
              size="sm"
              label="Todo"
              checked={elegidas.length === disponibles.length}
              indeterminate={elegidas.length > 0 && elegidas.length < disponibles.length}
              disabled={ocupado !== null}
              onChange={() => setElegidas(elegidas.length === disponibles.length ? [] : disponibles)}
            />
          )}
          <Checkbox.Group value={elegidas} onChange={setElegidas}>
            <Stack gap={8}>
              {opciones.map((o) => (
                <div key={o.id}>
                  <Checkbox
                    size="sm"
                    value={o.id}
                    label={o.etiqueta}
                    description={o.detalle}
                    disabled={!o.disponible || ocupado !== null}
                  />
                  {o.conModos && (
                    <SegmentedControl
                      size="xs"
                      mt={6}
                      ml={32}
                      aria-label="Qué hacer con tus activos y favoritos"
                      data={[
                        { value: 'anadir', label: 'Añadir a los míos' },
                        { value: 'reemplazar', label: 'Reemplazar los míos' },
                      ]}
                      value={modoActivos}
                      disabled={ocupado !== null}
                      onChange={(v) => cambiarModoActivos(o.id, v as ModoActivos)}
                    />
                  )}
                </div>
              ))}
            </Stack>
          </Checkbox.Group>
          {consulta?.tipo === 'importar' && !disponibles.length && (
            <Text size="sm">Aquí ya tienes todo lo de este archivo.</Text>
          )}
          {exportando && (
            <TextInput
              size="xs"
              label="Nombre del archivo"
              value={nombre}
              maxLength={120}
              rightSection={
                <Text size="xs" c="dimmed">
                  .csv
                </Text>
              }
              rightSectionWidth={42}
              rightSectionPointerEvents="none"
              onChange={(e) => setNombre(e.currentTarget.value)}
            />
          )}
          {aviso}
          <Group justify="flex-end" gap="xs">
            <Button size="xs" variant="default" disabled={ocupado !== null} onClick={cerrar}>
              {disponibles.length ? 'Cancelar' : 'Cerrar'}
            </Button>
            {consulta?.tipo === 'exportar' &&
              (elegidas.length ? (
                <Button
                  size="xs"
                  component="a"
                  href={`/api/datos/exportar?${new URLSearchParams([...elegidas.map((s) => ['secciones', s]), ['nombre', nombre.trim()]]).toString()}`}
                  download
                  onClick={cerrar}
                >
                  Exportar ({peso(total)})
                </Button>
              ) : (
                <Button size="xs" disabled>
                  Exportar
                </Button>
              ))}
            {consulta?.tipo === 'importar' && disponibles.length > 0 && (
              <Button
                size="xs"
                loading={ocupado === 'importar'}
                disabled={!elegidas.length || hayCapaBloqueo}
                onClick={() =>
                  void conEspera('importar', async () => terminar(await importarDatos(consulta.contenido, elegidas, modoActivos)))
                }
              >
                Importar
              </Button>
            )}
          </Group>
        </Stack>
      </Modal>
    </Stack>
  );
}
