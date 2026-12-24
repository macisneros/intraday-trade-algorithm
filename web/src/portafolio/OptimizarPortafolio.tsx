import { useEffect, useRef, useState } from 'react';
import { Alert, Button, Group, Loader, Select, Stack, Text, Tooltip } from '@mantine/core';
import { guardarCapturaPortafolio, optimizarPortafolio } from '../api/cliente';
import type { OptimizacionResponse, ParametrosOptimizar, PortafolioResponse } from '../api/tipos';
import { renderAyuda } from '../radar/AyudaMarkdown';
import { conDineroDeAhora, dineroPropuesto, stopHaCambiado } from './ahora';
import { BotonCaptura } from './BotonCaptura';
import { SIN_CAPTURA_REPLAY } from './formato';
import { CampoPct } from './CampoPct';
import { EditorOpiniones } from './EditorOpiniones';
import { esSimple, gruposObjetivo, LIMITES, OBJETIVOS, PERIODOS, prefsEfectivas, rangosPeso, SIN_GESTION, sinOpiniones, usaTasa } from './optimizar';
import { ResultadoOptimizacion } from './ResultadoOptimizacion';
import type { Calculado } from './cambios';
import { cuantas, tickersConPeso, type Partes } from './partes';
import { columnaPartes } from './SelectorPartes';
import { ESPERA_MS } from './useAnalisis';

interface Resultado {
  clave: string;
  datos: OptimizacionResponse;
  /** Con lo que se calculó: es lo que se guarda en su captura, aunque después cambie algo. */
  params: ParametrosOptimizar;
  portafolio: PortafolioResponse;
}

interface Props {
  datos: PortafolioResponse;
  /** Lo elegido por el usuario. */
  prefs: Required<ParametrosOptimizar>;
  cambiar: (parcial: Partial<ParametrosOptimizar>) => void;
  /** En cuántas partes se entra en cada activo; los que no salen, de una vez. */
  partes: Record<string, number>;
  cambiarPartes: (p: Record<string, number>) => void;
  onCapturada: () => void;
  /** El reparto a la vista, o null mientras se calcula. */
  onCalculado: (c: Calculado | null) => void;
}

/** ⚖️ Qué parte del dinero poner en cada activo del portafolio a la vista (2 o más), según el objetivo elegido. Se calcula solo. */
export function OptimizarPortafolio({ datos, prefs: elegidas, cambiar, partes: deCadaUno, cambiarPartes, onCapturada, onCalculado }: Props) {
  const gestion = datos.gestion_riesgo_activa;
  const prefs = prefsEfectivas(elegidas, datos);
  const rangos = rangosPeso(prefs, datos.filas.map((f) => String(f.Sector ?? '')));
  const con = `Con ${datos.filas.length} activos`;
  const [res, setRes] = useState<Resultado | null>(null);
  // Sin 💼 Gestión de Riesgo no hay dinero que partir.
  const partes: Partes = gestion ? { todos: 1, de: deCadaUno } : 1;
  const [fallo, setFallo] = useState<{ clave: string; texto: string } | null>(null);

  // Los precios cambian cada minuto; el resultado solo deja de valer si cambian los activos o lo que elegiste.
  const elegido = sinOpiniones(prefs);
  const clave = JSON.stringify([elegido, datos.gestion_riesgo_activa, datos.replay_ts_iso ?? null, datos.dia_cierres ?? '', datos.filas.map((f) => [f.Ticker, f.Dirección ?? f.Veredicto]).sort()]);
  const viejo = !res || res.clave !== clave || (res.params.objetivo === 'mismo_riesgo' && stopHaCambiado(res.datos, datos));
  const error = fallo?.clave === clave ? fallo.texto : null;
  // Un fallo no se repite solo: espera a «Reintentar» o a que cambie algo.
  const calcular = viejo && !error;
  const ultimo = useRef({ datos, elegido });
  ultimo.current = { datos, elegido };
  useEffect(() => {
    if (!calcular) return;
    const ctrl = new AbortController();
    const id = window.setTimeout(() => {
      const { datos: portafolio, elegido: params } = ultimo.current;
      optimizarPortafolio(portafolio, params, dineroPropuesto(portafolio), ctrl.signal)
        .then((r) => {
          if (ctrl.signal.aborted) return;
          setRes({ clave, datos: r, params, portafolio });
          setFallo(null);
        })
        .catch((e: unknown) => {
          if (ctrl.signal.aborted) return;
          setRes(null);
          setFallo({ clave, texto: e instanceof Error ? e.message : 'No se pudo calcular.' });
        });
    }, ESPERA_MS);
    return () => {
      window.clearTimeout(id);
      ctrl.abort();
    };
    // `res`: si al llegar ya se ha quedado viejo (cambió el Stop entretanto), se repite.
  }, [calcular, clave, res]);

  const marco = datos.marco;
  useEffect(() => {
    onCalculado(res && !viejo ? { datos: res.datos, params: res.params, marco } : null);
    return () => onCalculado(null);
  }, [res, viejo, marco, onCalculado]);

  const objetivo = OBJETIVOS.find((o) => o.value === prefs.objetivo) ?? OBJETIVOS[0];
  const r = res?.datos;
  const dentro = tickersConPeso(r?.filas ?? []);
  return (
    <Stack gap="sm">
      <Text size="xs" c="dimmed">
        Qué parte del dinero poner en cada activo de este portafolio, según sus cierres diarios. Se calcula solo al cambiar algo. Supone que
        mantienes las posiciones varios días o más; tu Stop solo cuenta en «Mismo riesgo». Se basa en el pasado, que no se repite: no es recomendación de
        inversión.
      </Text>
      <Group align="flex-end" gap="sm" wrap="wrap">
        <Tooltip label={renderAyuda(OBJETIVOS.map((o) => `- **${o.label}** · ${o.ayuda}`).join('\n'))} multiline w={420} withArrow openDelay={500} position="top-start">
          <Select
            label="Objetivo"
            w={330}
            allowDeselect={false}
            maxDropdownHeight={400}
            data={gruposObjetivo(gestion)}
            renderOption={({ option, checked }) => (
              <div>
                <Text size="sm">
                  {checked ? '✓ ' : ''}
                  {option.label}
                </Text>
                {option.disabled ? <Text size="xs">{SIN_GESTION}</Text> : null}
              </div>
            )}
            value={prefs.objetivo}
            onChange={(v) => v && cambiar({ objetivo: v })}
          />
        </Tooltip>
        {prefs.objetivo === 'max_rendimiento' ? (
          <CampoPct titulo="Volatilidad máxima" ayuda="Volatilidad anual que no quieres pasar." valor={prefs.volatilidad_max} min={LIMITES.volatilidad_max[0]} max={LIMITES.volatilidad_max[1]} onCambio={(v) => cambiar({ volatilidad_max: v })} />
        ) : null}
        {prefs.objetivo === 'min_vol_rendimiento' ? (
          <CampoPct titulo="Rendimiento mínimo" ayuda="Rendimiento anual que quieres alcanzar, según el histórico." valor={prefs.rendimiento_min} min={LIMITES.rendimiento_min[0]} max={LIMITES.rendimiento_min[1]} onCambio={(v) => cambiar({ rendimiento_min: v })} />
        ) : null}
        {prefs.objetivo === 'min_cvar' ? (
          <Tooltip label="Qué días cuentan como los peores: con 95 %, el 5 % de los días con más pérdida." multiline w={300} withArrow openDelay={300}>
            <Select
              label="Confianza"
              w={110}
              allowDeselect={false}
              data={['90', '95', '99'].map((v) => ({ value: v, label: `${v} %` }))}
              value={String(prefs.confianza)}
              onChange={(v) => v && cambiar({ confianza: Number(v) })}
            />
          </Tooltip>
        ) : null}
        {esSimple(prefs.objetivo) ? null : (
          <>
            <Tooltip label="Cuántos cierres diarios se usan. Con más histórico el resultado depende menos de una racha." multiline w={300} withArrow openDelay={300}>
              <Select label="Histórico" w={120} allowDeselect={false} data={PERIODOS} value={prefs.periodo} onChange={(v) => v && cambiar({ periodo: v })} />
            </Tooltip>
            {usaTasa(prefs.objetivo) ? (
              <CampoPct titulo="Tasa libre de riesgo" ayuda="Lo que ganarías al año sin riesgo (por ejemplo, en letras del Tesoro): solo cuenta como ganancia lo que pase de ahí. Entre 0 % y 5 % el reparto apenas cambia." valor={prefs.tasa_libre} min={LIMITES.tasa_libre[0]} max={LIMITES.tasa_libre[1]} onCambio={(v) => cambiar({ tasa_libre: v })} />
            ) : null}
            <CampoPct titulo="Peso mín. por activo" ayuda={`Parte mínima del dinero en cada activo. Con 0 % puede dejar alguno fuera. ${con} no puede pasar de ${rangos.peso_min[1]} %.`} valor={prefs.peso_min} min={rangos.peso_min[0]} max={rangos.peso_min[1]} onCambio={(v) => cambiar({ peso_min: v })} />
            <CampoPct titulo="Peso máx. por activo" ayuda={`Parte máxima del dinero en un solo activo. ${con} no puede bajar de ${rangos.peso_max[0]} %.`} valor={prefs.peso_max} min={rangos.peso_max[0]} max={rangos.peso_max[1]} onCambio={(v) => cambiar({ peso_max: v })} />
            <CampoPct titulo="Peso máx. por sector" ayuda={`Parte máxima del dinero en un solo sector. Con 100 % no hay límite. Con estos sectores y los otros límites no puede bajar de ${rangos.max_sector[0]} %.`} valor={prefs.max_sector} min={rangos.max_sector[0]} max={rangos.max_sector[1]} onCambio={(v) => cambiar({ max_sector: v })} />
          </>
        )}
        {calcular ? (
          <Group gap={6} mb={8}>
            <Loader size="xs" />
            <Text size="xs" c="dimmed">
              Calculando…
            </Text>
          </Group>
        ) : null}
      </Group>
      <Text size="xs" c="dimmed">
        {objetivo.ayuda}
        {prefs.objetivo !== elegidas.objetivo ? ' Tenías «Mismo riesgo hasta el Stop»: vuelve solo al activar 💼 Gestión de Riesgo.' : ''}
      </Text>
      {prefs.objetivo === 'black_litterman' ? (
        <EditorOpiniones tickers={datos.filas.map((f) => String(f.Ticker))} prefs={prefs} cambiar={cambiar} />
      ) : null}
      {error ? (
        <Alert color="red" variant="light" p="xs">
          <Group justify="space-between" gap="sm">
            <Text size="sm">{error}</Text>
            <Button size="compact-xs" variant="default" onClick={() => setFallo(null)}>
              Reintentar
            </Button>
          </Group>
        </Alert>
      ) : null}
      {/* Mientras no hay reparto que los enseñe: calculando o con un fallo. */}
      {r ? null : <Text size="sm">{datos.filas.map((f) => String(f.Ticker)).join(' · ')}</Text>}
      {res && r ? (
        <Stack gap="sm" style={viejo ? { opacity: 0.5 } : undefined}>
          <ResultadoOptimizacion
            r={r}
            ahora={datos}
            partes={partes}
            columna={gestion ? columnaPartes(partes, dentro, (t, n) => cambiarPartes({ ...deCadaUno, [t]: n })) : undefined}
            activos={{ filas: [...datos.descartados, ...res.portafolio.filas, ...datos.filas], criterios: datos.columnas_criterio ?? [] }}
            accion={
              <BotonCaptura
                etiqueta="💾 Guardar portafolio"
                ayuda={
                  datos.modo_replay
                    ? SIN_CAPTURA_REPLAY
                    : 'Guarda este reparto y lo que elegiste en 💾 Portafolios, con el capital que tienes ahora en 💼 Gestión de Riesgo. Allí puedes cambiarlo.'
                }
                desactivado={viejo || Boolean(datos.modo_replay)}
                guardar={async () => {
                  // Con el marco, los precios y el dinero de ahora: el reparto pudo calcularse hace horas.
                  await guardarCapturaPortafolio(datos, { params: res.params, resultado: conDineroDeAhora(r, datos), ...(gestion ? { partes_activo: Object.fromEntries(dentro.map((t) => [t, cuantas(partes, t)])) } : {}) });
                  onCapturada();
                }}
              />
            }
          />
        </Stack>
      ) : null}
    </Stack>
  );
}
