import { useCallback, useEffect, useRef, useState, type FormEvent } from 'react';
import { Check, Info, RefreshCw, Send } from 'lucide-react';
import { toast } from 'sonner';
import { CAMPUSES } from '@shared/constants';
import type { Campus } from '@shared/constants';
import type { Category, WantedPayload, WantedPost } from '@shared/types';
import { Alert, Button, Field, Input, Modal, Select, Textarea } from '@/components/ui';
import { api, errorMessage } from '@/lib/api';
import { useFocusTrap } from './useFocusTrap';

interface WantedFormState {
  title: string;
  categoryId: string;
  description: string;
  budgetMin: string;
  budgetMax: string;
  campus: string;
}

type WantedField = 'title' | 'categoryId' | 'description' | 'budgetMin' | 'budgetMax';

interface WantedErrors {
  title?: string;
  categoryId?: string;
  description?: string;
  budgetMin?: string;
  budgetMax?: string;
}

const FIELD_IDS: Record<WantedField, string> = {
  title: 'wanted-title',
  categoryId: 'wanted-category',
  description: 'wanted-description',
  budgetMin: 'wanted-budget-min',
  budgetMax: 'wanted-budget-max',
};

const FIELD_ORDER: WantedField[] = ['title', 'categoryId', 'description', 'budgetMin', 'budgetMax'];

const EMPTY_FORM: WantedFormState = {
  title: '',
  categoryId: '',
  description: '',
  budgetMin: '',
  budgetMax: '',
  campus: '',
};

function formFromWanted(wanted: WantedPost | null): WantedFormState {
  if (!wanted) return EMPTY_FORM;
  return {
    title: wanted.title,
    categoryId: String(wanted.categoryId),
    description: wanted.description ?? '',
    budgetMin: wanted.budgetMin === null ? '' : String(wanted.budgetMin),
    budgetMax: wanted.budgetMax === null ? '' : String(wanted.budgetMax),
    campus: wanted.campus ?? '',
  };
}

function digitsOnly(value: string): string {
  return value.replace(/[^\d]/g, '').replace(/^0+(?=\d)/, '');
}

function validateWanted(form: WantedFormState): WantedErrors {
  const errors: WantedErrors = {};
  const title = form.title.trim();
  if (!title) errors.title = '请填写求购标题';
  else if (title.length < 2 || title.length > 40) errors.title = '标题长度应为 2–40 个字';
  if (!form.categoryId) errors.categoryId = '请选择求购分类';
  if (form.description.length > 500) errors.description = '描述最多 500 个字';
  const min = form.budgetMin.trim() === '' ? null : Number(form.budgetMin);
  const max = form.budgetMax.trim() === '' ? null : Number(form.budgetMax);
  if (min !== null && (!Number.isInteger(min) || min < 0 || min > 99999)) {
    errors.budgetMin = '预算应为 0–99999 的整数';
  }
  if (max !== null && (!Number.isInteger(max) || max < 0 || max > 99999)) {
    errors.budgetMax = '预算应为 0–99999 的整数';
  }
  if (min !== null && max !== null && Number.isFinite(min) && Number.isFinite(max) && min > max) {
    errors.budgetMax = '最高预算不能低于最低预算';
  }
  return errors;
}

export interface WantedModalProps {
  /** `null` → create, a post → edit. The parent mounts this component fresh each time. */
  wanted: WantedPost | null;
  categories: Category[];
  categoriesLoading: boolean;
  categoriesError: string;
  onRetryCategories: () => void;
  onClose: () => void;
  onSaved: (wanted: WantedPost, mode: 'create' | 'edit') => void;
}

export function WantedModal({
  wanted,
  categories,
  categoriesLoading,
  categoriesError,
  onRetryCategories,
  onClose,
  onSaved,
}: WantedModalProps) {
  const mode: 'create' | 'edit' = wanted ? 'edit' : 'create';
  const [form, setForm] = useState<WantedFormState>(() => formFromWanted(wanted));
  const [errors, setErrors] = useState<WantedErrors>({});
  const [submitError, setSubmitError] = useState('');
  const [saving, setSaving] = useState(false);
  const savingRef = useRef(false);
  const titleRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    savingRef.current = saving;
  }, [saving]);

  const handleClose = useCallback(() => {
    if (!savingRef.current) onClose();
  }, [onClose]);

  useFocusTrap(true, titleRef);

  // If the category list is empty while editing, fall back to the post's own category.
  const categoryOptions =
    categories.length > 0 ? categories : wanted ? [wanted.category] : [];
  const categoryUnavailable = categoryOptions.length === 0;

  function updateField<K extends keyof WantedFormState>(key: K, value: WantedFormState[K]) {
    setForm((prev) => ({ ...prev, [key]: value }));
    setErrors((prev) => {
      const next: WantedErrors = { ...prev };
      if (key === 'budgetMin' || key === 'budgetMax') {
        next.budgetMin = undefined;
        next.budgetMax = undefined;
      } else if (key !== 'campus') {
        next[key as WantedField] = undefined;
      }
      return next;
    });
    if (submitError) setSubmitError('');
  }

  function focusField(field: WantedField) {
    const el = document.getElementById(FIELD_IDS[field]);
    if (!el) return;
    el.focus({ preventScroll: true });
    el.scrollIntoView({ block: 'center', behavior: 'smooth' });
  }

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (saving) return;
    const next = validateWanted(form);
    setErrors(next);
    const first = FIELD_ORDER.find((field) => next[field]);
    if (first) {
      setSubmitError('');
      requestAnimationFrame(() => focusField(first));
      return;
    }
    setSaving(true);
    setSubmitError('');
    try {
      const budgetMin = form.budgetMin.trim() === '' ? null : Number(form.budgetMin);
      const budgetMax = form.budgetMax.trim() === '' ? null : Number(form.budgetMax);
      const payload: WantedPayload = {
        title: form.title.trim(),
        description: form.description.trim(),
        categoryId: Number(form.categoryId),
        budgetMin,
        budgetMax,
        campus: form.campus === '' ? null : (form.campus as Campus),
      };
      let saved: WantedPost;
      if (wanted) {
        const res = await api<{ wanted: WantedPost }>(`/wanted/${wanted.id}`, {
          method: 'PATCH',
          body: payload,
        });
        saved = res.wanted;
        toast.success('求购信息已更新');
      } else {
        const res = await api<{ wanted: WantedPost }>('/wanted', {
          method: 'POST',
          body: payload,
        });
        saved = res.wanted;
        toast.success('求购已发布，期待好物来找你');
      }
      onSaved(saved, mode);
    } catch (err) {
      const message = errorMessage(err);
      setSubmitError(message);
      toast.error(message);
      if (/预算/.test(message)) {
        setErrors((prev) => ({ ...prev, budgetMin: message }));
      } else if (/分类/.test(message)) {
        setErrors((prev) => ({ ...prev, categoryId: message }));
      } else if (/标题/.test(message)) {
        setErrors((prev) => ({ ...prev, title: message }));
      }
    } finally {
      setSaving(false);
    }
  }

  return (
    <Modal
      open
      onClose={handleClose}
      title={mode === 'edit' ? '编辑求购' : '发布求购'}
      description={
        mode === 'edit'
          ? '更新你想找的好物，新的需求会更容易被看见。'
          : '写下你想找的好物，让刚好有闲置的同学看见你。'
      }
      size="lg"
    >
      <form onSubmit={handleSubmit} noValidate className="space-y-4 pb-1">
        <Field
          label={
            <span className="flex w-full items-center justify-between gap-2">
              <span>
                求购标题 <span className="text-crimson-600">*</span>
              </span>
              <span className="text-[10.5px] font-normal tabular-nums text-muted">{form.title.length}/40</span>
            </span>
          }
          htmlFor={FIELD_IDS.title}
          error={errors.title}
        >
          <Input
            id={FIELD_IDS.title}
            ref={titleRef}
            name="wanted-title"
            value={form.title}
            onChange={(event) => updateField('title', event.target.value)}
            placeholder="例如：求购《传播学教程》第 3 版，带笔记也可以"
            maxLength={40}
            autoComplete="off"
            aria-invalid={errors.title ? true : undefined}
          />
        </Field>

        <div className="grid gap-x-4 gap-y-4 sm:grid-cols-2">
          <Field label="求购分类" htmlFor={FIELD_IDS.categoryId} required error={errors.categoryId}>
            <Select
              id={FIELD_IDS.categoryId}
              name="wanted-category"
              value={form.categoryId}
              onChange={(event) => updateField('categoryId', event.target.value)}
              disabled={categoryUnavailable}
              aria-invalid={errors.categoryId ? true : undefined}
            >
              <option value="">
                {categoryUnavailable
                  ? categoriesLoading
                    ? '正在加载分类…'
                    : '暂无可选分类'
                  : '请选择求购分类'}
              </option>
              {categoryOptions.map((category) => (
                <option key={category.id} value={String(category.id)}>
                  {category.name}
                </option>
              ))}
            </Select>
            {categoriesError && categoryUnavailable ? (
              <div className="mt-2 flex items-center justify-between gap-2 rounded-xl border border-crimson-100 bg-crimson-50 px-3 py-2 text-[11.5px] text-crimson-700">
                <span>分类加载失败，请重试。</span>
                <button
                  type="button"
                  onClick={onRetryCategories}
                  disabled={categoriesLoading}
                  className="inline-flex shrink-0 items-center gap-1 font-semibold underline underline-offset-2 disabled:opacity-60"
                >
                  <RefreshCw size={11} className={categoriesLoading ? 'animate-spin' : ''} aria-hidden /> 重新加载
                </button>
              </div>
            ) : null}
          </Field>

          <Field label="意向校区" htmlFor="wanted-campus" hint="选填，不限校区也可以">
            <Select
              id="wanted-campus"
              name="wanted-campus"
              value={form.campus}
              onChange={(event) => updateField('campus', event.target.value)}
            >
              <option value="">不限校区</option>
              {CAMPUSES.map((campus) => (
                <option key={campus} value={campus}>
                  {campus}
                </option>
              ))}
            </Select>
          </Field>
        </div>

        <Field
          label={
            <span className="flex w-full items-center justify-between gap-2">
              <span>补充说明</span>
              <span className="text-[10.5px] font-normal tabular-nums text-muted">
                {form.description.length}/500
              </span>
            </span>
          }
          htmlFor={FIELD_IDS.description}
          error={errors.description}
          hint="选填。写清版本、成色期望、可接受的价格范围和方便交接的时间，会更容易被看见。"
        >
          <Textarea
            id={FIELD_IDS.description}
            name="wanted-description"
            value={form.description}
            onChange={(event) => updateField('description', event.target.value)}
            placeholder="例如：希望是第 3 版或第 4 版，有划重点没关系，价格在 25–35 积分之间都能聊，中关村校区面交。"
            rows={4}
            maxLength={500}
            aria-invalid={errors.description ? true : undefined}
          />
        </Field>

        <fieldset>
          <legend className="field-label">
            预算范围
            <span className="font-normal text-muted">（选填，积分）</span>
          </legend>
          <div className="flex items-start gap-2">
            <Field label="最低预算" htmlFor={FIELD_IDS.budgetMin} error={errors.budgetMin} className="min-w-0 flex-1">
              <div className="relative">
                <Input
                  id={FIELD_IDS.budgetMin}
                  name="wanted-budget-min"
                  value={form.budgetMin}
                  onChange={(event) => updateField('budgetMin', digitsOnly(event.target.value))}
                  placeholder="不限"
                  inputMode="numeric"
                  autoComplete="off"
                  maxLength={5}
                  aria-invalid={errors.budgetMin ? true : undefined}
                  style={{ paddingRight: '2.75rem' }}
                />
                <span className="pointer-events-none absolute right-3 top-1/2 -translate-y-1/2 text-[11px] text-muted">
                  积分
                </span>
              </div>
            </Field>
            <span className="mt-[38px] shrink-0 text-muted" aria-hidden>
              —
            </span>
            <Field label="最高预算" htmlFor={FIELD_IDS.budgetMax} error={errors.budgetMax} className="min-w-0 flex-1">
              <div className="relative">
                <Input
                  id={FIELD_IDS.budgetMax}
                  name="wanted-budget-max"
                  value={form.budgetMax}
                  onChange={(event) => updateField('budgetMax', digitsOnly(event.target.value))}
                  placeholder="不限"
                  inputMode="numeric"
                  autoComplete="off"
                  maxLength={5}
                  aria-invalid={errors.budgetMax ? true : undefined}
                  style={{ paddingRight: '2.75rem' }}
                />
                <span className="pointer-events-none absolute right-3 top-1/2 -translate-y-1/2 text-[11px] text-muted">
                  积分
                </span>
              </div>
            </Field>
          </div>
          <p className="field-hint">两项都可以留空，表示「预算面议」；只填一项也可以。</p>
        </fieldset>

        <div className="flex items-start gap-2 rounded-2xl border border-line bg-cream/60 px-3.5 py-2.5 text-[11.5px] leading-relaxed text-ink-soft/80">
          <Info size={13} className="mt-0.5 shrink-0 text-muted" aria-hidden />
          <span>
            发布后会展示在求购墙（仅「求购中」的帖子公开）。收到合适的好物后，记得回到「我的求购」标记「已收到」。
          </span>
        </div>

        {submitError ? (
          <div role="alert" className="animate-fade-in">
            <Alert tone="error">
              <p className="font-semibold">提交没有成功</p>
              <p className="mt-0.5">{submitError}</p>
            </Alert>
          </div>
        ) : null}

        <div className="flex flex-col-reverse gap-2 pt-1 sm:flex-row sm:justify-end">
          <Button
            type="button"
            variant="secondary"
            onClick={handleClose}
            disabled={saving}
            className="min-h-11 w-full sm:w-auto"
          >
            取消
          </Button>
          <Button
            type="submit"
            variant="primary"
            loading={saving}
            icon={!saving ? mode === 'edit' ? <Check size={15} /> : <Send size={15} /> : undefined}
            className="min-h-11 w-full sm:w-auto"
          >
            {saving ? (mode === 'edit' ? '保存中…' : '发布中…') : mode === 'edit' ? '保存修改' : '发布求购'}
          </Button>
        </div>
      </form>
    </Modal>
  );
}
