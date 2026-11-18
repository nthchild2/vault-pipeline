import sys,json,bisect,statistics as st,collections
from datetime import datetime,timedelta
A=sys.argv[1]; R=json.load(open(sys.argv[2]))
def L(f):
    s=open(f).read(); return json.loads(s[s.index('=')+1:].rstrip(';\n'))
D=L(A+'/daily.js'); C=L(A+'/cpap.js')
P=lambda s:datetime.fromisoformat(s[:16])
seg=[]  # (start,end,night,kind)
for n,ss in D['bed'].items():
    for a,b in ss: seg.append((P(a),P(b),n))
seg.sort(); starts=[x[0] for x in seg]
mask=collections.defaultdict(list)
for n,v in C.items():
    for t,m in v['s']: mask[n].append((P(t),P(t)+timedelta(minutes=m)))
rows=[]
for t,tz,v in R:
    T=datetime.fromisoformat(t); i=bisect.bisect_right(starts,T)-1
    if i>=0 and seg[i][0]<=T<=seg[i][1]:
        n=seg[i][2]; on=any(a<=T<=b for a,b in mask.get(n,[]))
        rows.append((T,v,'sleep',n,'mask' if on else ('offmask' if n in C else 'nomask')))
    else: rows.append((T,v,'awake',None,None))
sl=[r for r in rows if r[2]=='sleep']; aw=[r for r in rows if r[2]=='awake']
def summ(g): 
    v=[r[1] for r in g]; return dict(n=len(v),med=st.median(v) if v else None,lt90=round(100*sum(x<90 for x in v)/len(v),1) if v else None,lt88=round(100*sum(x<88 for x in v)/len(v),1) if v else None,mean=round(st.mean(v),1) if v else None)
print('asleep',summ(sl)); print('awake',summ(aw))
for k in ['mask','offmask','nomask']: print(k,summ([r for r in sl if r[4]==k]))
# Nights since CPAP started
cs=min(C); print('cpap start',cs)
post=[r for r in sl if r[3]>=cs]; pre=[r for r in sl if r[3]<cs]
print('pre-CPAP asleep',summ(pre)); print('post',summ(post))
# central nights
hc={d for d,n in C.items() if n['mins']>=120 and n['C']/(n['mins']/60)>=5}
print('high-central nights asleep',summ([r for r in sl if r[3] in hc])); print('other cpap nights',summ([r for r in sl if r[3] in C and r[3] not in hc]))
# monthly
M=collections.defaultdict(lambda:[[],[]])
for r in rows: M[r[0].strftime('%Y-%m')][0 if r[2]=='sleep' else 1].append(r[1])
print('month asleepN asleepMed lt90% awakeN awakeMed')
for k in sorted(M): a,b=M[k]; print(k,len(a),st.median(a) if a else '-',round(100*sum(x<90 for x in a)/len(a)) if a else '-',len(b),st.median(b) if b else '-')
# hour of night
H=collections.defaultdict(list)
for r in sl: H[r[0].hour].append(r[1])
print({h:(len(v),st.median(v)) for h,v in sorted(H.items())})
# distribution
print(collections.Counter(int(r[1]) for r in sl).most_common(15)); print('awake',collections.Counter(int(r[1]) for r in aw).most_common(10))
nights=collections.defaultdict(list)
for r in sl: nights[r[3]].append(r[1])
nn={n:v for n,v in nights.items() if len(v)>=3}; print('nights>=3 readings',len(nn),'readings/night median',st.median(len(v) for v in nights.values()))
json.dump(dict(rows=[(r[0].isoformat(timespec='minutes'),r[1],r[2],r[3],r[4]) for r in rows]),open(sys.argv[3],'w'))
