import { useEffect, useState } from 'react';
import { Loader, Stack, Text } from '@mantine/core';
import { obtenerCampanaCerrado, obtenerCapturaPortafolio } from '../api/cliente';
import type { CapturaPortafolio, ComoVa, MesesReparto } from '../api/tipos';
import { Captura } from './CapturasPortafolio';

const nada = async () => undefined;

/** 🏁 Lo que se guardó de un portafolio ya cerrado, para el histórico del Diario. Se pide al abrirlo. */
export default function DetalleCerrado({ id, va, gestionActiva }: { id: string; va: ComoVa | undefined; gestionActiva: boolean }) {
  const [c, setC] = useState<CapturaPortafolio | null>(null);
  // Aparte: puede tardar algo más, y lo demás no la espera.
  const [campana, setCampana] = useState<{ id: string; meses?: MesesReparto | null }>({ id });
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    const ctrl = new AbortController();
    obtenerCapturaPortafolio(id, ctrl.signal)
      .then((r) => {
        if (ctrl.signal.aborted) return;
        setC(r);
        setError(r ? null : 'Ese portafolio ya no está guardado.');
      })
      .catch((e) => !ctrl.signal.aborted && setError(e instanceof Error ? e.message : 'No se pudo cargar.'));
    obtenerCampanaCerrado(id, ctrl.signal)
      .then((r) => !ctrl.signal.aborted && setCampana({ id, meses: r.meses }))
      .catch(() => undefined);
    return () => ctrl.abort();
  }, [id]);
  if (error) {
    return (
      <Text size="sm" c="red">
        {error}
      </Text>
    );
  }
  if (!c) return <Loader size="xs" />;
  return (
    <Stack gap="xs" p="xs">
      <Text size="sm" c="dimmed">
        Guardado el {c.fecha} NY{c.cerrado ? ` · Cerrado el ${c.cerrado.slice(0, 10).split('-').reverse().join('/')}` : ''}
      </Text>
      <Captura c={c} meses={campana.id === id ? campana.meses : undefined} refresco={null} va={va} gestionActiva={gestionActiva} cambios={0} onCambio={nada} />
    </Stack>
  );
}
