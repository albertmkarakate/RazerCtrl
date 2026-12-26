import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it } from 'vitest';
import type { Device, Remapping } from '../api';
import { reloadRemapping } from '../data/remapping';
import { json, mockApi, type Call } from '../test/api';
import { RemappingOffNote, RemappingSwitch } from './RemappingSwitch';

const PAD = [{ remap_id: '3537:1004', name: 'GameSir T4 Kaleid' }] as Device[];
const state = (next: Partial<Remapping> = {}): Remapping => ({
  available: true,
  on: true,
  remapped: ['3537:1004'],
  active: ['3537:1004'],
  ...next,
});

let calls: Call[];
/** The last state is shared by the whole app, so each test starts from its own. */
async function show(start: Remapping, put?: (body: unknown) => unknown) {
  ({ calls } = mockApi({ '/remap': start, ...(put ? { 'PUT /remap': put } : {}) }));
  await reloadRemapping();
  render(
    <>
      <RemappingSwitch devices={PAD} />
      <RemappingOffNote />
    </>,
  );
}
const toggle = () => screen.getByRole('switch', { name: 'All remapping' });

describe('RemappingSwitch', () => {
  it('names what is being remapped, and says what off means', async () => {
    await show(state(), (body) => state({ on: (body as Remapping).on, active: [] }));
    expect(screen.getByRole('status')).toHaveTextContent('On: Ctrl is remapping GameSir T4 Kaleid.');
    expect(screen.queryByText(/All remapping is off/)).not.toBeInTheDocument();
    await userEvent.click(toggle());
    await waitFor(() => expect(toggle()).not.toBeChecked());
    expect(screen.getByRole('status')).toHaveTextContent(/^Off: games and other apps have your devices/);
    expect(screen.getByText(/All remapping is off/)).toBeInTheDocument();
    expect(calls.filter((c) => c.method === 'PUT').map((c) => c.body)).toEqual([{ on: false }]);
  });

  it('shows a problem, and what the backend did anyway', async () => {
    const detail = "Remapping is off, but that couldn't be saved for the next start: disk full";
    let now = state();
    ({ calls } = mockApi({
      '/remap': () => now,
      'PUT /remap': () => {
        now = state({ on: false, active: [] });
        return json({ detail }, 500);
      },
    }));
    await reloadRemapping();
    render(<RemappingSwitch devices={PAD} />);
    await userEvent.click(toggle());
    expect(await screen.findByRole('alert')).toHaveTextContent(detail);
    expect(toggle()).not.toBeChecked();
  });

  it('ignores an answer from before the last change', async () => {
    let answer = (_: Remapping) => {};
    await show(state(), () => state({ on: false, active: [] }));
    mockApi({
      '/remap': () => new Promise<Remapping>((resolve) => (answer = resolve)),
      'PUT /remap': state({ on: false, active: [] }),
    });
    const old = reloadRemapping();
    await userEvent.click(toggle());
    await waitFor(() => expect(toggle()).not.toBeChecked());
    answer(state());
    await old;
    expect(toggle()).not.toBeChecked();
  });

  it('is not there when remapping can’t work', async () => {
    await show(state({ available: false }));
    expect(screen.queryByRole('switch')).not.toBeInTheDocument();
  });
});
