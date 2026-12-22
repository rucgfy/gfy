import { useEffect, useState, type FormEvent, type ReactNode } from 'react';
import { Check, RotateCcw, ShieldCheck, SlidersHorizontal } from 'lucide-react';
import { cn } from '@/lib/cn';

export interface BrowseFilterValues {
  campus: string;
  condition: string;
  tradeMethod: string;
  minPoints: string;
  maxPoints: string;
}

interface BrowseFilterPanelProps {
  campuses: string[];
  conditions: string[];
  tradeMethodLabels: Record<string, string>;
  values: BrowseFilterValues;
  activeCount: number;
  onChange: (patch: Partial<BrowseFilterValues>) => void;
  onReset: () => void;
  bare?: boolean;
  className?: string;
}

const PRICE_PRESETS = [
  { label: '0 – 50', min: '0', max: '50' },
  { label: '50 – 200', min: '50', max: '200' },
  { label: '200 – 500', min: '200', max: '500' },
  { label: '500 以上', min: '500', max: '' },
] as const;

function FilterChip({
  active,
  onClick,
  children,
}: {
  active: boolean;
  onClick: () => void;
  children: ReactNode;
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      aria-pressed={active}
      className={cn(
        'inline-flex h-8 items-center gap-1 rounded-full border px-3 text-[11.5px] font-medium transition-all',
        active
          ? 'border-ink bg-ink text-cream shadow-[0_8px_16px_-12px_rgba(34,28,23,.9)]'
          : 'border-line bg-cream/40 text-ink-soft hover:border-line-strong hover:bg-card hover:text-ink',
      )}
    >
      {active ? <Check size={11} strokeWidth={2.6} aria-hidden /> : null}
      {children}
    </button>
  );
}

function FilterGroup({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div>
      <h3 className="mb-2.5 flex items-center gap-1.5 text-[11px] font-semibold tracking-[0.12em] text-muted">
        <span className="h-2.5 w-[2px] rounded-full bg-crimson-500/70" aria-hidden />
        {label}
      </h3>
      <div className="flex flex-wrap gap-1.5">{children}</div>
    </div>
  );
}

export function BrowseFilterPanel({
  campuses,
  conditions,
  tradeMethodLabels,
  values,
  activeCount,
  onChange,
  onReset,
  bare = false,
  className,
}: BrowseFilterPanelProps) {
  const [minInput, setMinInput] = useState(values.minPoints);
  const [maxInput, setMaxInput] = useState(values.maxPoints);
  const [priceError, setPriceError] = useState('');

  useEffect(() => {
    setMinInput(values.minPoints);
    setMaxInput(values.maxPoints);
    setPriceError('');
  }, [values.minPoints, values.maxPoints]);

  function applyPrice(rawMin: string, rawMax: string) {
    const min = rawMin.trim();
    const max = rawMax.trim();
    if (min !== '' && !/^\d+$/.test(min)) {
      setPriceError('最低积分请填写不小于 0 的整数');
      return;
    }
    if (max !== '' && !/^\d+$/.test(max)) {
      setPriceError('最高积分请填写不小于 0 的整数');
      return;
    }
    if (min !== '' && max !== '' && Number(min) > Number(max)) {
      setPriceError('最低积分不能高于最高积分');
      return;
    }
    setPriceError('');
    onChange({ minPoints: min, maxPoints: max });
  }

  function handlePriceSubmit(e: FormEvent) {
    e.preventDefault();
    applyPrice(minInput, maxInput);
  }

  const tradeOptions = Object.entries(tradeMethodLabels);

  return (
    <div className={cn(!bare && 'rounded-[24px] border border-line/80 bg-card/95 p-5 shadow-[0_22px_44px_-38px_rgba(62,39,23,.5)]', className)}>
      <div className="flex items-center justify-between gap-2">
        <h2 className="inline-flex items-center gap-2 font-serif text-[16px] font-bold text-ink">
          <SlidersHorizontal size={15} className="text-crimson-700" aria-hidden />
          筛选条件
        </h2>
        {activeCount > 0 ? (
          <button
            type="button"
            onClick={onReset}
            className="inline-flex items-center gap-1 rounded-full px-2 py-1 text-[11.5px] font-medium text-crimson-700 transition hover:bg-crimson-50"
          >
            <RotateCcw size={11} aria-hidden /> 重置
          </button>
        ) : null}
      </div>

      <div className="mt-5 space-y-5">
        <FilterGroup label="校区">
          <FilterChip active={!values.campus} onClick={() => onChange({ campus: '' })}>
            不限校区
          </FilterChip>
          {campuses.map((item) => (
            <FilterChip
              key={item}
              active={values.campus === item}
              onClick={() => onChange({ campus: values.campus === item ? '' : item })}
            >
              {item.replace('校区', '')}
            </FilterChip>
          ))}
        </FilterGroup>

        <FilterGroup label="成色">
          <FilterChip active={!values.condition} onClick={() => onChange({ condition: '' })}>
            不限
          </FilterChip>
          {conditions.map((item) => (
            <FilterChip
              key={item}
              active={values.condition === item}
              onClick={() => onChange({ condition: values.condition === item ? '' : item })}
            >
              {item}
            </FilterChip>
          ))}
        </FilterGroup>

        <FilterGroup label="交易方式">
          <FilterChip active={!values.tradeMethod} onClick={() => onChange({ tradeMethod: '' })}>
            不限
          </FilterChip>
          {tradeOptions.map(([value, label]) => (
            <FilterChip
              key={value}
              active={values.tradeMethod === value}
              onClick={() => onChange({ tradeMethod: values.tradeMethod === value ? '' : value })}
            >
              {label}
            </FilterChip>
          ))}
        </FilterGroup>

        <div>
          <h3 className="mb-2.5 flex items-center gap-1.5 text-[11px] font-semibold tracking-[0.12em] text-muted">
            <span className="h-2.5 w-[2px] rounded-full bg-crimson-500/70" aria-hidden />
            积分区间
          </h3>
          <form onSubmit={handlePriceSubmit} noValidate>
            <div className="flex items-center gap-1.5">
              <input
                value={minInput}
                onChange={(e) => {
                  setMinInput(e.target.value.replace(/[^\d]/g, '').slice(0, 5));
                  if (priceError) setPriceError('');
                }}
                inputMode="numeric"
                placeholder="最低"
                aria-label="最低积分"
                className="input input-sm w-full min-w-0 px-2 text-center tabular-nums"
              />
              <span className="shrink-0 text-muted" aria-hidden>
                –
              </span>
              <input
                value={maxInput}
                onChange={(e) => {
                  setMaxInput(e.target.value.replace(/[^\d]/g, '').slice(0, 5));
                  if (priceError) setPriceError('');
                }}
                inputMode="numeric"
                placeholder="最高"
                aria-label="最高积分"
                className="input input-sm w-full min-w-0 px-2 text-center tabular-nums"
              />
            </div>
            {priceError ? (
              <p className="field-error" role="alert">
                {priceError}
              </p>
            ) : null}
            <div className="mt-2.5 flex flex-wrap gap-1.5">
              {PRICE_PRESETS.map((preset) => {
                const active = values.minPoints === preset.min && values.maxPoints === preset.max;
                return (
                  <button
                    key={preset.label}
                    type="button"
                    onClick={() => {
                      setMinInput(preset.min);
                      setMaxInput(preset.max);
                      setPriceError('');
                      onChange({ minPoints: preset.min, maxPoints: preset.max });
                    }}
                    className={cn(
                      'rounded-full border px-2.5 py-1 text-[10.5px] transition-colors',
                      active
                        ? 'border-crimson-300 bg-crimson-50 font-semibold text-crimson-700'
                        : 'border-line text-muted hover:border-line-strong hover:text-ink',
                    )}
                  >
                    {preset.label}
                  </button>
                );
              })}
            </div>
            <button type="submit" className="btn btn-secondary btn-sm mt-3 h-8 w-full gap-1.5 text-[11.5px]">
              应用积分区间
            </button>
          </form>
        </div>
      </div>

      <div className="mt-5 flex items-start gap-2 border-t border-line/70 pt-4 text-[10.5px] leading-relaxed text-muted">
        <ShieldCheck size={14} className="mt-0.5 shrink-0 text-sage" aria-hidden />
        只展示审核通过、正在在售的好物；交易中的商品不会出现在列表里。
      </div>
    </div>
  );
}
