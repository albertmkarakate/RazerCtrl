import { useEffect, useRef, type PointerEvent } from 'react';

/**
 * An animated sketch of a lighting effect on a device's shape. It only approximates what the
 * LEDs do; nothing here talks to the device.
 */
export interface PreviewSettings {
  effect: string;
  color: string;
  speed: number; // 1 short ... 3 long
  direction: 'left' | 'right';
  brightness: number; // 0-100
  /** Per-key colours (effect "custom"): rows of "#rrggbb", one per LED of the device's matrix. */
  frame?: string[][];
}

/** A light. `led` is its [row, column] in a per-key frame, when that's known. */
export type Cell = { x: number; y: number; w: number; h: number; r: number; zone: string; led?: [number, number] };
export type Layout = { width: number; height: number; cells: Cell[]; body?: Path2D };

const PITCH = 12;
const KEY = 10;

function keyboardLayout(): Layout {
  const cells: Cell[] = [];
  for (let row = 0; row < 5; row++) {
    for (let col = 0; col < 15; col++) {
      cells.push({ x: 6 + col * PITCH, y: 6 + row * PITCH, w: KEY, h: KEY, r: 2, zone: 'matrix' });
    }
  }
  let x = 6;
  for (const units of [1.5, 1.5, 1.5, 6, 1.5, 1.5, 1.5]) {
    cells.push({ x, y: 6 + 5 * PITCH, w: units * PITCH - 2, h: KEY, r: 2, zone: 'matrix' });
    x += units * PITCH;
  }
  return { width: 15 * PITCH + 10, height: 6 * PITCH + 10, cells };
}

function keypadLayout(): Layout {
  const cells: Cell[] = [];
  for (let row = 0; row < 4; row++) {
    for (let col = 0; col < 5; col++) {
      // The rows of a gaming keypad step down towards the thumb.
      cells.push({ x: 6 + col * 14, y: 6 + row * 14 + (col === 0 ? 4 : 0), w: 12, h: 12, r: 3, zone: 'matrix' });
    }
  }
  cells.push({ x: 82, y: 50, w: 14, h: 22, r: 5, zone: 'matrix' }); // thumb key
  return { width: 104, height: 80, cells };
}

function mouseLayout(): Layout {
  const body = new Path2D();
  body.ellipse(30, 52, 26, 46, 0, 0, Math.PI * 2);
  const cells: Cell[] = [
    { x: 26, y: 16, w: 8, h: 16, r: 4, zone: 'scroll' },
    { x: 22, y: 62, w: 16, h: 16, r: 8, zone: 'logo' },
  ];
  // Underglow along both sides: only "All" reaches it.
  for (let i = 0; i < 6; i++) {
    const y = 34 + i * 9;
    const inset = Math.abs(i - 2.5) * 1.6;
    cells.push({ x: 4 + inset, y, w: 4, h: 7, r: 2, zone: 'underglow' });
    cells.push({ x: 52 - inset, y, w: 4, h: 7, r: 2, zone: 'underglow' });
  }
  return { width: 60, height: 104, cells, body };
}

function stripLayout(): Layout {
  const cells: Cell[] = [];
  for (let i = 0; i < 12; i++) cells.push({ x: 6 + i * PITCH, y: 6, w: KEY, h: KEY, r: 3, zone: 'matrix' });
  return { width: 12 * PITCH + 10, height: 22, cells };
}

/** A desktop's case from the front: the alien head, the ring around the ports, and the
 *  lettering down the side beside it. */
function pcLayout(): Layout {
  const body = new Path2D();
  body.roundRect(6, 4, 44, 104, 22);
  const cells: Cell[] = [{ x: 25, y: 22, w: 6, h: 7, r: 3, zone: 'head' }];
  // The ring: a tall loop of lights, 7 wide and 72 high, round at both ends.
  const [cx, top, bottom, radius] = [28, 18, 90, 7];
  const lengths = [Math.PI * radius, bottom - top, Math.PI * radius, bottom - top];
  const perimeter = lengths.reduce((a, b) => a + b, 0);
  const count = 34;
  for (let i = 0; i < count; i++) {
    let d = (i / count) * perimeter;
    let x: number;
    let y: number;
    if (d < lengths[0]) {
      const a = Math.PI + d / radius; // the top end, left to right
      [x, y] = [cx + radius * Math.cos(a), top + radius * Math.sin(a)];
    } else if ((d -= lengths[0]) < lengths[1]) {
      [x, y] = [cx + radius, top + d]; // down the right
    } else if ((d -= lengths[1]) < lengths[2]) {
      const a = d / radius; // the bottom end, right to left
      [x, y] = [cx + radius * Math.cos(a), bottom + radius * Math.sin(a)];
    } else {
      d -= lengths[2];
      [x, y] = [cx - radius, bottom - d]; // up the left
    }
    cells.push({ x: x - 1.2, y: y - 1.2, w: 2.4, h: 2.4, r: 1.2, zone: 'ring' });
  }
  for (let i = 0; i < 9; i++) cells.push({ x: 58, y: 30 + i * 6, w: 3, h: 4, r: 1, zone: 'lettering' });
  return { width: 66, height: 112, cells, body };
}

/** A gamepad from the front, lit like the GameSir T4 Kaleid: a strip down the outside of each grip
 *  (an upper and a lower light on each side) and the logo in the middle. */
function controllerLayout(): Layout {
  // One outline (the body is stroked, so overlapping shapes would show their seams).
  const body = new Path2D();
  body.moveTo(34, 9);
  body.lineTo(86, 9);
  body.bezierCurveTo(100, 9, 108, 18, 111, 32); // right shoulder
  body.bezierCurveTo(115, 50, 117, 70, 104, 74); // down the right grip
  body.bezierCurveTo(95, 77, 90, 66, 84, 56);
  body.bezierCurveTo(78, 50, 42, 50, 36, 56); // between the grips
  body.bezierCurveTo(30, 66, 25, 77, 16, 74);
  body.bezierCurveTo(3, 70, 5, 50, 9, 32); // up the left grip
  body.bezierCurveTo(12, 18, 20, 9, 34, 9);
  body.closePath();
  const cells: Cell[] = [
    { x: 13, y: 25, w: 4, h: 16, r: 2, zone: 'left' },
    { x: 11, y: 45, w: 4, h: 20, r: 2, zone: 'left' },
    { x: 103, y: 25, w: 4, h: 16, r: 2, zone: 'right' },
    { x: 105, y: 45, w: 4, h: 20, r: 2, zone: 'right' },
    { x: 54, y: 17, w: 12, h: 12, r: 6, zone: 'logo' },
  ];
  return { width: 120, height: 80, cells, body };
}

const layoutFor = (type: string): Layout => {
  const t = type.toLowerCase();
  if (t === 'pc') return pcLayout();
  if (t === 'controller') return controllerLayout();
  if (t === 'keyboard') return keyboardLayout();
  if (t === 'keypad') return keypadLayout();
  if (t === 'mouse') return mouseLayout();
  return stripLayout();
};

const hexToRgb = (hex: string): [number, number, number] => {
  const m = /^#?([0-9a-f]{6})$/i.exec(hex);
  const n = m ? parseInt(m[1], 16) : 0x22c55e;
  return [(n >> 16) & 255, (n >> 8) & 255, n & 255];
};

const hueToRgb = (h: number): [number, number, number] => {
  const f = (n: number) => {
    const k = (n + h / 30) % 12;
    return Math.round(255 * (0.5 - 0.5 * Math.max(-1, Math.min(k - 3, 9 - k, 1))));
  };
  return [f(0), f(8), f(4)];
};

/** Deterministic noise in [0, 1). */
const rand = (n: number) => {
  const x = Math.sin(n * 12.9898 + 78.233) * 43758.5453;
  return x - Math.floor(x);
};

export type Press = { cell: number; t0: number };

/** Colour and strength (0-1) of one cell at time t (seconds). */
export function shade(
  s: PreviewSettings,
  t: number,
  i: number,
  cell: Cell,
  layout: Layout,
  presses: Press[],
): [number, number, number, number] {
  const u = (cell.x + cell.w / 2) / layout.width;
  const base = hexToRgb(s.color);
  const glow = [0.5, 1.0, 1.5][Math.max(0, Math.min(2, s.speed - 1))];
  switch (s.effect) {
    case 'static':
      return [...base, 1];
    case 'spectrum':
      return [...hueToRgb((t * 36) % 360), 1];
    case 'wave': {
      const shift = s.direction === 'left' ? t * 0.35 : -t * 0.35;
      return [...hueToRgb((((u + shift) % 1) + 1) * 360 % 360), 1];
    }
    case 'breath':
      return [...base, 0.08 + 0.92 * (0.5 - 0.5 * Math.cos((t * Math.PI * 2) / 4))];
    case 'breath_random': {
      const cycle = Math.floor(t / 4);
      return [...hueToRgb((rand(cycle) * 360) | 0), 0.08 + 0.92 * (0.5 - 0.5 * Math.cos((t * Math.PI * 2) / 4))];
    }
    case 'starlight':
    case 'starlight_random': {
      const period = 1.6 + rand(i) * 2.8;
      const phase = (t + rand(i + 99) * period) % period;
      const k = phase < glow ? 1 - Math.abs(phase / glow - 0.5) * 2 : 0;
      const cycle = Math.floor((t + rand(i + 99) * period) / period);
      const color = s.effect === 'starlight' ? base : hueToRgb((rand(i * 31 + cycle) * 360) | 0);
      return [...color, k];
    }
    case 'reactive': {
      let k = 0;
      for (const p of presses) if (p.cell === i) k = Math.max(k, 1 - (t - p.t0) / glow);
      return [...base, Math.max(0, k)];
    }
    case 'custom': {
      const frame = s.frame;
      const cols = frame?.[0]?.length ?? 0;
      if (!frame || !cols) return [0, 0, 0, 0];
      // A light whose LED isn't known takes the frame's colours in reading order.
      const [row, col] = cell.led ?? [Math.floor(i / cols) % frame.length, i % cols];
      const colour = frame[row]?.[col];
      if (!colour) return [0, 0, 0, 0];
      const rgb = hexToRgb(colour);
      return [...rgb, Math.max(...rgb) > 0 ? 1 : 0];
    }
    case 'ripple': {
      let k = 0;
      for (const p of presses) {
        const c = layout.cells[p.cell];
        if (!c) continue;
        const d = Math.hypot(cell.x + cell.w / 2 - (c.x + c.w / 2), cell.y + cell.h / 2 - (c.y + c.h / 2));
        const age = t - p.t0;
        const ring = 1 - Math.abs(d - age * 70) / 9;
        k = Math.max(k, ring * Math.max(0, 1 - age / 1.6));
      }
      return [...base, Math.max(0, k)];
    }
    case 'onboard':
      // The keyboard's own effect isn't known here: a dim, slow rainbow stands in for it.
      return [...hueToRgb((((u - t * 0.08) % 1) + 1) * 360 % 360), 0.45];
    default: // none
      return [0, 0, 0, 0];
  }
}

interface Props {
  type: string;
  /** Lighting zone being changed; other zones are drawn unlit. "matrix" or null is everything. */
  zone: string | null;
  settings: PreviewSettings;
}

export function LightingPreview({ type, zone, settings }: Props) {
  const wrap = useRef<HTMLDivElement>(null);
  const canvas = useRef<HTMLCanvasElement>(null);
  const settingsRef = useRef(settings);
  settingsRef.current = settings;
  const zoneRef = useRef(zone);
  zoneRef.current = zone;
  const presses = useRef<Press[]>([]);
  const lastPointer = useRef(-10);
  const epoch = useRef(performance.now());
  const redraw = useRef<(() => void) | null>(null);
  const now = () => (performance.now() - epoch.current) / 1000;

  useEffect(() => {
    const el = canvas.current;
    const box = wrap.current;
    if (!el || !box) return;
    const ctx = el.getContext('2d');
    if (!ctx) return;
    const layout = layoutFor(type);
    const reduced = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
    let scale = 1;
    let frame = 0;
    let lastAuto = 0;

    const resize = () => {
      const maxHeight = 240;
      scale = Math.min(box.clientWidth / layout.width, maxHeight / layout.height);
      const dpr = window.devicePixelRatio || 1;
      el.style.width = `${layout.width * scale}px`;
      el.style.height = `${layout.height * scale}px`;
      el.width = Math.round(layout.width * scale * dpr);
      el.height = Math.round(layout.height * scale * dpr);
      ctx.setTransform(scale * dpr, 0, 0, scale * dpr, 0, 0);
    };

    const draw = (t: number) => {
      const s = settingsRef.current;
      const z = zoneRef.current;
      const level = Math.max(0, Math.min(100, s.brightness)) / 100;
      ctx.clearRect(0, 0, layout.width, layout.height);
      if (layout.body) {
        ctx.fillStyle = '#121419';
        ctx.fill(layout.body);
        ctx.strokeStyle = 'rgba(255,255,255,0.08)';
        ctx.lineWidth = 0.6;
        ctx.stroke(layout.body);
      }
      // Reactive and ripple need key presses: make some when the pointer isn't doing it.
      if ((s.effect === 'reactive' || s.effect === 'ripple') && t - lastPointer.current > 2 && t - lastAuto > 0.55) {
        lastAuto = t;
        presses.current.push({ cell: Math.floor(Math.random() * layout.cells.length), t0: t });
      }
      presses.current = presses.current.filter((p) => t - p.t0 < 2);
      layout.cells.forEach((cell, i) => {
        ctx.beginPath();
        ctx.roundRect(cell.x, cell.y, cell.w, cell.h, cell.r);
        ctx.fillStyle = '#1b1e24';
        ctx.fill();
        const active = !z || z === 'matrix' || cell.zone === z;
        if (!active) {
          ctx.strokeStyle = 'rgba(255,255,255,0.06)';
          ctx.lineWidth = 0.5;
          ctx.stroke();
          return;
        }
        const [r, g, b, k] = shade(s, t, i, cell, layout, presses.current);
        const a = k * level;
        if (a <= 0.01) return;
        ctx.fillStyle = `rgba(${r},${g},${b},${a})`;
        ctx.shadowColor = `rgba(${r},${g},${b},${a * 0.9})`;
        ctx.shadowBlur = 4 * scale;
        ctx.fill();
        ctx.shadowBlur = 0;
      });
    };

    resize();
    // With reduced motion, one still frame is drawn whenever something changes.
    redraw.current = reduced ? () => draw(1.2) : null;
    const observer = new ResizeObserver(() => {
      resize();
      redraw.current?.();
    });
    observer.observe(box);
    const loop = () => {
      draw(now());
      frame = requestAnimationFrame(loop);
    };
    if (reduced) draw(1.2);
    else frame = requestAnimationFrame(loop);
    return () => {
      cancelAnimationFrame(frame);
      observer.disconnect();
      redraw.current = null;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [type]);

  useEffect(() => redraw.current?.(), [settings, zone]);

  const onPointer = (e: PointerEvent<HTMLCanvasElement>) => {
    const s = settingsRef.current;
    if (s.effect !== 'reactive' && s.effect !== 'ripple') return;
    const el = canvas.current;
    if (!el) return;
    const rect = el.getBoundingClientRect();
    const layout = layoutFor(type);
    const x = ((e.clientX - rect.left) / rect.width) * layout.width;
    const y = ((e.clientY - rect.top) / rect.height) * layout.height;
    const i = layout.cells.findIndex((c) => x >= c.x && x <= c.x + c.w && y >= c.y && y <= c.y + c.h);
    if (i < 0) return;
    const t = now();
    lastPointer.current = t;
    const recent = presses.current.find((p) => p.cell === i && t - p.t0 < 0.15);
    if (!recent) presses.current.push({ cell: i, t0: t });
  };
  return (
    <div ref={wrap} className="flex w-full justify-center">
      <canvas ref={canvas} onPointerMove={onPointer} onPointerDown={onPointer} className="touch-none" aria-hidden="true" />
    </div>
  );
}
