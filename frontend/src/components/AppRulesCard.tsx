import { useEffect, useState } from 'react';
import { Trash2, Workflow } from 'lucide-react';
import { api, type AppRule, type AppRulesState, type ThermalProfile } from '../api';
import { useProfiles } from '../data/profiles';
import { Switch } from './Switch';
import { THERMAL_LABELS } from './ThermalModeCard';

const message = (e: unknown) => (e instanceof Error ? e.message : String(e));

type Kind = AppRule['when']['kind'];

const whenLabel = (when: AppRule['when']) =>
  when.kind === 'gamemode' ? 'Any game with GameMode or game-performance' : when.name;

/** What a rule does, as a short list. */
export function ruleSummary(rule: AppRule): string {
  const parts: string[] = [];
  if (rule.power) parts.push(rule.power === 'performance' ? 'Performance mode' : 'Power saver mode');
  if (rule.thermal) parts.push(`${THERMAL_LABELS[rule.thermal] ?? rule.thermal} thermal mode`);
  if (rule.profile) parts.push(`profile “${rule.profile}”`);
  if (rule.game_mode) parts.push('Game mode');
  if (rule.gpu_profile) parts.push(`GPU profile “${rule.gpu_profile}”`);
  return parts.join(', ');
}

const time = (iso?: string) => (iso ? new Date(iso).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' }) : '');

/** App rules: settings that follow a program or game while it runs, and go back when it closes.
 *  The backend watches every few seconds, with the window closed too. */
export function AppRulesCard({
  gpuProfiles,
  thermalModes = null,
}: {
  gpuProfiles: string[] | null;
  /** The firmware's thermal modes, where it has them. */
  thermalModes?: ThermalProfile[] | null;
}) {
  const [state, setState] = useState<AppRulesState | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [adding, setAdding] = useState(false);
  const [apps, setApps] = useState<{ running: string[]; steam: { appid: number; name: string }[] } | null>(null);
  const { profiles } = useProfiles();
  // The rule being added.
  const [kind, setKind] = useState<Kind>('steam');
  const [steamId, setSteamId] = useState<number | null>(null);
  const [program, setProgram] = useState('');
  const [power, setPower] = useState<AppRule['power']>('performance');
  const [profile, setProfile] = useState('');
  const [backProfile, setBackProfile] = useState('');
  const [gameMode, setGameMode] = useState(true);
  const [gpuProfile, setGpuProfile] = useState('');
  const [thermal, setThermal] = useState<ThermalProfile | ''>('');

  useEffect(() => {
    let cancelled = false;
    const load = () =>
      api
        .getAppRules()
        .then((s) => !cancelled && (setState(s), setError(null)))
        .catch((e) => !cancelled && setError(message(e)));
    void load();
    const timer = setInterval(load, 5000);
    return () => {
      cancelled = true;
      clearInterval(timer);
    };
  }, []);

  useEffect(() => {
    if (!adding || apps) return;
    api
      .getAppRuleApps()
      .then(setApps)
      .catch((e) => setError(message(e)));
  }, [adding, apps]);

  const save = async (rules: AppRule[]) => {
    setBusy(true);
    try {
      setState(await api.putAppRules(rules));
      setError(null);
      return true;
    } catch (e) {
      setError(message(e));
      return false;
    } finally {
      setBusy(false);
    }
  };

  const rules = state?.rules ?? [];
  const status = state?.status;
  const steamGame = apps?.steam.find((g) => g.appid === steamId);
  const when: AppRule['when'] | null =
    kind === 'gamemode'
      ? { kind }
      : kind === 'steam'
        ? steamGame
          ? { kind, appid: steamGame.appid, name: steamGame.name }
          : null
        : program.trim()
          ? { kind, name: program.trim() }
          : null;
  const draft: AppRule = {
    enabled: true,
    when: when ?? { kind: 'gamemode' },
    power,
    thermal: thermal || null,
    profile: profile || null,
    back_profile: profile ? backProfile || null : null,
    game_mode: gameMode,
    gpu_profile: gpuProfile || null,
  };
  const canAdd = !!when && !!ruleSummary(draft);

  const add = async () => {
    if (!canAdd) return;
    if (await save([...rules, draft])) {
      setAdding(false);
      setProgram('');
      setSteamId(null);
    }
  };

  return (
    <section aria-labelledby="app-rules-heading" className="glass-card p-6 space-y-5">
      <div className="flex items-center gap-3">
        <Workflow size={16} className="text-acid" />
        <h3 id="app-rules-heading" className="font-display font-bold uppercase tracking-widest text-sm">
          App rules
        </h3>
        {!adding && (
          <button
            onClick={() => setAdding(true)}
            className="ml-auto px-3 py-1.5 rounded-md border border-acid/50 text-acid text-[11px] font-bold uppercase tracking-widest"
          >
            Add rule
          </button>
        )}
      </div>
      <p className="text-[11px] text-white/40 leading-relaxed">
        While a program or game runs, switch the power mode, the thermal mode, a profile, keyboards’ Game mode or the GPU profile, and put
        them back when it closes. The first rule that matches runs. This works with the window closed.
      </p>

      {status && (status.active || status.ended) && (
        <div role="status" className={`text-[11px] leading-relaxed ${status.active ? 'text-acid' : 'text-white/40'}`}>
          {status.active
            ? `Running for ${status.label} since ${time(status.since)}: ${(status.done ?? []).join(', ') || 'nothing to do'}.`
            : `${status.label}: ended at ${time(status.ended)} (${status.reason})${
                status.restored?.length ? `; put back ${status.restored.join(', ')}` : ''
              }.`}
          {(status.problems ?? []).map((p) => (
            <span key={p} className="block text-amber-300">
              {p}
            </span>
          ))}
        </div>
      )}

      {state && rules.length === 0 && !adding && <p className="text-xs text-white/30">No rules yet.</p>}
      {rules.length > 0 && (
        <ul className="space-y-2" aria-label="App rules">
          {rules.map((rule, i) => (
            <li
              key={rule.id}
              className={`flex items-center gap-3 p-3 rounded-lg border ${
                status?.active && status.rule === rule.id ? 'border-acid/50 bg-acid/5' : 'border-border bg-surface'
              }`}
            >
              <div className="flex-1 min-w-0">
                <div className="text-xs text-white/80 truncate">{whenLabel(rule.when)}</div>
                <div className="text-[10px] text-white/40 truncate">
                  {ruleSummary(rule)}
                  {rule.profile ? `; then ${rule.back_profile ? `“${rule.back_profile}”` : 'the profile before'}` : ''}
                </div>
              </div>
              <Switch
                on={rule.enabled}
                label={`Rule for ${whenLabel(rule.when)}`}
                disabled={busy}
                onChange={(on) => void save(rules.map((r, j) => (j === i ? { ...r, enabled: on } : r)))}
              />
              <button
                aria-label={`Delete the rule for ${whenLabel(rule.when)}`}
                disabled={busy}
                onClick={() => void save(rules.filter((_, j) => j !== i))}
                className="p-1.5 rounded-md text-white/30 hover:text-red-300"
              >
                <Trash2 size={14} />
              </button>
            </li>
          ))}
        </ul>
      )}

      {adding && (
        <div className="p-4 rounded-lg border border-border space-y-4" role="group" aria-label="New app rule">
          <div className="grid grid-cols-2 gap-3">
            <label className="space-y-1">
              <span className="block text-[10px] font-bold uppercase tracking-widest text-white/40">While</span>
              <select
                aria-label="What the rule watches for"
                value={kind}
                onChange={(e) => setKind(e.target.value as Kind)}
                className="w-full bg-surface border border-border rounded-lg px-3 py-2 text-xs"
              >
                <option value="steam">A Steam game runs</option>
                <option value="program">A program runs</option>
                <option value="gamemode">Any game with GameMode or game-performance runs</option>
              </select>
            </label>
            {kind === 'steam' && (
              <label className="space-y-1">
                <span className="block text-[10px] font-bold uppercase tracking-widest text-white/40">Game</span>
                <select
                  aria-label="Steam game"
                  value={steamId ?? ''}
                  onChange={(e) => setSteamId(e.target.value ? Number(e.target.value) : null)}
                  className="w-full bg-surface border border-border rounded-lg px-3 py-2 text-xs"
                >
                  <option value="">{apps ? (apps.steam.length ? 'Pick a game' : 'No Steam games found') : 'Loading…'}</option>
                  {apps?.steam.map((g) => (
                    <option key={g.appid} value={g.appid}>
                      {g.name}
                    </option>
                  ))}
                </select>
              </label>
            )}
            {kind === 'program' && (
              <label className="space-y-1">
                <span className="block text-[10px] font-bold uppercase tracking-widest text-white/40">Program</span>
                <input
                  aria-label="Program name"
                  list="app-rule-programs"
                  value={program}
                  placeholder="e.g. Discovery.exe"
                  onChange={(e) => setProgram(e.target.value)}
                  className="w-full bg-surface border border-border rounded-lg px-3 py-2 text-xs"
                />
                <datalist id="app-rule-programs">
                  {apps?.running.map((n) => <option key={n} value={n} />)}
                </datalist>
              </label>
            )}
          </div>
          {kind === 'program' && (
            <p className="text-[10px] text-white/30">
              Its process name, as listed while it runs (a Windows game’s .exe). The list shows programs using the GPU now.
            </p>
          )}

          <div className="grid grid-cols-2 gap-3">
            <label className="space-y-1">
              <span className="block text-[10px] font-bold uppercase tracking-widest text-white/40">Power mode</span>
              <select
                aria-label="Power mode while it runs"
                value={power ?? ''}
                onChange={(e) => setPower((e.target.value || null) as AppRule['power'])}
                className="w-full bg-surface border border-border rounded-lg px-3 py-2 text-xs"
              >
                <option value="">Don’t change</option>
                <option value="performance">Performance</option>
                <option value="power-saver">Power saver</option>
              </select>
            </label>
            {thermalModes && thermalModes.length > 0 && (
              <label className="space-y-1">
                <span className="block text-[10px] font-bold uppercase tracking-widest text-white/40">
                  Thermal mode
                </span>
                <select
                  aria-label="Thermal mode while it runs"
                  value={thermal}
                  onChange={(e) => setThermal(e.target.value as ThermalProfile | '')}
                  className="w-full bg-surface border border-border rounded-lg px-3 py-2 text-xs"
                >
                  <option value="">Don’t change</option>
                  {thermalModes.map((m) => (
                    <option key={m} value={m}>
                      {THERMAL_LABELS[m] ?? m}
                    </option>
                  ))}
                </select>
              </label>
            )}
            <label className="space-y-1">
              <span className="block text-[10px] font-bold uppercase tracking-widest text-white/40">GPU profile</span>
              <select
                aria-label="GPU profile while it runs"
                value={gpuProfile}
                disabled={!gpuProfiles}
                onChange={(e) => setGpuProfile(e.target.value)}
                className="w-full bg-surface border border-border rounded-lg px-3 py-2 text-xs disabled:opacity-40"
              >
                <option value="">{gpuProfiles ? 'Don’t change' : 'Needs LACT'}</option>
                {gpuProfiles?.map((n) => (
                  <option key={n} value={n}>
                    {n}
                  </option>
                ))}
              </select>
            </label>
            <label className="space-y-1">
              <span className="block text-[10px] font-bold uppercase tracking-widest text-white/40">Profile</span>
              <select
                aria-label="Profile while it runs"
                value={profile}
                onChange={(e) => setProfile(e.target.value)}
                className="w-full bg-surface border border-border rounded-lg px-3 py-2 text-xs"
              >
                <option value="">Don’t change</option>
                {profiles?.map((p) => (
                  <option key={p.name} value={p.name}>
                    {p.name}
                  </option>
                ))}
              </select>
            </label>
            {profile && (
              <label className="space-y-1">
                <span className="block text-[10px] font-bold uppercase tracking-widest text-white/40">Afterwards</span>
                <select
                  aria-label="Profile when it closes"
                  value={backProfile}
                  onChange={(e) => setBackProfile(e.target.value)}
                  className="w-full bg-surface border border-border rounded-lg px-3 py-2 text-xs"
                >
                  <option value="">The profile active before</option>
                  {profiles
                    ?.filter((p) => p.name !== profile)
                    .map((p) => (
                      <option key={p.name} value={p.name}>
                        {p.name}
                      </option>
                    ))}
                </select>
              </label>
            )}
          </div>
          <label className="flex items-center gap-3 text-xs">
            <input
              type="checkbox"
              checked={gameMode}
              onChange={(e) => setGameMode(e.target.checked)}
              className="h-3.5 w-3.5 accent-[var(--color-acid)]"
            />
            <span className="text-white/70">Game mode on every keyboard and keypad</span>
          </label>
          <div className="flex gap-2">
            <button
              onClick={() => void add()}
              disabled={busy || !canAdd}
              className="px-3 py-1.5 rounded-md bg-acid text-black text-[11px] font-bold uppercase tracking-widest disabled:opacity-40"
            >
              Save rule
            </button>
            <button
              onClick={() => setAdding(false)}
              className="px-3 py-1.5 rounded-md border border-border text-white/60 text-[11px] font-bold uppercase tracking-widest"
            >
              Cancel
            </button>
          </div>
        </div>
      )}

      {error && (
        <p role="alert" className="text-[11px] text-red-300">
          {error}
        </p>
      )}
    </section>
  );
}
