import type { LucideIcon } from 'lucide-react';
import {
  BadgeCheck,
  CircleDot,
  Handshake,
  Hourglass,
  ReceiptText,
  RotateCcw,
  ShieldAlert,
  ShieldCheck,
  XCircle,
} from 'lucide-react';
import type { OrderRole } from '@shared/types';
import type { OrderDetail, OrderEvent, PublicUser } from '@shared/types';

export type OrderModalKind = 'pay' | 'cancel' | 'handover' | 'confirm' | 'dispute' | 'review';

export const ORDER_MODAL_KINDS: OrderModalKind[] = ['pay', 'cancel', 'handover', 'confirm', 'dispute', 'review'];

/** Whether a modal still makes sense for the order's current state. */
export function isActionAllowed(kind: OrderModalKind, order: OrderDetail): boolean {
  const isBuyer = order.role === 'buyer';
  switch (kind) {
    case 'pay':
      return order.status === 'pending_payment' && isBuyer;
    case 'cancel':
      return order.status === 'pending_payment' || order.status === 'pending_handover';
    case 'handover':
      return order.status === 'pending_handover' && !isBuyer;
    case 'confirm':
      return (order.status === 'pending_handover' || order.status === 'pending_confirm') && isBuyer;
    case 'dispute':
      return (order.status === 'pending_handover' || order.status === 'pending_confirm') && !order.dispute;
    case 'review':
      return order.status === 'completed' && order.canReview;
    default:
      return false;
  }
}

export function getCounterparty(order: Pick<OrderDetail, 'role' | 'buyer' | 'seller'>): PublicUser {
  return order.role === 'buyer' ? order.seller : order.buyer;
}

export function getRoleWord(role: OrderRole): string {
  return role === 'buyer' ? '买家' : '卖家';
}

/* -------------------------------------------------------------------------- */
/* Hero copy                                                                  */
/* -------------------------------------------------------------------------- */

export function getOrderGuidance(order: Pick<OrderDetail, 'status' | 'role' | 'paidAt'>): {
  title: string;
  description: string;
} {
  const isBuyer = order.role === 'buyer';
  switch (order.status) {
    case 'pending_payment':
      return isBuyer
        ? {
            title: '还差最后一步，完成支付',
            description:
              '请在支付时限内完成支付。支付后积分会进入平台托管，不会直接打给卖家；取消或超时则原路退回，不产生任何扣款。',
          }
        : {
            title: '买家已下单，等待完成支付',
            description:
              '买家付款后，订单会进入待交接，我们会第一时间通知你。若超过支付时限，订单会自动取消并释放商品。',
          };
    case 'pending_handover':
      return isBuyer
        ? {
            title: '积分已托管，等待当面交接',
            description:
              '请向卖家出示下方 6 位交接码，由卖家验货后输入确认。确认收到物品且验货无误后，再确认收货；有疑问可先申请售后。',
          }
        : {
            title: '买家已付款，等待当面交接',
            description:
              '请与买家当面验货后，再输入买家出示的 6 位交接码确认交付。确认后订单进入待确认，买家确认或到期后积分将自动结算。',
          };
    case 'pending_confirm':
      return isBuyer
        ? {
            title: '卖家已确认交接，请确认收货',
            description:
              '确认后，托管的积分将立即结算给卖家，且不可撤销。若对物品有疑问，请先申请售后；超过自动确认时间未操作，系统会自动确认收货。',
          }
        : {
            title: '已确认交接，等待买家确认收货',
            description:
              '买家确认收货，或倒计时结束后系统自动确认，积分会扣除 2% 平台服务费后结算到你的可用余额。',
          };
    case 'disputed':
      return {
        title: '订单进入纠纷处理，等待平台仲裁',
        description: '托管积分将保持冻结，管理员会结合双方说明与凭证核实处理。请留意站内通知，耐心等待处理结果。',
      };
    case 'completed':
      return isBuyer
        ? {
            title: '交易已完成，积分已结算',
            description: '感谢你让好物在校园里再走一程。为卖家留下真实评价，能帮助更多同学安心做出选择。',
          }
        : {
            title: '交易已完成，积分已到账',
            description: '本次成交积分在扣除 2% 平台服务费后已结算至你的可用余额。为买家留下评价，让认真交接被看见。',
          };
    case 'cancelled':
      return {
        title: '订单已取消',
        description: order.paidAt
          ? '订单在交接前取消，托管的积分已全额退回买家可用余额，商品已重新上架。'
          : '订单在支付前已取消，未产生任何积分变动，商品已重新上架。',
      };
    case 'refunded':
      return {
        title: '售后已裁定退款',
        description: '平台已核实并裁定退款，托管的积分已全额退回买家可用余额，商品已重新上架。',
      };
    default:
      return { title: '订单详情', description: '查看这笔订单的流转记录。' };
  }
}

/* -------------------------------------------------------------------------- */
/* Progress rail                                                              */
/* -------------------------------------------------------------------------- */

export const ORDER_STEPS: { label: string; icon: LucideIcon }[] = [
  { label: '发起订单', icon: ReceiptText },
  { label: '支付托管', icon: ShieldCheck },
  { label: '交接确认', icon: Handshake },
  { label: '完成结算', icon: BadgeCheck },
];

export function getOrderProgress(
  order: Pick<OrderDetail, 'status' | 'handedOverAt'>,
): { done: number; active: number; paused: boolean } {
  switch (order.status) {
    case 'pending_payment':
      return { done: 1, active: 1, paused: false };
    case 'pending_handover':
      return { done: 2, active: 2, paused: false };
    case 'pending_confirm':
      return { done: 3, active: 3, paused: false };
    case 'completed':
      return { done: 4, active: -1, paused: false };
    case 'disputed':
      return order.handedOverAt
        ? { done: 3, active: 3, paused: true }
        : { done: 2, active: 2, paused: true };
    default:
      return { done: 0, active: -1, paused: false };
  }
}

/* -------------------------------------------------------------------------- */
/* Timeline event presentation                                                */
/* -------------------------------------------------------------------------- */

interface EventMeta {
  label: string;
  icon: LucideIcon;
  className: string;
}

const EVENT_FALLBACK: EventMeta = {
  label: '订单动态',
  icon: CircleDot,
  className: 'bg-[#f0ebe2] text-ink-soft',
};

export const ORDER_EVENT_META: Record<string, EventMeta> = {
  created: { label: '订单创建', icon: ReceiptText, className: 'bg-gold-soft/70 text-[#86632c]' },
  paid: { label: '支付托管', icon: ShieldCheck, className: 'bg-sky-soft text-sky' },
  handed_over: { label: '确认交接', icon: Handshake, className: 'bg-sage-soft text-sage' },
  completed: { label: '交易完成', icon: BadgeCheck, className: 'bg-sage-soft text-sage' },
  auto_completed: { label: '自动确认', icon: BadgeCheck, className: 'bg-sage-soft text-sage' },
  cancelled: { label: '订单取消', icon: XCircle, className: 'bg-[#f0ebe2] text-ink-soft' },
  expired: { label: '超时取消', icon: Hourglass, className: 'bg-[#f0ebe2] text-ink-soft' },
  disputed: { label: '申请售后', icon: ShieldAlert, className: 'bg-crimson-50 text-crimson-600' },
  dispute_refunded: { label: '仲裁退款', icon: RotateCcw, className: 'bg-sky-soft text-sky' },
  dispute_released: { label: '仲裁放款', icon: BadgeCheck, className: 'bg-sage-soft text-sage' },
};

export function getEventMeta(type: string): EventMeta {
  return ORDER_EVENT_META[type] ?? EVENT_FALLBACK;
}

/* -------------------------------------------------------------------------- */
/* Reason options                                                             */
/* -------------------------------------------------------------------------- */

export const OTHER_REASON = '其他原因';

type CancelStatus = 'pending_payment' | 'pending_handover';

const CANCEL_REASONS: Record<OrderRole, Record<CancelStatus, string[]>> = {
  buyer: {
    pending_payment: ['临时不想要了', '信息填写有误', '想和卖家再商量一下', OTHER_REASON],
    pending_handover: ['与卖家协商一致取消', '卖家未按约定完成交接', '临时不想要了', OTHER_REASON],
  },
  seller: {
    pending_payment: ['买家迟迟未支付', '商品暂时无法出售', '与买家协商一致取消', OTHER_REASON],
    pending_handover: ['与买家协商一致取消', '商品出现意外无法交接', '买家未按约定完成交接', OTHER_REASON],
  },
};

export function getCancelReasons(order: Pick<OrderDetail, 'role' | 'status'>): string[] {
  if (order.status === 'pending_payment') return CANCEL_REASONS[order.role].pending_payment;
  if (order.status === 'pending_handover') return CANCEL_REASONS[order.role].pending_handover;
  return [OTHER_REASON];
}

export function getDisputeReasons(role: OrderRole): string[] {
  return role === 'buyer'
    ? ['商品与描述不符', '商品存在质量问题', '未按约定完成交接', '卖家失联或拒绝沟通', OTHER_REASON]
    : ['买家未按约定完成交接', '商品被调换或损坏', '买家失联或拒绝沟通', OTHER_REASON];
}

/** Sort order events ascending by id (server already returns ascending; be defensive). */
export function sortEvents(events: OrderEvent[]): OrderEvent[] {
  return [...events].sort((a, b) => a.id - b.id);
}
