"""Register one finished, read-only experiment result in the Studio list."""
from pathlib import Path
import datetime, json, sys, uuid
from present import build, names, categories

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import studio as studio

def archive(root,comment):
    def read(name): return (root/name).read_text(encoding='utf8')
    stats=json.loads(read('results.json'))
    meta=json.loads(read('manifest.json'))
    build(root,comment)
    rows=[]
    logs=[]
    for arm in meta["order"]:
        r=stats[arm]
        path=f'{arm}/{len(r["submissions"])}/ledger.py'
        last=r['submissions'][-1]
        scores={title:sum(passed for key,passed in last['cases'].items() if key.startswith(cat+'_'))
                for cat,title in categories.items()}
        rows.append(dict(arm=arm,name=names[arm],public=last['public'],hidden=last['hidden'],
           first=r['submissions'][0]['hidden'],seconds=r['seconds'],rounds=len(r['submissions']),calls=r['calls'],
           codex=r['cx'],deepseek=r['ds'],reference=r['ref'],scores=scores,code=read(path)))
        for step in json.loads(read(arm+'/responses.json')):
            label=['规划','实现','复审'][step['role']]
            source={'A':'Codex','B':'DeepSeek'}[step['provider']]
            logs.append([f"{step['seconds']:.2f} 秒",f'{arm} 组 · {label} · {source}'])
    checks='\n'.join(f"{r['arm']} 组 · 公开 {r['public']}/8 · 隐藏 {r['hidden']}/24 · 用时 {r['seconds']} 秒 · Codex {r['codex']} tokens · DeepSeek {r['deepseek']} tokens" for r in rows)
    job_id=uuid.uuid5(uuid.NAMESPACE_URL,root.as_uri()).hex[:12]
    record=dict(id=job_id,origin='对照实验',goal='三组对照实验 · 模拟券商订单对账\n'+(root.parents[1]/'题目.md').read_text(encoding='utf8'),
        root=str(root),paths=['实验看板.html','结果报告.md','results.json','manifest.json'],unit=True,
        route='三组实测',retries=1,budget=2,logs=logs,notes=[],tokens=sum(r['deepseek'] for r in rows),
        codex=sum(r['codex'] for r in rows),cost=sum(r['reference'] for r in rows),session='',round=1,
        files={},diff='',feedback=comment,checks=checks,plan=None,
        created=datetime.datetime.fromisoformat(meta['start']).strftime('%m-%d %H:%M'),
        trial={'rows':rows,'order':meta['order']},state='done')
    with studio.db() as db:
        if db.execute('SELECT 1 FROM jobs WHERE id=?',(job_id,)).fetchone():
            raise ValueError('记录已存在')
        db.execute('INSERT INTO jobs VALUES(?,?,?)',(job_id,datetime.datetime.now().timestamp(),json.dumps(record,ensure_ascii=False)))
    print('record id',job_id)
if __name__=='__main__': archive(Path(sys.argv[1]).resolve(),sys.argv[2])
