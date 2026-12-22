import { useEffect, useState } from 'react';
import { Link, useNavigate, useParams } from 'react-router-dom';
import {
  Bike,
  BookOpen,
  ChevronRight,
  CircleAlert,
  Dumbbell,
  Handshake,
  Images,
  Info,
  Lamp,
  Laptop,
  LockKeyhole,
  MapPin,
  Music,
  Package,
  PackageOpen,
  Plus,
  RefreshCw,
  Save,
  Send,
  Shirt,
  Store,
  Truck,
  X,
  type LucideIcon,
} from 'lucide-react';
import { toast } from 'sonner';
import {
  CAMPUSES,
  CATEGORY_ICONS,
  CONDITIONS,
  PICKUP_SPOTS,
  POINT_RULES,
  TRADE_METHOD_LABELS,
} from '@shared/constants';
import type { Campus, Condition, ListingStatus, TradeMethod } from '@shared/constants';
import type { Category, ListingDetail, ListingDetailResponse, ListingPayload, MeUser } from '@shared/types';
import { ImageUploader } from '@/components/account/ImageUploader';
import { PublishPreview, type ListingPreviewData } from '@/components/account/PublishPreview';
import {
  Alert,
  Button,
  EmptyState,
  Field,
  Input,
  ListingStatusBadge,
  Select,
  Skeleton,
  Textarea,
} from '@/components/ui';
import { ApiError, api, errorMessage } from '@/lib/api';
import { useAuth } from '@/lib/auth';
import { cn } from '@/lib/cn';

const EDITABLE_STATUSES: ListingStatus[] = ['draft', 'rejected', 'off_shelf', 'active'];
const MAX_TAGS = 5;
const MAX_TAG_LENGTH = 12;
const PRESET_TAGS = ['毕业季', '高性价比', '可小刀', '急出', '可面交'] as const;
const REQUIRED_TOTAL = 7;

const CATEGORY_ICONS_MAP: Record<string, LucideIcon> = {
  BookOpen,
  Laptop,
  Bike,
  Lamp,
  Shirt,
  Dumbbell,
  Music,
  Package,
};

function categoryIcon(category: Category): LucideIcon {
  const key = category.icon || CATEGORY_ICONS[category.slug] || '';
  return CATEGORY_ICONS_MAP[key] ?? Package;
}

const TRADE_OPTIONS: { value: TradeMethod; icon: LucideIcon }[] = [
  { value: 'meetup', icon: Handshake },
  { value: 'express', icon: Truck },
  { value: 'both', icon: Store },
];

const TRADE_HINTS: Record<TradeMethod, string> = {
  meetup: '约在校园公共区域当面交接；买家出示 6 位交接码，卖家核对后确认交付。',
  express: '由卖家寄出，请在描述中写清快递方式与邮费承担；也可以填写校内快递服务站方便取件。',
  both: '可面交也可快递，和买家在消息里商量后再决定；面交点建议填校园公共区域。',
};

interface PublishFormState {
  title: string;
  description: string;
  categoryId: string;
  condition: Condition | '';
  pricePoints: string;
  originalPrice: string;
  negotiable: boolean;
  campus: Campus | '';
  tradeMethod: TradeMethod;
  pickupLocation: string;
  tags: string[];
  images: string[];
}

type PublishField =
  | 'title'
  | 'description'
  | 'categoryId'
  | 'condition'
  | 'pricePoints'
  | 'originalPrice'
  | 'campus'
  | 'tradeMethod'
  | 'pickupLocation'
  | 'images';

type PublishErrors = Partial<Record<PublishField, string>>;

const FIELD_IDS: Record<PublishField, string> = {
  title: 'publish-title',
  description: 'publish-description',
  categoryId: 'publish-category',
  condition: 'publish-condition',
  pricePoints: 'publish-price',
  originalPrice: 'publish-original-price',
  campus: 'publish-campus',
  tradeMethod: 'publish-trade-method',
  pickupLocation: 'publish-pickup',
  images: 'publish-images',
};

const FIELD_ORDER: PublishField[] = [
  'title',
  'description',
  'categoryId',
  'condition',
  'pricePoints',
  'originalPrice',
  'campus',
  'tradeMethod',
  'pickupLocation',
  'images',
];

type BlockedState = { kind: 'forbidden' | 'notfound' | 'locked'; status?: ListingStatus; title?: string };

function initialForm(user: MeUser | null): PublishFormState {
  const campus = user && (CAMPUSES as readonly string[]).includes(user.campus) ? (user.campus as Campus) : '';
  return {
    title: '',
    description: '',
    categoryId: '',
    condition: '',
    pricePoints: '',
    originalPrice: '',
    negotiable: true,
    campus,
    tradeMethod: 'meetup',
    pickupLocation: '',
    tags: [],
    images: [],
  };
}

function formFromListing(listing: ListingDetail): PublishFormState {
  return {
    title: listing.title,
    description: listing.description,
    categoryId: String(listing.categoryId),
    condition: listing.condition,
    pricePoints: String(listing.pricePoints),
    originalPrice: listing.originalPrice === null ? '' : String(listing.originalPrice),
    negotiable: listing.negotiable,
    campus: listing.campus,
    tradeMethod: listing.tradeMethod,
    pickupLocation: listing.pickupLocation ?? '',
    tags: Array.isArray(listing.tags) ? listing.tags : [],
    images: Array.isArray(listing.images) ? listing.images : [],
  };
}

function digitsOnly(value: string): string {
  return value.replace(/[^\d]/g, '').replace(/^0+(?=\d)/, '');
}

function validatePublish(form: PublishFormState, action: 'draft' | 'submit'): PublishErrors {
  const errors: PublishErrors = {};
  const title = form.title.trim();
  if (!title) errors.title = '请填写商品标题';
  else if (title.length < 2 || title.length > 40) errors.title = '标题长度应为 2–40 个字';

  const description = form.description.trim();
  if (!description) errors.description = '请填写商品描述';
  else if (description.length < 10) errors.description = '描述至少写 10 个字，让大家更了解这件好物';
  else if (description.length > 2000) errors.description = '描述最多 2000 个字';

  if (!form.categoryId) errors.categoryId = '请选择商品分类';
  if (!form.condition) errors.condition = '请选择成色';

  if (form.pricePoints.trim() === '') {
    errors.pricePoints = '请填写积分价格';
  } else {
    const price = Number(form.pricePoints);
    if (!Number.isInteger(price) || price < POINT_RULES.priceMin || price > POINT_RULES.priceMax) {
      errors.pricePoints = `积分价格应为 ${POINT_RULES.priceMin}–${POINT_RULES.priceMax} 的整数`;
    }
  }

  if (form.originalPrice.trim() !== '') {
    const original = Number(form.originalPrice);
    if (!Number.isInteger(original) || original < 0 || original > 9_999_999) {
      errors.originalPrice = '原价应为 0–9999999 的整数（元）';
    }
  }

  if (!form.campus) errors.campus = '请选择所在校区';
  if (!form.tradeMethod) errors.tradeMethod = '请选择交易方式';
  if (form.pickupLocation.length > 80) errors.pickupLocation = '面交点最多 80 个字';
  if (action === 'submit' && form.images.length === 0) {
    errors.images = '提交审核至少需要 1 张商品图片';
  }
  return errors;
}

function countCompleted(form: PublishFormState): number {
  let done = 0;
  if (form.title.trim().length >= 2) done += 1;
  if (form.description.trim().length >= 10) done += 1;
  if (form.categoryId) done += 1;
  if (form.condition) done += 1;
  if (form.pricePoints.trim() !== '' && Number(form.pricePoints) >= POINT_RULES.priceMin) done += 1;
  if (form.campus) done += 1;
  if (form.tradeMethod) done += 1;
  return done;
}

function normalizeTag(raw: string): string {
  return raw.trim().replace(/^#+/, '').trim();
}

function blockedTitle(state: BlockedState): string {
  if (state.kind === 'forbidden') return '只能编辑自己发布的好物';
  if (state.kind === 'notfound') return '这件闲置不存在或已被删除';
  return '这件好物现在不能编辑';
}

function blockedDescription(state: BlockedState): string {
  if (state.kind === 'forbidden') return '这件好物不属于当前登录账号，无法在这里修改。你可以回到「我的发布」管理自己的好物。';
  if (state.kind === 'notfound') return '它可能已经被删除，或者链接有误。回到「我的发布」看看其他好物吧。';
  if (state.status === 'pending') {
    return '它正在等待管理员审核，审核期间暂时不能修改。通过后会公开展示；如需调整，可以等审核结果出来后下架再编辑。';
  }
  if (state.status === 'reserved') {
    return '这笔交易正在进行中，为避免影响买家，暂时不能修改商品信息。交易结束后再来看看吧。';
  }
  if (state.status === 'sold') {
    return '这件好物已经售出，无法再修改。你可以重新发布一件相似的闲置。';
  }
  return '当前状态暂不支持编辑，请返回「我的发布」查看最新状态。';
}

function PublishSkeleton() {
  return (
    <div className="mt-7" aria-hidden>
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div className="space-y-2.5">
          <Skeleton className="h-3 w-24" />
          <Skeleton className="h-9 w-72 max-w-full" />
          <Skeleton className="h-3.5 w-96 max-w-full" />
        </div>
        <Skeleton className="h-8 w-28 rounded-full" />
      </div>
      <div className="mt-6 grid gap-6 lg:grid-cols-[minmax(0,1fr)_320px] xl:grid-cols-[minmax(0,1fr)_344px] xl:gap-8">
        <div className="space-y-5">
          <div className="card p-5 sm:p-6">
            <Skeleton className="h-4 w-28" />
            <Skeleton className="mt-2 h-6 w-32" />
            <Skeleton className="mt-4 h-[168px] w-full rounded-[20px]" />
          </div>
          <div className="card space-y-4 p-5 sm:p-6">
            <Skeleton className="h-4 w-24" />
            <Skeleton className="h-6 w-32" />
            <Skeleton className="h-11 w-full" />
            <Skeleton className="h-28 w-full" />
            <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
              {[0, 1, 2, 3].map((index) => (
                <Skeleton key={index} className="h-11 rounded-[13px]" />
              ))}
            </div>
          </div>
          <Skeleton className="h-[280px] rounded-[24px]" />
        </div>
        <div className="space-y-4">
          <Skeleton className="h-[420px] rounded-[24px]" />
          <Skeleton className="h-[210px] rounded-[22px]" />
        </div>
      </div>
    </div>
  );
}

export default function PublishPage() {
  const { id } = useParams<{ id: string }>();
  const isEdit = Boolean(id);
  const { user } = useAuth();
  const navigate = useNavigate();

  const [form, setForm] = useState<PublishFormState>(() => initialForm(user));
  const [errors, setErrors] = useState<PublishErrors>({});
  const [tagInput, setTagInput] = useState('');
  const [tagError, setTagError] = useState('');
  const [submitError, setSubmitError] = useState('');
  const [submitting, setSubmitting] = useState<'draft' | 'submit' | null>(null);
  const [categories, setCategories] = useState<Category[]>([]);
  const [existing, setExisting] = useState<ListingDetail | null>(null);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState('');
  const [blocked, setBlocked] = useState<BlockedState | null>(null);
  const [loadTick, setLoadTick] = useState(0);
  const [snapshot, setSnapshot] = useState('');

  useEffect(() => {
    let alive = true;
    setLoading(true);
    setLoadError('');
    setBlocked(null);
    setExisting(null);

    (async () => {
      if (id && (!/^\d+$/.test(id) || Number(id) <= 0)) {
        if (alive) {
          setBlocked({ kind: 'notfound' });
          setLoading(false);
        }
        return;
      }
      try {
        const [metaRes, detailRes] = await Promise.all([
          api<{ categories: Category[] }>('/meta'),
          id ? api<ListingDetailResponse>(`/listings/${id}`) : Promise.resolve(null),
        ]);
        if (!alive) return;
        const cats = Array.isArray(metaRes.categories) ? metaRes.categories : [];
        if (cats.length === 0) {
          setLoadError('暂时没有可用的商品分类，请稍后重试');
          return;
        }
        setCategories(cats);

        if (id && detailRes) {
          const listing = detailRes.listing;
          if (!listing.isSeller || (user && listing.sellerId !== user.id)) {
            setBlocked({ kind: 'forbidden' });
            return;
          }
          if (!EDITABLE_STATUSES.includes(listing.status)) {
            setBlocked({ kind: 'locked', status: listing.status, title: listing.title });
            return;
          }
          const nextForm = formFromListing(listing);
          setExisting(listing);
          setForm(nextForm);
          setSnapshot(JSON.stringify(nextForm));
        } else {
          const nextForm = initialForm(user);
          setForm(nextForm);
          setSnapshot(JSON.stringify(nextForm));
        }
      } catch (err) {
        if (!alive) return;
        if (err instanceof ApiError && err.status === 404) setBlocked({ kind: 'notfound' });
        else if (err instanceof ApiError && err.status === 403) setBlocked({ kind: 'forbidden' });
        else if (err instanceof ApiError && err.status === 400 && id) setBlocked({ kind: 'notfound' });
        else setLoadError(errorMessage(err));
      } finally {
        if (alive) setLoading(false);
      }
    })();

    return () => {
      alive = false;
    };
  }, [id, loadTick, user?.id]);

  const formSerialized = JSON.stringify(form);
  const dirty = !loading && snapshot !== '' && formSerialized !== snapshot;

  useEffect(() => {
    if (!dirty || submitting) return;
    const handler = (event: BeforeUnloadEvent) => {
      event.preventDefault();
      event.returnValue = '';
    };
    window.addEventListener('beforeunload', handler);
    return () => window.removeEventListener('beforeunload', handler);
  }, [dirty, submitting]);

  if (!user) return null;

  const completion = countCompleted(form);
  const pickupSpots = form.campus ? PICKUP_SPOTS[form.campus] ?? [] : [];
  const previewData: ListingPreviewData = {
    title: form.title,
    description: form.description,
    categoryName: categories.find((category) => String(category.id) === form.categoryId)?.name ?? '',
    condition: form.condition || '',
    pricePoints: form.pricePoints,
    originalPrice: form.originalPrice,
    negotiable: form.negotiable,
    campus: form.campus || '',
    tradeMethodLabel: TRADE_METHOD_LABELS[form.tradeMethod] ?? '',
    tags: form.tags,
    images: form.images,
  };

  const existingStatus = existing?.status;
  const showDraftButton =
    !isEdit || existingStatus === 'draft' || existingStatus === 'rejected' || existingStatus === 'off_shelf';
  const draftButtonLabel =
    isEdit && (existingStatus === 'off_shelf' || existingStatus === 'rejected') ? '保存修改' : '保存草稿';
  let submitButtonLabel = '提交审核';
  if (isEdit) {
    if (existingStatus === 'active') submitButtonLabel = '保存修改并提交审核';
    else if (existingStatus === 'rejected' || existingStatus === 'off_shelf') submitButtonLabel = '重新提交审核';
  }

  function updateField<K extends keyof PublishFormState>(key: K, value: PublishFormState[K]) {
    setForm((prev) => ({ ...prev, [key]: value }));
    setErrors((prev) => {
      if (key === 'tags' || key === 'negotiable') return prev;
      const next: PublishErrors = { ...prev, [key as PublishField]: undefined };
      if (key === 'campus') next.pickupLocation = undefined;
      return next;
    });
    if (submitError) setSubmitError('');
  }

  function handleCampusChange(next: Campus | '') {
    if (form.campus === next) return;
    setForm((prev) => {
      const oldSpots = prev.campus ? PICKUP_SPOTS[prev.campus as Campus] ?? [] : [];
      const newSpots = next ? PICKUP_SPOTS[next] ?? [] : [];
      const shouldClearPickup =
        prev.pickupLocation !== '' &&
        oldSpots.includes(prev.pickupLocation) &&
        !newSpots.includes(prev.pickupLocation);
      return { ...prev, campus: next, pickupLocation: shouldClearPickup ? '' : prev.pickupLocation };
    });
    setErrors((prev) => ({ ...prev, campus: undefined, pickupLocation: undefined }));
    if (submitError) setSubmitError('');
  }

  function handleImagesChange(next: string[]) {
    setForm((prev) => ({ ...prev, images: next }));
    setErrors((prev) => ({ ...prev, images: undefined }));
    if (submitError) setSubmitError('');
  }

  function appendTags(rawList: string[]): boolean {
    const sourceTags = form.tags;
    const next = [...sourceTags];
    let problem = '';
    for (const raw of rawList) {
      const value = normalizeTag(raw);
      if (!value) continue;
      if (value.length > MAX_TAG_LENGTH) {
        problem = `每个标签最多 ${MAX_TAG_LENGTH} 个字`;
        continue;
      }
      if (next.includes(value)) {
        problem = '这个标签已经添加过了';
        continue;
      }
      if (next.length >= MAX_TAGS) {
        problem = `最多添加 ${MAX_TAGS} 个标签`;
        break;
      }
      next.push(value);
    }
    if (next.length !== sourceTags.length) {
      setForm((prev) => ({ ...prev, tags: next }));
      if (submitError) setSubmitError('');
    }
    setTagError(problem);
    return problem === '';
  }

  function removeTag(tag: string) {
    setForm((prev) => ({ ...prev, tags: prev.tags.filter((entry) => entry !== tag) }));
    setTagError('');
  }

  function addSuggestion(tag: string) {
    if (form.tags.includes(tag) || form.tags.length >= MAX_TAGS) return;
    appendTags([tag]);
  }

  function handleTagKeyDown(event: React.KeyboardEvent<HTMLInputElement>) {
    if (event.nativeEvent.isComposing) return;
    if (event.key === 'Enter' || event.key === ',' || event.key === '，') {
      event.preventDefault();
      if (!tagInput.trim()) return;
      const ok = appendTags([tagInput]);
      if (ok) setTagInput('');
    } else if (event.key === 'Backspace' && tagInput === '' && form.tags.length > 0) {
      setForm((prev) => ({ ...prev, tags: prev.tags.slice(0, -1) }));
      setTagError('');
    }
  }

  function handleTagChange(value: string) {
    if (/[,，]/.test(value)) {
      const parts = value.split(/[,，]/);
      const last = parts.pop() ?? '';
      const pending = parts.filter((part) => part.trim().length > 0);
      if (pending.length > 0) appendTags(pending);
      setTagInput(last);
      return;
    }
    setTagInput(value);
    if (tagError) setTagError('');
  }

  function handleTagBlur() {
    if (!tagInput.trim()) return;
    const ok = appendTags([tagInput]);
    if (ok) setTagInput('');
  }

  function focusFirstError(nextErrors: PublishErrors) {
    const first = FIELD_ORDER.find((key) => nextErrors[key]);
    if (!first) return;
    requestAnimationFrame(() => {
      const el = document.getElementById(FIELD_IDS[first]);
      if (!el) return;
      el.focus({ preventScroll: true });
      el.scrollIntoView({ block: 'center', behavior: 'smooth' });
    });
  }

  async function handleAction(action: 'draft' | 'submit') {
    if (submitting) return;
    const nextErrors = validatePublish(form, action);
    setErrors(nextErrors);
    setSubmitError('');
    if (FIELD_ORDER.some((key) => nextErrors[key])) {
      toast.error('请先补全或修正标红的项目');
      focusFirstError(nextErrors);
      return;
    }
    setSubmitting(action);
    try {
      const payload: ListingPayload = {
        title: form.title.trim(),
        description: form.description.trim(),
        categoryId: Number(form.categoryId),
        condition: form.condition as Condition,
        pricePoints: Number(form.pricePoints),
        originalPrice: form.originalPrice.trim() === '' ? null : Number(form.originalPrice),
        campus: form.campus as Campus,
        tradeMethod: form.tradeMethod,
        pickupLocation: form.pickupLocation.trim(),
        negotiable: form.negotiable,
        tags: form.tags,
        images: form.images,
        action,
      };
      if (id) {
        await api<ListingDetailResponse>(`/listings/${id}`, { method: 'PATCH', body: payload });
      } else {
        await api<{ listing: ListingDetail }>('/listings', { method: 'POST', body: payload });
      }

      let message = '';
      if (action === 'submit') {
        if (existingStatus === 'active') message = '已保存修改并提交审核，审核通过后将重新上架';
        else if (existingStatus === 'rejected') message = '已重新提交审核，请等待管理员通过';
        else message = '已提交审核，通过后会公开展示';
      } else if (existingStatus === 'off_shelf') {
        message = '修改已保存，商品仍保持已下架状态';
      } else if (existingStatus === 'rejected') {
        message = '已保存为草稿，可以稍后继续修改';
      } else {
        message = '草稿已保存，可以随时回来继续完善';
      }
      toast.success(message);
      navigate('/me/listings');
    } catch (err) {
      const message = errorMessage(err);
      setSubmitError(message);
      toast.error(message);
    } finally {
      setSubmitting(null);
    }
  }

  const isEditingActive = isEdit && existingStatus === 'active';

  return (
    <div className="pb-12 pt-6 sm:pt-8">
      <div className="shell">
        <nav aria-label="面包屑" className="flex flex-wrap items-center gap-1.5 text-[11px] text-muted">
          <Link to="/me" className="transition hover:text-crimson-700">
            个人中心
          </Link>
          <ChevronRight size={11} className="text-line-strong" aria-hidden />
          <Link to="/me/listings" className="transition hover:text-crimson-700">
            我的发布
          </Link>
          <ChevronRight size={11} className="text-line-strong" aria-hidden />
          <span className="text-ink-soft">{isEdit ? '编辑闲置' : '发布闲置'}</span>
        </nav>

        {loading ? (
          <PublishSkeleton />
        ) : blocked ? (
          <div className="mx-auto mt-8 max-w-2xl">
            <p className="eyebrow no-rule mb-3 text-center text-[10.5px]">
              {isEdit ? 'EDIT LISTING · 编辑闲置' : 'PUBLISH A LISTING · 发布闲置'}
            </p>
            <EmptyState
              icon={
                blocked.kind === 'locked' || blocked.kind === 'forbidden' ? (
                  <LockKeyhole size={24} aria-hidden />
                ) : (
                  <PackageOpen size={24} aria-hidden />
                )
              }
              title={blockedTitle(blocked)}
              description={
                <>
                  {blocked.title ? (
                    <span className="mb-2 block font-serif text-[15px] font-semibold text-ink-soft">
                      「{blocked.title}」
                    </span>
                  ) : null}
                  {blockedDescription(blocked)}
                </>
              }
              action={
                <div className="flex flex-wrap items-center justify-center gap-2">
                  <Link to="/me/listings" className="btn btn-primary min-h-10">
                    返回我的发布
                  </Link>
                  {blocked.kind === 'locked' && id ? (
                    <Link to={`/item/${id}`} className="btn btn-secondary min-h-10">
                      查看商品详情
                    </Link>
                  ) : null}
                </div>
              }
            />
          </div>
        ) : loadError ? (
          <div className="mx-auto mt-8 max-w-2xl">
            <p className="eyebrow no-rule mb-3 text-center text-[10.5px]">
              {isEdit ? 'EDIT LISTING · 编辑闲置' : 'PUBLISH A LISTING · 发布闲置'}
            </p>
            <EmptyState
              icon={<CircleAlert size={24} aria-hidden />}
              title="没能打开发布页"
              description={loadError}
              action={
                <div className="flex flex-wrap items-center justify-center gap-2">
                  <Button
                    variant="primary"
                    icon={<RefreshCw size={15} />}
                    onClick={() => setLoadTick((value) => value + 1)}
                    className="min-h-10"
                  >
                    重新加载
                  </Button>
                  <Link to="/me/listings" className="btn btn-secondary min-h-10">
                    返回我的发布
                  </Link>
                </div>
              }
            />
          </div>
        ) : (
          <>
            <header className="mt-3 flex flex-wrap items-end justify-between gap-x-4 gap-y-3">
              <div className="min-w-0 max-w-2xl">
                <p className="eyebrow text-[10.5px]">
                  {isEdit ? 'EDIT LISTING · 编辑闲置' : 'PUBLISH A LISTING · 发布闲置'}
                </p>
                <h1 className="mt-2.5 font-serif text-[30px] font-bold leading-[1.3] tracking-tight text-ink sm:text-[36px]">
                  {isEdit ? (
                    <>
                      把好物，
                      <br className="sm:hidden" />
                      重新介绍一遍。
                    </>
                  ) : (
                    <>
                      让好物，
                      <br className="sm:hidden" />
                      在校园里再走一程。
                    </>
                  )}
                </h1>
                <p className="mt-2.5 text-[13px] leading-[1.85] text-ink-soft/80">
                  {isEdit
                    ? '更新信息后保存即可。在售商品修改后会重新进入审核，审核期间暂不公开展示。'
                    : '认真写下它的故事，选一张好看的照片——下一位主人，也许就在明德楼前。'}
                </p>
              </div>
              <div className="flex flex-wrap items-center gap-2">
                {existing ? <ListingStatusBadge status={existing.status} /> : null}
                <span className="inline-flex min-h-9 items-center gap-1.5 rounded-full border border-line bg-card/75 px-3 py-1.5 text-[11px] text-ink-soft">
                  <span
                    aria-hidden
                    className={cn(
                      'h-1.5 w-1.5 rounded-full',
                      completion === REQUIRED_TOTAL ? 'bg-sage' : 'bg-gold',
                    )}
                  />
                  必填完成 {completion}/{REQUIRED_TOTAL}
                </span>
              </div>
            </header>

            {isEdit && existing ? (
              <div className="mt-5 space-y-3">
                {existing.status === 'active' ? (
                  <Alert tone="warning">
                    <span className="font-semibold">这件好物正在在售中。</span>{' '}
                    修改并提交后，商品会重新进入审核，审核通过前暂不在前台展示；如有买家正在咨询，请先与对方说明。
                  </Alert>
                ) : existing.status === 'rejected' ? (
                  <Alert tone="error">
                    <span className="font-semibold">上次审核未通过：</span>
                    {existing.rejectReason || '请根据平台规范修改后重新提交。'}
                    <span className="mt-0.5 block text-[12px] text-crimson-700/80">
                      修改完成后点击「重新提交审核」，即可再次进入审核。
                    </span>
                  </Alert>
                ) : existing.status === 'off_shelf' ? (
                  <Alert tone="info">
                    这件好物目前是「已下架」状态。保存修改不会自动上架；点击「重新提交审核」并通过后，会重新公开展示。
                  </Alert>
                ) : (
                  <Alert tone="info">
                    当前为草稿，仅你自己可见。补全信息后点击「提交审核」，通过后会公开展示。
                  </Alert>
                )}
              </div>
            ) : null}

            <div className="mt-6 grid gap-6 lg:grid-cols-[minmax(0,1fr)_320px] xl:grid-cols-[minmax(0,1fr)_344px] xl:gap-8">
              {/* ---------------------------------- Form column ---------------------------------- */}
              <div className="min-w-0 space-y-5">
                {/* 01 Photos */}
                <section className="card p-5 sm:p-6">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div>
                      <p className="eyebrow text-[10px]">01 · PHOTOS</p>
                      <h2 className="mt-2 font-serif text-[20px] font-bold text-ink">商品图片</h2>
                    </div>
                    <span className="inline-flex items-center gap-1.5 rounded-full border border-line bg-cream/70 px-2.5 py-1 text-[10.5px] text-ink-soft">
                      <Images size={12} aria-hidden /> {form.images.length}/{POINT_RULES.maxImages}
                    </span>
                  </div>
                  <p className="mt-1.5 text-[12px] leading-relaxed text-muted">
                    首图会作为封面。建议上传光线充足、背景干净的实拍图，最多 {POINT_RULES.maxImages} 张、单张不超过{' '}
                    {POINT_RULES.maxImageMb}MB。
                  </p>
                  <div id="publish-images" tabIndex={-1} className="mt-4 rounded-[20px] outline-none">
                    <ImageUploader
                      images={form.images}
                      onChange={handleImagesChange}
                      invalid={Boolean(errors.images)}
                      disabled={submitting !== null}
                    />
                  </div>
                  {errors.images ? (
                    <p className="field-error mt-2" role="alert">
                      {errors.images}
                    </p>
                  ) : null}
                </section>

                {/* 02 Basics */}
                <section className="card p-5 sm:p-6">
                  <p className="eyebrow text-[10px]">02 · BASICS</p>
                  <h2 className="mt-2 font-serif text-[20px] font-bold text-ink">基本信息</h2>
                  <p className="mt-1.5 text-[12px] leading-relaxed text-muted">
                    一个清楚的标题和真诚的描述，会让对的人更快找到它。
                  </p>

                  <div className="mt-4 space-y-4">
                    <Field
                      label={
                        <span className="flex w-full items-center justify-between gap-2">
                          <span>
                            商品标题 <span className="text-crimson-600">*</span>
                          </span>
                          <span className="text-[10.5px] font-normal tabular-nums text-muted">
                            {form.title.length}/40
                          </span>
                        </span>
                      }
                      htmlFor={FIELD_IDS.title}
                      error={errors.title}
                    >
                      <Input
                        id={FIELD_IDS.title}
                        name="title"
                        value={form.title}
                        onChange={(event) => updateField('title', event.target.value)}
                        placeholder="例如：九成新《传播学教程》教材，附手写笔记"
                        maxLength={40}
                        autoComplete="off"
                        aria-invalid={errors.title ? true : undefined}
                      />
                    </Field>

                    <Field
                      label={
                        <span className="flex w-full items-center justify-between gap-2">
                          <span>
                            详细描述 <span className="text-crimson-600">*</span>
                          </span>
                          <span className="text-[10.5px] font-normal tabular-nums text-muted">
                            {form.description.length}/2000
                          </span>
                        </span>
                      }
                      htmlFor={FIELD_IDS.description}
                      error={errors.description}
                      hint="至少 10 个字。写清使用情况、配件与瑕疵，能减少很多来回确认。"
                    >
                      <Textarea
                        id={FIELD_IDS.description}
                        name="description"
                        value={form.description}
                        onChange={(event) => updateField('description', event.target.value)}
                        placeholder="例如：大一上学期用过，书页干净，重点章节贴了便利贴；附赠整理好的课程笔记。明德楼或图书馆南门面交，可小刀。"
                        rows={6}
                        maxLength={2000}
                        aria-invalid={errors.description ? true : undefined}
                      />
                    </Field>

                    <fieldset id={FIELD_IDS.categoryId} tabIndex={-1} className="outline-none">
                      <legend className="field-label">
                        商品分类 <span className="text-crimson-600">*</span>
                      </legend>
                      <div className="grid grid-cols-2 gap-2 sm:grid-cols-4" role="radiogroup" aria-label="商品分类">
                        {categories.map((category) => {
                          const Icon = categoryIcon(category);
                          const selected = form.categoryId === String(category.id);
                          return (
                            <button
                              key={category.id}
                              type="button"
                              role="radio"
                              aria-checked={selected}
                              onClick={() => updateField('categoryId', String(category.id))}
                              className={cn(
                                'flex min-h-11 items-center gap-2 rounded-[13px] border px-3 py-2 text-left text-[12px] font-medium transition',
                                selected
                                  ? 'border-crimson-600 bg-crimson-50 text-crimson-700 shadow-[inset_0_0_0_1px_rgba(155,28,44,.18)]'
                                  : 'border-line bg-card/70 text-ink-soft hover:border-line-strong hover:bg-card',
                              )}
                            >
                              <Icon
                                size={14}
                                className={selected ? 'shrink-0 text-crimson-600' : 'shrink-0 text-muted'}
                                aria-hidden
                              />
                              <span className="truncate">{category.name}</span>
                            </button>
                          );
                        })}
                      </div>
                      {errors.categoryId ? (
                        <p className="field-error" role="alert">
                          {errors.categoryId}
                        </p>
                      ) : (
                        <p className="field-hint">选一个最贴近的分类，更容易被正在逛的人发现。</p>
                      )}
                    </fieldset>

                    <fieldset id={FIELD_IDS.condition} tabIndex={-1} className="outline-none">
                      <legend className="field-label">
                        成色 <span className="text-crimson-600">*</span>
                      </legend>
                      <div className="grid grid-cols-2 gap-2 sm:grid-cols-4" role="radiogroup" aria-label="成色">
                        {CONDITIONS.map((condition) => {
                          const selected = form.condition === condition;
                          return (
                            <button
                              key={condition}
                              type="button"
                              role="radio"
                              aria-checked={selected}
                              onClick={() => updateField('condition', condition)}
                              className={cn(
                                'inline-flex min-h-11 items-center justify-center gap-1.5 rounded-[13px] border px-2 py-2 text-[12px] font-medium transition',
                                selected
                                  ? 'border-crimson-600 bg-crimson-50 text-crimson-700 shadow-[inset_0_0_0_1px_rgba(155,28,44,.18)]'
                                  : 'border-line bg-card/70 text-ink-soft hover:border-line-strong hover:bg-card',
                              )}
                            >
                              <span
                                aria-hidden
                                className={cn(
                                  'h-1.5 w-1.5 rounded-full',
                                  selected ? 'bg-crimson-600' : 'bg-line-strong',
                                )}
                              />
                              {condition}
                            </button>
                          );
                        })}
                      </div>
                      {errors.condition ? (
                        <p className="field-error" role="alert">
                          {errors.condition}
                        </p>
                      ) : null}
                    </fieldset>
                  </div>
                </section>

                {/* 03 Price & handover */}
                <section className="card p-5 sm:p-6">
                  <p className="eyebrow text-[10px]">03 · PRICE &amp; HANDOVER</p>
                  <h2 className="mt-2 font-serif text-[20px] font-bold text-ink">价格与交接</h2>
                  <p className="mt-1.5 text-[12px] leading-relaxed text-muted">
                    用积分标价；买家确认收货后积分才会结算给你，平台收取 2% 服务费。
                  </p>

                  <div className="mt-4 grid gap-x-4 gap-y-4 sm:grid-cols-6">
                    <Field
                      label="积分价格"
                      htmlFor={FIELD_IDS.pricePoints}
                      required
                      error={errors.pricePoints}
                      hint="1–99999 的整数，最终按此积分结算。"
                      className="sm:col-span-3"
                    >
                      <div className="relative">
                        <Input
                          id={FIELD_IDS.pricePoints}
                          name="pricePoints"
                          value={form.pricePoints}
                          onChange={(event) => updateField('pricePoints', digitsOnly(event.target.value))}
                          placeholder="例如 68"
                          inputMode="numeric"
                          autoComplete="off"
                          maxLength={5}
                          aria-invalid={errors.pricePoints ? true : undefined}
                          style={{ paddingRight: '3rem' }}
                        />
                        <span className="pointer-events-none absolute right-3.5 top-1/2 -translate-y-1/2 text-[11px] text-muted">
                          积分
                        </span>
                      </div>
                    </Field>

                    <Field
                      label="原价（选填）"
                      htmlFor={FIELD_IDS.originalPrice}
                      error={errors.originalPrice}
                      hint="仅作对比展示，不参与积分结算。"
                      className="sm:col-span-3"
                    >
                      <div className="relative">
                        <Input
                          id={FIELD_IDS.originalPrice}
                          name="originalPrice"
                          value={form.originalPrice}
                          onChange={(event) => updateField('originalPrice', digitsOnly(event.target.value))}
                          placeholder="例如 59"
                          inputMode="numeric"
                          autoComplete="off"
                          maxLength={7}
                          aria-invalid={errors.originalPrice ? true : undefined}
                          style={{ paddingRight: '2.5rem' }}
                        />
                        <span className="pointer-events-none absolute right-3.5 top-1/2 -translate-y-1/2 text-[11px] text-muted">
                          元
                        </span>
                      </div>
                    </Field>

                    <button
                      type="button"
                      role="switch"
                      aria-checked={form.negotiable}
                      onClick={() => updateField('negotiable', !form.negotiable)}
                      className="flex w-full items-center justify-between gap-3 rounded-[16px] border border-line bg-cream/50 px-3.5 py-3 text-left transition hover:border-line-strong hover:bg-cream/70 sm:col-span-6"
                    >
                      <span className="block min-w-0">
                        <span className="block text-[12.5px] font-semibold text-ink">接受小刀（可议价）</span>
                        <span className="mt-0.5 block text-[11px] leading-relaxed text-muted">
                          开启后，买家可以给你发报价；你随时可以接受、拒绝或忽略。
                        </span>
                      </span>
                      <span
                        aria-hidden
                        className={cn(
                          'relative h-8 w-[56px] shrink-0 rounded-full border transition-colors',
                          form.negotiable ? 'border-crimson-600 bg-crimson-600' : 'border-line-strong bg-line',
                        )}
                      >
                        <span
                          className={cn(
                            'absolute top-1/2 h-6 w-6 -translate-y-1/2 rounded-full bg-white shadow-[0_2px_6px_rgba(34,28,23,.25)] transition-all',
                            form.negotiable ? 'left-[27px]' : 'left-[3px]',
                          )}
                        />
                      </span>
                    </button>

                    <Field
                      label="所在校区"
                      htmlFor={FIELD_IDS.campus}
                      required
                      error={errors.campus}
                      className="sm:col-span-2"
                    >
                      <Select
                        id={FIELD_IDS.campus}
                        name="campus"
                        value={form.campus}
                        onChange={(event) => handleCampusChange(event.target.value as Campus | '')}
                        aria-invalid={errors.campus ? true : undefined}
                      >
                        <option value="">请选择所在校区</option>
                        {CAMPUSES.map((campus) => (
                          <option key={campus} value={campus}>
                            {campus}
                          </option>
                        ))}
                      </Select>
                    </Field>

                    <fieldset
                      id={FIELD_IDS.tradeMethod}
                      tabIndex={-1}
                      className="outline-none sm:col-span-4"
                    >
                      <legend className="field-label">
                        交易方式 <span className="text-crimson-600">*</span>
                      </legend>
                      <div className="grid grid-cols-3 gap-2" role="radiogroup" aria-label="交易方式">
                        {TRADE_OPTIONS.map((option) => {
                          const Icon = option.icon;
                          const selected = form.tradeMethod === option.value;
                          return (
                            <button
                              key={option.value}
                              type="button"
                              role="radio"
                              aria-checked={selected}
                              onClick={() => updateField('tradeMethod', option.value)}
                              className={cn(
                                'inline-flex min-h-[62px] flex-col items-center justify-center gap-1 rounded-[13px] border px-1 py-2 text-[11px] font-medium transition sm:min-h-11 sm:flex-row sm:gap-1.5 sm:px-2 sm:text-[11.5px]',
                                selected
                                  ? 'border-crimson-600 bg-crimson-50 text-crimson-700 shadow-[inset_0_0_0_1px_rgba(155,28,44,.18)]'
                                  : 'border-line bg-card/70 text-ink-soft hover:border-line-strong hover:bg-card',
                              )}
                            >
                              <Icon size={15} className="shrink-0" aria-hidden />
                              <span className="whitespace-nowrap">{TRADE_METHOD_LABELS[option.value]}</span>
                            </button>
                          );
                        })}
                      </div>
                      {errors.tradeMethod ? (
                        <p className="field-error" role="alert">
                          {errors.tradeMethod}
                        </p>
                      ) : null}
                    </fieldset>

                    <div className="flex items-start gap-2 rounded-[14px] border border-line bg-cream/55 px-3.5 py-2.5 text-[11.5px] leading-relaxed text-ink-soft/80 sm:col-span-6">
                      <Info size={13} className="mt-0.5 shrink-0 text-muted" aria-hidden />
                      <span>{TRADE_HINTS[form.tradeMethod]}</span>
                    </div>

                    <Field
                      label="面交点 / 取件地点（选填）"
                      htmlFor={FIELD_IDS.pickupLocation}
                      error={errors.pickupLocation}
                      hint="建议约在图书馆、教学楼大厅等校园公共区域；选择快递时可填快递服务站。"
                      className="sm:col-span-6"
                    >
                      <div>
                        <div className="relative">
                          <MapPin
                            size={15}
                            className="pointer-events-none absolute left-3.5 top-1/2 -translate-y-1/2 text-muted"
                            aria-hidden
                          />
                          <Input
                            id={FIELD_IDS.pickupLocation}
                            name="pickupLocation"
                            value={form.pickupLocation}
                            onChange={(event) => updateField('pickupLocation', event.target.value)}
                            list={pickupSpots.length > 0 ? 'publish-pickup-spots' : undefined}
                            placeholder={
                              form.campus ? '例如：图书馆南门（也可以点下方建议）' : '先选择校区，再挑选面交点'
                            }
                            maxLength={80}
                            autoComplete="off"
                            aria-invalid={errors.pickupLocation ? true : undefined}
                            className="min-h-11"
                            style={{ paddingLeft: '2.5rem' }}
                          />
                        </div>
                        {pickupSpots.length > 0 ? (
                          <>
                            <datalist id="publish-pickup-spots">
                              {pickupSpots.map((spot) => (
                                <option key={spot} value={spot} />
                              ))}
                            </datalist>
                            <div className="mt-2 flex flex-wrap items-center gap-1.5">
                              <span className="text-[10.5px] text-muted">{form.campus} · 常用面交点</span>
                              {pickupSpots.map((spot) => {
                                const active = form.pickupLocation === spot;
                                return (
                                  <button
                                    key={spot}
                                    type="button"
                                    aria-pressed={active}
                                    onClick={() => updateField('pickupLocation', active ? '' : spot)}
                                    className={cn('chip min-h-8 py-1 text-[11px]', active && 'chip-active')}
                                  >
                                    <MapPin size={11} aria-hidden /> {spot}
                                  </button>
                                );
                              })}
                            </div>
                          </>
                        ) : (
                          <p className="mt-2 text-[10.5px] text-muted">
                            选择校区后，这里会出现常用面交点建议；也可以直接手写约定地点。
                          </p>
                        )}
                      </div>
                    </Field>

                    <div className="sm:col-span-6">
                      <label htmlFor="publish-tags" className="field-label">
                        标签{' '}
                        <span className="font-normal text-muted">
                          （选填，最多 {MAX_TAGS} 个，每个不超过 {MAX_TAG_LENGTH} 字）
                        </span>
                      </label>
                      <div
                        className={cn(
                          'flex min-h-[46px] flex-wrap items-center gap-1.5 rounded-[14px] border bg-card/90 px-2 py-1.5 transition focus-within:border-crimson-600 focus-within:shadow-[0_0_0_4px_rgba(155,28,44,.085)]',
                          tagError ? 'border-crimson-400' : 'border-line hover:border-line-strong',
                        )}
                      >
                        {form.tags.map((tag) => (
                          <span
                            key={tag}
                            className="inline-flex items-center gap-1 rounded-full border border-line bg-ink/[0.055] px-2.5 py-1 text-[12px] text-ink-soft"
                          >
                            {tag}
                            <button
                              type="button"
                              onClick={() => removeTag(tag)}
                              aria-label={`移除标签 ${tag}`}
                              className="grid h-5 w-5 place-items-center rounded-full text-muted transition hover:bg-crimson-50 hover:text-crimson-700"
                            >
                              <X size={11} aria-hidden />
                            </button>
                          </span>
                        ))}
                        <input
                          id="publish-tags"
                          name="tags"
                          value={tagInput}
                          onChange={(event) => handleTagChange(event.target.value)}
                          onKeyDown={handleTagKeyDown}
                          onBlur={handleTagBlur}
                          disabled={form.tags.length >= MAX_TAGS}
                          maxLength={24}
                          autoComplete="off"
                          placeholder={
                            form.tags.length >= MAX_TAGS ? '最多添加 5 个标签' : '输入标签后按 Enter 或逗号添加'
                          }
                          className="min-h-9 min-w-[150px] flex-1 bg-transparent px-1.5 text-[13px] text-ink outline-none placeholder:text-muted/70 disabled:cursor-not-allowed"
                        />
                      </div>
                      {tagError ? (
                        <p className="field-error" role="alert">
                          {tagError}
                        </p>
                      ) : (
                        <p className="field-hint">标签会显示在商品页与筛选里；Enter 或逗号添加，按退格可删除最后一个。</p>
                      )}
                      {PRESET_TAGS.some((tag) => !form.tags.includes(tag)) ? (
                        <div className="mt-2 flex flex-wrap items-center gap-1.5">
                          <span className="text-[10.5px] text-muted">推荐：</span>
                          {PRESET_TAGS.filter((tag) => !form.tags.includes(tag)).map((tag) => (
                            <button
                              key={tag}
                              type="button"
                              onClick={() => addSuggestion(tag)}
                              disabled={form.tags.length >= MAX_TAGS}
                              className="chip min-h-8 py-1 text-[11px] disabled:cursor-not-allowed disabled:opacity-40"
                            >
                              <Plus size={11} aria-hidden /> {tag}
                            </button>
                          ))}
                        </div>
                      ) : null}
                    </div>
                  </div>
                </section>

                {/* Action bar */}
                <div className="card p-4 sm:p-5">
                  {submitError ? (
                    <div role="alert" className="mb-3 animate-fade-in">
                      <Alert tone="error">
                        <p className="font-semibold">保存没有成功</p>
                        <p className="mt-0.5">{submitError}</p>
                        <p className="mt-1 text-[11.5px] text-crimson-700/80">
                          请检查填写内容；如果商品状态刚刚发生变化，可以返回「我的发布」刷新后再试。
                        </p>
                      </Alert>
                    </div>
                  ) : null}
                  <div className="flex flex-col-reverse gap-3 sm:flex-row sm:items-center sm:justify-between">
                    <p className="text-[11px] leading-relaxed text-muted sm:max-w-[300px]">
                      {isEditingActive
                        ? '在售商品保存修改后会重新进入审核，审核期间暂不在前台展示。'
                        : '提交后由管理员审核，通过后公开展示。草稿仅自己可见，图片可以稍后再补。'}
                    </p>
                    <div className="flex flex-col-reverse gap-2 sm:flex-row sm:items-center">
                      {showDraftButton ? (
                        <Button
                          type="button"
                          variant="secondary"
                          className="min-h-11 w-full sm:w-auto"
                          icon={<Save size={15} />}
                          loading={submitting === 'draft'}
                          disabled={submitting !== null}
                          onClick={() => void handleAction('draft')}
                        >
                          {draftButtonLabel}
                        </Button>
                      ) : null}
                      <Button
                        type="button"
                        variant="primary"
                        className="min-h-11 w-full sm:w-auto"
                        icon={<Send size={15} />}
                        loading={submitting === 'submit'}
                        disabled={submitting !== null}
                        onClick={() => void handleAction('submit')}
                      >
                        {submitButtonLabel}
                      </Button>
                    </div>
                  </div>
                </div>
              </div>

              {/* ---------------------------------- Preview column ---------------------------------- */}
              <aside className="no-scrollbar space-y-4 lg:sticky lg:top-[90px] lg:max-h-[calc(100dvh-104px)] lg:self-start lg:overflow-y-auto lg:pr-0.5">
                <PublishPreview data={previewData} user={user} />
              </aside>
            </div>
          </>
        )}
      </div>
    </div>
  );
}
