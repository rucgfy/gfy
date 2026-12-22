import { useEffect, useRef, useState } from 'react';
import { Link, NavLink, Outlet, useLocation, useNavigate } from 'react-router-dom';
import {
  Bell,
  ChevronDown,
  ClipboardList,
  Coins,
  Compass,
  Heart,
  Home,
  LayoutDashboard,
  LogOut,
  MessageCircle,
  Package,
  Plus,
  Search,
  Shield,
  User,
} from 'lucide-react';
import { toast } from 'sonner';
import { useAuth } from '@/lib/auth';
import { cn } from '@/lib/cn';
import { formatPoints } from '@/lib/format';
import { Logo } from './Logo';
import { Avatar, PointCoin } from './ui';

const DESKTOP_NAV = [
  { to: '/', label: '首页', key: 'home' },
  { to: '/browse', label: '逛闲置', key: 'browse' },
  { to: '/wanted', label: '求购墙', key: 'wanted' },
  { to: '/browse?tag=毕业季', label: '毕业季', key: 'graduation' },
];

function UnreadDot({ count }: { count: number }) {
  if (!count) return null;
  return (
    <span className="absolute -right-0.5 -top-0.5 inline-grid min-w-[17px] place-items-center rounded-full border-2 border-cream bg-crimson-600 px-1 text-[9px] font-bold leading-[15px] text-white">
      {count > 99 ? '99+' : count}
    </span>
  );
}

function Header() {
  const { user, unread, logout, refresh } = useAuth();
  const location = useLocation();
  const navigate = useNavigate();
  const [menuOpen, setMenuOpen] = useState(false);
  const menuRef = useRef<HTMLDivElement>(null);
  const searchParams = new URLSearchParams(location.search);
  const tag = searchParams.get('tag') || '';
  const path = location.pathname;

  useEffect(() => {
    setMenuOpen(false);
  }, [location.pathname, location.search]);

  useEffect(() => {
    if (user) void refresh();
    // Move to a new page without forcing the header to refetch repeatedly.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [location.pathname, location.search]);

  useEffect(() => {
    if (!menuOpen) return;
    const onDocDown = (e: MouseEvent) => {
      if (!menuRef.current?.contains(e.target as Node)) setMenuOpen(false);
    };
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') setMenuOpen(false);
    };
    document.addEventListener('mousedown', onDocDown);
    document.addEventListener('keydown', onKey);
    return () => {
      document.removeEventListener('mousedown', onDocDown);
      document.removeEventListener('keydown', onKey);
    };
  }, [menuOpen]);

  function navActive(key: string): boolean {
    if (key === 'home') return path === '/';
    if (key === 'browse') return path === '/browse' && tag !== '毕业季';
    if (key === 'wanted') return path === '/wanted' || path === '/me/wanted';
    if (key === 'graduation') return path === '/browse' && tag === '毕业季';
    return false;
  }

  async function handleLogout() {
    setMenuOpen(false);
    // Leave protected pages before clearing the session so RequireAuth does not
    // bounce the visitor to /login?redirect=... during logout.
    navigate('/', { replace: true });
    await logout();
    toast.success('已退出登录，期待下次再见');
  }

  return (
    <header className="sticky top-0 z-40 border-b border-line/70 bg-cream/88 backdrop-blur-xl">
      <div className="shell flex h-[70px] items-center gap-4">
        <Link to="/" className="shrink-0 rounded-xl transition-opacity hover:opacity-85" aria-label="拾集 RUC 首页">
          <Logo />
        </Link>

        <nav className="ml-2 hidden items-center gap-0.5 md:flex" aria-label="主导航">
          {DESKTOP_NAV.map((item) => {
            const active = navActive(item.key);
            return (
              <Link
                key={item.key}
                to={item.to}
                className={cn(
                  'relative rounded-full px-3.5 py-2 text-[13.5px] font-medium transition-colors',
                  active ? 'text-crimson-700' : 'text-ink-soft hover:bg-ink/5 hover:text-ink',
                )}
              >
                {item.label}
                {active ? (
                  <span className="absolute bottom-0.5 left-1/2 h-[3px] w-[3px] -translate-x-1/2 rounded-full bg-crimson-600" />
                ) : null}
              </Link>
            );
          })}
        </nav>

        <div className="mx-auto hidden max-w-[210px] flex-1 xl:block">
          <Link
            to="/browse"
            className="group flex h-10 items-center gap-2 rounded-full border border-line bg-card/80 px-3.5 text-[12px] text-muted transition hover:border-line-strong hover:bg-card"
          >
            <Search size={15} className="shrink-0 transition group-hover:text-crimson-600" />
            <span className="truncate">搜索教材、耳机、自行车…</span>
          </Link>
        </div>

        <div className="ml-auto flex items-center gap-1 sm:gap-1.5">
          {user ? (
            <>
              <span className="mr-1 hidden xl:block">
                <Link to="/publish" className="btn btn-primary btn-sm">
                  <Plus size={15} />
                  发布闲置
                </Link>
              </span>

              <Link
                to="/me/points"
                title="我的积分"
                className="hidden items-center gap-1.5 rounded-full border border-gold-soft/90 bg-cream/85 px-3 py-1.5 text-[12px] font-semibold text-[#6e5125] transition hover:border-gold hover:bg-white sm:inline-flex"
              >
                <PointCoin className="text-[13px]" />
                <span className="font-serif tabular-nums">{formatPoints(user.points.available)}</span>
                <span className="font-normal text-[#927650]">积分</span>
              </Link>

              <Link
                to="/messages"
                aria-label="消息"
                className="relative hidden h-10 w-10 place-items-center rounded-full text-ink-soft transition hover:bg-ink/5 hover:text-ink sm:grid"
              >
                <MessageCircle size={19} strokeWidth={1.8} />
                <UnreadDot count={unread.messages} />
              </Link>
              <Link
                to="/notifications"
                aria-label="通知"
                className="relative grid h-10 w-10 place-items-center rounded-full text-ink-soft transition hover:bg-ink/5 hover:text-ink"
              >
                <Bell size={19} strokeWidth={1.8} />
                <UnreadDot count={unread.notifications} />
              </Link>

              <div className="relative" ref={menuRef}>
                <button
                  type="button"
                  onClick={() => setMenuOpen((v) => !v)}
                  aria-haspopup="menu"
                  aria-expanded={menuOpen}
                  className="flex items-center gap-1 rounded-full border border-transparent p-0.5 pr-1 transition hover:border-line hover:bg-card"
                >
                  <Avatar user={user} size="sm" ring />
                  <ChevronDown size={12} className={cn('text-muted transition-transform', menuOpen && 'rotate-180')} />
                </button>
                {menuOpen ? (
                  <div
                    role="menu"
                    className="animate-fade-in absolute right-0 top-[calc(100%+10px)] z-50 w-[248px] overflow-hidden rounded-[22px] border border-line bg-card shadow-[0_24px_60px_-20px_rgba(45,28,15,.45)]"
                  >
                    <div className="border-b border-line/70 bg-cream/55 px-4 py-3.5">
                      <p className="font-serif text-base font-bold text-ink">{user.nickname}</p>
                      <p className="mt-0.5 truncate text-[11px] text-muted">
                        {[user.school, user.degree].filter(Boolean).join(' · ') || '中国人民大学'}
                      </p>
                    </div>
                    <div className="p-1.5">
                      {[
                        { to: '/me', icon: LayoutDashboard, label: '我的中心' },
                        { to: `/user/${user.id}`, icon: User, label: '个人主页' },
                        { to: '/me/listings', icon: Package, label: '我的发布' },
                        { to: '/me/orders', icon: ClipboardList, label: '我的订单' },
                        { to: '/me/favorites', icon: Heart, label: '我的收藏' },
                        { to: '/me/points', icon: Coins, label: '积分明细' },
                      ].map((item) => (
                        <Link
                          key={item.to}
                          role="menuitem"
                          to={item.to}
                          className="flex items-center gap-2.5 rounded-xl px-3 py-2.5 text-[13px] text-ink-soft transition hover:bg-cream hover:text-ink"
                        >
                          <item.icon size={15} strokeWidth={1.8} className="text-muted" />
                          {item.label}
                        </Link>
                      ))}
                      {user.role === 'admin' ? (
                        <Link
                          role="menuitem"
                          to="/admin"
                          className="mt-1 flex items-center gap-2.5 rounded-xl border border-crimson-100 bg-crimson-50/70 px-3 py-2.5 text-[13px] font-medium text-crimson-700 transition hover:bg-crimson-100"
                        >
                          <Shield size={15} strokeWidth={1.9} />
                          管理后台
                        </Link>
                      ) : null}
                    </div>
                    <div className="border-t border-line/70 p-1.5">
                      <button
                        type="button"
                        role="menuitem"
                        onClick={() => void handleLogout()}
                        className="flex w-full items-center gap-2.5 rounded-xl px-3 py-2.5 text-[13px] text-ink-soft transition hover:bg-crimson-50 hover:text-crimson-700"
                      >
                        <LogOut size={15} strokeWidth={1.8} />
                        退出登录
                      </button>
                    </div>
                  </div>
                ) : null}
              </div>
            </>
          ) : (
            <>
              <Link to="/login" className="btn btn-ghost btn-sm">
                登录
              </Link>
              <Link to="/register" className="btn btn-primary btn-sm">
                加入拾集
              </Link>
            </>
          )}
        </div>
      </div>
    </header>
  );
}

function MobileNav() {
  const { user, unread } = useAuth();
  const location = useLocation();
  const path = location.pathname;

  const items = [
    { to: '/', label: '首页', icon: Home, active: path === '/' },
    {
      to: '/browse',
      label: '逛闲置',
      icon: Compass,
      active: path === '/browse' || path.startsWith('/item/') || path === '/wanted',
    },
    { to: '/publish', label: '发布', icon: Plus, active: path.startsWith('/publish'), primary: true },
    {
      to: '/messages',
      label: '消息',
      icon: MessageCircle,
      active: path.startsWith('/messages'),
      badge: user ? unread.messages : 0,
    },
    {
      to: user ? '/me' : '/login',
      label: '我的',
      icon: User,
      active: path.startsWith('/me') || path.startsWith('/user/') || path.startsWith('/notifications'),
    },
  ];

  return (
    <nav
      className="fixed inset-x-0 bottom-0 z-50 border-t border-line/80 bg-cream/95 backdrop-blur-xl md:hidden"
      style={{ paddingBottom: 'env(safe-area-inset-bottom)' }}
      aria-label="移动端导航"
    >
      <div className="grid h-[62px] grid-cols-5 items-center px-1">
        {items.map((item) => {
          const Icon = item.icon;
          if (item.primary) {
            return (
              <Link
                key={item.to}
                to={item.to}
                aria-label="发布闲置"
                className="relative -mt-6 flex flex-col items-center gap-1"
              >
                <span
                  className={cn(
                    'grid h-[46px] w-[46px] place-items-center rounded-full border-[3px] border-cream bg-gradient-to-br from-crimson-500 to-crimson-700 text-cream shadow-[0_12px_22px_-10px_rgba(126,21,35,.8)] transition-transform active:scale-95',
                    item.active && 'ring-2 ring-crimson-200 ring-offset-2 ring-offset-cream',
                  )}
                >
                  <Icon size={22} strokeWidth={2.1} />
                </span>
                <span className={cn('text-[10px] font-medium', item.active ? 'text-crimson-700' : 'text-muted')}>{item.label}</span>
              </Link>
            );
          }
          return (
            <Link
              key={item.to}
              to={item.to}
              className={cn(
                'relative flex flex-col items-center justify-center gap-0.5 py-1.5 text-[10px] font-medium transition-colors',
                item.active ? 'text-crimson-700' : 'text-muted hover:text-ink',
              )}
            >
              <span className="relative">
                <Icon size={20} strokeWidth={item.active ? 2.1 : 1.7} />
                {item.badge ? (
                  <span className="absolute -right-2 -top-1.5 grid min-w-[15px] place-items-center rounded-full bg-crimson-600 px-1 text-[8px] font-bold leading-[15px] text-white">
                    {item.badge > 99 ? '99+' : item.badge}
                  </span>
                ) : null}
              </span>
              {item.label}
            </Link>
          );
        })}
      </div>
    </nav>
  );
}

function Footer() {
  const year = new Date().getFullYear();
  return (
    <footer className="relative mt-20 overflow-hidden bg-[#221a15] text-cream/70">
      <div
        className="pointer-events-none absolute inset-0 opacity-70"
        style={{
          background:
            'radial-gradient(720px 340px at 88% 10%, rgba(155,28,44,.38), transparent 65%), radial-gradient(500px 260px at 6% 100%, rgba(174,133,71,.15), transparent 70%)',
        }}
      />
      <div className="shell relative py-14 sm:py-16">
        <div className="grid gap-10 md:grid-cols-[1.4fr_0.8fr_0.8fr_0.9fr]">
          <div className="max-w-sm">
            <Logo tone="light" />
            <p className="mt-5 text-[13px] leading-[1.9] text-cream/55">
              从一本旧教材到一辆自行车，让每一件好物在人大校园里再走一程。
              <br />
              <span className="font-serif text-cream/75">实事求是，物尽其用。</span>
            </p>
            <div className="mt-5 inline-flex items-center gap-2 rounded-full border border-cream/12 bg-cream/[0.045] px-3 py-1.5 text-[10px] tracking-wide text-cream/45">
              <span className="h-1.5 w-1.5 rounded-full bg-[#c8a25f]" />
              学号认证 · 积分流转 · 校内面交
            </div>
          </div>
          <div>
            <h4 className="text-[11px] font-semibold uppercase tracking-[0.18em] text-cream/35">逛一逛</h4>
            <ul className="mt-4 space-y-2.5 text-[13px]">
              <li><Link className="transition hover:text-cream" to="/browse">全部闲置</Link></li>
              <li><Link className="transition hover:text-cream" to="/wanted">求购墙</Link></li>
              <li><Link className="transition hover:text-cream" to="/browse?tag=毕业季">毕业季专区</Link></li>
              <li><Link className="transition hover:text-cream" to="/publish">发布闲置</Link></li>
            </ul>
          </div>
          <div>
            <h4 className="text-[11px] font-semibold uppercase tracking-[0.18em] text-cream/35">我的拾集</h4>
            <ul className="mt-4 space-y-2.5 text-[13px]">
              <li><Link className="transition hover:text-cream" to="/me">个人中心</Link></li>
              <li><Link className="transition hover:text-cream" to="/me/orders">我的订单</Link></li>
              <li><Link className="transition hover:text-cream" to="/me/favorites">我的收藏</Link></li>
              <li><Link className="transition hover:text-cream" to="/me/points">积分明细</Link></li>
            </ul>
          </div>
          <div>
            <h4 className="text-[11px] font-semibold uppercase tracking-[0.18em] text-cream/35">了解拾集</h4>
            <ul className="mt-4 space-y-2.5 text-[13px]">
              <li><Link className="transition hover:text-cream" to="/rules">平台规则</Link></li>
              <li><Link className="transition hover:text-cream" to="/rules#points">积分说明</Link></li>
              <li><Link className="transition hover:text-cream" to="/rules#safety">面交安全</Link></li>
              <li><Link className="transition hover:text-cream" to="/rules#faq">常见问题</Link></li>
            </ul>
          </div>
        </div>

        <div className="mt-12 flex flex-col gap-2 border-t border-cream/10 pt-5 text-[11px] leading-relaxed text-cream/35 sm:flex-row sm:items-end sm:justify-between">
          <div>
            <p>© {year} 拾集 RUC · 中国人民大学课程设计项目</p>
            <p className="mt-1">模拟积分交易，积分不可充值、提现或转让；本平台为教学演示，不代表学校官方。</p>
          </div>
          <p className="shrink-0 font-serif text-[12px] tracking-[0.2em] text-cream/25">RUC · SHIJI</p>
        </div>
      </div>
      <div className="pointer-events-none absolute -bottom-9 right-4 select-none font-serif text-[170px] font-bold leading-none tracking-tighter text-cream/[0.035] sm:right-10">
        拾集
      </div>
    </footer>
  );
}

export function SiteLayout() {
  const location = useLocation();
  useEffect(() => {
    if (location.hash) {
      const timer = window.setTimeout(() => {
        const el = document.getElementById(decodeURIComponent(location.hash.slice(1)));
        if (el) {
          const top = el.getBoundingClientRect().top + window.scrollY - 92;
          window.scrollTo({ top, behavior: 'smooth' });
        }
      }, 80);
      return () => window.clearTimeout(timer);
    }
    window.scrollTo({ top: 0, behavior: 'instant' as ScrollBehavior });
  }, [location.pathname, location.hash]);

  return (
    <div className="flex min-h-screen flex-col">
      <Header />
      <main className="flex-1">
        <Outlet />
      </main>
      <Footer />
      <div className="h-[66px] md:hidden" aria-hidden />
      <MobileNav />
    </div>
  );
}
