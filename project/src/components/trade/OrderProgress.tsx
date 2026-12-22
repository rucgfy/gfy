import { Check } from 'lucide-react';
import type { OrderDetail } from '@shared/types';
import { cn } from '@/lib/cn';
import { ORDER_STEPS, getOrderProgress } from './order-meta';

/**
 * Four-step rail for the order state machine:
 * 发起订单 → 支付托管 → 交接确认 → 完成结算.
 * Cancelled / refunded orders close before completion and do not render it.
 */
export function OrderProgress({ order, className }: { order: OrderDetail; className?: string }) {
  if (order.status === 'cancelled' || order.status === 'refunded') return null;

  const { done, active, paused } = getOrderProgress(order);

  return (
    <div className={cn('mt-6 border-t border-line/70 pt-5', className)}>
      <ol className="flex items-start" aria-label="订单进度">
        {ORDER_STEPS.map((step, index) => {
          const complete = index < done;
          const current = index === active;
          const Icon = step.icon;
          return (
            <li key={step.label} className="relative flex min-w-0 flex-1 flex-col items-center text-center">
              {index > 0 ? (
                <span
                  aria-hidden
                  className={cn(
                    'absolute right-1/2 top-[17px] h-[2px] w-full -translate-y-1/2 rounded-full transition-colors',
                    index < done ? 'bg-crimson-500/70' : index === done ? 'bg-gradient-to-r from-crimson-500/70 to-line' : 'bg-line',
                  )}
                />
              ) : null}
              <span
                className={cn(
                  'relative z-10 grid h-9 w-9 place-items-center rounded-full border-2 transition-colors',
                  complete
                    ? 'border-crimson-600 bg-crimson-600 text-cream'
                    : current
                      ? paused
                        ? 'border-crimson-400 bg-crimson-50 text-crimson-700'
                        : 'border-crimson-600 bg-card text-crimson-700 shadow-[0_0_0_4px_rgba(155,28,44,.1)]'
                      : 'border-line bg-card text-muted',
                )}
                aria-current={current ? 'step' : undefined}
              >
                {complete ? <Check size={16} strokeWidth={2.4} aria-hidden /> : <Icon size={15} strokeWidth={1.9} aria-hidden />}
              </span>
              <span
                className={cn(
                  'mt-2 text-[11px] font-medium leading-tight sm:text-xs',
                  current ? 'text-crimson-700' : complete ? 'text-ink' : 'text-muted',
                )}
              >
                {step.label}
              </span>
              <span
                className={cn(
                  'mt-0.5 hidden text-[10px] leading-none sm:block',
                  current ? (paused ? 'text-crimson-600/80' : 'text-crimson-600/90') : 'text-transparent',
                )}
                aria-hidden={!current}
              >
                {current ? (paused ? '已暂停' : '进行中') : '·'}
              </span>
            </li>
          );
        })}
      </ol>
    </div>
  );
}
