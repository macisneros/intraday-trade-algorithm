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
  PasswordInput,
  Radio,
  SegmentedControl,
  Stack,
  Switch,
  Text,
  Tooltip,
} from '@mantine/core';
import { ErrorApi, cambiarTemaNtfy } from '../api/cliente';
import type { NotificacionesAjustesResponse } from '../api/tipos';
import { BotonCargarCache } from '../cache/TickerCache';
import { usePrecargarCache } from '../cache/useTickerCache';
import { SelectorSectores } from '../sectores/SelectorSectores';
import { filtrarPorSector, POR_SECTOR, useSectores } from '../sectores/sectores';
import { MARCOS, type Valores } from './campos';
import { CampoNumero } from '../util/CampoNumero';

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
  /** ⏪ Modo Replay activo: como en Streamlit, las notificaciones quedan pausadas y no se editan. */
  replayActivo?: boolean;
  /** Se guardó un topic nuevo: vale para todos los marcos. */
  onTemaGuardado?: () => void;
}

const ALCANCES_AVISO = ['General', 'Solo favoritos', POR_SECTOR, 'Activos específicos'] as const;
const TIPOS_SENAL = ['Ambas', 'Solo COMPRA', 'Solo VENTA'] as const;
const DIRECCIONES_MOV = [
  { value: 'Ambas', label: 'Ambas' },
  { value: 'Solo subidas', label: 'Solo subidas 📈' },
  { value: 'Solo caídas', label: 'Solo caídas 📉' },
] as const;
const ALCANCES_MOV = ['Todos', 'Solo favoritos', POR_SECTOR, 'Activos específicos'] as const;
// Textos de ayuda de la barra lateral de Streamlit (`ui/sidebar_alertas_ntfy.py`).
const AYUDA_MARCOS_MOVIMIENTO =
  'Cada marco mide el movimiento en su propio tiempo, con su porcentaje:\n\n' +
  '- 5m · contra el precio de hace 5 min. Golpes repentinos, como una noticia. El más rápido y el que más ruido da.\n' +
  '- 15m · contra hace 15 min. Movimientos bruscos que ya se sostienen. Buen punto de partida.\n' +
  '- 1h · contra hace 1 hora. Movimientos fuertes y graduales dentro del día.\n' +
  '- 4h · contra hace 4 horas. Tendencias de media sesión; avisa más tarde, con poco ruido.\n' +
  '- 1D · contra el cierre anterior. Subida o caída total del día, incluido el hueco de apertura.\n' +
  '- 1W · contra el último cierre de la semana pasada. Movimiento acumulado de la semana; el lunes es igual que 1D.\n\n' +
  'Al abrir el mercado, 5m–4h se comparan con el cierre anterior hasta que pasa ese tiempo (en 4h, hasta las 13:30 NY).\n\n' +
  'Se miden en los marcos vigilados que tengan este aviso encendido, estés viendo el marco que estés. ' +
  'Todos usan el último precio de las velas de 5m y se revisan cada 5 minutos.';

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
    <Tooltip label={texto} multiline w={300} withArrow openDelay={400} position="right" style={{ whiteSpace: 'pre-line' }}>
      <div>{children}</div>
    </Tooltip>
  );
}

/** Dice si, con esos activos, el aviso no va a llegar (o no de todos). */
function AvisoSinActivos({ alcance, tickers, favoritos, vivos }: {
  alcance: string;
  tickers: string[];
  favoritos: string[];
  vivos?: string[];
}) {
  const fuera = vivos ? tickers.filter((t) => !vivos.includes(t)) : [];
  if (alcance === 'Solo favoritos' && favoritos.length === 0) {
    return (
      <Text size="xs" c="yellow">
        ⚠️ No tienes favoritos: márcalos con ⭐ para recibir estos avisos.
      </Text>
    );
  }
  if (alcance !== 'Activos específicos') return null;
  if (tickers.length === 0) {
    return (
      <Text size="xs" c="dimmed">
        ⚠️ Elige al menos un activo para recibir estos avisos.
      </Text>
    );
  }
  return fuera.length ? (
    <Text size="xs" c="yellow">
      ⚠️ Sin datos en vivo: {fuera.join(', ')}. Agrégalos a 📡 Activos en Radar para recibir avisos.
    </Text>
  ) : null;
}

function AlcanceAviso({
  prefijo,
  etiquetaAria,
  alcance,
  tickers,
  sectores,
  tipo,
  conTipo,
  opcionesActivos,
  activosVivos,
  activosSector,
  favoritos,
  deshabilitado,
  onAlcance,
  onTickers,
  onSectores,
  onTipo,
}: {
  prefijo: string;
  etiquetaAria: string;
  alcance: string;
  tickers: string[];
  sectores: string[];
  tipo?: string;
  conTipo: boolean;
  opcionesActivos: string[];
  activosVivos?: string[];
  /** Activos que se reparten por sector. */
  activosSector: string[];
  favoritos: string[];
  deshabilitado: boolean;
  onAlcance: (v: string) => void;
  onTickers: (v: string[]) => void;
  onSectores: (v: string[]) => void;
  onTipo?: (v: string) => void;
}) {
  const opciones = Array.from(new Set([...opcionesActivos, ...tickers]));

  usePrecargarCache(`ntfy_${prefijo}`, {
    opciones,
    disabled: deshabilitado || alcance !== 'Activos específicos',
    onAplicar: onTickers,
  });

  return (
    <Stack gap={6} pl="xs" style={{ borderLeft: '2px solid rgba(250, 250, 250, 0.12)' }}>
      <Radio.Group
        label="Enviar notificaciones a:"
        aria-label={`Enviar notificaciones a (${etiquetaAria})`}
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
      {alcance === POR_SECTOR && (
        <SelectorSectores
          tickers={activosSector}
          sectores={sectores}
          onCambio={onSectores}
          disabled={deshabilitado}
          ariaLabel={`Sectores (${etiquetaAria})`}
          detalle
        />
      )}
      {alcance === 'Activos específicos' && (
        <>
          <Group gap={6} align="flex-end" wrap="nowrap">
            <MultiSelect
              label="Activos:"
              aria-label={`Activos (${etiquetaAria})`}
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
        </>
      )}
      <AvisoSinActivos alcance={alcance} tickers={tickers} favoritos={favoritos} vivos={activosVivos} />
      {conTipo && onTipo && (
        <Radio.Group
          label="Tipo de señal a notificar:"
          aria-label={`Tipo de señal a notificar (${etiquetaAria})`}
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
  replayActivo = false,
  onTemaGuardado,
}: Props) {
  // El aviso es del marco en el que salió: no se arrastra al elegir otro.
  const [duplicado, setDuplicado] = useState({ marco: '', texto: '' });
  const avisoDuplicado = duplicado.marco === marco ? duplicado.texto : '';

  const ntfyActivo = Boolean(g.ntfy_activo ?? true);
  const movilOn = Boolean(g.ntfy_movil_senales ?? true);
  const navOn = Boolean(g.browser_notif_senales ?? false);
  const resumenOn = Boolean(g.ntfy_alertar_resumen ?? true);
  const vigilados = (g.ntfy_marcos_vigilados as string[] | undefined) ?? [];
  const marcoVigilado = vigilados.includes(marco);
  const deshabSenales = !ntfyActivo;
  // Mientras se lee un marco aún no se conocen sus valores: no se deja editar nada suyo.
  const deshabMarco = deshabSenales || !marcoVigilado || cargando;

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
    setDuplicado({
      marco,
      texto:
        bloqueados.length > 0
          ? `⚠️ Ya asignado en otra caja: ${bloqueados.join(', ')}. Quítalo primero de la otra caja para moverlo.`
          : '',
    });
    onCambioMarco({
      ntfy_reglas_tickers: nuevasReglas,
      ntfy_tickers_especificos: Object.keys(nuevasReglas),
    });
  };

  const movPctMap: Record<string, number> = {
    ...PCT_DEFECTO,
    ...((meta?.generales?.ntfy_mov_pct as Record<string, number> | undefined) ?? {}),
    ...((g.ntfy_mov_pct as Record<string, number> | undefined) ?? {}),
  };
  const movPctActual = Number(movPctMap[marco] ?? PCT_DEFECTO[marco] ?? 2);
  const movActivo = Boolean(m.ntfy_mov_activo ?? false);
  const movDir = String(m.ntfy_mov_direccion ?? 'Ambas');
  const movAlc = String(m.ntfy_mov_alcance ?? 'Todos');
  const movTickers = (m.ntfy_mov_tickers as string[] | undefined) ?? [];
  const opcionesMov = Array.from(new Set([...disponibles, ...movTickers]));

  usePrecargarCache(`ntfy_ambas_${marco}`, {
    opciones: disponibles,
    disabled: deshabMarco || alcanceSenal !== 'Activos específicos',
    onAplicar: (tks) => actualizarCaja('Ambas', tks),
  });
  usePrecargarCache(`ntfy_mov_${marco}`, {
    opciones: opcionesMov,
    disabled: deshabMarco || !movActivo || movAlc !== 'Activos específicos',
    onAplicar: (tks) => onCambioMarco({ ntfy_mov_tickers: tks }),
  });

  const posAlcance = String(g.ntfy_pos_alcance ?? 'General');
  const mapaSectores = useSectores(posActiva && posAlcance === POR_SECTOR);

  if (cargando && !meta) return <Loader size="sm" />;

  const posTickers = (g.ntfy_pos_tickers as string[] | undefined) ?? [];
  const posSectores = (g.ntfy_pos_sectores as string[] | undefined) ?? [];
  const posAvisados =
    posAlcance === 'Solo favoritos'
      ? favoritos
      : posAlcance === POR_SECTOR
        ? mapaSectores
          ? filtrarPorSector(tickersPos, posSectores, mapaSectores, true)
          : tickersPos
        : posTickers;
  const posSinAviso =
    posActiva && posAlcance !== 'General'
      ? tickersPos.filter((t) => !posAvisados.includes(t))
      : [];

  return (
    <Stack gap="xs">
      <Ayuda texto="Envía una notificación vía ntfy cuando un activo pasa a veredicto COMPRA o VENTA.">
        <Switch
          label="Activar notificaciones"
          checked={ntfyActivo}
          onChange={(e) => onCambioGeneral({ ntfy_activo: e.currentTarget.checked })}
        />
      </Ayuda>
      {replayActivo && (
        <Text size="xs" c="dimmed">
          ⏪ En Modo Replay no se generan notificaciones del replay; las notificaciones en vivo siguen activas.
        </Text>
      )}

      <Ayuda texto="Envía las notificaciones a tu app móvil mediante ntfy (requiere topic configurado).">
        <Checkbox
          label="📱 Notificar en la app móvil"
          checked={movilOn}
          disabled={deshabSenales}
          onChange={(e) => onCambioGeneral({ ntfy_movil_senales: e.currentTarget.checked })}
        />
      </Ayuda>
      <Ayuda
        texto={
          'Muestra tarjetas de notificación al lado derecho (una por cada activo, cerrables con ✕) y reproduce un tono ' +
          'distinto por evento (Compra, Venta, Desaceleración, SL/TP) mientras esta pestaña esté abierta. Funciona ' +
          'incluso sin topic de ntfy configurado.'
        }
      >
        <Checkbox
          label="🌐 Notificar en el navegador"
          checked={navOn}
          disabled={deshabSenales}
          onChange={(e) => onCambioGeneral({ browser_notif_senales: e.currentTarget.checked })}
        />
      </Ayuda>
      <Ayuda
        texto={
          'Envía un resumen consolidado de señales vigentes (y las que dejaron de estarlo) al abrir la sesión, ' +
          'cambiar ajustes, volver a un marco o reactivar las notificaciones. Desactívalo si solo quieres avisos ' +
          'individuales de señales nuevas.'
        }
      >
        <Checkbox
          label="📋 Notificar resumen de señales"
          checked={resumenOn}
          disabled={deshabSenales || (!movilOn && !navOn)}
          onChange={(e) => onCambioGeneral({ ntfy_alertar_resumen: e.currentTarget.checked })}
        />
      </Ayuda>
      {ntfyActivo && !movilOn && !navOn && (
        <Text size="xs" c="dimmed">
          ℹ️ Activa al menos un canal (app móvil o navegador) para recibir notificaciones.
        </Text>
      )}

      <Divider />
      <MultiSelect
        label={
          <Tooltip
            label={
              'Se avisan las señales de estos marcos, cada uno con sus propios ajustes y activos, aunque estés viendo ' +
              'otro. Solo se calculan estos marcos (y el que estás viendo, para la tabla). Los activos de cada marco se ' +
              'editan abajo eligiendo ese marco. Varios marcos a la vez requieren el motor en segundo plano.'
            }
            multiline
            w={300}
            withArrow
            openDelay={400}
          >
            <span>⏱️ Marcos vigilados:</span>
          </Tooltip>
        }
        aria-label="Marcos vigilados"
        data={[...MARCOS]}
        value={vigilados}
        onChange={(v) =>
          onCambioGeneral({ ntfy_marcos_vigilados: MARCOS.filter((mk) => v.includes(mk)) })
        }
        disabled={deshabSenales}
        placeholder="Ningún marco"
        withScrollArea={false}
        error={errores.ntfy_marcos_vigilados}
      />
      {!deshabSenales && vigilados.length === 0 && (
        <Text size="xs" c="dimmed">
          ℹ️ Sin marcos vigilados no se avisan señales.
        </Text>
      )}
      {!deshabSenales && sinAjustes.length > 0 && (
        <Text size="xs" c="yellow">
          ⚠️ Visita una vez {sinAjustes.join(', ')} en ⏱️ Marco Temporal Global (arriba) para que el motor tenga sus
          ajustes; hasta entonces no se vigila.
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
          sectores={(m.ntfy_desac_sectores as string[] | undefined) ?? []}
          activosSector={radar}
          favoritos={favoritos}
          tipo={String(m.ntfy_desac_tipo ?? 'Ambas')}
          conTipo
          opcionesActivos={disponibles}
          activosVivos={radar}
          deshabilitado={deshabMarco}
          onAlcance={(v) => onCambioMarco({ ntfy_desac_alcance: v })}
          onTickers={(v) => onCambioMarco({ ntfy_desac_tickers: v })}
          onSectores={(v) => onCambioMarco({ ntfy_desac_sectores: v })}
          onTipo={(v) => onCambioMarco({ ntfy_desac_tipo: v })}
        />
      )}

      {marco === '5m' && (
        <>
          <Ayuda
            texto={
              divergDet
                ? 'Avisa cuando aparece una posible divergencia en nivel (el aviso 🔀 de Gráfico). Solo en el marco de 5m; una por episodio.'
                : "Activa primero 'Detectar posible divergencia (giro, 5m)' en 🔧 Ajustes Avanzados para habilitar esta alerta."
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
              sectores={(m.ntfy_diverg_sectores as string[] | undefined) ?? []}
              activosSector={radar}
              favoritos={favoritos}
              tipo={String(m.ntfy_diverg_tipo ?? 'Ambas')}
              conTipo
              opcionesActivos={disponibles}
              activosVivos={radar}
              deshabilitado={deshabMarco}
              onAlcance={(v) => onCambioMarco({ ntfy_diverg_alcance: v })}
              onTickers={(v) => onCambioMarco({ ntfy_diverg_tickers: v })}
              onSectores={(v) => onCambioMarco({ ntfy_diverg_sectores: v })}
              onTipo={(v) => onCambioMarco({ ntfy_diverg_tipo: v })}
            />
          )}
        </>
      )}

      <Ayuda texto="Envía alertas prioritarias cuando una de tus posiciones abiertas toca SL/TP, alcanza +1R (listo para breakeven) o entra en desaceleración.">
        <Checkbox
          label="Alertar SL, TP, +1R y desaceleración en posiciones"
          checked={posActiva}
          disabled={deshabSenales}
          onChange={(e) => onCambioGeneral({ ntfy_alertar_posiciones: e.currentTarget.checked })}
        />
      </Ayuda>
      {posActiva && (
        <>
          <AlcanceAviso
            prefijo="pos"
            etiquetaAria="posiciones"
            alcance={posAlcance}
            tickers={posTickers}
            sectores={posSectores}
            activosSector={[...tickersPos, ...radar]}
            favoritos={favoritos}
            conTipo={false}
            opcionesActivos={Array.from(new Set([...tickersPos, ...disponibles]))}
            deshabilitado={deshabSenales}
            onAlcance={(v) => onCambioGeneral({ ntfy_pos_alcance: v })}
            onTickers={(v) => onCambioGeneral({ ntfy_pos_tickers: v })}
            onSectores={(v) => onCambioGeneral({ ntfy_pos_sectores: v })}
          />
          {posSinAviso.length > 0 && (
            <Text size="xs" c="yellow">
              ⚠️ Tienes posiciones abiertas sin avisos de SL/TP: {posSinAviso.join(', ')}.
            </Text>
          )}
        </>
      )}

      <Ayuda
        texto={`Avisa cuando un activo pasa a COMPRA o VENTA en ${marco}. Cada marco vigilado decide si avisa sus señales; los activos y el tipo de abajo son solo para este aviso.`}
      >
        <Checkbox
          label={`Alertar señales de COMPRA y VENTA en ${marco}`}
          checked={alertarSenales}
          disabled={deshabMarco}
          onChange={(e) => onCambioMarco({ ntfy_alertar_senales: e.currentTarget.checked })}
        />
      </Ayuda>
      {alertarSenales && (
        <>
          <Radio.Group
            label="Enviar notificaciones a:"
            aria-label={`Enviar notificaciones a (${marco})`}
            value={alcanceSenal}
            onChange={(v) => onCambioMarco({ ntfy_alcance: v })}
            size="xs"
            name={`ntfy_alc_senal_${marco}`}
          >
            <Stack gap={4} mt={4}>
              {ALCANCES_AVISO.map((op) => (
                <Radio key={op} value={op} label={op} size="xs" disabled={deshabMarco} />
              ))}
            </Stack>
          </Radio.Group>

          {alcanceSenal === POR_SECTOR ? (
            <SelectorSectores
              tickers={radar}
              sectores={(m.ntfy_sectores as string[] | undefined) ?? []}
              onCambio={(v) => onCambioMarco({ ntfy_sectores: v })}
              disabled={deshabMarco}
              ariaLabel={`Sectores (${marco})`}
              detalle
            />
          ) : null}
          <AvisoSinActivos alcance={alcanceSenal} tickers={Object.keys(reglas)} favoritos={favoritos} vivos={radar} />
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
                  disabled={deshabMarco}
                  style={{ flex: 1 }}
                />
                <BotonCargarCache
                  opciones={disponibles}
                  disabled={deshabMarco}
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
                  disabled={deshabMarco}
                  style={{ flex: 1 }}
                />
                <BotonCargarCache
                  opciones={disponibles}
                  disabled={deshabMarco}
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
                  disabled={deshabMarco}
                  style={{ flex: 1 }}
                />
                <BotonCargarCache
                  opciones={disponibles}
                  disabled={deshabMarco}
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
              label="Tipo de señal a notificar:"
              aria-label={`Tipo de señal a notificar (${marco})`}
              value={tipoSenal}
              onChange={(v) => onCambioMarco({ ntfy_tipo_senal: v })}
              size="xs"
              name={`ntfy_tipo_senal_${marco}`}
            >
              <Group gap="sm" mt={4}>
                {TIPOS_SENAL.map((op) => (
                  <Radio key={op} value={op} label={op} size="xs" disabled={deshabMarco} />
                ))}
              </Group>
            </Radio.Group>
          )}
        </>
      )}

      <Ayuda
        texto={
          `Avisa cuando una acción sube o cae al menos el porcentaje que elijas, medido en ${marco}. Se mide en cada marco ` +
          'vigilado que tenga este aviso encendido, con su propio porcentaje, dirección y activos. Solo repite si el precio ' +
          'avanza otro tanto igual. Es informativo, no cambia veredictos ni cierra posiciones, y puede llegar con unos 5 ' +
          'minutos de retraso: no sustituye a un stop loss en tu bróker.'
        }
      >
        <Checkbox
          label={`⚡ Alertar movimientos fuertes de precio en ${marco}`}
          checked={movActivo}
          disabled={deshabMarco}
          onChange={(e) => onCambioMarco({ ntfy_mov_activo: e.currentTarget.checked })}
        />
      </Ayuda>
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
          <CampoNumero
            key={`ntfy_mov_pct_${marco}`}
            label={
              <Tooltip label={AYUDA_MARCOS_MOVIMIENTO} multiline w={340} withArrow openDelay={400} style={{ whiteSpace: 'pre-line' }}>
                <span>Movimiento mínimo en {marco} (%):</span>
              </Tooltip>
            }
            aria-label={`Movimiento mínimo en ${marco} (%)`}
            min={1}
            limitar
            step={0.5}
            decimalScale={1}
            fixedDecimalScale
            disabled={deshabMarco}
            value={movPctActual}
            onChange={(n) => onCambioGeneral({ ntfy_mov_pct: { ...movPctMap, [marco]: Math.max(1, Math.round(n * 2) / 2) } })}
            error={errores.ntfy_mov_pct}
            size="xs"
          />
          <Radio.Group
            label={
              <Tooltip label={`Solo para este aviso en ${marco}: es independiente de los activos elegidos para las señales.`} withArrow openDelay={400}>
                <span>Activos a monitorear:</span>
              </Tooltip>
            }
            aria-label="Activos a monitorear"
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
          {movAlc === POR_SECTOR && (
            <SelectorSectores
              tickers={radar}
              sectores={(m.ntfy_mov_sectores as string[] | undefined) ?? []}
              onCambio={(v) => onCambioMarco({ ntfy_mov_sectores: v })}
              disabled={deshabMarco}
              ariaLabel="Sectores (movimientos fuertes)"
              detalle
            />
          )}
          {movAlc === 'Activos específicos' && (
            <>
              <Group gap={6} align="flex-end" wrap="nowrap">
                <MultiSelect
                  label="Activos:"
                  aria-label="Activos (movimientos fuertes)"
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
            </>
          )}
          <AvisoSinActivos alcance={movAlc} tickers={movTickers} favoritos={favoritos} vivos={radar} />
        </Stack>
      )}

      <Divider />
      <EditorTemaNtfy configurado={temaConfigurado} avisarFalta={movilOn} navegadorOn={navOn} onGuardado={onTemaGuardado} />
    </Stack>
  );
}

const AYUDA_TEMA =
  'Canal de ntfy al que se envían los avisos al móvil. Suscríbete al mismo nombre en la app ntfy. Cualquiera que ' +
  'conozca el nombre puede leer tus avisos: usa uno largo y difícil de adivinar. Vacío = se usa `NTFY_TOPIC` de ' +
  '`.streamlit/secrets.toml`.';

/** 📡 Topic de ntfy con ✏️ para cambiarlo. Por seguridad nunca se muestra el valor guardado. */
function EditorTemaNtfy({
  configurado,
  avisarFalta,
  navegadorOn,
  onGuardado,
}: {
  configurado: boolean;
  avisarFalta: boolean;
  navegadorOn: boolean;
  onGuardado?: () => void;
}) {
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
      if (r.ntfy_tema_configurado) onGuardado?.();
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
            <Button size="compact-xs" variant="default" onClick={() => { setEditando(false); setTexto(''); setAviso(''); }}>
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
          <Text size="xs">
            ⚠️ Sin topic configurado para app móvil. Escríbelo arriba (✏️) o define `NTFY_TOPIC` en `.streamlit/secrets.toml`.
          </Text>
        </Alert>
      ) : !ok && navegadorOn ? (
        <Text size="xs" c="dimmed">
          🌐 Modo navegador activo (app móvil desactivada).
        </Text>
      ) : null}
    </Stack>
  );
}
