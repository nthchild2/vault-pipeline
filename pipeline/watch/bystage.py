import json,os,sys,collections
from datetime import datetime,timedelta
A=sys.argv[1]
def L(f):
    s=open(f).read(); return json.loads(s[s.index('(')+1:s.rindex(')')])
P=lambda s:datetime.fromisoformat(s[:19])
ev=collections.Counter(); mins=collections.Counter(); nn=0
for f in sorted(os.listdir(A+'/cpap')):
    if not os.path.exists(A+'/watch/'+f): continue
    N=L(A+'/cpap/'+f); W=L(A+'/watch/'+f)
    if not W.get('st'): continue
    b=P(W['b']); st=sorted((b+timedelta(minutes=o),b+timedelta(minutes=o+l),c) for o,l,c in W['st'])
    def at(t):
        for a,e,c in st:
            if a<=t<e: return c
        return None
    nn+=1
    for s in N['s']:
        t0=P(s['t'])
        for m in range(s['m']): mins[at(t0+timedelta(minutes=m,seconds=30))]+=1
    for e in N['e']:
        k={'A':'O'}.get(e[2],e[2]); ev[(k,at(P(e[0])))]+=1
rows=[]
for k,nm in [('W','Awake'),('R','REM'),('C','Core (light)'),('D','Deep'),('U','Asleep, stage unknown'),(None,'No watch sleep recorded')]:
    h=mins[k]/60; rows.append([nm,round(h),*[round(ev[(t,k)]/h,2) if h else None for t in 'COH'],ev[('C',k)]])
json.dump(dict(nights=nn,rows=rows),open(sys.argv[2],'w')); print(rows)
