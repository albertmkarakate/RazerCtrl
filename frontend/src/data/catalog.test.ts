import { describe, expect, it } from 'vitest';
import { catalog, catalogEntryFor, findCatalogEntry, formatButtonId, photoFor, svgFor } from './catalog';

describe('findCatalogEntry', () => {
  it('matches the names OpenRazer reports', () => {
    expect(findCatalogEntry('Razer Tartarus V2')?.id).toBe('tartarus-v2');
    expect(findCatalogEntry('Razer Tartarus Pro')?.id).toBe('tartarus-pro');
    // A connection in brackets is ignored.
    expect(findCatalogEntry('Razer Basilisk V3 Pro (Wired)')?.id).toBe('basilisk-v3-pro');
    expect(findCatalogEntry('Razer Basilisk V3 Pro (Wireless)')?.id).toBe('basilisk-v3-pro');
  });

  it('falls back to the longest catalog name the device name starts with', () => {
    expect(findCatalogEntry('Razer Basilisk V3 Pro 35K')?.id).toBe('basilisk-v3-pro');
    expect(findCatalogEntry('Razer Huntsman V3 Pro TKL White')?.id).toBe('huntsman-v3-pro-tkl');
  });

  it("finds nothing for a device it doesn't know", () => {
    expect(findCatalogEntry('Razer Naga X')).toBeUndefined();
    expect(findCatalogEntry('Razer Basilisk')).toBeUndefined();
  });
});

describe('catalogEntryFor', () => {
  it('uses the catalog id a non-Razer device comes with', () => {
    expect(catalogEntryFor({ name: 'BT 3.0 KEYBOARD', catalog_id: 'redragon-k587-pro' })?.id).toBe('redragon-k587-pro');
  });

  it('matches on the name otherwise', () => {
    expect(catalogEntryFor({ name: 'Razer Tartarus V2', catalog_id: null })?.id).toBe('tartarus-v2');
  });
});

describe('formatButtonId', () => {
  it('names controls', () => {
    expect(formatButtonId('btn-lb')).toBe('Left Bumper');
    expect(formatButtonId('dpi-cycle')).toBe('DPI Cycle');
    expect(formatButtonId('side-btn-2')).toBe('Side Btn 2');
  });
});

// A code the backend's remapper reads (remapper.parse_source): a key or button, a wheel or axis
// direction, or a controller stick.
const CODE = /^(KEY|BTN)_[A-Z0-9_]+$|^(REL|ABS)_[A-Z0-9_]+[+-]$|^STICK_[A-Z]+$/;

describe.each(catalog.map((d) => [d.id, d] as const))('catalog entry %s', (_id, device) => {
  it('has artwork', () => {
    expect(svgFor(device.asset) ?? photoFor(device.id)).toBeTruthy();
  });

  it('has each control once, placed on the artwork', () => {
    const ids = device.hotspots.map((h) => h.id);
    expect(new Set(ids).size).toBe(ids.length);
    for (const h of device.hotspots) {
      expect(h.x, h.id).toBeGreaterThanOrEqual(0);
      expect(h.x, h.id).toBeLessThanOrEqual(100);
      expect(h.y, h.id).toBeGreaterThanOrEqual(0);
      expect(h.y, h.id).toBeLessThanOrEqual(100);
    }
  });

  it('gives its controls codes the remapper reads', () => {
    for (const h of device.hotspots) if (h.code) expect(h.code, h.id).toMatch(CODE);
  });
});

it('has each catalog id once', () => {
  const ids = catalog.map((d) => d.id);
  expect(new Set(ids).size).toBe(ids.length);
});
