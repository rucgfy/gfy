import { Link } from 'react-router-dom';
import {
  ArrowRight,
  BookOpen,
  CheckCircle2,
  CircleAlert,
  Coins,
  Handshake,
  MessageCircle,
  PackageCheck,
  ShieldCheck,
  Sparkles,
  Wallet,
} from 'lucide-react';
import { POINT_RULES } from '@shared/constants';
import { Alert, PointCoin, SectionHeading } from '@/components/ui';

const TOC = [
  { id: 'about', label: '关于拾集' },
  { id: 'points', label: '积分规则' },
  { id: 'flow', label: '交易流程' },
  { id: 'safety', label: '面交安全' },
  { id: 'prohibited', label: '发布规范与禁售' },
  { id: 'after-sale', label: '售后与纠纷' },
  { id: 'faq', label: '常见问题' },
];

const FLOW = [
  {
    icon: BookOpen,
    step: '01',
    title: '挑一件好物',
    text: '按分类、校区、成色和积分区间筛选，也可以去求购墙看看大家正在找什么。',
  },
  {
    icon: MessageCircle,
    step: '02',
    title: '聊一聊，或出个价',
    text: '在商品页向卖家发起私信或报价。卖家接受报价后，会为你保留 15 分钟。',
  },
  {
    icon: Wallet,
    step: '03',
    title: '下单，积分先托管',
    text: '确认支付后，积分从可用余额转入冻结余额，商品变为「交易中」，卖家不会提前拿到积分。',
  },
  {
    icon: Handshake,
    step: '04',
    title: '约在校园里见面',
    text: '买家出示 6 位交接码，卖家核对后确认已交付；也可以由买家直接确认收货。',
  },
  {
    icon: PackageCheck,
    step: '05',
    title: '确认收货，互评留念',
    text: '买家确认后，积分结算给卖家（扣除 2% 平台服务费）。双方都可以留下真实评价。',
  },
];

const FAQ = [
  {
    q: '积分可以充值、提现或者转给同学吗？',
    a: '不可以。拾集是课程设计中的模拟交易平台，积分只用于站内闲置交易，不能充值、提现、转账或兑换现金，也不具备任何货币价值。所有积分发放都会记录在账本里。',
  },
  {
    q: '下单后多久需要支付？支付后会一直保留商品吗？',
    a: `下单后 ${POINT_RULES.payTimeoutMinutes} 分钟内需要完成积分支付，否则订单会自动取消、商品重新上架；支付成功后，商品会一直保留到交易完成或按规则退款。`,
  },
  {
    q: '卖家什么时候能收到积分？',
    a: '买家确认收货后结算。如果卖家确认交接后买家迟迟没有确认，系统会在 72 小时后自动确认并结算。若期间发起纠纷，积分会保持冻结，等待管理员处理。',
  },
  {
    q: '交接时为什么需要 6 位交接码？',
    a: '交接码只展示给买家。卖家输入正确交接码，表示双方已经完成线下交接，订单进入「待确认」；这能避免误点确认，也为后续纠纷留下清晰的时间线。',
  },
  {
    q: '发现商品与描述不符怎么办？',
    a: '在确认收货前，进入订单详情发起售后纠纷，写明原因并保留聊天记录。管理员会结合订单时间线进行仲裁：退款则积分原路退回买家，放款则结算给卖家。',
  },
  {
    q: '为什么我发布后显示「审核中」？',
    a: '为了维护校园交易环境，新发布或修改后的商品需要经过审核。管理员会在工作台审核标题、描述和图片；通过后商品进入「在售」，未通过会显示原因，可以修改后重新提交。',
  },
];

export default function RulesPage() {
  return (
    <div className="pb-10 pt-10 sm:pt-14">
      <div className="shell">
        <div className="relative overflow-hidden rounded-[32px] border border-line bg-gradient-to-br from-[#fbf7ef] via-[#f6efe3] to-[#efe5d6] px-6 py-10 sm:px-10 sm:py-14 lg:px-14">
          <div className="pointer-events-none absolute -right-10 -top-12 h-64 w-64 rounded-full border border-crimson-200/60" />
          <div className="pointer-events-none absolute -right-2 -top-6 h-44 w-44 rounded-full border border-crimson-200/50" />
          <div className="relative max-w-2xl">
            <div className="eyebrow">RULES &amp; HELP · 使用指南</div>
            <h1 className="mt-3 font-serif text-[34px] font-bold leading-[1.22] tracking-tight text-ink sm:text-[46px]">
              把规则说在前面，
              <br />
              让信任发生得自然一些。
            </h1>
            <p className="mt-5 max-w-xl text-[14px] leading-[1.9] text-ink-soft/80">
              拾集是中国人民大学校园二手交易平台课程设计项目。我们模拟真实的交易流程与积分流转，
              让每一次闲置交换都有迹可循；但这里的积分没有现金价值，也无法充值与提现。
            </p>
            <div className="mt-6 flex flex-wrap gap-2">
              <span className="chip bg-card/70"><ShieldCheck size={13} /> 学号认证</span>
              <span className="chip bg-card/70"><PointCoin className="text-[13px]" /> 积分托管</span>
              <span className="chip bg-card/70"><Handshake size={13} /> 当面交接</span>
              <span className="chip bg-card/70"><Sparkles size={13} /> 真实评价</span>
            </div>
          </div>
          <div className="pointer-events-none absolute bottom-8 right-10 hidden rotate-[-7deg] flex-col items-center gap-1 rounded-2xl border-2 border-crimson-600/25 px-5 py-4 text-crimson-700/40 lg:flex">
            <span className="font-serif text-[28px] font-bold tracking-[0.12em]">实事求是</span>
            <span className="text-[9px] font-semibold uppercase tracking-[0.25em]">RUC · Shiji Course Project</span>
          </div>
        </div>

        <div className="mt-10 grid gap-8 lg:grid-cols-[210px_minmax(0,1fr)]">
          <aside className="hidden lg:block">
            <div className="sticky top-24">
              <p className="eyebrow no-rule mb-3">本页目录</p>
              <nav className="flex flex-col gap-0.5" aria-label="规则目录">
                {TOC.map((item, index) => (
                  <a
                    key={item.id}
                    href={`#${item.id}`}
                    className="group flex items-center gap-2 rounded-xl px-3 py-2 text-[13px] text-ink-soft transition hover:bg-card hover:text-crimson-700"
                  >
                    <span className="text-[10px] tabular-nums text-muted/50">0{index + 1}</span>
                    {item.label}
                  </a>
                ))}
              </nav>
              <div className="mt-6 rounded-2xl border border-line bg-card/70 p-4">
                <p className="font-serif text-[15px] font-bold text-ink">还有疑问？</p>
                <p className="mt-1.5 text-[12px] leading-relaxed text-muted">先看看下方常见问题，或直接联系管理员。</p>
                <Link to="/browse" className="mt-3 inline-flex items-center gap-1 text-[12px] font-semibold text-crimson-700">
                  去逛逛 <ArrowRight size={13} />
                </Link>
              </div>
            </div>
          </aside>

          <div className="min-w-0 space-y-6">
            <section id="about" className="card scroll-mt-24 p-6 sm:p-8">
              <SectionHeading eyebrow="01 · About" title="拾集是什么？" />
              <div className="prose-cn mt-4">
                <p>
                  拾集是一个面向中国人民大学各级学生的校园闲置流转平台：本科生、硕士研究生、博士研究生、留学生和交换生都可以用学号注册，发布自己的闲置，用<strong>积分</strong>换取别人的好物。
                </p>
                <p>
                  这是课程设计项目，不接入真实支付，也不代表学校官方。你在平台上看到的学生、商品、成交与评价均为演示数据，或由你亲自创建。积分不能充值、提现或转账，不具备货币价值。
                </p>
              </div>
              <Alert tone="warning" className="mt-5">
                请勿在拾集填写或交易任何真实敏感信息（如身份证号、银行卡号、账号密码等）；面交时请在校园公共区域进行。
              </Alert>
            </section>

            <section id="points" className="card scroll-mt-24 p-6 sm:p-8">
              <SectionHeading eyebrow="02 · Points" title="积分规则：像真的账本一样认真" description="虽然只是模拟积分，但每一笔冻结、结算与退款都有完整的双分录流水。" />
              <div className="mt-6 grid gap-3 sm:grid-cols-3">
                {[
                  { label: '新用户注册礼', value: POINT_RULES.signupBonus, suffix: '积分', note: '完成学号注册后自动到账' },
                  { label: '每日签到', value: `+${POINT_RULES.checkinPoints}`, suffix: '积分', note: '每日 00:00（北京时间）刷新' },
                  { label: '平台服务费', value: '2%', suffix: '', note: '从卖家实收中扣除，用于回收积分' },
                ].map((item) => (
                  <div key={item.label} className="rounded-[20px] border border-line bg-cream/60 px-4 py-4">
                    <p className="text-[11px] font-medium tracking-wide text-muted">{item.label}</p>
                    <p className="mt-2 font-serif text-[27px] font-bold leading-none text-ink">
                      {item.value}
                      <span className="ml-1 text-[12px] font-normal text-muted">{item.suffix}</span>
                    </p>
                    <p className="mt-2 text-[11px] leading-relaxed text-muted">{item.note}</p>
                  </div>
                ))}
              </div>
              <div className="mt-6 space-y-3">
                {[
                  '每笔订单支付时，买家积分从「可用」转为「冻结」；此时卖家尚未收到积分，商品进入交易中。',
                  '买家确认收货后，冻结积分结算给卖家：卖家实收 = 成交积分 − 2% 手续费（向下取整）。',
                  '交易完成前发起纠纷，积分保持冻结；管理员仲裁后，按结果退款或放款。',
                  '积分只能通过注册礼、签到、他人支付、管理员调整获得，不能充值、提现、转账，也不能兑换现金。',
                ].map((line) => (
                  <div key={line} className="flex gap-2.5 text-[13px] leading-relaxed text-ink-soft">
                    <CheckCircle2 size={15} className="mt-0.5 shrink-0 text-sage" />
                    <span>{line}</span>
                  </div>
                ))}
              </div>
              <div className="mt-5 flex items-center justify-between gap-3 rounded-2xl border border-gold-soft bg-gold-soft/35 px-4 py-3 text-[12px] leading-relaxed text-[#6f5229]">
                <span>想看看自己的积分流水？每一笔获得与使用都可在积分明细中核对。</span>
                <Link to="/me/points" className="shrink-0 font-semibold text-crimson-700 hover:underline">查看积分明细 →</Link>
              </div>
            </section>

            <section id="flow" className="card scroll-mt-24 p-6 sm:p-8">
              <SectionHeading eyebrow="03 · Trade Flow" title="一次完整的交易，长这样" description="从相遇、托管到确认，每一步都有清晰的状态与时间记录。" />
              <div className="mt-6 grid gap-3 sm:grid-cols-2">
                {FLOW.map((item, index) => (
                  <div
                    key={item.step}
                    className={`relative rounded-[20px] border border-line bg-cream/55 p-4 ${index === 4 ? 'sm:col-span-2 sm:flex sm:items-start sm:gap-4' : ''}`}
                  >
                    <div className="flex items-start gap-3">
                      <span className="icon-tile h-10 w-10 rounded-xl"><item.icon size={18} /></span>
                      <div>
                        <div className="flex items-baseline gap-2">
                          <span className="font-serif text-[11px] font-bold tracking-widest text-crimson-600/60">{item.step}</span>
                          <h3 className="font-serif text-[16px] font-bold text-ink">{item.title}</h3>
                        </div>
                        <p className="mt-1.5 text-[12.5px] leading-[1.8] text-muted">{item.text}</p>
                      </div>
                    </div>
                  </div>
                ))}
              </div>
              <div className="mt-5 flex flex-wrap items-center gap-x-4 gap-y-2 rounded-2xl bg-ink/[0.035] px-4 py-3 text-[11.5px] text-muted">
                <span className="inline-flex items-center gap-1.5"><Coins size={13} /> 待支付 → 待交接 → 待确认 → 已完成</span>
                <span className="text-line-strong">·</span>
                <span>另有：已取消 / 已退款 / 纠纷处理中</span>
                <Link to="/browse" className="ml-auto inline-flex items-center gap-1 font-semibold text-crimson-700">去挑一件 <ArrowRight size={13} /></Link>
              </div>
            </section>

            <section id="safety" className="card scroll-mt-24 p-6 sm:p-8">
              <SectionHeading eyebrow="04 · Safety" title="面交安全，永远是第一位" />
              <div className="mt-5 grid gap-4 sm:grid-cols-2">
                {[
                  { title: '选在校园公共区域', text: '图书馆、教学楼大厅、食堂门口等光线好、人流量大的地方。不要前往校外、私人住所或偏僻角落。', icon: ShieldCheck },
                  { title: '当场验货，当面核对', text: '核对成色、配件与功能，确认无误再让卖家输入交接码；高价值物品建议带同学一起。', icon: PackageCheck },
                  { title: '不脱离平台留下记录', text: '沟通、报价、订单与交接都在拾集内完成；不随意透露学号密码、验证码等敏感信息。', icon: MessageCircle },
                  { title: '遇到问题，及时申诉', text: '如遇虚假描述、骚扰或疑似诈骗，请保留记录并通过举报或订单纠纷上报管理员。', icon: CircleAlert },
                ].map((item) => (
                  <div key={item.title} className="flex gap-3 rounded-[20px] border border-line bg-cream/50 p-4">
                    <item.icon size={18} className="mt-0.5 shrink-0 text-crimson-600" />
                    <div>
                      <h3 className="text-[13.5px] font-semibold text-ink">{item.title}</h3>
                      <p className="mt-1 text-[12px] leading-[1.75] text-muted">{item.text}</p>
                    </div>
                  </div>
                ))}
              </div>
            </section>

            <section id="prohibited" className="card scroll-mt-24 p-6 sm:p-8">
              <SectionHeading eyebrow="05 · Publishing" title="发布规范与禁售清单" description="真实、克制、友善地描述你的闲置；以下物品请不要发布。" />
              <div className="mt-5 flex flex-wrap gap-2">
                {[
                  '校园卡、学生证、邮箱及各类账号',
                  '处方药、烟酒及管制物品',
                  '危险品、改装电池、违规电器',
                  '宠物活体',
                  '盗版资料、代写代考、泄题答案',
                  '个人隐私信息',
                  '黄牛票、虚假凭证',
                  '其他违反法律法规或校规的物品',
                ].map((tag) => (
                  <span key={tag} className="inline-flex items-center gap-1 rounded-full border border-crimson-100 bg-crimson-50/70 px-3 py-1.5 text-[12px] text-crimson-700">
                    <span className="h-1 w-1 rounded-full bg-crimson-400" />
                    {tag}
                  </span>
                ))}
              </div>
              <div className="prose-cn mt-5">
                <p>
                  请如实标注成色与瑕疵，上传实拍图片，不冒用他人图片；不要发布与闲置无关的广告或引流信息。
                  管理员会对新发布与修改后的商品进行审核，违规内容将被下架，严重者可被限制发布或禁用账号。
                </p>
              </div>
            </section>

            <section id="after-sale" className="card scroll-mt-24 p-6 sm:p-8">
              <SectionHeading eyebrow="06 · Disputes" title="售后与纠纷怎么处理" />
              <div className="mt-5 space-y-4">
                {[
                  { step: '先沟通', text: '发现描述不符、配件缺失等问题时，先在订单内联系对方协商。很多误会都可以在见面时解决。' },
                  { step: '发起售后', text: '订单处于「待交接」或「待确认」时，点击「申请售后」，填写原因与说明。此后积分保持冻结，订单进入纠纷处理中。' },
                  { step: '管理员仲裁', text: '管理员将查看订单事件、聊天记录与纠纷描述，选择退回买家（退款）或结算给卖家（放款），并在处理结果中说明依据。' },
                  { step: '结果生效', text: '退款：冻结积分回到买家可用余额，商品重新上架；放款：扣除手续费后结算给卖家，订单完成。处理记录永久保留。' },
                ].map((item, i) => (
                  <div key={item.step} className="flex gap-4">
                    <div className="flex flex-col items-center">
                      <span className="grid h-7 w-7 shrink-0 place-items-center rounded-full bg-crimson-50 font-serif text-[12px] font-bold text-crimson-700">{i + 1}</span>
                      {i < 3 ? <span className="mt-1 w-px flex-1 bg-line" /> : null}
                    </div>
                    <div className="pb-4">
                      <h3 className="text-[14px] font-semibold text-ink">{item.step}</h3>
                      <p className="mt-1 text-[12.5px] leading-[1.8] text-muted">{item.text}</p>
                    </div>
                  </div>
                ))}
              </div>
              <Alert tone="info" className="mt-2">
                当前为课程演示环境：管理员由运营体验账号担任，纠纷处理为教学演示流程，不构成真实法律裁决。
              </Alert>
            </section>

            <section id="faq" className="card scroll-mt-24 p-6 sm:p-8">
              <SectionHeading eyebrow="07 · FAQ" title="常见问题" />
              <div className="mt-4 divide-y divide-line/70">
                {FAQ.map((item) => (
                  <details key={item.q} className="group py-4 first:pt-2 last:pb-0">
                    <summary className="flex cursor-pointer list-none items-center justify-between gap-4 text-[13.5px] font-semibold text-ink marker:hidden">
                      {item.q}
                      <span className="grid h-6 w-6 shrink-0 place-items-center rounded-full border border-line text-muted transition group-open:rotate-45 group-open:border-crimson-200 group-open:bg-crimson-50 group-open:text-crimson-700">
                        +
                      </span>
                    </summary>
                    <p className="mt-2.5 max-w-3xl text-[12.5px] leading-[1.9] text-muted">{item.a}</p>
                  </details>
                ))}
              </div>
            </section>

            <div className="flex flex-col items-start justify-between gap-4 rounded-[24px] bg-[#241c17] px-6 py-6 text-cream sm:flex-row sm:items-center">
              <div>
                <p className="font-serif text-[19px] font-bold">规则看明白了，去校园里淘点喜欢的吧。</p>
                <p className="mt-1 text-[12px] text-cream/50">有任何问题，欢迎通过平台举报/纠纷入口告诉管理员。</p>
              </div>
              <Link to="/browse" className="btn btn-primary shrink-0">
                逛逛闲置 <ArrowRight size={15} />
              </Link>
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}
