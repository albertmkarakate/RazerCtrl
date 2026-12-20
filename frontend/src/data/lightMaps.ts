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

/** The Redragon K587 PRO's lights as "hotspot:slot", checked on the keyboard with test patterns.
 *  A light's slot is column * 6 + row, so its LED is (slot % 6, slot / 6) of a 6 x 21 frame. The 87
 *  main keys sit where OpenRGB puts the AULA F87 Pro's; G1, G4 and G5 are a column after the arrows.
 *  The keyboard lights M1 (red), G2 and G3 (green) itself, whatever is sent. */
const K587_SLOTS = `
  esc:0 f1:12 f2:18 f3:24 f4:30 f5:36 f6:42 f7:48 f8:54 f9:60 f10:66 f11:72 f12:78 print-screen:84 scroll-lock:90 pause:96
  backtick:1 1:7 2:13 3:19 4:25 5:31 6:37 7:43 8:49 9:55 0:61 minus:67 equals:73 backspace:79 insert:85 home:91 page-up:97
  tab:2 q:8 w:14 e:20 r:26 t:32 y:38 u:44 i:50 o:56 p:62 left-bracket:68 right-bracket:74 backslash:80 delete:86 end:92 page-down:98
  caps-lock:3 a:9 s:15 d:21 f:27 g:33 h:39 j:45 k:51 l:57 semicolon:63 quote:69 enter:81
  left-shift:4 z:10 x:16 c:22 v:28 b:34 n:40 m:46 comma:52 period:58 slash:64 right-shift:82 arrow-up:94
  left-ctrl:5 left-win:11 left-alt:17 space:35 right-alt:53 fn:59 menu:65 right-ctrl:83 arrow-left:89 arrow-down:95 arrow-right:101
  g1:103 g4:106 g5:107
`
  .trim()
  .split(/\s+/)
  .map((pair) => {
    const [key, slot] = pair.split(':');
    return { key, slot: Number(slot) };
  });

const KEY_LABELS: Record<string, string> = {
  'print-screen': 'PrtSc',
  'scroll-lock': 'ScrLk',
  backtick: '`',
  minus: '-',
  equals: '=',
  backspace: 'Bksp',
  'page-up': 'PgUp',
  'left-bracket': '[',
  'right-bracket': ']',
  backslash: '\\',
  'page-down': 'PgDn',
  'caps-lock': 'Caps',
  semicolon: ';',
  quote: "'",
  'left-shift': 'Shift',
  comma: ',',
  period: '.',
  slash: '/',
  'right-shift': 'Shift',
  'arrow-up': '↑',
  'left-ctrl': 'Ctrl',
  'left-win': 'Win',
  'left-alt': 'Alt',
  'right-alt': 'Alt',
  'right-ctrl': 'Ctrl',
  'arrow-left': '←',
  'arrow-down': '↓',
  'arrow-right': '→',
};
const keyLabel = (key: string) => KEY_LABELS[key] ?? (key.length <= 3 ? key.toUpperCase() : key[0].toUpperCase() + key.slice(1));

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
  'alienware-aurora-r10': {
    // The front loop is the ring; the power button inside it is the head, and the strip down the
    // left panel stands for the lit lettering (the render has no text).
    zone: 'ring',
    regions: [
      { zone: 'head', x: 55.9, y: 27.4, w: 4.2, h: 5.6 },
      { zone: 'lettering', x: 26.5, y: 27.5, w: 3.5, h: 44.5 },
    ],
    // The floor's reflection of the lights isn't a light.
    exclude: [{ x: 0, y: 79, w: 100, h: 21 }],
  },
  'redragon-k587-pro': {
    keys: K587_SLOTS.map((l) => l.key),
    exclude: [
      // The top bar: M1 to MR, the media keys' red labels, the status lights and the strip under
      // them aren't lights the app sets.
      { x: 0, y: 0, w: 100, h: 16.5 },
      // G2 and G3 stay green whatever is sent: the keyboard lights them itself.
      { x: 2, y: 44, w: 6.8, h: 23.5 },
    ],
    leds: K587_SLOTS.map(({ key, slot }) => ({ row: slot % 6, col: Math.floor(slot / 6), label: keyLabel(key), key })),
  },
};
