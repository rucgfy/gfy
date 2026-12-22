# -*- coding: utf-8 -*-
"""Typographic compaction + two-column TOC for the 21-page A4 report."""
import io

p = r'D:\agent1\docs\report\report.html'
s = io.open(p, 'r', encoding='utf-8').read()

repl = [
 # base
 ('font-size: 10.1pt;\n    line-height: 1.8;', 'font-size: 9.35pt;\n    line-height: 1.66;'),
 ('p { margin: 0 0 2.35mm; text-align: justify; }', 'p { margin: 0 0 1.8mm; text-align: justify; }'),
 # chapter opener
 ('.ch-open { display: flex; align-items: flex-end; gap: 5.5mm; border-bottom: .7mm solid #2b211a; padding-bottom: 4.2mm; margin-bottom: 4.6mm; }',
  '.ch-open { display: flex; align-items: flex-end; gap: 4.5mm; border-bottom: .7mm solid #2b211a; padding-bottom: 3mm; margin-bottom: 3.2mm; }'),
 ('.ch-no { font-family: Georgia, "Noto Serif SC", serif; font-size: 44pt;', '.ch-no { font-family: Georgia, "Noto Serif SC", serif; font-size: 36pt;'),
 ('.ch-kicker { font-family: Georgia, "Noto Sans SC", sans-serif; font-size: 7.2pt; letter-spacing: .2em; color: #9a8a75; font-weight: 600; margin-bottom: 1.4mm; }',
  '.ch-kicker { font-family: Georgia, "Noto Sans SC", sans-serif; font-size: 6.7pt; letter-spacing: .2em; color: #9a8a75; font-weight: 600; margin-bottom: 1mm; }'),
 ('.ch-title { font-family: "Noto Serif SC", "SimSun", serif; font-size: 25.5pt;', '.ch-title { font-family: "Noto Serif SC", "SimSun", serif; font-size: 22pt;'),
 ('.ch-lead { font-family: "Noto Serif SC", serif; font-size: 10.6pt; color: #5e5142; line-height: 1.85; margin: 3.4mm 0 0; padding-left: 3.4mm;',
  '.ch-lead { font-family: "Noto Serif SC", serif; font-size: 9.5pt; color: #5e5142; line-height: 1.68; margin: 2.2mm 0 0; padding-left: 3mm;'),
 # headings
 ('.sec { margin-top: 5.6mm; }', '.sec { margin-top: 3.8mm; }'),
 ('.sec-t { display: flex; align-items: baseline; gap: 2.2mm; font-family: "Noto Serif SC", "SimSun", serif; font-size: 14pt; font-weight: 700; color: #2b211a; margin: 0 0 2mm;',
  '.sec-t { display: flex; align-items: baseline; gap: 2.2mm; font-family: "Noto Serif SC", "SimSun", serif; font-size: 12.2pt; font-weight: 700; color: #2b211a; margin: 0 0 1.3mm;'),
 ('.sec-t .no { font-family: Georgia, serif; font-size: 11.4pt;', '.sec-t .no { font-family: Georgia, serif; font-size: 10pt;'),
 ('.sub-t { font-family: "Noto Sans SC", sans-serif; font-size: 10.2pt; font-weight: 700; color: #3b3027; margin: 3.4mm 0 1.2mm;',
  '.sub-t { font-family: "Noto Sans SC", sans-serif; font-size: 9.4pt; font-weight: 700; color: #3b3027; margin: 2.3mm 0 .8mm;'),
 # lists
 ('ul.klist { list-style: none; margin: 1.6mm 0 2.4mm; padding: 0; display: flex; flex-direction: column; gap: 1.35mm; }',
  'ul.klist { list-style: none; margin: 1.1mm 0 1.6mm; padding: 0; display: flex; flex-direction: column; gap: .85mm; }'),
 ('ul.klist li { position: relative; padding-left: 5.2mm; font-size: 9.7pt; line-height: 1.74; color: #3b3027; text-align: justify; }',
  'ul.klist li { position: relative; padding-left: 4.6mm; font-size: 8.95pt; line-height: 1.6; color: #3b3027; text-align: justify; }'),
 ('ul.klist li::before { content: ""; position: absolute; left: .5mm; top: 2.25mm; width: 2mm; height: 2mm; border-radius: 50%; background: #9b1c2c; }',
  'ul.klist li::before { content: ""; position: absolute; left: .4mm; top: 1.9mm; width: 1.8mm; height: 1.8mm; border-radius: 50%; background: #9b1c2c; }'),
 ('ol.klist { margin: 1.6mm 0 2.4mm; padding: 0 0 0 5.2mm; display: flex; flex-direction: column; gap: 1.2mm; font-size: 9.7pt; line-height: 1.74; }',
  'ol.klist { margin: 1.1mm 0 1.6mm; padding: 0 0 0 4.6mm; display: flex; flex-direction: column; gap: .8mm; font-size: 8.95pt; line-height: 1.6; }'),
 # tables
 ('.tbl { width: 100%; border-collapse: collapse; font-size: 8.45pt; line-height: 1.58; margin: 2.1mm 0 1.6mm; }',
  '.tbl { width: 100%; border-collapse: collapse; font-size: 7.85pt; line-height: 1.46; margin: 1.4mm 0 1.1mm; }'),
 ('.tbl th { background: #2b211a; color: #f8efdf; text-align: left; padding: 1.55mm 2.2mm; font-weight: 600; font-size: 8.1pt; letter-spacing: .03em; }',
  '.tbl th { background: #2b211a; color: #f8efdf; text-align: left; padding: 1.05mm 1.8mm; font-weight: 600; font-size: 7.5pt; letter-spacing: .03em; }'),
 ('.tbl td { padding: 1.42mm 2.2mm; border-bottom: .22mm solid #e4dac8; vertical-align: top; color: #3e342b; }',
  '.tbl td { padding: .9mm 1.8mm; border-bottom: .22mm solid #e4dac8; vertical-align: top; color: #3e342b; }'),
 ('.tbl.compact { font-size: 8.15pt; line-height: 1.5; }', '.tbl.compact { font-size: 7.55pt; line-height: 1.42; }'),
 ('.tbl.compact th { padding: 1.3mm 1.9mm; font-size: 7.9pt; }', '.tbl.compact th { padding: .92mm 1.55mm; font-size: 7.3pt; }'),
 ('.tbl.compact td { padding: 1.12mm 1.9mm; }', '.tbl.compact td { padding: .78mm 1.55mm; }'),
 ('.tbl .num { font-family: Consolas, "Cascadia Mono", monospace; font-size: 7.9pt; white-space: nowrap; }',
  '.tbl .num { font-family: Consolas, "Cascadia Mono", monospace; font-size: 7.3pt; white-space: nowrap; }'),
 ('.tbl-cap { font-size: 7.9pt; color: #8a7b68; margin: 1.8mm 0 .7mm; letter-spacing: .02em; display: flex; justify-content: space-between; align-items: baseline; }',
  '.tbl-cap { font-size: 7.4pt; color: #8a7b68; margin: 1.2mm 0 .4mm; letter-spacing: .02em; display: flex; justify-content: space-between; align-items: baseline; }'),
 # callout
 ('.callout { position: relative; background: #fbf5ea; border-left: .9mm solid #ae8547; border-radius: 0 2.6mm 2.6mm 0; padding: 2.7mm 3.8mm 2.5mm; font-size: 9.15pt; line-height: 1.72; color: #4a3d2f; margin: 2.6mm 0; }',
  '.callout { position: relative; background: #fbf5ea; border-left: .9mm solid #ae8547; border-radius: 0 2.6mm 2.6mm 0; padding: 2mm 3.2mm 1.8mm; font-size: 8.6pt; line-height: 1.6; color: #4a3d2f; margin: 1.9mm 0; }'),
 ('.callout .ct { display: block; font-size: 7.5pt; letter-spacing: .14em; color: #9a6c26; font-weight: 700; margin-bottom: .7mm; }',
  '.callout .ct { display: block; font-size: 7pt; letter-spacing: .14em; color: #9a6c26; font-weight: 700; margin-bottom: .5mm; }'),
 # cards
 ('.pcards { display: grid; grid-template-columns: 1fr 1fr; gap: 2.8mm 3mm; margin: 2.6mm 0 2.4mm; }', '.pcards { display: grid; grid-template-columns: 1fr 1fr; gap: 2.2mm 2.6mm; margin: 1.9mm 0 1.7mm; }'),
 ('.pcard { background: #fffdf8; border: .25mm solid #e5dac8; border-radius: 2.8mm; padding: 2.9mm 3.5mm 2.7mm; }', '.pcard { background: #fffdf8; border: .25mm solid #e5dac8; border-radius: 2.8mm; padding: 2.1mm 3mm 1.9mm; }'),
 ('.pcard .pc-t { font-family: "Noto Serif SC", serif; font-size: 11.4pt; font-weight: 700; color: #2b211a; margin: .5mm 0 .8mm; }', '.pcard .pc-t { font-family: "Noto Serif SC", serif; font-size: 10.3pt; font-weight: 700; color: #2b211a; margin: .3mm 0 .5mm; }'),
 ('.pcard p { font-size: 8.75pt; line-height: 1.64; color: #5b4f42; margin: 0; text-align: justify; }', '.pcard p { font-size: 8.3pt; line-height: 1.52; color: #5b4f42; margin: 0; text-align: justify; }'),
 # stats
 ('.stats { display: grid; grid-template-columns: repeat(4, 1fr); gap: 2.4mm; margin: 2.8mm 0 2.4mm; }', '.stats { display: grid; grid-template-columns: repeat(4, 1fr); gap: 2mm; margin: 1.9mm 0 1.7mm; }'),
 ('.stat { background: #fffdf8; border: .25mm solid #e5dac8; border-radius: 2.6mm; padding: 2.6mm 3.2mm 2.3mm; }', '.stat { background: #fffdf8; border: .25mm solid #e5dac8; border-radius: 2.6mm; padding: 1.9mm 2.8mm 1.7mm; }'),
 ('.stat .v { font-family: Georgia, "Noto Serif SC", serif; font-size: 20.5pt;', '.stat .v { font-family: Georgia, "Noto Serif SC", serif; font-size: 17pt;'),
 ('.stat .l { font-size: 7.9pt; color: #5b4f42; margin-top: .9mm; line-height: 1.45; }', '.stat .l { font-size: 7.4pt; color: #5b4f42; margin-top: .6mm; line-height: 1.42; }'),
 # figures
 ('figure.fig { margin: 2.8mm 0 2.2mm; }', 'figure.fig { margin: 1.9mm 0 1.5mm; }'),
 ('figure.fig figcaption { font-size: 7.9pt; color: #7f705c; text-align: center; margin-top: 1.5mm; line-height: 1.55; }', 'figure.fig figcaption { font-size: 7.35pt; color: #7f705c; text-align: center; margin-top: 1mm; line-height: 1.5; }'),
 ('.shot-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 3.2mm 3.8mm; margin: 2.8mm 0 1.6mm; }', '.shot-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 2.3mm 3.2mm; margin: 1.9mm 0 1.2mm; }'),
 ('.shot .cap { font-size: 7.6pt; color: #7f705c; margin-top: 1.25mm; line-height: 1.5; }', '.shot .cap { font-size: 7.05pt; color: #7f705c; margin-top: .9mm; line-height: 1.45; }'),
 # code
 ('pre.code { background: #241c16; color: #e9dfce; border-radius: 2.6mm; padding: 2.7mm 3.7mm 2.6mm; font-family: "Cascadia Mono", Consolas, monospace; font-size: 7.25pt; line-height: 1.63; margin: 2.2mm 0 1.2mm;',
  'pre.code { background: #241c16; color: #e9dfce; border-radius: 2.6mm; padding: 2mm 3.2mm 1.9mm; font-family: "Cascadia Mono", Consolas, monospace; font-size: 6.75pt; line-height: 1.48; margin: 1.6mm 0 .8mm;'),
 ('.code-cap { font-size: 7.6pt; color: #7f705c; margin: 0 0 2.2mm; line-height: 1.5; }', '.code-cap { font-size: 7.05pt; color: #7f705c; margin: 0 0 1.6mm; line-height: 1.45; }'),
 ('.small { font-size: 8.5pt; color: #6d5e4d; line-height: 1.7; }', '.small { font-size: 8pt; color: #6d5e4d; line-height: 1.6; }'),
 ('.tiny { font-size: 7.5pt; color: #8a7b68; line-height: 1.6; }', '.tiny { font-size: 7.05pt; color: #8a7b68; line-height: 1.5; }'),
 # toc
 ('.toc-head { display: flex; align-items: flex-end; justify-content: space-between; border-bottom: .7mm solid #2b211a; padding-bottom: 3.2mm; margin-bottom: 3.6mm; }',
  '.toc-head { display: flex; align-items: flex-end; justify-content: space-between; border-bottom: .7mm solid #2b211a; padding-bottom: 2.4mm; margin-bottom: 2.4mm; }'),
 ('.toc-head h2 { font-family: "Noto Serif SC", serif; font-size: 27pt;', '.toc-head h2 { font-family: "Noto Serif SC", serif; font-size: 24pt;'),
 ('.toc-list { margin-top: 1mm; }', '.toc-list { margin-top: 0; column-count: 2; column-gap: 8mm; column-fill: balance; }'),
 ('.toc-ch { display: flex; align-items: baseline; gap: 2.2mm; margin-top: 3.4mm; padding-bottom: 1.1mm; border-bottom: .28mm solid #d9cdb9; }',
  '.toc-ch { display: flex; align-items: baseline; gap: 1.6mm; margin-top: 2.1mm; padding-bottom: .55mm; border-bottom: .25mm solid #d9cdb9; break-inside: avoid; }'),
 ('.toc-ch .no { font-family: Georgia, serif; font-size: 12pt; color: #9b1c2c; font-weight: 700; width: 8mm; }', '.toc-ch .no { font-family: Georgia, serif; font-size: 9.8pt; color: #9b1c2c; font-weight: 700; width: 6mm; }'),
 ('.toc-ch .nm { font-family: "Noto Serif SC", serif; font-size: 12.6pt;', '.toc-ch .nm { font-family: "Noto Serif SC", serif; font-size: 10.7pt;'),
 ('.toc-ch .en { font-family: Georgia, serif; font-size: 6.8pt; letter-spacing: .14em; color: #ab9b86; margin-left: 1.5mm; }', '.toc-ch .en { display: none; }'),
 ('.toc-ch .pg { margin-left: auto; font-family: Georgia, serif; font-size: 9.6pt;', '.toc-ch .pg { margin-left: auto; font-family: Georgia, serif; font-size: 8.6pt;'),
 ('.toc-sub { display: flex; align-items: baseline; gap: 2mm; padding: .9mm 0 .9mm 10.2mm; font-size: 9pt; color: #4a3d2f; }', '.toc-sub { display: flex; align-items: baseline; gap: 1.4mm; padding: .28mm 0 .28mm 6.8mm; font-size: 7.85pt; color: #4a3d2f; line-height: 1.45; break-inside: avoid; }'),
 ('.toc-sub .sn { color: #9b8b77; font-family: Georgia, serif; font-size: 8.1pt; width: 8mm; }', '.toc-sub .sn { color: #9b8b77; font-family: Georgia, serif; font-size: 7.1pt; width: 6.6mm; flex: 0 0 6.6mm; }'),
 ('.toc-sub .dots { flex: 1; border-bottom: .22mm dotted #d3c6b2; margin: 0 2mm; transform: translateY(-.7mm); }', '.toc-sub .dots { flex: 1; border-bottom: .22mm dotted #d3c6b2; margin: 0 1.4mm; transform: translateY(-.6mm); }'),
 ('.toc-sub .pg { font-family: Georgia, serif; font-size: 8.6pt; color: #6d5e4d; }', '.toc-sub .pg { font-family: Georgia, serif; font-size: 7.6pt; color: #6d5e4d; }'),
 ('.toc-foot { margin-top: 4mm; display: grid; grid-template-columns: 1.15fr 1fr; gap: 4.5mm; }', '.toc-foot { margin-top: 2.6mm; display: grid; grid-template-columns: 1.15fr 1fr; gap: 3.5mm; }'),
 ('.toc-box { background: #fffdf8; border: .25mm solid #e5dac8; border-radius: 2.6mm; padding: 2.8mm 3.6mm; }', '.toc-box { background: #fffdf8; border: .25mm solid #e5dac8; border-radius: 2.6mm; padding: 2mm 3mm; }'),
 ('.toc-box h4 { margin: 0 0 1.5mm; font-family: "Noto Serif SC", serif; font-size: 9.6pt; color: #2b211a; letter-spacing: .04em; }', '.toc-box h4 { margin: 0 0 1mm; font-family: "Noto Serif SC", serif; font-size: 8.6pt; color: #2b211a; letter-spacing: .04em; }'),
 ('.toc-box .row { display: flex; justify-content: space-between; gap: 2mm; font-size: 7.7pt; color: #5b4f42; line-height: 1.85; }', '.toc-box .row { display: flex; justify-content: space-between; gap: 2mm; font-size: 7pt; color: #5b4f42; line-height: 1.6; }'),
 # references slightly smaller
 ('ol.refs li { position: relative; padding-left: 9mm; margin-bottom: 2.25mm; font-size: 8.75pt; line-height: 1.7; color: #3e342b; text-align: left; }',
  'ol.refs li { position: relative; padding-left: 8.4mm; margin-bottom: 1.75mm; font-size: 8.25pt; line-height: 1.58; color: #3e342b; text-align: left; }'),
]
miss = 0
for a, b in repl:
    if a not in s:
        miss += 1
        print('MISS:', a[:70])
    s = s.replace(a, b, 1)
print('misses', miss)
io.open(p, 'w', encoding='utf-8', newline='\n').write(s)
print('done', len(s))
