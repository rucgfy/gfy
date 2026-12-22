import { useCallback, useEffect, useState } from 'react';
import { ChevronLeft, ChevronRight, Sparkles, ZoomIn } from 'lucide-react';
import { Modal } from '@/components/ui';
import { cn } from '@/lib/cn';
import { SmartImage } from './smart-image';

const FALLBACK = '/images/placeholder.svg';

export function ListingGallery({
  images,
  title,
  condition,
}: {
  images: string[];
  title: string;
  condition?: string;
}) {
  const imgs = images && images.length ? images : [FALLBACK];
  const count = imgs.length;
  const [index, setIndex] = useState(0);
  const [lightbox, setLightbox] = useState(false);
  const safeIndex = Math.min(index, count - 1);

  const go = useCallback(
    (delta: number) => {
      setIndex((current) => (current + delta + count) % count);
    },
    [count],
  );

  useEffect(() => {
    if (index >= count) setIndex(0);
  }, [index, count]);

  useEffect(() => {
    if (!lightbox) return;
    function onKey(e: KeyboardEvent) {
      if (e.key === 'ArrowLeft') {
        e.preventDefault();
        go(-1);
      } else if (e.key === 'ArrowRight') {
        e.preventDefault();
        go(1);
      }
    }
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [lightbox, go]);

  return (
    <>
      <div className="relative">
        <div className="group relative overflow-hidden rounded-[24px] border border-line/70 bg-[#e9e1d4] shadow-[0_28px_60px_-44px_rgba(58,36,20,.6)] sm:rounded-[30px]">
          <button
            type="button"
            onClick={() => setLightbox(true)}
            aria-label={`放大查看图片：${title}（第 ${safeIndex + 1} / ${count} 张）`}
            className="block w-full cursor-zoom-in"
          >
            <div className="relative aspect-[4/3] w-full overflow-hidden">
              <SmartImage
                key={imgs[safeIndex]}
                src={imgs[safeIndex]}
                alt={`${title} 图片 ${safeIndex + 1}`}
                loading="eager"
                className="h-full w-full object-cover transition-transform duration-700 ease-out group-hover:scale-[1.025]"
              />
              <span
                aria-hidden
                className="pointer-events-none absolute inset-0 bg-gradient-to-t from-[#1b120d]/25 via-transparent to-transparent"
              />
            </div>
          </button>

          {condition ? (
            <span className="pointer-events-none absolute left-3.5 top-3.5 inline-flex items-center gap-1.5 rounded-full border border-white/55 bg-cream/90 px-2.5 py-1.5 text-[10.5px] font-semibold leading-none text-ink shadow-sm backdrop-blur-sm sm:left-4 sm:top-4 sm:px-3 sm:text-[11px]">
              <Sparkles size={12} className="text-crimson-600" aria-hidden />
              {condition}
            </span>
          ) : null}

          {count > 1 ? (
            <>
              <span className="pointer-events-none absolute right-3.5 top-3.5 rounded-full bg-ink/60 px-2.5 py-1.5 text-[10.5px] font-medium leading-none text-cream tabular-nums backdrop-blur-sm sm:right-4 sm:top-4 sm:text-[11px]">
                {safeIndex + 1} / {count}
              </span>
              <button
                type="button"
                onClick={() => go(-1)}
                aria-label="上一张图片"
                className="absolute left-2.5 top-1/2 grid h-9 w-9 -translate-y-1/2 place-items-center rounded-full border border-white/40 bg-cream/85 text-ink shadow-[0_8px_18px_-10px_rgba(40,25,15,.6)] backdrop-blur-sm transition hover:bg-white sm:left-3.5 sm:h-10 sm:w-10"
              >
                <ChevronLeft size={18} />
              </button>
              <button
                type="button"
                onClick={() => go(1)}
                aria-label="下一张图片"
                className="absolute right-2.5 top-1/2 grid h-9 w-9 -translate-y-1/2 place-items-center rounded-full border border-white/40 bg-cream/85 text-ink shadow-[0_8px_18px_-10px_rgba(40,25,15,.6)] backdrop-blur-sm transition hover:bg-white sm:right-3.5 sm:h-10 sm:w-10"
              >
                <ChevronRight size={18} />
              </button>
            </>
          ) : null}

          <span className="pointer-events-none absolute bottom-3.5 right-3.5 hidden items-center gap-1.5 rounded-full bg-cream/85 px-2.5 py-1.5 text-[10.5px] font-medium leading-none text-ink-soft backdrop-blur-sm sm:inline-flex">
            <ZoomIn size={12} aria-hidden /> 点击放大
          </span>
        </div>

        {count > 1 ? (
          <div className="no-scrollbar mt-3 flex items-center gap-2.5 overflow-x-auto pb-1">
            {imgs.map((src, i) => (
              <button
                key={`${src}-${i}`}
                type="button"
                onClick={() => setIndex(i)}
                aria-label={`查看第 ${i + 1} 张图片`}
                aria-current={i === safeIndex}
                className={cn(
                  'relative h-[64px] w-[84px] shrink-0 overflow-hidden rounded-[14px] border-2 bg-[#e9e1d4] transition-all sm:h-[76px] sm:w-[100px] sm:rounded-[16px]',
                  i === safeIndex
                    ? 'border-crimson-600 shadow-[0_10px_22px_-14px_rgba(126,21,35,.7)]'
                    : 'border-transparent opacity-55 hover:opacity-95',
                )}
              >
                <SmartImage src={src} alt={`${title} 缩略图 ${i + 1}`} className="h-full w-full object-cover" />
              </button>
            ))}
            <span className="shrink-0 pl-1 text-[11px] text-muted">{count} 张实拍</span>
          </div>
        ) : null}
      </div>

      <Modal
        open={lightbox}
        onClose={() => setLightbox(false)}
        size="xl"
        title={title}
        description={`图片 ${safeIndex + 1} / ${count}${count > 1 ? ' · 点击两侧按钮或使用 ← → 方向键切换' : ''}`}
      >
        <div className="relative overflow-hidden rounded-[20px] bg-[#1a130f]">
          <div className="flex min-h-[240px] items-center justify-center sm:min-h-[320px]">
            <SmartImage
              key={`lightbox-${imgs[safeIndex]}`}
              src={imgs[safeIndex]}
              alt={`${title} 大图 ${safeIndex + 1}`}
              className="mx-auto max-h-[58vh] w-auto max-w-full object-contain"
            />
          </div>
          {count > 1 ? (
            <>
              <button
                type="button"
                onClick={() => go(-1)}
                aria-label="上一张图片"
                className="absolute left-3 top-1/2 grid h-10 w-10 -translate-y-1/2 place-items-center rounded-full border border-white/25 bg-ink/60 text-cream backdrop-blur-sm transition hover:bg-ink/85"
              >
                <ChevronLeft size={20} />
              </button>
              <button
                type="button"
                onClick={() => go(1)}
                aria-label="下一张图片"
                className="absolute right-3 top-1/2 grid h-10 w-10 -translate-y-1/2 place-items-center rounded-full border border-white/25 bg-ink/60 text-cream backdrop-blur-sm transition hover:bg-ink/85"
              >
                <ChevronRight size={20} />
              </button>
              <span className="pointer-events-none absolute bottom-3 left-1/2 -translate-x-1/2 rounded-full bg-ink/65 px-3 py-1 text-[11px] font-medium text-cream tabular-nums backdrop-blur-sm">
                {safeIndex + 1} / {count}
              </span>
            </>
          ) : null}
        </div>
        {count > 1 ? (
          <div className="no-scrollbar mt-4 flex justify-center gap-2 overflow-x-auto pb-1">
            {imgs.map((src, i) => (
              <button
                key={`lightbox-thumb-${src}-${i}`}
                type="button"
                onClick={() => setIndex(i)}
                aria-label={`查看第 ${i + 1} 张图片`}
                aria-current={i === safeIndex}
                className={cn(
                  'h-14 w-[72px] shrink-0 overflow-hidden rounded-[12px] border-2 bg-[#e9e1d4] transition-all',
                  i === safeIndex ? 'border-crimson-600 opacity-100' : 'border-transparent opacity-55 hover:opacity-90',
                )}
              >
                <SmartImage src={src} alt={`${title} 缩略图 ${i + 1}`} className="h-full w-full object-cover" />
              </button>
            ))}
          </div>
        ) : null}
      </Modal>
    </>
  );
}
