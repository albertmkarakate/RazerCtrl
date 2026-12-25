import { useRef, type ReactNode } from 'react';
import { motion } from 'motion/react';

export interface TabItem<T extends string> {
  id: T;
  label: string;
  /** Shown after the label, e.g. a count of problems. */
  badge?: ReactNode;
}

/** A row of tabs (the ARIA tab pattern): click one, or move with the arrow keys, Home and End.
 * The panel it controls is `${idPrefix}-panel-${id}`; see TabPanel. */
export function Tabs<T extends string>({
  label,
  idPrefix,
  tabs,
  current,
  onChange,
}: {
  label: string;
  idPrefix: string;
  tabs: TabItem<T>[];
  current: T;
  onChange: (tab: T) => void;
}) {
  const refs = useRef<Record<string, HTMLButtonElement | null>>({});

  const onKeyDown = (e: React.KeyboardEvent) => {
    const i = tabs.findIndex((t) => t.id === current);
    const next =
      e.key === 'ArrowRight' ? (i + 1) % tabs.length
      : e.key === 'ArrowLeft' ? (i - 1 + tabs.length) % tabs.length
      : e.key === 'Home' ? 0
      : e.key === 'End' ? tabs.length - 1
      : null;
    if (next == null) return;
    e.preventDefault();
    onChange(tabs[next].id);
    refs.current[tabs[next].id]?.focus();
  };

  return (
    <div role="tablist" aria-label={label} onKeyDown={onKeyDown} className="flex gap-8 border-b border-border">
      {tabs.map((t) => {
        const on = t.id === current;
        return (
          <button
            key={t.id}
            ref={(el) => {
              refs.current[t.id] = el;
            }}
            role="tab"
            id={`${idPrefix}-tab-${t.id}`}
            aria-selected={on}
            aria-controls={`${idPrefix}-panel-${t.id}`}
            tabIndex={on ? 0 : -1}
            onClick={() => onChange(t.id)}
            className={`relative pb-3 flex items-center gap-2 font-display font-bold text-xs uppercase tracking-[0.2em] transition-colors ${
              on ? 'text-acid' : 'text-white/40 hover:text-white/80'
            }`}
          >
            {t.label}
            {t.badge}
            {on && <motion.div layoutId={`${idPrefix}-tab-active`} className="absolute -bottom-px left-0 right-0 h-0.5 bg-acid shadow-neon" />}
          </button>
        );
      })}
    </div>
  );
}

export function TabPanel({
  idPrefix,
  tab,
  className,
  children,
}: {
  idPrefix: string;
  tab: string;
  className?: string;
  children: ReactNode;
}) {
  return (
    <div role="tabpanel" id={`${idPrefix}-panel-${tab}`} aria-labelledby={`${idPrefix}-tab-${tab}`} className={className}>
      {children}
    </div>
  );
}

/** A tab remembered between visits, in localStorage under `key`. */
export function savedTab<T extends string>(key: string, tabs: readonly { id: T }[], fallback: T): T {
  try {
    const saved = localStorage.getItem(key);
    if (saved && tabs.some((t) => t.id === saved)) return saved as T;
  } catch {
    // storage can be off
  }
  return fallback;
}

/** Remembers `tab`; the first tab (`fallback`) is the usual one, so nothing is kept for it. */
export function saveTab(key: string, tab: string, fallback: string) {
  try {
    if (tab === fallback) localStorage.removeItem(key);
    else localStorage.setItem(key, tab);
  } catch {
    // storage can be off
  }
}
