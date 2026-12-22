import { useEffect, useId, useMemo, useRef, useState } from 'react';
import { BarChart3 } from 'lucide-react';
import type { AdminStats } from '@shared/types';
import { cn } from '@/lib/cn';
import { formatNumber } from '@/lib/format';
import { QuietEmpty } from './AdminKit';

type TrendDatum = AdminStats['trend'][number];

interface SeriesDef {
  key: 'listings' | 'orders' | 'completed';
  label: string;
  shortLabel: string;
  color: string;
  areaOpacity: number;
}

const SERIES: SeriesDef[] = [
  { key: 'listings', label: '新发布商品', shortLabel: '发布', color: '#ae8547', areaOpacity: 0.07 },
  { key: 'orders', label: '新订单', shortLabel: '订单', color: '#9b1c2c', areaOpacity: 0.1 },
  { key: 'completed', label: '完成订单', shortLabel: '完成', color: '#4e6a55', areaOpacity: 0.07 },
];

function useElementWidth<T extends HTMLElement>(initial = 720) {
  const ref = useRef<T | null>(null);
  const [width, setWidth] = useState(initial);

  useEffect(() => {
    const element = ref.current;
    if (!element) return;
    const update = () => {
      const next = Math.round(element.getBoundingClientRect().width);
      if (next > 0) setWidth(Math.max(260, next));
    };
    update();
    if (typeof ResizeObserver === 'undefined') {
      window.addEventListener('resize', update);
      return () => window.removeEventListener('resize', update);
    }
    const observer = new ResizeObserver(update);
    observer.observe(element);
    return () => observer.disconnect();
  }, []);

  return [ref, width] as const;
}

function computeScale(maxValue: number): { step: number; max: number } {
  const raw = Math.max(maxValue, 1) / 4;
  const magnitude = Math.pow(10, Math.floor(Math.log10(raw)));
  const normalized = raw / magnitude;
  const nice = normalized <= 1 ? 1 : normalized <= 2 ? 2 : normalized <= 5 ? 5 : 10;
  const step = Math.max(1, Math.round(nice * magnitude));
  return { step, max: step * 4 };
}

/* -------------------------------------------------------------------------- */
/* 7-day trend line chart                                                     */
/* -------------------------------------------------------------------------- */

export function TrendChart({ data }: { data: TrendDatum[] }) {
  const [wrapRef, width] = useElementWidth<HTMLDivElement>(760);
  const [active, setActive] = useState<number | null>(null);
  const rawId = useId();
  const gradientId = `trend-${rawId.replace(/[^a-zA-Z0-9]/g, '')}`;

  const totals = useMemo(
    () =>
      SERIES.map((series) => ({
        ...series,
        total: data.reduce((sum, row) => sum + Number(row[series.key] ?? 0), 0),
      })),
    [data],
  );

  if (data.length === 0) {
    return (
      <QuietEmpty
        icon={<BarChart3 size={18} />}
        title="暂无趋势数据"
        description="近 7 日还没有流转记录，有新订单后这里会自动更新。"
      />
    );
  }

  const height = 256;
  const pad = { top: 18, right: 14, bottom: 32, left: 36 };
  const plotW = Math.max(120, width - pad.left - pad.right);
  const plotH = height - pad.top - pad.bottom;
  const count = data.length;

  const maxValue = Math.max(
    1,
    ...data.flatMap((row) => SERIES.map((series) => Number(row[series.key] ?? 0))),
  );
  const { step, max } = computeScale(maxValue);
  const ticks = [0, 1, 2, 3, 4].map((index) => index * step);

  const x = (index: number) => pad.left + ((index + 0.5) * plotW) / count;
  const y = (value: number) => pad.top + plotH - (Math.min(value, max) / max) * plotH;

  const linePath = (key: SeriesDef['key']) =>
    data
      .map((row, index) => `${index === 0 ? 'M' : 'L'} ${x(index).toFixed(1)} ${y(Number(row[key] ?? 0)).toFixed(1)}`)
      .join(' ');

  const areaPath = (key: SeriesDef['key']) =>
    `${linePath(key)} L ${x(count - 1).toFixed(1)} ${y(0).toFixed(1)} L ${x(0).toFixed(1)} ${y(0).toFixed(1)} Z`;

  const allZero = totals.every((series) => series.total === 0);
  const activeRow = active !== null ? data[active] : null;
  const tooltipLeft = active !== null ? Math.min(Math.max(x(active), 84), Math.max(84, width - 84)) : 0;

  return (
    <div>
      {/* Legend + 7-day totals */}
      <div className="mb-3 flex flex-wrap items-center gap-x-5 gap-y-2">
        {totals.map((series) => (
          <div key={series.key} className="flex items-center gap-2">
            <span
              className="inline-block h-[3px] w-5 rounded-full"
              style={{ backgroundColor: series.color }}
              aria-hidden
            />
            <span className="text-[12px] font-medium text-ink-soft">{series.label}</span>
            <span className="text-[10.5px] tabular-nums text-muted">
              7 日合计 <span className="font-semibold text-ink">{formatNumber(series.total)}</span>
            </span>
          </div>
        ))}
        <span className="ml-auto hidden text-[10.5px] text-muted lg:inline">悬停查看每日明细</span>
      </div>

      <div ref={wrapRef} className="relative w-full select-none">
        <svg
          width={width}
          height={height}
          viewBox={`0 0 ${width} ${height}`}
          className="block max-w-full"
          role="img"
          aria-label="近 7 日新发布商品、新订单与完成订单趋势图"
        >
          <defs>
            {SERIES.map((series) => (
              <linearGradient
                key={series.key}
                id={`${gradientId}-${series.key}`}
                x1="0"
                y1="0"
                x2="0"
                y2="1"
              >
                <stop offset="0%" stopColor={series.color} stopOpacity={series.areaOpacity * 2.4} />
                <stop offset="100%" stopColor={series.color} stopOpacity="0" />
              </linearGradient>
            ))}
          </defs>

          {/* Grid + Y labels */}
          {ticks.map((tick) => (
            <g key={tick}>
              <line
                x1={pad.left}
                x2={width - pad.right}
                y1={y(tick)}
                y2={y(tick)}
                stroke="#e7dfd2"
                strokeWidth={1}
                strokeDasharray={tick === 0 ? undefined : '3 5'}
              />
              <text
                x={pad.left - 9}
                y={y(tick) + 3.5}
                textAnchor="end"
                fontSize={10}
                fill="#897d6e"
                style={{ fontVariantNumeric: 'tabular-nums' }}
              >
                {formatNumber(tick)}
              </text>
            </g>
          ))}

          {/* Soft area fills */}
          {SERIES.map((series) => (
            <path
              key={`area-${series.key}`}
              d={areaPath(series.key)}
              fill={`url(#${gradientId}-${series.key})`}
              stroke="none"
            />
          ))}

          {/* Active day guide */}
          {active !== null ? (
            <line
              x1={x(active)}
              x2={x(active)}
              y1={pad.top - 4}
              y2={pad.top + plotH}
              stroke="#51473d"
              strokeOpacity={0.28}
              strokeWidth={1}
              strokeDasharray="3 4"
            />
          ) : null}

          {/* Lines */}
          {SERIES.map((series) => (
            <path
              key={`line-${series.key}`}
              d={linePath(series.key)}
              fill="none"
              stroke={series.color}
              strokeWidth={2.1}
              strokeLinecap="round"
              strokeLinejoin="round"
            />
          ))}

          {/* Points */}
          {SERIES.map((series) =>
            data.map((row, index) => {
              const value = Number(row[series.key] ?? 0);
              const highlighted = active === index;
              return (
                <circle
                  key={`dot-${series.key}-${row.date}-${index}`}
                  cx={x(index)}
                  cy={y(value)}
                  r={highlighted ? 4.8 : 3}
                  fill={highlighted ? series.color : '#fffdf8'}
                  stroke={series.color}
                  strokeWidth={highlighted ? 2 : 1.8}
                  pointerEvents="none"
                />
              );
            }),
          )}

          {/* X labels */}
          {data.map((row, index) => (
            <text
              key={`x-${row.date}-${index}`}
              x={x(index)}
              y={height - 9}
              textAnchor="middle"
              fontSize={10.5}
              fill={active === index ? '#221c17' : '#897d6e'}
              fontWeight={active === index ? 600 : 400}
              style={{ fontVariantNumeric: 'tabular-nums' }}
            >
              {row.date}
            </text>
          ))}

          {/* Hover columns (drawn last so they capture pointer input) */}
          {data.map((row, index) => (
            <rect
              key={`hit-${row.date}-${index}`}
              x={pad.left + (index * plotW) / count}
              y={pad.top - 6}
              width={plotW / count}
              height={plotH + 26}
              fill="transparent"
              onMouseEnter={() => setActive(index)}
              onMouseLeave={() => setActive((current) => (current === index ? null : current))}
              onPointerDown={() => setActive(index)}
            />
          ))}
        </svg>

        {active !== null && activeRow ? (
          <div
            className="pointer-events-none absolute top-0 z-10 min-w-[148px] -translate-x-1/2 rounded-2xl border border-cream/10 bg-[#221a15] px-3.5 py-3 text-cream shadow-[0_18px_40px_-18px_rgba(23,15,10,.75)]"
            style={{ left: tooltipLeft }}
            role="status"
          >
            <div className="mb-1.5 text-[10px] font-semibold uppercase tracking-[0.16em] text-cream/50">
              {activeRow.date}
            </div>
            <div className="space-y-1.5">
              {SERIES.map((series) => (
                <div key={series.key} className="flex items-center justify-between gap-5 text-[11.5px]">
                  <span className="flex items-center gap-1.5 text-cream/70">
                    <span
                      className="inline-block h-1.5 w-1.5 rounded-full"
                      style={{ backgroundColor: series.color }}
                      aria-hidden
                    />
                    {series.shortLabel}
                  </span>
                  <span className="font-semibold tabular-nums text-cream">
                    {formatNumber(Number(activeRow[series.key] ?? 0))}
                  </span>
                </div>
              ))}
            </div>
          </div>
        ) : null}

        {allZero ? (
          <div className="pointer-events-none absolute inset-x-0 top-[42%] flex justify-center">
            <span className="rounded-full border border-line bg-card/90 px-3 py-1.5 text-[11px] text-muted">
              近 7 日暂无流转记录
            </span>
          </div>
        ) : null}
      </div>

      {/* Accessible data table for assistive tech */}
      <table className="sr-only">
        <caption>近 7 日流转趋势：新发布商品、新订单与完成订单</caption>
        <thead>
          <tr>
            <th scope="col">日期</th>
            {SERIES.map((series) => (
              <th key={series.key} scope="col">
                {series.label}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {data.map((row, index) => (
            <tr key={`${row.date}-${index}`}>
              <th scope="row">{row.date}</th>
              {SERIES.map((series) => (
                <td key={series.key}>{Number(row[series.key] ?? 0)}</td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

/* -------------------------------------------------------------------------- */
/* Horizontal distribution bars                                               */
/* -------------------------------------------------------------------------- */

const BAR_COLORS = [
  '#9b1c2c',
  '#ae8547',
  '#4e6a55',
  '#4b6879',
  '#9f5c27',
  '#7a5068',
  '#556b8c',
  '#8b3a4a',
];

export function DistributionBars({
  items,
  unit = '件',
  emptyTitle = '暂无在售数据',
  emptyDescription = '当前还没有在售商品可以统计。',
}: {
  items: { name: string; count: number }[];
  unit?: string;
  emptyTitle?: string;
  emptyDescription?: string;
}) {
  const total = items.reduce((sum, item) => sum + item.count, 0);
  if (items.length === 0 || total <= 0) {
    return (
      <QuietEmpty
        icon={<BarChart3 size={18} />}
        title={emptyTitle}
        description={emptyDescription}
      />
    );
  }
  const maxCount = Math.max(1, ...items.map((item) => item.count));

  return (
    <div className="space-y-[15px]">
      {items.map((item, index) => {
        const share = Math.round((item.count / total) * 100);
        const widthPct = item.count > 0 ? Math.max(4, Math.round((item.count / maxCount) * 100)) : 0;
        const color = BAR_COLORS[index % BAR_COLORS.length];
        return (
          <div key={`${item.name}-${index}`} className="group">
            <div className="mb-1.5 flex items-baseline justify-between gap-3">
              <div className="flex min-w-0 items-center gap-2.5">
                <span className="w-4 shrink-0 text-[9.5px] font-semibold tabular-nums text-muted/80">
                  {String(index + 1).padStart(2, '0')}
                </span>
                <span className="truncate text-[12.5px] font-medium text-ink-soft">{item.name}</span>
              </div>
              <div className="shrink-0 text-[11px] tabular-nums text-muted">
                <span className="font-serif text-[15px] font-bold text-ink">{formatNumber(item.count)}</span>{' '}
                {unit}
                <span className="ml-2 text-[10px]">占 {share}%</span>
              </div>
            </div>
            <div className="ml-[26px] h-[7px] overflow-hidden rounded-full bg-[#f0ebe2]">
              <div
                className={cn(
                  'h-full rounded-full transition-[width] duration-700 ease-out',
                  item.count === 0 && 'opacity-40',
                )}
                style={{
                  width: `${widthPct}%`,
                  background: `linear-gradient(90deg, ${color}, ${color}b3)`,
                }}
              />
            </div>
          </div>
        );
      })}
    </div>
  );
}
