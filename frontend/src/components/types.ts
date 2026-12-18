export type DeviceCategory = 'Mouse' | 'Keyboard' | 'Keypad' | 'Headset' | 'Controller' | 'PC';

export interface Hotspot {
  id: string;
  /** Position of the control's centre, in % of the artwork. */
  x: number;
  y: number;
  /** 'lg' draws a keycap-sized marker (room for the number and the binding); default 'sm'. */
  size?: 'lg' | 'sm';
  /** Linux evdev code the control sends (KEY_*, BTN_*, REL_WHEEL+/-...); absent when that
   *  isn't known (Detect can find it) or the control sends nothing (`fixed`). */
  code?: string;
  /** The device acts on this control itself (DPI and profile buttons, Fn), so it sends nothing a
   *  binding could catch; or it's left click, which is never remapped. */
  fixed?: boolean;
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
  hotspots: Hotspot[];
  /** Region the Customize tab zooms to (photo artwork only). */
  focus?: ViewBox;
  /** Width / height of the photo when it isn't square (e.g. keyboards). */
  photoAspect?: number;
  /** The photo has a transparent background, so its edges aren't faded into the page. */
  photoCutout?: boolean;
  /** Marker size multiplier, for artwork with many small controls. Default 1. */
  markerScale?: number;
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
