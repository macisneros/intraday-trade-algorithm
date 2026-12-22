import { useEffect, useState } from 'react';
import { EVENTO_PANEL_DERECHO, avisarPanelDerecho } from '../util/panelDerecho';
import { PanelEventos } from './PanelEventos';

/** Pestaña vertical «Eventos» en el borde derecho, encima de «Notificaciones» (solo modo avanzado). */
export function SidebarEventos({ onGuardado }: { onGuardado?: () => void }) {
  const [abierto, setAbierto] = useState(false);

  // Solo un panel derecho a la vez: al abrirse Notificaciones, este se cierra.
  useEffect(() => {
    const onOtro = (ev: Event) => {
      if ((ev as CustomEvent<string>).detail !== 'eventos') setAbierto(false);
    };
    window.addEventListener(EVENTO_PANEL_DERECHO, onOtro);
    return () => window.removeEventListener(EVENTO_PANEL_DERECHO, onOtro);
  }, []);

  useEffect(() => {
    if (!abierto) return;
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key !== 'Escape') return;
      // Con un campo enfocado, el primer Escape solo sale de él (y así se guarda lo escrito).
      const foco = document.activeElement;
      if (foco instanceof HTMLInputElement && foco.closest('#warren-eventos-sidebar')) foco.blur();
      else setAbierto(false);
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [abierto]);

  const alternar = () => {
    if (!abierto) avisarPanelDerecho('eventos');
    setAbierto(!abierto);
  };

  return (
    <>
      <button
        type="button"
        className="notif-pestana-borde eventos-pestana-borde"
        aria-expanded={abierto}
        aria-controls="warren-eventos-sidebar"
        onClick={alternar}
      >
        {abierto ? '✕ Cerrar' : 'Eventos'}
      </button>
      {abierto ? (
        <aside id="warren-eventos-sidebar" className="notif-sidebar-derecho" aria-label="Eventos programados">
          <PanelEventos onGuardado={onGuardado} />
        </aside>
      ) : null}
    </>
  );
}
