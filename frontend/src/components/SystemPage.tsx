import React, { useRef, useState } from 'react';
import { motion } from 'motion/react';
import { Check, CircleCheck, CircleX, Copy, Info, RefreshCw, Terminal, TriangleAlert } from 'lucide-react';
import type { Health, SystemCheck, SystemInfo } from '../api';
import { DashboardSettingsPanel } from './DashboardSettings';
import { CtrlLogo } from './Logo';
import { ThemePicker } from './ThemePicker';

export type SystemTab = 'setup' | 'appearance' | 'dashboard' | 'about';
export const SYSTEM_TABS: { id: SystemTab; label: string; hint: string }[] = [
  { id: 'setup', label: 'Setup', hint: 'Checks that this computer is set up for the Ctrl app' },
  { id: 'appearance', label: 'Appearance', hint: 'The app’s colours' },
  { id: 'dashboard', label: 'Dashboard', hint: 'What the dashboard shows' },
  { id: 'about', label: 'About', hint: 'The app, its backend and this computer' },
];
/** The tab the System page opened on last. */
export const SYSTEM_TAB_KEY = 'razerctrl.systemTab';

export function savedSystemTab(): SystemTab {
  try {
    const saved = localStorage.getItem(SYSTEM_TAB_KEY);
    return SYSTEM_TABS.some((t) => t.id === saved) ? (saved as SystemTab) : 'setup';
  } catch {
    return 'setup';
  }
}

export function saveSystemTab(tab: SystemTab) {
  try {
    if (tab === 'setup') localStorage.removeItem(SYSTEM_TAB_KEY);
    else localStorage.setItem(SYSTEM_TAB_KEY, tab);
  } catch {
    // Storage disabled: the page opens on Setup next time.
  }
}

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

export const problemCount = (checks: SystemCheck[] | null) =>
  (checks ?? []).filter((c) => c.status === 'warn' || c.status === 'fail').length;

function SetupChecks({ checks, error }: { checks: SystemCheck[] | null; error: string | null }) {
  const problems = problemCount(checks);
  if (error && !checks) {
    return <div className="rounded-xl border border-red-500/30 bg-red-500/10 p-6 text-sm text-red-300">{error}</div>;
  }
  if (!checks) {
    return (
      <div className="space-y-4">
        {[0, 1, 2].map((i) => (
          <div key={i} className="glass-card h-24 animate-pulse bg-white/5" />
        ))}
      </div>
    );
  }
  return (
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
            {problems === 0 ? 'All set' : `${problems} ${problems === 1 ? 'thing needs' : 'things need'} attention`}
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
  );
}

function About({ health, info }: { health: Health | null; info: SystemInfo | null }) {
  const rows: [string, React.ReactNode][] = [
    [
      'Devices',
      !health
        ? 'Connecting…'
        : health.mode === 'mock'
          ? 'Mock devices: OpenRazer isn’t available, so no hardware changes'
          : health.daemon
            ? 'OpenRazer daemon, connected'
            : 'OpenRazer daemon, not running',
    ],
    ['Backend', <code key="b" className="font-mono text-[11px]">{window.location.origin}</code>],
    ['Settings', info?.config_dir ? <code key="s" className="font-mono text-[11px]">{info.config_dir}</code> : '—'],
    ['Computer', info ? `${info.hostname} · ${info.os}` : '—'],
    ['Kernel', info ? `Linux ${info.kernel}` : '—'],
    ['Signed in as', info?.user ?? '—'],
  ];
  return (
    <div className="space-y-8">
      <div className="flex items-center gap-6">
        <CtrlLogo size={40} />
        <p className="text-xs text-white/40 leading-relaxed max-w-md">
          Lighting, buttons, macros, profiles and sound for your gaming gear on Linux: Razer devices through OpenRazer, plus
          the keyboards, controllers and case lights it drives itself.
        </p>
      </div>
      <dl className="divide-y divide-border rounded-xl border border-border bg-surface/60">
        {rows.map(([label, value]) => (
          <div key={label} className="flex items-baseline justify-between gap-6 px-5 py-3">
            <dt className="text-[10px] font-bold uppercase tracking-widest text-white/40">{label}</dt>
            <dd className="text-xs text-white/80 text-right min-w-0 truncate">{value}</dd>
          </div>
        ))}
      </dl>
    </div>
  );
}

/** The System page: setup checks, appearance, the dashboard's contents and about, in tabs. */
export function SystemPage({
  checks,
  error,
  loading,
  onRefresh,
  tab,
  onTab,
  health,
  info,
}: {
  checks: SystemCheck[] | null;
  error: string | null;
  loading: boolean;
  onRefresh: () => void;
  tab: SystemTab;
  onTab: (tab: SystemTab) => void;
  health: Health | null;
  info: SystemInfo | null;
}) {
  const problems = problemCount(checks);
  const tabRefs = useRef<Record<string, HTMLButtonElement | null>>({});
  const current = SYSTEM_TABS.find((t) => t.id === tab) ?? SYSTEM_TABS[0];

  // Arrow keys move between tabs, as in any tab list.
  const onKeyDown = (e: React.KeyboardEvent) => {
    const i = SYSTEM_TABS.findIndex((t) => t.id === tab);
    const next =
      e.key === 'ArrowRight' ? (i + 1) % SYSTEM_TABS.length
      : e.key === 'ArrowLeft' ? (i - 1 + SYSTEM_TABS.length) % SYSTEM_TABS.length
      : e.key === 'Home' ? 0
      : e.key === 'End' ? SYSTEM_TABS.length - 1
      : null;
    if (next == null) return;
    e.preventDefault();
    onTab(SYSTEM_TABS[next].id);
    tabRefs.current[SYSTEM_TABS[next].id]?.focus();
  };

  return (
    <div className="p-8 space-y-8 max-w-4xl">
      <div className="flex justify-between items-end gap-6">
        <div>
          <h1 className="text-4xl font-display font-bold tracking-tight">SYSTEM</h1>
          <p className="text-white/40 text-sm mt-1">{current.hint}</p>
        </div>
        {tab === 'setup' && (
          <button
            onClick={onRefresh}
            disabled={loading}
            className="px-4 py-2 rounded-lg border border-white/10 text-xs font-bold uppercase tracking-widest text-white/60 hover:text-acid hover:border-acid/40 transition-all flex items-center gap-2 disabled:opacity-50"
          >
            <RefreshCw size={14} className={loading ? 'animate-spin' : ''} />
            Check again
          </button>
        )}
      </div>

      <div role="tablist" aria-label="System" onKeyDown={onKeyDown} className="flex gap-8 border-b border-border">
        {SYSTEM_TABS.map((t) => {
          const on = t.id === tab;
          return (
            <button
              key={t.id}
              ref={(el) => {
                tabRefs.current[t.id] = el;
              }}
              role="tab"
              id={`system-tab-${t.id}`}
              aria-selected={on}
              aria-controls={`system-panel-${t.id}`}
              tabIndex={on ? 0 : -1}
              onClick={() => onTab(t.id)}
              className={`relative pb-3 flex items-center gap-2 font-display font-bold text-xs uppercase tracking-[0.2em] transition-colors ${
                on ? 'text-acid' : 'text-white/40 hover:text-white/80'
              }`}
            >
              {t.label}
              {t.id === 'setup' && problems > 0 && (
                <span className="min-w-4 h-4 px-1 rounded-full bg-amber-300 text-charcoal text-[9px] font-bold tracking-normal flex items-center justify-center">
                  {problems}
                  <span className="sr-only">{problems === 1 ? ' problem' : ' problems'}</span>
                </span>
              )}
              {on && <motion.div layoutId="system-tab-active" className="absolute -bottom-px left-0 right-0 h-0.5 bg-acid shadow-neon" />}
            </button>
          );
        })}
      </div>

      <div role="tabpanel" id={`system-panel-${tab}`} aria-labelledby={`system-tab-${tab}`} className="space-y-8">
        {tab === 'setup' ? (
          <SetupChecks checks={checks} error={error} />
        ) : tab === 'appearance' ? (
          <ThemePicker />
        ) : tab === 'dashboard' ? (
          <DashboardSettingsPanel />
        ) : (
          <About health={health} info={info} />
        )}
      </div>
    </div>
  );
}
