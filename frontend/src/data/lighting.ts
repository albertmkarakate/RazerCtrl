import type { Device } from '../api';

/** Lighting effects, in the order Studio lists them, with their names in the app. */
export const EFFECT_LABELS: Record<string, string> = {
  static: 'Static',
  spectrum: 'Spectrum',
  wave: 'Wave',
  breath: 'Breathing',
  breath_random: 'Breathing Random',
  reactive: 'Reactive',
  starlight: 'Starlight',
  starlight_random: 'Starlight Random',
  ripple: 'Ripple',
  // A device RazerCtrl drives itself showing its own effect: the K587 PRO's, set with its Fn keys,
  // or the look an Alienware's lighting controller has stored.
  onboard: 'Built-in',
  // Studio's per-key colours (a frame), set one device at a time rather than as an effect.
  custom: 'Per-key',
  none: 'Off',
};
export const EFFECT_ORDER = Object.keys(EFFECT_LABELS);

/** Whether a device's LEDs can each take their own colour. */
export const hasPerKey = (caps: Device['capabilities']) => !!caps.matrix && caps.matrix[0] > 0 && caps.matrix[1] > 0;

/** Effects that use the chosen colour. */
export const COLOR_EFFECTS = new Set(['static', 'breath', 'reactive', 'starlight', 'ripple']);
/** Effects that use speed (1 short to 3 long): reactive's afterglow, starlight's twinkle. */
export const SPEED_EFFECTS = new Set(['reactive', 'starlight', 'starlight_random']);
/** Effects that use a direction. */
export const DIRECTION_EFFECTS = new Set(['wave']);

/** Effects a device supports in one lighting zone ("matrix" is its main LEDs). */
export const zoneEffects = (caps: Device['capabilities'], zone: string) => caps.zone_effects?.[zone] ?? caps.effects;

export const ZONE_LABELS: Record<string, string> = {
  matrix: 'All',
  logo: 'Logo',
  scroll: 'Scroll Wheel',
  backlight: 'Backlight',
  left: 'Left',
  right: 'Right',
  // An Alienware desktop's case lights.
  head: 'Alien Head',
  ring: 'Front Ring',
  lettering: 'Lettering',
};
