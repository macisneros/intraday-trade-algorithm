import { useEffect, useState, type ReactNode } from 'react';
import {
  ActionIcon,
  Alert,
  Button,
  Checkbox,
  Divider,
  Group,
  Loader,
  MultiSelect,
  NumberInput,
  PasswordInput,
  Radio,
  SegmentedControl,
  Stack,
  Text,
  Tooltip,
} from '@mantine/core';
import { ErrorApi, cambiarTemaNtfy } from '../api/cliente';
import type { NotificacionesAjustesResponse } from '../api/tipos';
import { BotonCargarCache } from '../cache/TickerCache';
import { usePrecargarCache } from '../cache/useTickerCache';
import { reproducirTono } from '../notificaciones/sonidos';
import { MARCOS, type Valores } from './campos';

interface Props {
  marco: string;
  onMarco: (m: string) => void;
  marcosConCambios: string[];
  generales: Valores;
  onCambioGeneral: (parcial: Valores) => void;
  valoresMarco: Valores;
  onCambioMarco: (parcial: Valores) => void;
  meta: NotificacionesAjustesResponse | null;
  errores: Record<string, string>;
  cargando: boolean;
}

const ALCANCES_AVISO = ['General', 'Solo favoritos', 'Activos específicos'] as const;
const TIPOS_SENAL = ['Ambas', 'Solo COMPRA', 'Solo VENTA'] as const;
const DIRECCIONES_MOV = [
  { value: 'Ambas', label: 'Ambas' },
  { value: 'Solo subidas', label: 'Solo subidas 📈' },
  { value: 'Solo caídas', label: 'Solo caídas 📉' },
] as const;
const ALCANCES_MOV = ['Todos', 'Solo favoritos', 'Activos específicos'] as const;
const PCT_DEFECTO: Record<string, number> = {
  '5m': 1,
  '15m': 2,
  '1h': 3,
  '4h': 4,
  '1D': 5,
  '1W': 8,
};

function Ayuda({ texto, children }: { texto: string; children: ReactNode }) {
  return (
    <Tooltip label={texto} multiline w={300} withArrow openDelay={400} position="right">
      <div>{children}</div>
    </Tooltip>
  );
}

function AlcanceAviso({
  prefijo,
  etiquetaAria,
  alcance,
  tickers,
  tipo,
  conTipo,
  opcionesActivos,
  activosVivos,
  deshabilitado,
  onAlcance,
  onTickers,
  onTipo,
}: {
  prefijo: string;
  etiquetaAria: string;
  alcance: string;
  tickers: string[];
  tipo?: string;
  conTipo: boolean;
  opcionesActivos: string[];
  activosVivos?: string[];
  deshabilitado: boolean;
  onAlcance: (v: string) => void;
  onTickers: (v: string[]) => void;
  onTipo?: (v: string) => void;
}) {
  const opciones = Array.from(new Set([...opcionesActivos, ...tickers]));
  const fuera = activosVivos ? tickers.filter((t) => !activosVivos.includes(t)) : [];

  usePrecargarCache(`ntfy_${prefijo}`, {
    opciones,
    disabled: deshabilitado || alcance !== 'Activos específicos',
    onAplicar: onTickers,
  });

  return (
    <Stack gap={6} pl="xs" style={{ borderLeft: '2px solid rgba(250, 250, 250, 0.12)' }}>
      <Radio.Group
        label={`Enviar notificaciones a (${etiquetaAria}):`}
        value={alcance}
        onChange={onAlcance}
        size="xs"
        name={`ntfy_alc_${prefijo}`}
      >
        <Stack gap={4} mt={4}>
          {ALCANCES_AVISO.map((op) => (
            <Radio key={op} value={op} label={op} size="xs" disabled={deshabilitado} />
          ))}
        </Stack>
      </Radio.Group>
      {alcance === 'Activos específicos' && (
        <>
          <Group gap={6} align="flex-end" wrap="nowrap">
            <MultiSelect
              label={`Activos (${etiquetaAria}):`}
              data={opciones}
              value={tickers}
              onChange={onTickers}
              searchable
              disabled={deshabilitado}
              size="xs"
              placeholder="Elige activos…"
              style={{ flex: 1 }}
            />
            <BotonCargarCache
              opciones={opciones}
              disabled={deshabilitado}
              onCargar={onTickers}
              ariaLabel={`Cargar activos de ${etiquetaAria} desde caché`}
            />
          </Group>
          {tickers.length === 0 ? (
            <Text size="xs" c="dimmed">
              ⚠️ Elige al menos un activo para recibir estos avisos.
            </Text>
          ) : fuera.length > 0 ? (
            <Text size="xs" c="yellow">
              ⚠️ Sin datos en vivo: {fuera.join(', ')}. Agrégalos a 📡 Activos en Radar para recibir avisos.
            </Text>
          ) : null}
        </>
      )}
      {conTipo && onTipo && (
        <Radio.Group
          label={`Tipo de señal a notificar (${etiquetaAria}):`}
          value={tipo ?? 'Ambas'}
          onChange={onTipo}
          size="xs"
          name={`ntfy_tipo_${prefijo}`}
        >
          <Group gap="sm" mt={4}>
            {TIPOS_SENAL.map((op) => (
              <Radio key={op} value={op} label={op} size="xs" disabled={deshabilitado} />
            ))}
          </Group>
        </Radio.Group>
      )}
    </Stack>
  );
}

export function SeccionNotificaciones({
  marco,
  onMarco,
  marcosConCambios,
  generales: g,
  onCambioGeneral,
  valoresMarco: m,
  onCambioMarco,
  meta,
  errores,
  cargando,
}: Props) {
  const [avisoDuplicado, setAvisoDuplicado] = useState<string>('');

  const ntfyActivo = Boolean(g.ntfy_activo ?? true);
  const movilOn = Boolean(g.ntfy_movil_senales ?? true);
  const navOn = Boolean(g.browser_notif_senales ?? false);
  const sonidoNavOn = Boolean(g.browser_sonido_senales ?? true);
  const vigilados = (g.ntfy_marcos_vigilados as string[] | undefined) ?? [];
  const marcoVigilado = vigilados.includes(marco);
  const deshabSenales = !ntfyActivo;
  const deshabMarco = deshabSenales || !marcoVigilado;

  const desacActiva = Boolean(g.ntfy_alertar_desaceleracion ?? true);
  const divergActiva = Boolean(g.ntfy_aviso_divergencia ?? false);
  const posActiva = Boolean(g.ntfy_alertar_posiciones ?? true);
  const desacDet = meta ? meta.deteccion_desaceleracion_activa : true;
  const divergDet = meta ? meta.deteccion_divergencia_activa : true;

  const disponibles = meta?.tickers_disponibles ?? [];
  const radar = meta?.tickers_radar ?? [];
  const tickersPos = meta?.tickers_posiciones ?? [];
  const favoritos = meta?.favoritos ?? [];
  const temaConfigurado = meta?.ntfy_tema_configurado ?? false;
  const sinAjustes = (meta?.marcos_sin_ajustes ?? []).filter((x) => vigilados.includes(x));

  const alertarSenales = Boolean(m.ntfy_alertar_senales ?? true);
  const deshabAlcance = deshabMarco || !alertarSenales;
  const alcanceSenal = String(m.ntfy_alcance ?? 'General');
  const tipoSenal = String(m.ntfy_tipo_senal ?? 'Ambas');
  const reglas = (m.ntfy_reglas_tickers as Record<string, string> | undefined) ?? {};
  const soloCompra = Object.entries(reglas)
    .filter(([, r]) => r === 'Solo COMPRA')
    .map(([tk]) => tk);
  const soloVenta = Object.entries(reglas)
    .filter(([, r]) => r === 'Solo VENTA')
    .map(([tk]) => tk);
  const ambas = Object.entries(reglas)
    .filter(([, r]) => r === 'Ambas')
    .map(([tk]) => tk);

  const actualizarCaja = (caja: 'Solo COMPRA' | 'Solo VENTA' | 'Ambas', seleccion: string[]) => {
    const otros = new Set(
      Object.entries(reglas)
        .filter(([, r]) => r !== caja)
        .map(([tk]) => tk),
    );
    const bloqueados = seleccion.filter((tk) => otros.has(tk));
    const aceptados = seleccion.filter((tk) => !otros.has(tk));
    const nuevasReglas: Record<string, string> = {};
    for (const [tk, r] of Object.entries(reglas)) {
      if (r !== caja) nuevasReglas[tk] = r;
    }
    for (const tk of aceptados) {
      nuevasReglas[tk] = caja;
    }
    setAvisoDuplicado(
      bloqueados.length > 0
        ? `⚠️ Ya asignado en otra caja: ${bloqueados.join(', ')}. Quítalo primero de la otra caja para moverlo.`
        : '',
    );
    onCambioMarco({
      ntfy_reglas_tickers: nuevasReglas,
      ntfy_tickers_especificos: Object.keys(nuevasReglas),
    });
  };

  const movPctMap = (g.ntfy_mov_pct as Record<string, number> | undefined) ?? {};
  const movPctActual = Number(movPctMap[marco] ?? PCT_DEFECTO[marco] ?? 2);
  const movActivo = Boolean(m.ntfy_mov_activo ?? false);
  const movDir = String(m.ntfy_mov_direccion ?? 'Ambas');
  const movAlc = String(m.ntfy_mov_alcance ?? 'Todos');
  const movTickers = (m.ntfy_mov_tickers as string[] | undefined) ?? [];
  const opcionesMov = Array.from(new Set([...disponibles, ...movTickers]));
  const movFuera = movTickers.filter((t) => !radar.includes(t));

  usePrecargarCache(`ntfy_ambas_${marco}`, {
    opciones: disponibles,
    disabled: deshabAlcance || alcanceSenal !== 'Activos específicos',
    onAplicar: (tks) => actualizarCaja('Ambas', tks),
  });
  usePrecargarCache(`ntfy_mov_${marco}`, {
    opciones: opcionesMov,
    disabled: deshabMarco || !movActivo || movAlc !== 'Activos específicos',
    onAplicar: (tks) => onCambioMarco({ ntfy_mov_tickers: tks }),
  });

  if (cargando && !meta) return <Loader size="sm" />;

  const posAlcance = String(g.ntfy_pos_alcance ?? 'General');
  const posTickers = (g.ntfy_pos_tickers as string[] | undefined) ?? [];
  const posSinAviso =
    posActiva && posAlcance !== 'General'
      ? tickersPos.filter((t) => !(posAlcance === 'Solo favoritos' ? favoritos : posTickers).includes(t))
      : [];

  return (
    <Stack gap="xs">
      <Ayuda texto="Envía notificaciones cuando un activo pasa a COMPRA o VENTA, desaceleración, divergencia, movimientos fuertes o eventos de posición.">
        <Checkbox
          label="Activar notificaciones"
          checked={ntfyActivo}
          onChange={(e) => onCambioGeneral({ ntfy_activo: e.currentTarget.checked })}
        />
      </Ayuda>

      <Checkbox
        label="📱 Notificar en la app móvil"
        checked={movilOn}
        disabled={deshabSenales}
        onChange={(e) => onCambioGeneral({ ntfy_movil_senales: e.currentTarget.checked })}
      />
      <Group justify="space-between" align="center" wrap="nowrap">
        <Checkbox
          label="🌐 Notificar en el navegador"
          checked={navOn}
          disabled={deshabSenales}
          onChange={(e) => onCambioGeneral({ browser_notif_senales: e.currentTarget.checked })}
        />
        <Button
          size="compact-xs"
          variant="subtle"
          disabled={deshabSenales || !navOn}
          onClick={() => {
            reproducirTono('test');
            window.dispatchEvent(new CustomEvent('warren:toast-prueba'));
          }}
          aria-label="Probar aviso en navegador"
        >
          🔔 Probar
        </Button>
      </Group>
      {navOn && (
        <Checkbox
          label="🔊 Reproducir sonido en señales"
          checked={sonidoNavOn}
          disabled={deshabSenales}
          ml="md"
          size="xs"
          onChange={(e) => onCambioGeneral({ browser_sonido_senales: e.currentTarget.checked })}
        />
      )}
      {ntfyActivo && !movilOn && !navOn && (
        <Text size="xs" c="dimmed">
          ℹ️ Activa al menos un canal (app móvil o navegador) para recibir notificaciones.
        </Text>
      )}

      <Divider />
      <MultiSelect
        label="⏱️ Marcos vigilados:"
        description="Se avisan las señales de estos marcos, cada uno con sus propios ajustes y activos."
        data={[...MARCOS]}
        value={vigilados}
        onChange={(v) =>
          onCambioGeneral({ ntfy_marcos_vigilados: MARCOS.filter((mk) => v.includes(mk)) })
        }
        disabled={deshabSenales}
        placeholder="Ningún marco"
        error={errores.ntfy_marcos_vigilados}
      />
      {!deshabSenales && vigilados.length === 0 && (
        <Text size="xs" c="dimmed">
          ℹ️ Sin marcos vigilados no se avisan señales.
        </Text>
      )}
      {!deshabSenales && sinAjustes.length > 0 && (
        <Text size="xs" c="yellow">
          ⚠️ Guarda una vez los ajustes de {sinAjustes.join(', ')} para que el motor los vigile.
        </Text>
      )}

      <Divider label="Ajustes propios de cada marco" labelPosition="left" />
      <SegmentedControl
        size="xs"
        value={marco}
        onChange={onMarco}
        data={MARCOS.map((mk) => ({
          value: mk,
          label: marcosConCambios.includes(mk) ? `${mk} •` : mk,
        }))}
        aria-label="Marco de las notificaciones"
      />
      {cargando && <Loader size="xs" />}
      {!deshabSenales && !marcoVigilado && (
        <Button
          size="xs"
          variant="light"
          fullWidth
          onClick={() =>
            onCambioGeneral({
              ntfy_marcos_vigilados: MARCOS.filter((mk) => vigilados.includes(mk) || mk === marco),
            })
          }
        >
          ➕ Vigilar {marco}
        </Button>
      )}
      <Text size="xs" c="dimmed">
        Lo que se avisa en <b>{marco}</b> (señales, movimientos fuertes y sus activos) se elige abajo
        {marcoVigilado ? '.' : ' (no vigilado: agrégalo para editarlo).'}
      </Text>

      <Divider />
      <Ayuda
        texto={
          desacDet
            ? 'Envía alertas cuando una señal activa entra en COMPRA/VENTA DESACELERANDO o sufre un quiebre brusco directo a NEUTRAL.'
            : "Activa primero 'Activar estado intermedio DESACELERANDO' en 🔧 Ajustes Avanzados para habilitar estas alertas."
        }
      >
        <Checkbox
          label="Alertar desaceleración y quiebres de salida"
          checked={desacActiva}
          disabled={deshabSenales || !desacDet}
          onChange={(e) => onCambioGeneral({ ntfy_alertar_desaceleracion: e.currentTarget.checked })}
        />
      </Ayuda>
      {desacActiva && desacDet && (
        <AlcanceAviso
          prefijo={`desac_${marco}`}
          etiquetaAria="desaceleración"
          alcance={String(m.ntfy_desac_alcance ?? 'General')}
          tickers={(m.ntfy_desac_tickers as string[] | undefined) ?? []}
          tipo={String(m.ntfy_desac_tipo ?? 'Ambas')}
          conTipo
          opcionesActivos={disponibles}
          activosVivos={radar}
          deshabilitado={deshabMarco}
          onAlcance={(v) => onCambioMarco({ ntfy_desac_alcance: v })}
          onTickers={(v) => onCambioMarco({ ntfy_desac_tickers: v })}
          onTipo={(v) => onCambioMarco({ ntfy_desac_tipo: v })}
        />
      )}

      {marco === '5m' && (
        <>
          <Ayuda
            texto={
              divergDet
                ? 'Avisa cuando aparece una posible divergencia en nivel (solo 5m, una por episodio).'
                : "Activa primero 'Detectar posible divergencia (giro, 5m)' en 🔧 Ajustes Avanzados."
            }
          >
            <Checkbox
              label="🔀 Alertar posible divergencia (5m)"
              checked={divergActiva}
              disabled={deshabSenales || !divergDet}
              onChange={(e) => onCambioGeneral({ ntfy_aviso_divergencia: e.currentTarget.checked })}
            />
          </Ayuda>
          {divergActiva && divergDet && (
            <AlcanceAviso
              prefijo="diverg_5m"
              etiquetaAria="divergencia"
              alcance={String(m.ntfy_diverg_alcance ?? 'General')}
              tickers={(m.ntfy_diverg_tickers as string[] | undefined) ?? []}
              tipo={String(m.ntfy_diverg_tipo ?? 'Ambas')}
              conTipo
              opcionesActivos={disponibles}
              activosVivos={radar}
              deshabilitado={deshabMarco}
              onAlcance={(v) => onCambioMarco({ ntfy_diverg_alcance: v })}
              onTickers={(v) => onCambioMarco({ ntfy_diverg_tickers: v })}
              onTipo={(v) => onCambioMarco({ ntfy_diverg_tipo: v })}
            />
          )}
        </>
      )}

      <Checkbox
        label="Alertar SL, TP, +1R y desaceleración en posiciones"
        checked={posActiva}
        disabled={deshabSenales}
        onChange={(e) => onCambioGeneral({ ntfy_alertar_posiciones: e.currentTarget.checked })}
      />
      {posActiva && (
        <>
          <AlcanceAviso
            prefijo="pos"
            etiquetaAria="posiciones"
            alcance={posAlcance}
            tickers={posTickers}
            conTipo={false}
            opcionesActivos={Array.from(new Set([...tickersPos, ...disponibles]))}
            deshabilitado={deshabSenales}
            onAlcance={(v) => onCambioGeneral({ ntfy_pos_alcance: v })}
            onTickers={(v) => onCambioGeneral({ ntfy_pos_tickers: v })}
          />
          {posSinAviso.length > 0 && (
            <Text size="xs" c="yellow">
              ⚠️ Tienes posiciones abiertas sin avisos de SL/TP: {posSinAviso.join(', ')}.
            </Text>
          )}
        </>
      )}

      <Divider />
      <Checkbox
        label={`Alertar señales de COMPRA y VENTA en ${marco}`}
        checked={alertarSenales}
        disabled={deshabMarco}
        onChange={(e) => onCambioMarco({ ntfy_alertar_senales: e.currentTarget.checked })}
      />
      <Radio.Group
        label={`Enviar notificaciones a (${marco}):`}
        value={alcanceSenal}
        onChange={(v) => onCambioMarco({ ntfy_alcance: v })}
        size="xs"
        name={`ntfy_alc_senal_${marco}`}
      >
        <Stack gap={4} mt={4}>
          {ALCANCES_AVISO.map((op) => (
            <Radio key={op} value={op} label={op} size="xs" disabled={deshabAlcance} />
          ))}
        </Stack>
      </Radio.Group>

      {alcanceSenal === 'Activos específicos' ? (
        <Stack gap={6}>
          <Group gap={6} align="flex-end" wrap="nowrap">
            <MultiSelect
              label="Solo COMPRA:"
              data={Array.from(new Set([...disponibles, ...soloCompra]))}
              value={soloCompra}
              onChange={(v) => actualizarCaja('Solo COMPRA', v)}
              searchable
              size="xs"
              disabled={deshabAlcance}
              style={{ flex: 1 }}
            />
            <BotonCargarCache
              opciones={disponibles}
              disabled={deshabAlcance}
              onCargar={(tks) => actualizarCaja('Solo COMPRA', tks)}
              ariaLabel="Cargar Solo COMPRA desde caché"
            />
          </Group>
          <Group gap={6} align="flex-end" wrap="nowrap">
            <MultiSelect
              label="Solo VENTA:"
              data={Array.from(new Set([...disponibles, ...soloVenta]))}
              value={soloVenta}
              onChange={(v) => actualizarCaja('Solo VENTA', v)}
              searchable
              size="xs"
              disabled={deshabAlcance}
              style={{ flex: 1 }}
            />
            <BotonCargarCache
              opciones={disponibles}
              disabled={deshabAlcance}
              onCargar={(tks) => actualizarCaja('Solo VENTA', tks)}
              ariaLabel="Cargar Solo VENTA desde caché"
            />
          </Group>
          <Group gap={6} align="flex-end" wrap="nowrap">
            <MultiSelect
              label="Ambas:"
              data={Array.from(new Set([...disponibles, ...ambas]))}
              value={ambas}
              onChange={(v) => actualizarCaja('Ambas', v)}
              searchable
              size="xs"
              disabled={deshabAlcance}
              style={{ flex: 1 }}
            />
            <BotonCargarCache
              opciones={disponibles}
              disabled={deshabAlcance}
              onCargar={(tks) => actualizarCaja('Ambas', tks)}
              ariaLabel="Cargar Ambas desde caché"
            />
          </Group>
          {avisoDuplicado && (
            <Alert color="yellow" variant="light" p="xs">
              <Text size="xs">{avisoDuplicado}</Text>
            </Alert>
          )}
        </Stack>
      ) : (
        <Radio.Group
          label={`Tipo de señal a notificar (${marco}):`}
          value={tipoSenal}
          onChange={(v) => onCambioMarco({ ntfy_tipo_senal: v })}
          size="xs"
          name={`ntfy_tipo_senal_${marco}`}
        >
          <Group gap="sm" mt={4}>
            {TIPOS_SENAL.map((op) => (
              <Radio key={op} value={op} label={op} size="xs" disabled={deshabAlcance} />
            ))}
          </Group>
        </Radio.Group>
      )}

      <Divider />
      <Checkbox
        label={`⚡ Alertar movimientos fuertes de precio en ${marco}`}
        checked={movActivo}
        disabled={deshabMarco}
        onChange={(e) => onCambioMarco({ ntfy_mov_activo: e.currentTarget.checked })}
      />
      {movActivo && (
        <Stack gap={6} pl="xs" style={{ borderLeft: '2px solid rgba(250, 250, 250, 0.12)' }}>
          <Radio.Group
            label="Dirección:"
            value={movDir}
            onChange={(v) => onCambioMarco({ ntfy_mov_direccion: v })}
            size="xs"
            name={`ntfy_mov_dir_${marco}`}
          >
            <Stack gap={4} mt={4}>
              {DIRECCIONES_MOV.map((d) => (
                <Radio key={d.value} value={d.value} label={d.label} size="xs" disabled={deshabMarco} />
              ))}
            </Stack>
          </Radio.Group>
          <NumberInput
            label={`Movimiento mínimo en ${marco} (%):`}
            min={1}
            step={0.5}
            decimalScale={1}
            fixedDecimalScale
            disabled={deshabMarco}
            value={movPctActual}
            onChange={(v) => {
              const n = Number(v);
              if (Number.isFinite(n)) {
                const ajustado = Math.max(1, Math.round(n * 2) / 2);
                onCambioGeneral({ ntfy_mov_pct: { ...movPctMap, [marco]: ajustado } });
              }
            }}
            error={errores.ntfy_mov_pct}
            size="xs"
          />
          <Radio.Group
            label="Activos a monitorear:"
            value={movAlc}
            onChange={(v) => onCambioMarco({ ntfy_mov_alcance: v })}
            size="xs"
            name={`ntfy_mov_alc_${marco}`}
          >
            <Stack gap={4} mt={4}>
              {ALCANCES_MOV.map((op) => (
                <Radio key={op} value={op} label={op} size="xs" disabled={deshabMarco} />
              ))}
            </Stack>
          </Radio.Group>
          {movAlc === 'Activos específicos' && (
            <>
              <Group gap={6} align="flex-end" wrap="nowrap">
                <MultiSelect
                  label="Activos (movimientos fuertes):"
                  data={opcionesMov}
                  value={movTickers}
                  onChange={(v) => onCambioMarco({ ntfy_mov_tickers: v })}
                  searchable
                  disabled={deshabMarco}
                  size="xs"
                  style={{ flex: 1 }}
                />
                <BotonCargarCache
                  opciones={opcionesMov}
                  disabled={deshabMarco}
                  onCargar={(tks) => onCambioMarco({ ntfy_mov_tickers: tks })}
                  ariaLabel="Cargar activos de movimientos fuertes desde caché"
                />
              </Group>
              {movTickers.length === 0 ? (
                <Text size="xs" c="dimmed">
                  ⚠️ Elige al menos un activo para recibir estos avisos.
                </Text>
              ) : movFuera.length > 0 ? (
                <Text size="xs" c="yellow">
                  ⚠️ Sin datos en vivo: {movFuera.join(', ')}. Agrégalos a 📡 Activos en Radar.
                </Text>
              ) : null}
            </>
          )}
        </Stack>
      )}

      <Divider />
      <EditorTemaNtfy configurado={temaConfigurado} avisarFalta={movilOn} />
    </Stack>
  );
}

const AYUDA_TEMA =
  'Canal de ntfy al que se envían los avisos al móvil. Suscríbete al mismo nombre en la app ntfy. Cualquiera que ' +
  'conozca el nombre puede leer tus avisos: usa uno largo y difícil de adivinar. Vacío = se usa `NTFY_TOPIC` de ' +
  '`.streamlit/secrets.toml`. Reinicia el motor para que también lo use en segundo plano.';

/** 📡 Topic de ntfy con ✏️ para cambiarlo. Por seguridad nunca se muestra el valor guardado. */
function EditorTemaNtfy({ configurado, avisarFalta }: { configurado: boolean; avisarFalta: boolean }) {
  const [editando, setEditando] = useState(false);
  const [texto, setTexto] = useState('');
  const [ok, setOk] = useState(configurado);
  const [aviso, setAviso] = useState('');
  const [guardando, setGuardando] = useState(false);
  useEffect(() => setOk(configurado), [configurado]);

  const guardar = async () => {
    setGuardando(true);
    setAviso('');
    try {
      const r = await cambiarTemaNtfy(texto.trim());
      setOk(r.ntfy_tema_configurado);
      setEditando(false);
      setTexto('');
      setAviso(r.aviso || r.mensaje);
    } catch (e) {
      setAviso(e instanceof ErrorApi && e.errores?.ntfy_tema ? e.errores.ntfy_tema : e instanceof Error ? e.message : 'No se pudo guardar.');
    } finally {
      setGuardando(false);
    }
  };

  return (
    <Stack gap={4}>
      {editando ? (
        <>
          <Tooltip label={AYUDA_TEMA} multiline w={300} withArrow>
            <PasswordInput
              size="xs"
              label="📡 Topic de ntfy"
              placeholder="ej. mis-alertas-privadas-123"
              value={texto}
              onChange={(e) => setTexto(e.currentTarget.value)}
              autoComplete="off"
            />
          </Tooltip>
          <Group gap="xs">
            <Button size="compact-xs" loading={guardando} onClick={() => void guardar()}>
              ✓ Guardar
            </Button>
            <Button size="compact-xs" variant="default" onClick={() => { setEditando(false); setAviso(''); }}>
              ✕ Cancelar
            </Button>
          </Group>
        </>
      ) : (
        <Group gap={6} wrap="nowrap">
          <Tooltip label={AYUDA_TEMA} multiline w={300} withArrow>
            <Text size="xs" c="dimmed">
              📡 Topic: <b>{ok ? 'configurado (oculto por seguridad)' : 'sin configurar'}</b>
            </Text>
          </Tooltip>
          <ActionIcon size="sm" variant="subtle" aria-label="Cambiar el topic" title="Cambiar el topic" onClick={() => setEditando(true)}>
            ✏️
          </ActionIcon>
        </Group>
      )}
      {aviso ? (
        <Text size="xs" c={aviso.startsWith('✅') ? 'teal' : 'yellow'}>
          {aviso.startsWith('✅') ? aviso : `⚠️ ${aviso}`}
        </Text>
      ) : null}
      {!ok && avisarFalta ? (
        <Alert color="yellow" variant="light" p="xs">
          <Text size="xs">⚠️ Sin topic configurado para app móvil. Pulsa ✏️ para definirlo.</Text>
        </Alert>
      ) : null}
    </Stack>
  );
}
