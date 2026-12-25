import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { mockApi } from '../test/api';
import { BindingPicker } from './BindingPicker';

const HELLO = {
  id: 'm1',
  name: 'Say hello',
  repeat: 'once',
  steps: [
    { key: 'KEY_H', down: true },
    { key: 'KEY_H', down: false },
  ],
};

beforeEach(() => {
  mockApi({ '/macros': { macros: [HELLO] } });
});

const setup = (props: Partial<Parameters<typeof BindingPicker>[0]> = {}) => {
  const onChange = vi.fn();
  const user = userEvent.setup();
  render(<BindingPicker buttonId="side-btn-2" binding={undefined} code="BTN_SIDE" onChange={onChange} {...props} />);
  return { onChange, user };
};

describe('BindingPicker', () => {
  it('asks for a control when none is selected', () => {
    setup({ buttonId: null });
    expect(screen.getByText(/Pick a control on the device/)).toBeInTheDocument();
  });

  it('shows the selected control and its binding', () => {
    setup({ binding: 'key:KEY_LEFTCTRL+KEY_S' });
    expect(screen.getByText('Side Btn 2')).toBeInTheDocument();
    expect(screen.getByText('Ctrl + S')).toBeInTheDocument();
  });

  it('binds a combo pressed on the keyboard', async () => {
    const { onChange, user } = setup();
    await user.click(screen.getByRole('button', { name: /Press a key/ }));
    expect(screen.getByRole('button', { name: /Esc cancels/ })).toBeInTheDocument();
    await user.keyboard('{Control>}s{/Control}');
    expect(onChange).toHaveBeenCalledTimes(1);
    expect(onChange).toHaveBeenCalledWith('key:KEY_LEFTCTRL+KEY_S');
    expect(screen.getByRole('button', { name: 'Press a key…' })).toBeInTheDocument();
  });

  it('binds a modifier pressed and released on its own', async () => {
    const { onChange, user } = setup();
    await user.click(screen.getByRole('button', { name: /Press a key/ }));
    await user.keyboard('{Shift}');
    expect(onChange).toHaveBeenCalledTimes(1);
    expect(onChange).toHaveBeenCalledWith('key:KEY_LEFTSHIFT');
  });

  it('stops listening on Escape without binding anything', async () => {
    const { onChange, user } = setup();
    await user.click(screen.getByRole('button', { name: /Press a key/ }));
    await user.keyboard('{Escape}');
    expect(onChange).not.toHaveBeenCalled();
    expect(screen.getByRole('button', { name: 'Press a key…' })).toBeInTheDocument();
  });

  it('binds a key with the modifiers chosen to hold with it', async () => {
    const { onChange, user } = setup();
    await user.click(screen.getByRole('button', { name: '⌃ Ctrl' }));
    await user.click(screen.getByTitle('A'));
    expect(onChange).toHaveBeenCalledWith('key:KEY_LEFTCTRL+KEY_A');
  });

  it('finds actions by searching', async () => {
    const { onChange, user } = setup();
    await user.type(screen.getByRole('searchbox', { name: 'Search keys and actions' }), 'screensh');
    await user.click(screen.getByRole('button', { name: /Screenshot/ }));
    expect(onChange).toHaveBeenCalledWith('Screenshot');
  });

  it('shows actions it can’t do, and doesn’t bind them', async () => {
    const { onChange, user } = setup();
    await user.click(screen.getByRole('button', { name: 'Media' }));
    const launch = screen.getByRole('button', { name: /Launch Application/ });
    expect(launch).toBeDisabled();
    expect(launch).toHaveTextContent("The Ctrl app can't open files or programs yet");
    await user.click(launch);
    expect(onChange).not.toHaveBeenCalled();
  });

  it('binds Type Text with the text to type', async () => {
    const { onChange, user } = setup();
    await user.click(screen.getByRole('button', { name: 'Text' }));
    await user.click(screen.getByRole('button', { name: /Type Text/ }));
    const field = screen.getByRole('textbox', { name: 'Text to type' });
    expect(field).toHaveFocus();
    expect(screen.getByRole('button', { name: 'Use' })).toBeDisabled();
    await user.type(field, 'gg wp{Enter}');
    expect(onChange).toHaveBeenCalledWith('text:gg wp');
    expect(screen.queryByRole('textbox', { name: 'Text to type' })).not.toBeInTheDocument();
  });

  it('says what Type Text can’t type', async () => {
    const { onChange, user } = setup();
    await user.click(screen.getByRole('button', { name: 'Text' }));
    await user.click(screen.getByRole('button', { name: /Type Text/ }));
    await user.type(screen.getByRole('textbox', { name: 'Text to type' }), 'naïve');
    expect(screen.getByText(/Only the characters of a US keyboard/)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Use' })).toBeDisabled();
    await user.keyboard('{Enter}');
    expect(onChange).not.toHaveBeenCalled();
  });

  it('opens Type Text on the text it types, and explains it', async () => {
    const { user } = setup({ binding: 'text:hello' });
    expect(screen.getByText('Type “hello”')).toBeInTheDocument();
    expect(screen.getByText(/as a US keyboard would/)).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: 'Text' }));
    await user.click(screen.getByRole('button', { name: /Type Text/ }));
    expect(screen.getByRole('textbox', { name: 'Text to type' })).toHaveValue('hello');
  });

  it('explains a device action', () => {
    setup({ binding: 'Profile Cycle' });
    expect(screen.getByText('Applies the next profile on the Profiles page.')).toBeInTheDocument();
  });

  it('says when nothing matches', async () => {
    const { user } = setup();
    await user.type(screen.getByRole('searchbox', { name: 'Search keys and actions' }), 'zzzz');
    expect(screen.getByText('Nothing matches “zzzz”.')).toBeInTheDocument();
  });

  it('binds a saved macro', async () => {
    const { onChange, user } = setup();
    await user.click(screen.getByRole('button', { name: 'Macros' }));
    await user.click(await screen.findByRole('button', { name: /Say hello/ }));
    expect(onChange).toHaveBeenCalledWith('macro:m1');
  });

  it('clears a binding', async () => {
    const { onChange, user } = setup({ binding: 'key:KEY_V' });
    await user.click(screen.getByTitle('Clear binding'));
    expect(onChange).toHaveBeenCalledWith('Passthrough');
  });

  it('offers a controller stick its modes instead of keys', async () => {
    const { onChange, user } = setup({ buttonId: 'stick-left', code: 'STICK_LEFT' });
    expect(screen.queryByRole('searchbox', { name: 'Search keys and actions' })).not.toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: /Mouse Pointer/ }));
    expect(onChange).toHaveBeenCalledWith('Stick: Mouse Pointer');
  });
});
