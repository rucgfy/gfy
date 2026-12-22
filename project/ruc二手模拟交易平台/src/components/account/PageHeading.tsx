import type { ReactNode } from 'react';

export interface MePageHeadingProps {
  eyebrow: string;
  title: ReactNode;
  description?: ReactNode;
  /** Small chips next to the title, e.g. a count. */
  meta?: ReactNode;
  /** Primary / secondary action buttons on the right. */
  action?: ReactNode;
}

/** Consistent heading block for the sub-pages inside the personal centre. */
export function MePageHeading({ eyebrow, title, description, meta, action }: MePageHeadingProps) {
  return (
    <div className="flex flex-wrap items-end justify-between gap-x-4 gap-y-3">
      <div className="min-w-0">
        <p className="eyebrow text-[10.5px]">{eyebrow}</p>
        <div className="mt-2 flex flex-wrap items-center gap-x-3 gap-y-1.5">
          <h2 className="font-serif text-[26px] font-bold leading-tight tracking-tight text-ink sm:text-[30px]">
            {title}
          </h2>
          {meta ? <div className="flex flex-wrap items-center gap-2">{meta}</div> : null}
        </div>
        {description ? (
          <p className="mt-2 max-w-2xl text-[12.5px] leading-relaxed text-ink-soft/80 sm:text-[13px]">
            {description}
          </p>
        ) : null}
      </div>
      {action ? <div className="flex shrink-0 flex-wrap items-center gap-2">{action}</div> : null}
    </div>
  );
}
