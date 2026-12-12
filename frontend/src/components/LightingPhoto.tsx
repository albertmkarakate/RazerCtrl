import { useEffect, useRef, useState, type Key, type PointerEvent } from 'react';
import { catalogEntryFor, photoFor, type CatalogDevice } from '../data/catalog';
import { LIGHT_MAPS, type Area, type LightMap } from '../data/lightMaps';
import { featherStyle } from './DevicePhoto';
import { LightingPreview, shade, type Cell, type Layout, type PreviewSettings, type Press } from './LightingPreview';

/**
 * A lighting effect on the device's own render. The render's lit parts are found by colour,
 * dimmed to look unlit, and relit each frame in the effect's colours. Like the sketch, it only
 * approximates what the LEDs do; nothing here talks to the device.
 */

/** Longest side of the working copy of a render, in px. */
const WORK = 560;
/** Layout units across the render, so effects move at the same pace as in the sketch. */
const UNITS = 190;
/** Room left around the device, so the feathered edges don't fade it. */
const PAD = 0.12;
/** Lit pixels are the strongly coloured ones: their brightest and dimmest channels differ by more than this. */
const LIT_FROM = 14;

type Light = Cell & { mask: HTMLCanvasElement; left: number; top: number };

interface Scene {
  width: number;
  height: number;
  /** The render with its lights off. */
  base: HTMLCanvasElement;
  lights: Light[];
  layout: Layout;
}

const clamp01 = (v: number) => Math.max(0, Math.min(1, v));
const inside = (x: number, y: number, a: Area) => x >= a.x && x <= a.x + a.w && y >= a.y && y <= a.y + a.h;

function canvasOf(width: number, height: number) {
  const c = document.createElement('canvas');
  c.width = Math.max(1, Math.round(width));
  c.height = Math.max(1, Math.round(height));
  return c;
}

const context = (c: HTMLCanvasElement) => c.getContext('2d', { willReadFrequently: true })!;

/** The part of the render the device takes up, with some room around it, in %. */
function contentBox(img: HTMLImageElement): Area {
  const size = 128;
  const probe = canvasOf(size, size);
  const ctx = context(probe);
  ctx.drawImage(img, 0, 0, size, size);
  const { data } = ctx.getImageData(0, 0, size, size);
  let x0 = size;
  let y0 = size;
  let x1 = -1;
  let y1 = -1;
  for (let y = 0; y < size; y++) {
    for (let x = 0; x < size; x++) {
      const o = (y * size + x) * 4;
      if (data[o + 3] > 20 && Math.max(data[o], data[o + 1], data[o + 2]) > 16) {
        x0 = Math.min(x0, x);
        y0 = Math.min(y0, y);
        x1 = Math.max(x1, x);
        y1 = Math.max(y1, y);
      }
    }
  }
  if (x1 < 0) return { x: 0, y: 0, w: 100, h: 100 };
  const pad = Math.max(x1 - x0, y1 - y0) * PAD;
  const left = Math.max(0, x0 - pad);
  const top = Math.max(0, y0 - pad);
  const right = Math.min(size, x1 + 1 + pad);
  const bottom = Math.min(size, y1 + 1 + pad);
  const pct = (v: number) => (v / size) * 100;
  return { x: pct(left), y: pct(top), w: pct(right - left), h: pct(bottom - top) };
}

function buildScene(img: HTMLImageElement, entry: CatalogDevice, map: LightMap): Scene {
  const crop = contentBox(img);
  const sx = (crop.x / 100) * img.naturalWidth;
  const sy = (crop.y / 100) * img.naturalHeight;
  const sw = (crop.w / 100) * img.naturalWidth;
  const sh = (crop.h / 100) * img.naturalHeight;
  const k = WORK / Math.max(sw, sh);
  const width = Math.round(sw * k);
  const height = Math.round(sh * k);

  const base = canvasOf(width, height);
  const ctx = context(base);
  ctx.drawImage(img, sx, sy, sw, sh, 0, 0, width, height);
  const image = ctx.getImageData(0, 0, width, height);
  const px = image.data;

  // Working px <-> % of the render.
  const pctX = (x: number) => crop.x + ((x + 0.5) / width) * crop.w;
  const pctY = (y: number) => crop.y + ((y + 0.5) / height) * crop.h;
  const toX = (p: number) => ((p - crop.x) / crop.w) * width;
  const toY = (p: number) => ((p - crop.y) / crop.h) * height;
  const fallbackZone = map.zone ?? 'matrix';
  const zoneAt = (x: number, y: number) => map.regions?.find((r) => inside(x, y, r))?.zone ?? fallbackZone;

  // Each light grows from a seed: a key's hotspot, or a point of a grid.
  type Seed = { x: number; y: number; zone: string };
  let seeds: Seed[];
  if (map.keys) {
    seeds = entry.hotspots
      .filter((h) => map.keys!.includes(h.id))
      .map((h) => ({ x: toX(h.x), y: toY(h.y), zone: zoneAt(h.x, h.y) }));
  } else {
    seeds = [];
    const n = 8;
    for (let j = 0; j < n; j++) {
      for (let i = 0; i < n; i++) seeds.push({ x: ((i + 0.5) / n) * width, y: ((j + 0.5) / n) * height, zone: fallbackZone });
    }
  }
  for (const r of map.regions ?? []) {
    if (!seeds.some((s) => s.zone === r.zone)) seeds.push({ x: toX(r.x + r.w / 2), y: toY(r.y + r.h / 2), zone: r.zone });
  }

  // Find the lit pixels, turn them off in the base, and give each to the nearest seed of its zone.
  const lit = new Float32Array(width * height);
  const owner = new Int16Array(width * height).fill(-1);
  for (let y = 0; y < height; y++) {
    for (let x = 0; x < width; x++) {
      const i = y * width + x;
      const o = i * 4;
      const r = px[o];
      const g = px[o + 1];
      const b = px[o + 2];
      const lo = Math.min(r, g, b);
      const spread = Math.max(r, g, b) - lo;
      if (spread <= 3) continue;
      const X = pctX(x);
      const Y = pctY(y);
      if (map.exclude?.some((e) => inside(X, Y, e))) continue;
      // Lights off: take the colour out, down to the faint spill around the LEDs, and dim the lit parts.
      const strength = clamp01((spread - LIT_FROM) / 150);
      const fade = clamp01((spread - 3) / 30);
      const grey = lo * (1 - 0.45 * strength);
      px[o] = r + (grey - r) * fade;
      px[o + 1] = g + (grey - g) * fade;
      px[o + 2] = b + (grey - b) * fade;
      if (strength < 0.02) continue;
      lit[i] = strength * (px[o + 3] / 255);
      const zone = zoneAt(X, Y);
      let best = -1;
      let bestDistance = Infinity;
      seeds.forEach((s, n) => {
        if (s.zone !== zone) return;
        const d = (s.x - x) ** 2 + (s.y - y) ** 2;
        if (d < bestDistance) {
          bestDistance = d;
          best = n;
        }
      });
      owner[i] = best;
    }
  }
  ctx.putImageData(image, 0, 0);

  const unit = UNITS / width;
  const lights: Light[] = [];
  const boxes = seeds.map(() => ({ x0: Infinity, y0: Infinity, x1: -1, y1: -1 }));
  for (let y = 0; y < height; y++) {
    for (let x = 0; x < width; x++) {
      const n = owner[y * width + x];
      if (n < 0) continue;
      const box = boxes[n];
      box.x0 = Math.min(box.x0, x);
      box.y0 = Math.min(box.y0, y);
      box.x1 = Math.max(box.x1, x);
      box.y1 = Math.max(box.y1, y);
    }
  }
  boxes.forEach((box, n) => {
    if (box.x1 < 0) return;
    const w = box.x1 - box.x0 + 1;
    const h = box.y1 - box.y0 + 1;
    const mask = canvasOf(w, h);
    const mctx = context(mask);
    const md = mctx.createImageData(w, h);
    for (let y = box.y0; y <= box.y1; y++) {
      for (let x = box.x0; x <= box.x1; x++) {
        const i = y * width + x;
        if (owner[i] !== n) continue;
        const o = ((y - box.y0) * w + (x - box.x0)) * 4;
        md.data[o] = md.data[o + 1] = md.data[o + 2] = 255;
        md.data[o + 3] = Math.round(lit[i] * 255);
      }
    }
    mctx.putImageData(md, 0, 0);
    lights.push({
      mask,
      left: box.x0,
      top: box.y0,
      x: box.x0 * unit,
      y: box.y0 * unit,
      w: w * unit,
      h: h * unit,
      r: 0,
      zone: seeds[n].zone,
    });
  });

  for (const spot of map.spots ?? []) {
    const radius = (spot.r / crop.w) * width;
    const mask = canvasOf(radius * 2, radius * 2);
    const mctx = context(mask);
    const glow = mctx.createRadialGradient(radius, radius, 0, radius, radius, radius);
    glow.addColorStop(0, 'rgba(255,255,255,0.95)');
    glow.addColorStop(0.45, 'rgba(255,255,255,0.6)');
    glow.addColorStop(1, 'rgba(255,255,255,0)');
    mctx.fillStyle = glow;
    mctx.fillRect(0, 0, mask.width, mask.height);
    const left = toX(spot.x) - radius;
    const top = toY(spot.y) - radius;
    lights.push({ mask, left, top, x: left * unit, y: top * unit, w: mask.width * unit, h: mask.height * unit, r: 0, zone: spot.zone });
  }

  return { width, height, base, lights, layout: { width: UNITS, height: height * unit, cells: lights } };
}

/** Whether a light in `zone` shows the effect, when it's sent to `zones` (null: all of them). */
const reaches = (zones: string[] | null, zone: string) => !zones || zones.includes('matrix') || zones.includes(zone);

interface PhotoProps {
  src: string;
  entry: CatalogDevice;
  zones: string[] | null;
  settings: PreviewSettings;
  maxHeight: number;
  onFail: () => void;
}

function LightingPhoto({ src, entry, zones, settings, maxHeight, onFail }: PhotoProps) {
  const wrap = useRef<HTMLDivElement>(null);
  const canvas = useRef<HTMLCanvasElement>(null);
  const [scene, setScene] = useState<Scene | null>(null);
  const settingsRef = useRef(settings);
  settingsRef.current = settings;
  const zonesRef = useRef(zones);
  zonesRef.current = zones;
  const presses = useRef<Press[]>([]);
  const lastPointer = useRef(-10);
  const epoch = useRef(performance.now());
  const redraw = useRef<(() => void) | null>(null);
  const now = () => (performance.now() - epoch.current) / 1000;

  useEffect(() => {
    let cancelled = false;
    const img = new Image();
    img.src = src;
    img
      .decode()
      .then(() => {
        if (!cancelled) setScene(buildScene(img, entry, LIGHT_MAPS[entry.id] ?? {}));
      })
      .catch(() => {
        if (!cancelled) onFail();
      });
    return () => {
      cancelled = true;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [src, entry.id]);

  useEffect(() => {
    const el = canvas.current;
    const box = wrap.current;
    if (!scene || !el || !box) return;
    const ctx = el.getContext('2d');
    if (!ctx) return;
    const glow = canvasOf(scene.width, scene.height);
    const glowCtx = glow.getContext('2d')!;
    const largest = scene.lights.reduce((m, l) => Math.max(m, l.mask.width, l.mask.height), 1);
    const tint = canvasOf(largest, largest);
    const tintCtx = tint.getContext('2d')!;
    const reduced = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
    let frame = 0;
    let lastAuto = 0;
    let scale = 1;
    let dpr = 1;

    const resize = () => {
      scale = Math.min(box.clientWidth / scene.width, maxHeight / scene.height);
      dpr = window.devicePixelRatio || 1;
      el.style.width = `${scene.width * scale}px`;
      el.style.height = `${scene.height * scale}px`;
      el.width = Math.round(scene.width * scale * dpr);
      el.height = Math.round(scene.height * scale * dpr);
    };

    const draw = (t: number) => {
      const s = settingsRef.current;
      const z = zonesRef.current;
      const level = Math.max(0, Math.min(100, s.brightness)) / 100;
      const active = scene.lights.map((l) => reaches(z, l.zone));
      if ((s.effect === 'reactive' || s.effect === 'ripple') && t - lastPointer.current > 2 && t - lastAuto > 0.55) {
        lastAuto = t;
        const choices = scene.lights.map((_, i) => i).filter((i) => active[i]);
        if (choices.length) presses.current.push({ cell: choices[Math.floor(Math.random() * choices.length)], t0: t });
      }
      presses.current = presses.current.filter((p) => t - p.t0 < 2);

      glowCtx.clearRect(0, 0, glow.width, glow.height);
      scene.lights.forEach((light, i) => {
        if (!active[i]) return;
        const [r, g, b, k] = shade(s, t, i, light, scene.layout, presses.current);
        const a = k * level;
        if (a <= 0.01) return;
        const { width: w, height: h } = light.mask;
        tintCtx.globalCompositeOperation = 'copy';
        tintCtx.drawImage(light.mask, 0, 0);
        tintCtx.globalCompositeOperation = 'source-in';
        tintCtx.fillStyle = `rgb(${r},${g},${b})`;
        tintCtx.fillRect(0, 0, w, h);
        glowCtx.globalAlpha = a;
        glowCtx.globalCompositeOperation = 'lighter';
        glowCtx.drawImage(tint, 0, 0, w, h, light.left, light.top, w, h);
      });
      glowCtx.globalAlpha = 1;
      glowCtx.globalCompositeOperation = 'source-over';

      ctx.setTransform(scale * dpr, 0, 0, scale * dpr, 0, 0);
      ctx.globalCompositeOperation = 'source-over';
      ctx.globalAlpha = 1;
      ctx.filter = 'none';
      ctx.clearRect(0, 0, scene.width, scene.height);
      ctx.drawImage(scene.base, 0, 0);
      ctx.globalCompositeOperation = 'lighter';
      ctx.filter = 'blur(7px)'; // the light spilling around the LEDs
      ctx.globalAlpha = 0.6;
      ctx.drawImage(glow, 0, 0);
      ctx.filter = 'none';
      ctx.globalAlpha = 1;
      ctx.drawImage(glow, 0, 0);
      ctx.globalCompositeOperation = 'source-over';
    };

    resize();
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
  }, [scene, maxHeight]);

  useEffect(() => redraw.current?.(), [settings, zones]);

  const onPointer = (e: PointerEvent<HTMLCanvasElement>) => {
    const s = settingsRef.current;
    if (!scene || (s.effect !== 'reactive' && s.effect !== 'ripple')) return;
    const rect = e.currentTarget.getBoundingClientRect();
    const x = ((e.clientX - rect.left) / rect.width) * scene.width;
    const y = ((e.clientY - rect.top) / rect.height) * scene.height;
    let best = -1;
    let bestDistance = (scene.width * 0.06) ** 2;
    scene.lights.forEach((l, i) => {
      if (!reaches(zonesRef.current, l.zone)) return;
      const d = (l.left + l.mask.width / 2 - x) ** 2 + (l.top + l.mask.height / 2 - y) ** 2;
      if (d < bestDistance) {
        bestDistance = d;
        best = i;
      }
    });
    if (best < 0) return;
    const t = now();
    lastPointer.current = t;
    if (!presses.current.some((p) => p.cell === best && t - p.t0 < 0.15)) presses.current.push({ cell: best, t0: t });
  };

  return (
    <div ref={wrap} className="flex w-full justify-center" style={{ minHeight: scene ? undefined : maxHeight }}>
      <canvas
        ref={canvas}
        onPointerMove={onPointer}
        onPointerDown={onPointer}
        className="touch-none"
        style={entry.photoCutout ? undefined : featherStyle}
        role="img"
        aria-label={`${entry.name} lighting preview`}
      />
    </div>
  );
}

interface Props {
  key?: Key;
  device: { name: string; type: string; catalog_id?: string | null };
  /** The zones the effect goes to: null for all of them, [] when the device can't show it. */
  zones: string[] | null;
  settings: PreviewSettings;
  maxHeight?: number;
}

/** The effect on the device's own render, or on a sketch of its shape when there's no render. */
export function DeviceLightingPreview({ device, zones, settings, maxHeight = 260 }: Props) {
  const entry = catalogEntryFor(device);
  const photo = photoFor(entry?.id);
  const [failed, setFailed] = useState<string | null>(null);
  const shown = zones && zones.length === 0 ? { ...settings, effect: 'none' } : settings;
  if (entry && photo && failed !== photo) {
    return (
      <LightingPhoto
        src={photo}
        entry={entry}
        zones={zones}
        settings={shown}
        maxHeight={maxHeight}
        onFail={() => setFailed(photo)}
      />
    );
  }
  const zone = !zones || zones.includes('matrix') ? null : (zones[0] ?? null);
  return <LightingPreview type={device.type} zone={zone} settings={shown} />;
}
