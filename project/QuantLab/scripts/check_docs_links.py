import re, pathlib
files = [pathlib.Path('README.md'), pathlib.Path('STATUS.md'), pathlib.Path('reports/README.md'), pathlib.Path('docs/EVALUATION_PROTOCOL.md'), pathlib.Path('../QuantLab-S1成果缺口分析与S2-S3推进计划.md')]
for f in files:
    s = f.read_text(encoding='utf-8')
    missing = []
    for link in re.findall(r'\[[^\]]*\]\(([^)]+)\)', s):
        link = link.strip('<>')
        if link.startswith('http') or link.startswith('#') or link.startswith('mailto:'):
            continue
        target = link.split('#')[0]
        q = (f.parent / target).resolve()
        if not q.exists():
            missing.append(link)
    print(f, 'missing', missing)

