import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it } from 'vitest';
import type { AppRule, AppRulesState } from '../api';
import { reloadProfiles } from '../data/profiles';
import { json, mockApi, type Call } from '../test/api';
import { AppRulesCard } from './AppRulesCard';

const PROFILES = { active: null, profiles: [{ name: 'Desk', devices: [] }, { name: 'Gaming', devices: [] }] };
const APPS = { running: ['Discovery-d.exe', 'firefox'], steam: [{ appid: 2073850, name: 'THE FINALS' }] };
const FINALS: AppRule & { id: string } = {
  id: 'a1',
  enabled: true,
  when: { kind: 'steam', appid: 2073850, name: 'THE FINALS' },
  power: 'performance',
  profile: 'Gaming',
  back_profile: null,
  game_mode: true,
  gpu_profile: null,
};

let calls: Call[];
const puts = () => calls.filter((c) => c.method === 'PUT').map((c) => (c.body as { rules: AppRule[] }).rules);

function backend(start: AppRulesState = { rules: [], status: { active: false } }) {
  let state = start;
  ({ calls } = mockApi({
    '/app-rules': () => state,
    '/app-rules/apps': APPS,
    '/profiles': PROFILES,
    'PUT /app-rules': (body) => {
      const { rules } = body as { rules: AppRule[] };
      if (rules.some((r) => r.when.kind === 'program' && r.when.name === 'bad'))
        return json({ detail: 'Name the program' }, 400);
      state = { ...state, rules: rules.map((r, i) => ({ ...r, id: r.id ?? `n${i}` })) };
      return state;
    },
  }));
}

beforeEach(async () => {
  mockApi({ '/profiles': PROFILES });
  await reloadProfiles();
});

describe('AppRulesCard', () => {
  it('adds a rule for a Steam game', async () => {
    backend();
    render(<AppRulesCard gpuProfiles={null} />);
    const card = await screen.findByRole('region', { name: 'App rules' });
    expect(await within(card).findByText('No rules yet.')).toBeInTheDocument();
    await userEvent.click(within(card).getByRole('button', { name: 'Add rule' }));
    const form = within(card).getByRole('group', { name: 'New app rule' });
    expect(within(form).getByRole('button', { name: 'Save rule' })).toBeDisabled(); // no game yet
    // Without LACT there are no GPU profiles to pick, and without firmware modes no thermal mode.
    expect(within(form).getByLabelText('GPU profile while it runs')).toBeDisabled();
    expect(within(form).queryByLabelText('Thermal mode while it runs')).not.toBeInTheDocument();
    await userEvent.selectOptions(await within(form).findByLabelText('Steam game'), '2073850');
    await userEvent.selectOptions(within(form).getByLabelText('Profile while it runs'), 'Gaming');
    await userEvent.selectOptions(within(form).getByLabelText('Profile when it closes'), 'Desk');
    await userEvent.click(within(form).getByRole('button', { name: 'Save rule' }));
    await waitFor(() => expect(puts()).toHaveLength(1));
    expect(puts()[0]).toEqual([
      {
        enabled: true,
        when: { kind: 'steam', appid: 2073850, name: 'THE FINALS' },
        power: 'performance',
        thermal: null,
        profile: 'Gaming',
        back_profile: 'Desk',
        game_mode: true,
        gpu_profile: null,
      },
    ]);
    const list = await within(card).findByRole('list', { name: 'App rules' });
    expect(within(list).getByText('THE FINALS')).toBeInTheDocument();
    expect(within(list).getByText('Performance mode, profile “Gaming”, Game mode; then “Desk”')).toBeInTheDocument();
  });

  it('adds a program rule with a GPU profile, and shows a refusal', async () => {
    backend();
    render(<AppRulesCard gpuProfiles={['Fast']} thermalModes={['quiet', 'balanced', 'balanced-performance']} />);
    const card = await screen.findByRole('region', { name: 'App rules' });
    await userEvent.click(await within(card).findByRole('button', { name: 'Add rule' }));
    const form = within(card).getByRole('group', { name: 'New app rule' });
    await userEvent.selectOptions(within(form).getByLabelText('What the rule watches for'), 'program');
    await userEvent.type(within(form).getByLabelText('Program name'), 'bad');
    await userEvent.click(within(form).getByRole('button', { name: 'Save rule' }));
    expect(await within(card).findByRole('alert')).toHaveTextContent('Name the program');

    await userEvent.clear(within(form).getByLabelText('Program name'));
    await userEvent.type(within(form).getByLabelText('Program name'), 'Discovery-d.exe');
    await userEvent.selectOptions(within(form).getByLabelText('Power mode while it runs'), '');
    await userEvent.click(within(form).getByLabelText(/Game mode on every keyboard/));
    expect(within(form).getByRole('button', { name: 'Save rule' })).toBeDisabled(); // nothing to do
    await userEvent.selectOptions(within(form).getByLabelText('GPU profile while it runs'), 'Fast');
    await userEvent.selectOptions(within(form).getByLabelText('Thermal mode while it runs'), 'quiet');
    await userEvent.click(within(form).getByRole('button', { name: 'Save rule' }));
    await waitFor(() => expect(puts()).toHaveLength(2));
    expect(puts()[1][0]).toMatchObject({
      when: { kind: 'program', name: 'Discovery-d.exe' },
      power: null,
      game_mode: false,
      gpu_profile: 'Fast',
      thermal: 'quiet',
    });
    expect(await within(card).findByText('Quiet thermal mode, GPU profile “Fast”')).toBeInTheDocument();
  });

  it('shows the running rule, switches rules off and deletes them', async () => {
    backend({
      rules: [FINALS],
      status: {
        active: true,
        rule: 'a1',
        label: 'THE FINALS',
        since: '2026-12-21T18:02:00+0000',
        done: ['profile “Gaming”', 'Performance mode'],
        problems: ['GPU profile: LACT isn’t set up'],
      },
    });
    render(<AppRulesCard gpuProfiles={null} />);
    const card = await screen.findByRole('region', { name: 'App rules' });
    const status = await within(card).findByRole('status');
    expect(status).toHaveTextContent(/Running for THE FINALS since .*: profile “Gaming”, Performance mode\./);
    expect(status).toHaveTextContent('GPU profile: LACT isn’t set up');

    await userEvent.click(within(card).getByRole('switch', { name: 'Rule for THE FINALS' }));
    await waitFor(() => expect(puts()).toHaveLength(1));
    expect(puts()[0][0]).toMatchObject({ id: 'a1', enabled: false });
    await userEvent.click(within(card).getByRole('button', { name: 'Delete the rule for THE FINALS' }));
    await waitFor(() => expect(puts()).toHaveLength(2));
    expect(puts()[1]).toEqual([]);
  });
});
