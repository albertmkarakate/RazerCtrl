import devicesData from './devices.json';
import type { Device as CatalogDevice, Hotspot } from '../components/types';

export type { CatalogDevice };

// Bundle every device SVG as a raw string so it can be inlined (and recoloured via currentColor).
const svgModules = import.meta.glob('../assets/devices/**/*.svg', {
  query: '?raw',
  import: 'default',
  eager: true,
}) as Record<string, string>;

// Product renders (generated with Ideogram), named after the catalog id: photos/<id>.webp.
const photoModules = import.meta.glob('../assets/devices/photos/*.webp', {
  query: '?url',
  import: 'default',
  eager: true,
}) as Record<string, string>;

// In devices.json, devices that share a layout (the keyboards' keys) name it instead of listing it.
type Entry = Omit<CatalogDevice, 'hotspots'> & { hotspots?: Hotspot[]; layout?: string };
const { layouts } = devicesData as { layouts: Record<string, Hotspot[]> };
const withLayout = ({ layout, ...entry }: Entry): CatalogDevice => ({
  ...entry,
  hotspots: entry.hotspots ?? layouts[layout!],
});

export const catalog = (devicesData.devices as Entry[]).map(withLayout);

const genericLayouts = Object.fromEntries(
  Object.entries(devicesData.generic as Record<string, Entry>).map(([type, entry]) => [type, withLayout(entry)]),
);

/** A layout for a connected mouse or keyboard the catalog doesn't have: the standard controls on a
 *  plain drawing, named after the device, so it can still be remapped. */
export function genericLayoutFor(device: { name: string; type: string }): CatalogDevice | undefined {
  const layout = genericLayouts[device.type.toLowerCase()];
  return layout && { ...layout, name: device.name };
}

export const isGenericLayout = (entry: CatalogDevice | undefined) => !!entry?.id.startsWith('generic-');

export function svgFor(asset: string | undefined): string | undefined {
  return asset ? svgModules[`../assets/devices/${asset}`] : undefined;
}

/** URL of the device's product render, if there is one. */
export function photoFor(id: string | undefined): string | undefined {
  return id ? photoModules[`../assets/devices/photos/${id}.webp`] : undefined;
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

/** The catalog entry for a connected device: its own catalog id, else a match on its name. */
export function catalogEntryFor(device: { name: string; catalog_id?: string | null }): CatalogDevice | undefined {
  return (device.catalog_id && catalog.find((d) => d.id === device.catalog_id)) || findCatalogEntry(device.name);
}

/** Names for controls whose id doesn't read well on its own (mostly controller buttons). */
const BUTTON_NAMES: Record<string, string> = {
  'btn-a': 'A Button',
  'btn-b': 'B Button',
  'btn-x': 'X Button',
  'btn-y': 'Y Button',
  'btn-lb': 'Left Bumper',
  'btn-rb': 'Right Bumper',
  'btn-lt': 'Left Trigger',
  'btn-rt': 'Right Trigger',
  'btn-view': 'View',
  'btn-menu': 'Menu',
  'btn-home': 'Home / Guide',
  'btn-share': 'Share',
  'stick-left': 'Left Stick',
  'stick-right': 'Right Stick',
  'stick-left-click': 'Left Stick Click',
  'stick-right-click': 'Right Stick Click',
  'dpad-up': 'D-Pad Up',
  'dpad-down': 'D-Pad Down',
  'dpad-left': 'D-Pad Left',
  'dpad-right': 'D-Pad Right',
};

export const formatButtonId = (id: string) =>
  BUTTON_NAMES[id] ??
  id
    .replace(/[-_]+/g, ' ')
    .replace(/\b\w/g, (c) => c.toUpperCase())
    .replace(/\bDpi\b/g, 'DPI');
