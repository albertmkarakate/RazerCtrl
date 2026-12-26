import { useEffect, useState } from 'react';
import { CircleCheck, CircleDashed, CircleX, FlaskConical, PowerOff } from 'lucide-react';
import { api, type EnginePart } from '../api';

const STATES: Record<EnginePart['state'], { icon: React.ElementType; tone: string; word: string }> = {
  ok: { icon: CircleCheck, tone: 'text-acid', word: 'Working' },
  idle: { icon: CircleDashed, tone: 'text-white/40', word: 'Not connected' },
  off: { icon: PowerOff, tone: 'text-white/40', word: 'Off' },
  problem: { icon: CircleX, tone: 'text-amber-300', word: 'Needs attention' },
  mock: { icon: FlaskConical, tone: 'text-sky-300', word: 'Mock' },
};

function Part({ part }: { part: EnginePart }) {
  const { icon: Icon, tone, word } = STATES[part.state];
  return (
    <li className="flex gap-4 px-5 py-4">
      <Icon size={18} className={`${tone} shrink-0 mt-0.5`} />
      <div className="flex-1 min-w-0 space-y-1">
        <div className="flex items-baseline justify-between gap-4">
          <h3 className="text-sm font-bold">
            {part.name}
            {part.service && <span className="font-normal text-white/40"> · {part.service}</span>}
          </h3>
          <span className={`shrink-0 text-[10px] font-bold uppercase tracking-widest ${tone}`}>{word}</span>
        </div>
        {part.devices.length > 0 && <p className="text-xs text-white/85 leading-relaxed">{part.devices.join(', ')}</p>}
        {part.detail && <p className="text-xs text-white/40 leading-relaxed">{part.detail}</p>}
      </div>
    </li>
  );
}

function Group({ title, hint, parts }: { title: string; hint: string; parts: EnginePart[] }) {
  if (!parts.length) return null;
  return (
    <section className="space-y-3">
      <div>
        <h2 className="text-xs font-bold uppercase tracking-widest">{title}</h2>
        <p className="text-xs text-white/40 mt-1">{hint}</p>
      </div>
      <ul className="divide-y divide-border rounded-xl border border-border bg-surface/60">
        {parts.map((part) => (
          <Part key={part.id} part={part} />
        ))}
      </ul>
    </section>
  );
}

/** What drives each device: the parts inside the app, and the programs it works through.
 *  Polls every 5 s, so plugging something in shows. */
export function EnginePanel() {
  const [parts, setParts] = useState<EnginePart[] | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    const load = () =>
      api
        .getEngine()
        .then((p) => !cancelled && (setParts(p), setError(null)))
        .catch((e) => !cancelled && setError(e instanceof Error ? e.message : String(e)));
    void load();
    const timer = setInterval(load, 5000);
    return () => {
      cancelled = true;
      clearInterval(timer);
    };
  }, []);

  if (error && !parts)
    return <div className="rounded-xl border border-red-500/30 bg-red-500/10 p-6 text-sm text-red-300">{error}</div>;
  if (!parts) return <div className="glass-card h-48 animate-pulse bg-white/5" />;
  return (
    <>
      <Group
        title="Inside the Ctrl app"
        hint="These reach the hardware themselves, with no other program in between."
        parts={parts.filter((p) => !p.service)}
      />
      <Group
        title="Through other programs"
        hint="You set these in the Ctrl app, and another program or the kernel does the work."
        parts={parts.filter((p) => p.service)}
      />
    </>
  );
}
