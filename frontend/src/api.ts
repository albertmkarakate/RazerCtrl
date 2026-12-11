const API_BASE = '/api';

export interface DeviceCapabilities {
  has_lighting: boolean;
  has_dpi: boolean;
  has_dpi_stages: boolean;
  has_poll_rate: boolean;
  has_matrix: boolean;
  has_brightness: boolean;
  has_battery: boolean;
  max_dpi: number | null;
  poll_rates: number[];
  /** Effects of the main LED matrix. */
  effects: string[];
  zones: string[];
  /** Effects per zone ("matrix", "logo", "scroll"...); extra zones often support fewer. */
  zone_effects?: Record<string, string[]>;
  /** The backend can remap this device's keys and buttons. */
  has_remap?: boolean;
}

export interface Device {
  id: string;
  name: string;
  type: string;
  vid_pid: string;
  firmware: string | null;
  capabilities: DeviceCapabilities;
  /** "USB" / "Bluetooth" for non-Razer input devices. */
  connection?: string;
  /** Catalog entry for non-Razer devices (their names don't match the catalog). */
  catalog_id?: string;
  /** Key for /api/remap: the USB ID, or the catalog id for devices with several IDs. */
  remap_id?: string;
}

/** A step of a macro: a key or mouse button going down or up (evdev name), or a pause in ms. */
export type MacroStep = { key: string; down: boolean } | { delay: number };
export type MacroRepeat = 'once' | 'while_held' | 'toggle';
export interface Macro {
  id: string;
  name: string;
  repeat: MacroRepeat;
  steps: MacroStep[];
}
export type MacroInput = Omit<Macro, 'id'>;

export interface RemapState {
  remap_id: string;
  available: boolean;
  enabled: boolean;
  /** evdev source code -> binding ("key:KEY_A+KEY_B" or an action name). */
  bindings: Record<string, string>;
  active: boolean;
  error: string | null;
  /** Bound controls that won't change, with the reason. */
  not_applied: Record<string, string>;
}

export interface DeviceState {
  serial: string;
  name: string;
  type: string;
  firmware: string | null;
  battery: number | null;
  charging: boolean | null;
  dpi?: [number, number];
  dpi_stages?: { active: number; stages: [number, number][] };
  poll_rate?: number;
  brightness?: number;
}

export interface Health {
  status: string;
  mode: 'openrazer' | 'mock';
  daemon: boolean;
}

/** One setup check from GET /api/system/checks. */
export interface SystemCheck {
  id: string;
  label: string;
  /** ok; info: worth knowing; warn: partly working or needs a re-login; fail: needs fixing. */
  status: 'ok' | 'info' | 'warn' | 'fail';
  detail: string;
  fix: string | null;
  /** A command that fixes it, to paste into a terminal. */
  command: string | null;
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  let res: Response;
  try {
    res = await fetch(`${API_BASE}${path}`, init);
  } catch {
    throw new Error('Backend unreachable. Is it running? (npm run dev)');
  }
  if (!res.ok) {
    const body = await res.json().catch(() => null);
    if (res.status === 502 || res.status === 504 || (res.status === 500 && !body)) {
      throw new Error('Backend unreachable. Is it running? (npm run dev)');
    }
    throw new Error(body?.detail || `Request failed (${res.status})`);
  }
  return res.json();
}

const post = <T>(path: string, data: unknown) =>
  request<T>(path, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(data),
  });

export const api = {
  health: () => request<Health>('/health'),

  getSystemChecks: () =>
    request<{ checks: SystemCheck[] }>('/system/checks').then((r) => r.checks),

  getDevices: () => request<Device[]>('/devices'),

  getRemap: (remapId: string) => request<RemapState>(`/remap/${encodeURIComponent(remapId)}`),

  putRemap: (remapId: string, data: { enabled: boolean; bindings: Record<string, string> }) =>
    request<RemapState>(`/remap/${encodeURIComponent(remapId)}`, {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(data),
    }),

  // Macros are saved here and played by the remapper when a key bound to one is pressed.
  listMacros: () => request<{ macros: Macro[] }>('/macros').then((r) => r.macros),
  createMacro: (macro: MacroInput) => post<Macro>('/macros', macro),
  updateMacro: (id: string, macro: MacroInput) =>
    request<Macro>(`/macros/${encodeURIComponent(id)}`, {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(macro),
    }),
  deleteMacro: (id: string) =>
    request<{ deleted: string }>(`/macros/${encodeURIComponent(id)}`, { method: 'DELETE' }),

  getDeviceState: (serial: string) => request<DeviceState>(`/device/${encodeURIComponent(serial)}`),

  setLighting(data: {
    serial: string;
    zone?: string;
    effect: string;
    colour_hex?: string;
    speed?: number;
    direction?: string;
  }) {
    return post('/lighting', {
      zone: 'matrix',
      colour_hex: '#00ff41',
      speed: 2,
      direction: 'right',
      ...data,
    });
  },

  setBrightness: (data: { serial: string; brightness: number }) => post('/brightness', data),

  setPerformance: (data: {
    serial: string;
    dpi_x?: number;
    dpi_y?: number;
    poll_rate?: number;
    dpi_stage?: number;
  }) => post('/performance', data),

};
