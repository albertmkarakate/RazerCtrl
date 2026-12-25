import { useEffect, useSyncExternalStore } from 'react';
import {
  api,
  type Device,
  type Profile,
  type ProfileApplyReport,
  type ProfileDevice,
  type ProfilePart,
} from '../api';
import { COLOR_EFFECTS, EFFECT_LABELS, ZONE_LABELS } from './lighting';

/**
 * Saved profiles and the last one applied, shared by the Profiles page and the dashboard.
 * The backend keeps them; this is the browser's copy, refreshed after every change.
 */
type Active = { name: string; applied: string | null } | null;
type State = { profiles: Profile[] | null; active: Active; error: string | null };

let state: State = { profiles: null, active: null, error: null };
let loading: Promise<void> | null = null;
const listeners = new Set<() => void>();

const set = (next: Partial<State>) => {
  state = { ...state, ...next };
  listeners.forEach((l) => l());
};

export function reloadProfiles(): Promise<void> {
  loading ??= api
    .listProfiles()
    .then(({ profiles, active }) => set({ profiles, active, error: null }))
    .catch((e) => set({ profiles: state.profiles ?? [], error: e instanceof Error ? e.message : String(e) }))
    .finally(() => {
      loading = null;
    });
  return loading;
}

const subscribe = (listener: () => void) => {
  listeners.add(listener);
  return () => listeners.delete(listener);
};

/** The saved profiles (null until loaded) and the last one applied, loading them on first use. */
export function useProfiles(): State {
  const snapshot = useSyncExternalStore(subscribe, () => state);
  useEffect(() => {
    if (state.profiles === null) void reloadProfiles();
  }, []);
  return snapshot;
}

/** Apply a profile, then refresh the list (the active profile may have changed). */
export async function applyProfile(name: string): Promise<ProfileApplyReport> {
  try {
    return await api.applyProfile(name);
  } finally {
    void reloadProfiles();
  }
}

export const PART_LABELS: Record<ProfilePart, string> = {
  lighting: 'Lighting',
  performance: 'Performance',
  bindings: 'Bindings',
};

/** The parts of a device a profile can save: lighting (also the keyboards the app lights
 * itself), and on Razer devices the Performance tab's DPI, polling and power settings. */
export function savableParts(device: Device): ProfilePart[] {
  const caps = device.capabilities;
  const razer = !device.id.startsWith('input:');
  const parts: ProfilePart[] = [];
  if (caps.has_lighting || (razer && caps.has_brightness)) parts.push('lighting');
  if (razer && (caps.has_dpi || caps.has_poll_rate || caps.has_idle_time || caps.has_low_battery_threshold))
    parts.push('performance');
  if (caps.has_remap) parts.push('bindings');
  return parts;
}

/** The parts a saved device entry holds. */
export function savedParts(entry: ProfileDevice): ProfilePart[] {
  const parts: ProfilePart[] = [];
  if (entry.lighting || entry.brightness != null || entry.screensaver_off != null) parts.push('lighting');
  if (entry.performance) parts.push('performance');
  if (entry.bindings) parts.push('bindings');
  return parts;
}

/** The connected device a saved entry is for: the same serial, else the same USB ID (as the backend). */
export function connectedDevice(entry: ProfileDevice, devices: Device[] | null): Device | undefined {
  if (!devices) return undefined;
  return (
    devices.find((d) => d.id === entry.id) ??
    (entry.remap_id ? devices.find((d) => d.remap_id === entry.remap_id) : undefined) ??
    (entry.vid_pid ? devices.find((d) => d.vid_pid === entry.vid_pid) : undefined)
  );
}

const RAINBOW = ['#ff2a2a', '#ffd400', '#44d62c', '#00e5ff', '#2a7fff', '#ff2fd0'];

/** Colours that sketch a profile's lighting, for its card. */
export function profileColours(profile: Profile): string[] {
  const colours: string[] = [];
  for (const entry of profile.devices) {
    for (const zone of Object.values(entry.lighting ?? {})) {
      if (zone.effect === 'none') colours.push('#1a1c21');
      else if (zone.effect === 'custom' && zone.frame) colours.push(...zone.frame.flat().map((c) => c.toLowerCase()));
      else if (COLOR_EFFECTS.has(zone.effect)) colours.push(zone.colour_hex);
      else colours.push(...RAINBOW);
    }
  }
  return [...new Set(colours)];
}

/** "Static", or "Static · +2 zones" */
export function lightingSummary(entry: ProfileDevice): string | null {
  const zones = Object.entries(entry.lighting ?? {});
  if (!zones.length) return null;
  const [zone, main] = zones.find(([z]) => z === 'matrix') ?? zones[0];
  const label = EFFECT_LABELS[main.effect] ?? main.effect;
  const where = zone === 'matrix' ? '' : ` (${ZONE_LABELS[zone] ?? zone})`;
  return zones.length > 1 ? `${label}${where} · +${zones.length - 1} ${zones.length === 2 ? 'zone' : 'zones'}` : `${label}${where}`;
}

/** "1600 DPI · stage 2 of 5 · 1000 Hz · sleeps after 5 min · low battery at 10%" */
export function performanceSummary(entry: ProfileDevice): string | null {
  const p = entry.performance;
  if (!p) return null;
  const parts: string[] = [];
  if (p.dpi) parts.push(`${p.dpi[0] === p.dpi[1] ? p.dpi[0] : p.dpi.join('×')} DPI`);
  if (p.dpi_stage) parts.push(p.dpi_stages ? `stage ${p.dpi_stage} of ${p.dpi_stages.length}` : `stage ${p.dpi_stage}`);
  if (p.poll_rate) parts.push(`${p.poll_rate} Hz`);
  if (p.idle_time != null)
    parts.push(`sleeps after ${p.idle_time % 60 === 0 ? `${p.idle_time / 60} min` : `${p.idle_time} s`}`);
  if (p.low_battery_threshold != null) parts.push(`low battery at ${p.low_battery_threshold}%`);
  return parts.join(' · ') || null;
}

/** Whether the saved lights go off while the screen is locked. */
export function lockSummary(entry: ProfileDevice): string | null {
  if (entry.screensaver_off == null) return null;
  return entry.screensaver_off ? 'lights off when locked' : 'lights stay on when locked';
}

/** "3 bindings, applied" / "No bindings" */
export function bindingsSummary(entry: ProfileDevice): string | null {
  const b = entry.bindings;
  if (!b) return null;
  const n = Object.keys(b.bindings).length;
  if (!n) return 'No bindings';
  return `${n} ${n === 1 ? 'binding' : 'bindings'}${b.enabled ? '' : ', switched off'}`;
}

/** "Surround, equalizer and crossfeed on" / "All off", for a profile's sound effects. */
export function soundSummary(sound: Profile['sound']): string | null {
  if (!sound) return null;
  const on = [
    sound.surround?.enabled && 'surround',
    sound.eq?.enabled && 'equalizer',
    sound.crossfeed?.enabled && 'crossfeed',
  ].filter((x): x is string => !!x);
  if (!on.length) return 'All off';
  const list = on.length === 1 ? on[0] : `${on.slice(0, -1).join(', ')} and ${on[on.length - 1]}`;
  return `${list[0].toUpperCase()}${list.slice(1)} on`;
}

export function formatWhen(iso: string | null | undefined): string {
  if (!iso) return '';
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return '';
  return date.toLocaleString(undefined, { dateStyle: 'medium', timeStyle: 'short' });
}

/** One line on how applying went, for a status message. */
export function applySummary(report: ProfileApplyReport): { kind: 'ok' | 'info' | 'error'; text: string } {
  const by = (s: string) => report.results.filter((r) => r.status === s).map((r) => r.name);
  const [partial, failed, skipped] = ['partial', 'failed', 'skipped'].map(by);
  if (!report.applied) {
    return {
      kind: failed.length ? 'error' : 'info',
      text: failed.length
        ? `“${report.name}” couldn't be applied.`
        : `None of the devices in “${report.name}” are connected, so nothing changed.`,
    };
  }
  const bits = [`Applied “${report.name}”`];
  if (partial.length || failed.length) bits.push(`with problems on ${[...partial, ...failed].join(', ')}`);
  if (skipped.length) bits.push(`${skipped.join(', ')} ${skipped.length > 1 ? 'aren’t' : 'isn’t'} connected`);
  return { kind: partial.length || failed.length ? 'info' : 'ok', text: `${bits.join('; ')}.` };
}
