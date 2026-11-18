import sys,re,json,bisect,os,collections
from datetime import datetime,timedelta
X,A,OUT=sys.argv[1],sys.argv[2],sys.argv[3]
def L(f):
    s=open(f).read(); return json.loads(s[s.index('=')+1:].rstrip(';\n'))
D=L(A+'/data/daily.js'); C=L(A+'/data/cpap.js')
P=lambda s:datetime.fromisoformat(s[:16])
W={}
for n,ss in D['bed'].items():
    for a,b in ss: W.setdefault(n,[P(a),P(b)]); W[n]=[min(W[n][0],P(a)),max(W[n][1],P(b))]
for n,v in C.items():
    for t,m in v['s']:
        a,b=P(t),P(t)+timedelta(minutes=m); W.setdefault(n,[a,b]); W[n]=[min(W[n][0],a),max(W[n][1],b)]
pad=timedelta(minutes=45)
wins=sorted((a-pad,b+pad,n) for n,(a,b) in W.items() if (b-a)<timedelta(hours=20))
starts=[w[0] for w in wins]
def find(t):
    i=bisect.bisect_right(starts,t)-1
    while i>=0 and i>len(wins)-1: i-=1
    for j in (i,i-1):
        if 0<=j<len(wins) and wins[j][0]<=t<=wins[j][1]: return wins[j]
    return None
TY={'HKQuantityTypeIdentifierHeartRate':'hr','HKQuantityTypeIdentifierOxygenSaturation':'ox','HKQuantityTypeIdentifierRespiratoryRate':'rr','HKQuantityTypeIdentifierHeartRateVariabilitySDNN':'hrv','HKQuantityTypeIdentifierAppleSleepingWristTemperature':'wt','HKCategoryTypeIdentifierSleepAnalysis':'st'}
SC={'HKCategoryValueSleepAnalysisAwake':'W','HKCategoryValueSleepAnalysisAsleepREM':'R','HKCategoryValueSleepAnalysisAsleepCore':'C','HKCategoryValueSleepAnalysisAsleepDeep':'D','HKCategoryValueSleepAnalysisAsleepUnspecified':'U'}
rx=re.compile(r'<Record type="(HK[A-Za-z]+)"')
att=re.compile(r'(sourceName|startDate|endDate|value)="([^"]*)"')
out=collections.defaultdict(lambda:collections.defaultdict(list)); cnt=collections.Counter()
for line in open(X,encoding='utf-8'):
    m=rx.search(line)
    if not m or m.group(1) not in TY: continue
    k=TY[m.group(1)]; a=dict(att.findall(line))
    if 'Watch' not in a.get('sourceName','') and not (k=='ox' and a.get('sourceName')=='Blood Oxygen'): continue
    t=datetime.fromisoformat(a['startDate'][:19])
    if k=='wt': t=datetime.fromisoformat(a['endDate'][:19])-timedelta(minutes=30)
    w=find(t)
    if not w: continue
    base=w[0]; o=round((t-base).total_seconds()/60,1)
    if k=='st':
        if a['value'] not in SC: continue
        e=datetime.fromisoformat(a['endDate'][:19]); out[w[2]]['st'].append([o,round((e-t).total_seconds()/60,1),SC[a['value']]])
    else:
        v=float(a['value'])
        if k=='ox' and v<=1.5: v*=100
        out[w[2]][k].append([o,round(v,2 if k=='wt' else 1)])
    cnt[k]+=1
os.makedirs(OUT,exist_ok=True)
for f in os.listdir(OUT): os.remove(os.path.join(OUT,f))
idx={}
for n,v in out.items():
    base=[w for w in wins if w[2]==n][0][0]
    d=dict(d=n,b=base.strftime('%Y-%m-%dT%H:%M'),**{k:sorted(x) for k,x in v.items()})
    open(os.path.join(OUT,n.replace('-','')+'.js'),'w').write('__watch('+json.dumps(d,separators=(',',':'))+');')
    idx[n]={k:len(x) for k,x in v.items()}
json.dump(idx,open(OUT+'/../watch_index.json','w'))
print(cnt,len(out),'nights')
