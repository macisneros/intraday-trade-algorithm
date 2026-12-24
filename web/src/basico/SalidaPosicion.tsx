import { Card, Stack, Text, Tooltip } from "@mantine/core";
import type { PosicionBasico, TramoSalidaPos } from "../api/tipos";
import { accionesTexto, dinero } from "./semaforo";

/** «Cómo salir» de tu operación abierta: a qué precio cerrar cada parte, con lo ya hecho marcado. */
export function SalidaPosicion({ pos }: { pos: PosicionBasico }) {
  const salida = pos.salida;
  if (!salida?.tramos.length) return null;
  if (salida.sin_objetivo) {
    const t = salida.tramos[0];
    return (
      <Card withBorder radius="sm" padding="xs" bg="dark.6">
        <Text size="sm" fw={700}>
          🏁 Cómo salir: sin objetivo
        </Text>
        <Text size="sm">
          En +1R (<b>{dinero(t.precio)}</b>) sube el Stop a breakeven. Pon un objetivo (TP) para ver por dónde salir.
        </Text>
      </Card>
    );
  }
  const varias = salida.partes > 1;
  const linea = (t: TramoSalidaPos) => {
    if (t.estado === "omitida") return <>➖ {t.cuando}: no cerraste nada, solo subiste el Stop</>;
    const stop =
      t.stop_despues != null && !t.stop_hecho ? (
        <>
          {" "}
          → {t.stop_despues_texto}: <b>{dinero(t.stop_despues)}</b>
        </>
      ) : null;
    if (t.estado === "hecha")
      return (
        <>
          ✅ Ya cerraste {accionesTexto(t.cerradas)} acciones{stop}
        </>
      );
    return (
      <>
        {t.acciones > 0 ? (
          <>
            <b>{accionesTexto(t.acciones)} acciones</b> ·{" "}
          </>
        ) : null}
        {t.cuando} en <b>{dinero(t.precio)}</b>
        {stop}
      </>
    );
  };
  return (
    <Card withBorder radius="sm" padding="xs" bg="dark.6">
      <Stack gap={4}>
        <Tooltip
          label="Calculado con tu precio medio, tu Stop inicial, tu objetivo y tus acciones. Lo que ya cerraste en cada paso sale marcado."
          multiline
          w={300}
          withArrow
          openDelay={250}
        >
          <Text size="sm" fw={700} style={{ cursor: "help" }}>
            🏁 Cómo salir: {varias ? `en ${salida.partes} partes` : "todo en el objetivo"}
          </Text>
        </Tooltip>
        {salida.tramos.map((t) => (
          <Text size="sm" key={t.parte} c={t.estado === "pendiente" ? undefined : "dimmed"}>
            {varias ? `${t.parte}. ` : ""}
            {linea(t)}
          </Text>
        ))}
      </Stack>
    </Card>
  );
}
