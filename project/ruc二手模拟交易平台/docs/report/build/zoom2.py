# -*- coding: utf-8 -*-
import io
p = r'D:\agent1\docs\report\report.html'
s = io.open(p, 'r', encoding='utf-8').read()
parts = s.split('<section class="sheet"')
parts[16] = parts[16].replace('style="zoom:0.885"', 'style="zoom:0.85"')
parts[18] = parts[18].replace('style="zoom:0.90"', 'style="zoom:0.88"')
io.open(p, 'w', encoding='utf-8', newline='\n').write('<section class="sheet"'.join(parts))
print('zooms updated')
