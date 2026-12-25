import { useEffect, useState } from 'react';
import { Layers, Play } from 'lucide-react';
import type { Device } from '../api';
import {
  applyProfile,
  applySummary,
  connectedDevice,
  formatWhen,
  profileColours,
  reloadProfiles,
  useProfiles,
} from '../data/profiles';

type Status = { kind: 'ok' | 'info' | 'error'; text: string } | null;
const errorText = (e: unknown) => (e instanceof Error ? e.message : String(e));

/**
 * The dashboard's card: the last profile applied, and a quick switch to the others. In a file of
 * its own, so the Profiles page can be loaded only when it is opened.
 */
export function ActiveProfileCard({
  devices,
  onOpenProfiles,
  className = '',
}: {
  devices: Device[] | null;
  onOpenProfiles: () => void;
  className?: string;
}) {
  const { profiles, active } = useProfiles();
  const [busy, setBusy] = useState<string | null>(null);
  const [status, setStatus] = useState<Status>(null);
  useEffect(() => {
    void reloadProfiles();
  }, []);
  const current = profiles?.find((p) => p.name === active?.name);
  const others = (profiles ?? []).filter((p) => p.name !== current?.name).slice(0, 4);

  const apply = async (name: string) => {
    setBusy(name);
    setStatus(null);
    try {
      setStatus(applySummary(await applyProfile(name)));
    } catch (e) {
      setStatus({ kind: 'error', text: errorText(e) });
    } finally {
      setBusy(null);
    }
  };

  return (
    <div className={`glass-card p-6 flex flex-col ${className}`}>
      <div className="flex justify-between items-center mb-6">
        <h3 className="font-display font-bold uppercase tracking-widest text-sm">Active Profile</h3>
        <Layers size={16} className="text-acid" />
      </div>
      <div className="space-y-4 flex-1">
        {current ? (
          <div className="p-4 rounded-lg bg-white/5 border border-white/5 flex items-center gap-4">
            <span
              className="w-10 h-10 shrink-0 rounded"
              style={{ background: `linear-gradient(135deg, ${[...profileColours(current), '#1d2026'].slice(0, 6).join(', ')})` }}
            />
            <div className="min-w-0">
              <div className="text-xs font-bold truncate">{current.name}</div>
              <div className="text-[10px] text-white/40 uppercase tracking-widest">
                Applied {formatWhen(active?.applied) || 'earlier'}
              </div>
            </div>
          </div>
        ) : (
          <p className="text-xs text-white/40 leading-relaxed">
            {profiles === null
              ? 'Loading profiles…'
              : profiles.length
                ? 'No profile applied yet.'
                : 'No profiles yet. A profile keeps your lighting, DPI and bindings so you can switch setups in one click.'}
          </p>
        )}
        {others.length > 0 && (
          <div className="space-y-1.5">
            <div className="text-[10px] font-bold uppercase tracking-widest text-white/30">Switch to</div>
            {others.map((p) => {
              const reachable = p.devices.some((e) => connectedDevice(e, devices));
              return (
                <button
                  key={p.name}
                  onClick={() => void apply(p.name)}
                  disabled={!!busy || !reachable}
                  title={reachable ? `Apply “${p.name}”` : 'None of its devices are connected'}
                  className="w-full flex items-center gap-3 rounded-lg border border-white/5 px-3 py-2 text-left text-xs hover:border-acid/30 hover:text-acid transition disabled:opacity-40 disabled:hover:border-white/5 disabled:hover:text-inherit"
                >
                  <span
                    className="h-3 w-3 shrink-0 rounded-full"
                    style={{ background: profileColours(p)[0] ?? '#2a2d33' }}
                  />
                  <span className="truncate flex-1">{p.name}</span>
                  {busy === p.name ? (
                    <span className="text-[10px] text-white/40">Applying…</span>
                  ) : (
                    <Play size={12} className="shrink-0 opacity-50" />
                  )}
                </button>
              );
            })}
          </div>
        )}
        {status && (
          <p role="status" className={`text-[11px] leading-relaxed ${status.kind === 'ok' ? 'text-acid' : status.kind === 'info' ? 'text-amber-200' : 'text-red-300'}`}>
            {status.text}
          </p>
        )}
      </div>
      <button
        onClick={onOpenProfiles}
        className="mt-6 w-full py-3 rounded-lg bg-acid text-charcoal font-bold text-xs uppercase tracking-widest hover:brightness-110 transition-all"
      >
        {profiles?.length ? 'Manage Profiles' : 'Create a Profile'}
      </button>
    </div>
  );
}
