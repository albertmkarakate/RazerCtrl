import { catalogEntryFor, photoFor, svgFor } from '../data/catalog';
import { DevicePhoto } from './DevicePhoto';

interface Props {
  name: string;
  catalogId?: string | null;
  className?: string;
  /** A small square: the render is enlarged to fill it, and the initial is drawn smaller. */
  thumb?: boolean;
}

/** The device's render if there is one, else its catalog drawing, else its initial. */
export function DeviceArt({ name, catalogId, className = '', thumb = false }: Props) {
  const entry = catalogEntryFor({ name, catalog_id: catalogId });
  const photo = photoFor(entry?.id);
  if (photo) {
    const zoom = thumb ? (entry?.photoCutout ? 'scale-110' : 'scale-[1.6]') : '';
    return <DevicePhoto src={photo} alt={name} className={`${className} ${zoom}`} cutout={entry?.photoCutout} />;
  }
  const svg = svgFor(entry?.asset);
  if (!svg) {
    return (
      <div
        className={`flex items-center justify-center text-acid/30 font-display font-black ${thumb ? 'text-lg' : 'text-6xl'} ${className}`}
      >
        {name.replace(/^Razer /, '')[0]}
      </div>
    );
  }
  return (
    <div
      className={`flex items-center justify-center [&>svg]:w-full [&>svg]:h-full ${className}`}
      style={{ color: 'color-mix(in oklab, var(--color-acid) 35%, transparent)' }}
      dangerouslySetInnerHTML={{ __html: svg }}
    />
  );
}
