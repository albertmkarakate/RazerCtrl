import { useSyncExternalStore } from 'react';

/**
 * What the dashboard shows, chosen on the System page's Dashboard tab and kept in this browser:
 * its cards, how much the System Performance card shows, and which drives it lists.
 */
export const DASHBOARD_KEY = 'razerctrl.dashboard';

export type DashboardCard = 'hero' | 'devices' | 'performance' | 'profile';
export type StatItem =
  | 'cpu'
  | 'cores'
  | 'clocks'
  | 'gpu'
  | 'memory'
  | 'swap'
  | 'fans'
  | 'drives'
  | 'driveSpeed'
  | 'network'
  | 'power';
export type Level = 'basic' | 'standard' | 'detailed' | 'custom';

export const CARDS: { id: DashboardCard; label: string; hint: string }[] = [
  { id: 'hero', label: 'Welcome banner', hint: 'The greeting, connected devices, lowest battery and setup state' },
  { id: 'devices', label: 'Devices', hint: 'A card for each connected device' },
  { id: 'performance', label: 'System performance', hint: 'Live readings of this computer' },
  { id: 'profile', label: 'Active profile', hint: 'The last profile applied, and a quick switch' },
];

export const STAT_ITEMS: { id: StatItem; label: string; hint: string }[] = [
  { id: 'cpu', label: 'CPU', hint: 'Temperature, load and model' },
  { id: 'gpu', label: 'GPU', hint: 'Temperature, load, power and video memory' },
  { id: 'cores', label: 'Every core', hint: 'The load and clock of each core' },
  { id: 'clocks', label: 'Clocks', hint: 'CPU and GPU clock speeds, and the GPU’s power limit' },
  { id: 'memory', label: 'Memory', hint: 'RAM in use' },
  { id: 'swap', label: 'Swap', hint: 'Swap in use, with memory' },
  { id: 'fans', label: 'Fans', hint: 'Fan speeds the sensors report' },
  { id: 'power', label: 'Power mode', hint: 'The power profile, and a laptop’s battery' },
  { id: 'drives', label: 'Drives', hint: 'Space and temperature of each drive' },
  { id: 'driveSpeed', label: 'Drive speed', hint: 'How fast each drive reads and writes' },
  { id: 'network', label: 'Network', hint: 'Download and upload speed' },
];

export const LEVELS: { id: Level; label: string; hint: string }[] = [
  { id: 'basic', label: 'Basic', hint: 'CPU, GPU and memory' },
  { id: 'standard', label: 'Standard', hint: 'Adds fans, drives and the power mode' },
  { id: 'detailed', label: 'Detailed', hint: 'Adds every core, clocks, swap, network and drive speeds' },
  { id: 'custom', label: 'Custom', hint: 'Pick each reading yourself' },
];

const ALL_ITEMS = STAT_ITEMS.map((i) => i.id);
export const LEVEL_ITEMS: Record<Exclude<Level, 'custom'>, StatItem[]> = {
  basic: ['cpu', 'gpu', 'memory'],
  standard: ['cpu', 'gpu', 'memory', 'fans', 'drives', 'power'],
  detailed: ALL_ITEMS,
};

export interface DashboardSettings {
  cards: Record<DashboardCard, boolean>;
  level: Level;
  /** The readings a Custom level shows. */
  custom: StatItem[];
  /** Ids of drives left off the dashboard; drives plugged in later show up. */
  hiddenDrives: string[];
}

export const DEFAULT_DASHBOARD: DashboardSettings = {
  cards: { hero: true, devices: true, performance: true, profile: true },
  level: 'standard',
  custom: LEVEL_ITEMS.standard,
  hiddenDrives: [],
};

const isLevel = (v: unknown): v is Level => LEVELS.some((l) => l.id === v);
const strings = (v: unknown) => (Array.isArray(v) ? v.filter((x): x is string => typeof x === 'string') : null);

/** The saved settings, with anything missing or damaged taken from the defaults. */
function load(): DashboardSettings {
  try {
    const raw: unknown = JSON.parse(localStorage.getItem(DASHBOARD_KEY) ?? 'null');
    if (!raw || typeof raw !== 'object' || Array.isArray(raw)) return DEFAULT_DASHBOARD;
    const r = raw as Record<string, unknown>;
    const cards = { ...DEFAULT_DASHBOARD.cards };
    if (r.cards && typeof r.cards === 'object') {
      for (const c of CARDS) {
        const v = (r.cards as Record<string, unknown>)[c.id];
        if (typeof v === 'boolean') cards[c.id] = v;
      }
    }
    const custom = strings(r.custom)?.filter((i): i is StatItem => (ALL_ITEMS as string[]).includes(i));
    return {
      cards,
      level: isLevel(r.level) ? r.level : DEFAULT_DASHBOARD.level,
      custom: custom ?? DEFAULT_DASHBOARD.custom,
      hiddenDrives: strings(r.hiddenDrives) ?? [],
    };
  } catch {
    return DEFAULT_DASHBOARD;
  }
}

let current: DashboardSettings | null = null;
const listeners = new Set<() => void>();

export function dashboardSettings(): DashboardSettings {
  current ??= load();
  return current;
}

/** Change some settings: shown at once everywhere, and remembered. */
export function updateDashboard(change: Partial<DashboardSettings>) {
  current = { ...dashboardSettings(), ...change };
  try {
    localStorage.setItem(DASHBOARD_KEY, JSON.stringify(current));
  } catch {
    // Storage full or disabled: the change still holds until the page reloads.
  }
  listeners.forEach((l) => l());
}

/** Forget the cached copy (tests reset storage between runs). */
export function reloadDashboard() {
  current = null;
  listeners.forEach((l) => l());
}

const subscribe = (l: () => void) => {
  listeners.add(l);
  return () => listeners.delete(l);
};

export function useDashboardSettings() {
  return useSyncExternalStore(subscribe, dashboardSettings, dashboardSettings);
}

/** The readings shown at a level (Custom: the ones picked). */
export function itemsFor(settings: DashboardSettings): Set<StatItem> {
  return new Set(settings.level === 'custom' ? settings.custom : LEVEL_ITEMS[settings.level]);
}

/** Turn one reading on or off: the level becomes Custom, starting from what it showed. */
export function toggleItem(settings: DashboardSettings, item: StatItem, on: boolean): Partial<DashboardSettings> {
  const items = itemsFor(settings);
  if (on) items.add(item);
  else items.delete(item);
  return { level: 'custom', custom: ALL_ITEMS.filter((i) => items.has(i)) };
}
