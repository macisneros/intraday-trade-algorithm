import { Badge, Button, Collapse, Group, Paper, Stack, Text, Textarea, UnstyledButton } from '@mantine/core';
import { Fragment, useState } from 'react';
import type { AnalisisIA } from '../api/tipos';
import { verActivoEnGrafico } from '../grafico/pedirActivo';
import { pedirAnalisis } from './pedirAnalisis';
import { CONCLUSION, NOMBRE_TIPO, comoAcabo, cuando, dolares } from './formato';

function Lista({ titulo, puntos }: { titulo: string; puntos?: string[] }) {
  if (!puntos?.length) return null;
  return (
    <div>
      <Text size="sm" fw={600}>
        {titulo}
      </Text>
      <ul style={{ margin: '2px 0 0', paddingLeft: 18 }}>
        {puntos.map((p, i) => (
          <li key={i}>
            <Text size="sm">{p}</Text>
          </li>
        ))}
      </ul>
    </div>
  );
}

function Punto({ titulo, texto }: { titulo: string; texto?: string }) {
  return texto ? (
    <div>
      <Text size="sm" fw={600}>
        {titulo}
      </Text>
      <Text size="sm">{texto}</Text>
    </div>
  ) : null;
}

interface Props {
  a: AnalisisIA;
  abierto: boolean;
  onAlternar: () => void;
  /** Esta tarjeta espera respuesta / la IA está con otra cosa. */
  pensando: boolean;
  ocupada: boolean;
  onPreguntar: (texto: string) => Promise<boolean>;
  onBorrar: () => void;
}

export function TarjetaAnalisis({ a, abierto, onAlternar, pensando, ocupada, onPreguntar, onBorrar }: Props) {
  const [pregunta, setPregunta] = useState('');
  const [verMas, setVerMas] = useState(false);
  const [confirmar, setConfirmar] = useState(false);
  const r = a.respuesta;
  const c = r.conclusion ? CONCLUSION[r.conclusion] : null;
  const titulo = a.tipo === 'diario' ? '📒 Tu Diario' : a.tipo === 'comparar' ? `⚖️ ${a.ticker.split(',').length > 5 ? `${a.ticker.split(',').length} activos` : a.ticker.split(',').join(' · ')} · ${a.marco}` : `${a.ticker} · ${a.direccion === 'SHORT' ? 'Venta' : 'Compra'} · ${a.marco}`;
  const mejor = r.mejor === 'ninguna' ? { texto: 'Ninguna clara', color: 'gray' } : r.mejor ? { texto: `Mejor: ${r.mejor}`, color: 'teal' } : null;
  const enviar = async () => {
    const texto = pregunta.trim();
    if (texto && (await onPreguntar(texto))) setPregunta('');
  };

  return (
    <Paper withBorder p="xs" component="article" aria-label={`${NOMBRE_TIPO[a.tipo]}: ${titulo}`}>
      <Stack gap={6}>
        <UnstyledButton onClick={onAlternar} aria-expanded={abierto}>
          <Group justify="space-between" gap={6} wrap="nowrap">
            <Text size="sm" fw={700}>
              {titulo}
            </Text>
            {c ? (
              <Badge color={c.color} variant="light" style={{ flexShrink: 0 }}>
                {c.texto}
              </Badge>
            ) : mejor ? (
              <Badge color={mejor.color} variant="light" style={{ flexShrink: 0 }}>
                {mejor.texto}
              </Badge>
            ) : null}
          </Group>
          <Text size="xs" c="dimmed">
            {NOMBRE_TIPO[a.tipo]} · {cuando(a.creado)}
            {a.seguimiento.precio ? ` · a $${a.seguimiento.precio}` : ''}
            {r.seguridad ? ` · seguridad ${r.seguridad}` : ''}
          </Text>
          <Text size="sm" mt={4} lineClamp={abierto ? undefined : 2}>
            {r.resumen}
          </Text>
        </UnstyledButton>
        {comoAcabo(a).map((l) => (
          <Text key={l} size="xs" c="teal">
            {l}
          </Text>
        ))}
        {abierto ? (
          <Stack gap="xs">
            {r.orden?.map((p, i) => (
              <div key={p.activo}>
                <Group justify="space-between" gap={6} wrap="nowrap">
                  <button type="button" className="notif-titulo notif-titulo-enlace" title={`Ver ${p.activo} en el gráfico`} onClick={() => verActivoEnGrafico(p.activo)}>
                    {i + 1}. {p.activo} · {p.direccion === 'SHORT' ? 'Venta' : 'Compra'}
                  </button>
                  {p.conclusion ? (
                    <Badge size="sm" color={CONCLUSION[p.conclusion].color} variant="light" style={{ flexShrink: 0 }}>
                      {CONCLUSION[p.conclusion].texto}
                    </Badge>
                  ) : null}
                </Group>
                <Text size="sm">{p.motivo}</Text>
                <Button
                  size="compact-xs"
                  variant="subtle"
                  color="gray"
                  px={0}
                  title="Lo deja preparado arriba del panel; no gasta nada hasta que pulses «Analizar»"
                  aria-label={`Preparar el análisis completo de ${p.activo}`}
                  onClick={() => pedirAnalisis({ tipo: 'entrada', ticker: p.activo, direccion: p.direccion })}
                >
                  🤖 Análisis completo
                </Button>
              </div>
            ))}
            <Punto titulo="Ojo" texto={r.aviso} />
            {r.demas?.length ? (
              <div>
                <Text size="sm" fw={600}>
                  Los demás, por detrás
                </Text>
                <Text size="xs" c="dimmed">
                  {r.demas.map((d, i) => (
                    <Fragment key={d.activo}>
                      {i ? ', ' : ''}
                      <button type="button" className="ticker-enlace" title={`Ver ${d.activo} en el gráfico`} onClick={() => verActivoEnGrafico(d.activo)}>
                        {d.activo}
                      </button>{' '}
                      ({d.direccion === 'SHORT' ? 'venta' : 'compra'})
                    </Fragment>
                  ))}
                </Text>
              </div>
            ) : null}
            <Punto titulo="Sin velas ahora, no comparados" texto={r.sin_datos?.join(', ')} />
            <Lista titulo="Por qué" puntos={r.razones} />
            <Punto titulo="La otra cara" texto={r.en_contra} />
            <Punto titulo="Qué la cambiaría" texto={r.invalida} />
            <Lista titulo="Lo que va bien" puntos={r.bien} />
            <Lista titulo="Lo que se repite" puntos={r.se_repite} />
            <Lista titulo="Qué corregir en la próxima sesión" puntos={r.corregir} />
            {r.falta?.length || a.motivo ? (
              <>
                <Collapse in={verMas}>
                  <Stack gap="xs">
                    <Lista titulo="Qué falta por saber" puntos={r.falta} />
                    <Punto titulo="Lo que le dijiste" texto={a.motivo} />
                  </Stack>
                </Collapse>
                <Group>
                  <Button size="compact-xs" variant="subtle" color="gray" aria-expanded={verMas} onClick={() => setVerMas((x) => !x)}>
                    {verMas ? 'Ver menos' : 'Ver más'}
                  </Button>
                </Group>
              </>
            ) : null}

            {a.dialogo.map((d, i) => (
              <Paper key={i} p={6} radius="sm" bg={d.quien === 'yo' ? 'dark.5' : 'dark.7'}>
                <Text size="xs" c="dimmed">
                  {d.quien === 'yo' ? 'Tú' : 'IA'}
                </Text>
                <Text size="sm" style={{ whiteSpace: 'pre-wrap' }}>
                  {d.texto}
                </Text>
              </Paper>
            ))}
            <Textarea
              aria-label="Pregunta sobre este análisis"
              placeholder="Pregunta sobre este análisis: ¿y si espero a las 10:30?"
              autosize
              minRows={1}
              maxRows={5}
              maxLength={600}
              value={pregunta}
              onChange={(e) => setPregunta(e.currentTarget.value)}
            />
            <Group gap="xs" justify="space-between">
              <Button size="compact-sm" variant="light" loading={pensando} disabled={ocupada || !pregunta.trim()} onClick={() => void enviar()}>
                Preguntar
              </Button>
              <Text size="xs" c="dimmed">
                Responde con los datos de {cuando(a.creado)}
              </Text>
            </Group>

            <Group gap="xs">
              {confirmar ? (
                <>
                  <Button size="compact-xs" color="red" onClick={onBorrar}>
                    Sí, borrar
                  </Button>
                  <Button size="compact-xs" variant="subtle" color="gray" onClick={() => setConfirmar(false)}>
                    No
                  </Button>
                </>
              ) : (
                <Button size="compact-xs" variant="subtle" color="red" disabled={pensando} onClick={() => setConfirmar(true)}>
                  Borrar
                </Button>
              )}
              <Text size="xs" c="dimmed">
                Costó {dolares(a.coste)}
                {a.a_fondo ? ' · a fondo' : ''}
              </Text>
            </Group>
          </Stack>
        ) : null}
      </Stack>
    </Paper>
  );
}
