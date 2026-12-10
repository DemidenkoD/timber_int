import { useEffect, useMemo, useState, type FormEvent } from 'react';
import { Badge } from '@/components/ui/Badge';
import { Button } from '@/components/ui/Button';
import { Panel } from '@/components/ui/Panel';
import { EmptyState, ErrorState, LoadingState } from '@/components/states';
import { API_BASE_URL, getAccessToken } from '@/lib/api';
import { useAuth } from '@/state/auth';

/**
 * Admin region configuration (P1-02, P1-15). Geometry is broad operational
 * territory, never a legal boundary; the caveat is always rendered.
 * Admin affordances are hidden for other roles, but hiding is not authorization.
 */

interface RegionApiRecord {
  id: string;
  code: string;
  name: string;
  level: string;
  timezone: string;
  active: boolean;
  geometry: { type: string; coordinates: unknown };
  centroid: { lon: number; lat: number };
  bbox: number[];
  geometry_note: string;
}

interface RegionDraft {
  code: string;
  name: string;
  timezone: string;
  active: boolean;
  geometry: string;
}

const NEW_DRAFT: RegionDraft = {
  code: '',
  name: '',
  timezone: 'UTC',
  active: true,
  geometry:
    '{"type":"MultiPolygon","coordinates":[[[[-60,-5],[-59,-5],[-59,-4],[-60,-4],[-60,-5]]]]}',
};

const inputClass =
  'mt-1 w-full rounded-md border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900 shadow-sm focus-visible:border-brand-500 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-600';
const labelClass = 'text-xs font-medium text-slate-700';
const statusMessage: Record<number, string> = {
  403: 'You do not have permission to change region configuration.',
  409: 'The change conflicts with existing data. Reload and try again.',
  422: 'The submitted values are not valid.',
};

function messageFrom(error: unknown): string {
  if (error instanceof Error && error.message) return error.message;
  return 'The request could not be completed.';
}

async function apiRequest<T>(path: string, init: RequestInit = {}): Promise<T> {
  const token = getAccessToken();
  const headers: Record<string, string> = {
    Accept: 'application/json',
    ...(init.headers as Record<string, string> | undefined),
  };
  if (init.body !== undefined) headers['Content-Type'] = 'application/json';
  if (token) headers.Authorization = `Bearer ${token}`;

  const response = await fetch(`${API_BASE_URL}${path}`, {
    ...init,
    headers,
    credentials: 'include',
  });

  if (!response.ok) {
    let message = statusMessage[response.status] ?? 'The request could not be completed.';
    try {
      const body = (await response.json()) as { message?: string };
      if (body?.message) message = body.message;
    } catch {
      // Keep the status-based message.
    }
    throw new Error(message);
  }

  if (response.status === 204) return undefined as T;
  return (await response.json()) as T;
}

function draftFrom(region: RegionApiRecord): RegionDraft {
  return {
    code: region.code,
    name: region.name,
    timezone: region.timezone,
    active: region.active,
    geometry: JSON.stringify(region.geometry, null, 2),
  };
}

export function AdminRegionsPage() {
  const { user } = useAuth();
  const isAdmin = (user?.roles ?? []).some((role) => role.toLowerCase() === 'admin');

  const [regions, setRegions] = useState<RegionApiRecord[]>([]);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [reloadKey, setReloadKey] = useState(0);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [draft, setDraft] = useState<RegionDraft | null>(null);
  const [creating, setCreating] = useState(false);
  const [saving, setSaving] = useState(false);
  const [formError, setFormError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    setLoadError(null);

    apiRequest<RegionApiRecord[]>('/regions?mode=LIVE')
      .then((payload) => {
        if (cancelled) return;
        setRegions(payload);
        setSelectedId((current) => current ?? payload[0]?.id ?? null);
      })
      .catch((error: unknown) => {
        if (!cancelled) setLoadError(messageFrom(error));
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });

    return () => {
      cancelled = true;
    };
  }, [reloadKey]);

  // Defence in depth: the server scopes the list and the UI must not reveal a
  // region code outside the caller's `region_codes` either.
  const visibleRegions = useMemo(() => {
    const allowed = new Set(user?.region_codes ?? []);
    return regions.filter((region) => allowed.has(region.code));
  }, [regions, user]);

  const selected = visibleRegions.find((region) => region.id === selectedId) ?? null;

  function beginEdit(region: RegionApiRecord) {
    setCreating(false); setSelectedId(region.id); setDraft(draftFrom(region));
    setFormError(null); setNotice(null);
  }

  function beginCreate() {
    setCreating(true); setDraft({ ...NEW_DRAFT }); setFormError(null); setNotice(null);
  }

  function cancelEdit() {
    setDraft(null); setCreating(false); setFormError(null);
  }

  async function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!draft) return;
    setSaving(true);
    setFormError(null);
    setNotice(null);

    let geometry: unknown;
    try {
      geometry = JSON.parse(draft.geometry);
    } catch {
      setSaving(false);
      setFormError('Geometry must be valid GeoJSON (a MULTIPOLYGON in SRID 4326).');
      return;
    }

    const body = {
      code: draft.code.trim(),
      name: draft.name.trim(),
      timezone: draft.timezone.trim(),
      active: draft.active,
      geometry,
    };

    try {
      const saved = creating
        ? await apiRequest<RegionApiRecord>('/admin/regions', {
            method: 'POST',
            body: JSON.stringify(body),
          })
        : await apiRequest<RegionApiRecord>(`/admin/regions/${selectedId}`, {
            method: 'PATCH',
            body: JSON.stringify(body),
          });
      setRegions((current) => {
        const exists = current.some((region) => region.id === saved.id);
        return exists
          ? current.map((region) => (region.id === saved.id ? saved : region))
          : [...current, saved];
      });
      setSelectedId(saved.id);
      setDraft(null);
      setCreating(false);
      setNotice(`Saved ${saved.code}. Recorded in the audit log.`);
    } catch (error) {
      setFormError(messageFrom(error));
    } finally {
      setSaving(false);
    }
  }

  return (
    <div className="space-y-4">
      <div className="rounded-md border border-amber-300 bg-amber-50 px-4 py-3 text-sm text-amber-950">
        <strong className="font-semibold">Operational approximation.</strong> Region geometry is
        an operational approximation, not a legal, cadastral or jurisdictional boundary.
        Coordinates are SRID 4326 (WGS 84).
      </div>

      {loading ? <LoadingState label="region configuration" /> : null}

      {!loading && loadError ? (
        <ErrorState
          title="Region configuration not loaded"
          message={loadError}
          onRetry={() => setReloadKey((key) => key + 1)}
        />
      ) : null}

      {!loading && !loadError && visibleRegions.length === 0 ? (
        <EmptyState
          title="No regions in your scope"
          description="The API returned no region you may access. This is an explicit empty scope, not a confirmation that no regions exist."
        />
      ) : null}

      {!loading && !loadError && visibleRegions.length > 0 ? (
        <div className="grid gap-4 lg:grid-cols-[minmax(0,1fr)_minmax(0,1.4fr)]">
          <Panel
            title="Regions"
            description="Only regions assigned to your account are listed."
            actions={
              isAdmin ? (
                <Button size="sm" variant="secondary" onClick={beginCreate}>
                  New region
                </Button>
              ) : null
            }
          >
            <ul className="space-y-2">
              {visibleRegions.map((region) => (
                <li key={region.id}>
                  <button
                    type="button"
                    onClick={() => {
                      setSelectedId(region.id);
                      setDraft(null);
                      setCreating(false);
                      setFormError(null);
                    }}
                    aria-pressed={region.id === selectedId}
                    className={`w-full rounded-md border px-3 py-2 text-left transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-600 ${
                      region.id === selectedId
                        ? 'border-brand-400 bg-brand-50'
                        : 'border-slate-200 bg-white hover:bg-slate-50'
                    }`}
                  >
                    <span className="flex items-center justify-between gap-2">
                      <span className="text-sm font-semibold text-slate-900">{region.name}</span>
                      <Badge tone={region.active ? 'success' : 'neutral'}>
                        {region.active ? 'ACTIVE' : 'INACTIVE'}
                      </Badge>
                    </span>
                    <span className="mt-1 block font-mono text-[11px] text-slate-600">
                      {region.code} · {region.level} · {region.timezone}
                    </span>
                  </button>
                </li>
              ))}
            </ul>
          </Panel>

          <Panel
            title={creating ? 'New region' : (selected?.name ?? 'Region details')}
            help="Broad geometry, timezone and active flag. Names and geometry are configuration, not legal boundaries."
            actions={
              isAdmin && selected && !draft ? (
                <Button size="sm" variant="secondary" onClick={() => beginEdit(selected)}>
                  Edit region
                </Button>
              ) : null
            }
          >
            {notice ? <p role="status" className="mb-3 text-xs font-medium text-emerald-800">{notice}</p> : null}

            {draft ? (
              <form className="space-y-3" onSubmit={save}>
                <div className="grid gap-3 sm:grid-cols-2">
                  <label className={`block ${labelClass}`}>
                    Code
                    <input
                      className={inputClass}
                      value={draft.code}
                      onChange={(event) => setDraft({ ...draft, code: event.target.value })}
                      required
                      minLength={2}
                      maxLength={32}
                    />
                  </label>
                  <label className={`block ${labelClass}`}>
                    Timezone
                    <input
                      className={inputClass}
                      value={draft.timezone}
                      onChange={(event) => setDraft({ ...draft, timezone: event.target.value })}
                      required
                    />
                  </label>
                </div>
                <label className={`block ${labelClass}`}>
                  Name
                  <input
                    className={inputClass}
                    value={draft.name}
                    onChange={(event) => setDraft({ ...draft, name: event.target.value })}
                    required
                  />
                </label>
                <label className="flex items-center gap-2 text-xs font-medium text-slate-700">
                  <input
                    type="checkbox"
                    checked={draft.active}
                    onChange={(event) => setDraft({ ...draft, active: event.target.checked })}
                  />
                  Active region
                </label>
                <label className={`block ${labelClass}`}>
                  Geometry (GeoJSON MultiPolygon, SRID 4326)
                  <textarea
                    className={`${inputClass} min-h-40 font-mono text-[11px]`}
                    value={draft.geometry}
                    onChange={(event) => setDraft({ ...draft, geometry: event.target.value })}
                    spellCheck={false}
                  />
                </label>

                {formError ? (
                  <p role="alert" className="text-xs font-medium text-red-800">
                    {formError}
                  </p>
                ) : null}

                <div className="flex items-center gap-2">
                  <Button type="submit" size="sm" isLoading={saving}>
                    {creating ? 'Create region' : 'Save changes'}
                  </Button>
                  <Button
                    type="button"
                    size="sm"
                    variant="ghost"
                    onClick={cancelEdit}
                    disabled={saving}
                  >
                    Cancel
                  </Button>
                </div>
              </form>
            ) : selected ? (
              <div className="space-y-2 text-sm">
                <ul className="grid gap-2 sm:grid-cols-2">
                  {[
                    ['Code', selected.code],
                    ['Level', selected.level],
                    ['Timezone', selected.timezone],
                    ['Active', selected.active ? 'Yes' : 'No'],
                    ['Geometry', selected.geometry.type],
                    ['Bounding box', selected.bbox.map((v) => v.toFixed(2)).join(', ')],
                    ['Centroid', `${selected.centroid.lat.toFixed(3)}, ${selected.centroid.lon.toFixed(3)}`],
                  ].map(([label, value]) => (
                    <li key={label}>
                      <span className="block text-xs font-medium uppercase tracking-wide text-slate-500">
                        {label}
                      </span>
                      <span className="font-mono text-[12px] text-slate-900">{value}</span>
                    </li>
                  ))}
                </ul>
                <p className="text-[11px] leading-relaxed text-slate-500">{selected.geometry_note}</p>
              </div>
            ) : (
              <p className="text-sm text-slate-600">Select a region to view its configuration.</p>
            )}
          </Panel>
        </div>
      ) : null}
    </div>
  );
}
