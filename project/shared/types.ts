/** Shared API contract types. Keep in sync with docs/CONTRACT.md. */
import type {
  Campus,
  Condition,
  Degree,
  DisputeStatus,
  ListingStatus,
  OfferStatus,
  OrderStatus,
  ReportStatus,
  TradeMethod,
  WantedStatus,
} from './constants';

export type Role = 'student' | 'admin';
export type UserStatus = 'active' | 'disabled';
export type OrderRole = 'buyer' | 'seller';

export interface ApiErrorBody {
  error: string;
  code?: string;
  details?: unknown;
}

export interface Category {
  id: number;
  slug: string;
  name: string;
  icon: string;
  description: string;
  sortOrder?: number;
  listingCount?: number;
}

export interface PublicUser {
  id: number;
  nickname: string;
  avatarColor: string;
  school: string;
  degree: string;
  grade: string;
  campus: string;
  bio: string;
  verified: boolean;
  createdAt: string;
  ratingAvg: number;
  ratingCount: number;
  completedDeals: number;
  followerCount: number;
  followingCount?: number;
}

export interface MeUser extends PublicUser {
  studentNo: string;
  name: string;
  loginId: string;
  role: Role;
  status: UserStatus;
  points: {
    available: number;
    frozen: number;
  };
}

export interface AuthMeResponse {
  user: MeUser;
  unreadMessages: number;
  unreadNotifications: number;
}

export interface Listing {
  id: number;
  sellerId: number;
  title: string;
  description: string;
  categoryId: number;
  category: Category;
  condition: Condition;
  pricePoints: number;
  originalPrice: number | null;
  campus: Campus;
  tradeMethod: TradeMethod;
  pickupLocation: string;
  negotiable: boolean;
  tags: string[];
  status: ListingStatus;
  rejectReason: string | null;
  viewCount: number;
  favoriteCount: number;
  createdAt: string;
  updatedAt: string;
  publishedAt: string | null;
  soldAt: string | null;
  images: string[];
  seller: PublicUser;
  isFavorite: boolean;
  favoritedAt?: string | null;
}

export interface ListingDetail extends Listing {
  isSeller: boolean;
  isFollowingSeller: boolean;
  offersCount: number;
}

export interface ListingListResponse {
  items: Listing[];
  total: number;
  page: number;
  pageSize: number;
  hasMore: boolean;
}

export interface ListingDetailResponse {
  listing: ListingDetail;
  related: Listing[];
}

export interface MyListingsResponse {
  items: Listing[];
  counts: Record<string, number>;
}

export interface Announcement {
  id: number;
  title: string;
  content: string;
  tag: string;
  active: boolean;
  createdAt: string;
}

export interface HomeStats {
  activeListings: number;
  completedOrders: number;
  students: number;
  campuses: number;
}

export interface WantedPost {
  id: number;
  userId: number;
  user: PublicUser;
  title: string;
  description: string;
  categoryId: number;
  category: Category;
  budgetMin: number | null;
  budgetMax: number | null;
  campus: Campus | null;
  status: WantedStatus;
  createdAt: string;
  updatedAt: string;
}

export interface HomeResponse {
  announcements: Announcement[];
  categories: Category[];
  featured: Listing[];
  latest: Listing[];
  graduation: Listing[];
  wanted: WantedPost[];
  stats: HomeStats;
}

export interface MetaResponse {
  campuses: string[];
  schools: string[];
  degrees: string[];
  grades: string[];
  conditions: string[];
  tradeMethodLabels: Record<string, string>;
  sortOptions: { value: string; label: string }[];
  categories: Category[];
  pickupSpots: Record<string, string[]>;
  pointRules: typeof import('./constants').POINT_RULES;
}

export interface UserProfileResponse {
  user: PublicUser;
  listings: Listing[];
  reviews: Review[];
  stats: {
    completedAsSeller: number;
    completedAsBuyer: number;
    ratingAvg: number;
    ratingCount: number;
    followerCount: number;
    followingCount: number;
    activeListings: number;
  };
  isFollowing: boolean;
  isSelf: boolean;
}

export interface Offer {
  id: number;
  listingId: number;
  listing: Listing;
  buyerId: number;
  sellerId: number;
  buyer: PublicUser;
  seller: PublicUser;
  amount: number;
  message: string;
  status: OfferStatus;
  orderId: number | null;
  createdAt: string;
  updatedAt: string;
  respondedAt: string | null;
}

export interface OrderEvent {
  id: number;
  orderId: number;
  actorId: number | null;
  actorName?: string | null;
  type: string;
  note: string;
  createdAt: string;
}

export interface Dispute {
  id: number;
  orderId: number;
  applicantId: number;
  applicantName?: string;
  reason: string;
  description: string;
  status: DisputeStatus;
  resolutionNote: string | null;
  resolvedBy: number | null;
  createdAt: string;
  resolvedAt: string | null;
}

export interface Review {
  id: number;
  orderId: number;
  reviewerId: number;
  revieweeId: number;
  role: 'buyer_to_seller' | 'seller_to_buyer';
  rating: number;
  content: string;
  tags: string[];
  createdAt: string;
  reviewer?: PublicUser;
  listingTitle?: string;
}

export interface OrderSummary {
  id: number;
  orderNo: string;
  status: OrderStatus;
  listing: Listing;
  buyer: PublicUser;
  seller: PublicUser;
  amountPoints: number;
  feePoints: number;
  sellerReceives: number;
  offerId: number | null;
  createdAt: string;
  updatedAt: string;
  paidAt: string | null;
  handedOverAt: string | null;
  confirmedAt: string | null;
  cancelledAt: string | null;
  expiresAt: string | null;
  autoConfirmAt: string | null;
  role: OrderRole;
  myReview: Review | null;
  canReview: boolean;
}

export interface OrderDetail extends OrderSummary {
  handoverCode: string | null;
  handoverLocation: string;
  cancelReason: string | null;
  events: OrderEvent[];
  dispute: Dispute | null;
  otherReview: Review | null;
}

export interface OrderListResponse {
  items: OrderSummary[];
  counts: Record<string, number> & { all: number };
}

export interface OrderDetailResponse {
  order: OrderDetail;
}

export interface PointsLedgerEntry {
  transferId: string;
  kind: string;
  kindLabel: string;
  orderId: number | null;
  orderNo?: string | null;
  memo: string;
  availableDelta: number;
  frozenDelta: number;
  availableAfter: number | null;
  frozenAfter: number | null;
  createdAt: string;
}

export interface PointsResponse {
  available: number;
  frozen: number;
  totalEarned: number;
  totalSpent: number;
  checkin: {
    checkedInToday: boolean;
    streak: number;
    todayReward: number;
    recentDates: string[];
  };
  ledger: PointsLedgerEntry[];
  rules: typeof import('./constants').POINT_RULES;
}

export interface CheckinResponse {
  awarded: number;
  alreadyCheckedIn: boolean;
  available: number;
  streak: number;
}

export interface ConversationSummary {
  id: number;
  listing: Listing;
  otherUser: PublicUser;
  lastMessage: Message | null;
  unreadCount: number;
  createdAt: string;
  updatedAt: string;
}

export interface Message {
  id: number;
  conversationId: number;
  senderId: number;
  content: string;
  kind: 'text' | 'system';
  readAt: string | null;
  createdAt: string;
  isMine?: boolean;
}

export interface ConversationDetail {
  id: number;
  listing: Listing;
  otherUser: PublicUser;
  messages: Message[];
  unreadCount: number;
}

export interface Notification {
  id: number;
  userId: number;
  type: string;
  title: string;
  content: string;
  link: string | null;
  readAt: string | null;
  createdAt: string;
}

export interface NotificationListResponse {
  items: Notification[];
  unreadCount: number;
}

export interface BadgesResponse {
  messages: number;
  notifications: number;
}

export interface Report {
  id: number;
  reporterId: number;
  targetType: 'listing' | 'user';
  targetId: number;
  reason: string;
  description: string;
  status: ReportStatus;
  resolutionNote: string | null;
  handledBy: number | null;
  createdAt: string;
  handledAt: string | null;
}

export interface AdminStats {
  counts: {
    users: number;
    activeListings: number;
    pendingListings: number;
    totalOrders: number;
    completedOrders: number;
    openDisputes: number;
    pendingReports: number;
    totalPointsIssued: number;
    totalPointsCirculating: number;
    totalFees: number;
  };
  trend: { date: string; listings: number; orders: number; completed: number }[];
  categoryStats: { name: string; count: number }[];
  campusStats: { name: string; count: number }[];
  recentOrders: OrderSummary[];
  pendingQueue: Listing[];
}

export interface AdminUser {
  id: number;
  loginId: string;
  studentNo: string | null;
  name: string;
  nickname: string;
  role: Role;
  school: string;
  degree: string;
  grade: string;
  campus: string;
  status: UserStatus;
  createdAt: string;
  available: number;
  frozen: number;
  listingsCount: number;
  ordersCount: number;
}

export interface AdminUserListResponse {
  items: AdminUser[];
  total: number;
  page: number;
  pageSize: number;
  hasMore: boolean;
}

export interface AdminDispute extends Dispute {
  order: OrderSummary;
  applicant: PublicUser;
}

export interface AdminReport extends Report {
  reporter: PublicUser;
  targetListing?: Listing | null;
  targetUser?: PublicUser | null;
}

export interface AdminReportListResponse {
  items: AdminReport[];
  total: number;
  page: number;
  pageSize: number;
  hasMore: boolean;
}

export interface AdminOrderListResponse {
  items: OrderSummary[];
  total: number;
  page: number;
  pageSize: number;
  hasMore: boolean;
}

export interface AdminListingListResponse {
  items: Listing[];
  total: number;
  page: number;
  pageSize: number;
  hasMore: boolean;
}

export interface AuditLog {
  id: number;
  adminId: number;
  adminName: string;
  action: string;
  targetType: string;
  targetId: number | null;
  detail: string;
  createdAt: string;
}

export interface AdminAuditResponse {
  items: AuditLog[];
}

export interface AdminDisputeListResponse {
  items: AdminDispute[];
  total: number;
  counts: { open: number; resolved: number };
}

export interface AdminCategoryInput {
  name: string;
  slug: string;
  icon: string;
  description: string;
  sortOrder?: number;
}

export interface WantedPayload {
  title: string;
  description: string;
  categoryId: number;
  budgetMin?: number | null;
  budgetMax?: number | null;
  campus?: Campus | null;
}

export interface ListingPayload {
  title: string;
  description: string;
  categoryId: number;
  condition: Condition;
  pricePoints: number;
  originalPrice?: number | null;
  campus: Campus;
  tradeMethod: TradeMethod;
  pickupLocation: string;
  negotiable: boolean;
  tags: string[];
  images: string[];
  action?: 'draft' | 'submit';
}
