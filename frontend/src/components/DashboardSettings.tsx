import {
  CARDS,
  LEVELS,
  STAT_ITEMS,
  itemsFor,
  toggleItem,
  updateDashboard,
  useDashboardSettings,
  type Level,
} from '../data/dashboard';
import { useSystemStats } from '../data/systemStats';
import { formatBytes } from './SystemStatsCard';

/** An on/off switch with its label and a line saying what it does. */
function Toggle({ label, hint, checked, onChange }: { label: string; hint: string; checked: boolean; onChange: (on: boolean) => void }) {
  return (
    <label className="flex items-start gap-3 rounded-lg border border-border bg-surface/60 p-3 cursor-pointer hover:border-white/20 transition-colors">
      <input
        type="checkbox"
        checked={checked}
        onChange={(e) => onChange(e.target.checked)}
        className="mt-0.5 h-4 w-4 shrink-0 accent-[var(--color-acid)]"
      />
      <span className="min-w-0">
        <span className="block text-xs font-bold">{label}</span>
        <span className="block text-[11px] text-white/40 leading-snug mt-0.5">{hint}</span>
      </span>
    </label>
  );
}

function Section({ id, title, hint, children }: { id: string; title: string; hint: string; children: React.ReactNode }) {
  return (
    <section aria-labelledby={id} className="space-y-4">
      <div>
        <h2 id={id} className="text-sm font-bold uppercase tracking-widest">
          {title}
        </h2>
        <p className="text-xs text-white/40 mt-1">{hint}</p>
      </div>
      {children}
    </section>
  );
}

/** The System page's Dashboard tab: which cards show, how much System Performance shows, and
 * which drives it lists. Changes show at once and are remembered in this browser. */
export function DashboardSettingsPanel() {
  const settings = useDashboardSettings();
  const items = itemsFor(settings);
  const { stats } = useSystemStats();
  const drives = stats?.drives ?? null;

  const setLevel = (level: Level) =>
    // Custom starts from what the card shows now.
    updateDashboard(level === 'custom' && settings.level !== 'custom' ? { level, custom: [...items] } : { level });

  return (
    <div className="space-y-10">
      <Section id="dashboard-cards" title="Cards" hint="What the dashboard shows. The setup notice still shows when something needs fixing.">
        <div className="grid sm:grid-cols-2 gap-3">
          {CARDS.map((c) => (
            <Toggle
              key={c.id}
              label={c.label}
              hint={c.hint}
              checked={settings.cards[c.id]}
              onChange={(on) => updateDashboard({ cards: { ...settings.cards, [c.id]: on } })}
            />
          ))}
        </div>
      </Section>

      <Section
        id="dashboard-detail"
        title="System performance"
        hint="How much the System Performance card shows. Ticking a reading below makes your own Custom set."
      >
        <div role="radiogroup" aria-label="Detail" className="grid sm:grid-cols-2 lg:grid-cols-4 gap-3">
          {LEVELS.map((l) => {
            const on = settings.level === l.id;
            return (
              <button
                key={l.id}
                role="radio"
                aria-checked={on}
                onClick={() => setLevel(l.id)}
                className={`text-left rounded-lg border p-3 transition-colors ${
                  on ? 'border-acid bg-acid/10' : 'border-border bg-surface/60 hover:border-white/20'
                }`}
              >
                <span className={`block text-xs font-bold uppercase tracking-widest ${on ? 'text-acid' : ''}`}>{l.label}</span>
                <span className="block text-[11px] text-white/40 leading-snug mt-1">{l.hint}</span>
              </button>
            );
          })}
        </div>
        <fieldset className="grid sm:grid-cols-2 gap-3">
          <legend className="sr-only">Readings</legend>
          {STAT_ITEMS.map((i) => (
            <Toggle
              key={i.id}
              label={i.label}
              hint={i.hint}
              checked={items.has(i.id)}
              onChange={(on) => updateDashboard(toggleItem(settings, i.id, on))}
            />
          ))}
        </fieldset>
      </Section>

      <Section
        id="dashboard-drives"
        title="Drives"
        hint="Which drives the System Performance card lists, when it shows drives. Drives plugged in later show up."
      >
        {drives === null ? (
          <div className="h-16 rounded-lg bg-white/5 animate-pulse" />
        ) : drives.length === 0 ? (
          <p className="text-xs text-white/40">This computer doesn’t report any drives.</p>
        ) : (
          <div className="grid sm:grid-cols-2 gap-3">
            {drives.map((d) => {
              const mounts = (d.filesystems ?? []).map((f) => f.mount).join(', ');
              return (
                <Toggle
                  key={d.id ?? d.name}
                  label={d.name}
                  hint={[d.size ? formatBytes(d.size) : null, mounts || 'Not mounted'].filter(Boolean).join(' · ')}
                  checked={!settings.hiddenDrives.includes(d.id)}
                  onChange={(on) =>
                    updateDashboard({
                      hiddenDrives: on
                        ? settings.hiddenDrives.filter((id) => id !== d.id)
                        : [...settings.hiddenDrives, d.id],
                    })
                  }
                />
              );
            })}
          </div>
        )}
      </Section>
    </div>
  );
}
