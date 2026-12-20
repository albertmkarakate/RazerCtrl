import type { LucideIcon } from 'lucide-react';
import {
  AppWindow,
  ArrowDownUp,
  Ban,
  Camera,
  ChevronsDown,
  ChevronsLeft,
  ChevronsRight,
  ChevronsUp,
  ClipboardPaste,
  Copy,
  Disc,
  ExternalLink,
  Gamepad2,
  Gauge,
  Layers,
  LayoutGrid,
  Lightbulb,
  ListVideo,
  MousePointer2,
  Palette,
  PanelsTopLeft,
  Play,
  SkipBack,
  SkipForward,
  Square,
  Sun,
  SunDim,
  Type,
  Volume1,
  Volume2,
  VolumeX,
  Zap,
} from 'lucide-react';
import type { Hotspot } from '../components/types';
import functionsData from './functions.json';
import { keyByEvdev } from './keys';
import { macroById, macrosLoaded } from './macros';

/**
 * A binding is stored as a string so `MappingConfig.remaps` stays `Record<string, string>`:
 * - `Passthrough` (or missing): the control keeps its default
 * - `key:KEY_LEFTCTRL+KEY_S`: one key or a combo, as Linux evdev key names
 * - `macro:<id>`: a macro saved on the Macros page
 * - `text:<text>`: Type Text, with the text it types
 * - anything else: an action name from functions.json, e.g. `Volume Up (+1)`
 */
export const PASSTHROUGH = 'Passthrough';
export const TYPE_TEXT = 'Type Text';
const KEY_PREFIX = 'key:';
const MACRO_PREFIX = 'macro:';
const TEXT_PREFIX = 'text:';

export type ParsedBinding =
  | { kind: 'none' }
  | { kind: 'keys'; keys: string[] }
  | { kind: 'macro'; id: string }
  | { kind: 'text'; text: string }
  | { kind: 'action'; name: string };

export const macroBinding = (id: string) => MACRO_PREFIX + id;
export const textBinding = (text: string) => TEXT_PREFIX + text;

/** Type Text types at most this many characters (see remapper.MAX_TEXT). */
export const MAX_TEXT = 500;

/** Why Type Text can't type this text, or null when it can (see remapper.TEXT_KEYS). */
export function textProblem(text: string): string | null {
  if (!text) return 'Write the text to type.';
  if (text.length > MAX_TEXT) return `Type Text types at most ${MAX_TEXT} characters.`;
  if (/[^\x20-\x7e]/.test(text)) {
    return 'Only the characters of a US keyboard can be typed: letters, digits, symbols and spaces.';
  }
  return null;
}

export type Glyph = { text: string } | { icon: LucideIcon };

// --- Keys -------------------------------------------------------------------------------------

/** Modifier families, in the order a combo is written. */
const MODIFIER_FAMILIES = [
  { keys: ['KEY_LEFTCTRL', 'KEY_RIGHTCTRL'], short: 'Ctrl', symbol: '⌃' },
  { keys: ['KEY_LEFTSHIFT', 'KEY_RIGHTSHIFT'], short: 'Shift', symbol: '⇧' },
  { keys: ['KEY_LEFTALT', 'KEY_RIGHTALT'], short: 'Alt', symbol: '⌥' },
  { keys: ['KEY_LEFTMETA', 'KEY_RIGHTMETA'], short: 'Super', symbol: '◆' },
];
const modifierRank = (evdev: string) => MODIFIER_FAMILIES.findIndex((f) => f.keys.includes(evdev));
const isModifier = (evdev: string) => modifierRank(evdev) >= 0;

/** Build a key binding: modifiers first (Ctrl, Shift, Alt, Super), duplicates dropped. */
export function keysBinding(keys: string[]): string {
  const unique = [...new Set(keys)];
  const mods = unique.filter(isModifier).sort((a, b) => modifierRank(a) - modifierRank(b));
  const rest = unique.filter((k) => !isModifier(k));
  return KEY_PREFIX + [...mods, ...rest].join('+');
}

export function parseBinding(binding: string | null | undefined): ParsedBinding {
  if (!binding || binding === PASSTHROUGH) return { kind: 'none' };
  if (binding.startsWith(KEY_PREFIX)) {
    const keys = binding.slice(KEY_PREFIX.length).split('+').filter(Boolean);
    return keys.length ? { kind: 'keys', keys } : { kind: 'none' };
  }
  if (binding.startsWith(MACRO_PREFIX)) return { kind: 'macro', id: binding.slice(MACRO_PREFIX.length) };
  if (binding.startsWith(TEXT_PREFIX)) return { kind: 'text', text: binding.slice(TEXT_PREFIX.length) };
  return { kind: 'action', name: binding };
}

export const isBound = (binding: string | null | undefined) => parseBinding(binding).kind !== 'none';

/** Human-readable binding: "Ctrl + S", "Numpad 1", "Volume Up (+1)", "Default". */
export function bindingLabel(binding: string | null | undefined): string {
  const parsed = parseBinding(binding);
  if (parsed.kind === 'none') return 'Default';
  if (parsed.kind === 'action') return parsed.name;
  if (parsed.kind === 'text') {
    const text = parsed.text.length > 24 ? `${parsed.text.slice(0, 23)}…` : parsed.text;
    return `Type “${text}”`;
  }
  if (parsed.kind === 'macro') {
    const macro = macroById(parsed.id);
    return macro ? `Macro: ${macro.name}` : macrosLoaded() ? 'Deleted macro' : 'Macro';
  }
  const combo = parsed.keys.length > 1;
  return parsed.keys
    .map((k) => {
      const family = MODIFIER_FAMILIES[modifierRank(k)];
      if (combo && family) return family.short;
      return keyByEvdev(k)?.label ?? k.replace(/^KEY_/, '');
    })
    .join(' + ');
}

// --- What a control sends ---------------------------------------------------------------------

/** Names of the codes a control can send that aren't keyboard keys (see remapper.parse_source). */
const CODE_LABELS: Record<string, string> = {
  BTN_LEFT: 'Left click',
  BTN_RIGHT: 'Right click',
  BTN_MIDDLE: 'Middle click',
  BTN_SIDE: 'Mouse button 4',
  BTN_EXTRA: 'Mouse button 5',
  BTN_FORWARD: 'Mouse forward',
  BTN_BACK: 'Mouse back',
  'REL_WHEEL+': 'Scroll up',
  'REL_WHEEL-': 'Scroll down',
  'REL_HWHEEL-': 'Scroll left',
  'REL_HWHEEL+': 'Scroll right',
  BTN_TL: 'LB',
  BTN_TR: 'RB',
  BTN_SELECT: 'View',
  BTN_START: 'Menu',
  BTN_MODE: 'Home',
  BTN_THUMBL: 'Left stick click',
  BTN_THUMBR: 'Right stick click',
  'ABS_Z+': 'LT',
  'ABS_RZ+': 'RT',
  'ABS_HAT0Y-': 'D-pad up',
  'ABS_HAT0Y+': 'D-pad down',
  'ABS_HAT0X-': 'D-pad left',
  'ABS_HAT0X+': 'D-pad right',
  'ABS_X-': 'Left stick left',
  'ABS_X+': 'Left stick right',
  'ABS_Y-': 'Left stick up',
  'ABS_Y+': 'Left stick down',
  'ABS_RX-': 'Right stick left',
  'ABS_RX+': 'Right stick right',
  'ABS_RY-': 'Right stick up',
  'ABS_RY+': 'Right stick down',
  KEY_MUTE: 'Mute',
  KEY_VOLUMEUP: 'Volume up',
  KEY_VOLUMEDOWN: 'Volume down',
  KEY_PLAYPAUSE: 'Play / Pause',
  KEY_NEXTSONG: 'Next track',
  KEY_PREVIOUSSONG: 'Previous track',
};

/** Human-readable code a control sends: "V", "Mouse button 4", "Scroll left", "BTN_A" -> "A". */
export function codeLabel(code: string): string {
  return CODE_LABELS[code] ?? keyByEvdev(code)?.label ?? code.replace(/^(KEY|BTN)_/, '');
}

/** Whether presses are a combo: modifiers held with one other key (Ctrl + V). */
export const isCombo = (presses: string[]) =>
  presses.length > 1 &&
  new Set(presses).size === presses.length &&
  presses.filter((p) => !isModifier(p)).length === 1;

/** "Ctrl + V" for a combo, "H, I, I" for keys pressed one after another. */
export function pressesLabel(presses: string[]): string {
  if (!isCombo(presses)) return presses.map(codeLabel).join(', ');
  const mods = presses.filter(isModifier).sort((a, b) => modifierRank(a) - modifierRank(b));
  const key = presses.filter((p) => !isModifier(p));
  return [...mods.map((m) => MODIFIER_FAMILIES[modifierRank(m)].short), ...key.map(codeLabel)].join(' + ');
}

/**
 * The code each control's binding is keyed by on the backend: what it really sends when that was
 * detected (a mapping stored on the device), else its usual code. Controls with neither stay local.
 */
export function controlCodes(hotspots: Hotspot[] | undefined, sends: Record<string, string>): Record<string, string> {
  const codes: Record<string, string> = {};
  for (const h of hotspots ?? []) {
    const code = sends[h.id] ?? h.code;
    if (code) codes[h.id] = code;
  }
  return codes;
}

/** Bindings by hotspot id -> by code. Controls that send the same code share one; `prefer` wins. */
export function bindingsByCode(map: Record<string, string>, codes: Record<string, string>, prefer?: string) {
  const out: Record<string, string> = {};
  const ids = Object.keys(map).sort((a, b) => Number(a === prefer) - Number(b === prefer));
  for (const id of ids) if (codes[id] && isBound(map[id])) out[codes[id]] = map[id];
  return out;
}

// --- Actions ----------------------------------------------------------------------------------

const ACTION_ICONS: Record<string, LucideIcon> = {
  'Scroll Up': ChevronsUp,
  'Scroll Down': ChevronsDown,
  'Scroll Left': ChevronsLeft,
  'Scroll Right': ChevronsRight,
  'DPI Cycle': Gauge,
  'Profile Cycle': Layers,
  'Smart Reel Toggle': Disc,
  'Play / Pause': Play,
  Stop: Square,
  'Next Track': SkipForward,
  'Previous Track': SkipBack,
  'Mute / Unmute': VolumeX,
  'Brightness Up': Sun,
  'Brightness Down': SunDim,
  Screenshot: Camera,
  'Open File / URL': ExternalLink,
  'Launch Application': AppWindow,
  'Switch Window': PanelsTopLeft,
  'Task View / Mission Control': LayoutGrid,
  'Lighting Profile Cycle': Palette,
  'Toggle Lighting On/Off': Lightbulb,
  'Brightness Up (Device)': Sun,
  'Brightness Down (Device)': SunDim,
  'Type Text': Type,
  'Paste Clipboard': ClipboardPaste,
  'Copy Selection': Copy,
  'Game Mode Toggle': Gamepad2,
  'Hyper-Shift': Zap,
  'No Action': Ban,
  'Stick: Mouse Pointer': MousePointer2,
  'Stick: Scroll': ArrowDownUp,
};

const ACTION_TEXT: Record<string, string> = {
  'Left Click': 'LMB',
  'Right Click': 'RMB',
  'Middle Click': 'MMB',
  'Mouse Button 4': 'M4',
  'Mouse Button 5': 'M5',
  'DPI Up': 'DPI+',
  'DPI Down': 'DPI−',
  'Virtual Desktop Left': '◂VD',
  'Virtual Desktop Right': 'VD▸',
  'Caps Lock Toggle': 'Caps',
  'Num Lock Toggle': 'NumLk',
  'Scroll Lock Toggle': 'ScrLk',
  'Gamepad Button Start': 'Start',
  'Gamepad Button Select': 'View',
  'Gamepad Button Guide': 'Home',
  'D-Pad Up': 'D↑',
  'D-Pad Down': 'D↓',
  'D-Pad Left': 'D←',
  'D-Pad Right': 'D→',
  'Stick: WASD Keys': 'WASD',
  'Stick: Arrow Keys': '←↑→',
};

function actionGlyph(name: string): Glyph {
  if (ACTION_ICONS[name]) return { icon: ACTION_ICONS[name] };
  if (ACTION_TEXT[name]) return { text: ACTION_TEXT[name] };
  if (name.startsWith('Volume Up')) return { icon: Volume2 };
  if (name.startsWith('Volume Down')) return { icon: Volume1 };
  let m = name.match(/^Sensitivity Stage (\d+)$/);
  if (m) return { text: `D${m[1]}` };
  m = name.match(/^Profile (\d+)$/);
  if (m) return { text: `P${m[1]}` };
  m = name.match(/^Gamepad Button (\w+)$/);
  if (m) return { text: m[1] };
  return { text: initials(name) };
}

/** What to draw on a marker for its binding, or null when it is unbound. */
export function bindingGlyph(binding: string | null | undefined): Glyph | null {
  const parsed = parseBinding(binding);
  if (parsed.kind === 'none') return null;
  if (parsed.kind === 'action') return actionGlyph(parsed.name);
  if (parsed.kind === 'text') return { icon: Type };
  if (parsed.kind === 'macro') return { icon: ListVideo };
  const mods = parsed.keys.filter(isModifier);
  const main = parsed.keys.filter((k) => !isModifier(k));
  const cap = (k: string) => keyByEvdev(k)?.cap ?? k.replace(/^KEY_/, '');
  const symbols = mods.map((k) => MODIFIER_FAMILIES[modifierRank(k)].symbol).join('');
  // A lone modifier shows its keycap text; several modifiers show their symbols.
  if (!main.length) return { text: mods.length === 1 ? cap(mods[0]) : symbols };
  return { text: symbols + main.map(cap).join('') };
}

// --- Picker categories ------------------------------------------------------------------------

const CATEGORY_SHORT: Record<string, string> = {
  'Mouse Functions': 'Mouse',
  'Media & System': 'Media',
  'Lighting Controls': 'Lighting',
  'Text & Clipboard': 'Text',
  'Gamepad / Controller': 'Gamepad',
  'Accessibility & Toggles': 'Other',
};

/** What a controller stick can do instead of moving the game's stick (see remapper.STICK_MODES). */
export const STICK_MODES = ['Stick: Mouse Pointer', 'Stick: Scroll', 'Stick: WASD Keys', 'Stick: Arrow Keys'];

/** Sticks are bound to a stick mode, not to keys or actions. */
export const isStickCode = (code: string | undefined) => !!code?.startsWith('STICK_');

/** Actions the app can't do yet, and why: the picker shows them, but they can't be chosen. */
export const UNAVAILABLE_ACTIONS: Record<string, string> = {
  'Open File / URL': "The Ctrl app can't open files or programs yet",
  'Launch Application': "The Ctrl app can't open files or programs yet",
  'Game Mode Toggle': 'Not available on Linux yet',
  'Hyper-Shift': 'Not yet: a device has one set of bindings',
};

const RAZER_MOUSE = 'this mouse, or your Razer mouse when the control is on another device';

/** What an action does, where its name doesn't say it all; undefined for the rest. */
export function actionHint(name: string): string | undefined {
  if (/^(DPI (Up|Down|Cycle)|Sensitivity Stage \d)$/.test(name)) {
    return `Changes the DPI stage of ${RAZER_MOUSE}.`;
  }
  if (name === 'Smart Reel Toggle') return `Switches the scroll wheel's Smart Reel on or off, on ${RAZER_MOUSE}.`;
  const profile = name.match(/^Profile (\d)$/);
  if (profile) return `Applies profile ${profile[1]} in the order of the Profiles page.`;
  if (name === 'Profile Cycle') return 'Applies the next profile on the Profiles page.';
  if (name === 'Lighting Profile Cycle') {
    return "Steps this device's lighting through its effects: static, breathing, spectrum, wave…";
  }
  if (name === 'Toggle Lighting On/Off') return "Turns this device's lighting off, and back on to its brightness.";
  if (name.endsWith('(Device)')) return "Changes this device's lighting brightness by 10%.";
  if (name.startsWith('Virtual Desktop') || name === 'Task View / Mission Control') {
    return "Sends your desktop's shortcut for it, on KDE Plasma or GNOME.";
  }
  if (name === TYPE_TEXT) return 'Types the text you write, as a US keyboard would.';
  return undefined;
}

/** What a binding does, where its label doesn't say it all. */
export function bindingHint(binding: string | null | undefined): string | undefined {
  const parsed = parseBinding(binding);
  if (parsed.kind === 'text') return actionHint(TYPE_TEXT);
  return parsed.kind === 'action' ? actionHint(parsed.name) : undefined;
}

/** Action categories for the picker (keyboard keys come from keys.ts instead). */
export const ACTION_CATEGORIES = functionsData.categories.map((c: { name: string; functions: string[] }) => ({
  name: CATEGORY_SHORT[c.name] ?? c.name,
  actions: c.functions.filter((f) => f !== PASSTHROUGH),
}));

// --- Marker labels ----------------------------------------------------------------------------

const HOTSPOT_LABELS: Record<string, string> = {
  'scroll-up': '▲',
  'scroll-down': '▼',
  'scroll-click': '●',
  'scroll-tilt-left': '◂',
  'scroll-tilt-right': '▸',
  'scroll-mode': 'SM',
  'd-pad-up': '↑',
  'd-pad-down': '↓',
  'd-pad-left': '←',
  'd-pad-right': '→',
  'dpad-up': '↑',
  'dpad-down': '↓',
  'dpad-left': '←',
  'dpad-right': '→',
  'shift-key': '⇧',
  'left-click': 'L',
  'right-click': 'R',
  'dpi-up': 'D+',
  'dpi-down': 'D−',
  'dpi-cycle': 'DC',
  'profile-cycle': 'PC',
  'macro-record': 'Rec',
  'media-mute': 'Mute',
  'media-prev': '⏮',
  'media-play-pause': '⏯',
  'media-next': '⏭',
  'volume-up': 'V+',
  'volume-down': 'V−',
  // Controller
  'stick-left': 'LS',
  'stick-right': 'RS',
  'stick-left-click': 'L3',
  'stick-right-click': 'R3',
  'btn-view': '⧉',
  'btn-menu': '☰',
  'btn-home': '⌂',
  'btn-share': '⇪',
};

function initials(text: string): string {
  const words = text.split(/[\s\-_/]+/).filter(Boolean);
  if (words.length === 1) return words[0].slice(0, 3).toUpperCase();
  return words
    .map((w) => w[0])
    .join('')
    .slice(0, 3)
    .toUpperCase();
}

/**
 * Short label drawn on a control's marker: `key-07` → `07`, `profile-2` → `P2`, `d-pad-up` → `↑`;
 * keyboard keys show their keycap (`KEY_BACKSPACE` → `⌫`).
 */
export function hotspotLabel(id: string, code?: string): string {
  if (HOTSPOT_LABELS[id]) return HOTSPOT_LABELS[id];
  let m = id.match(/^key-(\d+)$/);
  if (m) return m[1].padStart(2, '0');
  m = id.match(/^profile-(\d+)$/);
  if (m) return `P${m[1]}`;
  m = id.match(/^(side|thumb|top)-(?:btn-|grid-)?(\d+)$/);
  if (m) return `${m[1] === 'top' ? 'T' : 'S'}${m[2]}`;
  m = id.match(/^btn-(\w+)$/);
  if (m) return m[1].toUpperCase();
  const key = code ? keyByEvdev(code) : undefined;
  if (key) return key.cap;
  if (id.length <= 3) return id.toUpperCase();
  return initials(id);
}
