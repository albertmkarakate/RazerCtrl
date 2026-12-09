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
  effects: string[];
  zones: string[];
}

export interface Device {
  id: string;
  name: string;
  type: string;
  vid_pid: string;
  firmware: string | null;
  capabilities: DeviceCapabilities;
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

  getDevices: () => request<Device[]>('/devices'),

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

  async setExternalColor(ip: string, color: string) {
    try {
      // Remote node receiver pattern: http://IP:5000/set_color/color
      return await fetch(`http://${ip}:5000/set_color/${color}`, { mode: 'no-cors' });
    } catch (e) {
      console.error('External sync failed', e);
    }
  },
};
