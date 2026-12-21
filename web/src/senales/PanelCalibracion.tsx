import { useCallback, useEffect, useState } from 'react';
import {
  Accordion,
  Alert,
  Button,
  Checkbox,
  Divider,
  Group,
  Loader,
  NumberInput,
  Paper,
  Select,
  SimpleGrid,
  Stack,
  Table,
  Text,
  Title,
} from '@mantine/core';
import { guardarConfig1RCalibracionApi, obtenerCalibracionSenales } from '../api/cliente';
import { useMarcoGlobal } from '../marco/useMarcoGlobal';
import { type BinCalibracion, type CalibracionResponse } from '../api/tipos';
import { METODOS_SL, camposDeMetodo } from '../ajustes/campos';

const SENTINEL_ACTUAL = '__ACTUAL__';

function numSeguro(v: unknown, def = 0): number {
  const n = typeof v === 'number' ? v : Number(v);
  return Number.isFinite(n) ? n : def;
}

function tasaEmpirica(b: BinCalibracion): number {
  return numSeguro(b.tasa_empirica_pct ?? b.prob_emp_pct, 0);
}

function CurvaCalibracionSvg({
  bins,
  equilibrioPct,
  etiquetaR,
}: {
  bins: BinCalibracion[];
  equilibrioPct: number;
  etiquetaR: string;
}) {
  if (bins.length === 0) return null;
  const W = 760;
  const H = 220;
  const pad = { l: 48, r: 18, t: 18, b: 36 };
  const x = (i: number) =>
    bins.length === 1 ? (W + pad.l - pad.r) / 2 : pad.l + (i * (W - pad.l - pad.r)) / (bins.length - 1);
  const y = (pct: number) => pad.t + ((100 - Math.max(0, Math.min(100, numSeguro(pct, 0)))) * (H - pad.t - pad.b)) / 100;

  const lineaCal = bins.map((b, i) => `${i ? 'L' : 'M'}${x(i).toFixed(1)},${y(numSeguro(b.prob_calibrada_pct)).toFixed(1)}`).join(' ');
  const bandaSup = bins.map((b, i) => `${i ? 'L' : 'M'}${x(i).toFixed(1)},${y(numSeguro(b.ic_sup_pct)).toFixed(1)}`).join(' ');
  const bandaInf = [...bins]
    .reverse()
    .map((b, i) => `L${x(bins.length - 1 - i).toFixed(1)},${y(numSeguro(b.ic_inf_pct)).toFixed(1)}`)
    .join(' ');
  const areaIc = `${bandaSup} ${bandaInf} Z`;

  const maxN = Math.max(1, ...bins.map((b) => numSeguro(b.n, 0)));
  const anchoBarra = bins.length > 1 ? Math.max(10, Math.min(34, ((W - pad.l - pad.r) / bins.length) * 0.45)) : 28;
  const hPlot = H - pad.t - pad.b;

  return (
    <svg viewBox={`0 0 ${W} ${H}`} width="100%" role="img" aria-label={`Curva de calibración ${etiquetaR}`}>
      {[0, 25, 50, 75, 100].map((v) => (
        <g key={v}>
          <line x1={pad.l} x2={W - pad.r} y1={y(v)} y2={y(v)} stroke="rgba(255,255,255,0.08)" />
          <text x={pad.l - 6} y={y(v) + 4} textAnchor="end" fontSize="10" fill="#9aa0a6">
            {v}%
          </text>
        </g>
      ))}
      {bins.map((b, i) => {
        const nVal = numSeguro(b.n, 0);
        const hBar = (nVal / maxN) * hPlot * 0.45;
        return (
          <rect
            key={`bar-${b.rango}-${i}`}
            x={x(i) - anchoBarra / 2}
            y={H - pad.b - hBar}
            width={anchoBarra}
            height={hBar}
            rx={2}
            fill="rgba(148, 163, 184, 0.18)"
          >
            <title>{`${b.rango}: ${nVal} señal(es) resuelta(s)`}</title>
          </rect>
        );
      })}
      <line
        x1={pad.l}
        x2={W - pad.r}
        y1={y(equilibrioPct)}
        y2={y(equilibrioPct)}
        stroke="#facc15"
        strokeDasharray="4 4"
        strokeWidth={1.4}
      />
      <text x={W - pad.r} y={y(equilibrioPct) - 4} textAnchor="end" fontSize="10" fill="#facc15">
        Equilibrio {equilibrioPct.toFixed(1)}%
      </text>
      {bins.length > 1 && <path d={areaIc} fill="rgba(77, 171, 247, 0.16)" />}
      {bins.length > 1 && <path d={lineaCal} fill="none" stroke="#4dabf7" strokeWidth={2.5} />}
      {bins.map((b, i) => {
        const emp = tasaEmpirica(b);
        const cal = numSeguro(b.prob_calibrada_pct);
        const icInf = numSeguro(b.ic_inf_pct);
        const icSup = numSeguro(b.ic_sup_pct);
        return (
          <g key={`${b.rango}-${i}`}>
            <circle cx={x(i)} cy={y(emp)} r={3.5} fill="#94a3b8">
              <title>{`${b.rango}: empírica ${emp.toFixed(1)}% (${b.exitos}/${b.n})`}</title>
            </circle>
            <circle cx={x(i)} cy={y(cal)} r={4.5} fill="#4dabf7">
              <title>{`${b.rango}: calibrada ${cal.toFixed(1)}% (IC 95%: ${icInf.toFixed(1)}%–${icSup.toFixed(1)}%, N=${b.n})`}</title>
            </circle>
            <text x={x(i)} y={H - 12} textAnchor="middle" fontSize="10" fill="#d1d4dc">
              {b.rango}
            </text>
          </g>
        );
      })}
    </svg>
  );
}

export function PanelCalibracion({
  version = 0,
  onConfigCambiada,
}: {
  version?: number;
  onConfigCambiada?: () => void;
} = {}) {
  const { marco } = useMarcoGlobal();
  const [fuente, setFuente] = useState<'combinado' | 'historial'>('combinado');
  const [objetivoR, setObjetivoR] = useState<number | undefined>(undefined);
  const [soloMarco, setSoloMarco] = useState(true);
  const [activo, setActivo] = useState('Todos');
  const [veredicto, setVeredicto] = useState('Ambos');
  const [ajustesObj, setAjustesObj] = useState(SENTINEL_ACTUAL);
  const [slCfgEdit, setSlCfgEdit] = useState<Record<string, unknown>>({});
  const ultimaSlCfgSigRef = useState<{ sig: string }>(() => ({ sig: '' }))[0];
  // Al cambiar el marco global o los ajustes de riesgo, el objetivo (+R) y config 1R se resincronizan.
  const [marcoPrevio, setMarcoPrevio] = useState(marco);
  const [versionPrevia, setVersionPrevia] = useState(version);
  if (marcoPrevio !== marco) {
    setMarcoPrevio(marco);
    setActivo('Todos');
    setObjetivoR(undefined);
    setSlCfgEdit({});
    ultimaSlCfgSigRef.sig = '';
  } else if (versionPrevia !== version) {
    setVersionPrevia(version);
    setObjetivoR(undefined);
  }
  const [guardando1R, setGuardando1R] = useState(false);
  const [datos, setDatos] = useState<CalibracionResponse | null>(null);
  const [cargando, setCargando] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const cargar = useCallback(
    async (recalibrarVelas = false, signal?: AbortSignal) => {
      setCargando(true);
      try {
        const r = await obtenerCalibracionSenales(
          {
            marco,
            fuente,
            objetivoR,
            soloMarco,
            activo,
            veredicto,
            ajustesObjetivo: ajustesObj && ajustesObj !== SENTINEL_ACTUAL ? ajustesObj : undefined,
            recalibrarVelas,
          },
          signal,
        );
        setDatos(r);
        if (r.sl_cfg && typeof r.sl_cfg === 'object') {
          const sigNueva = JSON.stringify(r.sl_cfg);
          if (sigNueva !== ultimaSlCfgSigRef.sig) {
            ultimaSlCfgSigRef.sig = sigNueva;
            setSlCfgEdit({ ...r.sl_cfg });
          }
        }
        setError(null);
      } catch (e) {
        if ((e as Error).name !== 'AbortError') {
          setError(e instanceof Error ? e.message : 'No se pudo calcular la calibración.');
        }
      } finally {
        if (!signal?.aborted) setCargando(false);
      }
    },
    [marco, fuente, objetivoR, soloMarco, activo, veredicto, ajustesObj],
  );

  useEffect(() => {
    const ctrl = new AbortController();
    void cargar(false, ctrl.signal);
    return () => ctrl.abort();
  }, [cargar, version]);

  const etqR = datos?.etiqueta_r ?? '+1R';
  const opcionesActivos = (() => {
    const vistos = new Set<string>(['Todos']);
    const out = [{ value: 'Todos', label: '🌐 Todos los activos' }];
    for (const tk of datos?.activos_disponibles ?? []) {
      if (!tk || vistos.has(tk)) continue;
      vistos.add(tk);
      out.push({ value: tk, label: `${tk} (${datos?.conteo_activos?.[tk] ?? 0})` });
    }
    return out;
  })();
  const opcionesAjustes = (() => {
    const vistos = new Set<string>();
    const out: { value: string; label: string }[] = [];
    for (const a of datos?.ajustes_disponibles ?? []) {
      const val = a.valor ? String(a.valor) : SENTINEL_ACTUAL;
      if (vistos.has(val)) continue;
      vistos.add(val);
      out.push({ value: val, label: String(a.etiqueta || val) });
    }
    return out;
  })();
  const configs1R = (() => {
    const vistos = new Set<string>();
    return (datos?.configs_1r_grabadas ?? []).filter((c) => {
      if (!c?.clave || vistos.has(c.clave)) return false;
      vistos.add(c.clave);
      return true;
    });
  })();
  const binsCal = Array.isArray(datos?.bins) ? datos.bins : [];
  const excl = datos?.excluidas_config ?? {};
  const nExcluidas = Object.values(excl).reduce((a, v) => a + (Number(v) || 0), 0);
  const eqPct = typeof datos?.equilibrio_pct === 'number' ? datos.equilibrio_pct : 50;
  const gestionActiva = datos?.gestion_riesgo_activa ?? true;
  const metodoSl = String(slCfgEdit.metodo_sl ?? datos?.metodo_sl ?? METODOS_SL[0]);
  const visSl = camposDeMetodo(metodoSl);

  const aplicarConfig1R = async (parcial?: Record<string, unknown>, nuevoObjR?: number) => {
    const merged = { ...(datos?.sl_cfg ?? {}), ...slCfgEdit, ...(parcial ?? {}) };
    setSlCfgEdit(merged);
    setGuardando1R(true);
    try {
      await guardarConfig1RCalibracionApi({
        ...(nuevoObjR !== undefined ? { objetivo_r_calibracion: nuevoObjR } : {}),
        sl_cfg_calibracion: merged,
      });
      window.dispatchEvent(new CustomEvent('warren:config-actualizada'));
      onConfigCambiada?.();
      await cargar(false);
    } catch (e) {
      setError(e instanceof Error ? e.message : 'No se pudo guardar la configuración de 1R.');
    } finally {
      setGuardando1R(false);
    }
  };

  const siNumSl = (clave: string) => (v: string | number) => {
    if (typeof v === 'number' && Number.isFinite(v)) {
      setSlCfgEdit((p) => ({ ...p, [clave]: v }));
    }
  };

  return (
    <Paper withBorder p="md" radius="md">
      <Stack gap="sm">
        <Group justify="space-between" align="center" wrap="wrap">
          <Title order={5}>🎯 Probabilidad Calibrada (Confluencia → {etqR} antes de -1R)</Title>
          <Text size="sm" c="dimmed">
            Marco {marco}
          </Text>
        </Group>

        <Group align="flex-end" gap="sm" wrap="wrap">
          <Select
            size="xs"
            label="Fuente de calibración"
            w={240}
            allowDeselect={false}
            value={fuente}
            onChange={(v) => v && setFuente(v as 'combinado' | 'historial')}
            data={[
              { value: 'combinado', label: 'Historial grabado + velas actuales' },
              { value: 'historial', label: 'Solo historial grabado (CSV)' },
            ]}
          />
          <NumberInput
            size="xs"
            label="Objetivo (+R)"
            w={105}
            min={0.5}
            max={10}
            step={0.5}
            decimalScale={1}
            fixedDecimalScale
            value={objetivoR ?? datos?.objetivo_r ?? 1}
            onChange={(v) => {
              const n = Number(v);
              if (Number.isFinite(n) && n >= 0.5 && n <= 10) {
                const norm = Math.round(n * 2) / 2;
                setObjetivoR(norm);
                if (!gestionActiva) void aplicarConfig1R(undefined, norm);
              }
            }}
          />
          {opcionesAjustes.length > 0 && (
            <Select
              size="xs"
              label="Ajustes Avanzados de la muestra"
              w={260}
              allowDeselect={false}
              searchable
              data={opcionesAjustes}
              value={opcionesAjustes.some((o) => o.value === ajustesObj) ? ajustesObj : SENTINEL_ACTUAL}
              onChange={(v) => setAjustesObj(v || SENTINEL_ACTUAL)}
            />
          )}
          <Select
            size="xs"
            label="Activo"
            w={165}
            searchable
            allowDeselect={false}
            data={opcionesActivos}
            value={opcionesActivos.some((o) => o.value === activo) ? activo : 'Todos'}
            onChange={(v) => v && setActivo(v)}
          />
          <Select
            size="xs"
            label="Veredicto"
            w={145}
            allowDeselect={false}
            value={veredicto}
            onChange={(v) => v && setVeredicto(v)}
            data={[
              { value: 'Ambos', label: '↕️ Ambos' },
              { value: 'COMPRA', label: `🟢 Compra (${datos?.conteo_veredictos?.COMPRA ?? 0})` },
              { value: 'VENTA', label: `🔴 Venta (${datos?.conteo_veredictos?.VENTA ?? 0})` },
            ]}
          />
          <Checkbox
            size="xs"
            label={`Solo marco ${marco}`}
            checked={soloMarco}
            onChange={(e) => setSoloMarco(e.currentTarget.checked)}
            mb={6}
          />
          <Button
            size="xs"
            variant="light"
            loading={cargando}
            disabled={!datos?.velas_disponibles || (Boolean(ajustesObj) && ajustesObj !== SENTINEL_ACTUAL)}
            onClick={() => {
              void cargar(true).then(() => {
                window.dispatchEvent(new CustomEvent('warren:config-actualizada'));
                onConfigCambiada?.();
              });
            }}
          >
            📊 Calibrar con velas actuales
          </Button>
        </Group>

        <Accordion variant="contained">
          <Accordion.Item value="cfg1r">
            <Accordion.Control>📏 Configuración de 1R (Método de Stop Loss sin Gestión de Riesgo)</Accordion.Control>
            <Accordion.Panel>
              <Stack gap="xs">
                {gestionActiva ? (
                  <Text size="xs" c="dimmed">
                    💼 Gestión de Riesgo está activa: <b>1R</b> toma el método de Stop Loss configurado en{' '}
                    <b>⚙️ Ajustes → 💼 Gestión de Riesgo</b>. Desactívala para personalizar 1R desde aquí.
                  </Text>
                ) : (
                  <>
                    {configs1R.length > 0 && (
                      <Select
                        size="xs"
                        label="Cargar método de 1R desde señales grabadas:"
                        placeholder="Elegir configuración grabada…"
                        data={configs1R.map((c) => ({ value: c.clave, label: c.etiqueta }))}
                        onChange={(v) => {
                          const found = configs1R.find((c) => c.clave === v);
                          if (found) void aplicarConfig1R(found.sl_cfg);
                        }}
                      />
                    )}
                    <Group gap="xs" align="flex-end" wrap="wrap">
                      <Select
                        size="xs"
                        label="Método de Stop Loss (1R)"
                        data={[...METODOS_SL]}
                        value={metodoSl}
                        onChange={(v) => v && setSlCfgEdit((p) => ({ ...p, metodo_sl: v }))}
                        allowDeselect={false}
                        w={220}
                      />
                      {visSl.multAtr && (
                        <NumberInput
                          size="xs"
                          label="Mult. ATR"
                          min={0.25}
                          max={6}
                          step={0.05}
                          decimalScale={2}
                          w={105}
                          value={numSeguro(slCfgEdit.mult_atr_sl, 1.5)}
                          onChange={siNumSl('mult_atr_sl')}
                        />
                      )}
                      {visSl.pctFijo && (
                        <NumberInput
                          size="xs"
                          label="SL fijo (%)"
                          min={0.05}
                          max={10}
                          step={0.05}
                          decimalScale={2}
                          w={105}
                          value={numSeguro(slCfgEdit.sl_pct_fijo, 0.5)}
                          onChange={siNumSl('sl_pct_fijo')}
                        />
                      )}
                      {visSl.lookback && (
                        <NumberInput
                          size="xs"
                          label="Lookback"
                          min={5}
                          max={100}
                          step={1}
                          w={100}
                          value={numSeguro(slCfgEdit.lookback_estructura_sl, 20)}
                          onChange={siNumSl('lookback_estructura_sl')}
                        />
                      )}
                      {visSl.multRango && (
                        <NumberInput
                          size="xs"
                          label={visSl.etiquetaMultRango}
                          min={0.1}
                          max={5}
                          step={0.05}
                          decimalScale={2}
                          w={150}
                          value={numSeguro(slCfgEdit.mult_rango_sl, 1.0)}
                          onChange={siNumSl('mult_rango_sl')}
                        />
                      )}
                      {visSl.piso && (
                        <>
                          <Select
                            size="xs"
                            label="Tipo piso"
                            data={['%', '$']}
                            value={String(slCfgEdit.tipo_piso_sl ?? '%')}
                            onChange={(v) => v && setSlCfgEdit((p) => ({ ...p, tipo_piso_sl: v }))}
                            allowDeselect={false}
                            w={78}
                          />
                          <NumberInput
                            size="xs"
                            label={`Piso (${String(slCfgEdit.tipo_piso_sl ?? '%')})`}
                            min={0}
                            max={10000}
                            step={0.05}
                            decimalScale={2}
                            w={105}
                            value={numSeguro(slCfgEdit.piso_sl_pct, 0.2)}
                            onChange={siNumSl('piso_sl_pct')}
                          />
                        </>
                      )}
                      <Select
                        size="xs"
                        label="Tipo delta"
                        data={['%', '$']}
                        value={String(slCfgEdit.tipo_delta_sl ?? '%')}
                        onChange={(v) => v && setSlCfgEdit((p) => ({ ...p, tipo_delta_sl: v }))}
                        allowDeselect={false}
                        w={78}
                      />
                      <NumberInput
                        size="xs"
                        label={`Delta (${String(slCfgEdit.tipo_delta_sl ?? '%')})`}
                        min={0}
                        max={10000}
                        step={0.05}
                        decimalScale={2}
                        w={105}
                        value={numSeguro(slCfgEdit.delta_sl_valor, 0)}
                        onChange={siNumSl('delta_sl_valor')}
                      />
                      <Button size="xs" variant="light" loading={guardando1R} onClick={() => void aplicarConfig1R()}>
                        💾 Aplicar 1R
                      </Button>
                    </Group>
                  </>
                )}
              </Stack>
            </Accordion.Panel>
          </Accordion.Item>
        </Accordion>

        {error && (
          <Alert color="red" variant="light">
            {error}
          </Alert>
        )}
        {cargando && !datos ? <Loader size="xs" /> : null}

        {datos && typeof datos.n_total === 'number' && (
          <>
            <Text size="xs" c="dimmed">
              📏 1R calculado con <b>{datos.metodo_sl ?? 'ATR + Piso mínimo'}</b> · Equilibrio matemático para {etqR}:{' '}
              <b>{eqPct.toFixed(1)}%</b> · Fuente: <b>{datos.fuente ?? 'Historial'}</b>
              {(datos.n_velas_resueltas ?? 0) > 0 ? ` (${datos.n_velas_resueltas} resueltas en velas)` : ''}.
            </Text>

            <SimpleGrid cols={{ base: 1, sm: 3 }}>
              <Paper withBorder p="xs" radius="sm">
                <Text size="xs" c="dimmed">
                  Señales resueltas ({etqR}/-1R)
                </Text>
                <Text fw={700} size="lg">
                  {datos.n_total}
                </Text>
              </Paper>
              <Paper withBorder p="xs" radius="sm">
                <Text size="xs" c="dimmed">
                  Tasa base {etqR}
                </Text>
                <Text fw={700} size="lg">
                  {typeof datos.tasa_base_pct === 'number' ? `${datos.tasa_base_pct.toFixed(1)}%` : '—'}
                </Text>
              </Paper>
              <Paper withBorder p="xs" radius="sm">
                <Text size="xs" c="dimmed">
                  Estado del calibrador
                </Text>
                <Text fw={700} size="lg" c={datos.suficiente ? 'teal' : 'yellow'}>
                  {datos.suficiente ? '✅ Calibrado' : `⏳ Mín. ${datos.min_muestras ?? 20} señales`}
                </Text>
              </Paper>
            </SimpleGrid>

            {nExcluidas > 0 ? (
              <Text size="xs" c="dimmed">
                🧮 Muestra filtrada por configuración {ajustesObj && ajustesObj !== SENTINEL_ACTUAL ? 'elegida' : 'actual'}: se
                excluyeron <b>{nExcluidas}</b> señal(es) grabada(s) con otro <b>Objetivo (+R)</b> ({excl.objetivo_r ?? 0}), otro{' '}
                <b>método de R</b> ({excl.metodo_r ?? 0}) u otros <b>Ajustes Avanzados</b> ({excl.ajustes_avanzados ?? 0}). Solo
                cuentan las grabadas con la misma configuración.
              </Text>
            ) : null}
            {!datos.suficiente ? (
              <Alert color="blue" variant="light">
                Hay <b>{datos.n_total}</b> señal(es) resuelta(s) a {etqR}/-1R
                {activo !== 'Todos' ? (
                  <>
                    {' '}
                    para <b>{activo}</b>
                  </>
                ) : null}
                {veredicto !== 'Ambos' ? (
                  <>
                    {' '}
                    en <b>{veredicto.charAt(0) + veredicto.slice(1).toLowerCase()}</b>
                  </>
                ) : null}{' '}
                (mínimo recomendado: <b>{datos.min_muestras ?? 20}</b>; cada activo y cada veredicto necesitan su propio mínimo).{' '}
                {ajustesObj && ajustesObj !== SENTINEL_ACTUAL ? (
                  <>
                    Con una configuración grabada elegida en <b>Ajustes Avanzados de la muestra</b> solo cuentan las señales
                    grabadas con esos ajustes (las velas actuales no se suman). Elige &apos;⚙️ Configuración actual&apos; para
                    incluir la muestra de velas, o graba más señales con esa configuración.
                  </>
                ) : fuente === 'historial' ? (
                  <>
                    La <b>Fuente de calibración</b> es &apos;Solo historial grabado&apos;: cámbiala a &apos;Historial grabado +
                    velas actuales&apos; y pulsa <b>📊 Calibrar con velas actuales</b>, o graba más señales.
                  </>
                ) : (
                  <>
                    Pulsa <b>📊 Calibrar con velas actuales</b> arriba o graba más señales para activar la columna{' '}
                    <b>Prob. Éxito</b> en el Tablero.
                  </>
                )}
              </Alert>
            ) : datos.config_mezcladas ? (
              <Text size="xs" c="dimmed">
                ⚠️ La muestra mezcla señales grabadas con configuraciones distintas de Ajustes Avanzados.
              </Text>
            ) : null}
            {datos.suficiente && binsCal.length > 0 ? (
              <>
                <CurvaCalibracionSvg
                  bins={binsCal}
                  equilibrioPct={eqPct}
                  etiquetaR={etqR}
                />
                <Table withTableBorder withColumnBorders striped fz="xs" aria-label="Tabla de calibración">
                  <Table.Thead>
                    <Table.Tr>
                      <Table.Th>Rango |Conf|</Table.Th>
                      <Table.Th>N</Table.Th>
                      <Table.Th>Éxitos ({etqR})</Table.Th>
                      <Table.Th>Empírica %</Table.Th>
                      <Table.Th>Calibrada %</Table.Th>
                      <Table.Th>IC 95%</Table.Th>
                    </Table.Tr>
                  </Table.Thead>
                  <Table.Tbody>
                    {binsCal.map((b, i) => (
                      <Table.Tr key={`${b.rango}-${i}`}>
                        <Table.Td>{b.rango}</Table.Td>
                        <Table.Td>{b.n}</Table.Td>
                        <Table.Td>{b.exitos}</Table.Td>
                        <Table.Td>{tasaEmpirica(b).toFixed(1)}%</Table.Td>
                        <Table.Td fw={700}>{numSeguro(b.prob_calibrada_pct).toFixed(1)}%</Table.Td>
                        <Table.Td>
                          {numSeguro(b.ic_inf_pct).toFixed(1)}% – {numSeguro(b.ic_sup_pct).toFixed(1)}%
                        </Table.Td>
                      </Table.Tr>
                    ))}
                  </Table.Tbody>
                </Table>
              </>
            ) : null}

            <Accordion variant="contained">
              <Accordion.Item value="guia">
                <Accordion.Control>📖 Guía rápida: cómo leer la Probabilidad Calibrada</Accordion.Control>
                <Accordion.Panel>
                  <Stack gap={4}>
                    <Text size="xs">
                      • <b>Línea amarilla punteada (Equilibrio {eqPct.toFixed(1)}%):</b> tasa mínima de acierto para salir
                      tablas en {etqR} antes de -1R (<code>1 / (1 + R)</code>). Por encima hay esperanza matemática positiva.
                    </Text>
                    <Text size="xs">
                      • <b>Curva azul (PAVA isotónica + suavizado Beta-Binomial):</b> convierte el puntaje de Confluencia en
                      una probabilidad empírica suave que nunca decrece al subir la Confluencia.
                    </Text>
                    <Text size="xs">
                      • <b>Banda sombreada (IC 95% de Wilson):</b> mientras más estrecha sea la banda (mayor N), más fiable
                      es la estimación en ese rango de Confluencia.
                    </Text>
                    <Text size="xs">
                      • <b>Barras grises de fondo:</b> cantidad de señales resueltas (N) en cada rango de Confluencia.
                    </Text>
                    {datos.suficiente && typeof datos.tasa_base_pct === 'number' ? (() => {
                      const rVal = numSeguro(datos.objetivo_r, 1);
                      const p = datos.tasa_base_pct / 100;
                      const ev = p * rVal - (1 - p);
                      const binsConN = binsCal.filter((b) => numSeguro(b.n, 0) > 0);
                      const pocos = binsConN.filter((b) => numSeguro(b.n, 0) < 20).map((b) => b.rango);
                      const difCurva =
                        binsConN.length >= 2
                          ? numSeguro(binsConN[binsConN.length - 1].prob_calibrada_pct) - numSeguro(binsConN[0].prob_calibrada_pct)
                          : null;
                      return (
                        <>
                          <Divider my={4} />
                          <Text size="xs" fw={700}>
                            Lectura de tus datos actuales
                          </Text>
                          <Text size="xs">
                            • Tasa base <b>{datos.tasa_base_pct.toFixed(1)}%</b> frente al equilibrio de <b>{eqPct.toFixed(1)}%</b> para{' '}
                            {etqR} → {datos.tasa_base_pct > eqPct ? '✅ por encima' : '⚠️ por debajo'} del equilibrio. Expectativa aprox.:{' '}
                            <b>
                              {ev >= 0 ? '+' : ''}
                              {ev.toFixed(2)}R por señal
                            </b>{' '}
                            (antes de comisiones y deslizamiento).
                          </Text>
                          {difCurva !== null && (
                            <Text size="xs">
                              •{' '}
                              {difCurva < 5 ? (
                                <>
                                  <b>Curva casi plana</b> ({numSeguro(binsConN[0].prob_calibrada_pct).toFixed(0)}% →{' '}
                                  {numSeguro(binsConN[binsConN.length - 1].prob_calibrada_pct).toFixed(0)}%): por encima del umbral, más
                                  confluencia apenas cambia la probabilidad.
                                </>
                              ) : (
                                <>
                                  <b>La curva sube</b> ({numSeguro(binsConN[0].prob_calibrada_pct).toFixed(0)}% →{' '}
                                  {numSeguro(binsConN[binsConN.length - 1].prob_calibrada_pct).toFixed(0)}%): las señales con más
                                  confluencia han acertado más.
                                </>
                              )}
                            </Text>
                          )}
                          {pocos.length > 0 && (
                            <Text size="xs">
                              • <b>Rangos con poca muestra (&lt;20 señales):</b> {pocos.join(', ')}. Revisa su intervalo IC 95%.
                            </Text>
                          )}
                        </>
                      );
                    })() : null}
                  </Stack>
                </Accordion.Panel>
              </Accordion.Item>
            </Accordion>

            <Divider />
            <Text size="xs" c="dimmed">
              Análisis estadístico de tus propias señales; no es recomendación de inversión.
            </Text>
          </>
        )}
      </Stack>
    </Paper>
  );
}
