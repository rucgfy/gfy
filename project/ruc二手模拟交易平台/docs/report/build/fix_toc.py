# -*- coding: utf-8 -*-
"""Rewrite the TOC list in report.html with verified page numbers (21-page layout)."""
import io, re, sys

p = r'D:\agent1\docs\report\report.html'
s = io.open(p, 'r', encoding='utf-8').read()

start = s.index('<div class="toc-list">')
end = s.index('<div class="toc-foot">')
old = s[start:end]

def sub(sn, label, pg):
    return ('      <div class="toc-sub"><span class="sn">%s</span><span>%s</span><span class="dots"></span><span class="pg">%s</span></div>\n' % (sn, label, pg))

def ch(no, name, en, pg):
    return ('      <div class="toc-ch"><span class="no">%s</span><span class="nm">%s</span><span class="en">%s</span><span class="pg">%s</span></div>\n' % (no, name, en, pg))

out = '    <div class="toc-list">\n'
out += sub('00', '摘要 / Abstract', '02')
out += '\n' + ch('01', '项目背景与目标', 'BACKGROUND &amp; GOALS', '04')
out += sub('1.1', '校园闲置流转的四个摩擦', '04')
out += sub('1.2', '设计目标与验收证据', '04')
out += sub('1.3', '范围、边界与演示假设', '05')
out += sub('1.4', '工程分工与协作约束', '05')
out += sub('1.5', '关键数据一览', '05')
out += '\n' + ch('02', '需求分析', 'REQUIREMENTS', '06')
out += sub('2.1', '用户角色与权限矩阵', '06')
out += sub('2.2', '三条核心场景', '06')
out += sub('2.3', '功能需求清单', '07')
out += sub('2.4', '非功能需求', '07')
out += sub('2.5', '约束与假设', '07')
out += '\n' + ch('03', '系统设计', 'SYSTEM DESIGN', '08')
out += sub('3.1', '总体架构与四项架构决策', '08')
out += sub('3.2', '模块划分与职责边界', '09')
out += sub('3.3', '数据库设计与核心 ER 关系', '09')
out += sub('3.4', '订单状态机：7 个状态、10 条有向迁移', '10')
out += sub('3.5', '积分复式账本：一份可对账的信任', '11')
out += sub('3.6', '安全、权限与隐私设计', '11')
out += '\n' + ch('04', '详细实现', 'IMPLEMENTATION', '12')
out += sub('4.1', '认证、会话与账号生命周期', '12')
out += sub('4.2', '商品发布、审核与搜索', '12')
out += sub('4.3', '交易主链路：事务、幂等与维护任务', '13')
out += sub('4.4', '报价与撮合：从议价到订单', '13')
out += sub('4.5', '纠纷仲裁：退款还是放款', '13')
out += sub('4.6', '消息、通知、签到与管理后台', '14')
out += sub('4.7', '前端实现与设计取舍', '14')
out += '\n' + ch('05', '界面设计与展示', 'INTERFACE &amp; VISUAL DESIGN', '15')
out += sub('5.1', '视觉语言与设计系统', '15')
out += sub('5.2', '首页、登录与发现链路', '15')
out += sub('5.3', '商品详情、订单与个人中心', '16')
out += sub('5.4', '管理后台：克制的秩序感', '17')
out += sub('5.5', '移动端与响应式', '17')
out += '\n' + ch('06', '测试与质量', 'TESTING &amp; QUALITY', '18')
out += sub('6.1', '测试策略、环境与分工', '18')
out += sub('6.2', '后端接口测试：24 / 24 通过', '18')
out += sub('6.3', '端到端测试与 QA 验收', '18')
out += sub('6.4', '安全测试与质量结论', '19')
out += '\n' + ch('07', '总结与展望', 'CONCLUSION &amp; OUTLOOK', '20')
out += sub('7.1', '工作总结', '20')
out += sub('7.2', '不足与迭代方向', '20')
out += sub('7.3', '结语', '20')
out += '\n' + ch('—', '参考文献', 'REFERENCES', '21')
out += '    </div>\n\n    '

s = s[:start] + out + s[end:]

# figure list page numbers
s = s.replace('首页 / 图 5-2　登录 / 图 5-3　逛闲置</span><span>17</span>', '首页 / 图 5-2　登录 / 图 5-3　逛闲置</span><span>15</span>')
s = s.replace('图 5-4 ~ 5-7　详情 / 订单 / 积分 / 消息</span><span>18</span>', '图 5-4 ~ 5-7　详情 / 订单 / 积分 / 消息</span><span>16</span>')
s = s.replace('图 5-8 ~ 5-10　管理后台与移动端</span><span>19</span>', '图 5-8 ~ 5-10　管理后台与移动端</span><span>17</span>')

# remove count claim in 1.2 / E2E numbers: replaced separately
io.open(p, 'w', encoding='utf-8', newline='\n').write(s)
print('toc rewritten; length', len(s))
