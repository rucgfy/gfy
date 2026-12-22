import { useCallback, useEffect, useRef, useState, type FormEvent } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import {
  ArrowDownUp,
  ArrowRight,
  ChevronDown,
  ChevronRight,
  CircleAlert,
  GraduationCap,
  RefreshCw,
  RotateCcw,
  Search,
  SearchX,
  ShieldCheck,
  SlidersHorizontal,
  Sparkles,
  X,
} from 'lucide-react';
import { CAMPUSES, CONDITIONS, GRADUATION_TAG, SORT_OPTIONS, TRADE_METHOD_LABELS } from '@shared/constants';
import type { Listing, ListingListResponse, MetaResponse } from '@shared/types';
import { Button, Modal } from '@/components/ui';
import { ListingCard, ListingCardSkeleton } from '@/components/ListingCard';
import { api, errorMessage } from '@/lib/api';
import { cn } from '@/lib/cn';
import { formatPoints, truncate } from '@/lib/format';
import { FALLBACK_CATEGORIES, resolveCategoryIcon } from '@/components/storefront/catalog';
import { SmartImage } from '@/components/storefront/smart-image';
import { Pagination } from '@/components/storefront/pagination';
import { BrowseFilterPanel, type BrowseFilterValues } from '@/components/storefront/browse-filter-panel';
import { useDocumentTitle } from '@/components/storefront/use-document-title';

const PAGE_SIZE = 12;

type FilterKey = 'q' | 'tag' | 'category' | 'campus' | 'condition' | 'tradeMethod' | 'price';

interface ActiveChip {
  key: FilterKey;
  label: string;
}

export default function BrowsePage() {
  const [searchParams, setSearchParams] = useSearchParams();
  const [meta, setMeta] = useState<MetaResponse | null>(null);
  const [items, setItems] = useState<Listing[]>([]);
  const [total, setTotal] = useState(0);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [reloadKey, setReloadKey] = useState(0);
  const [filterOpen, setFilterOpen] = useState(false);
  const [searchText, setSearchText] = useState(searchParams.get('q') ?? '');

  const q = (searchParams.get('q') ?? '').trim();
  const category = searchParams.get('category') ?? '';
  const campus = searchParams.get('campus') ?? '';
  const condition = searchParams.get('condition') ?? '';
  const tradeMethod = searchParams.get('tradeMethod') ?? '';
  const minPoints = searchParams.get('minPoints') ?? '';
  const maxPoints = searchParams.get('maxPoints') ?? '';
  const tag = searchParams.get('tag') ?? '';
  const rawSort = searchParams.get('sort') ?? 'latest';
  const sort = SORT_OPTIONS.some((option) => option.value === rawSort) ? rawSort : 'latest';
  const page = Math.max(1, Number.parseInt(searchParams.get('page') ?? '1', 10) || 1);
  const queryKey = searchParams.toString();
  const isGraduation = tag === GRADUATION_TAG;

  useDocumentTitle(isGraduation ? '毕业季 · 轻装告别' : q ? `搜索「${q}」` : '逛闲置');

  const categories = meta?.categories?.length ? meta.categories : FALLBACK_CATEGORIES;
  const campuses = meta?.campuses?.length ? meta.campuses : [...CAMPUSES];
  const conditions = meta?.conditions?.length ? meta.conditions : [...CONDITIONS];
  const tradeMethodLabels: Record<string, string> = meta?.tradeMethodLabels ?? TRADE_METHOD_LABELS;
  const sortOptions = meta?.sortOptions?.length ? meta.sortOptions : SORT_OPTIONS.map((option) => ({ ...option }));

  const updateParams = useCallback(
    (patch: Record<string, string | null | undefined>, options?: { resetPage?: boolean; replace?: boolean }) => {
      setSearchParams(
        (prev) => {
          const next = new URLSearchParams(prev);
          Object.entries(patch).forEach(([key, value]) => {
            if (value === null || value === undefined || value === '') next.delete(key);
            else next.set(key, value);
          });
          if (options?.resetPage) next.delete('page');
          return next;
        },
        { replace: options?.replace },
      );
    },
    [setSearchParams],
  );

  /* meta is best-effort: shared constants + fallback categories keep the page usable. */
  useEffect(() => {
    let alive = true;
    api<MetaResponse>('/meta')
      .then((res) => {
        if (alive) setMeta(res);
      })
      .catch(() => undefined);
    return () => {
      alive = false;
    };
  }, []);

  useEffect(() => {
    setSearchText(q);
  }, [q]);

  const prevTagRef = useRef(tag);
  useEffect(() => {
    if (prevTagRef.current !== tag) {
      prevTagRef.current = tag;
      window.scrollTo({ top: 0, behavior: 'smooth' });
    }
  }, [tag]);

  useEffect(() => {
    let alive = true;
    const controller = new AbortController();
    setLoading(true);
    setError('');

    api<ListingListResponse>('/listings', {
      query: {
        q: q || undefined,
        category: category || undefined,
        campus: campus || undefined,
        condition: condition || undefined,
        tradeMethod: tradeMethod || undefined,
        minPoints: minPoints || undefined,
        maxPoints: maxPoints || undefined,
        tag: tag || undefined,
        sort: sort !== 'latest' ? sort : undefined,
        page,
        pageSize: PAGE_SIZE,
      },
      signal: controller.signal,
    })
      .then((res) => {
        if (!alive) return;
        const list = res.items ?? [];
        const count = res.total ?? 0;
        setItems(list);
        setTotal(count);
        const size = res.pageSize || PAGE_SIZE;
        const lastPage = Math.max(1, Math.ceil(count / size));
        if (count > 0 && page > lastPage) {
          updateParams({ page: lastPage > 1 ? String(lastPage) : null }, { replace: true });
        }
      })
      .catch((err) => {
        if (!alive) return;
        setError(errorMessage(err));
      })
      .finally(() => {
        if (alive) setLoading(false);
      });

    return () => {
      alive = false;
      controller.abort();
    };
  }, [queryKey, reloadKey, updateParams, page, q, category, campus, condition, tradeMethod, minPoints, maxPoints, tag, sort]);

  const activeCategory = categories.find((cat) => cat.slug === category);
  const filterValues: BrowseFilterValues = { campus, condition, tradeMethod, minPoints, maxPoints };
  const filterCount = [campus, condition, tradeMethod, minPoints || maxPoints].filter(Boolean).length;

  const activeChips: ActiveChip[] = [];
  if (q) activeChips.push({ key: 'q', label: `关键词「${truncate(q, 18)}」` });
  if (tag) activeChips.push({ key: 'tag', label: `专题 · ${tag}` });
  if (category) activeChips.push({ key: 'category', label: `分类 · ${activeCategory?.name ?? category}` });
  if (campus) activeChips.push({ key: 'campus', label: `校区 · ${campus}` });
  if (condition) activeChips.push({ key: 'condition', label: `成色 · ${condition}` });
  if (tradeMethod) {
    activeChips.push({ key: 'tradeMethod', label: `交易方式 · ${tradeMethodLabels[tradeMethod] ?? tradeMethod}` });
  }
  if (minPoints || maxPoints) {
    const minLabel = minPoints ? formatPoints(Number(minPoints)) : '';
    const maxLabel = maxPoints ? formatPoints(Number(maxPoints)) : '';
    const priceLabel = minLabel && maxLabel ? `${minLabel} – ${maxLabel}` : minLabel ? `≥ ${minLabel}` : `≤ ${maxLabel}`;
    activeChips.push({ key: 'price', label: `积分 ${priceLabel}` });
  }

  function removeActiveFilter(key: FilterKey) {
    if (key === 'price') {
      updateParams({ minPoints: null, maxPoints: null }, { resetPage: true });
      return;
    }
    if (key === 'q') {
      setSearchText('');
      updateParams({ q: null }, { resetPage: true });
      return;
    }
    updateParams({ [key]: null }, { resetPage: true });
  }

  function resetAll() {
    setSearchText('');
    updateParams(
      {
        q: null,
        tag: null,
        category: null,
        campus: null,
        condition: null,
        tradeMethod: null,
        minPoints: null,
        maxPoints: null,
      },
      { resetPage: true },
    );
  }

  function handleFilterChange(patch: Partial<BrowseFilterValues>) {
    updateParams({ ...patch }, { resetPage: true });
  }

  function handleSearchSubmit(e: FormEvent) {
    e.preventDefault();
    const next = searchText.trim();
    if (next === q) {
      if (page > 1) updateParams({}, { resetPage: true });
      return;
    }
    updateParams({ q: next || null }, { resetPage: true });
  }

  function handleSortChange(value: string) {
    updateParams({ sort: value === 'latest' ? null : value }, { resetPage: true });
  }

  function handleFavorite(id: number, next: { isFavorite: boolean; favoriteCount: number }) {
    setItems((prev) => prev.map((item) => (item.id === id ? { ...item, ...next } : item)));
  }

  const totalPages = Math.max(1, Math.ceil(total / PAGE_SIZE));

  function goToPage(next: number) {
    const target = Math.min(Math.max(1, next), totalPages);
    if (target === page) return;
    updateParams({ page: target <= 1 ? null : String(target) });
    window.requestAnimationFrame(() => {
      document.getElementById('browse-results')?.scrollIntoView({ behavior: 'smooth', block: 'start' });
    });
  }

  const emptyTitle = q
    ? `没有找到「${truncate(q, 16)}」相关的好物`
    : isGraduation
      ? '毕业季的好物暂时被带走了'
      : '这些条件下，暂时没有合适的好物';
  const emptyDescription = q
    ? '换个关键词试试，或者放宽一点筛选条件。也可以去求购墙发一条求购，让好物来找你。'
    : isGraduation
      ? '毕业季专题暂时没有在售好物了。去全部闲置里看看，也许还有别的惊喜。'
      : '把条件放宽一点，或者清除筛选重新看看。也可以去求购墙发个求购，让好物主动来找你。';

  return (
    <div className="pb-12 pt-5 sm:pb-16 sm:pt-7">
      <div className="shell">
        {/* breadcrumb */}
        <nav aria-label="面包屑" className="flex items-center gap-1.5 text-[11.5px] text-muted">
          <Link to="/" className="rounded transition hover:text-crimson-700">
            首页
          </Link>
          <ChevronRight size={12} className="text-line-strong" aria-hidden />
          {isGraduation ? (
            <>
              <Link to="/browse" className="rounded transition hover:text-crimson-700">
                逛闲置
              </Link>
              <ChevronRight size={12} className="text-line-strong" aria-hidden />
              <span className="text-ink-soft">毕业季专题</span>
            </>
          ) : (
            <span className="text-ink-soft">逛闲置</span>
          )}
        </nav>

        {/* header */}
        {isGraduation ? (
          <header className="relative mt-5 overflow-hidden rounded-[28px] border border-[#31251d] bg-[#221a15] text-cream shadow-[0_34px_70px_-48px_rgba(34,28,23,.9)] sm:rounded-[32px]">
            <SmartImage
              src="/images/editorial/campus-1.jpg"
              alt="人大校园毕业季"
              loading="eager"
              className="absolute inset-0 h-full w-full object-cover opacity-40"
            />
            <div aria-hidden className="absolute inset-0 bg-gradient-to-r from-[#1a120d]/95 via-[#1a120d]/80 to-[#1a120d]/35" />
            <div aria-hidden className="absolute inset-0 bg-[radial-gradient(620px_300px_at_92%_10%,rgba(155,28,44,.45),transparent_70%)]" />
            <div className="relative px-5 py-8 sm:px-10 sm:py-11 lg:px-14 lg:py-12">
              <div className="flex flex-wrap items-center gap-x-3 gap-y-2 text-[10px] font-semibold uppercase tracking-[0.2em] text-cream/55">
                <span>GRADUATION · 毕业季专题</span>
                <span className="hidden h-3 w-px bg-cream/20 sm:block" aria-hidden />
                <span className="normal-case tracking-[0.14em] text-[#e9c48e]">轻装告别</span>
              </div>
              <div className="mt-3 flex flex-wrap items-end justify-between gap-6">
                <div>
                  <h1 className="font-serif text-[34px] font-bold leading-[1.18] tracking-tight sm:text-[46px]">
                    毕业季 · <span className="text-[#e9c48e]">轻装告别</span>
                  </h1>
                  <p className="mt-3 max-w-xl text-[12.5px] leading-[1.9] text-cream/70 sm:text-[13.5px]">
                    带不走的，交给下一届。教材、台灯、单车和小家电，带着它们的故事继续留在校园里。
                  </p>
                  <div className="mt-4 flex flex-wrap items-center gap-2 text-[11px] text-cream/60">
                    <span className="inline-flex items-center gap-1.5 rounded-full border border-cream/15 bg-cream/[0.06] px-3 py-1.5">
                      <GraduationCap size={13} aria-hidden /> 毕业季精选
                    </span>
                    <span className="inline-flex items-center gap-1.5 rounded-full border border-cream/15 bg-cream/[0.06] px-3 py-1.5">
                      <Sparkles size={13} aria-hidden /> {loading ? '正在整理…' : `共 ${total} 件在售`}
                    </span>
                  </div>
                </div>
                <div
                  className="hidden rotate-[-5deg] rounded-2xl border-2 border-[#e9c48e]/30 px-4 py-3 text-center text-[#e9c48e]/70 sm:block"
                  aria-hidden
                >
                  <span className="block font-serif text-[20px] font-bold tracking-[0.14em]">实事求是</span>
                  <span className="mt-1 block text-[8px] font-semibold tracking-[0.24em]">GRADUATION · RUC</span>
                </div>
              </div>
            </div>
          </header>
        ) : (
          <header className="relative mt-5 overflow-hidden rounded-[28px] border border-line/80 bg-gradient-to-br from-[#fbf7ef] via-[#f8f2e8] to-[#f1e8da] px-6 py-8 sm:rounded-[32px] sm:px-10 sm:py-11">
            <div aria-hidden className="pointer-events-none absolute inset-0">
              <div className="absolute -right-16 -top-20 h-72 w-72 rounded-full border border-crimson-200/50" />
              <div className="absolute -right-6 -top-10 h-48 w-48 rounded-full border border-crimson-200/40" />
              <div className="absolute -bottom-24 -left-12 h-64 w-64 rounded-full bg-[radial-gradient(circle,rgba(174,133,71,.18),transparent_68%)]" />
              <div
                className="absolute inset-0 opacity-40"
                style={{
                  backgroundImage: 'radial-gradient(rgba(82,56,31,.16) .6px, transparent .6px)',
                  backgroundSize: '18px 18px',
                }}
              />
            </div>
            <div className="relative flex flex-wrap items-end justify-between gap-6">
              <div className="min-w-0">
                <div className="eyebrow">BROWSE · 逛闲置</div>
                <h1 className="mt-3 font-serif text-[36px] font-bold leading-[1.15] tracking-tight text-ink sm:text-[46px]">
                  逛闲置<span className="text-crimson-600">。</span>
                </h1>
                <p className="mt-3 max-w-xl text-[13px] leading-[1.85] text-ink-soft/80">
                  从书本到单车，从宿舍到操场——把刚好需要的那件好物带回去。
                </p>
              </div>
              <div className="text-left sm:text-right">
                <p className="font-serif text-[36px] font-bold leading-none text-crimson-700 tabular-nums sm:text-[44px]">
                  {loading ? '—' : total}
                </p>
                <p className="mt-2 text-[11px] tracking-wide text-muted">件好物正在等待新主人</p>
              </div>
            </div>
          </header>
        )}

        {/* search / sort / category chips */}
        <div className="mt-6">
          <div className="flex flex-col gap-3 lg:flex-row lg:items-center">
            <form
              onSubmit={handleSearchSubmit}
              role="search"
              className="flex min-w-0 flex-1 items-center gap-2 rounded-full border border-line bg-card py-1.5 pl-4 pr-1.5 shadow-[0_14px_30px_-26px_rgba(62,39,23,.5)] transition focus-within:border-crimson-400"
            >
              <Search size={17} className="shrink-0 text-muted" aria-hidden />
              <input
                value={searchText}
                onChange={(e) => setSearchText(e.target.value)}
                placeholder="搜一搜标题、描述或标签，例如「考研英语」「台灯」"
                aria-label="搜索好物"
                className="h-10 min-w-0 flex-1 bg-transparent text-[13px] text-ink outline-none placeholder:text-muted/70"
              />
              {searchText ? (
                <button
                  type="button"
                  onClick={() => {
                    setSearchText('');
                    if (q) updateParams({ q: null }, { resetPage: true });
                  }}
                  aria-label="清空搜索词"
                  className="grid h-8 w-8 shrink-0 place-items-center rounded-full text-muted transition hover:bg-ink/5 hover:text-ink"
                >
                  <X size={15} />
                </button>
              ) : null}
              <button type="submit" className="btn btn-dark h-10 shrink-0 px-4 text-[12.5px] sm:px-5">
                搜索
              </button>
            </form>

            <div className="flex items-center gap-2">
              <div className="flex flex-1 lg:hidden">
                <button
                  type="button"
                  onClick={() => setFilterOpen(true)}
                  className="btn btn-secondary relative h-10 w-full gap-2"
                >
                  <SlidersHorizontal size={15} />
                  筛选
                  {filterCount > 0 ? (
                    <span className="grid h-5 min-w-5 place-items-center rounded-full bg-crimson-600 px-1 text-[10px] font-bold leading-none text-white">
                      {filterCount}
                    </span>
                  ) : null}
                </button>
              </div>
              <div className="relative flex h-10 shrink-0 items-center gap-2 rounded-full border border-line bg-card pl-3.5 pr-2">
                <ArrowDownUp size={14} className="text-muted" aria-hidden />
                <label htmlFor="browse-sort" className="sr-only">
                  排序方式
                </label>
                <select
                  id="browse-sort"
                  value={sort}
                  onChange={(e) => handleSortChange(e.target.value)}
                  className="h-9 cursor-pointer appearance-none bg-transparent pl-0 pr-6 text-[12.5px] font-medium text-ink-soft outline-none"
                >
                  {sortOptions.map((option) => (
                    <option key={option.value} value={option.value}>
                      {option.label}
                    </option>
                  ))}
                </select>
                <ChevronDown size={13} className="pointer-events-none absolute right-3 text-muted" aria-hidden />
              </div>
            </div>
          </div>

          <div className="no-scrollbar -mx-5 mt-4 flex items-center gap-2 overflow-x-auto px-5 pb-1 sm:mx-0 sm:flex-wrap sm:px-0">
            <button
              type="button"
              aria-pressed={!category}
              onClick={() => updateParams({ category: null }, { resetPage: true })}
              className={cn('chip h-9 shrink-0 px-3.5', !category && 'chip-active')}
            >
              全部分类
            </button>
            {categories.map((cat) => {
              const Icon = resolveCategoryIcon(cat.icon, cat.slug);
              const active = category === cat.slug;
              return (
                <button
                  key={cat.id}
                  type="button"
                  aria-pressed={active}
                  onClick={() => updateParams({ category: active ? null : cat.slug }, { resetPage: true })}
                  className={cn('chip h-9 shrink-0 gap-1.5 px-3.5', active && 'chip-active')}
                >
                  <Icon size={13} strokeWidth={1.8} aria-hidden />
                  {cat.name}
                  {typeof cat.listingCount === 'number' ? (
                    <span className={cn('text-[10px] tabular-nums', active ? 'text-cream/55' : 'text-muted/70')}>
                      {cat.listingCount}
                    </span>
                  ) : null}
                </button>
              );
            })}
          </div>

          {activeChips.length > 0 ? (
            <div className="mt-3.5 flex flex-wrap items-center gap-2">
              <span className="text-[11px] text-muted">已选条件</span>
              {activeChips.map((chip) => (
                <button
                  key={chip.key}
                  type="button"
                  onClick={() => removeActiveFilter(chip.key)}
                  aria-label={`移除筛选条件：${chip.label}`}
                  className="inline-flex h-8 items-center gap-1.5 rounded-full border border-crimson-100 bg-crimson-50/80 pl-3 pr-2 text-[11.5px] font-medium text-crimson-800 transition hover:border-crimson-200 hover:bg-crimson-100"
                >
                  {chip.label}
                  <X size={12} aria-hidden />
                </button>
              ))}
              <button
                type="button"
                onClick={resetAll}
                className="ml-1 text-[11.5px] font-medium text-muted underline-offset-4 transition hover:text-crimson-700 hover:underline"
              >
                清除全部
              </button>
            </div>
          ) : null}
        </div>

        {/* results */}
        <div id="browse-results" className="mt-7 scroll-mt-24 lg:mt-9">
          <div className="grid grid-cols-1 gap-8 lg:grid-cols-[248px_minmax(0,1fr)] lg:gap-9 xl:gap-10">
            <aside className="hidden lg:block">
              <div className="sticky top-[88px] max-h-[calc(100dvh-112px)] overflow-y-auto pb-4 pr-0.5">
                <BrowseFilterPanel
                  campuses={campuses}
                  conditions={conditions}
                  tradeMethodLabels={tradeMethodLabels}
                  values={filterValues}
                  activeCount={filterCount}
                  onChange={handleFilterChange}
                  onReset={() =>
                    updateParams(
                      { campus: null, condition: null, tradeMethod: null, minPoints: null, maxPoints: null },
                      { resetPage: true },
                    )
                  }
                />
              </div>
            </aside>

            <div className="min-w-0">
              <div className="mb-4 flex flex-wrap items-center justify-between gap-2">
                <p className="text-[12px] text-muted">
                  {loading ? (
                    '正在整理好物…'
                  ) : error ? (
                    '加载遇到一点问题'
                  ) : (
                    <>
                      共 <span className="font-serif text-[16px] font-bold text-ink tabular-nums">{total}</span> 件好物
                      {activeChips.length > 0 ? <span className="text-muted/80"> · 已按 {activeChips.length} 个条件筛选</span> : null}
                    </>
                  )}
                </p>
                <span className="hidden items-center gap-1.5 text-[11px] text-muted sm:inline-flex">
                  <ShieldCheck size={12} className="text-sage" aria-hidden /> 均为审核通过的在售好物
                </span>
              </div>

              {loading ? (
                <div className="grid grid-cols-2 gap-x-4 gap-y-8 sm:gap-x-5 sm:gap-y-10 md:grid-cols-3">
                  {Array.from({ length: 9 }).map((_, i) => (
                    <ListingCardSkeleton key={i} />
                  ))}
                </div>
              ) : error ? (
                <div className="flex flex-col items-center justify-center rounded-[26px] border border-dashed border-line-strong bg-cream/45 px-6 py-14 text-center sm:py-16">
                  <div className="mb-4 grid h-16 w-16 place-items-center rounded-[22px] bg-crimson-50 text-crimson-700">
                    <CircleAlert size={26} strokeWidth={1.7} aria-hidden />
                  </div>
                  <h3 className="font-serif text-[21px] font-bold text-ink">好物暂时没有加载出来</h3>
                  <p className="mt-2 max-w-md text-[13px] leading-relaxed text-muted">{error || '网络好像开了个小差，请稍后再试。'}</p>
                  <Button className="mt-5" onClick={() => setReloadKey((k) => k + 1)} icon={<RefreshCw size={14} />}>
                    重新加载
                  </Button>
                </div>
              ) : items.length === 0 ? (
                <div className="flex flex-col items-center justify-center rounded-[26px] border border-dashed border-line-strong bg-cream/45 px-6 py-14 text-center sm:py-16">
                  <div className="mb-4 grid h-16 w-16 place-items-center rounded-[22px] bg-card text-crimson-600 shadow-[0_14px_30px_-22px_rgba(62,39,23,.55)]">
                    <SearchX size={26} strokeWidth={1.7} aria-hidden />
                  </div>
                  <p className="font-serif text-[10.5px] font-semibold tracking-[0.22em] text-muted">NOTHING FOUND YET</p>
                  <h3 className="mt-2 max-w-full break-words font-serif text-[21px] font-bold text-ink sm:text-[24px]">{emptyTitle}</h3>
                  <p className="mt-2.5 max-w-md text-[13px] leading-relaxed text-muted">{emptyDescription}</p>
                  <div className="mt-6 flex flex-wrap items-center justify-center gap-2.5">
                    <Button variant="secondary" onClick={resetAll} icon={<RotateCcw size={14} />}>
                      清空筛选条件
                    </Button>
                    <Link to="/wanted" className="btn btn-primary">
                      去求购墙发个求购 <ArrowRight size={14} />
                    </Link>
                  </div>
                  {isGraduation ? (
                    <Link to="/browse" className="link-underline mt-4 text-[12px] text-ink-soft">
                      看看全部在售好物
                    </Link>
                  ) : null}
                </div>
              ) : (
                <div className="grid grid-cols-2 gap-x-4 gap-y-8 sm:gap-x-5 sm:gap-y-10 md:grid-cols-3">
                  {items.map((item, i) => (
                    <div key={item.id} className={cn('animate-rise', `stagger-${Math.min((i % 4) + 1, 5)}`)}>
                      <ListingCard
                        listing={item}
                        priority={i < 3}
                        onFavoriteChange={(next) => handleFavorite(item.id, next)}
                      />
                    </div>
                  ))}
                </div>
              )}

              {!loading && !error && items.length > 0 ? (
                <Pagination page={page} totalPages={totalPages} onChange={goToPage} />
              ) : null}
            </div>
          </div>
        </div>
      </div>

      {/* mobile filter sheet */}
      <Modal
        open={filterOpen}
        onClose={() => setFilterOpen(false)}
        title="筛选好物"
        description="按校区、成色、交易方式和积分区间，找到更合适的那一件。"
        size="md"
        footer={
          <>
            <Button
              variant="ghost"
              onClick={() =>
                updateParams(
                  { campus: null, condition: null, tradeMethod: null, minPoints: null, maxPoints: null },
                  { resetPage: true },
                )
              }
              disabled={filterCount === 0}
              icon={<RotateCcw size={14} />}
            >
              重置筛选
            </Button>
            <Button onClick={() => setFilterOpen(false)}>
              {loading ? '查看好物' : `查看 ${total} 件好物`}
            </Button>
          </>
        }
      >
        <BrowseFilterPanel
          bare
          campuses={campuses}
          conditions={conditions}
          tradeMethodLabels={tradeMethodLabels}
          values={filterValues}
          activeCount={filterCount}
          onChange={handleFilterChange}
          onReset={() =>
            updateParams(
              { campus: null, condition: null, tradeMethod: null, minPoints: null, maxPoints: null },
              { resetPage: true },
            )
          }
        />
      </Modal>
    </div>
  );
}
