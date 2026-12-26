import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import App from './App';
import { ErrorBoundary } from './components/ErrorBoundary';
import { DeviceLightingPreview } from './components/LightingPhoto';
import { reloadDashboard } from './data/dashboard';
import { reloadProfiles } from './data/profiles';
import { json, mockApi, type Call } from './test/api';
import recorded from './test/backend.json';

/** The backend's answers in mock mode (scripts/record_ui_fixture.py), as routes for mockApi. */
const backend = () =>
  Object.fromEntries(
    Object.entries(recorded as Record<string, { status: number; body: unknown }>).map(([path, r]) => [
      path,
      r.status === 200 ? r.body : json(r.body, r.status),
    ]),
  );

type Device = { id: string; capabilities: Record<string, unknown> };

const devices = () => recorded['/devices'].body as Device[];
// A Tartarus binding saved on the mock backend's remapper.
const TARTARUS_REMAP = {
  remap_id: 'razer:tartarus-v2',
  available: true,
  enabled: false,
  bindings: { KEY_1: 'key:KEY_W' },
  sends: {},
  active: false,
  error: null,
  not_applied: {},
  mock: true,
};

// What jsdom lacks and the lighting previews use: they draw nothing here, but they mustn't fail.
function stubBrowser() {
  const context = new Proxy({} as Record<string | symbol, unknown>, {
    get: (target, key) => {
      if (key in target) return target[key];
      if (key === 'getImageData' || key === 'createImageData')
        return (...a: number[]) => ({ data: new Uint8ClampedArray(Math.max(1, (a[2] ?? a[0]) * (a[3] ?? a[1])) * 4) });
      if (key === 'measureText') return () => ({ width: 0 });
      if (key.toString().startsWith('create')) return () => ({ addColorStop: () => {} });
      return () => {};
    },
    set: (target, key, value) => {
      target[key] = value;
      return true;
    },
  });
  vi.spyOn(HTMLCanvasElement.prototype, 'getContext').mockImplementation(() => context as never);
  vi.stubGlobal('matchMedia', (query: string) => ({ matches: false, media: query, addEventListener() {}, removeEventListener() {} }));
  vi.stubGlobal(
    'Path2D',
    class {
      addPath() {}
      closePath() {}
      moveTo() {}
      lineTo() {}
      arc() {}
      arcTo() {}
      ellipse() {}
      rect() {}
      roundRect() {}
      bezierCurveTo() {}
      quadraticCurveTo() {}
    },
  );
  vi.stubGlobal(
    'ResizeObserver',
    class {
      observe() {}
      unobserve() {}
      disconnect() {}
    },
  );
}

let calls: Call[];
beforeEach(() => {
  stubBrowser();
  ({ calls } = mockApi({ ...backend(), '/remap/razer:tartarus-v2': TARTARUS_REMAP }));
  // Studio's live sync sends lighting as it changes; this test only looks.
  localStorage.setItem('razerctrl.studio', JSON.stringify({ liveSync: false }));
  localStorage.removeItem('razerctrl.sidebar');
  localStorage.removeItem('razerctrl.dashboard');
  localStorage.removeItem('razerctrl.systemTab');
  reloadDashboard();
});

const sidebar = () => screen.getByRole('complementary');
const open = async (page: RegExp) => {
  await userEvent.click(within(sidebar()).getByRole('button', { name: page }));
};
const noProblem = () => expect(screen.queryByText(/ran into a problem/)).not.toBeInTheDocument();
const changes = () => calls.filter((c) => c.method !== 'GET').map((c) => `${c.method} ${c.path}`);

describe('the app, against the mock backend', () => {
  it('shows the connected devices on the dashboard', async () => {
    render(
      <ErrorBoundary app>
        <App />
      </ErrorBoundary>,
    );
    for (const name of ['Razer Viper Ultimate', 'Razer BlackWidow V3 Pro', 'Razer Tartarus V2', 'Redragon K587 PRO'])
      expect(await screen.findByText(name)).toBeInTheDocument();
    expect(screen.getByText('Mock devices')).toBeInTheDocument();
    noProblem();
  });

  it('has the battery saver on a mouse, Game mode on a keyboard and a controller’s settings', async () => {
    render(<App />);
    await screen.findByText('Razer Tartarus V2');
    await open(/^Mouse/);
    expect(await screen.findByRole('region', { name: 'Battery saver' })).toBeInTheDocument();
    await open(/^Keyboard/);
    await userEvent.click(await screen.findByRole('button', { name: 'Performance' }));
    expect(await screen.findByRole('region', { name: 'Game mode' })).toBeInTheDocument();
    await open(/^Controller/);
    await userEvent.click(await screen.findByRole('button', { name: 'Performance' }));
    expect(await screen.findByRole('region', { name: 'Controller settings' })).toBeInTheDocument();
    expect(changes()).toEqual([]);
  });

  it('opens every page and device tab without failing or changing anything', async () => {
    render(
      <ErrorBoundary app>
        <App />
      </ErrorBoundary>,
    );
    await screen.findByText('Razer Tartarus V2');

    for (const page of [/^Mouse/, /^Keyboard/, /^Keypad/]) {
      await open(page);
      for (const tab of ['Performance', 'Lighting', 'Customize']) {
        await userEvent.click(await screen.findByRole('button', { name: tab }));
        noProblem();
      }
    }
    for (const page of [/^Controller/, /^Audio/, /^System/, /^Profiles/, /^Studio/, /^Macros/, /^Dashboard/]) {
      await open(page);
      await waitFor(noProblem);
    }
    noProblem();
    expect(calls).toContainEqual(expect.objectContaining({ method: 'GET', path: '/remap/razer:tartarus-v2' }));
    expect(changes()).toEqual([]);
  });

  it('lays out a mouse and keyboard the catalog doesn’t have', async () => {
    render(<App />);
    await screen.findByText('Razer Viper Ultimate');
    await open(/^Mouse/);
    await userEvent.click(await screen.findByRole('button', { name: 'Customize' }));
    expect(await screen.findByTitle('Right Click → Default')).toBeInTheDocument();
    expect(screen.getByTitle('Left Click (handled by the device)')).toHaveClass('is-fixed');
    expect(screen.queryByText(/No button layout/)).not.toBeInTheDocument();
    await open(/^Keyboard/);
    await userEvent.click(await screen.findByRole('button', { name: 'Customize' }));
    expect(await screen.findByTitle('Space → Default')).toBeInTheDocument();
    noProblem();
  });

  it('says on the System page whether the Ctrl app runs as a service', async () => {
    render(<App />);
    await screen.findByText('Razer Tartarus V2');
    await open(/^System/);
    const check = (await screen.findByRole('heading', { name: 'Ctrl app service' })).closest('div.flex')!.parentElement!;
    expect(check).toHaveTextContent(/runs from a terminal/);
    expect(check).toHaveTextContent(/npm run service/);
    noProblem();
  });

  it('splits the System page into tabs and remembers the one open', async () => {
    const { unmount } = render(<App />);
    await screen.findByText('Razer Tartarus V2');
    await open(/^System/);
    const tabs = within(screen.getByRole('tablist', { name: 'System' })).getAllByRole('tab');
    expect(tabs.map((t) => t.textContent)).toEqual(['Setup1 problem', 'Engine', 'Appearance', 'Dashboard', 'About']);
    expect(tabs[0]).toHaveAttribute('aria-selected', 'true');
    expect(screen.getByRole('tabpanel')).toHaveTextContent('Ctrl app service');

    // Arrow keys move along the tabs, as in any tab list.
    tabs[0].focus();
    await userEvent.keyboard('{ArrowRight}');
    expect(screen.getByRole('tab', { name: 'Engine' })).toHaveFocus();
    expect(await screen.findByRole('heading', { name: 'Inside the Ctrl app' })).toBeInTheDocument();
    await userEvent.keyboard('{ArrowRight}');
    expect(screen.getByRole('tab', { name: 'Appearance' })).toHaveFocus();
    expect(screen.getByRole('radiogroup', { name: 'Theme' })).toBeInTheDocument();
    expect(screen.queryByText('Ctrl app service')).not.toBeInTheDocument();

    await userEvent.click(screen.getByRole('tab', { name: 'About' }));
    const about = screen.getByRole('tabpanel');
    expect(about).toHaveTextContent('Mock devices');
    expect(about).toHaveTextContent('gaming-pc · Arch Linux');
    expect(about).toHaveTextContent('Linux 6.18.2-arch1-1');
    expect(about).toHaveTextContent('~/.config/razerctrl');
    unmount();

    // It opens on the same tab next time.
    render(<App />);
    await screen.findByText('Razer Tartarus V2');
    await open(/^System/);
    expect(screen.getByRole('tab', { name: 'About' })).toHaveAttribute('aria-selected', 'true');
    expect(changes()).toEqual([]);
  });

  it('shows every drive with its space, and what you pick for the dashboard', async () => {
    render(<App />);
    const card = (await screen.findByRole('heading', { name: 'System Performance' })).closest('section')!;
    const drives = await within(card).findByRole('list', { name: 'Drives' });
    expect(within(drives).getAllByRole('listitem').map((d) => d.querySelector('[title]')?.textContent)).toEqual([
      'Samsung SSD 980 PRO 2TB',
      'ST2000DM008-2UB102',
      'Ultra USB 3.0',
    ]);
    // The NVMe drive holds / and /boot, and is nearly full.
    const nvme = within(drives).getByRole('meter', { name: 'Samsung SSD 980 PRO 2TB space used' });
    expect(nvme).toHaveAttribute('aria-valuenow', '98');
    expect(nvme.firstElementChild).toHaveClass('bg-red-400');
    expect(drives).toHaveTextContent('NVMe SSD · 2 TB · /, /boot');
    expect(drives).toHaveTextContent('USB drive · 64 GB · Not mounted');
    // Standard shows no cores, swap or drive speeds.
    expect(within(card).queryByRole('list', { name: 'CPU cores' })).not.toBeInTheDocument();
    expect(card).not.toHaveTextContent(/Swap|Read /);

    // The card's button opens System → Dashboard.
    await userEvent.click(within(card).getByRole('button', { name: 'Choose what shows' }));
    expect(screen.getByRole('tab', { name: 'Dashboard' })).toHaveAttribute('aria-selected', 'true');
    await userEvent.click(screen.getByRole('radio', { name: /^Detailed/ }));
    await userEvent.click(screen.getByRole('checkbox', { name: /^Ultra USB 3\.0/ }));
    // Ticking off a reading makes a custom set.
    await userEvent.click(screen.getByRole('checkbox', { name: /^Network/ }));
    expect(screen.getByRole('radio', { name: /^Custom/ })).toHaveAttribute('aria-checked', 'true');
    await userEvent.click(screen.getByRole('checkbox', { name: /^Devices/ }));
    expect(JSON.parse(localStorage.getItem('razerctrl.dashboard')!)).toMatchObject({
      level: 'custom',
      hiddenDrives: ['0c9b2e6f7d14'],
      cards: { devices: false },
    });

    await open(/^Dashboard/);
    const detailed = (await screen.findByRole('heading', { name: 'System Performance' })).closest('section')!;
    expect(within(detailed).getByRole('list', { name: 'CPU cores' }).children).toHaveLength(8);
    expect(within(detailed).getByText('Core 4: 90% at 4.70 GHz')).toBeInTheDocument();
    expect(detailed).toHaveTextContent('Swap 1.0 GB of 8.0 GB');
    expect(detailed).toHaveTextContent('Core 2450 MHz · Memory 1000 MHz');
    expect(detailed).toHaveTextContent('148 / 186 W');
    expect(detailed).toHaveTextContent('Read 52.4 MB/s · write 1.3 MB/s');
    expect(detailed).not.toHaveTextContent('Ultra USB 3.0');
    expect(detailed).not.toHaveTextContent('Network');
    // The device cards are off, but the setup notice still shows.
    expect(screen.queryByText('Razer Tartarus V2')).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: /1 setup problem may stop/ })).toBeInTheDocument();
    expect(changes()).toEqual([]);
  });

  it('switches profiles from the top bar', async () => {
    const viper = { id: 'viper-mock-001', remap_id: 'razer:viper-ultimate', vid_pid: '1532:007c', name: 'Razer Viper Ultimate' };
    const away = { id: 'basilisk-001', vid_pid: '1532:00aa', name: 'Razer Basilisk V3 Pro' };
    const profiles = [
      { version: 1, name: 'Work', saved: '2026-12-01T10:00:00Z', devices: [{ ...viper, performance: { dpi: [800, 800] } }] },
      { version: 1, name: 'Games', saved: '2026-12-02T10:00:00Z', devices: [{ ...viper, performance: { dpi: [1600, 1600] } }] },
      { version: 1, name: 'Travel', saved: '2026-12-03T10:00:00Z', devices: [away] },
    ];
    let active: { name: string; applied: string } | null = { name: 'Work', applied: '2026-12-10T10:00:00Z' };
    ({ calls } = mockApi({
      ...backend(),
      '/remap/razer:tartarus-v2': TARTARUS_REMAP,
      '/profiles': () => ({ profiles, active }),
      'POST /profiles/Games/apply': () => {
        active = { name: 'Games', applied: '2026-12-20T10:00:00Z' };
        return {
          name: 'Games',
          applied: true,
          results: [{ id: 'viper-mock-001', name: 'Razer Viper Ultimate', status: 'applied', done: ['DPI'], problems: [] }],
        };
      },
    }));
    await reloadProfiles();
    render(<App />);
    await screen.findByText('Razer Tartarus V2');

    const button = screen.getByRole('button', { name: 'Profile: Work' });
    await userEvent.click(button);
    const menu = screen.getByRole('menu', { name: 'Profiles' });
    const items = within(menu).getAllByRole('menuitemradio');
    expect(items.map((i) => i.textContent)).toEqual([expect.stringMatching(/^WorkApplied .*2026/), 'Games', 'Travel']);
    expect(items[0]).toHaveAttribute('aria-checked', 'true');
    expect(items[0]).toHaveFocus();
    // None of Travel's devices are connected.
    expect(items[2]).toHaveAttribute('aria-disabled', 'true');
    await userEvent.keyboard('{ArrowDown}');
    expect(items[1]).toHaveFocus();
    await userEvent.keyboard('{ArrowDown}');
    expect(within(menu).getByRole('menuitem', { name: /New profile/ })).toHaveFocus();
    await userEvent.keyboard('{ArrowDown}');
    expect(within(menu).getByRole('menuitem', { name: /Manage profiles/ })).toHaveFocus();
    await userEvent.keyboard('{Escape}');
    expect(screen.queryByRole('menu')).not.toBeInTheDocument();
    expect(button).toHaveFocus();

    await userEvent.click(button);
    await userEvent.click(screen.getByRole('menuitemradio', { name: 'Games' }));
    expect(await screen.findByRole('button', { name: 'Profile: Games' })).toBeInTheDocument();
    expect(changes()).toEqual(['POST /profiles/Games/apply']);
    expect(screen.getAllByText('Applied “Games”.').length).toBeGreaterThan(0);

    await userEvent.click(screen.getByRole('button', { name: 'Profile: Games' }));
    await userEvent.click(screen.getByRole('menuitem', { name: /Manage profiles/ }));
    expect(await screen.findByRole('heading', { name: /PROFILES/i, level: 1 })).toBeInTheDocument();
    expect(changes()).toEqual(['POST /profiles/Games/apply']);
    // The next test starts without these profiles.
    mockApi(backend());
    await reloadProfiles();
  });

  it('shows a Tartarus binding saved on the backend', async () => {
    render(<App />);
    await screen.findByText('Razer Tartarus V2');
    await open(/^Keypad/);
    await userEvent.click(await screen.findByRole('button', { name: 'Customize' }));
    expect(await screen.findByTitle('Key 01 → W')).toHaveClass('is-bound');
    expect(changes()).toEqual([]);
  });

  it('greets you and sums things up at the top of the dashboard', async () => {
    render(<App />);
    const banner = (await screen.findByRole('heading', { name: 'DASHBOARD' })).closest('section')!;
    expect(await within(banner).findByText(/, alex$/)).toBeInTheDocument();
    expect(await within(banner).findByText('6 devices')).toBeInTheDocument();
    // The Viper Ultimate is the only device with a battery.
    expect(await within(banner).findByText('85%')).toBeInTheDocument();
    expect(within(banner).getByText('Razer Viper Ultimate')).toBeInTheDocument();
    expect(await within(banner).findByText('1 to fix')).toHaveClass('text-amber-300');
    noProblem();
  });

  it('names the sidebar’s controls for screen readers', async () => {
    render(<App />);
    await screen.findByText('Razer Tartarus V2');
    const pages = screen.getByRole('navigation', { name: 'Pages' });
    expect(within(pages).getByRole('button', { name: 'Dashboard' })).toHaveAttribute('aria-current', 'page');
    // The counts are read as words, not run into the name ("Mouse1").
    expect(await within(pages).findByRole('button', { name: 'Mouse, 1 connected' })).not.toHaveAttribute('aria-current');
    expect(within(pages).getByRole('button', { name: 'Keyboard, 2 connected' })).toBeInTheDocument();
    expect(within(pages).getByRole('button', { name: 'Controller, 1 connected' })).toBeInTheDocument();
    expect(await within(pages).findByRole('button', { name: 'System, 1 setup problem' })).toBeInTheDocument();
    await userEvent.click(within(pages).getByRole('button', { name: 'Mouse, 1 connected' }));
    // The open page shows no count.
    expect(within(pages).getByRole('button', { name: 'Mouse' })).toHaveAttribute('aria-current', 'page');

    const toggle = screen.getByRole('button', { name: 'Collapse the sidebar' });
    expect(toggle).toHaveAttribute('aria-expanded', 'true');
    expect(toggle).toHaveAttribute('aria-controls', pages.id);
    await userEvent.click(toggle);
    expect(screen.getByRole('button', { name: 'Expand the sidebar' })).toHaveAttribute('aria-expanded', 'false');
    noProblem();
  });

  it('shows only icons when the sidebar is collapsed, and remembers it', async () => {
    const { unmount } = render(<App />);
    await screen.findByText('Razer Tartarus V2');
    await userEvent.click(screen.getByRole('button', { name: 'Collapse the sidebar' }));
    const pages = screen.getByRole('navigation', { name: 'Pages' });
    // Each page keeps its name and count for screen readers, shows them as a tooltip, and draws
    // no text that the narrow sidebar would cut off.
    const mouse = await within(pages).findByRole('button', { name: 'Mouse, 1 connected' });
    expect(mouse).toHaveAttribute('title', 'Mouse, 1 connected');
    expect(within(mouse).getByText('Mouse')).toHaveClass('sr-only');
    expect(within(pages).getByRole('button', { name: 'Dashboard' })).toHaveAttribute('aria-current', 'page');
    expect(within(pages).getByRole('separator', { name: 'Hardware' })).toBeInTheDocument();
    expect(within(pages).queryByText('Hardware')).not.toBeInTheDocument();
    for (const button of within(pages).getAllByRole('button')) {
      for (const text of button.querySelectorAll('span')) {
        if (text.textContent && !text.children.length) expect(text).toHaveClass('sr-only');
      }
    }
    expect(localStorage.getItem('razerctrl.sidebar')).toBe('collapsed');

    unmount();
    render(<App />);
    await userEvent.click(await screen.findByRole('button', { name: 'Expand the sidebar' }));
    expect(localStorage.getItem('razerctrl.sidebar')).toBeNull();
    expect(within(screen.getByRole('navigation', { name: 'Pages' })).getByText('Hardware')).toBeVisible();
    noProblem();
  });

  it('labels the search boxes', async () => {
    render(<App />);
    await screen.findByText('Razer Tartarus V2');
    await open(/^Macros/);
    expect(await screen.findByRole('searchbox', { name: 'Search macros' })).toBeInTheDocument();
    await open(/^Keypad/);
    await userEvent.click(await screen.findByRole('button', { name: 'Customize' }));
    await userEvent.click(await screen.findByTitle('Key 01 → W'));
    expect(await screen.findByRole('searchbox', { name: 'Search keys and actions' })).toBeInTheDocument();
    noProblem();
  });

  it('applies a mock device’s bindings, saying it’s a mock', async () => {
    ({ calls } = mockApi({
      ...backend(),
      '/remap/razer:tartarus-v2': TARTARUS_REMAP,
      'PUT /remap/razer:tartarus-v2': (body) => {
        const { enabled, bindings } = body as { enabled: boolean; bindings: Record<string, string> };
        return { ...TARTARUS_REMAP, enabled, bindings, active: enabled };
      },
    }));
    render(<App />);
    await screen.findByText('Razer Tartarus V2');
    await open(/^Keypad/);
    await userEvent.click(await screen.findByRole('button', { name: 'Customize' }));
    expect(await screen.findByText('Off · the device works as normal')).toBeInTheDocument();
    expect(screen.getByText(/A mock device: its bindings are kept until the Ctrl app stops/)).toBeInTheDocument();
    expect(screen.queryByText(/Left Ctrl \+ Left Alt/)).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole('switch', { name: 'Send these bindings to the device' }));
    expect(await screen.findByText('Active · 1 binding on the device')).toBeInTheDocument();
    expect(calls.filter((c) => c.method === 'PUT')).toEqual([
      { method: 'PUT', path: '/remap/razer:tartarus-v2', body: { enabled: true, bindings: { KEY_1: 'key:KEY_W' }, sends: {} } },
    ]);
    noProblem();
  });

  it('switches all remapping off from the top bar, and back on from Customize', async () => {
    let on = true;
    const device = () => ({ ...TARTARUS_REMAP, enabled: true, active: on });
    const all = () => ({ available: true, on, remapped: ['razer:tartarus-v2'], active: on ? ['razer:tartarus-v2'] : [] });
    ({ calls } = mockApi({
      ...backend(),
      '/remap': all,
      '/remap/razer:tartarus-v2': device,
      'PUT /remap': (body) => {
        on = (body as { on: boolean }).on;
        return all();
      },
    }));
    render(<App />);
    await screen.findByText('Razer Tartarus V2');
    await open(/^Keypad/);
    await userEvent.click(await screen.findByRole('button', { name: 'Customize' }));
    expect(await screen.findByText('Active · 1 binding on the device')).toBeInTheDocument();
    await userEvent.click(screen.getByRole('switch', { name: 'All remapping' }));
    expect(await screen.findByText('Paused · the device works as normal')).toBeInTheDocument();
    expect(screen.getByRole('switch', { name: 'All remapping' })).not.toBeChecked();
    // This device's own switch stays as it was.
    expect(screen.getByRole('switch', { name: 'Stop remapping this device' })).toBeChecked();
    await userEvent.click(screen.getByRole('button', { name: 'Turn it on' }));
    expect(await screen.findByText('Active · 1 binding on the device')).toBeInTheDocument();
    expect(calls.filter((c) => c.method === 'PUT').map((c) => c.body)).toEqual([{ on: false }, { on: true }]);
    noProblem();
  });

  it('lets every mock device be remapped', async () => {
    render(<App />);
    await screen.findByText('Razer Tartarus V2');
    for (const page of [/^Mouse/, /^Keyboard/]) {
      await open(page);
      await userEvent.click(await screen.findByRole('button', { name: 'Customize' }));
      expect(await screen.findByRole('switch', { name: 'Send these bindings to the device' })).toBeInTheDocument();
      expect(screen.queryByText(/can't be remapped from here/)).not.toBeInTheDocument();
    }
    for (const path of ['/remap/razer:viper-ultimate', '/remap/razer:blackwidow-v3-pro'])
      expect(calls).toContainEqual(expect.objectContaining({ method: 'GET', path }));
    expect(changes()).toEqual([]);
  });

  it('keeps the sound effects in a profile when asked', async () => {
    Element.prototype.scrollIntoView = () => {}; // the editor scrolls into view; jsdom has no layout
    let saved: unknown;
    ({ calls } = mockApi({
      ...backend(),
      '/remap/razer:tartarus-v2': TARTARUS_REMAP,
      'POST /profiles': (body) => {
        saved = body;
        return {
          version: 1,
          name: 'Movie night',
          saved: '2026-12-20T20:00:00Z',
          devices: [],
          sound: { surround: { enabled: true }, eq: { enabled: true }, crossfeed: { enabled: false } },
        };
      },
    }));
    render(<App />);
    await screen.findByText('Razer Tartarus V2');
    await open(/^Profiles/);
    await userEvent.click(await screen.findByRole('button', { name: /New Profile/ }));
    await userEvent.type(screen.getByPlaceholderText(/e.g. FPS/), 'Movie night');
    const save = screen.getByRole('button', { name: 'Save profile' });
    // Unpick the devices' settings: sound alone is enough for a profile.
    for (const picked of screen.getAllByRole('button', { pressed: true })) await userEvent.click(picked);
    expect(save).toBeDisabled();
    // The Sound effects row's only choice (devices offer Lighting, Performance and Bindings).
    await userEvent.click(screen.getByRole('button', { name: 'Settings', pressed: false }));
    expect(save).toBeEnabled();
    await userEvent.click(save);
    await waitFor(() => expect(saved).toEqual({ name: 'Movie night', devices: {}, replace: false, sound: true }));
    noProblem();
  });

  it('starts a new profile from the top bar', async () => {
    ({ calls } = mockApi({
      ...backend(),
      '/remap/razer:tartarus-v2': TARTARUS_REMAP,
      '/profiles': { profiles: [], active: null },
    }));
    await reloadProfiles();
    render(<App />);
    await screen.findByText('Razer Tartarus V2');
    // The dashboard has no card for this: the menu does it all.
    expect(screen.queryByText('Active Profile')).not.toBeInTheDocument();
    const newProfile = async () => {
      await userEvent.click(screen.getByRole('button', { name: 'Profile: none applied' }));
      await userEvent.click(screen.getByRole('menuitem', { name: /New profile/ }));
    };
    await newProfile();
    expect(await screen.findByPlaceholderText(/e.g. FPS/)).toHaveFocus();

    // Also from the Profiles page itself, and only when asked: coming back later opens no form.
    await userEvent.click(screen.getByRole('button', { name: 'Cancel' }));
    expect(screen.queryByPlaceholderText(/e.g. FPS/)).not.toBeInTheDocument();
    await newProfile();
    expect(await screen.findByPlaceholderText(/e.g. FPS/)).toHaveFocus();
    await open(/^Dashboard/);
    await screen.findByText('Razer Tartarus V2');
    await open(/^Profiles/);
    expect(await screen.findByRole('heading', { name: /PROFILES/i, level: 1 })).toBeInTheDocument();
    expect(screen.queryByPlaceholderText(/e.g. FPS/)).not.toBeInTheDocument();
    noProblem();
    expect(changes()).toEqual([]);
  });

  it('has a PC page with the computer’s performance and an Alienware’s case lights', async () => {
    render(<App />);
    expect(await screen.findByText('Alienware Aurora R10')).toBeInTheDocument(); // on the dashboard
    await open(/^PC/);
    // It opens on the computer's performance: power mode, graphics card, app rules. Nothing to remap.
    expect(await screen.findByRole('region', { name: 'Power mode' })).toBeInTheDocument();
    expect(await screen.findByRole('button', { name: 'Balanced', pressed: true })).toBeInTheDocument();
    expect(await screen.findByRole('region', { name: 'Thermal mode' })).toBeInTheDocument();
    expect(await screen.findByRole('region', { name: 'Graphics card' })).toBeInTheDocument();
    expect(await screen.findByText('AMD Radeon RX 6700 XT (mock)')).toBeInTheDocument();
    expect(await screen.findByRole('region', { name: 'App rules' })).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Customize' })).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: 'Lighting' }));
    for (const zone of ['All', 'Alien Head', 'Front Ring', 'Lettering'])
      expect(await screen.findByRole('button', { name: zone })).toBeInTheDocument();
    expect(await screen.findByRole('button', { name: 'Built-in', pressed: true })).toBeInTheDocument();
    expect(calls.some((c) => c.path.startsWith('/remap/') && c.path.includes('alienware'))).toBe(false);
    noProblem();
    expect(changes()).toEqual([]);
  });
});

describe('the device Lighting tab', () => {
  /** The mock backend, with some answers replaced, and posting lighting allowed. */
  const serve = (routes: Record<string, unknown> = {}) => {
    ({ calls } = mockApi({
      ...backend(),
      '/remap/razer:tartarus-v2': TARTARUS_REMAP,
      'POST /lighting': { status: 'success' },
      ...routes,
    }));
  };
  const openLighting = async (page: RegExp) => {
    render(<App />);
    await screen.findByText('Razer Tartarus V2');
    await open(page);
    await userEvent.click(await screen.findByRole('button', { name: 'Lighting' }));
  };
  const picked = () => screen.getAllByRole('button', { pressed: true }).map((b) => b.textContent);
  const lightingPosts = () => calls.filter((c) => c.method === 'POST' && c.path === '/lighting').map((c) => c.body);

  it('shows the effect and colour the device has now', async () => {
    serve();
    await openLighting(/^Keypad/);
    expect(await screen.findByRole('button', { name: 'Static', pressed: true })).toBeInTheDocument();
    expect(screen.getByLabelText('Lighting colour')).toHaveValue('#44d62c');
    expect(picked()).toEqual(['Static']);
    expect(changes()).toEqual([]);
  });

  it('changes the colour of the effect showing, keeping its speed', async () => {
    serve({
      '/lighting/tartarus-mock-001': { matrix: { effect: 'reactive', colour_hex: '#FF0000', speed: 3, direction: 'right' } },
    });
    await openLighting(/^Keypad/);
    expect(await screen.findByRole('button', { name: 'Reactive', pressed: true })).toBeInTheDocument();
    expect(screen.getByLabelText('Lighting colour')).toHaveValue('#ff0000');
    fireEvent.change(screen.getByLabelText('Lighting colour'), { target: { value: '#0000ff' } });
    await waitFor(() => expect(lightingPosts()).toHaveLength(1));
    expect(lightingPosts()[0]).toEqual({
      serial: 'tartarus-mock-001',
      zone: 'matrix',
      effect: 'reactive',
      colour_hex: '#0000ff',
      speed: 3,
      direction: 'right',
    });
  });

  it('shows the wave’s direction', async () => {
    serve({ '/lighting/tartarus-mock-001': { matrix: { effect: 'wave', direction: 'left' } } });
    await openLighting(/^Keypad/);
    expect(await screen.findByRole('button', { name: 'left', pressed: true })).toBeInTheDocument();
    expect(picked()).toEqual(['Wave', 'left']);
  });

  it('says when per-key colours are showing', async () => {
    serve({ '/lighting/tartarus-mock-001': { matrix: { effect: 'custom', frame: [['#ff0000']] } } });
    await openLighting(/^Keypad/);
    expect(await screen.findByText(/Showing per-key colours from Chroma Studio/)).toBeInTheDocument();
    expect(screen.queryAllByRole('button', { pressed: true })).toEqual([]);
  });

  it('says when an effect it can’t set is showing', async () => {
    serve({ '/lighting/tartarus-mock-001': { matrix: { unsupported: 'breathDual' } } });
    await openLighting(/^Keypad/);
    expect(await screen.findByText(/an effect the Ctrl app can't set \(breathDual\)/)).toBeInTheDocument();
    expect(screen.queryAllByRole('button', { pressed: true })).toEqual([]);
  });

  it('shows each zone’s own look', async () => {
    const zoned = devices().map((d) =>
      d.id === 'viper-mock-001'
        ? {
            ...d,
            capabilities: {
              ...d.capabilities,
              zones: ['matrix', 'logo'],
              zone_effects: { matrix: ['static', 'spectrum', 'none'], logo: ['static', 'breath', 'none'] },
            },
          }
        : d,
    );
    serve({
      '/devices': zoned,
      '/lighting/viper-mock-001': {
        matrix: { effect: 'spectrum' },
        logo: { effect: 'breath', colour_hex: '#00e5ff' },
      },
    });
    await openLighting(/^Mouse/);
    expect(await screen.findByRole('button', { name: 'Spectrum', pressed: true })).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: 'Logo' }));
    expect(picked()).toEqual(['Logo', 'Breathing']);
    expect(screen.getByLabelText('Lighting colour')).toHaveValue('#00e5ff');
    // An effect set on a zone is what that zone shows when it's picked again.
    await userEvent.click(screen.getByRole('button', { name: 'Static' }));
    await userEvent.click(screen.getByRole('button', { name: 'All' }));
    expect(picked()).toEqual(['All', 'Spectrum']);
    await userEvent.click(screen.getByRole('button', { name: 'Logo' }));
    await waitFor(() => expect(picked()).toEqual(['Logo', 'Static']));
    expect(lightingPosts()).toEqual([
      { serial: 'viper-mock-001', zone: 'logo', effect: 'static', colour_hex: '#00e5ff', speed: 2, direction: 'right' },
    ]);
  });

  it('sets one of a PC’s zones, and Built-in only for all of them', async () => {
    serve();
    render(<App />);
    await screen.findByText('Alienware Aurora R10');
    await open(/^PC/);
    await userEvent.click(await screen.findByRole('button', { name: 'Lighting' }));
    await userEvent.click(await screen.findByRole('button', { name: 'Front Ring' }));
    expect(screen.queryByRole('button', { name: 'Built-in' })).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: 'Static' }));
    await waitFor(() => expect(lightingPosts()).toHaveLength(1));
    expect(lightingPosts()[0]).toMatchObject({ serial: 'alienware-mock-001', zone: 'ring', effect: 'static' });
    await userEvent.click(screen.getByRole('button', { name: 'All' }));
    expect(screen.getByRole('button', { name: 'Built-in' })).toBeInTheDocument();
  });

  it('sets a GameSir controller’s lights, saying they’re saved on it', async () => {
    serve();
    render(<App />);
    await screen.findByText('GameSir T4 Kaleid');
    await open(/^Controller/);
    // It opens on its Performance settings (report rate, rumble); its lights are on Lighting.
    expect(await screen.findByRole('region', { name: 'Controller settings' })).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: 'Lighting' }));
    expect(await screen.findByText(/keeps these lights itself/)).toBeInTheDocument();
    for (const zone of ['All', 'Left', 'Right', 'Logo'])
      expect(await screen.findByRole('button', { name: zone })).toBeInTheDocument();
    expect(await screen.findByRole('button', { name: 'Built-in', pressed: true })).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: 'Logo' }));
    expect(screen.queryByRole('button', { name: 'Built-in' })).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: 'Static' }));
    await waitFor(() => expect(lightingPosts()).toHaveLength(1));
    expect(lightingPosts()[0]).toMatchObject({ serial: 'gamesir-mock-001', zone: 'logo', effect: 'static' });
  });

  it('previews a controller’s lights on a sketch, since the stand-in photo has none', () => {
    const settings = { effect: 'static', color: '#ff0000', speed: 2, direction: 'right' as const, brightness: 100 };
    const pad = { name: 'GameSir T4 Kaleid', type: 'controller', catalog_id: 'xbox-controller' };
    render(<DeviceLightingPreview device={pad} zones={['logo']} settings={settings} />);
    // The Xbox photo's lights aren't mapped, so the drawn sketch (unlabelled) stands in for it.
    expect(screen.queryByRole('img', { name: /lighting preview/ })).not.toBeInTheDocument();
    expect(document.querySelector('canvas')).toBeInTheDocument();
  });

  it('keeps a change made while the look was being read', async () => {
    let answer: (look: unknown) => void = () => {};
    serve({ '/lighting/tartarus-mock-001': () => new Promise((resolve) => (answer = resolve)) });
    await openLighting(/^Keypad/);
    await userEvent.click(await screen.findByRole('button', { name: 'Spectrum' }));
    answer({ matrix: { effect: 'static', colour_hex: '#44d62c' } });
    await waitFor(() => expect(lightingPosts()).toHaveLength(1));
    await new Promise((r) => setTimeout(r, 50));
    expect(picked()).toEqual(['Spectrum']);
  });
});
