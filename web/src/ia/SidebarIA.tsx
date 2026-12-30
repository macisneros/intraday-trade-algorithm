import { useEffect, useState } from 'react';
import { EVENTO_PANEL_DERECHO, avisarPanelDerecho } from '../util/panelDerecho';
import { PanelIA } from './PanelIA';
import { EVENTO_PEDIR_ANALISIS, type PeticionAnalisis } from './pedirAnalisis';
import { useIA } from './useIA';

/** Pestaña vertical «IA» en el borde derecho, encima de las otras: los análisis de Claude y su historial. */
export function SidebarIA({ sinEventos }: { sinEventos: boolean }) {
  const [abierto, setAbierto] = useState(false);
  const ia = useIA(abierto);
  const { setPeticion, setError } = ia;

  useEffect(() => {
    const onOtro = (ev: Event) => {
      if ((ev as CustomEvent<string>).detail !== 'ia') setAbierto(false);
    };
    const onPedir = (ev: Event) => {
      setPeticion((ev as CustomEvent<PeticionAnalisis>).detail);
      setError('');
      avisarPanelDerecho('ia');
      setAbierto(true);
    };
    window.addEventListener(EVENTO_PANEL_DERECHO, onOtro);
    window.addEventListener(EVENTO_PEDIR_ANALISIS, onPedir);
    return () => {
      window.removeEventListener(EVENTO_PANEL_DERECHO, onOtro);
      window.removeEventListener(EVENTO_PEDIR_ANALISIS, onPedir);
    };
  }, [setPeticion, setError]);

  useEffect(() => {
    if (!abierto) return;
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key !== 'Escape') return;
      const foco = document.activeElement;
      // Con un campo enfocado, el primer Escape solo sale de él.
      if ((foco instanceof HTMLInputElement || foco instanceof HTMLTextAreaElement) && foco.closest('#warren-ia-sidebar')) foco.blur();
      else setAbierto(false);
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [abierto]);

  return (
    <>
      <button
        type="button"
        className={`notif-pestana-borde ia-pestana-borde${sinEventos ? ' sin-eventos' : ''}`}
        aria-expanded={abierto}
        aria-controls="warren-ia-sidebar"
        aria-label={abierto ? 'Cerrar el panel de IA' : `Análisis con IA${ia.sinVer ? ' (hay uno nuevo)' : ''}`}
        onClick={() => {
          if (!abierto) avisarPanelDerecho('ia');
          setAbierto(!abierto);
        }}
      >
        {abierto ? '✕ Cerrar' : ia.ocupado !== null ? 'IA…' : 'IA'}
        {!abierto && ia.sinVer ? <span className="notif-pestana-nuevas"> ●</span> : null}
      </button>
      {abierto ? (
        <aside id="warren-ia-sidebar" className="notif-sidebar-derecho" aria-label="Análisis con IA">
          <PanelIA ia={ia} />
        </aside>
      ) : null}
    </>
  );
}
