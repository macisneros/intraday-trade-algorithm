import { Alert, Autocomplete, Button, Group, Loader, Paper, SegmentedControl, Select, Stack, Text, TextInput, Textarea, Title } from '@mantine/core';
import { useEffect, useState } from 'react';
import { AjustesIA } from './AjustesIA';
import { TarjetaAnalisis } from './TarjetaAnalisis';
import { NOMBRE_TIPO, costeDe, dolares, estaLista, resumenAciertos } from './formato';
import type { PeticionAnalisis, TipoAnalisis } from './pedirAnalisis';
import type { EstadoPanelIA } from './useIA';

/** El análisis que se va a pedir: aquí se elige activo y dirección, y solo se paga al pulsar «Analizar». */
function NuevoAnalisis({ ia, peticion, listo }: { ia: EstadoPanelIA; peticion: PeticionAnalisis; listo: boolean }) {
  const [motivo, setMotivo] = useState('');
  const cambiar = (parcial: Partial<PeticionAnalisis>) => ia.setPeticion({ ...peticion, ...parcial });
  const pensando = ia.ocupado === 'nuevo';
  const falta = peticion.tipo === 'entrada' && !peticion.ticker?.trim();
  const lanzar = (aFondo: boolean) => void ia.analizar(peticion, motivo.trim(), aFondo);
  return (
    <Paper withBorder p="xs" component="section" aria-label="Nuevo análisis">
      <Stack gap="xs">
        <Group justify="space-between">
          <Text size="sm" fw={700}>
            {NOMBRE_TIPO[peticion.tipo]}
            {peticion.activos ? `: ${peticion.activos.length > 8 ? `${peticion.activos.length} activos` : peticion.activos.map((a) => `${a.ticker} (${a.direccion === 'SHORT' ? 'venta' : 'compra'})`).join(', ')}` : ''}
            {peticion.tipo === 'posicion' ? `: ${peticion.ticker ?? ''}` : ''}
          </Text>
          <Button size="compact-xs" variant="subtle" color="gray" disabled={pensando} onClick={() => ia.setPeticion(null)}>
            Quitar
          </Button>
        </Group>
        {peticion.tipo === 'entrada' ? (
          <>
            <Autocomplete
              label="Activo"
              placeholder="SMCI"
              data={peticion.opciones ?? []}
              limit={12}
              value={peticion.ticker ?? ''}
              disabled={pensando}
              onChange={(v) => cambiar({ ticker: v.toUpperCase() })}
            />
            <SegmentedControl
              aria-label="Dirección"
              value={peticion.direccion ?? 'LONG'}
              disabled={pensando}
              onChange={(v) => cambiar({ direccion: v as 'LONG' | 'SHORT' })}
              data={[
                { value: 'LONG', label: 'Comprar' },
                { value: 'SHORT', label: 'Vender' },
              ]}
            />
          </>
        ) : null}
        <Textarea
          label={
            peticion.tipo === 'entrada'
              ? '¿Por qué quieres entrar? (opcional)'
              : peticion.tipo === 'posicion'
                ? '¿Por qué entraste, o qué te preocupa? (opcional)'
                : '¿Algo que quieras que mire? (opcional)'
          }
          autosize
          minRows={2}
          maxRows={6}
          maxLength={600}
          value={motivo}
          disabled={pensando}
          onChange={(e) => setMotivo(e.currentTarget.value)}
        />
        <Group gap="xs">
          <Button size="compact-sm" loading={pensando} disabled={!listo || falta || ia.ocupado !== null} onClick={() => lanzar(false)}>
            {peticion.activos ? `Comparar los ${peticion.activos.length}` : 'Analizar'}
          </Button>
          <Button size="compact-sm" variant="light" disabled={!listo || falta || ia.ocupado !== null} onClick={() => lanzar(true)}>
            {peticion.activos ? 'Comparar a fondo' : 'Analizar a fondo'}
          </Button>
        </Group>
        {listo ? null : (
          <Text size="xs" c="orange">
            La IA está apagada: enciende «Usar la IA», aquí arriba.
          </Text>
        )}
        <Text size="xs" c="dimmed">
          {pensando
            ? 'Claude está leyendo los datos. Puedes cerrar el panel: la respuesta queda en el historial.'
            : `Suele costar unos ${costeDe(peticion.activos?.length ?? 1)}; a fondo, varias veces más y tarda más.`}
        </Text>
      </Stack>
    </Paper>
  );
}

export function PanelIA({ ia }: { ia: EstadoPanelIA }) {
  const { estado, peticion } = ia;
  const listo = estaLista(estado);
  const [verAjustes, setVerAjustes] = useState(false);
  const [activo, setActivo] = useState(ia.filtroActivo);
  useEffect(() => setActivo(ia.filtroActivo), [ia.filtroActivo]);
  const aciertos = estado ? resumenAciertos(estado.aciertos) : [];
  const sinClave = estado?.cuenta === 'ninguna' || estado?.cuenta === 'danada';
  const conAjustes = estado && (verAjustes || !listo);

  return (
    <Stack gap="sm">
      <Group justify="space-between" wrap="nowrap">
        <Title order={5}>🤖 Análisis con IA</Title>
        {listo ? (
          <Button size="compact-xs" variant={verAjustes ? 'filled' : 'light'} color="gray" aria-expanded={verAjustes} onClick={() => setVerAjustes((x) => !x)}>
            ⚙️ Ajustes
          </Button>
        ) : null}
      </Group>
      {estado ? (
        <Text size="xs" c="dimmed">
          {estado.modelo} · este mes, {dolares(estado.gastado)} de {dolares(estado.tope)}
        </Text>
      ) : null}
      {ia.error ? (
        <Alert color="red" variant="light" py={6} withCloseButton onClose={() => ia.setError('')}>
          {ia.error}
        </Alert>
      ) : null}
      {conAjustes ? <AjustesIA estado={estado} onEstado={ia.setEstado} /> : null}
      {sinClave ? (
        <Text size="sm">Después podrás analizar{peticion?.ticker ? ` ${peticion.ticker}` : ''} aquí mismo.</Text>
      ) : peticion ? (
        // Otra petición empieza con su motivo en blanco.
        <NuevoAnalisis key={`${peticion.tipo}|${peticion.posId ?? ''}`} ia={ia} peticion={peticion} listo={listo} />
      ) : (
        <Button variant="light" size="compact-sm" disabled={!listo} onClick={() => ia.setPeticion({ tipo: 'entrada', direccion: 'LONG' })}>
          ➕ Analizar una entrada
        </Button>
      )}
      <Text size="xs" c="dimmed">
        Es una opinión sobre los datos de la app, y puede equivocarse. Decides tú: la IA no compra, no vende ni cambia tus ajustes.
      </Text>

      {sinClave && !ia.lista.length ? null : (
        <>
          <Title order={6}>Historial</Title>
          {aciertos.map((l) => (
            <Text key={l} size="xs" c="dimmed">
              {l}
            </Text>
          ))}
          <Group gap="xs" grow>
            <Select
              aria-label="Tipo de análisis"
              size="xs"
              data={[{ value: '', label: 'Todos' }, ...Object.entries(NOMBRE_TIPO).map(([value, label]) => ({ value, label }))]}
              value={ia.filtroTipo}
              allowDeselect={false}
              onChange={(v) => ia.setFiltroTipo((v ?? '') as TipoAnalisis | '')}
            />
            <TextInput
              aria-label="Activo del historial"
              size="xs"
              placeholder="Activo"
              value={activo}
              onChange={(e) => setActivo(e.currentTarget.value.toUpperCase())}
              onBlur={() => ia.setFiltroActivo(activo.trim())}
              onKeyDown={(e) => {
                if (e.key === 'Enter') ia.setFiltroActivo(activo.trim());
              }}
            />
          </Group>
          {ia.lista.map((a) => (
            <TarjetaAnalisis
              key={a.id}
              a={a}
              abierto={ia.desplegado === a.id}
              onAlternar={() => ia.setDesplegado(ia.desplegado === a.id ? null : a.id)}
              pensando={ia.ocupado === a.id}
              ocupada={ia.ocupado !== null || !listo}
              onPreguntar={(t) => ia.preguntar(a.id, t)}
              onBorrar={() => void ia.borrar(a.id)}
            />
          ))}
          {ia.cargando ? <Loader size="xs" /> : null}
          {!ia.cargando && !ia.lista.length ? (
            <Text size="sm" c="dimmed">
              {ia.filtroTipo || ia.filtroActivo ? 'No hay análisis con ese filtro.' : 'Aún no hay análisis. Pulsa «🤖 Analizar con IA» en el Gráfico, en una posición abierta o en el Diario, o compara varios activos desde el Radar.'}
            </Text>
          ) : null}
          {ia.lista.length > 0 && ia.lista.length < ia.total ? (
            <Button size="compact-xs" variant="subtle" loading={ia.cargando} onClick={ia.verMas}>
              Ver más ({ia.total - ia.lista.length})
            </Button>
          ) : null}
        </>
      )}
    </Stack>
  );
}
