import { Fragment, useEffect, useState } from 'react';
import type { NotificacionItem } from '../api/tipos';
import {
  type BloqueNotificacion,
  debeResaltarActivos,
  dividirSegmentosResaltados,
  parsearBloquesCuerpo,
} from './formato';

interface TextoResaltadoProps {
  texto: string;
  activosFiltro: string[];
  resaltar: boolean;
}

function TextoResaltado({ texto, activosFiltro, resaltar }: TextoResaltadoProps) {
  const segmentos = dividirSegmentosResaltados(texto, activosFiltro, resaltar);
  return (
    <>
      {segmentos.map((seg, idx) =>
        seg.resaltado ? (
          <mark key={idx} className="notif-resaltado">
            <b>{seg.texto}</b>
          </mark>
        ) : (
          <Fragment key={idx}>{seg.texto}</Fragment>
        ),
      )}
    </>
  );
}

interface BloqueViewProps {
  bloque: BloqueNotificacion;
  activosFiltro: string[];
  resaltar: boolean;
}

function BloqueView({ bloque, activosFiltro, resaltar }: BloqueViewProps) {
  const [abierto, setAbierto] = useState(bloque.abiertoPorFiltro);

  useEffect(() => {
    if (bloque.abiertoPorFiltro) {
      setAbierto(true);
    }
  }, [bloque.abiertoPorFiltro]);

  return (
    <div className="notif-bloque">
      {bloque.encabezado && (
        <span className="notif-grupo">
          <TextoResaltado
            texto={bloque.encabezado}
            activosFiltro={activosFiltro}
            resaltar={resaltar}
          />
        </span>
      )}
      <TextoResaltado
        texto={bloque.visibles.join('\n')}
        activosFiltro={activosFiltro}
        resaltar={resaltar}
      />
      {bloque.ocultas.length > 0 && (
        <details
          className="notif-mas"
          open={abierto}
          onToggle={(ev) => setAbierto(ev.currentTarget.open)}
        >
          <summary>
            <span className="ver-mas">▾ Ver {bloque.ocultas.length} más</span>
            <span className="ver-menos">▴ Ver menos</span>
          </summary>
          <TextoResaltado
            texto={bloque.ocultas.join('\n')}
            activosFiltro={activosFiltro}
            resaltar={resaltar}
          />
        </details>
      )}
    </div>
  );
}

export interface CuerpoNotificacionProps {
  notificacion: Pick<NotificacionItem, 'mensaje' | 'activos'>;
  activosFiltro: string[];
}

export function CuerpoNotificacion({ notificacion, activosFiltro }: CuerpoNotificacionProps) {
  const resaltar = debeResaltarActivos(notificacion, activosFiltro);
  const bloques = parsearBloquesCuerpo(notificacion, activosFiltro);

  return (
    <div className="notif-cuerpo">
      {bloques.map((bloque, idx) => (
        <BloqueView
          key={idx}
          bloque={bloque}
          activosFiltro={activosFiltro}
          resaltar={resaltar}
        />
      ))}
    </div>
  );
}
