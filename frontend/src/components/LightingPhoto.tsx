import { useEffect, useRef, useState, type Key, type PointerEvent } from 'react';
import type { ProfileLed } from '../api';
import { catalogEntryFor, photoFor, type CatalogDevice } from '../data/catalog';
import { LIGHT_MAPS, type Area, type Led, type LightMap } from '../data/lightMaps';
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

/** A lit part of the render; `key` is the hotspot it grew from, if any. Its centre (`cx`, `cy`, in
 * working px) is weighted by how brightly each of its pixels is lit, so a faint speck of glow
 * doesn't pull it off the light. */
type Light = Cell & { mask: HTMLCanvasElement; left: number; top: number; key?: string; cx: number; cy: number };

/** An indicator light of the render (a profile light): its lit pixels, and which light it is. */
type Badge = { mask: HTMLCanvasElement; left: number; top: number; led: ProfileLed; colour: string };

/** Which of the device's profile lights are on. */
export type Indicators = Partial<Record<ProfileLed, boolean>>;

interface Scene {
  width: number;
  height: number;
  /** The render with its lights off. */
  base: HTMLCanvasElement;
  lights: Light[];
  indicators: Badge[];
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

/** Give each light its LED in the device's matrix, for per-key colours: a key's own LED, or the
 * LED of its zone. (A zone with several LEDs, a strip, gets one light per LED as the scene is
 * built.) */
function assignLeds(lights: Light[], map: LightMap) {
  const leds = map.leds ?? [];
  for (const light of lights) {
    if (light.led) continue;
    const led = light.key ? leds.find((l) => l.key === light.key) : leds.find((l) => !l.key && l.zone === light.zone);
    if (led) light.led = [led.row, led.col];
  }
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
  type Seed = { x: number; y: number; zone: string; key?: string; led?: [number, number] };
  let seeds: Seed[];
  if (map.keys) {
    seeds = entry.hotspots
      .filter((h) => map.keys!.includes(h.id))
      .map((h) => ({ x: toX(h.x), y: toY(h.y), zone: zoneAt(h.x, h.y), key: h.id }));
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

  // Find the lit pixels, turn them off in the base, and give each to the nearest seed of its zone
  // (or to its indicator).
  const lit = new Float32Array(width * height);
  const owner = new Int16Array(width * height).fill(-1);
  const indicators = map.indicators ?? [];
  const indicatorAt = (X: number, Y: number) => indicators.findIndex((d) => (X - d.x) ** 2 + (Y - d.y) ** 2 <= d.r ** 2);
  const badge = new Int8Array(width * height).fill(-1);
  // A zone with several LEDs of its own is a strip (a mouse's underglow): its pixels are kept
  // aside here and cut into one light per LED below.
  const stripLeds = new Map<string, Led[]>();
  const stripOf = (zone: string) => {
    if (!stripLeds.has(zone)) {
      const zoneLeds = (map.leds ?? []).filter((l) => !l.key && l.zone === zone);
      stripLeds.set(zone, zoneLeds.length > 1 ? zoneLeds : []);
    }
    return stripLeds.get(zone)!;
  };
  const stripPixels = new Map<string, number[]>();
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
      const indicator = indicatorAt(X, Y);
      if (indicator < 0 && map.exclude?.some((e) => inside(X, Y, e))) continue;
      // Lights off: take the colour out, down to the faint spill around the LEDs, and dim the lit parts.
      const strength = clamp01((spread - LIT_FROM) / 150);
      const fade = clamp01((spread - 3) / 30);
      const grey = lo * (1 - 0.45 * strength);
      px[o] = r + (grey - r) * fade;
      px[o + 1] = g + (grey - g) * fade;
      px[o + 2] = b + (grey - b) * fade;
      if (strength < 0.02) continue;
      lit[i] = strength * (px[o + 3] / 255);
      if (indicator >= 0) {
        badge[i] = indicator;
        continue;
      }
      const zone = zoneAt(X, Y);
      if (stripOf(zone).length) {
        if (!stripPixels.has(zone)) stripPixels.set(zone, []);
        stripPixels.get(zone)!.push(i);
        continue;
      }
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

  // Cut each strip into one light per LED, in equal shares of its light, in the order the strip
  // runs around its centre (from where the map says it starts).
  stripPixels.forEach((pixels, zone) => {
    const zoneLeds = stripOf(zone);
    const total = pixels.reduce((t, i) => t + lit[i], 0) || 1;
    const cx = pixels.reduce((t, i) => t + (i % width) * lit[i], 0) / total;
    const cy = pixels.reduce((t, i) => t + Math.floor(i / width) * lit[i], 0) / total;
    const strip = map.strips?.[zone] ?? { from: 180, clockwise: true };
    const along = (i: number) => {
      const angle = (Math.atan2(Math.floor(i / width) - cy, (i % width) - cx) * 180) / Math.PI;
      const d = strip.clockwise ? angle - strip.from : strip.from - angle;
      return ((d % 360) + 360) % 360;
    };
    const first = seeds.length;
    for (const l of zoneLeds) seeds.push({ x: cx, y: cy, zone, led: [l.row, l.col] });
    let before = 0;
    for (const [, i] of pixels.map((i) => [along(i), i] as const).sort((a, b) => a[0] - b[0])) {
      owner[i] = first + Math.min(zoneLeds.length - 1, Math.floor(((before + lit[i] / 2) / total) * zoneLeds.length));
      before += lit[i];
    }
  });

  const unit = UNITS / width;
  const lights: Light[] = [];
  const boxes = seeds.map(() => ({ x0: Infinity, y0: Infinity, x1: -1, y1: -1, weight: 0, sx: 0, sy: 0 }));
  for (let y = 0; y < height; y++) {
    for (let x = 0; x < width; x++) {
      const n = owner[y * width + x];
      if (n < 0) continue;
      const box = boxes[n];
      const k = lit[y * width + x];
      box.weight += k;
      box.sx += x * k;
      box.sy += y * k;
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
    const cx = box.sx / box.weight;
    const cy = box.sy / box.weight;
    lights.push({
      mask,
      left: box.x0,
      top: box.y0,
      cx,
      cy,
      // Effects place a light by the middle of its cell: make that its weighted centre.
      x: (cx - w / 2) * unit,
      y: (cy - h / 2) * unit,
      w: w * unit,
      h: h * unit,
      r: 0,
      zone: seeds[n].zone,
      key: seeds[n].key,
      led: seeds[n].led,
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
    lights.push({
      mask,
      left,
      top,
      cx: left + radius,
      cy: top + radius,
      x: left * unit,
      y: top * unit,
      w: mask.width * unit,
      h: mask.height * unit,
      r: 0,
      zone: spot.zone,
    });
  }
  assignLeds(lights, map);

  // Each indicator's lit pixels, within its circle.
  const badges: Badge[] = [];
  indicators.forEach((d, n) => {
    const x0 = Math.max(0, Math.floor(toX(d.x - d.r)));
    const x1 = Math.min(width - 1, Math.ceil(toX(d.x + d.r)));
    const y0 = Math.max(0, Math.floor(toY(d.y - d.r)));
    const y1 = Math.min(height - 1, Math.ceil(toY(d.y + d.r)));
    if (x1 < x0 || y1 < y0) return;
    const w = x1 - x0 + 1;
    const h = y1 - y0 + 1;
    const mask = canvasOf(w, h);
    const mctx = context(mask);
    const md = mctx.createImageData(w, h);
    let any = false;
    for (let y = y0; y <= y1; y++) {
      for (let x = x0; x <= x1; x++) {
        const i = y * width + x;
        if (badge[i] !== n) continue;
        any = true;
        const o = ((y - y0) * w + (x - x0)) * 4;
        md.data[o] = md.data[o + 1] = md.data[o + 2] = 255;
        md.data[o + 3] = Math.round(lit[i] * 255);
      }
    }
    if (!any) return;
    mctx.putImageData(md, 0, 0);
    badges.push({ mask, left: x0, top: y0, led: d.led, colour: d.colour });
  });

  return {
    width,
    height,
    base,
    lights,
    indicators: badges,
    layout: { width: UNITS, height: height * unit, cells: lights },
  };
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
  onPaint?: PaintHandler;
  indicators?: Indicators;
}

/** A light's LED was clicked or dragged over while painting per-key colours; `pick` asks for
 * its colour instead (Alt-click or right-click). */
export type PaintHandler = (led: [number, number], pick: boolean) => void;

function LightingPhoto({ src, entry, zones, settings, maxHeight, onFail, onPaint, indicators }: PhotoProps) {
  const wrap = useRef<HTMLDivElement>(null);
  const canvas = useRef<HTMLCanvasElement>(null);
  const [scene, setScene] = useState<Scene | null>(null);
  const settingsRef = useRef(settings);
  settingsRef.current = settings;
  const zonesRef = useRef(zones);
  zonesRef.current = zones;
  const indicatorsRef = useRef(indicators);
  indicatorsRef.current = indicators;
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
    const largest = [...scene.lights, ...scene.indicators].reduce((m, l) => Math.max(m, l.mask.width, l.mask.height), 1);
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
      // The profile lights the device has on, in their own colours, whatever the effect.
      const on = indicatorsRef.current;
      scene.indicators.forEach((badge) => {
        if (!on?.[badge.led]) return;
        const { width: w, height: h } = badge.mask;
        tintCtx.globalCompositeOperation = 'copy';
        tintCtx.drawImage(badge.mask, 0, 0);
        tintCtx.globalCompositeOperation = 'source-in';
        tintCtx.fillStyle = badge.colour;
        tintCtx.fillRect(0, 0, w, h);
        glowCtx.globalAlpha = 1;
        glowCtx.globalCompositeOperation = 'lighter';
        glowCtx.drawImage(tint, 0, 0, w, h, badge.left, badge.top, w, h);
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

  useEffect(() => redraw.current?.(), [settings, zones, indicators]);

  const painting = !!onPaint && settings.effect === 'custom';
  // While painting: the last point painted, and the LED there.
  const lastPaint = useRef<{ x: number; y: number; led: string } | null>(null);

  /** The light nearest a point of the scene, or -1 when none is close. */
  const nearest = (x: number, y: number, needLed: boolean) => {
    let best = -1;
    let bestDistance = (scene!.width * 0.06) ** 2;
    scene!.lights.forEach((l, i) => {
      if (!reaches(zonesRef.current, l.zone) || (needLed && !l.led)) return;
      const d = (l.cx - x) ** 2 + (l.cy - y) ** 2;
      if (d < bestDistance) {
        bestDistance = d;
        best = i;
      }
    });
    return best;
  };

  const onPointer = (e: PointerEvent<HTMLCanvasElement>) => {
    const s = settingsRef.current;
    const paint = s.effect === 'custom' && onPaint;
    if (!scene || (!paint && s.effect !== 'reactive' && s.effect !== 'ripple')) return;
    const rect = e.currentTarget.getBoundingClientRect();
    const x = ((e.clientX - rect.left) / rect.width) * scene.width;
    const y = ((e.clientY - rect.top) / rect.height) * scene.height;
    if (paint) {
      const down = e.type === 'pointerdown';
      if (!down && (!(e.buttons & 1) || !lastPaint.current)) return; // only while pressed
      const pick = e.altKey || e.button === 2;
      // Every light along the way since the last event, so a quick drag skips none.
      const from = down ? { x, y } : lastPaint.current!;
      const steps = Math.max(1, Math.ceil(Math.hypot(x - from.x, y - from.y) / (scene.width * 0.01)));
      let last = down ? null : lastPaint.current!.led;
      for (let k = 1; k <= steps; k++) {
        const best = nearest(from.x + ((x - from.x) * k) / steps, from.y + ((y - from.y) * k) / steps, true);
        if (best < 0) continue;
        const led = scene.lights[best].led!;
        if (led.join(',') === last) continue;
        last = led.join(',');
        onPaint(led, pick);
        if (pick) break;
      }
      lastPaint.current = pick ? null : { x, y, led: last ?? '' };
      return;
    }
    const best = nearest(x, y, false);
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
        onContextMenu={painting ? (e) => e.preventDefault() : undefined}
        className={`touch-none ${painting ? 'cursor-crosshair' : ''}`}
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
  /** Paint per-key colours by clicking the render's lights (renders only). */
  onPaint?: PaintHandler;
  /** Which profile lights the device has on; unknown ones are drawn off. */
  indicators?: Indicators;
}

/** The effect on the device's own render, or on a sketch of its shape when there's no render or
 *  the render's lights aren't mapped (a generic entry, such as the Xbox controller's, standing in
 *  for a controller that has lights). */
export function DeviceLightingPreview({ device, zones, settings, maxHeight = 260, onPaint, indicators }: Props) {
  const entry = catalogEntryFor(device);
  const photo = photoFor(entry?.id);
  const [failed, setFailed] = useState<string | null>(null);
  const shown = zones && zones.length === 0 ? { ...settings, effect: 'none' } : settings;
  if (entry && photo && entry.lightingZones.length > 0 && failed !== photo) {
    return (
      <LightingPhoto
        src={photo}
        entry={entry}
        zones={zones}
        settings={shown}
        maxHeight={maxHeight}
        onFail={() => setFailed(photo)}
        onPaint={onPaint}
        indicators={indicators}
      />
    );
  }
  const zone = !zones || zones.includes('matrix') ? null : (zones[0] ?? null);
  return <LightingPreview type={device.type} zone={zone} settings={shown} />;
}
