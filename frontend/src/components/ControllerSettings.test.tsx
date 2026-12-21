import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it } from 'vitest';
import type { ControllerSettings as Settings, Device, DeviceState } from '../api';
import { json, mockApi, type Call } from '../test/api';
import recorded from '../test/backend.json';
import { ControllerSettings } from './ControllerSettings';

const ID = 'gamesir-mock-001';
const pad = () => (recorded['/devices'].body as Device[]).find((d) => d.id === ID)!;
const state = () => structuredClone(recorded[`/device/${ID}`].body) as DeviceState;

let calls: Call[];
const posts = () => calls.filter((c) => c.method === 'POST').map((c) => ({ path: c.path, body: c.body }));

/** A controller that saves changes after `trips` looks, as the real one does a moment later. */
function backend(start: Settings = state().controller!, trips = 0) {
  let settings = start;
  let waiting = 0;
  ({ calls } = mockApi({
    [`/device/${ID}`]: () => {
      if (settings.pending && waiting-- <= 0) settings = { ...settings, pending: false, known: true };
      return { ...state(), controller: settings };
    },
    'POST /controller/settings': (body) => {
      const { serial: _, ...change } = body as Record<string, unknown>;
      if (change.report_rate === 125) return json({ detail: 'The report rate can be 250, 500, 1000 Hz' }, 400);
      settings = { ...settings, ...change, pending: true };
      waiting = trips;
      return { status: 'success' };
    },
    'POST /controller/settings/read': () => {
      settings = { ...settings, pending: true, report_rate: 250, rumble: [60, 60], lights_off: 10 };
      waiting = trips;
      return { status: 'success' };
    },
  }));
  return () => settings;
}

const show = (initial: Settings = state().controller!) =>
  render(<ControllerSettings serial={ID} caps={pad().capabilities} initial={initial} />);

describe('ControllerSettings', () => {
  it('shows what the controller has and changes the report rate', async () => {
    backend();
    show();
    const rates = screen.getByRole('group', { name: 'Report rate' });
    expect(within(rates).getByRole('button', { name: '250 Hz' })).toHaveAttribute('aria-pressed', 'true');
    expect(screen.getByLabelText('Left rumble')).toHaveValue('60');
    expect(screen.getByLabelText('Lights sleep')).toHaveValue('10');
    // Off isn't offered for rumble.
    expect(within(screen.getByLabelText('Left rumble')).queryByText('0%')).toBeNull();

    await userEvent.click(within(rates).getByRole('button', { name: '1000 Hz' }));
    await waitFor(() =>
      expect(within(rates).getByRole('button', { name: '1000 Hz' })).toHaveAttribute('aria-pressed', 'true'),
    );
    expect(posts()).toEqual([{ path: '/controller/settings', body: { serial: ID, report_rate: 1000 } }]);
  });

  it('says it is saving until the controller has the change', async () => {
    backend(undefined, 1);
    show();
    await userEvent.selectOptions(screen.getByLabelText('Right rumble'), '100');
    expect(await screen.findByText(/Saving to the controller/)).toBeInTheDocument();
    expect(posts()[0].body).toEqual({ serial: ID, rumble: [60, 100] });
    await waitFor(() => expect(screen.getByRole('status')).toHaveTextContent('keeps these itself'), { timeout: 4000 });
    await userEvent.selectOptions(screen.getByLabelText('Lights sleep'), '0');
    expect(posts()[1].body).toEqual({ serial: ID, lights_off: 0 });
  });

  it('reads the settings when they aren’t known yet', async () => {
    const unknown: Settings = {
      report_rate: null,
      rumble: null,
      lights_off: null,
      known: false,
      read_at: null,
      pending: false,
      status: 'ok',
    };
    backend(unknown);
    show(unknown);
    expect(screen.getByRole('status')).toHaveTextContent("hasn't read these");
    expect(screen.getByLabelText('Left rumble')).toHaveValue('');
    await userEvent.click(screen.getByRole('button', { name: 'Read from the controller' }));
    await waitFor(() => expect(screen.getByLabelText('Left rumble')).toHaveValue('60'));
    expect(posts()).toEqual([{ path: '/controller/settings/read', body: { serial: ID } }]);
  });

  it('says when a change didn’t reach the controller, or was refused', async () => {
    backend({ ...state().controller!, status: 'error' });
    show({ ...state().controller!, status: 'error' });
    expect(screen.getByRole('status')).toHaveTextContent("didn't reach the controller");
    backend();
    await userEvent.click(screen.getByRole('button', { name: '500 Hz' }));
    await waitFor(() => expect(screen.getByRole('status')).toHaveTextContent('keeps these itself'));
  });
});
