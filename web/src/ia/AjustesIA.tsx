import { Alert, Anchor, Button, Group, NumberInput, PasswordInput, Stack, Switch, Text } from '@mantine/core';
import { useState } from 'react';
import { guardarAjustesIA, guardarClaveIA, quitarClaveIA } from '../api/cliente';
import type { EstadoIA } from '../api/tipos';

const CUENTAS: Record<EstadoIA['cuenta'], string> = {
  propia: '✅ Hay una clave puesta: los análisis se cobran a la cuenta de esa clave.',
  equipo: 'ℹ️ Sin clave propia: los análisis se cobran a la cuenta de Claude que ya está conectada en este equipo. Si no es la tuya, pon tu clave.',
  ninguna: 'Falta tu clave para poder usarla.',
  danada: 'La clave guardada no se puede leer: ponla otra vez.',
};

/** ⚙️ De quién se gasta, cuánto como mucho y qué se envía. La clave solo se escribe: la app nunca la devuelve. */
export function AjustesIA({ estado, onEstado }: { estado: EstadoIA; onEstado: (e: EstadoIA) => void }) {
  // Sin clave no se puede hacer nada más: solo se enseña ese paso.
  const sinClave = estado.cuenta === 'ninguna' || estado.cuenta === 'danada';
  const [clave, setClave] = useState('');
  const [tope, setTope] = useState<number | string>(estado.tope);
  const [ocupado, setOcupado] = useState(false);
  const [error, setError] = useState('');

  const hacer = async (llamada: () => Promise<EstadoIA>, alAcabar?: () => void) => {
    setOcupado(true);
    setError('');
    try {
      onEstado(await llamada());
      alAcabar?.();
    } catch (e) {
      setError(e instanceof Error ? e.message : 'No se pudo guardar.');
    } finally {
      setOcupado(false);
    }
  };

  const guardarTope = () => {
    const n = Number(tope);
    if (tope === '' || !Number.isFinite(n)) setTope(estado.tope);
    else if (n !== estado.tope) void hacer(() => guardarAjustesIA({ tope: n }));
  };

  return (
    <Stack gap="sm">
      {sinClave ? (
        <>
          <Text size="sm" fw={700}>
            Primer paso: conecta tu cuenta de Claude
          </Text>
          <ol style={{ margin: 0, paddingLeft: 20, fontSize: 14, lineHeight: 1.5 }}>
            <li>
              Entra en{' '}
              <Anchor href="https://platform.claude.com/" target="_blank" rel="noreferrer" size="sm">
                platform.claude.com
              </Anchor>{' '}
              y regístrate. Es una cuenta aparte de claude.ai: no gasta tu límite semanal.
            </li>
            <li>En «Billing», añade saldo.</li>
            <li>En «API keys», crea una clave y cópiala. Empieza por «sk-ant-».</li>
            <li>Pégala aquí debajo y pulsa «Comprobar y guardar».</li>
          </ol>
        </>
      ) : (
        <Switch
          label="Usar la IA"
          checked={estado.activada}
          disabled={ocupado}
          onChange={(e) => {
            const activada = e.currentTarget.checked;
            void hacer(() => guardarAjustesIA({ activada }));
          }}
        />
      )}

      <form
        onSubmit={(e) => {
          e.preventDefault();
          // Quien pone su clave es para usarla.
          if (clave.trim()) void hacer(async () => { await guardarClaveIA(clave.trim()); return guardarAjustesIA({ activada: true }); }, () => setClave(''));
        }}
      >
        <Stack gap={6}>
          <PasswordInput
            label="🔑 Tu clave de la Consola de Claude"
            description="Cada persona pone la suya en su copia de la app. Se guarda solo en este equipo y no se vuelve a mostrar ni se exporta."
            placeholder={estado.cuenta === 'propia' ? 'Escribe otra para cambiarla' : 'sk-ant-…'}
            value={clave}
            onChange={(e) => setClave(e.currentTarget.value)}
            autoComplete="off"
            spellCheck={false}
          />
          <Text size="xs" c={sinClave ? 'orange' : 'dimmed'}>
            {CUENTAS[estado.cuenta]}
          </Text>
          <Group gap="xs">
            <Button type="submit" size="compact-sm" loading={ocupado} disabled={!clave.trim()}>
              Comprobar y guardar
            </Button>
            {estado.cuenta === 'propia' || estado.cuenta === 'danada' ? (
              <Button size="compact-sm" variant="subtle" color="red" disabled={ocupado} onClick={() => void hacer(quitarClaveIA)}>
                Quitar la clave
              </Button>
            ) : null}
          </Group>
        </Stack>
      </form>
      {error ? (
        <Alert color="red" variant="light" py={6}>
          {error}
        </Alert>
      ) : null}

      <Text size="xs" c="dimmed">
        Con saldo de prepago y la recarga automática apagada, nunca se cobra más de lo que pusiste.
      </Text>

      {sinClave ? null : (
        <NumberInput
          label="Tope al mes ($)"
          description="Si el siguiente análisis pudiera pasarse, no se hace. Cuenta aparte por cada clave y empieza de cero cada mes."
          value={tope}
          onChange={setTope}
          onBlur={guardarTope}
          onKeyDown={(e) => {
            if (e.key === 'Enter') e.currentTarget.blur();
          }}
          min={0}
          max={200}
          decimalScale={2}
          disabled={ocupado}
        />
      )}

      <Text size="xs" c="dimmed">
        <b>Qué se envía a Claude, solo al pulsar «Analizar»:</b> el activo, sus señales, niveles, velas y eventos, cómo van el mercado y su sector, sus titulares de Yahoo, qué otras posiciones tienes abiertas (solo el activo y
        si es compra o venta), los niveles de tu operación, tus
        resultados en % y lo que escribas. Nunca tu capital, tus acciones, lo ganado en dinero ni tu nombre, salvo lo que se vea en la imagen de una orden que mandes leer. Anthropic guarda lo enviado 30 días.
      </Text>
    </Stack>
  );
}
