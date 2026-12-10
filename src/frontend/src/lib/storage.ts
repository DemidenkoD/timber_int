const LAST_REGION_KEY = 'timber.active-region';

function getStorage(): Storage | undefined {
  try {
    if (typeof window === 'undefined') return undefined;
    return window.localStorage;
  } catch {
    return undefined;
  }
}

export function readLastRegion(): string | null {
  try {
    return getStorage()?.getItem(LAST_REGION_KEY) ?? null;
  } catch {
    return null;
  }
}

export function writeLastRegion(code: string): void {
  try {
    getStorage()?.setItem(LAST_REGION_KEY, code);
  } catch {
    // Storage may be unavailable (private mode); the URL remains authoritative.
  }
}
