"""Public Tencent KPL box scores, frozen at 2027-01-01. No videos are requested."""
import time, http.client, json, urllib.parse, sys
from pathlib import Path
from urllib.error import HTTPError
import urllib.request as req
from concurrent.futures import ThreadPoolExecutor,as_completed
from threading import Lock, Event
R=Path(__file__).resolve().parent
src=R/'sources'
api='https://prod.comp.smoba.qq.com/leaguesite/'
keys=['20260005','20260003','20260001','20260004','20250003']
guard=Lock()
stop=Event()
last=[0.0]
def fetch(endpoint,file,bid=None):
    p=src/file
    if p.is_file():
        return json.loads(p.read_bytes())
    url=api+endpoint
    q=req.Request(url, headers={'User-Agent':'KPL-Lane-Article/1.1 (public match boxscores)','Accept':'application/json'})
    for i in range(4):
        if stop.is_set():raise RuntimeError('Stop requested')
        with guard:
            if stop.is_set():raise RuntimeError('Stop requested')
            time.sleep(max(0,last[0]+0.26-time.monotonic()))
            last[0]=time.monotonic()
        try:
            with req.urlopen(q,timeout=16) as resp: data=resp.read()
            obj=json.loads(data)
            if obj.get('code')!=200 or (bid and obj['data']['battle_id']!=bid):raise ValueError('unexpected match id or status')
            p.write_bytes(data)
            return obj
        except HTTPError as e:
            if e.code in [401,403,429]:
                stop.set();raise
            if i==3:raise
        except Exception as e:
            if i==3:raise
        time.sleep(2**(i+1))
def scheduled(k):
    return [m for m in fetch('matches/open?league_id='+k,k+'.json')['results'] if m['status']==2 and m['start_time'][:10]<='2027-01-01']
def main():
    src.mkdir(exist_ok=True)
    for k in keys:
        s=scheduled(k)
        bs=[row['battle_id'] for m in s for row in (m['match_battle_video_list'] or []) if row.get('battle_id')]
        print(k,len(s),len(bs),flush=True)
        assert len(bs)==len(set(bs))
        fails=[]
        with ThreadPoolExecutor(max_workers=3) as pool:
            jobs={pool.submit(fetch,'battle/open?battle_id='+bid,bid+'.json',bid):bid for bid in bs}
            for n,j in enumerate(as_completed(jobs),1):
                try:j.result()
                except Exception as e:
                    print(jobs[j],repr(e),flush=True)
                    fails.append(jobs[j])
                    if len(fails)>4 or stop.is_set():
                        stop.set();raise
                if n%150==0:print(k,n,flush=True)
        print('finished',k,'unavailable',fails,flush=True)
if __name__=='__main__':main()
