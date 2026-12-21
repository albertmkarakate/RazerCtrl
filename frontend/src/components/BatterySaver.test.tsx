import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it } from 'vitest';
import type { BatteryRule, BatteryStatus } from '../api';
import { reloadProfiles } from '../data/profiles';
import { json, mockApi, type Call } from '../test/api';
import recorded from '../test/backend.json';
import { BatterySaver } from './BatterySaver';

const PATH = '/battery-rules/viper-mock-001';
const start = () => structuredClone(recorded[PATH].body) as { rule: BatteryRule; status: BatteryStatus };

let calls: Call[];
const puts = () => calls.filter((c) => c.method === 'PUT').map((c) => c.body as BatteryRule);

/** A backend that keeps the rule, refuses levels too close together, and reports the status it's given. */
function backend(status: BatteryStatus = { active: false, battery: 64, charging: false }) {
  let state = { ...start(), status };
  ({ calls } = mockApi({
    [PATH]: () => state,
    [`PUT ${PATH}`]: (body) => {
      const rule = body as BatteryRule;
      if (rule.high - rule.low < 10) return json({ detail: 'The level it ends at must be at least 10 points above' }, 400);
      state = { ...state, rule };
      return state;
    },
    '/profiles': PROFILES,
  }));
}

const PROFILES = { active: null, profiles: [{ name: 'Quiet', devices: [] }, { name: 'Gaming', devices: [] }] };

const show = () =>
  render(<BatterySaver serial="viper-mock-001" pollRates={[125, 500, 1000]} hasLights hasSleep />);

beforeEach(async () => {
  mockApi({ '/profiles': PROFILES });
  await reloadProfiles();
});

describe('BatterySaver', () => {
  it('starts off, and switching it on picks the slowest polling, lights off and a short sleep', async () => {
    backend();
    show();
    const card = await screen.findByRole('region', { name: 'Battery saver' });
    expect(within(card).getByRole('status')).toHaveTextContent('Off. Battery 64%.');
    expect(within(card).getByLabelText('Polling')).not.toBeChecked();

    await userEvent.click(within(card).getByRole('switch', { name: 'Battery saver' }));
    await waitFor(() => expect(puts()).toHaveLength(1));
    expect(puts()[0]).toEqual({
      enabled: true,
      low: 20,
      high: 40,
      saver: { poll_rate: 125, brightness: 0, idle_time: 120, profile: null },
      back_profile: null,
    });
    expect(within(card).getByLabelText('Polling')).toBeChecked();
    expect(within(card).getByLabelText('Polling rate while saving')).toHaveValue('125');
    // 1000 Hz is the top rate, so it isn't offered for saving.
    expect(within(within(card).getByLabelText('Polling rate while saving')).queryByText('1000 Hz')).toBeNull();
  });

  it('keeps the end level 10 above the start, and offers profiles', async () => {
    backend();
    show();
    const card = await screen.findByRole('region', { name: 'Battery saver' });
    await userEvent.selectOptions(within(card).getByLabelText('Starts at'), '35');
    await waitFor(() => expect(puts()).toHaveLength(1));
    expect(puts()[0]).toMatchObject({ low: 35, high: 45 });
    // The end level's list starts 10 above.
    const ends = within(card).getByLabelText('Ends');
    expect(within(ends).queryByText('above 40%')).toBeNull();
    expect(within(ends).getByText('above 45%')).toBeInTheDocument();

    await userEvent.selectOptions(within(card).getByLabelText('Profile'), 'Quiet');
    await userEvent.selectOptions(within(card).getByLabelText('When it ends'), 'applies Gaming');
    await waitFor(() => expect(puts()).toHaveLength(3));
    expect(puts()[2]).toMatchObject({ saver: { profile: 'Quiet' }, back_profile: 'Gaming' });
  });

  it('says when the saver is on and what it did', async () => {
    backend({
      active: true,
      level: 18,
      since: '2026-12-21T09:30:00+0000',
      done: ['polling 125 Hz', 'lights off'],
      problems: ['sleep after 2 min: the mouse didn’t answer'],
    });
    show();
    const status = await screen.findByRole('status');
    expect(status).toHaveTextContent(/On since the battery reached 18% at .*: polling 125 Hz, lights off\./);
    expect(screen.getByText('sleep after 2 min: the mouse didn’t answer')).toBeInTheDocument();
  });

  it('puts the rule back and says why when the backend refuses it', async () => {
    backend();
    mockApi({
      [PATH]: start(),
      [`PUT ${PATH}`]: json({ detail: 'Pick at least one thing for the saver to do' }, 400),
      '/profiles': PROFILES,
    });
    show();
    const toggle = await screen.findByRole('switch', { name: 'Battery saver' });
    await userEvent.click(toggle);
    expect(await screen.findByRole('alert')).toHaveTextContent('Pick at least one thing');
    expect(toggle).toHaveAttribute('aria-checked', 'false');
  });

  it('leaves out what the device can’t change', async () => {
    backend();
    render(<BatterySaver serial="viper-mock-001" pollRates={[]} hasLights={false} hasSleep={false} />);
    const card = await screen.findByRole('region', { name: 'Battery saver' });
    expect(within(card).queryByLabelText('Polling')).toBeNull();
    expect(within(card).queryByLabelText('Lights')).toBeNull();
    expect(within(card).queryByLabelText('Sleep after')).toBeNull();
    expect(within(card).getByLabelText('Profile')).toBeInTheDocument();
  });
});
