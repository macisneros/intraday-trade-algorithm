import { Alert, Button, FileButton, Group, Image, Modal, NumberInput, Stack, Text, TextInput } from '@mantine/core';
import { useEffect, useRef, useState } from 'react';
import { ErrorApi, guardarAjustesIA, leerOrdenImagen, obtenerEstadoIA } from '../api/cliente';
import type { CondicionesCierre, DetallePosAbierta, EstadoIA, OrdenLeida } from '../api/tipos';
import { ahoraNy, apalancamientoPorDefecto } from '../util/pares';
import { CampoApalancamiento } from './CampoApalancamiento';
import { EditorCondicionesCierre } from './EditorCondicionesCierre';
import { validarCondicionesCierre } from './formato';
import { camposDeOrden, detalleOrden, dudasDeOrden, esLaMisma, faltaEn, horaDudosa, momentoNy, prepararImagen, resumenOrden } from './ordenImagen';

/** Lo que decidiste en los pop-ups. */
export interface DecisionesOrden {
  /** La posición abierta a la que se suma; sin ella, es una nueva. */
  promediar?: DetallePosAbierta;
  separada?: boolean;
  forzarRiesgo?: boolean;
  fueraMercado?: boolean;
  /** ⚡ Las de cierre, en una posición nueva. */
  condiciones?: CondicionesCierre;
  /** ⚖️ El de una posición nueva, leído en la imagen o puesto por ti. */
  apalancamiento?: number;
}

interface Pregunta {
  titulo: string;
  textos: string[];
  opciones: { valor: string; texto: string }[];
  /** Pide aquí los datos que no se ven en la imagen. */
  faltan?: OrdenLeida;
  sinCancelar?: boolean;
  /** ⚖️ ⚡ Pregunta por el apalancamiento y el cierre por condiciones de esa orden. */
  condicionesDe?: OrdenLeida;
}

interface Ultima {
  condiciones: CondicionesCierre;
  apalancamiento: number;
}
type Respuesta = string | OrdenLeida | Ultima | null;

/** ⚖️ El apalancamiento, que muchos brókers no ponen en la orden, y ⚡ el mismo editor del formulario: apagado, la posición se
 * registra sin condiciones. */
function PreguntaCondiciones({ inicial, orden, valorUsd, desaceleracionActiva, onListo, onCancelar }: {
  inicial: CondicionesCierre;
  orden: OrdenLeida;
  valorUsd: number;
  desaceleracionActiva: boolean;
  onListo: (r: Ultima) => void;
  onCancelar: () => void;
}) {
  const [c, setC] = useState(inicial);
  const errores = validarCondicionesCierre(c);
  const { ticker, direccion, precio, sl, apalancamiento: leido } = camposDeOrden(orden);
  const [apalancamiento, setApalancamiento] = useState(leido ?? apalancamientoPorDefecto(ticker));
  return (
    <Stack gap="sm">
      <CampoApalancamiento valor={apalancamiento} onChange={setApalancamiento} ticker={ticker} precio={precio ?? 0} sl={sl ?? 0} direccion={direccion} valorUsd={valorUsd} />
      <Text size="xs" c={leido ? 'dimmed' : 'orange'}>
        {leido ? 'Leído en la imagen.' : '⚠️ No sale en la imagen: si operaste con apalancamiento, ponlo aquí (20:1 es ×20).'}
      </Text>
      <EditorCondicionesCierre valor={c} onChange={setC} direccion={direccion} desaceleracionActiva={desaceleracionActiva} />
      <Group justify="flex-end" gap="xs">
        <Button variant="default" onClick={onCancelar}>
          Cancelar
        </Button>
        <Button disabled={errores.length > 0} onClick={() => onListo({ condiciones: c, apalancamiento })}>
          {c.activa ? 'Registrar con condiciones' : 'Registrar sin condiciones'}
        </Button>
      </Group>
    </Stack>
  );
}

/** Los datos que no se ven en la imagen, y solo esos. */
function DatosQueFaltan({ orden, onListo, onCancelar }: { orden: OrdenLeida; onListo: (o: OrdenLeida) => void; onCancelar: () => void }) {
  const [o, setO] = useState<OrdenLeida>({ ...orden, fecha: orden.fecha || ahoraNy()[0] });
  const falta = faltaEn(orden);
  const poner = (parcial: Partial<OrdenLeida>) => setO((previa) => ({ ...previa, ...parcial }));
  return (
    <Stack gap="xs">
      {falta.ticker ? <TextInput label="Activo" placeholder="Ej: NVDA" value={o.ticker} onChange={(e) => poner({ ticker: e.currentTarget.value.toUpperCase() })} data-autofocus /> : null}
      {falta.precio ? <NumberInput label="Precio de compra o venta" min={0} allowNegative={false} value={o.precio ?? ''} onChange={(v) => poner({ precio: Number(v) || null })} /> : null}
      {falta.cantidad ? <NumberInput label={o.unidad === 'lotes' ? 'Lotes' : 'Cantidad'} min={0} allowNegative={false} value={o.cantidad ?? ''} onChange={(v) => poner({ cantidad: Number(v) || null })} /> : null}
      {falta.fecha ? <TextInput type="date" label="Fecha" value={o.fecha} onChange={(e) => poner({ fecha: e.currentTarget.value })} /> : null}
      {falta.hora ? <TextInput type="time" label="Hora (NY)" value={o.hora} onChange={(e) => poner({ hora: e.currentTarget.value, zona: 'NY' })} /> : null}
      <Group justify="flex-end" gap="xs" mt="xs">
        <Button variant="default" onClick={onCancelar}>
          Cancelar
        </Button>
        <Button disabled={Object.values(faltaEn(o)).some(Boolean)} onClick={() => onListo(o)}>
          Continuar
        </Button>
      </Group>
    </Stack>
  );
}

/** 📷 La captura de la orden del bróker: la IA la lee al pulsar el botón y la posición se crea sin formulario. Lo que falte, lo
 * dudoso y las restricciones de siempre salen de una en una en un pop-up; al cancelar cualquiera no se registra nada. */
export function LectorOrden({ abiertas, ficticia, limiteDiario = '', condiciones, desaceleracionActiva, valorOrden, onRegistrar }: {
  abiertas: DetallePosAbierta[];
  ficticia: boolean;
  /** Por qué se alcanzó el límite diario; '' si no. */
  limiteDiario?: string;
  /** Con las que se abre la pregunta: tu plantilla por defecto. */
  condiciones: CondicionesCierre;
  desaceleracionActiva: boolean;
  /** Lo que vale la orden entera, en dólares. */
  valorOrden: (o: OrdenLeida) => number;
  /** Falla con el motivo si la app no la admite. */
  onRegistrar: (o: OrdenLeida, momento: [string, string], d: DecisionesOrden) => Promise<void>;
}) {
  const [estado, setEstado] = useState<EstadoIA | null>(null);
  const [archivo, setArchivo] = useState<Blob | null>(null);
  const [vista, setVista] = useState('');
  const [ocupado, setOcupado] = useState(false);
  const [error, setError] = useState('');
  // Ya leída y pagada: si cancelas un pop-up, se puede registrar sin volver a leerla.
  const [leidas, setLeidas] = useState<OrdenLeida[]>([]);
  const [pregunta, setPregunta] = useState<Pregunta | null>(null);
  const responder = useRef<(r: Respuesta) => void>(() => undefined);
  // Si cambias de imagen o cierras el formulario a medias, lo que estaba en marcha ya no vale.
  const turno = useRef(0);

  useEffect(() => {
    let vivo = true;
    obtenerEstadoIA()
      .then((e) => vivo && setEstado(e))
      .catch(() => undefined); // Al leer ya dirá lo que pasa.
    return () => {
      vivo = false;
      turno.current += 1;
    };
  }, []);

  useEffect(() => {
    if (!archivo) return;
    const url = URL.createObjectURL(archivo);
    setVista(url);
    return () => URL.revokeObjectURL(url);
  }, [archivo]);

  const poner = (f: Blob | null | undefined) => {
    if (!f) return;
    turno.current += 1;
    setOcupado(false);
    setPregunta(null);
    setLeidas([]);
    const esImagen = f.type.startsWith('image/');
    setError(esImagen ? '' : 'Eso no es una imagen.');
    setArchivo(esImagen ? f : null);
  };
  const ponerRef = useRef(poner);
  ponerRef.current = poner;

  useEffect(() => {
    const alPegar = (e: ClipboardEvent) => {
      const f = [...(e.clipboardData?.files ?? [])].find((x) => x.type.startsWith('image/'));
      if (!f) return;
      e.preventDefault();
      ponerRef.current(f);
    };
    window.addEventListener('paste', alPegar);
    return () => window.removeEventListener('paste', alPegar);
  }, []);

  /** Abre el pop-up y espera tu respuesta; null si cancelas. */
  const preguntar = (p: Pregunta) =>
    new Promise<Respuesta>((resolver) => {
      responder.current = (r) => {
        setPregunta(null);
        resolver(r);
      };
      setPregunta(p);
    });
  const confirmar = async (titulo: string, textos: string[], texto = 'Registrar igualmente') =>
    (await preguntar({ titulo, textos, opciones: [{ valor: 'si', texto }] })) === 'si';

  const registrar = async () => {
    if (!archivo) return;
    const mio = ++turno.current;
    const vale = () => mio === turno.current;
    setOcupado(true);
    setError('');
    try {
      let lista = leidas;
      if (!lista.length) {
        const lista_ = await prepararImagen(archivo).catch(() => {
          throw new Error('No se pudo abrir la imagen: prueba con una captura en PNG o JPG.');
        });
        if (!vale()) return;
        lista = await leerOrdenImagen(lista_.imagen, lista_.tipo);
        if (!vale()) return;
        if (!lista.length) throw new Error('No se ve ninguna orden en la imagen.');
        setLeidas(lista);
      }

      let o = lista[0];
      if (lista.length > 1) {
        const r = await preguntar({ titulo: `Se ven ${lista.length} órdenes: ¿cuál registro?`, textos: [], opciones: lista.map((x, i) => ({ valor: String(i), texto: resumenOrden(x) })) });
        if (r === null || !vale()) return;
        o = lista[Number(r)];
      }
      if (Object.values(faltaEn(o)).some(Boolean)) {
        const r = await preguntar({ titulo: 'Faltan datos que no se ven en la imagen', textos: [resumenOrden(o)], opciones: [], faltan: o });
        if (r === null || !vale()) return;
        o = r as OrdenLeida;
      }
      if (o.lado === 'no_se_ve') {
        const r = await preguntar({ titulo: '¿Es una compra o una venta?', textos: [resumenOrden(o)], opciones: [{ valor: 'compra', texto: 'Compra (LONG)' }, { valor: 'venta', texto: 'Venta (SHORT)' }] });
        if (r === null || !vale()) return;
        o = { ...o, lado: r === 'venta' ? 'venta' : 'compra' };
      }
      if (horaDudosa(o)) {
        const r = await preguntar({ titulo: `¿De dónde es la hora de la imagen (${o.hora})?`, textos: [resumenOrden(o)], opciones: [{ valor: 'local', texto: 'De este equipo' }, { valor: 'NY', texto: 'De Nueva York' }] });
        if (r === null || !vale()) return;
        if (r === 'NY') o = { ...o, zona: 'NY' };
      }
      const momento = momentoNy(o, 'local');
      const resumen = `${resumenOrden(o, momento)}${ficticia ? ' · ficticia' : ''}`;

      const suyas = abiertas.filter((a) => a.ficticia === ficticia && a.ticker === camposDeOrden(o).ticker);
      const dudas = dudasDeOrden(o, suyas);
      if (dudas.length && (!(await confirmar('Revisa esta orden antes de registrarla', [resumen, ...dudas])) || !vale())) return;

      const d: DecisionesOrden = {};
      const iguales = suyas.filter((a) => a.direccion === camposDeOrden(o).direccion);
      if (iguales.length) {
        const r = await preguntar({
          titulo: `Ya tienes ${iguales[0].ticker} abierta`,
          textos: [
            resumen,
            detalleOrden(o),
            ...(iguales.some((a) => esLaMisma(o, a)) ? ['⚠️ Una tiene la misma cantidad y el mismo precio: puede ser esta misma orden, ya registrada.'] : []),
            'Si la sumas, la posición conserva su Stop, su objetivo y sus condiciones.',
          ],
          opciones: [{ valor: 'separada', texto: 'Registrar como posición separada' }, ...iguales.map((a) => ({ valor: a.id, texto: `Sumar a: ${a.etiqueta_selector}` }))],
        });
        if (r === null || !vale()) return;
        d.promediar = iguales.find((a) => a.id === r);
      }
      d.separada = suyas.length > 0 && !d.promediar;
      if (limiteDiario && !ficticia && (!(await confirmar('🛑 Alcanzaste tu límite diario', [resumen, limiteDiario])) || !vale())) return;
      if (!d.promediar) {
        const r = await preguntar({ titulo: 'Comprueba los datos, el apalancamiento y si se cierra por condiciones', textos: [resumen, detalleOrden(o)], opciones: [], condicionesDe: o });
        if (r === null || !vale()) return;
        Object.assign(d, r as Ultima);
      }

      // Las que comprueba la app al registrar: se confirma cada una y se vuelve a intentar.
      for (;;) {
        try {
          await onRegistrar(o, momento, d);
          return;
        } catch (e) {
          if (!vale()) return;
          const motivo = e instanceof ErrorApi ? e.motivo : '';
          const texto = e instanceof Error ? e.message : 'No se pudo registrar la posición.';
          if (motivo === 'riesgo' && !d.forzarRiesgo) {
            if (!(await confirmar('💼 Supera tu Gestión de Riesgo', [resumen, texto])) || !vale()) return;
            d.forzarRiesgo = true;
          } else if (motivo === 'fuera_mercado' && !d.fueraMercado) {
            if (!(await confirmar('🕒 Operación fuera de mercado', [resumen, texto])) || !vale()) return;
            d.fueraMercado = true;
          } else {
            await preguntar({ titulo: 'No se pudo registrar', textos: [resumen, texto], opciones: [{ valor: 'ok', texto: 'Entendido' }], sinCancelar: true });
            return;
          }
        }
      }
    } catch (e) {
      if (vale()) setError(e instanceof Error ? e.message : 'No se pudo leer la imagen.');
    } finally {
      if (vale()) setOcupado(false);
    }
  };

  const sinClave = estado?.cuenta === 'ninguna' || estado?.cuenta === 'danada';
  const apagada = Boolean(estado && !estado.activada);

  return (
    <Stack
      gap="xs"
      p="sm"
      style={{ border: '1px dashed var(--mantine-color-default-border)', borderRadius: 8 }}
      onDragOver={(e) => e.preventDefault()}
      onDrop={(e) => {
        e.preventDefault();
        poner(e.dataTransfer.files[0]);
      }}
    >
      <Group gap="sm">
        <FileButton onChange={poner} accept="image/*" inputProps={{ 'aria-label': 'Imagen de la orden' }}>
          {(props) => (
            <Button size="xs" variant="default" {...props}>
              📷 {archivo ? 'Cambiar imagen' : 'Elegir imagen'}
            </Button>
          )}
        </FileButton>
        <Text size="xs" c="dimmed">
          También puedes pegarla (Ctrl+V o ⌘V) o arrastrarla aquí.
        </Text>
      </Group>
      {archivo && vista ? <Image src={vista} alt="Tu orden" mah={320} fit="contain" radius="sm" /> : null}
      {sinClave ? (
        <Alert color="orange" variant="light" py={6}>
          Para leerla falta tu clave de Claude: ponla en la pestaña «IA» del borde derecho, en ⚙️.
        </Alert>
      ) : apagada ? (
        <Group gap="sm">
          <Text size="xs">La IA está apagada, y es la que lee la imagen.</Text>
          <Button
            size="compact-xs"
            variant="light"
            onClick={() =>
              void guardarAjustesIA({ activada: true })
                .then(setEstado)
                .catch((e: unknown) => setError(e instanceof Error ? e.message : 'No se pudo activar.'))
            }
          >
            Activar la IA
          </Button>
        </Group>
      ) : null}
      {archivo ? (
        <>
          <Button loading={ocupado} disabled={sinClave || apagada} onClick={() => void registrar()}>
            {ficticia ? '🧪 Registrar posición FICTICIA' : '📌 Registrar posición'}
          </Button>
          <Text size="xs" c="dimmed">
            {leidas.length
              ? 'La imagen ya está leída: registrarla ahora no cuesta nada.'
              : 'Se envía la imagen a Claude (Haiku 5.5) y cuesta menos de $0.01 de tu cuenta. Recorta antes lo que no quieras enviar, como tu número de cuenta. La app no guarda la imagen.'}
          </Text>
        </>
      ) : null}
      {error ? (
        <Text size="xs" c="red">
          {error}
        </Text>
      ) : null}

      {/* Por debajo de las listas desplegables (300). Escape cierra el formulario entero, que también cancela: con dos ventanas, las dos lo oirían. */}
      <Modal opened={pregunta !== null} onClose={() => responder.current(null)} closeOnEscape={false} title={<Text fw={700}>{pregunta?.titulo}</Text>} zIndex={250} size={pregunta?.condicionesDe ? 'xl' : 'md'} centered>
        {pregunta ? (
          <Stack gap="sm">
            {pregunta.textos.map((t, i) => (
              <Text key={t} size="sm" fw={i === 0 ? 600 : undefined}>
                {t}
              </Text>
            ))}
            {pregunta.faltan ? (
              <DatosQueFaltan orden={pregunta.faltan} onListo={(o) => responder.current(o)} onCancelar={() => responder.current(null)} />
            ) : pregunta.condicionesDe ? (
              <PreguntaCondiciones
                inicial={condiciones}
                orden={pregunta.condicionesDe}
                valorUsd={valorOrden(pregunta.condicionesDe)}
                desaceleracionActiva={desaceleracionActiva}
                onListo={(r) => responder.current(r)}
                onCancelar={() => responder.current(null)}
              />
            ) : (
              <Stack gap="xs">
                {pregunta.opciones.map((x) => (
                  <Button key={x.valor} variant="light" h="auto" py={8} styles={{ label: { whiteSpace: 'normal' } }} onClick={() => responder.current(x.valor)}>
                    {x.texto}
                  </Button>
                ))}
                {pregunta.sinCancelar ? null : (
                  <Button variant="default" onClick={() => responder.current(null)}>
                    Cancelar
                  </Button>
                )}
              </Stack>
            )}
          </Stack>
        ) : null}
      </Modal>
    </Stack>
  );
}
