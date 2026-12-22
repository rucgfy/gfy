/** Shared constants used by both the Express API and the React client. */

export const APP_NAME = '拾集 RUC';
export const APP_TAGLINE = '让好物，在校园里再走一程';
export const APP_SLOGAN = '实事求是，物尽其用';
export const COURSE_NOTE = '中国人民大学 · 课程设计项目 · 模拟积分交易，积分不可充值、提现或转让';

export const CAMPUSES = ['中关村校区', '通州校区', '苏州校区', '张自忠路校区'] as const;
export type Campus = (typeof CAMPUSES)[number];

export const DEGREES = ['本科生', '硕士研究生', '博士研究生', '留学生', '交换生'] as const;
export type Degree = (typeof DEGREES)[number];

export const GRADES = ['2020级', '2021级', '2022级', '2023级', '2024级', '2025级', '2026级'] as const;

export const SCHOOLS = [
  '马克思主义学院',
  '哲学院',
  '经济学院',
  '应用经济学院',
  '财政金融学院',
  '统计学院',
  '法学院',
  '国际关系学院',
  '社会与人口学院',
  '新闻学院',
  '外国语学院',
  '文学院',
  '历史学院',
  '艺术学院',
  '商学院',
  '公共管理学院',
  '劳动人事学院',
  '信息资源管理学院',
  '信息学院',
  '数学学院',
  '物理学院',
  '化学与生命资源学院',
  '生态环境学院',
  '高瓴人工智能学院',
  '国际学院',
  '中共党史党建学院',
  '体育部',
  '其他院系',
] as const;

export const CONDITIONS = ['全新未拆', '几乎全新', '轻微使用', '明显使用'] as const;
export type Condition = (typeof CONDITIONS)[number];

export const TRADE_METHODS = ['meetup', 'express', 'both'] as const;
export type TradeMethod = (typeof TRADE_METHODS)[number];
export const TRADE_METHOD_LABELS: Record<TradeMethod, string> = {
  meetup: '仅面交',
  express: '仅快递',
  both: '面交 / 快递',
};

export const LISTING_STATUSES = ['draft', 'pending', 'active', 'reserved', 'sold', 'off_shelf', 'rejected'] as const;
export type ListingStatus = (typeof LISTING_STATUSES)[number];
export const LISTING_STATUS_LABELS: Record<ListingStatus, string> = {
  draft: '草稿',
  pending: '审核中',
  active: '在售',
  reserved: '交易中',
  sold: '已售出',
  off_shelf: '已下架',
  rejected: '未通过',
};

export const ORDER_STATUSES = [
  'pending_payment',
  'pending_handover',
  'pending_confirm',
  'completed',
  'cancelled',
  'refunded',
  'disputed',
] as const;
export type OrderStatus = (typeof ORDER_STATUSES)[number];
export const ORDER_STATUS_LABELS: Record<OrderStatus, string> = {
  pending_payment: '待支付',
  pending_handover: '待交接',
  pending_confirm: '待确认',
  completed: '已完成',
  cancelled: '已取消',
  refunded: '已退款',
  disputed: '纠纷处理中',
};

export const OFFER_STATUSES = ['pending', 'accepted', 'rejected', 'withdrawn', 'expired'] as const;
export type OfferStatus = (typeof OFFER_STATUSES)[number];
export const OFFER_STATUS_LABELS: Record<OfferStatus, string> = {
  pending: '等待回复',
  accepted: '已接受',
  rejected: '已拒绝',
  withdrawn: '已撤回',
  expired: '已失效',
};

export const WANTED_STATUSES = ['open', 'fulfilled', 'closed'] as const;
export type WantedStatus = (typeof WANTED_STATUSES)[number];
export const WANTED_STATUS_LABELS: Record<WantedStatus, string> = {
  open: '求购中',
  fulfilled: '已收到',
  closed: '已关闭',
};

export const DISPUTE_STATUSES = ['open', 'resolved_refund', 'resolved_release'] as const;
export type DisputeStatus = (typeof DISPUTE_STATUSES)[number];
export const DISPUTE_STATUS_LABELS: Record<DisputeStatus, string> = {
  open: '待处理',
  resolved_refund: '已退款',
  resolved_release: '已放款',
};

export const REPORT_STATUSES = ['pending', 'resolved', 'dismissed'] as const;
export type ReportStatus = (typeof REPORT_STATUSES)[number];
export const REPORT_STATUS_LABELS: Record<ReportStatus, string> = {
  pending: '待处理',
  resolved: '已处理',
  dismissed: '已驳回',
};

export const REPORT_REASONS = [
  '虚假描述 / 图文不符',
  '假冒伪劣 / 盗版',
  '违禁物品',
  '疑似诈骗',
  '骚扰辱骂',
  '侵权 / 泄露隐私',
  '其他',
] as const;

export const REVIEW_TAGS_SELLER = ['描述相符', '沟通顺畅', '准时守约', '包装用心', '物超所值'] as const;
export const REVIEW_TAGS_BUYER = ['沟通顺畅', '准时守约', '爽快交易', '礼貌友好'] as const;

export const SORT_OPTIONS = [
  { value: 'latest', label: '最新发布' },
  { value: 'price_asc', label: '积分从低到高' },
  { value: 'price_desc', label: '积分从高到低' },
  { value: 'popular', label: '人气优先' },
] as const;

export const CATEGORY_ICONS: Record<string, string> = {
  books: 'BookOpen',
  digital: 'Laptop',
  transport: 'Bike',
  dorm: 'Lamp',
  fashion: 'Shirt',
  sports: 'Dumbbell',
  hobbies: 'Music',
  other: 'Package',
};

export const PICKUP_SPOTS: Record<Campus, string[]> = {
  中关村校区: ['图书馆南门', '明德楼一层大厅', '公共教学楼大厅', '学生活动中心', '快递服务站'],
  通州校区: ['图书馆大厅', '学生事务中心', '公共教学楼大厅', '食堂门口', '快递服务站'],
  苏州校区: ['图书馆大厅', '公共教学楼大厅', '食堂门口', '快递服务站'],
  张自忠路校区: ['校门内侧', '教学楼大厅', '快递服务站'],
};

/** Demo economics. All point values are integer "积分". */
export const POINT_RULES = {
  signupBonus: 2000,
  checkinPoints: 10,
  feeRate: 0.02,
  payTimeoutMinutes: 15,
  autoConfirmHours: 72,
  priceMin: 1,
  priceMax: 99999,
  maxImages: 9,
  maxImageMb: 5,
} as const;

export const POINT_KIND_LABELS: Record<string, string> = {
  grant: '新用户礼',
  checkin: '每日签到',
  freeze: '交易冻结',
  release: '交易结算',
  refund: '交易退款',
  admin_adjust: '管理员调整',
};

export const QUICK_REPLIES = ['同学你好，还在的～', '可以小刀吗？', '方便在哪个面交点？', '我今晚可以来取'] as const;

export const DEMO_ACCOUNTS = [
  {
    label: '买家体验',
    name: '林知夏',
    loginId: '2023200123',
    password: 'ruc123456',
    hint: '新闻学院 · 2023级本科生 · 中关村校区',
  },
  {
    label: '卖家体验',
    name: '陈屿',
    loginId: '2024100567',
    password: 'ruc123456',
    hint: '信息学院 · 2024级硕士研究生 · 中关村校区',
  },
  {
    label: '管理后台',
    name: '平台管理员',
    loginId: 'admin',
    password: 'admin123456',
    hint: '审核 · 用户 · 订单 · 纠纷 · 运营配置',
  },
] as const;

export const AVATAR_COLORS = ['#9b1c2c', '#3f5b4c', '#b07a3c', '#556b8c', '#7a5068', '#2f6f6b', '#9a5a3c', '#5e5a86', '#8b3a4a', '#4b6b45'] as const;

export const HERO_SEARCH_TAGS = ['教材', '自行车', '台灯', '耳机', '毕业季'] as const;

export const GRADUATION_TAG = '毕业季';
