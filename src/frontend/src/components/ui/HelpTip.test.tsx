import { useState } from 'react';
import { describe, expect, it } from 'vitest';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { HelpTip } from '@/components/ui/HelpTip';

const EXPLANATION =
  'Zones are provider geometry or an approximate ring, never observed extent.';

function renderTip() {
  render(
    <div>
      <h2>Workspace map</h2>
      <HelpTip label="Workspace map">{EXPLANATION}</HelpTip>
      <button type="button">Outside</button>
    </div>,
  );
  return screen.getByRole('button', { name: 'About Workspace map' });
}

/** An enclosing dialog that also closes on Escape, to prove propagation. */
function DialogWithTip() {
  const [dialogOpen, setDialogOpen] = useState(true);
  if (!dialogOpen) return <p>dialog closed</p>;
  return (
    <div
      role="dialog"
      aria-label="Test dialog"
      onKeyDown={(event) => {
        if (event.key === 'Escape') setDialogOpen(false);
      }}
    >
      <HelpTip label="Inside dialog">{EXPLANATION}</HelpTip>
      <button type="button">Dialog action</button>
    </div>
  );
}

describe('HelpTip', () => {
  it('is closed by default, renders no popover, and names no control target', () => {
    const button = renderTip();

    expect(button).toHaveAttribute('aria-expanded', 'false');
    // D-86: `aria-controls` must never name an element that is not in the DOM.
    expect(button).not.toHaveAttribute('aria-controls');
    expect(screen.queryByTestId('help-tip')).not.toBeInTheDocument();
    expect(screen.queryByText(EXPLANATION)).not.toBeInTheDocument();
  });

  it('renders the explanation only while open', async () => {
    const user = userEvent.setup();
    const button = renderTip();

    expect(screen.queryByText(EXPLANATION)).not.toBeInTheDocument();

    await user.click(button);
    const id = button.getAttribute('aria-controls');
    expect(id).toBeTruthy();
    const popover = document.getElementById(id!);
    expect(popover).not.toBeNull();
    expect(popover).toBe(screen.getByTestId('help-tip'));
    // A disclosure, not a tooltip: no role promises hover/focus behaviour.
    expect(popover).not.toHaveAttribute('role');
    expect(screen.getByText(EXPLANATION)).toBeVisible();

    await user.click(button);
    expect(button).not.toHaveAttribute('aria-controls');
    expect(screen.queryByTestId('help-tip')).not.toBeInTheDocument();
    expect(screen.queryByText(EXPLANATION)).not.toBeInTheDocument();
  });

  it('toggles aria-expanded and the popover on click', async () => {
    const user = userEvent.setup();
    const button = renderTip();

    await user.click(button);
    expect(button).toHaveAttribute('aria-expanded', 'true');
    expect(button).toHaveAttribute('aria-controls');
    expect(screen.getByTestId('help-tip')).toBeVisible();
    expect(screen.getByText(EXPLANATION)).toBeVisible();

    await user.click(button);
    expect(button).toHaveAttribute('aria-expanded', 'false');
    expect(button).not.toHaveAttribute('aria-controls');
    expect(screen.queryByTestId('help-tip')).not.toBeInTheDocument();
    expect(screen.queryByText(EXPLANATION)).not.toBeInTheDocument();
  });

  it('contributes no text to queries while closed (D-86 locator trap)', () => {
    const word = 'PENDING';
    render(
      <div>
        <span>{word}</span>
        <HelpTip label="Compliance checklist">
          {`A ${word} checklist item blocks approval.`}
        </HelpTip>
      </div>,
    );

    // The visible state word is the only match: the closed popover is not in
    // the DOM, so a substring locator can no longer resolve to hidden copy.
    const matches = screen.getAllByText(new RegExp(word));
    expect(matches).toHaveLength(1);
    expect(matches[0]).toHaveTextContent(word);
    expect(matches[0]).toBeVisible();
    expect(
      screen.queryByText(/checklist item blocks approval/i),
    ).not.toBeInTheDocument();
  });

  it('opens with Enter and Space and closes on Escape', async () => {
    const user = userEvent.setup();
    const button = renderTip();

    button.focus();
    await user.keyboard('{Enter}');
    expect(button).toHaveAttribute('aria-expanded', 'true');

    await user.keyboard('{Escape}');
    expect(button).toHaveAttribute('aria-expanded', 'false');
    expect(button).toHaveFocus();

    await user.keyboard(' ');
    expect(button).toHaveAttribute('aria-expanded', 'true');
    await user.keyboard('{Escape}');
    expect(button).toHaveAttribute('aria-expanded', 'false');
  });

  it('closes on an outside click', async () => {
    const user = userEvent.setup();
    const button = renderTip();

    await user.click(button);
    expect(screen.getByTestId('help-tip')).toBeVisible();

    await user.click(screen.getByRole('button', { name: 'Outside' }));
    expect(button).toHaveAttribute('aria-expanded', 'false');
    expect(screen.queryByTestId('help-tip')).not.toBeInTheDocument();
    expect(screen.queryByText(EXPLANATION)).not.toBeInTheDocument();
  });

  it('closes when focus leaves the button and popover group', async () => {
    const user = userEvent.setup();
    const button = renderTip();

    button.focus();
    await user.keyboard('{Enter}');
    expect(button).toHaveAttribute('aria-expanded', 'true');

    await user.tab();
    expect(button).toHaveAttribute('aria-expanded', 'false');
  });

  it('consumes Escape while open so an enclosing dialog closes on the second press', async () => {
    const user = userEvent.setup();
    render(<DialogWithTip />);

    const button = screen.getByRole('button', { name: 'About Inside dialog' });
    button.focus();
    await user.keyboard('{Enter}');
    expect(button).toHaveAttribute('aria-expanded', 'true');

    // First Escape: the tip closes and stops the event.
    await user.keyboard('{Escape}');
    expect(button).toHaveAttribute('aria-expanded', 'false');
    expect(screen.getByRole('dialog', { name: 'Test dialog' })).toBeInTheDocument();

    // Second Escape: no tip is open, so the dialog receives it.
    await user.keyboard('{Escape}');
    expect(screen.queryByRole('dialog', { name: 'Test dialog' })).not.toBeInTheDocument();
    expect(screen.getByText('dialog closed')).toBeInTheDocument();
  });
});
