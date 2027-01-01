"""《折光搭档》配置校验与另存。Python 3.9+，无需安装依赖。
把本文件和maps.json、map_tools.py、index.html 放在同一目录。
python verify.py 只检查，python verify.py --build 生成独立网页。
"""
import json
from pathlib import Path
import runpy
from datetime import datetime
import argparse
ROOT=Path(__file__).resolve().parent
beams=runpy.run_path(str(ROOT/'map_tools.py'))['single_beams']

def check(data):
    def req(ok,why):
        if not ok:
            raise ValueError(why)
    req(type(data) is dict and set(data)=={'maps','hint','splitBase'},'请保留 maps、hint 和 splitBase 三个字段。')
    base=data['splitBase']
    req(type(base) is int and base in (1,2),'splitBase 只能为 1 或 2。')
    hints=data['hint']
    req(type(hints) is dict and set(hints)=={'free','active','full'},'hint 需要 free、active、full 三种提示。')
    for key,v in hints.items():
        req(type(v) is str and v.strip() and len(v)<=55,key+' 的提示应为 1 至 55 个字符。')
        req(v.count('{port}')==int(key=='active'), '只有 active 提示应包含一次 {port}。')
    req(type(data['maps']) is list and len(data['maps'])==5,'请提供五张地图。')
    names=set()
    for j,m in enumerate(data['maps'],1):
        tag=f'第 {j} 关'
        req(type(m) is dict and set(m)=={'name','row','stars','walls'},tag+' 应包含 name、row、stars 和 walls。')
        name=m['name']
        req(type(name) is str and name.strip() and len(name)<=12 and name not in names,tag+' 名称须非空、不重复，最多 12 个字符。')
        names.add(name)
        req(type(m['row']) is int and 0<=m['row']<5,tag+' 光源行应为 0 至 4。')
        for key in ('stars','walls'):
            a=m[key]
            req(type(a) is list and all(type(i) is int and 0<=i<35 for i in a),tag+' '+key+' 需要 0 至 34 范围内的格号。')
            req(len(a)==len(set(a)),tag+' '+key+' 存在重复格号。')
        req(not set(m['stars']).intersection(m['walls']),tag+' 晶体和障碍不能重叠。')
        if j==1:
            req(not {2,16}.intersection(m['stars']+m['walls']),tag+' 预设反射镜的 2、16 号格必须留空。')
        routes=beams(m)
        points=[max((s for p,s,n in routes if p==k and n<=3), default=0) for k in 'ABC']
        req(all(points),tag+' 不能在保留一格防守电量的前提下分别到达 A、B、C 三口。')
        print(f"{tag}  {name}  A {points[0]}  B {points[1]}  C {points[2]}")
    print('五关通过。以上为仅用反射镜且保留至少一格电时，各出口分别可得的最高分，未计对方封锁。')

def main():
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument('--build',action='store_true',help='校验后将配置写入新网页，保留原始演示版')
    opts=cli.parse_args()
    cfg=json.loads((ROOT/'maps.json').read_text(encoding='utf-8-sig'))
    check(cfg)
    src=(ROOT/'index.html').read_text(encoding='utf-8')
    left='/*CONFIG_START*/'
    right='/*CONFIG_END*/'
    if src.count(left)!=1 or src.count(right)!=1:
        raise ValueError('请使用随附的提示对照版网页。')
    head,raw=src.split(left,1)
    raw,tail=raw.split(right,1)
    print('JSON 与网页内置配置'+('一致。' if cfg==json.loads(raw) else '存在差异，可用 --build 生成新网页。'))
    if opts.build:
        block=json.dumps(cfg,ensure_ascii=True,separators=(',',':')).replace('<',r'\u003c').replace('/',r'\/')
        page=head+left+block+right+tail
        dest=ROOT/('折光搭档-配置试验-'+datetime.now().strftime('%Y%m%d-%H%M%S-%f')+'.html')
        with dest.open('x',encoding='utf-8') as out:
            out.write(page)
        print('已另存',dest.name)
if __name__=='__main__':
    main()
