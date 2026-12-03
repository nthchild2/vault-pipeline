import sys,os,re,json,bisect,collections,statistics as st
from datetime import datetime,timedelta
sys.path.insert(0,os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),'pipeline')); import originals   # where this person's originals are
# The blood oxygen summary that the record's text quotes ({spo2 n}, {spo2 asleep.med} and the rest), written to spo2/agg.json for build2.py.
# Every reading in the Apple Health export is matched to the sleep the watch recorded (the 'bed' stretches in ah/all.json) and to the time on
# the CPAP mask (each night's sessions in cpap/nights2.json), so this runs after ah/all.py and cpap/full.py, on every build.
# It does the work of three one-off scripts (extract.py, analyze.py and the first agg.py) that read the retired dashboard's data files.
X=originals.Files('apple_health','apple_health_zip')   # the Apple Health export, from its folder or, when that is gone, its archive
out=originals.out('spo2/agg.json')
if not X.here: json.dump({},open(out,'w')); print('No Apple Health export in sources.json: wrote an empty '+out); sys.exit()   # nothing to read is not an error
def work(path,made_by):   # a file another script works out; without it every reading would be counted as awake, or as off the mask, by mistake
    p=os.path.join(originals.PIPE,path)
    if not os.path.exists(p): raise SystemExit(f'{p} is not here. Run pipeline/{made_by} first')
    return json.load(open(p,encoding='utf-8'))
BED=work('ah/all.json','ah/all.py').get('bed',{})   # night -> [[asleep from, to], ...] as the watch recorded it
C=work('cpap/nights2.json','cpap/full.py')          # night -> its sessions on the mask; empty for someone with no CPAP
# ---------- every reading in the export, from any source: (start on the export's clock, percent)
rec=re.compile(rb'<Record type="HKQuantityTypeIdentifierOxygenSaturation"([^>]*)'); attr=re.compile(r'(\w+)="([^"]*)"')
raw=[]
with X.open('export.xml',binary=True) as f:
    for line in f:
        if b'OxygenSaturation' not in line: continue
        m=rec.search(line)
        if not m: continue
        a=dict(attr.findall(m.group(1).decode('utf-8','replace')))
        try: v=float(a['value']); t=a['startDate'][:19]; datetime.fromisoformat(t)
        except (KeyError,ValueError): continue
        raw.append((t,round(v*100 if v<=1.5 else v,1)))   # the watch writes 0.95, some sources 95
raw.sort()
# ---------- each reading: asleep or awake, and when asleep, which night and whether the mask was on
P=lambda s:datetime.fromisoformat(s[:16])
seg=sorted((P(a),P(b),n) for n,ss in BED.items() for a,b in ss); starts=[x[0] for x in seg]
mask={n:[(P(t),P(t)+timedelta(minutes=m)) for t,m in v['s']] for n,v in C.items()}
rows=[]   # (time to the minute, percent, asleep, night, 'mask' | 'offmask' (a night the mask was used) | 'nomask' (a night it wasn't))
for t,v in raw:
    T=datetime.fromisoformat(t); i=bisect.bisect_right(starts,T)-1; at=T.isoformat(timespec='minutes')
    if i>=0 and seg[i][0]<=T<=seg[i][1]:
        n=seg[i][2]; rows.append((at,v,True,n,'mask' if any(a<=T<=b for a,b in mask.get(n,[])) else 'offmask' if n in C else 'nomask'))
    else: rows.append((at,v,False,None,None))
sl=[r for r in rows if r[2]]; aw=[r for r in rows if not r[2]]
# ---------- the summary. A group with no readings has None where a number would be, so text that quotes it stops the build by name
def q(v,p):
    v=sorted(v); k=(len(v)-1)*p; f=int(k); return v[f]+(v[min(f+1,len(v)-1)]-v[f])*(k-f)
below=lambda v,x:round(100*sum(y<x for y in v)/len(v),1)
def summ(g):
    v=[r[1] for r in g]
    return dict(n=len(v),med=st.median(v),mean=round(st.mean(v),1),lt90=below(v,90),lt88=below(v,88)) if v else dict(n=0,med=None,mean=None,lt90=None,lt88=None)
M=collections.defaultdict(lambda:[[],[]])
for r in rows: M[r[0][:7]][0 if r[2] else 1].append(r[1])
# a month: asleep median, 10th and 90th percentile, awake median, percent of asleep readings below 90, readings asleep and awake
monthly=[[k,st.median(a) if a else None,round(q(a,.1),1) if len(a)>=10 else None,round(q(a,.9),1) if len(a)>=10 else None,st.median(b) if b else None,below(a,90) if a else None,len(a),len(b)] for k,(a,b) in sorted(M.items())]
share=lambda g,v:round(100*sum(int(r[1])==v for r in g)/len(g),2) if g else None
hist=[[v,share(sl,v),share(aw,v)] for v in range(85,101)]
cpap_from=min(C) if C else None   # the first night on CPAP
before=[r for r in sl if cpap_from and r[3]<cpap_from]
def months(g):   # the months a group's readings span, as 'Jun–Oct 2024'
    a,b=datetime.fromisoformat(g[0][0]),datetime.fromisoformat(g[-1][0])
    return f'{a:%b %Y}' if (a.year,a.month)==(b.year,b.month) else f'{a:%b}–{b:%b %Y}' if a.year==b.year else f'{a:%b %Y}–{b:%b %Y}'
groups=[['Asleep, on the mask',summ([r for r in sl if r[4]=='mask'])],['Asleep, mask off, on nights you used it',summ([r for r in sl if r[4]=='offmask'])],
        ['Asleep, nights without the mask',summ([r for r in sl if r[4]=='nomask'])],[f'Asleep, before CPAP ({months(before)})' if before else 'Asleep, before CPAP',summ(before)],['Awake',summ(aw)]]
groups=[g for g in groups if g[1]['n']]
low=sorted([r for r in sl if r[1]<88],key=lambda r:r[1])[:8]   # the lowest readings asleep
nights=collections.Counter(r[3] for r in sl)
res=dict(n=len(rows),nSleep=len(sl),nAwake=len(aw),first=raw[0][0][:10] if raw else None,last=raw[-1][0][:10] if raw else None,asleep=summ(sl),awake=summ(aw),monthly=monthly,hist=hist,groups=groups,
         low=[[r[0],r[1]] for r in low],perNight=round(st.median(nights.values())) if nights else None,nights=len(nights),spot=len(raw))
json.dump(res,open(out,'w'))
print(res['n'],'readings',res['first'],res['last'],'asleep',res['asleep'],'awake',res['awake'],'a night',res['perNight'],'nights',res['nights'])
