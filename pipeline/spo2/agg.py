import sys,json,statistics as st,collections
R=json.load(open(sys.argv[1]))['rows']; raw=json.load(open(sys.argv[2]))
def q(v,p):
    v=sorted(v); k=(len(v)-1)*p; f=int(k); return v[f]+(v[min(f+1,len(v)-1)]-v[f])*(k-f)
def summ(g):
    v=[r[1] for r in g]; return dict(n=len(v),med=st.median(v),mean=round(st.mean(v),1),lt90=round(100*sum(x<90 for x in v)/len(v),1),lt88=round(100*sum(x<88 for x in v)/len(v),1))
sl=[r for r in R if r[2]=='sleep']; aw=[r for r in R if r[2]=='awake']
M=collections.defaultdict(lambda:[[],[]])
for r in R: M[r[0][:7]][0 if r[2]=='sleep' else 1].append(r[1])
monthly=[[k,st.median(a) if a else None,round(q(a,.1),1) if len(a)>=10 else None,round(q(a,.9),1) if len(a)>=10 else None,st.median(b) if b else None,round(100*sum(x<90 for x in a)/len(a),1) if a else None,len(a),len(b)] for k,(a,b) in sorted(M.items())]
hist=[]
for v in range(85,101):
    hist.append([v,round(100*sum(int(r[1])==v for r in sl)/len(sl),2),round(100*sum(int(r[1])==v for r in aw)/len(aw),2)])
groups=[['Asleep, on the mask',summ([r for r in sl if r[4]=='mask'])],['Asleep, mask off, on nights you used it',summ([r for r in sl if r[4]=='offmask'])],['Asleep, nights without the mask',summ([r for r in sl if r[4]=='nomask'])],['Asleep, before CPAP (Jun–Oct 2024)',summ([r for r in sl if r[3]<'2024-10-21'])],['Awake',summ(aw)]]
low=sorted([r for r in sl if r[1]<88],key=lambda r:r[1])[:8]
nights=collections.defaultdict(list)
for r in sl: nights[r[3]].append(r[1])
out=dict(n=len(R),nSleep=len(sl),nAwake=len(aw),first=raw[0][0][:10],last=raw[-1][0][:10],asleep=summ(sl),awake=summ(aw),monthly=monthly,hist=hist,groups=groups,low=[[r[0],r[1]] for r in low],perNight=round(st.median(len(v) for v in nights.values())),nights=len(nights),spot=sum(1 for x in raw if x is not None)-0)
json.dump(out,open(sys.argv[3],'w')); print(out['asleep'],out['awake'],out['perNight'],out['nights'],out['low'][:3])
