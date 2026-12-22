# -*- coding: utf-8 -*-
import io
p = r'D:\agent1\docs\report\report.html'
s = io.open(p, 'r', encoding='utf-8').read()
old = '.toc-box .row span:last-child { font-family: Georgia, serif; color: #9b1c2c; white-space: nowrap; }'
new = old + '\n  .toc-box .row span:only-child { white-space: normal; font-family: "Noto Sans SC", sans-serif; color: #5b4f42; }'
assert old in s
s = s.replace(old, new, 1)
old2 = '.cover .cv-stamp { position: absolute; right: 44mm; top: 112mm;'
new2 = '.cover .cv-stamp { position: absolute; right: 20mm; top: 131mm;'
assert old2 in s
s = s.replace(old2, new2, 1)
old3 = '.cover .cv-note { position: absolute; right: 20mm; top: 127mm; width: 58mm; text-align: right; font-size: 7pt; letter-spacing: .12em; color: #d0b28a; line-height: 1.7; }'
assert old3 in s
s = s.replace(old3, '.cover .cv-note { display: none; }', 1)
# stamp slightly smaller so it reads as a seal below the photo
s = s.replace('width: 26mm; height: 26mm; border-radius: 50%; border: .55mm solid rgba(230, 189, 130, .82);', 'width: 24mm; height: 24mm; border-radius: 50%; border: .55mm solid rgba(230, 189, 130, .82);', 1)
io.open(p, 'w', encoding='utf-8', newline='\n').write(s)
print('cover + refs fixed')
