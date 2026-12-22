# 拾集 RUC · 前端契约与设计规范

> 项目根目录：**`D:\agent1`**（`G:\agent1` 只读，勿写）。
> 先读 `docs/CONTRACT.md`、`shared/types.ts`、`shared/constants.ts`、`src/index.css`、`src/lib/*`、`src/components/*`、`src/App.tsx`。
> 所有页面必须默认导出 React 组件（`export default function XxxPage()`）。所有文案使用简体中文；日期用 `src/lib/format.ts` 的工具；金额/积分用 `Points` 或 `PointCoin`。
> 不修改 Lead 文件（`src/App.tsx`, `src/main.tsx`, `src/index.css`, `src/lib/**`, `src/components/ui.tsx`, `Logo.tsx`, `ListingCard.tsx`, `SiteLayout.tsx`, 以及 `server/**`, `shared/**`）。需要共享组件改动先给 lead 发消息；可自行在 `src/components/<你的域>/` 下建本地组件。
> 不安装新依赖。图标统一用 `lucide-react`；toast 用 `sonner` 的 `toast.success/error`。

## 1. 视觉方向

**关键词**：温暖纸张、人大红、校刊编辑感、克制的留白、精致小细节；不是通用 SaaS 模板。
- 背景：`bg-paper`（暖米色）；卡片 `bg-card` / `.card`；主文字 `text-ink`，次级 `text-ink-soft`，辅助 `text-muted`，分割线 `border-line`。
- 主色 `crimson-600`（#9b1c2c 人大红系）；点缀 `gold`、`sage`、`sky`；深色面板用 `bg-ink` 或 `bg-[#221a15]`。
- 标题用 `font-serif`（Noto Serif SC），正文用默认 sans（Noto Sans SC）；数字用 `tabular-nums`；英文小标签用 `eyebrow`（大写 + 字距）。
- 圆角：卡片 `rounded-[24px]` / `rounded-3xl`，图片 `rounded-[20px]`，按钮 pill。阴影要克制，使用 `shadow-[...]` 自定暖色阴影；不要默认粗黑阴影。 
- 用真实商品图（API 返回 `/images/items/*` 或 `/images/editorial/*`）作为视觉主体；图片加载失败时回退 `/images/placeholder.svg`。所有 `<img>` 写 `alt`。
- 动效轻微：hover 抬升/图片放大、入场 `animate-rise`/`stagger-*`、骨架屏、加载态。尊重 `prefers-reduced-motion`（CSS 已处理）。
- 页面要兼顾 375px 手机与 1440px 桌面：移动端单列/双列卡片，不留横向溢出；点击目标 ≥40px。
- 文案：自然、有温度、有校园感；不要浮夸营销体，不要 emoji 堆砌。可用「好物」「流转」「轻装告别」「实事求是，物尽其用」等表达。
- 无障碍：表单 label、按钮 aria-label、适当 focus ring；不要把可点击元素只做成 `<div>`。
- 空状态、加载状态、错误状态都要设计（不要只显示空白/英文报错）。API 报错用 `errorMessage(err)` 展示 `toast.error`；页面级错误给重试按钮。

## 2. 可复用基础（直接用，不要重写）

```tsx
import { Button, Badge, ListingStatusBadge, OrderStatusBadge, OfferStatusBadge, WantedStatusBadge,
  Field, Input, Textarea, Select, Modal, EmptyState, PageLoader, Spinner, Skeleton, Alert,
  Avatar, VerifiedMark, PointCoin, Points, RatingStars, SectionHeading, Tabs } from '@/components/ui';
import { ListingCard, ListingCardSkeleton } from '@/components/ListingCard';
import { Logo } from '@/components/Logo';
import { SiteLayout } from '@/components/SiteLayout'; // App 已套在站点路由外，页面不用自己包
import { useAuth, RequireAuth, RequireAdmin } from '@/lib/auth';
import { api, uploadImage, errorMessage, ApiError } from '@/lib/api';
import { cn } from '@/lib/cn';
import { formatPoints, formatDate, formatDateTime, timeAgo, getInitial, termText, truncate, formatCompact } from '@/lib/format';
```

- `Button` props: `variant: primary|dark|secondary|ghost|outline|soft|danger|success`, `size: sm|md|lg|icon`, `loading`, `icon`; 默认 `type="button"`（提交表单请显式 `type="submit"`）。需要链接样式时给 `<Link className="btn btn-primary">`。
- `Modal` props: `open,onClose,title?,description?,footer?,size:'sm'|'md'|'lg'|'xl',hideClose?`。
- `Field`: 传 `label,htmlFor,hint,error,required`，内部放 `Input/Textarea/Select`。
- `Tabs`: `items: {value,label,count?,icon?}[]`, `value`, `onChange`。适合订单/报价/后台状态筛选。
- `Alert`: `tone: info|warning|error|success`，用于托管说明、审核提示、缺积分提示。
- `Points`: `value, originalPrice?, size:'sm'|'md'|'lg'|'xl', showUnit?`；`PointCoin` 是金色积分小圆章。
- `ListingCard`: `listing, onFavoriteChange?`，内部已处理收藏登录拦截与 toast。
- 页面顶部常用布局：`<div className="pb-12 pt-8 sm:pt-12"><div className="shell">…`。`.shell` 为 1240px 容器；`.shell-narrow` 为 920px。
- 移动端底部导航高约 66px（`SiteLayout` 已加占位）。如果页面有 fixed 底部操作条，请用 `bottom-[66px] md:bottom-0` 并给页面底部留足 padding，避免遮挡内容。
- 图标名请用常见 lucide 名（如 Home, Compass, Search, SlidersHorizontal, Heart, MapPin, Clock, Eye, ChevronLeft, ChevronRight, ArrowRight, ArrowLeft, Plus, Minus, X, Check, CheckCircle2, CircleAlert, Info, ShieldCheck, MessageCircle, Send, Bell, Package, PackageOpen, Camera, Upload, Trash2, Pencil, RefreshCw, LogOut, Star, Sparkles, ClipboardList, ReceiptText, Wallet, Coins, Handshake, MapPinned, BadgeCheck, LoaderCircle, Filter, ChevronDown, ExternalLink, MoreHorizontal, Menu, LayoutDashboard, Users, ShieldAlert, Flag, Megaphone, BookOpen, Laptop, Bike, Lamp, Shirt, Dumbbell, Music, Volume2 等）。不确定是否存在的图标先 `node -e` 或 tsc 验证。

## 3. 路由与文件归属（严格）

`src/App.tsx` 已写好以下路由并 import 对应文件；你只需创建/完善自己域内的文件（默认导出）。

| 路径 | 组件文件 | 负责人 |
|---|---|---|
| `/` | `src/pages/HomePage.tsx` | web-store |
| `/browse` | `src/pages/BrowsePage.tsx` | web-store |
| `/item/:id` | `src/pages/ListingDetailPage.tsx` | web-store |
| `/wanted` | `src/pages/WantedPage.tsx` | web-store |
| `/user/:id` | `src/pages/UserProfilePage.tsx` | web-store |
| `/login`, `/register` | `src/pages/LoginPage.tsx`, `RegisterPage.tsx` | web-account |
| `/publish`, `/publish/:id/edit` | `src/pages/PublishPage.tsx` | web-account |
| `/me` 布局 | `src/pages/me/MeLayout.tsx` | web-account |
| `/me` 概览 | `src/pages/me/MeHomePage.tsx` | web-account |
| `/me/listings` | `src/pages/me/MyListingsPage.tsx` | web-account |
| `/me/favorites` | `src/pages/me/FavoritesPage.tsx` | web-account |
| `/me/wanted` | `src/pages/me/MyWantedPage.tsx` | web-account |
| `/me/orders` | `src/pages/me/MyOrdersPage.tsx` | web-trade-ui |
| `/me/orders/:orderId` | `src/pages/me/OrderDetailPage.tsx` | web-trade-ui |
| `/me/offers` | `src/pages/me/OffersPage.tsx` | web-trade-ui |
| `/me/points` | `src/pages/me/PointsPage.tsx` | web-trade-ui |
| `/messages`, `/messages/:conversationId` | `src/pages/MessagesPage.tsx` | web-trade-ui |
| `/notifications` | `src/pages/NotificationsPage.tsx` | web-trade-ui |
| `/admin` 布局 | `src/pages/admin/AdminLayout.tsx` | web-admin |
| `/admin` index | `src/pages/admin/AdminDashboardPage.tsx` | web-admin |
| `/admin/listings` | `src/pages/admin/AdminListingsPage.tsx` | web-admin |
| `/admin/users` | `src/pages/admin/AdminUsersPage.tsx` | web-admin |
| `/admin/orders` | `src/pages/admin/AdminOrdersPage.tsx` | web-admin |
| `/admin/disputes` | `src/pages/admin/AdminDisputesPage.tsx` | web-admin |
| `/admin/reports` | `src/pages/admin/AdminReportsPage.tsx` | web-admin |
| `/admin/audit` | `src/pages/admin/AdminAuditPage.tsx` | web-admin |
| `/admin/content` | `src/pages/admin/AdminContentPage.tsx` | web-admin |

已有：`RulesPage`, `NotFoundPage`, 基础组件与 `SiteLayout`。`LoginPage/RegisterPage` 在 `SiteLayout` 之外（自己负责整屏布局）；其他页面均在 `SiteLayout` 内（已有 header/footer/移动导航；页面不要重复 render 这些）。

## 4. 各页面必须实现的内容

### web-store
**HomePage**（`GET /api/home`）
- Hero：编辑感双栏。左侧 eyebrow「RUC CAMPUS CIRCULAR MARKET · 校园闲置流转」、衬线大标题（如「让好物，在校园里 / 再走一程」）、副文案、大搜索框（提交跳 `/browse?q=...`）、热门搜索词（`HERO_SEARCH_TAGS`）、stats 数据（来自 home.stats）。右侧使用 `/images/editorial/hero-1.jpg` 为主图，叠加 2 张小图/卡片（`hero-2.jpg`, `hero-3.jpg` 或从 featured 商品图选）、倾斜印章「实事求是 · 物尽其用」、一个小浮动卡（如今日上新/毕业季标签）。图片加载失败给 fallback。要成为全站视觉标杆。
- 公告条（announcements[0..]）：小喇叭/标签 + 标题，可折叠/横向滚动，不要挡住首页主视觉。
- 分类入口：8 个分类（图标映射参考 CATEGORY_ICONS，用 lucide）→ `/browse?category=slug`。
- 精选：`home.featured`（4 个 `ListingCard`）+ 查看全部。
- 毕业季专题：深色/红色编辑版面，`home.graduation`（4 个卡片，移动端横向滚动）；链接 `/browse?tag=毕业季`。空数据则隐藏此区。
- 求购墙：`home.wanted` 3 条（标题、预算、分类/校区、发布人）→ `/wanted`。
- 最新上架：`home.latest`（8 个卡片，可 4 列）。
- 信任说明 4 项（学号认证 / 积分托管 / 6 位交接码 / 双向评价）与底部发布 CTA。
- 加载时骨架；错误提供重试；空数据优雅处理。

**BrowsePage**（`GET /api/meta`, `GET /api/listings`；`optionalAuth` 后端自动处理）
- 读取/同步 URL query：`q, category, campus, condition, tradeMethod, minPoints, maxPoints, tag, sort, page`。支持从 header/home/rules 带参进入。
- 顶部标题区：`tag=毕业季` 时用「毕业季 · 轻装告别」专题头图/文案（可用 `/images/editorial/campus-1.jpg`），否则「逛闲置」标题 + 结果数/说明；搜索框（提交回车，重置 page=1）；排序 `SORT_OPTIONS`。
- 分类横向 chips；桌面左侧筛选栏（校区、成色、交易方式、积分区间、重置）+ 移动端「筛选」按钮打开 Modal/Drawer；生效条件 chips；清除全部。只调用契约里有的参数。
- 卡片网格：桌面 3–4 列，移动 2 列；骨架；空状态（图标+重置按钮）；错误重试；分页（上一页/下一页/页码，更新 URL page）。
- `ListingCard` 收藏后更新本地列表状态（`onFavoriteChange`）。

**ListingDetailPage**（`GET /api/listings/:id` → `{listing,related}`；`GET /api/meta` 可选）
- 左图库（主图 + 缩略图切换 + 可点击放大 Modal，带图片计数）；右侧 sticky 购买卡：成色、校区、标题（serif 大字）、`Points size="lg"`、原价、可小刀、浏览/收藏数、描述、标签；交易信息（交易方式、面交点、发布/更新时间）。
- 卖家卡：头像、昵称、认证、学院/学历/年级、评分、成交数、关注按钮（`POST /api/users/:sellerId/follow` 若已登录；`isFollowingSeller` 控制）、查看主页 `/user/:id`。
- 操作：
  - `立即兑换`：未登录→跳登录；自己的商品→显示「管理我的商品」；非 active→禁用并说明；否则打开购买确认 Modal（展示余额、价格、支付后余额、**积分托管说明**；余额不足给提示与去积分页/发布闲置入口）。确认时依次 `POST /orders {listingId}` → `POST /orders/:id/pay`；成功 toast → `refresh()` → 跳转 `/me/orders/:orderId`。若支付步骤因余额不足失败：提示并跳该订单详情（待支付可重试）。处理 loading。
  - `出价`：打开 Modal（积分金额+留言，展示参考价/你的出价占原价百分比）；提交 `POST /listings/:id/offers {amount,message}`；成功 toast + 可跳 `/me/offers`；错误 toast；登录拦截。
  - `聊一聊`：登录拦截；`POST /conversations {listingId}` → 跳 `/messages/:id`；自己的商品隐藏/禁用。
  - 收藏按钮：登录拦截；`POST /listings/:id/favorite`，更新本地 `isFavorite/favoriteCount` 与 `refresh` 后同步（auth refresh 不必需）。
  - 举报商品：Modal，`REPORT_REASONS` + 说明 → `POST /reports`；成功提示。
- 非 active（reserved/sold/off_shelf 等，按后端可见性）显示状态 Alert；sold/reserved 禁用购买；仍可看详情/相关推荐。
- 相关推荐 `related` 网格（≤4）；面交安全提示；加载骨架；404/错误状态；移动端可加底部吸底操作条（`bottom-[66px]`，不遮挡内容）。

**WantedPage**（`GET /api/wanted`, `GET /api/meta`；`POST /api/wanted`, `PATCH /api/wanted/:id`）
- 吸睛标题区「没找到想要的？发个求购，让好物来找你。」+「发布求购」按钮（未登录→登录拦截）。
- 列表：标题、描述、分类、预算区间（`min–max 积分` / `预算面议`）、校区、发布人（头像/昵称/认证/学院）、时间、状态徽章；自己的求购可「标记已收到」（PATCH status fulfilled）、关闭（closed），完成后列表可切 tabs（求购中/全部？公开默认 open；可加筛选分类/校区）。空状态。发布/编辑 Modal 表单：标题、分类、描述、预算下限/上限（可选）、校区；校验；成功后刷新；toast。加载/错误态。 

**UserProfilePage**（`GET /api/users/:id`；`POST /api/users/:id/follow`；`POST /api/reports`）
- 顶部资料头：封面质感（暖色/斜纹/印章）、大头像、昵称、认证、学院·学历·年级·校区、bio、RatingStars、成交数、粉丝数、加入时间；非本人显示关注/已关注（toggle）与举报用户（Modal）；本人显示「编辑资料」跳 `/me`。 
- Tabs：在售好物（`listings` 网格，空状态）/ 收到的评价（`reviews`，含评分、标签、内容、评价人、时间；空状态）。显示 `stats`。加载骨架；404 状态。 

### web-account
**LoginPage**
- 整屏分栏：左侧美术区（`/images/editorial/hero-1.jpg` 或 `campus-1.jpg` + 深色渐变叠层、Logo light、品牌句「让好物，在校园里再走一程」、印章、3 个亮点），右侧表单；移动端隐藏/简化为顶部品牌区。 
- 表单：学号/管理员账号（`loginId`）、密码（可切换可见）、记住登录状态提示可选、提交 loading、错误 Alert/inline。成功 → 读取 `redirect`（必须以 `/` 开头且非 `//`）或按角色 `/admin`；toast；`navigate(..., {replace:true})`。已登录访问 /login 可直接跳 redirect 或首页。 
- 演示账号区：`DEMO_ACCOUNTS` 卡片（买家/卖家/管理员）展示 label、姓名、学号、提示；点击填入并可直接“一键体验”登录（推荐：点击按钮自动填入+提交）；强调「课程演示环境 · 模拟学号密码，不接学校统一认证」。 
- 注册链接；底部课程项目说明。

**RegisterPage**
- 与登录页同一视觉语言（可共享局部组件但文件归你）。字段：学号、姓名、昵称、学院、学历层次、年级、校区、密码、确认密码；客户端校验与后端错误展示（如学号重复）；提交成功后 `register()` 已设 user，toast → `/`。若已登录可跳首页。有返回登录链接。说明：学号仅用于模拟身份，不收集真实敏感信息；注册即赠送 2000 积分。 
- 字段布局合理（2 列 desktop，1 列 mobile），可以带右侧/背景美术区。不要出现“官方统一认证”之类不实表述。

**PublishPage**
- 同时处理 `/publish` 新建与 `/publish/:id/edit` 编辑（`useParams`）；编辑时 `GET /listings/:id`，仅本人可编辑；若状态不在 `draft|rejected|off_shelf|active` 则提示不可编辑并返回。 
- 表单两栏：左侧主表单（图像上传区、标题、描述、分类/成色、积分价格/原价/可小刀、校区/交易方式/面交点、标签）；右侧 sticky 实时预览卡 + 发布贴士。移动端单列，预览放后。 
- 图片上传：隐藏 `<input type="file" accept="image/*" multiple>` 或点击区；逐张 `uploadImage(file)`；支持拖拽可选；显示上传进度/loading；缩略图网格、删除、设为首图/封面（首图）、最多 9 张；失败 toast；校验类型/大小（5MB）。可选提供“使用示例图片”不强制。 
- 标签输入：Enter/逗号添加，小圆 chip 可删，≤5，每项 ≤12 字；预置建议（`毕业季`, `高性价比`, `可小刀`, `急出`, `可面交`）可点选。 
- 面交点：根据校区从 `PICKUP_SPOTS` 给 `<datalist>` 建议或 Select+自定义 Input；交易方式不同提示。 
- 校验：必填标题 2–40、描述 10–2000、分类、成色、价格 1–99999 整数、校区、交易方式、提交审核至少 1 张图；字数计数。 
- 操作：`保存草稿`（POST/PATCH action='draft'）、`提交审核`（action='submit'）；编辑时根据状态显示“保存修改/重新提交审核”；按钮 loading；成功 toast → `/me/listings`；错误 inline/toast。编辑 active 时提示提交后需重新审核。 
- 加载骨架；404/权限提示；不要丢失未保存修改（可选简单离开提示）。 

**MeLayout**
- 路由 `/me/*` 的共享外壳（`Outlet`）。页头区（小 breadcrumb/「个人中心」+ 当前用户问候），左侧 sticky 用户卡（Avatar、昵称、学院·学历、积分可用、发布按钮）+ 侧栏导航（总览/我的发布/我的订单/我的收藏/我的报价/积分明细/我的求购/消息/通知；管理后台入口若 admin）；移动端顶部横向滚动 tabs。激活态准确（`useLocation` 或 `NavLink`）；`/me/orders/:orderId` 仍高亮我的订单。内容区 `<Outlet/>`。
- 用户更新后需从 `useAuth()` 读最新值；在 location 变化可调用 `refresh()` 保持积分同步（SiteLayout 已每导航刷新）。侧栏不要遮挡移动端底部导航；内容区用 `<div className="min-w-0">`。

**MeHomePage**
- 概览：问候语（按时间：早上好/下午好/晚上好）、用户昵称、认证徽章；快捷按钮：发布闲置、签到赚积分（可跳 `/me/points`）。
- 数据卡：可用积分（含冻结）、在售/审核中/草稿数量、进行中订单、待处理报价（收到的 pending）、收藏数。数据源：`GET /auth/me`（或 useAuth）、`GET /me/listings`、`GET /orders?role=buyer`、`GET /orders?role=seller`、`GET /me/offers?box=received`。可只请求必要接口；失败优雅显示 `—`/重试。 
- 最近订单 2–3 条（状态、商品、角色、金额、时间、链接）；我的最新发布 2 件（状态快捷操作链接）；运营小贴士卡或「完成一次流转」清单。加载态。管理员可显示后台入口。 

**MyListingsPage**
- `GET /me/listings`（含 counts，支持 status 筛选）；Tabs：全部/在售/审核中/草稿/未通过/已下架/交易中/已售出（用 counts）。卡片/行：封面、标题、积分、状态、浏览/收藏、更新时间；未通过显示 rejectReason；操作：编辑（`/publish/:id/edit`）、下架（POST off-shelf）、重新上架（POST relist）、删除（Modal 确认 + DELETE；仅可删除状态）、查看详情（active 等）。操作后刷新列表/counts + toast；loading；空状态。 
- 页面顶部操作：发布新闲置。 

**FavoritesPage**
- `GET /me/favorites`；标题+数量；网格 `ListingCard`；取消收藏后移除该卡片（乐观或刷新，`onFavoriteChange` 处理），空状态带去逛逛；加载骨架/错误重试。

**MyWantedPage**
- `GET /me/wanted`；列表管理：状态、预算、分类、校区、发布时间；操作：标记已收到（PATCH fulfilled）、重新开启（open）、关闭、删除（确认 Modal）；发布求购按钮（可以简单链接到 `/wanted` 或直接开 Modal，推荐直接内嵌新建 Modal 复用与 WantedPage 一致的字段）；空状态；加载/错误。 

### web-trade-ui
**MyOrdersPage**
- Tabs：我买到的 / 我卖出的（role buyer/seller）；状态筛选：全部/待支付/待交接/待确认/已完成/纠纷处理中/已取消/已退款（使用接口返回 `counts`；`status` 传参或前端过滤）。`GET /orders?role=&status=`。 
- 订单卡片：封面、标题、订单号、对方（卖家/买家，Avatar + 昵称）、金额、手续费/实收（角色相关可简略）、状态徽章、时间；主按钮“查看订单/去支付/确认收货”等；点击整卡或按钮到 `/me/orders/:id`。空状态。加载骨架/错误重试。移动端友好。 

**OrderDetailPage**（最重要）
- `GET /orders/:orderId`，loading/404/403/错误；返回按钮到 `/me/orders`。顶部状态区：OrderStatusBadge + 大标题式状态说明 + 订单号/创建时间。显示 `Alert`/说明，按 status 显示不同指引与操作：
  - `pending_payment`：显示支付倒计时（`expiresAt`，秒级更新；归零时 refetch/提示已超时）。买家：「支付积分」→ Modal 确认余额/托管说明 → `POST /orders/:id/pay`；成功后 refresh order + auth.refresh() + toast；「取消订单」Modal → POST cancel。卖家：等待买家支付 +「取消订单」。刷新后若状态变为 cancelled，显示提示。 
  - `pending_handover`：买家展示大号 6 位交接码（`handoverCode`，分格/等宽；提醒只出示给卖家）；说明面交时让卖家输入；操作：`确认收货`（Modal 确认，提示将结算积分给卖家且不可撤销）、`申请售后`（Modal：原因 Select + 说明）、`取消订单`（Modal 选择/填写原因）、`联系卖家`（先 `POST /conversations {listingId}` → `/messages/:id`）。卖家：`输入交接码确认交付`（Modal 输入 6 位数字 → POST handover；错误提示保持弹窗）、`取消订单`、`联系买家`（`POST /conversations {listingId}` → 同一会话）。如买家直接确认收货也允许。 
  - `pending_confirm`：显示自动确认时间（`autoConfirmAt`）与等待买家确认提示；买家：「确认收货」「申请售后」；卖家：「申请售后」、等待提示；双方可「联系对方」。 
  - `disputed`：纠纷卡（原因、说明、申请人、时间、状态）；无操作按钮（显示等待管理员仲裁）；提示积分保持冻结；`dispute.resolutionNote` 若有显示。 
  - `completed`：结算完成卡（成交积分、平台服务费、卖家实收、支付时间、确认时间）；评价区：若 `canReview` 显示「评价对方」按钮 → Modal（1–5 星交互、`REVIEW_TAGS_SELLER`/`REVIEW_TAGS_BUYER` 按 `order.role` 选择、内容≤500 可选）；POST `/orders/:id/reviews {rating,content,tags}`；成功刷新订单+toast；已有 `myReview` 显示我的评价；`otherReview` 显示对方给我的评价。`role` 为 buyer 时评价卖家，seller 时评价买家。 
  - `cancelled` / `refunded`：提示原因/取消时间/退款说明；如 listing active，可链接重新购买/查看商品；`dispute` 如有则显示。 
  - 所有可操作后刷新订单，并 `refresh()` 更新 header 积分；错误 toast；按钮 loading 防重复提交；操作成功后关闭 Modal。 
- 布局：左列（商品卡、交接信息、交易时间线 `events`、纠纷/评价）；右列 sticky 摘要（对方信息、金额明细、状态操作卡、安全提示）。移动端单列，关键操作在顶部附近/底部可见。 
- 时间线：按 `events` 升序；显示状态、说明、操作者、时间；当前最新一条高亮。 
- 交接信息：`handoverLocation`（可能为空）、交易方式；可以显示「约在订单商品的面交点/自行协商」。
- 布局视觉细致，信息层级清楚。 

**OffersPage**
- `GET /me/offers?box=received|sent&status=`；Tabs：收到的报价 / 我发出的；状态筛选：全部/等待回复/已接受/已拒绝/已撤回/已失效（counts）。 
- 报价卡：商品（封面/标题/标价/链接）、买家（报价方）或卖家、报价金额（大号积分）、留言、时间、状态徽章。收到且 pending：接受（Modal 确认：买家、报价、手续费/实收、接受后生成待支付订单；POST accept；成功后 toast 并 `navigate('/me/orders/'+order.id)`）、拒绝（确认 modal → POST reject）。发出的 pending：撤回（POST withdraw）。accepted：查看订单（orderId）→ `/me/orders/:orderId`（买家去支付）。加载骨架/空态/错误。 
- 注意接受可能因买家积分不足报错（toast）；处理后刷新列表。 

**PointsPage**
- `GET /points`；顶部大号可用积分卡（PointCoin 装饰、可用/冻结、累计流入/累计使用）、签到卡（checkedInToday、streak、+10/天；按钮 POST `/points/checkin`；成功后更新数据 + auth.refresh() + toast；已签显示连续天数；可用 7 天小圆点或近 7 天记录）、积分规则说明（注册礼、签到、2% 手续费、不可充值提现转账）。 
- 积分流水：按 `ledger` 倒序，每条显示 kind 图标（不同 kind 不同色/图标）、kindLabel、memo、订单号链接 `/me/orders/:orderId`、时间、可用变化（正绿/负红，带 +/-）、冻结变化（若不为 0，如「冻结 +100」）；空状态。桌面表格/列表，移动堆叠。加载/错误。 

**MessagesPage**
- `GET /conversations`；当前会话 `GET /conversations/:conversationId`（后端会标记已读，调用 `refreshBadges()`）。桌面双栏：左侧会话列表（头像、昵称、商品缩略图/标题、最后消息、时间、未读 badge；当前高亮），右侧聊天区；移动端：未选会话显示列表；选了显示聊天 + 返回按钮（隐藏列表；用 CSS 控制）。未选时桌面右侧显示优雅空态（「从一段对话开始」）。无会话时整页空态 + 去逛逛。
- 聊天区头部：对方头像/昵称/认证/主页链接、商品小卡（图、标题、`Points`、状态、链接 `/item/:id`）、返回列表（移动）。消息气泡（我的在右，crimson 渐变/ink 背景白字；对方在左白底）；系统消息可选；时间；滚动到底部；输入区 textarea/input + 发送按钮（Enter 发送，Shift+Enter 换行可选；输入为空禁用）；发送 `POST /conversations/:id/messages`，成功后 append 并清空、scroll；发送中 loading；失败 toast。快捷回复 `QUICK_REPLIES` 点击填入输入框。轮询：当前会话每 4–5 秒静默 GET 拉新消息（注意避免重复/滚动跳动；页面隐藏时停），并 refreshBadges；组件卸载清理。加载骨架/错误。 
- 从订单/商品页进入时 URL 中可能已有 id；若无效/无权限展示状态。 
- 全高面板：`h-[calc(100dvh-250px)] min-h-[520px] max-h-[760px]` 可自行调；确保手机输入不被底部导航遮挡。 

**NotificationsPage**
- `GET /notifications`；顶部「通知中心」、未读数、「全部标为已读」（POST read-all）；Tabs 全部/未读（可客户端过滤或传 unread=1）；通知卡按 type 显示图标/色调（订单/报价/审核/私信/评价/纠纷/举报/积分/系统），未读红色小点与浅底；点击 → 先 `POST /notifications/:id/read`（若未读）→ 若有 link 跳转；更新本地 + `refreshBadges()`；时间；空状态；加载/错误。 

### web-admin
后台独立视觉：`AdminLayout` 可以不是 SiteLayout：深墨色（`#221a15`）侧边栏 + 暖米色内容区，侧栏顶部 Logo light + "管理后台 / ADMIN CONSOLE"，导航：总览 `/admin`、商品审核 `/admin/listings`、用户管理 `/admin/users`、订单管理 `/admin/orders`、纠纷处理 `/admin/disputes`、举报中心 `/admin/reports`、运营配置 `/admin/content`、审计日志 `/admin/audit`。底部：返回前台、管理员信息、退出。桌面固定侧栏；移动端顶部栏 + 横向滚动导航或抽屉。内容区最大宽约 1280，padding 24–40。`Outlet`。登录/管理员校验已由 App 的 RequireAdmin 处理。 
- 所有页面有加载骨架、空态、错误重试、操作 loading、toast、确认 Modal、分页（如适用）。
- **AdminDashboardPage**：`GET /admin/stats`。顶部问候/标题 + 日期/说明；指标卡：学生数、在售商品、待审核、总订单、已完成、待处理纠纷、待处理举报、流通积分、累计发行、累计手续费（可选 6–8 张核心卡 + 小字补充）；7 日趋势图（用 CSS 柱状/折线 SVG，自绘，不引入图表库；展示 listings/orders/completed，有图例与悬停 title 或数据标签）；分类分布/校区分布条形；待审核商品队列（最多 5，封面/标题/卖家/价格，按钮到 listings 或直接通过/驳回可选）；最近订单列表（状态徽章、金额、双方、时间，链接/查看）；可加“待审核 N 等待处理”快捷入口。 
- **AdminListingsPage**：`GET /admin/listings?status=&q=&page=&pageSize=`；状态 Tabs（全部/待审核/在售/已下架/已拒绝/交易中/已售出/草稿）；搜索框（标题/卖家）；表格/列表：封面、标题、分类、卖家、积分、状态、时间、操作。pending 行：「通过」「驳回」；通过 POST review `{decision:'approve'}`（可即时，loading）; 驳回 Modal 必填原因 (2–200) POST review `{decision:'reject',reason}`；操作后刷新 + toast。其他状态可「查看」打开详情 Modal（用了 `GET /listings/:id`，admin 可看任何状态）显示描述/图片/审核信息/卖家；可显示拒绝原因。分页。 
- **AdminUsersPage**：`GET /admin/users?q=&status=&role=&page=&pageSize=`；搜索；分页；表格列：用户（Avatar/nickname/name/loginId）、学院/学历/校区、可用/冻结积分、发布/订单数、状态、注册时间、操作。操作：「禁用」/「启用」（Modal 填原因；POST status；禁用后提示其商品已下架）；「调整积分」（Modal：当前积分、金额可正可负整数、原因必填 2–100；POST points；刷新+toast）；admin 行不显示这些操作；当前登录管理员不可禁用自己（后端也会校验）。 
- **AdminOrdersPage**：`GET /admin/orders?status=&q=&page=&pageSize=`；状态 tabs（全部 + ORDER_STATUSES 标签）、搜索（订单号/商品/昵称）；表格：订单号、商品（封面+标题）、买家、卖家、成交积分、手续费/卖家实收、状态、创建时间、查看；查看打开详情 Modal（`GET /orders/:id`，展示双方、金额、状态事件时间线、纠纷摘要）；分页。 
- **AdminDisputesPage**：`GET /admin/disputes?status=all|open|resolved`；Tabs（全部/待处理/已处理，带 counts）；纠纷卡/表：申请人、原因、说明、订单（商品/订单号/买家/卖家/金额/状态）、创建时间、状态；打开详情 Modal（可显示订单事件 `GET /orders/:id`），open 状态显示仲裁操作：「退款给买家」`POST resolve {resolution:'refund', note}`、「放款给卖家」`{resolution:'release', note}`；必须填写仲裁说明 (2–200)；确认 Modal 中说明后果（退款：冻结→买家可用、商品重新上架；放款：扣手续费结算给卖家、商品售出）；成功后刷新 + toast。已处理显示处理结果/说明/时间。 
- **AdminReportsPage**：`GET /admin/reports?status=pending|resolved|dismissed|all&page=&pageSize=`；Tabs（待处理/已处理/已驳回/全部）+分页；卡片/表：举报人、目标（商品：封面/标题/链接/卖家/当前状态；用户：头像/昵称/学院）、原因、说明、举报时间、状态；待处理操作：「处理」或「驳回」→ Modal 填写处理说明；处理商品举报可勾选「同时下架该商品」（`takedown:true`）；POST resolve {action:'resolve'|'dismiss', note, takedown}；刷新+toast。已处理显示结果。 
- **AdminAuditPage**：`GET /admin/audit-logs?limit=200`；表格/时间线：时间、管理员、动作（可映射中文+原始 code 徽章）、对象类型/ID、详情；筛选前端按关键字可选；空态；加载/错误。 
- **AdminContentPage**：两个模块（Tabs 或上下两卡）：公告管理（`GET /admin/announcements`；新增/编辑 Modal：标题、内容、tag（如公告/活动/提醒）、是否启用；POST/PATCH；删除确认 DELETE；`active` 控制首页显示 + 重排? 接口返回顺序）；分类管理（`GET /admin/categories`；新增/编辑 Modal：名称、slug、icon（可从 CATEGORY_ICONS 选择+自定义）、描述、sortOrder；POST/PATCH；删除仅无误时允许，错误 toast；显示 listingCount）。操作后刷新 + toast。 
- Admin API 参数/响应见 `docs/CONTRACT.md` 第 5 节和 `shared/types.ts`。注意 403/401 处理（如果被禁用/降权，toast + 跳 `/login` 或 `/`）。 

## 5. 实施与验证要求

- 先创建可编译的完整页面，再打磨视觉；不要用 `any` 绕过类型；尽量写明确的本地接口类型（从 `@shared/types` 导入）。
- 每个工作域至少自测：`npx tsc --noEmit`（自己的错误清零；整个项目可能因别域未完成暂有缺失模块）、以及有 API 后通过 `curl`/浏览器/Playwright 检查关键流程与手机宽度 390px 截图。 
- 后端 API 可能在你开始后一段时间才完全就绪（api-catalog/trade/admin 并行）；先按契约编码，若发现返回与契约不符：先读后端文件确认，能兼容则兼容；确认是后端 bug 就给 lead 发消息/直接告诉相应 teammate，不要自己改后端。
- 若共享组件不能满足需要，可在你的域目录下建组件；不要复制整套设计系统；保持视觉统一。
- 前端启动：`cd D:\agent1; npm run dev`（API 3000 + Vite 5173）。若端口被占，不要杀别人的进程；可询问 lead 或等待。不要占用 3000 以外长期端口。
- 完成后用 `team_task_update` 标记你的任务 completed，并向 lead 发送：完成了哪些文件/页面、如何验证、仍存在的问题/偏离。图片素材由 data-seed 并行准备；`/images/editorial/hero-1.jpg` 等若暂缺，用 onError 回退 `/images/placeholder.svg`。
- 语气与质量目标：这是要作为课程设计提交的作品，**精细化**：不要“能跑就行”的粗糙页面，避免默认样式、零散布局和占位文字；每个页面都要像成品。
