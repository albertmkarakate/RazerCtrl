export type DeviceCategory = 'Mouse' | 'Keyboard' | 'Keypad' | 'Headset' | 'Controller';

export interface Hotspot {
  id: string;
  /** Position of the control's centre, in % of the artwork. */
  x: number;
  y: number;
  /** 'lg' draws a keycap-sized marker (room for the number and the binding); default 'sm'. */
  size?: 'lg' | 'sm';
}

/** A square region of the artwork, in %: left, top and side length. */
export interface ViewBox {
  x: number;
  y: number;
  size: number;
}

export interface Device {
  id: string;
  name: string;
  category: DeviceCategory;
  asset: string;
  lightingZones: string[];
  buttons: string[];
  hotspots: Hotspot[];
  /** Region the Customize tab zooms to (photo artwork only). */
  focus?: ViewBox;
}

export interface MappingConfig {
  remaps: Record<string, string>;
  lighting: Record<string, { color: string; effect: string; brightness: number }>;
  performance: {
    pollingRate: number;
    debounce: number;
    dpiStages: { value: number; color: string }[];
  };
  macros: { id: string; name: string; steps: string }[];
}
