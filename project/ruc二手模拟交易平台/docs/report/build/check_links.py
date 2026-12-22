# -*- coding: utf-8 -*-
import io, re, os
s = io.open(r'D:\agent1\README.md', encoding='utf-8').read()
links = re.findall(r'\]\(([^)]+)\)', s)
missing = []
for l in links:
    if l.startswith('http') or l.startswith('#'):
        continue
    path = os.path.join(r'D:\agent1', l.split('#')[0])
    if not os.path.exists(path):
        missing.append(l)
print('links', len(links), 'missing', sorted(set(missing)))
imgs = re.findall(r'src="([^"]+)"', s)
print('imgs', len(imgs), 'missing', [i for i in imgs if not os.path.exists(os.path.join(r'D:\agent1', i))])
# report asset links
r = io.open(r'D:\agent1\docs\report\report.html', encoding='utf-8').read()
imgs2 = re.findall(r'src="([^"]+)"', r)
mis2 = [i for i in imgs2 if not os.path.exists(os.path.join(r'D:\agent1\docs\report', i))]
print('report imgs', len(imgs2), 'missing', sorted(set(mis2)))
