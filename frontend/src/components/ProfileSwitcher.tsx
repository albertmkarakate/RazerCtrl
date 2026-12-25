import { useEffect, useRef, useState } from 'react';
import { Check, ChevronDown, Layers, Settings2 } from 'lucide-react';
import type { Device } from '../api';
import { applyProfile, applySummary, connectedDevice, profileColours, useProfiles } from '../data/profiles';

type Status = { kind: 'ok' | 'info' | 'error'; text: string } | null;
const errorText = (e: unknown) => (e instanceof Error ? e.message : String(e));

/**
 * The top bar's profile menu: shows the profile applied last, and switches to another without
 * opening the Profiles page. A profile none of whose devices is connected can't be picked.
 */
export function ProfileSwitcher({ devices, onManage }: { devices: Device[] | null; onManage: () => void }) {
  const { profiles, active } = useProfiles();
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState<string | null>(null);
  const [status, setStatus] = useState<Status>(null);
  const root = useRef<HTMLDivElement>(null);
  const button = useRef<HTMLButtonElement>(null);
  const menu = useRef<HTMLDivElement>(null);
  const current = profiles?.find((p) => p.name === active?.name);

  const items = () => Array.from(menu.current?.querySelectorAll<HTMLElement>('[role^="menuitem"]:not([aria-disabled="true"])') ?? []);
  const close = (focusButton = true) => {
    setOpen(false);
    if (focusButton) button.current?.focus();
  };

  // On opening, focus the profile in use (or the first one); a click elsewhere closes the menu.
  useEffect(() => {
    if (!open) return;
    const list = items();
    (list.find((el) => el.getAttribute('aria-checked') === 'true') ?? list[0])?.focus();
    const outside = (e: MouseEvent) => {
      if (!root.current?.contains(e.target as Node)) setOpen(false);
    };
    document.addEventListener('mousedown', outside);
    return () => document.removeEventListener('mousedown', outside);
  }, [open]);

  // A result shows for a few seconds.
  useEffect(() => {
    if (!status) return;
    const t = setTimeout(() => setStatus(null), status.kind === 'ok' ? 4000 : 8000);
    return () => clearTimeout(t);
  }, [status]);

  const onMenuKey = (e: React.KeyboardEvent) => {
    const list = items();
    const i = list.indexOf(document.activeElement as HTMLElement);
    const to =
      e.key === 'ArrowDown' ? list[(i + 1) % list.length]
      : e.key === 'ArrowUp' ? list[(i - 1 + list.length) % list.length]
      : e.key === 'Home' ? list[0]
      : e.key === 'End' ? list[list.length - 1]
      : null;
    if (to) {
      e.preventDefault();
      to.focus();
    } else if (e.key === 'Escape') {
      e.preventDefault();
      close();
    } else if (e.key === 'Tab') {
      setOpen(false);
    }
  };

  const apply = async (name: string) => {
    // Applying the profile in use again puts back anything changed since.
    close();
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

  const label = busy ? `Applying ${busy}…` : (current?.name ?? (profiles?.length ? 'No profile' : 'Profiles'));
  return (
    <div ref={root} className="relative flex items-center gap-3">
      {status && (
        <p
          role="status"
          className={`hidden xl:block max-w-xs truncate text-[10px] ${status.kind === 'ok' ? 'text-acid' : status.kind === 'info' ? 'text-amber-200' : 'text-red-300'}`}
          title={status.text}
        >
          {status.text}
        </p>
      )}
      <button
        ref={button}
        aria-haspopup="menu"
        aria-expanded={open}
        aria-controls="profile-menu"
        aria-label={`Profile: ${current?.name ?? 'none applied'}`}
        disabled={!!busy}
        onClick={() => setOpen((o) => !o)}
        onKeyDown={(e) => {
          if (e.key === 'ArrowDown' && !open) {
            e.preventDefault();
            setOpen(true);
          }
        }}
        className={`flex items-center gap-2 h-8 pl-2.5 pr-2 rounded-lg border text-[11px] font-bold transition-colors disabled:opacity-60 ${
          open ? 'border-acid/50 bg-acid/10 text-acid' : 'border-border bg-surface/60 text-white/70 hover:text-white hover:border-white/20'
        }`}
      >
        {current ? (
          <span
            aria-hidden
            className="h-3 w-3 shrink-0 rounded-full"
            style={{ background: `linear-gradient(135deg, ${[...profileColours(current), '#1d2026'].slice(0, 4).join(', ')})` }}
          />
        ) : (
          <Layers size={13} className="text-white/40" aria-hidden />
        )}
        <span className="max-w-[10rem] truncate">{label}</span>
        <ChevronDown size={13} className={`text-white/40 transition-transform ${open ? 'rotate-180' : ''}`} aria-hidden />
      </button>

      {open && (
        <div
          ref={menu}
          id="profile-menu"
          role="menu"
          aria-label="Profiles"
          onKeyDown={onMenuKey}
          className="absolute right-0 top-full mt-2 w-72 z-50 rounded-xl border border-border bg-surface/95 backdrop-blur-xl shadow-2xl p-1.5"
        >
          {profiles === null ? (
            <p className="px-3 py-2 text-xs text-white/40">Loading profiles…</p>
          ) : profiles.length === 0 ? (
            <p className="px-3 py-2 text-xs text-white/40 leading-relaxed">
              No profiles yet. Save one on the Profiles page to switch setups from here.
            </p>
          ) : (
            profiles.map((p) => {
              const reachable = p.devices.some((e) => connectedDevice(e, devices));
              const on = p.name === current?.name;
              return (
                <button
                  key={p.name}
                  role="menuitemradio"
                  aria-checked={on}
                  aria-disabled={!reachable}
                  tabIndex={-1}
                  title={reachable ? (on ? `Apply “${p.name}” again` : `Apply “${p.name}”`) : 'None of its devices are connected'}
                  onClick={() => reachable && void apply(p.name)}
                  className={`w-full flex items-center gap-3 rounded-lg px-3 py-2 text-left text-xs outline-none transition-colors ${
                    reachable ? 'hover:bg-white/5 focus:bg-white/10' : 'opacity-40 cursor-not-allowed'
                  } ${on ? 'text-acid' : ''}`}
                >
                  <span
                    aria-hidden
                    className="h-3 w-3 shrink-0 rounded-full"
                    style={{ background: profileColours(p)[0] ?? '#2a2d33' }}
                  />
                  <span className="flex-1 truncate">{p.name}</span>
                  {on && <Check size={13} aria-hidden />}
                </button>
              );
            })
          )}
          <div role="separator" className="my-1.5 h-px bg-border" />
          <button
            role="menuitem"
            tabIndex={-1}
            onClick={() => {
              close(false);
              onManage();
            }}
            className="w-full flex items-center gap-3 rounded-lg px-3 py-2 text-left text-xs text-white/60 outline-none hover:bg-white/5 focus:bg-white/10 hover:text-white"
          >
            <Settings2 size={13} aria-hidden />
            Manage profiles…
          </button>
        </div>
      )}
    </div>
  );
}
