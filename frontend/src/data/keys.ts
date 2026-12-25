/**
 * Every keyboard key a button can be bound to.
 *
 * `evdev` is the Linux input key name (what a remapper such as input-remapper or uinput needs),
 * `code` is the browser's KeyboardEvent.code (used when capturing a key press), `label` is the full
 * name and `cap` the short text drawn on a device marker.
 */
export interface KeyDef {
  evdev: string;
  code: string;
  label: string;
  cap: string;
  group: KeyGroup;
}

export const KEY_GROUPS = [
  'Letters',
  'Numbers',
  'Function',
  'Modifiers',
  'Editing',
  'Navigation',
  'Symbols',
  'Numpad',
  'System',
  'Special',
] as const;
export type KeyGroup = (typeof KEY_GROUPS)[number];

type Row = [evdev: string, code: string, label: string, cap?: string];

const group = (g: KeyGroup, rows: Row[]): KeyDef[] =>
  rows.map(([evdev, code, label, cap]) => ({ evdev, code, label, cap: cap ?? label, group: g }));

const LETTERS: Row[] = 'ABCDEFGHIJKLMNOPQRSTUVWXYZ'.split('').map((c) => [`KEY_${c}`, `Key${c}`, c]);
const NUMBERS: Row[] = '1234567890'.split('').map((d) => [`KEY_${d}`, `Digit${d}`, d]);
const FUNCTION: Row[] = Array.from({ length: 24 }, (_, i) => [`KEY_F${i + 1}`, `F${i + 1}`, `F${i + 1}`]);
const NUMPAD_DIGITS: Row[] = '0123456789'.split('').map((d) => [`KEY_KP${d}`, `Numpad${d}`, `Numpad ${d}`, `N${d}`]);

export const KEYS: KeyDef[] = [
  ...group('Letters', LETTERS),
  ...group('Numbers', NUMBERS),
  ...group('Function', FUNCTION),
  ...group('Modifiers', [
    ['KEY_LEFTCTRL', 'ControlLeft', 'Left Ctrl', 'Ctrl'],
    ['KEY_RIGHTCTRL', 'ControlRight', 'Right Ctrl', 'RCtrl'],
    ['KEY_LEFTSHIFT', 'ShiftLeft', 'Left Shift', 'Shift'],
    ['KEY_RIGHTSHIFT', 'ShiftRight', 'Right Shift', 'RShift'],
    ['KEY_LEFTALT', 'AltLeft', 'Left Alt', 'Alt'],
    ['KEY_RIGHTALT', 'AltRight', 'AltGr (Right Alt)', 'AltGr'],
    ['KEY_LEFTMETA', 'MetaLeft', 'Left Super', 'Super'],
    ['KEY_RIGHTMETA', 'MetaRight', 'Right Super', 'RSuper'],
  ]),
  ...group('Editing', [
    ['KEY_ESC', 'Escape', 'Escape', 'Esc'],
    ['KEY_TAB', 'Tab', 'Tab', '⇥'],
    ['KEY_CAPSLOCK', 'CapsLock', 'Caps Lock', 'Caps'],
    ['KEY_SPACE', 'Space', 'Space', '␣'],
    ['KEY_ENTER', 'Enter', 'Enter', '↵'],
    ['KEY_BACKSPACE', 'Backspace', 'Backspace', '⌫'],
    ['KEY_INSERT', 'Insert', 'Insert', 'Ins'],
    ['KEY_DELETE', 'Delete', 'Delete', 'Del'],
  ]),
  ...group('Navigation', [
    ['KEY_UP', 'ArrowUp', 'Arrow Up', '↑'],
    ['KEY_DOWN', 'ArrowDown', 'Arrow Down', '↓'],
    ['KEY_LEFT', 'ArrowLeft', 'Arrow Left', '←'],
    ['KEY_RIGHT', 'ArrowRight', 'Arrow Right', '→'],
    ['KEY_HOME', 'Home', 'Home'],
    ['KEY_END', 'End', 'End'],
    ['KEY_PAGEUP', 'PageUp', 'Page Up', 'PgUp'],
    ['KEY_PAGEDOWN', 'PageDown', 'Page Down', 'PgDn'],
  ]),
  ...group('Symbols', [
    ['KEY_GRAVE', 'Backquote', 'Backtick `', '`'],
    ['KEY_MINUS', 'Minus', 'Minus -', '-'],
    ['KEY_EQUAL', 'Equal', 'Equals =', '='],
    ['KEY_LEFTBRACE', 'BracketLeft', 'Left Bracket [', '['],
    ['KEY_RIGHTBRACE', 'BracketRight', 'Right Bracket ]', ']'],
    ['KEY_BACKSLASH', 'Backslash', 'Backslash \\', '\\'],
    ['KEY_SEMICOLON', 'Semicolon', 'Semicolon ;', ';'],
    ['KEY_APOSTROPHE', 'Quote', "Apostrophe '", "'"],
    ['KEY_COMMA', 'Comma', 'Comma ,', ','],
    ['KEY_DOT', 'Period', 'Period .', '.'],
    ['KEY_SLASH', 'Slash', 'Slash /', '/'],
    ['KEY_102ND', 'IntlBackslash', 'ISO Backslash (102nd key)', '\\₂'],
  ]),
  ...group('Numpad', [
    ...NUMPAD_DIGITS,
    ['KEY_KPDOT', 'NumpadDecimal', 'Numpad .', 'N.'],
    ['KEY_KPSLASH', 'NumpadDivide', 'Numpad /', 'N/'],
    ['KEY_KPASTERISK', 'NumpadMultiply', 'Numpad *', 'N*'],
    ['KEY_KPMINUS', 'NumpadSubtract', 'Numpad -', 'N-'],
    ['KEY_KPPLUS', 'NumpadAdd', 'Numpad +', 'N+'],
    ['KEY_KPEQUAL', 'NumpadEqual', 'Numpad =', 'N='],
    ['KEY_KPENTER', 'NumpadEnter', 'Numpad Enter', 'N↵'],
    ['KEY_NUMLOCK', 'NumLock', 'Num Lock', 'NumLk'],
  ]),
  ...group('System', [
    ['KEY_SYSRQ', 'PrintScreen', 'Print Screen', 'PrtSc'],
    ['KEY_SCROLLLOCK', 'ScrollLock', 'Scroll Lock', 'ScrLk'],
    ['KEY_PAUSE', 'Pause', 'Pause / Break', 'Pause'],
    ['KEY_COMPOSE', 'ContextMenu', 'Menu', 'Menu'],
  ]),
  ...group('Special', [
    ['KEY_CALC', 'LaunchApp2', 'Calculator', 'Calc'],
    ['KEY_MAIL', 'LaunchMail', 'Mail', 'Mail'],
    ['KEY_HOMEPAGE', 'BrowserHome', 'Browser Home', 'WWW'],
    ['KEY_BACK', 'BrowserBack', 'Browser Back', '⇠'],
    ['KEY_FORWARD', 'BrowserForward', 'Browser Forward', '⇢'],
    ['KEY_REFRESH', 'BrowserRefresh', 'Browser Refresh', '⟳'],
    ['KEY_SEARCH', 'BrowserSearch', 'Browser Search', 'Find'],
  ]),
];

const BY_EVDEV = new Map(KEYS.map((k) => [k.evdev, k]));
const BY_CODE = new Map(KEYS.map((k) => [k.code, k]));

export const keyByEvdev = (evdev: string) => BY_EVDEV.get(evdev);
export const keyByCode = (code: string) => BY_CODE.get(code);

/** Modifiers that can be held together with another key to make a combo, in display order. */
export const COMBO_MODIFIERS = [
  { evdev: 'KEY_LEFTCTRL', label: 'Ctrl', symbol: '⌃' },
  { evdev: 'KEY_LEFTSHIFT', label: 'Shift', symbol: '⇧' },
  { evdev: 'KEY_LEFTALT', label: 'Alt', symbol: '⌥' },
  { evdev: 'KEY_LEFTMETA', label: 'Super', symbol: '◆' },
] as const;
