import { Link } from 'react-router-dom';
import { ArrowRight, Check, Images, Lightbulb } from 'lucide-react';
import type { MeUser } from '@shared/types';
import { Avatar, Points, VerifiedMark } from '@/components/ui';
import { fallbackToPlaceholder } from './utils';
import { cn } from '@/lib/cn';

export interface ListingPreviewData {
  title: string;
  description: string;
  categoryName: string;
  condition: string;
  pricePoints: string;
  originalPrice: string;
  negotiable: boolean;
  campus: string;
  tradeMethodLabel: string;
  tags: string[];
  images: string[];
}

const TIPS = [
  '首图选光线充足、背景干净的实拍图，封面会决定第一眼。',
  '描述里写清成色、使用痕迹、配件和瑕疵，能少很多来回沟通。',
  '积分定价可参考原价与成色，适当留出小刀空间会更好成交。',
  '面交建议约在图书馆、教学楼大厅等校园公共区域。',
  '提交或修改后需管理员审核，审核通过后才会公开展示。',
];

function parsePrice(raw: string, min: number, max: number): number | null {
  if (raw.trim() === '') return null;
  const value = Number(raw);
  if (!Number.isInteger(value) || value < min || value > max) return null;
  return value;
}

/**
 * Right-hand live preview: a buyer-facing facsimile of the listing card,
 * kept intentionally close to `ListingCard` so what you fill in is what you get.
 */
export function PublishPreview({ data, user }: { data: ListingPreviewData; user: MeUser }) {
  const price = parsePrice(data.pricePoints, 1, 99999);
  const originalPrice = parsePrice(data.originalPrice, 1, 9999999);
  const hasTitle = data.title.trim().length > 0;
  const hasDescription = data.description.trim().length > 0;

  return (
    <div className="space-y-4">
      <div className="flex items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <span className="eyebrow no-rule text-[10px]">LIVE PREVIEW</span>
          <span className="relative flex h-2 w-2" aria-hidden>
            <span className="absolute inline-flex h-full w-full animate-ping rounded-full bg-sage opacity-50" />
            <span className="relative inline-flex h-2 w-2 rounded-full bg-sage" />
          </span>
        </div>
        <span className="text-[10.5px] text-muted">买家视角 · 实时预览</span>
      </div>

      <article className="overflow-hidden rounded-[24px] border border-line bg-card shadow-[0_28px_50px_-36px_rgba(62,39,23,.55)]">
        <div className="relative aspect-[4/3] overflow-hidden bg-[#e9e1d4]">
          <img
            src={data.images[0] || '/images/placeholder.svg'}
            alt={data.title.trim() || '商品预览图'}
            onError={fallbackToPlaceholder}
            className="h-full w-full object-cover"
          />
          <span className="pointer-events-none absolute inset-0 bg-gradient-to-t from-[#20140e]/25 via-transparent to-transparent" />

          {data.condition ? (
            <span className="absolute left-3 top-3 inline-flex items-center rounded-full border border-white/55 bg-cream/90 px-2.5 py-1 text-[11px] font-semibold leading-none text-ink shadow-sm backdrop-blur-sm">
              {data.condition}
            </span>
          ) : null}

          {data.negotiable ? (
            <span className="absolute bottom-3 right-3 rounded-full border border-white/25 bg-[#241a14]/55 px-2 py-1 text-[10px] font-medium text-cream backdrop-blur-sm">
              可小刀
            </span>
          ) : null}

          {data.images.length > 1 ? (
            <span className="absolute bottom-3 left-3 inline-flex items-center gap-1 rounded-full border border-white/25 bg-[#241a14]/55 px-2 py-1 text-[10px] font-medium text-cream backdrop-blur-sm">
              <Images size={11} aria-hidden /> {data.images.length} 张
            </span>
          ) : null}

          {data.images.length === 0 ? (
            <span className="absolute left-1/2 top-1/2 -translate-x-1/2 -translate-y-1/2 whitespace-nowrap rounded-full border border-line bg-cream/92 px-3 py-1.5 text-[10.5px] font-medium text-muted shadow-sm backdrop-blur-sm">
              首图会显示在这里
            </span>
          ) : null}
        </div>

        <div className="p-4 sm:p-5">
          <div className="flex items-center gap-1.5 text-[10.5px] leading-none text-muted">
            <span className="font-semibold tracking-wide text-crimson-700/85">
              {data.categoryName || '商品分类'}
            </span>
            <span className="h-2.5 w-px bg-line-strong" />
            <span>{data.campus || '所在校区'}</span>
          </div>

          <h3
            className={cn(
              'clamp-2 mt-2 font-serif text-[18px] font-bold leading-[1.5] tracking-[0.005em]',
              hasTitle ? 'text-ink' : 'text-muted/60',
            )}
          >
            {data.title.trim() || '给这件好物起个名字'}
          </h3>

          <p
            className={cn(
              'clamp-3 mt-2 text-[11.5px] leading-[1.8]',
              hasDescription ? 'text-ink-soft/75' : 'text-muted/65',
            )}
          >
            {data.description.trim() ||
              '写几句介绍，让下一位同学更了解它：成色、使用痕迹、配件与交接方式。'}
          </p>

          {data.tags.length > 0 ? (
            <div className="mt-2.5 flex flex-wrap items-center gap-1.5">
              {data.tags.slice(0, 4).map((tag) => (
                <span
                  key={tag}
                  className="rounded-full border border-line bg-cream/70 px-2 py-0.5 text-[10px] text-ink-soft"
                >
                  #{tag}
                </span>
              ))}
              {data.tags.length > 4 ? (
                <span className="text-[10px] text-muted">+{data.tags.length - 4}</span>
              ) : null}
            </div>
          ) : null}

          <div className="mt-3 flex flex-wrap items-end justify-between gap-2">
            {price !== null ? (
              <Points value={price} originalPrice={originalPrice} size="md" />
            ) : (
              <span className="text-[12px] text-muted">价格待定</span>
            )}
            <span className="text-[10.5px] text-muted">{data.tradeMethodLabel || '交易方式待选'}</span>
          </div>

          <div className="mt-3 flex items-center gap-2 border-t border-line/70 pt-3">
            <Avatar user={user} size={24} />
            <span className="truncate text-[11px] font-medium text-ink-soft">{user.nickname}</span>
            {user.verified ? <VerifiedMark className="shrink-0 scale-90" /> : null}
            <span className="ml-auto shrink-0 text-[10px] text-muted">发布后展示</span>
          </div>
        </div>
      </article>

      <p className="text-center text-[10.5px] leading-relaxed text-muted/80">
        实际展示以审核通过后的商品详情页为准
      </p>

      <section className="rounded-[22px] border border-line bg-cream/55 p-4 sm:p-5">
        <div className="flex items-center gap-2 text-[12px] font-semibold text-ink">
          <span className="grid h-7 w-7 place-items-center rounded-[10px] border border-line/70 bg-card text-gold">
            <Lightbulb size={14} aria-hidden />
          </span>
          发布小贴士
        </div>
        <ul className="mt-3 space-y-2.5">
          {TIPS.map((tip) => (
            <li key={tip} className="flex gap-2 text-[11.5px] leading-[1.75] text-ink-soft/80">
              <Check size={13} className="mt-0.5 shrink-0 text-sage" aria-hidden />
              <span>{tip}</span>
            </li>
          ))}
        </ul>
        <Link
          to="/rules#prohibited"
          className="mt-3 inline-flex min-h-8 items-center gap-1 text-[11.5px] font-semibold text-crimson-700 hover:underline"
          style={{ color: '#7e1523' }}
        >
          查看发布规范与禁售清单 <ArrowRight size={12} aria-hidden />
        </Link>
      </section>
    </div>
  );
}
