import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, describe, expect, it, vi } from 'vitest';
import type { GpuClockKey, GpuState } from '../api';
import { json, mockApi, type Call } from '../test/api';
import recorded from '../test/backend.json';
import { GpuCard } from './GpuCard';

const start = () => structuredClone(recorded['/gpu'].body) as GpuState;

let calls: Call[];
/** LACT's time to keep a change runs out. */
let timeOut: () => void;
const posts = (path: string) => calls.filter((c) => c.method === 'POST' && c.path === path).map((c) => c.body);

/** A LACT that takes one change at a time, until it's kept or undone. */
function backend() {
  let state = start();
  let before: GpuState | null = null;
  ({ calls } = mockApi({
    '/gpu': () => state,
    'POST /gpu/settings': (body) => {
      if (before) return json({ detail: 'There is an unconfirmed configuration change pending' }, 409);
      const { changes } = body as { changes: Record<string, unknown> };
      before = state;
      state = { ...state, pending_seconds: 5 };
      if (changes.performance_level) state = { ...state, performance_level: changes.performance_level as string };
      // As with amdgpu, a power profile comes with the Manual level.
      if (typeof changes.power_profile === 'number')
        state = {
          ...state,
          performance_level: 'manual',
          power_profile: { ...state.power_profile!, active: changes.power_profile },
        };
      for (const key of ['core_clock', 'memory_clock', 'voltage_offset'] as GpuClockKey[]) {
        if (!(key in changes)) continue;
        const set = changes[key] as number | null;
        const clock = state.clocks![key]!;
        state = { ...state, clocks: { ...state.clocks, [key]: { ...clock, set, current: set ?? clock.default! } } };
      }
      return { revert_in: 5 };
    },
    'POST /gpu/confirm': (body) => {
      if ((body as { keep: boolean }).keep === false && before) state = before;
      before = null;
      state = { ...state, pending_seconds: 0 };
      return state;
    },
  }));
  timeOut = () => {
    if (before) state = before;
    before = null;
  };
}

afterEach(() => vi.useRealTimers());

describe('GpuCard', () => {
  it('gives the command that turns LACT on', async () => {
    mockApi({
      '/gpu': {
        available: false,
        error: 'LACT isn’t running. Turn it on with: sudo systemctl enable --now lactd',
        enable: 'sudo systemctl enable --now lactd',
      },
    });
    render(<GpuCard />);
    expect(await screen.findByText('sudo systemctl enable --now lactd')).toBeInTheDocument();
    expect(screen.queryByLabelText('Power limit')).not.toBeInTheDocument();
  });

  it('shows the card, and asks to keep a change', async () => {
    backend();
    render(<GpuCard />);
    const card = await screen.findByRole('region', { name: 'Graphics card' });
    expect(await within(card).findByText('41°C')).toBeInTheDocument();
    expect(within(card).getByText('Hotspot')).toBeInTheDocument();
    expect(within(card).getByText(/forced High/)).toBeInTheDocument();
    expect(within(card).getByLabelText('Power limit')).toHaveValue('186');
    expect(within(card).getByLabelText('Power profile')).toHaveDisplayValue('Bootup default');

    await userEvent.selectOptions(within(card).getByLabelText('Performance level'), 'auto');
    expect(await within(card).findByRole('alert')).toHaveTextContent(/puts them back in 5 s/);
    expect(posts('/gpu/settings')).toEqual([{ changes: { performance_level: 'auto' } }]);
    // One change at a time: the controls wait for Keep or Undo.
    expect(within(card).getByLabelText('Performance level')).toBeDisabled();
    await userEvent.click(within(card).getByRole('button', { name: 'Keep' }));
    await waitFor(() => expect(posts('/gpu/confirm')).toEqual([{ keep: true }]));
    await waitFor(() => expect(within(card).queryByText(/puts them back/)).not.toBeInTheDocument());
    expect(within(card).getByLabelText('Performance level')).toHaveValue('auto');
  });

  it('undoes a change, and sets the fan', async () => {
    backend();
    render(<GpuCard />);
    const card = await screen.findByRole('region', { name: 'Graphics card' });
    await userEvent.selectOptions(await within(card).findByLabelText('Power profile'), '1');
    await waitFor(() =>
      expect(within(card).getByLabelText('Performance level')).toHaveDisplayValue('Manual: for the power profile'),
    );
    await userEvent.click(await within(card).findByRole('button', { name: 'Undo' }));
    await waitFor(() => expect(posts('/gpu/confirm')).toEqual([{ keep: false }]));
    await waitFor(() =>
      expect(within(card).getByLabelText('Performance level')).toHaveDisplayValue('High: highest clocks, always'),
    );
    expect(posts('/gpu/settings')).toEqual([{ changes: { power_profile: 1 } }]);

    await waitFor(() => expect(within(card).getByRole('button', { name: 'Fixed' })).toBeEnabled());
    await userEvent.click(within(card).getByRole('button', { name: 'Fixed' }));
    expect(within(card).getByLabelText('Fixed fan speed')).toHaveValue('50');
    await userEvent.click(within(card).getByRole('button', { name: 'Apply fan' }));
    await waitFor(() => expect(posts('/gpu/settings')).toHaveLength(2));
    expect(posts('/gpu/settings')[1]).toEqual({ changes: { fan: { mode: 'static', percent: 50 } } });
  });

  it('sets clocks and voltage together, and goes back to the card’s own', async () => {
    backend();
    render(<GpuCard />);
    const card = await screen.findByRole('region', { name: 'Graphics card' });
    const core = await within(card).findByLabelText('Highest core clock');
    const offset = within(card).getByLabelText('Voltage offset');
    expect(core).toHaveValue('2529');
    expect([core.getAttribute('min'), core.getAttribute('max')]).toEqual(['500', '2800']);
    // The voltage only goes down.
    expect([offset.getAttribute('min'), offset.getAttribute('max')]).toEqual(['-150', '0']);
    expect(within(card).getByText('887 mV')).toBeInTheDocument();
    expect(within(card).getByRole('button', { name: 'Apply clocks' })).toBeDisabled();
    expect(within(card).queryByRole('button', { name: 'Back to default' })).not.toBeInTheDocument();

    fireEvent.change(core, { target: { value: '2600' } });
    fireEvent.change(offset, { target: { value: '-50' } });
    expect(offset).toHaveAttribute('aria-valuetext', '−50 mV');
    expect(within(card).getByText(/default 2529 MHz/)).toBeInTheDocument();
    expect(posts('/gpu/settings')).toEqual([]); // nothing is sent until it's applied
    await userEvent.click(within(card).getByRole('button', { name: 'Apply clocks' }));
    // Only what was moved is sent.
    await waitFor(() =>
      expect(posts('/gpu/settings')).toEqual([{ changes: { core_clock: 2600, voltage_offset: -50 } }]),
    );
    await userEvent.click(await within(card).findByRole('button', { name: 'Keep' }));
    await waitFor(() => expect(within(card).queryByText(/puts them back/)).not.toBeInTheDocument());
    expect(within(card).getByLabelText('Highest core clock')).toHaveValue('2600');

    // Sliding one back to the card's own value drops the setting.
    fireEvent.change(within(card).getByLabelText('Voltage offset'), { target: { value: '0' } });
    await userEvent.click(within(card).getByRole('button', { name: 'Apply clocks' }));
    await waitFor(() => expect(posts('/gpu/settings')[1]).toEqual({ changes: { voltage_offset: null } }));
    await userEvent.click(await within(card).findByRole('button', { name: 'Keep' }));
    await waitFor(() => expect(within(card).queryByText(/puts them back/)).not.toBeInTheDocument());

    await userEvent.click(within(card).getByRole('button', { name: 'Back to default' }));
    await waitFor(() => expect(posts('/gpu/settings')[2]).toEqual({ changes: { core_clock: null } }));
  });

  it('shows the old values again when a change isn’t kept in time', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    backend();
    render(<GpuCard />);
    const card = await screen.findByRole('region', { name: 'Graphics card' });
    const core = await within(card).findByLabelText('Highest core clock');
    fireEvent.change(core, { target: { value: '2700' } });
    fireEvent.click(within(card).getByRole('button', { name: 'Apply clocks' }));
    expect(await within(card).findByText(/puts them back/)).toBeInTheDocument();
    expect(core).toHaveValue('2700');
    timeOut();
    // A second at a time, as the countdown is redrawn after each.
    for (let s = 0; s < 9; s++) await act(() => vi.advanceTimersByTimeAsync(1000));
    expect(within(card).queryByText(/puts them back/)).not.toBeInTheDocument();
    expect(core).toHaveValue('2529');
    expect(core).toBeEnabled();
  });

  it('says how to turn overclocking on, and leaves out what the card hasn’t got', async () => {
    mockApi({
      '/gpu': { ...start(), overdrive: false, overdrive_option: 'amdgpu.ppfeaturemask=0xfff7ffff', clocks: {} },
    });
    const { unmount } = render(<GpuCard />);
    expect(await screen.findByText(/kernel option amdgpu\.ppfeaturemask=0xfff7ffff/)).toBeInTheDocument();
    expect(screen.queryByText('Clocks and voltage')).not.toBeInTheDocument();
    unmount();

    const { memory_clock } = start().clocks!;
    // Set before the backend started, so the card's own clock isn't known.
    mockApi({ '/gpu': { ...start(), clocks: { memory_clock: { ...memory_clock!, set: 1050, current: 1050, default: null } } } });
    render(<GpuCard />);
    expect(await screen.findByLabelText('Highest memory clock')).toHaveValue('1050');
    expect(screen.queryByLabelText('Voltage offset')).not.toBeInTheDocument();
    expect(screen.queryByText(/never raises it/)).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Back to default' })).toBeEnabled();
  });

  it('adds a GPU profile and switches to it', async () => {
    backend();
    const withProfile = { ...start(), profiles: { names: ['Gaming'], current: 'Gaming', auto_switch: false } };
    ({ calls } = mockApi({ '/gpu': start(), 'POST /gpu/profiles': withProfile, 'PUT /gpu/profile': start() }));
    const names: (string[] | null)[] = [];
    render(<GpuCard onProfiles={(n) => names.push(n)} />);
    const card = await screen.findByRole('region', { name: 'Graphics card' });
    await userEvent.type(await within(card).findByLabelText('New GPU profile name'), 'Gaming{Enter}');
    await waitFor(() => expect(within(card).getByLabelText('GPU profile')).toHaveValue('Gaming'));
    expect(posts('/gpu/profiles')).toEqual([{ name: 'Gaming' }]);
    expect(names.at(-1)).toEqual(['Gaming']);
    await userEvent.selectOptions(within(card).getByLabelText('GPU profile'), '');
    await waitFor(() => expect(calls.some((c) => c.method === 'PUT' && c.path === '/gpu/profile')).toBe(true));
    expect(calls.find((c) => c.method === 'PUT')?.body).toEqual({ name: null });
  });
});
