import { describe, expect, it } from 'vitest';
import { lockSummary, performanceSummary, savableParts, savedParts } from './profiles';
import type { Device, DeviceCapabilities, ProfileDevice } from '../api';

const device = (id: string, capabilities: Partial<DeviceCapabilities>): Device =>
  ({ id, name: id, type: 'keyboard', vid_pid: '', firmware: null, capabilities }) as Device;

describe('profiles', () => {
  it('saves the lighting of the keyboards the Ctrl app lights itself', () => {
    const k587 = device('input:redragon-k587-pro', { has_lighting: true, has_brightness: true, has_remap: true });
    expect(savableParts(k587)).toEqual(['lighting', 'bindings']);
    // Off its USB cable, its lighting can't be read or set.
    const k587Away = device('input:redragon-k587-pro', { has_lighting: false, has_remap: true });
    expect(savableParts(k587Away)).toEqual(['bindings']);
    const controller = device('input:3537:1004', { has_remap: true });
    expect(savableParts(controller)).toEqual(['bindings']);
  });

  it('saves a mouse’s power settings with its performance', () => {
    expect(savableParts(device('mouse', { has_idle_time: true }))).toEqual(['performance']);
    expect(savableParts(device('mouse', { has_low_battery_threshold: true }))).toEqual(['performance']);
    expect(savableParts(device('mouse', { has_dpi: true, has_lighting: true }))).toEqual(['lighting', 'performance']);
  });

  it('describes what a saved device holds', () => {
    const entry: ProfileDevice = {
      id: 'mouse',
      name: 'Mouse',
      performance: { dpi: [1600, 1600], poll_rate: 1000, idle_time: 300, low_battery_threshold: 10 },
    };
    expect(performanceSummary(entry)).toBe('1600 DPI · 1000 Hz · sleeps after 5 min · low battery at 10%');
    expect(performanceSummary({ ...entry, performance: { idle_time: 90 } })).toBe('sleeps after 90 s');
    expect(savedParts(entry)).toEqual(['performance']);

    const keyboard: ProfileDevice = { id: 'k587', name: 'K587', screensaver_off: false };
    expect(savedParts(keyboard)).toEqual(['lighting']);
    expect(lockSummary(keyboard)).toBe('lights stay on when locked');
    expect(lockSummary({ ...keyboard, screensaver_off: true })).toBe('lights off when locked');
    expect(lockSummary(entry)).toBeNull();
  });
});
