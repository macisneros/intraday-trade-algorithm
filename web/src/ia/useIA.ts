import { useCallback, useEffect, useRef, useState } from 'react';
import { analizarConIA, borrarAnalisisIA, obtenerEstadoIA, obtenerHistorialIA, preguntarIA } from '../api/cliente';
import type { AnalisisIA, EstadoIA, RespuestaAnalisisIA } from '../api/tipos';
import { SIN_FILTROS, type FiltrosIA } from './formato';
import type { PeticionAnalisis } from './pedirAnalisis';

const POR_TANDA = 15;
const mensaje = (e: unknown) => (e instanceof Error ? e.message : 'No se pudo completar.');

/** El estado del panel «IA». Vive en la pestaña y no en el panel: un análisis en marcha sigue aunque se cierre. */
export function useIA(abierto: boolean) {
  const [estado, setEstado] = useState<EstadoIA | null>(null);
  const [lista, setLista] = useState<AnalisisIA[]>([]);
  const [total, setTotal] = useState(0);
  const [activos, setActivos] = useState<string[]>([]);
  const [cargando, setCargando] = useState(false);
  const [error, setError] = useState('');
  const [filtros, setFiltros] = useState<FiltrosIA>(SIN_FILTROS);
  const [peticion, setPeticion] = useState<PeticionAnalisis | null>(null);
  const [desplegado, setDesplegado] = useState<number | null>(null);
  /** Qué espera respuesta: 'nuevo' o el id del análisis sobre el que se pregunta. */
  const [ocupado, setOcupado] = useState<'nuevo' | number | null>(null);
  const [sinVer, setSinVer] = useState(false);
  const abiertoRef = useRef(abierto);
  abiertoRef.current = abierto;
  const lecturaRef = useRef(0);

  const cargar = useCallback(
    async (antesDe = 0) => {
      const yo = ++lecturaRef.current;
      setCargando(true);
      try {
        const r = await obtenerHistorialIA(filtros, POR_TANDA, antesDe);
        if (yo !== lecturaRef.current) return;
        setEstado(r.estado);
        setTotal(r.total);
        setActivos(r.activos ?? []);
        setLista((prev) => (antesDe ? [...prev, ...r.analisis] : r.analisis));
      } catch (e) {
        if (yo === lecturaRef.current) setError(mensaje(e));
      } finally {
        if (yo === lecturaRef.current) setCargando(false);
      }
    },
    [filtros],
  );

  // Al abrirlo se vuelve a leer: así cada análisis enseña cómo va ahora.
  useEffect(() => {
    if (!abierto) return;
    setSinVer(false);
    void cargar();
  }, [abierto, cargar]);

  const recibir = (r: RespuestaAnalisisIA) => {
    setEstado(r.estado);
    setLista((prev) => {
      const i = prev.findIndex((x) => x.id === r.analisis.id);
      return i < 0 ? [r.analisis, ...prev] : prev.map((x) => (x.id === r.analisis.id ? { ...x, ...r.analisis } : x));
    });
    const suyos = r.analisis.ticker.split(',').filter(Boolean);
    setActivos((prev) => [...new Set([...prev, ...suyos])].sort());
    if (!abiertoRef.current) setSinVer(true);
  };

  const hacer = async (que: 'nuevo' | number, llamada: () => Promise<RespuestaAnalisisIA>): Promise<RespuestaAnalisisIA | null> => {
    if (ocupado !== null) return null;
    setOcupado(que);
    setError('');
    try {
      const r = await llamada();
      recibir(r);
      return r;
    } catch (e) {
      setError(mensaje(e));
      // Un intento fallido también puede haber gastado.
      void obtenerEstadoIA().then(setEstado).catch(() => {});
      return null;
    } finally {
      setOcupado(null);
    }
  };

  const analizar = async (p: PeticionAnalisis, motivo: string, aFondo: boolean) => {
    const r = await hacer('nuevo', () => analizarConIA(p, motivo, aFondo));
    if (!r) return;
    // Lo nuevo tiene que verse aunque el filtro lo dejara fuera.
    setFiltros(SIN_FILTROS);
    if (!r.repetido) setTotal((n) => n + 1);
    // Mientras tanto se pudo preparar otro desde otra pantalla: ese se queda.
    setPeticion((actual) => (actual === p ? null : actual));
    setDesplegado(r.analisis.id);
  };

  const preguntar = async (id: number, texto: string) => Boolean(await hacer(id, () => preguntarIA(id, texto)));

  const borrar = async (id: number) => {
    setError('');
    try {
      setEstado(await borrarAnalisisIA(id));
      setLista((prev) => prev.filter((x) => x.id !== id));
      setTotal((n) => Math.max(0, n - 1));
    } catch (e) {
      setError(mensaje(e));
    }
  };

  return {
    estado, setEstado, lista, total, activos, cargando, error, setError, filtros, setFiltros,
    peticion, setPeticion, desplegado, setDesplegado, ocupado, sinVer, analizar, preguntar, borrar,
    verMas: () => void cargar(lista[lista.length - 1]?.id ?? 0),
  };
}

export type EstadoPanelIA = ReturnType<typeof useIA>;
