import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
  type ReactNode,
} from 'react';
import { Navigate, useLocation } from 'react-router-dom';
import type { AuthMeResponse, BadgesResponse, MeUser } from '@shared/types';
import { api, ApiError } from './api';

interface AuthContextValue {
  user: MeUser | null;
  loading: boolean;
  unread: { messages: number; notifications: number };
  refresh: () => Promise<void>;
  refreshBadges: () => Promise<void>;
  login: (loginId: string, password: string) => Promise<MeUser>;
  register: (payload: Record<string, unknown>) => Promise<MeUser>;
  logout: () => Promise<void>;
}

const AuthContext = createContext<AuthContextValue | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<MeUser | null>(null);
  const [loading, setLoading] = useState(true);
  const [unread, setUnread] = useState({ messages: 0, notifications: 0 });
  const aliveRef = useRef(true);

  const applyAuth = useCallback((data: AuthMeResponse | null) => {
    if (!data) {
      setUser(null);
      setUnread({ messages: 0, notifications: 0 });
      return;
    }
    setUser(data.user);
    setUnread({ messages: data.unreadMessages || 0, notifications: data.unreadNotifications || 0 });
  }, []);

  const refresh = useCallback(async () => {
    try {
      const data = await api<AuthMeResponse>('/auth/me');
      if (aliveRef.current) applyAuth(data);
    } catch (err) {
      if (err instanceof ApiError && (err.status === 401 || err.status === 403)) {
        if (aliveRef.current) applyAuth(null);
      }
    } finally {
      if (aliveRef.current) setLoading(false);
    }
  }, [applyAuth]);

  const refreshBadges = useCallback(async () => {
    try {
      const data = await api<BadgesResponse>('/me/badges');
      if (aliveRef.current) setUnread({ messages: data.messages || 0, notifications: data.notifications || 0 });
    } catch {
      // Header badges are best-effort; keep the current values.
    }
  }, []);

  const login = useCallback(async (loginId: string, password: string) => {
    const data = await api<AuthMeResponse>('/auth/login', { method: 'POST', body: { loginId, password } });
    applyAuth(data);
    setLoading(false);
    return data.user;
  }, [applyAuth]);

  const register = useCallback(async (payload: Record<string, unknown>) => {
    const data = await api<AuthMeResponse>('/auth/register', { method: 'POST', body: payload });
    applyAuth(data);
    setLoading(false);
    return data.user;
  }, [applyAuth]);

  const logout = useCallback(async () => {
    try {
      await api('/auth/logout', { method: 'POST' });
    } catch {
      // Local logout should still work if the session expired.
    }
    applyAuth(null);
  }, [applyAuth]);

  useEffect(() => {
    aliveRef.current = true;
    void refresh();
    return () => {
      aliveRef.current = false;
    };
  }, [refresh]);

  useEffect(() => {
    if (!user) return;
    const timer = window.setInterval(() => {
      void refreshBadges();
    }, 30_000);
    const onFocus = () => void refreshBadges();
    window.addEventListener('focus', onFocus);
    return () => {
      window.clearInterval(timer);
      window.removeEventListener('focus', onFocus);
    };
  }, [user, refreshBadges]);

  const value = useMemo<AuthContextValue>(
    () => ({ user, loading, unread, refresh, refreshBadges, login, register, logout }),
    [user, loading, unread, refresh, refreshBadges, login, register, logout],
  );

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthContextValue {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error('useAuth must be used within AuthProvider');
  return ctx;
}

function GuardLoader() {
  return (
    <div className="flex min-h-[60vh] items-center justify-center">
      <div className="flex flex-col items-center gap-3 text-muted">
        <span className="h-7 w-7 animate-spin rounded-full border-2 border-line border-t-crimson-600" />
        <span className="text-xs tracking-wider">正在打开拾集…</span>
      </div>
    </div>
  );
}

export function RequireAuth({ children }: { children: ReactNode }) {
  const { user, loading } = useAuth();
  const location = useLocation();
  if (loading) return <GuardLoader />;
  if (!user) {
    const redirect = `${location.pathname}${location.search}`;
    return <Navigate to={`/login?redirect=${encodeURIComponent(redirect)}`} replace />;
  }
  return <>{children}</>;
}

export function RequireAdmin({ children }: { children: ReactNode }) {
  const { user, loading } = useAuth();
  const location = useLocation();
  if (loading) return <GuardLoader />;
  if (!user) {
    const redirect = `${location.pathname}${location.search}`;
    return <Navigate to={`/login?redirect=${encodeURIComponent(redirect)}`} replace />;
  }
  if (user.role !== 'admin') return <Navigate to="/" replace />;
  return <>{children}</>;
}
