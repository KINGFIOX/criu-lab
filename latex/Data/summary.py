import json,statistics as st
from pathlib import Path
files=sorted(Path(__file__).parent.glob('pair*-*.log'))
rows=[]
boots={}
for f in files:
    lines=f.read_text().splitlines()
    d=json.loads(next(l for l in lines if l.startswith('{')))
    i,j=d['rep'],d['disable']
    assert boots.setdefault(i,lines[0].split()[0])==lines[0].split()[0]
    assert d['a']['verdict']==d['b']['verdict']=='PASS'
    w,h,t,b=d['rows'][-1]
    total=sum(r[3] for r in d['rows'])
    rows.append([i,j,d['huge'],w,h,100*h/(h+w),t/1000,total/2**20,b/2**20,d['size']/2**20,d['ms'],100*(1-d['size']/total)])
assert len(set(boots.values()))==5 and len(set(tuple(r[:2]) for r in rows))==len(rows)==10
for r in rows:print(*(round(v,3) for v in r))
for j in (0,1):
    for v in list(zip(*(r for r in rows if r[1]==j)))[2:]:print(*(round(f(v),3) for f in (min,st.median,max)))
print('paired difference',*[st.median([b[c]-a[c] for a,b in zip(rows[::2],rows[1::2])]) for c in (3,6,10)])
