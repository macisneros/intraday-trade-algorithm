import { Fragment, type ReactNode } from 'react';

/** Mini-markdown de las ayudas de columna (las mismas que `help=` en Streamlit): **negrita**, *cursiva*, `código` y saltos de línea. */
export function renderAyuda(texto: string): ReactNode {
  return texto.split('\n').map((linea, i, todas) => (
    <Fragment key={i}>
      {renderLinea(linea)}
      {i < todas.length - 1 ? <br /> : null}
    </Fragment>
  ));
}

function renderLinea(linea: string): ReactNode[] {
  const partes = linea.split(/(\*\*[^*]+\*\*|`[^`]+`|\*[^*\s][^*]*\*)/g);
  return partes.map((p, i) => {
    if (p.startsWith('**') && p.endsWith('**') && p.length > 4) return <strong key={i}>{p.slice(2, -2)}</strong>;
    if (p.startsWith('`') && p.endsWith('`') && p.length > 2) return <code key={i}>{p.slice(1, -1)}</code>;
    if (p.startsWith('*') && p.endsWith('*') && p.length > 2) return <em key={i}>{p.slice(1, -1)}</em>;
    return <Fragment key={i}>{p}</Fragment>;
  });
}
