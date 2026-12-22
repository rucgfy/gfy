# -*- coding: utf-8 -*-
"""拾集 RUC · 答辩演示 PPTX（13 页 · 16:9）— python-pptx"""
import os
from pptx import Presentation
from pptx.util import Inches, Pt, Emu
from pptx.dml.color import RGBColor
from pptx.enum.text import PP_ALIGN, MSO_ANCHOR
from pptx.enum.shapes import MSO_SHAPE
from pptx.oxml.ns import qn
from pptx.oxml.xmlchemy import OxmlElement
from PIL import Image

ROOT = r'D:\agent1'
ASSETS = os.path.join(ROOT, 'docs', 'report', 'assets')
SHOTS = os.path.join(ASSETS, 'shots')
DIAG = os.path.join(ASSETS, 'diagrams')
OUT = os.path.join(ROOT, 'docs', '答辩演示.pptx')

# palette
PAPER = RGBColor(0xF8, 0xF3, 0xEA)
CREAM = RGBColor(0xFF, 0xFD, 0xF8)
INK = RGBColor(0x22, 0x1C, 0x17)
SOFT = RGBColor(0x51, 0x47, 0x3D)
MUTED = RGBColor(0x8A, 0x7B, 0x68)
LINE = RGBColor(0xE0, 0xD5, 0xC2)
RED = RGBColor(0x9B, 0x1C, 0x2C)
RED_DARK = RGBColor(0x6D, 0x14, 0x20)
RED_DEEP = RGBColor(0x5F, 0x10, 0x1B)
GOLD = RGBColor(0xAE, 0x85, 0x47)
GOLD_LT = RGBColor(0xE6, 0xBD, 0x82)
SAGE = RGBColor(0x4E, 0x6A, 0x55)
SKY = RGBColor(0x4B, 0x68, 0x79)
WHITE = RGBColor(0xFF, 0xFF, 0xFF)
CREAM_TXT = RGBColor(0xF8, 0xEF, 0xDF)

SERIF = 'Noto Serif SC'
SANS = 'Noto Sans SC'
MONO = 'Consolas'

prs = Presentation()
prs.slide_width = Inches(13.333)
prs.slide_height = Inches(7.5)
BLANK = prs.slide_layouts[6]

def set_font(run, name, size, color, bold=False, italic=False, spacing=None):
    run.font.name = name
    run.font.size = Pt(size)
    run.font.bold = bold
    run.font.italic = italic
    run.font.color.rgb = color
    rPr = run._r.get_or_add_rPr()
    ea = rPr.find(qn('a:ea'))
    if ea is None:
        ea = OxmlElement('a:ea')
        rPr.append(ea)
    ea.set('typeface', name)
    if spacing is not None:
        rPr.set('spc', str(int(spacing * 100)))

def bg(slide, color=PAPER):
    f = slide.background.fill
    f.solid()
    f.fore_color.rgb = color

def rect(slide, x, y, w, h, fill=None, line=None, radius=0.06, shape=MSO_SHAPE.ROUNDED_RECTANGLE, lw=0.75, dash=None):
    sh = slide.shapes.add_shape(shape, Inches(x), Inches(y), Inches(w), Inches(h))
    if shape == MSO_SHAPE.ROUNDED_RECTANGLE:
        try:
            sh.adjustments[0] = radius
        except Exception:
            pass
    if fill is None:
        sh.fill.background()
    else:
        sh.fill.solid()
        sh.fill.fore_color.rgb = fill
    if line is None:
        sh.line.fill.background()
    else:
        sh.line.color.rgb = line
        sh.line.width = Pt(lw)
    sh.shadow.inherit = False
    return sh

def tb(slide, x, y, w, h, text, size=12, color=INK, bold=False, font=SANS, align=PP_ALIGN.LEFT,
       line_spacing=1.18, anchor=MSO_ANCHOR.TOP, spacing=None, italic=False):
    box = slide.shapes.add_textbox(Inches(x), Inches(y), Inches(w), Inches(h))
    tf = box.text_frame
    tf.word_wrap = True
    tf.margin_left = 0; tf.margin_right = 0; tf.margin_top = 0; tf.margin_bottom = 0
    tf.vertical_anchor = anchor
    for i, ln in enumerate(str(text).split('\n')):
        p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
        p.alignment = align
        p.line_spacing = line_spacing
        r = p.add_run(); r.text = ln
        set_font(r, font, size, color, bold, italic, spacing)
    return box

def rich(slide, x, y, w, h, runs, size=12, align=PP_ALIGN.LEFT, line_spacing=1.18, anchor=MSO_ANCHOR.TOP):
    """runs: list of paragraphs; each paragraph is list of (text, color, bold, font_or_None, size_or_None)."""
    box = slide.shapes.add_textbox(Inches(x), Inches(y), Inches(w), Inches(h))
    tf = box.text_frame; tf.word_wrap = True
    tf.margin_left = 0; tf.margin_right = 0; tf.margin_top = 0; tf.margin_bottom = 0
    tf.vertical_anchor = anchor
    for i, para in enumerate(runs):
        p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
        p.alignment = align; p.line_spacing = line_spacing
        for item in para:
            txt, col, bold, fnt, sz = (list(item) + [None, None])[:5] if len(item) >= 3 else (item[0], INK, False, None, None)
            r = p.add_run(); r.text = txt
            set_font(r, fnt or SANS, sz or size, col, bold)
    return box

def bullets(slide, x, y, w, h, items, size=12.5, gap=5, color=INK, lead_color=RED, line_spacing=1.22, dot='●'):
    """items: list of (lead, rest) or str."""
    box = slide.shapes.add_textbox(Inches(x), Inches(y), Inches(w), Inches(h))
    tf = box.text_frame; tf.word_wrap = True
    tf.margin_left = 0; tf.margin_right = 0; tf.margin_top = 0; tf.margin_bottom = 0
    for i, it in enumerate(items):
        p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
        p.line_spacing = line_spacing
        p.space_after = Pt(gap)
        r0 = p.add_run(); r0.text = dot + '  '
        set_font(r0, SANS, max(6.5, size * 0.56), lead_color, True)
        if isinstance(it, tuple):
            lead, rest = it
            r1 = p.add_run(); r1.text = lead
            set_font(r1, SANS, size, color, True)
            r2 = p.add_run(); r2.text = rest
            set_font(r2, SANS, size, color, False)
        else:
            r1 = p.add_run(); r1.text = it
            set_font(r1, SANS, size, color, False)
    return box

def pic_fit(slide, path, x, y, w, h, border=True, align='center'):
    iw, ih = Image.open(path).size
    ar = iw / ih
    box_ar = w / h
    if ar >= box_ar:
        pw = w; ph = w / ar
    else:
        ph = h; pw = h * ar
    px = x + (w - pw) / 2 if align == 'center' else x
    py = y + (h - ph) / 2 if align == 'center' else y
    pic = slide.shapes.add_picture(path, Inches(px), Inches(py), Inches(pw), Inches(ph))
    if border:
        pic.line.color.rgb = RGBColor(0xD9, 0xCD, 0xB9)
        pic.line.width = Pt(0.75)
    return px, py, pw, ph

def new_slide(page=None, total=13, dark=False, kicker=None, title=None, lead=None, header=True):
    s = prs.slides.add_slide(BLANK)
    bg(s, RED_DARK if dark else PAPER)
    if header:
        rect(s, 0.62, 0.34, 0.32, 0.32, RED if not dark else GOLD_LT, None, radius=0.22)
        tb(s, 0.62, 0.345, 0.32, 0.32, '拾', size=11.5, color=CREAM if not dark else RED_DARK, bold=True, font=SERIF, align=PP_ALIGN.CENTER)
        tb(s, 1.05, 0.37, 5.0, 0.3, '拾集 RUC · 课程设计答辩', size=9.5, color=CREAM_TXT if dark else SOFT, bold=True, spacing=0.4)
        tb(s, 8.3, 0.39, 4.4, 0.28, 'SHIJI RUC  /  CAMPUS CIRCULAR MARKET  /  2026', size=8, color=GOLD_LT if dark else MUTED, align=PP_ALIGN.RIGHT, spacing=0.8)
        # footer
        ln = s.shapes.add_connector(1, Inches(0.62), Inches(7.08), Inches(12.71), Inches(7.08))
        ln.line.color.rgb = RGBColor(0x7A, 0x4A, 0x3A) if dark else LINE
        ln.line.width = Pt(0.75)
        tb(s, 0.62, 7.16, 7.0, 0.22, '中国人民大学 · 课程设计项目 · 教学演示，不代表学校官方', size=8, color=RGBColor(0xD7, 0xBB, 0x99) if dark else MUTED)
        if page:
            tb(s, 11.6, 7.14, 1.1, 0.24, f'{page:02d} / {total:02d}', size=8.5, color=GOLD_LT if dark else RED, bold=True, font='Georgia', align=PP_ALIGN.RIGHT)
    if kicker:
        tb(s, 0.62, 0.92, 8.0, 0.28, kicker, size=9.5, color=RED, bold=True, spacing=1.6)
    if title:
        tb(s, 0.62, 1.18, 12.1, 0.68, title, size=29, color=INK, bold=True, font=SERIF, line_spacing=1.04)
    if lead:
        tb(s, 0.62, 1.88, 12.1, 0.36, lead, size=11.5, color=SOFT)
    return s

# ============================================================ 01 COVER
s = prs.slides.add_slide(BLANK)
bg(s, RED_DARK)
rect(s, 0, 0, 13.333, 7.5, RED_DEEP, None, shape=MSO_SHAPE.RECTANGLE)
# decorative huge char
tb(s, 9.0, 3.3, 4.8, 5.0, '拾', size=330, color=RGBColor(0x7A, 0x19, 0x26), bold=True, font=SERIF, align=PP_ALIGN.RIGHT)
# top brand
rect(s, 0.7, 0.5, 0.42, 0.42, CREAM_TXT, None, radius=0.24)
tb(s, 0.7, 0.505, 0.42, 0.42, '拾', size=15, color=RED_DARK, bold=True, font=SERIF, align=PP_ALIGN.CENTER)
tb(s, 1.28, 0.56, 6.0, 0.32, 'SHIJI RUC  /  CAMPUS CIRCULAR MARKET', size=10, color=CREAM_TXT, bold=True, spacing=2.0)
tb(s, 8.8, 0.58, 3.85, 0.3, 'COURSE DESIGN  ·  2026', size=9, color=GOLD_LT, align=PP_ALIGN.RIGHT, spacing=2.0)
# left text
tb(s, 0.72, 1.75, 7.6, 0.34, '中国人民大学  ·  课程设计答辩', size=12, color=GOLD_LT, bold=True, spacing=2.5)
tb(s, 0.66, 2.22, 7.9, 1.15, '拾集 RUC', size=68, color=CREAM_TXT, bold=True, font=SERIF, line_spacing=1.0)
tb(s, 0.74, 3.55, 7.2, 1.3, '让好物，\n在校园里再走一程。', size=27, color=CREAM_TXT, bold=True, font=SERIF, line_spacing=1.3)
rect(s, 0.76, 5.05, 0.72, 0.045, GOLD_LT, None, shape=MSO_SHAPE.RECTANGLE)
tb(s, 0.76, 5.28, 7.1, 0.8, '学号 + 密码登录  ·  积分模拟交易  ·  从发布到评价的完整二手平台闭环\n课程设计项目组  ·  2026 年 12 月', size=11.5, color=RGBColor(0xE6, 0xD3, 0xB6), line_spacing=1.5)
# right photo
px, py, pw, ph = pic_fit(s, os.path.join(ASSETS, 'hero-1.jpg'), 9.15, 1.28, 3.15, 4.25, border=False)
frame = rect(s, px - 0.06, py - 0.06, pw + 0.12, ph + 0.12, None, GOLD_LT, radius=0.05)
# stamp
st = s.shapes.add_shape(MSO_SHAPE.OVAL, Inches(8.55), Inches(4.92), Inches(1.28), Inches(1.28))
st.fill.solid(); st.fill.fore_color.rgb = RED_DEEP; st.line.color.rgb = GOLD_LT; st.line.width = Pt(1.5); st.shadow.inherit = False
tb(s, 8.56, 5.12, 1.26, 0.86, '实事求是\n物尽其用', size=10.5, color=GOLD_LT, bold=True, font=SERIF, align=PP_ALIGN.CENTER, line_spacing=1.35)
tb(s, 9.15, 6.0, 3.2, 0.4, '教学演示，不代表学校官方\n姓名、学号与交易均为虚构数据', size=7.5, color=RGBColor(0xD0, 0xB2, 0x8A), align=PP_ALIGN.RIGHT, line_spacing=1.5)
tb(s, 0.72, 6.85, 4.0, 0.3, 'SHIJI RUC  ·  实事求是，物尽其用', size=8.5, color=GOLD_LT, spacing=1.5)
tb(s, 9.4, 6.86, 3.25, 0.28, '01 / 13', size=9, color=GOLD_LT, bold=True, font='Georgia', align=PP_ALIGN.RIGHT)

# ============================================================ 02 WHY
s = new_slide(2, kicker='01 / WHY SHIJI RUC', title='校园里的好物，卡在“信任”上', lead='群聊里刷屏、口头约定、先付还是先给——校园闲置交易不缺需求，缺的是一套让双方都放心的规则。')
pains = [
    ('01', '信息碎片化', '消息被刷屏淹没，没有分类、筛选、校区与价格维度，同一件商品被反复问价。'),
    ('02', '信任无托管', '“先付还是先给”没有答案：买家怕被放鸽子，卖家怕收不到积分。'),
    ('03', '流程无状态', '约了时间、在路上、改天吧——是否已付、是否已交接、多久自动完成，没人说得清。'),
    ('04', '治理无留痕', '爽约、货不对板、盗版资料，缺少举报入口、仲裁依据与可追溯记录。'),
]
for i, (no, t, d) in enumerate(pains):
    cx = 0.62 + (i % 2) * 3.28
    cy = 2.55 + (i // 2) * 1.92
    rect(s, cx, cy, 3.1, 1.72, CREAM, LINE, radius=0.07)
    tb(s, cx + 0.24, cy + 0.16, 0.6, 0.28, no, size=10, color=RED, bold=True, font='Georgia', spacing=1.2)
    tb(s, cx + 0.24, cy + 0.43, 2.65, 0.36, t, size=15, color=INK, bold=True, font=SERIF)
    tb(s, cx + 0.24, cy + 0.82, 2.62, 0.8, d, size=9.3, color=SOFT, line_spacing=1.35)
# right dark panel
rect(s, 7.32, 2.55, 5.4, 3.62, RED_DARK, None, radius=0.06)
tb(s, 7.64, 2.82, 4.8, 0.26, 'OUR POSITION  ·  我们的定位', size=9, color=GOLD_LT, bold=True, spacing=2.0)
tb(s, 7.64, 3.18, 4.8, 0.96, '让信任，\n成为可以被验证的规则。', size=21, color=CREAM_TXT, bold=True, font=SERIF, line_spacing=1.3)
rect(s, 7.64, 4.28, 0.5, 0.03, GOLD_LT, None, shape=MSO_SHAPE.RECTANGLE)
bullets(s, 7.64, 4.48, 4.72, 1.55, [
    ('学号登录 · 积分托管 · 交接码 · 双向评价', ''),
    ('一条从发布审核到结算仲裁的完整闭环', ''),
    ('不是模板化的电商 Demo，而是课程里跑得通的系统', ''),
], size=10.5, gap=4, color=CREAM_TXT, lead_color=GOLD_LT)
tb(s, 0.62, 6.55, 12.1, 0.32, '把“先付还是先给”的尴尬，交给状态机、托管与账本去回答。', size=11.5, color=RED, bold=True, font=SERIF)

# ============================================================ 03 PRODUCT MAP
s = new_slide(3, kicker='02 / PRODUCT MAP', title='一整套校园好物流转闭环', lead='四个域相互咬合：找得到、敢支付、有反馈、管得住。')
cols = [
    ('逛与找', 'DISCOVER', ['编辑感首页 / 毕业季专题', '逛闲置：8 分类 · 4 校区 · 6 维筛选', '商品详情 · 图集 · 卖家卡', '求购墙 · 用户主页 · 规则页']),
    ('交易核心', 'TRADE', ['发布 → 待审 → 上架 → 售出', '出价 / 接受 / 拒绝 / 撤回 / 失效', '下单 → 冻结 → 交接码 → 确认', '取消退款 · 纠纷仲裁 · 双向评价']),
    ('社交与积分', 'SOCIAL & POINTS', ['按商品建立的站内会话与未读', '九类通知 · 深链 · 未读徽标', '签到 +10 · 连续天数 · 幂等', '复式账本 · 逐个 transfer 对账']),
    ('运营后台', 'OPERATIONS', ['8 项指标 · 7 日趋势 · 待审队列', '商品审核 · 用户启停与调分', '纠纷仲裁 · 举报处理与下架', '审计日志 · 公告 / 分类配置']),
]
for i, (t, en, items) in enumerate(cols):
    cx = 0.62 + i * 3.07
    rect(s, cx, 2.42, 2.86, 3.42, CREAM if i != 3 else RED_DARK, LINE if i != 3 else None, radius=0.07)
    col = INK if i != 3 else CREAM_TXT
    tb(s, cx + 0.24, 2.62, 2.4, 0.24, en, size=7.5, color=RED if i != 3 else GOLD_LT, bold=True, spacing=1.6)
    tb(s, cx + 0.24, 2.87, 2.4, 0.36, t, size=17, color=col, bold=True, font=SERIF)
    tb(s, cx + 0.24, 3.38, 2.44, 2.25, '\n'.join('·  ' + x for x in items), size=9.6, color=SOFT if i != 3 else RGBColor(0xE6, 0xD3, 0xB6), line_spacing=1.55)
stats = [('24', '张数据表'), ('70', '个 REST 路由'), ('30', '个页面组件'), ('23', '个种子账号'), ('36', '件商品'), ('10', '笔订单 · 7 状态')]
for i, (v, l) in enumerate(stats):
    sx = 0.62 + i * 2.02
    tb(s, sx, 6.2, 0.85, 0.36, v, size=22, color=RED, bold=True, font='Georgia')
    tb(s, sx + 0.82, 6.29, 1.15, 0.3, l, size=8.5, color=SOFT)

# ============================================================ 04 HOME + DETAIL
s = new_slide(4, kicker='03 / INTERFACE', title='一眼就是校园的刊物感', lead='暖纸色 #f4efe6、人大红 #9b1c2c、Noto Serif SC 衬线大标题，叠放真实校园照片与本地商品图。')
px, py, pw, ph = pic_fit(s, os.path.join(SHOTS, 'home.png'), 0.62, 2.32, 7.25, 4.08)
tb(s, 0.62, 6.45, 7.1, 0.28, '图 1  首页：编辑感双栏 Hero · 分类 · 精选 · 毕业季 · 求购墙 · 最新上架', size=8.5, color=MUTED)
px2, py2, pw2, ph2 = pic_fit(s, os.path.join(SHOTS, 'detail.png'), 8.15, 2.32, 4.55, 3.05)
tb(s, 8.15, 5.43, 4.5, 0.26, '图 2  商品详情：图集 · 积分价 · 卖家卡 · 托管提示', size=8.5, color=MUTED)
for i, (k, v) in enumerate([('真实素材', '36 张商品图 + 6 张编辑图，全部本地托管'), ('设计令牌', '主题色令牌 · Noto Serif/Sans SC · 轻阴影'), ('完整状态', '骨架屏 · 空态 · 错误重试 · 图片兜底')]):
    yy = 5.82 + i * 0.34
    tb(s, 8.15, yy, 1.0, 0.26, k, size=8, color=RED, bold=True)
    tb(s, 9.05, yy, 3.65, 0.26, v, size=8.6, color=SOFT)

# ============================================================ 05 STATE MACHINE
s = new_slide(5, kicker='04 / ORDER STATE MACHINE', title='把“先付还是先给”写成状态机', lead='7 个状态 · 10 条有向迁移；状态、账本、事件与通知在同一个 SQLite 事务内完成。')
px, py, pw, ph = pic_fit(s, os.path.join(DIAG, 'state-machine.png'), 1.05, 2.28, 11.25, 4.18)
# bottom 3 facts
facts = [('15 分钟', '支付超时自动取消'), ('6 位交接码', '仅买家可见 · 错误即拒'), ('72 小时', '自动确认并结算 · 2% 手续费')]
for i, (v, l) in enumerate(facts):
    cx = 0.62 + i * 4.08
    rect(s, cx, 6.32, 3.86, 0.56, CREAM, LINE, radius=0.12)
    tb(s, cx + 0.18, 6.42, 1.35, 0.32, v, size=13.5, color=RED, bold=True, font=SERIF)
    tb(s, cx + 1.62, 6.46, 2.15, 0.28, l, size=8.8, color=SOFT)

# ============================================================ 06 LEDGER
s = new_slide(6, kicker='05 / DOUBLE-ENTRY LEDGER', title='每一分积分，都有来处与去处', lead='余额只经 postTransfer() 一个写入口：有符号复式分录，每笔 transfer 的 Σdelta = 0。')
px, py, pw, ph = pic_fit(s, os.path.join(DIAG, 'ledger.png'), 0.72, 2.28, 11.9, 4.2)
# example strip
rect(s, 0.62, 6.38, 12.1, 0.52, RED_DARK, None, radius=0.12)
rich(s, 0.86, 6.48, 11.7, 0.32, [[
    ('300 积分订单：', GOLD_LT, True, SANS, 10),
    ('fee = 6 → 卖家实收 294', CREAM_TXT, True, NULL if False else SANS, 10),
    ('　　｜　　每笔 Σdelta = 0　　｜　　种子：43,779 + 768 − 44,560 + 13 = 0', RGBColor(0xE6, 0xD3, 0xB6), False, SANS, 10),
]], line_spacing=1.0)

# ============================================================ 07 RISK
s = new_slide(7, kicker='06 / RISK & SECURITY', title='并发、幂等、越权：都有真实测试兜底', lead='把“不会多扣、不会超卖、不会越权”做成机制，而不是靠操作规范。')
cards = [
    ('并发防超卖', '事务内状态校验 + 条件更新 + 部分唯一索引 idx_orders_one_active', '2 人同时下单 → 1 × 201 + 1 × 409'),
    ('幂等不重复', '重复支付 409 不增冻结；重复确认 200 不重复结算；重复评价 / 仲裁 409', '余额与订单状态逐项断言'),
    ('越权与脱敏', '未登录 401 · 角色不符 403 · 他人资源 404；交接码仅买家可见', '卖家视角交接码恒为 null'),
    ('超时与自动', '15 分钟支付超时释放；72 小时自动确认并结算；读取前先跑维护', '拨动时间戳验证维护任务'),
    ('输入与上传', 'Zod 校验 · 参数化 SQL · MIME + 扩展名白名单 · ≤ 5 MB', 'React 转义 + 安全响应头'),
    ('会话与口令', 'scrypt + 随机盐 + timingSafeEqual；会话 Token 仅存 SHA-256', 'HttpOnly · SameSite=Lax · 30 天'),
]
for i, (t, d, ev) in enumerate(cards):
    cx = 0.62 + (i % 3) * 4.08
    cy = 2.48 + (i // 3) * 1.92
    rect(s, cx, cy, 3.86, 1.72, CREAM, LINE, radius=0.07)
    tb(s, cx + 0.22, cy + 0.16, 3.4, 0.3, t, size=13.5, color=INK, bold=True, font=SERIF)
    tb(s, cx + 0.22, cy + 0.52, 3.44, 0.72, d, size=8.9, color=SOFT, line_spacing=1.32)
    tb(s, cx + 0.22, cy + 1.32, 3.46, 0.28, '✓ ' + ev, size=8.2, color=SAGE, bold=True)
rect(s, 0.62, 6.4, 12.1, 0.46, CREAM, LINE, radius=0.12)
tb(s, 0.86, 6.49, 11.7, 0.28, '账本审计：balanced = true　·　无负余额　·　imbalanceTransfers = []　·　44,547 流通 + 13 手续费 = 44,560 发行', size=9.5, color=RED, bold=True)

# ============================================================ 08 ARCHITECTURE
s = new_slide(8, kicker='07 / ARCHITECTURE', title='模块化单体：一个事务边界，一条数据链路', lead='React 19 SPA → Express 5 模块化单体 → node:sqlite 与本地文件；无外部服务，离线可复现。')
px, py, pw, ph = pic_fit(s, os.path.join(DIAG, 'architecture.png'), 1.15, 2.3, 11.05, 4.35)
tb(s, 0.62, 6.8, 12.1, 0.24, '4 个路由模块 · 70 个 REST 路由 · 领域服务 · 复式账本 · 维护任务 · 24 张表 · WAL · 外键 · 部分唯一索引', size=8.5, color=MUTED)

# ============================================================ 09 ORDERS + ADMIN
s = new_slide(9, kicker='08 / IN THE WILD', title='从待交接的一张码，到一天的运营', lead='买家看到 6 位交接码；卖家只能输入、看不到；管理员在后台完成审核、仲裁与追溯。')
px, py, pw, ph = pic_fit(s, os.path.join(SHOTS, 'order.png'), 0.62, 2.3, 5.9, 3.25)
tb(s, 0.62, 5.63, 5.8, 0.26, '图 3  订单详情 · 待交接：进度条 · 交接码 · 下一步', size=8.5, color=MUTED)
px2, py2, pw2, ph2 = pic_fit(s, os.path.join(SHOTS, 'admin-dashboard.png'), 6.72, 2.3, 6.0, 3.25)
tb(s, 6.72, 5.63, 5.9, 0.26, '图 4  管理后台：8 项指标 · 7 日趋势 · 待审队列', size=8.5, color=MUTED)
bullets(s, 0.62, 6.0, 5.85, 0.85, [
    ('交接码只在买家视图返回；', '卖家输入正确 6 位码才能进入待确认'),
    ('每一步写 order_events；', '状态、余额与通知在同一事务里同步'),
], size=8.8, gap=2.5)
bullets(s, 6.72, 6.0, 6.0, 0.85, [
    ('审核 / 仲裁 / 举报 / 调分 / 运营配置，', '全部管理动作写 audit_logs'),
    ('8 页后台复用同一套账本与通知函数，', '不做“第二套逻辑”'),
], size=8.8, gap=2.5)

# ============================================================ 10 DESIGN + MOBILE
s = new_slide(10, kicker='09 / DESIGN SYSTEM', title='暖纸、人大红与衬线字，也能装进手机', lead='同一套设计令牌，从 1440 桌面到 390 移动端：不是压缩，而是重新排版。')
swatches = [('#f4efe6', PAPER, 'paper'), ('#9b1c2c', RED, 'crimson'), ('#221c17', INK, 'ink'), ('#ae8547', GOLD, 'gold'), ('#4e6a55', SAGE, 'sage'), ('#4b6879', SKY, 'sky')]
for i, (hexv, col, nm) in enumerate(swatches):
    sx = 0.62 + i * 0.93
    sh = rect(s, sx, 2.5, 0.82, 0.82, col, LINE, radius=0.14)
    tb(s, sx - 0.02, 3.38, 0.92, 0.2, hexv, size=6.8, color=SOFT, font=MONO)
    tb(s, sx - 0.02, 3.55, 0.92, 0.2, nm, size=7.5, color=MUTED)
tb(s, 0.62, 3.95, 5.7, 0.5, '拾集 RUC', size=30, color=RED, bold=True, font=SERIF)
tb(s, 0.62, 4.5, 5.6, 0.3, '让好物，在校园里再走一程。', size=14, color=INK, bold=True, font=SERIF)
bullets(s, 0.62, 4.98, 5.7, 1.75, [
    ('色彩：', '暖纸色 #f4efe6 + 人大红 #9b1c2c + 金 / 鼠尾草点缀'),
    ('字体：', 'Noto Serif SC 标题 · Noto Sans SC 正文 · 等宽数字'),
    ('语言：', '章节编号 · 小印章 · 英文 eyebrow · 编辑感留白'),
    ('适配：', '390–1440；移动端双列、底部导航、筛选抽屉'),
    ('状态：', '骨架屏 · 空态 · 错误重试 · prefers-reduced-motion'),
], size=9.5, gap=4)
mob = [('mobile-home.png', '首页'), ('mobile-browse.png', '逛闲置'), ('mobile-order.png', '待交接')]
for i, (f, cap) in enumerate(mob):
    mx = 6.72 + i * 2.07
    px, py, pw, ph = pic_fit(s, os.path.join(SHOTS, f), mx, 2.3, 1.82, 3.98)
    tb(s, mx, 6.34, 1.9, 0.24, '移动端 · ' + cap, size=8, color=MUTED, align=PP_ALIGN.CENTER)

# ============================================================ 11 TESTING
s = new_slide(11, kicker='10 / VERIFICATION', title='数字说话：每一处承诺都有证据', lead='真实运行、真实断言、真实浏览器；不预估、不美化，E2E 以 QA 报告为准。')
nums = [('24 / 24', 'API 集成用例', 'Vitest + supertest · 独立临时库'), ('22 / 22', 'Playwright E2E', '7 个 spec · 桌面 + 移动 390'), ('482', '种子断言', '逐单对账 · 时间线 · 未读 · 图片'), ('0', '账本差额', '43,779 + 768 − 44,560 + 13 = 0')]
for i, (v, l, d) in enumerate(nums):
    cx = 0.62 + i * 3.07
    rect(s, cx, 2.5, 2.86, 1.46, CREAM, LINE, radius=0.07)
    tb(s, cx + 0.22, 2.64, 2.5, 0.52, v, size=26, color=RED, bold=True, font='Georgia')
    tb(s, cx + 0.22, 3.2, 2.5, 0.28, l, size=10.5, color=INK, bold=True)
    tb(s, cx + 0.22, 3.5, 2.5, 0.28, d, size=7.8, color=MUTED)
rect(s, 0.62, 4.2, 5.85, 2.4, CREAM, LINE, radius=0.07)
tb(s, 0.86, 4.38, 5.3, 0.28, '关键验证事实', size=12.5, color=RED, bold=True, font=SERIF)
bullets(s, 0.86, 4.77, 5.4, 1.68, [
    ('300 → 6 → 294：', 'fee = floor(300×2%)，确认后卖家 +294、fee +6'),
    ('并发：', 'Promise.all 下单 → 仅 1 个 201，另 1 个 409'),
    ('幂等：', '重复支付 409 不增冻结；重复确认不重复结算'),
    ('超时 / 自动确认：', '过期取消回在售；72h 后自动结算 49 = 50 − 1'),
    ('纠纷：', '退款回滚 / 放款扣费，两条路径账实一致'),
], size=8.7, gap=2.2)
rect(s, 6.76, 4.2, 5.96, 2.4, RED_DARK, None, radius=0.07)
tb(s, 7.0, 4.36, 5.4, 0.28, '最后一轮 QA 验收', size=12.5, color=GOLD_LT, bold=True, font=SERIF)
bullets(s, 7.0, 4.75, 5.5, 1.7, [
    ('7 个 Playwright spec 全部通过：', '认证首页 · 浏览详情 · 交易主线 · 后台 · 报价售后 · 消息签到 · 移动端'),
    ('截图归档：', '桌面 1440×960 / 移动 390×844，共 29 张 PNG；逐页走查溢出'),
    ('缺陷跟踪：', 'BUG-01 已修复回归；BUG-02 最终集成时修复；OBS-01 为无障碍建议；详见 TEST_REPORT.md'),
    ('类型 / 种子 / 冒烟：', 'tsc --noEmit 通过 · 482 项种子断言 · 180 项 API 冒烟'),
], size=8.7, gap=2.6, color=CREAM_TXT, lead_color=GOLD_LT)

# ============================================================ 12 LIMITS
s = new_slide(12, kicker='11 / LIMITS & NEXT', title='把边界说清楚，才知道下一程去哪', lead='这是一个课程设计作品：它完整、可验证，但不假装自己已经是生产系统。')
rect(s, 0.62, 2.42, 5.92, 3.86, CREAM, LINE, radius=0.07)
tb(s, 0.88, 2.62, 5.3, 0.3, '当前不足 · 课程边界', size=13, color=RED, bold=True, font=SERIF)
bullets(s, 0.88, 3.05, 5.4, 3.1, [
    ('模拟积分与身份：', '无真实支付、SSO 与学籍核验；无找回密码'),
    ('非实时通信：', '消息 4.5 s、订单 12 s 轮询，无 WebSocket'),
    ('单机存储：', 'SQLite + 本地文件；维护任务依赖单进程'),
    ('治理粒度：', '仅 student / admin 两级；单管理员；审计只读'),
    ('搜索推荐：', 'LIKE 模糊搜索 + 规则排序，无个性化'),
    ('测试范围：', '未压测、未做完整 WCAG 审计；仅 Edge 浏览器'),
], size=9.3, gap=4.2)
rect(s, 6.78, 2.42, 5.94, 3.86, RED_DARK, None, radius=0.07)
tb(s, 7.04, 2.62, 5.4, 0.3, '下一程 · 迭代方向', size=13, color=GOLD_LT, bold=True, font=SERIF)
bullets(s, 7.04, 3.05, 5.45, 3.1, [
    ('身份与安全：', '学校统一身份认证、邮箱验证、细粒度 RBAC'),
    ('实时与扩展：', 'WebSocket / SSE；PostgreSQL + 对象存储 + 队列'),
    ('发现与推荐：', 'FTS5 全文搜索；基于兴趣与校区的推荐'),
    ('治理升级：', '多管理员复核、审计导出、纠纷留痕不可篡改'),
    ('工程成熟度：', 'k6 压测、可观测性、跨浏览器与完整无障碍审计'),
], size=9.3, gap=4.2, color=CREAM_TXT, lead_color=GOLD_LT)
tb(s, 0.62, 6.5, 12.1, 0.32, '“先把边界说清楚，再把能做的做扎实。”', size=12, color=RED, bold=True, font=SERIF)

# ============================================================ 13 CLOSE
s = prs.slides.add_slide(BLANK)
bg(s, RED_DARK)
rect(s, 0, 0, 13.333, 7.5, RED_DEEP, None, shape=MSO_SHAPE.RECTANGLE)
tb(s, 8.6, 1.4, 5.4, 5.8, '拾', size=330, color=RGBColor(0x7A, 0x19, 0x26), bold=True, font=SERIF, align=PP_ALIGN.RIGHT)
rect(s, 0.72, 0.52, 0.42, 0.42, CREAM_TXT, None, radius=0.24)
tb(s, 0.72, 0.525, 0.42, 0.42, '拾', size=15, color=RED_DARK, bold=True, font=SERIF, align=PP_ALIGN.CENTER)
tb(s, 1.3, 0.58, 8.0, 0.3, 'SHIJI RUC  /  让好物，在校园里再走一程', size=10, color=CREAM_TXT, bold=True, spacing=2.0)
tb(s, 0.76, 2.15, 9.0, 0.4, '谢谢聆听 · 请老师同学批评指正', size=13, color=GOLD_LT, bold=True, spacing=2.0)
tb(s, 0.7, 2.62, 10.8, 1.0, '让好物，', size=54, color=CREAM_TXT, bold=True, font=SERIF, line_spacing=1.05)
tb(s, 0.7, 3.62, 11.0, 1.0, '在校园里再走一程。', size=54, color=GOLD_LT, bold=True, font=SERIF, line_spacing=1.05)
rect(s, 0.76, 4.95, 0.8, 0.05, GOLD_LT, None, shape=MSO_SHAPE.RECTANGLE)
tb(s, 0.76, 5.2, 9.0, 0.8, '24 张表 · 70 个路由 · 24 / 24 API 用例 · 22 / 22 E2E · 0 账本差额\n课程设计项目组  ·  中国人民大学  ·  2026 年 12 月', size=11.5, color=RGBColor(0xE6, 0xD3, 0xB6), line_spacing=1.55)
tb(s, 0.76, 6.7, 8.0, 0.3, '实事求是，物尽其用　｜　教学演示项目，不代表学校官方', size=8.5, color=RGBColor(0xD0, 0xB2, 0x8A), spacing=0.8)
tb(s, 9.8, 6.9, 2.85, 0.28, '13 / 13', size=9, color=GOLD_LT, bold=True, font='Georgia', align=PP_ALIGN.RIGHT)

prs.save(OUT)
print('saved', OUT, 'slides:', len(prs.slides))
