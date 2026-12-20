import type { ReactNode } from 'react';
import { Checkbox, Stack, Text, Tooltip } from '@mantine/core';

interface Props {
  vistas: Record<string, boolean>;
  gestionRiesgoActiva: boolean;
  contextoMacroActivo: boolean;
  onCambio: (vistas: Record<string, boolean>) => void;
}

function Ayuda({ texto, children }: { texto: string; children: ReactNode }) {
  return (
    <Tooltip label={texto} multiline w={300} withArrow openDelay={400} position="right">
      <div>{children}</div>
    </Tooltip>
  );
}

const CLAVES_COLUMNAS = [
  'ticker',
  'contexto',
  'mtf',
  'estructura',
  'gestion_riesgo',
  'volumen',
  'veredicto',
  'metricas',
] as const;

export function SeccionVistas({ vistas, gestionRiesgoActiva, contextoMacroActivo, onCambio }: Props) {
  const set = (k: string, val: boolean) => onCambio({ ...vistas, [k]: val });

  const contextoEfectivo = contextoMacroActivo ? Boolean(vistas.contexto) : false;
  const riesgoEfectivo = gestionRiesgoActiva ? Boolean(vistas.gestion_riesgo) : false;
  const hayAlgunaColumna = CLAVES_COLUMNAS.some((k) => {
    if (k === 'contexto') return contextoEfectivo;
    if (k === 'gestion_riesgo') return riesgoEfectivo;
    return Boolean(vistas[k]);
  });

  return (
    <Stack gap="xs">
      <Ayuda texto="Muestra el símbolo del activo (Ticker).">
        <Checkbox
          label="Ticker"
          checked={Boolean(vistas.ticker)}
          onChange={(e) => set('ticker', e.currentTarget.checked)}
        />
      </Ayuda>
      <Ayuda
        texto={
          contextoMacroActivo
            ? 'Muestra el multiplicador de Contexto Macro y Eventos (Contexto).'
            : "Muestra el multiplicador de Contexto Macro y Eventos. Activa primero 'Activar contexto macro' en 🌐 Contexto Macro y Eventos."
        }
      >
        <Checkbox
          label="Contexto"
          checked={Boolean(vistas.contexto)}
          disabled={!contextoMacroActivo}
          onChange={(e) => set('contexto', e.currentTarget.checked)}
        />
      </Ayuda>
      <Ayuda texto="Muestra la alineación Multi-Timeframe: MTF Corto y MTF Largo.">
        <Checkbox
          label="MTF"
          checked={Boolean(vistas.mtf)}
          onChange={(e) => set('mtf', e.currentTarget.checked)}
        />
      </Ayuda>
      <Ayuda texto="Muestra Régimen, Setup, Dist. VWAP, Espacio e Impulso.">
        <Checkbox
          label="Estructura"
          checked={Boolean(vistas.estructura)}
          onChange={(e) => set('estructura', e.currentTarget.checked)}
        />
      </Ayuda>
      <Ayuda
        texto={
          gestionRiesgoActiva
            ? 'Muestra Acciones, Inversión $, SL, TP y Riesgo $.'
            : "Muestra Acciones, Inversión $, SL, TP y Riesgo $. Activa primero 'Activar gestión de riesgo' en 💼 Gestión de Riesgo."
        }
      >
        <Checkbox
          label="Gestión de riesgo"
          checked={Boolean(vistas.gestion_riesgo)}
          disabled={!gestionRiesgoActiva}
          onChange={(e) => set('gestion_riesgo', e.currentTarget.checked)}
        />
      </Ayuda>
      <Ayuda texto="Muestra RVOL, Rango_ORB_% y ATR ($).">
        <Checkbox
          label="Volumen y Volatilidad"
          checked={Boolean(vistas.volumen)}
          onChange={(e) => set('volumen', e.currentTarget.checked)}
        />
      </Ayuda>
      <Ayuda texto="Muestra Confluencia, Prob. Éxito y Veredicto final.">
        <Checkbox
          label="Veredicto"
          checked={Boolean(vistas.veredicto)}
          onChange={(e) => set('veredicto', e.currentTarget.checked)}
        />
      </Ayuda>
      <Ayuda texto="Muestra el desglose del puntaje: Est_Neto, Ind_Neto, Flujo_Inst y Sesgo.">
        <Checkbox
          label="Métricas"
          checked={Boolean(vistas.metricas)}
          onChange={(e) => set('metricas', e.currentTarget.checked)}
        />
      </Ayuda>
      <Ayuda texto="Oculta la tabla completa de ejecución y sizing en 1️⃣ Radar y Decisión.">
        <Checkbox
          label="Ocultar Cuadro Detallado de Ejecución y Sizing"
          checked={Boolean(vistas.ocultar_cuadro_ejecucion)}
          onChange={(e) => set('ocultar_cuadro_ejecucion', e.currentTarget.checked)}
        />
      </Ayuda>
      <Ayuda texto="Oculta el selector y la tabla rápida de Favoritos en 1️⃣ Radar y Decisión.">
        <Checkbox
          label="Ocultar Sección de Favoritos"
          checked={Boolean(vistas.ocultar_favoritos)}
          onChange={(e) => set('ocultar_favoritos', e.currentTarget.checked)}
        />
      </Ayuda>
      {!hayAlgunaColumna && (
        <Text size="xs" c="dimmed">
          Todavía no se han añadido vistas
        </Text>
      )}
    </Stack>
  );
}
