import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it } from 'vitest';
import type { GpuState } from '../api';
import { json, mockApi, type Call } from '../test/api';
import recorded from '../test/backend.json';
import { GpuCard } from './GpuCard';

const start = () => structuredClone(recorded['/gpu'].body) as GpuState;

let calls: Call[];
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
      return { revert_in: 5 };
    },
    'POST /gpu/confirm': (body) => {
      if ((body as { keep: boolean }).keep === false && before) state = before;
      before = null;
      state = { ...state, pending_seconds: 0 };
      return state;
    },
  }));
}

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
