# -*- coding: utf-8 -*-
import io
p = r'D:\agent1\README.md'
s = io.open(p, 'r', encoding='utf-8').read()

old = '| `npm run test:e2e`（Playwright + Edge） | **【E2E 结果待 QA 报告回填】** | 真实浏览器走查登录、首页、浏览筛选、详情、交易主链路与视觉 |'
new = '| `npm run test:e2e`（Playwright + Edge） | **7 个 spec、22 个用例全部通过** | 真实浏览器走查认证首页、浏览详情、交易主线、管理后台、报价售后、消息签到、移动端 390；最后一次全量运行 `status: "passed"`、`failedTests: []`（详见 [TEST_REPORT](docs/TEST_REPORT.md)） |'
assert old in s
s = s.replace(old, new, 1)

anchor = '| 管理后台与积分账本 | 4 | 统计结构与 7 日趋势；调分（正 / 负 / 超额拒绝）；后台列表与分类公告运营；**账本始终平衡且无负余额** |\n'
assert anchor in s
e2e = anchor + '''
**Playwright E2E（7 个 spec / 22 个用例，QA 全量通过）**：

| Spec | 用例 | 覆盖要点 |
|---|---|---|
| `01-auth-home.spec.ts` | 5 | 错误密码提示、演示账号一键体验与退出、注册后登录、首页模块与图片、分类入口 |
| `02-browse-detail.spec.ts` | 3 | 列表 / 分页 / 搜索 / 组合筛选 / 排序 / 空态；未登录拦截与回跳；详情 + 收藏 + 出价 |
| `03-trade-mainline.spec.ts` | 1 | 买家下单支付 → 卖家交接码 → 买家确认 → 双向评价 → 积分与状态一致 |
| `04-admin.spec.ts` | 6 | 后台仪表盘、商品审核、用户 / 调分、举报与下架、纠纷仲裁、审计 |
| `05-extra-flows.spec.ts` | 3 | 报价接受 → 待支付订单 → 支付；取消退款；发起售后与管理员仲裁 |
| `06-messages-points.spec.ts` | 2 | 详情发起会话 / 未读 / 回复；签到 +10 与流水、刷新后仍保持 |
| `07-mobile.spec.ts` | 2 | 移动端学生主链路与移动端管理后台：390×844 无横向溢出、关键操作可见 |

> QA 通过真实浏览器（本机 Edge）在独立 `:3100` 服务上运行；桌面视口 1440×960，移动 390×844。截图 29 张已归档 `docs/screenshots/`（含整页与局部变体）；逐条记录与缺陷跟踪以 QA 的 `docs/TEST_REPORT.md` 为准。
'''
s = s.replace(anchor, e2e, 1)

s = s.replace('9. **测试范围**：后端 24 个集成用例 + 浏览器 E2E；未做压力测试、长时间稳定性测试与完整 WCAG 审计；移动端主要验证 390px 视口；图片版权仅记录免费图库来源。',
              '9. **测试范围**：后端 24 个集成用例 + 7 个 Playwright spec / 22 个 E2E 用例；未做压力测试、长时间稳定性测试与完整 WCAG 审计；移动端主要验证 390px 视口，浏览器仅覆盖 Edge；图片版权仅记录免费图库来源。')

s = s.replace('| **质量与数据** | 24 个 API 集成用例；Playwright 端到端流程；482 项种子一致性断言；180 项 API 冒烟断言；`npm run reset` 事务化重置；账本实时审计。 |',
              '| **质量与数据** | 24 个 API 集成用例；7 个 Playwright spec / 22 个 E2E 用例；482 项种子一致性断言；180 项 API 冒烟断言；`npm run reset` 事务化重置；账本实时审计。 |')

s = s.replace('`npm test` 24/24；Playwright E2E 与 QA 实测结果见 [TEST_REPORT](docs/TEST_REPORT.md)。',
              '`npm test` 24/24；Playwright E2E 7 个 spec / 22 个用例全过；QA 实测结果见 [TEST_REPORT](docs/TEST_REPORT.md)。')

s = s.replace('| [DEMO_SCRIPT.md](docs/DEMO_SCRIPT.md) | 5 分钟现场演示脚本：准备、逐步操作、讲解词、备用路径与应急 |',
              '| [DEMO_SCRIPT.md](docs/DEMO_SCRIPT.md) | 5 分钟现场演示脚本：准备、逐步操作、讲解词、备用路径与应急 |')

io.open(p, 'w', encoding='utf-8', newline='\n').write(s)
print('README updated;', len(s))
