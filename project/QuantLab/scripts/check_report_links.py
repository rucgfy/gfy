import re, pathlib
p = pathlib.Path('reports/S1_5_第二阶段实验报告.md')
s = p.read_text(encoding='utf-8')
print('placeholders', re.findall(r'<!--.*?-->', s))
links = re.findall(r'\]\(([^)]+)\)', s)
missing = []
for link in links:
    if link.startswith('http') or link.startswith('#'):
        continue
    target = link.split('#')[0]
    q = (p.parent / target).resolve()
    if not q.exists():
        missing.append((link, str(q)))
print('links', len(links), 'missing', len(missing))
for m in missing: print('MISSING', m)
print('lines', len(s.splitlines()))
