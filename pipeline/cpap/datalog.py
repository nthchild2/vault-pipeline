import struct,json,sys,os,re,glob,datetime as dt,collections,statistics as st
sys.path.insert(0,os.path.dirname(os.path.dirname(os.path.abspath(__file__)))); import originals   # where this person's originals are
card=originals.need('cpap','the CPAP card from archive/')   # the CPAP card's folder, or None for someone with no CPAP
out,out_detail=originals.out('cpap/nights.json'),originals.out('cpap/detail.json',2)
if not card: json.dump({},open(out,'w')); json.dump({},open(out_detail,'w')); print('No CPAP card in sources.json: wrote an empty '+out); sys.exit()   # nothing to read is not an error
root=os.path.join(card,'DATALOG')
def head(p):
    b=open(p,'rb').read()
    h=b[:256]; ns=int(h[252:256]); nrec=int(h[236:244]); drec=float(h[244:252]); start=h[168:184].decode()
    def f(o,w,n): return [b[o+i*w:o+(i+1)*w].decode('latin1').strip() for i in range(n)]
    o=256; lab=f(o,16,ns); o+=96*ns; dim=f(o,8,ns); o+=8*ns; pmin=[float(x) for x in f(o,8,ns)]; o+=8*ns; pmax=[float(x) for x in f(o,8,ns)]; o+=8*ns; dmin=[float(x) for x in f(o,8,ns)]; o+=8*ns; dmax=[float(x) for x in f(o,8,ns)]; o+=8*ns; o+=80*ns; spr=[int(x) for x in f(o,8,ns)]; o+=8*ns; o+=32*ns
    t=dt.datetime.strptime(start,'%d.%m.%y%H.%M.%S')
    return dict(b=b,ns=ns,nrec=nrec,drec=drec,t=t,lab=lab,dim=dim,pmin=pmin,pmax=pmax,dmin=dmin,dmax=dmax,spr=spr,o=o)
def signals(h):
    b=h['b'];o=h['o'];S=collections.defaultdict(list)
    rec=sum(h['spr'])*2
    n=min(h['nrec'],(len(b)-o)//rec) if rec else 0
    for r in range(n):
        for i in range(h['ns']):
            c=h['spr'][i]; v=struct.unpack_from('<%dh'%c,b,o); o+=2*c
            g=(h['pmax'][i]-h['pmin'][i])/(h['dmax'][i]-h['dmin'][i]) if h['dmax'][i]!=h['dmin'][i] else 1
            S[h['lab'][i]].extend((x-h['dmin'][i])*g+h['pmin'][i] for x in v)
    return S
TAL=re.compile(r'\+(\d+(?:\.\d+)?)(?:\x15(\d+(?:\.\d+)?))?\x14([^\x14\x00]*)\x14')
def events(p):
    h=head(p); txt=h['b'][h['o']:].decode('latin1'); out=[]
    for m in TAL.finditer(txt):
        if m.group(3).strip(): out.append((float(m.group(1)),float(m.group(2) or 0),m.group(3).strip()))
    return h['t'],out
nights={}
detail={}
labs=set(); evnames=collections.Counter()
for day in sorted(os.listdir(root)):
    dp=os.path.join(root,day)
    if not os.path.isdir(dp): continue
    N=dict(d=f"{day[:4]}-{day[4:6]}-{day[6:]}",sess=[],ev=collections.Counter())
    P=[];L=[];R=[];T=[];M=[];FL=[];SN=[]
    det=[]
    for p in sorted(glob.glob(dp+'/*_PLD.edf')):
        h=head(p); S=signals(h)
        if not labs: labs.update(h['lab']); print(list(zip(h['lab'],h['dim'],h['spr'])),h['drec'])
        key=[k for k in S if k.startswith('MaskPress')]; 
        dur=h['nrec']*h['drec']
        if dur<60: continue
        pk=lambda name:next((S[k] for k in S if k.startswith(name)),[])
        press=pk('MaskPress');leak=pk('Leak');rr=pk('RespRate');tv=pk('TidVol');mv=pk('MinVent');fl=pk('FlowLim');sn=pk('Snore');tgt=pk('Press')
        P+=press;L+=leak;R+=rr;T+=tv;M+=mv;FL+=fl;SN+=sn
        step=max(1,int(300/ (h['drec']/h['spr'][0])))  # 5-min bins
        def bins(a,f=st.median):
            return [round(f(a[i:i+step]),2) for i in range(0,len(a),step) if a[i:i+step]]
        det.append(dict(t=h['t'].isoformat(timespec='minutes'),dur=round(dur/60),p=bins(press),l=[round(x*60,1) for x in bins(leak)],r=bins(rr),fl=bins(fl,max) if fl else []))
        N['sess'].append((h['t'].isoformat(timespec='minutes'),round(dur/60)))
    evs=[]
    for p in sorted(glob.glob(dp+'/*_EVE.edf')):
        t0,es=events(p)
        for s,d,n in es:
            evnames[n]+=1
            if n.startswith('Recording'): continue
            N['ev'][n]+=1
            evs.append([ (t0+dt.timedelta(seconds=s)).strftime('%Y-%m-%dT%H:%M:%S'),round(d),n])
    mins=sum(x[1] for x in N['sess'])
    if mins==0: continue
    q=lambda a,pc: round(sorted(a)[int(len(a)*pc)],2) if a else None
    N.update(mins=mins,p50=q(P,.5),p95=q(P,.95),leak50=round((q(L,.5) or 0)*60,1),leak95=round((q(L,.95) or 0)*60,1),rr=q(R,.5),tv=q(T,.5),mv=q(M,.5),fl95=q(FL,.95),sn95=q(SN,.95))
    N['ev']=dict(N['ev'])
    nights[N['d']]=N; detail[N['d']]=dict(s=det,e=evs)
print(evnames.most_common())
json.dump(nights,open(out,'w')); json.dump(detail,open(out_detail,'w'))
print(len(nights),min(nights),max(nights),os.path.getsize(out_detail))
