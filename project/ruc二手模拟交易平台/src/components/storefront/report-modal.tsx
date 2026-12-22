import { useEffect, useState } from 'react';
import { Flag, ShieldAlert } from 'lucide-react';
import { toast } from 'sonner';
import { REPORT_REASONS } from '@shared/constants';
import { Button, Field, Modal, Textarea } from '@/components/ui';
import { api, errorMessage } from '@/lib/api';
import { cn } from '@/lib/cn';

export interface ReportModalProps {
  open: boolean;
  onClose: () => void;
  targetType: 'listing' | 'user';
  targetId: number;
  targetName?: string;
}

/**
 * Shared report dialog used by the listing detail page and the public profile
 * page. Submits POST /api/reports with a reason + optional description.
 */
export function ReportModal({ open, onClose, targetType, targetId, targetName }: ReportModalProps) {
  const [reason, setReason] = useState('');
  const [description, setDescription] = useState('');
  const [error, setError] = useState('');
  const [submitting, setSubmitting] = useState(false);

  useEffect(() => {
    if (!open) return;
    setReason('');
    setDescription('');
    setError('');
    setSubmitting(false);
  }, [open, targetType, targetId]);

  async function handleSubmit() {
    if (submitting) return;
    if (!reason) {
      setError('请选择一个举报原因');
      return;
    }
    if (description.length > 500) {
      setError('补充说明不能超过 500 个字');
      return;
    }
    setSubmitting(true);
    setError('');
    try {
      await api('/reports', {
        method: 'POST',
        body: { targetType, targetId, reason, description: description.trim() },
      });
      toast.success('举报已提交，管理员会尽快核查');
      onClose();
    } catch (err) {
      const msg = errorMessage(err);
      setError(msg);
      toast.error(msg);
    } finally {
      setSubmitting(false);
    }
  }

  const label = targetType === 'listing' ? '商品' : '用户';

  return (
    <Modal
      open={open}
      onClose={submitting ? () => undefined : onClose}
      title={`举报${label}`}
      description="感谢你一起维护校园交易的信任感。管理员会认真核查每一条举报。"
      size="md"
      footer={
        <>
          <Button variant="ghost" onClick={onClose} disabled={submitting}>
            取消
          </Button>
          <Button variant="danger" onClick={() => void handleSubmit()} loading={submitting} icon={<Flag size={15} />}>
            提交举报
          </Button>
        </>
      }
    >
      <div className="space-y-5 py-1">
        <div className="flex items-start gap-3 rounded-2xl border border-line/80 bg-cream/60 px-4 py-3.5">
          <span className="mt-0.5 grid h-8 w-8 shrink-0 place-items-center rounded-xl bg-crimson-50 text-crimson-700">
            <ShieldAlert size={16} />
          </span>
          <div className="min-w-0 text-[12.5px] leading-relaxed">
            <p className="text-muted">举报对象</p>
            <p className="mt-0.5 truncate font-medium text-ink">
              {label}「{targetName || `#${targetId}`}」
            </p>
          </div>
        </div>

        <Field label="举报原因" required error={error && !reason ? error : undefined}>
          <div className="grid grid-cols-1 gap-2 sm:grid-cols-2" role="group" aria-label="举报原因">
            {REPORT_REASONS.map((item) => {
              const active = reason === item;
              return (
                <button
                  key={item}
                  type="button"
                  onClick={() => {
                    setReason(item);
                    if (error) setError('');
                  }}
                  aria-pressed={active}
                  className={cn(
                    'flex min-h-[42px] items-center justify-between gap-2 rounded-xl border px-3 py-2 text-left text-[12.5px] transition-all',
                    active
                      ? 'border-crimson-500 bg-crimson-50 font-semibold text-crimson-800 shadow-[inset_0_0_0_1px_rgba(155,28,44,.25)]'
                      : 'border-line bg-card text-ink-soft hover:border-line-strong hover:bg-cream',
                  )}
                >
                  {item}
                  <span
                    className={cn(
                      'h-3.5 w-3.5 shrink-0 rounded-full border transition-all',
                      active ? 'border-[5px] border-crimson-600 bg-white' : 'border-line-strong bg-white',
                    )}
                    aria-hidden
                  />
                </button>
              );
            })}
          </div>
        </Field>

        <Field
          label="补充说明"
          htmlFor="report-description"
          hint={`选填，最多 500 字 · 已写 ${description.length} 字`}
        >
          <Textarea
            id="report-description"
            value={description}
            onChange={(e) => {
              setDescription(e.target.value);
              if (error) setError('');
            }}
            maxLength={500}
            rows={4}
            placeholder="请具体描述问题，例如：收到的物品与图片/描述不符、卖家要求站外交易等。"
          />
        </Field>

        {error ? (
          <p className="rounded-xl bg-crimson-50 px-3.5 py-2.5 text-[12px] leading-relaxed text-crimson-700" role="alert">
            {error}
          </p>
        ) : null}

        <p className="text-[11px] leading-relaxed text-muted">
          请如实填写。恶意举报或重复举报不会加速处理；如果正在交易中遇到问题，也可以在订单详情发起售后纠纷。
        </p>
      </div>
    </Modal>
  );
}