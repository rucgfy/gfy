import { ChevronLeft, ChevronRight } from 'lucide-react';
import { cn } from '@/lib/cn';

export function Pagination({
  page,
  totalPages,
  onChange,
  className,
}: {
  page: number;
  totalPages: number;
  onChange: (next: number) => void;
  className?: string;
}) {
  if (totalPages <= 1) return null;

  const items: Array<number | 'gap'> = [];
  for (let i = 1; i <= totalPages; i += 1) {
    if (i === 1 || i === totalPages || Math.abs(i - page) <= 1) items.push(i);
    else if (items[items.length - 1] !== 'gap') items.push('gap');
  }

  const baseBtn =
    'inline-flex h-10 min-w-10 items-center justify-center gap-1 rounded-full border px-3 text-[12.5px] font-medium transition-colors disabled:pointer-events-none disabled:opacity-35';

  return (
    <nav aria-label="分页导航" className={cn('mt-10 flex flex-wrap items-center justify-center gap-1.5 sm:gap-2', className)}>
      <button
        type="button"
        onClick={() => onChange(page - 1)}
        disabled={page <= 1}
        aria-label="上一页"
        className={cn(baseBtn, 'border-line bg-card text-ink-soft hover:border-line-strong hover:text-ink')}
      >
        <ChevronLeft size={15} />
        <span className="hidden sm:inline">上一页</span>
      </button>

      {items.map((item, i) =>
        item === 'gap' ? (
          <span key={`gap-${i}`} className="px-1 text-[12px] tracking-widest text-muted" aria-hidden>
            ···
          </span>
        ) : (
          <button
            key={item}
            type="button"
            onClick={() => onChange(item)}
            aria-label={`第 ${item} 页`}
            aria-current={item === page ? 'page' : undefined}
            className={cn(
              baseBtn,
              'min-w-10 px-0 tabular-nums',
              item === page
                ? 'border-ink bg-ink text-cream shadow-[0_10px_20px_-14px_rgba(34,28,23,.9)]'
                : 'border-line bg-card text-ink-soft hover:border-line-strong hover:text-ink',
            )}
          >
            {item}
          </button>
        ),
      )}

      <button
        type="button"
        onClick={() => onChange(page + 1)}
        disabled={page >= totalPages}
        aria-label="下一页"
        className={cn(baseBtn, 'border-line bg-card text-ink-soft hover:border-line-strong hover:text-ink')}
      >
        <span className="hidden sm:inline">下一页</span>
        <ChevronRight size={15} />
      </button>
    </nav>
  );
}
