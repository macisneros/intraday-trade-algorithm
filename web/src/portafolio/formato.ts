import type { PortafolioResponse } from '../api/tipos';

export function fmtDinero(v: number | null | undefined): string {
  if (v === null || v === undefined || !Number.isFinite(v)) return '-';
  return `$${v.toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
}

/** Los mismos avisos que la pestaña de Streamlit, con su texto (en mini-markdown). */
export function avisosPortafolio(datos: PortafolioResponse): string[] {
  const r = datos.resumen;
  if (!r || !(r.n_activos ?? 0)) return [];
  const avisos: string[] = [];
  const nSec = (r.sectores_cubiertos ?? []).length;
  if (nSec < 3) {
    avisos.push(
      nSec
        ? `Solo ${nSec} ${nSec === 1 ? 'sector' : 'sectores'} con veredicto: la diversificación es baja.`
        : 'Ningún sector con veredicto: los activos elegidos son índices o no tienen sector.',
    );
  }
  for (const s of r.concentrados ?? []) {
    avisos.push(`**${s}** concentra el ${Math.round((r.pct_por_sector ?? {})[s] ?? 0)}% del riesgo del portafolio.`);
  }
  if (datos.gestion_riesgo_activa && r.supera_capital) {
    avisos.push(
      `Abrir todo requiere ${fmtDinero(r.inversion_total)}, más que tu capital (${fmtDinero(datos.capital)}): ` +
        'tendrías que elegir solo algunos.',
    );
  }
  return avisos;
}
