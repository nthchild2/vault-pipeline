import struct,json,sys,os,re,glob,datetime as dt,collections,statistics as st
root=os.path.expanduser('~/Desktop/laboratorios/cpap/DATALOG')
OUT=os.path.expanduser('~/Desktop/laboratorios/health-dashboard-assets/cpap')
os.makedirs(OUT,exist_ok=True)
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
CODE={'Obstructive Apnea':'O','Central Apnea':'C','Hypopnea':'H','Apnea':'A','Arousal':'R'}
nights={}
bytes_total=0
for day in sorted(os.listdir(root)):
    dp=os.path.join(root,day)
    if not os.path.isdir(dp): continue
    d=f"{day[:4]}-{day[4:6]}-{day[6:]}"
    all_={k:[] for k in('MaskPress','Press','Leak','RespRate','TidVol','MinVent','Snore','FlowLim')}
    sess=[];det=[]
    for p in sorted(glob.glob(dp+'/*_PLD.edf')):
        h=head(p); S=signals(h); dur=h['nrec']*h['drec']
        if dur<60: continue
        for k in all_: all_[k]+=S.get(k,[])
        mn=lambda a,f,sc,rnd=0:[round(f(a[i:i+30])*sc,rnd) if rnd else int(round(f(a[i:i+30])*sc)) for i in range(0,len(a),30)]
        det.append(dict(t=h['t'].strftime('%Y-%m-%dT%H:%M'),m=round(dur/60),p=mn(S['MaskPress'],st.median,10),l=mn(S['Leak'],st.median,60),r=mn(S['RespRate'],st.median,10),v=mn(S['TidVol'],st.median,100),mv=mn(S['MinVent'],st.median,10),sn=mn(S['Snore'],max,100),fl=mn(S['FlowLim'],max,100)))
        sess.append((h['t'].strftime('%Y-%m-%dT%H:%M'),round(dur/60)))
    mins=sum(x[1] for x in sess)
    if not mins: continue
    brp=[]
    for p in sorted(glob.glob(dp+'/*_BRP.edf')):
        h=head(p,False)
        brp.append((p,h['t'],h['nrec'],h['drec'],h['spr'],h['o'],h['lab'],h['pmin'],h['pmax'],h['dmin'],h['dmax']))
    ev=collections.Counter();E=[]
    for p in sorted(glob.glob(dp+'/*_EVE.edf')):
        t0,es=events(p)
        for s,du,n in es:
            if n.startswith('Recording'): continue
            c=CODE.get(n,n[:1]); ev[n]+=1
            t=t0+dt.timedelta(seconds=s)
            flow=[]
            for (bp,bt,nr,dr,spr,o,lab,a,b_,c1,d1) in brp:
                if bt<=t<=bt+dt.timedelta(seconds=nr*dr):
                    w0=max(0,(t-bt).total_seconds()-25); w1=min(nr*dr,(t-bt).total_seconds()+max(du,10)+20)
                    i=lab.index(next(x for x in lab if x.startswith('Flow')))
                    per=spr[i]/dr
                    rs=sum(spr)*2
                    with open(bp,'rb') as fh:
                        vals=[]
                        rec0=int(w0//dr);rec1=int(w1//dr)
                        off_i=sum(spr[:i])*2
                        for r in range(rec0,min(rec1+1,nr)):
                            fh.seek(o+r*rs+off_i); raw=fh.read(spr[i]*2)
                            if len(raw)<spr[i]*2: break
                            vals+=struct.unpack('<%dh'%spr[i],raw)
                    start=int((w0-rec0*dr)*per); end=start+int((w1-w0)*per); vals=vals[start:end]
                    g=(b_[i]-a[i])/(d1[i]-c1[i]) if d1[i]!=c1[i] else 1
                    stp=max(1,int(per/5))
                    flow=[int(round(((sum(vals[k:k+stp])/len(vals[k:k+stp]))-c1[i])*g+a[i])*50) if False else int(round((((sum(vals[k:k+stp])/len(vals[k:k+stp]))-c1[i])*g+a[i])*50)) for k in range(0,len(vals),stp)]
                    pre=round((t-bt).total_seconds()-w0,1)
                    break
            E.append([t.strftime('%Y-%m-%dT%H:%M:%S'),round(du),c]+([pre,flow] if flow else []))
    js='__night('+json.dumps(dict(d=d,s=det,e=E),separators=(',',':'))+');'
    open(f'{OUT}/{day}.js','w').write(js); bytes_total+=len(js)
    h_=mins/60
    nights[d]=dict(mins=mins,s=sess,O=ev['Obstructive Apnea'],C=ev['Central Apnea'],H=ev['Hypopnea'],A=ev['Apnea'],R=ev['Arousal'],p50=round(q(all_['MaskPress'],.5),1),p95=round(q(all_['MaskPress'],.95),1),l50=round(q(all_['Leak'],.5)*60,1),l95=round(q(all_['Leak'],.95)*60,1),rr=round(q(all_['RespRate'],.5),1),tv=round(q(all_['TidVol'],.5),2),mv=round(q(all_['MinVent'],.5),1),fl=round(q(all_['FlowLim'],.95),2),sn=round(q(all_['Snore'],.95),2))
json.dump(nights,open(sys.argv[1],'w'),separators=(',',':'))
print(len(nights),'nights',round(bytes_total/1e6,1),'MB')
