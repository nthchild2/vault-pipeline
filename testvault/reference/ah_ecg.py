import glob,os,json,sys,statistics as st
sys.path.insert(0,os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),'pipeline')); import originals   # where this person's originals are
X=originals.Files('apple_health','apple_health_zip')   # the Apple Health export, from its folder or, when that is gone, its archive
out=originals.out('ah/ecg.json')
if not X.here: json.dump([],open(out,'w')); print('No Apple Health export in sources.json: wrote an empty '+out); sys.exit()   # nothing to read is not an error
R=[]
for p in X.names('electrocardiograms/*.csv'):
    m={};v=[]
    for l in X.open(p):
        l=l.strip()
        if ',' in l and not v and not l[0].isdigit() and not l[0]=='-':
            k,x=l.split(',',1); m[k.strip('"')]=x.strip('"')
        else:
            try: v.append(float(l.split(',')[0]))
            except: pass
    if len(v)<5000: continue
    # R-peaks: derivative threshold, 512 Hz
    d=[abs(v[i+1]-v[i-1]) for i in range(1,len(v)-1)]
    th=sorted(d)[int(len(d)*.985)]*0.6
    peaks=[];last=-999
    for i,x in enumerate(d):
        if x>th and i-last>0.27*512: peaks.append(i);last=i
    rr=[(b-a)/512 for a,b in zip(peaks,peaks[1:])]
    hr=round(60/st.median(rr)) if len(rr)>5 else None
    irr=round(st.pstdev(rr)/st.mean(rr),3) if len(rr)>5 else None
    # 10 s strip from the middle at 128 Hz
    s=len(v)//3; strip=[round(sum(v[i:i+4])/4/10) for i in range(s,min(s+5120,len(v)),4)]
    R.append(dict(t=m.get('Recorded Date','')[:16],c=m.get('Classification',''),hr=hr,cv=irr,s=strip))
json.dump(R,open(out,'w'),separators=(',',':'))
import collections
print(len(R),os.path.getsize(out),collections.Counter(r['c'] for r in R))
for c in set(r['c'] for r in R): 
    x=[r['hr'] for r in R if r['c']==c and r['hr']]; print(c,min(x),st.median(x),max(x))
print([(r['t'],r['c'],r['hr'],r['cv']) for r in R[-4:]])
