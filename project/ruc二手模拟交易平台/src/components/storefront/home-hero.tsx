import { useState, type FormEvent } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { ArrowRight, Flame, Search, Sparkles } from 'lucide-react';
import { HERO_SEARCH_TAGS } from '@shared/constants';
import type { HomeResponse } from '@shared/types';
import { SmartImage } from '@/components/storefront/smart-image';
import { formatCompact } from '@/lib/format';
import { cn } from '@/lib/cn';

const GRADUATION_LINK = `/browse?tag=${encodeURIComponent('毕业季')}`;

export function HomeHero({ home }: { home: HomeResponse }) {
  const navigate = useNavigate();
  const [keyword, setKeyword] = useState('');

  const stats = [
    { value: formatCompact(home.stats?.activeListings), unit: '件', label: '在售好物' },
    { value: formatCompact(home.stats?.completedOrders), unit: '单', label: '已完成流转' },
    { value: formatCompact(home.stats?.students), unit: '位', label: '认证同学' },
    { value: formatCompact(home.stats?.campuses), unit: '个', label: '覆盖校区' },
  ];

  function handleSearch(e: FormEvent) {
    e.preventDefault();
    const q = keyword.trim();
    navigate(q ? `/browse?q=${encodeURIComponent(q)}` : '/browse');
  }

  const graduationCount = home.graduation?.length ?? 0;
  const activeCount = home.stats?.activeListings ?? 0;
  const floatText = graduationCount > 0 ? `${graduationCount} 件毕业季好物` : `${formatCompact(activeCount)} 件好物在等新主人`;

  return (
    <section
      className="relative mt-5 overflow-hidden rounded-[28px] border border-line/80 bg-[#f8f2e7] shadow-[0_34px_80px_-60px_rgba(62,39,23,.6)] sm:rounded-[34px]"
      aria-label="拾集 RUC · 校园闲置流转"
    >
      {/* warm paper decorations */}
      <div aria-hidden className="pointer-events-none absolute inset-0 overflow-hidden">
        <div className="absolute -left-28 -top-24 h-[460px] w-[460px] rounded-full bg-[radial-gradient(circle,rgba(155,28,44,0.10),transparent_66%)]" />
        <div className="absolute -bottom-32 -right-16 h-[460px] w-[460px] rounded-full bg-[radial-gradient(circle,rgba(174,133,71,0.22),transparent_66%)]" />
        <div
          className="absolute inset-0 opacity-[0.5]"
          style={{
            backgroundImage: 'radial-gradient(rgba(82,56,31,0.16) 0.6px, transparent 0.6px)',
            backgroundSize: '18px 18px',
          }}
        />
        <div className="absolute left-[46%] top-8 hidden h-[calc(100%-4rem)] w-px bg-gradient-to-b from-transparent via-line-strong/50 to-transparent lg:block" />
      </div>

      <div className="relative grid grid-cols-1 gap-2 lg:grid-cols-[minmax(0,1.05fr)_minmax(0,0.95fr)] lg:items-stretch lg:gap-8">
        {/* -------------------------------- copy -------------------------------- */}
        <div className="flex min-w-0 flex-col px-6 pb-7 pt-9 sm:px-10 sm:pb-9 sm:pt-12 lg:py-14 lg:pl-14 lg:pr-2">
          <div className="flex flex-wrap items-center gap-x-3 gap-y-2">
            <span className="eyebrow text-[10px] sm:text-[11px]">RUC CAMPUS CIRCULAR MARKET</span>
            <span className="hidden h-3 w-px bg-line-strong sm:block" />
            <span className="rounded-full border border-crimson-100 bg-crimson-50/80 px-2.5 py-1 text-[10px] font-semibold tracking-[0.14em] text-crimson-700">
              校园闲置流转
            </span>
          </div>

          <h1 className="mt-5 font-serif text-[34px] font-bold leading-[1.2] tracking-[-0.02em] text-ink sm:mt-6 sm:text-[48px] lg:text-[54px] xl:text-[60px]">
            让好物，在校园里
            <br />
            <span className="relative inline-block">
              <span className="relative z-10 text-crimson-700">再走一程</span>
              <svg
                aria-hidden
                viewBox="0 0 240 14"
                preserveAspectRatio="none"
                className="absolute -bottom-1 left-0 z-0 h-[10px] w-full text-crimson-400/70 sm:-bottom-1.5 sm:h-[13px]"
              >
                <path d="M3 9.5C44 4 96 2.5 145 5.2c30 1.6 62 3.6 92 1.4" fill="none" stroke="currentColor" strokeWidth="3.4" strokeLinecap="round" />
              </svg>
            </span>
            <span className="text-crimson-600">。</span>
          </h1>

          <p className="mt-5 max-w-[31rem] text-[13.5px] leading-[1.95] text-ink-soft/85 sm:mt-6 sm:text-[15px]">
            从一本写满批注的教材，到一辆陪你穿过明德广场的自行车。
            <br className="hidden sm:block" />
            把用不上的好物，交给下一位刚好需要的同学。
          </p>

          <form
            onSubmit={handleSearch}
            role="search"
            className="mt-7 flex max-w-[530px] items-center gap-1.5 rounded-full border border-line-strong/80 bg-card py-1.5 pl-4 pr-1.5 shadow-[0_18px_36px_-26px_rgba(62,39,23,.55)] transition focus-within:border-crimson-400 focus-within:shadow-[0_20px_40px_-26px_rgba(155,28,44,.35)]"
          >
            <Search size={18} className="shrink-0 text-muted" aria-hidden />
            <input
              value={keyword}
              onChange={(e) => setKeyword(e.target.value)}
              placeholder="搜一搜：教材、耳机、自行车…"
              aria-label="搜索闲置好物"
              className="h-10 min-w-0 flex-1 bg-transparent text-[13px] text-ink outline-none placeholder:text-muted/75 sm:text-sm"
            />
            <button type="submit" className="btn btn-primary h-10 shrink-0 px-4 text-[12.5px] sm:px-5 sm:text-[13px]">
              找好物
              <ArrowRight size={15} />
            </button>
          </form>

          <div className="mt-4 flex flex-wrap items-center gap-x-2 gap-y-1.5 text-[12px]">
            <span className="inline-flex items-center gap-1 text-[11px] text-muted">
              <Flame size={12} className="text-crimson-600" aria-hidden />
              大家在搜
            </span>
            {HERO_SEARCH_TAGS.map((tag) => (
              <Link
                key={tag}
                to={tag === '毕业季' ? GRADUATION_LINK : `/browse?q=${encodeURIComponent(tag)}`}
                className="rounded-full px-2 py-1 text-[11.5px] text-ink-soft underline-offset-4 transition hover:bg-card hover:text-crimson-700 hover:underline"
              >
                {tag}
              </Link>
            ))}
          </div>

          <div className="mt-auto pt-8 sm:pt-10">
            <dl className="grid grid-cols-4 gap-x-2 border-t border-line/80 pt-5 sm:gap-x-4 sm:pt-6">
              {stats.map((item, i) => (
                <div key={item.label} className={cn('min-w-0', i > 0 && 'border-l border-line/70 pl-3 sm:pl-5')}>
                  <dt className="sr-only">{item.label}</dt>
                  <dd>
                    <span className="font-serif text-[22px] font-bold leading-none tracking-tight text-ink tabular-nums sm:text-[28px]">
                      {item.value}
                    </span>
                    <span className="ml-1 text-[10px] text-muted">{item.unit}</span>
                    <span className="mt-1.5 block text-[10.5px] leading-tight text-muted sm:mt-2 sm:text-[11.5px]">{item.label}</span>
                  </dd>
                </div>
              ))}
            </dl>
          </div>
        </div>

        {/* ------------------------------- collage ------------------------------ */}
        <div className="relative min-w-0 px-5 pb-8 sm:px-8 sm:pb-8 lg:py-8 lg:pl-0 lg:pr-10">
          <div className="relative mx-auto h-[352px] w-full max-w-[540px] sm:h-[448px] lg:h-full lg:min-h-[540px] lg:max-w-none">
            {/* decorative rings */}
            <div aria-hidden className="pointer-events-none absolute right-[-9%] top-[8%] hidden h-[320px] w-[320px] rounded-full border border-line-strong/45 lg:block" />
            <div aria-hidden className="pointer-events-none absolute right-[-2%] top-[18%] hidden h-[220px] w-[220px] rounded-full border border-line-strong/40 lg:block" />

            {/* main cover photo */}
            <div className="absolute right-0 top-0 h-[86%] w-[74%] overflow-hidden rounded-[24px] border-[4px] border-[#faf5ec] bg-[#e9e1d4] shadow-[0_30px_60px_-38px_rgba(50,29,14,.7)] sm:top-[4%] sm:h-[82%] sm:w-[76%] sm:rounded-[30px] sm:border-[6px] lg:top-[5%] lg:h-[80%] lg:w-[78%]">
              <SmartImage
                src="/images/editorial/hero-1.jpg"
                alt="校园里的旧书、单车与日常好物"
                loading="eager"
                className="h-full w-full object-cover"
              />
              <div aria-hidden className="pointer-events-none absolute inset-0 bg-gradient-to-t from-[#1c120c]/95 via-[#1c120c]/45 to-[#1c120c]/5" />
              <div className="absolute inset-x-0 bottom-0 flex justify-end p-4 sm:p-5 lg:p-6">
                <div className="w-fit max-w-[76%] text-left sm:max-w-[64%]">
                  <div className="flex items-center gap-1.5 text-[8px] font-semibold uppercase tracking-[0.12em] text-cream/65 sm:text-[9px] sm:tracking-[0.22em]">
                    <span className="h-1 w-1 rounded-full bg-[#e7c38b]" />
                    本期封面 · CAMPUS EDIT
                  </div>
                  <p className="mt-1.5 font-serif text-[17px] font-bold leading-snug text-cream drop-shadow-[0_1px_6px_rgba(0,0,0,.45)] sm:text-[21px]">毕业季，轻装告别</p>
                  <Link
                    to={GRADUATION_LINK}
                    className="mt-2 inline-flex items-center gap-1 text-[10.5px] font-medium text-cream/90 underline-offset-4 transition hover:text-cream hover:underline sm:text-[11px]"
                  >
                    去看看毕业季好物 <ArrowRight size={12} />
                  </Link>
                </div>
              </div>
            </div>

            {/* secondary photo */}
            <div className="absolute bottom-[1%] left-0 w-[36%] -rotate-[4deg] overflow-hidden rounded-[17px] border-[3px] border-[#faf5ec] bg-card shadow-[0_22px_40px_-28px_rgba(50,29,14,.65)] sm:bottom-[2%] sm:w-[38%] sm:rounded-[22px] sm:border-[5px] lg:bottom-[2%] lg:left-[1%] lg:w-[37%]">
              <SmartImage
                src="/images/editorial/hero-2.jpg"
                alt="校园日常好物一角"
                className="aspect-[4/5] w-full object-cover"
              />
              <div className="flex items-center justify-between gap-2 px-2.5 py-2 sm:px-3 sm:py-2.5">
                <span className="text-[9.5px] font-semibold tracking-wide text-ink-soft sm:text-[10px]">校园日常</span>
                <span className="hidden text-[8px] tracking-[0.14em] text-muted sm:inline sm:text-[9px]">DAILY FINDS</span>
              </div>
            </div>

            {/* tertiary photo (sm+) */}
            <div className="absolute left-[6%] top-[1%] hidden w-[30%] rotate-[5deg] overflow-hidden rounded-[16px] border-[4px] border-[#faf5ec] bg-card shadow-[0_18px_34px_-24px_rgba(50,29,14,.6)] sm:block lg:left-[7%] lg:top-[2%] lg:w-[29%]">
              <SmartImage
                src="/images/editorial/hero-3.jpg"
                alt="校园毕业季市集小景"
                className="aspect-[4/3] w-full object-cover"
              />
            </div>

            {/* rotated seal */}
            <div className="absolute right-0 top-[1%] z-20 grid h-[76px] w-[76px] -rotate-[9deg] place-items-center rounded-full border-2 border-crimson-600/55 bg-[#fbf5ea]/95 text-crimson-700 shadow-[0_14px_30px_-18px_rgba(80,20,20,.65)] backdrop-blur-sm sm:h-[92px] sm:w-[92px] lg:right-[2%] lg:top-[3%]">
              <div className="flex flex-col items-center gap-[2px] leading-none">
                <span className="text-[6.5px] font-semibold tracking-[0.2em] text-crimson-600/70 sm:text-[8px]">RUC · 拾集</span>
                <span className="font-serif text-[13px] font-bold tracking-[0.12em] sm:text-[16px]">实事求是</span>
                <span className="font-serif text-[13px] font-bold tracking-[0.12em] sm:text-[16px]">物尽其用</span>
                <span className="mt-[2px] text-[5.5px] tracking-[0.18em] text-crimson-600/60 sm:text-[7px]">SINCE 2025</span>
              </div>
            </div>

            {/* floating chip */}
            <div className="absolute left-0 top-[6%] z-20 flex max-w-[184px] items-center gap-2.5 rounded-2xl border border-line/80 bg-card/95 px-3 py-2 shadow-[0_20px_40px_-26px_rgba(50,29,14,.7)] backdrop-blur-sm sm:bottom-[2%] sm:left-auto sm:right-0 sm:top-auto sm:max-w-[214px] sm:px-3.5 sm:py-2.5 lg:bottom-[4%]">
              <span className="grid h-8 w-8 shrink-0 place-items-center rounded-xl bg-crimson-600 text-cream sm:h-9 sm:w-9">
                <Sparkles size={15} aria-hidden />
              </span>
              <div className="min-w-0">
                <p className="text-[9px] font-semibold tracking-[0.12em] text-muted sm:text-[10px]">正在流转</p>
                <p className="mt-0.5 truncate font-serif text-[12px] font-bold text-ink sm:text-[13px]">{floatText}</p>
              </div>
            </div>

          </div>
        </div>
      </div>
    </section>
  );
}
