import type { Mode } from '@/lib/api';
import type { LoadFailure } from '@/cases/format';

export function modeFromParams(params: URLSearchParams): Mode {
  return params.get('mode') === 'REPLAY' ? 'REPLAY' : 'LIVE';
}

export function detailErrorCopy(
  failure: LoadFailure,
  mode: Mode,
): { title: string; message: string } {
  if (failure.status === 403) {
    if (/region|scope/i.test(failure.message)) {
      return {
        title: 'Case outside your region scope (403)',
        message: `${failure.message} The case exists, but its region is outside your assigned scope, so the API refused it. Requesting the identifier directly does not grant access, and no case data is shown.`,
      };
    }
    return {
      title: 'Case access refused (403)',
      message: `${failure.message} The API refused this case. The server message is shown verbatim; the cause may be a role, segregation-of-duties or region-scope denial, so no scope is inferred here. Requesting the identifier directly does not grant access, and no case data is shown.`,
    };
  }
  if (failure.status === 404) {
    return {
      title: `Case not found in the ${mode} namespace (404)`,
      message: `${failure.message} No case with this identifier exists in the ${mode} namespace. It may be unknown, or it may exist only in the other namespace; nothing is inferred.`,
    };
  }
  if (failure.status === 422) {
    return {
      title: 'Case identifier rejected (422)',
      message: `${failure.message} The identifier is not a valid case id, so no case is loaded.`,
    };
  }
  return {
    title: 'Case detail could not be loaded',
    message: failure.message,
  };
}
