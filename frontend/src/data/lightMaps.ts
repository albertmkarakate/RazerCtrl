/**
 * Where the lights are on each device render, for Studio's preview. Positions are in % of the
 * render, like hotspots. The lit parts themselves are found in the render (its brightly coloured
 * pixels); these maps only say which zone they belong to and how they split into lights.
 */

import type { ProfileLed } from '../api';

export interface Area {
  x: number;
  y: number;
  w: number;
  h: number;
}

/** A single-colour light that shows the device's state, not the lighting effect, such as the
 *  Tartarus's profile lights: lit in its own colour when the device says it's on. */
export interface Indicator {
  led: ProfileLed;
  colour: string;
  x: number;
  y: number;
  r: number;
}

/** One LED of a device's LED matrix: its place in a per-key frame, its name, and what it lights
 *  on the render (a hotspot, or a zone's lit parts). */
export interface Led {
  row: number;
  col: number;
  label: string;
  key?: string;
  zone?: string;
}

export interface LightMap {
  /** Zone of the lit parts outside `regions` (default "matrix"). Only "All" reaches other zones. */
  zone?: string;
  /** Lit parts that belong to a zone of their own. */
  regions?: (Area & { zone: string })[];
  /** Lights the render doesn't show lit, such as a logo: drawn as a soft round glow. */
  spots?: { zone: string; x: number; y: number; r: number }[];
  /** Lit parts that effects don't change, such as a thumb module's edge. */
  exclude?: Area[];
  /** Indicator lights on the render: drawn lit only while the device has them on. */
  indicators?: Indicator[];
  /** Hotspots that each have their own light (per-key lighting). Without them, the lit parts
   *  are split into a grid. */
  keys?: string[];
  /** The LED matrix, for per-key colours. Cells not listed have no LED. */
  leds?: Led[];
  /** How a zone's LED strip runs around the render: its first LED is the first light after the
   *  angle `from` (degrees from the centre: 0 right, 90 down), going clockwise or not. By default
   *  a strip starts on the left and runs clockwise. */
  strips?: Record<string, { from: number; clockwise: boolean }>;
}

const pad = (n: number) => String(n).padStart(2, '0');

export const LIGHT_MAPS: Record<string, LightMap> = {
  'tartarus-v2': {
    keys: [...Array.from({ length: 20 }, (_, i) => `key-${pad(i + 1)}`), 'scroll-click'],
    // The thumb module: its profile LEDs and edge aren't part of the keypad's lighting.
    exclude: [{ x: 66, y: 22, w: 22, h: 56 }],
    // The profile lights, top to bottom. The blue one is the lowest, nearest the palm rest (seen
    // on the keypad); red above green follows OpenRazer's red, green, blue order.
    indicators: [
      { led: 'red', colour: '#ff2a2a', x: 73.9, y: 32.2, r: 1.3 },
      { led: 'green', colour: '#44d62c', x: 73.9, y: 35, r: 1.3 },
      { led: 'blue', colour: '#2a7fff', x: 74, y: 37.7, r: 1.3 },
    ],
    // 4 rows of 6, from OpenRGB's Tartarus V2 layout: keys 01-19 row by row, then the scroll
    // wheel and the thumb key at the end of the last row.
    leds: [
      ...Array.from({ length: 19 }, (_, i) => ({
        row: Math.floor(i / 5),
        col: i % 5,
        label: pad(i + 1),
        key: `key-${pad(i + 1)}`,
      })),
      { row: 3, col: 4, label: 'Wheel', key: 'scroll-click' },
      { row: 3, col: 5, label: '20', key: 'key-20' },
    ],
  },
  'basilisk-v3-pro': {
    zone: 'underglow',
    regions: [{ zone: 'scroll', x: 49.5, y: 22, w: 6.5, h: 18 }],
    spots: [{ zone: 'logo', x: 51, y: 64, r: 2.6 }],
    // 1 row of 13, checked on the mouse: the logo, the wheel, then the 11 LEDs of the underglow
    // strip. The strip starts on the left by the sniper button, runs back along the left side,
    // round the back and up the right side to the front.
    leds: [
      { row: 0, col: 0, label: 'Logo', zone: 'logo' },
      { row: 0, col: 1, label: 'Wheel', zone: 'scroll' },
      ...Array.from({ length: 11 }, (_, i) => ({ row: 0, col: i + 2, label: `Strip ${i + 1}`, zone: 'underglow' })),
    ],
    strips: { underglow: { from: -90, clockwise: false } },
  },
};
