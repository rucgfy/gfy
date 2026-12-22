import type { AuditLog } from '@shared/types';

export type AuditCategory = 'all' | 'listing' | 'user' | 'trade' | 'report' | 'content' | 'other';

export type AuditBadgeTone = 'neutral' | 'red' | 'green' | 'gold' | 'blue' | 'outline';

export interface AuditActionMeta {
  label: string;
  category: Exclude<AuditCategory, 'all'>;
  tone: AuditBadgeTone;
}

export const AUDIT_CATEGORIES: { value: AuditCategory; label: string }[] = [
  { value: 'all', label: '全部记录' },
  { value: 'listing', label: '商品审核' },
  { value: 'user', label: '用户与积分' },
  { value: 'trade', label: '纠纷仲裁' },
  { value: 'report', label: '举报处理' },
  { value: 'content', label: '运营配置' },
  { value: 'other', label: '其他' },
];

const ACTION_META: Record<string, AuditActionMeta> = {
  'listing.approve': { label: '通过商品审核', category: 'listing', tone: 'green' },
  'listing.reject': { label: '驳回商品审核', category: 'listing', tone: 'red' },
  'listing.off_shelf': { label: '下架商品', category: 'listing', tone: 'neutral' },
  'user.disable': { label: '禁用用户', category: 'user', tone: 'red' },
  'user.enable': { label: '启用用户', category: 'user', tone: 'green' },
  'points.adjust': { label: '调整用户积分', category: 'user', tone: 'blue' },
  'dispute.refund': { label: '纠纷裁决 · 退款给买家', category: 'trade', tone: 'blue' },
  'dispute.release': { label: '纠纷裁决 · 放款给卖家', category: 'trade', tone: 'green' },
  'report.resolve': { label: '处理举报', category: 'report', tone: 'green' },
  'report.takedown': { label: '处理举报并下架商品', category: 'report', tone: 'red' },
  'report.dismiss': { label: '驳回举报', category: 'report', tone: 'neutral' },
  'category.create': { label: '新增分类', category: 'content', tone: 'green' },
  'category.update': { label: '编辑分类', category: 'content', tone: 'blue' },
  'category.delete': { label: '删除分类', category: 'content', tone: 'red' },
  'announcement.create': { label: '发布公告', category: 'content', tone: 'green' },
  'announcement.update': { label: '编辑公告', category: 'content', tone: 'blue' },
  'announcement.delete': { label: '删除公告', category: 'content', tone: 'red' },
  'order.cancel': { label: '取消订单', category: 'trade', tone: 'neutral' },
  'order.refund': { label: '订单退款', category: 'trade', tone: 'blue' },
};

function fallbackCategory(action: string): Exclude<AuditCategory, 'all'> {
  if (action.startsWith('listing.') || action.startsWith('listing_')) return 'listing';
  if (action.startsWith('user.') || action.startsWith('points.')) return 'user';
  if (action.startsWith('dispute.') || action.startsWith('order.')) return 'trade';
  if (action.startsWith('report.')) return 'report';
  if (action.startsWith('category.') || action.startsWith('announcement.')) return 'content';
  return 'other';
}

export function auditMeta(action: string): AuditActionMeta {
  const known = ACTION_META[action];
  if (known) return known;
  return { label: '管理操作', category: fallbackCategory(action), tone: 'neutral' };
}

const TARGET_LABELS: Record<string, string> = {
  listing: '商品',
  user: '用户',
  dispute: '纠纷',
  report: '举报',
  category: '分类',
  announcement: '公告',
  order: '订单',
  review: '评价',
  wanted: '求购',
  conversation: '会话',
};

export function auditTargetLabel(targetType: string): string {
  return TARGET_LABELS[targetType] ?? (targetType || '对象');
}

export function auditTargetText(log: Pick<AuditLog, 'targetType' | 'targetId'>): string {
  const label = auditTargetLabel(log.targetType);
  return log.targetId == null ? label : `${label} #${log.targetId}`;
}
