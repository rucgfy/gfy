import type { ReactNode } from 'react';
import { Link } from 'react-router-dom';
import { ArrowLeft, Coins, Handshake, ShieldCheck } from 'lucide-react';
import { COURSE_NOTE } from '@shared/constants';
import { Logo } from '@/components/Logo';
import { cn } from '@/lib/cn';
import { fallbackToPlaceholder } from './utils';

const HIGHLIGHTS = [
  { icon: <ShieldCheck size={16} strokeWidth={1.8} />, title: '学号认证', text: '同学之间，多一份安心' },
  { icon: <Coins size={16} strokeWidth={1.8} />, title: '积分托管', text: '确认收货后，积分才结算' },
  { icon: <Handshake size={16} strokeWidth={1.8} />, title: '校园面交', text: '约在熟悉的校园角落' },
];

export interface AuthFrameProps {
  children: ReactNode;
  /** e.g. 「还没有账号？」 */
  switchText: string;
  /** e.g. 「立即注册」 */
  switchLabel: string;
  switchTo: string;
  /** Wider form column for the registration page. */
  wide?: boolean;
}

/**
 * Split-screen editorial shell shared by Login and Register.
 * Desktop: sticky art panel on the left + form column on the right.
 * Mobile: compact brand banner on top + single-column form.
 */
export function AuthFrame({ children, switchText, switchLabel, switchTo, wide = false }: AuthFrameProps) {
  return (
    <div className="min-h-dvh lg:grid lg:grid-cols-[minmax(0,1.05fr)_minmax(0,0.95fr)] xl:grid-cols-[minmax(0,1.12fr)_minmax(0,0.88fr)]">
      {/* ---------------------------------- Desktop art panel --------------------------------- */}
      <aside className="relative hidden overflow-hidden bg-[#1b1310] lg:flex lg:min-h-dvh lg:flex-col">
        <img
          src="/images/editorial/hero-1.jpg"
          alt=""
          aria-hidden
          className="absolute inset-0 h-full w-full object-cover"
          onError={fallbackToPlaceholder}
        />
        <div
          className="absolute inset-0"
          style={{
            background:
              'linear-gradient(135deg, rgba(18,12,9,.95) 0%, rgba(24,15,11,.78) 42%, rgba(72,16,25,.66) 100%)',
          }}
        />
        <div
          className="absolute inset-0"
          style={{
            background:
              'radial-gradient(680px 420px at 88% 10%, rgba(174,133,71,.22), transparent 66%), radial-gradient(560px 480px at 2% 98%, rgba(155,28,44,.34), transparent 72%)',
          }}
        />
        <span
          aria-hidden
          className="pointer-events-none absolute -bottom-10 -right-2 z-0 select-none font-serif text-[200px] font-bold leading-none tracking-tighter text-cream/[0.035]"
        >
          拾
        </span>

        <div className="relative z-10 flex min-h-dvh flex-1 flex-col px-9 py-9 xl:px-14 xl:py-11">
          <div className="flex items-center justify-between gap-4">
            <Link to="/" className="rounded-xl transition-opacity hover:opacity-85" aria-label="拾集 RUC 首页">
              <Logo tone="light" />
            </Link>
            <span className="text-[9.5px] font-semibold uppercase tracking-[0.26em] text-cream/35">
              Campus Circular · Issue 01
            </span>
          </div>

          <div className="relative my-auto max-w-[430px] py-10 xl:py-12">
            <p className="eyebrow text-cream/55" style={{ color: 'rgba(251,248,242,.55)' }}>
              RUC Campus Circular Market
            </p>
            <p className="mt-5 font-serif text-[40px] font-bold leading-[1.32] tracking-[0.01em] text-cream xl:text-[46px]">
              让好物，
              <br />
              在校园里再走一程。
            </p>
            <p className="mt-5 max-w-[360px] text-[13px] leading-[1.95] text-cream/60">
              一本写了笔记的教材，一盏陪过通宵的台灯，一辆刚擦过链条的自行车——在拾集，它们被认真介绍，也被认真接住。
            </p>
            <ul className="mt-8 space-y-3.5">
              {HIGHLIGHTS.map((item) => (
                <li key={item.title} className="flex items-center gap-3">
                  <span className="grid h-9 w-9 shrink-0 place-items-center rounded-full border border-cream/15 bg-cream/[0.07] text-[#e4c48d]">
                    {item.icon}
                  </span>
                  <span className="flex flex-wrap items-baseline gap-x-2.5 gap-y-0.5">
                    <span className="text-[12.5px] font-semibold tracking-wide text-cream/90">{item.title}</span>
                    <span className="text-[11.5px] text-cream/45">{item.text}</span>
                  </span>
                </li>
              ))}
            </ul>
          </div>

          <div className="flex items-end justify-between gap-4 border-t border-cream/10 pt-5">
            <span className="text-[10px] tracking-[0.14em] text-cream/35">中国人民大学 · 课程设计项目</span>
            <span className="font-serif text-[11px] tracking-[0.26em] text-cream/45">实事求是 · 物尽其用</span>
          </div>
        </div>

        {/* Editorial seal + campus polaroid (xl and up only, so the copy always has room) */}
        <div className="pointer-events-none absolute right-10 top-24 z-10 hidden rotate-[7deg] items-center gap-3 rounded-[16px] border border-cream/20 bg-[#4a121b]/35 px-4 py-2.5 text-cream/75 backdrop-blur-sm xl:flex">
          <span className="font-serif text-[15px] font-bold tracking-[0.2em]">实事求是</span>
          <span className="h-6 w-px bg-cream/20" />
          <span className="font-serif text-[15px] font-bold tracking-[0.2em]">物尽其用</span>
        </div>
        <div className="pointer-events-none absolute right-8 top-1/2 z-10 hidden w-[188px] -translate-y-1/2 rotate-[5deg] xl:block">
          <div className="rounded-[18px] border border-cream/15 bg-[#fbf8f2] p-2 shadow-[0_28px_60px_-20px_rgba(0,0,0,.7)]">
            <img
              src="/images/editorial/campus-1.jpg"
              alt="人大校园一角"
              loading="lazy"
              className="h-[112px] w-full rounded-[12px] object-cover"
              onError={fallbackToPlaceholder}
            />
            <p className="px-1.5 pb-1 pt-2 font-serif text-[11px] leading-relaxed text-ink-soft">
              傍晚的校园，
              <br />
              和一件好物的下一程。
            </p>
          </div>
        </div>
      </aside>

      {/* ---------------------------------- Form column --------------------------------- */}
      <div className="flex min-h-dvh flex-col">
        {/* Compact mobile brand banner */}
        <div className="relative overflow-hidden bg-[#1b1310] px-5 pb-6 pt-5 text-cream lg:hidden">
          <img
            src="/images/editorial/hero-1.jpg"
            alt=""
            aria-hidden
            className="absolute inset-0 h-full w-full object-cover opacity-60"
            onError={fallbackToPlaceholder}
          />
          <div
            className="absolute inset-0"
            style={{
              background:
                'linear-gradient(120deg, rgba(18,12,9,.96) 0%, rgba(36,17,14,.84) 55%, rgba(94,24,31,.72) 100%)',
            }}
          />
          <div className="relative">
            <Link
              to="/"
              className="inline-block rounded-xl transition-opacity hover:opacity-85"
              aria-label="拾集 RUC 首页"
            >
              <Logo tone="light" />
            </Link>
            <p className="eyebrow mt-5 text-cream/55" style={{ color: 'rgba(251,248,242,.55)' }}>
              Campus Circular Market
            </p>
            <p className="mt-2.5 font-serif text-[25px] font-bold leading-[1.35] tracking-tight text-cream sm:text-[30px]">
              让好物，在校园里再走一程。
            </p>
            <p className="mt-2 text-[11px] tracking-wide text-cream/55">学号认证 · 积分托管 · 校园面交</p>
          </div>
        </div>

        <div className="flex flex-1 flex-col px-5 pb-6 pt-5 sm:px-8 lg:px-10 lg:pb-7 lg:pt-6 xl:px-12">
          <div className="flex items-center justify-between gap-3">
            <Link
              to="/"
              className="inline-flex min-h-10 items-center gap-1.5 rounded-full pr-2 text-[12px] font-medium text-ink-soft transition hover:text-crimson-700"
              style={{ color: '#51473d' }}
            >
              <ArrowLeft size={14} />
              返回首页
            </Link>
            <p className="text-[12px] text-muted">
              {switchText}{' '}
              <Link
                to={switchTo}
                className="link-underline font-semibold text-crimson-700"
                style={{ color: '#7e1523' }}
              >
                {switchLabel}
              </Link>
            </p>
          </div>

          <div
            className={cn(
              'mx-auto flex w-full flex-1 flex-col justify-center py-7',
              wide ? 'max-w-[560px]' : 'max-w-[456px]',
            )}
          >
            {children}
          </div>

          <p className="mx-auto max-w-[560px] text-center text-[10.5px] leading-relaxed text-muted/80">{COURSE_NOTE}</p>
        </div>
      </div>
    </div>
  );
}
