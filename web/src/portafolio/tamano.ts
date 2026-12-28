/** Tamaño de un portafolio: desde cuántos activos y qué suele pasar. Es una guía general: no cambia a quién elige la app. */
export const TAMANOS = [
  { desde: 1, nombre: 'Muy pequeño', activos: 'Menos de 5', pasa: 'Una sola mala noticia mueve mucho toda la cartera' },
  { desde: 5, nombre: 'Pequeño', activos: '5 a 9', pasa: 'Cartera concentrada: cada activo pesa mucho' },
  { desde: 10, nombre: 'Mediano', activos: '10 a 20', pasa: 'Lo más común: reparte bastante el riesgo y todavía se puede seguir' },
  { desde: 21, nombre: 'Grande', activos: '21 a 30', pasa: 'Cada activo nuevo ya quita poco riesgo' },
  { desde: 31, nombre: 'Muy grande', activos: 'Más de 30', pasa: 'Se parece a un fondo, con muchas más compras que hacer y seguir' },
];

/** El de un portafolio con `n` activos; sin ninguno, no tiene. */
export const tamanoDe = (n: number) => TAMANOS.filter((t) => n >= t.desde).at(-1);
