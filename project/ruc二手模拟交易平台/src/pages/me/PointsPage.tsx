import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { Link } from 'react-router-dom';
import type { LucideIcon } from 'lucide-react';
import {
  BadgeCheck,
  Ban,
  CalendarCheck,
  Check,
  Coins,
  Gift,
  Lock,
  Percent,
  ReceiptText,
  RotateCcw,
  ShieldCheck,
  SlidersHorizontal,
} from 'lucide-react';
import { toast } from 'sonner';
import type { PointsLedgerEntry, PointsResponse } from '@shared/types';
import { POINT_KIND_LABELS, POINT_RULES } from '@shared/constants';
import { Button, EmptyState, PointCoin, Skeleton } from '@/components/ui';
import { api, errorMessage } from '@/lib/api';
import { useAuth } from '@/lib/auth';
import { cn } from '@/lib/cn';
import { formatDate, formatPoints } from '@/lib/format';
import { RefreshButton, TradeErrorState, TradePageHeading } from '@/components/trade/shared';

/* -------------------------------------------------------------------------- */
/* Date helpers (Shanghai calendar, independent of the browser timezone)     */
/* -------------------------------------------------------------------------- */

function getShanghaiToday(): string {
  const parts = new Intl.DateTimeFormat('en-CA', {
    timeZone: 'Asia/Shanghai',
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
  }).formatToParts(new Date());
  const pick = (type: string) => parts.find((part) => part.type === type)?.value ?? '';
  return `${pick('year')}-${pick('month')}-${pick('day')}`;
}

interface WeekDay {
  date: string;
  weekday: string;
  day: number;
  isToday: boolean;
}

function buildWeek(today: string): WeekDay[] {
  const base = new Date(`${today}T00:00:00Z`);
  const labels = ['日', '一', '二', '三', '四', '五', '六'];
  const safeBase = Number.isNaN(base.getTime()) ? new Date() : base;
  return Array.from({ length: 7 }, (_, index) => {
    const date = new Date(safeBase.getTime() - (6 - index) * 86400000);
    const iso = date.toISOString().slice(0, 10);
    const isToday = index === 6;
    return {
      date: iso,
      weekday: isToday ? '今' : labels[date.getUTCDay()],
      day: date.getUTCDate(),
      isToday,
    };
  });
}

/* -------------------------------------------------------------------------- */
/* Ledger presentation                                                        */
/* -------------------------------------------------------------------------- */

interface LedgerKindMeta {
  icon: LucideIcon;
  className: string;
}

const LEDGER_FALLBACK: LedgerKindMeta = { icon: Coins, className: 'bg-[#f0ebe2] text-ink-soft' };

const LEDGER_META: Record<string, LedgerKindMeta> = {
  grant: { icon: Gift, className: 'bg-gold-soft/70 text-[#8b672f]' },
  checkin: { icon: CalendarCheck, className: 'bg-sage-soft text-sage' },
  freeze: { icon: Lock, className: 'bg-sky-soft text-sky' },
  release: { icon: BadgeCheck, className: 'bg-sage-soft text-sage' },
  refund: { icon: RotateCcw, className: 'bg-sky-soft text-sky' },
  admin_adjust: { icon: SlidersHorizontal, className: 'bg-amber-soft text-amber' },
};

function LedgerRow({ entry, index }: { entry: PointsLedgerEntry; index: number }) {
  const meta = LEDGER_META[entry.kind] ?? LEDGER_FALLBACK;
  const Icon = meta.icon;
  const available = Number(entry.availableDelta) || 0;
  const frozen = Number(entry.frozenDelta) || 0;
  const orderLabel = entry.orderNo ? entry.orderNo : entry.orderId ? `订单 #${entry.orderId}` : null;
  const kindText = entry.kindLabel || POINT_KIND_LABELS[entry.kind] || '积分变动';

  return (
    <li className="grid grid-cols-[auto_minmax(0,1fr)_auto] items-start gap-3 border-t border-line/55 px-4 py-4 first:border-t-0 sm:grid-cols-[auto_minmax(0,1fr)_100px_140px_110px] sm:items-center sm:gap-4 sm:px-5">
      <span
        className={cn('grid h-10 w-10 shrink-0 place-items-center rounded-[13px]', meta.className)}
        aria-hidden
      >
        <Icon size={17} strokeWidth={1.9} />
      </span>

      <div className="min-w-0">
        <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
          <span className="text-[13.5px] font-semibold text-ink">{kindText}</span>
          {index === 0 ? (
            <span className="rounded-full bg-crimson-50 px-2 py-0.5 text-[9.5px] font-semibold leading-none text-crimson-700">
              最新
            </span>
          ) : null}
        </div>
        <p className="mt-0.5 break-words text-[12px] leading-relaxed text-ink-soft">{entry.memo || '—'}</p>
        <div className="mt-1.5 flex flex-wrap items-center gap-x-3 gap-y-1 text-[10.5px] text-muted sm:hidden">
          <span>{formatDate(entry.createdAt, 'M月D日 HH:mm')}</span>
          {entry.orderId && orderLabel ? (
            <Link
              to={`/me/orders/${entry.orderId}`}
              className="link-underline inline-flex items-center gap-1 text-ink-soft"
            >
              <ReceiptText size={11} aria-hidden />
              {orderLabel}
            </Link>
          ) : null}
        </div>
      </div>

      <span
        className="hidden whitespace-nowrap text-[11px] leading-tight tabular-nums text-muted sm:block"
        title={formatDate(entry.createdAt, 'YYYY年M月D日 HH:mm')}
      >
        {formatDate(entry.createdAt, 'M月D日')}
        <span className="mt-0.5 block text-[10px] text-muted/80">{formatDate(entry.createdAt, 'HH:mm')}</span>
      </span>

      <div className="hidden min-w-0 sm:block">
        {entry.orderId && orderLabel ? (
          <Link
            to={`/me/orders/${entry.orderId}`}
            className="link-underline inline-flex max-w-full items-center gap-1 text-[11px] text-ink-soft"
            title={`查看订单 ${orderLabel}`}
          >
            <ReceiptText size={11.5} className="shrink-0" aria-hidden />
            <span className="truncate">{orderLabel}</span>
          </Link>
        ) : (
          <span className="text-[11px] text-muted">—</span>
        )}
      </div>

      <div className="text-right">
        {available !== 0 ? (
          <span
            className={cn(
              'font-serif text-[16px] font-bold leading-none tabular-nums',
              available > 0 ? 'text-sage' : 'text-crimson-700',
            )}
          >
            {available > 0 ? '+' : '-'}
            {formatPoints(Math.abs(available))}
          </span>
        ) : (
          <span className="text-[12px] text-muted">—</span>
        )}
        {frozen !== 0 ? (
          <p
            className={cn(
              'mt-1 text-[10.5px] font-medium leading-none tabular-nums',
              frozen > 0 ? 'text-[#8b672f]' : 'text-sky',
            )}
          >
            冻结 {frozen > 0 ? '+' : '-'}
            {formatPoints(Math.abs(frozen))}
          </p>
        ) : null}
        {entry.availableAfter !== null && entry.availableAfter !== undefined ? (
          <p className="mt-1 text-[10px] leading-none tabular-nums text-muted">
            结余 {formatPoints(entry.availableAfter)}
          </p>
        ) : null}
      </div>
    </li>
  );
}

function PointsSkeleton() {
  return (
    <>
      <div className="grid gap-5 lg:grid-cols-[minmax(0,1.12fr)_minmax(0,0.88fr)]">
        <Skeleton className="h-[300px] rounded-[28px]" />
        <Skeleton className="h-[300px] rounded-[24px]" />
      </div>
      <Skeleton className="h-[190px] rounded-[24px]" />
      <Skeleton className="h-[400px] rounded-[24px]" />
    </>
  );
}

/* -------------------------------------------------------------------------- */
/* Page                                                                       */
/* -------------------------------------------------------------------------- */

export default function PointsPage() {
  const { refresh: refreshAuth } = useAuth();
  const [data, setData] = useState<PointsResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [refreshing, setRefreshing] = useState(false);
  const [checkingIn, setCheckingIn] = useState(false);
  const seqRef = useRef(0);

  const today = getShanghaiToday();
  const week = useMemo(() => buildWeek(today), [today]);

  const load = useCallback(async (silent = false) => {
    const seq = ++seqRef.current;
    if (!silent) {
      setLoading(true);
      setError(null);
    }
    try {
      const res = await api<PointsResponse>('/points');
      if (seq !== seqRef.current) return;
      setData(res);
      setError(null);
    } catch (err) {
      if (seq !== seqRef.current) return;
      if (silent) toast.error(errorMessage(err));
      else setError(errorMessage(err));
    } finally {
      if (seq === seqRef.current) setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  async function handleRefresh() {
    if (refreshing) return;
    setRefreshing(true);
    await load(true);
    setRefreshing(false);
  }

  async function handleCheckin() {
    if (checkingIn) return;
    setCheckingIn(true);
    try {
      const res = await api<{ awarded: number; alreadyCheckedIn: boolean; available: number; streak: number }>(
        '/points/checkin',
        { method: 'POST' },
      );
      if (res.alreadyCheckedIn) {
        toast('今天已经签到过啦，明天再来');
      } else {
        toast.success(`签到成功，+${res.awarded} 积分已到账`);
      }
      setData((prev) =>
        prev
          ? {
              ...prev,
              available: res.available,
              checkin: {
                ...prev.checkin,
                checkedInToday: true,
                streak: res.streak,
                recentDates: prev.checkin.recentDates.includes(today)
                  ? prev.checkin.recentDates
                  : [...prev.checkin.recentDates, today].sort(),
              },
            }
          : prev,
      );
      await refreshAuth();
      await load(true);
    } catch (err) {
      toast.error(errorMessage(err));
    } finally {
      setCheckingIn(false);
    }
  }

  const ledger = useMemo(
    () => [...(data?.ledger ?? [])].sort((a, b) => b.createdAt.localeCompare(a.createdAt)),
    [data?.ledger],
  );

  const heading = (
    <TradePageHeading
      eyebrow="POINTS · 积分"
      title="每一分，都有来处"
      description="拾集积分是校园流转的温柔刻度：签到、交易、评价……每一次关于好物的相遇，都在这里记下一笔。"
      aside={<RefreshButton onClick={() => void handleRefresh()} loading={refreshing || loading} label="刷新积分" />}
    />
  );

  if (loading && !data) {
    return (
      <div className="space-y-6 pb-6">
        {heading}
        <PointsSkeleton />
      </div>
    );
  }

  if (error || !data) {
    return (
      <div className="space-y-6 pb-6">
        {heading}
        <TradeErrorState
          title="积分明细暂时没有加载出来"
          description={error ?? '可能是网络开了个小差，稍等片刻再试一次就好。'}
          onRetry={() => void load()}
        />
      </div>
    );
  }

  const rules = data.rules ?? POINT_RULES;
  const checkin = data.checkin;
  const reward = checkin.todayReward ?? rules.checkinPoints;
  const feePercent = Math.round(rules.feeRate * 100);
  const ruleTiles: { icon: LucideIcon; iconClass: string; label: string; value: string; desc: string }[] = [
    {
      icon: Gift,
      iconClass: 'bg-gold-soft/70 text-[#8b672f]',
      label: '新用户见面礼',
      value: `+${formatPoints(rules.signupBonus)} 积分`,
      desc: '注册即赠，开启第一笔校园流转',
    },
    {
      icon: CalendarCheck,
      iconClass: 'bg-sage-soft text-sage',
      label: '每日签到',
      value: `+${formatPoints(rules.checkinPoints)} 积分 / 天`,
      desc: '连续签到，细水长流地攒积分',
    },
    {
      icon: Percent,
      iconClass: 'bg-sky-soft text-sky',
      label: '平台服务费',
      value: `${feePercent}%`,
      desc: '订单完成时由卖家承担，从成交积分中扣除',
    },
    {
      icon: Ban,
      iconClass: 'bg-crimson-50 text-crimson-700',
      label: '不可充值 · 提现 · 转让',
      value: '仅限平台内使用',
      desc: '课程演示用模拟积分，请勿脱离平台私下转账',
    },
  ];

  return (
    <div className="space-y-6 pb-6">
      {heading}

      {/* ----------------------------- Balance + check-in ----------------------------- */}
      <div className="grid gap-5 lg:grid-cols-[minmax(0,1.12fr)_minmax(0,0.88fr)]">
        <section
          className="relative animate-rise overflow-hidden rounded-[28px] bg-[#221a15] p-5 text-cream shadow-[0_28px_56px_-34px_rgba(34,28,23,.95)] sm:p-7"
          aria-label="可用积分"
        >
          <div
            className="pointer-events-none absolute inset-0"
            style={{
              background:
                'radial-gradient(520px 260px at 92% -10%, rgba(155,28,44,.55), transparent 70%), radial-gradient(420px 260px at 0% 110%, rgba(174,133,71,.22), transparent 70%)',
            }}
            aria-hidden
          />
          <div
            className="pointer-events-none absolute -bottom-4 -right-2 select-none font-serif text-[120px] font-bold leading-none text-cream/[0.035] sm:text-[150px]"
            aria-hidden
          >
            积
          </div>
          <div className="relative">
            <div className="flex items-center justify-between gap-3">
              <p className="text-[10px] font-semibold uppercase tracking-[0.2em] text-cream/40">
                AVAILABLE · 可用积分
              </p>
              <span className="inline-flex items-center gap-1.5 rounded-full border border-cream/10 bg-cream/[0.05] px-2.5 py-1 text-[10px] text-cream/50">
                <span className="h-1 w-1 rounded-full bg-gold" aria-hidden />
                拾集积分
              </span>
            </div>

            <div className="mt-4 flex flex-wrap items-end gap-x-3 gap-y-1">
              <PointCoin className="mb-2.5 text-[36px] sm:text-[42px]" />
              <span className="font-serif text-[52px] font-bold leading-[0.95] tracking-tight tabular-nums text-[#fbf3e4] sm:text-[68px]">
                {formatPoints(data.available)}
              </span>
              <span className="mb-1.5 text-xs font-medium text-cream/45">积分</span>
            </div>
            <p className="mt-3 max-w-sm text-xs leading-relaxed text-cream/45">
              可在拾集平台内用于兑换闲置好物。支付后积分由平台托管，确认收货后才结算给卖家。
            </p>

            <div className="mt-6 grid grid-cols-3 gap-2 border-t border-cream/10 pt-5">
              <div>
                <p className="text-[10px] tracking-[0.12em] text-cream/40">冻结中</p>
                <p className="mt-1.5 font-serif text-[22px] font-bold leading-none tabular-nums text-[#e8c384]">
                  {formatPoints(data.frozen)}
                </p>
                <p className="mt-1.5 text-[10px] text-cream/35">交易托管中</p>
              </div>
              <div>
                <p className="text-[10px] tracking-[0.12em] text-cream/40">累计流入</p>
                <p className="mt-1.5 font-serif text-[22px] font-bold leading-none tabular-nums text-[#b8ceb9]">
                  {formatPoints(data.totalEarned)}
                </p>
                <p className="mt-1.5 text-[10px] text-cream/35">签到与结算等</p>
              </div>
              <div>
                <p className="text-[10px] tracking-[0.12em] text-cream/40">累计使用</p>
                <p className="mt-1.5 font-serif text-[22px] font-bold leading-none tabular-nums text-cream/85">
                  {formatPoints(data.totalSpent)}
                </p>
                <p className="mt-1.5 text-[10px] text-cream/35">支付与冻结合计</p>
              </div>
            </div>
          </div>
        </section>

        <section className="card flex flex-col p-5 sm:p-6" aria-label="每日签到">
          <div className="flex items-start justify-between gap-3">
            <div>
              <p className="eyebrow">DAILY · 每日签到</p>
              <h2 className="mt-2 font-serif text-[21px] font-bold leading-snug text-ink">
                每天来拾集，攒一点小确幸
              </h2>
            </div>
            <span className="shrink-0 rounded-full border border-gold-soft bg-gold-soft/45 px-2.5 py-1 text-[10.5px] font-semibold leading-none text-[#80602e]">
              +{formatPoints(reward)} / 天
            </span>
          </div>
          <p className="mt-2 text-xs leading-relaxed text-muted">
            每天 00:00（北京时间）刷新签到，连续签到，细水长流。
          </p>

          <div className="mt-4 flex items-end justify-between gap-3">
            <div>
              <p className="text-[10.5px] tracking-wide text-muted">
                {checkin.streak > 0 ? '已连续签到' : '从今天开始'}
              </p>
              <p className="mt-1 font-serif text-[26px] font-bold leading-none text-ink">
                {checkin.streak > 0 ? (
                  <>
                    {checkin.streak}
                    <span className="ml-1 text-[13px] font-normal text-muted">天</span>
                  </>
                ) : (
                  <span className="text-[18px] text-ink-soft">第 1 天，等你来</span>
                )}
              </p>
            </div>
            <span
              className={cn(
                'rounded-full px-2.5 py-1 text-[10.5px] font-medium leading-none',
                checkin.checkedInToday ? 'bg-sage-soft text-sage' : 'bg-crimson-50 text-crimson-700',
              )}
            >
              {checkin.checkedInToday ? '今日已签到' : '今日待签到'}
            </span>
          </div>

          <div className="mt-4 flex items-end justify-between gap-1">
            {week.map((day) => {
              const checked = checkin.recentDates.includes(day.date);
              return (
                <div
                  key={day.date}
                  className="flex flex-col items-center gap-1.5"
                  title={`${day.date} ${checked ? '已签到' : '未签到'}`}
                >
                  <span
                    className={cn(
                      'text-[10px] leading-none',
                      day.isToday ? 'font-semibold text-crimson-700' : 'text-muted',
                    )}
                  >
                    {day.weekday}
                  </span>
                  <span
                    aria-label={`${day.date} ${checked ? '已签到' : '未签到'}`}
                    className={cn(
                      'grid h-9 w-9 place-items-center rounded-full border text-[11.5px] font-semibold tabular-nums transition-colors',
                      checked
                        ? 'border-sage bg-sage text-cream shadow-[0_8px_16px_-12px_rgba(78,106,85,.9)]'
                        : day.isToday
                          ? 'border-crimson-300 bg-crimson-50 text-crimson-700'
                          : 'border-line bg-cream/60 text-muted',
                    )}
                  >
                    {checked ? <Check size={14} strokeWidth={2.4} aria-hidden /> : day.day}
                  </span>
                  <span
                    className={cn('h-1 w-1 rounded-full', checked ? 'bg-sage' : 'bg-transparent')}
                    aria-hidden
                  />
                </div>
              );
            })}
          </div>

          <div className="mt-auto pt-4">
            {checkin.checkedInToday ? (
              <Button
                variant="secondary"
                size="lg"
                disabled
                icon={<Check size={16} />}
                className="min-h-[46px] w-full"
              >
                今日已签到，明天再来
              </Button>
            ) : (
              <Button
                size="lg"
                loading={checkingIn}
                icon={<CalendarCheck size={17} />}
                onClick={() => void handleCheckin()}
                className="min-h-[46px] w-full"
              >
                签到领取 +{formatPoints(reward)} 积分
              </Button>
            )}
          </div>
        </section>
      </div>

      {/* --------------------------------- Rules --------------------------------- */}
      <section className="card p-5 sm:p-6" aria-label="积分规则">
        <div className="flex flex-wrap items-end justify-between gap-2">
          <div>
            <p className="eyebrow">RULES · 积分规则</p>
            <h2 className="mt-2 font-serif text-[20px] font-bold text-ink">积分怎样流转？</h2>
          </div>
          <span className="text-[10.5px] text-muted">课程演示 · 模拟积分</span>
        </div>

        <div className="mt-4 grid gap-2.5 sm:grid-cols-2 xl:grid-cols-4">
          {ruleTiles.map((tile) => (
            <div
              key={tile.label}
              className="rounded-2xl border border-line/70 bg-cream/45 p-3.5 sm:p-4"
            >
              <span
                className={cn('grid h-9 w-9 place-items-center rounded-[12px]', tile.iconClass)}
                aria-hidden
              >
                <tile.icon size={17} strokeWidth={1.9} />
              </span>
              <p className="mt-3 text-[11px] text-muted">{tile.label}</p>
              <p className="mt-1 font-serif text-[18px] font-bold leading-snug text-ink">{tile.value}</p>
              <p className="mt-1.5 text-[11px] leading-relaxed text-muted">{tile.desc}</p>
            </div>
          ))}
        </div>

        <div className="mt-3 flex items-start gap-2.5 rounded-2xl border border-sky-soft bg-sky-soft/40 px-4 py-3 text-[11.5px] leading-relaxed text-sky">
          <ShieldCheck size={15} className="mt-0.5 shrink-0" aria-hidden />
          <span>
            支付后请在 {rules.payTimeoutMinutes} 分钟内完成支付，超时订单自动取消且不扣积分；卖家确认交接后，
            买家有 {rules.autoConfirmHours} 小时确认收货，逾期自动确认并结算给卖家。取消或退款时，托管积分原路退回。
            积分不可充值、提现或转让，请勿脱离平台进行真实转账。
          </span>
        </div>
      </section>

      {/* --------------------------------- Ledger -------------------------------- */}
      <section className="card overflow-hidden" aria-label="积分流水">
        <div className="flex flex-wrap items-end justify-between gap-2 px-5 pb-4 pt-5 sm:px-6 sm:pt-6">
          <div>
            <p className="eyebrow">LEDGER · 积分流水</p>
            <h2 className="mt-2 font-serif text-[20px] font-bold text-ink">往来明细</h2>
            <p className="mt-1 text-xs leading-relaxed text-muted">
              共 {ledger.length} 条记录{ledger.length >= 100 ? '，仅展示最近 100 条' : ''}，按时间倒序排列。
            </p>
          </div>
          <span className="rounded-full border border-line bg-cream/60 px-3 py-1 text-[10.5px] text-muted">
            {formatDate(new Date().toISOString(), 'YYYY年M月D日')} 更新
          </span>
        </div>

        {ledger.length === 0 ? (
          <div className="px-5 pb-5 sm:px-6 sm:pb-6">
            <EmptyState
              icon={<ReceiptText size={22} />}
              title="还没有积分流水"
              description="完成首次签到或交易后，每一笔积分的来去都会记录在这里，清楚可查。"
              action={
                <Link to="/browse" className="btn btn-primary min-h-[44px]">
                  去逛逛好物
                </Link>
              }
            />
          </div>
        ) : (
          <>
            <div className="hidden grid-cols-[auto_minmax(0,1fr)_100px_140px_110px] gap-4 border-y border-line/60 bg-cream/35 px-5 py-2.5 text-[10px] font-medium tracking-[0.08em] text-muted sm:grid">
              <span className="w-10">类型</span>
              <span>说明</span>
              <span>时间</span>
              <span>关联订单</span>
              <span className="text-right">积分变动</span>
            </div>
            <ul>
              {ledger.map((entry, index) => (
                <LedgerRow key={entry.transferId || `${entry.createdAt}-${index}`} entry={entry} index={index} />
              ))}
            </ul>
            <div className="flex flex-wrap items-center justify-between gap-2 border-t border-line/60 bg-cream/30 px-5 py-3 text-[10.5px] text-muted sm:px-6">
              <span>正数为入账，负数为支出 / 冻结；冻结积分在结算或退款后转为可用或退回。</span>
              <Link to="/rules#points" className="link-underline font-medium text-ink-soft">
                了解积分规则
              </Link>
            </div>
          </>
        )}
      </section>
    </div>
  );
}
