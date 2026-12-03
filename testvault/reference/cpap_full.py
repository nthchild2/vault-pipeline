import struct,json,sys,os,re,glob,datetime as dt,collections,statistics as st
sys.path.insert(0,os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),'pipeline')); import originals   # where this person's originals are
# Each night's summary from the CPAP card's DATALOG, written to cpap/nights2.json for build2.py. The old dashboard's night files are no longer written.
# p50 and p95 are the pressure measured at the mask; d50 and d95 the pressure the machine delivered, which is what its limit applies to.
card=originals.need('cpap','the CPAP card from archive/')   # the CPAP card's folder, or None for someone with no CPAP
out=originals.out('cpap/nights2.json')
if not card: json.dump({},open(out,'w')); print('No CPAP card in sources.json: wrote an empty '+out); sys.exit()   # nothing to read is not an error
root=os.path.join(card,'DATALOG')
def head(p,full=True):
    b=open(p,'rb').read() if full else open(p,'rb').read(8192)
    h=b[:256]; ns=int(h[252:256]); nrec=int(h[236:244]); drec=float(h[244:252]); start=h[168:184].decode()
    def f(o,w,n): return [b[o+i*w:o+(i+1)*w].decode('latin1').strip() for i in range(n)]
    o=256; lab=f(o,16,ns); o+=96*ns; dim=f(o,8,ns); o+=8*ns; pmin=[float(x) for x in f(o,8,ns)]; o+=8*ns; pmax=[float(x) for x in f(o,8,ns)]; o+=8*ns; dmin=[float(x) for x in f(o,8,ns)]; o+=8*ns; dmax=[float(x) for x in f(o,8,ns)]; o+=8*ns; o+=80*ns; spr=[int(x) for x in f(o,8,ns)]; o+=8*ns; o+=32*ns
    return dict(b=b,ns=ns,nrec=nrec,drec=drec,t=dt.datetime.strptime(start,'%d.%m.%y%H.%M.%S'),lab=lab,dim=dim,pmin=pmin,pmax=pmax,dmin=dmin,dmax=dmax,spr=spr,o=o)
def signals(h):
    b=h['b'];o=h['o'];S=collections.defaultdict(list)
    rec=sum(h['spr'])*2
    n=min(h['nrec'],(len(b)-o)//rec) if rec else 0
    for r in range(n):
        for i in range(h['ns']):
            c=h['spr'][i]; v=struct.unpack_from('<%dh'%c,b,o); o+=2*c
            g=(h['pmax'][i]-h['pmin'][i])/(h['dmax'][i]-h['dmin'][i]) if h['dmax'][i]!=h['dmin'][i] else 1
            S[h['lab'][i].split('.')[0]].extend((x-h['dmin'][i])*g+h['pmin'][i] for x in v)
    return S
TAL=re.compile(r'\+(\d+(?:\.\d+)?)(?:\x15(\d+(?:\.\d+)?))?\x14([^\x14\x00]*)\x14')
def events(p):
    h=head(p); txt=h['b'][h['o']:].decode('latin1'); out=[]
    for m in TAL.finditer(txt):
        if m.group(3).strip(): out.append((float(m.group(1)),float(m.group(2) or 0),m.group(3).strip()))
    return h['t'],out
def q(a,pc): 
    a=sorted(a); return a[min(len(a)-1,int(len(a)*pc))] if a else None
nights={}
for day in sorted(os.listdir(root)):
    dp=os.path.join(root,day)
    if not os.path.isdir(dp): continue
    d=f"{day[:4]}-{day[4:6]}-{day[6:]}"
    all_={k:[] for k in('MaskPress','Press','Leak','RespRate','TidVol','MinVent','Snore','FlowLim')}
    sess=[]
    for p in sorted(glob.glob(dp+'/*_PLD.edf')):
        h=head(p); S=signals(h); dur=h['nrec']*h['drec']
        if dur<60: continue
        for k in all_: all_[k]+=S.get(k,[])
        sess.append((h['t'].strftime('%Y-%m-%dT%H:%M'),round(dur/60)))
    mins=sum(x[1] for x in sess)
    if not mins: continue
    ev=collections.Counter()
    for p in sorted(glob.glob(dp+'/*_EVE.edf')):
        for s_,du,n in events(p)[1]:
            if not n.startswith('Recording'): ev[n]+=1
    h_=mins/60
    nights[d]=dict(mins=mins,s=sess,O=ev['Obstructive Apnea'],C=ev['Central Apnea'],H=ev['Hypopnea'],A=ev['Apnea'],R=ev['Arousal'],p50=round(q(all_['MaskPress'],.5),1),p95=round(q(all_['MaskPress'],.95),1),d50=round(q(all_['Press'],.5),1),d95=round(q(all_['Press'],.95),1),l50=round(q(all_['Leak'],.5)*60,1),l95=round(q(all_['Leak'],.95)*60,1),rr=round(q(all_['RespRate'],.5),1),tv=round(q(all_['TidVol'],.5),2),mv=round(q(all_['MinVent'],.5),1),fl=round(q(all_['FlowLim'],.95),2),sn=round(q(all_['Snore'],.95),2))
json.dump(nights,open(out,'w'),separators=(',',':'))
print(len(nights),'nights')
