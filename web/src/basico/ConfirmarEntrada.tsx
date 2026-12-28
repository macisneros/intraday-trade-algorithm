import { useEffect, useRef, useState } from "react";
import { CampoComision } from "../posiciones/CampoComision";
import { comisionEnviada } from "../posiciones/comision";
import { Alert, Badge, Button, Checkbox, Group, Modal, NumberInput, SimpleGrid, Stack, Text } from "@mantine/core";
import { ErrorApi, cerrarPosicionApi, registrarPosicion } from "../api/cliente";
import type { PosicionBasico, RadarResponse } from "../api/tipos";
import { avisarPosicionesCambiadas } from "./recargaSenales";
import { dinero, origenPosicion, toleranciaPlan } from "./semaforo";
import { CampoCantidad } from "../util/CampoCantidad";
import { CampoApalancamiento } from "../posiciones/CampoApalancamiento";
import { apalancamientoPorDefecto, campoPrecio, clasePar, textoCantidadPar, textoPrecio } from "../util/pares";

/** Qué se confirma: la entrada (parte 1 o todo) de una señal, una parte más del plan o acciones añadidas a mano. */
export type ObjetivoEntrada =
  | {
      tipo: "nueva";
      ticker: string;
      direccion: "COMPRA" | "VENTA";
      acciones: number;
      precio: number;
      sl: number | null;
      tp: number | null;
      partes: number;
      /** Acciones sugeridas de cada parte, en orden. */
      accionesPartes: number[];
      setup: string;
      plan: unknown;
      /** El plan que se ve sale por partes (ajuste «Salir por partes»): la posición se queda con ese modo. */
      salidaPorPartes?: boolean;
      /** Posición abierta en la dirección contraria (al entrar en la señal opuesta se ofrece cerrarla). */
      contraria?: PosicionBasico | null;
    }
  | {
      tipo: "parte";
      pos: PosicionBasico;
      /** Parte del plan que se confirma; null = «+ Añadir acciones» tras haberlas reducido. */
      parte: number | null;
      partes: number;
      acciones: number;
      precio: number;
    };

function accTexto(n: number, ticker: string): string {
  if (clasePar(ticker)) return textoCantidadPar(n, ticker);
  return Number.isInteger(n) ? String(n) : n.toFixed(4).replace(/0+$/, "").replace(/\.$/, "");
}

/** Lo que llevarás del plan tras confirmar (mandan las acciones, como en el servidor). */
function textoPlan(compradas: number, total: number, ticker: string): string {
  if (!(total > 0)) return "";
  if (compradas + toleranciaPlan(total) >= total) return clasePar(ticker) ? "Con esto entras con todo: no te propondré más." : "Con estas acciones entras con todo: no te propondré más.";
  return `Llevarás ${accTexto(compradas, ticker)} de ${accTexto(total, ticker)}${clasePar(ticker) ? "" : " acc."} del plan: te iré proponiendo las que faltan (o pulsa «✋ No pondré más partes»).`;
}

/**
 * De tus operaciones contrarias, cuáles se ofrece cerrar: las de este marco (marcada de entrada) o, si todas son de otro
 * marco o de un portafolio guardado, esas (sin marcar: se guían por lo suyo y no tienes por qué haberlas cerrado).
 */
function contrariasACerrar(o: ObjetivoEntrada | null, marco: string): { lista: PosicionBasico[]; propias: boolean } {
  const c = o?.tipo === "nueva" ? o.contraria : null;
  const todas = c ? c.suyas ?? [c] : [];
  const propias = todas.filter((p) => (p.marco ?? marco) === marco && !p.de_portafolio);
  return propias.length ? { lista: propias, propias: true } : { lista: todas, propias: false };
}

/** «✅ Entré»: confirma con un clic lo que ya hiciste en tu broker (todo viene rellenado desde el plan). */
export function ConfirmarEntrada({
  objetivo,
  datos,
  marco,
  onCerrar,
  onHecho,
}: {
  objetivo: ObjetivoEntrada | null;
  datos: RadarResponse | null;
  marco: string;
  onCerrar: () => void;
  onHecho: (mensaje: string) => void;
}) {
  // Lo que se ve en el campo: si se borra queda vacío y cuenta como 0. Con un 0 dentro, al escribir 123.40 quedaba 12340.
  const [accionesCampo, setAcciones] = useState<number | string>(0);
  const [precioCampo, setPrecio] = useState<number | string>(0);
  const acciones = Number(accionesCampo) || 0;
  const precio = Number(precioCampo) || 0;
  const [aceptoLimite, setAceptoLimite] = useState(false);
  const [guardando, setGuardando] = useState(false);
  const [comisionCampo, setComision] = useState<number | string>(0);
  const [error, setError] = useState<string | null>(null);
  // La operación ya no es la que se ve aquí (se apuntó en otra pestaña o en un intento anterior): no se puede repetir.
  const [cambiada, setCambiada] = useState(false);
  const [cerrarContraria, setCerrarContraria] = useState(true);
  // ⚖️ Apalancamiento de una entrada nueva (en divisas se propone ×30).
  const [apal, setApal] = useState(1);
  // Contrarias ya cerradas en este intento (si el registro falla y reintentas, no se cierran dos veces).
  const cerradasRef = useRef<Set<string>>(new Set());

  useEffect(() => {
    if (!objetivo) return;
    setAcciones(objetivo.acciones);
    setPrecio(objetivo.precio);
    setAceptoLimite(false);
    setError(null);
    setCambiada(false);
    setCerrarContraria(contrariasACerrar(objetivo, marco).propias);
    setApal(apalancamientoPorDefecto(objetivo.tipo === "nueva" ? objetivo.ticker : ""));
    cerradasRef.current = new Set();
  }, [objetivo, marco]);

  if (!objetivo) return null;
  const ticker = objetivo.tipo === "nueva" ? objetivo.ticker : objetivo.pos.ticker;
  const direccion = objetivo.tipo === "nueva" ? objetivo.direccion : objetivo.pos.direccion;
  const verbo = direccion === "COMPRA" ? "Compraste" : "Vendiste en corto";
  const fracc = datos?.permitir_fraccionadas ?? false;
  const enReplay = datos?.modo_replay ?? false;
  const ficticia = enReplay && (datos?.replay_operaciones_ficticias ?? false);
  const bloqueadoReplay = enReplay && !ficticia;
  const limite = !ficticia && (datos?.limite_diario_alcanzado ?? false);
  const contraria = objetivo.tipo === "nueva" ? objetivo.contraria ?? null : null;
  const { lista: aCerrar, propias: contrariaDelMarco } = contrariasACerrar(objetivo, marco);
  // La posición a la que se suma: de varias del mismo activo, la del plan.
  const destino = objetivo.tipo === "parte" ? objetivo.pos.suyas?.[0] ?? objetivo.pos : null;
  // Con las fraccionadas apagadas, una operación que ya las tiene se completa con ellas: se ven las que se registran.
  const conDecimales =
    fracc || !Number.isInteger(objetivo.acciones) || (destino != null && !Number.isInteger(Number(destino.cantidad)));
  const pasaDelStop =
    destino?.sl != null && precio > 0 && (direccion === "COMPRA" ? precio <= destino.sl : precio >= destino.sl);
  const listo = !cambiada && !bloqueadoReplay && acciones > 0 && precio > 0 && (!limite || aceptoLimite);

  const enviar = async (ignorarLimites: boolean) => {
    setGuardando(true);
    setError(null);
    try {
      if (contraria && cerrarContraria) {
        for (const { id } of aCerrar) {
          if (cerradasRef.current.has(id)) continue;
          try {
            await cerrarPosicionApi(id, {
              precio_salida: precio,
              motivo_cierre: "Manual",
              nota: "Cerrada al entrar en la señal contraria",
            });
          } catch (e) {
            // 404: ya estaba cerrada, así que no impide registrar la nueva.
            if (!(e instanceof ErrorApi && e.status === 404)) throw e;
          }
          cerradasRef.current.add(id);
        }
      }
      const comun = {
        origen: "basico" as const,
        ticker,
        direccion: direccion === "COMPRA" ? ("LONG" as const) : ("SHORT" as const),
        precio_entrada: precio,
        cantidad: acciones,
        marco,
        entrada_ts: ficticia ? datos?.replay_ts_iso || null : null,
        ficticia,
        permitir_fuera_mercado: true,
        ignorar_limites_riesgo: ignorarLimites,
        comision: comisionEnviada(comisionCampo),
      };
      const r =
        objetivo.tipo === "nueva"
          ? await registrarPosicion({
              ...comun,
              sl: objetivo.sl,
              tp: objetivo.tp,
              setup: objetivo.setup || "-",
              plan_entrada: objetivo.plan,
              salida_por_partes: objetivo.salidaPorPartes,
              apalancamiento: apal,
            })
          : await registrarPosicion({
              ...comun,
              promediar_pos_id: objetivo.pos.id,
              parte_plan: objetivo.parte,
              tenia: Number(destino?.cantidad),
            });
      avisarPosicionesCambiadas();
      window.dispatchEvent(new CustomEvent("warren:config-actualizada"));
      onHecho(r.mensaje || `✅ ${ticker} registrada.`);
    } catch (e) {
      const motivo = e instanceof Error ? e.message : "No se pudo registrar.";
      const yaNoEs = e instanceof ErrorApi && e.status === 409;
      setCambiada(yaNoEs);
      if (cerradasRef.current.size || yaNoEs) avisarPosicionesCambiadas(); // Las tarjetas de detrás, al día.
      if (cerradasRef.current.size) window.dispatchEvent(new CustomEvent("warren:config-actualizada"));
      setError(cerradasRef.current.size ? `${motivo} Tu operación anterior sí ha quedado cerrada.` : motivo);
    } finally {
      setGuardando(false);
    }
  };

  const totalTras =
    objetivo.tipo === "parte" ? Number(objetivo.pos.cantidad) + acciones : 0;
  const medioTras =
    objetivo.tipo === "parte" && totalTras > 0
      ? (Number(objetivo.pos.cantidad) * Number(objetivo.pos.precio_entrada) + acciones * precio) / totalTras
      : null;

  return (
    <Modal
      opened
      onClose={onCerrar}
      title={
        objetivo.tipo === "nueva"
          ? `✅ Confirmar entrada en ${ticker}`
          : objetivo.parte == null
            ? clasePar(ticker) ? `➕ Añadir a ${ticker}` : `➕ Añadir acciones a ${ticker}`
            : `✅ Confirmar parte ${objetivo.parte} de ${objetivo.partes} en ${ticker}`
      }
      size="md"
    >
      <Stack gap="sm">
        {bloqueadoReplay ? (
          <Alert color="violet" variant="light">
            ⏪ Estás en Modo Replay sin operaciones ficticias: activa 🧪 Operaciones ficticias en Ajustes → Modo Replay
            para practicar.
          </Alert>
        ) : null}
        {ficticia ? (
          <Badge color="grape" variant="light">
            🧪 Ficticia (Replay)
          </Badge>
        ) : null}
        {contraria ? (
          <Alert color="orange" variant="light" p="xs">
            <Checkbox
              size="xs"
              checked={cerrarContraria}
              onChange={(e) => setCerrarContraria(e.currentTarget.checked)}
              label={`Cerré mi ${contraria.direccion === "COMPRA" ? "compra" : "venta en corto"} de ${ticker} (${accTexto(
                aCerrar.reduce((s, p) => s + Number(p.cantidad), 0), ticker,
              )}${clasePar(ticker) ? "" : " acc."}) a este mismo precio`}
            />
            <Text size="xs" c="dimmed" mt={4}>
              {contrariaDelMarco
                ? "Muchos brokers no dejan tener compra y venta a la vez: entrar al revés cierra la anterior. Desmárcalo si la mantienes abierta."
                : `Esa operación es de ${origenPosicion(aCerrar)}, no de esta señal de ${marco}. Márcalo solo si también la cerraste: muchos brokers no dejan tener compra y venta a la vez.`}
            </Text>
          </Alert>
        ) : null}
        <Text size="sm">
          {objetivo.tipo === "nueva"
            ? `${verbo} ${ticker} en tu broker? Confírmalo con lo que te llenaron:`
            : `Se suma a tu posición de ${ticker} con el mismo Stop.`}
        </Text>
        <SimpleGrid cols={2} spacing="xs">
          <CampoCantidad
            ticker={ticker}
            min={0}
            decimalScale={conDecimales ? 4 : 0}
            value={accionesCampo}
            onChange={setAcciones}
            data-autofocus
          />
          <NumberInput
            label="Precio"
            min={0.01}
            step={0.05}
            decimalScale={2}
            prefix={textoPrecio(1, ticker).startsWith("$") ? "$" : undefined}
            {...campoPrecio(ticker, precio)}
            value={precioCampo}
            onChange={setPrecio}
          />
        </SimpleGrid>
        <CampoComision valor={comisionCampo} onChange={setComision} size="sm" />
        {objetivo.tipo === "nueva" ? (
          <CampoApalancamiento
            valor={apal}
            onChange={setApal}
            ticker={ticker}
            precio={precio}
            sl={objetivo.sl ?? 0}
            direccion={direccion === "COMPRA" ? "LONG" : "SHORT"}
            valorUsd={precio * acciones}
          />
        ) : null}
        {objetivo.tipo === "nueva" ? (
          <Text size="xs" c="dimmed">
            Stop <b>{dinero(objetivo.sl, ticker)}</b> · Objetivo <b>{dinero(objetivo.tp, ticker)}</b>
            {(() => {
              const total = objetivo.accionesPartes.reduce((s, x) => s + x, 0);
              return objetivo.partes > 1 || acciones < total ? ` · ${textoPlan(acciones, total, ticker)}` : "";
            })()}
          </Text>
        ) : (
          <Text size="xs" c="dimmed">
            Quedarás con <b>{accTexto(totalTras, ticker)}</b>{clasePar(ticker) ? "" : " acciones"} a un precio medio de{" "}
            <b>{dinero(medioTras, ticker)}</b>.
            {objetivo.parte != null && typeof objetivo.pos.compradas === "number" && typeof objetivo.pos.total === "number"
              ? ` ${textoPlan(objetivo.pos.compradas + acciones, objetivo.pos.total, ticker)}`
              : ""}
          </Text>
        )}
        {pasaDelStop ? (
          <Alert color="orange" variant="light" p="xs">
            <Text size="xs">
              ⚠️ Ese precio ya ha pasado tu Stop ({dinero(destino?.sl, ticker)}): según tu plan tocaría salir, no añadir más.
              Revisa que sea el que te llenaron.
            </Text>
          </Alert>
        ) : null}
        {limite ? (
          <Alert color="red" variant="light" p="xs">
            <Stack gap={6}>
              <Text size="xs">
                🛑 Has llegado a tu límite de hoy: {(datos?.limite_diario_motivos ?? []).join(" · ")}.
              </Text>
              <Checkbox
                size="xs"
                label="Lo sé, registrar igualmente"
                checked={aceptoLimite}
                onChange={(e) => setAceptoLimite(e.currentTarget.checked)}
              />
            </Stack>
          </Alert>
        ) : null}
        {error ? (
          <Alert color="red" variant="light" p="xs">
            <Stack gap={6}>
              <Text size="xs">{error}</Text>
              {cambiada ? null : (
                <Button size="compact-xs" variant="light" color="red" loading={guardando} onClick={() => void enviar(true)}>
                  Registrar de todos modos
                </Button>
              )}
            </Stack>
          </Alert>
        ) : null}
        <Group justify="flex-end">
          <Button variant="subtle" color="gray" onClick={onCerrar}>
            Cancelar
          </Button>
          <Button color="teal" disabled={!listo} loading={guardando} onClick={() => void enviar(false)}>
            ✅ Confirmar
          </Button>
        </Group>
      </Stack>
    </Modal>
  );
}
