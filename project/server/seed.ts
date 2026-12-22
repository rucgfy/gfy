/**
 * 拾集 RUC · 种子数据
 * ---------------------------------------------------------------------------
 * 课程设计项目用到的真实感演示数据：
 *   - 23 个用户（1 位管理员 + 22 位学生，含两位演示账号：林知夏 / 陈屿）
 *   - 8 个分类、36 件商品（7 种状态全部覆盖；每件配一张本地图片）
 *   - 10 笔订单（覆盖 completed / pending_payment / pending_handover /
 *     pending_confirm / disputed / cancelled / refunded 全部状态）
 *   - 报价、会话消息、收藏、关注、求购、评价、纠纷、举报、通知、公告、审计、签到
 *
 * 积分账本：所有余额变动只通过 `postTransfer` 完成（注册礼 / 签到 / 冻结 /
 * 结算 / 退款）。结算时手续费按新的符号约定记在 system fee 的正数方向：
 *   buyer frozen -amount, seller available +sellerReceives, system fee +fee
 * 这样 sum(delta) = 0，且 auditLedger() 的
 *   sum(user available+frozen) + mint + fee === 0
 * 始终成立。脚本末尾会强制校验 `auditLedger().balanced === true`。
 *
 * 用法：
 *   npx tsx server/seed.ts            # 空库时写入；已有数据则跳过
 *   npx tsx server/seed.ts --reset    # 清空全部业务表并重新写入
 *
 * 导出：seedIfEmpty(), resetAndSeed(), getSeedSummary()
 */
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { all, closeDb, get, getDb, run, transaction } from './db';
import { hashPassword, verifyPassword } from './auth';
import { auditLedger, postTransfer } from './ledger';
import type { LedgerEntryInput } from './ledger';
import { todayInShanghai } from './services/helpers';
import type { Campus, Condition, OrderStatus, TradeMethod } from '../shared/constants';

// ---------------------------------------------------------------------------
// 时间工具：所有种子时间都基于「执行 seed 的此刻」相对生成，保证永远新鲜。
// ---------------------------------------------------------------------------
const NOW_MS = Date.now();
const DAY_MS = 86_400_000;
const HOUR_MS = 3_600_000;
const MIN_MS = 60_000;

/** 上海时区的某一天（daysAgo 天前）的 HH:MM → ISO UTC 字符串。 */
function at(daysAgo: number, time = '12:00'): string {
  const date = todayInShanghai(new Date(NOW_MS - daysAgo * DAY_MS));
  return new Date(`${date}T${time}:00+08:00`).toISOString();
}
function minutesAgo(n: number): string {
  return new Date(NOW_MS - n * MIN_MS).toISOString();
}
function hoursAgo(n: number): string {
  return new Date(NOW_MS - n * HOUR_MS).toISOString();
}
function plusMinutes(iso: string, minutes: number): string {
  return new Date(new Date(iso).getTime() + minutes * MIN_MS).toISOString();
}
function plusHours(iso: string, hours: number): string {
  return new Date(new Date(iso).getTime() + hours * HOUR_MS).toISOString();
}
function shanghaiYmd(iso: string): string {
  return todayInShanghai(new Date(iso)).replace(/-/g, '');
}

/** 今天的签到时间：保证落在上海时区「今天」且不晚于当前时刻。 */
function todayCheckinTime(): string {
  const today = todayInShanghai(new Date(NOW_MS));
  const startMs = new Date(`${today}T00:00:00+08:00`).getTime();
  const ts = Math.min(NOW_MS - 1_000, Math.max(startMs + 1_000, NOW_MS - 3 * MIN_MS));
  return new Date(ts).toISOString();
}

// ---------------------------------------------------------------------------
// 用户
// ---------------------------------------------------------------------------
interface UserSeed {
  key: string;
  loginId: string;
  studentNo: string | null;
  name: string;
  nickname: string;
  role: 'student' | 'admin';
  school: string;
  degree: string;
  grade: string;
  campus: Campus;
  bio: string;
  avatarColor: string;
  createdAt: string;
  /** 该账号的明文密码（仅 seed 使用；入库时走 hashPassword）。 */
  password: string;
}

const STUDENT_PASSWORD = 'ruc123456';
const ADMIN_PASSWORD = 'admin123456';

const USERS: UserSeed[] = [
  {
    key: 'admin', loginId: 'admin', studentNo: null, name: '平台管理员', nickname: '拾集小管家', role: 'admin',
    school: '平台运营团队', degree: '硕士研究生', grade: '2023级', campus: '中关村校区',
    bio: '拾集 RUC 小管家，负责商品审核、纠纷处理与社区秩序。遇到问题欢迎通过举报或订单纠纷联系我们。',
    avatarColor: '#7a5068', createdAt: at(13, '08:00'), password: ADMIN_PASSWORD,
  },
  {
    key: 'zhixia', loginId: '2023200123', studentNo: '2023200123', name: '林知夏', nickname: '知夏', role: 'student',
    school: '新闻学院', degree: '本科生', grade: '2023级', campus: '中关村校区',
    bio: '新闻学院 2023 级。喜欢旧书市集和胶片相机，正在攒毕业专题的素材。交易请提前约时间，图书馆南门见～',
    avatarColor: '#9b1c2c', createdAt: at(13, '08:10'), password: STUDENT_PASSWORD,
  },
  {
    key: 'chenyu', loginId: '2024100567', studentNo: '2024100567', name: '陈屿', nickname: '陈屿', role: 'student',
    school: '信息学院', degree: '硕士研究生', grade: '2024级', campus: '中关村校区',
    bio: '信息学院研二，实验室和宿舍两点一线。出闲置回血，也收点有意思的老物件。明德楼附近可面交。',
    avatarColor: '#3f5b4c', createdAt: at(13, '08:20'), password: STUDENT_PASSWORD,
  },
  {
    key: 'suwan', loginId: '2022200331', studentNo: '2022200331', name: '苏晚', nickname: '苏晚', role: 'student',
    school: '文学院', degree: '本科生', grade: '2022级', campus: '中关村校区',
    bio: '文学院 2022 级，爱读诗也爱淘旧书，最近在备战考研。祝大家都上岸。',
    avatarColor: '#b07a3c', createdAt: at(13, '08:30'), password: STUDENT_PASSWORD,
  },
  {
    key: 'yuan', loginId: '2023100418', studentNo: '2023100418', name: '周予安', nickname: '予安', role: 'student',
    school: '新闻学院', degree: '本科生', grade: '2023级', campus: '中关村校区',
    bio: '新闻学院 2023 级，校媒摄影记者。最近在断舍离，欢迎来淘唱片和数码好物。',
    avatarColor: '#556b8c', createdAt: at(13, '08:40'), password: STUDENT_PASSWORD,
  },
  {
    key: 'jiahe', loginId: '2023200775', studentNo: '2023200775', name: '沈嘉禾', nickname: '嘉禾', role: 'student',
    school: '艺术学院', degree: '本科生', grade: '2023级', campus: '中关村校区',
    bio: '艺术学院 2023 级，摄影和吉他爱好者。毕业季清一波闲置，支持当面试拍试弹。',
    avatarColor: '#9a5a3c', createdAt: at(13, '08:50'), password: STUDENT_PASSWORD,
  },
  {
    key: 'shuning', loginId: '2023100229', studentNo: '2023100229', name: '梁书宁', nickname: '书宁', role: 'student',
    school: '公共管理学院', degree: '本科生', grade: '2023级', campus: '中关村校区',
    bio: '公共管理学院 2023 级。喜欢整理笔记，也喜欢把用过的教材传给下一届。',
    avatarColor: '#2f6f6b', createdAt: at(13, '09:00'), password: STUDENT_PASSWORD,
  },
  {
    key: 'leyi', loginId: '2022200586', studentNo: '2022200586', name: '唐乐仪', nickname: '乐仪', role: 'student',
    school: '外国语学院', degree: '本科生', grade: '2022级', campus: '中关村校区',
    bio: '外国语学院 2022 级，最近在准备考研。衣服和闲置都是自己用的，欢迎来聊～',
    avatarColor: '#8b3a4a', createdAt: at(13, '09:10'), password: STUDENT_PASSWORD,
  },
  {
    key: 'chengyu', loginId: '2021100208', studentNo: '2021100208', name: '顾承宇', nickname: '承宇', role: 'student',
    school: '经济学院', degree: '本科生', grade: '2021级', campus: '中关村校区',
    bio: '经济学院 2021 级，即将毕业。宿舍好物低价出，中关村校区可自提。',
    avatarColor: '#4b6b45', createdAt: at(13, '09:20'), password: STUDENT_PASSWORD,
  },
  {
    key: 'zhiwei', loginId: '2024200910', studentNo: '2024200910', name: '宋知微', nickname: '知微', role: 'student',
    school: '统计学院', degree: '硕士研究生', grade: '2024级', campus: '中关村校区',
    bio: '统计学院 2024 级硕士，喜欢干净简洁的东西，偶尔在校园里慢跑。',
    avatarColor: '#5e5a86', createdAt: at(11, '10:00'), password: STUDENT_PASSWORD,
  },
  {
    key: 'jianshan', loginId: '2023300105', studentNo: '2023300105', name: '何见山', nickname: '见山', role: 'student',
    school: '商学院', degree: '本科生', grade: '2023级', campus: '通州校区',
    bio: '商学院 2023 级，通州校区。周末喜欢骑车和打羽毛球，欢迎同校区同学面交。',
    avatarColor: '#7a5068', createdAt: at(11, '10:10'), password: STUDENT_PASSWORD,
  },
  {
    key: 'yinuo', loginId: '2023300246', studentNo: '2023300246', name: '陆一诺', nickname: '一诺', role: 'student',
    school: '法学院', degree: '本科生', grade: '2023级', campus: '通州校区',
    bio: '法学院 2023 级，正在备战法硕。通州校区，交易请提前一天约。',
    avatarColor: '#9b1c2c', createdAt: at(11, '10:20'), password: STUDENT_PASSWORD,
  },
  {
    key: 'yining', loginId: '2022300117', studentNo: '2022300117', name: '温以宁', nickname: '以宁', role: 'student',
    school: '应用经济学院', degree: '本科生', grade: '2022级', campus: '通州校区',
    bio: '应用经济学院 2022 级，通州校区。宿舍里的小东西都在慢慢出清。',
    avatarColor: '#b07a3c', createdAt: at(11, '10:30'), password: STUDENT_PASSWORD,
  },
  {
    key: 'xubai', loginId: '2024200233', studentNo: '2024200233', name: '江叙白', nickname: '叙白', role: 'student',
    school: '高瓴人工智能学院', degree: '硕士研究生', grade: '2024级', campus: '中关村校区',
    bio: '高瓴人工智能学院 2024 级硕士，数码和器材爱好者。明德楼附近面交，支持验机。',
    avatarColor: '#556b8c', createdAt: at(11, '10:40'), password: STUDENT_PASSWORD,
  },
  {
    key: 'yunshu', loginId: '2024200440', studentNo: '2024200440', name: '贺云舒', nickname: '云舒', role: 'student',
    school: '财政金融学院', degree: '硕士研究生', grade: '2024级', campus: '中关村校区',
    bio: '财政金融学院 2024 级硕士。喜欢喝手冲咖啡，最近在精简书架。',
    avatarColor: '#3f5b4c', createdAt: at(9, '09:00'), password: STUDENT_PASSWORD,
  },
  {
    key: 'qinghe', loginId: '2025100188', studentNo: '2025100188', name: '叶青禾', nickname: '青禾', role: 'student',
    school: '信息资源管理学院', degree: '本科生', grade: '2025级', campus: '中关村校区',
    bio: '信息资源管理学院 2025 级。喜欢手账和桌游，刚入学正在慢慢添置宿舍好物。',
    avatarColor: '#9a5a3c', createdAt: at(9, '09:10'), password: STUDENT_PASSWORD,
  },
  {
    key: 'zimo', loginId: '2022400102', studentNo: '2022400102', name: '程子墨', nickname: '子墨', role: 'student',
    school: '国际关系学院', degree: '本科生', grade: '2022级', campus: '苏州校区',
    bio: '国际关系学院 2022 级，苏州校区。周末喜欢去湖边露营和拍照。',
    avatarColor: '#2f6f6b', createdAt: at(9, '09:20'), password: STUDENT_PASSWORD,
  },
  {
    key: 'bailu', loginId: '2023400121', studentNo: '2023400121', name: '白露', nickname: '白露', role: 'student',
    school: '国际学院', degree: '本科生', grade: '2023级', campus: '苏州校区',
    bio: '国际学院 2023 级，苏州校区。爱收纳也爱绿植，希望东西都能遇到合适的新主人。',
    avatarColor: '#8b3a4a', createdAt: at(9, '09:30'), password: STUDENT_PASSWORD,
  },
  {
    key: 'mia', loginId: '2021500109', studentNo: '2021500109', name: '米娅', nickname: 'Mia', role: 'student',
    school: '国际学院', degree: '留学生', grade: '2022级', campus: '苏州校区',
    bio: 'International student at RUC, Suzhou campus. Swapping books and sneakers, feel free to say hi! 喜欢中文和摄影。',
    avatarColor: '#4b6b45', createdAt: at(9, '09:40'), password: STUDENT_PASSWORD,
  },
  {
    key: 'zaixi', loginId: '2023500217', studentNo: '2023500217', name: '尹在熙', nickname: '在熙', role: 'student',
    school: '商学院', degree: '交换生', grade: '2023级', campus: '中关村校区',
    bio: '商学院交换生，来自首尔。在人大交换的一学期收获很多，把带来的好物分享给需要的同学。',
    avatarColor: '#5e5a86', createdAt: at(9, '09:50'), password: STUDENT_PASSWORD,
  },
  {
    key: 'shuyan', loginId: '2022200714', studentNo: '2022200714', name: '秦书言', nickname: '书言', role: 'student',
    school: '历史学院', degree: '本科生', grade: '2022级', campus: '张自忠路校区',
    bio: '历史学院 2022 级，张自忠路校区。正在准备考研，也在整理要带走的行李。',
    avatarColor: '#7a5068', createdAt: at(8, '10:00'), password: STUDENT_PASSWORD,
  },
  {
    key: 'weizhen', loginId: '2020000301', studentNo: '2020000301', name: '罗维桢', nickname: '维桢', role: 'student',
    school: '社会与人口学院', degree: '博士研究生', grade: '2020级', campus: '中关村校区',
    bio: '社会与人口学院 2020 级博士生，喜欢旧书和黑胶。每天来签到，欢迎交流。',
    avatarColor: '#9b1c2c', createdAt: at(8, '10:10'), password: STUDENT_PASSWORD,
  },
  {
    key: 'xingye', loginId: '2025200319', studentNo: '2025200319', name: '许星野', nickname: '星野', role: 'student',
    school: '数学学院', degree: '本科生', grade: '2025级', campus: '中关村校区',
    bio: '数学学院 2025 级。刚来人大，正在熟悉校园，欢迎交流数学和数码。',
    avatarColor: '#b07a3c', createdAt: at(7, '10:00'), password: STUDENT_PASSWORD,
  },
];

// ---------------------------------------------------------------------------
// 分类
// ---------------------------------------------------------------------------
const CATEGORIES = [
  { slug: 'books', name: '教材书籍', icon: 'BookOpen', description: '教材、考研资料与课外书，让知识在校园里继续流转。', sortOrder: 1 },
  { slug: 'digital', name: '数码电子', icon: 'Laptop', description: '电脑、耳机、相机与配件，闲置数码找到新主人。', sortOrder: 2 },
  { slug: 'transport', name: '出行工具', icon: 'Bike', description: '自行车、折叠车与骑行装备，让校园通勤更轻松。', sortOrder: 3 },
  { slug: 'dorm', name: '宿舍日用', icon: 'Lamp', description: '台灯、收纳、小家电，把宿舍布置成家的样子。', sortOrder: 4 },
  { slug: 'fashion', name: '服饰鞋包', icon: 'Shirt', description: '衣服、鞋子和包袋，换季断舍离从这里开始。', sortOrder: 5 },
  { slug: 'sports', name: '运动户外', icon: 'Dumbbell', description: '球拍、哑铃、露营装备，动起来才有好状态。', sortOrder: 6 },
  { slug: 'hobbies', name: '兴趣好物', icon: 'Music', description: '吉他、黑胶、音箱与手作，把热爱传给下一位同学。', sortOrder: 7 },
  { slug: 'other', name: '其他闲置', icon: 'Package', description: '不确定归哪类的好物，都先放在这里。', sortOrder: 8 },
] as const;

type CategorySlug = (typeof CATEGORIES)[number]['slug'];

// ---------------------------------------------------------------------------
// 商品（36 件，按创建时间从早到晚插入，id 1..36）
//   image 字段对应 public/images/items/<image>，全部为本地真实文件。
// ---------------------------------------------------------------------------
interface ListingSeed {
  key: string;
  title: string;
  description: string;
  category: CategorySlug;
  seller: string;
  condition: Condition;
  price: number;
  originalPrice: number | null;
  campus: Campus;
  tradeMethod: TradeMethod;
  pickupLocation: string;
  negotiable: boolean;
  tags: string[];
  /** 最终状态；与订单相关的状态会在订单写入后由 syncListingsFromOrders 再核准一次。 */
  status: 'active' | 'pending' | 'rejected' | 'draft' | 'sold' | 'reserved' | 'off_shelf';
  image: string;
  views: number;
  createdAt: string;
  updatedAt?: string;
  rejectReason?: string;
  /** 发布进审核/驳回的时间（用于通知/审计）；默认 createdAt。 */
  submittedAt?: string;
}

const LISTINGS: ListingSeed[] = [
  {
    key: 'xm4',
    title: '索尼 WH-1000XM4 头戴式降噪耳机（黑色）',
    description:
      '2022 年入手的国行黑色 XM4，一直贴膜带收纳盒使用，降噪和续航都正常，充一次电还能听一周多。耳罩无破损，头梁有轻微使用痕迹，附原装收纳盒、3.5mm 音频线和 Type-C 充电线。明德楼或图书馆南门面交，可当场试听。',
    category: 'digital', seller: 'chenyu', condition: '轻微使用', price: 600, originalPrice: 1999,
    campus: '中关村校区', tradeMethod: 'meetup', pickupLocation: '图书馆南门', negotiable: false,
    tags: ['耳机', '降噪', '索尼', '通勤', '图书馆'], status: 'sold',
    image: 'digital-headphones-sony.jpg', views: 412, createdAt: at(12, '09:00'),
  },
  {
    key: 'guitar',
    title: '雅马哈 F310 民谣吉他 41 寸 + 原装琴包',
    description:
      '大一社团招新时买的雅马哈 F310，41 寸原木色，音色很稳，适合零基础和弹唱。琴颈平直、弦距调过，不打品；面板有正常使用的小磕碰，不影响音色。送原装琴包、背带、变调夹和两包备用琴弦。毕业季带不走，学生活动中心面交，可试弹。',
    category: 'hobbies', seller: 'jiahe', condition: '明显使用', price: 380, originalPrice: 899,
    campus: '中关村校区', tradeMethod: 'meetup', pickupLocation: '学生活动中心', negotiable: true,
    tags: ['吉他', '民谣', '乐器', '毕业季', '可试弹'], status: 'active',
    image: 'hobbies-guitar.jpg', views: 165, createdAt: at(11, '16:00'),
  },
  {
    key: 'mxkeys',
    title: '罗技 MX Keys 无线键盘 + 原装掌托',
    description:
      '罗技 MX Keys 全尺寸无线键盘，深空灰，带原装掌托。2023 年双十一购入，键帽无打油，背光、多设备切换和 Type-C 充电都正常，电池续航很好。换机械键盘后闲置，包装盒和接收器都在。明德楼一层大厅面交，可现场连电脑试打。',
    category: 'digital', seller: 'chenyu', condition: '几乎全新', price: 280, originalPrice: 699,
    campus: '中关村校区', tradeMethod: 'meetup', pickupLocation: '明德楼一层大厅', negotiable: true,
    tags: ['键盘', '外设', '罗技', '办公', '无线'], status: 'active',
    image: 'digital-keyboard-mxkeys.jpg', views: 233, createdAt: at(11, '10:00'),
  },
  {
    key: 'kindle',
    title: 'Kindle 电子书阅读器 8G（带保护套 + 充电线）',
    description:
      'Kindle 电子书阅读器，8G 内存，黑色，带磁吸保护套和充电线。屏幕贴膜，无坏点，背光均匀，电池能撑两三周，已重置为出厂设置。考研时用它背单词看论文，现在改用 iPad 了。可当面验机，图书馆南门面交。',
    category: 'digital', seller: 'chenyu', condition: '轻微使用', price: 320, originalPrice: 998,
    campus: '中关村校区', tradeMethod: 'meetup', pickupLocation: '图书馆南门', negotiable: true,
    tags: ['Kindle', '电子书', '阅读器', '考研'], status: 'reserved',
    image: 'digital-kindle.jpg', views: 198, createdAt: at(10, '15:00'),
  },
  {
    key: 'lamp',
    title: '北欧风 金属护眼台灯（黑色，可调角度）',
    description:
      '北欧风金属护眼台灯，黑色，灯头角度可调，光线柔和不刺眼，适合书桌阅读。宿舍书桌用了一年多，灯头和电源线都完好，底座有正常摆放痕迹。毕业清宿舍出，附原装电源线和说明书。中关村校区学生活动中心面交，可当场通电看灯。',
    category: 'dorm', seller: 'chengyu', condition: '轻微使用', price: 72, originalPrice: 169,
    campus: '中关村校区', tradeMethod: 'meetup', pickupLocation: '学生活动中心', negotiable: true,
    tags: ['台灯', '宿舍', '护眼', '北欧', '毕业季'], status: 'sold',
    image: 'dorm-desk-lamp.jpg', views: 201, createdAt: at(10, '10:00'),
  },
  {
    key: 'communication',
    title: '《传播学教程》郭庆光 第二版 + 手写框架笔记',
    description:
      '新闻学院专业课教材，郭庆光《传播学教程》第二版（中国人民大学出版社）。书内有重点划线，另附一本按章节整理的手写框架笔记和期末名词解释清单，复习时很省时间。封面有轻微折角，内页干净无缺页。图书馆南门或公共教学楼大厅面交。',
    category: 'books', seller: 'shuning', condition: '轻微使用', price: 28, originalPrice: 59,
    campus: '中关村校区', tradeMethod: 'meetup', pickupLocation: '图书馆南门', negotiable: true,
    tags: ['教材', '新闻传播', '考研', '有笔记', '人大出版社'], status: 'active',
    image: 'books-communication.jpg', views: 186, createdAt: at(10, '11:00'),
  },
  {
    key: 'coat',
    title: '优衣库 轻型羽绒服 女 M 码 明黄色',
    description:
      '优衣库轻型羽绒服，女款 M 码，明黄色，轻薄保暖，收纳起来只有一小卷。去年冬天买的，穿过三四次，无污渍无破损，拉链顺滑，洗过一次。换风格了所以出掉，适合秋冬通勤或去图书馆。中关村校区图书馆南门面交，可试穿。',
    category: 'fashion', seller: 'leyi', condition: '几乎全新', price: 150, originalPrice: 399,
    campus: '中关村校区', tradeMethod: 'both', pickupLocation: '图书馆南门', negotiable: true,
    tags: ['羽绒服', '优衣库', '冬装', '通勤'], status: 'active',
    image: 'fashion-down-jacket.jpg', views: 134, createdAt: at(9, '12:00'),
  },
  {
    key: 'kaoyan',
    title: '考研英语一 黄皮书真题 2015–2024 + 高频词汇本',
    description:
      '考研英语一黄皮书真题 2015—2024 共 10 年，解析全，做过的部分用铅笔标注，可擦掉重刷。另送一本自己整理的高频词汇和长难句笔记。去年备考时买的，现已上岸，希望传给下一届学弟学妹。图书馆南门面交，也可以快递。',
    category: 'books', seller: 'suwan', condition: '轻微使用', price: 45, originalPrice: 128,
    campus: '中关村校区', tradeMethod: 'both', pickupLocation: '图书馆南门', negotiable: true,
    tags: ['考研', '英语一', '真题', '黄皮书', '上岸'], status: 'active',
    image: 'books-kaoyan-english.jpg', views: 142, createdAt: at(9, '16:00'),
  },
  {
    key: 'macbook',
    title: 'MacBook Air M1 13 寸 8G+256G 深空灰',
    description:
      '2021 年入手的 MacBook Air M1，8G 内存 + 256G 硬盘，深空灰。电池循环 187 次，健康度 88%，日常写代码、看论文和剪片子都很流畅。A 面有一处小划痕，屏幕无坏点，键盘正常。附原装 30W 充电器和编织线，可当面登录验机。明德楼一层大厅面交。',
    category: 'digital', seller: 'xubai', condition: '轻微使用', price: 1680, originalPrice: 7999,
    campus: '中关村校区', tradeMethod: 'meetup', pickupLocation: '明德楼一层大厅', negotiable: false,
    tags: ['电脑', 'MacBook', '轻薄本', '苹果', '可验机'], status: 'active',
    image: 'digital-macbook.jpg', views: 322, createdAt: at(9, '14:00'),
  },
  {
    key: 'giant',
    title: '捷安特 公路自行车 S 码｜通勤骑行两用',
    description:
      '捷安特铝合金公路自行车，S 码，适合 165—175cm。车架轻，变速顺畅，日常从宿舍骑到明德楼、周末去圆明园都很轻松。去年开学前做过一次保养，换过刹车皮，车灯和车锁一起送。车架有正常使用的小磕碰。中关村校区学生活动中心看车，可试骑。',
    category: 'transport', seller: 'chenyu', condition: '轻微使用', price: 520, originalPrice: 1698,
    campus: '中关村校区', tradeMethod: 'meetup', pickupLocation: '学生活动中心', negotiable: true,
    tags: ['自行车', '捷安特', '通勤', '公路车', '可试骑'], status: 'active',
    image: 'transport-giant-bike.jpg', views: 268, createdAt: at(9, '10:00'),
  },
  {
    key: 'humidifier',
    title: '小鲸鱼 桌面加湿器 2.5L（静音带夜灯）',
    description:
      '小鲸鱼造型桌面加湿器，2.5L 水箱，静音雾化，带小夜灯，放宿舍床头刚刚好。秋天开暖气时用了几次，出雾量正常，没有水垢。送一根 Type-C 充电线和备用棉棒。通州校区快递服务站寄出，也可以约图书馆大厅面交。',
    category: 'dorm', seller: 'yining', condition: '轻微使用', price: 85, originalPrice: 149,
    campus: '通州校区', tradeMethod: 'express', pickupLocation: '快递服务站', negotiable: true,
    tags: ['加湿器', '宿舍', '静音', '秋冬'], status: 'active',
    image: 'dorm-humidifier.jpg', views: 88, createdAt: at(9, '09:30'),
  },
  {
    key: 'anker',
    title: 'Anker 65W 氮化镓三口充电器（2C1A）',
    description:
      'Anker 安克 65W 氮化镓充电器，2 个 Type-C + 1 个 USB-A，同时给笔记本、手机和耳机充电没问题。年初买的，带原装线和包装盒，插脚可折叠，出差旅行很省地方。后来换了 100W 的，这个闲置出。中关村校区快递服务站或教学楼大厅面交。',
    category: 'digital', seller: 'chenyu', condition: '几乎全新', price: 65, originalPrice: 149,
    campus: '中关村校区', tradeMethod: 'both', pickupLocation: '快递服务站', negotiable: true,
    tags: ['充电器', '氮化镓', 'Anker', '数码', '出行'], status: 'active',
    image: 'digital-charger-anker.jpg', views: 87, createdAt: at(8, '11:00'),
  },
  {
    key: 'journalism',
    title: '《新闻学概论》李良荣 第七版 + 期末复习提纲',
    description:
      '新闻学专业基础课教材，李良荣《新闻学概论》第七版（复旦大学出版社）。重点章节有荧光笔标注，另附打印版期末复习提纲和老师给的思考题整理。书脊完好，无缺页。图书馆南门面交，周三下午考完试就可以取。',
    category: 'books', seller: 'shuning', condition: '轻微使用', price: 36, originalPrice: 59,
    campus: '中关村校区', tradeMethod: 'meetup', pickupLocation: '图书馆南门', negotiable: true,
    tags: ['教材', '新闻学', '有笔记', '期末'], status: 'sold',
    image: 'books-journalism.jpg', views: 97, createdAt: at(8, '14:00'),
  },
  {
    key: 'desk',
    title: '宿舍小书桌 100×60cm｜白色简约款',
    description:
      '白色简约小书桌，100×60cm，放得下 14 寸电脑、台灯和几本教材。桌面有轻微使用痕迹，无磕碰，桌腿稳固。因为在苏州校区，搬宿舍带不走，只能自提，可以帮忙拆成两块板。苏州校区宿舍楼下或图书馆大厅面交。',
    category: 'dorm', seller: 'bailu', condition: '明显使用', price: 48, originalPrice: 129,
    campus: '苏州校区', tradeMethod: 'meetup', pickupLocation: '图书馆大厅', negotiable: true,
    tags: ['书桌', '宿舍', '学习', '白色', '自提'], status: 'active',
    image: 'dorm-bed-desk.jpg', views: 63, createdAt: at(8, '10:00'),
  },
  {
    key: 'vinyl',
    title: '铁三角 AT-LP60X 黑胶唱机 + 唱针 + 2 张唱片',
    description:
      '铁三角 Audio-Technica AT-LP60X 全自动黑胶唱机，带原装唱针、RCA 音频线和电源。买来听了半年，转速稳定，皮带和唱针状态都很好。送两张自留的黑胶（爵士和 City Pop 各一张）。因为搬家出，明德楼一层大厅面交，可上门试听。',
    category: 'hobbies', seller: 'yuan', condition: '几乎全新', price: 520, originalPrice: 1399,
    campus: '中关村校区', tradeMethod: 'meetup', pickupLocation: '明德楼一层大厅', negotiable: true,
    tags: ['黑胶', '唱片机', '音乐', '铁三角', '复古'], status: 'active',
    image: 'hobbies-vinyl.jpg', views: 147, createdAt: at(8, '16:00'),
  },
  {
    key: 'econ',
    title: '曼昆《经济学原理》第八版 上下册 + 课后题答案',
    description:
      '曼昆《经济学原理》第八版，微观、宏观上下两册，北大出版社中文版。大一通识课用的教材，几乎没怎么翻，页边有少量铅笔笔记。附自己打印的课后习题答案和期末重点。中关村校区图书馆南门面交，价格可小刀。',
    category: 'books', seller: 'yunshu', condition: '几乎全新', price: 62, originalPrice: 128,
    campus: '中关村校区', tradeMethod: 'both', pickupLocation: '图书馆南门', negotiable: true,
    tags: ['经济学', '教材', '曼昆', '通识课'], status: 'active',
    image: 'books-economics.jpg', views: 98, createdAt: at(7, '10:00'),
  },
  {
    key: 'smartband',
    title: '小米手环 8 NFC 版 + 2 条备用表带',
    description:
      '小米手环 8 NFC 版，黑色，支持门禁卡和公交卡模拟，睡眠监测和心率都正常。买来戴了两个月，屏幕无划痕，换表带了所以出。附原装充电线、包装盒和两条备用表带（黑色、浅灰）。中关村校区学生活动中心面交。',
    category: 'digital', seller: 'chenyu', condition: '轻微使用', price: 95, originalPrice: 249,
    campus: '中关村校区', tradeMethod: 'meetup', pickupLocation: '学生活动中心', negotiable: true,
    tags: ['手环', '智能穿戴', 'NFC', '小米', '运动'], status: 'active',
    image: 'digital-smartband.jpg', views: 116, createdAt: at(7, '15:00'),
  },
  {
    key: 'philosophy',
    title: '《西方哲学史》罗素 上下卷（商务印书馆）',
    description:
      '罗素《西方哲学史》上下卷，商务印书馆汉译世界学术名著丛书，精装。大二通识课读完，整体几乎全新，只在最后几页有铅笔划线。毕业清书架，想留给喜欢哲学的同学。中关村校区学生活动中心面交，可以拆开只买上册。',
    category: 'books', seller: 'chengyu', condition: '几乎全新', price: 55, originalPrice: 96,
    campus: '中关村校区', tradeMethod: 'meetup', pickupLocation: '学生活动中心', negotiable: true,
    tags: ['哲学', '通识', '毕业季', '课外阅读', '商务印书馆'], status: 'active',
    image: 'books-philosophy.jpg', views: 132, createdAt: at(7, '11:00'),
  },
  {
    key: 'badminton',
    title: '迪卡侬 羽毛球拍 BR 590 对拍 + 6 只球',
    description:
      '迪卡侬 BR 590 羽毛球拍一对，全碳素轻量拍，含原装拍包。大二体育课和社团活动用了几次，拍网没有断线，手胶刚换过。送 6 只未拆封的羽毛球。通州校区食堂门口或图书馆大厅面交，可以现场对拉两球。',
    category: 'sports', seller: 'jianshan', condition: '几乎全新', price: 88, originalPrice: 199,
    campus: '通州校区', tradeMethod: 'meetup', pickupLocation: '食堂门口', negotiable: true,
    tags: ['羽毛球', '球拍', '运动', '双人'], status: 'reserved',
    image: 'sports-badminton.jpg', views: 84, createdAt: at(7, '09:00'),
  },
  {
    key: 'sneakers',
    title: 'New Balance 574 复古跑鞋 38 码 卡其棕',
    description:
      'New Balance 574 经典复古跑鞋，38 码，卡其棕色麂皮拼接。平时穿 37.5 刚好，只穿过几次，鞋底几乎没磨损，鞋面干净，鞋盒还在。因为脚变宽了穿着有点挤，所以出给有缘人。苏州校区图书馆大厅或食堂门口面交，可试穿。',
    category: 'fashion', seller: 'mia', condition: '几乎全新', price: 180, originalPrice: 599,
    campus: '苏州校区', tradeMethod: 'meetup', pickupLocation: '图书馆大厅', negotiable: true,
    tags: ['运动鞋', 'NB', '复古', '穿搭', '38码'], status: 'active',
    image: 'fashion-sneakers.jpg', views: 103, createdAt: at(7, '14:00'),
  },
  {
    key: 'instant',
    title: '富士 instax mini 11 拍立得（奶白）+ 20 张相纸',
    description:
      '富士 instax mini 11 拍立得，奶白色，买来拍毕业季和社团合照用的，快门和闪光灯都正常，机身没有磕碰。附原装手绳、电池和 20 张未拆封的相纸。最近改用数码相机了，希望它能继续记录大家的校园时光。图书馆南门或学生活动中心面交。',
    category: 'digital', seller: 'zhixia', condition: '几乎全新', price: 260, originalPrice: 599,
    campus: '中关村校区', tradeMethod: 'meetup', pickupLocation: '图书馆南门', negotiable: true,
    tags: ['拍立得', '富士', '相机', '毕业季', '相纸'], status: 'active',
    image: 'digital-instant-camera.jpg', views: 274, createdAt: at(6, '10:00'),
  },
  {
    key: 'dahon',
    title: '大行 DAHON EEZZ 折叠自行车｜16 寸 9 速',
    description:
      '大行 DAHON EEZZ 竖折系列，16 寸 9 速，银白色车架，折叠后可以推进地铁和宿舍。去年买的，平时从通州宿舍骑到教学楼，车况很好，刹车和变速都刚调过。送车铃和便携打气筒。通州校区图书馆大厅面交，可试骑后再决定。',
    category: 'transport', seller: 'jianshan', condition: '轻微使用', price: 420, originalPrice: 1099,
    campus: '通州校区', tradeMethod: 'meetup', pickupLocation: '图书馆大厅', negotiable: true,
    tags: ['折叠车', '通勤', '大行', '毕业季', '可试骑'], status: 'active',
    image: 'transport-folding-bike.jpg', views: 121, createdAt: at(6, '16:00'),
  },
  {
    key: 'algorithms',
    title: '《算法导论》第三版 英文影印版 + 习题册',
    description:
      '《算法导论》第三版（Introduction to Algorithms），机械工业出版社英文影印版，附一本自己整理的章节习题思路。书比较厚，书角有轻微磨损，内页干净，没有缺页。考研和准备算法面试都适用。中关村校区明德楼一层大厅面交。',
    category: 'books', seller: 'chenyu', condition: '轻微使用', price: 68, originalPrice: 128,
    campus: '中关村校区', tradeMethod: 'meetup', pickupLocation: '明德楼一层大厅', negotiable: true,
    tags: ['计算机', '算法', '考研', '教材', '英文'], status: 'active',
    image: 'books-algorithms.jpg', views: 211, createdAt: at(6, '11:00'),
  },
  {
    key: 'speaker',
    title: 'JBL Flip 5 便携蓝牙音箱（黑色）',
    description:
      'JBL Flip 5 便携蓝牙音箱，黑色，IPX7 防水，续航约 12 小时，小巧但有劲的低音。一直放宿舍听歌用，蓝牙连接快，按键灵敏，底部有轻微桌面使用痕迹，不影响音质。附原装充电线和收纳袋。中关村校区图书馆南门面交，可现场连手机试听。',
    category: 'hobbies', seller: 'chenyu', condition: '轻微使用', price: 360, originalPrice: 899,
    campus: '中关村校区', tradeMethod: 'meetup', pickupLocation: '图书馆南门', negotiable: true,
    tags: ['音箱', 'JBL', '蓝牙', '宿舍', '毕业季'], status: 'reserved',
    image: 'hobbies-speaker.jpg', views: 187, createdAt: at(6, '14:00'),
  },
  {
    key: 'backpack',
    title: '学院风双肩包 可放 14 寸电脑（灰蓝色）',
    description:
      '灰蓝色学院风双肩包，有独立电脑仓，能放下 14 寸笔记本和几本教材。背带加厚，侧面有防盗口袋和水杯位。用了两个月，拉链和肩带都完好，无明显污渍。因为换了单肩包所以出。张自忠路校区校门内侧或教学楼大厅面交。',
    category: 'fashion', seller: 'shuyan', condition: '几乎全新', price: 58, originalPrice: 159,
    campus: '张自忠路校区', tradeMethod: 'meetup', pickupLocation: '校门内侧', negotiable: true,
    tags: ['双肩包', '学院风', '电脑包', '通勤'], status: 'active',
    image: 'fashion-backpack.jpg', views: 79, createdAt: at(5, '15:00'),
  },
  {
    key: 'camera',
    title: '富士 X100F 复古数码相机 + 原装皮套',
    description:
      '富士 X100F 复古旁轴数码相机，2430 万像素，23mm F2 定焦镜头，胶片模拟直出很好看，非常适合拍校园和毕业照。快门数不到 6000，传感器干净，机身有轻微使用痕迹，功能一切正常。附原装皮套、电池和充电器。学生活动中心面交，可试拍后再付款。',
    category: 'digital', seller: 'jiahe', condition: '轻微使用', price: 1380, originalPrice: 6999,
    campus: '中关村校区', tradeMethod: 'meetup', pickupLocation: '学生活动中心', negotiable: false,
    tags: ['相机', '富士', 'X100F', '摄影', '毕业季'], status: 'reserved',
    image: 'digital-camera-fuji.jpg', views: 356, createdAt: at(5, '10:00'),
  },
  {
    key: 'wardrobe',
    title: '毕业季｜原木色两门衣柜（可拆装，自提）',
    description:
      '原木色两门衣柜，宽 80cm、高 180cm，挂衣杆和隔板都完好，收纳空间足够。开学时 499 买的，用了两年，毕业带不走所以低价出。可以拆成板子搬走，需要自己上门自提（中关村校区学生活动中心旁宿舍楼下）。送三个衣架。',
    category: 'dorm', seller: 'chengyu', condition: '轻微使用', price: 128, originalPrice: 499,
    campus: '中关村校区', tradeMethod: 'meetup', pickupLocation: '学生活动中心', negotiable: true,
    tags: ['衣柜', '毕业季', '宿舍', '实木', '自提'], status: 'active',
    image: 'dorm-wardrobe.jpg', views: 156, createdAt: at(5, '11:00'),
  },
  {
    key: 'camping',
    title: '骆驼 户外露营折叠椅两把 + 防潮垫 + 露营灯',
    description:
      '骆驼户外露营折叠椅两把（卡其色），加厚帆布，承重稳，折叠后不占地方。再加一张 200×200cm 的防潮垫和一盏充电露营灯，去年秋游露营用过两次，无破损无污渍。苏州校区食堂门口面交，周末去独墅湖或公园野餐刚好用得上。',
    category: 'sports', seller: 'zimo', condition: '轻微使用', price: 78, originalPrice: 218,
    campus: '苏州校区', tradeMethod: 'both', pickupLocation: '食堂门口', negotiable: true,
    tags: ['露营', '折叠椅', '户外', '周末'], status: 'active',
    image: 'sports-camping.jpg', views: 99, createdAt: at(5, '14:00'),
  },
  {
    key: 'law',
    title: '法硕联考《考试分析》+ 配套背诵手册（2025 版）',
    description:
      '2025 法硕联考《考试分析》和分析配套背诵手册，另附自己整理的法理学、宪法学框架图。重点用不同颜色标过，有些页边有口诀笔记，背诵起来很快。跨考法硕时买的，现在已上岸。通州校区图书馆大厅或公共教学楼大厅面交，可小刀。',
    category: 'books', seller: 'yinuo', condition: '轻微使用', price: 78, originalPrice: 160,
    campus: '通州校区', tradeMethod: 'both', pickupLocation: '图书馆大厅', negotiable: true,
    tags: ['法硕', '考研', '法学', '资料', '有笔记'], status: 'pending',
    image: 'books-law.jpg', views: 63, createdAt: at(3, '14:00'),
  },
  {
    key: 'airpods',
    title: 'AirPods Pro 2 USB-C 国行 + 原装充电仓',
    description:
      'AirPods Pro 2（USB-C 接口）国行版，去年双十一购入，降噪和通透模式都正常，电池健康。耳塞换了新的小号，充电仓有保护套，盒子和说明书都在。因为换了头戴式耳机所以出。支持中关村校区图书馆南门当面试听，可验序列号。',
    category: 'digital', seller: 'yuan', condition: '几乎全新', price: 520, originalPrice: 1899,
    campus: '中关村校区', tradeMethod: 'both', pickupLocation: '图书馆南门', negotiable: true,
    tags: ['耳机', 'AirPods', '苹果', '降噪'], status: 'pending',
    image: 'digital-earbuds-airpods.jpg', views: 92, createdAt: at(3, '10:00'),
  },
  {
    key: 'suitcase',
    title: '奶白色 24 寸行李箱（万向轮 + TSA 海关锁）',
    description:
      '奶白色 24 寸行李箱，PC 材质，静音万向轮很顺滑，带 TSA 海关锁和扩展层。去年开学带来学校，用过两次，箱体无凹痕，拉杆和拉链都正常。现在换了更大的箱子，这个闲置出。张自忠路校区校门内侧面交，可当场试拉。',
    category: 'other', seller: 'shuyan', condition: '几乎全新', price: 120, originalPrice: 399,
    campus: '张自忠路校区', tradeMethod: 'meetup', pickupLocation: '校门内侧', negotiable: true,
    tags: ['行李箱', '出行', '24寸', 'TSA锁', '毕业季'], status: 'active',
    image: 'other-suitcase.jpg', views: 84, createdAt: at(4, '16:00'),
  },
  {
    key: 'dumbbells',
    title: '迪卡侬 六角包胶哑铃一对（单只 10kg）',
    description:
      '迪卡侬六角包胶哑铃一对，单只 10kg，六角设计防滚，包胶落地不响。宿舍健身用了一段时间，成色不错，只有一个配重片边角有一点磨损。因为要搬去校外健身房，所以便宜出。中关村校区学生活动中心面交，自提有点沉，建议带个同学。',
    category: 'sports', seller: 'xubai', condition: '轻微使用', price: 145, originalPrice: 299,
    campus: '中关村校区', tradeMethod: 'meetup', pickupLocation: '学生活动中心', negotiable: true,
    tags: ['哑铃', '力量训练', '健身', '宿舍'], status: 'active',
    image: 'sports-dumbbells.jpg', views: 90, createdAt: at(4, '10:00'),
  },
  {
    key: 'onlinecourse',
    title: '2026 考研英语全程班网课（可共享账号）',
    description:
      '某机构 2026 考研英语全程班，包含基础、强化和冲刺三个阶段，名师讲义和模考卷齐全。账号可以共享到今年 12 月底，适合自制力强、想省报班费的同学。价格可议，有意私信。',
    category: 'digital', seller: 'leyi', condition: '几乎全新', price: 120, originalPrice: 899,
    campus: '中关村校区', tradeMethod: 'meetup', pickupLocation: '公共教学楼大厅', negotiable: true,
    tags: ['考研', '网课', '英语', '资料'], status: 'rejected',
    image: 'digital-online-course.jpg', views: 31, createdAt: at(4, '09:00'),
    updatedAt: at(3, '10:00'),
    rejectReason: '虚拟商品及账号共享存在版权风险，平台不支持上架；请改为出售纸质资料或实体课程讲义。',
  },
  {
    key: 'clothesbundle',
    title: '换季衣橱整理｜卫衣 + 衬衫 + 针织开衫（M 码打包）',
    description:
      '换季整理衣橱，三件一起打包：墨绿色圆领卫衣、白色牛津纺衬衫、燕麦色针织开衫，都是女款 M 码，无破损无污渍，洗过晒过。单买也可以，打包更划算。可以先看细节图，中关村校区学生活动中心面交。',
    category: 'fashion', seller: 'zhixia', condition: '轻微使用', price: 88, originalPrice: 268,
    campus: '中关村校区', tradeMethod: 'meetup', pickupLocation: '学生活动中心', negotiable: true,
    tags: ['衣服', '打包', '卫衣', '衬衫', 'M码'], status: 'draft',
    image: 'fashion-clothes-bundle.jpg', views: 6, createdAt: at(1, '21:00'),
  },
  {
    key: 'skincare',
    title: '兰蔻 水乳护肤套装（全新未拆，朋友送的）',
    description:
      '兰蔻水乳护肤套装，全新未拆，朋友出国带回来送的，不太适合我的肤质所以转出。包装完整，有礼盒和手提袋，支持中关村校区快递服务站当面交易。专柜价一千多，现在便宜出，诚心要的可以小刀。',
    category: 'other', seller: 'zaixi', condition: '全新未拆', price: 199, originalPrice: 1280,
    campus: '中关村校区', tradeMethod: 'both', pickupLocation: '快递服务站', negotiable: true,
    tags: ['护肤', '兰蔻', '全新', '礼盒'], status: 'off_shelf',
    image: 'other-skincare.jpg', views: 128, createdAt: at(6, '13:00'),
    updatedAt: at(3, '15:00'),
  },
  {
    key: 'iphone',
    title: '全新未拆 iPhone 15 128G 国行（浅蓝色）',
    description:
      '全新未拆封 iPhone 15 128G 国行浅蓝色，朋友送的礼物，自己已经有手机了所以转出。包装盒未拆，序列号可查。仅支持中关村校区快递服务站当面交易，可现场拆封验机。价格可小刀，非诚勿扰，有意请私信。',
    category: 'digital', seller: 'xingye', condition: '全新未拆', price: 1888, originalPrice: 5999,
    campus: '中关村校区', tradeMethod: 'both', pickupLocation: '快递服务站', negotiable: true,
    tags: ['iPhone', '手机', '全新', '数码'], status: 'pending',
    image: 'digital-iphone.jpg', views: 58, createdAt: at(2, '11:00'),
  },
];

// ---------------------------------------------------------------------------
// 订单（10 单，覆盖全部 7 种订单状态）
// ---------------------------------------------------------------------------
interface OrderEventSeed {
  at: string;
  actor: string | 'admin' | null;
  type: string;
  note: string;
}
interface OrderDisputeSeed {
  applicant: string;
  reason: string;
  description: string;
  status: 'open' | 'resolved_refund' | 'resolved_release';
  resolutionNote?: string;
  resolvedAt?: string;
  createdAt: string;
}
interface OrderSeed {
  key: string;
  listing: string;
  buyer: string;
  seller: string;
  amount: number;
  fee: number;
  sellerReceives: number;
  status: OrderStatus;
  orderNo: string;
  orderNoSuffix: string;
  offerKey?: string;
  handoverCode: string | null;
  handoverLocation: string;
  createdAt: string;
  paidAt: string | null;
  handedOverAt: string | null;
  confirmedAt: string | null;
  cancelledAt: string | null;
  expiresAt: string | null;
  autoConfirmAt: string | null;
  cancelReason: string | null;
  updatedAt: string;
  events: OrderEventSeed[];
  dispute?: OrderDisputeSeed;
}

function feeOf(amount: number): number {
  return Math.floor(amount * 0.02);
}

function buildOrders(): OrderSeed[] {
  const humidResolution =
    '经核对开箱照片与物流记录，出雾口确有裂纹，支持退款 85 积分；商品由卖家自行处理。';
  const disputedAt = hoursAgo(10);

  const defs: Omit<OrderSeed, 'fee' | 'sellerReceives' | 'orderNo'>[] = [
    // 1) 已完成（双评）：知夏买陈屿的 XM4（由接受的报价成交）
    {
      key: 'xm4', listing: 'xm4', buyer: 'zhixia', seller: 'chenyu', amount: 600, status: 'completed',
      orderNoSuffix: '7C2A91', offerKey: 'off-xm4-zhixia', handoverCode: '482917', handoverLocation: '图书馆南门',
      createdAt: at(12, '09:55'), paidAt: at(12, '10:00'), handedOverAt: at(11, '19:00'), confirmedAt: at(11, '19:30'),
      cancelledAt: null, expiresAt: null, autoConfirmAt: null, cancelReason: null, updatedAt: at(11, '19:30'),
      events: [
        { at: at(12, '09:55'), actor: 'zhixia', type: 'created', note: '买家发起订单，等待支付' },
        { at: at(12, '10:00'), actor: 'zhixia', type: 'paid', note: '买家已支付，积分已冻结，等待卖家交接' },
        { at: at(11, '19:00'), actor: 'chenyu', type: 'handed_over', note: '卖家已确认交接' },
        { at: at(11, '19:30'), actor: 'zhixia', type: 'completed', note: '买家确认收货，订单完成，积分已结算给卖家' },
      ],
    },
    // 2) 已退款（纠纷仲裁退款）：知微买以宁的加湿器
    {
      key: 'humid', listing: 'humidifier', buyer: 'zhiwei', seller: 'yining', amount: 85, status: 'refunded',
      orderNoSuffix: '3B8E52', handoverCode: '731946', handoverLocation: '快递服务站',
      createdAt: at(9, '10:00'), paidAt: at(9, '10:06'), handedOverAt: at(8, '16:00'), confirmedAt: null,
      cancelledAt: at(7, '11:00'), expiresAt: null, autoConfirmAt: null, cancelReason: '纠纷仲裁退款',
      updatedAt: at(7, '11:00'),
      events: [
        { at: at(9, '10:00'), actor: 'zhiwei', type: 'created', note: '买家发起订单，等待支付' },
        { at: at(9, '10:06'), actor: 'zhiwei', type: 'paid', note: '买家已支付，积分已冻结，等待卖家交接' },
        { at: at(8, '16:00'), actor: 'yining', type: 'handed_over', note: '卖家已确认交接' },
        { at: at(8, '20:00'), actor: 'zhiwei', type: 'disputed', note: '买家发起售后纠纷：商品破损' },
        { at: at(7, '11:00'), actor: 'admin', type: 'dispute_refunded', note: `管理员仲裁退款：${humidResolution}` },
      ],
      dispute: {
        applicant: 'zhiwei', reason: '商品破损',
        description: '收到时出雾口有一道裂纹，加湿器会漏水，和卖家沟通后申请退款。',
        status: 'resolved_refund', resolutionNote: humidResolution,
        resolvedAt: at(7, '11:00'), createdAt: at(8, '20:00'),
      },
    },
    // 3) 已完成（双评）：苏晚买书宁的《新闻学概论》
    {
      key: 'news', listing: 'journalism', buyer: 'suwan', seller: 'shuning', amount: 36, status: 'completed',
      orderNoSuffix: 'D14F6A', handoverCode: '615203', handoverLocation: '图书馆南门',
      createdAt: at(7, '10:00'), paidAt: at(7, '10:03'), handedOverAt: at(6, '15:00'), confirmedAt: at(6, '15:20'),
      cancelledAt: null, expiresAt: null, autoConfirmAt: null, cancelReason: null, updatedAt: at(6, '15:20'),
      events: [
        { at: at(7, '10:00'), actor: 'suwan', type: 'created', note: '买家发起订单，等待支付' },
        { at: at(7, '10:03'), actor: 'suwan', type: 'paid', note: '买家已支付，积分已冻结，等待卖家交接' },
        { at: at(6, '15:00'), actor: 'shuning', type: 'handed_over', note: '卖家已确认交接' },
        { at: at(6, '15:20'), actor: 'suwan', type: 'completed', note: '买家确认收货，订单完成，积分已结算给卖家' },
      ],
    },
    // 4) 已完成（买家已评、卖家待评）：青禾买承宇的台灯
    {
      key: 'lamp', listing: 'lamp', buyer: 'qinghe', seller: 'chengyu', amount: 72, status: 'completed',
      orderNoSuffix: '9A6C30', handoverCode: '504831', handoverLocation: '学生活动中心',
      createdAt: at(5, '09:00'), paidAt: at(5, '09:05'), handedOverAt: at(4, '18:00'), confirmedAt: at(3, '12:00'),
      cancelledAt: null, expiresAt: null, autoConfirmAt: null, cancelReason: null, updatedAt: at(3, '12:00'),
      events: [
        { at: at(5, '09:00'), actor: 'qinghe', type: 'created', note: '买家发起订单，等待支付' },
        { at: at(5, '09:05'), actor: 'qinghe', type: 'paid', note: '买家已支付，积分已冻结，等待卖家交接' },
        { at: at(4, '18:00'), actor: 'chengyu', type: 'handed_over', note: '卖家已确认交接' },
        { at: at(3, '12:00'), actor: 'qinghe', type: 'completed', note: '买家确认收货，订单完成，积分已结算给卖家' },
      ],
    },
    // 5) 纠纷处理中（已支付，冻结 320）：乐仪买陈屿的 Kindle，屏幕划痕争议
    {
      key: 'kindle', listing: 'kindle', buyer: 'leyi', seller: 'chenyu', amount: 320, status: 'disputed',
      orderNoSuffix: 'E275B4', handoverCode: '640218', handoverLocation: '图书馆南门',
      createdAt: at(4, '14:00'), paidAt: at(4, '14:05'), handedOverAt: at(3, '18:30'), confirmedAt: null,
      cancelledAt: null, expiresAt: null, autoConfirmAt: null, cancelReason: null, updatedAt: disputedAt,
      events: [
        { at: at(4, '14:00'), actor: 'leyi', type: 'created', note: '买家发起订单，等待支付' },
        { at: at(4, '14:05'), actor: 'leyi', type: 'paid', note: '买家已支付，积分已冻结，等待卖家交接' },
        { at: at(3, '18:30'), actor: 'chenyu', type: 'handed_over', note: '卖家已确认交接' },
        { at: disputedAt, actor: 'leyi', type: 'disputed', note: '买家发起售后纠纷：屏幕有划痕，与描述不符' },
      ],
      dispute: {
        applicant: 'leyi', reason: '屏幕有划痕，与描述不符',
        description:
          '收到后发现在屏幕右下角有一道约 1cm 的细划痕，熄屏时反光能看到。下单前问过屏幕是否完好，卖家说贴了膜没问题，希望退货退款。',
        status: 'open', createdAt: disputedAt,
      },
    },
    // 6) 已取消（未支付，无流水）：星野拍下云舒的曼昆教材后取消
    {
      key: 'econ', listing: 'econ', buyer: 'xingye', seller: 'yunshu', amount: 62, status: 'cancelled',
      orderNoSuffix: '5F8D12', handoverCode: null, handoverLocation: '图书馆南门',
      createdAt: at(3, '19:40'), paidAt: null, handedOverAt: null, confirmedAt: null,
      cancelledAt: at(3, '20:26'), expiresAt: null, autoConfirmAt: null,
      cancelReason: '确认了课程版本，先不买了，抱歉打扰。', updatedAt: at(3, '20:26'),
      events: [
        { at: at(3, '19:40'), actor: 'xingye', type: 'created', note: '买家发起订单，等待支付' },
        {
          at: at(3, '20:26'), actor: 'xingye', type: 'cancelled',
          note: '买家取消订单（原因：确认了课程版本，先不买了）',
        },
      ],
    },
    // 7) 已取消（已支付后退款）：苏晚买乐仪的羽绒服，尺码不合适取消
    {
      key: 'coat', listing: 'coat', buyer: 'suwan', seller: 'leyi', amount: 150, status: 'cancelled',
      orderNoSuffix: 'B93E77', handoverCode: '294713', handoverLocation: '图书馆南门',
      createdAt: at(3, '11:00'), paidAt: at(3, '11:04'), handedOverAt: null, confirmedAt: null,
      cancelledAt: at(3, '13:00'), expiresAt: null, autoConfirmAt: null,
      cancelReason: '尺码不太合适，和卖家商量后取消', updatedAt: at(3, '13:00'),
      events: [
        { at: at(3, '11:00'), actor: 'suwan', type: 'created', note: '买家发起订单，等待支付' },
        { at: at(3, '11:04'), actor: 'suwan', type: 'paid', note: '买家已支付，积分已冻结，等待卖家交接' },
        {
          at: at(3, '13:00'), actor: 'suwan', type: 'cancelled',
          note: '买家取消订单，已冻结的 150 积分已退回买家（原因：尺码不太合适，和卖家商量后取消）',
        },
      ],
    },
    // 8) 待确认（已交接，auto_confirm_at 在未来）：一诺看见山的羽毛球拍
    {
      key: 'badminton', listing: 'badminton', buyer: 'yinuo', seller: 'jianshan', amount: 88, status: 'pending_confirm',
      orderNoSuffix: 'C46A08', handoverCode: '517409', handoverLocation: '食堂门口',
      createdAt: at(2, '18:00'), paidAt: at(2, '18:03'), handedOverAt: at(1, '12:30'), confirmedAt: null,
      cancelledAt: null, expiresAt: null, autoConfirmAt: null, cancelReason: null, updatedAt: at(1, '12:30'),
      events: [
        { at: at(2, '18:00'), actor: 'yinuo', type: 'created', note: '买家发起订单，等待支付' },
        { at: at(2, '18:03'), actor: 'yinuo', type: 'paid', note: '买家已支付，积分已冻结，等待卖家交接' },
        { at: at(1, '12:30'), actor: 'jianshan', type: 'handed_over', note: '卖家已确认交接' },
      ],
    },
    // 9) 待交接（已支付冻结 360）：知夏买陈屿的 JBL 音箱，等待图书馆南门面交
    {
      key: 'bose', listing: 'speaker', buyer: 'zhixia', seller: 'chenyu', amount: 360, status: 'pending_handover',
      orderNoSuffix: '2D9F63', handoverCode: '382615', handoverLocation: '图书馆南门',
      createdAt: at(1, '20:08'), paidAt: at(1, '20:09'), handedOverAt: null, confirmedAt: null,
      cancelledAt: null, expiresAt: null, autoConfirmAt: null, cancelReason: null, updatedAt: at(1, '20:09'),
      events: [
        { at: at(1, '20:08'), actor: 'zhixia', type: 'created', note: '买家发起订单，等待支付' },
        { at: at(1, '20:09'), actor: 'zhixia', type: 'paid', note: '买家已支付，积分已冻结，等待卖家交接' },
      ],
    },
    // 10) 待支付（expires_at = 当前时刻 + 45 分钟，避免维护任务启动即取消）
    {
      key: 'camera', listing: 'camera', buyer: 'xubai', seller: 'jiahe', amount: 1380, status: 'pending_payment',
      orderNoSuffix: 'F1A7D5', handoverCode: null, handoverLocation: '学生活动中心',
      createdAt: minutesAgo(3), paidAt: null, handedOverAt: null, confirmedAt: null,
      cancelledAt: null, expiresAt: new Date(NOW_MS + 45 * MIN_MS).toISOString(), autoConfirmAt: null,
      cancelReason: null, updatedAt: minutesAgo(3),
      events: [{ at: minutesAgo(3), actor: 'xubai', type: 'created', note: '买家发起订单，等待支付' }],
    },
  ];

  return defs.map((d) => {
    const fee = feeOf(d.amount);
    let autoConfirmAt = d.autoConfirmAt;
    if (d.key === 'badminton' && d.handedOverAt) autoConfirmAt = plusHours(d.handedOverAt, 72);
    return {
      ...d,
      autoConfirmAt,
      fee,
      sellerReceives: d.amount - fee,
      orderNo: `SJ${shanghaiYmd(d.createdAt)}-${d.orderNoSuffix}`,
    };
  });
}

const ORDERS: OrderSeed[] = buildOrders();

// ---------------------------------------------------------------------------
// 报价（陈屿收到 3 条待回复；另含 accepted / rejected / withdrawn / expired）
// ---------------------------------------------------------------------------
interface OfferSeed {
  key: string;
  listing: string;
  buyer: string;
  amount: number;
  message: string;
  status: 'pending' | 'accepted' | 'rejected' | 'withdrawn' | 'expired';
  createdAt: string;
  updatedAt: string;
  respondedAt: string | null;
  orderKey?: string;
}

const OFFERS: OfferSeed[] = [
  {
    key: 'off-xm4-zhixia', listing: 'xm4', buyer: 'zhixia', amount: 600,
    message: '学长你好，耳机还在吗？600 积分可以的话我今晚就能去图书馆南门取～',
    status: 'accepted', createdAt: at(12, '09:40'), updatedAt: at(12, '09:50'), respondedAt: at(12, '09:50'), orderKey: 'xm4',
  },
  {
    key: 'off-xm4-yuan', listing: 'xm4', buyer: 'yuan', amount: 580,
    message: '学长，XM4 580 分可以出吗？我也可以今晚去取。',
    status: 'expired', createdAt: at(12, '08:50'), updatedAt: at(12, '09:55'), respondedAt: null,
  },
  {
    key: 'off-mxkeys-yuan', listing: 'mxkeys', buyer: 'yuan', amount: 250,
    message: '学长，键盘 250 分可以出吗？掌托我一起要，明德楼面交都行。',
    status: 'pending', createdAt: at(2, '11:30'), updatedAt: at(2, '11:30'), respondedAt: null,
  },
  {
    key: 'off-mxkeys-suwan', listing: 'mxkeys', buyer: 'suwan', amount: 230,
    message: '同学你好，MX Keys 230 分可以吗？最近预算有限，不好意思～',
    status: 'rejected', createdAt: at(3, '15:00'), updatedAt: at(3, '18:20'), respondedAt: at(3, '18:20'),
  },
  {
    key: 'off-giant-jianshan', listing: 'giant', buyer: 'jianshan', amount: 450,
    message: '学长好！通州过来有点远，450 分我周末骑车去中关村取，可以吗？',
    status: 'pending', createdAt: at(1, '10:30'), updatedAt: at(1, '10:30'), respondedAt: null,
  },
  {
    key: 'off-band-xingye', listing: 'smartband', buyer: 'xingye', amount: 80,
    message: '想要手环，80 分可以吗？可以约在公共教学楼。',
    status: 'pending', createdAt: hoursAgo(8), updatedAt: hoursAgo(8), respondedAt: null,
  },
  {
    key: 'off-charger-xingye', listing: 'anker', buyer: 'xingye', amount: 50,
    message: '50 分收个充电器，可以的话今晚取。',
    status: 'withdrawn', createdAt: at(2, '14:00'), updatedAt: at(2, '14:20'), respondedAt: at(2, '14:20'),
  },
  {
    key: 'off-instant-qinghe', listing: 'instant', buyer: 'qinghe', amount: 230,
    message: '学姐你好，拍立得还在吗？230 分可以吗？想用来拍毕业季和社团合照～',
    status: 'pending', createdAt: hoursAgo(6), updatedAt: hoursAgo(6), respondedAt: null,
  },
  {
    key: 'off-sneakers-bailu', listing: 'sneakers', buyer: 'bailu', amount: 160,
    message: '同学你好，鞋子还在吗？160 分可以的话我周末去苏州校区取～',
    status: 'rejected', createdAt: at(2, '10:12'), updatedAt: at(1, '12:00'), respondedAt: at(1, '12:00'),
  },
  {
    key: 'off-kindle-xubai', listing: 'kindle', buyer: 'xubai', amount: 300,
    message: '学长，Kindle 300 分可以出吗？我明德楼附近都可以取。',
    status: 'expired', createdAt: at(5, '10:00'), updatedAt: at(4, '14:00'), respondedAt: null,
  },
];

// ---------------------------------------------------------------------------
// 会话与消息（8 个会话；知夏 ↔ 陈屿关于 JBL 音箱的 9 条自然对话）
// ---------------------------------------------------------------------------
interface MessageSeed {
  sender: string;
  content: string;
  at: string;
  read?: boolean;
}
interface ConversationSeed {
  key: string;
  listing: string;
  buyer: string;
  seller: string;
  messages: MessageSeed[];
}

const CONVERSATIONS: ConversationSeed[] = [
  {
    key: 'c-bose', listing: 'speaker', buyer: 'zhixia', seller: 'chenyu',
    messages: [
      { sender: 'zhixia', content: '学长好～看到你出的 JBL Flip 5 音箱，还在吗？', at: at(1, '19:42') },
      { sender: 'chenyu', content: '在的，黑色，蓝牙和续航都正常，平时放宿舍听歌用。', at: at(1, '19:49') },
      { sender: 'zhixia', content: '成色怎么样呀？底部有没有划痕？我主要想放宿舍窗台。', at: at(1, '19:51') },
      { sender: 'chenyu', content: '底部有一点点桌面摩擦的痕迹，不影响使用，充电线和收纳袋都在。', at: at(1, '19:55') },
      { sender: 'zhixia', content: '好呀，360 分可以出吗？可以的话我今晚下单，明晚图书馆南门取。', at: at(1, '20:02') },
      { sender: 'chenyu', content: '可以，360 就 360。明晚 7 点图书馆南门？', at: at(1, '20:05') },
      { sender: 'zhixia', content: '没问题！我已经下单啦，订单号你看下对不对～', at: at(1, '20:08') },
      { sender: 'chenyu', content: '收到啦，我明天带上音箱和充电线，到了提前发消息。', at: at(1, '20:10') },
      { sender: 'zhixia', content: '好嘞，麻烦学长啦～', at: at(1, '20:12'), read: false },
    ],
  },
  {
    key: 'c-xm4', listing: 'xm4', buyer: 'zhixia', seller: 'chenyu',
    messages: [
      { sender: 'zhixia', content: '学长，XM4 还在吗？降噪和续航怎么样？', at: at(12, '08:30') },
      { sender: 'chenyu', content: '在的，2022 年买的，一直带保护壳用，电池能撑一周多。', at: at(12, '08:35') },
      { sender: 'zhixia', content: '我主要是考研自习戴，600 分可以出吗？', at: at(12, '08:38') },
      { sender: 'chenyu', content: '可以，600 的话我把原装收纳盒和转接头一起给你。', at: at(12, '08:42') },
      { sender: 'zhixia', content: '太好了，那我发个报价～', at: at(12, '08:45') },
    ],
  },
  {
    key: 'c-journalism', listing: 'journalism', buyer: 'suwan', seller: 'shuning',
    messages: [
      { sender: 'suwan', content: '书宁你好～《新闻学概论》还有吗？笔记是全的吗？', at: at(7, '09:10') },
      { sender: 'shuning', content: '在的，第七版，正文重点都画了，还夹了一份期末提纲。', at: at(7, '09:15') },
      { sender: 'suwan', content: '太棒了，36 分可以吗？我周三下午在图书馆南门取。', at: at(7, '09:18') },
      { sender: 'shuning', content: '可以呀，周三 15:00 图书馆南门见。笔记里有些铅笔字，不介意的话～', at: at(7, '09:22') },
      { sender: 'suwan', content: '完全不介意，谢谢学姐！', at: at(7, '09:25') },
    ],
  },
  {
    key: 'c-giant', listing: 'giant', buyer: 'jianshan', seller: 'chenyu',
    messages: [
      { sender: 'jianshan', content: '学长好，捷安特还在吗？我通州校区的，周末可以来中关村看车。', at: at(1, '09:40') },
      { sender: 'chenyu', content: '在的，车况挺好，去年换过刹车皮。450 以上可以聊。', at: at(1, '09:46') },
      { sender: 'jianshan', content: '450 可以吗？我周六上午过去，顺便试试车。', at: at(1, '09:52') },
      { sender: 'jianshan', content: '如果 450 可以，我这就发个报价～', at: at(1, '09:55'), read: false },
    ],
  },
  {
    key: 'c-guitar', listing: 'guitar', buyer: 'zhixia', seller: 'jiahe',
    messages: [
      { sender: 'zhixia', content: '嘉禾！你的 F310 吉他还出吗？最近想学弹唱，可以约学生活动中心试试琴吗？', at: at(1, '17:20') },
      { sender: 'jiahe', content: '在的！可以约学生活动中心，你先上手弹两下。', at: at(1, '17:25') },
      { sender: 'zhixia', content: '太好了，我周一傍晚有空～', at: at(1, '17:28') },
      { sender: 'jiahe', content: '周一 18:00 学生活动中心见，顺便带张校园卡。', at: at(1, '17:31'), read: false },
    ],
  },
  {
    key: 'c-kindle', listing: 'kindle', buyer: 'leyi', seller: 'chenyu',
    messages: [
      { sender: 'leyi', content: '学长，Kindle 屏幕是完好的吗？有没有划痕？', at: at(4, '13:20') },
      { sender: 'chenyu', content: '正常使用痕迹，贴了膜，屏幕没问题。', at: at(4, '13:26') },
      { sender: 'leyi', content: '好的，那我下单了。', at: at(4, '13:30') },
      { sender: 'leyi', content: '学长，收到后发现右下角有一道细划痕，和描述不太一样，想问下怎么处理？', at: hoursAgo(11.3) },
      { sender: 'chenyu', content: '不好意思，我平时贴膜用没注意到，要不我退你 20 分？', at: hoursAgo(10.8) },
      { sender: 'leyi', content: '我还是想退货退款，已经申请纠纷了，等管理员处理吧。', at: hoursAgo(9.5), read: false },
    ],
  },
  {
    key: 'c-sneakers', listing: 'sneakers', buyer: 'bailu', seller: 'mia',
    messages: [
      { sender: 'bailu', content: 'Mia 你好，NB 574 是 38 码吗？平时穿 38 合适吗？', at: at(2, '10:00') },
      { sender: 'mia', content: '是 38 码，我平时 37.5 穿刚好，鞋头有一点点穿过的折痕。', at: at(2, '10:06') },
      { sender: 'bailu', content: '好呀，160 分可以吗？我在苏州校区，可以食堂门口面交。', at: at(2, '10:10') },
      { sender: 'mia', content: '最低 170 吧，160 有点低，不好意思～', at: at(2, '10:15') },
    ],
  },
  {
    key: 'c-econ', listing: 'econ', buyer: 'xingye', seller: 'yunshu',
    messages: [
      { sender: 'xingye', content: '学姐你好，曼昆经济学原理还在吗？我是数学学院大一的，想提前看看。', at: at(3, '19:30') },
      { sender: 'yunshu', content: '在的，上下册，课后题答案也在。62 分可以出。', at: at(3, '19:35') },
      { sender: 'xingye', content: '好的我先下单，晚点确认一下版本哈。', at: at(3, '19:38') },
      { sender: 'xingye', content: '不好意思学姐，同学说我们这学期用的是另一版，我先取消订单了，打扰啦！', at: at(3, '20:18') },
      { sender: 'yunshu', content: '没事，有需要再来～', at: at(3, '20:24') },
    ],
  },
];

// ---------------------------------------------------------------------------
// 收藏 / 关注 / 求购 / 评价 / 签到
// ---------------------------------------------------------------------------
// [user, listing, daysAgo, HH:MM]
const FAVORITES: [string, string, number, string][] = [
  // 知夏收藏 8 条（收藏 5+ 的要求）
  ['zhixia', 'macbook', 8, '21:00'], ['zhixia', 'mxkeys', 10, '20:00'], ['zhixia', 'guitar', 10, '20:05'],
  ['zhixia', 'econ', 6, '20:00'], ['zhixia', 'camera', 4, '21:00'], ['zhixia', 'dahon', 5, '21:00'],
  ['zhixia', 'speaker', 5, '22:00'], ['zhixia', 'sneakers', 6, '20:10'],
  // 陈屿
  ['chenyu', 'vinyl', 7, '21:00'], ['chenyu', 'philosophy', 6, '21:00'], ['chenyu', 'macbook', 8, '21:00'], ['chenyu', 'guitar', 10, '21:00'],
  // 予安
  ['yuan', 'camera', 4, '21:00'], ['yuan', 'guitar', 10, '20:00'], ['yuan', 'instant', 5, '21:00'], ['yuan', 'macbook', 8, '21:00'],
  // 苏晚
  ['suwan', 'communication', 9, '21:00'], ['suwan', 'mxkeys', 10, '21:00'], ['suwan', 'philosophy', 6, '21:00'], ['suwan', 'speaker', 5, '21:00'],
  // 书宁
  ['shuning', 'mxkeys', 10, '21:00'], ['shuning', 'vinyl', 8, '21:00'], ['shuning', 'econ', 6, '21:00'],
  // 乐仪
  ['leyi', 'sneakers', 6, '20:00'], ['leyi', 'instant', 5, '19:30'], ['leyi', 'camera', 4, '20:00'],
  // 承宇
  ['chengyu', 'giant', 8, '21:00'], ['chengyu', 'guitar', 10, '21:00'],
  // 知微
  ['zhiwei', 'macbook', 8, '21:00'], ['zhiwei', 'econ', 6, '21:00'],
  // 见山
  ['jianshan', 'giant', 8, '20:00'], ['jianshan', 'vinyl', 8, '20:05'],
  // 一诺
  ['yinuo', 'instant', 5, '19:00'], ['yinuo', 'speaker', 5, '19:05'],
  // 以宁
  ['yining', 'desk', 7, '20:00'], ['yining', 'coat', 8, '20:00'],
  // 叙白
  ['xubai', 'mxkeys', 10, '20:00'], ['xubai', 'camera', 4, '21:00'],
  // 青禾
  ['qinghe', 'guitar', 7, '20:00'], ['qinghe', 'instant', 5, '21:00'], ['qinghe', 'backpack', 4, '20:00'],
  // 星野
  ['xingye', 'macbook', 6, '21:00'], ['xingye', 'giant', 6, '21:05'], ['xingye', 'smartband', 5, '22:00'],
  // 子墨 / 白露 / Mia / 在熙 / 书言 / 维桢 / 云舒 / 嘉禾
  ['zimo', 'guitar', 8, '20:00'],
  ['bailu', 'sneakers', 6, '19:00'], ['bailu', 'instant', 5, '20:00'],
  ['mia', 'instant', 6, '12:00'], ['mia', 'communication', 8, '19:00'],
  ['zaixi', 'coat', 8, '20:00'], ['zaixi', 'backpack', 4, '19:00'],
  ['shuyan', 'coat', 7, '21:00'], ['shuyan', 'guitar', 7, '21:05'],
  ['weizhen', 'philosophy', 7, '11:00'], ['weizhen', 'communication', 7, '11:05'],
  ['yunshu', 'mxkeys', 9, '20:00'], ['yunshu', 'guitar', 9, '20:05'],
  ['jiahe', 'instant', 6, '21:00'], ['jiahe', 'macbook', 8, '21:00'],
];

const FOLLOWS: [string, string, number, string][] = [
  ['zhixia', 'chenyu', 11, '21:00'], ['zhixia', 'jiahe', 10, '21:00'], ['zhixia', 'suwan', 9, '21:00'], ['zhixia', 'shuning', 9, '21:05'],
  ['yuan', 'chenyu', 10, '21:10'], ['yuan', 'zhixia', 6, '21:10'],
  ['qinghe', 'zhixia', 6, '21:00'], ['qinghe', 'jiahe', 5, '21:00'],
  ['xingye', 'chenyu', 6, '21:10'], ['xingye', 'zhixia', 6, '21:15'],
  ['suwan', 'shuning', 8, '21:00'],
  ['leyi', 'suwan', 7, '21:00'], ['leyi', 'jiahe', 5, '21:10'],
  ['chengyu', 'chenyu', 9, '21:00'],
  ['bailu', 'mia', 5, '21:00'],
  ['jiahe', 'zhixia', 6, '21:20'],
  ['weizhen', 'suwan', 7, '11:00'],
  ['yunshu', 'chenyu', 8, '21:00'],
  ['jianshan', 'chenyu', 6, '21:00'],
  ['zhiwei', 'yunshu', 7, '21:00'],
  ['shuyan', 'jiahe', 5, '21:00'],
];

interface WantedSeed {
  user: string;
  title: string;
  description: string;
  category: CategorySlug;
  budgetMin: number | null;
  budgetMax: number | null;
  campus: Campus | null;
  status: 'open' | 'fulfilled' | 'closed';
  createdAt: string;
  updatedAt: string;
}

const WANTED: WantedSeed[] = [
  {
    user: 'shuyan', title: '求购 2025 考研英语一真题（黄皮书或考研真相）',
    description: '准备 2026 考研，想收一套英语一历年真题，有笔记没关系，解析全就行。张自忠路校区可面交，也可以快递。',
    category: 'books', budgetMin: 30, budgetMax: 55, campus: '张自忠路校区', status: 'open',
    createdAt: at(5, '10:00'), updatedAt: at(5, '10:00'),
  },
  {
    user: 'yinuo', title: '求购 通勤自行车｜通州校区，预算 200–400',
    description: '想在通州校区收一辆能日常通勤的自行车，普通代步车就行，最好带车锁。预算 200–400，可试骑。',
    category: 'transport', budgetMin: 200, budgetMax: 400, campus: '通州校区', status: 'open',
    createdAt: at(4, '18:00'), updatedAt: at(4, '18:00'),
  },
  {
    user: 'xingye', title: '求购 机械键盘（静音轴）+ 无线鼠标',
    description: '宿舍晚上打字怕吵到室友，想收一把静音轴的机械键盘，87 键或 98 键都行，最好带无线鼠标一起。',
    category: 'digital', budgetMin: 150, budgetMax: 320, campus: '中关村校区', status: 'open',
    createdAt: at(3, '21:00'), updatedAt: at(3, '21:00'),
  },
  {
    user: 'qinghe', title: '求购 民谣吉他 41 寸，新手练习用',
    description: '零基础想学吉他，收一把成色尚可的 41 寸民谣吉他，最好带琴包和变调夹，可当面试弹。',
    category: 'hobbies', budgetMin: 250, budgetMax: 450, campus: '中关村校区', status: 'open',
    createdAt: at(2, '19:00'), updatedAt: at(2, '19:00'),
  },
  {
    user: 'leyi', title: '求购 《社会研究方法》+ 统计软件教程',
    description: '准备跨考社会学，想收艾尔·巴比《社会研究方法》和一本 SPSS 教程，有笔记更好。',
    category: 'books', budgetMin: 30, budgetMax: 70, campus: '中关村校区', status: 'open',
    createdAt: at(1, '14:00'), updatedAt: at(1, '14:00'),
  },
  {
    user: 'yuan', title: '求购 拍立得或 35mm 胶片机，社团活动拍照用',
    description: '社团活动想带一台小相机，拍立得或胶片机都行，成色正常即可。已经收到了，谢谢大家～',
    category: 'digital', budgetMin: 200, budgetMax: 400, campus: '中关村校区', status: 'fulfilled',
    createdAt: at(8, '15:00'), updatedAt: at(5, '18:00'),
  },
  {
    user: 'chengyu', title: '求购 搬家纸箱 / 收纳袋（毕业清宿舍）',
    description: '清宿舍收几个大纸箱和编织袋，能装下被子和书就行。已经借到了，谢谢～',
    category: 'other', budgetMin: 5, budgetMax: 30, campus: '中关村校区', status: 'closed',
    createdAt: at(6, '10:00'), updatedAt: at(4, '15:00'),
  },
  {
    user: 'zaixi', title: '求购 iPad + Apple Pencil，记笔记用',
    description: '下学期想用 iPad 记笔记，收一台能正常使用的 iPad，最好带 Apple Pencil，预算 800–1400。',
    category: 'digital', budgetMin: 800, budgetMax: 1400, campus: '中关村校区', status: 'open',
    createdAt: at(2, '11:00'), updatedAt: at(2, '11:00'),
  },
];

interface ReviewSeed {
  orderKey: string;
  reviewer: string;
  reviewee: string;
  role: 'buyer_to_seller' | 'seller_to_buyer';
  rating: number;
  content: string;
  tags: string[];
  createdAt: string;
}

const REVIEWS: ReviewSeed[] = [
  {
    orderKey: 'xm4', reviewer: 'zhixia', reviewee: 'chenyu', role: 'buyer_to_seller', rating: 5,
    content: '耳机成色和描述一致，降噪效果很好，陈屿学长还特意带了转接头，图书馆自习终于清净了！面交也很准时，整个过程不到十分钟。',
    tags: ['描述相符', '沟通顺畅', '准时守约', '物超所值'], createdAt: at(10, '12:10'),
  },
  {
    orderKey: 'xm4', reviewer: 'chenyu', reviewee: 'zhixia', role: 'seller_to_buyer', rating: 5,
    content: '知夏同学很爽快，约在图书馆南门，几分钟就完成了交接。沟通礼貌，确认收货也很及时，欢迎下次再来淘好物～',
    tags: ['沟通顺畅', '准时守约', '爽快交易', '礼貌友好'], createdAt: at(10, '12:35'),
  },
  {
    orderKey: 'news', reviewer: 'suwan', reviewee: 'shuning', role: 'buyer_to_seller', rating: 4,
    content: '书保存得很好，重点和复习提纲都很实用，省了我不少整理时间。约面交时稍微等了几分钟，如果能提前说一声就更好了。整体还是很满意！',
    tags: ['描述相符', '沟通顺畅', '物超所值'], createdAt: at(5, '10:00'),
  },
  {
    orderKey: 'news', reviewer: 'shuning', reviewee: 'suwan', role: 'seller_to_buyer', rating: 5,
    content: '苏晚同学很守时，沟通也很礼貌，交易很顺利～希望这本书能陪她顺利上岸！',
    tags: ['沟通顺畅', '准时守约', '爽快交易', '礼貌友好'], createdAt: at(5, '11:00'),
  },
  {
    orderKey: 'lamp', reviewer: 'qinghe', reviewee: 'chengyu', role: 'buyer_to_seller', rating: 5,
    content: '台灯很有设计感，灯光柔和不刺眼，承宇学长还特意帮我试了电源线。毕业季淘到这么好的台灯太值了！',
    tags: ['描述相符', '准时守约', '物超所值'], createdAt: at(2, '20:10'),
  },
];

// 签到：[user, daysAgo...]（0 = 今天）。知夏今天未签（连续 3 天：昨天、前天、大前天），
// 陈屿今天已签（连续 5 天）；维桢连续 7 天，用于展示较长连续签到。
const CHECKINS: Record<string, number[]> = {
  zhixia: [5, 3, 2, 1],
  chenyu: [4, 3, 2, 1, 0],
  suwan: [2, 1],
  shuning: [4, 3, 2, 1],
  jiahe: [1],
  leyi: [3, 2, 1],
  chengyu: [1],
  yuan: [2, 1],
  zhiwei: [1],
  jianshan: [3, 2, 1, 0],
  yinuo: [1],
  yining: [2, 1, 0],
  xubai: [1, 0],
  yunshu: [2, 1, 0],
  qinghe: [2, 1, 0],
  zimo: [1],
  bailu: [1, 0],
  mia: [2, 1],
  zaixi: [1],
  shuyan: [2, 1],
  weizhen: [6, 5, 4, 3, 2, 1, 0],
  xingye: [1, 0],
};

// ---------------------------------------------------------------------------
// 公告 / 举报 / 审计
// ---------------------------------------------------------------------------
interface AnnouncementSeed {
  key: string;
  title: string;
  content: string;
  tag: string;
  active: boolean;
  createdAt: string;
  updatedAt: string;
}

const ANNOUNCEMENTS: AnnouncementSeed[] = [
  {
    key: 'grad', title: '「毕业季专场上线」把带不走的好物留给学弟学妹', tag: '活动', active: true,
    content: '毕业季专区已上线！教材、台灯、自行车、吉他和宿舍好物，都来自即将毕业的学长学姐。打开首页「毕业季」专区，带走一件有故事的好物，也把校园记忆传下去。',
    createdAt: at(5, '09:00'), updatedAt: at(5, '09:00'),
  },
  {
    key: 'safety', title: '交易安全提醒：坚持校内面交、当面验货', tag: '安全', active: true,
    content: '请优先选择校内公共区域面交（图书馆南门、明德楼一层大厅等），当面检查物品成色并核对交易码。不要脱离平台私下转账，不点击陌生链接；遇到可疑商品或要求站外交易的情况，请及时举报。',
    createdAt: at(8, '10:00'), updatedAt: at(8, '10:00'),
  },
  {
    key: 'rules', title: '积分规则说明：每日签到 +10，交易手续费 2%', tag: '规则', active: true,
    content: '新同学注册即赠 2000 积分；每日签到可得 10 积分，连续签到不断档。每笔交易按成交积分的 2% 收取平台手续费（向下取整），由卖家承担。积分仅用于校内模拟交易，不可充值、提现或转让。',
    createdAt: at(12, '09:00'), updatedAt: at(12, '09:00'),
  },
  {
    key: 'library', title: '期末周图书馆南门面交点延时开放提醒', tag: '通知', active: true,
    content: '期末周期间，图书馆南门面交点开放时间延长至 22:00（12 月 22 日—1 月 5 日）。请同学们在约定时间准时到达，交易完成后在订单里及时确认收货。',
    createdAt: at(2, '17:00'), updatedAt: at(2, '17:00'),
  },
  {
    key: 'launch', title: '拾集 RUC 上线：让好物在校园里再走一程', tag: '公告', active: true,
    content: '拾集 RUC 校园二手交易平台正式上线。用学号登录，发布闲置、以积分成交，让每一件好物都能在校园里继续被需要。',
    createdAt: at(12, '09:10'), updatedAt: at(12, '09:10'),
  },
  {
    key: 'beta', title: '内测邀请：首批体验官招募（已结束）', tag: '公告', active: false,
    content: '首批校园体验官招募已结束，感谢 20 多位同学的参与。欢迎大家继续在「建议反馈」里告诉我们你的想法。',
    createdAt: at(13, '09:00'), updatedAt: at(13, '09:00'),
  },
];

interface ReportSeed {
  key: string;
  reporter: string;
  targetType: 'listing' | 'user';
  targetKey: string;
  reason: string;
  description: string;
  status: 'pending' | 'resolved' | 'dismissed';
  resolutionNote: string | null;
  handledAt: string | null;
  createdAt: string;
}

const REPORT_REASONS_PENDING_SCAM = '疑似诈骗';
const REPORT_REASONS_PENDING_FAKE = '虚假描述 / 图文不符';
const REPORT_REASONS_COUNTERFEIT = '假冒伪劣 / 盗版';
const REPORT_REASONS_OTHER = '其他';

const REPORTS: ReportSeed[] = [
  {
    key: 'rep-iphone-scam', reporter: 'yuan', targetType: 'listing', targetKey: 'iphone',
    reason: REPORT_REASONS_PENDING_SCAM,
    description: '标价 1888 分远低于市场价，描述里只接受站外交易，还要求先付定金，建议管理员核实。',
    status: 'pending', resolutionNote: null, handledAt: null, createdAt: hoursAgo(20),
  },
  {
    key: 'rep-iphone-fake', reporter: 'bailu', targetType: 'listing', targetKey: 'iphone',
    reason: REPORT_REASONS_PENDING_FAKE,
    description: '商品图片和官网图一模一样，像是网图；卖家说全新未拆，但提供不了购买凭证。',
    status: 'pending', resolutionNote: null, handledAt: null, createdAt: hoursAgo(15),
  },
  {
    key: 'rep-xingye-user', reporter: 'yuan', targetType: 'user', targetKey: 'xingye',
    reason: REPORT_REASONS_PENDING_SCAM,
    description: '该账号最近连续发布远低于市场价的手机和数码产品，并且引导站外联系，请管理员核实。',
    status: 'pending', resolutionNote: null, handledAt: null, createdAt: hoursAgo(12),
  },
  {
    key: 'rep-skincare', reporter: 'leyi', targetType: 'listing', targetKey: 'skincare',
    reason: REPORT_REASONS_COUNTERFEIT,
    description: '价格明显低于专柜，包装和官网细节对不上，怀疑是高仿，希望平台核实。',
    status: 'resolved', resolutionNote: '经核查，卖家暂时无法提供购买凭证，已先将商品下架，待补充来源说明后再申请上架。',
    handledAt: at(3, '15:00'), createdAt: at(4, '21:00'),
  },
  {
    key: 'rep-communication', reporter: 'zaixi', targetType: 'listing', targetKey: 'communication',
    reason: REPORT_REASONS_OTHER,
    description: '怀疑这本教材是盗版，附带的笔记看起来像复印的。',
    status: 'dismissed', resolutionNote: '经核查，该书为正规出版社教材，手写笔记为个人整理，举报不成立。',
    handledAt: at(1, '16:30'), createdAt: at(2, '10:00'),
  },
];

// ---------------------------------------------------------------------------
// 清理 & 写入
// ---------------------------------------------------------------------------
const DELETE_ORDER = [
  'messages', 'conversations', 'point_ledger', 'point_transfers', 'order_events', 'disputes', 'reviews',
  'orders', 'offers', 'checkins', 'favorites', 'follows', 'wanted_posts', 'listing_images', 'listings',
  'reports', 'notifications', 'audit_logs', 'announcements', 'categories', 'sessions', 'point_accounts',
  'users',
];

function clearAll(): void {
  for (const table of DELETE_ORDER) run(`DELETE FROM ${table}`);
  run('DELETE FROM point_system_accounts');
  run("INSERT INTO point_system_accounts (bucket, balance, updated_at) VALUES ('mint', 0, ''), ('fee', 0, '')");
  try {
    run('DELETE FROM sqlite_sequence');
  } catch {
    // sqlite_sequence 只在存在 AUTOINCREMENT 表时才出现；忽略即可。
  }
}

const PROJECT_ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');

/** 校验每一张商品图都真实存在且非空（不依赖远程链接）。 */
function assertImagesExist(): void {
  const rows = all<{ url: string }>('SELECT DISTINCT url FROM listing_images');
  const missing: string[] = [];
  for (const row of rows) {
    if (!row.url.startsWith('/images/')) continue;
    const file = path.join(PROJECT_ROOT, 'public', ...row.url.replace(/^\/+/, '').split('/'));
    if (!fs.existsSync(file) || fs.statSync(file).size < 1000) missing.push(row.url);
  }
  if (missing.length > 0) {
    throw new Error(`种子数据引用了不存在的图片文件：${missing.join(', ')}（请确认 public/images 已就位）`);
  }
}

function seedAll(): void {
  const userId = new Map<string, number>();
  const listingIds = new Map<string, number>();
  const listingByKey = new Map<string, ListingSeed>();
  const categoryId = new Map<string, number>();
  const orderIds = new Map<string, number>();
  const offerIds = new Map<string, number>();
  const convIds = new Map<string, number>();
  const disputeIds = new Map<string, number>();
  const reportIds = new Map<string, number>();
  const announcementIds = new Map<string, number>();

  // ---- 1) 用户 -------------------------------------------------------------
  USERS.forEach((u, index) => {
    const hash = hashPassword(u.password);
    const res = run(
      `INSERT INTO users (login_id, student_no, name, nickname, password_hash, role, school, degree, grade, campus, bio, avatar_color, status, created_at, updated_at)
       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'active', ?, ?)`,
      u.loginId, u.studentNo, u.name, u.nickname, hash, u.role, u.school, u.degree, u.grade, u.campus, u.bio,
      u.avatarColor, u.createdAt, u.createdAt,
    );
    userId.set(u.key, res.lastInsertRowid);
    if (index === 0) {
      // 预留：admin id 应稳定为 1（seed 期间没有其他写入）
    }
  });
  const U = (key: string): number => {
    const id = userId.get(key);
    if (!id) throw new Error(`seed: 未知用户 ${key}`);
    return id;
  };
  const adminId = U('admin');

  // ---- 2) 分类 -------------------------------------------------------------
  for (const c of CATEGORIES) {
    const res = run(
      'INSERT INTO categories (slug, name, icon, description, sort_order) VALUES (?, ?, ?, ?, ?)',
      c.slug, c.name, c.icon, c.description, c.sortOrder,
    );
    categoryId.set(c.slug, res.lastInsertRowid);
  }

  // ---- 3) 商品 + 图片 ------------------------------------------------------
  for (const l of LISTINGS) {
    listingByKey.set(l.key, l);
    const catId = categoryId.get(l.category);
    if (!catId) throw new Error(`seed: 未知分类 ${l.category}`);
    const isPublished = !['draft', 'pending', 'rejected'].includes(l.status);
    const publishedAt = isPublished ? l.createdAt : null;
    const updatedAt = l.updatedAt ?? l.createdAt;
    const res = run(
      `INSERT INTO listings
         (seller_id, category_id, title, description, condition, price_points, original_price, campus,
          trade_method, pickup_location, negotiable, tags, status, reject_reason, view_count, favorite_count,
          created_at, updated_at, published_at, sold_at)
       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?, ?, ?, NULL)`,
      U(l.seller), catId, l.title, l.description, l.condition, l.price, l.originalPrice, l.campus,
      l.tradeMethod, l.pickupLocation, l.negotiable ? 1 : 0, JSON.stringify(l.tags), l.status,
      l.rejectReason ?? null, l.views, l.createdAt, updatedAt, publishedAt,
    );
    const lid = res.lastInsertRowid;
    listingIds.set(l.key, lid);
    run('INSERT INTO listing_images (listing_id, url, sort_order) VALUES (?, ?, 0)', lid, `/images/items/${l.image}`);
  }
  const L = (key: string): number => {
    const id = listingIds.get(key);
    if (!id) throw new Error(`seed: 未知商品 ${key}`);
    return id;
  };

  // ---- 4) 订单 + 订单事件 + 纠纷 -------------------------------------------
  for (const o of ORDERS) {
    const res = run(
      `INSERT INTO orders
         (order_no, listing_id, buyer_id, seller_id, offer_id, amount_points, fee_points, seller_receives, status,
          handover_code, handover_location, cancel_reason, paid_at, handed_over_at, confirmed_at, cancelled_at,
          expires_at, auto_confirm_at, created_at, updated_at)
       VALUES (?, ?, ?, ?, NULL, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)`,
      o.orderNo, L(o.listing), U(o.buyer), U(o.seller), o.amount, o.fee, o.sellerReceives, o.status,
      o.handoverCode, o.handoverLocation, o.cancelReason, o.paidAt, o.handedOverAt, o.confirmedAt,
      o.cancelledAt, o.expiresAt, o.autoConfirmAt, o.createdAt, o.updatedAt,
    );
    const oid = res.lastInsertRowid;
    orderIds.set(o.key, oid);
    for (const ev of o.events) {
      const actorId = ev.actor === 'admin' ? adminId : ev.actor === null ? null : U(ev.actor);
      run(
        'INSERT INTO order_events (order_id, actor_id, type, note, created_at) VALUES (?, ?, ?, ?, ?)',
        oid, actorId, ev.type, ev.note, ev.at,
      );
    }
    if (o.dispute) {
      const d = o.dispute;
      const pres = run(
        `INSERT INTO disputes (order_id, applicant_id, reason, description, status, resolution_note, resolved_by, created_at, resolved_at)
         VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)`,
        oid, U(d.applicant), d.reason, d.description, d.status,
        d.resolutionNote ?? null, d.status === 'open' ? null : adminId,
        d.createdAt, d.resolvedAt ?? null,
      );
      disputeIds.set(o.key, pres.lastInsertRowid);
    }
  }
  const O = (key: string): number => {
    const id = orderIds.get(key);
    if (!id) throw new Error(`seed: 未知订单 ${key}`);
    return id;
  };

  // 订单 → listing 状态/时间同步（保证商品状态与订单状态严格一致）
  for (const o of ORDERS) {
    const lid = L(o.listing);
    if (o.status === 'completed') {
      if (!o.confirmedAt) throw new Error(`seed: 已完成订单 ${o.key} 缺少 confirmedAt`);
      run("UPDATE listings SET status = 'sold', sold_at = ?, updated_at = ? WHERE id = ?", o.confirmedAt, o.confirmedAt, lid);
    } else if (['pending_payment', 'pending_handover', 'pending_confirm', 'disputed'].includes(o.status)) {
      run("UPDATE listings SET status = 'reserved', updated_at = ? WHERE id = ?", o.updatedAt, lid);
    } else {
      // cancelled / refunded → 商品重新回到 active
      run("UPDATE listings SET status = 'active', updated_at = ? WHERE id = ?", o.cancelledAt ?? o.updatedAt, lid);
    }
  }

  // ---- 5) 报价 -------------------------------------------------------------
  for (const of of OFFERS) {
    const listing = listingByKey.get(of.listing);
    if (!listing) throw new Error(`seed: 报价 ${of.key} 引用未知商品`);
    const res = run(
      `INSERT INTO offers (listing_id, buyer_id, seller_id, amount, message, status, order_id, created_at, updated_at, responded_at)
       VALUES (?, ?, ?, ?, ?, ?, NULL, ?, ?, ?)`,
      L(of.listing), U(of.buyer), U(listing.seller), of.amount, of.message, of.status,
      of.createdAt, of.updatedAt, of.respondedAt,
    );
    offerIds.set(of.key, res.lastInsertRowid);
  }
  for (const of of OFFERS) {
    if (of.orderKey) {
      run('UPDATE offers SET order_id = ? WHERE id = ?', O(of.orderKey), offerIds.get(of.key)!);
      run('UPDATE orders SET offer_id = ? WHERE id = ?', offerIds.get(of.key)!, O(of.orderKey));
    }
  }

  // ---- 6) 会话 + 消息 ------------------------------------------------------
  for (const c of CONVERSATIONS) {
    const firstAt = c.messages[0].at;
    const lastAt = c.messages[c.messages.length - 1].at;
    const cres = run(
      'INSERT INTO conversations (listing_id, buyer_id, seller_id, created_at, updated_at) VALUES (?, ?, ?, ?, ?)',
      L(c.listing), U(c.buyer), U(c.seller), firstAt, lastAt,
    );
    convIds.set(c.key, cres.lastInsertRowid);
    for (const m of c.messages) {
      const readAt = m.read === false ? null : plusMinutes(m.at, 2);
      run(
        'INSERT INTO messages (conversation_id, sender_id, content, kind, read_at, created_at) VALUES (?, ?, ?, ?, ?, ?)',
        cres.lastInsertRowid, U(m.sender), m.content, 'text', readAt, m.at,
      );
    }
    // 触发器会随消息写入更新 updated_at；这里再显式兜底一次，保证 = 最后一条消息时间。
    run('UPDATE conversations SET updated_at = ? WHERE id = ?', lastAt, cres.lastInsertRowid);
  }
  const C = (key: string): number => {
    const id = convIds.get(key);
    if (!id) throw new Error(`seed: 未知会话 ${key}`);
    return id;
  };

  // ---- 7) 收藏 / 关注 / 求购 -----------------------------------------------
  for (const [u, l, days, hm] of FAVORITES) {
    run('INSERT INTO favorites (user_id, listing_id, created_at) VALUES (?, ?, ?)', U(u), L(l), at(days, hm));
  }
  for (const [a, b, days, hm] of FOLLOWS) {
    run('INSERT INTO follows (follower_id, following_id, created_at) VALUES (?, ?, ?)', U(a), U(b), at(days, hm));
  }
  for (const w of WANTED) {
    run(
      `INSERT INTO wanted_posts (user_id, title, description, category_id, budget_min, budget_max, campus, status, created_at, updated_at)
       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)`,
      U(w.user), w.title, w.description, categoryId.get(w.category)!, w.budgetMin, w.budgetMax, w.campus,
      w.status, w.createdAt, w.updatedAt,
    );
  }

  // ---- 8) 评价 -------------------------------------------------------------
  for (const r of REVIEWS) {
    run(
      `INSERT INTO reviews (order_id, reviewer_id, reviewee_id, role, rating, content, tags, created_at)
       VALUES (?, ?, ?, ?, ?, ?, ?, ?)`,
      O(r.orderKey), U(r.reviewer), U(r.reviewee), r.role, r.rating, r.content, JSON.stringify(r.tags), r.createdAt,
    );
  }

  // ---- 9) 签到 + 积分账本（所有余额变动仅经 postTransfer） ------------------
  interface LedgerOp {
    ts: string;
    kind: 'grant' | 'checkin' | 'freeze' | 'release' | 'refund';
    orderKey?: string;
    memo: string;
    entries: LedgerEntryInput[];
  }
  const ops: LedgerOp[] = [];

  // 9.1 新用户注册礼：仅学生账号（管理员不发积分）
  for (const u of USERS) {
    if (u.role === 'admin') continue;
    ops.push({
      ts: u.createdAt,
      kind: 'grant',
      memo: '新用户注册礼',
      entries: [
        { userId: U(u.key), bucket: 'available', delta: 2000 },
        { bucket: 'mint', delta: -2000 },
      ],
    });
  }

  // 9.2 签到：+10 积分/天（mint -10）
  for (const [uKey, daysList] of Object.entries(CHECKINS)) {
    for (const d of daysList) {
      const ts = d === 0 ? todayCheckinTime() : at(d, '08:05');
      const date = todayInShanghai(new Date(ts));
      run('INSERT INTO checkins (user_id, date, points, created_at) VALUES (?, ?, 10, ?)', U(uKey), date, ts);
      ops.push({
        ts,
        kind: 'checkin',
        memo: '每日签到',
        entries: [
          { userId: U(uKey), bucket: 'available', delta: 10 },
          { bucket: 'mint', delta: -10 },
        ],
      });
    }
  }

  // 9.3 订单流水：冻结 / 结算 / 退款
  for (const o of ORDERS) {
    const oid = O(o.key);
    if (o.paidAt) {
      ops.push({
        ts: o.paidAt,
        kind: 'freeze',
        orderKey: o.key,
        memo: `订单 ${o.orderNo} 支付冻结 ${o.amount} 积分`,
        entries: [
          { userId: U(o.buyer), bucket: 'available', delta: -o.amount },
          { userId: U(o.buyer), bucket: 'frozen', delta: o.amount },
        ],
      });
    }
    if (o.status === 'completed' && o.confirmedAt) {
      const entries: LedgerEntryInput[] = [
        { userId: U(o.buyer), bucket: 'frozen', delta: -o.amount },
        { userId: U(o.seller), bucket: 'available', delta: o.sellerReceives },
      ];
      if (o.fee > 0) entries.push({ bucket: 'fee', delta: o.fee }); // 手续费为正数收入，保证 sum=0
      ops.push({
        ts: o.confirmedAt,
        kind: 'release',
        orderKey: o.key,
        memo: `订单 ${o.orderNo} 交易结算：卖家到账 ${o.sellerReceives} 积分，平台手续费 ${o.fee} 积分`,
        entries,
      });
    }
    if (o.status === 'refunded' && o.cancelledAt) {
      const note = o.key === 'humid' ? '纠纷仲裁退款' : '取消退款';
      ops.push({
        ts: o.cancelledAt,
        kind: 'refund',
        orderKey: o.key,
        memo: `订单 ${o.orderNo} ${note}：退回买家 ${o.amount} 积分`,
        entries: [
          { userId: U(o.buyer), bucket: 'frozen', delta: -o.amount },
          { userId: U(o.buyer), bucket: 'available', delta: o.amount },
        ],
      });
    }
    // 已支付后取消（pending_handover → cancelled）也要退回冻结积分
    if (o.status === 'cancelled' && o.paidAt && o.cancelledAt) {
      ops.push({
        ts: o.cancelledAt,
        kind: 'refund',
        orderKey: o.key,
        memo: `订单 ${o.orderNo} 取消退款：退回买家 ${o.amount} 积分`,
        entries: [
          { userId: U(o.buyer), bucket: 'frozen', delta: -o.amount },
          { userId: U(o.buyer), bucket: 'available', delta: o.amount },
        ],
      });
    }
  }

  // 时间线升序落账，账本 id 顺序 = 真实发生顺序
  ops.sort((a, b) => (a.ts < b.ts ? -1 : a.ts > b.ts ? 1 : 0));
  for (const op of ops) {
    const { transferId } = postTransfer({
      kind: op.kind,
      orderId: op.orderKey ? O(op.orderKey) : null,
      memo: op.memo,
      entries: op.entries,
    });
    run('UPDATE point_transfers SET created_at = ? WHERE id = ?', op.ts, transferId);
    run('UPDATE point_ledger SET created_at = ? WHERE transfer_id = ?', op.ts, transferId);
  }
  // 账户 updated_at 对齐最后一笔流水（在存在流水的前提下）
  run(
    `UPDATE point_accounts SET updated_at = COALESCE(
       (SELECT MAX(created_at) FROM point_ledger WHERE user_id = point_accounts.user_id), updated_at)`,
  );
  run(
    `UPDATE point_system_accounts SET updated_at = COALESCE(
       (SELECT MAX(created_at) FROM point_ledger WHERE account_key = 'system:' || point_system_accounts.bucket), updated_at)`,
  );

  // ---- 10) 通知 ------------------------------------------------------------
  const titleOf = (key: string): string => listingByKey.get(key)?.title ?? key;
  type NotifRow = { user: string; type: string; title: string; content: string; link: string | null; at: string; readAt: string | null };
  const notifications: NotifRow[] = [];
  const N = (user: string, type: string, title: string, content: string, link: string | null, createdAt: string, readAt: string | null = null): void => {
    notifications.push({ user, type, title, content, link, at: createdAt, readAt });
  };

  // 管理员：待审核商品、待处理纠纷、待处理举报（未读）+ 若干已读历史
  N('admin', 'listing', '有新的闲置等待审核', `「${titleOf('law')}」已提交审核，卖家：一诺。`, '/admin/listings', at(3, '14:05'));
  N('admin', 'listing', '有新的闲置等待审核', `「${titleOf('airpods')}」已提交审核，卖家：予安。`, '/admin/listings', at(3, '10:05'));
  N('admin', 'listing', '有新的闲置等待审核', `「${titleOf('iphone')}」已提交审核，卖家：星野。`, '/admin/listings', at(2, '11:05'));
  N('admin', 'dispute', '有新的售后纠纷待处理', `买家 乐仪 对订单「${titleOf('kindle')}」发起售后纠纷：屏幕有划痕，与描述不符。`, '/admin/disputes', hoursAgo(10));
  N('admin', 'report', '收到新的举报待处理', `用户 周予安 举报商品「${titleOf('iphone')}」：疑似诈骗。`, '/admin/reports', hoursAgo(20));
  N('admin', 'report', '收到新的举报待处理', `用户 白露 举报商品「${titleOf('iphone')}」：虚假描述 / 图文不符。`, '/admin/reports', hoursAgo(15));
  N('admin', 'report', '收到新的举报待处理', '用户 周予安 举报用户 星野：疑似诈骗，请核实其发布的低价数码商品。', '/admin/reports', hoursAgo(12));
  N('admin', 'listing', '有新的闲置等待审核', `「${titleOf('mxkeys')}」已提交审核，卖家：陈屿。`, '/admin/listings', at(11, '10:05'), at(11, '10:15'));
  N('admin', 'listing', '有新的闲置等待审核', `「${titleOf('camera')}」已提交审核，卖家：嘉禾。`, '/admin/listings', at(5, '10:05'), at(5, '10:20'));
  N('admin', 'dispute', '有新的售后纠纷待处理', `买家 宋知微 对订单「${titleOf('humidifier')}」发起售后纠纷：商品破损。`, '/admin/disputes', at(8, '20:00'), at(8, '20:20'));
  N('admin', 'report', '收到新的举报待处理', `用户 乐仪 举报商品「${titleOf('skincare')}」：假冒伪劣 / 盗版。`, '/admin/reports', at(4, '21:00'), at(4, '21:20'));
  N('admin', 'report', '收到新的举报待处理', `用户 在熙 举报商品「${titleOf('communication')}」：其他。`, '/admin/reports', at(2, '10:00'), at(2, '10:20'));

  // 知夏（未读 3：待交接提醒 / 新报价 / 嘉禾消息；已读 5）
  const zxCreated = USERS.find((u) => u.key === 'zhixia')!.createdAt;
  N('zhixia', 'system', '欢迎加入拾集 RUC', '新同学你好，学号认证通过，已赠送 2000 积分。去发布你的第一件闲置吧～', '/', plusMinutes(zxCreated, 1), plusMinutes(zxCreated, 6));
  N('zhixia', 'listing', '商品审核通过', `你发布的「${titleOf('instant')}」已通过审核并上架。`, '/me/listings', at(6, '10:25'), at(6, '11:00'));
  N('zhixia', 'order', '卖家已确认交接，请确认收货', `卖家已确认将「${titleOf('xm4')}」交接给你（订单 ${ORDERS.find((o) => o.key === 'xm4')!.orderNo}）。请检查物品无误后，在 72 小时内确认收货；逾期系统将自动确认。`, `/me/orders/${O('xm4')}`, at(11, '19:00'), at(11, '19:10'));
  N('zhixia', 'order', '订单已完成，欢迎评价', `订单 ${ORDERS.find((o) => o.key === 'xm4')!.orderNo}（${titleOf('xm4')}）已确认收货，交易完成。感谢你的信任，快来给卖家一个评价吧。`, `/me/orders/${O('xm4')}`, at(11, '19:30'), at(11, '19:40'));
  N('zhixia', 'review', '收到新评价', '陈屿 给了你 5 星评价：知夏同学很爽快，约在图书馆南门，几分钟就完成了交接。', `/user/${U('zhixia')}`, at(10, '12:35'), at(10, '13:00'));
  N('zhixia', 'order', '待交接提醒：记得当面验货', `你购买的「${titleOf('speaker')}」已支付，卖家已收到交接通知。请在约定时间到图书馆南门与卖家当面交接，确认物品无误后再确认收货。`, `/me/orders/${O('bose')}`, hoursAgo(9));
  N('zhixia', 'offer', '收到新报价', `青禾 对你的「${titleOf('instant')}」出价 230 积分，去看看是否接受。`, '/me/offers', hoursAgo(6));
  N('zhixia', 'message', '来自 嘉禾 的新消息', '周一 18:00 学生活动中心见，顺便带张校园卡。', `/messages/${C('c-guitar')}`, at(1, '17:31'));

  // 陈屿（未读 8；已读 5）
  const cyCreated = USERS.find((u) => u.key === 'chenyu')!.createdAt;
  N('chenyu', 'system', '欢迎加入拾集 RUC', '新同学你好，学号认证通过，已赠送 2000 积分。去发布你的第一件闲置吧～', '/', plusMinutes(cyCreated, 1), plusMinutes(cyCreated, 6));
  N('chenyu', 'listing', '商品审核通过', `你发布的「${titleOf('mxkeys')}」已通过审核并上架。`, '/me/listings', at(11, '10:20'), at(11, '11:00'));
  N('chenyu', 'order', '买家已支付，等待交接', `买家 知夏 已支付订单 ${ORDERS.find((o) => o.key === 'xm4')!.orderNo}（${titleOf('xm4')}），600 积分已冻结，等待你交接。请在约定地点与买家当面交付，并向买家索取 6 位交接码。交接地点：图书馆南门。`, `/me/orders/${O('xm4')}`, at(12, '10:01'), at(12, '10:10'));
  N('chenyu', 'order', '订单已完成，积分已到账', `订单 ${ORDERS.find((o) => o.key === 'xm4')!.orderNo}（${titleOf('xm4')}）已完成，588 积分已结算到你的可用余额（已扣除平台手续费 12 积分）。`, `/me/orders/${O('xm4')}`, at(11, '19:30'), at(11, '19:40'));
  N('chenyu', 'review', '收到新评价', '知夏 给了你 5 星评价：耳机成色和描述一致，陈屿学长还特意带了转接头，图书馆自习终于清净了！', `/user/${U('chenyu')}`, at(10, '12:10'), at(10, '12:30'));
  N('chenyu', 'order', '买家已支付，等待交接', `买家 知夏 已支付订单 ${ORDERS.find((o) => o.key === 'bose')!.orderNo}（${titleOf('speaker')}），360 积分已冻结，等待你交接。请在约定地点与买家当面交付，并向买家索取 6 位交接码。交接地点：图书馆南门。`, `/me/orders/${O('bose')}`, at(1, '20:10'));
  N('chenyu', 'offer', '收到新报价', `周予安 对你的「${titleOf('mxkeys')}」出价 250 积分。`, '/me/offers', at(2, '11:31'));
  N('chenyu', 'offer', '收到新报价', `何见山 对你的「${titleOf('giant')}」出价 450 积分。`, '/me/offers', at(1, '10:31'));
  N('chenyu', 'offer', '收到新报价', `许星野 对你的「${titleOf('smartband')}」出价 80 积分。`, '/me/offers', hoursAgo(8));
  N('chenyu', 'dispute', '买家发起了售后纠纷', `订单 ${ORDERS.find((o) => o.key === 'kindle')!.orderNo}（${titleOf('kindle')}）的买家发起了售后纠纷：屏幕有划痕，与描述不符。订单已进入纠纷处理，请等待管理员介入。`, `/me/orders/${O('kindle')}`, hoursAgo(10));
  N('chenyu', 'message', '来自 知夏 的新消息', '好嘞，麻烦学长啦～', `/messages/${C('c-bose')}`, at(1, '20:12'));
  N('chenyu', 'message', '来自 乐仪 的新消息', '我还是想退货退款，已经申请纠纷了，等管理员处理吧。', `/messages/${C('c-kindle')}`, hoursAgo(9.5));
  N('chenyu', 'message', '来自 何见山 的新消息', '如果 450 可以，我这就发个报价～', `/messages/${C('c-giant')}`, at(1, '09:55'));

  // 其他同学：已读/未读混合
  const yCreated = USERS.find((u) => u.key === 'yuan')!.createdAt;
  N('yuan', 'system', '欢迎加入拾集 RUC', '新同学你好，学号认证通过，已赠送 2000 积分。去发布你的第一件闲置吧～', '/', plusMinutes(yCreated, 1), plusMinutes(yCreated, 6));
  N('yuan', 'listing', '商品已提交审核', `你发布的「${titleOf('airpods')}」已提交审核，请耐心等待。`, '/me/listings', at(3, '10:05'), at(3, '10:20'));
  N('yuan', 'listing', '商品审核通过', `你发布的「${titleOf('vinyl')}」已通过审核并上架。`, '/me/listings', at(8, '16:40'), at(8, '17:00'));
  N('yuan', 'offer', '报价已失效', `你对「${titleOf('xm4')}」的 580 积分报价已失效（商品已售出）。`, '/me/offers', at(12, '09:56'), at(12, '10:10'));
  N('yuan', 'offer', '报价已提交', `你对「${titleOf('mxkeys')}」的 250 积分报价已送达卖家，等待回复。`, '/me/offers', at(2, '11:31'), at(2, '11:40'));

  const swCreated = USERS.find((u) => u.key === 'suwan')!.createdAt;
  N('suwan', 'system', '欢迎加入拾集 RUC', '新同学你好，学号认证通过，已赠送 2000 积分。去发布你的第一件闲置吧～', '/', plusMinutes(swCreated, 1), plusMinutes(swCreated, 6));
  N('suwan', 'listing', '商品审核通过', `你发布的「${titleOf('kaoyan')}」已通过审核并上架。`, '/me/listings', at(9, '16:40'), at(9, '17:00'));
  N('suwan', 'order', '订单已完成，欢迎评价', `订单 ${ORDERS.find((o) => o.key === 'news')!.orderNo}（${titleOf('journalism')}）已确认收货，交易完成。感谢你的信任，快来给卖家一个评价吧。`, `/me/orders/${O('news')}`, at(6, '15:20'), at(6, '15:30'));
  N('suwan', 'review', '收到新评价', '书宁 给了你 5 星评价：苏晚同学很守时，沟通也很礼貌，交易很顺利～希望这本书能陪她顺利上岸！', `/user/${U('suwan')}`, at(5, '11:00'), at(5, '11:20'));
  N('suwan', 'offer', '卖家婉拒了你的报价', `你给「${titleOf('mxkeys')}」的 230 积分报价被卖家婉拒了，再看看其他好物吧。`, '/me/offers', at(3, '18:21'), at(3, '18:30'));
  N('suwan', 'order', '订单已取消，积分已退回', `订单 ${ORDERS.find((o) => o.key === 'coat')!.orderNo}（${titleOf('coat')}）已取消，150 积分已退回你的可用余额，商品已重新上架。`, `/me/orders/${O('coat')}`, at(3, '13:00'), at(3, '13:10'));

  const snCreated = USERS.find((u) => u.key === 'shuning')!.createdAt;
  N('shuning', 'system', '欢迎加入拾集 RUC', '新同学你好，学号认证通过，已赠送 2000 积分。去发布你的第一件闲置吧～', '/', plusMinutes(snCreated, 1), plusMinutes(snCreated, 6));
  N('shuning', 'listing', '商品审核通过', `你发布的「${titleOf('communication')}」已通过审核并上架。`, '/me/listings', at(10, '11:20'), at(10, '11:40'));
  N('shuning', 'order', '买家已支付，等待交接', `买家 苏晚 已支付订单 ${ORDERS.find((o) => o.key === 'news')!.orderNo}（${titleOf('journalism')}），36 积分已冻结，等待你交接。`, `/me/orders/${O('news')}`, at(7, '10:04'), at(7, '10:15'));
  N('shuning', 'order', '订单已完成，积分已到账', `订单 ${ORDERS.find((o) => o.key === 'news')!.orderNo}（${titleOf('journalism')}）已完成，36 积分已结算到你的可用余额。`, `/me/orders/${O('news')}`, at(6, '15:20'), at(6, '15:35'));
  N('shuning', 'review', '收到新评价', '苏晚 给了你 4 星评价：书保存得很好，重点和复习提纲都很实用，省了我不少整理时间……整体还是很满意！', `/user/${U('shuning')}`, at(5, '10:00'), at(5, '10:20'));

  const lyCreated = USERS.find((u) => u.key === 'leyi')!.createdAt;
  N('leyi', 'system', '欢迎加入拾集 RUC', '新同学你好，学号认证通过，已赠送 2000 积分。去发布你的第一件闲置吧～', '/', plusMinutes(lyCreated, 1), plusMinutes(lyCreated, 6));
  N('leyi', 'listing', '商品审核通过', `你发布的「${titleOf('coat')}」已通过审核并上架。`, '/me/listings', at(9, '12:20'), at(9, '12:40'));
  N('leyi', 'listing', '商品未通过审核', `你发布的「${titleOf('onlinecourse')}」未通过审核：虚拟商品及账号共享存在版权风险，平台不支持上架；请改为出售纸质资料或实体课程讲义。`, '/me/listings', at(3, '10:00'), at(3, '10:20'));
  N('leyi', 'order', '卖家已确认交接，请确认收货', `卖家已确认将「${titleOf('kindle')}」交接给你（订单 ${ORDERS.find((o) => o.key === 'kindle')!.orderNo}）。请检查物品无误后，在 72 小时内确认收货；逾期系统将自动确认。`, `/me/orders/${O('kindle')}`, at(3, '18:30'), at(3, '18:40'));
  N('leyi', 'order', '买家取消了订单', `订单 ${ORDERS.find((o) => o.key === 'coat')!.orderNo}（${titleOf('coat')}）已被买家取消，已冻结的 150 积分已退回买家，商品已重新上架。`, `/me/orders/${O('coat')}`, at(3, '13:00'));

  const cyuCreated = USERS.find((u) => u.key === 'chengyu')!.createdAt;
  N('chengyu', 'system', '欢迎加入拾集 RUC', '新同学你好，学号认证通过，已赠送 2000 积分。去发布你的第一件闲置吧～', '/', plusMinutes(cyuCreated, 1), plusMinutes(cyuCreated, 6));
  N('chengyu', 'listing', '商品审核通过', `你发布的「${titleOf('lamp')}」已通过审核并上架。`, '/me/listings', at(10, '10:20'), at(10, '10:40'));
  N('chengyu', 'listing', '商品审核通过', `你发布的「${titleOf('philosophy')}」已通过审核并上架。`, '/me/listings', at(7, '11:20'), at(7, '11:40'));
  N('chengyu', 'listing', '商品审核通过', `你发布的「${titleOf('wardrobe')}」已通过审核并上架。`, '/me/listings', at(5, '11:20'), at(5, '11:40'));
  N('chengyu', 'order', '买家已支付，等待交接', `买家 青禾 已支付订单 ${ORDERS.find((o) => o.key === 'lamp')!.orderNo}（${titleOf('lamp')}），72 积分已冻结，等待你交接。`, `/me/orders/${O('lamp')}`, at(5, '09:06'), at(5, '09:20'));
  N('chengyu', 'order', '订单已完成，积分已到账', `订单 ${ORDERS.find((o) => o.key === 'lamp')!.orderNo}（${titleOf('lamp')}）已完成，71 积分已结算到你的可用余额（已扣除平台手续费 1 积分）。`, `/me/orders/${O('lamp')}`, at(3, '12:00'), at(3, '12:20'));
  N('chengyu', 'review', '收到新评价', '青禾 给了你 5 星评价：台灯很有设计感，灯光柔和不刺眼，承宇学长还特意帮我试了电源线。毕业季淘到这么好的台灯太值了！', `/user/${U('chengyu')}`, at(2, '20:10'), at(2, '20:30'));

  N('qinghe', 'listing', '你关注的商品已上架', `嘉禾 发布的「${titleOf('guitar')}」已通过审核并上架，去看看吧。`, `/item/${L('guitar')}`, at(11, '16:20'), at(11, '17:00'));
  N('qinghe', 'order', '卖家已确认交接，请确认收货', `卖家已确认将「${titleOf('lamp')}」交接给你（订单 ${ORDERS.find((o) => o.key === 'lamp')!.orderNo}）。请检查物品无误后，在 72 小时内确认收货。`, `/me/orders/${O('lamp')}`, at(4, '18:00'), at(4, '18:10'));
  N('qinghe', 'order', '订单已完成，欢迎评价', `订单 ${ORDERS.find((o) => o.key === 'lamp')!.orderNo}（${titleOf('lamp')}）已确认收货，交易完成。快来给卖家一个评价吧。`, `/me/orders/${O('lamp')}`, at(3, '12:00'), at(3, '12:20'));
  N('qinghe', 'offer', '报价已提交', `你对「${titleOf('instant')}」的 230 积分报价已送达卖家，等待回复。`, '/me/offers', hoursAgo(6));

  const xyCreated = USERS.find((u) => u.key === 'xingye')!.createdAt;
  N('xingye', 'system', '欢迎加入拾集 RUC', '新同学你好，学号认证通过，已赠送 2000 积分。去发布你的第一件闲置吧～', '/', plusMinutes(xyCreated, 1), plusMinutes(xyCreated, 6));
  N('xingye', 'listing', '商品已提交审核', `你发布的「${titleOf('iphone')}」已提交审核，请耐心等待。`, '/me/listings', at(2, '11:05'), at(2, '11:20'));
  N('xingye', 'offer', '报价已提交', `你对「${titleOf('smartband')}」的 80 积分报价已送达卖家，等待回复。`, '/me/offers', hoursAgo(8), hoursAgo(8));

  const ysCreated = USERS.find((u) => u.key === 'yunshu')!.createdAt;
  N('yunshu', 'system', '欢迎加入拾集 RUC', '新同学你好，学号认证通过，已赠送 2000 积分。去发布你的第一件闲置吧～', '/', plusMinutes(ysCreated, 1), plusMinutes(ysCreated, 6));
  N('yunshu', 'listing', '商品审核通过', `你发布的「${titleOf('econ')}」已通过审核并上架。`, '/me/listings', at(7, '10:20'), at(7, '10:40'));
  N('yunshu', 'order', '买家取消了订单', `订单 ${ORDERS.find((o) => o.key === 'econ')!.orderNo}（${titleOf('econ')}）已被买家取消，商品已重新上架。`, `/me/orders/${O('econ')}`, at(3, '20:26'));

  const jhCreated = USERS.find((u) => u.key === 'jiahe')!.createdAt;
  N('jiahe', 'system', '欢迎加入拾集 RUC', '新同学你好，学号认证通过，已赠送 2000 积分。去发布你的第一件闲置吧～', '/', plusMinutes(jhCreated, 1), plusMinutes(jhCreated, 6));
  N('jiahe', 'listing', '商品审核通过', `你发布的「${titleOf('guitar')}」已通过审核并上架。`, '/me/listings', at(11, '16:20'), at(11, '16:40'));
  N('jiahe', 'listing', '商品审核通过', `你发布的「${titleOf('camera')}」已通过审核并上架。`, '/me/listings', at(5, '10:20'), at(5, '10:40'));
  N('jiahe', 'order', '新订单待支付', `买家 叙白 对你的商品「${titleOf('camera')}」发起了订单（订单号 ${ORDERS.find((o) => o.key === 'camera')!.orderNo}），等待买家支付，请留意后续交接通知。`, `/me/orders/${O('camera')}`, minutesAgo(3));
  N('jiahe', 'message', '来自 知夏 的新消息', '太好了，我周一傍晚有空～', `/messages/${C('c-guitar')}`, at(1, '17:28'), at(1, '17:40'));

  const xbCreated = USERS.find((u) => u.key === 'xubai')!.createdAt;
  N('xubai', 'system', '欢迎加入拾集 RUC', '新同学你好，学号认证通过，已赠送 2000 积分。去发布你的第一件闲置吧～', '/', plusMinutes(xbCreated, 1), plusMinutes(xbCreated, 6));
  N('xubai', 'listing', '商品审核通过', `你发布的「${titleOf('macbook')}」已通过审核并上架。`, '/me/listings', at(9, '14:20'), at(9, '14:40'));
  N('xubai', 'offer', '报价已失效', `你对「${titleOf('kindle')}」的 300 积分报价已失效（商品已被其他同学拍下）。`, '/me/offers', at(4, '14:01'), at(4, '14:20'));
  N('xubai', 'order', '订单已创建，请在 15 分钟内支付', `你已对「${titleOf('camera')}」发起订单（订单号 ${ORDERS.find((o) => o.key === 'camera')!.orderNo}），金额 1380 积分。请在 15 分钟内完成支付，超时订单将自动取消。`, `/me/orders/${O('camera')}`, minutesAgo(3));

  N('bailu', 'listing', '商品审核通过', `你发布的「${titleOf('desk')}」已通过审核并上架。`, '/me/listings', at(8, '10:20'), at(8, '10:40'));
  N('bailu', 'offer', '卖家婉拒了你的报价', `你给「${titleOf('sneakers')}」的 160 积分报价被卖家婉拒了，再看看其他好物吧。`, '/me/offers', at(1, '12:01'));

  N('yinuo', 'listing', '商品已提交审核', `你发布的「${titleOf('law')}」已提交审核，请耐心等待。`, '/me/listings', at(3, '14:05'), at(3, '14:20'));
  N('yinuo', 'order', '卖家已确认交接，请确认收货', `卖家已确认将「${titleOf('badminton')}」交接给你（订单 ${ORDERS.find((o) => o.key === 'badminton')!.orderNo}）。请检查物品无误后，在 72 小时内确认收货；逾期系统将自动确认。`, `/me/orders/${O('badminton')}`, at(1, '12:30'));

  N('jianshan', 'listing', '商品审核通过', `你发布的「${titleOf('badminton')}」已通过审核并上架。`, '/me/listings', at(7, '09:20'), at(7, '09:40'));
  N('jianshan', 'listing', '商品审核通过', `你发布的「${titleOf('dahon')}」已通过审核并上架。`, '/me/listings', at(6, '16:20'), at(6, '16:40'));
  N('jianshan', 'order', '买家已支付，等待交接', `买家 一诺 已支付订单 ${ORDERS.find((o) => o.key === 'badminton')!.orderNo}（${titleOf('badminton')}），88 积分已冻结，等待你交接。交接地点：食堂门口。`, `/me/orders/${O('badminton')}`, at(2, '18:04'), at(2, '18:20'));

  N('mia', 'listing', '商品审核通过', `你发布的「${titleOf('sneakers')}」已通过审核并上架。`, '/me/listings', at(7, '14:20'), at(7, '14:40'));
  N('mia', 'offer', '收到新报价', `白露 对你的「${titleOf('sneakers')}」出价 160 积分。`, '/me/offers', at(2, '10:13'), at(2, '10:30'));

  N('zaixi', 'listing', '商品审核通过', `你发布的「${titleOf('skincare')}」已通过审核并上架。`, '/me/listings', at(6, '13:20'), at(6, '13:40'));
  N('zaixi', 'report', '商品已被下架', `你的商品「${titleOf('skincare')}」因举报核查被先行下架，请补充购买凭证后重新提交审核。`, '/me/listings', at(3, '15:00'));
  N('zaixi', 'report', '举报处理结果：举报不成立', `你举报的「${titleOf('communication')}」经核查未发现违规，感谢你的监督。`, `/item/${L('communication')}`, at(1, '16:30'), at(1, '17:00'));

  N('zhiwei', 'order', '纠纷处理结果：已退款', `管理员已完成订单 ${ORDERS.find((o) => o.key === 'humid')!.orderNo}（${titleOf('humidifier')}）的纠纷处理：经核对开箱照片与物流记录，出雾口确有裂纹，支持退款 85 积分；商品由卖家自行处理。85 积分已退回你的可用余额。`, `/me/orders/${O('humid')}`, at(7, '11:00'), at(7, '11:20'));

  N('yining', 'listing', '商品审核通过', `你发布的「${titleOf('humidifier')}」已通过审核并上架。`, '/me/listings', at(9, '09:50'), at(9, '10:00'));
  N('yining', 'order', '买家已支付，等待交接', `买家 宋知微 已支付订单 ${ORDERS.find((o) => o.key === 'humid')!.orderNo}（${titleOf('humidifier')}），85 积分已冻结，等待你交接。交接地点：快递服务站。`, `/me/orders/${O('humid')}`, at(9, '10:07'), at(9, '10:20'));
  N('yining', 'dispute', '买家发起了售后纠纷', `订单 ${ORDERS.find((o) => o.key === 'humid')!.orderNo}（${titleOf('humidifier')}）的买家发起了售后纠纷：商品破损。订单已进入纠纷处理，请等待管理员介入。`, `/me/orders/${O('humid')}`, at(8, '20:00'), at(8, '20:20'));
  N('yining', 'dispute', '纠纷处理结果：已退款给买家', `管理员已完成订单 ${ORDERS.find((o) => o.key === 'humid')!.orderNo}（${titleOf('humidifier')}）的纠纷处理：经核对开箱照片与物流记录，出雾口确有裂纹，支持退款 85 积分；商品由卖家自行处理。订单款项 85 积分已退回买家，商品已重新上架。`, `/me/orders/${O('humid')}`, at(7, '11:00'), at(7, '11:20'));

  N('zimo', 'listing', '商品审核通过', `你发布的「${titleOf('camping')}」已通过审核并上架。`, '/me/listings', at(5, '14:20'), at(5, '14:40'));
  N('shuyan', 'listing', '商品审核通过', `你发布的「${titleOf('backpack')}」已通过审核并上架。`, '/me/listings', at(5, '15:20'), at(5, '15:40'));
  N('shuyan', 'listing', '商品审核通过', `你发布的「${titleOf('suitcase')}」已通过审核并上架。`, '/me/listings', at(4, '16:20'), at(4, '16:40'));
  N('weizhen', 'system', '欢迎加入拾集 RUC', '新同学你好，学号认证通过，已赠送 2000 积分。连续签到 7 天，继续保持～', '/', at(8, '10:12'), at(8, '10:30'));
  N('zhiwei', 'system', '欢迎加入拾集 RUC', '新同学你好，学号认证通过，已赠送 2000 积分。去发布你的第一件闲置吧～', '/', plusMinutes(USERS.find((u) => u.key === 'zhiwei')!.createdAt, 1), plusMinutes(USERS.find((u) => u.key === 'zhiwei')!.createdAt, 6));

  for (const n of notifications) {
    run(
      'INSERT INTO notifications (user_id, type, title, content, link, read_at, created_at) VALUES (?, ?, ?, ?, ?, ?, ?)',
      U(n.user), n.type, n.title, n.content, n.link, n.readAt, n.at,
    );
  }

  // ---- 11) 公告 ------------------------------------------------------------
  for (const a of ANNOUNCEMENTS) {
    const res = run(
      'INSERT INTO announcements (title, content, tag, active, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?)',
      a.title, a.content, a.tag, a.active ? 1 : 0, a.createdAt, a.updatedAt,
    );
    announcementIds.set(a.key, res.lastInsertRowid);
  }

  // ---- 12) 举报 ------------------------------------------------------------
  for (const r of REPORTS) {
    const targetId = r.targetType === 'listing' ? L(r.targetKey) : r.targetType === 'user' ? U(r.targetKey) : 0;
    const res = run(
      `INSERT INTO reports (reporter_id, target_type, target_id, reason, description, status, resolution_note, handled_by, created_at, handled_at)
       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)`,
      U(r.reporter), r.targetType, targetId, r.reason, r.description, r.status, r.resolutionNote,
      r.status === 'pending' ? null : adminId, r.createdAt, r.handledAt,
    );
    reportIds.set(r.key, res.lastInsertRowid);
  }

  // ---- 13) 审计日志 --------------------------------------------------------
  const auditRows: { action: string; targetType: string; targetId: number | null; detail: string; at: string }[] = [
    {
      action: 'listing.approve', targetType: 'listing', targetId: L('mxkeys'),
      detail: `审核通过商品「${titleOf('mxkeys')}」`, at: at(11, '10:20'),
    },
    {
      action: 'listing.approve', targetType: 'listing', targetId: L('instant'),
      detail: `审核通过商品「${titleOf('instant')}」`, at: at(6, '10:25'),
    },
    {
      action: 'listing.approve', targetType: 'listing', targetId: L('camera'),
      detail: `审核通过商品「${titleOf('camera')}」`, at: at(5, '10:25'),
    },
    {
      action: 'listing.reject', targetType: 'listing', targetId: L('onlinecourse'),
      detail: `驳回商品「${titleOf('onlinecourse')}」：虚拟商品及账号共享存在版权风险`, at: at(3, '10:00'),
    },
    {
      action: 'dispute.refund', targetType: 'dispute', targetId: disputeIds.get('humid') ?? null,
      detail: `仲裁退款：订单 ${ORDERS.find((o) => o.key === 'humid')!.orderNo}，退回买家 85 积分；出雾口裂纹属实`, at: at(7, '11:05'),
    },
    {
      action: 'report.takedown', targetType: 'report', targetId: reportIds.get('rep-skincare') ?? null,
      detail: `举报成立：商品「${titleOf('skincare')}」已下架，提醒卖家补充购买凭证`, at: at(3, '15:02'),
    },
    {
      action: 'report.dismiss', targetType: 'report', targetId: reportIds.get('rep-communication') ?? null,
      detail: `举报不成立：经核查「${titleOf('communication')}」为正规出版社教材，笔记为个人整理`, at: at(1, '16:32'),
    },
    {
      action: 'announcement.create', targetType: 'announcement', targetId: announcementIds.get('library') ?? null,
      detail: '发布公告「期末周图书馆南门面交点延时开放提醒」', at: at(2, '17:05'),
    },
  ];
  for (const a of auditRows) {
    run(
      'INSERT INTO audit_logs (admin_id, action, target_type, target_id, detail, created_at) VALUES (?, ?, ?, ?, ?, ?)',
      adminId, a.action, a.targetType, a.targetId, a.detail, a.at,
    );
  }

  // ---- 14) 一致性自检 ------------------------------------------------------
  assertImagesExist();
  const ledger = auditLedger();
  if (!ledger.balanced) {
    throw new Error(`种子账本不平衡：${JSON.stringify(ledger)}`);
  }
  const negative = all<{ user_id: number; available: number; frozen: number }>(
    'SELECT user_id, available, frozen FROM point_accounts WHERE available < 0 OR frozen < 0',
  );
  if (negative.length > 0) throw new Error(`种子出现负余额：${JSON.stringify(negative)}`);

  // 每个进行中的订单都必须有对应的 frozen 余额（粗略校验：frozen > 0）
  const frozenOrders = ORDERS.filter((o) => ['pending_handover', 'pending_confirm', 'disputed'].includes(o.status));
  for (const o of frozenOrders) {
    const buyer = get<{ frozen: number }>('SELECT frozen FROM point_accounts WHERE user_id = ?', U(o.buyer));
    if (!buyer || buyer.frozen <= 0) throw new Error(`订单 ${o.key} 已支付但买家没有冻结积分`);
  }
  // 进行中订单的 listing 必须为 reserved，已完成必须 sold
  for (const o of ORDERS) {
    const row = get<{ status: string; price_points: number }>('SELECT status, price_points FROM listings WHERE id = ?', L(o.listing));
    if (!row) throw new Error(`订单 ${o.key} 的商品不存在`);
    if (o.status === 'completed' && row.status !== 'sold') throw new Error(`订单 ${o.key} 已完成但商品不是 sold`);
    if (['pending_payment', 'pending_handover', 'pending_confirm', 'disputed'].includes(o.status) && row.status !== 'reserved') {
      throw new Error(`订单 ${o.key} 进行中但商品不是 reserved（当前 ${row.status}）`);
    }
  }
}

// ---------------------------------------------------------------------------
// 公共 API
// ---------------------------------------------------------------------------
export function seedIfEmpty(): boolean {
  getDb();
  const row = get<{ c: number }>('SELECT COUNT(*) AS c FROM users');
  if ((row?.c ?? 0) > 0) return false;
  transaction(() => seedAll());
  return true;
}

export function resetAndSeed(): void {
  getDb();
  transaction(() => {
    clearAll();
    seedAll();
  });
}

export interface SeedSummary {
  users: number;
  students: number;
  admins: number;
  categories: number;
  listings: number;
  listingsByStatus: Record<string, number>;
  orders: number;
  ordersByStatus: Record<string, number>;
  offers: number;
  offersByStatus: Record<string, number>;
  conversations: number;
  messages: number;
  favorites: number;
  follows: number;
  wanted: number;
  wantedOpen: number;
  reviews: number;
  disputes: number;
  reports: number;
  notifications: number;
  unreadNotifications: { zhixia: number; chenyu: number; admin: number };
  unreadMessages: { zhixia: number; chenyu: number };
  announcements: number;
  auditLogs: number;
  checkins: number;
  ledger: ReturnType<typeof auditLedger>;
  demo: { loginId: string; name: string; role: string; passwordOk: boolean; available: number; frozen: number }[];
}

/** 给 CLI / 校验脚本用的摘要（只读）。 */
export function getSeedSummary(): SeedSummary {
  getDb();
  const count = (sql: string, ...params: any[]): number => Number((get<{ c: number }>(sql, ...params)?.c ?? 0));
  const group = (sql: string): Record<string, number> => {
    const out: Record<string, number> = {};
    for (const row of all<{ k: string; c: number }>(sql)) out[String(row.k)] = Number(row.c);
    return out;
  };
  const demoRows = all<any>(
    "SELECT id, login_id, name, nickname, role, password_hash FROM users WHERE login_id IN ('2023200123','2024100567','admin') ORDER BY id",
  );
  const demo = demoRows.map((u) => {
    const acc = get<{ available: number; frozen: number }>('SELECT available, frozen FROM point_accounts WHERE user_id = ?', u.id);
    return {
      loginId: String(u.login_id),
      name: String(u.name),
      role: String(u.role),
      passwordOk: verifyPassword(u.login_id === 'admin' ? ADMIN_PASSWORD : STUDENT_PASSWORD, String(u.password_hash)),
      available: Number(acc?.available ?? 0),
      frozen: Number(acc?.frozen ?? 0),
    };
  });
  const ids = new Map<string, number>();
  for (const u of all<{ id: number; login_id: string }>('SELECT id, login_id FROM users')) ids.set(u.login_id, u.id);
  const unreadNotif = (loginId: string): number =>
    count('SELECT COUNT(*) AS c FROM notifications WHERE user_id = ? AND read_at IS NULL', ids.get(loginId) ?? 0);
  const unreadMsg = (loginId: string): number => {
    const id = ids.get(loginId) ?? 0;
    return count(
      `SELECT COUNT(*) AS c FROM messages m JOIN conversations c ON c.id = m.conversation_id
       WHERE (c.buyer_id = ? OR c.seller_id = ?) AND m.sender_id <> ? AND m.read_at IS NULL`,
      id, id, id,
    );
  };
  return {
    users: count('SELECT COUNT(*) AS c FROM users'),
    students: count("SELECT COUNT(*) AS c FROM users WHERE role = 'student'"),
    admins: count("SELECT COUNT(*) AS c FROM users WHERE role = 'admin'"),
    categories: count('SELECT COUNT(*) AS c FROM categories'),
    listings: count('SELECT COUNT(*) AS c FROM listings'),
    listingsByStatus: group('SELECT status AS k, COUNT(*) AS c FROM listings GROUP BY status'),
    orders: count('SELECT COUNT(*) AS c FROM orders'),
    ordersByStatus: group('SELECT status AS k, COUNT(*) AS c FROM orders GROUP BY status'),
    offers: count('SELECT COUNT(*) AS c FROM offers'),
    offersByStatus: group('SELECT status AS k, COUNT(*) AS c FROM offers GROUP BY status'),
    conversations: count('SELECT COUNT(*) AS c FROM conversations'),
    messages: count('SELECT COUNT(*) AS c FROM messages'),
    favorites: count('SELECT COUNT(*) AS c FROM favorites'),
    follows: count('SELECT COUNT(*) AS c FROM follows'),
    wanted: count('SELECT COUNT(*) AS c FROM wanted_posts'),
    wantedOpen: count("SELECT COUNT(*) AS c FROM wanted_posts WHERE status = 'open'"),
    reviews: count('SELECT COUNT(*) AS c FROM reviews'),
    disputes: count('SELECT COUNT(*) AS c FROM disputes'),
    reports: count('SELECT COUNT(*) AS c FROM reports'),
    notifications: count('SELECT COUNT(*) AS c FROM notifications'),
    unreadNotifications: { zhixia: unreadNotif('2023200123'), chenyu: unreadNotif('2024100567'), admin: unreadNotif('admin') },
    unreadMessages: { zhixia: unreadMsg('2023200123'), chenyu: unreadMsg('2024100567') },
    announcements: count('SELECT COUNT(*) AS c FROM announcements'),
    auditLogs: count('SELECT COUNT(*) AS c FROM audit_logs'),
    checkins: count('SELECT COUNT(*) AS c FROM checkins'),
    ledger: auditLedger(),
    demo,
  };
}

function fmtCounts(map: Record<string, number>): string {
  return Object.entries(map)
    .map(([k, v]) => `${k}=${v}`)
    .join(' · ');
}

/** 打印中文摘要（CLI 使用，也方便集成测试 grep）。 */
export function printSeedSummary(): SeedSummary {
  const s = getSeedSummary();
  const line = '─'.repeat(64);
  console.log(line);
  console.log(' 拾集 RUC · 种子数据摘要');
  console.log(line);
  console.log(` 用户 ${s.users}（学生 ${s.students} / 管理员 ${s.admins}） · 分类 ${s.categories}`);
  console.log(` 商品 ${s.listings}：${fmtCounts(s.listingsByStatus)}`);
  console.log(` 订单 ${s.orders}：${fmtCounts(s.ordersByStatus)}`);
  console.log(` 报价 ${s.offers}：${fmtCounts(s.offersByStatus)} · 会话 ${s.conversations} / 消息 ${s.messages}`);
  console.log(` 收藏 ${s.favorites} · 关注 ${s.follows} · 求购 ${s.wanted}（open ${s.wantedOpen}）· 评价 ${s.reviews} · 纠纷 ${s.disputes}`);
  console.log(` 举报 ${s.reports} · 通知 ${s.notifications} · 公告 ${s.announcements} · 审计 ${s.auditLogs} · 签到 ${s.checkins}`);
  console.log(` 未读：知夏 通知 ${s.unreadNotifications.zhixia} / 消息 ${s.unreadMessages.zhixia}；陈屿 通知 ${s.unreadNotifications.chenyu} / 消息 ${s.unreadMessages.chenyu}；管理员 通知 ${s.unreadNotifications.admin}`);
  console.log(` 账本：balanced=${s.ledger.balanced} · 用户可用 ${s.ledger.totalUserAvailable} · 用户冻结 ${s.ledger.totalUserFrozen} · mint ${s.ledger.mintBalance} · fee ${s.ledger.feeBalance}`);
  for (const d of s.demo) {
    console.log(` 演示账号 ${d.loginId}（${d.name} / ${d.role}）：密码校验 ${d.passwordOk ? 'PASS' : 'FAIL'}，可用 ${d.available}，冻结 ${d.frozen}`);
  }
  console.log(line);
  return s;
}

// ---------------------------------------------------------------------------
// CLI：tsx server/seed.ts [--reset]
// ---------------------------------------------------------------------------
function isDirectRun(): boolean {
  const entry = process.argv[1];
  if (!entry) return false;
  try {
    return path.resolve(entry).toLowerCase() === path.resolve(fileURLToPath(import.meta.url)).toLowerCase();
  } catch {
    return false;
  }
}

function runCli(): void {
  const reset = process.argv.includes('--reset');
  const started = Date.now();
  getDb();
  if (reset) {
    resetAndSeed();
    console.log('✓ 已清空全部业务表并重新写入种子数据（--reset）');
  } else {
    const inserted = seedIfEmpty();
    console.log(inserted ? '✓ 空库：已写入种子数据' : '• 数据库已有数据，跳过 seedIfEmpty（如需重置请加 --reset）');
  }
  const summary = printSeedSummary();
  const failed = summary.demo.filter((d) => !d.passwordOk);
  if (!summary.ledger.balanced || failed.length > 0) {
    throw new Error('种子校验失败：账本不平衡或演示账号密码校验未通过');
  }
  console.log(`完成，用时 ${((Date.now() - started) / 1000).toFixed(1)}s`);
  closeDb();
}

if (isDirectRun()) {
  try {
    runCli();
  } catch (err) {
    console.error('✗ 种子数据写入失败：', err);
    try {
      closeDb();
    } catch {
      // ignore
    }
    process.exitCode = 1;
  }
}
