import { Link, NavLink, Outlet } from 'react-router-dom';
import {
  ArrowRight,
  ArrowUpRight,
  BadgeCheck,
  Bell,
  CalendarDays,
  ChevronRight,
  CircleHelp,
  ClipboardList,
  Coins,
  ExternalLink,
  Handshake,
  Heart,
  Home,
  LayoutDashboard,
  Megaphone,
  MessageCircle,
  Package,
  Plus,
  ShieldCheck,
  type LucideIcon,
} from 'lucide-react';
import type { MeUser } from '@shared/types';
import { Avatar, PointCoin } from '@/components/ui';
import { greetingForNow, weekdayLabel } from '@/components/account/utils';
import { useAuth } from '@/lib/auth';
import { cn } from '@/lib/cn';
import { formatDate, formatPoints } from '@/lib/format';

type BadgeKey = 'messages' | 'notifications';

interface NavItem {
  to: string;
  label: string;
  icon: LucideIcon;
  end?: boolean;
  badgeKey?: BadgeKey;
}

const PRIMARY_NAV: NavItem[] = [
  { to: '/me', label: '总览', icon: LayoutDashboard, end: true },
  { to: '/me/listings', label: '我的发布', icon: Package },
  { to: '/me/orders', label: '我的订单', icon: ClipboardList },
  { to: '/me/favorites', label: '我的收藏', icon: Heart },
  { to: '/me/offers', label: '我的报价', icon: Handshake },
  { to: '/me/points', label: '积分明细', icon: Coins },
  { to: '/me/wanted', label: '我的求购', icon: Megaphone },
];

const SECONDARY_NAV: NavItem[] = [
  { to: '/messages', label: '消息', icon: MessageCircle, badgeKey: 'messages' },
  { to: '/notifications', label: '通知', icon: Bell, badgeKey: 'notifications' },
];

const MOBILE_NAV: NavItem[] = [...PRIMARY_NAV, ...SECONDARY_NAV];

function badgeFor(item: NavItem, unread: { messages: number; notifications: number }): number {
  return item.badgeKey ? unread[item.badgeKey] : 0;
}

function SideNavLink({ item, unread }: { item: NavItem; unread: { messages: number; notifications: number } }) {
  const badge = badgeFor(item, unread);
  return (
    <NavLink
      to={item.to}
      end={item.end}
      className={({ isActive }) =>
        cn(
          'group flex min-h-[40px] items-center gap-2.5 rounded-[13px] px-3 py-2 text-[13px] font-medium transition-colors',
          isActive
            ? 'bg-ink text-cream shadow-[0_12px_22px_-16px_rgba(34,28,23,.95)]'
            : 'text-ink-soft hover:bg-cream hover:text-ink',
        )
      }
      style={({ isActive }) => ({ color: isActive ? '#fbf8f2' : '#51473d' })}
    >
      {({ isActive }) => (
        <>
          <item.icon
            size={16}
            strokeWidth={isActive ? 2 : 1.75}
            className={isActive ? 'text-[#e5c891]' : 'text-muted transition group-hover:text-ink-soft'}
            aria-hidden
          />
          <span className="flex-1">{item.label}</span>
          {badge > 0 ? (
            <span
              className={cn(
                'inline-grid min-w-[20px] place-items-center rounded-full px-1.5 py-0.5 text-[10px] font-semibold leading-none',
                isActive ? 'bg-cream/15 text-cream' : 'bg-crimson-50 text-crimson-700',
              )}
            >
              {badge > 99 ? '99+' : badge}
            </span>
          ) : null}
        </>
      )}
    </NavLink>
  );
}

function MobileTabLink({ item, unread }: { item: NavItem; unread: { messages: number; notifications: number } }) {
  const badge = badgeFor(item, unread);
  return (
    <NavLink
      to={item.to}
      end={item.end}
      className={({ isActive }) =>
        cn(
          'inline-flex h-10 shrink-0 items-center gap-1.5 rounded-full px-3.5 text-[12px] font-medium transition-colors',
          isActive
            ? 'bg-ink text-cream shadow-[0_10px_18px_-12px_rgba(34,28,23,.9)]'
            : 'border border-line/80 bg-card/65 text-ink-soft hover:border-line-strong hover:bg-card hover:text-ink',
        )
      }
      style={({ isActive }) => ({ color: isActive ? '#fbf8f2' : '#51473d' })}
    >
      {({ isActive }) => (
        <>
          <item.icon size={14} strokeWidth={isActive ? 2 : 1.8} aria-hidden />
          {item.label}
          {badge > 0 ? (
            <span
              className={cn(
                'inline-grid min-w-[17px] place-items-center rounded-full px-1 text-[9px] font-bold leading-[17px]',
                isActive ? 'bg-cream/15 text-cream' : 'bg-crimson-600 text-white',
              )}
            >
              {badge > 99 ? '99+' : badge}
            </span>
          ) : null}
        </>
      )}
    </NavLink>
  );
}

function UserCard({ user }: { user: MeUser }) {
  return (
    <section
      aria-label="我的资料卡"
      className="relative overflow-hidden rounded-[26px] bg-[#221a15] p-4 text-cream shadow-[0_30px_54px_-34px_rgba(34,28,23,.95)]"
    >
      <div
        className="pointer-events-none absolute inset-0"
        style={{
          background:
            'radial-gradient(240px 170px at 100% 0%, rgba(155,28,44,.58), transparent 72%), radial-gradient(220px 180px at 0% 100%, rgba(174,133,71,.24), transparent 70%)',
        }}
      />
      <span
        aria-hidden
        className="pointer-events-none absolute -bottom-8 -right-2 select-none font-serif text-[120px] font-bold leading-none text-cream/[0.045]"
      >
        拾
      </span>

      <div className="relative">
        <div className="flex items-start gap-3">
          <Avatar user={user} size={54} ring />
          <div className="min-w-0 flex-1 pt-0.5">
            <div className="flex flex-wrap items-center gap-x-2 gap-y-0.5">
              <h2 className="truncate font-serif text-[20px] font-bold leading-tight text-cream">{user.nickname}</h2>
              {user.verified ? (
                <span className="inline-flex shrink-0 items-center gap-0.5 text-[10px] font-medium text-[#e5c891]">
                  <BadgeCheck size={12} aria-hidden /> 认证
                </span>
              ) : null}
            </div>
            <p className="mt-1 truncate text-[11px] text-cream/55">
              {[user.school, user.degree].filter(Boolean).join(' · ') || '中国人民大学'}
            </p>
            <p className="mt-0.5 truncate text-[10.5px] text-cream/40">
              {[user.grade, user.campus].filter(Boolean).join(' · ')}
              {user.role === 'admin' ? ' · 管理员' : ''}
            </p>
          </div>
        </div>

        <div className="mt-3.5 flex items-end justify-between gap-2">
          <div className="min-w-0">
            <p className="text-[9px] font-semibold tracking-[0.18em] text-cream/40">可用积分</p>
            <p className="mt-1 flex flex-wrap items-baseline gap-x-1.5 gap-y-0.5">
              <PointCoin className="translate-y-[2px] text-[16px]" />
              <span className="font-serif text-[27px] font-bold leading-none tabular-nums text-cream">
                {formatPoints(user.points.available)}
              </span>
              <span className="text-[10px] text-cream/50">积分</span>
              <span className="text-[10px] text-cream/35">· 冻结 {formatPoints(user.points.frozen)}</span>
            </p>
          </div>
          <Link
            to="/me/points"
            className="inline-flex min-h-8 shrink-0 items-center gap-1 rounded-full border border-cream/15 px-2.5 py-1.5 text-[10.5px] text-cream/70 transition hover:border-cream/30 hover:bg-cream/10 hover:text-cream"
          >
            明细 <ArrowRight size={11} aria-hidden />
          </Link>
        </div>

        <div className="mt-3 flex items-center gap-2">
          <Link to="/publish" className="btn btn-primary min-h-10 flex-1">
            <Plus size={15} aria-hidden /> 发布闲置
          </Link>
          <Link
            to={`/user/${user.id}`}
            aria-label="查看我的个人主页"
            title="查看我的个人主页"
            className="grid h-10 w-10 shrink-0 place-items-center rounded-full border border-cream/15 bg-cream/[0.06] text-cream/75 transition hover:border-cream/30 hover:bg-cream/10 hover:text-cream"
          >
            <ExternalLink size={15} aria-hidden />
          </Link>
        </div>
      </div>
    </section>
  );
}

export default function MeLayout() {
  const { user, unread } = useAuth();
  if (!user) return null;

  const now = new Date();
  const greeting = greetingForNow(now);
  const dateLabel = `${formatDate(now.toISOString(), 'YYYY年M月D日')} · ${weekdayLabel(now)}`;

  return (
    <div className="pb-12 pt-6 sm:pt-8">
      <div className="shell">
        <nav aria-label="面包屑" className="flex items-center gap-1.5 text-[11px] text-muted">
          <Link to="/" className="inline-flex items-center gap-1 transition hover:text-crimson-700">
            <Home size={12} aria-hidden /> 首页
          </Link>
          <ChevronRight size={11} className="text-line-strong" aria-hidden />
          <span className="text-ink-soft">个人中心</span>
        </nav>

        <div className="mt-3 flex flex-wrap items-end justify-between gap-x-4 gap-y-2">
          <div className="min-w-0">
            <div className="flex flex-wrap items-center gap-2.5">
              <h1 className="font-serif text-[30px] font-bold leading-tight tracking-tight text-ink sm:text-[36px]">
                个人中心
              </h1>
              <span className="hidden items-center rounded-full border border-line bg-card/70 px-2.5 py-1 text-[9.5px] font-semibold uppercase tracking-[0.2em] text-muted sm:inline-flex">
                My Shiji
              </span>
            </div>
            <p className="mt-2 text-[13px] leading-relaxed text-ink-soft/80">
              {greeting}，{user.nickname}。欢迎回到你的拾集一角。
            </p>
          </div>
          <div className="hidden items-center gap-2 pb-1 text-[11px] text-muted sm:flex">
            <span className="inline-flex items-center gap-1.5 rounded-full border border-line bg-card/65 px-3 py-1.5">
              <CalendarDays size={13} className="text-gold" aria-hidden />
              {dateLabel}
            </span>
          </div>
        </div>
      </div>

      {/* Mobile: sticky horizontal tabs just below the site header */}
      <div className="sticky top-[70px] z-30 mt-5 border-y border-line/70 bg-paper/95 py-2 backdrop-blur-md lg:hidden">
        <nav
          aria-label="个人中心导航"
          className="no-scrollbar flex items-center gap-1.5 overflow-x-auto px-5 pb-0.5 sm:px-8"
        >
          {MOBILE_NAV.map((item) => (
            <MobileTabLink key={item.to} item={item} unread={unread} />
          ))}
          {user.role === 'admin' ? (
            <NavLink
              to="/admin"
              className={({ isActive }) =>
                cn(
                  'inline-flex h-10 shrink-0 items-center gap-1.5 rounded-full border px-3.5 text-[12px] font-semibold transition-colors',
                  isActive
                    ? 'border-ink bg-ink text-cream'
                    : 'border-crimson-100 bg-crimson-50 text-crimson-700 hover:bg-crimson-100',
                )
              }
              style={({ isActive }) => ({ color: isActive ? '#fbf8f2' : '#7e1523' })}
            >
              <ShieldCheck size={14} aria-hidden /> 管理后台
            </NavLink>
          ) : null}
        </nav>
      </div>

      <div className="shell">
        <div className="mt-5 grid gap-6 lg:mt-7 lg:grid-cols-[272px_minmax(0,1fr)] lg:gap-8 xl:grid-cols-[288px_minmax(0,1fr)]">
          <aside className="hidden lg:block">
            <div className="no-scrollbar space-y-3.5 lg:sticky lg:top-[92px] lg:max-h-[calc(100dvh-104px)] lg:overflow-y-auto">
              <UserCard user={user} />

              <nav aria-label="个人中心导航" className="card p-2.5">
                <p className="px-3 pb-1 pt-2 text-[9px] font-semibold uppercase tracking-[0.22em] text-muted/80">
                  我的拾集
                </p>
                <ul className="space-y-0.5">
                  {PRIMARY_NAV.map((item) => (
                    <li key={item.to}>
                      <SideNavLink item={item} unread={unread} />
                    </li>
                  ))}
                </ul>

                <div className="mx-3 my-2 h-px bg-line/80" />
                <p className="px-3 pb-1 pt-1 text-[9px] font-semibold uppercase tracking-[0.22em] text-muted/80">
                  消息与通知
                </p>
                <ul className="space-y-0.5">
                  {SECONDARY_NAV.map((item) => (
                    <li key={item.to}>
                      <SideNavLink item={item} unread={unread} />
                    </li>
                  ))}
                </ul>

                {user.role === 'admin' ? (
                  <NavLink
                    to="/admin"
                    className={({ isActive }) =>
                      cn(
                        'mt-2 flex min-h-[40px] items-center gap-2.5 rounded-[13px] border px-3 py-2 text-[13px] font-semibold transition-colors',
                        isActive
                          ? 'border-crimson-200 bg-crimson-100 text-crimson-800'
                          : 'border-crimson-100 bg-crimson-50/70 text-crimson-700 hover:bg-crimson-100/80',
                      )
                    }
                    style={({ isActive }) => ({ color: isActive ? '#5f101b' : '#7e1523' })}
                  >
                    <ShieldCheck size={16} aria-hidden /> 管理后台
                    <ArrowUpRight size={13} className="ml-auto opacity-60" aria-hidden />
                  </NavLink>
                ) : null}
              </nav>

              <Link
                to="/rules"
                className="flex min-h-10 items-center justify-between gap-2 rounded-[15px] border border-line/80 bg-cream/50 px-3.5 text-[11.5px] text-ink-soft transition hover:border-line-strong hover:bg-card hover:text-ink"
                style={{ color: '#51473d' }}
              >
                <span className="inline-flex items-center gap-2">
                  <CircleHelp size={14} className="text-gold" aria-hidden /> 平台规则与安全提示
                </span>
                <ArrowRight size={12} className="text-muted" aria-hidden />
              </Link>
            </div>
          </aside>

          <div className="min-w-0">
            <Outlet />
          </div>
        </div>
      </div>
    </div>
  );
}
