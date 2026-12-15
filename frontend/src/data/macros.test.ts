import { describe, expect, it } from 'vitest';
import { formatMs, macroSummary } from './macros';
import { hasPerKey, zoneEffects } from './lighting';
import type { DeviceCapabilities } from '../api';

describe('macros', () => {
  it('formats pauses', () => {
    expect(formatMs(120)).toBe('120 ms');
    expect(formatMs(1000)).toBe('1 s');
    expect(formatMs(1500)).toBe('1.50 s');
  });

  it('sums up a macro: key presses (not releases) and its pauses', () => {
    expect(
      macroSummary([
        { key: 'KEY_H', down: true },
        { key: 'KEY_H', down: false },
        { delay: 100 },
        { key: 'KEY_I', down: true },
        { key: 'KEY_I', down: false },
        { delay: 20 },
      ]),
    ).toBe('2 presses · 120 ms');
    expect(macroSummary([{ key: 'KEY_A', down: true }])).toBe('1 press · 0 ms');
  });
});

describe('lighting', () => {
  const caps = (extra: Partial<DeviceCapabilities>) => ({ effects: ['static', 'wave'], ...extra }) as DeviceCapabilities;

  it('knows which devices have per-key colours', () => {
    expect(hasPerKey(caps({ matrix: [6, 21] }))).toBe(true);
    expect(hasPerKey(caps({ matrix: null }))).toBe(false);
    expect(hasPerKey(caps({ matrix: [1, 0] }))).toBe(false);
    expect(hasPerKey(caps({}))).toBe(false);
  });

  it("uses a zone's own effects, else the device's", () => {
    const device = caps({ zone_effects: { logo: ['static'] } });
    expect(zoneEffects(device, 'logo')).toEqual(['static']);
    expect(zoneEffects(device, 'matrix')).toEqual(['static', 'wave']);
  });
});
