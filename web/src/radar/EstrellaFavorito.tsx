import { Tooltip } from '@mantine/core';

interface Props {
  ticker: string;
  favorito: boolean;
  onAlternar: (ticker: string) => void;
}

/** ⭐ Junto al nombre del activo: un clic lo añade a Favoritos o lo quita. Tenue hasta pasar el cursor por la fila. */
export function EstrellaFavorito({ ticker, favorito, onAlternar }: Props) {
  const texto = favorito ? `Quitar ${ticker} de Favoritos` : `Añadir ${ticker} a Favoritos`;
  return (
    <Tooltip label={texto} withArrow openDelay={300} events={{ hover: true, focus: true, touch: false }}>
      <button
        type="button"
        className={`estrella-favorito${favorito ? ' es-favorito' : ''}`}
        aria-label={texto}
        aria-pressed={favorito}
        onClick={(e) => {
          e.stopPropagation();
          onAlternar(ticker);
        }}
      >
        {favorito ? '★' : '☆'}
      </button>
    </Tooltip>
  );
}
