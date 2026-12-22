# -*- coding: utf-8 -*-
"""Rebuild TOC as two explicit columns and apply second-pass compaction."""
import io, re

p = r'D:\agent1\docs\report\report.html'
s = io.open(p, 'r', encoding='utf-8').read()

# ---------- 1. parse existing toc rows ----------
a = s.index('<div class="toc-list">')
b = s.index('<footer class="s-foot">', a)
old_block = s[a:b]

rows = re.findall(r'<div class="toc-(?:ch|sub)"[^>]*>.*?</div>\n?', old_block, flags=re.S)
# separate by chapter markers
items = []
for r in rows:
    m = re.search(r'<span class="(?:no|sn)">(.*?)</span>', r)
    items.append((m.group(1) if m else '', r.rstrip('\n')))

left = []
right = []
cur_is_left = True
for key, row in items:
    if row.startswith('<div class="toc-ch"'):
        num = key.strip()
        cur_is_left = num in ('01', '02', '03')
    (left if cur_is_left else right).append(row)

def colHTML(lst):
    return '      <div class="toc-col">\n' + '\n'.join('        ' + x for x in lst) + '\n      </div>\n'

toc_block = '''    <div class="toc-grid">
''' + colHTML(left) + colHTML(right) + '''    </div>

    <div class="toc-foot">
      <div class="toc-box">
        <h4>图表目录</h4>
        <div class="row"><span>图 3-1　总体架构　·　图 3-2　核心 ER 关系</span><span>08 / 09</span></div>
        <div class="row"><span>图 3-3　订单状态机　·　图 3-4　积分复式账本</span><span>10 / 11</span></div>
        <div class="row"><span>图 5-1 ~ 5-3　首页 / 登录 / 逛闲置</span><span>15</span></div>
        <div class="row"><span>图 5-4 ~ 5-7　详情 / 订单 / 积分 / 消息</span><span>16</span></div>
        <div class="row"><span>图 5-8 ~ 5-10　管理后台与移动端</span><span>17</span></div>
      </div>
      <div class="toc-box">
        <h4>阅读说明</h4>
        <div class="row"><span>本报告所有截图均为真实运行截图；数据来自种子库、<span class="mono">vitest</span>、<span class="mono">verify-seed</span> 与 QA 报告。</span></div>
        <div class="row" style="margin-top:1.4mm"><span>测试与演示步骤见《DEMO_SCRIPT.md》；工程契约见《CONTRACT.md》《SEED_DATA.md》；测试明细见《TEST_REPORT.md》。</span></div>
        <div class="row" style="margin-top:1.4mm; color:#9b1c2c; font-weight:600"><span>课程设计 · 教学演示 · 不代表学校官方</span></div>
      </div>
    </div>
  </div>
  '''

s = s[:a] + toc_block + s[b:]

# ---------- 2. TOC grid CSS ----------
s = s.replace('.toc-list { margin-top: 0; column-count: 2; column-gap: 8mm; column-fill: balance; }',
              '.toc-grid { display: grid; grid-template-columns: 1fr 1fr; column-gap: 8mm; align-items: start; }\n  .toc-col { min-width: 0; }')

# ---------- 3. second-pass compaction ----------
pairs = [
 ('font-size: 9.35pt;\n    line-height: 1.66;', 'font-size: 9.05pt;\n    line-height: 1.6;'),
 ('p { margin: 0 0 1.8mm; text-align: justify; }', 'p { margin: 0 0 1.5mm; text-align: justify; }'),
 ('.sec { margin-top: 3.8mm; }', '.sec { margin-top: 3.1mm; }'),
 ('ul.klist li { position: relative; padding-left: 4.6mm; font-size: 8.95pt; line-height: 1.6;', 'ul.klist li { position: relative; padding-left: 4.4mm; font-size: 8.65pt; line-height: 1.55;'),
 ('ol.klist { margin: 1.1mm 0 1.6mm; padding: 0 0 0 4.6mm; display: flex; flex-direction: column; gap: .8mm; font-size: 8.95pt; line-height: 1.6; }', 'ol.klist { margin: 1.1mm 0 1.6mm; padding: 0 0 0 4.4mm; display: flex; flex-direction: column; gap: .7mm; font-size: 8.65pt; line-height: 1.55; }'),
 ('.tbl.compact { font-size: 7.55pt; line-height: 1.42; }', '.tbl.compact { font-size: 7.35pt; line-height: 1.38; }'),
 ('.tbl.compact td { padding: .78mm 1.55mm; }', '.tbl.compact td { padding: .66mm 1.5mm; }'),
 ('.tbl.compact th { padding: .92mm 1.55mm; font-size: 7.3pt; }', '.tbl.compact th { padding: .8mm 1.5mm; font-size: 7.15pt; }'),
 ('padding: 2mm 3.2mm 1.8mm; font-size: 8.6pt; line-height: 1.6;', 'padding: 1.8mm 3.2mm 1.6mm; font-size: 8.35pt; line-height: 1.55;'),
 ('margin: 1.9mm 0 1.7mm; }', 'margin: 1.6mm 0 1.5mm; }'),
 ('.callout { position: relative;', '.callout { position: relative;'),
 ('figure.fig { margin: 1.9mm 0 1.5mm; }', 'figure.fig { margin: 1.6mm 0 1.3mm; }'),
 ('  .shot.full { grid-column: 1 / -1; }', '  .shot.full { grid-column: 1 / -1; }\n  .shot.full img { width: 84%; margin: 0 auto; }\n  .shot.homefull img { width: 86%; margin: 0 auto; }'),
 ('.shot-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 2.3mm 3.2mm; margin: 1.9mm 0 1.2mm; }', '.shot-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 2.1mm 3mm; margin: 1.6mm 0 1mm; }'),
 ('pre.code { background: #241c16; color: #e9dfce; border-radius: 2.6mm; padding: 2mm 3.2mm 1.9mm; font-family: "Cascadia Mono", Consolas, monospace; font-size: 6.75pt; line-height: 1.48;', 'pre.code { background: #241c16; color: #e9dfce; border-radius: 2.6mm; padding: 1.8mm 3mm 1.7mm; font-family: "Cascadia Mono", Consolas, monospace; font-size: 6.55pt; line-height: 1.44;'),
 ('.ch-lead { font-family: "Noto Serif SC", serif; font-size: 9.5pt; color: #5e5142; line-height: 1.68;', '.ch-lead { font-family: "Noto Serif SC", serif; font-size: 9.2pt; color: #5e5142; line-height: 1.62;'),
 ('.stat .v { font-family: Georgia, "Noto Serif SC", serif; font-size: 17pt;', '.stat .v { font-family: Georgia, "Noto Serif SC", serif; font-size: 16pt;'),
 ('.toc-sub { display: flex; align-items: baseline; gap: 1.4mm; padding: .28mm 0 .28mm 6.8mm; font-size: 7.85pt; color: #4a3d2f; line-height: 1.45; break-inside: avoid; }', '.toc-sub { display: flex; align-items: baseline; gap: 1.4mm; padding: .42mm 0 .42mm 6.8mm; font-size: 8.1pt; color: #4a3d2f; line-height: 1.5; }'),
 ('.toc-ch { display: flex; align-items: baseline; gap: 1.6mm; margin-top: 2.1mm;', '.toc-ch { display: flex; align-items: baseline; gap: 1.6mm; margin-top: 2.6mm;'),
]
for x, y in pairs:
    if x not in s:
        print('MISS:', x[:60])
    s = s.replace(x, y, 1)

# home figure class
s = s.replace('<figure class="shot" style="margin-bottom:2.2mm">\n        <img src="assets/shots/home.png"', '<figure class="shot homefull" style="margin-bottom:2mm">\n        <img src="assets/shots/home.png"')

# mobile row: narrower columns
s = s.replace('grid-template-columns: 37mm 37mm 37mm 1fr; gap: 5mm;', 'grid-template-columns: 31mm 31mm 31mm 1fr; gap: 4mm;')

io.open(p, 'w', encoding='utf-8', newline='\n').write(s)
print('done; toc left rows', len(left), 'right rows', len(right), 'len', len(s))
