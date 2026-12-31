import { useEffect, useState } from 'react';
import { Alert, Button, Checkbox, FileButton, Group, Input, Modal, SegmentedControl, Stack, Text, TextInput } from '@mantine/core';
import {
  analizarImportacion,
  deshacerImportacion,
  importarDatos,
  obtenerEstadoGlobal,
  obtenerPartesExportables,
  obtenerPorDeshacer,
} from '../api/cliente';
import type { AnalisisImportacion, ModoActivos, ParteExportable, ParteImportable, PeriodoExportar, PorDeshacer, ResultadoImportacion } from '../api/tipos';
import { avisarPosicionesCambiadas } from '../basico/recargaSenales';
import { limpiarCondicionesVivas } from '../posiciones/condicionesVivas';
import { useHayCapaBloqueo } from '../util/useHayCapaBloqueo';
import { iniciarEsperaVelas } from '../velas/cargaVelas';
import { cuentaActual } from '../cuentas/cuentaActual';

/** Lo que se está eligiendo en el pop-up: qué exportar o qué traer de un archivo. */
type Consulta =
  | { tipo: 'exportar'; partes: ParteExportable[] }
  | { tipo: 'importar'; nombre: string; contenido: string; analisis: AnalisisImportacion };

const ANADIR: Record<'activos' | 'favoritos', ModoActivos> = { activos: 'anadir', favoritos: 'anadir' };

const CON_PERIODO: Record<string, string> = { senales: 'señales', notificaciones: 'notificaciones', ia: 'historial de la IA' };
/** «Señales, notificaciones e historial de la IA». */
const nombresDe = (ids: string[]) => {
  const n = ids.map((id) => CON_PERIODO[id] ?? id);
  const ultimo = n[n.length - 1];
  const texto = n.length > 1 ? `${n.slice(0, -1).join(', ')} ${/^h?i/.test(ultimo) ? 'e' : 'y'} ${ultimo}` : ultimo;
  return texto.charAt(0).toUpperCase() + texto.slice(1);
};

const usd = (n: number) => n.toLocaleString('en-US', { style: 'currency', currency: 'USD' });

const cuando = (iso: string) =>
  new Date(iso).toLocaleString('es', { timeZone: 'America/New_York', day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' });

function peso(bytes: number): string {
  if (bytes < 1024) return 'menos de 1 KB';
  const kb = bytes / 1024;
  return kb < 1024 ? `${Math.round(kb)} KB` : `${(kb / 1024).toFixed(1)} MB`;
}

/** El texto del archivo. La app lo exporta en UTF-8, pero Excel lo guarda a su manera (distinta en Windows y en Mac). */
async function leerTexto(f: File): Promise<string> {
  const bytes = new Uint8Array(await f.arrayBuffer());
  if (bytes[0] === 0xff && bytes[1] === 0xfe) return new TextDecoder('utf-16le').decode(bytes);
  try {
    return new TextDecoder('utf-8', { fatal: true }).decode(bytes);
  } catch {
    // La buena es la que deja más letras con acento bien escritas.
    const [windows, mac] = ['windows-1252', 'macintosh'].map((c) => new TextDecoder(c).decode(bytes));
    const acentos = (t: string) => t.match(/[áéíóúüñ¿¡]/gi)?.length ?? 0;
    return acentos(mac) > acentos(windows) ? mac : windows;
  }
}

/** 📦 Pasar información de la app a otra instancia con un CSV: al exportar y al importar se elige qué. */
export function SeccionDatos({ onImportado }: { onImportado: () => void }) {
  const hayCapaBloqueo = useHayCapaBloqueo();
  const [consulta, setConsulta] = useState<Consulta | null>(null);
  const [elegidas, setElegidas] = useState<string[]>([]);
  const [nombre, setNombre] = useState('');
  const [periodo, setPeriodo] = useState<PeriodoExportar>('todo');
  const [modos, setModos] = useState(ANADIR);
  const [sumarCapital, setSumarCapital] = useState(false);
  const [porDeshacer, setPorDeshacer] = useState<PorDeshacer | null>(null);
  const [confirmar, setConfirmar] = useState(false);
  const [ocupado, setOcupado] = useState<'exportar' | 'importar' | 'deshacer' | null>(null);
  const [feedback, setFeedback] = useState<{ color: string; texto: string } | null>(null);

  // La última importación se puede deshacer aunque se haya reiniciado la app.
  useEffect(() => {
    let vigente = true;
    obtenerPorDeshacer()
      .then((d) => vigente && setPorDeshacer(d))
      .catch(() => {});
    return () => {
      vigente = false;
    };
  }, []);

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
      // Siempre empieza en «Todo», para no dejar nada fuera sin querer.
      setPeriodo('todo');
      setConsulta({ tipo: 'exportar', partes });
    });

  const abrirArchivo = (f: File | null) => {
    if (!f) return;
    void conEspera('importar', async () => {
      const contenido = await leerTexto(f);
      if (!contenido.trim()) throw new Error('El archivo está vacío.');
      const analisis = await analizarImportacion(contenido);
      // Los activos y los favoritos empiezan en «Añadir»: si no falta ninguno, no vienen marcados.
      setModos(ANADIR);
      setSumarCapital(analisis.capital.sumar);
      setElegidas(analisis.secciones.filter((s) => s.propuesta).map((s) => s.id));
      setPorDeshacer(analisis.deshacer);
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
    setConfirmar(false);
    setPorDeshacer(r.deshacer);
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
  const medida = (p: ParteExportable) => p.periodos?.[periodo] ?? p;
  const conPeriodo = consulta?.tipo === 'exportar' ? consulta.partes.filter((p) => p.periodos && elegidas.includes(p.id)) : [];
  // Un favorito tiene que estar en el Radar: cuáles entran depende de si se traen también los activos.
  const detalleDe = (s: ParteImportable) => {
    if (!s.modos) return s.detalle;
    if (s.id === 'favoritos') return ((elegidas.includes('activos') && s.con_activos?.[modos.activos]) || s.modos)[modos.favoritos].detalle;
    const { detalle, sin_favoritos } = s.modos[modos.activos];
    return sin_favoritos && !elegidas.includes('favoritos') ? `${detalle} · ${sin_favoritos}` : detalle;
  };
  const opciones =
    consulta?.tipo === 'exportar'
      ? consulta.partes.map((p) => ({
          id: p.id,
          etiqueta: p.etiqueta,
          detalle: [medida(p).detalle, peso(medida(p).bytes)].filter(Boolean).join(' · '),
          disponible: true,
          conModos: false,
        }))
      : (consulta?.analisis.secciones ?? []).map((s) => ({
          ...s,
          detalle: detalleDe(s),
          disponible: s.cambia,
          conModos: Boolean(s.modos) && s.cambia,
        }));
  const cambiarModo = (id: string, modo: ModoActivos) => {
    setModos((prev) => ({ ...prev, [id]: modo }));
    // Elegir cómo traerlos es querer traerlos.
    setElegidas((prev) => (prev.includes(id) ? prev : [...prev, id]));
  };
  // El capital del archivo ya cuenta sus operaciones: o se pone ese o se suman las que entran, no las dos cosas.
  const elegir = (ids: string[]) => {
    if (ids.includes('capital') && !elegidas.includes('capital')) setSumarCapital(false);
    setElegidas(ids);
  };
  const elegirCapital = (sumar: boolean) => {
    setSumarCapital(sumar);
    setElegidas((prev) => prev.filter((id) => id !== 'capital'));
  };
  const conCierres =
    consulta?.tipo === 'importar'
      ? consulta.analisis.secciones.filter((s) => s.suma !== undefined && elegidas.includes(s.id))
      : [];
  const capitalActual = consulta?.tipo === 'importar' ? consulta.analisis.capital.actual : 0;
  const capitalFinal = capitalActual + conCierres.reduce((t, s) => t + (s.suma ?? 0), 0);
  // Un portafolio va con sus operaciones y se recalcula con ellas; sin ninguna, va como recién abierto.
  const conOperaciones =
    consulta && elegidas.includes('portafolios')
      ? (consulta.tipo === 'exportar' ? consulta.partes : consulta.analisis.secciones).filter((s) => s.enlazadas)
      : [];
  const sinIr = conOperaciones.filter((s) => !elegidas.includes(s.id));
  const comoNuevos = sinIr.length === conOperaciones.length;
  const partesArchivo: { id: string; cerrados?: number }[] = !consulta ? [] : consulta.tipo === 'exportar' ? consulta.partes : consulta.analisis.secciones;
  // Los cerrados llevan dentro sus operaciones: se dice si el Diario, donde se verían, no va.
  const nCerrados = elegidas.includes('portafolios') && !elegidas.includes('diario') ? (partesArchivo.find((s) => s.id === 'portafolios')?.cerrados ?? 0) : 0;
  const nSinIr = sinIr.reduce((t, s) => t + (s.enlazadas ?? 0), 0);
  const disponibles = opciones.filter((o) => o.disponible).map((o) => o.id);
  const total =
    consulta?.tipo === 'exportar'
      ? consulta.partes.filter((p) => elegidas.includes(p.id)).reduce((s, p) => s + medida(p).bytes, 0)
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
      {porDeshacer && (
        <Button size="xs" variant="default" disabled={ocupado !== null} onClick={() => setConfirmar(true)}>
          ↩️ Deshacer la importación del {cuando(porDeshacer.desde)}
        </Button>
      )}
      {!consulta && !confirmar && aviso}

      <Modal opened={confirmar && porDeshacer !== null} onClose={() => ocupado || setConfirmar(false)} title="↩️ ¿Deshacer la importación?" size="sm">
        <Stack gap="sm">
          <Text size="sm">
            Se quita lo que trajiste el {porDeshacer ? cuando(porDeshacer.desde) : ''} (hora de NY): {porDeshacer?.partes}. Lo que cambiaste
            después se queda.
          </Text>
          {aviso}
          <Group justify="flex-end" gap="xs">
            <Button size="xs" variant="default" disabled={ocupado !== null} onClick={() => setConfirmar(false)}>
              Cancelar
            </Button>
            <Button
              size="xs"
              loading={ocupado === 'deshacer'}
              disabled={hayCapaBloqueo}
              onClick={() => void conEspera('deshacer', async () => terminar(await deshacerImportacion()))}
            >
              Deshacer
            </Button>
          </Group>
        </Stack>
      </Modal>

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
          {consulta?.tipo === 'importar' && consulta.analisis.aviso && (
            <Text size="xs" c="orange">
              {consulta.analisis.aviso}
            </Text>
          )}
          {disponibles.length > 1 && (
            <Checkbox
              size="sm"
              label="Todo"
              checked={elegidas.length === disponibles.length}
              indeterminate={elegidas.length > 0 && elegidas.length < disponibles.length}
              disabled={ocupado !== null}
              onChange={() => elegir(elegidas.length === disponibles.length ? [] : disponibles)}
            />
          )}
          <Checkbox.Group value={elegidas} onChange={elegir}>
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
                      aria-label={o.id === 'favoritos' ? 'Qué hacer con tus favoritos' : 'Qué hacer con tus activos'}
                      data={[
                        { value: 'anadir', label: 'Añadir a los míos' },
                        { value: 'reemplazar', label: 'Reemplazar los míos' },
                      ]}
                      value={modos[o.id as keyof typeof modos]}
                      disabled={ocupado !== null}
                      onChange={(v) => cambiarModo(o.id, v as ModoActivos)}
                    />
                  )}
                  {o.id === 'portafolios' && nSinIr > 0 && (
                    <Text size="xs" c={comoNuevos ? 'dimmed' : 'orange'} mt={4} ml={32}>
                      {comoNuevos
                        ? 'Irán como nuevos, sin operaciones, ganancias ni capital. Para que vayan con su historia, marca '
                        : `⚠️ ${nSinIr === 1 ? '1 operación de estos portafolios no va incluida' : `${nSinIr} operaciones de estos portafolios no van incluidas`}: sus cuentas quedarán a medias. Para incluirlas, marca `}
                      {sinIr.map((s) => `«${s.etiqueta}»`).join(' y ')}.
                    </Text>
                  )}
                  {o.id === 'portafolios' && nCerrados > 0 && (
                    <Text size="xs" c="dimmed" mt={4} ml={32}>
                      🏁 {nCerrados === 1 ? 'El cerrado va cerrado' : `Los ${nCerrados} cerrados van cerrados`}, con sus operaciones, su resultado y su capital.
                    </Text>
                  )}
                  {o.id === conCierres.at(-1)?.id && (
                    <Stack gap={2} mt={6} ml={32} align="flex-start">
                      <SegmentedControl
                        size="xs"
                        aria-label="Qué hacer con tu capital"
                        data={[
                          { value: 'sumar', label: 'Sumar a mi capital' },
                          { value: 'no', label: 'No cambiar mi capital' },
                        ]}
                        value={elegidas.includes('capital') ? '' : sumarCapital ? 'sumar' : 'no'}
                        disabled={ocupado !== null}
                        onChange={(v) => elegirCapital(v === 'sumar')}
                      />
                      <Text size="xs" c="dimmed">
                        {elegidas.includes('capital')
                          ? 'Tu capital será el del archivo.'
                          : sumarCapital
                            ? `Tu capital pasa de ${usd(capitalActual)} a ${usd(capitalFinal)}.`
                            : `Tu capital se queda en ${usd(capitalActual)}.`}
                      </Text>
                    </Stack>
                  )}
                </div>
              ))}
            </Stack>
          </Checkbox.Group>
          {consulta?.tipo === 'importar' && !disponibles.length && (
            <Text size="sm">No hay nada nuevo que traer de este archivo.</Text>
          )}
          {conPeriodo.length > 0 && (
            <Input.Wrapper size="xs" label={`${nombresDe(conPeriodo.map((p) => p.id))}: ¿de cuándo?`}>
              <SegmentedControl
                fullWidth
                size="xs"
                aria-label="De cuándo"
                data={[
                  { value: 'todo', label: 'Todo' },
                  { value: '1a', label: 'Último año' },
                  { value: '3m', label: 'Últimos 3 meses' },
                ]}
                value={periodo}
                onChange={(v) => setPeriodo(v as PeriodoExportar)}
              />
            </Input.Wrapper>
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
                  href={`/api/datos/exportar?${new URLSearchParams([...elegidas.map((s) => ['secciones', s]), ...(conPeriodo.length && periodo !== 'todo' ? [['periodo', periodo]] : []), ['nombre', nombre.trim()], ['cuenta', cuentaActual()]]).toString()}`}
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
                  void conEspera('importar', async () => terminar(await importarDatos(consulta.contenido, elegidas, modos, sumarCapital)))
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
