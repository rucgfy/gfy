import { useEffect, useState, type FormEvent } from 'react';
import { Coins, Lightbulb } from 'lucide-react';
import { toast } from 'sonner';
import type { Category, WantedPayload, WantedPost } from '@shared/types';
import { Alert, Button, Field, Input, Modal, Select, Textarea } from '@/components/ui';
import { api, errorMessage } from '@/lib/api';
import { formatPoints } from '@/lib/format';

export interface WantedFormModalProps {
  open: boolean;
  onClose: () => void;
  categories: Category[];
  campuses: string[];
  editing: WantedPost | null;
  onSaved: (wanted: WantedPost, isEdit: boolean) => void;
}

interface FieldErrors {
  title?: string;
  categoryId?: string;
  description?: string;
  budgetMin?: string;
  budgetMax?: string;
}

const FORM_ID = 'wanted-form';

/** Publish (POST /wanted) and edit (PATCH /wanted/:id) share this dialog. */
export function WantedFormModal({ open, onClose, categories, campuses, editing, onSaved }: WantedFormModalProps) {
  const [title, setTitle] = useState('');
  const [categoryId, setCategoryId] = useState('');
  const [description, setDescription] = useState('');
  const [budgetMin, setBudgetMin] = useState('');
  const [budgetMax, setBudgetMax] = useState('');
  const [campus, setCampus] = useState('');
  const [errors, setErrors] = useState<FieldErrors>({});
  const [submitError, setSubmitError] = useState('');
  const [submitting, setSubmitting] = useState(false);

  useEffect(() => {
    if (!open) return;
    setTitle(editing?.title ?? '');
    setCategoryId(editing ? String(editing.categoryId) : categories[0] ? String(categories[0].id) : '');
    setDescription(editing?.description ?? '');
    setBudgetMin(editing?.budgetMin != null ? String(editing.budgetMin) : '');
    setBudgetMax(editing?.budgetMax != null ? String(editing.budgetMax) : '');
    setCampus(editing?.campus ?? '');
    setErrors({});
    setSubmitError('');
    setSubmitting(false);
  }, [open, editing, categories]);

  function clearError(key: keyof FieldErrors) {
    setErrors((prev) => {
      if (!prev[key]) return prev;
      const next = { ...prev };
      delete next[key];
      return next;
    });
    if (submitError) setSubmitError('');
  }

  function validate(): { errors: FieldErrors; payload?: WantedPayload } {
    const next: FieldErrors = {};
    const cleanTitle = title.trim();
    if (cleanTitle.length < 2 || cleanTitle.length > 40) next.title = '求购标题需为 2–40 个字';

    if (!categoryId || !categories.some((cat) => String(cat.id) === categoryId)) {
      next.categoryId = '请选择求购分类';
    }

    const cleanDesc = description.trim();
    if (cleanDesc.length < 5) next.description = '请简单描述一下你想要的物品（至少 5 个字）';
    else if (cleanDesc.length > 500) next.description = '描述不能超过 500 个字';

    const minRaw = budgetMin.trim();
    const maxRaw = budgetMax.trim();
    let minVal: number | null = null;
    let maxVal: number | null = null;
    if (minRaw !== '') {
      if (!/^\d+$/.test(minRaw) || Number(minRaw) > 99999) next.budgetMin = '请填写 0–99999 的整数积分';
      else minVal = Number(minRaw);
    }
    if (maxRaw !== '') {
      if (!/^\d+$/.test(maxRaw) || Number(maxRaw) > 99999) next.budgetMax = '请填写 0–99999 的整数积分';
      else maxVal = Number(maxRaw);
    }
    if (!next.budgetMin && !next.budgetMax && minVal != null && maxVal != null && minVal > maxVal) {
      next.budgetMax = '最高预算不能低于最低预算';
    }

    if (Object.keys(next).length > 0) return { errors: next };
    const payload: WantedPayload = {
      title: cleanTitle,
      description: cleanDesc,
      categoryId: Number(categoryId),
      budgetMin: minVal,
      budgetMax: maxVal,
      campus: campus ? (campus as WantedPost['campus']) : null,
    };
    return { errors: {}, payload };
  }

  async function handleSubmit(e: FormEvent) {
    e.preventDefault();
    if (submitting) return;
    const result = validate();
    if (!result.payload) {
      setErrors(result.errors);
      return;
    }
    setSubmitting(true);
    setSubmitError('');
    try {
      const res = editing
        ? await api<{ wanted: WantedPost }>(`/wanted/${editing.id}`, { method: 'PATCH', body: result.payload })
        : await api<{ wanted: WantedPost }>('/wanted', { method: 'POST', body: result.payload });
      toast.success(editing ? '求购信息已更新' : '求购已发布，期待好物找上门');
      onSaved(res.wanted, Boolean(editing));
      onClose();
    } catch (err) {
      const msg = errorMessage(err);
      setSubmitError(msg);
      toast.error(msg);
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <Modal
      open={open}
      onClose={submitting ? () => undefined : onClose}
      title={editing ? '编辑求购' : '发布一条求购'}
      description={
        editing
          ? '更新你想要的物品信息，让更合适的同学看见。'
          : '写下你想要的物品和预算，让刚好拥有它的人主动来找你。'
      }
      size="lg"
      footer={
        <>
          <Button variant="ghost" onClick={onClose} disabled={submitting}>
            取消
          </Button>
          <Button type="submit" form={FORM_ID} loading={submitting} icon={<Coins size={15} />}>
            {submitting ? (editing ? '正在保存…' : '正在发布…') : editing ? '保存修改' : '发布求购'}
          </Button>
        </>
      }
    >
      <form id={FORM_ID} onSubmit={handleSubmit} noValidate className="space-y-4 py-1">
        <Field
          label="求购标题"
          htmlFor="wanted-title"
          required
          error={errors.title}
          hint={`写清楚物品名称或型号，${title.length} / 40 字`}
        >
          <Input
            id="wanted-title"
            value={title}
            onChange={(e) => {
              setTitle(e.target.value.slice(0, 40));
              clearError('title');
            }}
            placeholder="例如：求购 2025 考研英语一真题 + 解析"
            maxLength={40}
            autoComplete="off"
          />
        </Field>

        <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
          <Field label="物品分类" htmlFor="wanted-category" required error={errors.categoryId}>
            <Select
              id="wanted-category"
              value={categoryId}
              onChange={(e) => {
                setCategoryId(e.target.value);
                clearError('categoryId');
              }}
            >
              {categories.length === 0 ? <option value="">分类加载中…</option> : null}
              {categories.map((cat) => (
                <option key={cat.id} value={String(cat.id)}>
                  {cat.name}
                </option>
              ))}
            </Select>
          </Field>
          <Field label="期望校区" htmlFor="wanted-campus" hint="选填，不选表示校区不限">
            <Select
              id="wanted-campus"
              value={campus}
              onChange={(e) => setCampus(e.target.value)}
            >
              <option value="">不限校区</option>
              {campuses.map((item) => (
                <option key={item} value={item}>
                  {item}
                </option>
              ))}
            </Select>
          </Field>
        </div>

        <Field
          label="求购描述"
          htmlFor="wanted-description"
          required
          error={errors.description}
          hint={`说说版本、成色要求、期望面交方式等，方便对方判断。${description.length} / 500 字`}
        >
          <Textarea
            id="wanted-description"
            value={description}
            onChange={(e) => {
              setDescription(e.target.value.slice(0, 500));
              clearError('description');
            }}
            rows={4}
            maxLength={500}
            placeholder="例如：希望是 2024 或 2025 版，有笔记也可以；可约在中关村校区图书馆南门面交。"
          />
        </Field>

        <div>
          <div className="mb-1.5 flex flex-wrap items-center justify-between gap-2">
            <span className="text-[12.5px] font-semibold text-ink-soft">预算区间</span>
            <span className="text-[11px] text-muted">选填 · 两项都留空表示「预算面议」</span>
          </div>
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            <Field htmlFor="wanted-budget-min" error={errors.budgetMin} hint="只填一项也可以">
              <div className="relative">
                <Input
                  id="wanted-budget-min"
                  value={budgetMin}
                  onChange={(e) => {
                    setBudgetMin(e.target.value.replace(/[^\d]/g, '').slice(0, 5));
                    clearError('budgetMin');
                    clearError('budgetMax');
                  }}
                  inputMode="numeric"
                  placeholder="最低预算，如 50"
                  className="pr-12 tabular-nums"
                  aria-label="最低预算（积分）"
                />
                <span className="pointer-events-none absolute right-3.5 top-1/2 -translate-y-1/2 text-[11px] text-muted">积分</span>
              </div>
            </Field>
            <Field htmlFor="wanted-budget-max" error={errors.budgetMax} hint="最高不超过 99999 积分">
              <div className="relative">
                <Input
                  id="wanted-budget-max"
                  value={budgetMax}
                  onChange={(e) => {
                    setBudgetMax(e.target.value.replace(/[^\d]/g, '').slice(0, 5));
                    clearError('budgetMax');
                    clearError('budgetMin');
                  }}
                  inputMode="numeric"
                  placeholder="最高预算，如 150"
                  className="pr-12 tabular-nums"
                  aria-label="最高预算（积分）"
                />
                <span className="pointer-events-none absolute right-3.5 top-1/2 -translate-y-1/2 text-[11px] text-muted">积分</span>
              </div>
            </Field>
          </div>
          {budgetMin || budgetMax ? (
            <div className="mt-2 flex flex-wrap items-center gap-1.5 text-[11px] text-muted">
              <Coins size={12} className="text-gold" aria-hidden />
              预计预算：
              <span className="font-semibold text-ink-soft">
                {budgetMin && budgetMax
                  ? `${formatPoints(Number(budgetMin) || 0)} – ${formatPoints(Number(budgetMax) || 0)} 积分`
                  : budgetMin
                    ? `${formatPoints(Number(budgetMin) || 0)} 积分起`
                    : `${formatPoints(Number(budgetMax) || 0)} 积分以内`}
              </span>
            </div>
          ) : null}
        </div>

        <div className="flex items-start gap-2.5 rounded-2xl border border-line/70 bg-cream/60 px-3.5 py-3 text-[11px] leading-relaxed text-muted">
          <Lightbulb size={14} className="mt-0.5 shrink-0 text-gold" aria-hidden />
          <p>
            发布后会立即出现在求购墙；你可以随时在求购墙「我的求购」里编辑、标记已收到或关闭。请勿发布违禁物品或虚假信息。
          </p>
        </div>

        {submitError ? (
          <div role="alert">
            <Alert tone="error">{submitError}</Alert>
          </div>
        ) : null}
      </form>
    </Modal>
  );
}
