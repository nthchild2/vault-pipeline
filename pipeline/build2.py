import json,os,re,sys,glob,math,collections,statistics as st,datetime as dt,unicodedata,hashlib
SP=os.path.dirname(os.path.abspath(__file__))
# the person's folder holds their record and the files worked out from their originals (in its pipeline/ folder); VAULT_HOME names it,
# and without it that is this repository's folder, as for the first vault
ME=os.path.abspath(os.environ.get('VAULT_HOME') or os.path.dirname(SP)); WK=os.path.join(ME,'pipeline'); os.makedirs(WK,exist_ok=True)
# This script writes the record file (core.json) and the list of documents (docs_list.json) that build_db.py loads.
# It used to write a single-file dashboard as well; that was retired on 11 Nov 2026 and is kept in archive/old-dashboard.zip.
# Everything personal is read from the record folder (health-data/record/*.json); this file holds only the method.
REC=os.environ.get('VAULT_RECORD') or os.path.join(ME,'record')
# Nothing here is required. A file of the record that isn't there counts as empty, and so does a source the person doesn't have:
# its part of the record file is then left empty, and text in the record that quotes a number from it stops the build by name.
def rec(name,empty):
    p=os.path.join(REC,name+'.json'); got=json.load(open(p,encoding='utf-8')) if os.path.exists(p) else {}
    return {**empty,**got} if isinstance(empty,dict) else (got or empty)
def work(path,empty):   # a file worked out from the originals by the scripts beside this one
    p=os.path.join(WK,path); return json.load(open(p,encoding='utf-8')) if os.path.exists(p) else empty
div=lambda a,b:a/b if b else None                    # None where there is nothing to divide by
rnd=lambda v,n=None:None if v is None else round(v,n)
PERSON=rec('person',dict(today=dt.date.today().isoformat(),profile={},sleep_study=None,cpap_settings_row=-1))
LABCFG=rec('labs',dict(add_results=[],curated_only=[],homa_glucose={},derived=[]))
RECORD=rec('record',dict(edits=[],reconcile=[],answers_mark_reported=[]))
DOCCFG=rec('documents',dict(exclude=[],invoice_names=[],insurance_names=[],clinical_note_names=[]))
IMGCFG=rec('imaging',dict(studies=[],show=[],single=[],sliced=[]))
# the record as it first stood; record.json's edits are applied on top of it. A new record has none and builds everything from its edits
O=rec('base',dict(analytes=[],single=[],catechol=[],serology=[],followup=[],timeline=[],studies=[],conditions=[],meds=[],confirm=[],sources=dict(included=[],excluded=[],imaging=[])))
ALL={**dict(daily={},bp=[],workouts=[]),**work('ah/all.json',{})}; DAILY=collections.defaultdict(dict,ALL['daily'])
NI=work('cpap/nights2.json',{}); LB={**dict(meta={},res={}),**work('labs/all.json',{})}
STR=work('cpap/str.json',None)
# ---------- labs: curated values win, every other extracted test is added
UNIT={'rbc':'10⁶/µL','plt':'10³/µL','wbc':'10³/µL','neut':'10³/µL','lymph':'10³/µL','mono':'10³/µL','eos':'10³/µL','baso':'10³/µL','pt':'s','ptt':'s','amylase':'U/L','egfr':'mL/min/1.73m²','homa':'','ldlhdl':'','tghdlr':'','athero':'','ag':'','buncr':'','astalt':'','inr':'','tpo':'UI/mL','na':'mmol/L','k':'mmol/L','cl':'mmol/L','uibc':'µg/dL','tibc':'µg/dL'}
cur={a['key']:a for a in O['analytes']}
labs=[]; meta=LB['meta']; res=LB['res']
for x in LABCFG['add_results']:   # values read by hand from a report the extractor missed; the range is the one printed on another date of the same test
    _c=res[x['test']][x['range_from']]; res[x['test']][x['d']]=dict(v=x['v'],raw=x['raw'],unit=x['unit'],lo=_c['lo'],hi=_c['hi'],src=x['src'])
CURATED_ONLY=set(LABCFG['curated_only'])   # tests whose extracted values are left out: only the curated list counts
ORDER=list(meta)
for k in ORDER:
    if k in cur:
        a=dict(cur[k]); a['es']=a.get('es') or meta[k][1]
        # add any dates the extractor found which the curated list lacks
        have={p['d'] for p in a['pts']}
        for d,p in res.get(k,{}).items():
            if d not in have and k not in CURATED_ONLY:
                a['pts'].append(dict(d=d,raw=p['raw'],v=p['v'],lo=p['lo'],hi=p['hi'],src=p['src']))
        a['pts'].sort(key=lambda p:p['d']); labs.append(a); continue
    if k not in res or k in CURATED_ONLY: continue
    pts=[dict(d=d,raw=p['raw'],v=p['v'],lo=p['lo'],hi=p['hi'],src=p['src']) for d,p in sorted(res[k].items())]
    last=pts[-1]
    # forward-fill a missing range from any other date on the same test
    for p in pts:
        if p['lo'] is None and p['hi'] is None:
            for q in reversed(pts):
                if q['lo'] is not None or q['hi'] is not None: p['lo'],p['hi']=q['lo'],q['hi']; p['rangeFrom']=q['d']; break
    u=UNIT.get(k, next((res[k][d]['unit'] for d in sorted(res[k]) if res[k][d].get('unit')),'') or '')
    labs.append(dict(key=k,name=meta[k][0],es=meta[k][1],unit=u,group=meta[k][2],pts=pts))
# verify every value against its source text
miss=[]
def srctext(f):
    for d in('txt','txt2','ocr'):
        p=f'{WK}/{d}/{f}.txt'
        if os.path.exists(p):
            t=open(p,errors='replace').read()
            if len(re.sub(r'--- page \d+ ---|=== .*|\s','',t))>40: return t
    return ''
_cache={}
for a in labs:
    for p in a['pts']:
        t=_cache.setdefault(p['src'],srctext(p['src']))
        if p['raw'] not in t: miss.append((a['key'],p['d'],p['raw'],p['src'][:20]))
print('lab tests',len(labs),'values',sum(len(a['pts']) for a in labs),'unverified',miss[:10])
A={a['key']:{p['d']:p for p in a['pts']} for a in labs}
# ---------- derived labs (calculated, not on the report)
dob=dt.date.fromisoformat(PERSON['profile']['dob']) if PERSON['profile'].get('dob') else None
male=PERSON['profile']['sex'].lower().startswith('m') if PERSON['profile'].get('sex') else None
def age(d): 
    if dob is None: return None
    x=dt.date.fromisoformat(d); return x.year-dob.year-((x.month,x.day)<(dob.month,dob.day))
der=[]
def add(key,name,unit,group,fn,dates,lo=None,hi=None,how=''):
    pts=[]
    for d in dates:
        v=fn(d)
        if v is not None: pts.append(dict(d=d,v=round(v,2),lo=lo,hi=hi,calc=True))
    der.append(dict(key=key,name=name,es='Calculado',unit=unit,group=group,pts=pts,calc=True,how=how))
ds=sorted({d for a in labs for d in A[a['key']]})
g=lambda k,d:A[k][d]['v'] if d in A.get(k,{}) else None
def homa(d):   # a report can print a different glucose beside the insulin than on the chemistry panel; the record says which to use
    i,gl=g('insulin',d),g('glucose',d)
    if d in LABCFG['homa_glucose'] : gl=LABCFG['homa_glucose'][d]
    return i*gl/405 if i and gl else None
def fib(d):
    x,y,z=g('ast',d),g('alt',d),g('plt',d)
    return age(d)*x/(z*math.sqrt(y)) if x and y and z and age(d) is not None else None
def egfr(d):   # CKD-EPI 2021, creatinine only
    s=g('creat',d)
    if not s or age(d) is None or male is None: return None
    k,a=(.9,-.302) if male else (.7,-.241)
    return 142*min(s/k,1)**a*max(s/k,1)**-1.2*.9938**age(d)*(1 if male else 1.012)
FORMULA=dict(homa=homa,tg_hdl=lambda d:(g('tg',d)/g('hdl',d)) if g('tg',d) and g('hdl',d) else None,non_hdl=lambda d:(g('chol',d)-g('hdl',d)) if g('chol',d) and g('hdl',d) else None,fib4=fib,egfr=egfr)
for x in LABCFG['derived']: add(x['key'],x['name'],x['unit'],x['group'],FORMULA[x['formula']],ds,x['lo'],x['hi'],x['how'])
labs+=der
# ---------- profile, followups, timeline and record, updated with the new sources
N=NI
def hours(ns): return sum(N[d]['mins'] for d in ns)/60
nd=sorted(N); tot=hours(nd)
T=lambda k,ns=nd:sum(N[d][k] for d in ns)
ahi=div(T('O')+T('C')+T('H')+T('A'),tot); cai=div(T('C'),tot); oai=div(T('O')+T('A'),tot); hi=div(T('H'),tot)
span=(dt.date.fromisoformat(nd[-1])-dt.date.fromisoformat(nd[0])).days+1 if nd else 0
cov=[(d,N[d]['mins']/60,DAILY['sleep'][d]) for d in nd if d in DAILY['sleep']]
covr=div(sum(c[1] for c in cov),sum(c[2] for c in cov))
slN=[d for d in DAILY['sleep'] if nd[0]<=d<=nd[-1]] if nd else []; noMask=sum(d not in N for d in slN)
covAll=div(sum(N[d]['mins']/60 for d in slN if d in N),sum(DAILY['sleep'][d] for d in slN))
ge4=sum(N[d]['mins']>=240 for d in nd)
S={k:(lambda q:q)(STR[PERSON['cpap_settings_row']][k][0]) for k in('Mode','S.AS.MinPress','S.AS.MaxPress','S.EPR.Level','S.RampTime','S.HumLevel')} if STR else None
# p50 and p95 are the pressure measured at the mask, which reads lower than what the machine delivers whenever it eases off on breathing out;
# d50 is the pressure delivered, the one the machine's limit applies to (cpap/full.py)
dpm=st.median(N[d]['d50'] for d in nd) if nd and all('d50' in N[d] for d in nd) else None
pm=st.median(N[d]['p50'] for d in nd) if nd else None; p95m=st.median(N[d]['p95'] for d in nd) if nd else None; plow=sum(N[d]['p50']<5 for d in nd)/len(nd)*100 if nd else None
def mcai(m):
    x=[d for d in nd if d[:7]==m]; return round(T('C',x)/hours(x),1) if x else None
def mean(k,a,b):
    v=[x for d,x in DAILY[k].items() if a<=d<=b]; return sum(v)/len(v) if v else None
def yr(k,y): return mean(k,f'{y}-01-01',f'{y}-12-31')
B=ALL['bp']; bpn=len(B); bps=div(sum(b[1] for b in B),bpn); bpd=div(sum(b[2] for b in B),bpn)
bp130=sum(b[1]>=130 or b[2]>=80 for b in B); bp140=sum(b[1]>=140 or b[2]>=90 for b in B)
EC=work('ah/ecg.json',[]); ecgC=collections.Counter(e['c'] for e in EC)
wd=collections.Counter(w['t'][:4] for w in ALL['workouts'])
print('facts',dict(ahi=rnd(ahi,2),cai=rnd(cai,2),covr=rnd(covr,3),ge4=ge4,span=span,used=len(nd),S=S,pm=pm,p95m=p95m,plow=rnd(plow),bp=(bpn,rnd(bps,1),rnd(bpd,1),bp130,bp140)))
fu=O['followup']
SPO=work('spo2/agg.json',None)   # the blood oxygen summary that spo2/agg.py works out from the export
# It has to come from the export the daily values came from: a build that reads a new export with ah/all.py and skips spo2/agg.py
# would quote the earlier export's readings, so that stops here
_ox=sorted(DAILY['spo2']); _span=(_ox[0],_ox[-1]) if _ox else (None,None)
if SPO and (SPO['first'],SPO['last'])!=_span:
    raise SystemExit(f"The blood oxygen summary (spo2/agg.json) has readings from {SPO['first']} to {SPO['last']}, but the export that ah/all.py read has them from {_span[0]} to {_span[1]}. Run pipeline/spo2/agg.py, then this again")
def _cai(m):
    g=[N[d] for d in N if d.startswith(m) and N[d]['mins']>=120]; h=sum(n['mins'] for n in g)/60; return sum(n['C'] for n in g)/h if h else 0
hc=sum(1 for d in N if N[d]['mins']>=120 and N[d]['C']/(N[d]['mins']/60)>=5); n2=sum(1 for d in N if N[d]['mins']>=120)
# ---------- the record's own text, with live numbers filled in
# A template is ordinary text with {what args|format} in it, for example {month rhr 2026-01|.0f} or {fact ahi|.1f}.
FACT=dict(ahi=ahi,cai=cai,press_median=dpm,mask_press_median=pm,cov_pct=covAll*100 if covAll is not None else None,nights=len(nd),mask_hours=tot,mask_hours_avg=div(tot,len(nd)),watch_nights=len(slN),no_mask=noMask,
          bp_n=bpn,bp_sys=bps,bp_dia=bpd,bp_130=bp130,bp_140=bp140,central_high_nights=hc,nights_2h=n2,
          workouts=len(ALL['workouts']),routes=len(work('ah/routes.json',[])),ecgs=len(EC))
def _spo2(path):
    v=SPO
    for k in path.split('.'): v=v[k]
    return v
LOOKUP=dict(fact=lambda k:FACT[k],spo2=_spo2,day=lambda k,d:DAILY[k].get(d),mean=lambda k,a,b:mean(k,a,b),
            month=lambda k,m:mean(k,m+'-01',m+'-31'),year=lambda k,y:yr(k,y),
            median=lambda k,a,b:st.median(v for d,v in DAILY[k].items() if a<=d<=b),
            last=lambda k,d:DAILY[k][max(x for x in DAILY[k] if x<=d)],
            cpap_cai_month=_cai,cpap_ahi_night=lambda d:(N[d]['O']+N[d]['C']+N[d]['H']+N[d]['A'])/(N[d]['mins']/60))
_TPL=re.compile(r'\{([a-z_0-9]+)((?: [^{}| ]+)*)(?:\|([^{}]*))?\}')
def fill(x):
    if isinstance(x,str):
        def one(m):
            try: v=LOOKUP[m.group(1)](*m.group(2).split())
            except Exception as e: v=None; why=f'{type(e).__name__}: {e}'
            else: why='there is no data for it'
            if v is None: raise SystemExit(f'The record quotes {m.group(0)}, but {why}. It is in this text: {x[:90]!r}')
            return format(v,m.group(3)) if m.group(3) else str(v)
        return _TPL.sub(one,x)
    if isinstance(x,list): return [fill(v) for v in x]
    if isinstance(x,dict): return {k:fill(v) for k,v in x.items()}
    return x
def section(name):   # 'sources.included' -> O['sources']['included']
    v=O
    for k in name.split('.'): v=v[k]
    return v
def matches(item,m):   # {'title^': 'Severe'} is a prefix match; on a list row, '0' is its first cell
    for k,want in m.items():
        key=k.rstrip('^'); have=item[int(key)] if isinstance(item,list) else item.get(key)
        if not (str(have).startswith(want) if k.endswith('^') else have==want): return False
    return True
def apply(e):
    sec=e['section']
    if 'replace' in e:
        a,_,b=sec.rpartition('.'); (section(a) if a else O)[b]=fill(e['replace']); return
    items=section(sec)
    if 'add' in e: items+=fill(e['add']); return
    if 'insert' in e: items.insert(e['insert'],fill(e['item'])); return
    hit=[x for x in items if matches(x,e['match'])]
    assert hit,('no match',e['section'],e['match'])
    x=hit[0]
    if e.get('remove'): items.remove(x); return
    for k,v in fill(e.get('set',{})).items():
        if isinstance(x,list): x[int(k)]=v
        else: x[k]=v
    for k,v in fill(e.get('append',{})).items(): x[k]+=v
tl=O['timeline']; st_=O['studies']; cond=O['conditions']; conf=O['confirm']; src=O['sources']
for e in RECORD['edits']: apply(e)
order={'priority':0,'follow':1,'track':2}; fu.sort(key=lambda x:order[x['level']])
# what came from the personal database on 12 Nov 2026: its reading is in record/readings/personal-database-2026-11-12.py, which writes imported/record.json
_IMP=dict(source=None,prepared=None,imported=None,items=[],events=[],spans=[],points=[],filled={},add_note={},changed={},now_dated=[],no_longer_unknown=[],studies=[],appointments=[],purchases=[],own_words=[],conflicts=[],corrected=[])
IMPR={**_IMP,**work('imported/record.json',{})}
IMPP={**_IMP,**work('imported/paper.json',{})}   # paper documents photographed and sent: record/readings/paper-photos-2026-11-12.py
tl+=[dict(d=e['d'],cat=e['cat'],title=e['title'],text=e['text'],file=e.get('file'),reported=bool(e.get('reported'))) for I in (IMPR,IMPP) for e in I['events']]
ANS={**dict(events_changed={},changed={},points_renamed={},spans=[],settled={}),**work('imported/answers.json',{})}   # your answers to the open questions; they are applied last
_seen=set()
for x in tl:
    k=f"{x['d']}|{x['title']}"
    if k in ANS['events_changed']: x.update(ANS['events_changed'][k]); x['reported']=True if k.startswith(tuple(RECORD['answers_mark_reported'])) else x.get('reported',False); _seen.add(k)
assert _seen==set(ANS['events_changed']), set(ANS['events_changed'])-_seen
tl.sort(key=lambda x:x['d'])
st_+=IMPR['studies']+IMPP['studies']
reconcile=fill(RECORD['reconcile'])
# ---------- treatments
TX=rec('treatments',dict(spans=[],points=[],undated=[],cols=[],matrix=[],symptoms=[],goals=[],hypotheses=[],discussed=[],wanted=[],unknowns=[]))
# the import: starts that were unknown are filled in, earlier courses and single points are added, and the four undated medicines now have dates.
# A date the record already stated is never replaced here; where the import disagrees with one, both are kept and the pair is listed in IMPR['conflicts'].
_names={s['name'] for s in TX['spans']}
assert all(n in _names for n in list(IMPR['filled'])+list(IMPR['add_note'])) and all(TX['spans'][[s['name'] for s in TX['spans']].index(n)].get('aOpen') for n in IMPR['filled'])
for s in TX['spans']:
    if s['name'] in IMPR['filled']: s.update({k:v for k,v in IMPR['filled'][s['name']].items() if k!='item'})
    if s['name'] in IMPR['add_note']: s['note']+=IMPR['add_note'][s['name']]
TX['spans']+=[{k:v for k,v in s.items() if k!='item'} for I in (IMPR,IMPP) for s in I['spans']]
TX['points']+=[{k:v for k,v in s.items() if k!='item'} for I in (IMPR,IMPP) for s in I['points']]
# what a document sent later settles about a course: its fields replace the ones above (record/readings/paper-photos-2026-11-12.py says which document)
assert all(n in {s['name'] for s in TX['spans']} for n in list(IMPP['changed'])+list(IMPP['add_note']))
for s in TX['spans']:
    if s['name'] in IMPP['add_note']: s['note']+=IMPP['add_note'][s['name']]
    if s['name'] in IMPP['changed']: s.update(IMPP['changed'][s['name']])
assert all(n in {s['name'] for s in TX['spans']} for n in ANS['changed']) and all(n in {s['name'] for s in TX['points']} for n in ANS['points_renamed'])
for s in TX['spans']:
    if s['name'] in ANS['changed']: s.update(ANS['changed'][s['name']])
for s in TX['points']:
    if s['name'] in ANS['points_renamed']: s.update(ANS['points_renamed'][s['name']])
TX['spans']+=ANS['spans']
assert all(any(u['name']==n for u in TX['undated']) for n in IMPR['now_dated'])
TX['undated']=[u for u in TX['undated'] if u['name'] not in IMPR['now_dated']]
TX['unknowns']=[u for u in TX['unknowns'] if u not in IMPR['no_longer_unknown']]
# ---------- correlation matrix on daily data
def rank(v):
    s=sorted(range(len(v)),key=lambda i:v[i]); r=[0]*len(v); i=0
    while i<len(s):
        j=i
        while j+1<len(s) and v[s[j+1]]==v[s[i]]: j+=1
        for q in range(i,j+1): r[s[q]]=(i+j)/2
        i=j+1
    return r
def pear(a,b):
    ma,mb=sum(a)/len(a),sum(b)/len(b); x=sum((p-ma)*(q-mb) for p,q in zip(a,b)); y=math.sqrt(sum((p-ma)**2 for p in a)*sum((q-mb)**2 for q in b)); return x/y if y else 0
sp=lambda a,b:round(pear(rank(a),rank(b)),2)
def detr(s,win=28):
    o={}
    for k in s:
        d0=dt.date.fromisoformat(k); v=[s[x] for x in ((d0+dt.timedelta(days=i)).isoformat() for i in range(-win//2,win//2+1)) if x in s]
        if len(v)>=7: o[k]=s[k]-st.median(v)
    return o
SERS={'rhr':DAILY['rhr'],'hrv':DAILY['hrv'],'hrnight':DAILY['hrnight'],'resp':DAILY['resp'],'wristtemp':DAILY['wristtemp'],'sleep':DAILY['sleep'],'sleepdeep':DAILY['sleepdeep'],'sleeprem':DAILY['sleeprem'],'steps':DAILY['steps'],'exercise':DAILY['exercise'],'daylight':DAILY['daylight'],'weight':DAILY['weight'],'mask':{d:N[d]['mins']/60 for d in nd},'ahi':{d:(N[d]['O']+N[d]['C']+N[d]['H']+N[d]['A'])/(N[d]['mins']/60) for d in nd if N[d]['mins']>=120},'cai':{d:N[d]['C']/(N[d]['mins']/60) for d in nd if N[d]['mins']>=120}}
DET={k:detr(v) for k,v in SERS.items()}
keys=list(SERS); CM=[]
for a in keys:
    row=[]
    for b in keys:
        c=[d for d in DET[a] if d in DET[b]]
        row.append([1,len(c)] if a==b else ([sp([DET[a][d] for d in c],[DET[b][d] for d in c]),len(c)] if len(c)>=60 else None))
    CM.append(row)
# ---------- docs
rows=work('docs_unique.json',[])
starts=lambda names:re.compile('^('+'|'.join(names)+')' if names else r'(?!)',re.I)   # no names: matches nothing
EXC=starts(DOCCFG['exclude']); INVOICE=re.compile(starts(DOCCFG['invoice_names']).pattern); INSURANCE=re.compile(starts(DOCCFG['insurance_names']).pattern)
stud={s['file']:s for s in st_ if s.get('file')}; srcD={}   # a study or an event with no document is fine
for a in labs:
    for p in a['pts']:
        if p.get('src'): srcD.setdefault(p['src'],p['d'])
tlF={t['file']:t for t in tl if t.get('file')}
def text(f):
    for d in('txt','txt2','ocr'):
        p=f'{WK}/{d}/{f}.txt'
        if os.path.exists(p):
            t=open(p,errors='replace').read()
            if len(re.sub(r'--- page \d+ ---|=== .*|\s','',t))>40: return t
    return ''
docs=[]; excl=0
def classify(f,t):
    n=unicodedata.normalize('NFC',f)
    if INVOICE.match(n) or 'Comprobante Fiscal' in t[:400] or 'Folio Fiscal' in t[:300] or 'Tipo: I-Ingreso' in t[:200]: return 'Invoice'
    if INSURANCE.match(n): return 'Insurance form'
    if DOCCFG['clinical_note_names'] and n.startswith(tuple(DOCCFG['clinical_note_names'])): return 'Clinical note'
    if n in srcD or 'Análisis Clínicos' in t or re.search(r'Nº Cliente',t[:80]): return 'Lab report'
    return 'Report'
for f,cnt,pg,ch,first in rows:
    n=unicodedata.normalize('NFC',f)
    if EXC.match(n): excl+=1; continue
    t=text(f); k=classify(f,t)
    d=srcD.get(f) or (stud[f]['d'] if f in stud else None) or (tlF[f]['d'] if f in tlF else None)
    if not d:
        m=re.search(r'(20\d\d)-(\d\d)-(\d\d)',n) or re.search(r'(20\d\d)-(\d\d)-(\d\d)',t[:900])
        if m: d='-'.join(m.groups())
        else:
            ms=[x for x in re.findall(r'(\d{2})/(\d{2})/(20\d{2})',t)]
            if ms: d=f'{ms[0][2]}-{ms[0][1]}-{ms[0][0]}'
    title=(stud[f]['type']+': '+stud[f]['name']) if f in stud else (tlF[f]['title'] if f in tlF else {'Lab report':'Lab report','Invoice':'Invoice','Insurance form':'Insurance form','Clinical note':'Clinical note','Report':'Report'}[k])
    body=''
    if k in('Lab report','Report','Clinical note'):
        body='\n'.join(l for l in t.splitlines() if l.strip() and not re.search(r'(?i)cliente|folio|fecha de nacimiento|r\.?f\.?c|tel[eé]fono|correo|--- page|c[eé]dula|^\d{6,}$',l))
    docs.append(dict(f=f,k=k,d=d,t=title,p=pg,dup=cnt-1,x=re.sub(r'\s+',' ',body)[:9000]))
for x in [y for f in ('docs.json','docs_paper.json') for y in work('imported/'+f,[])]:   # the imported and photographed documents: kind, date and title were set by hand, and 'w' says why a text is withheld
    docs.append(dict(f=x['f'],k=x['k'],d=x['d'],t=x['t'],p=x['p'],dup=0,x='',**({'w':x['w']} if x.get('w') else {})))
docs.sort(key=lambda x:x['d'] or '0',reverse=True)
# what was read from each document, so the dashboard can show it without the original PDF
_N=lambda x:unicodedata.normalize('NFC',x)
EXD,ALIAS={},{}
for _p in sorted(glob.glob(WK+'/extract/docs/*.json')):
    for _e in json.load(open(_p,encoding='utf-8')):
        EXD[_N(_e['file'])]=_e
        for _c in _e.get('copies',[]): ALIAS[_N(_c)]=_N(_e['file'])
for _c,_o in work('labs/report_copies.json',{}).get('copies',{}).items(): ALIAS[_N(_c)]=_N(_o)
RES=collections.defaultdict(list)
def _flag(v,lo,hi): return 'high' if v is not None and hi is not None and v>hi else 'low' if v is not None and lo is not None and v<lo else ''
for _a in labs:
    for _q in _a['pts']:
        if _q.get('src') and not _a.get('calc') and not _q.get('calc'): RES[_N(_q['src'])].append([_a['name'],_q['v'],_a.get('unit') or '',_flag(_q['v'],_q.get('lo'),_q.get('hi'))])
for _q in work('labs/qualitative.json',[]):
    RES[_N(_q['file'])].append([_q['test'].capitalize(),_q.get('value_text') if _q.get('value_text') else _q.get('value_num'),_q.get('unit') or '',_q.get('flag') or ''])
    for _c in _q.get('copies') or []: ALIAS.setdefault(_N(_c),_N(_q['file']))
for _q in work('labs/manual_results.json',{}).get('results',[]):
    if _q.get('file'): RES[_N(_q['file'])].append([_q['test'],_q.get('value_text') or _q.get('value_num'),_q.get('unit') or '',_q.get('flag') or ''])
    for _c in (_q.get('copies') or []) if _q.get('file') else []: ALIAS.setdefault(_N(_c),_N(_q['file']))
for x in docs:
    n=_N(x['f']); e=EXD.get(n)
    if not e and n in ALIAS: e=EXD.get(ALIAS[n]); x['copyof']=ALIAS[n]
    if e:
        x['t']=e.get('title') or x['t']; x['d']=e.get('date') or x['d']   # a date read by hand from the document wins over one guessed from its text
        x['by']=' · '.join(v for v in (e.get('issuer'),e.get('author')) if v)
        x['fa']=[[q['type'],q['text']] for q in e['facts']]
        if e.get('claim'): x['cl']=e['claim']
        if e['kind']=='blank form': x['blank']=1
    if RES.get(n) or RES.get(ALIAS.get(n,'')): x['r']=RES.get(n) or RES[ALIAS[n]]
    if n in ALIAS and 'copyof' not in x: x['copyof']=ALIAS[n]
DOCALIAS={k:v for k,v in ALIAS.items() if k!=v}
print('docs',len(docs),'excluded',excl,collections.Counter(x['k'] for x in docs),'undated',sum(1 for x in docs if not x['d']))
# ---------- imaging manifest
meta_=work('img/p_all.json.meta.json',[])
def lab(desc,study):
    d=desc.upper()
    M=[('FLAIR','FLAIR','Water-sensitive, with fluid dark'),('DWI','Diffusion','Sensitive to recent injury'),('ADC','ADC map','Companion to the diffusion images'),('TOF','Arteries (3D TOF)','Blood flow in arteries'),('PJN','Arteries (projection)','Arteries seen as a projection'),('ANGIO','Arteries (rotating)','Projection of the arteries from different angles'),('VENOSA','Veins (rotating)','Projection of the veins from different angles'),('SWAN','Blood-sensitive (SWAN)','Sensitive to blood products and iron'),('FIESTA','High detail fluid (FIESTA)','Thin slices with bright fluid'),('T1 SE AR+C','T1 with contrast','Anatomy after contrast'),('T1','T1','Anatomy, with fluid dark'),('T2','T2','Fluid bright'),('STIR','STIR','Fluid bright, fat dark'),('PD','Proton density, fat suppressed','Joint detail, with fat dark')]
    for k,a,b in M:
        if k in d:
            if k=='T1' and ('+C' in d): return 'T1 with contrast','Anatomy after contrast'
            return a,b
    if study=='abdomen':
        ph={'SIMPLE':('No contrast','Before contrast'),'ART':('Arterial phase','Contrast in the arteries'),'VENOSO':('Venous phase','Contrast in the veins and organs'),'TARDIA':('Delayed phase','About 15 minutes after contrast')}
        for k,v in ph.items():
            if k in d: return v
    return desc,''
_BASE=('id','title','d','mod','file','summary','report')
ST={s['id']:{k:s[k] for k in _BASE} for s in IMGCFG['studies']}
_CFG={s['id']:s for s in IMGCFG['studies']}
for s in ST.values(): s['series']=[]
for m in meta_:
    a,b=lab(m['desc'],m['study'] if not _CFG[m['study']].get('ct_phases') else 'abdomen')
    plane=m['plane']
    if _CFG[m['study']].get('ct_phases') and 'CORONAL' in m['desc'].upper(): plane='Coronal'
    if _CFG[m['study']].get('ct_phases') and 'SAGITAL' in m['desc'].upper(): plane='Sagittal'
    extra=''
    if _CFG[m['study']].get('ct_phases') and 'SUPR' in m['desc'].upper(): extra=' (adrenal zoom)'
    ST[m['study']]['series'].append(dict(dir=m['dir'],name=f"{plane} {a}{extra}".strip(),what=b,plane=plane,n=m['n'],orig=m['orig'],thick=m['thick']))
pri={'Axial':0,'Coronal':1,'Sagittal':2}
for s in ST.values(): s['series'].sort(key=lambda x:(pri.get(x['plane'],3),x['name']))
for s in IMGCFG['studies']:
    if 'fixed_series' in s: ST[s['id']]['series']=s['fixed_series']
for s in IMGCFG['studies']:
    if 'rot' in s: ST[s['id']]['rot']=s['rot']
# studies that are single images, not slices: ultrasound and plain X-ray (previews made by img/us2jpg.py)
SINGLE={x['d']:(x['title'],x['file'],x['summary']) for x in IMGCFG['single']}
US=[]
if os.path.exists(WK+'/img/us_meta.json'):
    for m in json.load(open(WK+'/img/us_meta.json')):
        t=SINGLE.get(m['date'])
        US.append(dict(id=m['id'],title=t[0] if t else m['study'].capitalize(),d=m['date'],mod=m['mod'],file=t[1] if t else None,summary=t[2] if t else None,report=bool(t),
                       series=[dict(dir=m['dir'],name='Images as taken',what=None,plane=None,n=m['n'],orig=m['n'],thick=None)]))
# studies made of slices whose previews come straight from their DICOM folder (img/slices2jpg.py)
SLICED={x['id']:dict(x,series=[(y['dir'],y['name'],y['what'],y['plane']) for y in x['series']]) for x in IMGCFG['sliced']}
SL=[]
if os.path.exists(WK+'/img/slices_meta.json'):
    _sm=json.load(open(WK+'/img/slices_meta.json'))
    for sid,c in SLICED.items():
        got={m['dir']:m for m in _sm if m['study']==sid}
        if not got: continue
        d=next(iter(got.values()))['date']; known=[x[0] for x in c['series']]
        ser=[dict(dir=k,name=n,what=w or None,plane=pl,n=got[k]['n'],orig=got[k]['orig'],thick=got[k]['thick']) for k,n,w,pl in c['series'] if k in got]
        ser+=[dict(dir=k,name=m['desc'] or k,what=None,plane=m['plane'],n=m['n'],orig=m['orig'],thick=m['thick']) for k,m in got.items() if k not in known]   # a series not named above still shows, under its own name
        SL.append(dict(id=sid,title=c['title'],d=f"{d[:4]}-{d[4:6]}-{d[6:8]}",mod=c['mod'],file=c['file'],summary=c['summary'],report=c['report'],series=ser))
IMG=dict(studies=[ST[k] for k in IMGCFG['show']]+US+SL)
DENTAL=rec('dental',None)
# ---------- corrections shown in the app
core=dict(today=PERSON['today'],spo2=SPO,bystage=work('watch/bystage.json',None),profile=PERSON['profile'],
labs=labs,single=O['single'],catechol=O['catechol'],serology=O['serology'],followup=fu,timeline=tl,studies=st_,conditions=cond,meds=O['meds'],confirm=conf,sources=src,sleepStudy=PERSON['sleep_study'],tx=TX,reconcile=reconcile,imported=dict({k:IMPR[k] for k in ('source','prepared','imported','items','purchases','own_words','corrected')},conflicts=[dict(c,settled=ANS['settled'].get(c['topic'],c.get('settled'))) for c in IMPR['conflicts']+IMPP.get('conflicts',[])],appointments=IMPR['appointments']+IMPP.get('appointments',[])),img=IMG,dental=DENTAL,corr=dict(keys=keys,m=CM),cpapS=dict(min=S['S.AS.MinPress'],max=S['S.AS.MaxPress'],epr=S['S.EPR.Level'],ramp=S['S.RampTime'],hum=S['S.HumLevel'],pm=pm,p95=p95m,plow=rnd(plow)) if S else None,excluded=excl,facts=dict(ahi=rnd(ahi,2),cai=rnd(cai,2),oai=rnd(oai,2),hi=rnd(hi,2),nights=len(nd),span=span,tot=round(tot),ge4=ge4,cov=rnd(FACT['cov_pct']),covUsed=rnd(covr*100 if covr is not None else None),covN=len(cov),covMask=rnd(div(sum(c[1] for c in cov),len(cov)),2),covSleep=rnd(div(sum(c[2] for c in cov),len(cov)),2),noMask=noMask,slN=len(slN),ecg=dict(ecgC),bp=dict(n=bpn,s=rnd(bps,1),d=rnd(bpd,1),hi=bp130,hi2=bp140),work={k:wd[k] for k in wd}))
json.dump(core,open(WK+'/core.json','w'),ensure_ascii=False,separators=(',',':'))
json.dump(docs,open(WK+'/docs_list.json','w'),ensure_ascii=False,separators=(',',':'))   # every document on file: name, kind, date, title, pages
json.dump(core,open(WK+'/core_built.json','w'),ensure_ascii=False)
print('wrote core.json:', len(core), 'sections;', 'docs_list.json:', len(docs), 'documents')
