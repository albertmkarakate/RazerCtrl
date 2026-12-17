import { describe, expect, it } from 'vitest';
import functionsData from './functions.json';
import {
  ACTION_CATEGORIES,
  MAX_TEXT,
  UNAVAILABLE_ACTIONS,
  actionHint,
  bindingGlyph,
  bindingHint,
  bindingLabel,
  bindingsByCode,
  codeLabel,
  controlCodes,
  hotspotLabel,
  isBound,
  isCombo,
  keysBinding,
  parseBinding,
  pressesLabel,
  textBinding,
  textProblem,
} from './bindings';

describe('keysBinding', () => {
  it('writes modifiers first, in Ctrl, Shift, Alt, Super order', () => {
    expect(keysBinding(['KEY_S', 'KEY_LEFTALT', 'KEY_LEFTCTRL'])).toBe('key:KEY_LEFTCTRL+KEY_LEFTALT+KEY_S');
    expect(keysBinding(['KEY_LEFTMETA', 'KEY_RIGHTSHIFT', 'KEY_A'])).toBe('key:KEY_RIGHTSHIFT+KEY_LEFTMETA+KEY_A');
  });

  it('drops a key given twice', () => {
    expect(keysBinding(['KEY_LEFTCTRL', 'KEY_C', 'KEY_C'])).toBe('key:KEY_LEFTCTRL+KEY_C');
  });
});

describe('parseBinding', () => {
  it('reads each kind of binding', () => {
    expect(parseBinding('key:KEY_LEFTCTRL+KEY_S')).toEqual({ kind: 'keys', keys: ['KEY_LEFTCTRL', 'KEY_S'] });
    expect(parseBinding('macro:abc')).toEqual({ kind: 'macro', id: 'abc' });
    expect(parseBinding('text:a+b: c')).toEqual({ kind: 'text', text: 'a+b: c' });
    expect(parseBinding('Volume Up (+1)')).toEqual({ kind: 'action', name: 'Volume Up (+1)' });
  });

  it('treats a missing, default or empty binding as unbound', () => {
    for (const binding of [undefined, null, '', 'Passthrough', 'key:']) {
      expect(parseBinding(binding)).toEqual({ kind: 'none' });
      expect(isBound(binding)).toBe(false);
    }
  });
});

describe('bindingLabel', () => {
  it('names keys, combos and actions', () => {
    expect(bindingLabel(undefined)).toBe('Default');
    expect(bindingLabel('key:KEY_LEFTCTRL+KEY_S')).toBe('Ctrl + S');
    expect(bindingLabel('key:KEY_LEFTCTRL')).toBe('Left Ctrl');
    expect(bindingLabel('key:KEY_KP1')).toBe('Numpad 1');
    expect(bindingLabel('Screenshot')).toBe('Screenshot');
  });

  it('quotes the text Type Text types, shortened', () => {
    expect(bindingLabel(textBinding('gg wp'))).toBe('Type “gg wp”');
    expect(bindingLabel(textBinding('The quick brown fox jumps over'))).toBe('Type “The quick brown fox jum…”');
  });

  it('says "Macro" until the macros have loaded', () => {
    expect(bindingLabel('macro:abc')).toBe('Macro');
  });
});

describe('bindingGlyph', () => {
  it('draws nothing for an unbound control', () => {
    expect(bindingGlyph('Passthrough')).toBeNull();
  });

  it('draws keycaps, with modifiers as symbols', () => {
    expect(bindingGlyph('key:KEY_LEFTCTRL+KEY_S')).toEqual({ text: '⌃S' });
    expect(bindingGlyph('key:KEY_LEFTCTRL')).toEqual({ text: 'Ctrl' });
    expect(bindingGlyph('key:KEY_LEFTCTRL+KEY_LEFTSHIFT')).toEqual({ text: '⌃⇧' });
    expect(bindingGlyph('key:KEY_BACKSPACE')).toEqual({ text: '⌫' });
  });

  it('draws short text or an icon for actions', () => {
    expect(bindingGlyph('DPI Up')).toEqual({ text: 'DPI+' });
    expect(bindingGlyph('Sensitivity Stage 3')).toEqual({ text: 'D3' });
    expect(bindingGlyph('Profile 2')).toEqual({ text: 'P2' });
    expect(bindingGlyph('Screenshot')).toHaveProperty('icon');
    expect(bindingGlyph('Volume Up (+5)')).toHaveProperty('icon');
    expect(bindingGlyph('macro:abc')).toHaveProperty('icon');
    expect(bindingGlyph('text:hello')).toHaveProperty('icon');
  });
});

describe('actions', () => {
  it('lists every action but Passthrough, which is no binding', () => {
    const all = functionsData.categories.flatMap((c) => c.functions).filter((f) => f !== 'Passthrough');
    expect(ACTION_CATEGORIES.flatMap((c) => c.actions)).toEqual(all);
  });

  it('marks the actions the app can’t do, and they are actions (see remapper tests)', () => {
    const all = ACTION_CATEGORIES.flatMap((c) => c.actions);
    expect(Object.keys(UNAVAILABLE_ACTIONS).sort()).toEqual([
      'Game Mode Toggle',
      'Hyper-Shift',
      'Launch Application',
      'Open File / URL',
    ]);
    for (const name of Object.keys(UNAVAILABLE_ACTIONS)) expect(all).toContain(name);
  });

  it('says what the device, desktop and text actions do', () => {
    expect(actionHint('DPI Up')).toMatch(/DPI stage of this mouse, or your Razer mouse/);
    expect(actionHint('Sensitivity Stage 2')).toBe(actionHint('DPI Cycle'));
    expect(actionHint('Profile 3')).toBe('Applies profile 3 in the order of the Profiles page.');
    expect(actionHint('Brightness Down (Device)')).toMatch(/by 10%/);
    expect(actionHint('Virtual Desktop Right')).toMatch(/KDE Plasma or GNOME/);
    expect(actionHint('Screenshot')).toBeUndefined();
    expect(bindingHint('text:hi')).toMatch(/US keyboard/);
    expect(bindingHint('key:KEY_A')).toBeUndefined();
  });

  it('checks the text Type Text can type', () => {
    expect(textProblem('Hello, world! ~`[]{}\\|')).toBeNull();
    expect(textProblem('')).toMatch(/Write the text/);
    expect(textProblem('café')).toMatch(/US keyboard/);
    expect(textProblem('x'.repeat(MAX_TEXT))).toBeNull();
    expect(textProblem('x'.repeat(MAX_TEXT + 1))).toMatch(/at most 500/);
  });
});

describe('what a control sends', () => {
  it('names codes', () => {
    expect(codeLabel('KEY_V')).toBe('V');
    expect(codeLabel('BTN_SIDE')).toBe('Mouse button 4');
    expect(codeLabel('REL_HWHEEL-')).toBe('Scroll left');
    expect(codeLabel('BTN_A')).toBe('A');
    expect(codeLabel('KEY_MACRO1')).toBe('MACRO1');
  });

  it('tells a combo from keys pressed one after another', () => {
    expect(isCombo(['KEY_LEFTCTRL', 'KEY_V'])).toBe(true);
    expect(isCombo(['KEY_LEFTCTRL', 'KEY_LEFTSHIFT', 'KEY_T'])).toBe(true);
    expect(isCombo(['KEY_H', 'KEY_I', 'KEY_I'])).toBe(false);
    expect(isCombo(['KEY_H', 'KEY_I'])).toBe(false);
    expect(isCombo(['KEY_V'])).toBe(false);
  });

  it('labels presses', () => {
    expect(pressesLabel(['KEY_LEFTSHIFT', 'KEY_LEFTCTRL', 'KEY_T'])).toBe('Ctrl + Shift + T');
    expect(pressesLabel(['KEY_H', 'KEY_I', 'KEY_I'])).toBe('H, I, I');
    expect(pressesLabel(['BTN_SIDE'])).toBe('Mouse button 4');
  });
});

describe('controlCodes and bindingsByCode', () => {
  const hotspots = [
    { id: 'side-btn-1', x: 0, y: 0, code: 'BTN_EXTRA' },
    { id: 'side-btn-2', x: 0, y: 0, code: 'BTN_SIDE' },
    { id: 'g1', x: 0, y: 0 },
    { id: 'dpi-cycle', x: 0, y: 0 },
  ];

  it('keys each control by what it was detected to send, else its usual code', () => {
    expect(controlCodes(hotspots, {})).toEqual({ 'side-btn-1': 'BTN_EXTRA', 'side-btn-2': 'BTN_SIDE' });
    // Synapse made side button 2 send V; G1 has no code of its own until it is detected.
    expect(controlCodes(hotspots, { 'side-btn-2': 'KEY_V', g1: 'KEY_F13' })).toEqual({
      'side-btn-1': 'BTN_EXTRA',
      'side-btn-2': 'KEY_V',
      g1: 'KEY_F13',
    });
    expect(controlCodes(undefined, {})).toEqual({});
  });

  it('sends the backend bindings by code, leaving out controls without one', () => {
    const codes = controlCodes(hotspots, { 'side-btn-2': 'KEY_V' });
    const map = { 'side-btn-1': 'key:KEY_F', 'side-btn-2': 'Screenshot', 'dpi-cycle': 'key:KEY_D' };
    expect(bindingsByCode(map, codes)).toEqual({ BTN_EXTRA: 'key:KEY_F', KEY_V: 'Screenshot' });
  });

  it('leaves out unbound controls', () => {
    const codes = controlCodes(hotspots, {});
    expect(bindingsByCode({ 'side-btn-1': 'Passthrough' }, codes)).toEqual({});
  });

  it('gives controls that send the same code one binding, the preferred control’s', () => {
    const codes = controlCodes(hotspots, { 'side-btn-1': 'BTN_SIDE' });
    const map = { 'side-btn-1': 'key:KEY_A', 'side-btn-2': 'key:KEY_B' };
    expect(bindingsByCode(map, codes, 'side-btn-1')).toEqual({ BTN_SIDE: 'key:KEY_A' });
    expect(bindingsByCode(map, codes, 'side-btn-2')).toEqual({ BTN_SIDE: 'key:KEY_B' });
  });
});

describe('hotspotLabel', () => {
  it('shortens control ids for their markers', () => {
    expect(hotspotLabel('key-7')).toBe('07');
    expect(hotspotLabel('profile-2')).toBe('P2');
    expect(hotspotLabel('side-btn-3')).toBe('S3');
    expect(hotspotLabel('top-2')).toBe('T2');
    expect(hotspotLabel('btn-a')).toBe('A');
    expect(hotspotLabel('d-pad-up')).toBe('↑');
    expect(hotspotLabel('backspace', 'KEY_BACKSPACE')).toBe('⌫');
    expect(hotspotLabel('g1')).toBe('G1');
    expect(hotspotLabel('sensitivity-clutch')).toBe('SC');
  });
});
