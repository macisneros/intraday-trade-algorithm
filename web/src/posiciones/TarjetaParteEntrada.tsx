import { useEffect, useRef, useState } from 'react';
import { Alert, Button, Checkbox, NumberInput, SimpleGrid, Stack, Tooltip } from '@mantine/core';
import type { AvisoParteEntrada } from '../api/tipos';
import { fmtPrecio } from './formato';
import { CampoCantidad } from '../util/CampoCantidad';
import { campoPrecio } from '../util/pares';

/** 🪜 Entrada escalonada: ya toca la siguiente parte del plan; «✅ Entré» la suma a la posición. */
export function TarjetaParteEntrada({
  aviso,
  ocupado,
  limiteDiario = null,
  onEntre,
  onDescartar,
}: {
  aviso: AvisoParteEntrada;
  ocupado: boolean;
  /** 🛑 Motivo si ya alcanzaste tu límite diario: hay que confirmarlo para seguir comprando. */
  limiteDiario?: string | null;
  /** Devuelve el motivo si no se pudo registrar (null si fue bien). */
  onEntre: (aviso: AvisoParteEntrada, acciones: number, precio: number) => Promise<string | null>;
  onDescartar: (aviso: AvisoParteEntrada) => void;
}) {
  // Lo que se ve en el campo: si se borra queda vacío y cuenta como 0, no como el último número escrito.
  const [precioCampo, setPrecio] = useState<number | string>(aviso.precio ?? 0);
  const precio = Number(precioCampo) || 0;
  const [accionesCampo, setAcciones] = useState<number | string>(aviso.acciones);
  const acciones = Number(accionesCampo) || 0;
  const [error, setError] = useState<string | null>(null);
  const [forzarLimite, setForzarLimite] = useState(false);
  const pasaDelStop = aviso.sl != null && aviso.sl > 0 && precio > 0 && (aviso.direccion === 'SHORT' ? precio >= aviso.sl : precio <= aviso.sl);
  const bloqueadoLimite = Boolean(limiteDiario) && !aviso.ficticia;
  // El precio sugerido sigue al mercado mientras no lo escribas tú; al cambiar de parte se empieza de nuevo.
  const precioTocadoRef = useRef(false);
  useEffect(() => {
    precioTocadoRef.current = false;
    setAcciones(aviso.acciones);
  }, [aviso.id, aviso.parte, aviso.acciones]);
  useEffect(() => {
    if (!precioTocadoRef.current && typeof aviso.precio === 'number' && aviso.precio > 0) setPrecio(aviso.precio);
  }, [aviso.id, aviso.parte, aviso.acciones, aviso.precio]);
  return (
    <Stack gap={6}>
      {/* Sin acciones que quepan en tu riesgo no hay nada que confirmar: el texto ya dice qué hacer. */}
      <Alert color={aviso.acciones > 0 ? 'teal' : 'orange'} variant="light">
        🪜 {aviso.ficticia ? '🧪 [Ficticia] ' : ''}
        {aviso.texto}
        {aviso.acciones > 0 ? ' Si entraste, confírmalo: se suma a tu posición con el mismo Stop.' : ''}
      </Alert>
      {bloqueadoLimite ? (
        <Alert color="red" variant="light" p="xs">
          🛑 Límite diario alcanzado: {limiteDiario}.
          <Checkbox
            mt={6}
            size="xs"
            label="Confirmo sumar esta parte pese al límite diario"
            checked={forzarLimite}
            onChange={(e) => setForzarLimite(e.currentTarget.checked)}
          />
        </Alert>
      ) : null}
      <SimpleGrid cols={{ base: 1, sm: 4 }} spacing="xs" style={{ alignItems: 'end' }}>
        <CampoCantidad
          ticker={aviso.ticker}
          size="xs"
          min={0}
          decimalScale={4}
          value={accionesCampo}
          onChange={setAcciones}
        />
        <NumberInput
          size="xs"
          label={`Precio ${aviso.ficticia ? 'simulado' : 'real'} (${aviso.ticker})`}
          min={0.01}
          step={0.05}
          decimalScale={4}
          {...campoPrecio(aviso.ticker, precio)}
          value={precioCampo}
          onChange={(v) => {
            setPrecio(v);
            precioTocadoRef.current = true;
          }}
        />
        <Button size="xs" color="teal" loading={ocupado} disabled={!(acciones > 0 && precio > 0) || (bloqueadoLimite && !forzarLimite)}
          onClick={() => {
            setError(null);
            void onEntre(aviso, acciones, precio).then(setError);
          }}
        >
          ✅ Entré (parte {aviso.parte} de {aviso.partes})
        </Button>
        <Tooltip label="Ya no vas a poner más partes: la entrada se da por terminada con lo que llevas y no se te proponen más." multiline w={260} withArrow openDelay={250}>
          <Button size="xs" variant="subtle" color="gray" loading={ocupado} onClick={() => onDescartar(aviso)}>
            ✋ No pondré más partes
          </Button>
        </Tooltip>
      </SimpleGrid>
      {pasaDelStop ? (
        <Alert color="orange" variant="light" p="xs">
          ⚠️ Ese precio ya ha pasado tu Stop ({fmtPrecio(aviso.sl, aviso.ticker)}): según tu plan tocaría salir, no añadir más.
        </Alert>
      ) : null}
      {error ? (
        <Alert color="red" variant="light" p="xs" withCloseButton onClose={() => setError(null)}>
          {error}
        </Alert>
      ) : null}
    </Stack>
  );
}
