import type { CSSProperties } from 'react';

// The renders sit on a near-black backdrop; feather all four edges so it melts into the UI.
const FEATHER =
  'linear-gradient(to right, transparent, #000 14%, #000 86%, transparent), ' +
  'linear-gradient(to bottom, transparent, #000 14%, #000 86%, transparent)';

export const featherStyle: CSSProperties = {
  maskImage: FEATHER,
  WebkitMaskImage: FEATHER,
  maskComposite: 'intersect',
  WebkitMaskComposite: 'source-in',
};

interface Props {
  src: string;
  alt: string;
  className?: string;
  /** Transparent-background render: show it as is instead of feathering its edges. */
  cutout?: boolean;
}

/** A device render, feathered unless it is a cutout. Give it a box (e.g. w-full h-full in one). */
export function DevicePhoto({ src, alt, className = '', cutout = false }: Props) {
  return (
    <img
      src={src}
      alt={alt}
      draggable={false}
      className={`object-contain select-none ${className}`}
      style={cutout ? undefined : featherStyle}
    />
  );
}
