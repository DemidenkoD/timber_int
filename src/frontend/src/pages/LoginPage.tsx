import { useState, type FormEvent } from 'react';
import { Navigate, useLocation, useNavigate } from 'react-router-dom';
import { ApiError } from '@/lib/api';
import { AiBadge, ModeBadge, CURRENT_MODE } from '@/components/ui/ModeBadges';
import { Button } from '@/components/ui/Button';
import { HelpTip } from '@/components/ui/HelpTip';
import { TreeMark } from '@/components/ui/icons';
import { useAuth } from '@/state/auth';
import { cn } from '@/lib/cn';

interface FormErrors {
  username?: string;
  password?: string;
  form?: string;
  requestId?: string;
}

/** Mirrors the backend `LoginRequest` bound (1–64 characters). */
const USERNAME_MAX_LENGTH = 64;

function safeRedirect(state: unknown): string | undefined {
  if (!state || typeof state !== 'object') return undefined;
  const from = (state as { from?: unknown }).from;
  if (typeof from === 'string' && from.startsWith('/') && !from.startsWith('//')) {
    return from;
  }
  return undefined;
}

function inputClass(invalid: boolean): string {
  return cn(
    'min-h-10 w-full rounded-md border bg-white px-3 py-2 text-sm text-slate-900 shadow-sm placeholder:text-slate-500 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-600 focus-visible:ring-offset-1',
    invalid ? 'border-red-500' : 'border-slate-300',
  );
}

function errorMessage(error: unknown): FormErrors {
  if (error instanceof ApiError) {
    if (error.status === 429) {
      const wait =
        error.retryAfterSeconds !== undefined
          ? ` Try again in ${error.retryAfterSeconds} seconds.`
          : ' Try again shortly.';
      return { form: `Too many sign-in attempts.${wait}`, requestId: error.requestId };
    }
    if (error.status === 401) {
      // One generic message for every failure: never imply whether the
      // username exists (NFR-03, user enumeration).
      return { form: 'Username or password is incorrect.' };
    }
    if (error.status === 0) {
      return { form: error.message };
    }
    return { form: error.message, requestId: error.requestId };
  }
  return { form: 'Sign-in failed unexpectedly. Try again.' };
}

export function LoginPage() {
  const auth = useAuth();
  const navigate = useNavigate();
  const location = useLocation();
  const [username, setUsername] = useState('');
  const [password, setPassword] = useState('');
  const [showPassword, setShowPassword] = useState(false);
  const [errors, setErrors] = useState<FormErrors>({});
  const [pending, setPending] = useState(false);

  const redirectTo = safeRedirect(location.state) ?? '/';

  if (auth.status === 'authenticated') {
    return <Navigate to={redirectTo} replace />;
  }

  const validate = (): FormErrors => {
    const next: FormErrors = {};
    const trimmed = username.trim();
    if (!trimmed) next.username = 'Enter your username.';
    else if (trimmed.length > USERNAME_MAX_LENGTH) {
      next.username = `Username must be ${USERNAME_MAX_LENGTH} characters or fewer.`;
    }
    if (!password) next.password = 'Enter your password.';
    return next;
  };

  const onSubmit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (pending) return;
    const next = validate();
    setErrors(next);
    if (next.username || next.password) return;

    setPending(true);
    try {
      await auth.login({ username: username.trim(), password });
      navigate(redirectTo, { replace: true });
    } catch (error) {
      setErrors(errorMessage(error));
    } finally {
      setPending(false);
    }
  };

  if (auth.status === 'booting') {
    return (
      <div
        role="status"
        className="grid min-h-screen place-items-center bg-ink text-white"
      >
        <div className="text-center">
          <div className="mx-auto grid h-12 w-12 place-items-center rounded-lg bg-brand-700">
            <TreeMark />
          </div>
          <p className="mt-3 text-sm font-semibold">Checking session…</p>
          <p className="mt-1 text-xs text-slate-400">
            No operational data is shown until verification completes.
          </p>
        </div>
      </div>
    );
  }

  return (
    <div className="flex min-h-screen flex-col bg-canvas lg:flex-row">
      <aside className="hidden bg-ink bg-[radial-gradient(ellipse_at_top_left,_rgba(16,185,129,0.16),_transparent_55%)] px-10 py-12 text-white lg:flex lg:w-[46%] lg:flex-col lg:justify-between">
        <div>
          <div className="flex items-center gap-3">
            <span className="grid h-11 w-11 place-items-center rounded-lg bg-brand-700 ring-1 ring-brand-500/50">
              <TreeMark width={30} height={30} />
            </span>
            <span>
              <span className="block text-base font-semibold tracking-tight">
                Timber Intelligence
              </span>
              <span className="block text-[11px] uppercase tracking-[0.18em] text-slate-400">
                Acquisition desk
              </span>
            </span>
          </div>

          <p className="mt-16 max-w-lg text-4xl font-semibold leading-tight tracking-tight">
            Weather and sourcing intelligence for responsible timber acquisition.
          </p>
          <p className="mt-4 max-w-md text-sm leading-relaxed text-slate-300">
            Five operational regions across South America, the Gulf of Mexico and
            Asia. Every record carries its source, freshness and mode. Missing
            data is shown as UNKNOWN — never as an all-clear.
          </p>
          <div className="mt-6 flex flex-wrap gap-2">
            <ModeBadge mode={CURRENT_MODE} />
            <AiBadge onDark />
          </div>
          <ul
            aria-label="Covered regions"
            className="mt-6 flex max-w-md flex-wrap gap-1.5 text-[11px] text-slate-300"
          >
            {[
              'Amazon',
              'Gulf',
              'India',
              'China',
              'SE Asia',
            ].map((label) => (
              <li
                key={label}
                className="rounded-md border border-white/10 bg-white/5 px-2.5 py-1"
              >
                {label}
              </li>
            ))}
          </ul>
        </div>

        <div className="max-w-md space-y-2 text-[11px] leading-relaxed text-slate-400">
          <p>
            Phase 1 is deterministic and AI-free. Weather data by Open-Meteo.com
            (CC BY 4.0). Map data © OpenFreeMap · © OpenStreetMap contributors.
          </p>
          <p>
            Fictional demonstration platform: contractors, demands, documents and
            communications are synthetic.
          </p>
        </div>
      </aside>

      <main className="flex flex-1 items-center justify-center px-4 py-10 sm:px-8">
        <div className="w-full max-w-md">
          <div className="mb-6 flex items-center gap-3 lg:hidden">
            <span className="grid h-10 w-10 place-items-center rounded-md bg-ink text-brand-300">
              <TreeMark />
            </span>
            <span>
              <span className="block text-sm font-semibold text-slate-900">
                Timber Intelligence
              </span>
              <span className="block text-[10px] uppercase tracking-[0.16em] text-slate-500">
                Acquisition desk · Phase 1
              </span>
            </span>
          </div>

          <div className="rounded-xl border border-slate-200 bg-white p-6 shadow-panel sm:p-8">
            <div className="flex flex-wrap items-center gap-2">
              <ModeBadge mode={CURRENT_MODE} />
              <AiBadge />
            </div>
            <div className="mt-4 flex flex-wrap items-center gap-1.5">
              <h1 className="text-2xl font-semibold tracking-tight text-slate-950">
                Sign in
              </h1>
              <HelpTip label="Signing in">
                There is no role selector; your roles and region scope come from
                the server. Sessions use a short-lived access token held in memory
                and an HttpOnly refresh cookie. No provider key is ever sent to the
                browser.
              </HelpTip>
            </div>
            <p id="login-hint" className="mt-1 text-sm text-slate-600">
              Use the seeded credentials supplied by your platform administrator.
            </p>

            {errors.form ? (
              <div
                role="alert"
                className="mt-4 rounded-md border border-red-200 bg-red-50 px-3 py-2.5 text-sm text-red-800"
              >
                <p className="font-medium">{errors.form}</p>
                {errors.requestId ? (
                  <p className="mt-1 text-xs text-red-700">
                    Request ID:{' '}
                    <code className="rounded bg-white px-1 py-0.5 font-mono text-[11px]">
                      {errors.requestId}
                    </code>
                  </p>
                ) : null}
              </div>
            ) : null}

            <form className="mt-5 space-y-4" onSubmit={onSubmit} noValidate>
              <div>
                <label
                  htmlFor="login-username"
                  className="block text-xs font-semibold uppercase tracking-wide text-slate-600"
                >
                  Username
                </label>
                <input
                  id="login-username"
                  name="username"
                  type="text"
                  autoComplete="username"
                  autoCapitalize="none"
                  spellCheck={false}
                  autoFocus
                  value={username}
                  onChange={(event) => setUsername(event.target.value)}
                  aria-invalid={errors.username ? true : undefined}
                  aria-describedby={
                    errors.username ? 'login-username-error' : 'login-hint'
                  }
                  className={cn('mt-1.5', inputClass(Boolean(errors.username)))}
                  placeholder="admin"
                />
                {errors.username ? (
                  <p id="login-username-error" className="mt-1 text-xs text-red-700">
                    {errors.username}
                  </p>
                ) : null}
              </div>

              <div>
                <label
                  htmlFor="login-password"
                  className="block text-xs font-semibold uppercase tracking-wide text-slate-600"
                >
                  Password
                </label>
                <div className="relative mt-1.5">
                  <input
                    id="login-password"
                    name="password"
                    type={showPassword ? 'text' : 'password'}
                    autoComplete="current-password"
                    value={password}
                    onChange={(event) => setPassword(event.target.value)}
                    aria-invalid={errors.password ? true : undefined}
                    aria-describedby={
                      errors.password ? 'login-password-error' : 'login-hint'
                    }
                    className={cn(inputClass(Boolean(errors.password)), 'pr-20')}
                  />
                  <button
                    type="button"
                    onClick={() => setShowPassword((shown) => !shown)}
                    aria-pressed={showPassword}
                    className="absolute inset-y-0 right-0 rounded-r-md px-3 text-xs font-medium text-slate-600 hover:text-slate-900 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-600"
                  >
                    {showPassword ? 'Hide' : 'Show'}
                  </button>
                </div>
                {errors.password ? (
                  <p id="login-password-error" className="mt-1 text-xs text-red-700">
                    {errors.password}
                  </p>
                ) : null}
              </div>

              <Button type="submit" className="w-full" isLoading={pending}>
                {pending ? 'Signing in…' : 'Sign in'}
              </Button>
            </form>

            <p className="mt-4 text-center text-[11px] text-slate-500">
              Trouble signing in? Contact the platform administrator.
            </p>
          </div>
        </div>
      </main>
    </div>
  );
}
