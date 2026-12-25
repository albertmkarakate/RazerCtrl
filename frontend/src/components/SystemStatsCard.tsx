import type { Key, ReactNode } from 'react';
import { Activity, HardDrive, SlidersHorizontal, Usb } from 'lucide-react';
import type { DriveStats, SystemStats } from '../api';
import { itemsFor, LEVEL_ITEMS, useDashboardSettings, type Level, type StatItem } from '../data/dashboard';
import { POLL_MS, useSystemStats, type Sample } from '../data/systemStats';

const GB = 2 ** 30;
const gb = (bytes: number) => `${(bytes / GB).toFixed(1)} GB`;
const deg = (c: number) => `${Math.round(c)}°C`;
const pct = (n: number) => `${Math.round(n)}%`;
const ghz = (mhz: number) => `${(mhz / 1000).toFixed(2)} GHz`;

/** Drive sizes and speeds the way drives are sold: 1 TB is 10¹² bytes. */
export function formatBytes(n: number) {
  const units = ['B', 'KB', 'MB', 'GB', 'TB', 'PB'];
  let i = 0;
  while (n >= 1000 && i < units.length - 1) {
    n /= 1000;
    i++;
  }
  // 2 TB, not 2.0 TB.
  return `${i === 0 || n >= 100 ? Math.round(n) : n.toFixed(1).replace(/\.0$/, '')} ${units[i]}`;
}
const rate = (n: number | null | undefined) => (n == null ? '—' : `${formatBytes(n)}/s`);

/** Amber when warm, red when hot. */
const heat = (c: number | null | undefined) =>
  c == null ? 'text-acid' : c >= 95 ? 'text-red-400' : c >= 85 ? 'text-amber-300' : 'text-acid';

/** How full a drive is: amber from 90%, red from 97%. */
const fullness = (p: number) => (p >= 97 ? 'bg-red-400' : p >= 90 ? 'bg-amber-300' : 'bg-acid');
const fullnessText = (p: number) => (p >= 97 ? 'text-red-400' : p >= 90 ? 'text-amber-300' : 'text-white/30');

const DRIVE_KINDS: Record<DriveStats['kind'], string> = {
  nvme: 'NVMe SSD',
  ssd: 'SSD',
  hdd: 'Hard drive',
  usb: 'USB drive',
  sd: 'SD card',
};

const PROFILE_LABELS: Record<string, string> = {
  'power-saver': 'Power saver',
  'low-power': 'Low power',
  balanced: 'Balanced',
  'balanced-performance': 'Balanced performance',
  performance: 'Performance',
  quiet: 'Quiet',
  cool: 'Cool',
};
const profileLabel = (p: string) => PROFILE_LABELS[p] ?? p.charAt(0).toUpperCase() + p.slice(1).replace(/-/g, ' ');

function Sparkline({ values, max }: { values: (number | null)[]; max?: number }) {
  const points = values.map((v, i) => [i, v] as const).filter((p): p is readonly [number, number] => p[1] != null);
  if (points.length < 2) return <div className="h-6" />;
  const ys = points.map(([, v]) => v);
  const hi = max ?? Math.max(...ys) + 2;
  const lo = max != null ? 0 : Math.min(...ys) - 2;
  const span = Math.max(hi - lo, 1);
  const n = Math.max(values.length - 1, 1);
  const d = points.map(([i, v]) => `${((i / n) * 100).toFixed(2)},${(22 - ((v - lo) / span) * 20).toFixed(2)}`).join(' ');
  return (
    <svg viewBox="0 0 100 24" preserveAspectRatio="none" className="h-6 w-full" aria-hidden>
      <polyline points={d} fill="none" stroke="currentColor" strokeWidth="1.5" vectorEffect="non-scaling-stroke" className="text-acid/50" />
    </svg>
  );
}

function Tile({ label, value, valueClass = 'text-acid', lines, spark, title }: {
  label: string;
  value: ReactNode;
  valueClass?: string;
  lines: (ReactNode | null | false | undefined)[];
  spark?: ReactNode;
  title?: string;
  key?: Key;
}) {
  return (
    <div className="min-w-0 space-y-1" title={title}>
      <div className="text-[10px] font-bold text-white/40 uppercase tracking-widest">{label}</div>
      <div className={`text-2xl font-display font-bold ${valueClass}`}>{value}</div>
      {lines.filter(Boolean).map((line, i) => (
        <div key={i} className="truncate text-[10px] font-medium text-white/30">
          {line}
        </div>
      ))}
      {spark}
    </div>
  );
}

function tiles(stats: SystemStats, history: Sample[], items: Set<StatItem>): ReactNode[] {
  const out: ReactNode[] = [];
  const { cpu, gpus, memory, fans, power, network } = stats;
  const clocks = items.has('clocks');

  if (items.has('cpu') && cpu && (cpu.temp != null || cpu.load != null)) {
    const detail = [cpu.temp != null && cpu.load != null && `Load ${pct(cpu.load)}`, clocks && cpu.mhz && ghz(cpu.mhz)];
    out.push(
      <Tile
        key="cpu"
        label="CPU"
        value={cpu.temp != null ? deg(cpu.temp) : pct(cpu.load ?? 0)}
        valueClass={heat(cpu.temp)}
        title={cpu.sensor ? `Temperature from the ${cpu.sensor} sensor` : undefined}
        lines={[detail.filter(Boolean).join(' · '), cpu.model]}
        spark={<Sparkline values={history.map((s) => s.cpu)} />}
      />,
    );
  }

  if (items.has('gpu')) {
    (gpus ?? []).slice(0, 2).forEach((gpu, i) => {
      const detail = [
        gpu.hotspot != null && `Hotspot ${deg(gpu.hotspot)}`,
        gpu.load != null && `Load ${pct(gpu.load)}`,
      ].filter(Boolean);
      const usage = [
        gpu.power_w != null &&
          (clocks && gpu.power_cap_w ? `${Math.round(gpu.power_w)} / ${gpu.power_cap_w} W` : `${Math.round(gpu.power_w)} W`),
        gpu.vram_used != null && gpu.vram_total && `VRAM ${(gpu.vram_used / GB).toFixed(1)} / ${gb(gpu.vram_total)}`,
        gpu.fan_rpm == null && gpu.fan_percent != null && `Fan ${pct(gpu.fan_percent)}`,
      ].filter(Boolean);
      const speeds = clocks
        ? [gpu.clock_mhz != null && `Core ${gpu.clock_mhz} MHz`, gpu.mem_clock_mhz != null && `Memory ${gpu.mem_clock_mhz} MHz`]
            .filter(Boolean)
            .join(' · ')
        : null;
      out.push(
        <Tile
          key={`gpu${i}`}
          label={gpus!.length > 1 ? `GPU ${i + 1}` : 'GPU'}
          value={gpu.temp != null ? deg(gpu.temp) : gpu.load != null ? pct(gpu.load) : '—'}
          valueClass={heat(gpu.hotspot ?? gpu.temp)}
          title={gpu.name}
          lines={[detail.join(' · '), usage.join(' · '), speeds]}
          spark={i === 0 ? <Sparkline values={history.map((s) => s.gpu)} /> : undefined}
        />,
      );
    });
  }

  const swap = items.has('swap') && memory?.swap_total ? `Swap ${gb(memory.swap_used ?? 0)} of ${gb(memory.swap_total)}` : null;
  if (items.has('memory') && memory) {
    out.push(
      <Tile
        key="memory"
        label="Memory"
        value={gb(memory.used)}
        lines={[`of ${gb(memory.total)} · ${pct((100 * memory.used) / memory.total)} used`, swap]}
        spark={<Sparkline values={history.map((s) => s.memory)} max={100} />}
      />,
    );
  } else if (swap && memory?.swap_total) {
    out.push(
      <Tile
        key="swap"
        label="Swap"
        value={gb(memory.swap_used ?? 0)}
        lines={[`of ${gb(memory.swap_total)} · ${pct((100 * (memory.swap_used ?? 0)) / memory.swap_total)} used`]}
      />,
    );
  }

  if (items.has('fans') && fans?.length) {
    const [first, ...rest] = fans;
    out.push(
      <Tile
        key="fans"
        label={fans.length > 1 ? 'Fans' : 'Fan'}
        value={first.rpm > 0 ? `${first.rpm} RPM` : 'Stopped'}
        lines={[
          first.rpm > 0 ? first.label : `${first.label}, idle`,
          ...rest.slice(0, 2).map((f) => `${f.label} ${f.rpm > 0 ? `${f.rpm} RPM` : 'stopped'}`),
        ]}
      />,
    );
  }

  if (items.has('network') && network) {
    out.push(
      <Tile
        key="network"
        label="Network"
        value={rate(network.down_bps)}
        title={network.adapters.join(', ')}
        lines={[`Download · upload ${rate(network.up_bps)}`, network.adapters.join(', ')]}
      />,
    );
  }

  if (items.has('power') && power && (power.profile || power.battery)) {
    const b = power.battery;
    const battery =
      b &&
      `${b.status === 'Charging' ? 'Charging' : b.status === 'Discharging' ? 'On battery' : power.plugged_in ? 'Plugged in' : 'Battery'} · ${b.percent}%`;
    out.push(
      <Tile
        key="power"
        label="Power Mode"
        value={power.profile ? profileLabel(power.profile) : `${b!.percent}%`}
        valueClass={power.profile ? 'text-acid' : b!.percent <= 15 ? 'text-amber-300' : 'text-acid'}
        lines={[battery || (power.source === 'power-profiles-daemon' ? 'Set by power-profiles-daemon' : 'Set by the firmware')]}
      />,
    );
  }
  return out;
}

/** Each core's load as a bar, with its load and clock for screen readers and as a tooltip. */
function Cores({ cores }: { cores: NonNullable<NonNullable<SystemStats['cpu']>['cores']> }) {
  return (
    <div className="space-y-2">
      <div className="text-[10px] font-bold text-white/40 uppercase tracking-widest">Cores</div>
      <ul aria-label="CPU cores" className="flex items-end gap-1 h-12">
        {cores.map((core, i) => {
          const text = `Core ${i + 1}: ${core.load != null ? pct(core.load) : 'no reading'}${core.mhz ? ` at ${ghz(core.mhz)}` : ''}`;
          return (
            <li key={i} title={text} className="flex-1 h-full rounded-sm bg-white/5 relative overflow-hidden">
              <span className="sr-only">{text}</span>
              <span
                aria-hidden
                className="absolute inset-x-0 bottom-0 bg-acid/70 transition-[height] duration-500"
                style={{ height: `${Math.max(core.load ?? 0, 2)}%` }}
              />
            </li>
          );
        })}
      </ul>
    </div>
  );
}

function DriveRow({ drive, speed }: { drive: DriveStats; speed: boolean }) {
  // An older backend sends only a drive's name and temperature.
  const filesystems = drive.filesystems ?? [];
  const size = filesystems.reduce((n, f) => n + f.size, 0);
  const used = filesystems.reduce((n, f) => n + f.used, 0);
  const full = size ? (100 * used) / size : 0;
  const Icon = drive.kind === 'usb' ? Usb : HardDrive;
  const mounts = filesystems.map((f) => f.mount).join(', ');
  const about = [DRIVE_KINDS[drive.kind], drive.size ? formatBytes(drive.size) : null, mounts || (drive.filesystems && 'Not mounted')];
  return (
    <li className="min-w-0 space-y-1.5">
      <div className="flex items-baseline justify-between gap-3">
        <span className="flex items-center gap-2 min-w-0 text-xs font-bold">
          <Icon size={12} className="text-white/40 shrink-0" aria-hidden />
          <span className="truncate" title={drive.name}>
            {drive.name}
          </span>
        </span>
        {drive.temp != null && (
          // Drives run cooler: warn from 70°C.
          <span className={`text-xs font-mono font-bold shrink-0 ${heat(drive.temp + 15)}`}>{deg(drive.temp)}</span>
        )}
      </div>
      <div className="truncate text-[10px] text-white/30" title={mounts || undefined}>
        {about.filter(Boolean).join(' · ')}
      </div>
      {size > 0 && (
        <>
          <div
            role="meter"
            aria-label={`${drive.name} space used`}
            aria-valuemin={0}
            aria-valuemax={100}
            aria-valuenow={Math.round(full)}
            className="h-1.5 rounded-full bg-white/5 overflow-hidden"
          >
            <div className={`h-full rounded-full ${fullness(full)}`} style={{ width: `${full}%` }} />
          </div>
          <div className={`text-[10px] ${fullnessText(full)}`}>
            {formatBytes(filesystems.reduce((n, f) => n + f.free, 0))} free of {formatBytes(size)} · {pct(full)} used
          </div>
        </>
      )}
      {speed && (
        <div className="text-[10px] text-white/30">
          Read {rate(drive.read_bps)} · write {rate(drive.write_bps)}
        </div>
      )}
    </li>
  );
}

/** The dashboard's live view of this computer: temperatures, load, memory, fans, drives and power.
 *  level: show that level's readings instead of the dashboard's choice (the PC page shows Detailed). */
export function SystemStatsCard({
  className = '',
  onCustomize,
  level,
}: {
  className?: string;
  onCustomize?: () => void;
  level?: Exclude<Level, 'custom'>;
}) {
  const { stats, error, history } = useSystemStats();
  const settings = useDashboardSettings();
  const items = level ? new Set(LEVEL_ITEMS[level]) : itemsFor(settings);
  const shown = stats ? tiles(stats, history, items) : [];
  const cores = items.has('cores') ? (stats?.cpu?.cores ?? []) : [];
  const drives = items.has('drives') ? (stats?.drives ?? []).filter((d) => !settings.hiddenDrives.includes(d.id)) : [];
  const anything = shown.length > 0 || cores.length > 0 || drives.length > 0;

  return (
    <section aria-labelledby="performance-heading" className={`glass-card p-6 @container ${className}`}>
      <div className="flex justify-between items-center mb-6">
        <h3 id="performance-heading" className="font-display font-bold uppercase tracking-widest text-sm">
          System Performance
        </h3>
        <span className="flex items-center gap-2 text-[10px] font-bold uppercase tracking-widest text-white/30">
          {stats && !error && <span className="h-1.5 w-1.5 rounded-full bg-acid animate-pulse" />}
          {stats && !error ? 'Live' : null}
          <Activity size={16} className="text-acid" />
          {onCustomize && (
            <button
              onClick={onCustomize}
              aria-label="Choose what shows"
              title="Choose what shows"
              className="ml-1 p-1.5 -m-1.5 rounded-md text-white/40 hover:text-acid hover:bg-white/5 transition-colors"
            >
              <SlidersHorizontal size={14} />
            </button>
          )}
        </span>
      </div>
      {error && !stats ? (
        <p className="text-xs text-white/40">Can’t read this computer’s sensors: {error}</p>
      ) : !stats ? (
        <div className="grid grid-cols-2 @xl:grid-cols-3 gap-8">
          {Array.from({ length: 3 }).map((_, i) => (
            <div key={i} className="h-16 rounded-lg bg-white/5 animate-pulse" />
          ))}
        </div>
      ) : anything ? (
        <div className="space-y-8">
          {shown.length > 0 && <div className="grid grid-cols-2 @xl:grid-cols-3 gap-x-8 gap-y-6">{shown}</div>}
          {cores.length > 0 && <Cores cores={cores} />}
          {drives.length > 0 && (
            <div className="space-y-3">
              <div className="text-[10px] font-bold text-white/40 uppercase tracking-widest">Drives</div>
              <ul aria-label="Drives" className="grid grid-cols-1 @xl:grid-cols-2 gap-x-8 gap-y-5">
                {drives.map((d) => (
                  <DriveRow key={d.id ?? d.name} drive={d} speed={items.has('driveSpeed')} />
                ))}
              </ul>
            </div>
          )}
          <p className="text-[10px] text-white/20">
            {error
              ? `Not updating: ${error}`
              : `From the kernel’s sensors, every ${POLL_MS / 1000} seconds. The lines show the last few minutes.`}
          </p>
        </div>
      ) : (
        <p className="text-xs text-white/40">
          {items.size === 0
            ? 'Nothing is picked to show here. Choose readings on the System page’s Dashboard tab.'
            : 'This computer doesn’t report any of the readings picked for this card.'}
        </p>
      )}
    </section>
  );
}
