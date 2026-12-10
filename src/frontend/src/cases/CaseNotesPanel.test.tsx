import { afterEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import type { ComponentProps } from 'react';
import type { Mode } from '@/lib/api';
import type { CaseNote } from '@/lib/apiCases';
import { demoUser } from '@/test/render';
import { CaseNotesPanel } from './CaseNotesPanel';

const REGION_CODE = 'SAM-AMZ';
const CASE_ID = '22222222-2222-2222-2222-222222222222';
const USER_ID = 'user-demo';

function note(overrides: Partial<CaseNote> = {}): CaseNote {
  return {
    id: 'note-1',
    opportunity_id: CASE_ID,
    body: 'Internal commentary.',
    created_by: USER_ID,
    author_display_name: 'Demo Specialist',
    created_at: '2026-12-06T08:00:00Z',
    mode: 'LIVE',
    ...overrides,
  };
}

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'content-type': 'application/json' },
  });
}

interface Recorded {
  gets: URL[];
  posts: Array<{ url: URL; body: Record<string, unknown> }>;
}

interface StubOptions {
  get?: () => Response;
  post?: (
    body: Record<string, unknown>,
  ) => { response: Response; notes?: CaseNote[] };
}

function stubNotes(
  notes: CaseNote[],
  options: StubOptions = {},
): { calls: Recorded; setNotes: (next: CaseNote[]) => void } {
  let current = notes;
  const calls: Recorded = { gets: [], posts: [] };

  const fetchMock = vi.fn(
    async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = new URL(String(input), 'http://localhost');
      if (url.pathname !== `/api/v1/cases/${CASE_ID}/notes`) {
        return jsonResponse(
          {
            code: 'NOT_FOUND',
            message: `unexpected ${url.pathname}`,
            request_id: 'test',
          },
          404,
        );
      }

      if ((init?.method ?? 'GET') === 'GET') {
        calls.gets.push(url);
        return options.get ? options.get() : jsonResponse(current);
      }

      const body = JSON.parse(String(init?.body)) as Record<string, unknown>;
      calls.posts.push({ url, body });
      if (options.post) {
        const handled = options.post(body);
        if (handled.notes) current = handled.notes;
        return handled.response;
      }

      const created = note({
        id: 'note-created',
        body: String(body.body),
        created_at: '2026-12-06T10:00:00Z',
      });
      current = [...current, created];
      return jsonResponse(created, 201);
    },
  );

  vi.stubGlobal('fetch', fetchMock);
  return {
    calls,
    setNotes: (next) => {
      current = next;
    },
  };
}

function renderPanel(
  overrides: Partial<ComponentProps<typeof CaseNotesPanel>> = {},
) {
  const onRefresh = vi.fn();
  const props: ComponentProps<typeof CaseNotesPanel> = {
    regionCode: REGION_CODE,
    caseId: CASE_ID,
    caseVersion: 4,
    mode: 'LIVE' as Mode,
    terminal: false,
    user: demoUser,
    refreshing: false,
    onRefresh,
    ...overrides,
  };
  render(<CaseNotesPanel {...props} />);
  return { onRefresh: props.onRefresh };
}

afterEach(() => {
  vi.unstubAllGlobals();
});

describe('CaseNotesPanel', () => {
  it('renders notes oldest first with the author name, id fallback and preserved line breaks', async () => {
    stubNotes([
      note({
        id: 'note-old',
        body: 'First line\nSecond line',
        author_display_name: 'Ada Reviewer',
        created_at: '2026-12-06T08:00:00Z',
      }),
      note({
        id: 'note-new',
        body: 'No display name available.',
        author_display_name: '',
        created_by: 'author-uuid-fallback',
        created_at: '2026-12-06T09:00:00Z',
      }),
    ]);
    renderPanel();

    const list = await screen.findByRole('list', {
      name: 'Case notes, oldest first',
    });
    const items = within(list).getAllByRole('listitem');
    expect(items).toHaveLength(2);

    expect(items[0]).toHaveTextContent('Ada Reviewer');
    expect(items[1]).toHaveTextContent('author-uuid-fallback');
    expect(items[1]).not.toHaveTextContent('password');
    expect(items[1]).not.toHaveTextContent('hash');

    const bodyParagraph = items[0]?.querySelector('p.whitespace-pre-wrap');
    expect(bodyParagraph?.textContent).toBe('First line\nSecond line');

    expect(screen.queryByRole('button', { name: /edit|delete/i })).toBeNull();
    expect(screen.queryByRole('link', { name: /edit|delete/i })).toBeNull();
    expect(screen.getByText(/Append-only · no edit or delete/)).toBeVisible();
  });

  it('shows an explicit empty state that is not an all-clear', async () => {
    stubNotes([]);
    renderPanel();

    expect(await screen.findByText('No case notes recorded')).toBeVisible();
    expect(screen.getByText(/not an all-clear/i)).toBeVisible();
    expect(screen.getByText(/notes are internal commentary, not evidence/i)).toBeVisible();
  });

  it('requires a non-blank body and submits the stripped body with the case version', async () => {
    const user = userEvent.setup();
    const server = stubNotes([]);
    const { onRefresh } = renderPanel();

    await screen.findByText('No case notes recorded');
    const submit = screen.getByRole('button', { name: 'Add case note' });
    const textarea = screen.getByLabelText(/Note body/);

    expect(submit).toBeDisabled();
    await user.type(textarea, '   ');
    expect(submit).toBeDisabled();

    await user.clear(textarea);
    await user.type(textarea, '  Checked ownership and origin.  ');
    expect(submit).toBeEnabled();
    await user.click(submit);

    await waitFor(() => expect(server.calls.posts).toHaveLength(1));
    expect(server.calls.posts[0]?.body).toEqual({
      body: 'Checked ownership and origin.',
      version: 4,
    });
    expect(onRefresh).toHaveBeenCalledTimes(1);
    expect(
      await screen.findByText(/Case note note-created recorded/),
    ).toBeVisible();
  });

  it('does not insert a note before the server accepts it', async () => {
    const user = userEvent.setup();
    let resolvePost!: (response: Response) => void;
    const pendingPost = new Promise<Response>((resolve) => {
      resolvePost = resolve;
    });

    vi.stubGlobal(
      'fetch',
      vi.fn((input: RequestInfo | URL, init?: RequestInit) => {
        const url = new URL(String(input), 'http://localhost');
        expect(url.pathname).toBe(`/api/v1/cases/${CASE_ID}/notes`);
        if ((init?.method ?? 'GET') === 'GET') {
          return Promise.resolve(jsonResponse([]));
        }
        return pendingPost;
      }),
    );

    const { onRefresh } = renderPanel();
    await screen.findByText('No case notes recorded');

    await user.type(screen.getByLabelText(/Note body/), 'Not accepted yet');
    await user.click(screen.getByRole('button', { name: 'Add case note' }));

    expect(screen.queryByText(/Case note note-created recorded/)).toBeNull();
    expect(
      screen.queryByRole('list', { name: 'Case notes, oldest first' }),
    ).toBeNull();
    expect(onRefresh).not.toHaveBeenCalled();

    resolvePost(
      jsonResponse(note({ id: 'note-created', body: 'Not accepted yet' }), 201),
    );

    expect(
      await screen.findByText(/Case note note-created recorded/),
    ).toBeVisible();
    expect(onRefresh).toHaveBeenCalledTimes(1);
  });

  it('reports a stale write as not applied and re-reads the list', async () => {
    const user = userEvent.setup();
    const server = stubNotes([], {
      post: () => ({
        response: jsonResponse(
          {
            code: 'STALE_VERSION',
            message: 'The case version is stale.',
            request_id: 'req-stale-note',
          },
          409,
        ),
      }),
    });
    const { onRefresh } = renderPanel();

    await screen.findByText('No case notes recorded');
    await user.type(screen.getByLabelText(/Note body/), 'Attempted note');
    await user.click(screen.getByRole('button', { name: 'Add case note' }));

    const alert = await screen.findByRole('alert');
    expect(alert).toHaveTextContent('Change not applied — stale version.');
    expect(
      within(alert).getByText(/Your case note was NOT applied/),
    ).toBeVisible();
    expect(within(alert).getByText(/STALE_VERSION/)).toBeVisible();
    expect(onRefresh).toHaveBeenCalledTimes(1);
    await waitFor(() => expect(server.calls.gets.length).toBeGreaterThanOrEqual(2));
  });

  it.each([
    [403, 'Role or region scope denies the note'],
    [404, 'Case not found in this namespace'],
    [422, 'Body must be between 1 and 4000 characters'],
  ] as const)(
    'surfaces a %s response message verbatim without claiming success',
    async (status, message) => {
      const user = userEvent.setup();
      stubNotes([], {
        post: () => ({
          response: jsonResponse(
            {
              code:
                status === 403
                  ? 'FORBIDDEN'
                  : status === 404
                    ? 'NOT_FOUND'
                    : 'VALIDATION_ERROR',
              message,
              request_id: `req-${status}`,
            },
            status,
          ),
        }),
      });
      const { onRefresh } = renderPanel();

      await screen.findByText('No case notes recorded');
      await user.type(screen.getByLabelText(/Note body/), 'Attempted note');
      await user.click(screen.getByRole('button', { name: 'Add case note' }));

      expect(await screen.findByText(message)).toBeVisible();
      expect(screen.queryByText(/Case note .* recorded/)).toBeNull();
      expect(onRefresh).not.toHaveBeenCalled();
    },
  );

  it('keeps the add form available on a terminal case while saying it changes no workflow state', async () => {
    const user = userEvent.setup();
    stubNotes([note({ body: 'Historical commentary' })]);
    renderPanel({ terminal: true });

    expect(await screen.findByText('Historical commentary')).toBeVisible();
    expect(screen.getByText(/This case is terminal/)).toBeVisible();
    expect(
      screen.getByText(/changes no status, priority, eligibility or compliance/i),
    ).toBeVisible();

    const submit = screen.getByRole('button', { name: 'Add case note' });
    expect(submit).toBeDisabled();
    await user.type(screen.getByLabelText(/Note body/), 'Post-close note');
    expect(submit).toBeEnabled();
  });

  it('labels REPLAY notes as synthetic scenario records and requests the REPLAY namespace', async () => {
    const server = stubNotes([note({ mode: 'REPLAY' })]);
    renderPanel({ mode: 'REPLAY' });

    expect(
      await screen.findByText(/synthetic scenario record/),
    ).toBeVisible();
    expect(
      screen.getByText('REPLAY · synthetic scenario record'),
    ).toBeVisible();
    expect(screen.getByText(/LIVE and REPLAY notes never mix/i)).toBeVisible();
    expect(server.calls.gets[0]?.searchParams.get('mode')).toBe('REPLAY');
  });

  it('shows a load error instead of pretending the note list is empty', async () => {
    stubNotes([], {
      get: () =>
        jsonResponse(
          {
            code: 'SERVICE_UNAVAILABLE',
            message: 'The note service is unavailable.',
            request_id: 'req-notes-down',
          },
          503,
        ),
    });
    renderPanel();

    expect(await screen.findByText('Case notes could not be loaded')).toBeVisible();
    expect(screen.getByText('The note service is unavailable.')).toBeVisible();
    expect(screen.queryByText('No case notes recorded')).toBeNull();
  });
});
