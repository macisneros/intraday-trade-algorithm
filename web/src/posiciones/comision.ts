/** El número que se manda a la API: null si no hay comisión. */
export const comisionEnviada = (v: number | string) => (Number(v) > 0 ? Math.round(Number(v) * 100) / 100 : null);
