import { useEffect, useRef, useState, type Key } from 'react';
import {
  Check,
  CircleAlert,
  Cpu,
  Gamepad,
  Gamepad2,
  Keyboard,
  Layers,
  MousePointer2,
  Pencil,
  Play,
  Plus,
  Trash2,
  X,
  type LucideIcon,
} from 'lucide-react';
import { api, type Device, type Profile, type ProfileApplyReport, type ProfilePart, type ProfileSelection } from '../api';
import {
  PART_LABELS,
  applyProfile,
  applySummary,
  bindingsSummary,
  connectedDevice,
  formatWhen,
  lightingSummary,
  lockSummary,
  performanceSummary,
  profileColours,
  reloadProfiles,
  savableParts,
  savedParts,
  useProfiles,
} from '../data/profiles';
import { COLOR_EFFECTS } from '../data/lighting';

type Status = { kind: 'ok' | 'info' | 'error'; text: string } | null;
const errorText = (e: unknown) => (e instanceof Error ? e.message : String(e));

const TYPE_ICONS: Record<string, LucideIcon> = {
  mouse: MousePointer2,
  keyboard: Keyboard,
  keypad: Gamepad2,
  controller: Gamepad,
  gamepad: Gamepad,
};
const typeIcon = (type?: string | null) => TYPE_ICONS[type ?? ''] ?? Cpu;

const STATUS_STYLE = {
  ok: 'border-acid/30 bg-acid/5 text-acid',
  info: 'border-amber-400/30 bg-amber-400/5 text-amber-200',
  error: 'border-red-500/30 bg-red-500/10 text-red-300',
};

/** Which devices and parts to save; a new profile starts with everything the devices have. */
function initialSelection(devices: Device[], profile: Profile | null): Record<string, ProfilePart[]> {
  const selection: Record<string, ProfilePart[]> = {};
  for (const device of devices) {
    const parts = savableParts(device);
    if (!profile) {
      selection[device.id] = parts;
      continue;
    }
    const entry = profile.devices.find((e) => connectedDevice(e, [device]));
    selection[device.id] = entry ? savedParts(entry).filter((p) => parts.includes(p)) : [];
  }
  return selection;
}

/** Save the devices' current settings as a new profile, or over an existing one. */
function ProfileEditor({
  devices,
  profile,
  onDone,
}: {
  devices: Device[];
  profile: Profile | null;
  onDone: (saved: Profile | null) => void;
  key?: Key;
}) {
  const [name, setName] = useState(profile?.name ?? '');
  const [selection, setSelection] = useState<Record<string, ProfilePart[]>>(() => initialSelection(devices, profile));
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const box = useRef<HTMLDivElement>(null);
  useEffect(() => {
    box.current?.scrollIntoView({ block: 'nearest', behavior: 'smooth' });
  }, []);

  const toggle = (id: string, part: ProfilePart) =>
    setSelection((s) => {
      const parts = s[id] ?? [];
      return { ...s, [id]: parts.includes(part) ? parts.filter((p) => p !== part) : [...parts, part] };
    });
  const picks = Object.entries(selection) as [string, ProfilePart[]][];
  const chosen = picks.some(([, parts]) => parts.length > 0);
  const away = profile ? profile.devices.filter((e) => !connectedDevice(e, devices)) : [];

  const save = async () => {
    const trimmed = name.trim();
    if (!trimmed) return setError('Give the profile a name.');
    const body: ProfileSelection = {};
    for (const [id, parts] of picks) {
      if (parts.length) body[id] = Object.fromEntries(parts.map((p) => [p, true]));
    }
    setBusy(true);
    setError(null);
    try {
      const saved = await api.saveProfile({ name: trimmed, devices: body, replace: !!profile });
      await reloadProfiles();
      onDone(saved);
    } catch (e) {
      setError(errorText(e));
    } finally {
      setBusy(false);
    }
  };

  return (
    <div ref={box} className="glass-card p-6 space-y-6 scroll-m-8">
      <div className="flex items-start justify-between gap-4">
        <div>
          <h2 className="font-display font-bold uppercase tracking-widest text-sm">
            {profile ? `Update “${profile.name}”` : 'New profile'}
          </h2>
          <p className="text-xs text-white/40 mt-1 leading-relaxed max-w-2xl">
            {profile
              ? 'Replaces the profile with your devices’ settings as they are now. Set the devices up first, on their own pages or in Studio.'
              : 'Saves your devices’ settings as they are now. Set them up first, on their own pages or in Studio, then choose what to keep.'}
          </p>
        </div>
        <button onClick={() => onDone(null)} aria-label="Close" className="text-white/30 hover:text-white">
          <X size={16} />
        </button>
      </div>

      {!profile && (
        <label className="block space-y-2">
          <span className="text-[10px] font-bold uppercase tracking-widest text-white/40">Name</span>
          <input
            value={name}
            onChange={(e) => setName(e.target.value)}
            onKeyDown={(e) => e.key === 'Enter' && chosen && void save()}
            maxLength={64}
            placeholder="e.g. FPS, Work, Night"
            autoFocus
            className="w-full max-w-sm bg-surface border border-border rounded-lg px-4 py-3 text-sm outline-none focus:border-acid/50"
          />
        </label>
      )}

      <div className="space-y-2">
        <div className="text-[10px] font-bold uppercase tracking-widest text-white/40">Save from</div>
        {devices.length === 0 && <p className="text-xs text-white/40">No devices are connected.</p>}
        {devices.map((device) => {
          const Icon = typeIcon(device.type);
          const parts = savableParts(device);
          const picked = selection[device.id] ?? [];
          return (
            <div
              key={device.id}
              className="flex flex-wrap items-center gap-3 rounded-lg border border-white/5 bg-white/[0.02] px-4 py-3"
            >
              <Icon size={16} className={picked.length ? 'text-acid' : 'text-white/30'} />
              <div className="min-w-0 flex-1">
                <div className="truncate text-xs font-bold">{device.name}</div>
                <div className="text-[10px] uppercase tracking-widest text-white/30">{device.type}</div>
              </div>
              {parts.length === 0 ? (
                <span className="text-[11px] text-white/30">Nothing here a profile can save</span>
              ) : (
                <div className="flex flex-wrap gap-2">
                  {parts.map((part) => {
                    const on = picked.includes(part);
                    return (
                      <button
                        key={part}
                        onClick={() => toggle(device.id, part)}
                        aria-pressed={on}
                        className={`flex items-center gap-1.5 rounded-md border px-3 py-1.5 text-[10px] font-bold uppercase tracking-widest transition ${
                          on ? 'border-acid/40 bg-acid/10 text-acid' : 'border-white/10 text-white/40 hover:text-white/70'
                        }`}
                      >
                        {on && <Check size={11} />}
                        {PART_LABELS[part]}
                      </button>
                    );
                  })}
                </div>
              )}
            </div>
          );
        })}
        {away.map((entry) => (
          <div
            key={entry.id}
            className="flex items-center gap-3 rounded-lg border border-dashed border-white/10 px-4 py-3 text-xs text-white/40"
          >
            <CircleAlert size={14} className="shrink-0 text-amber-300/70" />
            {entry.name} isn’t connected, so its saved settings are kept as they are.
          </div>
        ))}
      </div>

      {error && (
        <p role="alert" className="text-xs text-red-300">
          {error}
        </p>
      )}

      <div className="flex gap-3">
        <button
          onClick={() => void save()}
          disabled={busy || !chosen || (!profile && !name.trim())}
          className="px-6 py-2 rounded-lg bg-acid text-charcoal font-bold text-xs uppercase tracking-widest hover:brightness-110 transition-all disabled:opacity-30 disabled:cursor-not-allowed"
        >
          {busy ? 'Saving…' : profile ? 'Update profile' : 'Save profile'}
        </button>
        <button
          onClick={() => onDone(null)}
          className="px-6 py-2 rounded-lg border border-border text-xs font-bold uppercase tracking-widest text-white/50 hover:text-white"
        >
          Cancel
        </button>
      </div>
    </div>
  );
}

function ProfileCard({
  profile,
  active,
  appliedAt,
  devices,
  busy,
  report,
  onApply,
  onEdit,
  onDelete,
}: {
  profile: Profile;
  active: boolean;
  appliedAt: string | null;
  devices: Device[] | null;
  busy: boolean;
  report: ProfileApplyReport | undefined;
  onApply: () => void;
  onEdit: () => void;
  onDelete: () => void;
  key?: Key;
}) {
  const [confirmDelete, setConfirmDelete] = useState(false);
  useEffect(() => {
    if (!confirmDelete) return;
    const t = setTimeout(() => setConfirmDelete(false), 4000);
    return () => clearTimeout(t);
  }, [confirmDelete]);

  const colours = profileColours(profile);
  const band =
    colours.length === 0
      ? 'linear-gradient(90deg, #15171c, #1d2026)'
      : colours.length === 1
        ? colours[0]
        : `linear-gradient(90deg, ${colours.join(', ')})`;
  const connected = profile.devices.filter((e) => connectedDevice(e, devices)).length;

  return (
    <div className={`glass-card overflow-hidden p-0 ${active ? 'border-acid/30' : ''}`}>
      {/* A sketch of the profile's lighting, in place of a picture. */}
      <div className="relative h-16 overflow-hidden">
        <div className="absolute inset-0 opacity-80" style={{ background: band }} />
        <div className="absolute inset-0 blur-2xl opacity-60" style={{ background: band }} />
        <div className="absolute inset-0 bg-gradient-to-t from-[#111215] via-[#111215]/40 to-transparent" />
        {active && (
          <div className="absolute top-3 right-3 px-3 py-1 rounded bg-acid text-charcoal text-[10px] font-bold uppercase tracking-widest shadow-neon">
            Active
          </div>
        )}
      </div>

      <div className="p-6 pt-3 space-y-4">
        <div>
          <h3 className="text-xl font-display font-bold tracking-wide break-words">{profile.name}</h3>
          <p className="text-[10px] uppercase tracking-widest text-white/30 mt-1">
            Saved {formatWhen(profile.saved)}
            {active && appliedAt ? ` · applied ${formatWhen(appliedAt)}` : ''}
          </p>
        </div>

        <ul className="space-y-2">
          {profile.devices.map((entry) => {
            const Icon = typeIcon(entry.type);
            const here = connectedDevice(entry, devices);
            const lighting = lightingSummary(entry);
            const bits = [
              lighting,
              entry.brightness != null ? `${entry.brightness}% brightness` : null,
              lockSummary(entry),
              performanceSummary(entry),
              bindingsSummary(entry),
            ].filter(Boolean);
            const swatch = Object.values(entry.lighting ?? {})[0];
            return (
              <li key={entry.id} className="rounded-lg border border-white/5 bg-white/[0.02] px-3 py-2.5">
                <div className="flex items-center gap-2">
                  <Icon size={14} className={here ? 'text-white/60' : 'text-white/20'} />
                  <span className={`truncate text-xs font-bold ${here ? '' : 'text-white/40'}`}>{entry.name}</span>
                  {!here && devices && (
                    <span className="ml-auto shrink-0 text-[10px] text-amber-300/80">Not connected</span>
                  )}
                </div>
                <div className="mt-1.5 flex flex-wrap items-center gap-x-3 gap-y-1 pl-6 text-[11px] text-white/50">
                  {swatch && (
                    <span
                      className="inline-block h-2.5 w-2.5 rounded-full border border-white/10"
                      style={{
                        background:
                          swatch.effect === 'none'
                            ? '#16181d'
                            : COLOR_EFFECTS.has(swatch.effect)
                              ? swatch.colour_hex
                              : 'conic-gradient(#ff2a2a, #ffd400, #44d62c, #00e5ff, #2a7fff, #ff2fd0, #ff2a2a)',
                      }}
                    />
                  )}
                  {bits.map((b, i) => (
                    <span key={i}>{b}</span>
                  ))}
                </div>
                {entry.notes?.map((n) => (
                  <p key={n} className="mt-1 pl-6 text-[10px] text-amber-300/70">
                    {n}
                  </p>
                ))}
              </li>
            );
          })}
        </ul>

        {report && (
          <ul className="space-y-1 rounded-lg border border-white/5 bg-black/20 p-3 text-[11px]" aria-label="How applying went">
            {report.results.map((r, i) => (
              <li key={i} className="flex gap-2">
                <span
                  className={
                    r.status === 'applied' ? 'text-acid' : r.status === 'skipped' ? 'text-white/30' : 'text-amber-300'
                  }
                >
                  {r.status === 'applied' ? '✓' : r.status === 'skipped' ? '–' : '!'}
                </span>
                <span className="min-w-0">
                  <span className="font-bold">{r.name}</span>
                  {r.status === 'applied' && <span className="text-white/40"> · {r.done.join(', ')}</span>}
                  {r.problems.map((p) => (
                    <span key={p} className="block text-white/50">
                      {p}
                    </span>
                  ))}
                </span>
              </li>
            ))}
          </ul>
        )}

        <div className="flex flex-wrap items-center gap-2 pt-1">
          <button
            onClick={onApply}
            disabled={busy || connected === 0}
            title={connected === 0 ? 'None of its devices are connected' : undefined}
            className="flex items-center gap-2 px-5 py-2 rounded-lg bg-acid text-charcoal font-bold text-[10px] uppercase tracking-widest hover:brightness-110 transition-all disabled:opacity-30 disabled:cursor-not-allowed"
          >
            <Play size={12} />
            {busy ? 'Applying…' : 'Apply'}
          </button>
          <button
            onClick={onEdit}
            disabled={busy || !devices?.length}
            className="flex items-center gap-2 px-4 py-2 rounded-lg border border-border text-[10px] font-bold uppercase tracking-widest text-white/50 hover:text-white hover:border-white/20 disabled:opacity-30"
          >
            <Pencil size={12} />
            Update
          </button>
          <button
            onClick={() => (confirmDelete ? onDelete() : setConfirmDelete(true))}
            disabled={busy}
            className={`ml-auto flex items-center gap-2 px-3 py-2 rounded-lg border text-[10px] font-bold uppercase tracking-widest transition ${
              confirmDelete ? 'border-red-500/40 bg-red-500/10 text-red-300' : 'border-transparent text-white/30 hover:text-red-300'
            }`}
          >
            <Trash2 size={12} />
            {confirmDelete ? 'Click again to delete' : 'Delete'}
          </button>
        </div>
      </div>
    </div>
  );
}

/**
 * Profiles: save the devices' lighting, DPI, power settings and button bindings as they are, and put them back
 * with one click.
 */
export function ProfilesPage({ devices }: { devices: Device[] | null }) {
  const { profiles, active, error } = useProfiles();
  const [editing, setEditing] = useState<{ profile: Profile | null } | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [reports, setReports] = useState<Record<string, ProfileApplyReport>>({});
  const [status, setStatus] = useState<Status>(null);
  // Profiles may have changed in another window since the list was loaded.
  useEffect(() => {
    void reloadProfiles();
  }, []);

  const apply = async (name: string) => {
    setBusy(name);
    setStatus(null);
    try {
      const report = await applyProfile(name);
      setReports({ [name]: report });
      setStatus(applySummary(report));
    } catch (e) {
      setStatus({ kind: 'error', text: errorText(e) });
    } finally {
      setBusy(null);
    }
  };

  const remove = async (name: string) => {
    setBusy(name);
    try {
      await api.deleteProfile(name);
      await reloadProfiles();
      setStatus({ kind: 'ok', text: `Deleted “${name}”.` });
    } catch (e) {
      setStatus({ kind: 'error', text: errorText(e) });
    } finally {
      setBusy(null);
    }
  };

  return (
    <div className="@container p-8 space-y-8">
      <div className="flex flex-wrap justify-between items-end gap-6">
        <div>
          <h1 className="text-4xl font-display font-bold tracking-tight">PROFILES</h1>
          <p className="text-white/40 text-sm mt-1 max-w-2xl">
            A profile keeps your devices’ lighting, DPI, power settings and button bindings, and puts them all back
            in one click.
          </p>
        </div>
        <button
          onClick={() => {
            setEditing({ profile: null });
            setStatus(null);
          }}
          disabled={!devices?.length}
          className="px-6 py-2 rounded-lg bg-acid text-charcoal font-bold text-xs uppercase tracking-widest hover:brightness-110 transition-all flex items-center gap-2 disabled:opacity-30"
        >
          <Plus size={16} />
          New Profile
        </button>
      </div>

      {status && (
        <div role="status" className={`rounded-lg border px-4 py-3 text-xs ${STATUS_STYLE[status.kind]}`}>
          {status.text}
        </div>
      )}

      {editing && devices && (
        <ProfileEditor
          key={editing.profile?.name ?? '(new)'}
          devices={devices}
          profile={editing.profile}
          onDone={(saved) => {
            setEditing(null);
            if (saved) {
              setReports({});
              setStatus({
                kind: 'ok',
                text: `${editing.profile ? 'Updated' : 'Saved'} “${saved.name}” with ${saved.devices.length} ${
                  saved.devices.length === 1 ? 'device' : 'devices'
                }.`,
              });
            }
          }}
        />
      )}

      {profiles === null ? (
        <p className="text-xs text-white/30">Loading profiles…</p>
      ) : profiles.length === 0 ? (
        <div className="glass-card p-8 flex items-center gap-6">
          <Layers size={28} className="text-white/20 shrink-0" />
          <div className="space-y-1">
            <div className="text-sm font-bold uppercase tracking-widest">{error ? 'Can’t load profiles' : 'No profiles yet'}</div>
            <div className="text-xs text-white/40 leading-relaxed">
              {error ??
                'Set your devices up the way you like for a game or task, then press New Profile to save it. Make another for a different setup and switch between them here or on the dashboard.'}
            </div>
          </div>
        </div>
      ) : (
        <div className="grid grid-cols-1 gap-6 @4xl:grid-cols-2 @[110rem]:grid-cols-3">
          {profiles.map((p) => (
            <ProfileCard
              key={p.name}
              profile={p}
              active={active?.name === p.name}
              appliedAt={active?.name === p.name ? active.applied : null}
              devices={devices}
              busy={busy === p.name}
              report={reports[p.name]}
              onApply={() => void apply(p.name)}
              onEdit={() => {
                setEditing({ profile: p });
                setStatus(null);
              }}
              onDelete={() => void remove(p.name)}
            />
          ))}
        </div>
      )}
    </div>
  );
}

/** The dashboard's card: the last profile applied, and a quick switch to the others. */
export function ActiveProfileCard({ devices, onOpenProfiles }: { devices: Device[] | null; onOpenProfiles: () => void }) {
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
    <div className="glass-card p-6 flex flex-col">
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
