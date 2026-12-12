import { useEffect, useMemo, useRef, useState, type Key, type ReactNode } from 'react';
import {
  Check,
  HeartPulse,
  Palette,
  Play,
  PowerOff,
  Radio,
  Rainbow,
  Shuffle,
  Sparkle,
  Sparkles,
  Sun,
  Trash2,
  Waves,
  Zap,
  type LucideIcon,
} from 'lucide-react';
import { api, type Device, type DeviceState, type ZoneLighting } from '../api';
import {
  COLOR_EFFECTS,
  DIRECTION_EFFECTS,
  EFFECT_LABELS,
  EFFECT_ORDER,
  SPEED_EFFECTS,
  ZONE_LABELS,
  zoneEffects,
} from '../data/lighting';
import { DeviceArt } from './DeviceArt';
import { DeviceLightingPreview } from './LightingPhoto';
import { LightingPreview } from './LightingPreview';

type Speed = 1 | 2 | 3;
type Settings = { effect: string; color: string; speed: Speed; direction: 'left' | 'right' };
type Preset = Settings & { id: string; name: string; builtIn?: boolean };
type Status = { kind: 'ok' | 'info' | 'error' | 'busy'; text: string } | null;

const EFFECT_ICONS: Record<string, LucideIcon> = {
  static: Palette,
  spectrum: Rainbow,
  wave: Waves,
  breath: HeartPulse,
  breath_random: Shuffle,
  reactive: Zap,
  starlight: Sparkles,
  starlight_random: Sparkle,
  ripple: Radio,
  none: PowerOff,
};

const SWATCHES = ['#ff2a2a', '#ff7a1a', '#ffd400', '#44d62c', '#00e5ff', '#2a7fff', '#7c3aed', '#ff2fd0', '#ffffff'];
const SPEED_LABELS: Record<Speed, string> = { 1: 'Short', 2: 'Medium', 3: 'Long' };
const HEX = /^#[0-9a-f]{6}$/i;

const preset = (id: string, name: string, s: Partial<Settings>): Preset => ({
  id,
  name,
  builtIn: true,
  effect: 'static',
  color: '#44d62c',
  speed: 2,
  direction: 'right',
  ...s,
});
const BUILT_IN: Preset[] = [
  preset('b-spectrum', 'Spectrum cycle', { effect: 'spectrum' }),
  preset('b-wave', 'Rainbow wave', { effect: 'wave' }),
  preset('b-green', 'Neon green', { color: '#44d62c' }),
  preset('b-white', 'Plain white', { color: '#ffffff' }),
  preset('b-breath', 'Breathing red', { effect: 'breath', color: '#ff2a2a' }),
  preset('b-reactive', 'Reactive cyan', { effect: 'reactive', color: '#00e5ff' }),
  preset('b-starlight', 'Starlight blue', { effect: 'starlight', color: '#2a7fff' }),
  preset('b-off', 'Lights off', { effect: 'none' }),
];

// Studio remembers your last settings and presets in this browser.
const STORE = 'razerctrl.studio';
type Saved = {
  settings: Settings;
  targetId: string | null;
  zone: string;
  allDevices: boolean;
  liveSync: boolean;
  recent: string[];
  presets: Preset[];
};
const DEFAULTS: Saved = {
  settings: { effect: 'static', color: '#44d62c', speed: 2, direction: 'right' },
  targetId: null,
  zone: 'matrix',
  allDevices: false,
  liveSync: true,
  recent: [],
  presets: [],
};
function loadSaved(): Saved {
  try {
    const raw = JSON.parse(localStorage.getItem(STORE) ?? 'null');
    if (!raw || typeof raw !== 'object') return DEFAULTS;
    return { ...DEFAULTS, ...raw, settings: { ...DEFAULTS.settings, ...raw.settings } };
  } catch {
    return DEFAULTS;
  }
}

const errorText = (e: unknown) => (e instanceof Error ? e.message : String(e));
const listNames = (names: string[]) =>
  names.length <= 1 ? names.join('') : `${names.slice(0, -1).join(', ')} and ${names[names.length - 1]}`;

/** Where an effect goes on a device: the given zone, or (zone null) its main LEDs when they can
 * show it, otherwise every zone that can. Empty when it can't show the effect at all. */
function zonesFor(device: Device, effect: string, zone: string | null): string[] {
  const caps = device.capabilities;
  if (zone) return zoneEffects(caps, zone).includes(effect) ? [zone] : [];
  if (caps.zones.includes('matrix') && zoneEffects(caps, 'matrix').includes(effect)) return ['matrix'];
  return caps.zones.filter((z) => zoneEffects(caps, z).includes(effect));
}

/** A small preview of what a preset or effect looks like. */
function Swatch({ effect, color, className = 'h-6 w-6' }: { effect: string; color: string; className?: string }) {
  const style =
    effect === 'none'
      ? { background: '#16181d' }
      : COLOR_EFFECTS.has(effect)
        ? { background: color }
        : { background: 'conic-gradient(#ff2a2a, #ffd400, #44d62c, #00e5ff, #2a7fff, #ff2fd0, #ff2a2a)' };
  return <span className={`inline-block shrink-0 rounded-full border border-white/10 ${className}`} style={style} />;
}

function Card({ title, hint, right, children }: { title: string; hint?: string; right?: ReactNode; children: ReactNode }) {
  return (
    <section className="rounded-3xl border border-white/6 bg-white/[0.03] p-5">
      <div className="flex items-center justify-between gap-3">
        <h3 className="text-[11px] font-semibold uppercase tracking-[0.25em] text-zinc-400">{title}</h3>
        {right}
      </div>
      {hint && <p className="mt-2 text-xs leading-relaxed text-zinc-500">{hint}</p>}
      <div className="mt-4">{children}</div>
    </section>
  );
}

function Choice({
  active,
  onClick,
  children,
  disabled,
  title,
}: {
  active: boolean;
  onClick: () => void;
  children: ReactNode;
  disabled?: boolean;
  title?: string;
  key?: Key;
}) {
  return (
    <button
      onClick={onClick}
      disabled={disabled}
      title={title}
      aria-pressed={active}
      className={`rounded-xl border px-3 py-2 text-[11px] font-bold uppercase tracking-widest transition ${
        active
          ? 'border-emerald-400/40 bg-emerald-400/10 text-emerald-300'
          : 'border-white/6 bg-white/[0.03] text-zinc-400 hover:text-zinc-200 disabled:cursor-not-allowed disabled:opacity-35 disabled:hover:text-zinc-400'
      }`}
    >
      {children}
    </button>
  );
}

/**
 * The lighting studio: pick a device (or all of them), an effect and its colour, speed and
 * direction, see a preview, and send it. Live Sync sends each change; otherwise Apply does.
 */
export function StudioPage({ devices }: { devices: Device[] | null }) {
  const initial = useMemo(loadSaved, []);
  const [settings, setSettings] = useState<Settings>(initial.settings);
  const [targetId, setTargetId] = useState<string | null>(initial.targetId);
  const [targetZone, setTargetZone] = useState(initial.zone);
  const [allDevices, setAllDevices] = useState(initial.allDevices);
  const [liveSync, setLiveSync] = useState(initial.liveSync);
  const [recent, setRecent] = useState<string[]>(initial.recent);
  const [userPresets, setUserPresets] = useState<Preset[]>(initial.presets);
  const [hexInput, setHexInput] = useState(initial.settings.color);
  const [presetName, setPresetName] = useState('');
  const [status, setStatus] = useState<Status>(null);
  const [deviceState, setDeviceState] = useState<DeviceState | null>(null);
  const [brightness, setBrightness] = useState<number | null>(null);
  // Only a change to the look is sent: opening Studio or picking a device or zone changes nothing.
  const unsent = useRef(false);
  const sendSeq = useRef(0);
  // What the chosen device shows now, read from it. The editor takes that look when Studio opens
  // and when a device or zone is picked, unless there are changes that haven't been sent.
  const [current, setCurrent] = useState<{ id: string; zones: Record<string, ZoneLighting> } | null>(null);
  const editSeq = useRef(0);
  /** The device whose look the editor takes when its lighting arrives ('*': the first one). */
  const adoptNext = useRef<string | null>('*');
  const brightnessTimer = useRef<number | undefined>(undefined);

  useEffect(() => {
    localStorage.setItem(
      STORE,
      JSON.stringify({ settings, targetId, zone: targetZone, allDevices, liveSync, recent, presets: userPresets }),
    );
  }, [settings, targetId, targetZone, allDevices, liveSync, recent, userPresets]);
  useEffect(() => setHexInput(settings.color), [settings.color]);

  const lightingDevices = useMemo(
    () => (devices ?? []).filter((d) => d.capabilities.has_lighting && d.capabilities.zones.length > 0),
    [devices],
  );
  const target = lightingDevices.find((d) => d.id === targetId) ?? lightingDevices[0] ?? null;
  const zones = target?.capabilities.zones ?? [];
  const zone = zones.includes(targetZone) ? targetZone : zones[0] ?? 'matrix';
  const targetLabel = target ? (zone === 'matrix' ? target.name : `${target.name} (${ZONE_LABELS[zone] ?? zone})`) : '';
  const zoneRef = useRef(zone);
  zoneRef.current = zone;
  const allRef = useRef(allDevices);
  allRef.current = allDevices;
  const targetIdRef = useRef(target?.id);
  targetIdRef.current = target?.id;

  /** The devices an effect is sent to, and the zones on each (none: it can't show it). */
  const plan = (effect: string) =>
    allDevices
      ? lightingDevices.map((device) => ({ device, zones: zonesFor(device, effect, null) }))
      : target
        ? [{ device: target, zones: zonesFor(target, effect, zone) }]
        : [];
  const reach = (effect: string) => plan(effect).filter((p) => p.zones.length).length;

  const change = (patch: Partial<Settings>) => {
    unsent.current = true;
    editSeq.current += 1;
    setSettings((s) => ({ ...s, ...patch }));
  };

  /** Put a zone's current look in the editor. Changes that haven't been sent are kept unless `force`. */
  const adopt = (look: ZoneLighting | undefined, force = false) => {
    const effect = look?.effect;
    if (!look || !effect || !EFFECT_LABELS[effect] || (unsent.current && !force)) return;
    const patch: Partial<Settings> = { effect };
    if (COLOR_EFFECTS.has(effect) && look.colour_hex && HEX.test(look.colour_hex)) patch.color = look.colour_hex.toLowerCase();
    if (SPEED_EFFECTS.has(effect) && look.speed) patch.speed = Math.max(1, Math.min(3, Math.round(look.speed))) as Speed;
    if (DIRECTION_EFFECTS.has(effect)) patch.direction = look.direction === 'left' ? 'left' : 'right';
    unsent.current = false;
    setSettings((s) => ({ ...s, ...patch }));
  };

  /** Read what a device shows now. With `take`, the editor takes the look too (see adopt). */
  const loadCurrent = (id: string, take: boolean) => {
    const seq = editSeq.current;
    api
      .getLighting(id)
      .then((zones) => {
        if (targetIdRef.current !== id) return; // another device was picked meanwhile
        setCurrent({ id, zones });
        const wanted = adoptNext.current === id || adoptNext.current === '*';
        if (wanted) adoptNext.current = null;
        // Nothing was changed while it was read, and the editor is for this device alone.
        if ((take || wanted) && !allRef.current && seq === editSeq.current) adopt(zones[zoneRef.current]);
      })
      .catch(() => {
        if (targetIdRef.current === id) setCurrent(null);
      });
  };
  const addRecent = (color: string) =>
    setRecent((r) => [color, ...r.filter((c) => c.toLowerCase() !== color.toLowerCase())].slice(0, 8));

  const send = async (s: Settings) => {
    const seq = ++sendSeq.current;
    const label = EFFECT_LABELS[s.effect] ?? s.effect;
    const planned = plan(s.effect);
    const jobs = planned.flatMap(({ device, zones }) => zones.map((z) => ({ device, zone: z })));
    const skipped = planned.filter((p) => !p.zones.length).map((p) => p.device.name);
    if (!jobs.length) {
      setStatus({
        kind: 'info',
        text: !lightingDevices.length
          ? 'No device with lighting is connected.'
          : `${allDevices ? 'No connected device' : targetLabel} can't show ${label}, so nothing was sent.`,
      });
      return;
    }
    setStatus({ kind: 'busy', text: `Sending ${label}…` });
    const results = await Promise.allSettled(
      jobs.map(({ device, zone: z }) =>
        api.setLighting({
          serial: device.id,
          zone: z,
          effect: s.effect,
          colour_hex: s.color,
          speed: s.speed,
          direction: s.direction,
        }),
      ),
    );
    if (seq !== sendSeq.current) return; // a newer change is on its way
    const shown = targetIdRef.current;
    if (shown && jobs.some((j) => j.device.id === shown)) loadCurrent(shown, false);
    const failed = results.flatMap((r, i) =>
      r.status === 'rejected' ? [`${jobs[i].device.name}: ${errorText(r.reason)}`] : [],
    );
    const done: string[] = [];
    jobs.forEach((j, i) => {
      if (results[i].status === 'fulfilled' && !done.includes(j.device.name)) done.push(j.device.name);
    });
    if (failed.length) {
      setStatus({ kind: 'error', text: failed.join(' · ') });
      return;
    }
    const left = skipped.length
      ? ` ${listNames(skipped)} can't show it, so ${skipped.length > 1 ? 'they were' : 'it was'} left as before.`
      : '';
    setStatus({ kind: 'ok', text: `${listNames(done)} ${done.length > 1 ? 'are' : 'is'} showing ${label}.${left}` });
  };

  // Live Sync: send shortly after each change (and any unsent ones when it's switched on).
  const settingsKey = JSON.stringify(settings);
  useEffect(() => {
    if (!liveSync || !unsent.current) return;
    const timer = setTimeout(() => {
      unsent.current = false;
      void send(settings);
    }, 250);
    return () => clearTimeout(timer);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [settingsKey, liveSync]);

  const apply = () => {
    unsent.current = false;
    if (COLOR_EFFECTS.has(settings.effect)) addRecent(settings.color);
    void send(settings);
  };

  // The chosen device's current lighting: read when it's picked, and again when you come back to
  // the window, since another app or a profile may have changed it.
  useEffect(() => {
    setCurrent(null);
    if (target) loadCurrent(target.id, false);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [target?.id]);
  useEffect(() => {
    const onFocus = () => {
      if (targetIdRef.current) loadCurrent(targetIdRef.current, true);
    };
    window.addEventListener('focus', onFocus);
    return () => window.removeEventListener('focus', onFocus);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // Battery, firmware and brightness of the chosen device.
  useEffect(() => {
    setDeviceState(null);
    setBrightness(null);
    if (!target) return;
    let cancelled = false;
    api
      .getDeviceState(target.id)
      .then((state) => {
        if (cancelled) return;
        setDeviceState(state);
        setBrightness(typeof state.brightness === 'number' ? Math.round(state.brightness) : null);
      })
      .catch(() => {});
    return () => {
      cancelled = true;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [target?.id]);

  const changeBrightness = (value: number) => {
    if (!target) return;
    setBrightness(value);
    const { id, name } = target;
    window.clearTimeout(brightnessTimer.current);
    brightnessTimer.current = window.setTimeout(() => {
      api
        .setBrightness({ serial: id, brightness: value })
        .then(() => setStatus({ kind: 'ok', text: `${name} brightness is ${value}%.` }))
        .catch((e) => setStatus({ kind: 'error', text: errorText(e) }));
    }, 200);
  };
  useEffect(() => () => window.clearTimeout(brightnessTimer.current), []);

  const commitHex = () => {
    const value = hexInput.startsWith('#') ? hexInput : `#${hexInput}`;
    if (HEX.test(value)) {
      change({ color: value.toLowerCase() });
      addRecent(value.toLowerCase());
    } else {
      setHexInput(settings.color);
    }
  };

  const presets = [...BUILT_IN, ...userPresets];
  const isCurrent = (p: Preset) =>
    p.effect === settings.effect &&
    (!COLOR_EFFECTS.has(p.effect) || p.color.toLowerCase() === settings.color.toLowerCase()) &&
    (!SPEED_EFFECTS.has(p.effect) || p.speed === settings.speed) &&
    (!DIRECTION_EFFECTS.has(p.effect) || p.direction === settings.direction);
  const savePreset = () => {
    const name = presetName.trim().slice(0, 40);
    if (!name) return;
    setUserPresets((ps) => [...ps, { ...settings, id: `u-${Date.now().toString(36)}`, name }]);
    setPresetName('');
    setStatus({ kind: 'ok', text: `Saved the preset “${name}”.` });
  };

  const effect = settings.effect;
  const effectLabel = EFFECT_LABELS[effect] ?? effect;
  const usesColor = COLOR_EFFECTS.has(effect);
  const usesSpeed = SPEED_EFFECTS.has(effect);
  const usesDirection = DIRECTION_EFFECTS.has(effect);
  const supportedHere = reach(effect) > 0;
  const shownLook = !allDevices && target && current?.id === target.id ? current.zones[zone] : undefined;
  const lookDiffers =
    !!shownLook?.effect &&
    (shownLook.effect !== effect ||
      (usesColor && (shownLook.colour_hex ?? '').toLowerCase() !== settings.color.toLowerCase()));
  const showBrightness = !allDevices && !!target?.capabilities.has_brightness && brightness !== null;

  const statusStyle = {
    ok: 'border-emerald-400/20 bg-emerald-400/5 text-emerald-300',
    info: 'border-amber-400/30 bg-amber-400/5 text-amber-200',
    error: 'border-red-500/30 bg-red-500/10 text-red-300',
    busy: 'border-white/10 bg-white/[0.03] text-zinc-400',
  };

  return (
    <div className="studio h-full overflow-y-auto custom-scrollbar bg-[#0c0d10]">
      {/* Header */}
      <div className="sticky top-0 z-10 border-b border-white/5 bg-[#111215]/95 px-6 py-4 backdrop-blur">
        <div className="flex flex-wrap items-center justify-between gap-4">
          <div>
            <div className="text-[11px] uppercase tracking-[0.25em] text-zinc-500">Chroma Studio</div>
            <h1 className="mt-1 text-xl font-semibold tracking-tight">Lighting Editor</h1>
          </div>
          <div className="flex flex-wrap items-center gap-3">
            <button
              onClick={() => setLiveSync((v) => !v)}
              aria-pressed={liveSync}
              title={liveSync ? 'Changes are sent as you make them' : 'Changes are sent when you press Apply'}
              className={`rounded-full border px-4 py-2 text-xs font-semibold transition ${
                liveSync
                  ? 'border-emerald-400/40 bg-emerald-400/10 text-emerald-300'
                  : 'border-white/10 bg-white/5 text-zinc-400 hover:text-zinc-200'
              }`}
            >
              Live Sync {liveSync ? 'On' : 'Off'}
            </button>
            <button
              onClick={apply}
              disabled={!lightingDevices.length || !supportedHere}
              className="inline-flex items-center gap-2 rounded-xl bg-emerald-400 px-4 py-2 text-sm font-semibold text-black transition hover:brightness-110 disabled:cursor-not-allowed disabled:opacity-30"
            >
              <Play className="h-4 w-4" /> Apply
            </button>
          </div>
        </div>
        {status && (
          <div className={`mt-3 rounded-xl border px-4 py-2 text-xs ${statusStyle[status.kind]}`} role="status">
            {status.text}
          </div>
        )}
      </div>

      <div className="studio-grid gap-5 p-5">
        {/* Left: where it goes */}
        <div className="space-y-5 [grid-area:left]">
          <Card title="Output">
            {lightingDevices.length === 0 ? (
              <p className="text-xs leading-relaxed text-zinc-500">
                {devices === null ? 'Looking for devices…' : 'No connected device has lighting the app can change.'}
              </p>
            ) : (
              <div className="space-y-2">
                {lightingDevices.length > 1 && (
                  <button
                    onClick={() => setAllDevices((v) => !v)}
                    aria-pressed={allDevices}
                    className={`flex w-full items-center justify-between rounded-xl border px-3 py-2 text-left transition ${
                      allDevices ? 'border-emerald-400/40 bg-emerald-400/10' : 'border-white/6 bg-white/[0.03] hover:bg-white/[0.05]'
                    }`}
                  >
                    <span>
                      <span className={`block text-xs font-semibold ${allDevices ? 'text-emerald-300' : 'text-zinc-200'}`}>
                        All devices
                      </span>
                      <span className="block text-[10px] text-zinc-500">Every device that can show the effect</span>
                    </span>
                    {allDevices && <Check className="h-4 w-4 text-emerald-300" />}
                  </button>
                )}
                {lightingDevices.map((d) => {
                  const active = !allDevices && target?.id === d.id;
                  return (
                    <button
                      key={d.id}
                      onClick={() => {
                        setAllDevices(false);
                        setTargetId(d.id);
                        const z = d.capabilities.zones.includes(targetZone) ? targetZone : (d.capabilities.zones[0] ?? 'matrix');
                        if (current?.id === d.id) adopt(current.zones[z]);
                        else adoptNext.current = d.id;
                      }}
                      className={`w-full rounded-xl border px-3 py-2 text-left transition ${
                        active
                          ? 'border-emerald-400/40 bg-emerald-400/10'
                          : allDevices
                            ? 'border-white/6 bg-white/[0.02] opacity-70 hover:opacity-100'
                            : 'border-white/6 bg-white/[0.03] hover:bg-white/[0.05]'
                      }`}
                    >
                      <div className="flex items-center gap-3">
                        <div className="h-11 w-11 shrink-0 overflow-hidden rounded-lg bg-black/40">
                          <DeviceArt name={d.name} catalogId={d.catalog_id} thumb className="h-full w-full" />
                        </div>
                        <div className="min-w-0">
                          <div className={`truncate text-xs font-semibold ${active ? 'text-emerald-300' : 'text-zinc-200'}`}>{d.name}</div>
                          <div className="mt-0.5 text-[10px] uppercase tracking-wider text-zinc-500">
                            {d.type}
                            {allDevices && !zonesFor(d, effect, null).length && (
                              <span className="normal-case tracking-normal text-amber-300"> · can't show {effectLabel}</span>
                            )}
                          </div>
                        </div>
                      </div>
                    </button>
                  );
                })}
                {!allDevices && zones.length > 1 && (
                  <div className="pt-2">
                    <div className="mb-2 text-[10px] font-bold uppercase tracking-widest text-zinc-500">Zone</div>
                    <div className="flex flex-wrap gap-2">
                      {zones.map((z) => (
                        <Choice
                          key={z}
                          active={zone === z}
                          onClick={() => {
                            setTargetZone(z);
                            if (current && current.id === target?.id) adopt(current.zones[z]);
                          }}
                        >
                          {ZONE_LABELS[z] ?? z}
                        </Choice>
                      ))}
                    </div>
                  </div>
                )}
              </div>
            )}
          </Card>

          {showBrightness && target && (
            <Card title="Brightness" right={<span className="text-xs font-semibold text-zinc-200">{brightness}%</span>}>
              <div className="flex items-center gap-3">
                <Sun className="h-4 w-4 shrink-0 text-zinc-500" />
                <input
                  type="range"
                  min={0}
                  max={100}
                  value={brightness ?? 100}
                  onChange={(e) => changeBrightness(Number(e.target.value))}
                  aria-label={`${target.name} brightness`}
                  className="h-2 w-full appearance-none rounded-full bg-zinc-800 accent-emerald-400"
                />
              </div>
              <p className="mt-3 text-[11px] text-zinc-500">Changes {target.name} straight away.</p>
            </Card>
          )}
        </div>

        {/* Center: what it shows */}
        <div className="@container min-w-0 space-y-5 [grid-area:center]">
          <Card
            title="Effect"
            hint={
              allDevices
                ? 'Greyed-out effects can’t be shown by any connected device. The number is how many devices can show it.'
                : target
                  ? `Greyed-out effects can’t be shown by ${targetLabel}.`
                  : undefined
            }
          >
            {lightingDevices.length > 0 && !supportedHere && (
              <p className="mb-3 rounded-xl border border-amber-400/30 bg-amber-400/5 px-3 py-2 text-xs text-amber-200">
                {allDevices ? 'No connected device' : targetLabel} can’t show {effectLabel}. Pick another effect.
              </p>
            )}
            <div className="grid grid-cols-2 gap-2 @lg:grid-cols-3 @3xl:grid-cols-5">
              {EFFECT_ORDER.map((id) => {
                const Icon = EFFECT_ICONS[id] ?? Palette;
                const count = reach(id);
                const available = !lightingDevices.length || count > 0;
                const active = effect === id;
                return (
                  <button
                    key={id}
                    onClick={() => change({ effect: id })}
                    disabled={!available}
                    aria-pressed={active}
                    title={available ? undefined : `${allDevices ? 'No connected device' : targetLabel} can’t show ${EFFECT_LABELS[id]}`}
                    className={`flex items-center gap-2 rounded-2xl border p-3 text-left transition ${
                      active && available
                        ? 'border-emerald-400/40 bg-emerald-400/10'
                        : active
                          ? 'cursor-not-allowed border-amber-400/40 bg-amber-400/5'
                        : available
                          ? 'border-white/6 bg-[#111216] hover:border-emerald-400/30 hover:bg-emerald-400/5'
                          : 'cursor-not-allowed border-white/6 bg-[#111216] opacity-30'
                    }`}
                  >
                    <span
                      className={`flex h-8 w-8 shrink-0 items-center justify-center rounded-xl border ${
                        active ? (available ? 'border-emerald-400/40 text-emerald-300' : 'border-amber-400/40 text-amber-300') : 'border-white/8 text-zinc-400'
                      }`}
                    >
                      <Icon className="h-4 w-4" />
                    </span>
                    <span className="min-w-0">
                      <span
                        className={`block truncate text-xs font-semibold ${active ? (available ? 'text-emerald-300' : 'text-amber-300') : 'text-zinc-100'}`}
                      >
                        {EFFECT_LABELS[id]}
                      </span>
                      {allDevices && lightingDevices.length > 1 && (
                        <span className="block text-[10px] text-zinc-500">
                          {count} of {lightingDevices.length}
                        </span>
                      )}
                    </span>
                  </button>
                );
              })}
            </div>
          </Card>

          <div className="grid gap-5 @3xl:grid-cols-2">
            <Card title="Colour">
              {usesColor ? (
                <div className="space-y-4">
                  <div className="flex items-center gap-3">
                    <label className="relative h-12 w-12 shrink-0 cursor-pointer overflow-hidden rounded-2xl border border-white/10">
                      <span className="absolute inset-0" style={{ background: settings.color }} />
                      <input
                        type="color"
                        value={settings.color}
                        onChange={(e) => change({ color: e.target.value })}
                        onBlur={() => addRecent(settings.color)}
                        aria-label="Pick a colour"
                        className="absolute inset-0 h-full w-full cursor-pointer opacity-0"
                      />
                    </label>
                    <input
                      value={hexInput}
                      onChange={(e) => setHexInput(e.target.value)}
                      onBlur={commitHex}
                      onKeyDown={(e) => e.key === 'Enter' && commitHex()}
                      spellCheck={false}
                      maxLength={7}
                      aria-label="Colour as hex"
                      className="w-28 rounded-xl border border-white/10 bg-black/20 px-3 py-2 font-mono text-sm uppercase text-zinc-200 outline-none focus:border-emerald-400/40"
                    />
                  </div>
                  <div className="flex flex-wrap gap-2">
                    {SWATCHES.map((c) => (
                      <button
                        key={c}
                        onClick={() => change({ color: c })}
                        aria-label={`Colour ${c}`}
                        className={`h-7 w-7 rounded-full border transition ${
                          settings.color.toLowerCase() === c ? 'border-white ring-2 ring-emerald-400/50' : 'border-white/10 hover:scale-110'
                        }`}
                        style={{ background: c }}
                      />
                    ))}
                  </div>
                  {recent.length > 0 && (
                    <div>
                      <div className="mb-2 text-[10px] font-bold uppercase tracking-widest text-zinc-500">Recent</div>
                      <div className="flex flex-wrap gap-2">
                        {recent.map((c) => (
                          <button
                            key={c}
                            onClick={() => change({ color: c })}
                            aria-label={`Recent colour ${c}`}
                            className={`h-6 w-6 rounded-lg border transition ${
                              settings.color.toLowerCase() === c.toLowerCase() ? 'border-white' : 'border-white/10 hover:scale-110'
                            }`}
                            style={{ background: c }}
                          />
                        ))}
                      </div>
                    </div>
                  )}
                </div>
              ) : (
                <p className="text-xs leading-relaxed text-zinc-500">
                  {effect === 'none' ? 'Off turns the lights off.' : `${effectLabel} picks its own colours.`}
                </p>
              )}
            </Card>

            <Card title={usesDirection ? 'Direction' : 'Speed'}>
              {usesSpeed ? (
                <>
                  <div className="grid grid-cols-3 gap-2">
                    {([1, 2, 3] as Speed[]).map((s) => (
                      <Choice key={s} active={settings.speed === s} onClick={() => change({ speed: s })}>
                        {SPEED_LABELS[s]}
                      </Choice>
                    ))}
                  </div>
                  <p className="mt-3 text-[11px] leading-relaxed text-zinc-500">
                    {effect === 'reactive'
                      ? 'How long a key stays lit after you press it.'
                      : 'How long each twinkle lasts.'}
                  </p>
                </>
              ) : usesDirection ? (
                <div className="grid grid-cols-2 gap-2">
                  {(['left', 'right'] as const).map((d) => (
                    <Choice key={d} active={settings.direction === d} onClick={() => change({ direction: d })}>
                      {d === 'left' ? '← Left' : 'Right →'}
                    </Choice>
                  ))}
                </div>
              ) : (
                <p className="text-xs leading-relaxed text-zinc-500">{effectLabel} has no speed or direction to set.</p>
              )}
            </Card>
          </div>

          <Card
            title="Preview"
            right={
              !allDevices &&
              target && (
                <span className="truncate text-[11px] text-zinc-500">
                  {target.name}
                  {zone !== 'matrix' ? ` · ${ZONE_LABELS[zone] ?? zone}` : ''}
                </span>
              )
            }
          >
            <div className="rounded-2xl border border-white/5 bg-[#080808] bg-[radial-gradient(circle_at_center,_rgba(34,197,94,0.04),_transparent_70%)] px-4 py-6">
              {allDevices ? (
                <div className="flex flex-wrap items-end justify-center gap-x-8 gap-y-6">
                  {plan(effect).map(({ device, zones: z }) => (
                    <figure key={device.id} className="min-w-[150px] max-w-[260px] flex-1">
                      <DeviceLightingPreview device={device} zones={z} settings={{ ...settings, brightness: 100 }} maxHeight={220} />
                      <figcaption className="mt-2 truncate text-center text-[11px] text-zinc-400">
                        {device.name}
                        {!z.length && <span className="text-amber-300"> · can't show it</span>}
                      </figcaption>
                    </figure>
                  ))}
                </div>
              ) : target ? (
                <DeviceLightingPreview
                  key={target.id}
                  device={target}
                  zones={plan(effect)[0]?.zones ?? []}
                  settings={{ ...settings, brightness: brightness ?? 100 }}
                />
              ) : (
                <LightingPreview type="keyboard" zone={null} settings={{ ...settings, brightness: 100 }} />
              )}
            </div>
            <p className="mt-3 text-[11px] leading-relaxed text-zinc-500">
              {effect === 'reactive' || effect === 'ripple' ? 'Move the pointer over the preview to press keys. ' : ''}
              {!allDevices && target && !supportedHere
                ? `${targetLabel} can't show ${effectLabel}, so its lights are shown off.`
                : `A preview of ${effectLabel}: the real LEDs will look a little different.`}
            </p>
          </Card>
        </div>

        {/* Right: presets and the device */}
        <div className="space-y-5 [grid-area:right]">
          <Card title="Presets" hint="Click one to load it. Your own presets are saved in this browser.">
            <div className="space-y-1.5">
              {presets.map((p) => {
                const active = isCurrent(p);
                return (
                  <div
                    key={p.id}
                    className={`group flex items-center gap-3 rounded-xl border px-3 py-2 transition ${
                      active ? 'border-emerald-400/40 bg-emerald-400/10' : 'border-white/6 bg-white/[0.03] hover:bg-white/[0.05]'
                    }`}
                  >
                    <button onClick={() => change({ effect: p.effect, color: p.color, speed: p.speed, direction: p.direction })} className="flex min-w-0 flex-1 items-center gap-3 text-left">
                      <Swatch effect={p.effect} color={p.color} className="h-5 w-5" />
                      <span className="min-w-0">
                        <span className={`block truncate text-xs font-semibold ${active ? 'text-emerald-300' : 'text-zinc-200'}`}>{p.name}</span>
                        <span className="block text-[10px] text-zinc-500">
                          {EFFECT_LABELS[p.effect]}
                          {reach(p.effect) === 0 && lightingDevices.length > 0 && <span className="text-amber-300"> · not on this device</span>}
                        </span>
                      </span>
                    </button>
                    {!p.builtIn && (
                      <button
                        onClick={() => setUserPresets((ps) => ps.filter((x) => x.id !== p.id))}
                        aria-label={`Delete preset ${p.name}`}
                        className="text-zinc-600 hover:text-red-300"
                      >
                        <Trash2 className="h-3.5 w-3.5" />
                      </button>
                    )}
                  </div>
                );
              })}
            </div>
            <form
              className="mt-4 flex gap-2"
              onSubmit={(e) => {
                e.preventDefault();
                savePreset();
              }}
            >
              <input
                value={presetName}
                onChange={(e) => setPresetName(e.target.value)}
                placeholder="Name this look"
                maxLength={40}
                aria-label="New preset name"
                className="min-w-0 flex-1 rounded-xl border border-white/10 bg-black/20 px-3 py-2 text-xs text-zinc-200 outline-none focus:border-emerald-400/40"
              />
              <button
                type="submit"
                disabled={!presetName.trim()}
                className="rounded-xl border border-white/10 bg-white/5 px-3 py-2 text-xs font-semibold text-zinc-200 hover:bg-white/10 disabled:opacity-30"
              >
                Save
              </button>
            </form>
          </Card>

          <Card title={allDevices ? 'Devices' : 'Device'}>
            {allDevices ? (
              <ul className="space-y-2 text-xs">
                {plan(effect).map(({ device, zones: z }) => (
                  <li key={device.id} className="flex justify-between gap-3">
                    <span className="truncate text-zinc-300">{device.name}</span>
                    <span className={z.length ? 'text-emerald-300' : 'text-amber-300'}>
                      {z.length ? (z.includes('matrix') ? 'All zones' : z.map((x) => ZONE_LABELS[x] ?? x).join(', ')) : "Can't show it"}
                    </span>
                  </li>
                ))}
              </ul>
            ) : target ? (
              <div className="space-y-4">
                <div>
                  <div className="truncate text-sm font-semibold">{target.name}</div>
                  <div className="text-xs text-zinc-500">
                    {[target.type, (deviceState?.firmware ?? target.firmware) && `FW ${deviceState?.firmware ?? target.firmware}`]
                      .filter(Boolean)
                      .join(' · ')}
                  </div>
                </div>
                {current?.id === target.id && Object.keys(current.zones).length > 0 && (
                  <div className="space-y-1.5">
                    <div className="flex items-center justify-between gap-3 text-[10px] font-bold uppercase tracking-widest text-zinc-500">
                      <span>Showing now</span>
                      {lookDiffers && (
                        <button
                          onClick={() => adopt(shownLook, true)}
                          className="text-[11px] font-semibold normal-case tracking-normal text-emerald-300 hover:text-emerald-200"
                        >
                          Load into editor
                        </button>
                      )}
                    </div>
                    {(Object.entries(current.zones) as [string, ZoneLighting][]).map(([z, look]) => (
                      <div key={z} className="flex items-center gap-2 text-xs">
                        <Swatch effect={look.effect ?? 'none'} color={look.colour_hex ?? '#ffffff'} className="h-3.5 w-3.5" />
                        <span className="min-w-0 truncate text-zinc-300">
                          {look.effect ? (EFFECT_LABELS[look.effect] ?? look.effect) : `An effect Studio can't set (${look.unsupported})`}
                          {look.effect && COLOR_EFFECTS.has(look.effect) && (
                            <span className="text-zinc-500"> · {look.colour_hex}</span>
                          )}
                        </span>
                        {Object.keys(current.zones).length > 1 && (
                          <span className="ml-auto shrink-0 text-zinc-500">{ZONE_LABELS[z] ?? z}</span>
                        )}
                      </div>
                    ))}
                  </div>
                )}
                {deviceState?.battery != null && (
                  <div className="space-y-2">
                    <div className="flex justify-between text-[10px] font-bold uppercase tracking-widest text-zinc-500">
                      <span>Battery{deviceState.charging ? ' · charging' : ''}</span>
                      <span className="text-emerald-300">{Math.round(deviceState.battery)}%</span>
                    </div>
                    <div className="h-1.5 rounded-full bg-zinc-800">
                      <div className="h-full rounded-full bg-emerald-400" style={{ width: `${Math.round(deviceState.battery)}%` }} />
                    </div>
                  </div>
                )}
                <div className="space-y-1">
                  <div className="text-[10px] font-bold uppercase tracking-widest text-zinc-500">
                    Effects{zone !== 'matrix' ? ` · ${ZONE_LABELS[zone] ?? zone}` : ''}
                  </div>
                  <div className="text-xs leading-relaxed text-zinc-300">
                    {zoneEffects(target.capabilities, zone)
                      .map((e) => EFFECT_LABELS[e] ?? e)
                      .join(', ')}
                  </div>
                </div>
              </div>
            ) : (
              <p className="text-xs text-zinc-500">No device with lighting is connected.</p>
            )}
          </Card>
        </div>
      </div>
    </div>
  );
}
