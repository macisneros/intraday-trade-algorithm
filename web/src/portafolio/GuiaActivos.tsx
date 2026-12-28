import { tamanoDe, TAMANOS } from './tamano';

/** Qué suele pasar según cuántos activos lleva una cartera, con el tamaño del portafolio a la vista (`n`) marcado. */
export function GuiaActivos({ n }: { n: number }) {
  const tuyo = tamanoDe(n);
  return (
    <>
      <table aria-label="Qué suele pasar según cuántos activos" style={{ borderSpacing: '0 4px' }}>
        <tbody>
          {TAMANOS.map((t) => (
            <tr key={t.desde} aria-current={t === tuyo || undefined} style={{ fontWeight: t === tuyo ? 700 : 400, verticalAlign: 'top' }}>
              <td style={{ whiteSpace: 'nowrap', paddingRight: 12 }}>
                {t === tuyo ? '👉 ' : ''}
                {t.nombre}
              </td>
              <td style={{ whiteSpace: 'nowrap', paddingRight: 12 }}>{t.activos}</td>
              <td>{t.pasa}</td>
            </tr>
          ))}
        </tbody>
      </table>
      Es una guía general: también cuenta que no se muevan igual.
    </>
  );
}
