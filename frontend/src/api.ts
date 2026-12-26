const API_BASE = '/api';

export interface DeviceCapabilities {
  has_lighting: boolean;
  has_dpi: boolean;
  has_dpi_stages: boolean;
  has_poll_rate: boolean;
  has_matrix: boolean;
  has_brightness: boolean;
  has_battery: boolean;
  /** A wireless device's sleep timer, and the battery level at which it blinks to warn it's low. */
  has_idle_time?: boolean;
  has_low_battery_threshold?: boolean;
  max_dpi: number | null;
  poll_rates: number[];
  /** Effects of the main LED matrix. */
  effects: string[];
  zones: string[];
  /** Effects per zone ("matrix", "logo", "scroll"...); extra zones often support fewer. */
  zone_effects?: Record<string, string[]>;
  /** [rows, columns] of LEDs that each take their own colour (per-key lighting), or null. */
  matrix?: [number, number] | null;
  /** The backend can remap this device's keys and buttons. */
  has_remap?: boolean;
  /** Why its lighting can't be set now (unplugged cable, missing access...), when it can be
   *  set at other times. */
  lighting_note?: string;
  /** Its lights can be kept off while the screen saver is on. */
  has_screensaver_off?: boolean;
  /** A controller's own settings (the GameSir T4 Kaleid's), and the values they can take. */
  has_controller_settings?: boolean;
  report_rates?: number[];
  rumble_levels?: number[];
  lights_off_minutes?: number[];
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
  /**
   * Control (hotspot id) -> the code it really sends, for controls that don't send their usual
   * one: vendor software can store a mapping on the device itself. Their bindings are keyed by it.
   */
  sends: Record<string, string>;
  active: boolean;
  /** A controller being remapped: whether games see its copy before the real one, which is silent. */
  in_front?: boolean | null;
  error: string | null;
  /** Bound controls that won't change, with the reason. */
  not_applied: Record<string, string>;
  /** A mock device's remap (mock mode): kept until the backend stops, and nothing is sent. */
  mock?: boolean;
  /** Keys a keyboard stops sending while you play; runs whether remapping is on or not. */
  game_mode?: GameMode;
}

/** The switch for all remapping (Game mode included) from GET /api/remap. */
export interface Remapping {
  available: boolean;
  /** Off: the app holds no device, and each one's own settings are kept. */
  on: boolean;
  /** remap_ids of the devices set up to be remapped, and of those being remapped now. */
  remapped: string[];
  active: string[];
}

export type GameModeBlock = 'meta' | 'alt_tab' | 'alt_f4';
export interface GameMode {
  enabled: boolean;
  block: GameModeBlock[];
}

/** What a control sent when it was pressed, from detectControl. */
export interface DetectedControl {
  /** The code to key its binding by; null when nothing was pressed in time. */
  code: string | null;
  /** Every control pressed, in order: more than one for a combo, or a macro stored on the device. */
  presses: string[];
}

/** A lighting zone as a profile saved it. */
export interface ProfileZone {
  effect: string;
  colour_hex: string;
  speed: number;
  direction: 'left' | 'right';
  /** Per-key colours (effect "custom"): rows of "#rrggbb", one per LED. */
  frame?: string[][];
}

/** One device's settings in a profile; only the parts that were saved are present. */
export interface ProfileDevice {
  id: string;
  remap_id?: string | null;
  vid_pid?: string | null;
  name: string;
  type?: string | null;
  lighting?: Record<string, ProfileZone>;
  brightness?: number;
  /** Whether the lights go off while the screen saver or lock screen is on. */
  screensaver_off?: boolean;
  performance?: {
    dpi?: number[];
    dpi_stage?: number;
    dpi_stages?: number[][];
    poll_rate?: number;
    /** Seconds without use before a wireless device sleeps. */
    idle_time?: number;
    /** Battery percent at which it warns it's low. */
    low_battery_threshold?: number;
  };
  bindings?: { enabled: boolean; bindings: Record<string, string> };
  /** What couldn't be saved, and why. */
  notes?: string[];
}

export interface Profile {
  version: number;
  name: string;
  /** ISO time. */
  saved: string;
  devices: ProfileDevice[];
  /** The sound effects, when the profile keeps them. */
  sound?: {
    surround?: { enabled: boolean; hrir?: string | null };
    eq?: { enabled: boolean; preset?: string | null; gains?: number[] };
    crossfeed?: { enabled: boolean; strength?: string };
  };
}

export type ProfilePart = 'lighting' | 'performance' | 'bindings';
export type ProfileSelection = Record<string, Partial<Record<ProfilePart, boolean>>>;

export interface ProfileApplyResult {
  id: string | null;
  name: string;
  status: 'applied' | 'partial' | 'failed' | 'skipped';
  done: string[];
  problems: string[];
}

export interface ProfileApplyReport {
  name: string;
  /** False when none of its devices took any setting (e.g. none connected). */
  applied: boolean;
  results: ProfileApplyResult[];
}

/** One drive: what's mounted from it, its temperature and how fast it's reading and writing. */
export interface DriveStats {
  /** Stays the same across restarts, unlike `device` (sda and sdb can swap at boot). */
  id: string;
  name: string;
  /** The kernel's name, e.g. "nvme0n1" or "sda". */
  device: string;
  kind: 'nvme' | 'ssd' | 'hdd' | 'usb' | 'sd';
  /** Bytes. */
  size: number;
  temp: number | null;
  /** Bytes; each filesystem once, at its shortest mount point. */
  filesystems: { mount: string; fstype: string; size: number; used: number; free: number }[];
  /** Bytes per second since the last reading (null on the first). */
  read_bps: number | null;
  write_bps: number | null;
}

/** Live readings of this computer; a reading it doesn't have is null or missing. */
export interface SystemStats {
  time: number;
  cpu: {
    model: string | null;
    temp: number | null;
    sensor: string | null;
    load: number | null;
    /** The fastest core's clock. */
    mhz?: number | null;
    cores?: { load: number | null; mhz: number | null }[];
  } | null;
  gpus:
    | {
        name: string;
        temp: number | null;
        hotspot: number | null;
        load: number | null;
        fan_rpm: number | null;
        fan_percent?: number | null;
        power_w: number | null;
        power_cap_w?: number | null;
        clock_mhz?: number | null;
        mem_clock_mhz?: number | null;
        vram_used: number | null;
        vram_total: number | null;
      }[]
    | null;
  fans: { label: string; rpm: number }[] | null;
  drives: DriveStats[] | null;
  /** Bytes. */
  memory: { total: number; used: number; swap_total?: number; swap_used?: number } | null;
  /** The network adapters together, in bytes per second. */
  network?: { adapters: string[]; down_bps: number | null; up_bps: number | null } | null;
  power: {
    profile: string | null;
    choices: string[];
    source: string | null;
    /** The computer's own battery (laptops), not a wireless device's. */
    battery: { percent: number; status: string | null } | null;
    plugged_in: boolean | null;
  } | null;
}

/** An output (speakers, headset) or input (microphone) of the sound server. */
export interface AudioDevice {
  id: string;
  name: string;
  /** The connector in use, e.g. "Speakers" or "Headphones". */
  port: string | null;
  /** Percent of the loudest channel; above 100 amplifies. */
  volume: number | null;
  muted: boolean;
  default: boolean;
  /** An effect or other software device rather than hardware. */
  virtual: boolean;
  form: string | null;
  bus: string | null;
  running: boolean;
  /** For an effect output: the output it plays through. */
  through?: string | null;
}

/** An app playing (or recording) sound. */
export interface AudioStream {
  id: number;
  app: string;
  title: string | null;
  icon: string | null;
  volume: number | null;
  muted: boolean;
  /** The output (or input) it uses. */
  device: string | null;
  device_name?: string | null;
  playing: boolean;
}

export type AudioState =
  | {
      available: true;
      server: string;
      outputs: AudioDevice[];
      inputs: AudioDevice[];
      playback: AudioStream[];
      recording: AudioStream[];
    }
  | { available: false; error: string };

export type AudioKind = 'output' | 'input' | 'playback' | 'recording';
export type AudioChange = { volume?: number; muted?: boolean; default?: boolean; device?: string };

/** An equalizer preset: built in, or saved by you (its id is then its name). */
export interface EqPreset {
  id: string;
  name: string;
  gains: number[];
  builtin: boolean;
}

/** A HeSuVi impulse response: how surround sounds on headphones. */
export interface Hrir {
  id: string;
  name: string;
  channels: 7 | 14;
  rate: number;
  /** In the app's own folder (added by you or copied when used). */
  own: boolean;
}

export interface CorrectionFilter {
  type: 'peaking' | 'lowshelf' | 'highshelf' | 'lowpass' | 'highpass';
  freq: number;
  gain: number;
  q: number;
}

/** The app's own sound effects, run by PipeWire as the user service razerctrl-sound. */
export interface SoundEffectsState {
  available: boolean;
  /** Why they can't run here (a missing program). */
  problem: string | null;
  mock: boolean;
  /** Whether the effects' service runs; null when unknown. */
  running: boolean | null;
  /** Why they didn't start, the last time. */
  error: string | null;
  /** The output the effects play through; null picks the default. */
  output: string | null;
  surround: { enabled: boolean; hrir: string | null };
  eq: { enabled: boolean; preset: string | null; gains: number[] };
  correction: { name: string; preamp: number; filters: CorrectionFilter[] } | null;
  crossfeed: { enabled: boolean; strength: string };
  /** Volume taken off before the equalizer so boosts don't clip, in dB (≤ 0). */
  headroom: number;
  bands: number[];
  max_gain: number;
  presets: EqPreset[];
  crossfeed_levels: string[];
  hrirs: Hrir[];
  /** The outputs the effects make: apps pick "surround" for 7.1; "sound" is the default. */
  nodes: { surround: string; sound: string };
  /** Other apps' surround effects that would process sound twice. */
  others: { id: string; name: string; problem: string | null }[];
}

export interface EffectsChange {
  output?: string | null;
  surround?: { enabled?: boolean; hrir?: string };
  eq?: { enabled?: boolean; preset?: string; gains?: number[] };
  crossfeed?: { enabled?: boolean; strength?: string };
}

export interface OutputFormat {
  format: string;
  bits: number | null;
  channels: number | null;
  rates: number[];
}

export interface SampleSpec {
  bits: number | null;
  float: boolean;
  channels: number;
  rate: number;
}

/** What an output's hardware plays, and what it runs at now. */
export interface OutputQuality {
  id: string;
  name: string;
  card: string | null;
  bus: string | null;
  now: SampleSpec | null;
  /** From the USB card's own list; null when the card doesn't say. */
  formats: OutputFormat[] | null;
  rates: number[] | null;
  bits: number[] | null;
  /** Rates music comes in (44.1 kHz and up) that it plays. */
  music_rates: number[];
}

export interface QualityState {
  /** PipeWire's rate and the rates it may switch between. */
  clock: { rate: number | null; allowed: number[] } | null;
  /** Whether PipeWire switches rate to match what's playing. */
  match: boolean;
  outputs: OutputQuality[];
}

/** A wireless device's battery saver: what changes when its battery runs low. */
export interface BatteryRule {
  enabled: boolean;
  /** Starts at or below this percent, when not charging. */
  low: number;
  /** Ends above this percent, or when charging. At least 10 above low. */
  high: number;
  /** What it does; null leaves a setting alone. It only ever lowers one. */
  saver: { poll_rate: number | null; brightness: number | null; idle_time: number | null; profile: string | null };
  /** When it ends: null puts back what it changed, else this profile is applied. */
  back_profile: string | null;
}

export interface BatteryStatus {
  active: boolean;
  battery?: number;
  charging?: boolean;
  /** ISO times. */
  checked?: string;
  since?: string;
  ended?: string;
  /** The battery level it started at. */
  level?: number;
  /** What it did ("polling 125 Hz", "lights off"), and what it put back. */
  done?: string[];
  restored?: string[];
  /** Why it ended: "charging", "back to 45%", "the battery saver was turned off". */
  reason?: string;
  problems?: string[];
}

export interface SystemInfo {
  user: string | null;
  hostname: string;
  os: string;
  kernel: string;
  /** Where the app keeps its settings, e.g. "~/.config/razerctrl". */
  config_dir?: string;
}

/** A lighting zone's current look, or `unsupported`: an effect the app can't set (such as custom frames). */
export interface ZoneLighting {
  effect?: string;
  colour_hex?: string;
  speed?: number;
  direction?: string;
  /** Per-key colours (effect "custom"): rows of "#rrggbb", one per LED. */
  frame?: string[][];
  unsupported?: string;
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
  /** Seconds without use before a wireless device sleeps (60-900). */
  idle_time?: number;
  /** Battery percent at which it blinks to warn it's low (5-25). */
  low_battery_threshold?: number;
  /** Its lights go off while the screen saver is on. */
  lights_off_with_screensaver?: boolean;
  /** Which of a keypad's single-colour profile lights are on (the Tartarus has a red, a green
   *  and a blue one). */
  profile_leds?: Partial<Record<ProfileLed, boolean>>;
  /** A controller's settings, as it has them with the changes on their way to it. */
  controller?: ControllerSettings;
}

export interface ControllerSettings {
  /** Hz; null until read from the controller. */
  report_rate: number | null;
  /** [left, right] motor strength, %. */
  rumble: [number, number] | null;
  /** Minutes without use before its lights sleep; 0 is never. */
  lights_off: number | null;
  /** Whether they've been read from the controller. */
  known: boolean;
  read_at: string | null;
  /** A change (or a read) is waiting to be saved to it. */
  pending: boolean;
  /** "error" after the last trip to the controller failed. */
  status: string;
}

export type ProfileLed = 'red' | 'green' | 'blue';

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

/** One part of the Ctrl Engine from GET /api/engine: a driver, the remapper or a separate program. */
export interface EnginePart {
  id: string;
  name: string;
  /** The separate program it goes through; null when the app reaches the devices itself. */
  service: string | null;
  /** idle: nothing of its kind is connected; off: optional, and not turned on. */
  state: 'ok' | 'idle' | 'off' | 'problem' | 'mock';
  detail: string;
  /** Names of its connected devices. */
  devices: string[];
}

/** The firmware's thermal mode (the kernel's platform profile), such as an Alienware's. */
export type ThermalProfile =
  | 'low-power'
  | 'cool'
  | 'quiet'
  | 'balanced'
  | 'balanced-performance'
  | 'performance'
  | 'max-power';
export interface ThermalModeState {
  available: boolean;
  /** The kernel driver, e.g. "alienware-wmi". */
  driver?: string;
  /** The mode now: one of choices, or another the firmware has, such as "custom". */
  profile?: string;
  choices?: ThermalProfile[];
  /** Whether the Ctrl app may change it; if not, command is the udev rule that lets it. */
  writable?: boolean;
  /** The mode picked on the PC page, put back at start if the firmware went back to Custom. */
  remembered?: ThermalProfile | null;
  command?: string;
}

/** The computer's power mode, through power-profiles-daemon, and what the CPU is set to. */
export type PowerProfile = 'power-saver' | 'balanced' | 'performance';
export interface PowerModeState {
  available: boolean;
  error: string | null;
  profile: PowerProfile | null;
  choices: PowerProfile[];
  /** Programs keeping a mode while they run (an app rule, CachyOS's game-performance). */
  holds: { profile: PowerProfile; reason: string; app: string }[];
  holdable: PowerProfile[];
  /** Why Performance is held back (e.g. "high-operating-temperature"), or "". */
  degraded: string;
  cpu: {
    driver: string | null;
    mode: string | null;
    governor: string | null;
    epp: string | null;
    boost: boolean | null;
    max_mhz: number | null;
  };
}

/** The graphics card through LACT's daemon. */
export type GpuFanMode = 'auto' | 'static' | 'curve';
export type GpuClockKey = 'core_clock' | 'memory_clock' | 'voltage_offset';
/** MHz for the clocks (the highest the card may reach), mV for the voltage offset. */
export interface GpuClock {
  current: number;
  min: number;
  max: number;
  /** What's set in LACT; null: the card's own. */
  set: number | null;
  /** The card's own value; null while a clock is set and it hasn't been seen without. */
  default: number | null;
}
export interface GpuState {
  available: boolean;
  error: string | null;
  /** The command that turns LACT on, when it isn't running. */
  enable?: string;
  version?: string;
  /** Overclocking is on in the amdgpu driver. */
  overdrive?: boolean;
  /** The kernel option that turns it on, when it's off and the driver's own can be read. */
  overdrive_option?: string | null;
  id?: string;
  name?: string;
  stats?: {
    busy_percent: number | null;
    core_mhz: number | null;
    memory_mhz: number | null;
    core_mv: number | null;
    power_w: number | null;
    temps: Record<string, number>;
    vram_used: number | null;
    vram_total: number | null;
  };
  power_cap?: { current: number | null; min: number | null; max: number | null; default: number | null; set: number | null };
  /** Clock and voltage settings, with overclocking on; only those the card has. */
  clocks?: Partial<Record<GpuClockKey, GpuClock>>;
  performance_level?: string | null;
  level_set?: string | null;
  power_profile?: { modes: { index: number; name: string }[]; active: number | null };
  fan?: {
    mode: GpuFanMode;
    static_percent: number;
    curve: { temp: number; percent: number | null }[];
    rpm: number | null;
    percent: number | null;
  };
  profiles?: { names: string[]; current: string | null; auto_switch: boolean };
  /** Seconds until LACT puts the last change back, unless it's kept. */
  pending_seconds?: number;
}
export interface GpuChanges extends Partial<Record<GpuClockKey, number | null>> {
  power_cap?: number | null;
  performance_level?: 'auto' | 'low' | 'high';
  power_profile?: number | null;
  fan?: { mode: 'auto' } | { mode: 'static'; percent: number } | { mode: 'curve'; curve: number[] };
}

/** App rules: settings that follow a program or game while it runs. */
export type AppRuleWhen =
  | { kind: 'program'; name: string }
  | { kind: 'steam'; appid: number; name: string }
  | { kind: 'gamemode' };
export interface AppRule {
  id?: string;
  enabled: boolean;
  when: AppRuleWhen;
  power: 'performance' | 'power-saver' | null;
  /** The firmware's thermal mode while it runs; the one before is put back. */
  thermal?: ThermalProfile | null;
  profile: string | null;
  /** The profile applied when it ends; null: the one active before. */
  back_profile: string | null;
  game_mode: boolean;
  gpu_profile: string | null;
}
export interface AppRuleStatus {
  active: boolean;
  rule?: string;
  label?: string;
  since?: string;
  ended?: string;
  reason?: string;
  done?: string[];
  restored?: string[];
  problems?: string[];
}
export interface AppRulesState {
  rules: (AppRule & { id: string })[];
  status: AppRuleStatus;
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

const put = <T>(path: string, data: unknown) =>
  request<T>(path, {
    method: 'PUT',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(data),
  });

export const api = {
  health: () => request<Health>('/health'),

  getSystemChecks: () =>
    request<{ checks: SystemCheck[] }>('/system/checks').then((r) => r.checks),

  getEngine: () => request<{ parts: EnginePart[] }>('/engine').then((r) => r.parts),

  getDevices: () => request<Device[]>('/devices'),

  getSystemStats: () => request<SystemStats>('/system/stats'),
  getSystemInfo: () => request<SystemInfo>('/system/info'),

  // Sound, through PipeWire or PulseAudio.
  getAudio: () => request<AudioState>('/audio'),
  changeAudio: (kind: AudioKind, id: string | number, change: AudioChange) =>
    put<AudioState>(`/audio/${kind}/${encodeURIComponent(String(id))}`, change),

  getEffects: () => request<SoundEffectsState>('/audio/effects'),
  changeEffects: (change: EffectsChange) => put<SoundEffectsState>('/audio/effects', change),
  saveEqPreset: (name: string) => post<SoundEffectsState>('/audio/effects/presets', { name }),
  deleteEqPreset: (name: string) =>
    request<SoundEffectsState>(`/audio/effects/presets/${encodeURIComponent(name)}`, { method: 'DELETE' }),
  setCorrection: (name: string, text: string) =>
    put<SoundEffectsState>('/audio/effects/correction', { name, text }),
  clearCorrection: () => request<SoundEffectsState>('/audio/effects/correction', { method: 'DELETE' }),
  /** data: the .wav file, base64. */
  addHrir: (name: string, data: string) => post<SoundEffectsState>('/audio/effects/hrir', { name, data }),
  turnOffOtherEffect: (unit: string) =>
    post<SoundEffectsState>(`/audio/effects/others/${encodeURIComponent(unit)}/off`, {}),
  getQuality: () => request<QualityState>('/audio/quality'),
  setRateMatch: (match: boolean, rates?: number[]) => put<QualityState>('/audio/quality', { match, rates }),

  getRemapping: () => request<Remapping>('/remap'),
  setRemapping: (on: boolean) => put<Remapping>('/remap', { on }),
  getRemap: (remapId: string) => request<RemapState>(`/remap/${encodeURIComponent(remapId)}`),
  putGameMode: (remapId: string, gameMode: GameMode) =>
    put<RemapState>(`/remap/${encodeURIComponent(remapId)}/game-mode`, gameMode),

  putRemap: (
    remapId: string,
    data: { enabled: boolean; bindings: Record<string, string>; sends?: Record<string, string> },
  ) =>
    request<RemapState>(`/remap/${encodeURIComponent(remapId)}`, {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(data),
    }),

  /** Listen (read-only) until one of the device's controls is pressed, or for `seconds`. */
  detectControl: (remapId: string, seconds = 5) =>
    post<DetectedControl>(`/remap/${encodeURIComponent(remapId)}/detect`, { seconds }),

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

  listProfiles: () =>
    request<{ active: { name: string; applied: string | null } | null; profiles: Profile[] }>('/profiles'),
  /** Save the chosen devices' current settings as a profile (replace: overwrite one). */
  saveProfile: (data: { name: string; devices: ProfileSelection; replace?: boolean; sound?: boolean }) =>
    post<Profile>('/profiles', data),
  applyProfile: (name: string) => post<ProfileApplyReport>(`/profiles/${encodeURIComponent(name)}/apply`, {}),
  deleteProfile: (name: string) =>
    request<{ deleted: string }>(`/profiles/${encodeURIComponent(name)}`, { method: 'DELETE' }),

  getDeviceState: (serial: string) => request<DeviceState>(`/device/${encodeURIComponent(serial)}`),
  /** What each lighting zone shows now, as the daemon last set it. */
  getLighting: (serial: string) => request<Record<string, ZoneLighting>>(`/lighting/${encodeURIComponent(serial)}`),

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

  /** Give each LED its own colour: rows of "#rrggbb", the device's matrix size. */
  setFrame: (serial: string, frame: string[][]) =>
    request<{ status: string }>(`/lighting/${encodeURIComponent(serial)}/frame`, {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ frame }),
    }),

  setBrightness: (data: { serial: string; brightness: number }) => post('/brightness', data),

  /** A wireless device's sleep timer (seconds) and low-battery level (percent); either can be left out. */
  setPower: (data: { serial: string; idle_time?: number; low_battery_threshold?: number }) => post('/power', data),

  setControllerSettings: (data: { serial: string; report_rate?: number; rumble?: [number, number]; lights_off?: number }) =>
    post('/controller/settings', data),
  readControllerSettings: (serial: string) => post('/controller/settings/read', { serial }),

  getBatteryRule: (serial: string) =>
    request<{ rule: BatteryRule; status: BatteryStatus }>(`/battery-rules/${encodeURIComponent(serial)}`),
  putBatteryRule: (serial: string, rule: BatteryRule) =>
    put<{ rule: BatteryRule; status: BatteryStatus }>(`/battery-rules/${encodeURIComponent(serial)}`, rule),

  getThermalMode: () => request<ThermalModeState>('/thermal-mode'),
  setThermalMode: (profile: ThermalProfile) => put<ThermalModeState>('/thermal-mode', { profile }),
  getPowerMode: () => request<PowerModeState>('/power-mode'),
  setPowerMode: (profile: PowerProfile) => put<PowerModeState>('/power-mode', { profile }),

  getGpu: () => request<GpuState>('/gpu'),
  setGpu: (changes: GpuChanges) => post<{ revert_in: number }>('/gpu/settings', { changes }),
  confirmGpu: (keep: boolean) => post<GpuState>('/gpu/confirm', { keep }),
  setGpuProfile: (name: string | null) => put<GpuState>('/gpu/profile', { name }),
  createGpuProfile: (name: string) => post<GpuState>('/gpu/profiles', { name }),

  getAppRules: () => request<AppRulesState>('/app-rules'),
  putAppRules: (rules: AppRule[]) => put<AppRulesState>('/app-rules', { rules }),
  getAppRuleApps: () => request<{ running: string[]; steam: { appid: number; name: string }[] }>('/app-rules/apps'),

  /** Keep a device's lights off while the screen saver is on. */
  setScreensaverOff: (data: { serial: string; enabled: boolean }) => post('/lighting/screensaver', data),

  setPerformance: (data: {
    serial: string;
    dpi_x?: number;
    dpi_y?: number;
    poll_rate?: number;
    dpi_stage?: number;
    /** Edited stages, [[x, y], ...]; dpi_stage picks the active one. */
    dpi_stages?: [number, number][];
  }) => post('/performance', data),

};
