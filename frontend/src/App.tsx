import React, { useMemo, useState, useEffect, useRef, useCallback } from 'react';
import { motion, AnimatePresence } from 'motion/react';
import { api, type Device, type DeviceState, type Health, type RemapState, type SystemCheck } from './api';
import { 
  LayoutDashboard, 
  MousePointer2, 
  Keyboard, 
  Headphones, 
  Monitor, 
  Settings, 
  Zap, 
  Palette, 
  Layers, 
  Cpu,
  Battery,
  Wifi,
  ChevronRight,
  ChevronLeft,
  Maximize2,
  Bell,
  User,
  Power,
  Volume2,
  Mic2,
  Activity,
  Gamepad,
  Gamepad2,
  Plus,
  ChevronDown,
  Copy,
  Eye,
  EyeOff,
  GripVertical,
  Lock,
  Layers3,
  Link2,
  Play,
  Save,
  SlidersHorizontal,
  Sparkles,
  SplitSquareHorizontal,
  Trash2,
  Unlink,
  Flame,
  Bolt,
  Waves,
  Minus,
  Settings2,
  Check,
  CircleCheck,
  CircleX,
  Info,
  RefreshCw,
  Terminal,
  TriangleAlert
} from 'lucide-react';
import { catalog, findCatalogEntry, formatButtonId, photoFor, svgFor } from './data/catalog';
import { bindingGlyph, bindingLabel, hotspotLabel, isBound } from './data/bindings';
import { DeviceViewport } from './components/DeviceViewport';
import { DevicePhoto } from './components/DevicePhoto';
import { BindingPicker } from './components/BindingPicker';
import { Glyph } from './components/Glyph';
import type { Hotspot } from './components/types';

// --- Types ---
type ViewType =
  | 'Dashboard'
  | 'Mouse'
  | 'Keyboard'
  | 'Keypad'
  | 'Controller'
  | 'Headset'
  | 'Audio'
  | 'System'
  | 'Profiles'
  | 'Studio'
  | 'Macro'
  | (string & {}); // other OpenRazer device types get a generic device page

/** OpenRazer device type ("mouse", "keypad", ...) -> view name ("Mouse", "Keypad", ...). */
const viewForDeviceType = (type: string): ViewType => type.charAt(0).toUpperCase() + type.slice(1);

// --- Components ---

const GlassCard = ({ children, className = "", onClick }: { children: React.ReactNode, className?: string, onClick?: () => void, key?: React.Key }) => (
  <div 
    onClick={onClick}
    className={`glass-card p-6 transition-all duration-300 hover:border-acid/20 group cursor-pointer ${className}`}
  >
    {children}
  </div>
);

const NeonToggle = ({ active, onClick }: { active: boolean, onClick: () => void }) => (
  <button 
    onClick={onClick}
    className={`w-10 h-5 rounded-full relative transition-colors duration-300 ${active ? 'bg-acid' : 'bg-border'}`}
  >
    <motion.div 
      animate={{ x: active ? 20 : 2 }}
      className={`absolute top-1 w-3 h-3 rounded-full transition-colors duration-300 ${active ? 'bg-charcoal' : 'bg-white/40'}`}
    />
  </button>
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
            className="absolute top-0 left-0 h-full bg-acid shadow-[0_0_10px_rgba(0,255,65,0.5)]"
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

const SidebarItem = ({ icon: Icon, label, active, onClick, badge, alert }: any) => (
  <button 
    onClick={onClick}
    className={`w-full flex items-center gap-4 px-4 py-3 rounded-lg transition-all duration-300 group ${active ? 'bg-acid/10 text-acid' : 'text-white/40 hover:text-white/80 hover:bg-white/5'}`}
  >
    <Icon size={20} className={active ? 'drop-shadow-[0_0_5px_rgba(0,255,65,0.5)]' : ''} />
    <span className="font-display font-medium text-sm tracking-wide">{label}</span>
    {badge > 0 && !active && (
      <span className={`ml-auto text-[9px] font-mono font-bold rounded px-1.5 py-0.5 ${alert ? 'text-amber-300 bg-amber-400/10' : 'text-acid/70 bg-acid/10'}`}>{badge}</span>
    )}
    {active && <motion.div layoutId="sidebar-active" className="ml-auto w-1 h-4 bg-acid rounded-full shadow-neon" />}
  </button>
);

// --- Views ---

const DeviceArt = ({ name, catalogId, className = '' }: { name: string; catalogId?: string | null; className?: string }) => {
  const entry = (catalogId && catalog.find((d) => d.id === catalogId)) || findCatalogEntry(name);
  const photo = photoFor(entry?.id);
  if (photo) return <DevicePhoto src={photo} alt={name} className={className} cutout={entry?.photoCutout} />;
  const svg = svgFor(entry?.asset);
  if (!svg) {
    return (
      <div className={`flex items-center justify-center text-acid/30 font-display font-black text-6xl ${className}`}>
        {name.replace(/^Razer /, '')[0]}
      </div>
    );
  }
  return (
    <div
      className={`flex items-center justify-center [&>svg]:w-full [&>svg]:h-full ${className}`}
      style={{ color: 'rgba(0, 255, 65, 0.35)' }}
      dangerouslySetInnerHTML={{ __html: svg }}
    />
  );
};

const DashboardView = ({
  devices,
  error,
  onDeviceClick,
  setupProblems,
  onOpenSystem,
}: {
  devices: Device[] | null;
  error: string | null;
  onDeviceClick: (type: ViewType) => void;
  setupProblems: number;
  onOpenSystem: () => void;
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

  return (
    <div className="space-y-8 p-8">
      <div className="flex justify-between items-end">
        <div>
          <h1 className="text-4xl font-display font-bold tracking-tight">DASHBOARD</h1>
          <p className="text-white/40 text-sm mt-1">Manage your connected hardware ecosystem</p>
        </div>
      </div>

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
        <GlassCard className="lg:col-span-2">
          <div className="flex justify-between items-center mb-6">
            <h3 className="font-display font-bold uppercase tracking-widest text-sm">System Performance</h3>
            <Activity size={16} className="text-acid" />
          </div>
          <div className="grid grid-cols-2 md:grid-cols-4 gap-8">
            {[
              { label: 'CPU Temp', value: '42°C', sub: 'Last 1h avg: 81°' },
              { label: 'GPU Temp', value: '39°C', sub: 'Last 1h avg: 75°' },
              { label: 'Fan Speed', value: '3900', sub: 'RPM (Manual)' },
              { label: 'Power Mode', value: 'Boost', sub: 'Plugged In' },
            ].map((stat, i) => (
              <div key={i} className="space-y-1">
                <div className="text-[10px] font-bold text-white/40 uppercase tracking-widest">{stat.label}</div>
                <div className="text-2xl font-display font-bold text-acid">{stat.value}</div>
                <div className="text-[10px] text-white/20 font-medium">{stat.sub}</div>
              </div>
            ))}
          </div>
        </GlassCard>
        <GlassCard>
          <div className="flex justify-between items-center mb-6">
            <h3 className="font-display font-bold uppercase tracking-widest text-sm">Active Profile</h3>
            <Layers size={16} className="text-acid" />
          </div>
          <div className="space-y-4">
            <div className="p-4 rounded-lg bg-white/5 border border-white/5 flex items-center gap-4">
              <div className="w-10 h-10 rounded bg-acid/20 flex items-center justify-center text-acid">
                <Gamepad2 size={20} />
              </div>
              <div>
                <div className="text-xs font-bold">CYBERPUNK 2077</div>
                <div className="text-[10px] text-white/40 uppercase tracking-widest">Gaming Preset v2.4</div>
              </div>
            </div>
            <button className="w-full py-3 rounded-lg bg-acid text-charcoal font-bold text-xs uppercase tracking-widest hover:brightness-110 transition-all">
              Switch Profile
            </button>
          </div>
        </GlassCard>
      </div>
    </div>
  );
};

const AudioView = () => (
  <div className="p-8 space-y-8">
    <div className="flex justify-between items-end">
      <div>
        <h1 className="text-4xl font-display font-bold tracking-tight">AUDIO</h1>
        <p className="text-white/40 text-sm mt-1">Mixer and enhancement controls</p>
      </div>
    </div>

    <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
      <GlassCard className="lg:col-span-2 space-y-8">
        <div className="flex justify-between items-center">
          <h3 className="text-xs font-bold uppercase tracking-widest text-white/60">Mixer</h3>
          <Volume2 size={16} className="text-acid" />
        </div>
        <div className="space-y-6">
          {[
            { label: 'Master Volume', value: 80 },
            { label: 'Game', value: 100 },
            { label: 'Chat', value: 60 },
            { label: 'System', value: 40 },
          ].map((v, i) => (
            <AcidSlider key={i} label={v.label} value={v.value} onChange={() => {}} />
          ))}
        </div>
      </GlassCard>
      <GlassCard className="space-y-8">
        <div className="flex justify-between items-center">
          <h3 className="text-xs font-bold uppercase tracking-widest text-white/60">Enhancements</h3>
          <Zap size={16} className="text-acid" />
        </div>
        <div className="space-y-4">
          {[
            'THX Spatial Audio',
            'Bass Boost',
            'Sound Normalization',
            'Voice Clarity',
          ].map((e, i) => (
            <div key={i} className="flex justify-between items-center p-4 rounded-lg bg-surface border border-border">
              <span className="text-xs font-bold">{e}</span>
              <NeonToggle active={i < 2} onClick={() => {}} />
            </div>
          ))}
        </div>
      </GlassCard>
    </div>
  </div>
);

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
          <p className="text-white/40 text-sm mt-1">Checks that this computer is set up for RazerCtrl</p>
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
    </div>
  );
};

const ProfilesView = () => (
  <div className="p-8 space-y-8">
    <div className="flex justify-between items-end">
      <div>
        <h1 className="text-4xl font-display font-bold tracking-tight">PROFILES</h1>
        <p className="text-white/40 text-sm mt-1">Link games and manage device assignments</p>
      </div>
      <button className="px-6 py-2 rounded-lg bg-acid text-charcoal font-bold text-xs uppercase tracking-widest hover:brightness-110 transition-all flex items-center gap-2">
        <Plus size={16} />
        Add New Profile
      </button>
    </div>

    <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
      {[
        { name: 'Cyberpunk 2077', developer: 'CD PROJEKT RED', image: 'https://picsum.photos/seed/cp2077/800/400', active: true },
        { name: 'Valorant', developer: 'Riot Games', image: 'https://picsum.photos/seed/valorant/800/400', active: false },
        { name: 'Elden Ring', developer: 'FromSoftware', image: 'https://picsum.photos/seed/elden/800/400', active: false },
        { name: 'Starfield', developer: 'Bethesda', image: 'https://picsum.photos/seed/starfield/800/400', active: false },
      ].map((game, i) => (
        <GlassCard key={i} className="overflow-hidden p-0 group">
          <div className="h-48 relative overflow-hidden">
            <img src={game.image} className="w-full h-full object-cover group-hover:scale-105 transition-transform duration-700" referrerPolicy="no-referrer" />
            <div className="absolute inset-0 bg-gradient-to-t from-charcoal via-charcoal/20 to-transparent" />
            {game.active && (
              <div className="absolute top-4 right-4 px-3 py-1 rounded bg-acid text-charcoal text-[10px] font-bold uppercase tracking-widest shadow-neon">
                Active
              </div>
            )}
          </div>
          <div className="p-6 flex justify-between items-center">
            <div>
              <h3 className="text-xl font-display font-bold tracking-wide">{game.name}</h3>
              <p className="text-xs text-white/40 uppercase tracking-widest font-medium">{game.developer}</p>
            </div>
            <div className="flex gap-2">
              <button className="p-2 rounded-lg bg-white/5 border border-white/5 text-white/40 hover:text-acid hover:border-acid/30 transition-all">
                <Settings size={16} />
              </button>
              <button className="px-4 py-2 rounded-lg bg-surface border border-border text-[10px] font-bold uppercase tracking-widest hover:border-acid/50 transition-colors">Assign Devices</button>
            </div>
          </div>
        </GlassCard>
      ))}
    </div>
  </div>
);

const MacroView = () => (
  <div className="p-8 h-full flex flex-col gap-8">
    <div className="flex justify-between items-end shrink-0">
      <div>
        <h1 className="text-4xl font-display font-bold tracking-tight">MACRO EDITOR</h1>
        <p className="text-white/40 text-sm mt-1">Create complex automation sequences</p>
      </div>
      <div className="flex gap-4">
        <button className="px-6 py-2 rounded-lg bg-red-500/10 border border-red-500/30 text-red-500 font-bold text-xs uppercase tracking-widest hover:bg-red-500/20 transition-all flex items-center gap-2">
          <Activity size={16} />
          Record
        </button>
        <button className="px-6 py-2 rounded-lg bg-acid text-charcoal font-bold text-xs uppercase tracking-widest hover:brightness-110 transition-all flex items-center gap-2">
          <Plus size={16} />
          New Macro
        </button>
      </div>
    </div>

    <div className="flex-1 flex gap-6 overflow-hidden">
      <div className="w-72 flex flex-col gap-4">
        <div className="relative">
          <input 
            type="text" 
            placeholder="Search macros..." 
            className="w-full bg-surface border border-border rounded-lg px-10 py-3 text-xs font-medium outline-none focus:border-acid/50 transition-colors"
          />
          <Settings size={14} className="absolute left-4 top-1/2 -translate-y-1/2 text-white/20" />
        </div>
        <div className="flex-1 overflow-y-auto custom-scrollbar space-y-2">
          {['Fast Buy CS2', 'Burst Fire', 'Auto Loot', 'Emote Spam', 'Dodge Roll'].map((m, i) => (
            <div key={i} className={`p-4 rounded-lg border transition-all cursor-pointer ${i === 0 ? 'bg-acid/10 border-acid/30 text-acid' : 'bg-surface border-border text-white/40 hover:border-white/20'}`}>
              <div className="text-xs font-bold">{m}</div>
              <div className="text-[10px] uppercase tracking-widest mt-1 opacity-60">12 Actions â€¢ 450ms</div>
            </div>
          ))}
        </div>
      </div>

      <GlassCard className="flex-1 flex flex-col p-0 overflow-hidden">
        <div className="p-6 border-b border-white/5 flex justify-between items-center bg-white/2">
          <h3 className="text-xs font-bold uppercase tracking-widest text-white/60">Timeline: Fast Buy CS2</h3>
          <div className="flex gap-4">
            <div className="flex items-center gap-2 text-[10px] font-bold text-white/20 uppercase tracking-widest">
              <Layers size={12} />
              Loop: Off
            </div>
            <div className="flex items-center gap-2 text-[10px] font-bold text-white/20 uppercase tracking-widest">
              <Zap size={12} />
              Delay: Recorded
            </div>
          </div>
        </div>
        <div className="flex-1 p-8 overflow-x-auto custom-scrollbar flex items-center gap-4 bg-[repeating-linear-gradient(90deg,transparent,transparent_40px,rgba(255,255,255,0.02)_40px,rgba(255,255,255,0.02)_41px)]">
          {[
            { key: 'B', type: 'Down', delay: '0ms' },
            { key: 'B', type: 'Up', delay: '12ms' },
            { key: 'Wait', type: 'Delay', delay: '50ms' },
            { key: '4', type: 'Down', delay: '62ms' },
            { key: '4', type: 'Up', delay: '74ms' },
            { key: 'Wait', type: 'Delay', delay: '50ms' },
            { key: '2', type: 'Down', delay: '124ms' },
            { key: '2', type: 'Up', delay: '136ms' },
          ].map((action, i) => (
            <motion.div 
              initial={{ opacity: 0, scale: 0.8 }}
              animate={{ opacity: 1, scale: 1 }}
              transition={{ delay: i * 0.05 }}
              key={i} 
              className={`shrink-0 w-24 p-4 rounded-lg border flex flex-col items-center gap-2 ${action.type === 'Delay' ? 'bg-surface border-border border-dashed opacity-40' : 'bg-acid/5 border-acid/20'}`}
            >
              <div className={`text-lg font-display font-bold ${action.type === 'Delay' ? 'text-white/20' : 'text-acid'}`}>{action.key}</div>
              <div className="text-[8px] font-bold uppercase tracking-widest text-white/40">{action.type}</div>
              <div className="text-[10px] font-mono text-white/20">{action.delay}</div>
            </motion.div>
          ))}
          <button className="shrink-0 w-12 h-12 rounded-full border-2 border-dashed border-white/10 flex items-center justify-center text-white/20 hover:text-acid hover:border-acid/30 transition-all">
            <Plus size={20} />
          </button>
        </div>
        <div className="p-6 border-t border-white/5 bg-white/2 flex justify-end gap-4">
          <button className="px-6 py-2 rounded-lg bg-surface border border-border text-xs font-bold uppercase tracking-widest hover:border-white/20 transition-colors">Cancel</button>
          <button className="px-8 py-2 rounded-lg bg-acid text-charcoal font-bold text-xs uppercase tracking-widest hover:brightness-110 transition-all">Save Macro</button>
        </div>
      </GlassCard>
    </div>
  </div>
);

// --- Studio Types & Data ---
type BlendMode = 'Normal' | 'Add' | 'Screen' | 'Multiply';
type Direction = 'Left' | 'Right' | 'Up' | 'Down' | 'Center';

type Layer = {
  id: string;
  name: string;
  effect: string;
  colorA: string;
  colorB: string;
  visible: boolean;
  locked: boolean;
  opacity: number;
  blend: BlendMode;
  intensity: number;
  speed: number;
  direction: Direction;
};

type Preset = {
  id: string;
  name: string;
  subtitle: string;
  active?: boolean;
};

const initialLayers: Layer[] = [
  {
    id: 'layer-1',
    name: 'Wave Effect',
    effect: 'Wave',
    colorA: '#18ff6d',
    colorB: '#00d7ff',
    visible: true,
    locked: false,
    opacity: 100,
    blend: 'Add',
    intensity: 74,
    speed: 62,
    direction: 'Right',
  },
  {
    id: 'layer-2',
    name: 'Reactive Layer',
    effect: 'Reactive',
    colorA: '#18ff6d',
    colorB: '#7c3aed',
    visible: true,
    locked: false,
    opacity: 72,
    blend: 'Screen',
    intensity: 44,
    speed: 31,
    direction: 'Center',
  },
  {
    id: 'layer-3',
    name: 'Static Base',
    effect: 'Static',
    colorA: '#1f2937',
    colorB: '#111827',
    visible: true,
    locked: false,
    opacity: 100,
    blend: 'Normal',
    intensity: 20,
    speed: 0,
    direction: 'Center',
  },
  {
    id: 'layer-4',
    name: 'Starlight Accents',
    effect: 'Starlight',
    colorA: '#f59e0b',
    colorB: '#ec4899',
    visible: false,
    locked: false,
    opacity: 55,
    blend: 'Add',
    intensity: 66,
    speed: 18,
    direction: 'Up',
  },
];

const initialPresets: Preset[] = [
  { id: 'p1', name: 'Forest Pulse', subtitle: 'Wave + reactive stack', active: true },
  { id: 'p2', name: 'Night Raid', subtitle: 'Low glow tactical' },
  { id: 'p3', name: 'Spectrum Drift', subtitle: 'Rainbow movement' },
  { id: 'p4', name: 'Static Minimal', subtitle: 'No animation' },
];

const blendStyles: Record<BlendMode, string> = {
  Normal: 'bg-zinc-800/80 text-zinc-200 border-zinc-700',
  Add: 'bg-emerald-500/15 text-emerald-300 border-emerald-500/30',
  Screen: 'bg-cyan-500/15 text-cyan-300 border-cyan-500/30',
  Multiply: 'bg-fuchsia-500/15 text-fuchsia-300 border-fuchsia-500/30',
};

// Studio's effect names and the OpenRazer effect each one sends.
const STUDIO_EFFECTS: Record<string, string> = {
  Static: 'static',
  Wave: 'wave',
  Spectrum: 'spectrum',
  Breathing: 'breath',
  Reactive: 'reactive',
  Starlight: 'starlight',
  Ripple: 'ripple',
};

const effectSwatches = [
  { name: 'Static', icon: Palette },
  { name: 'Wave', icon: Waves },
  { name: 'Spectrum', icon: Layers3 },
  { name: 'Breathing', icon: Flame },
  { name: 'Reactive', icon: Zap },
  { name: 'Starlight', icon: Sparkles },
  { name: 'Ripple', icon: SplitSquareHorizontal },
];

function SectionTitle({ title, right }: { title: string; right?: React.ReactNode }) {
  return (
    <div className="flex items-center justify-between gap-3">
      <h3 className="text-[11px] font-semibold uppercase tracking-[0.25em] text-zinc-400">{title}</h3>
      {right}
    </div>
  );
}

function StudioSlider({
  label,
  value,
  onChange,
  min = 0,
  max = 100,
  suffix = '',
}: {
  label: string;
  value: number;
  onChange: (value: number) => void;
  min?: number;
  max?: number;
  suffix?: string;
}) {
  return (
    <div className="space-y-2">
      <div className="flex items-center justify-between text-xs text-zinc-400">
        <span>{label}</span>
        <span className="font-medium text-zinc-200">{value}{suffix}</span>
      </div>
      <input
        type="range"
        min={min}
        max={max}
        value={value}
        onChange={(e) => onChange(Number(e.target.value))}
        className="h-2 w-full appearance-none rounded-full bg-zinc-800 accent-emerald-400"
      />
    </div>
  );
}

function PillButton({
  active,
  children,
  onClick,
  tone = 'neutral',
}: {
  active: boolean;
  children: React.ReactNode;
  onClick: () => void;
  tone?: 'neutral' | 'green';
}) {
  return (
    <button
      onClick={onClick}
      className={`rounded-full border px-4 py-2 text-xs font-semibold transition ${
        active
          ? tone === 'green'
            ? 'border-emerald-400/50 bg-emerald-400/10 text-emerald-300 shadow-[0_0_0_1px_rgba(52,211,153,0.12)]'
            : 'border-zinc-500 bg-zinc-800 text-white'
          : 'border-zinc-800 bg-zinc-900/60 text-zinc-400 hover:border-zinc-700 hover:text-zinc-200'
      }`}
    >
      {children}
    </button>
  );
}

function IconCircle({ icon: Icon, active = false }: { icon: React.ComponentType<{ className?: string }>; active?: boolean }) {
  return (
    <div
      className={`flex h-8 w-8 items-center justify-center rounded-lg border ${
        active ? 'border-emerald-400/40 bg-emerald-400/10 text-emerald-300' : 'border-zinc-800 bg-zinc-900 text-zinc-400'
      }`}
    >
      <Icon className="h-4 w-4" />
    </div>
  );
}

const StudioView = ({ devices }: { devices: Device[] | null }) => {
  const [layers, setLayers] = useState<Layer[]>(initialLayers);
  const [selectedLayerId, setSelectedLayerId] = useState(initialLayers[0].id);
  const [presets, setPresets] = useState<Preset[]>(initialPresets);
  const [liveSync, setLiveSync] = useState(true);
  const [timeline, setTimeline] = useState(62);
  const [advancedMode, setAdvancedMode] = useState(false);

  // Where the selected layer is shown: a connected device with lighting, and one of its zones.
  const lightingDevices = useMemo(
    () => (devices ?? []).filter((d) => d.capabilities.has_lighting && d.capabilities.zones.length > 0),
    [devices],
  );
  const [targetId, setTargetId] = useState<string | null>(null);
  const [targetZone, setTargetZone] = useState('matrix');
  const target = lightingDevices.find((d) => d.id === targetId) ?? lightingDevices[0] ?? null;
  const zones = target?.capabilities.zones ?? [];
  const zone = zones.includes(targetZone) ? targetZone : zones[0] ?? 'matrix';
  const supported = target ? zoneEffects(target.capabilities, zone) : [];
  const canShow = (studioEffect: string) => supported.includes(STUDIO_EFFECTS[studioEffect] ?? '');
  const targetLabel = target
    ? zone === 'matrix'
      ? target.name
      : `${target.name} (${ZONE_LABELS[zone] ?? zone})`
    : null;
  const [targetState, setTargetState] = useState<DeviceState | null>(null);
  const [status, setStatus] = useState<{ kind: 'ok' | 'info' | 'error'; text: string } | null>(null);
  // Opening Studio mustn't change your lighting: only send once you change something here.
  const touched = useRef(false);
  const touch = () => {
    touched.current = true;
  };
  const sendSeq = useRef(0);

  const selectedLayer = useMemo(
    () => layers.find((l) => l.id === selectedLayerId) ?? layers[0],
    [layers, selectedLayerId]
  );

  // Send the selected layer to the device. A device shows one effect at a time.
  const supportedKey = supported.join(',');
  useEffect(() => {
    if (!liveSync || !target) return;
    const effect = STUDIO_EFFECTS[selectedLayer.effect];
    if (!effect || !supported.includes(effect)) {
      // Nothing is sent, so say so straight away, even before you change anything.
      setStatus({
        kind: 'info',
        text: `${targetLabel} can't show ${selectedLayer.effect}, so it isn't sent. It can show ${supported
          .map((e) => EFFECT_LABELS[e] ?? e)
          .join(', ')}.`,
      });
      return;
    }
    if (!touched.current) {
      setStatus(null);
      return;
    }
    const seq = ++sendSeq.current;
    const timer = setTimeout(() => {
      api
        .setLighting({
          serial: target.id,
          zone,
          effect,
          colour_hex: selectedLayer.colorA,
          speed: Math.min(3, Math.floor(selectedLayer.speed / 34) + 1), // 0-100 -> 1-3
          direction: selectedLayer.direction.toLowerCase(),
        })
        .then(() => seq === sendSeq.current && setStatus({ kind: 'ok', text: `${targetLabel} is showing ${selectedLayer.effect}.` }))
        .catch(
          (e) =>
            seq === sendSeq.current &&
            setStatus({ kind: 'error', text: e instanceof Error ? e.message : String(e) }),
        );
    }, 250);
    return () => clearTimeout(timer);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [selectedLayer, target?.id, zone, liveSync, supportedKey]);

  // Firmware and battery for the inspector.
  useEffect(() => {
    setTargetState(null);
    if (!target) return;
    let cancelled = false;
    api
      .getDeviceState(target.id)
      .then((state) => !cancelled && setTargetState(state))
      .catch(() => {});
    return () => {
      cancelled = true;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [target?.id]);

  const updateLayer = (id: string, patch: Partial<Layer>) => {
    touch();
    setLayers((prev) => prev.map((layer) => (layer.id === id ? { ...layer, ...patch } : layer)));
  };

  const moveLayer = (index: number, direction: -1 | 1) => {
    setLayers((prev) => {
      const next = [...prev];
      const target = index + direction;
      if (target < 0 || target >= next.length) return prev;
      [next[index], next[target]] = [next[target], next[index]];
      return next;
    });
  };

  const duplicateLayer = (layer: Layer) => {
    touch();
    const copy: Layer = { ...layer, id: `${layer.id}-copy-${Date.now()}`, name: `${layer.name} Copy` };
    setLayers((prev) => [copy, ...prev]);
    setSelectedLayerId(copy.id);
  };

  const deleteLayer = (id: string) => {
    touch();
    setLayers((prev) => prev.filter((l) => l.id !== id));
    if (selectedLayerId === id) {
      const fallback = layers.find((l) => l.id !== id)?.id;
      if (fallback) setSelectedLayerId(fallback);
    }
  };

  const addLayer = (effect: string) => {
    touch();
    const newLayer: Layer = {
      id: `layer-${Date.now()}`,
      name: `New ${effect} Layer`,
      effect,
      colorA: '#18ff6d',
      colorB: '#00d7ff',
      visible: true,
      locked: false,
      opacity: 100,
      blend: 'Normal',
      intensity: 50,
      speed: 50,
      direction: 'Center',
    };
    setLayers((prev) => [newLayer, ...prev]);
    setSelectedLayerId(newLayer.id);
  };

  const loadPreset = (preset: Preset) => {
    touch();
    // In a real app, this would fetch the layer stack for the preset
    // For now, we'll just simulate it by resetting to initial layers or a variation
    setLayers(initialLayers.map(l => ({ ...l, id: `${l.id}-${Date.now()}` })));
    setPresets(prev => prev.map(p => ({ ...p, active: p.id === preset.id })));
  };

  const savePreset = () => {
    const name = `Preset ${presets.length + 1}`;
    const newPreset = { id: `p${Date.now()}`, name, subtitle: `${layers.length} layer stack`, active: true };
    setPresets((prev) => [newPreset, ...prev.map(p => ({ ...p, active: false }))]);
  };

  return (
    <div className="h-full flex flex-col overflow-hidden">
      <div className="h-16 border-b border-white/5 bg-[#111215]/90 px-8 py-4 backdrop-blur flex items-center justify-between shrink-0">
        <div className="flex items-center gap-8">
          <div>
            <div className="text-[11px] uppercase tracking-[0.25em] text-zinc-500">Chroma Studio</div>
            <h1 className="mt-1 text-xl font-semibold tracking-tight">Lighting Editor</h1>
          </div>
          <div className="flex gap-2">
            <PillButton
              active={liveSync}
              onClick={() => {
                touch();
                setLiveSync((v) => !v);
              }}
              tone="green"
            >
              {liveSync ? 'Live Sync On' : 'Live Sync Off'}
            </PillButton>
            <PillButton active={advancedMode} onClick={() => setAdvancedMode((v) => !v)}>
              Advanced Mode
            </PillButton>
          </div>
        </div>
        <div className="flex gap-4">
          <button className="inline-flex items-center gap-2 rounded-xl border border-white/10 bg-white/5 px-4 py-2 text-sm font-semibold text-zinc-200 hover:bg-white/10 transition-colors">
            <Save className="h-4 w-4" /> Save
          </button>
        </div>
      </div>

      <div className="flex-1 grid grid-cols-[300px_minmax(0,1fr)_340px] overflow-hidden">
        {/* Left Panel: Presets & Timeline */}
        <div className="border-r border-white/5 bg-[#0e0f12] p-5 overflow-y-auto custom-scrollbar space-y-6">
          <SectionTitle
            title="Presets"
            right={
              <button onClick={savePreset} className="inline-flex items-center gap-1 rounded-lg border border-emerald-400/30 bg-emerald-400/10 px-3 py-1.5 text-xs font-semibold text-emerald-300">
                <Plus className="h-3.5 w-3.5" /> New
              </button>
            }
          />

          <div className="space-y-2">
            {presets.map((preset) => (
              <button
                key={preset.id}
                onClick={() => loadPreset(preset)}
                className={`w-full rounded-2xl border p-4 text-left transition ${
                  preset.active ? 'border-emerald-400/30 bg-emerald-400/10 shadow-[0_0_0_1px_rgba(16,185,129,0.08)]' : 'border-white/6 bg-white/[0.03] hover:bg-white/[0.05]'
                }`}
              >
                <div className="flex items-center justify-between gap-2">
                  <div className="font-semibold text-zinc-100">{preset.name}</div>
                  {preset.active && <span className="rounded-full bg-emerald-400 px-2 py-0.5 text-[10px] font-bold tracking-wide text-black">ACTIVE</span>}
                </div>
                <div className="mt-1 text-xs text-zinc-500">{preset.subtitle}</div>
              </button>
            ))}
          </div>

          <div className="rounded-2xl border border-white/6 bg-white/[0.03] p-4">
            <SectionTitle title="Timeline" />
            <div className="mt-4 space-y-3">
              <div className="flex items-center justify-between text-xs text-zinc-500">
                <span>Loop</span>
                <span>{advancedMode ? 'Ping-pong' : 'Repeat'}</span>
              </div>
              <input
                type="range"
                min={0}
                max={100}
                value={timeline}
                onChange={(e) => setTimeline(Number(e.target.value))}
                className="h-2 w-full appearance-none rounded-full bg-zinc-800 accent-emerald-400"
              />
              <div className="flex items-center justify-between text-xs text-zinc-500">
                <span>0ms</span>
                <span>{timeline}ms</span>
                <span>100%</span>
              </div>
            </div>
          </div>

          <div className="rounded-2xl border border-white/6 bg-white/[0.03] p-4">
            <SectionTitle title="Output device" />
            {lightingDevices.length === 0 ? (
              <p className="mt-3 text-xs leading-relaxed text-zinc-500">
                {devices === null ? 'Looking for devices…' : 'No connected device has lighting the app can change.'}
              </p>
            ) : (
              <div className="mt-3 space-y-2">
                {lightingDevices.map((d) => {
                  const active = target?.id === d.id;
                  return (
                    <button
                      key={d.id}
                      onClick={() => {
                        touch();
                        setTargetId(d.id);
                      }}
                      className={`w-full rounded-xl border px-3 py-2 text-left transition ${
                        active ? 'border-emerald-400/40 bg-emerald-400/10' : 'border-white/6 bg-white/[0.03] hover:bg-white/[0.05]'
                      }`}
                    >
                      <div className={`truncate text-xs font-semibold ${active ? 'text-emerald-300' : 'text-zinc-200'}`}>{d.name}</div>
                      <div className="mt-0.5 text-[10px] uppercase tracking-wider text-zinc-500">{d.type}</div>
                    </button>
                  );
                })}
                {zones.length > 1 && (
                  <div className="pt-2">
                    <div className="mb-2 text-[10px] font-bold uppercase tracking-widest text-zinc-500">Zone</div>
                    <div className="flex flex-wrap gap-2">
                      {zones.map((z) => (
                        <button
                          key={z}
                          onClick={() => {
                            touch();
                            setTargetZone(z);
                          }}
                          className={`rounded-full border px-3 py-1.5 text-[10px] font-bold uppercase tracking-widest transition ${
                            zone === z
                              ? 'border-emerald-400/40 bg-emerald-400/10 text-emerald-300'
                              : 'border-white/6 bg-white/[0.03] text-zinc-400 hover:text-zinc-200'
                          }`}
                        >
                          {ZONE_LABELS[z] ?? z}
                        </button>
                      ))}
                    </div>
                  </div>
                )}
              </div>
            )}
          </div>
        </div>

        {/* Center Panel: Layers & Canvas */}
        <div className="overflow-y-auto bg-[#0c0d10] p-5 custom-scrollbar">
          <div className="grid grid-cols-1 gap-5 xl:grid-cols-[320px_minmax(0,1fr)]">
            <div className="space-y-4">
              <div className="rounded-3xl border border-white/6 bg-white/[0.03] p-4">
                <SectionTitle
                  title="Layers"
                  right={<span className="text-xs text-zinc-500">Drag, hide, lock</span>}
                />
                <div className="mt-4 space-y-2">
                  {layers.map((layer, index) => {
                    const active = layer.id === selectedLayerId;
                    return (
                      <motion.div
                        key={layer.id}
                        layout
                        className={`rounded-2xl border p-3 transition ${
                          active ? 'border-emerald-400/30 bg-emerald-400/10' : 'border-white/6 bg-[#111216] hover:bg-white/[0.04]'
                        }`}
                      >
                        <div className="flex items-start gap-2">
                          <button className="mt-1 cursor-grab text-zinc-600 hover:text-zinc-300">
                            <GripVertical className="h-4 w-4" />
                          </button>
                          <button
                            onClick={() => {
                              touch();
                              setSelectedLayerId(layer.id);
                            }}
                            className="min-w-0 flex-1 text-left"
                          >
                            <div className="flex items-center gap-2">
                              <span className="h-2.5 w-2.5 rounded-full" style={{ backgroundColor: layer.colorA }} />
                              <div className="truncate text-sm font-semibold text-zinc-100">{layer.name}</div>
                            </div>
                            <div className="mt-1 text-[10px] text-zinc-500 uppercase tracking-wider">
                              {layer.effect} · {layer.blend}
                              {target && !canShow(layer.effect) && <span className="text-amber-300"> · not on this device</span>}
                            </div>
                          </button>
                          <div className="flex items-center gap-1">
                            <button
                              onClick={() => updateLayer(layer.id, { visible: !layer.visible })}
                              className="rounded-lg border border-white/6 bg-white/[0.03] p-2 text-zinc-400 hover:text-zinc-100"
                            >
                              {layer.visible ? <Eye className="h-4 w-4" /> : <EyeOff className="h-4 w-4" />}
                            </button>
                            <button
                              onClick={() => updateLayer(layer.id, { locked: !layer.locked })}
                              className={`rounded-lg border p-2 ${
                                layer.locked ? 'border-emerald-400/30 bg-emerald-400/10 text-emerald-300' : 'border-white/6 bg-white/[0.03] text-zinc-400 hover:text-zinc-100'
                              }`}
                            >
                              <Lock className="h-4 w-4" />
                            </button>
                          </div>
                        </div>

                        <div className="mt-3 flex items-center justify-between gap-2">
                          <div className={`inline-flex items-center gap-2 rounded-full border px-2 py-1 text-[9px] font-bold uppercase tracking-[0.2em] ${blendStyles[layer.blend]}`}>
                            {layer.blend}
                          </div>
                          <div className="flex items-center gap-1">
                            <button onClick={() => moveLayer(index, -1)} className="rounded-md border border-white/6 bg-white/[0.03] p-1.5 text-zinc-500 hover:text-zinc-100"><ChevronLeft className="h-3.5 w-3.5" /></button>
                            <button onClick={() => moveLayer(index, 1)} className="rounded-md border border-white/6 bg-white/[0.03] p-1.5 text-zinc-500 hover:text-zinc-100"><ChevronRight className="h-3.5 w-3.5" /></button>
                            <button onClick={() => duplicateLayer(layer)} className="rounded-md border border-white/6 bg-white/[0.03] p-1.5 text-zinc-500 hover:text-zinc-100"><Copy className="h-3.5 w-3.5" /></button>
                            <button onClick={() => deleteLayer(layer.id)} className="rounded-md border border-white/6 bg-white/[0.03] p-1.5 text-zinc-500 hover:text-red-300"><Trash2 className="h-3.5 w-3.5" /></button>
                          </div>
                        </div>
                      </motion.div>
                    );
                  })}
                </div>
              </div>

              <div className="rounded-3xl border border-white/6 bg-white/[0.03] p-4">
                <SectionTitle title="Add Effect" />
                <div className="mt-4 grid grid-cols-2 gap-2">
                  {effectSwatches.map(({ name, icon: Icon }) => {
                    const available = !target || canShow(name);
                    return (
                      <button
                        key={name}
                        onClick={() => addLayer(name)}
                        disabled={!available}
                        title={available ? undefined : `${targetLabel} can't show ${name}`}
                        className={`flex items-center gap-2 rounded-2xl border border-white/6 bg-[#111216] p-3 text-left transition ${
                          available ? 'hover:border-emerald-400/30 hover:bg-emerald-400/10' : 'cursor-not-allowed opacity-35'
                        }`}
                      >
                        <IconCircle icon={Icon} active={name === selectedLayer.effect} />
                        <div className="text-xs font-semibold text-zinc-100">{name}</div>
                      </button>
                    );
                  })}
                </div>
              </div>
            </div>

            <div className="space-y-5">
              <div className="rounded-3xl border border-white/6 bg-[#111216] p-5 shadow-[0_0_0_1px_rgba(255,255,255,0.02)]">
                <div className="flex flex-wrap items-center justify-between gap-3">
                  <div>
                    <div className="text-[11px] uppercase tracking-[0.25em] text-zinc-500">Selected layer</div>
                    <h3 className="mt-1 text-xl font-semibold">{selectedLayer.name}</h3>
                  </div>
                  <div className="flex flex-wrap items-center gap-2 text-xs text-zinc-400">
                    <span className="inline-flex items-center gap-1 rounded-full border border-white/6 bg-white/[0.03] px-3 py-1.5"><Link2 className="h-3.5 w-3.5" /> Target: {targetLabel ?? 'none'}</span>
                  </div>
                </div>
                {!liveSync ? (
                  <div className="mt-4 rounded-xl border border-white/6 bg-white/[0.03] px-4 py-2 text-xs text-zinc-400">
                    Live Sync is off: changes stay in the preview.
                  </div>
                ) : (
                  status && (
                    <div
                      className={`mt-4 rounded-xl border px-4 py-2 text-xs ${
                        status.kind === 'ok'
                          ? 'border-emerald-400/20 bg-emerald-400/5 text-emerald-300'
                          : status.kind === 'info'
                            ? 'border-amber-400/30 bg-amber-400/5 text-amber-200'
                            : 'border-red-500/30 bg-red-500/10 text-red-300'
                      }`}
                    >
                      {status.text}
                    </div>
                  )
                )}

                <div className="mt-5 grid grid-cols-1 gap-5 xl:grid-cols-[260px_minmax(0,1fr)]">
                  <div className="rounded-3xl border border-white/6 bg-black/20 p-4 space-y-5">
                    <SectionTitle title="Effect controls" />
                    <StudioSlider label="Opacity" value={selectedLayer.opacity} onChange={(v) => updateLayer(selectedLayer.id, { opacity: v })} />
                    <StudioSlider label="Intensity" value={selectedLayer.intensity} onChange={(v) => updateLayer(selectedLayer.id, { intensity: v })} />
                    <StudioSlider label="Speed" value={selectedLayer.speed} onChange={(v) => updateLayer(selectedLayer.id, { speed: v })} />

                    <div className="space-y-2">
                      <div className="text-[10px] uppercase tracking-widest text-zinc-500 font-bold">Blend mode</div>
                      <div className="grid grid-cols-2 gap-2">
                        {(['Normal', 'Add', 'Screen', 'Multiply'] as BlendMode[]).map((blend) => (
                          <button
                            key={blend}
                            onClick={() => updateLayer(selectedLayer.id, { blend })}
                            className={`rounded-xl border px-3 py-2 text-[10px] font-bold uppercase tracking-widest transition ${
                              selectedLayer.blend === blend
                                ? 'border-emerald-400/40 bg-emerald-400/10 text-emerald-300'
                                : 'border-white/6 bg-white/[0.03] text-zinc-400 hover:text-zinc-100'
                            }`}
                          >
                            {blend}
                          </button>
                        ))}
                      </div>
                    </div>

                    <div className="space-y-2">
                      <div className="text-[10px] uppercase tracking-widest text-zinc-500 font-bold">Direction</div>
                      <div className="grid grid-cols-3 gap-2">
                        {(['Left', 'Center', 'Right', 'Up', 'Down'] as Direction[]).map((dir) => (
                          <button
                            key={dir}
                            onClick={() => updateLayer(selectedLayer.id, { direction: dir })}
                            className={`rounded-xl border px-3 py-2 text-[10px] font-bold uppercase tracking-widest transition ${
                              selectedLayer.direction === dir
                                ? 'border-emerald-400/40 bg-emerald-400/10 text-emerald-300'
                                : 'border-white/6 bg-white/[0.03] text-zinc-400 hover:text-zinc-100'
                            }`}
                          >
                            {dir}
                          </button>
                        ))}
                      </div>
                    </div>
                  </div>

                  <div className="rounded-3xl border border-white/6 bg-black/20 p-4">
                    <SectionTitle title="Device canvas" />
                    <div className="mt-4 flex min-h-[380px] items-center justify-center rounded-3xl border border-white/5 bg-[radial-gradient(circle_at_center,_rgba(34,197,94,0.05),_transparent_70%)] p-6">
                      <div className="relative w-full max-w-[600px] rounded-[28px] border border-white/6 bg-[#0f1014] p-5 shadow-2xl">
                        <div className="grid grid-cols-12 gap-3">
                          <div className="col-span-9 rounded-[24px] border border-white/5 bg-[#121319] p-4">
                            <div className="grid grid-cols-10 gap-1.5 relative overflow-hidden rounded-md">
                              {/* Simulated Lighting Preview */}
                              <div className="absolute inset-0 z-0 pointer-events-none overflow-hidden">
                                {layers.filter(l => l.visible).map((layer, i) => (
                                  <motion.div
                                    key={layer.id}
                                    initial={false}
                                    animate={{ 
                                      opacity: layer.opacity / 100,
                                      x: layer.direction === 'Left' ? -20 : layer.direction === 'Right' ? 20 : 0,
                                      y: layer.direction === 'Up' ? -20 : layer.direction === 'Down' ? 20 : 0,
                                      scale: 1 + (layer.intensity / 200)
                                    }}
                                    transition={{ duration: 2, repeat: Infinity, repeatType: "reverse", ease: "easeInOut" }}
                                    className="absolute inset-0"
                                    style={{ 
                                      background: `radial-gradient(circle at center, ${layer.colorA}, transparent)`,
                                      mixBlendMode: layer.blend === 'Add' ? 'screen' : layer.blend === 'Screen' ? 'lighten' : layer.blend === 'Multiply' ? 'multiply' : 'normal'
                                    }}
                                  />
                                ))}
                              </div>

                              {Array.from({ length: 40 }).map((_, i) => {
                                const highlighted = [2, 5, 14, 15, 16, 20, 23, 27, 34, 35].includes(i);
                                return (
                                  <div
                                    key={i}
                                    className={`aspect-square rounded-md border transition relative z-10 ${
                                      highlighted
                                        ? 'border-emerald-400/40 bg-emerald-400/10 shadow-[0_0_10px_rgba(52,211,153,0.2)]'
                                        : 'border-white/5 bg-black/20'
                                    }`}
                                  />
                                );
                              })}
                            </div>
                          </div>
                          <div className="col-span-3 flex flex-col gap-3">
                            <div className="flex-1 rounded-[24px] border border-white/5 bg-[#121319] p-4 flex items-center justify-center relative overflow-hidden">
                              <div className="absolute inset-0 z-0 pointer-events-none">
                                {layers.filter(l => l.visible).map((layer) => (
                                  <div 
                                    key={layer.id}
                                    className="absolute inset-0"
                                    style={{ 
                                      background: `radial-gradient(circle at center, ${layer.colorA}22, transparent)`,
                                      opacity: layer.opacity / 100
                                    }}
                                  />
                                ))}
                              </div>
                              <div className="h-24 w-12 rounded-[18px] border border-white/6 bg-gradient-to-b from-zinc-800 to-zinc-950 relative z-10" />
                            </div>
                          </div>
                        </div>
                      </div>
                    </div>
                  </div>
                </div>
              </div>
            </div>
          </div>
        </div>

        {/* Right Panel: Inspector */}
        <aside className="border-l border-white/5 bg-[#0e0f12] p-5 overflow-y-auto custom-scrollbar space-y-4">
          <SectionTitle title="Inspector" />
          <div className="rounded-3xl border border-white/6 bg-[#111216] p-4 space-y-4">
            {target ? (
              <>
                <div className="flex items-center gap-3">
                  <div className="h-12 w-12 shrink-0 rounded-2xl border border-white/6 bg-[radial-gradient(circle_at_top_left,rgba(16,185,129,0.35),rgba(255,255,255,0.03))]" />
                  <div className="min-w-0">
                    <div className="truncate text-sm font-semibold uppercase tracking-wide">{target.name}</div>
                    <div className="text-xs text-zinc-500">
                      {[target.type, target.firmware && `FW ${target.firmware}`].filter(Boolean).join(' · ')}
                    </div>
                  </div>
                </div>
                <div className="space-y-1">
                  <div className="text-[10px] font-bold uppercase tracking-widest text-zinc-500">
                    Effects{zone !== 'matrix' ? ` · ${ZONE_LABELS[zone] ?? zone}` : ''}
                  </div>
                  <div className="text-xs text-zinc-300">{supported.map((e) => EFFECT_LABELS[e] ?? e).join(', ')}</div>
                </div>
                {targetState?.battery != null && (
                  <div className="space-y-2">
                    <div className="flex justify-between text-[10px] font-bold uppercase tracking-widest text-zinc-500">
                      <span>Battery{targetState.charging ? ' · charging' : ''}</span>
                      <span className="text-emerald-300">{Math.round(targetState.battery)}%</span>
                    </div>
                    <div className="h-1.5 rounded-full bg-zinc-800">
                      <div className="h-full rounded-full bg-emerald-400" style={{ width: `${Math.round(targetState.battery)}%` }} />
                    </div>
                  </div>
                )}
              </>
            ) : (
              <div className="text-xs text-zinc-500">No device with lighting is connected.</div>
            )}
          </div>

          <div className="rounded-3xl border border-white/6 bg-[#111216] p-4">
            <SectionTitle title="How it applies" />
            <ul className="mt-3 space-y-3 text-[11px] text-zinc-400">
              <li className="flex gap-3"><span className="mt-1 h-1.5 w-1.5 shrink-0 rounded-full bg-emerald-400" />Your device shows one effect at a time: the selected layer's.</li>
              <li className="flex gap-3"><span className="mt-1 h-1.5 w-1.5 shrink-0 rounded-full bg-emerald-400" />The main colour, speed and direction are sent. Opacity, intensity, blend modes and the timeline only change the preview.</li>
              <li className="flex gap-3"><span className="mt-1 h-1.5 w-1.5 shrink-0 rounded-full bg-emerald-400" />Effects the device can't show are greyed out.</li>
            </ul>
          </div>
        </aside>
      </div>
    </div>
  );
};

const EFFECT_LABELS: Record<string, string> = {
  static: 'Static',
  spectrum: 'Spectrum',
  wave: 'Wave',
  breath: 'Breathing',
  breath_random: 'Breathing Random',
  reactive: 'Reactive',
  starlight: 'Starlight',
  starlight_random: 'Starlight Random',
  ripple: 'Ripple',
  none: 'Off',
};
const COLOR_EFFECTS = new Set(['static', 'breath', 'reactive', 'starlight', 'ripple']);
/** Effects a device supports in one lighting zone ("matrix" is its main LEDs). */
const zoneEffects = (caps: Device['capabilities'], zone: string) => caps.zone_effects?.[zone] ?? caps.effects;
const ZONE_LABELS: Record<string, string> = {
  matrix: 'All',
  logo: 'Logo',
  scroll: 'Scroll Wheel',
  backlight: 'Backlight',
  left: 'Left',
  right: 'Right',
};

const BINDINGS_PREFIX = 'razerctrl.bindings.';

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
 * here and by the evdev code the control sends on the backend; controls without a code stay local.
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
  const codes = useMemo<Record<string, string>>(
    () => Object.fromEntries((hotspots ?? []).filter((h) => h.code).map((h) => [h.id, h.code as string])),
    [hotspots],
  );
  const toCodes = (map: Record<string, string>) =>
    Object.fromEntries(
      Object.entries(map)
        .filter(([id, b]) => codes[id] && isBound(b))
        .map(([id, b]) => [codes[id], b]),
    );

  // Load the saved remap; when the backend has bindings they replace this browser's copy.
  useEffect(() => {
    setState(null);
    setError(null);
    if (!remapId) return;
    let cancelled = false;
    api
      .getRemap(remapId)
      .then((s) => {
        if (cancelled) return;
        setState(s);
        if (!Object.keys(s.bindings).length) return;
        replaceBindings((map) => {
          const next: Record<string, string> = Object.fromEntries(
            Object.entries(map).filter(([id]) => !codes[id]),
          );
          for (const id of Object.keys(codes)) {
            const binding = s.bindings[codes[id]];
            if (binding) next[id] = binding;
          }
          return next;
        });
      })
      .catch((e) => !cancelled && setError(errorText(e)));
    return () => {
      cancelled = true;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [remapId, codes]);

  // While Customize is open, follow changes made elsewhere (panic combo, unplugging).
  useEffect(() => {
    if (!remapId || !poll) return;
    const t = setInterval(() => {
      api.getRemap(remapId).then(setState, () => {});
    }, 3000);
    return () => clearInterval(t);
  }, [remapId, poll]);

  const save = (enabled: boolean, map: Record<string, string>) => {
    if (!remapId) return Promise.resolve();
    return api
      .putRemap(remapId, { enabled, bindings: toCodes(map) })
      .then((s) => {
        setState(s);
        setError(null);
      })
      .catch((e) => setError(errorText(e)));
  };
  const pushBindings = useDebounced((map: Record<string, string>) => {
    if (state) save(state.enabled, map);
  }, 350);
  const setEnabled = (enabled: boolean, map: Record<string, string>) => {
    setBusy(true);
    save(enabled, map).finally(() => setBusy(false));
  };
  return { state, error, busy, codes, pushBindings, setEnabled };
}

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
        Saved on this computer and kept after restarts.{' '}
        {controller
          ? 'Press View + Menu + Home together on a remapped controller to turn all remapping off. Rumble is off while it is remapped.'
          : 'Left Ctrl + Left Alt + Backspace on a remapped keyboard turns all remapping off.'}
      </p>
    </div>
  );
};

const DeviceView = ({
  type,
  devices,
  devicesError,
  onOpenStudio,
}: {
  type: string;
  devices: Device[] | null;
  devicesError: string | null;
  onOpenStudio: () => void;
}) => {
  const connected = useMemo(
    () => (devices ?? []).filter((d) => d.type.toLowerCase() === type.toLowerCase()),
    [devices, type],
  );
  const previews = useMemo(() => catalog.filter((d) => d.category.toLowerCase() === type.toLowerCase()), [type]);

  const [selectedIdx, setSelectedIdx] = useState(0);
  const live = connected.length ? connected[Math.min(selectedIdx, connected.length - 1)] : null;
  const catalogEntry = live
    ? (catalog.find((d) => d.id === live.catalog_id) ?? findCatalogEntry(live.name))
    : previews[Math.min(selectedIdx, Math.max(previews.length - 1, 0))];
  const caps = live?.capabilities;
  const hasPerformance = !!caps && (caps.has_dpi || caps.has_poll_rate);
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
  const [effect, setEffect] = useState<string | null>(null);
  const [color, setColor] = useState('#00ff41');
  const [zone, setZone] = useState('matrix');
  const [direction, setDirection] = useState<'left' | 'right'>('right');
  const [selectedHotspot, setSelectedHotspot] = useState<string | null>(null);
  const [remaps, setBinding, replaceBindings] = useDeviceBindings(catalogEntry?.id);
  const remapId = live?.capabilities.has_remap ? (live.remap_id ?? null) : null;
  const remap = useDeviceRemap(remapId, catalogEntry?.hotspots, replaceBindings, activeSubTab === 'Customize');
  const changeBinding = (id: string, binding: string) => {
    const next = { ...remaps };
    if (isBound(binding)) next[id] = binding;
    else delete next[id];
    setBinding(id, binding);
    remap.pushBindings(next);
  };
  const selectedSpot = catalogEntry?.hotspots.find((h) => h.id === selectedHotspot);
  const pickerNote = !selectedSpot || !remapId
    ? undefined
    : selectedSpot.id === 'left-click'
      ? "Left click can't be remapped, so a mistake can't leave you without a click."
      : !selectedSpot.code
        ? `The ${live?.name} handles this control itself, so it can't be remapped from here.`
        : remap.state?.not_applied[selectedSpot.code];

  const liveId = live?.id;

  useEffect(() => {
    setDeviceState(null);
    setLoadError(null);
    setNotice(null);
    setEffect(null);
    setZone('matrix');
    setPollingRate(null);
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
      })
      .catch((e) => !cancelled && setLoadError(e instanceof Error ? e.message : String(e)));
    return () => {
      cancelled = true;
    };
  }, [liveId]);

  // Devices without DPI/polling (e.g. keypads) open on the Lighting tab, and devices without
  // lighting either (e.g. controllers) open on Customize.
  const hasLighting = !!caps?.has_lighting;
  const isController = type.toLowerCase() === 'controller';
  useEffect(() => {
    if (live && !hasPerformance) {
      const first = hasLighting ? 'Lighting' : 'Customize';
      setActiveSubTab((tab) => (tab === 'Performance' || (tab === 'Lighting' && !hasLighting) ? first : tab));
    } else if (!live && isController) {
      setActiveSubTab('Customize');
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [liveId, hasPerformance, hasLighting, isController]);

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
  const stages = deviceState?.dpi_stages;
  const selectStage = (idx: number) => {
    if (!live || !stages) return;
    setDpi(stages.stages[idx][0]);
    setDeviceState((s) => (s && s.dpi_stages ? { ...s, dpi_stages: { ...s.dpi_stages, active: idx + 1 } } : s));
    run(`DPI stage ${idx + 1}`, () => api.setPerformance({ serial: live.id, dpi_stage: idx + 1 }));
  };
  const changePollRate = (rate: number) => {
    setPollingRate(rate);
    if (live) run(`${rate} Hz polling`, () => api.setPerformance({ serial: live.id, poll_rate: rate }));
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
    setEffect(name);
    run(EFFECT_LABELS[name] ?? name, () =>
      api.setLighting({
        serial: live.id,
        zone,
        effect: name,
        colour_hex: overrides.color ?? color,
        direction: overrides.direction ?? direction,
      }),
    );
  };
  const commitColor = useDebounced((value: string) => {
    if (effect && COLOR_EFFECTS.has(effect)) applyEffect(effect, { color: value });
  }, 200);
  const changeColor = (value: string) => {
    setColor(value);
    commitColor(value);
  };

  const noDeviceMessage = (
    <div className="glass-card p-6 space-y-3">
      <div className="text-xs font-bold uppercase tracking-widest">No {type.toLowerCase()} connected</div>
      <p className="text-[11px] text-white/40 leading-relaxed">
        {devicesError ??
          (isController
            ? "Connect an Xbox-style controller (USB or Bluetooth) to remap it. You're viewing a preview."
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
        {['Performance', 'Lighting', 'Customize'].map((tab) => (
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
                            <label className="text-[10px] uppercase tracking-widest text-white/40 font-bold">DPI Stages</label>
                            <div className="grid grid-cols-5 gap-2">
                              {stages.stages.map(([x], i) => {
                                const isActive = x === dpi;
                                return (
                                  <button
                                    key={i}
                                    onClick={() => selectStage(i)}
                                    title={`Switch to stage ${i + 1}`}
                                    className={`aspect-square rounded border flex flex-col items-center justify-center gap-1 transition-all ${isActive ? 'bg-acid/10 border-acid text-acid' : 'bg-surface border-border text-white/30 hover:border-white/20 hover:text-white/60'}`}
                                  >
                                    <span className="text-[8px] font-bold">S{i + 1}</span>
                                    <span className="text-[9px] font-mono">{x >= 10000 ? `${(x / 1000).toFixed(1)}k` : x}</span>
                                  </button>
                                );
                              })}
                            </div>
                          </div>
                        )}
                        <AcidSlider
                          label="Dots Per Inch (DPI)"
                          value={dpi}
                          min={100}
                          max={maxDpi}
                          step={50}
                          onChange={changeDpi}
                          displayValue={`${dpi.toLocaleString()} DPI`}
                        />
                      </div>
                    )}

                    {caps?.has_poll_rate && (
                      <div className="space-y-4 pt-8 border-t border-border">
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
                  unsupported('lighting')
                ) : (
                  <>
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
                              onClick={() => setZone(z)}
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
                      <div className="grid grid-cols-2 gap-3">
                        {zoneEffects(caps, zone).map((name) => (
                          <button
                            key={name}
                            onClick={() => applyEffect(name)}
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
                              className={`flex-1 py-2 rounded-lg border text-[10px] font-bold uppercase tracking-widest ${direction === d ? 'bg-acid/10 border-acid text-acid' : 'bg-surface border-border text-white/40'}`}
                            >
                              {d}
                            </button>
                          ))}
                        </div>
                      )}
                    </div>

                    <div className="pt-8 border-t border-border">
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
                              <span className="truncate">{formatButtonId(h.id)}</span>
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
        <div className="flex-1 relative flex flex-col bg-[radial-gradient(circle_at_center,_rgba(0,255,65,0.03)_0%,_transparent_70%)] overflow-hidden">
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
  const [isSidebarCollapsed, setIsSidebarCollapsed] = useState(false);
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
      {/* Window Controls (Mock) */}
      <div className="h-8 bg-surface border-b border-border flex items-center justify-between px-4 shrink-0">
        <div className="flex items-center gap-2">
          <div className="w-3 h-3 rounded-full bg-acid/20 flex items-center justify-center">
            <div className="w-1.5 h-1.5 rounded-full bg-acid" />
          </div>
          <span className="text-[10px] font-bold text-white/40 uppercase tracking-widest">NeonSuite Control v4.2</span>
        </div>
        <div className="flex items-center gap-4">
          <button className="text-white/20 hover:text-white transition-colors"><Bell size={14} /></button>
          <button className="text-white/20 hover:text-white transition-colors"><Settings size={14} /></button>
          <div className="w-px h-3 bg-border" />
          <div className="flex gap-2">
            <div className="w-3 h-3 rounded-full bg-white/5 border border-white/10" />
            <div className="w-3 h-3 rounded-full bg-white/5 border border-white/10" />
            <div className="w-3 h-3 rounded-full bg-white/5 border border-white/10" />
          </div>
        </div>
      </div>

      <div className="flex-1 flex overflow-hidden">
        {/* Sidebar */}
        <motion.aside
          animate={{ width: isSidebarCollapsed ? 80 : 260 }}
          className="bg-surface border-r border-border flex flex-col shrink-0 z-20"
        >
          <div className="p-6 flex items-center justify-between">
            {!isSidebarCollapsed && (
              <motion.div
                initial={{ opacity: 0 }}
                animate={{ opacity: 1 }}
                className="text-acid font-display font-black text-xl tracking-tighter italic"
              >
                NEON<span className="text-white">SUITE</span>
              </motion.div>
            )}
            <button
              onClick={() => setIsSidebarCollapsed(!isSidebarCollapsed)}
              className="p-2 rounded-lg hover:bg-white/5 text-white/40 hover:text-white transition-colors"
            >
              {isSidebarCollapsed ? <ChevronRight size={18} /> : <ChevronLeft size={18} />}
            </button>
          </div>

          <div className="flex-1 px-4 py-2 space-y-1 overflow-y-auto custom-scrollbar">
            <SidebarItem icon={LayoutDashboard} label="Dashboard" active={activeView === 'Dashboard'} onClick={() => setActiveView('Dashboard')} />
            <div className="pt-4 pb-2 px-4 text-[10px] font-bold text-white/20 uppercase tracking-[0.2em]">Hardware</div>
            <SidebarItem icon={MousePointer2} label="Mouse" badge={countOf('mouse')} active={activeView === 'Mouse'} onClick={() => setActiveView('Mouse')} />
            <SidebarItem icon={Keyboard} label="Keyboard" badge={countOf('keyboard')} active={activeView === 'Keyboard'} onClick={() => setActiveView('Keyboard')} />
            <SidebarItem icon={Gamepad2} label="Keypad" badge={countOf('keypad')} active={activeView === 'Keypad'} onClick={() => setActiveView('Keypad')} />
            <SidebarItem icon={Gamepad} label="Controller" badge={countOf('controller')} active={activeView === 'Controller'} onClick={() => setActiveView('Controller')} />
            <SidebarItem icon={Headphones} label="Audio" active={activeView === 'Audio'} onClick={() => setActiveView('Audio')} />
            <SidebarItem icon={Monitor} label="System" badge={setupProblems} alert active={activeView === 'System'} onClick={() => setActiveView('System')} />

            <div className="pt-4 pb-2 px-4 text-[10px] font-bold text-white/20 uppercase tracking-[0.2em]">Software</div>
            <SidebarItem icon={Layers} label="Profiles" active={activeView === 'Profiles'} onClick={() => setActiveView('Profiles')} />
            <SidebarItem icon={Palette} label="Studio" active={activeView === 'Studio'} onClick={() => setActiveView('Studio')} />
            <SidebarItem icon={Cpu} label="Macros" active={activeView === 'Macro'} onClick={() => setActiveView('Macro')} />
          </div>

          <div className="p-4 border-t border-border">
            <div className="flex items-center gap-3 p-3 rounded-xl bg-white/5 border border-white/5">
              <div className="w-10 h-10 rounded-lg bg-acid/20 flex items-center justify-center text-acid shrink-0">
                <User size={20} />
              </div>
              {!isSidebarCollapsed && (
                <motion.div initial={{ opacity: 0 }} animate={{ opacity: 1 }} className="overflow-hidden">
                  <div className="text-xs font-bold truncate">DEVIN MARCONI</div>
                  <div className="text-[10px] text-white/40 truncate">Pro Elite Member</div>
                </motion.div>
              )}
              {!isSidebarCollapsed && <Power size={14} className="ml-auto text-white/20 hover:text-red-500 cursor-pointer transition-colors" />}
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
                {activeView === 'Dashboard' ? (
                  <DashboardView
                    devices={devices}
                    error={devicesError}
                    onDeviceClick={(type) => setActiveView(type)}
                    setupProblems={setupProblems}
                    onOpenSystem={() => setActiveView('System')}
                  />
                ) : activeView === 'Profiles' ? (
                  <ProfilesView />
                ) : activeView === 'Studio' ? (
                  <StudioView devices={devices} />
                ) : activeView === 'Macro' ? (
                  <MacroView />
                ) : activeView === 'Audio' ? (
                  <AudioView />
                ) : activeView === 'System' ? (
                  <SystemView checks={checks} error={checksError} loading={checksLoading} onRefresh={loadChecks} />
                ) : (
                  <DeviceView
                    type={activeView}
                    devices={devices}
                    devicesError={devicesError}
                    onOpenStudio={() => setActiveView('Studio')}
                  />
                )}
              </motion.div>
            </AnimatePresence>
          </div>
        </main>
      </div>
    </div>
  );
}
