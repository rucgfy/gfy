# -*- coding: utf-8 -*-
"""Final fit fixes (zoom 5 sheets, trim p9, update E2E = 7 specs / 22 tests)."""
import io, re

p = r'D:\agent1\docs\report\report.html'
s = io.open(p, 'r', encoding='utf-8').read()

# ---- trim p9: remove 2 module rows ----
for row_start in ['<tr><td class="b">前端 · 后台</td>', '<tr><td class="b">共享与脚本</td>']:
    i = s.find(row_start)
    if i >= 0:
        j = s.find('</tr>', i) + len('</tr>')
        s = s[:i] + s[j:]
    else:
        print('row not found', row_start[:30])

# shrink ER image
s = s.replace('<img src="assets/diagrams/er.png" alt="核心 ER 关系图', '<img style="width:88%; margin:0 auto;" src="assets/diagrams/er.png" alt="核心 ER 关系图')

# home image smaller
s = s.replace('.shot.homefull img { width: 86%; margin: 0 auto; }', '.shot.homefull img { width: 79%; margin: 0 auto; }')

# ---- zoom specific pages ----
parts = s.split('<section class="sheet')
# parts[0] is before first sheet; each subsequent starts with ...>...
# page numbers correspond to index: parts[1]=page1 ... parts[22]=page22
zoom_map = {9: '0.92', 14: '0.87', 16: '0.885', 18: '0.90', 20: '0.90'}
for pg, z in zoom_map.items():
    if pg < len(parts):
        seg = parts[pg]
        seg = seg.replace('<div class="s-body">', '<div class="s-body" style="zoom:%s">' % z, 1)
        parts[pg] = seg
    else:
        print('page missing', pg)
s = '<section class="sheet'.join(parts)

# ---- E2E updates ----
s = s.replace('<strong>【E2E 摘要待 QA 报告回填】</strong>', '<strong>Playwright E2E 7 个 spec、22 个用例全部通过</strong>')
s = s.replace('<td>9 个用例 / 3 文件</td><td><span class="ok">9 / 9 通过</span></td>', '<td>22 个用例 / 7 文件</td><td><span class="ok">22 / 22 通过</span></td>')
s = s.replace('在 1440×960 视口、中文 locale、<span class="mono">Asia/Shanghai</span> 时区下执行 3 个 spec 文件、共 9 个用例；',
              '在 1440×960（移动端 390×844）视口、中文 locale、<span class="mono">Asia/Shanghai</span> 时区下执行 7 个 spec 文件、共 22 个用例；')
s = s.replace('**最后一轮运行结果：9 / 9 通过**（<span class="mono">test-results/.last-run.json</span>：<span class="mono">status: "passed"</span>、<span class="mono">failedTests: []</span>）',
              '**QA 全量运行：7 个 spec、22 个用例全部通过**（<span class="mono">test-results/.last-run.json</span>：<span class="mono">status: "passed"</span>、<span class="mono">failedTests: []</span>）')
s = s.replace('Playwright E2E 的 9 个用例与验收重点', 'Playwright E2E 的 22 个用例与验收重点')

# add rows to table 6-3 before closing tbody of that table (after 03-trade-mainline row)
needle = '买家确认收货 → 双向评价 → 积分与状态一致</td><td>待支付 → 待交接 → 待确认 → 已完成；交接码只对买家可见；双向评价后 <span class="mono">canReview=false</span>；余额与流水对账</td></tr>'
if needle in s:
    add = needle + '''
          <tr><td class="b">04-admin<br/><span class="tiny">6 个用例</span></td><td>后台仪表盘与统计、商品审核通过 / 驳回、用户禁用与调分、举报处理与下架、纠纷仲裁、审计日志</td><td>后台 8 个模块与关键管理动作；权限、审计、状态与通知一致</td></tr>
          <tr><td class="b">05-extra-flows<br/><span class="tiny">3 个用例</span></td><td>报价接受 → 待支付订单 → 支付；取消订单与退款；发起售后并由管理员仲裁</td><td>议价成交、取消退款与纠纷分支；余额与商品状态回到正确值</td></tr>
          <tr><td class="b">06-messages-points<br/><span class="tiny">2 个用例</span></td><td>站内消息发送 / 未读 / 已读；每日签到与积分流水</td><td>会话与未读徽标；签到幂等、余额与流水一致</td></tr>
          <tr><td class="b">07-mobile<br/><span class="tiny">2 个用例</span></td><td>390×844 移动端首页、逛闲置、详情、订单、个人中心；底部导航与吸底操作</td><td>无横向溢出；关键操作可完成；导航与布局正常</td></tr>'''
    s = s.replace(needle, add, 1)
else:
    print('table 6-3 needle not found')

s = s.replace('24 个 API 用例、9 个 E2E 用例、482 项种子断言', '24 个 API 用例、22 个 E2E 用例、482 项种子断言')
s = s.replace('<div class="v">9<small>/9</small></div><div class="l">Playwright E2E 通过<br/>Edge · 1440×960</div>',
              '<div class="v">22<small>/22</small></div><div class="l">Playwright E2E 通过<br/>7 个 spec · 桌面 + 移动</div>')
s = s.replace('Playwright E2E 9 / 9 通过', 'Playwright E2E 22 / 22 通过')
s = s.replace('E2E 走通完整成交链路', 'E2E 7 个 spec / 22 个用例全过')

io.open(p, 'w', encoding='utf-8', newline='\n').write(s)
print('final tweaks done; sheets', s.count('<section class="sheet'))
