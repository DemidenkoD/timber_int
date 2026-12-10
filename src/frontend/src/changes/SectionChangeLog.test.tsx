import { afterEach, describe, expect, it, vi } from 'vitest';
import { screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { demoUser, makeAuthValue, renderWithProviders } from '@/test/render';
import { SectionChangeLog } from '@/changes/SectionChangeLog';
import { changePage, changeRow } from '@/changes/testFixtures';

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: {
      'content-type': 'application/json',
      'x-request-id': 'req-test',
    },
  });
}

function stubFetch() {
  const calls: URL[] = [];
  const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
    const url = new URL(String(input), 'http://localhost');
    calls.push(url);
    return jsonResponse(changePage({ items: [changeRow()] }));
  });
  vi.stubGlobal('fetch', fetchMock);
  return calls;
}

function authWithRoles(roles: string[]) {
  return makeAuthValue({ user: { ...demoUser, roles } });
}

function renderFooter(
  roles: string[] = ['admin'],
  section: 'case' | 'stockpile' = 'case',
) {
  return renderWithProviders(
    <SectionChangeLog section={section} mode="LIVE" />,
    { auth: authWithRoles(roles) },
  );
}

afterEach(() => {
  vi.unstubAllGlobals();
});

describe('SectionChangeLog', () => {
  it('renders the Change log trigger for ADMIN', () => {
    renderFooter(['admin']);
    expect(
      screen.getByRole('button', { name: 'Change log' }),
    ).toBeInTheDocument();
  });

  it('renders the Change log trigger for MANAGER', () => {
    renderFooter(['manager']);
    expect(
      screen.getByRole('button', { name: 'Change log' }),
    ).toBeInTheDocument();
  });

  it('does not render the trigger for SPECIALIST even though /admin/audit may be readable', () => {
    const calls = stubFetch();
    renderFooter(['specialist']);
    expect(
      screen.queryByRole('button', { name: 'Change log' }),
    ).not.toBeInTheDocument();
    expect(calls).toHaveLength(0);
  });

  it('opens a labelled dialog scoped to the section and close returns focus to the trigger', async () => {
    const calls = stubFetch();
    const user = userEvent.setup();
    renderFooter(['manager']);

    const trigger = screen.getByRole('button', { name: 'Change log' });
    await user.click(trigger);

    const dialog = await screen.findByRole('dialog', {
      name: /case change log/i,
    });
    expect(await within(dialog).findByText('ops.manager')).toBeInTheDocument();
    await waitFor(() => expect(calls).toHaveLength(1));
    expect(calls[0]?.searchParams.get('entity_type')).toBe('case');
    expect(calls[0]?.searchParams.get('mode')).toBe('LIVE');

    await user.click(
      within(dialog).getByRole('button', { name: 'Close change log' }),
    );

    await waitFor(() =>
      expect(screen.queryByRole('dialog')).not.toBeInTheDocument(),
    );
    expect(trigger).toHaveFocus();
  });

  it('closes on Escape and returns focus to the trigger', async () => {
    stubFetch();
    const user = userEvent.setup();
    renderFooter(['admin'], 'stockpile');

    const trigger = screen.getByRole('button', { name: 'Change log' });
    await user.click(trigger);
    await screen.findByRole('dialog', { name: /stockpile change log/i });

    await user.keyboard('{Escape}');

    await waitFor(() =>
      expect(screen.queryByRole('dialog')).not.toBeInTheDocument(),
    );
    expect(trigger).toHaveFocus();
  });
});
