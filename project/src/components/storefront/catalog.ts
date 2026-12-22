import {
  Bike,
  BookOpen,
  Camera,
  Coffee,
  Dumbbell,
  Gamepad2,
  Gift,
  Headphones,
  Lamp,
  Laptop,
  Music,
  Package,
  Palette,
  Shirt,
  Sparkles,
  Watch,
  type LucideIcon,
} from 'lucide-react';
import type { Category, WantedPost } from '@shared/types';
import { formatPoints } from '@/lib/format';

/** Resolve the lucide icon name stored on a category (CATEGORY_ICONS in shared/constants). */
export const CATEGORY_ICON_COMPONENTS: Record<string, LucideIcon> = {
  BookOpen,
  Laptop,
  Bike,
  Lamp,
  Shirt,
  Dumbbell,
  Music,
  Package,
  Camera,
  Headphones,
  Palette,
  Coffee,
  Gamepad2,
  Gift,
  Watch,
  Sparkles,
};

const SLUG_FALLBACK_ICONS: Record<string, string> = {
  books: 'BookOpen',
  digital: 'Laptop',
  transport: 'Bike',
  dorm: 'Lamp',
  fashion: 'Shirt',
  sports: 'Dumbbell',
  hobbies: 'Music',
  other: 'Package',
};

export function resolveCategoryIcon(icon?: string | null, slug?: string | null): LucideIcon {
  if (icon && CATEGORY_ICON_COMPONENTS[icon]) return CATEGORY_ICON_COMPONENTS[icon];
  const name = (slug && SLUG_FALLBACK_ICONS[slug]) || 'Package';
  return CATEGORY_ICON_COMPONENTS[name] ?? Package;
}

/** Warm, editorial icon-tile tones keyed by category slug. */
export const CATEGORY_ICON_TONES: Record<string, string> = {
  books: 'bg-crimson-50 text-crimson-700',
  digital: 'bg-sky-soft text-sky',
  transport: 'bg-sage-soft text-sage',
  dorm: 'bg-amber-soft text-amber',
  fashion: 'bg-[#f5e8ec] text-[#7d4a5c]',
  sports: 'bg-[#e5f0ec] text-[#356b60]',
  hobbies: 'bg-[#eeeaf4] text-[#655584]',
  other: 'bg-[#f0ebe2] text-ink-soft',
};

export function categoryTone(slug?: string | null): string {
  return (slug && CATEGORY_ICON_TONES[slug]) || 'bg-crimson-50 text-crimson-700';
}

/** Only used when GET /api/meta is temporarily unavailable. */
export const FALLBACK_CATEGORIES: Category[] = [
  { id: 1, slug: 'books', name: '教材书籍', icon: 'BookOpen', description: '教材、考研资料与课外读物' },
  { id: 2, slug: 'digital', name: '数码电子', icon: 'Laptop', description: '耳机、键盘、平板与配件' },
  { id: 3, slug: 'transport', name: '出行工具', icon: 'Bike', description: '自行车、滑板与通勤装备' },
  { id: 4, slug: 'dorm', name: '宿舍日用', icon: 'Lamp', description: '台灯、收纳与小家电' },
  { id: 5, slug: 'fashion', name: '服饰鞋包', icon: 'Shirt', description: '日常穿搭与包袋配饰' },
  { id: 6, slug: 'sports', name: '运动户外', icon: 'Dumbbell', description: '球类、健身与露营装备' },
  { id: 7, slug: 'hobbies', name: '兴趣好物', icon: 'Music', description: '乐器、手作与收藏小物' },
  { id: 8, slug: 'other', name: '其他闲置', icon: 'Package', description: '想不到分类的好物都在这里' },
];

const rangeDash = '–';

/** e.g. "80 – 150 积分" / "120 积分以内" / "80 积分起" / "预算面议" */
export function wantedBudgetLong(post: Pick<WantedPost, 'budgetMin' | 'budgetMax'>): string {
  const min = post.budgetMin;
  const max = post.budgetMax;
  if (min != null && max != null) {
    return min === max ? `${formatPoints(min)} 积分` : `${formatPoints(min)} ${rangeDash} ${formatPoints(max)} 积分`;
  }
  if (min != null) return `${formatPoints(min)} 积分起`;
  if (max != null) return `${formatPoints(max)} 积分以内`;
  return '预算面议';
}

/** Compact variant for small pills on the homepage. */
export function wantedBudgetShort(post: Pick<WantedPost, 'budgetMin' | 'budgetMax'>): string {
  const min = post.budgetMin;
  const max = post.budgetMax;
  if (min != null && max != null) {
    return min === max ? `${formatPoints(min)} 积分` : `${formatPoints(min)}${rangeDash}${formatPoints(max)} 积分`;
  }
  if (min != null) return `${formatPoints(min)} 积分起`;
  if (max != null) return `不超过 ${formatPoints(max)} 积分`;
  return '预算面议';
}
