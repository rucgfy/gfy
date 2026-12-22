import { useCallback, useEffect, useRef, useState } from 'react';
import {
  useLocation,
  useNavigate,
  useSearchParams,
  type NavigateFunction,
} from 'react-router-dom';
import { toast } from 'sonner';
import { ApiError, errorMessage } from '@/lib/api';

/** True when the API rejected the admin session (expired, disabled or demoted). */
export function isAdminAuthError(err: unknown): boolean {
  return err instanceof ApiError && (err.status === 401 || err.status === 403);
}

/** Toast any action error, and leave the console when the admin session is no longer valid. */
export function handleAdminError(err: unknown, navigate: NavigateFunction): void {
  toast.error(errorMessage(err));
  if (isAdminAuthError(err)) {
    const current = `${window.location.pathname}${window.location.search}`;
    navigate(`/login?redirect=${encodeURIComponent(current)}`, { replace: true });
  }
}

export interface ReloadOptions {
  /** Keep the current content on screen while re-fetching (no skeleton flash). */
  silent?: boolean;
}

export interface AdminResource<T> {
  data: T | null;
  /** True while loading the first payload or a new filter/page. */
  loading: boolean;
  /** True while a silent refresh is in flight. */
  refreshing: boolean;
  error: string | null;
  reload: (options?: ReloadOptions) => void;
}

/**
 * Small data-fetching primitive for the admin console.
 *
 * `deps` are the query inputs (status / q / page ...). Changing them shows the
 * loading state; `reload({ silent: true })` keeps the table visible and just
 * spins the refresh affordance after a mutation.
 */
export function useAdminResource<T>(loader: () => Promise<T>, deps: unknown[]): AdminResource<T> {
  const [data, setData] = useState<T | null>(null);
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [nonce, setNonce] = useState(0);

  const dataRef = useRef<T | null>(null);
  const silentNext = useRef(false);
  const loaderRef = useRef(loader);
  loaderRef.current = loader;
  dataRef.current = data;

  const navigate = useNavigate();
  const location = useLocation();
  const depsKey = JSON.stringify(deps);

  useEffect(() => {
    let active = true;
    const silent = silentNext.current && dataRef.current !== null;
    silentNext.current = false;

    if (silent) {
      setRefreshing(true);
    } else {
      setLoading(true);
      setError(null);
    }

    void (async () => {
      try {
        const result = await loaderRef.current();
        if (!active) return;
        setData(result);
        setError(null);
      } catch (err) {
        if (!active) return;
        const message = errorMessage(err);
        setError(message);
        if (isAdminAuthError(err)) {
          toast.error(message);
          const current = `${location.pathname}${location.search}`;
          navigate(`/login?redirect=${encodeURIComponent(current)}`, { replace: true });
        } else if (silent) {
          toast.error(message);
        }
      } finally {
        if (active) {
          setLoading(false);
          setRefreshing(false);
        }
      }
    })();

    return () => {
      active = false;
    };
    // `depsKey` serialises the caller's deps; `nonce` drives manual reloads.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [depsKey, nonce]);

  const reload = useCallback((options?: ReloadOptions) => {
    silentNext.current = Boolean(options?.silent);
    setNonce((value) => value + 1);
  }, []);

  return { data, loading, refreshing, error, reload };
}

/**
 * A URL-backed enum filter (e.g. ?status=pending or ?tab=categories) so the
 * dashboard quick links and browser back/forward keep working.
 */
export function useEnumParam<T extends string>(
  key: string,
  allowed: readonly T[],
  fallback: T,
): [T, (next: T) => void] {
  const [searchParams, setSearchParams] = useSearchParams();
  const raw = searchParams.get(key);
  const value = raw !== null && (allowed as readonly string[]).includes(raw) ? (raw as T) : fallback;

  const setValue = useCallback(
    (next: T) => {
      setSearchParams(
        (previous) => {
          const params = new URLSearchParams(previous);
          if (next === fallback) params.delete(key);
          else params.set(key, next);
          return params;
        },
        { replace: true },
      );
    },
    [key, fallback, setSearchParams],
  );

  return [value, setValue];
}

/** Keep the browser tab title in sync with the current console page. */
export function useAdminTitle(title: string): void {
  useEffect(() => {
    const previous = document.title;
    document.title = `${title} · 拾集 RUC 管理后台`;
    return () => {
      document.title = previous;
    };
  }, [title]);
}
