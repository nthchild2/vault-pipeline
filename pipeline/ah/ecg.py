import os,json,sys,zlib,struct,statistics as st
sys.path.insert(0,os.path.dirname(os.path.dirname(os.path.abspath(__file__)))); import originals,vault   # the person's folder, and their vault
# Each ECG's heart rate, regularity and a 10-second strip, written to ah/ecg.json for build2.py, from the recordings the vault holds
# (ecg: the samples as 32-bit numbers). The time is on the home clock, as the export wrote it.
out=originals.out('ah/ecg.json')
con=vault.open()
if not vault.has(con,'ecg'): json.dump([],open(out,'w')); print('No ECGs in the vault: wrote an empty '+out); sys.exit()   # nothing to read is not an error
R=[]
for file,recorded,utc,cls,n,blob in con.execute('SELECT file,recorded,recorded_utc,classification,n_samples,samples FROM ecg ORDER BY file'):
    v=list(struct.unpack('<%df'%n,zlib.decompress(blob)))
    m={'Recorded Date':vault.home_clock(utc) if utc is not None else (recorded or ''),'Classification':cls or ''}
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
