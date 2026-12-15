import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import App from './App';
import { ErrorBoundary } from './components/ErrorBoundary';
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

// The Tartarus as a backend that can remap reports it (mock mode can't remap), and its remap.
const devices = () =>
  (recorded['/devices'].body as Device[]).map((d) =>
    d.id === 'tartarus-mock-001' ? { ...d, capabilities: { ...d.capabilities, has_remap: true } } : d,
  );
const TARTARUS_REMAP = {
  remap_id: 'razer:tartarus-v2',
  available: true,
  enabled: false,
  bindings: { KEY_1: 'key:KEY_W' },
  sends: {},
  active: false,
  error: null,
  not_applied: {},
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
  ({ calls } = mockApi({ ...backend(), '/devices': devices(), '/remap/razer:tartarus-v2': TARTARUS_REMAP }));
  // Studio's live sync sends lighting as it changes; this test only looks.
  localStorage.setItem('razerctrl.studio', JSON.stringify({ liveSync: false }));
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

  it('says on the System page whether RazerCtrl runs as a service', async () => {
    render(<App />);
    await screen.findByText('Razer Tartarus V2');
    await open(/^System/);
    const check = (await screen.findByRole('heading', { name: 'RazerCtrl service' })).closest('div.flex')!.parentElement!;
    expect(check).toHaveTextContent(/runs from a terminal/);
    expect(check).toHaveTextContent(/npm run service/);
    noProblem();
  });

  it('shows a Tartarus binding saved on the backend', async () => {
    render(<App />);
    await screen.findByText('Razer Tartarus V2');
    await open(/^Keypad/);
    await userEvent.click(await screen.findByRole('button', { name: 'Customize' }));
    expect(await screen.findByTitle('Key 01 → W')).toHaveClass('is-bound');
    expect(changes()).toEqual([]);
  });
});
