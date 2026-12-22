import { useCallback, useEffect, useRef, type ReactNode } from 'react';
import { Alert, Button, Modal } from '@/components/ui';
import { useFocusTrap } from './useFocusTrap';

export interface ConfirmDialogProps {
  open: boolean;
  title: string;
  description?: ReactNode;
  children?: ReactNode;
  confirmLabel?: string;
  cancelLabel?: string;
  tone?: 'danger' | 'primary';
  loading?: boolean;
  error?: string;
  onConfirm: () => void;
  onClose: () => void;
}

/**
 * Small confirmation dialog built on the shared Modal.
 * - initial focus lands on the safe choice (Cancel), and Tab stays trapped;
 * - Escape / backdrop clicks are ignored while a mutation is in flight;
 * - `onClose` is kept stable internally so the shared Modal never steals focus mid-typing.
 */
export function ConfirmDialog({
  open,
  title,
  description,
  children,
  confirmLabel = '确认',
  cancelLabel = '取消',
  tone = 'danger',
  loading = false,
  error,
  onConfirm,
  onClose,
}: ConfirmDialogProps) {
  const cancelRef = useRef<HTMLButtonElement>(null);
  const loadingRef = useRef(loading);

  useEffect(() => {
    loadingRef.current = loading;
  }, [loading]);

  const handleClose = useCallback(() => {
    if (!loadingRef.current) onClose();
  }, [onClose]);

  useFocusTrap(open, cancelRef);

  return (
    <Modal
      open={open}
      onClose={handleClose}
      title={title}
      description={description}
      size="sm"
      hideClose
      footer={
        <>
          <Button
            ref={cancelRef}
            variant="secondary"
            onClick={handleClose}
            disabled={loading}
            className="min-h-10 flex-1 sm:flex-none"
          >
            {cancelLabel}
          </Button>
          <Button
            variant={tone === 'danger' ? 'danger' : 'primary'}
            loading={loading}
            onClick={onConfirm}
            className="min-h-10 flex-1 sm:flex-none"
          >
            {confirmLabel}
          </Button>
        </>
      }
    >
      <div className="pb-1">
        {children}
        {error ? (
          <div role="alert" className="mt-3 animate-fade-in">
            <Alert tone="error">{error}</Alert>
          </div>
        ) : null}
        {tone === 'danger' ? (
          <p className="mt-3 text-[11.5px] leading-relaxed text-muted">此操作无法撤销，请确认后再继续。</p>
        ) : null}
      </div>
    </Modal>
  );
}
