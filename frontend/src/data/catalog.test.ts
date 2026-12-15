import { describe, expect, it } from 'vitest';
import {
  catalog,
  catalogEntryFor,
  findCatalogEntry,
  formatButtonId,
  genericLayoutFor,
  isGenericLayout,
  photoFor,
  svgFor,
} from './catalog';
import { codeLabel } from './bindings';
import { keyByEvdev } from './keys';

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

describe('genericLayoutFor', () => {
  it('lays out a mouse or keyboard the catalog doesn’t have, under its own name', () => {
    const mouse = genericLayoutFor({ name: 'Razer Viper Ultimate', type: 'mouse' });
    expect(mouse).toMatchObject({ id: 'generic-mouse', name: 'Razer Viper Ultimate' });
    expect(isGenericLayout(mouse)).toBe(true);
    expect(genericLayoutFor({ name: 'Razer BlackWidow V3 Pro', type: 'keyboard' })?.id).toBe('generic-keyboard');
    expect(isGenericLayout(catalog[0])).toBe(false);
  });

  it('has none for other kinds of device', () => {
    expect(genericLayoutFor({ name: 'Razer Kraken', type: 'headset' })).toBeUndefined();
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

const GENERIC = [genericLayoutFor({ name: 'A mouse', type: 'mouse' })!, genericLayoutFor({ name: 'A keyboard', type: 'keyboard' })!];

describe.each([...catalog, ...GENERIC].map((d) => [d.id, d] as const))('catalog entry %s', (_id, device) => {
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

  it('gives no code to a control the device handles itself', () => {
    for (const h of device.hotspots) if (h.fixed) expect(h.code, h.id).toBeUndefined();
  });
});

// What a mouse's standard controls send, as seen on the Basilisk V3 Pro.
const MOUSE_CODES: Record<string, string> = {
  'right-click': 'BTN_RIGHT',
  'scroll-click': 'BTN_MIDDLE',
  'scroll-up': 'REL_WHEEL+',
  'scroll-down': 'REL_WHEEL-',
  'scroll-tilt-left': 'REL_HWHEEL-',
  'scroll-tilt-right': 'REL_HWHEEL+',
  'side-btn-1': 'BTN_EXTRA',
  'side-btn-2': 'BTN_SIDE',
};

describe.each([...catalog, ...GENERIC].filter((d) => d.category === 'Mouse').map((d) => [d.id, d] as const))(
  'mouse %s',
  (_id, mouse) => {
    it('can remap its standard controls, but never left click', () => {
      for (const h of mouse.hotspots) if (MOUSE_CODES[h.id]) expect(h.code, h.id).toBe(MOUSE_CODES[h.id]);
      expect(mouse.hotspots.find((h) => h.id === 'left-click')).toMatchObject({ fixed: true });
    });
  },
);

describe.each([...catalog, ...GENERIC].filter((d) => d.category === 'Keyboard').map((d) => [d.id, d] as const))(
  'keyboard %s',
  (_id, keyboard) => {
    it('can remap its main keys', () => {
      const codes = new Set(keyboard.hotspots.map((h) => h.code));
      for (const code of ['KEY_ESC', 'KEY_A', 'KEY_SPACE', 'KEY_LEFTCTRL', 'KEY_ENTER', 'KEY_UP', 'KEY_F12'])
        expect(codes, code).toContain(code);
    });

    it('sends keys that have names (no typos in the codes)', () => {
      // A key on the keyboard picker, or a media key with a label of its own.
      const named = (code: string) => !!keyByEvdev(code) || codeLabel(code) !== code.replace(/^KEY_/, '');
      for (const h of keyboard.hotspots) if (h.code) expect(named(h.code), h.code).toBe(true);
    });
  },
);

it('gives the Naga’s side grid the number row it types', () => {
  const naga = catalog.find((d) => d.id === 'naga-v2-pro')!;
  const grid = naga.hotspots.filter((h) => h.id.startsWith('side-grid-')).map((h) => h.code);
  expect(grid).toEqual([...'1234567890'].map((n) => `KEY_${n}`).concat('KEY_MINUS', 'KEY_EQUAL'));
});

it('has each catalog id once', () => {
  const ids = catalog.map((d) => d.id);
  expect(new Set(ids).size).toBe(ids.length);
});
