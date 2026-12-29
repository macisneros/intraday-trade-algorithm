import { Fragment, type ReactNode } from 'react';
import { Checkbox, Divider, Group, SegmentedControl, Stack, Switch, Text, Tooltip } from '@mantine/core';
import { MARCOS, type Valores } from './campos';
import { CampoNumero } from '../util/CampoNumero';

/** Mismo valor que usa Streamlit cuando el umbral no está personalizado. */
export const UMBRAL_CONFLUENCIA_DEFAULT = 7;

interface Props {
  marco: string;
  onMarco: (m: string) => void;
  marcosConCambios: string[];
  valores: Valores;
  onCambio: (clave: string, valor: unknown) => void;
  marcosSuperiores: string[];
  gestionRiesgo: boolean;
  errores: Record<string, string>;
  cargando: boolean;
  /** No se pudieron leer los de este marco: sin sus valores, los controles saldrían todos apagados. */
  sinDatos: boolean;
}

function num(v: unknown, def = 0): number {
  if (v === '' || v === null || v === undefined) return def;
  const n = typeof v === 'number' ? v : Number(v);
  return Number.isFinite(n) ? n : def;
}

function Ayuda({ texto, children }: { texto?: string; children: ReactNode }) {
  if (!texto) return <>{children}</>;
  return (
    <Tooltip label={texto} multiline w={300} withArrow openDelay={400} position="right">
      <div>{children}</div>
    </Tooltip>
  );
}

function Titulo({ children }: { children: ReactNode }) {
  return <Divider label={<b>{children}</b>} labelPosition="left" />;
}

export function SeccionAvanzados({
  marco,
  onMarco,
  marcosConCambios,
  valores: v,
  onCambio,
  marcosSuperiores,
  gestionRiesgo,
  errores,
  cargando,
  sinDatos,
}: Props) {
  const b = (k: string) => Boolean(v[k]);
  const sw = (clave: string, etiqueta: string, ayuda?: string, deshabilitado = false) => (
    <Ayuda texto={ayuda}>
      <Switch label={etiqueta} checked={b(clave)} disabled={deshabilitado} onChange={(e) => onCambio(clave, e.currentTarget.checked)} />
    </Ayuda>
  );
  const chk = (clave: string, etiqueta: string, ayuda?: string, deshabilitado = false) => (
    <Ayuda texto={ayuda}>
      <Checkbox label={etiqueta} checked={b(clave)} disabled={deshabilitado} onChange={(e) => onCambio(clave, e.currentTarget.checked)} />
    </Ayuda>
  );
  const numero = (
    clave: string,
    etiqueta: string,
    min: number,
    max: number,
    paso: number,
    def: number,
    deshabilitado: boolean,
    ayuda?: string,
    sufijo?: string,
  ) => (
    <CampoNumero
      key={`${marco}_${clave}`}
      label={etiqueta}
      description={ayuda}
      min={min}
      max={max}
      step={paso}
      multiplo={paso}
      decimalScale={paso >= 1 ? 0 : 2}
      allowDecimal={paso < 1}
      suffix={sufijo}
      disabled={deshabilitado}
      limitar
      value={num(v[clave], def)}
      onChange={(x) => onCambio(clave, x)}
      error={errores[clave]}
    />
  );
  const opciones = (clave: string, etiqueta: string, datos: string[], deshabilitado: boolean, ayuda?: string) => (
    <Stack gap={2}>
      <Ayuda texto={ayuda}>
        <Text size="sm">{etiqueta}</Text>
      </Ayuda>
      <SegmentedControl
        size="xs"
        data={datos}
        value={String(v[clave] ?? datos[0])}
        onChange={(x) => onCambio(clave, x)}
        disabled={deshabilitado}
        aria-label={etiqueta}
      />
    </Stack>
  );

  const umbralOn = b('usar_umbral_personalizado');
  const combOn = b('filtros_combustible_activos');
  const chopOn = b('chasing_chop_activo');
  const modOn = b('moduladores_confluencia_activos');
  const espOn = b('espacio_niveles_activo');
  const mtfOn = b('exigir_alineacion_mtf');
  const pondOn = b('ponderacion_personalizada_activa');
  const agotOn = b('deteccion_agotamiento_activa');
  const desacOn = agotOn && b('deteccion_desaceleracion_activa');
  const confOn = b('confirmacion_senales_activa');
  const histOn = confOn && !desacOn;
  const es5m = marco === '5m';
  const esIntradia = marco === '5m' || marco === '15m' || marco === '1h';
  const sumaPesos = num(v.peso_estrategias, 0.5) + num(v.peso_indicadores, 0.3) + num(v.peso_flujo, 0.2);
  const marcosMtf = (v.marcos_consenso_mtf as string[] | undefined) ?? [];
  const umbConf = num(v.desac_umbral_confluencia_salida, 2);
  const umbImp = Math.round(num(v.desac_umbral_impulso_salida, 20));

  // Con clave: el selector no se vuelve a montar (ni pierde el foco) al aparecer o quitarse los controles.
  const cabecera = (
    <Fragment key="cabecera">
      <Text size="xs" c="dimmed">
        Son propios de cada marco: elige el marco que quieres ajustar.
      </Text>
      <SegmentedControl
        size="xs"
        value={marco}
        onChange={onMarco}
        data={MARCOS.map((m) => ({ value: m, label: marcosConCambios.includes(m) ? `${m} •` : m }))}
        aria-label="Marco de los ajustes avanzados"
      />
    </Fragment>
  );
  if (sinDatos) return <Stack gap="xs">{cabecera}</Stack>;

  return (
    <Stack gap="xs">
      {cabecera}
      {cargando ? <Text size="xs" c="dimmed">Cargando ajustes de {marco}…</Text> : null}

      <Titulo>Umbral de Confluencia</Titulo>
      {sw('usar_umbral_personalizado', 'Personalizar umbral de confluencia', 'Si está desactivado, el slider conserva su posición visual pero el cálculo usa internamente 7.0.')}
      {numero('umbral_veredicto', 'Umbral confluencia para Señal (±)', 2, 10, 0.25, 7, !umbralOn)}
      <Text size="xs" c="dimmed">
        {umbralOn
          ? `Umbral activo: ±${num(v.umbral_veredicto, 7)} (personalizado).`
          : `Umbral activo: ±${UMBRAL_CONFLUENCIA_DEFAULT} (estándar; slider desactivado).`}
      </Text>

      <Titulo>Combustible y Ruptura (RVOL / ORB)</Titulo>
      {sw('filtros_combustible_activos', 'Activar filtros de combustible y ruptura', 'Si está desactivado, no bloquea señales por RVOL o rango ORB mínimos.')}
      {numero('rvol_min_senal', 'RVOL Mínimo para Señal', 0.5, 3, 0.05, 1.1, !combOn)}
      {numero('rvol_min_ruptura', 'RVOL Mínimo para Ruptura', 0.8, 4, 0.05, 1.25, !combOn)}
      {numero('rango_orb_min_pct', 'Rango ORB Mínimo (%)', 0.05, 1.5, 0.05, 0.25, !combOn)}

      <Titulo>Mercado lateral, anti-chasing y saltos</Titulo>
      {sw('chasing_chop_activo', 'Activar mercado lateral, anti-chasing y saltos', 'Habilita o deshabilita en bloque el bloqueo de rupturas en mercado lateral (CHOP), el filtro anti-chasing (extensión VWAP) y la limpieza de saltos entre sesiones en indicadores.')}
      {chk('filtro_regimen_chop', 'Bloquear rupturas en mercado lateral', 'Evita falsas rupturas cuando el Choppiness Index indica mercado lateral (permite liberaciones reales de TTM Squeeze).', !chopOn)}
      {chk('filtro_anti_chasing', 'Activar filtro anti-chasing (extensión VWAP)', 'Evita entrar tarde marcando ESPERAR (EXTENDIDO) cuando el precio se aleja demasiado del VWAP.', !chopOn)}
      {numero('max_ext_vwap_atr', 'Máx. extensión sobre VWAP (× ATR)', 1, 5, 0.25, 2.5, !(chopOn && b('filtro_anti_chasing')))}
      {chk(
        'etiqueta_neutral_lateral',
        'Marcar NEUTRAL en mercado lateral',
        "Cuando no hay señal y el régimen es LATERAL (CHOP alto / ADX bajo), el veredicto muestra 'ESPERAR / NEUTRAL (LATERAL)': la falta de dirección viene del mercado. Cuenta como NEUTRAL en posiciones y alertas.",
        !chopOn,
      )}
      {esIntradia
        ? chk(
            'ignorar_saltos_indicadores',
            'Ignorar saltos entre sesiones en indicadores',
            'Calcula las EMA, SuperTrend, RSI, ADX, Bollinger, Squeeze, CHOP, ER y la distancia al VWAP como si el precio no hubiera saltado con la bolsa cerrada, también en las líneas del Gráfico. El Stop, las acciones y la Prob. Éxito siguen midiéndose con el ATR de siempre. No toca el VWAP ni las criptos, y sin salto no cambia nada.',
            !chopOn,
          )
        : null}

      <Titulo>Moduladores de Confluencia (y Sesgo)</Titulo>
      {sw('moduladores_confluencia_activos', 'Activar moduladores de Confluencia', 'Habilita o deshabilita en bloque los 4 moduladores que ajustan Confluencia y Sesgo.')}
      <Group gap="md">
        {(
          [
            ['mod_confluencia_regimen', 'Régimen', 'Modula Confluencia y Sesgo según Régimen (TENDENCIA / TRANSICIÓN / LATERAL). Junto con Setup aplica la matriz conjunta y respeta la excepción de Squeeze en lateral.'],
            ['mod_confluencia_setup', 'Setup', 'Modula Confluencia y Sesgo según calidad del Setup (PULLBACK / SQUEEZE / RUPTURA vs TENDENCIA). Junto con Régimen aplica la matriz conjunta.'],
            ['mod_confluencia_rvol', 'RVOL', 'Modula por volumen relativo por franja horaria (0.85×–1.08×; en 1D/1W no penaliza volumen parcial de vela abierta).'],
            ['mod_confluencia_ext_espacio', 'Ext. + Espacio', 'Penalización progresiva por extensión sobre VWAP (Dist. VWAP) y cercanía a niveles clave: usa % del TP cuando Gestión de Riesgo está activa o múltiplos de ATR cuando está desactivada.'],
          ] as const
        ).map(([k, etq, ayuda]) => (
          <Ayuda key={k} texto={ayuda}>
            <Checkbox label={etq} checked={b(k)} disabled={!modOn} onChange={(e) => onCambio(k, e.currentTarget.checked)} />
          </Ayuda>
        ))}
      </Group>
      <Text size="xs" c="dimmed">
        {!modOn
          ? 'Moduladores desactivados (sin ajuste extra sobre Confluencia ni Sesgo).'
          : b('mod_confluencia_ext_espacio')
            ? `Espacio en Confluencia: ${gestionRiesgo ? '% del TP (riesgo activo)' : 'múltiplos de ATR (riesgo inactivo)'}.`
            : !['mod_confluencia_regimen', 'mod_confluencia_setup', 'mod_confluencia_rvol'].some(b)
              ? 'Marca al menos un modulador para ajustar Confluencia y Sesgo.'
              : ''}
      </Text>

      <Titulo>Espacio a niveles clave y calidad de vela</Titulo>
      {sw('espacio_niveles_activo', 'Activar espacio a niveles clave y calidad de vela', 'Habilita o deshabilita en bloque el filtro de espacio a niveles clave y el filtro de calidad de vela (anti-rechazo).')}
      {chk('filtro_espacio_niveles', 'Exigir espacio libre a niveles clave', 'Evita entrar justo contra un techo o piso clave (máximo, mínimo o cierre de ayer, pre-market o semana anterior) antes de alcanzar tu objetivo.', !espOn)}
      {numero(
        'espacio_min_tp_pct',
        gestionRiesgo ? 'Espacio mínimo libre hacia el TP (%)' : 'Espacio mínimo libre hacia +R (%)',
        20,
        95,
        5,
        50,
        !(espOn && b('filtro_espacio_niveles')),
        gestionRiesgo
          ? 'Porcentaje mínimo libre hacia tu Take Profit (+R = Ratio R:R, con 1R = Stop Loss de Gestión de Riesgo) antes del próximo nivel clave.'
          : 'Porcentaje mínimo libre hacia el objetivo +R de Señales y Calibración (con 1R calculado mediante ATR + Piso mínimo) antes del próximo nivel clave.',
      )}
      {chk(
        'espacio_incluir_orb',
        'Incluir ORB High/Low como obstáculos',
        "El ORB High (para compras) y el ORB Low (para ventas) cuentan como techo/piso en el Espacio, igual que los niveles de ayer y del pre-market: afecta al texto, al bloqueo 'ESPERAR (CERCA ORB …)' y al multiplicador de Espacio. Solo existe tras el rango inicial (09:30–09:44). La calibración por ajustes separa las señales grabadas con y sin esta opción.",
        !espOn,
      )}
      {chk('espacio_solo_con_veredicto', 'Solo calcular Espacio cuando hay veredicto', "Si está activado, Espacio muestra '-' en filas ESPERAR / NEUTRAL y solo se calcula cuando hay señal o aviso específico.", !espOn)}
      {chk('filtro_calidad_vela', 'Exigir calidad de vela', 'Filtra rupturas y señales contra velas con mecha de rechazo dominante o cierre débil.', !espOn)}

      <Titulo>Alineación Multi-Timeframe (MTF)</Titulo>
      {sw('exigir_alineacion_mtf', 'Exigir alineación MTF en señales', 'Valida que los marcos seleccionados acompañen la señal (2 de 3 entre EMA 9/21, VWAP y SuperTrend, sin chop lateral extremo) y marca ESPERAR (CONTRA MTF) si discrepan.')}
      {opciones(
        'mtf_modo_seleccion',
        'Marcos para el consenso',
        ['Automático', 'Manual'],
        !mtfOn,
        'Automático usa siempre los marcos superiores al marco activo (5m → 15m/1h, 15m → 1h/4h, 1h → 4h/1D, 4h → 1D/1W, 1D → 1W). Manual te deja elegir libremente.',
      )}
      {v.mtf_modo_seleccion === 'Manual' ? (
        <Stack gap={4}>
          <Group gap="sm">
            {MARCOS.map((m) => (
              <Checkbox
                key={m}
                label={m}
                // El último marcado no se puede quitar: sin ninguno no habría consenso que exigir.
                disabled={!mtfOn || (marcosMtf.length === 1 && marcosMtf[0] === m)}
                checked={marcosMtf.includes(m)}
                onChange={(e) =>
                  onCambio(
                    'marcos_consenso_mtf',
                    MARCOS.filter((x) => (x === m ? e.currentTarget.checked : marcosMtf.includes(x))),
                  )
                }
              />
            ))}
          </Group>
          {errores.marcos_consenso_mtf ? (
            <Text size="xs" c="red">
              {errores.marcos_consenso_mtf}
            </Text>
          ) : mtfOn && marcosMtf.length === 1 ? (
            <Text size="xs" c="dimmed">
              Tiene que quedar al menos uno: marca otro para poder quitar {marcosMtf[0]}.
            </Text>
          ) : null}
        </Stack>
      ) : (
        <Text size="xs" c="dimmed">
          Marcos superiores para <b>{marco}</b>: {marcosSuperiores.join(', ')}
        </Text>
      )}
      <Stack gap={2}>
        <Text size="sm">Regla de consenso:</Text>
        <SegmentedControl
          size="xs"
          data={['100% alineados', 'Mayoría (>50%)']}
          value={v.consenso_mtf_estricto === false ? 'Mayoría (>50%)' : '100% alineados'}
          onChange={(x) => onCambio('consenso_mtf_estricto', x === '100% alineados')}
          disabled={!mtfOn}
          aria-label="Regla de consenso"
        />
      </Stack>

      <Titulo>Ponderación de Confluencia (Score Total)</Titulo>
      {sw('ponderacion_personalizada_activa', 'Activar ponderación personalizada de Estrategias / Indicadores / Flujo', 'Si está desactivado, se usa la ponderación estándar del sistema (50% Estrategias, 30% Indicadores, 20% Flujo).')}
      {numero('peso_estrategias', 'Peso Estrategias', 0, 1, 0.05, 0.5, !pondOn)}
      {numero('peso_indicadores', 'Peso Indicadores', 0, 1, 0.05, 0.3, !pondOn)}
      {numero('peso_flujo', 'Peso Flujo Institucional', 0, 1, 0.05, 0.2, !pondOn)}
      {pondOn ? (
        <Text size="xs" c="dimmed">
          {sumaPesos < 1e-6
            ? 'Con los tres a 0 se usa la ponderación estándar (50% Estrategias, 30% Indicadores, 20% Flujo).'
            : Math.abs(sumaPesos - 1) > 1e-6
            ? `Suma actual de pesos: ${sumaPesos.toFixed(2)} (se normalizarán automáticamente a 1.00).`
            : 'Suma actual de pesos: 1.00 ✅'}
        </Text>
      ) : null}

      <Titulo>Búsqueda direccional en 1D</Titulo>
      {sw('busqueda_direccional_1d', 'Búsqueda direccional en 1D', 'Permite solo compras o solo ventas cuando el gráfico diario (1D) confirma esa dirección (mismo criterio que MTF: 2 de 3 entre EMA 9/21, Ref Vol 20 y SuperTrend, sin chop lateral extremo).')}
      {opciones(
        'modo_busqueda_1d',
        'Dirección permitida en 1D',
        ['Solo compras', 'Solo ventas', 'A favor de 1D'],
        !b('busqueda_direccional_1d'),
        'Solo compras / Solo ventas fija un lado para toda la lista; A favor de 1D adapta el lado automáticamente según la tendencia diaria de cada activo.',
      )}

      <Titulo>Agotamiento de Tendencia (Salidas)</Titulo>
      {sw('deteccion_agotamiento_activa', 'Activar detección de agotamiento', 'Habilita o deshabilita en bloque el estado intermedio DESACELERANDO y la detección de posible divergencia (giro, solo 5m). Al apagarla se conservan tus casillas de abajo.')}
      {chk('deteccion_desaceleracion_activa', 'Activar estado intermedio DESACELERANDO', 'Sigue el ciclo NEUTRAL → COMPRA/VENTA → DESACELERANDO → NEUTRAL para avisar pérdida real de impulso antes del giro y filtrar falsos positivos.', !agotOn)}
      {opciones(
        'sensibilidad_desaceleracion',
        'Precisión del detector de salida',
        ['Sensible', 'Balanceada', 'Alta precisión'],
        !desacOn,
        'Sensible: avisa antes sin confirmación de 2 velas. Balanceada: confirmación de 2 velas y filtro contra pausas sanas (recomendada). Alta precisión: exige 3+ señales simultáneas.',
      )}
      {es5m
        ? chk(
            'absorcion_impulso_activa',
            'Detectar absorción por volumen (5m)',
            "Absorción = mucho esfuerzo sin resultado: velas pequeñas (cuerpo ≤ 0.40 ATR) con volumen alto para esa hora (RVOL ≥ 1.5×) mientras estrategias e indicadores siguen votando a favor. Si ocurre en 3 de las últimas 5 velas, pasa directo a DESACELERANDO y suma al % de desaceleración. Aplica a COMPRA y a VENTA. Aparece como motivo 'Absorción' en Impulso. Solo en 5m: en 15m empeoró el acierto y en 1h, 4h, 1D y 1W no aportó en el backtest.",
            !desacOn,
          )
        : null}
      {es5m
        ? chk(
            'pausa_sana_impulso_activa',
            'Detectar pausa sana por volumen bajo (5m)',
            "Pausa sana = el precio retrocede (≥ 0.3 ATR en 3 velas) con volumen bajo para esa hora (RVOL medio < 1.0×) mientras los 4 indicadores siguen a favor y como mucho 1 estrategia acompaña. En ese caso COMPRA no pasa a DESACELERANDO por momentum o confluencia débil, y en Impulso aparece 'Pausa sana (vol. bajo)'. La regla de bajar del umbral y la absorción fuerte siguen mandando. Solo en 5m y en compras (validada con backtest).",
            !desacOn,
          )
        : null}
      {chk(
        'desac_al_bajar_umbral',
        'Pasar a DESACELERANDO si la Confluencia baja del umbral',
        'Ayuda a evitar mantener COMPRA o VENTA cuando la confluencia cae por debajo del nivel que elijas en el slider inferior. Si un activo entró en COMPRA/VENTA y su Confluencia baja de ese umbral, pasará de inmediato a COMPRA/VENTA DESACELERANDO (mostrando el motivo en Impulso). Solo cierra a NEUTRAL por quiebre estructural o con Cierre automático.',
        !desacOn,
      )}
      {b('desac_al_bajar_umbral')
        ? numero('desac_umbral_bajar', 'Pasar a DESACELERANDO si Confluencia <', 2, 9.5, 0.25, 7, !desacOn, 'Nivel mínimo de Confluencia a favor para sostener COMPRA o VENTA. Puede ser mayor que el umbral de entrada.')
        : null}
      {chk(
        'desac_salida_personalizada_activa',
        'Cierre automático de DESACELERANDO',
        'Extensión opcional: cierra COMPRA/VENTA DESACELERANDO hacia ESPERAR / NEUTRAL al cumplirse el nivel de Confluencia, el % de Impulso restante o la primera condición que se cumpla.',
        !desacOn,
      )}
      {desacOn && b('desac_salida_personalizada_activa') ? (
        <Stack gap="xs" pl="md">
          {chk('desac_salida_por_confluencia', 'Por nivel de confluencia', 'Cierra DESACELERANDO cuando la Confluencia a favor de la tendencia cae igual o por debajo de este nivel.')}
          {numero('desac_umbral_confluencia_salida', 'Cerrar si Confluencia ≤', 0, 10, 0.25, 2, !b('desac_salida_por_confluencia'))}
          {chk('desac_salida_por_impulso', 'Por % de impulso restante', 'Cierra DESACELERANDO cuando el porcentaje de Impulso restante cae igual o por debajo de este umbral (0% = frenado total, 100% = impulso máximo).')}
          {numero('desac_umbral_impulso_salida', 'Cerrar si Impulso ≤ (%)', 0, 100, 1, 20, !b('desac_salida_por_impulso'))}
          <Text size="xs" c="dimmed">
            {b('desac_salida_por_confluencia') && b('desac_salida_por_impulso')
              ? `Cierra DESACELERANDO al cumplirse la primera: Confluencia ≤ ${umbConf} o Impulso ≤ ${umbImp}%.`
              : b('desac_salida_por_confluencia')
                ? `Cierra DESACELERANDO si Confluencia ≤ ${umbConf}.`
                : b('desac_salida_por_impulso')
                  ? `Cierra DESACELERANDO si Impulso ≤ ${umbImp}%.`
                  : 'Marca al menos una condición (Confluencia o Impulso) para activar el cierre automático.'}
          </Text>
        </Stack>
      ) : null}
      {es5m
        ? chk(
            'deteccion_divergencia_activa',
            'Detectar posible divergencia (giro, 5m)',
            'Muestra la columna Divergencia (en Radar y en Gráfico), los avisos 🔀 de Gráfico y habilita su notificación en 🔔 Notificaciones. Independiente del estado DESACELERANDO. Solo en 5m.',
            !agotOn,
          )
        : null}

      <Titulo>Confirmación de señales (anti-parpadeo)</Titulo>
      <Text size="xs" c="dimmed">
        Evita entradas de una sola vela y salidas a NEUTRAL por una vela suelta. Funciona con o sin el estado intermedio DESACELERANDO.
      </Text>
      {sw('confirmacion_senales_activa', 'Activar confirmación de señales', 'Habilita o deshabilita en bloque la confirmación de entrada y de quiebre por varias velas.')}
      {chk(
        'confirmacion_entrada_activa',
        'Confirmar entrada con varias velas',
        'Solo pasa de NEUTRAL a COMPRA o VENTA cuando la señal se cumple en varias velas cerradas seguidas. Quita las entradas de una sola vela en días sin dirección, a cambio de entrar más tarde (cada vela extra son 5 min en 5m, 15 min en 15m y 1 h en 1h). Una señal contraria aún sin confirmar saca a NEUTRAL hasta que se confirme.',
        !confOn,
      )}
      {numero('confirmacion_entrada_velas', 'Velas para confirmar la entrada', 2, 5, 1, 2, !(confOn && b('confirmacion_entrada_activa')), '2 es lo recomendado en 5m. Con 4 o 5 la señal llega tan tarde que suele perderse buena parte del movimiento.')}
      {chk(
        'confirmacion_quiebre_activa',
        'Confirmar salida con varias velas',
        'Evita que COMPRA/VENTA caiga a NEUTRAL por una sola vela. Con DESACELERANDO activo: el cruce EMA9/EMA21 en contra o el giro del SuperTrend tiene que mantenerse varias velas seguidas (la señal contraria y la ruptura del VWAP con la Confluencia agotada siguen siendo inmediatas). Sin DESACELERANDO: la señal se mantiene hasta que deja de cumplirse varias velas seguidas; una señal contraria la saca a NEUTRAL de inmediato.',
        !confOn,
      )}
      {numero('confirmacion_quiebre_velas', 'Velas para confirmar la salida', 2, 5, 1, 2, !(confOn && b('confirmacion_quiebre_activa')), '2 o 3 recomendado. Con 4 o 5 puedes seguir en COMPRA/VENTA mucho después de que la tendencia se rompió.')}
      {chk(
        'histeresis_activa',
        'Mantener señal mientras la Confluencia sea ≥',
        "Histéresis: se entra con el umbral de Confluencia de siempre, pero una vez en COMPRA/VENTA la señal se mantiene mientras la Confluencia a favor no baje del nivel del slider, aunque la vela ya no cumpla los filtros de entrada. Sale a NEUTRAL al bajar de ese nivel (o tras las velas de 'Confirmar salida'), con señal contraria o si lo bloquea el filtro 1D o macro. Solo sin DESACELERANDO: con él activo usa 'Pasar a DESACELERANDO si Confluencia <'.",
        !histOn,
      )}
      {numero('histeresis_umbral_mantener', 'Confluencia mínima para mantener la señal', 1, 9.5, 0.25, 4, !(histOn && b('histeresis_activa')), 'Debe ser menor que tu umbral de entrada; si es mayor o igual, se usa el de entrada (no tendría efecto). Cuanto más bajo, más aguanta la señal.')}
      {desacOn ? (
        <Text size="xs" c="dimmed">
          La histéresis no aplica con DESACELERANDO activo: su equivalente es &apos;Pasar a DESACELERANDO si Confluencia &lt;&apos;.
        </Text>
      ) : null}
    </Stack>
  );
}
