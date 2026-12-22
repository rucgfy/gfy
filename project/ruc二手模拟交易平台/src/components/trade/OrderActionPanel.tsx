import { Link } from 'react-router-dom';
import type { LucideIcon } from 'lucide-react';
import {
  ArrowRight,
  CheckCircle2,
  Clock,
  Handshake,
  MessageCircle,
  RotateCcw,
  Scale,
  ScanLine,
  ShieldAlert,
  ShoppingBag,
  Sparkles,
  Star,
  Wallet,
  X,
} from 'lucide-react';
import type { OrderDetail } from '@shared/types';
import { Button } from '@/components/ui';
import { cn } from '@/lib/cn';
import type { OrderModalKind } from './order-meta';

interface OrderActionPanelProps {
  order: OrderDetail;
  onOpen: (kind: OrderModalKind) => void;
  onContact: () => void;
  contacting: boolean;
  className?: string;
}

interface PanelCopy {
  header: string;
  hint: string;
  icon: LucideIcon;
}

function getPanelCopy(order: OrderDetail): PanelCopy {
  const isBuyer = order.role === 'buyer';
  switch (order.status) {
    case 'pending_payment':
      return isBuyer
        ? { header: '完成支付，锁定好物', hint: '支付后积分由平台托管，不会直接打给卖家。', icon: Wallet }
        : { header: '等待买家支付', hint: '买家完成支付后会通知你；也可以先取消这笔订单。', icon: Clock };
    case 'pending_handover':
      return isBuyer
        ? { header: '当面验货，出示交接码', hint: '让卖家输入交接码确认交付；确认收到物品后再确认收货。', icon: Handshake }
        : { header: '验货后输入交接码', hint: '确认交接后订单进入待确认，等待买家确认收货。', icon: ScanLine };
    case 'pending_confirm':
      return isBuyer
        ? { header: '确认收货，完成这笔流转', hint: '确认后托管积分将结算给卖家，操作不可撤销。', icon: CheckCircle2 }
        : { header: '等待买家确认收货', hint: '买家确认或倒计时结束后，积分会自动结算到你的账户。', icon: Clock };
    case 'disputed':
      return { header: '等待平台仲裁', hint: '订单已进入纠纷处理，托管积分保持冻结，请留意站内通知。', icon: Scale };
    case 'completed':
      return {
        header: '交易已完成',
        hint: order.canReview ? '为这次流转留下真实评价，帮助更多同学安心选择。' : '积分已结算完成，感谢你让好物再走一程。',
        icon: order.canReview ? Sparkles : CheckCircle2,
      };
    case 'refunded':
      return { header: '订单已关闭', hint: '平台已裁定退款，托管积分已全额退回买家。', icon: RotateCcw };
    case 'cancelled':
    default:
      return { header: '订单已关闭', hint: '订单已取消，商品已重新上架，可以重新选购或逛逛其他好物。', icon: RotateCcw };
  }
}

const WIDE = 'min-h-[44px] w-full justify-center';
const HALF = 'min-h-[42px] w-full justify-center px-2.5';

export function OrderActionPanel({ order, onOpen, onContact, contacting, className }: OrderActionPanelProps) {
  const isBuyer = order.role === 'buyer';
  const otherWord = isBuyer ? '卖家' : '买家';
  const copy = getPanelCopy(order);
  const Icon = copy.icon;
  const canContact = ['pending_payment', 'pending_handover', 'pending_confirm', 'completed'].includes(order.status);

  const contactButton = canContact ? (
    <Button
      variant={order.status === 'completed' && !order.canReview ? 'primary' : 'secondary'}
      className={WIDE}
      icon={<MessageCircle size={16} />}
      onClick={onContact}
      loading={contacting}
      disabled={contacting}
    >
      {contacting ? '正在打开会话…' : `联系${otherWord}`}
    </Button>
  ) : null;

  return (
    <section aria-label="订单操作" className={cn('card overflow-hidden', className)}>
      <div className="relative border-b border-line/70 bg-gradient-to-r from-cream/90 via-cream/40 to-transparent px-5 py-4">
        <div className="flex items-start gap-3">
          <span className="grid h-10 w-10 shrink-0 place-items-center rounded-[14px] bg-crimson-50 text-crimson-700">
            <Icon size={18} strokeWidth={1.9} aria-hidden />
          </span>
          <div className="min-w-0">
            <p className="eyebrow no-rule text-[10px]">NEXT STEP · 下一步</p>
            <h2 className="mt-0.5 font-serif text-[18px] font-bold leading-snug text-ink">{copy.header}</h2>
          </div>
        </div>
        <p className="mt-2.5 text-xs leading-relaxed text-muted">{copy.hint}</p>
      </div>

      <div className="space-y-2.5 p-4 sm:p-5">
        {order.status === 'pending_payment' && isBuyer ? (
          <>
            <Button className={WIDE} icon={<Wallet size={16} />} onClick={() => onOpen('pay')}>
              支付积分
            </Button>
            {contactButton}
            <Button variant="ghost" className={cn(WIDE, 'min-h-[42px] text-muted')} icon={<X size={15} />} onClick={() => onOpen('cancel')}>
              取消订单
            </Button>
          </>
        ) : null}

        {order.status === 'pending_payment' && !isBuyer ? (
          <>
            <div className="flex items-start gap-2.5 rounded-2xl border border-gold-soft bg-gold-soft/40 px-3.5 py-3 text-xs leading-relaxed text-[#765627]">
              <Clock size={15} className="mt-0.5 shrink-0" aria-hidden />
              <span>等待买家完成支付。超过支付时限，订单会自动取消并释放商品。</span>
            </div>
            {contactButton}
            <Button variant="ghost" className={cn(WIDE, 'min-h-[42px] text-muted')} icon={<X size={15} />} onClick={() => onOpen('cancel')}>
              取消订单
            </Button>
          </>
        ) : null}

        {order.status === 'pending_handover' && isBuyer ? (
          <>
            <Button className={WIDE} icon={<CheckCircle2 size={16} />} onClick={() => onOpen('confirm')}>
              确认收货
            </Button>
            {contactButton}
            <div className="grid grid-cols-2 gap-2">
              <Button variant="outline" className={HALF} icon={<ShieldAlert size={15} />} onClick={() => onOpen('dispute')}>
                申请售后
              </Button>
              <Button variant="ghost" className={cn(HALF, 'text-muted')} icon={<X size={15} />} onClick={() => onOpen('cancel')}>
                取消订单
              </Button>
            </div>
            <p className="pt-0.5 text-center text-[11px] leading-relaxed text-muted">
              还没当面交接？请先让卖家输入交接码确认交付。
            </p>
          </>
        ) : null}

        {order.status === 'pending_handover' && !isBuyer ? (
          <>
            <Button className={WIDE} icon={<ScanLine size={16} />} onClick={() => onOpen('handover')}>
              输入交接码确认交付
            </Button>
            {contactButton}
            <div className="grid grid-cols-2 gap-2">
              <Button variant="outline" className={HALF} icon={<ShieldAlert size={15} />} onClick={() => onOpen('dispute')}>
                申请售后
              </Button>
              <Button variant="ghost" className={cn(HALF, 'text-muted')} icon={<X size={15} />} onClick={() => onOpen('cancel')}>
                取消订单
              </Button>
            </div>
          </>
        ) : null}

        {order.status === 'pending_confirm' && isBuyer ? (
          <>
            <Button className={WIDE} icon={<CheckCircle2 size={16} />} onClick={() => onOpen('confirm')}>
              确认收货
            </Button>
            {contactButton}
            <Button variant="outline" className={cn(WIDE, 'min-h-[42px]')} icon={<ShieldAlert size={15} />} onClick={() => onOpen('dispute')}>
              申请售后
            </Button>
          </>
        ) : null}

        {order.status === 'pending_confirm' && !isBuyer ? (
          <>
            <div className="flex items-start gap-2.5 rounded-2xl border border-sky-soft bg-sky-soft/50 px-3.5 py-3 text-xs leading-relaxed text-sky">
              <Clock size={15} className="mt-0.5 shrink-0" aria-hidden />
              <span>等待买家确认收货。超过自动确认时间后，系统会自动结算积分到你的账户。</span>
            </div>
            {contactButton}
            <Button variant="outline" className={cn(WIDE, 'min-h-[42px]')} icon={<ShieldAlert size={15} />} onClick={() => onOpen('dispute')}>
              申请售后
            </Button>
          </>
        ) : null}

        {order.status === 'disputed' ? (
          <div className="rounded-2xl border border-crimson-100 bg-crimson-50/50 px-4 py-5 text-center">
            <span className="mx-auto grid h-11 w-11 place-items-center rounded-full border border-crimson-200 bg-card text-crimson-700">
              <Scale size={19} aria-hidden />
            </span>
            <p className="mt-2.5 font-serif text-[15px] font-bold text-ink">等待管理员仲裁</p>
            <p className="mt-1.5 text-xs leading-relaxed text-muted">
              托管积分保持冻结，处理结果会通过站内通知告知。
              <br />
              纠纷原因与说明可在左侧「售后记录」中查看。
            </p>
          </div>
        ) : null}

        {order.status === 'completed' ? (
          <>
            {order.canReview ? (
              <>
                <Button className={WIDE} icon={<Star size={16} />} onClick={() => onOpen('review')}>
                  评价{otherWord}
                </Button>
                {contactButton}
              </>
            ) : (
              <>
                {contactButton}
                <div className="flex items-start gap-2 rounded-2xl bg-sage-soft/50 px-3.5 py-3 text-xs leading-relaxed text-sage">
                  <CheckCircle2 size={15} className="mt-0.5 shrink-0" aria-hidden />
                  <span>交易已结算完成。感谢你的认真对待，让好物在校园里再走一程。</span>
                </div>
              </>
            )}
            <Link to="/browse" className="btn btn-ghost min-h-[42px] w-full justify-center text-ink-soft">
              继续逛逛
              <ArrowRight size={14} aria-hidden />
            </Link>
          </>
        ) : null}

        {order.status === 'cancelled' || order.status === 'refunded' ? (
          <>
            {order.listing.status === 'active' ? (
              <Link to={`/item/${order.listing.id}`} className="btn btn-primary min-h-[44px] w-full justify-center">
                <ShoppingBag size={15} aria-hidden />
                重新选购这件好物
              </Link>
            ) : null}
            <Link
              to="/browse"
              className={cn(
                'btn min-h-[42px] w-full justify-center',
                order.listing.status === 'active' ? 'btn-secondary' : 'btn-primary',
              )}
            >
              去逛其他好物
              <ArrowRight size={14} aria-hidden />
            </Link>
          </>
        ) : null}
      </div>
    </section>
  );
}
