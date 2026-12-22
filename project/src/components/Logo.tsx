import { cn } from '@/lib/cn';

export function Logo({
  tone = 'ink',
  className,
  hideSub = false,
}: {
  tone?: 'ink' | 'light';
  className?: string;
  hideSub?: boolean;
}) {
  return (
    <span className={cn('inline-flex items-center gap-3', className)} aria-label="拾集 RUC">
      <span className="brand-seal" aria-hidden>
        拾
      </span>
      <span className="flex flex-col leading-none">
        <span className="flex items-baseline gap-1.5">
          <span className={cn('font-serif text-[23px] font-bold tracking-[0.03em]', tone === 'light' ? 'text-cream' : 'text-ink')}>
            拾集
          </span>
          <span
            className={cn(
              'text-[9px] font-bold uppercase tracking-[0.24em]',
              tone === 'light' ? 'text-cream/55' : 'text-crimson-600',
            )}
          >
            RUC
          </span>
        </span>
        {!hideSub ? (
          <>
            <span className={cn('mt-[7px] h-px w-full', tone === 'light' ? 'bg-cream/18' : 'bg-line-strong')} />
            <span
              className={cn(
                'mt-1.5 text-[7.5px] font-semibold uppercase tracking-[0.22em]',
                tone === 'light' ? 'text-cream/45' : 'text-muted',
              )}
            >
              Campus Circular Market
            </span>
          </>
        ) : null}
      </span>
    </span>
  );
}
