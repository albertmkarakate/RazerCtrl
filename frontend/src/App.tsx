import React, { lazy, Suspense, useMemo, useState, useEffect, useRef, useCallback } from 'react';
import { motion, AnimatePresence } from 'motion/react';
import {
  api,
  type Device,
  type DeviceState,
  type Health,
  type RemapState,
  type SystemCheck,
  type SystemInfo,
  type ZoneLighting,
} from './api';
import {
  LayoutDashboard,
  Mouse,
  PcCase,
  Keyboard,
  Headphones,
  MonitorCog,
  Grid3x3,
  Workflow,
  Zap,
  Palette,
  Layers,
  Cpu,
  Battery,
  ChevronRight,
  ChevronLeft,
  Maximize2,
  User,
  Activity,
  Gamepad2,
  Plus,
  Minus,
  Copy,
  Check,
  CircleCheck,
  CircleX,
  Info,
  RefreshCw,
  Terminal,
  TriangleAlert,
} from 'lucide-react';
import { catalog, findCatalogEntry, formatButtonId, genericLayoutFor, isGenericLayout } from './data/catalog';
import {
  bindingGlyph,
  bindingLabel,
  bindingsByCode,
  codeLabel,
  controlCodes,
  hotspotLabel,
  isBound,
  isStickCode,
} from './data/bindings';
import { DeviceViewport } from './components/DeviceViewport';
import { DeviceArt } from './components/DeviceArt';
import { ErrorBoundary } from './components/ErrorBoundary';
import { BindingPicker } from './components/BindingPicker';
import { DETECT_SECONDS, DetectControl } from './components/DetectControl';
import { ActiveProfileCard } from './components/ActiveProfileCard';
import { SystemStatsCard } from './components/SystemStatsCard';
import { ThemePicker } from './components/ThemePicker';
import { CtrlLogo, CtrlMark } from './components/Logo';
import wavesArt from './assets/art/dashboard-waves.webp';
import { COLOR_EFFECTS, EFFECT_LABELS, ZONE_LABELS, hasPerKey, zoneEffects } from './data/lighting';
import { useMacros } from './data/macros';
import { Glyph } from './components/Glyph';
import type { Hotspot } from './components/types';

// Pages with code of their own load when first opened, so the app starts with less to download.
// A page that fails to load (say, after an update replaced its file) shows the page's error
// screen, where Reload app fetches the new version.
const StudioPage = lazy(() => import('./components/StudioPage').then((m) => ({ default: m.StudioPage })));
const AudioPage = lazy(() => import('./components/AudioPage').then((m) => ({ default: m.AudioPage })));
const MacrosPage = lazy(() => import('./components/MacrosPage').then((m) => ({ default: m.MacrosPage })));
const ProfilesPage = lazy(() => import('./components/ProfilesPage').then((m) => ({ default: m.ProfilesPage })));

// --- Types ---
type ViewType =
  | 'Dashboard'
  | 'Mouse'
  | 'Keyboard'
  | 'Keypad'
  | 'Controller'
  | 'PC'
  | 'Headset'
  | 'Audio'
  | 'System'
  | 'Profiles'
  | 'Studio'
  | 'Macro'
  | (string & {}); // other OpenRazer device types get a generic device page

/** OpenRazer device type ("mouse", "keypad", ...) -> view name ("Mouse", "Keypad", ...). An
 *  Alienware desktop's case lighting is type "pc", on the PC page. */
const viewForDeviceType = (type: string): ViewType =>
  type === 'pc' ? 'PC' : type.charAt(0).toUpperCase() + type.slice(1);

// --- Components ---

/** Remembers whether the sidebar shows icons only. */
const SIDEBAR_KEY = 'razerctrl.sidebar';

const GlassCard = ({ children, className = "", onClick }: { children: React.ReactNode, className?: string, onClick?: () => void, key?: React.Key }) => (
  <div 
    onClick={onClick}
    className={`glass-card p-6 transition-all duration-300 hover:border-acid/20 group cursor-pointer ${className}`}
  >
    {children}
  </div>
);

const AcidSlider = ({ value, onChange, label, min = 0, max = 100, step = 1, displayValue }: {
  value: number;
  onChange: (value: number) => void;
  label: string;
  min?: number;
  max?: number;
  step?: number;
  displayValue?: string;
  key?: React.Key;
}) => {
  const pct = max > min ? ((value - min) / (max - min)) * 100 : 0;
  return (
    <div className="space-y-2">
      <div className="flex justify-between items-center">
        <span className="text-[10px] uppercase tracking-widest text-white/40 font-bold">{label}</span>
        <span className="text-xs font-mono text-acid">{displayValue ?? `${value}%`}</span>
      </div>
      <div className="relative h-4 flex items-center">
        <div className="relative w-full h-1 bg-border rounded-full overflow-hidden">
          <div
            className="absolute top-0 left-0 h-full bg-acid shadow-glow"
            style={{ width: `${Math.max(0, Math.min(pct, 100))}%` }}
          />
        </div>
        <input
          type="range"
          min={min}
          max={max}
          step={step}
          value={value}
          onChange={(e) => onChange(Number(e.target.value))}
          aria-label={label}
          className="absolute inset-0 w-full h-full opacity-0 cursor-pointer"
        />
      </div>
    </div>
  );
};

/** Shown while a page's code loads, which is quick: it comes from this computer. */
const PageLoading = () => (
  <p role="status" className="p-8 text-[10px] font-bold uppercase tracking-widest text-white/30">
    Loading…
  </p>
);

const connectedLabel = (count: number) => `${count} connected`;
const problemsLabel = (count: number) => `${count} setup ${count === 1 ? 'problem' : 'problems'}`;

const SidebarItem = ({
  icon: Icon,
  label,
  active,
  onClick,
  badge = 0,
  badgeLabel,
  alert = false,
  collapsed = false,
}: {
  icon: React.ComponentType<{ size?: number; className?: string }>;
  label: string;
  active: boolean;
  onClick: () => void;
  badge?: number;
  /** What the badge counts, for screen readers: the item reads "Mouse, 1 connected", not "Mouse1". */
  badgeLabel?: (count: number) => string;
  alert?: boolean;
  /** Icon only: the name stays for screen readers and shows as a tooltip, a count as a dot. */
  collapsed?: boolean;
}) => {
  const counted = badge > 0 && !active;
  const countText = badgeLabel ? badgeLabel(badge) : String(badge);
  return (
    <button
      onClick={onClick}
      aria-current={active ? 'page' : undefined}
      title={collapsed ? (counted ? `${label}, ${countText}` : label) : undefined}
      className={`relative w-full flex items-center rounded-lg transition-all duration-300 group ${
        collapsed ? 'justify-center h-11' : 'gap-4 px-4 py-3'
      } ${active ? 'bg-acid/10 text-acid' : 'text-white/40 hover:text-white/80 hover:bg-white/5'}`}
    >
      <span className="relative shrink-0">
        <Icon size={20} className={active ? 'icon-glow' : ''} />
        {collapsed && counted && (
          <span
            aria-hidden="true"
            className={`absolute -top-1 -right-1 w-2 h-2 rounded-full ring-2 ring-surface ${alert ? 'bg-amber-300' : 'bg-acid'}`}
          />
        )}
      </span>
      <span className={collapsed ? 'sr-only' : 'font-display font-medium text-sm tracking-wide whitespace-nowrap'}>{label}</span>
      {counted && (
        <>
          {!collapsed && (
            <span
              aria-hidden="true"
              className={`ml-auto text-[9px] font-mono font-bold rounded px-1.5 py-0.5 ${alert ? 'text-amber-300 bg-amber-400/10' : 'text-acid/70 bg-acid/10'}`}
            >
              {badge}
            </span>
          )}
          <span className="sr-only">, {countText}</span>
        </>
      )}
      {active && (
        <motion.div
          layoutId="sidebar-active"
          className={`w-1 h-4 bg-acid rounded-full shadow-neon ${collapsed ? 'absolute right-0' : 'ml-auto'}`}
        />
      )}
    </button>
  );
};

/** A group heading in the sidebar ("Hardware"), or a thin line when it shows icons only. */
const SidebarSection = ({ label, collapsed }: { label: string; collapsed: boolean }) =>
  collapsed ? (
    <div role="separator" aria-label={label} className="my-3 mx-3 h-px bg-border" />
  ) : (
    <div className="pt-4 pb-2 px-4 text-[10px] font-bold text-white/20 uppercase tracking-[0.2em]">{label}</div>
  );

// --- Views ---

/** A figure in the dashboard's banner. */
const HeroStat = ({
  label,
  value,
  detail,
  tone = 'plain',
}: {
  label: string;
  value: string;
  detail?: string;
  tone?: 'plain' | 'ok' | 'warn';
}) => (
  <div className="min-w-[8.5rem] rounded-xl border border-white/10 bg-charcoal/60 backdrop-blur-md px-4 py-3">
    <dt className="text-[9px] font-bold uppercase tracking-widest text-white/40">{label}</dt>
    <dd
      className={`font-display font-bold text-lg mt-0.5 ${tone === 'warn' ? 'text-amber-300' : tone === 'ok' ? 'text-acid' : 'text-white'}`}
    >
      {value}
    </dd>
    {detail && <dd className="text-[10px] text-white/40 truncate max-w-[10rem]">{detail}</dd>}
  </div>
);

const DashboardView = ({
  devices,
  error,
  onDeviceClick,
  setupProblems,
  onOpenSystem,
  onOpenProfiles,
  user,
}: {
  devices: Device[] | null;
  error: string | null;
  onDeviceClick: (type: ViewType) => void;
  setupProblems: number;
  onOpenSystem: () => void;
  onOpenProfiles: () => void;
  /** Who is logged in, to greet them. */
  user?: string | null;
}) => {
  const [deviceStates, setDeviceStates] = useState<Record<string, DeviceState>>({});
  const deviceIds = (devices ?? []).map((d) => d.id).join(',');

  useEffect(() => {
    (devices ?? []).forEach((d) => {
      api
        .getDeviceState(d.id)
        .then((state) => setDeviceStates((prev) => ({ ...prev, [d.id]: state })))
        .catch(() => {});
    });
    // Only refetch when the set of connected devices changes.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [deviceIds]);

  const loading = devices === null && !error;
  const hour = new Date().getHours();
  const greeting = hour < 5 ? 'Good evening' : hour < 12 ? 'Good morning' : hour < 18 ? 'Good afternoon' : 'Good evening';
  // The device that needs charging first.
  const lowest = (devices ?? [])
    .filter((d) => d.capabilities.has_battery && deviceStates[d.id]?.battery != null)
    .sort((a, b) => deviceStates[a.id].battery! - deviceStates[b.id].battery!)[0];

  return (
    <div className="space-y-8 p-8">
      <section aria-labelledby="dashboard-heading" className="relative overflow-hidden rounded-2xl border border-border bg-surface">
        {/* The artwork is light on black, used as a mask, so it's painted in the theme's accent. */}
        <div
          aria-hidden="true"
          className="absolute inset-0 bg-acid opacity-60"
          style={{
            maskImage: `url(${wavesArt})`,
            WebkitMaskImage: `url(${wavesArt})`,
            maskSize: 'cover',
            WebkitMaskSize: 'cover',
            maskPosition: 'right center',
            WebkitMaskPosition: 'right center',
          }}
        />
        <div aria-hidden="true" className="absolute inset-0 bg-gradient-to-r from-surface via-surface/70 to-transparent" />
        <div className="relative px-8 py-8 flex flex-wrap items-end justify-between gap-6">
          <div>
            <div className="text-[10px] font-bold uppercase tracking-[0.3em] text-acid/80">
              {greeting}
              {user ? `, ${user}` : ''}
            </div>
            <h1 id="dashboard-heading" className="text-4xl font-display font-bold tracking-tight mt-2">
              DASHBOARD
            </h1>
            <p className="text-white/50 text-sm mt-1">Manage your connected hardware ecosystem</p>
          </div>
          <dl className="flex flex-wrap gap-3">
            <HeroStat label="Connected" value={devices ? `${devices.length} ${devices.length === 1 ? 'device' : 'devices'}` : '—'} />
            {lowest && (
              <HeroStat
                label="Lowest battery"
                value={`${deviceStates[lowest.id].battery}%`}
                detail={lowest.name}
                tone={deviceStates[lowest.id].battery! <= 15 ? 'warn' : 'ok'}
              />
            )}
            <HeroStat
              label="Setup"
              value={setupProblems ? `${setupProblems} to fix` : 'All set'}
              tone={setupProblems ? 'warn' : 'ok'}
            />
          </dl>
        </div>
      </section>

      {setupProblems > 0 && (
        <button
          onClick={onOpenSystem}
          className="w-full flex items-center gap-4 rounded-xl border border-amber-400/30 bg-amber-400/5 px-5 py-4 text-left hover:border-amber-400/60 transition-all"
        >
          <TriangleAlert size={18} className="text-amber-300 shrink-0" />
          <span className="flex-1 text-xs">
            <span className="font-bold">
              {setupProblems} setup {setupProblems === 1 ? 'problem' : 'problems'}
            </span>{' '}
            <span className="text-white/50">may stop your devices or remapping from working.</span>
          </span>
          <span className="flex items-center gap-1 text-[10px] font-bold uppercase tracking-widest text-amber-300">
            See System <ChevronRight size={12} />
          </span>
        </button>
      )}

      <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-4 gap-6">
        {loading ? (
          Array.from({ length: 2 }).map((_, i) => <div key={i} className="glass-card h-64 animate-pulse bg-white/5" />)
        ) : devices && devices.length > 0 ? (
          devices.map((device) => {
            const state = deviceStates[device.id];
            return (
              <GlassCard key={device.id} onClick={() => onDeviceClick(viewForDeviceType(device.type))}>
                <div className="flex justify-between items-start mb-4">
                  <div className="text-[10px] font-bold uppercase tracking-widest text-white/40">{device.type}</div>
                  {device.capabilities.has_battery && (
                    <div className="flex items-center gap-2 text-[10px] font-mono text-acid">
                      {state?.charging ? <Zap size={12} /> : <Battery size={12} />}
                      {state?.battery != null ? `${state.battery}%` : '--%'}
                    </div>
                  )}
                </div>
                <div className="aspect-square relative mb-6 overflow-hidden rounded-lg bg-charcoal/50 border border-white/5 p-4">
                  <DeviceArt
                    name={device.name}
                    catalogId={device.catalog_id}
                    className="w-full h-full group-hover:scale-105 transition-transform duration-700"
                  />
                </div>
                <h3 className="font-display font-bold text-lg tracking-wide group-hover:text-acid transition-colors">
                  {device.name}
                </h3>
                <div className="flex items-center gap-2 mt-2 text-[10px] font-bold text-white/20 uppercase tracking-widest">
                  <Cpu size={10} />
                  {device.connection ?? 'USB'} {device.vid_pid}
                  {device.firmware ? ` · FW ${device.firmware}` : ''}
                </div>
              </GlassCard>
            );
          })
        ) : (
          <div className="glass-card p-8 md:col-span-2 lg:col-span-4 flex items-center gap-6">
            <div className="w-12 h-12 rounded-full border-2 border-current flex items-center justify-center text-white/20 shrink-0">
              <Plus size={24} />
            </div>
            <div className="space-y-1">
              <div className="text-sm font-bold uppercase tracking-widest">
                {error ? 'Cannot reach your devices' : 'No Razer devices detected'}
              </div>
              <div className="text-xs text-white/40">
                {error ?? 'Plug in a device supported by OpenRazer. It will appear here automatically.'}
              </div>
            </div>
          </div>
        )}
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
        <SystemStatsCard className="lg:col-span-2" />
        <ActiveProfileCard devices={devices} onOpenProfiles={onOpenProfiles} />
      </div>
    </div>
  );
};

const CHECK_STYLES: Record<
  SystemCheck['status'],
  { icon: React.ElementType; tone: string; border: string; word: string }
> = {
  ok: { icon: CircleCheck, tone: 'text-acid', border: 'border-white/5', word: 'OK' },
  info: { icon: Info, tone: 'text-sky-300', border: 'border-white/5', word: 'Note' },
  warn: { icon: TriangleAlert, tone: 'text-amber-300', border: 'border-amber-400/30', word: 'Attention' },
  fail: { icon: CircleX, tone: 'text-red-400', border: 'border-red-500/40', word: 'Problem' },
};

/** Text with `code` spans, as the backend writes commands inside sentences. */
const WithCode = ({ text }: { text: string }) => (
  <>
    {text.split('`').map((part, i) =>
      i % 2 ? (
        <code key={i} className="font-mono text-[11px] text-white bg-white/10 rounded px-1 py-0.5">
          {part}
        </code>
      ) : (
        <React.Fragment key={i}>{part}</React.Fragment>
      ),
    )}
  </>
);

const CommandLine = ({ command }: { command: string }) => {
  const [copied, setCopied] = useState(false);
  const copy = () => {
    navigator.clipboard
      ?.writeText(command)
      .then(() => {
        setCopied(true);
        setTimeout(() => setCopied(false), 1500);
      })
      .catch(() => {});
  };
  return (
    <div className="flex items-start gap-3 rounded-lg bg-black/40 border border-white/10 px-4 py-3">
      <Terminal size={14} className="text-white/30 mt-0.5 shrink-0" />
      <code className="flex-1 font-mono text-[11px] leading-relaxed text-white/80 break-words select-all">{command}</code>
      <button
        onClick={copy}
        title="Copy the command"
        className="shrink-0 flex items-center gap-1 text-[10px] font-bold uppercase tracking-widest text-white/40 hover:text-acid transition-colors"
      >
        {copied ? <Check size={12} /> : <Copy size={12} />}
        {copied ? 'Copied' : 'Copy'}
      </button>
    </div>
  );
};

const SystemView = ({
  checks,
  error,
  loading,
  onRefresh,
}: {
  checks: SystemCheck[] | null;
  error: string | null;
  loading: boolean;
  onRefresh: () => void;
}) => {
  const problems = (checks ?? []).filter((c) => c.status === 'warn' || c.status === 'fail').length;
  return (
    <div className="p-8 space-y-8 max-w-4xl">
      <div className="flex justify-between items-end gap-6">
        <div>
          <h1 className="text-4xl font-display font-bold tracking-tight">SYSTEM</h1>
          <p className="text-white/40 text-sm mt-1">Checks that this computer is set up for the Ctrl app</p>
        </div>
        <button
          onClick={onRefresh}
          disabled={loading}
          className="px-4 py-2 rounded-lg border border-white/10 text-xs font-bold uppercase tracking-widest text-white/60 hover:text-acid hover:border-acid/40 transition-all flex items-center gap-2 disabled:opacity-50"
        >
          <RefreshCw size={14} className={loading ? 'animate-spin' : ''} />
          Check again
        </button>
      </div>

      {error && !checks ? (
        <div className="rounded-xl border border-red-500/30 bg-red-500/10 p-6 text-sm text-red-300">{error}</div>
      ) : !checks ? (
        <div className="space-y-4">
          {[0, 1, 2].map((i) => (
            <div key={i} className="glass-card h-24 animate-pulse bg-white/5" />
          ))}
        </div>
      ) : (
        <>
          <div
            className={`flex items-center gap-4 rounded-xl border bg-glass backdrop-blur-xl p-6 ${problems ? 'border-amber-400/30' : 'border-acid/20'}`}
          >
            {problems ? (
              <TriangleAlert size={24} className="text-amber-300 shrink-0" />
            ) : (
              <CircleCheck size={24} className="text-acid shrink-0" />
            )}
            <div>
              <div className="text-sm font-bold uppercase tracking-widest">
                {problems === 0
                  ? 'All set'
                  : `${problems} ${problems === 1 ? 'thing needs' : 'things need'} attention`}
              </div>
              <div className="text-xs text-white/40 mt-1">
                {problems === 0
                  ? 'The drivers, the OpenRazer daemon and the permissions for remapping are ready.'
                  : 'Each one says what is wrong and how to fix it. Run the command in a terminal, then check again.'}
              </div>
            </div>
          </div>

          <div className="space-y-4">
            {checks.map((c) => {
              const style = CHECK_STYLES[c.status];
              const Icon = style.icon;
              return (
                <div key={c.id} className={`flex gap-4 rounded-xl border bg-glass backdrop-blur-xl p-6 ${style.border}`}>
                  <Icon size={20} className={`${style.tone} shrink-0 mt-0.5`} />
                  <div className="flex-1 min-w-0 space-y-3">
                    <div className="flex items-baseline justify-between gap-4">
                      <h3 className="text-sm font-bold">{c.label}</h3>
                      <span className={`text-[10px] font-bold uppercase tracking-widest ${style.tone}`}>{style.word}</span>
                    </div>
                    <p className="text-xs text-white/60 leading-relaxed">
                      <WithCode text={c.detail} />
                    </p>
                    {c.fix && (
                      <p className="text-xs text-white/85 leading-relaxed">
                        <WithCode text={c.fix} />
                      </p>
                    )}
                    {c.command && <CommandLine command={c.command} />}
                  </div>
                </div>
              );
            })}
          </div>
        </>
      )}

      <div className="pt-8 border-t border-border">
        <ThemePicker />
      </div>
    </div>
  );
};

const BINDINGS_PREFIX = 'razerctrl.bindings.';
/** Razer mice keep up to five DPI stages. */
const MAX_DPI_STAGES = 5;

function loadBindings(key: string | null): Record<string, string> {
  if (!key) return {};
  try {
    const raw: unknown = JSON.parse(localStorage.getItem(key) ?? '{}');
    if (!raw || typeof raw !== 'object' || Array.isArray(raw)) return {};
    return Object.fromEntries(
      Object.entries(raw).filter((entry): entry is [string, string] => typeof entry[1] === 'string'),
    );
  } catch {
    return {};
  }
}

function saveBindings(key: string | null, map: Record<string, string>) {
  if (!key) return;
  try {
    if (Object.keys(map).length) localStorage.setItem(key, JSON.stringify(map));
    else localStorage.removeItem(key);
  } catch {
    // Storage full or disabled: bindings still work for this session.
  }
}

/** Button bindings for one catalog device, kept in localStorage so they survive reloads. */
function useDeviceBindings(deviceId: string | undefined) {
  const storageKey = deviceId ? BINDINGS_PREFIX + deviceId : null;
  const [state, setState] = useState(() => ({ key: storageKey, map: loadBindings(storageKey) }));
  let current = state;
  if (state.key !== storageKey) {
    // Another device was selected: load its bindings (setState during render, React's derived-state pattern).
    current = { key: storageKey, map: loadBindings(storageKey) };
    setState(current);
  }
  useEffect(() => saveBindings(state.key, state.map), [state]);
  const setBinding = useCallback((id: string, binding: string) => {
    setState((prev) => {
      const map = { ...prev.map };
      if (isBound(binding)) map[id] = binding;
      else delete map[id];
      return { key: prev.key, map };
    });
  }, []);
  const replaceBindings = useCallback((fn: (map: Record<string, string>) => Record<string, string>) => {
    setState((prev) => ({ key: prev.key, map: fn(prev.map) }));
  }, []);
  return [current.map, setBinding, replaceBindings] as const;
}

const errorText = (e: unknown) => (e instanceof Error ? e.message : String(e));

/**
 * Keep a device's bindings in step with the backend remapper. Bindings are keyed by hotspot id
 * here and by the code the control sends on the backend; controls without a code stay local.
 */
function useDeviceRemap(
  remapId: string | null,
  hotspots: Hotspot[] | undefined,
  replaceBindings: (fn: (map: Record<string, string>) => Record<string, string>) => void,
  poll: boolean,
) {
  const [state, setState] = useState<RemapState | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [sends, setSends] = useState<Record<string, string>>({});
  const codes = useMemo(() => controlCodes(hotspots, sends), [hotspots, sends]);

  /** Show the backend's bindings: they replace this browser's copy for controls it knows. */
  const adopt = (s: RemapState, keepEmpty: boolean) => {
    const loaded = controlCodes(hotspots, s.sends ?? {});
    if (keepEmpty && !Object.keys(s.bindings).length) return;
    replaceBindings((map) => {
      const next: Record<string, string> = Object.fromEntries(Object.entries(map).filter(([id]) => !loaded[id]));
      for (const id of Object.keys(loaded)) {
        const binding = s.bindings[loaded[id]];
        if (binding) next[id] = binding;
      }
      return next;
    });
  };

  // Load the saved remap; when the backend has bindings they replace this browser's copy.
  useEffect(() => {
    setState(null);
    setError(null);
    setSends({});
    if (!remapId) return;
    let cancelled = false;
    api
      .getRemap(remapId)
      .then((s) => {
        if (cancelled) return;
        setState(s);
        setSends(s.sends ?? {});
        adopt(s, true);
      })
      .catch((e) => !cancelled && setError(errorText(e)));
    return () => {
      cancelled = true;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [remapId, hotspots]);

  // While Customize is open, follow changes made elsewhere (panic combo, unplugging).
  useEffect(() => {
    if (!remapId || !poll) return;
    const t = setInterval(() => {
      api.getRemap(remapId).then(setState, () => {});
    }, 3000);
    return () => clearInterval(t);
  }, [remapId, poll]);

  const save = (enabled: boolean, map: Record<string, string>, nextSends = sends, prefer?: string) => {
    if (!remapId) return Promise.resolve(null);
    return api
      .putRemap(remapId, {
        enabled,
        bindings: bindingsByCode(map, controlCodes(hotspots, nextSends), prefer),
        sends: nextSends,
      })
      .then((s) => {
        setState(s);
        setSends(s.sends ?? {});
        setError(null);
        return s;
      })
      .catch((e) => {
        setError(errorText(e));
        throw e;
      });
  };
  const pushBindings = useDebounced((map: Record<string, string>) => {
    if (state) save(state.enabled, map).catch(() => {});
  }, 350);
  const setEnabled = (enabled: boolean, map: Record<string, string>) => {
    setBusy(true);
    save(enabled, map)
      .catch(() => {})
      .finally(() => setBusy(false));
  };
  /**
   * Save what a control really sends (null: its usual code again). Its binding moves to that
   * code; a control that now sends the same code as another shares that one's binding.
   */
  const setSent = (id: string, code: string | null, map: Record<string, string>) => {
    if (!state) return Promise.resolve();
    const next = { ...sends };
    const usual = hotspots?.find((h) => h.id === id)?.code;
    if (!code || code === usual) delete next[id];
    else next[id] = code;
    return save(state.enabled, map, next, id).then((s) => {
      if (s) adopt(s, false);
    });
  };
  /** Controls that send the same code as `id` (itself included): they share one binding. */
  const sharing = (id: string) =>
    codes[id] ? Object.keys(codes).filter((other) => codes[other] === codes[id]) : [id];
  return { state, error, busy, codes, sends, pushBindings, setEnabled, setSent, sharing };
}

/** A sleep timer in seconds as "5 min" or "1 min 30 s". */
const formatSleep = (seconds: number) => {
  const minutes = Math.floor(seconds / 60);
  const rest = seconds % 60;
  return rest ? `${minutes} min ${rest} s` : `${minutes} min`;
};

/** Debounce a callback (always calls the latest version of fn). */
function useDebounced<A extends unknown[]>(fn: (...args: A) => void, delay: number) {
  const fnRef = useRef(fn);
  fnRef.current = fn;
  const timer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined);
  useEffect(() => () => clearTimeout(timer.current), []);
  return useCallback(
    (...args: A) => {
      clearTimeout(timer.current);
      timer.current = setTimeout(() => fnRef.current(...args), delay);
    },
    [delay],
  );
}

/** "Apply to device" switch and what the remapper is doing. */
const RemapStatus = ({
  state,
  error,
  busy,
  applied,
  onToggle,
  controller = false,
}: {
  state: RemapState | null;
  error: string | null;
  busy: boolean;
  applied: number;
  onToggle: (enabled: boolean) => void;
  /** Show the controller's panic combo instead of the keyboard's. */
  controller?: boolean;
}) => {
  const enabled = !!state?.enabled;
  const skipped = state ? Object.keys(state.not_applied).length : 0;
  const status = !state
    ? (error ?? 'Loading…')
    : state.active
      ? `Active · ${applied} binding${applied === 1 ? '' : 's'} on the device`
      : enabled
        ? (state.error ?? (applied ? 'Starting…' : 'No bindings to apply yet'))
        : 'Off · the device works as normal';
  return (
    <div className="glass-card p-4 space-y-3">
      <div className="flex items-center justify-between gap-3">
        <div className="min-w-0">
          <div className="text-xs font-bold uppercase tracking-wider">Apply to device</div>
          <div
            className={`text-[10px] leading-snug mt-0.5 ${
              state?.active ? 'text-acid' : state?.error || (!state && error) ? 'text-red-300' : 'text-white/40'
            }`}
          >
            {status}
          </div>
        </div>
        <button
          role="switch"
          aria-checked={enabled}
          title={enabled ? 'Stop remapping this device' : 'Send these bindings to the device'}
          disabled={!state || busy}
          onClick={() => onToggle(!enabled)}
          className={`relative w-10 h-5 shrink-0 rounded-full border transition-colors disabled:opacity-40 ${
            enabled ? 'bg-acid/30 border-acid' : 'bg-surface border-border'
          }`}
        >
          <span
            className={`absolute top-0.5 w-3.5 h-3.5 rounded-full transition-all ${
              enabled ? 'left-5 bg-acid' : 'left-0.5 bg-white/40'
            }`}
          />
        </button>
      </div>
      {state && error && <p className="text-[10px] text-red-300 leading-relaxed">{error}</p>}
      {skipped > 0 && (
        <p className="text-[10px] text-amber-200/70 leading-relaxed">
          {skipped} bound control{skipped === 1 ? '' : 's'} won't change (select one to see why).
        </p>
      )}
      <p className="text-[10px] text-white/30 leading-relaxed">
        {state?.mock ? (
          'A mock device: its bindings are kept until the Ctrl app stops, and no keyboard, mouse or controller is changed.'
        ) : (
          <>
            Saved on this computer and kept after restarts.{' '}
            {controller
              ? 'Press View + Menu + Home together on a remapped controller to turn all remapping off. Rumble still works while it is remapped.'
              : 'Left Ctrl + Left Alt + Backspace on a remapped keyboard turns all remapping off.'}
          </>
        )}
      </p>
    </div>
  );
};

const DeviceView = ({
  type,
  devices,
  devicesError,
  onOpenStudio,
  onShowing,
}: {
  type: string;
  devices: Device[] | null;
  devicesError: string | null;
  onOpenStudio: () => void;
  /** Tells the page header which device is shown, when there are several of this type. */
  onShowing: (name: string) => void;
}) => {
  const connected = useMemo(
    () => (devices ?? []).filter((d) => d.type.toLowerCase() === type.toLowerCase()),
    [devices, type],
  );
  const previews = useMemo(() => catalog.filter((d) => d.category.toLowerCase() === type.toLowerCase()), [type]);

  const [selectedIdx, setSelectedIdx] = useState(0);
  useMacros(); // macro bindings are labelled by name, so redraw once macros load
  const live = connected.length ? connected[Math.min(selectedIdx, connected.length - 1)] : null;
  const catalogEntry = useMemo(
    () =>
      live
        ? (catalog.find((d) => d.id === live.catalog_id) ?? findCatalogEntry(live.name) ?? genericLayoutFor(live))
        : previews[Math.min(selectedIdx, Math.max(previews.length - 1, 0))],
    [live, previews, selectedIdx],
  );
  const shownName = live?.name ?? catalogEntry?.name ?? type;
  useEffect(() => onShowing(shownName), [shownName, onShowing]);
  const caps = live?.capabilities;
  const hasPower = !!caps && (!!caps.has_idle_time || !!caps.has_low_battery_threshold);
  const hasPerformance = !!caps && (caps.has_dpi || caps.has_poll_rate || hasPower);
  const pills = live
    ? connected.map((d) => ({ key: d.id, label: d.name }))
    : previews.map((d) => ({ key: d.id, label: d.name }));

  const [activeSubTab, setActiveSubTab] = useState('Performance');
  const [deviceState, setDeviceState] = useState<DeviceState | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [notice, setNotice] = useState<{ kind: 'ok' | 'error'; text: string } | null>(null);
  const [dpi, setDpi] = useState(1600);
  const [brightness, setBrightness] = useState(75);
  const [pollingRate, setPollingRate] = useState<number | null>(null);
  const [idleTime, setIdleTime] = useState<number | null>(null);
  const [lowBattery, setLowBattery] = useState<number | null>(null);
  const [screensaverOff, setScreensaverOff] = useState<boolean | null>(null);
  const [effect, setEffect] = useState<string | null>(null);
  const [color, setColor] = useState('#00ff41');
  const [zone, setZone] = useState('matrix');
  const [direction, setDirection] = useState<'left' | 'right'>('right');
  const [speed, setSpeed] = useState(2);
  // What each lighting zone shows now (GET /api/lighting), read when the Lighting tab opens.
  const [looks, setLooks] = useState<Record<string, ZoneLighting> | null>(null);
  // Counts lighting changes, so a look read while one was made doesn't undo it.
  const lightingEdits = useRef(0);
  const zoneRef = useRef(zone);
  zoneRef.current = zone;
  const [selectedHotspot, setSelectedHotspot] = useState<string | null>(null);
  // A generic layout is shared by every device the catalog doesn't know: keep each one's bindings apart.
  const [remaps, setBinding, replaceBindings] = useDeviceBindings(
    live && isGenericLayout(catalogEntry) ? `${catalogEntry!.id}:${live.id}` : catalogEntry?.id,
  );
  const remapId = live?.capabilities.has_remap ? (live.remap_id ?? null) : null;
  const remap = useDeviceRemap(remapId, catalogEntry?.hotspots, replaceBindings, activeSubTab === 'Customize');
  const changeBinding = (id: string, binding: string) => {
    const next = { ...remaps };
    // Controls that send the same code can't be told apart: they share the binding.
    for (const same of remap.sharing(id)) {
      if (isBound(binding)) next[same] = binding;
      else delete next[same];
      setBinding(same, binding);
    }
    remap.pushBindings(next);
  };
  const selectedSpot = catalogEntry?.hotspots.find((h) => h.id === selectedHotspot);
  const selectedCode = selectedSpot ? remap.codes[selectedSpot.id] : undefined;
  const pickerNote = !selectedSpot || !remapId
    ? undefined
    : selectedSpot.id === 'left-click'
      ? "Left click can't be remapped, so a mistake can't leave you without a click."
      : !selectedCode
        ? selectedSpot.fixed
          ? `The ${live?.name} handles this control itself, so it can't be remapped from here unless Detect finds it sends a key.`
          : "What this control sends isn't known yet. Detect finds out; then it can be bound."
        : remap.state?.not_applied[selectedCode];
  // What the selected control sends can be detected on a connected device (not a whole stick,
  // and not left click, which is never remapped).
  const detect =
    remapId && live && selectedSpot && selectedSpot.id !== 'left-click' && !isStickCode(selectedSpot.code) ? (
      <DetectControl
        controlId={selectedSpot.id}
        controlName={formatButtonId(selectedSpot.id)}
        deviceName={live.name}
        usual={selectedSpot.code}
        sent={remap.sends[selectedSpot.id]}
        twins={remap
          .sharing(selectedSpot.id)
          .filter((id) => id !== selectedSpot.id)
          .map(formatButtonId)}
        onDetect={() => api.detectControl(remapId, DETECT_SECONDS)}
        onSent={(code) => remap.setSent(selectedSpot.id, code, remaps)}
        disabled={!remap.state}
        mock={remap.state?.mock}
      />
    ) : undefined;

  const liveId = live?.id;

  useEffect(() => {
    setDeviceState(null);
    setLoadError(null);
    setNotice(null);
    setEffect(null);
    setZone('matrix');
    setLooks(null);
    setPollingRate(null);
    setIdleTime(null);
    setLowBattery(null);
    setScreensaverOff(null);
    if (!liveId) return;
    let cancelled = false;
    api
      .getDeviceState(liveId)
      .then((state) => {
        if (cancelled) return;
        setDeviceState(state);
        if (state.dpi) setDpi(state.dpi[0]);
        if (state.poll_rate) setPollingRate(state.poll_rate);
        if (state.brightness != null) setBrightness(state.brightness);
        if (state.idle_time != null) setIdleTime(state.idle_time);
        if (state.low_battery_threshold != null) setLowBattery(state.low_battery_threshold);
        if (state.lights_off_with_screensaver != null) setScreensaverOff(state.lights_off_with_screensaver);
      })
      .catch((e) => !cancelled && setLoadError(e instanceof Error ? e.message : String(e)));
    return () => {
      cancelled = true;
    };
  }, [liveId]);

  /** Show a zone's current look on the Lighting tab: its effect, and the colour, direction and
   * speed it uses (as Studio does). Per-key colours and effects the app can't set pick no effect. */
  const adoptLook = (look: ZoneLighting | undefined) => {
    const name = look?.effect;
    setEffect(name ?? null);
    if (!look || !name) return;
    if (COLOR_EFFECTS.has(name) && look.colour_hex && /^#[0-9a-f]{6}$/i.test(look.colour_hex))
      setColor(look.colour_hex.toLowerCase());
    if (look.direction === 'left' || look.direction === 'right') setDirection(look.direction);
    if (look.speed) setSpeed(Math.max(1, Math.min(3, Math.round(look.speed))));
  };
  const lightingOpen = activeSubTab === 'Lighting' && !!caps?.has_lighting;
  useEffect(() => {
    if (!liveId || !lightingOpen) return;
    let cancelled = false;
    const edits = lightingEdits.current;
    api
      .getLighting(liveId)
      .then((zones) => {
        if (cancelled) return;
        setLooks(zones);
        if (edits === lightingEdits.current) adoptLook(zones[zoneRef.current]);
      })
      .catch(() => !cancelled && setLooks(null));
    return () => {
      cancelled = true;
    };
    // adoptLook only sets state.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [liveId, lightingOpen]);

  // Devices without DPI/polling (e.g. keypads) open on the Lighting tab, and devices without
  // lighting either (e.g. controllers) open on Customize.
  const hasLighting = !!caps?.has_lighting;
  const isController = type.toLowerCase() === 'controller';
  // A PC has only its case lights: no performance settings or controls to remap.
  const isPc = type.toLowerCase() === 'pc';
  const tabs = isPc ? ['Lighting'] : ['Performance', 'Lighting', 'Customize'];
  useEffect(() => {
    if (isPc) {
      setActiveSubTab('Lighting');
    } else if (live && !hasPerformance) {
      const first = hasLighting ? 'Lighting' : 'Customize';
      setActiveSubTab((tab) => (tab === 'Performance' || (tab === 'Lighting' && !hasLighting) ? first : tab));
    } else if (!live && isController) {
      setActiveSubTab('Customize');
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [liveId, hasPerformance, hasLighting, isController, isPc]);

  useEffect(() => {
    if (!notice) return;
    const t = setTimeout(() => setNotice(null), notice.kind === 'error' ? 5000 : 1800);
    return () => clearTimeout(t);
  }, [notice]);

  const run = async (label: string, fn: () => Promise<unknown>) => {
    try {
      await fn();
      setNotice({ kind: 'ok', text: `${label} applied` });
    } catch (e) {
      setNotice({ kind: 'error', text: e instanceof Error ? e.message : String(e) });
    }
  };

  // --- Performance ---
  const maxDpi = caps?.max_dpi ?? 20000;
  const commitDpi = useDebounced((value: number) => {
    if (live) run(`${value.toLocaleString()} DPI`, () => api.setPerformance({ serial: live.id, dpi_x: value, dpi_y: value }));
  }, 250);
  const changeDpi = (value: number) => {
    const snapped = Math.max(100, Math.round(value / 50) * 50);
    setDpi(snapped);
    commitDpi(snapped);
  };
  // DPI stages live in the mouse; its DPI button steps through them. Picking one switches to it,
  // and the slider then sets that stage's DPI.
  const stages = deviceState?.dpi_stages;
  const activeStage = stages ? Math.min(Math.max(stages.active, 1), stages.stages.length) : 0;
  const stageDpi = stages ? stages.stages[activeStage - 1][0] : dpi;
  // Every change sends the whole list with the active stage, so a newer change replaces an edit
  // still waiting (slider moves wait 300 ms). Changes go one at a time, to reach the mouse in
  // order, and one still waiting when the page or device changes is sent to its own device.
  const pendingStages = useRef<{ timer: ReturnType<typeof setTimeout>; send: () => void } | null>(null);
  const stageQueue = useRef<Promise<unknown>>(Promise.resolve());
  const flushStages = () => {
    const pending = pendingStages.current;
    pendingStages.current = null;
    if (pending) {
      clearTimeout(pending.timer);
      pending.send();
    }
  };
  useEffect(() => flushStages, [liveId]);
  const sendStages = (next: [number, number][], active: number, label: string, wait = 0) => {
    if (!live) return;
    const serial = live.id;
    if (pendingStages.current) clearTimeout(pendingStages.current.timer);
    pendingStages.current = null;
    setDpi(next[active - 1][0]);
    setDeviceState((s) => (s ? { ...s, dpi: next[active - 1], dpi_stages: { active, stages: next } } : s));
    const send = () => {
      if (pendingStages.current?.send === send) pendingStages.current = null;
      stageQueue.current = stageQueue.current.then(() =>
        run(label, () => api.setPerformance({ serial, dpi_stages: next, dpi_stage: active })),
      );
    };
    if (wait) pendingStages.current = { timer: setTimeout(send, wait), send };
    else send();
  };
  const selectStage = (idx: number) => {
    if (stages) sendStages(stages.stages, idx + 1, `DPI stage ${idx + 1}`);
  };
  const editStage = (value: number) => {
    if (!stages) return;
    const v = Math.min(maxDpi, Math.max(100, Math.round(value / 50) * 50));
    const next = stages.stages.map((st, i) => (i === activeStage - 1 ? [v, v] : st) as [number, number]);
    sendStages(next, activeStage, `Stage ${activeStage}: ${v.toLocaleString()} DPI`, 300);
  };
  const addStage = () => {
    if (!stages || stages.stages.length >= MAX_DPI_STAGES) return;
    const last = stages.stages[stages.stages.length - 1][0];
    const v = Math.min(maxDpi, Math.round((last + 800) / 50) * 50);
    const next: [number, number][] = [...stages.stages, [v, v]];
    sendStages(next, next.length, `Stage ${next.length} added`);
  };
  const removeStage = () => {
    if (!stages || stages.stages.length <= 1) return;
    const next = stages.stages.filter((_, i) => i !== activeStage - 1);
    sendStages(next, Math.min(activeStage, next.length), `Stage ${activeStage} removed`);
  };
  const changePollRate = (rate: number) => {
    setPollingRate(rate);
    if (live) run(`${rate} Hz polling`, () => api.setPerformance({ serial: live.id, poll_rate: rate }));
  };

  // --- Power ---
  // Sent 300 ms after the slider stops, to the device it was moved for.
  const commitIdleTime = useDebounced((serial: string, seconds: number) => {
    run(`Sleep after ${formatSleep(seconds)}`, () => api.setPower({ serial, idle_time: seconds }));
  }, 300);
  const changeIdleTime = (seconds: number) => {
    setIdleTime(seconds);
    if (live) commitIdleTime(live.id, seconds);
  };
  const commitLowBattery = useDebounced((serial: string, percent: number) => {
    run(`Low-battery warning at ${percent}%`, () => api.setPower({ serial, low_battery_threshold: percent }));
  }, 300);
  const changeLowBattery = (percent: number) => {
    setLowBattery(percent);
    if (live) commitLowBattery(live.id, percent);
  };

  // --- Lighting ---
  const commitBrightness = useDebounced((value: number) => {
    if (live) run(`Brightness ${value}%`, () => api.setBrightness({ serial: live.id, brightness: value }));
  }, 200);
  const changeBrightness = (value: number) => {
    setBrightness(value);
    commitBrightness(value);
  };
  const applyEffect = (name: string, overrides: { color?: string; direction?: 'left' | 'right' } = {}) => {
    if (!live) return;
    lightingEdits.current += 1;
    setEffect(name);
    const look = { effect: name, colour_hex: overrides.color ?? color, direction: overrides.direction ?? direction, speed };
    const at = zone;
    run(EFFECT_LABELS[name] ?? name, async () => {
      await api.setLighting({ serial: live.id, zone: at, ...look });
      setLooks((l) => ({ ...l, [at]: look }));
    });
  };
  const changeZone = (z: string) => {
    setZone(z);
    if (looks) adoptLook(looks[z]);
  };
  const shownLook = looks?.[zone];
  const commitColor = useDebounced((value: string) => {
    if (effect && COLOR_EFFECTS.has(effect)) applyEffect(effect, { color: value });
  }, 200);
  const changeColor = (value: string) => {
    lightingEdits.current += 1;
    setColor(value);
    commitColor(value);
  };

  const toggleScreensaverOff = (enabled: boolean) => {
    if (!live) return;
    setScreensaverOff(enabled);
    run(enabled ? 'Lights off with the screen saver' : 'Lights stay on with the screen saver', () =>
      api.setScreensaverOff({ serial: live.id, enabled }),
    );
  };

  const noDeviceMessage = (
    <div className="glass-card p-6 space-y-3">
      <div className="text-xs font-bold uppercase tracking-widest">
        {isPc ? 'No case lighting found' : `No ${type.toLowerCase()} connected`}
      </div>
      <p className="text-[11px] text-white/40 leading-relaxed">
        {devicesError ??
          (isController
            ? "Connect an Xbox-style controller (USB or Bluetooth) to remap it. You're viewing a preview."
            : isPc
              ? "The Ctrl app sets the case lights of Alienware desktops it knows. This computer's lighting controller isn't one of them. You're viewing a preview."
              : `Connect a Razer ${type.toLowerCase()} supported by OpenRazer to configure it. You're viewing a preview.`)}
      </p>
    </div>
  );

  const unsupported = (what: string) => (
    <p className="text-[11px] text-white/30 leading-relaxed">
      {what === 'lighting' && live?.connection && live.type === 'keyboard'
        ? `The ${live.name}'s lighting is set on the keyboard itself (Fn shortcuts); Linux can't change it.`
        : what === 'lighting' && live?.connection
          ? `The ${live.name}'s lighting can't be changed from Linux. Remap its controls on the Customize tab.`
          : `${live?.name} has no ${what} settings.`}
    </p>
  );

  return (
    <div className="h-full flex flex-col overflow-hidden">
      {/* Sub Tabs */}
      <div className="h-14 border-b border-border bg-surface/50 backdrop-blur-md flex items-center justify-center gap-12 px-8 shrink-0">
        {tabs.map((tab) => (
          <button
            key={tab}
            onClick={() => setActiveSubTab(tab)}
            className={`relative h-full flex items-center px-4 font-display font-bold text-xs uppercase tracking-[0.2em] transition-colors ${activeSubTab === tab ? 'text-acid' : 'text-white/40 hover:text-white/80'}`}
          >
            {tab}
            {activeSubTab === tab && (
              <motion.div layoutId="subtab-active" className="absolute bottom-0 left-0 right-0 h-0.5 bg-acid shadow-neon" />
            )}
          </button>
        ))}
      </div>

      <div className="flex-1 flex overflow-hidden">
        {/* Left Settings Panel */}
        <div className="w-80 border-r border-border p-8 overflow-y-auto custom-scrollbar space-y-8 bg-charcoal/30">
          {loadError && (
            <div className="p-3 rounded-lg border border-red-500/30 bg-red-500/10 text-[11px] text-red-300">{loadError}</div>
          )}
          <AnimatePresence mode="wait">
            {activeSubTab === 'Performance' && (
              <motion.div
                key="performance"
                initial={{ opacity: 0, x: -20 }}
                animate={{ opacity: 1, x: 0 }}
                exit={{ opacity: 0, x: -20 }}
                className="space-y-8"
              >
                {!live ? (
                  noDeviceMessage
                ) : !hasPerformance ? (
                  unsupported('DPI or polling rate')
                ) : (
                  <>
                    {caps?.has_dpi && (
                      <div className="space-y-6">
                        <h3 className="text-xs font-bold uppercase tracking-widest text-white/60">Sensitivity</h3>
                        {stages && (
                          <div className="space-y-2">
                            <div className="flex items-center justify-between gap-2">
                              <label className="text-[10px] uppercase tracking-widest text-white/40 font-bold">DPI Stages</label>
                              <div className="flex gap-1">
                                {stages.stages.length < MAX_DPI_STAGES && (
                                  <button
                                    onClick={addStage}
                                    className="flex items-center gap-1 px-2 py-1 rounded border border-border text-[9px] font-bold uppercase tracking-widest text-white/50 hover:text-white hover:border-white/20 transition-all"
                                  >
                                    <Plus className="w-3 h-3" /> Add
                                  </button>
                                )}
                                {stages.stages.length > 1 && (
                                  <button
                                    onClick={removeStage}
                                    title={`Remove stage ${activeStage}`}
                                    className="flex items-center gap-1 px-2 py-1 rounded border border-border text-[9px] font-bold uppercase tracking-widest text-white/50 hover:text-white hover:border-white/20 transition-all"
                                  >
                                    <Minus className="w-3 h-3" /> Remove S{activeStage}
                                  </button>
                                )}
                              </div>
                            </div>
                            <div className="grid grid-cols-5 gap-2">
                              {stages.stages.map(([x], i) => {
                                const isActive = i === activeStage - 1;
                                return (
                                  <button
                                    key={i}
                                    onClick={() => selectStage(i)}
                                    title={`Switch to stage ${i + 1}`}
                                    aria-pressed={isActive}
                                    className={`aspect-square rounded border flex flex-col items-center justify-center gap-1 transition-all ${isActive ? 'bg-acid/10 border-acid text-acid' : 'bg-surface border-border text-white/30 hover:border-white/20 hover:text-white/60'}`}
                                  >
                                    <span className="text-[8px] font-bold">S{i + 1}</span>
                                    <span className="text-[9px] font-mono">{x >= 10000 ? `${(x / 1000).toFixed(1)}k` : x}</span>
                                  </button>
                                );
                              })}
                            </div>
                            <p className="text-[10px] text-white/30 leading-relaxed">
                              Pick a stage to switch to it, then set its DPI below. The DPI button on the mouse steps through
                              these, and the mouse keeps them.
                            </p>
                          </div>
                        )}
                        <AcidSlider
                          label={stages ? `Stage ${activeStage} DPI` : 'Dots Per Inch (DPI)'}
                          value={stages ? stageDpi : dpi}
                          min={100}
                          max={maxDpi}
                          step={50}
                          onChange={stages ? editStage : changeDpi}
                          displayValue={`${(stages ? stageDpi : dpi).toLocaleString()} DPI`}
                        />
                        {stages && deviceState?.dpi && deviceState.dpi[0] !== stageDpi && (
                          <p className="text-[10px] text-white/40 leading-relaxed">
                            The mouse is at {deviceState.dpi[0].toLocaleString()} DPI right now, set apart from its stages.
                            Picking a stage or moving the slider puts it back on stage {activeStage}.
                          </p>
                        )}
                      </div>
                    )}

                    {caps?.has_poll_rate && (
                      <div className={`space-y-4 ${caps.has_dpi ? 'pt-8 border-t border-border' : ''}`}>
                        <h3 className="text-xs font-bold uppercase tracking-widest text-white/60">Polling Rate</h3>
                        <div className="grid grid-cols-3 gap-2">
                          {caps.poll_rates.map((rate) => (
                            <button
                              key={rate}
                              onClick={() => changePollRate(rate)}
                              className={`py-2 rounded-lg border text-[10px] font-bold font-mono transition-all ${pollingRate === rate ? 'bg-acid/10 border-acid text-acid' : 'bg-surface border-border text-white/40 hover:border-white/20'}`}
                            >
                              {rate} Hz
                            </button>
                          ))}
                        </div>
                      </div>
                    )}

                    {hasPower && (idleTime != null || lowBattery != null) && (
                      <div
                        className={`space-y-6 ${caps?.has_dpi || caps?.has_poll_rate ? 'pt-8 border-t border-border' : ''}`}
                      >
                        <h3 className="text-xs font-bold uppercase tracking-widest text-white/60">Power</h3>
                        {caps?.has_idle_time && idleTime != null && (
                          <AcidSlider
                            label="Sleep after"
                            value={idleTime}
                            min={60}
                            max={900}
                            step={60}
                            onChange={changeIdleTime}
                            displayValue={formatSleep(idleTime)}
                          />
                        )}
                        {caps?.has_low_battery_threshold && lowBattery != null && (
                          <AcidSlider
                            label="Low-battery warning at"
                            value={lowBattery}
                            min={5}
                            max={25}
                            onChange={changeLowBattery}
                            displayValue={`${lowBattery}%`}
                          />
                        )}
                        <p className="text-[10px] text-white/30 leading-relaxed">
                          On battery, the {type.toLowerCase()} goes to sleep after this long without use, and wakes when
                          you use it. It blinks to warn you when the battery drops to the warning level.
                        </p>
                      </div>
                    )}
                  </>
                )}
              </motion.div>
            )}

            {activeSubTab === 'Lighting' && (
              <motion.div
                key="lighting"
                initial={{ opacity: 0, x: -20 }}
                animate={{ opacity: 1, x: 0 }}
                exit={{ opacity: 0, x: -20 }}
                className="space-y-8"
              >
                {!live ? (
                  noDeviceMessage
                ) : !caps?.has_lighting ? (
                  caps?.lighting_note ? (
                    <p className="text-[11px] text-white/40 leading-relaxed">{caps.lighting_note}</p>
                  ) : (
                    unsupported('lighting')
                  )
                ) : (
                  <>
                    {caps.lighting_note && (
                      <p className="text-[11px] text-white/40 leading-relaxed">{caps.lighting_note}</p>
                    )}
                    {caps.has_brightness && (
                      <div className="space-y-6">
                        <h3 className="text-xs font-bold uppercase tracking-widest text-white/60">Brightness</h3>
                        <AcidSlider label="Intensity" value={brightness} onChange={changeBrightness} />
                      </div>
                    )}

                    {caps.zones.length > 1 && (
                      <div className="space-y-3 pt-8 border-t border-border">
                        <h3 className="text-xs font-bold uppercase tracking-widest text-white/60">Zone</h3>
                        <div className="flex flex-wrap gap-2">
                          {caps.zones.map((z) => (
                            <button
                              key={z}
                              onClick={() => changeZone(z)}
                              aria-pressed={zone === z}
                              className={`px-3 py-1.5 rounded-full border text-[10px] font-bold uppercase tracking-widest transition-all ${zone === z ? 'bg-acid/10 border-acid text-acid' : 'bg-surface border-border text-white/40 hover:text-white'}`}
                            >
                              {ZONE_LABELS[z] ?? z}
                            </button>
                          ))}
                        </div>
                      </div>
                    )}

                    <div className="space-y-3 pt-8 border-t border-border">
                      <h3 className="text-xs font-bold uppercase tracking-widest text-white/60">Colour</h3>
                      <div className="flex items-center gap-3">
                        <input
                          type="color"
                          value={color}
                          onChange={(e) => changeColor(e.target.value)}
                          className="w-12 h-10 rounded-lg bg-surface border border-border cursor-pointer"
                          aria-label="Lighting colour"
                        />
                        <span className="text-xs font-mono text-white/60 uppercase">{color}</span>
                      </div>
                    </div>

                    <div className="space-y-6 pt-8 border-t border-border">
                      <h3 className="text-xs font-bold uppercase tracking-widest text-white/60">Effects</h3>
                      {(shownLook?.effect === 'custom' || shownLook?.unsupported) && (
                        <p className="text-[11px] text-white/40 leading-relaxed">
                          {shownLook.effect === 'custom'
                            ? 'Showing per-key colours from Chroma Studio. Picking an effect replaces them.'
                            : `Showing an effect the Ctrl app can't set (${shownLook.unsupported}). Picking an effect replaces it.`}
                        </p>
                      )}
                      <div className="grid grid-cols-2 gap-3">
                        {zoneEffects(caps, zone).map((name) => (
                          <button
                            key={name}
                            onClick={() => applyEffect(name)}
                            aria-pressed={effect === name}
                            className={`p-4 rounded-lg border flex flex-col items-center gap-2 transition-all ${effect === name ? 'bg-acid/10 border-acid text-acid' : 'bg-surface border-border text-white/40 hover:border-white/20'}`}
                          >
                            <Palette size={16} />
                            <span className="text-[10px] font-bold uppercase tracking-widest text-center">
                              {EFFECT_LABELS[name] ?? name}
                            </span>
                          </button>
                        ))}
                      </div>
                      {effect === 'wave' && (
                        <div className="flex gap-2">
                          {(['left', 'right'] as const).map((d) => (
                            <button
                              key={d}
                              onClick={() => {
                                setDirection(d);
                                applyEffect('wave', { direction: d });
                              }}
                              aria-pressed={direction === d}
                              className={`flex-1 py-2 rounded-lg border text-[10px] font-bold uppercase tracking-widest ${direction === d ? 'bg-acid/10 border-acid text-acid' : 'bg-surface border-border text-white/40'}`}
                            >
                              {d}
                            </button>
                          ))}
                        </div>
                      )}
                    </div>

                    {caps.has_screensaver_off && screensaverOff != null && (
                      <div className="pt-8 border-t border-border space-y-3">
                        <div className="flex items-center justify-between gap-4">
                          <div>
                            <h3 className="text-xs font-bold uppercase tracking-widest text-white/60">Screen saver</h3>
                            <p className="mt-2 text-[11px] text-white/40 leading-relaxed">
                              Turn the lights off while the screen saver or lock screen is on.
                            </p>
                          </div>
                          <button
                            role="switch"
                            aria-checked={screensaverOff}
                            aria-label="Lights off with the screen saver"
                            onClick={() => toggleScreensaverOff(!screensaverOff)}
                            className={`relative w-10 h-5 shrink-0 rounded-full border transition-colors ${
                              screensaverOff ? 'bg-acid/30 border-acid' : 'bg-surface border-border'
                            }`}
                          >
                            <span
                              className={`absolute top-0.5 w-3.5 h-3.5 rounded-full transition-all ${
                                screensaverOff ? 'left-5 bg-acid' : 'left-0.5 bg-white/40'
                              }`}
                            />
                          </button>
                        </div>
                      </div>
                    )}

                    <div className="pt-8 border-t border-border space-y-3">
                      {caps && hasPerKey(caps) && (
                        <p className="text-[11px] text-white/40 leading-relaxed">
                          Each key can have its own colour: pick Per-key in Chroma Studio.
                        </p>
                      )}
                      <button
                        onClick={onOpenStudio}
                        className="w-full py-4 rounded-lg bg-acid/10 border border-acid/30 text-acid text-[10px] font-bold uppercase tracking-widest hover:bg-acid/20 transition-all flex items-center justify-center gap-2"
                      >
                        <Maximize2 size={14} />
                        Open Chroma Studio
                      </button>
                    </div>
                  </>
                )}
              </motion.div>
            )}

            {activeSubTab === 'Customize' && (
              <motion.div
                key="customize"
                initial={{ opacity: 0, x: -20 }}
                animate={{ opacity: 1, x: 0 }}
                exit={{ opacity: 0, x: -20 }}
                className="space-y-6"
              >
                <div className="space-y-4">
                  <h3 className="text-xs font-bold uppercase tracking-widest text-white/60">Button Mapping</h3>
                  {catalogEntry ? (
                    <>
                      <p className="text-[11px] text-white/30 leading-relaxed">
                        Click a hotspot on the device or select a button below.
                      </p>
                      <div className="space-y-2">
                        {catalogEntry.hotspots.map((h) => {
                          const bound = isBound(remaps[h.id]);
                          const glyph = bindingGlyph(remaps[h.id]);
                          return (
                            <button
                              key={h.id}
                              onClick={() => setSelectedHotspot(selectedHotspot === h.id ? null : h.id)}
                              className={`w-full text-left px-3 py-2.5 rounded-lg border transition-all text-xs font-bold flex items-center gap-3 ${
                                selectedHotspot === h.id
                                  ? 'bg-acid/10 border-acid/30 text-acid'
                                  : 'bg-surface border-border text-white/40 hover:border-white/20 hover:text-white/70'
                              }`}
                            >
                              <span
                                className={`min-w-7 h-6 px-1 shrink-0 rounded border font-mono text-[10px] flex items-center justify-center ${
                                  bound ? 'border-acid/60 bg-acid/10 text-acid' : 'border-white/15 text-white/50'
                                }`}
                              >
                                {hotspotLabel(h.id, h.code)}
                              </span>
                              <span className="truncate shrink-0 max-w-[55%]">{formatButtonId(h.id)}</span>
                              {remap.sends[h.id] && (
                                <span
                                  className="min-w-0 truncate font-mono text-[9px] text-amber-200/70"
                                  title={`Sends ${codeLabel(remap.sends[h.id])} (set on the device itself)`}
                                >
                                  →{codeLabel(remap.sends[h.id])}
                                </span>
                              )}
                              {bound && (
                                <span className="ml-auto flex items-center gap-1.5 min-w-0 text-[10px] text-acid/80">
                                  {glyph && 'icon' in glyph && <Glyph glyph={glyph} />}
                                  <span className="truncate max-w-28">{bindingLabel(remaps[h.id])}</span>
                                </span>
                              )}
                            </button>
                          );
                        })}
                      </div>
                    </>
                  ) : (
                    <p className="text-[11px] text-white/30 leading-relaxed">No button layout available for this device yet.</p>
                  )}
                </div>
              </motion.div>
            )}
          </AnimatePresence>
        </div>

        {/* Center Hero Panel */}
        <div className="flex-1 relative flex flex-col bg-accent-pool overflow-hidden">
          {!live && (
            <div className="absolute top-4 left-1/2 -translate-x-1/2 z-10 px-3 py-1.5 rounded-full border border-amber-400/30 bg-amber-400/10 text-[10px] font-bold uppercase tracking-widest text-amber-300">
              Preview · no {type.toLowerCase()} connected
            </div>
          )}
          <AnimatePresence>
            {notice && (
              <motion.div
                key={notice.text}
                initial={{ opacity: 0, y: -8 }}
                animate={{ opacity: 1, y: 0 }}
                exit={{ opacity: 0, y: -8 }}
                className={`absolute top-4 left-1/2 -translate-x-1/2 z-20 px-4 py-2 rounded-lg border text-[11px] font-bold max-w-md text-center ${
                  notice.kind === 'ok'
                    ? 'border-acid/30 bg-charcoal/90 text-acid'
                    : 'border-red-500/40 bg-charcoal/90 text-red-300'
                }`}
              >
                {notice.text}
              </motion.div>
            )}
          </AnimatePresence>

          <DeviceViewport
            device={catalogEntry}
            fallbackName={live?.name ?? type}
            activeTab={activeSubTab}
            selectedHotspot={selectedHotspot}
            onSelectHotspot={setSelectedHotspot}
            bindings={remaps}
          />

          {pills.length > 1 && (
            <div className="absolute bottom-4 left-1/2 -translate-x-1/2 flex flex-wrap justify-center gap-2 px-4">
              {pills.map((p, i) => (
                <button
                  key={p.key}
                  onClick={() => {
                    setSelectedIdx(i);
                    setSelectedHotspot(null);
                  }}
                  className={`px-3 py-1.5 rounded-full text-[10px] font-bold uppercase tracking-widest transition-all border ${
                    Math.min(selectedIdx, pills.length - 1) === i
                      ? 'bg-acid/10 border-acid/30 text-acid'
                      : 'bg-surface/80 border-border text-white/40 hover:text-white backdrop-blur-sm'
                  }`}
                >
                  {p.label.replace(/^Razer /, '')}
                </button>
              ))}
            </div>
          )}
        </div>

        {/* Right Info Panel */}
        {activeSubTab === 'Customize' && catalogEntry ? (
          <div className="w-80 border-l border-border p-4 overflow-y-auto custom-scrollbar bg-charcoal/30 space-y-3">
            <div className="text-[10px] font-bold uppercase tracking-widest text-white/40 px-1">
              {catalogEntry.name}
            </div>
            {remapId && (
              <RemapStatus
                state={remap.state}
                error={remap.error}
                busy={remap.busy}
                applied={Object.keys(remaps).filter((id) => remap.codes[id]).length}
                onToggle={(enabled) => remap.setEnabled(enabled, remaps)}
                controller={isController}
              />
            )}
            <BindingPicker
              buttonId={selectedHotspot}
              binding={selectedHotspot ? remaps[selectedHotspot] : undefined}
              onChange={(binding) => selectedHotspot && changeBinding(selectedHotspot, binding)}
              code={selectedSpot?.code}
              note={pickerNote}
              detect={detect}
            />
            {!remapId && (
              <p className="text-[10px] text-white/30 leading-relaxed px-1">
                {live
                  ? "Bindings are saved in this browser. This device can't be remapped from here."
                  : 'Bindings are saved in this browser. Connect the device to apply them.'}
              </p>
            )}
          </div>
        ) : (
          <div className="w-80 border-l border-border p-8 overflow-y-auto custom-scrollbar space-y-8 bg-charcoal/30">
            <div className="glass-card p-6 space-y-4">
              <div className="flex items-center gap-4">
                <div className="w-12 h-12 rounded-lg bg-surface border border-border flex items-center justify-center p-1">
                  <DeviceArt
                    name={live?.name ?? catalogEntry?.name ?? type}
                    catalogId={catalogEntry?.id}
                    className="w-full h-full text-xl"
                  />
                </div>
                <div>
                  <div className="text-xs font-bold uppercase tracking-wider">
                    {live?.name ?? catalogEntry?.name ?? type}
                  </div>
                  <div className="text-[10px] text-white/40 font-mono">
                    {live
                      ? live.connection
                        ? `${live.connection} · ${live.vid_pid}`
                        : `FW: ${deviceState?.firmware ?? live.firmware ?? 'unknown'}`
                      : 'Not connected'}
                  </div>
                </div>
              </div>
              {caps?.has_battery && deviceState?.battery != null && (
                <div className="space-y-2">
                  <div className="flex justify-between text-[10px] font-bold uppercase tracking-widest text-white/40">
                    <span>Battery{deviceState.charging ? ' · Charging' : ''}</span>
                    <span className="text-acid">{deviceState.battery}%</span>
                  </div>
                  <div className="h-1 bg-border rounded-full overflow-hidden">
                    <div className="h-full bg-acid" style={{ width: `${deviceState.battery}%` }} />
                  </div>
                </div>
              )}
            </div>

            {live && (
              <div className="space-y-3">
                <h3 className="text-xs font-bold uppercase tracking-widest text-white/60">Device Info</h3>
                <dl className="space-y-2 text-[11px]">
                  {[
                    ['Serial', live.id.startsWith('input:') ? null : live.id],
                    ['Connection', live.connection ?? null],
                    ['USB ID', live.vid_pid],
                    ['DPI', deviceState?.dpi ? `${dpi.toLocaleString()}` : null],
                    ['Polling', pollingRate ? `${pollingRate} Hz` : null],
                    ['Brightness', caps?.has_brightness ? `${brightness}%` : null],
                    ['Sleeps after', caps?.has_idle_time && idleTime != null ? formatSleep(idleTime) : null],
                    ['Low battery', caps?.has_low_battery_threshold && lowBattery != null ? `${lowBattery}%` : null],
                  ]
                    .filter(([, v]) => v)
                    .map(([k, v]) => (
                      <div key={k} className="flex justify-between gap-4 p-3 rounded-lg bg-surface border border-border">
                        <dt className="text-white/40 font-bold uppercase tracking-widest text-[10px]">{k}</dt>
                        <dd className="font-mono text-white/80 truncate">{v}</dd>
                      </div>
                    ))}
                </dl>
              </div>
            )}
          </div>
        )}
      </div>
    </div>
  );
};


// --- Main App ---

export default function App() {
  const [activeView, setActiveView] = useState<ViewType>('Dashboard');
  // The device a device page shows: the header names it rather than the first of its type.
  const [shownDevice, setShownDevice] = useState<{ view: string; name: string } | null>(null);
  const showDevice = useCallback((name: string) => setShownDevice({ view: activeView, name }), [activeView]);
  const [isSidebarCollapsed, setIsSidebarCollapsed] = useState(() => localStorage.getItem(SIDEBAR_KEY) === 'collapsed');
  const toggleSidebar = () =>
    setIsSidebarCollapsed((collapsed) => {
      if (collapsed) localStorage.removeItem(SIDEBAR_KEY);
      else localStorage.setItem(SIDEBAR_KEY, 'collapsed');
      return !collapsed;
    });
  // Who is signed in and on which computer, for the sidebar.
  const [systemInfo, setSystemInfo] = useState<SystemInfo | null>(null);
  useEffect(() => {
    api.getSystemInfo().then(setSystemInfo).catch(() => {});
  }, []);
  const [devices, setDevices] = useState<Device[] | null>(null);
  const [devicesError, setDevicesError] = useState<string | null>(null);
  const [health, setHealth] = useState<Health | null>(null);
  const [checks, setChecks] = useState<SystemCheck[] | null>(null);
  const [checksError, setChecksError] = useState<string | null>(null);
  const [checksLoading, setChecksLoading] = useState(false);

  const loadChecks = useCallback(() => {
    setChecksLoading(true);
    api
      .getSystemChecks()
      .then((list) => {
        setChecks(list);
        setChecksError(null);
      })
      .catch((e) => setChecksError(e instanceof Error ? e.message : String(e)))
      .finally(() => setChecksLoading(false));
  }, []);

  // Check the setup on start, when the daemon comes or goes, and when the System page opens.
  useEffect(() => {
    loadChecks();
  }, [loadChecks, health?.mode, health?.daemon]);
  useEffect(() => {
    if (activeView === 'System') loadChecks();
  }, [activeView, loadChecks]);
  const setupProblems = (checks ?? []).filter((c) => c.status === 'warn' || c.status === 'fail').length;

  // Poll the backend so hot-plugged devices and daemon restarts show up.
  useEffect(() => {
    let cancelled = false;
    const load = () => {
      api
        .health()
        .then((h) => !cancelled && setHealth(h))
        .catch(() => !cancelled && setHealth(null));
      api
        .getDevices()
        .then((list) => {
          if (cancelled) return;
          setDevices((prev) => (JSON.stringify(prev) === JSON.stringify(list) ? prev : list));
          setDevicesError(null);
        })
        .catch((e) => {
          if (cancelled) return;
          setDevices((prev) => prev ?? []);
          setDevicesError(e instanceof Error ? e.message : String(e));
        });
    };
    load();
    const timer = setInterval(load, 10000);
    return () => {
      cancelled = true;
      clearInterval(timer);
    };
  }, []);

  const isDeviceView = !['Dashboard', 'Profiles', 'Studio', 'Macro', 'Audio', 'System'].includes(activeView);
  const activeDeviceName = (() => {
    if (activeView === 'Dashboard') return 'Overview';
    if (!isDeviceView) return activeView;
    if (shownDevice?.view === activeView) return shownDevice.name.replace(/^Razer /, '');
    const live = devices?.find((d) => d.type.toLowerCase() === activeView.toLowerCase());
    const preview = catalog.find((d) => d.category.toLowerCase() === activeView.toLowerCase());
    return (live?.name ?? preview?.name ?? activeView).replace(/^Razer /, '');
  })();
  const countOf = (type: string) => devices?.filter((d) => d.type === type).length ?? 0;

  const status = devicesError
    ? { label: health ? 'Daemon offline' : 'Backend offline', className: 'text-red-400', title: devicesError }
    : health?.mode === 'mock'
      ? { label: 'Mock devices', className: 'text-amber-300', title: 'OpenRazer not available: hardware will not change' }
      : health
        ? { label: `OpenRazer · ${devices?.length ?? 0} device${devices?.length === 1 ? '' : 's'}`, className: 'text-acid', title: 'Connected to openrazer-daemon' }
        : { label: 'Connecting…', className: 'text-white/40', title: '' };

  return (
    <div className="h-screen flex flex-col bg-charcoal overflow-hidden select-none">
      <div className="flex-1 flex overflow-hidden">
        {/* Sidebar */}
        <motion.aside
          animate={{ width: isSidebarCollapsed ? 80 : 260 }}
          className="bg-surface border-r border-border flex flex-col shrink-0 z-20 overflow-hidden"
        >
          <div className={`flex items-center ${isSidebarCollapsed ? 'flex-col gap-3 px-3 pt-5 pb-3' : 'justify-between p-6'}`}>
            {isSidebarCollapsed ? (
              <CtrlMark size={30} label="Ctrl" className="text-acid icon-glow" />
            ) : (
              <motion.div initial={{ opacity: 0 }} animate={{ opacity: 1 }}>
                <CtrlLogo size={26} />
              </motion.div>
            )}
            <button
              onClick={toggleSidebar}
              aria-label={isSidebarCollapsed ? 'Expand the sidebar' : 'Collapse the sidebar'}
              aria-expanded={!isSidebarCollapsed}
              aria-controls="sidebar-pages"
              title={isSidebarCollapsed ? 'Expand the sidebar' : 'Collapse the sidebar'}
              className="p-2 rounded-lg hover:bg-white/5 text-white/40 hover:text-white transition-colors"
            >
              {isSidebarCollapsed ? <ChevronRight size={18} /> : <ChevronLeft size={18} />}
            </button>
          </div>

          <nav
            id="sidebar-pages"
            aria-label="Pages"
            className={`flex-1 py-2 space-y-1 overflow-y-auto overflow-x-hidden custom-scrollbar ${isSidebarCollapsed ? 'px-3' : 'px-4'}`}
          >
            <SidebarItem collapsed={isSidebarCollapsed} icon={LayoutDashboard} label="Dashboard" active={activeView === 'Dashboard'} onClick={() => setActiveView('Dashboard')} />
            <SidebarSection label="Hardware" collapsed={isSidebarCollapsed} />
            <SidebarItem collapsed={isSidebarCollapsed} icon={Mouse} label="Mouse" badge={countOf('mouse')} badgeLabel={connectedLabel} active={activeView === 'Mouse'} onClick={() => setActiveView('Mouse')} />
            <SidebarItem collapsed={isSidebarCollapsed} icon={Keyboard} label="Keyboard" badge={countOf('keyboard')} badgeLabel={connectedLabel} active={activeView === 'Keyboard'} onClick={() => setActiveView('Keyboard')} />
            <SidebarItem collapsed={isSidebarCollapsed} icon={Grid3x3} label="Keypad" badge={countOf('keypad')} badgeLabel={connectedLabel} active={activeView === 'Keypad'} onClick={() => setActiveView('Keypad')} />
            <SidebarItem collapsed={isSidebarCollapsed} icon={Gamepad2} label="Controller" badge={countOf('controller')} badgeLabel={connectedLabel} active={activeView === 'Controller'} onClick={() => setActiveView('Controller')} />
            {(countOf('pc') > 0 || activeView === 'PC') && (
              <SidebarItem collapsed={isSidebarCollapsed} icon={PcCase} label="PC" badge={countOf('pc')} badgeLabel={connectedLabel} active={activeView === 'PC'} onClick={() => setActiveView('PC')} />
            )}
            <SidebarItem collapsed={isSidebarCollapsed} icon={Headphones} label="Audio" active={activeView === 'Audio'} onClick={() => setActiveView('Audio')} />
            <SidebarItem collapsed={isSidebarCollapsed} icon={MonitorCog} label="System" badge={setupProblems} badgeLabel={problemsLabel} alert active={activeView === 'System'} onClick={() => setActiveView('System')} />

            <SidebarSection label="Software" collapsed={isSidebarCollapsed} />
            <SidebarItem collapsed={isSidebarCollapsed} icon={Layers} label="Profiles" active={activeView === 'Profiles'} onClick={() => setActiveView('Profiles')} />
            <SidebarItem collapsed={isSidebarCollapsed} icon={Palette} label="Studio" active={activeView === 'Studio'} onClick={() => setActiveView('Studio')} />
            <SidebarItem collapsed={isSidebarCollapsed} icon={Workflow} label="Macros" active={activeView === 'Macro'} onClick={() => setActiveView('Macro')} />
          </nav>

          <div className={`border-t border-border ${isSidebarCollapsed ? 'p-3' : 'p-4'}`}>
            <div
              className={`flex items-center rounded-xl ${isSidebarCollapsed ? 'justify-center' : 'gap-3 p-3 bg-white/5 border border-white/5'}`}
              title={
                systemInfo
                  ? `${isSidebarCollapsed ? `${systemInfo.user} on ${systemInfo.hostname}, ` : ''}${systemInfo.os}, Linux ${systemInfo.kernel}`
                  : undefined
              }
            >
              <div className="w-10 h-10 rounded-lg bg-acid/20 flex items-center justify-center text-acid shrink-0 font-display font-bold">
                {systemInfo?.user ? systemInfo.user.charAt(0).toUpperCase() : <User size={20} />}
              </div>
              {isSidebarCollapsed ? (
                <span className="sr-only">{systemInfo ? `${systemInfo.user} on ${systemInfo.hostname}` : 'This computer'}</span>
              ) : (
                <motion.div initial={{ opacity: 0 }} animate={{ opacity: 1 }} className="overflow-hidden">
                  <div className="text-xs font-bold truncate">{systemInfo?.user ?? 'This computer'}</div>
                  <div className="text-[10px] text-white/40 truncate">
                    {systemInfo ? `${systemInfo.hostname} · ${systemInfo.os}` : 'Connecting…'}
                  </div>
                </motion.div>
              )}
            </div>
          </div>
        </motion.aside>

        {/* Main Content */}
        <main className="flex-1 flex flex-col overflow-hidden relative">
          {/* Top Bar */}
          <div className="h-16 border-b border-border bg-surface/30 backdrop-blur-md flex items-center justify-between px-8 shrink-0">
            <div className="flex items-center gap-4">
              <div className="text-xs font-bold uppercase tracking-widest text-white/40">{activeView}</div>
              <div className="w-px h-4 bg-border" />
              <div className="text-sm font-display font-bold tracking-wide">{activeDeviceName}</div>
            </div>
            <div className="flex items-center gap-6">
              <div
                className={`flex items-center gap-2 text-[10px] font-bold uppercase tracking-widest ${status.className}`}
                title={status.title}
              >
                <Activity size={12} />
                {status.label}
              </div>
            </div>
          </div>

          <div className="flex-1 overflow-y-auto custom-scrollbar">
            <AnimatePresence mode="wait">
              <motion.div
                key={activeView}
                initial={{ opacity: 0, x: 20 }}
                animate={{ opacity: 1, x: 0 }}
                exit={{ opacity: 0, x: -20 }}
                transition={{ duration: 0.3, ease: "easeInOut" }}
                className="h-full"
              >
                {/* Inside the keyed page, so moving to another page starts it afresh. */}
                <ErrorBoundary
                  what={activeView === 'Dashboard' ? 'The dashboard' : `The ${activeView === 'Macro' ? 'Macros' : activeView} page`}
                >
                <Suspense fallback={<PageLoading />}>
                {activeView === 'Dashboard' ? (
                  <DashboardView
                    devices={devices}
                    error={devicesError}
                    onDeviceClick={(type) => setActiveView(type)}
                    setupProblems={setupProblems}
                    onOpenSystem={() => setActiveView('System')}
                    onOpenProfiles={() => setActiveView('Profiles')}
                    user={systemInfo?.user}
                  />
                ) : activeView === 'Profiles' ? (
                  <ProfilesPage devices={devices} />
                ) : activeView === 'Studio' ? (
                  <StudioPage devices={devices} />
                ) : activeView === 'Macro' ? (
                  <MacrosPage />
                ) : activeView === 'Audio' ? (
                  <AudioPage />
                ) : activeView === 'System' ? (
                  <SystemView checks={checks} error={checksError} loading={checksLoading} onRefresh={loadChecks} />
                ) : (
                  <DeviceView
                    type={activeView}
                    devices={devices}
                    devicesError={devicesError}
                    onOpenStudio={() => setActiveView('Studio')}
                    onShowing={showDevice}
                  />
                )}
                </Suspense>
                </ErrorBoundary>
              </motion.div>
            </AnimatePresence>
          </div>
        </main>
      </div>
    </div>
  );
}
