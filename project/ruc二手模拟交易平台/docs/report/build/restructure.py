# -*- coding: utf-8 -*-
"""Split security page, remove 1.6, fix TOC grid & renumber pages (21 -> 22 pages)."""
import io, re

p = r'D:\agent1\docs\report\report.html'
s = io.open(p, 'r', encoding='utf-8').read()

# ---- 1. CSS: robust toc-foot grid ----
s = s.replace('.toc-foot { margin-top: 2.6mm; display: grid; grid-template-columns: 1.15fr 1fr; gap: 3.5mm; }',
              '.toc-foot { margin-top: 2.6mm; display: grid; grid-template-columns: minmax(0, 1.15fr) minmax(0, 1fr); gap: 3.5mm; }\n  .toc-box { min-width: 0; }\n  .toc-box .row span:first-child { min-width: 0; }')
s = s.replace('.toc-box { background: #fffdf8; border: .25mm solid #e5dac8; border-radius: 2.6mm; padding: 2mm 3mm; }',
              '.toc-box { background: #fffdf8; border: .25mm solid #e5dac8; border-radius: 2.6mm; padding: 2mm 3mm; min-width: 0; }')

# ---- 2. TOC page shift (+1 for pages >= 12) ----
a = s.index('<div class="toc-grid">')
b = s.index('<div class="toc-foot">', a)
toc = s[a:b]
def shift(m):
    n = int(m.group(1))
    return '<span class="pg">%02d</span>' % (n + 1 if n >= 12 else n)
toc = re.sub(r'<span class="pg">(\d{2})</span>', shift, toc)
s = s[:a] + toc + s[b:]

# figure list pages in toc-foot (15/16/17 -> 16/17/18)
for old, new in [('>15</span></div>\n        <div class="row"><span>图 5-4', '>16</span></div>\n        <div class="row"><span>图 5-4'),
                 ('>16</span></div>\n        <div class="row"><span>图 5-8', '>17</span></div>\n        <div class="row"><span>图 5-8'),
                 ('>17</span></div>\n      </div>\n      <div class="toc-box">\n        <h4>阅读说明', '>18</span></div>\n      </div>\n      <div class="toc-box">\n        <h4>阅读说明')]:
    if old not in s:
        print('fig page miss', old[:40])
    s = s.replace(old, new, 1)

# ---- 3. remove 1.6 section (last section of sheet 5) ----
i5 = s.index('<!-- ============================================================ 05 CH1 (2) -->')
i6 = s.index('<!-- ============================================================ 06 CH2 -->')
seg = s[i5:i6]
i16 = seg.index('<h3 class="sec-t"><span class="no">1.6</span>')
# back up to the opening <div class="sec">
i16 = seg.rfind('<div class="sec">', 0, i16)
iend = seg.index('  </div>\n  <footer class="s-foot">', i16)
seg = seg[:i16] + seg[iend:]
s = s[:i5] + seg + s[i6:]

# ---- 4. split 3.6 security into its own page ----
i11 = s.index('<!-- ============================================================ 11 CH3 (4) -->')
i12 = s.index('<!-- ============================================================ 12 CH4 -->')
seg = s[i11:i12]
idx36 = seg.index('<h3 class="sec-t"><span class="no">3.6</span>')
idx36 = seg.rfind('<div class="sec">', 0, idx36)
foot_start = seg.index('  </div>\n  <footer class="s-foot">', idx36)
part_35 = seg[:idx36]
part_36 = seg[idx36:foot_start]
part_foot = seg[foot_start:]  # includes closing s-body + footer + </section>

head = '''<header class="s-head">
    <span class="brand"><span class="mini-seal">拾</span> 拾集 RUC · 课程设计报告</span>
    <span class="chap">03 / 安全、权限与隐私</span>
  </header>
  <div class="s-body">
    '''
part_36_new = part_36.replace('<div class="sec">', '<div class="sec first">', 1)
# append a closing summary for the security page
extra = '''
      <div class="callout dark" style="margin-top:1.8mm"><span class="ct">DEFENSE IN DEPTH · 纵深防御的五个环节</span>① 身份：scrypt 口令 + 随机令牌会话；② 入口：Zod 校验、参数化 SQL、上传白名单；③ 授权：路由守卫 + 对象级归属 + 按视角脱敏；④ 执行：事务 + 条件更新 + 部分唯一索引 + 幂等；⑤ 追溯：订单事件、通知、审计日志与复式分录。安全不是一个中间件，而是每一层都少给一点“可乘之机”。</div>
      <div class="callout red" style="margin-top:1.6mm"><span class="ct">BOUNTY OF BOUNDARIES · 明确的边界</span>本课程项目未做企业级 WAF、API 限流、验证码、密钥托管与安全渗透测试；Cookie 在本地 http 下不启用 <span class="mono">Secure</span>；<span class="mono">reports</span> 的多态目标无外键约束，由应用层校验。上述边界在 §7.2 与 README「已知限制」中如实说明，不作为已实现能力宣称。</div>
    </div>
  </div>
  '''
new_sheet = '''<!-- ============================================================ 12 CH3 (5) SECURITY -->
<section class="sheet">
  <header class="s-head">
    <span class="brand"><span class="mini-seal">拾</span> 拾集 RUC · 课程设计报告</span>
    <span class="chap">03 / 安全、权限与隐私</span>
  </header>
  <div class="s-body">
''' + part_36_new + extra + '''  <footer class="s-foot"><span>中国人民大学 · 课程设计项目</span><span class="mid">让好物，在校园里再走一程</span><span class="pn"></span></footer>
</section>

<!-- ============================================================ 13 CH4 -->
'''
# rebuild ledger page (part_35 + closing)
new_11 = part_35 + part_foot
# replace the comment header for NEW sheet 12 (original CH4 comment becomes 13)
new_seg = new_sheet + s[i12 + len('<!-- ============================================================ 12 CH4 -->'):]
s = s[:i11] + new_11 + '\n' + new_seg

io.open(p, 'w', encoding='utf-8', newline='\n').write(s)
print('restructured, sheets:', s.count('<section class="sheet'))
