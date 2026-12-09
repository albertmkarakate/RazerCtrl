import devicesData from './devices.json';
import type { Device as CatalogDevice } from '../components/types';

export type { CatalogDevice };

// Bundle every device SVG as a raw string so it can be inlined (and recoloured via currentColor).
const svgModules = import.meta.glob('../assets/devices/**/*.svg', {
  query: '?raw',
  import: 'default',
  eager: true,
}) as Record<string, string>;

export const catalog = devicesData.devices as CatalogDevice[];

export function svgFor(asset: string | undefined): string | undefined {
  return asset ? svgModules[`../assets/devices/${asset}`] : undefined;
}

const normalize = (name: string) =>
  name
    .toLowerCase()
    .replace(/\(.*?\)/g, '') // "(Wired)", "(Wireless)", ...
    .replace(/^\s*razer\s+/, '')
    .replace(/[^a-z0-9]+/g, ' ')
    .trim();

/** Find the catalog entry (artwork + hotspots) for a device name reported by OpenRazer. */
export function findCatalogEntry(name: string): CatalogDevice | undefined {
  const target = normalize(name);
  const exact = catalog.find((d) => normalize(d.name) === target);
  if (exact) return exact;
  // Longest catalog name that prefixes the device name, e.g. "basilisk v3 pro 35k" -> "basilisk v3 pro".
  return catalog
    .filter((d) => target.startsWith(normalize(d.name) + ' '))
    .sort((a, b) => b.name.length - a.name.length)[0];
}

export const formatButtonId = (id: string) =>
  id.replace(/[-_]+/g, ' ').replace(/\b\w/g, (c) => c.toUpperCase());
