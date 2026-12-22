import { useEffect, useState } from 'react';
import { Link, NavLink, Outlet, useLocation, useNavigate } from 'react-router-dom';
import {
  ArrowUpLeft,
  ArrowUpRight,
  ClipboardCheck,
  Flag,
  LayoutDashboard,
  LoaderCircle,
  LogOut,
  Menu,
  ReceiptText,
  Scale,
  ScrollText,
  Settings2,
  ShieldCheck,
  Users,
  X,
} from 'lucide-react';
import { toast } from 'sonner';
import type { AdminStats } from '@shared/types';
import { api } from '@/lib/api';
import { useAuth } from '@/lib/auth';
import { cn } from '@/lib/cn';
import { Logo } from '@/components/Logo';
import { AdminAvatar } from '@/components/admin/AdminKit';
import '@/components/admin/admin.css';

type BadgeKey = 'pendingListings' | 'openDisputes' | 'pendingReports';

interface AdminNavItem {
  to: string;
  label: string;
  en: string;
  icon: typeof LayoutDashboard;
  group: 'workspace' | 'system';
  end?: boolean;
  badge?: BadgeKey;
}

const NAV_GROUPS: { key: AdminNavItem['group']; label: string; en: string }[] = [
  { key: 'workspace', label: '工作台', en: 'Workspace' },
  { key: 'system', label: '系统', en: 'System' },
];

const NAV_ITEMS: AdminNavItem[] = [
  { to: '/admin', label: '总览', en: 'Overview', icon: LayoutDashboard, group: 'workspace', end: true },
  { to: '/admin/listings', label: '商品审核', en: 'Moderation', icon: ClipboardCheck, group: 'workspace', badge: 'pendingListings' },
  { to: '/admin/users', label: '用户管理', en: 'Users', icon: Users, group: 'workspace' },
  { to: '/admin/orders', label: '订单管理', en: 'Orders', icon: ReceiptText, group: 'workspace' },
  { to: '/admin/disputes', label: '纠纷处理', en: 'Disputes', icon: Scale, group: 'workspace', badge: 'openDisputes' },
  { to: '/admin/reports', label: '举报中心', en: 'Reports', icon: Flag, group: 'workspace', badge: 'pendingReports' },
  { to: '/admin/content', label: '运营配置', en: 'Content', icon: Settings2, group: 'system' },
  { to: '/admin/audit', label: '审计日志', en: 'Audit', icon: ScrollText, group: 'system' },
];

function SidebarContent({
  counts,
  onNavigate,
  onClose,
  loggingOut,
  onLogout,
}: {
  counts: AdminStats['counts'] | null;
  onNavigate?: () => void;
  onClose?: () => void;
  loggingOut: boolean;
  onLogout: () => void;
}) {
  const { user } = useAuth();

  return (
    <div className="relative z-10 flex h-full min-h-0 flex-1 flex-col">
      {/* Brand */}
      <div className="relative shrink-0 px-5 pb-2 pt-6">
        <div className="flex items-start justify-between gap-2">
          <Link
            to="/admin"
            onClick={onNavigate}
            className="rounded-xl transition-opacity hover:opacity-85"
            aria-label="拾集 RUC 管理后台总览"
          >
            <Logo tone="light" />
          </Link>
          {onClose ? (
            <button
              type="button"
              autoFocus
              onClick={onClose}
              aria-label="关闭导航"
              className="grid h-10 w-10 shrink-0 place-items-center rounded-full border border-cream/10 text-cream/60 transition hover:bg-cream/10 hover:text-cream"
            >
              <X size={18} aria-hidden />
            </button>
          ) : null}
        </div>

        <div className="mt-5 flex items-center gap-2">
          <span className="h-px flex-1 bg-cream/10" />
          <span className="text-[8.5px] font-semibold uppercase tracking-[0.28em] text-cream/40">
            ADMIN CONSOLE
          </span>
          <span className="h-px flex-1 bg-cream/10" />
        </div>

        <div className="mt-3 flex items-center justify-between rounded-2xl border border-cream/[0.08] bg-cream/[0.035] px-3.5 py-2.5">
          <span className="flex items-center gap-2 text-[12px] font-medium tracking-wide text-cream/80">
            <ShieldCheck size={14} className="text-gold" aria-hidden />
            管理后台
          </span>
          <span className="inline-flex items-center gap-1.5 text-[9px] font-medium uppercase tracking-[0.14em] text-cream/40">
            <span
              className="h-1.5 w-1.5 rounded-full bg-[#93b382] shadow-[0_0_0_3px_rgba(147,179,130,.12)]"
              aria-hidden
            />
            在线
          </span>
        </div>
      </div>

      {/* Navigation */}
      <nav className="no-scrollbar flex-1 overflow-y-auto px-3.5 pb-3 pt-1" aria-label="管理后台导航">
        {NAV_GROUPS.map((group, groupIndex) => (
          <div key={group.key} className={groupIndex === 0 ? '' : 'mt-4'}>
            <div className="mb-1.5 flex items-center gap-2 px-3 pt-2 text-[8.5px] font-semibold uppercase tracking-[0.22em] text-cream/28">
              <span>{group.label}</span>
              <span className="h-px flex-1 bg-cream/[0.07]" aria-hidden />
              <span className="tracking-[0.16em] text-cream/20">{group.en}</span>
            </div>
            <div className="space-y-0.5">
              {NAV_ITEMS.filter((item) => item.group === group.key).map((item) => {
                const Icon = item.icon;
                const badgeCount = item.badge && counts ? counts[item.badge] : 0;
                return (
                  <NavLink
                    key={item.to}
                    to={item.to}
                    end={item.end}
                    onClick={onNavigate}
                    className={({ isActive }) =>
                      cn(
                        'admin-nav-item group flex min-h-[44px] items-center gap-2.5 rounded-[14px] px-2.5 py-2 text-[13px] transition-colors',
                        isActive
                          ? 'bg-[#f7f1e6] font-semibold text-ink shadow-[0_16px_30px_-22px_rgba(0,0,0,.9)]'
                          : 'font-medium text-cream/62 hover:bg-cream/[0.055] hover:text-cream',
                      )
                    }
                  >
                    {({ isActive }) => (
                      <>
                        <span
                          className={cn(
                            'grid h-7 w-7 shrink-0 place-items-center rounded-[9px] transition-colors',
                            isActive
                              ? 'bg-crimson-600 text-cream shadow-[0_6px_14px_-8px_rgba(126,21,35,.9)]'
                              : 'text-cream/45 group-hover:text-cream/80',
                          )}
                        >
                          <Icon size={15} strokeWidth={1.9} aria-hidden />
                        </span>
                        <span className="min-w-0 flex-1 truncate">{item.label}</span>
                        {badgeCount > 0 ? (
                          <span
                            className={cn(
                              'inline-grid min-w-[20px] place-items-center rounded-full px-1.5 py-0.5 text-[10px] font-semibold leading-none tabular-nums',
                              isActive
                                ? 'bg-crimson-50 text-crimson-700'
                                : 'bg-cream/10 text-cream/70 group-hover:bg-cream/15',
                            )}
                            aria-label={`${badgeCount} 项待处理`}
                          >
                            {badgeCount > 99 ? '99+' : badgeCount}
                          </span>
                        ) : isActive ? (
                          <span className="h-1.5 w-1.5 shrink-0 rounded-full bg-crimson-600" aria-hidden />
                        ) : null}
                      </>
                    )}
                  </NavLink>
                );
              })}
            </div>
          </div>
        ))}
      </nav>

      {/* Account & footer */}
      <div className="shrink-0 border-t border-cream/[0.08] px-3.5 pb-4 pt-3">
        <Link
          to="/"
          onClick={onNavigate}
          className="admin-back-link group flex min-h-10 items-center justify-between rounded-xl px-3 py-2 text-[12.5px] transition hover:bg-cream/[0.055]"
        >
          <span className="flex items-center gap-2.5">
            <ArrowUpLeft size={15} aria-hidden />
            返回前台
          </span>
          <ArrowUpRight
            size={13}
            className="text-cream/25 transition group-hover:text-cream/60"
            aria-hidden
          />
        </Link>

        <div className="mt-1.5 flex items-center gap-2.5 rounded-2xl border border-cream/[0.08] bg-cream/[0.04] p-2.5">
          <AdminAvatar
            user={{ id: user?.id, nickname: user?.nickname, name: user?.name }}
            size="sm"
            className="ring-1 ring-cream/15"
          />
          <div className="min-w-0 flex-1">
            <div className="truncate text-[12.5px] font-medium text-cream">
              {user?.nickname || '平台管理员'}
            </div>
            <div className="mt-0.5 truncate text-[10px] text-cream/38">
              {user?.loginId || 'admin'} · 平台管理员
            </div>
          </div>
          <span className="inline-flex shrink-0 items-center gap-1 rounded-full border border-gold/25 bg-gold/10 px-2 py-1 text-[8.5px] font-semibold uppercase tracking-[0.12em] text-gold">
            <ShieldCheck size={10} aria-hidden />
            Admin
          </span>
        </div>

        <button
          type="button"
          onClick={onLogout}
          disabled={loggingOut}
          className="mt-2 flex min-h-10 w-full items-center justify-center gap-2 rounded-full border border-cream/[0.09] text-[11.5px] font-medium text-cream/55 transition hover:border-cream/20 hover:bg-cream/[0.055] hover:text-cream disabled:opacity-50"
        >
          {loggingOut ? (
            <LoaderCircle size={14} className="animate-spin" aria-hidden />
          ) : (
            <LogOut size={14} aria-hidden />
          )}
          {loggingOut ? '正在退出…' : '退出登录'}
        </button>

        <div className="mt-2.5 flex items-center justify-between px-2 text-[8px] font-medium uppercase tracking-[0.2em] text-cream/20">
          <span>拾集 RUC</span>
          <span>Course Project</span>
        </div>
      </div>
    </div>
  );
}

export default function AdminLayout() {
  const { logout } = useAuth();
  const location = useLocation();
  const navigate = useNavigate();
  const [mobileOpen, setMobileOpen] = useState(false);
  const [loggingOut, setLoggingOut] = useState(false);
  const [counts, setCounts] = useState<AdminStats['counts'] | null>(null);

  // Pending-item badges are best-effort; the pages own their own error states.
  useEffect(() => {
    let active = true;
    const load = async () => {
      try {
        const stats = await api<AdminStats>('/admin/stats');
        if (active) setCounts(stats.counts);
      } catch {
        // Keep the previous badges (or none) if the stats endpoint is unavailable.
      }
    };
    void load();
    const onFocus = () => void load();
    window.addEventListener('focus', onFocus);
    return () => {
      active = false;
      window.removeEventListener('focus', onFocus);
    };
  }, [location.pathname]);

  // Close the drawer after navigating, and start each console page at the top.
  useEffect(() => {
    setMobileOpen(false);
  }, [location.pathname, location.search]);

  useEffect(() => {
    window.scrollTo({ top: 0, behavior: 'auto' });
  }, [location.pathname]);

  // Lock the page & honor Escape while the mobile drawer is open.
  useEffect(() => {
    if (!mobileOpen) return;
    const previous = document.body.style.overflow;
    document.body.style.overflow = 'hidden';
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') setMobileOpen(false);
    };
    document.addEventListener('keydown', onKeyDown);
    return () => {
      document.body.style.overflow = previous;
      document.removeEventListener('keydown', onKeyDown);
    };
  }, [mobileOpen]);

  async function handleLogout() {
    if (loggingOut) return;
    setLoggingOut(true);
    try {
      await logout();
      toast.success('已退出管理后台');
      navigate('/login', { replace: true });
    } finally {
      setLoggingOut(false);
    }
  }

  return (
    <div className="min-h-dvh bg-paper text-ink">
      {/* Desktop sidebar */}
      <aside
        className="admin-sidebar fixed inset-y-0 left-0 z-40 hidden w-[264px] overflow-hidden border-r border-cream/[0.06] text-cream lg:flex lg:flex-col"
        aria-label="管理后台侧边栏"
      >
        <SidebarContent
          counts={counts}
          loggingOut={loggingOut}
          onLogout={() => void handleLogout()}
        />
        <span
          className="pointer-events-none absolute -bottom-10 -right-5 select-none font-serif text-[172px] font-bold leading-none text-cream/[0.025]"
          aria-hidden
        >
          拾
        </span>
      </aside>

      <div className="min-h-dvh lg:pl-[264px]">
        {/* Mobile top bar + scrollable quick nav */}
        <header className="sticky top-0 z-40 border-b border-cream/[0.08] bg-[#1d1713]/95 text-cream backdrop-blur-xl lg:hidden">
          <div className="flex h-14 items-center justify-between gap-3 px-4 sm:px-6">
            <Link
              to="/admin"
              aria-label="拾集 RUC 管理后台总览"
              className="rounded-lg transition-opacity hover:opacity-85"
            >
              <Logo tone="light" hideSub />
            </Link>
            <div className="flex items-center gap-2">
              <span className="hidden items-center gap-1.5 rounded-full border border-cream/10 bg-cream/[0.05] px-2.5 py-1 text-[8.5px] font-semibold uppercase tracking-[0.18em] text-cream/55 sm:inline-flex">
                <span className="h-1.5 w-1.5 rounded-full bg-[#93b382]" aria-hidden />
                ADMIN CONSOLE
              </span>
              <button
                type="button"
                onClick={() => setMobileOpen(true)}
                aria-label="打开管理导航"
                aria-expanded={mobileOpen}
                className="grid h-10 w-10 place-items-center rounded-full border border-cream/12 bg-cream/[0.05] text-cream/80 transition hover:bg-cream/10 hover:text-cream"
              >
                <Menu size={18} aria-hidden />
              </button>
            </div>
          </div>
          <nav
            className="no-scrollbar flex items-center gap-1 overflow-x-auto px-3 pb-2.5 sm:px-6"
            aria-label="管理后台快捷导航"
          >
            {NAV_ITEMS.map((item) => {
              const Icon = item.icon;
              const count = item.badge && counts ? counts[item.badge] : 0;
              return (
                <NavLink
                  key={item.to}
                  to={item.to}
                  end={item.end}
                  className={({ isActive }) =>
                    cn(
                      'admin-nav-item inline-flex min-h-10 shrink-0 items-center gap-1.5 rounded-full px-3 py-1.5 text-[11.5px] font-medium transition-colors',
                      isActive
                        ? 'bg-cream text-ink shadow-[0_10px_20px_-14px_rgba(0,0,0,.8)]'
                        : 'text-cream/55 hover:bg-cream/[0.06] hover:text-cream',
                    )
                  }
                >
                  {({ isActive }) => (
                    <>
                      <Icon size={13} strokeWidth={1.9} aria-hidden />
                      {item.label}
                      {count > 0 ? (
                        <span
                          className={cn(
                            'inline-grid min-w-[17px] place-items-center rounded-full px-1 py-0.5 text-[9px] font-semibold leading-none tabular-nums',
                            isActive ? 'bg-crimson-50 text-crimson-700' : 'bg-cream/10 text-cream/70',
                          )}
                        >
                          {count > 99 ? '99+' : count}
                        </span>
                      ) : null}
                    </>
                  )}
                </NavLink>
              );
            })}
          </nav>
        </header>

        <div className="admin-content-bg relative min-h-[calc(100dvh-56px)] lg:min-h-dvh">
          <div className="relative mx-auto w-full max-w-[1360px] px-4 pb-16 pt-6 sm:px-7 sm:pt-8 lg:px-9 lg:pb-20 lg:pt-9 xl:px-12">
            <Outlet />
            <footer className="mt-10 flex flex-col gap-1.5 border-t border-line/70 pt-5 text-[9.5px] font-medium uppercase tracking-[0.16em] text-muted/70 sm:flex-row sm:items-center sm:justify-between">
              <span>拾集 RUC · ADMIN CONSOLE</span>
              <span className="normal-case tracking-[0.08em]">
                仅限授权管理员使用 · 所有管理操作均写入审计日志
              </span>
            </footer>
          </div>
        </div>
      </div>

      {/* Mobile drawer */}
      {mobileOpen ? (
        <div
          className="fixed inset-0 z-[80] lg:hidden"
          role="dialog"
          aria-modal="true"
          aria-label="管理后台导航"
        >
          <button
            type="button"
            aria-label="关闭导航"
            onClick={() => setMobileOpen(false)}
            className="admin-backdrop-in absolute inset-0 h-full w-full cursor-default bg-[#120d09]/68 backdrop-blur-[2px]"
          />
          <div className="admin-drawer-in admin-sidebar absolute inset-y-0 left-0 flex w-[86%] max-w-[312px] flex-col overflow-hidden text-cream shadow-[24px_0_70px_-24px_rgba(0,0,0,.7)]">
            <SidebarContent
              counts={counts}
              onNavigate={() => setMobileOpen(false)}
              onClose={() => setMobileOpen(false)}
              loggingOut={loggingOut}
              onLogout={() => void handleLogout()}
            />
            <span
              className="pointer-events-none absolute -bottom-10 -right-5 select-none font-serif text-[172px] font-bold leading-none text-cream/[0.025]"
              aria-hidden
            >
              拾
            </span>
          </div>
        </div>
      ) : null}
    </div>
  );
}
