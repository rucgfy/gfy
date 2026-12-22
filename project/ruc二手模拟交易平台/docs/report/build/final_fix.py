# -*- coding: utf-8 -*-
import io

# ---------------- report ----------------
p = r'D:\agent1\docs\report\report.html'
s = io.open(p, 'r', encoding='utf-8').read()
s = s.replace('1440×1000', '1440×960')
s = s.replace('走查中发现的问题由对应前端域修复后复测。完整的截图索引、逐用例记录与缺陷列表以随附的 <strong>《TEST_REPORT.md》</strong> 为准。',
              '共归档 29 张 PNG（含整页 / 特写变体）。完整的截图索引、逐用例记录与缺陷列表以随附的 <strong>《TEST_REPORT.md》</strong> 为准。')
old_def = '缺陷跟踪：截至定稿，最后一轮 Playwright 全量通过，<span class="mono">failedTests</span> 为空；QA 在视觉走查中记录的问题（布局溢出、对齐、图片加载等）均已由对应前端域修复并复测，逐条记录见 <strong>《TEST_REPORT.md》</strong>。'
new_def = '缺陷跟踪：QA 共记录 3 项——<strong>BUG-01</strong> 出价后“查看我的报价”落到错误 tab，已修复并回归通过；<strong>BUG-02</strong> 从 <span class="mono">/me/*</span> 退出登录偶发落到 <span class="mono">/login?redirect=…</span>（低，未修，已记录）；<strong>OBS-01</strong> 共享 Alert 缺少 <span class="mono">role="alert"</span>（低，无障碍建议）。未覆盖项见 TEST_REPORT §7。'
assert old_def in s
s = s.replace(old_def, new_def)
s = s.replace('**QA 全量运行：7 个 spec、22 个用例全部通过**（<span class="mono">test-results/.last-run.json</span>：<span class="mono">status: "passed"</span>、<span class="mono">failedTests: []</span>）',
              '**QA 全量运行：7 个 spec、22 个用例全部通过（约 1.4 分钟）**（<span class="mono">test-results/.last-run.json</span>：<span class="mono">status: "passed"</span>、<span class="mono">failedTests: []</span>）')
io.open(p, 'w', encoding='utf-8', newline='\n').write(s)

# ---------------- README ----------------
p = r'D:\agent1\README.md'
s = io.open(p, 'r', encoding='utf-8').read()
s = s.replace('桌面视口 1440×1000，移动视口 390×844。', '桌面视口 1440×960，移动视口 390×844（共 29 张 PNG，14.7 MB）。')
s = s.replace('| [课程设计报告（DOCX）](docs/课程设计报告.docx) | 可编辑版本，内容与 PDF 一致（版式从简） |\n', '')
s = s.replace('| `npm run test:e2e`（Playwright + Edge） | **7 个 spec、22 个用例全部通过** |', '| `npm run test:e2e`（Playwright + Edge） | **7 个 spec、22 个用例全部通过（约 1.4 分钟）** |')
io.open(p, 'w', encoding='utf-8', newline='\n').write(s)

# ---------------- pptx script ----------------
p = r'D:\agent1\docs\report\build\build_pptx.py'
s = io.open(p, 'r', encoding='utf-8').read()
s = s.replace("('截图归档：', '桌面 1440×1000 与移动 390×844，逐页走查溢出与图片加载')", "('截图归档：', '桌面 1440×960 / 移动 390×844，共 29 张 PNG；逐页走查溢出')")
s = s.replace("('缺陷闭环：', '走查问题修复后复测；明细见 docs/TEST_REPORT.md')", "('缺陷跟踪：', 'BUG-01 已修复回归；BUG-02 低优先级遗留；详见 TEST_REPORT.md')")
s = s.replace("('设计令牌', '58 个主题色 · Noto Serif/Sans SC · 轻阴影')", "('设计令牌', '主题色令牌 · Noto Serif/Sans SC · 轻阴影')")
s = s.replace("tb(s, 0.62, 6.82, 12.1, 0.24, '40+ 路由模块 / 领域服务 / 复式账本 / 维护任务 / 24 张表 · WAL · 外键 · 部分唯一索引', size=8.5, color=MUTED)",
              "tb(s, 0.62, 6.8, 12.1, 0.24, '4 个路由模块 · 70 个 REST 路由 · 领域服务 · 复式账本 · 维护任务 · 24 张表 · WAL · 外键 · 部分唯一索引', size=8.5, color=MUTED)")
s = s.replace("px, py, pw, ph = pic_fit(s, os.path.join(DIAG, 'architecture.png'), 1.15, 2.3, 11.05, 4.55)",
              "px, py, pw, ph = pic_fit(s, os.path.join(DIAG, 'architecture.png'), 1.15, 2.3, 11.05, 4.35)")
io.open(p, 'w', encoding='utf-8', newline='\n').write(s)
print('final fixes applied')
