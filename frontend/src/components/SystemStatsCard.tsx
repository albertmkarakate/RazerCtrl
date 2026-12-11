import type { Key, ReactNode } from 'react';
import { Activity } from 'lucide-react';
import type { SystemStats } from '../api';
import { POLL_MS, useSystemStats, type Sample } from '../data/systemStats';

const GB = 2 ** 30;
const gb = (bytes: number) => `${(bytes / GB).toFixed(1)} GB`;
const deg = (c: number) => `${Math.round(c)}°C`;
const pct = (n: number) => `${Math.round(n)}%`;

/** Amber when warm, red when hot. */
const heat = (c: number | null | undefined) =>
  c == null ? 'text-acid' : c >= 95 ? 'text-red-400' : c >= 85 ? 'text-amber-300' : 'text-acid';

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
  lines: (ReactNode | null | false)[];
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

function tiles(stats: SystemStats, history: Sample[]): ReactNode[] {
  const out: ReactNode[] = [];
  const { cpu, gpus, memory, fans, drives, power } = stats;

  if (cpu && (cpu.temp != null || cpu.load != null)) {
    out.push(
      <Tile
        key="cpu"
        label="CPU"
        value={cpu.temp != null ? deg(cpu.temp) : pct(cpu.load ?? 0)}
        valueClass={heat(cpu.temp)}
        title={cpu.sensor ? `Temperature from the ${cpu.sensor} sensor` : undefined}
        lines={[cpu.temp != null && cpu.load != null && `Load ${pct(cpu.load)}`, cpu.model]}
        spark={<Sparkline values={history.map((s) => s.cpu)} />}
      />,
    );
  }

  (gpus ?? []).slice(0, 2).forEach((gpu, i) => {
    const detail = [
      gpu.hotspot != null && `Hotspot ${deg(gpu.hotspot)}`,
      gpu.load != null && `Load ${pct(gpu.load)}`,
    ].filter(Boolean);
    const power = [
      gpu.power_w != null && `${Math.round(gpu.power_w)} W`,
      gpu.vram_used != null && gpu.vram_total && `VRAM ${(gpu.vram_used / GB).toFixed(1)} / ${gb(gpu.vram_total)}`,
      gpu.fan_rpm == null && gpu.fan_percent != null && `Fan ${pct(gpu.fan_percent)}`,
    ].filter(Boolean);
    out.push(
      <Tile
        key={`gpu${i}`}
        label={gpus!.length > 1 ? `GPU ${i + 1}` : 'GPU'}
        value={gpu.temp != null ? deg(gpu.temp) : gpu.load != null ? pct(gpu.load) : '—'}
        valueClass={heat(gpu.hotspot ?? gpu.temp)}
        title={gpu.name}
        lines={[detail.join(' · '), power.join(' · ')]}
        spark={i === 0 ? <Sparkline values={history.map((s) => s.gpu)} /> : undefined}
      />,
    );
  });

  if (memory) {
    out.push(
      <Tile
        key="memory"
        label="Memory"
        value={gb(memory.used)}
        lines={[`of ${gb(memory.total)} · ${pct((100 * memory.used) / memory.total)} used`]}
        spark={<Sparkline values={history.map((s) => s.memory)} max={100} />}
      />,
    );
  }

  if (fans?.length) {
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

  if (drives?.length) {
    const hottest = drives.reduce((a, b) => (b.temp > a.temp ? b : a));
    out.push(
      <Tile
        key="drives"
        label={drives.length > 1 ? 'Drives' : 'Drive'}
        value={deg(hottest.temp)}
        valueClass={heat(hottest.temp + 15)} // drives run cooler: warn from 70°C
        lines={drives.slice(0, 3).map((d) => `${d.name} ${deg(d.temp)}`)}
      />,
    );
  }

  if (power && (power.profile || power.battery)) {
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

/** The dashboard's live view of this computer: temperatures, load, memory, fans and power. */
export function SystemStatsCard({ className = '' }: { className?: string }) {
  const { stats, error, history } = useSystemStats();
  const shown = stats ? tiles(stats, history) : [];

  return (
    <div className={`glass-card p-6 @container ${className}`}>
      <div className="flex justify-between items-center mb-6">
        <h3 className="font-display font-bold uppercase tracking-widest text-sm">System Performance</h3>
        <span className="flex items-center gap-2 text-[10px] font-bold uppercase tracking-widest text-white/30">
          {stats && !error && <span className="h-1.5 w-1.5 rounded-full bg-acid animate-pulse" />}
          {stats && !error ? 'Live' : null}
          <Activity size={16} className="text-acid" />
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
      ) : shown.length ? (
        <>
          <div className="grid grid-cols-2 @xl:grid-cols-3 gap-x-8 gap-y-6">{shown}</div>
          <p className="mt-6 text-[10px] text-white/20">
            {error
              ? `Not updating: ${error}`
              : `From the kernel’s sensors, every ${POLL_MS / 1000} seconds. The lines show the last few minutes.`}
          </p>
        </>
      ) : (
        <p className="text-xs text-white/40">This computer doesn’t report any temperatures, load or power readings.</p>
      )}
    </div>
  );
}
