import { beforeEach, describe, expect, it } from 'vitest';
import {
  DASHBOARD_KEY,
  DEFAULT_DASHBOARD,
  dashboardSettings,
  itemsFor,
  reloadDashboard,
  toggleItem,
  updateDashboard,
} from './dashboard';

beforeEach(() => {
  localStorage.removeItem(DASHBOARD_KEY);
  reloadDashboard();
});

describe('dashboard settings', () => {
  it('shows more at each level', () => {
    const at = (level: 'basic' | 'standard' | 'detailed') => itemsFor({ ...DEFAULT_DASHBOARD, level }).size;
    expect([at('basic'), at('standard'), at('detailed')]).toEqual([3, 6, 11]);
    expect(itemsFor(DEFAULT_DASHBOARD).has('drives')).toBe(true);
    expect(itemsFor(DEFAULT_DASHBOARD).has('cores')).toBe(false);
  });

  it('starts a custom set from what the level showed', () => {
    const change = toggleItem(DEFAULT_DASHBOARD, 'network', true);
    expect(change).toEqual({ level: 'custom', custom: ['cpu', 'gpu', 'memory', 'fans', 'power', 'drives', 'network'] });
    expect(toggleItem({ ...DEFAULT_DASHBOARD, level: 'basic' }, 'cpu', false)).toEqual({
      level: 'custom',
      custom: ['gpu', 'memory'],
    });
  });

  it('remembers changes, and ignores damaged ones', () => {
    updateDashboard({ level: 'detailed', hiddenDrives: ['abc'] });
    reloadDashboard();
    expect(dashboardSettings()).toMatchObject({ level: 'detailed', hiddenDrives: ['abc'] });

    localStorage.setItem(
      DASHBOARD_KEY,
      JSON.stringify({ level: 'huge', cards: { devices: false, hero: 'no', profile: false }, custom: ['cpu', 'kettle', 3], hiddenDrives: 'x' }),
    );
    reloadDashboard();
    expect(dashboardSettings()).toEqual({
      cards: { hero: true, devices: false, performance: true }, // and no 'profile', a card there once was
      level: 'standard',
      custom: ['cpu'],
      hiddenDrives: [],
    });

    localStorage.setItem(DASHBOARD_KEY, '{not json');
    reloadDashboard();
    expect(dashboardSettings()).toEqual(DEFAULT_DASHBOARD);
  });
});
