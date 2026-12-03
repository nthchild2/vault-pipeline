import struct,json,sys,os,datetime as dt,collections
sys.path.insert(0,os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),'pipeline')); import originals   # where this person's originals are
card=originals.need('cpap','the CPAP card from archive/')   # the CPAP card's folder, or None for someone with no CPAP
out=originals.out('cpap/str.json')
if not card: json.dump([],open(out,'w')); print('No CPAP card in sources.json: wrote an empty '+out); sys.exit()   # nothing to read is not an error
p=os.path.join(card,'STR.edf')
b=open(p,'rb').read()
hdr=b[:256]; ns=int(hdr[252:256]); nrec=int(hdr[236:244]); drec=float(hdr[244:252])
start=hdr[168:184].decode(); 
print('start',start,'nrec',nrec,'dur',drec,'ns',ns)
def f(off,w,n): return [b[off+i*w:off+(i+1)*w].decode('latin1').strip() for i in range(n)]
o=256; lab=f(o,16,ns); o+=16*ns; o+=80*ns; dim=f(o,8,ns); o+=8*ns; pmin=[float(x) for x in f(o,8,ns)]; o+=8*ns; pmax=[float(x) for x in f(o,8,ns)]; o+=8*ns; dmin=[float(x) for x in f(o,8,ns)]; o+=8*ns; dmax=[float(x) for x in f(o,8,ns)]; o+=8*ns; o+=80*ns; spr=[int(x) for x in f(o,8,ns)]; o+=8*ns; o+=32*ns
print(list(zip(lab,dim,spr))[:90])
assert o==int(hdr[184:192])
d0=dt.datetime.strptime(start[:8],'%d.%m.%y').date()
days=[]
for r in range(nrec):
    rec={}
    for i in range(ns):
        v=struct.unpack_from('<%dh'%spr[i],b,o); o+=2*spr[i]
        g=(pmax[i]-pmin[i])/(dmax[i]-dmin[i]) if dmax[i]!=dmin[i] else 1
        rec[lab[i]]=[ (x-dmin[i])*g+pmin[i] for x in v]
    rec['_d']=(d0+dt.timedelta(days=r)).isoformat()
    days.append(rec)
json.dump(days,open(out,'w'))
used=[d for d in days if d.get('Duration',[0])[0]>0]
print(len(days),'days',len(used),'used',days[0]['_d'],days[-1]['_d'])
for d in used[-5:]:
    print({k:(round(v[0],2) if isinstance(v,list) else v) for k,v in d.items() if k in('_d','Duration','AHI','HI','AI','OAI','CAI','UAI','Mode','Leak.50','Leak.95','MaskPres.50','MaskPres.95','S.C.Press','S.AS.MinPress','S.AS.MaxPress','RR.50','MV.50','TV.50','RIN','CSR','SpO2.50')})
