/**
 * Where the lights are on each device render, for Studio's preview. Positions are in % of the
 * render, like hotspots. The lit parts themselves are found in the render (its brightly coloured
 * pixels); these maps only say which zone they belong to and how they split into lights.
 */

export interface Area {
  x: number;
  y: number;
  w: number;
  h: number;
}

export interface LightMap {
  /** Zone of the lit parts outside `regions` (default "matrix"). Only "All" reaches other zones. */
  zone?: string;
  /** Lit parts that belong to a zone of their own. */
  regions?: (Area & { zone: string })[];
  /** Lights the render doesn't show lit, such as a logo: drawn as a soft round glow. */
  spots?: { zone: string; x: number; y: number; r: number }[];
  /** Lit parts that effects don't change, such as profile indicators. */
  exclude?: Area[];
  /** Hotspots that each have their own light (per-key lighting). Without them, the lit parts
   *  are split into a grid. */
  keys?: string[];
}

export const LIGHT_MAPS: Record<string, LightMap> = {
  'tartarus-v2': {
    keys: [...Array.from({ length: 20 }, (_, i) => `key-${String(i + 1).padStart(2, '0')}`), 'scroll-click'],
    // The thumb module: its profile LEDs and edge aren't part of the keypad's lighting.
    exclude: [{ x: 66, y: 22, w: 22, h: 56 }],
  },
  'basilisk-v3-pro': {
    zone: 'underglow',
    regions: [{ zone: 'scroll', x: 49.5, y: 22, w: 6.5, h: 18 }],
    spots: [{ zone: 'logo', x: 51, y: 64, r: 2.6 }],
  },
};
