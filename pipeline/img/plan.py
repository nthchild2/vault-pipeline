import json,os,re,sys
HD=os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))   # health-data
REC=os.environ.get('VAULT_RECORD') or os.path.join(HD,'record')
os.chdir(os.path.expanduser(json.load(open(os.path.join(REC,'sources.json'),encoding='utf-8'))['originals']))
S=json.load(open(sys.argv[1]))
OUT=os.path.join(HD,'previews','imaging')
def num(x,d=None):
    try: return float(str(x).split('\\')[0])
    except: return d
def plane(a):
    try:
        v=[float(x) for x in a['iop'].split('\\')]
    except: return ''
    n=[v[1]*v[5]-v[2]*v[4],v[2]*v[3]-v[0]*v[5],v[0]*v[4]-v[1]*v[3]]
    m=max(range(3),key=lambda i:abs(n[i]))
    return {0:'Sagittal',1:'Coronal',2:'Axial'}[m]
def order(l):
    def key(a):
        try:
            ipp=[float(x) for x in a['ipp'].split('\\')]; v=[float(x) for x in a['iop'].split('\\')]
            n=[v[1]*v[5]-v[2]*v[4],v[2]*v[3]-v[0]*v[5],v[0]*v[4]-v[1]*v[3]]
            return sum(p*q for p,q in zip(ipp,n))
        except: return num(a.get('inst'),0)
    if len({a.get('iop') for a in l})==1 and all(a.get('ipp') for a in l): return sorted(l,key=key)
    return sorted(l,key=lambda a:num(a.get('inst'),0))
# each study with slices: its folder, the most slices to keep per series, whether to choose the brightness window, and series to leave out
STUDIES=[(s['id'],s['folder'],s['preview']) for s in json.load(open(os.path.join(REC,'imaging.json'),encoding='utf-8'))['studies']]
only=sys.argv[3:] 
plan=[];meta=[]
for sid,root,pv in STUDIES:
    cap,auto=pv['max_slices'],pv['auto_window']
    for d,l in sorted(S[root].items()):
        a=l[0]
        if a.get('mod') not in('MR','CT') or a.get('rows') is None: continue
        desc=(a.get('series') or '').strip()
        if pv.get('none') or (pv.get('skip_series') and re.search(pv['skip_series'],desc)): continue
        base=os.path.basename(d)
        l=order(l)
        if cap and len(l)>cap:
            st=len(l)/cap; l=[l[int(i*st)] for i in range(cap)]
        sdir=f"{OUT}/{sid}/{base.lower()}"
        wc,ww=num(a.get('wc')),num(a.get('ww'))
        plan.append(dict(id=f"{sid}/{base}",rows=a['rows'],cols=a['cols'],signed=bool(a.get('signed')),ri=num(a.get('ri'),0.0),rs=num(a.get('rs'),1.0),wc=wc,ww=ww,auto=auto,maxDim=640,out=sdir,slices=[dict(path=x['path'] if x['path'].startswith('/') else os.path.abspath(x['path']),off=x['_pix'],ts=x['ts']) for x in l]))
        meta.append(dict(study=sid,dir=base.lower(),desc=desc,plane=plane(a),n=len(l),orig=len(S[root][d]),thick=num(a.get('thick')),date=a.get('date')))
if only: plan=[p for p in plan if any(o in p['id'] for o in only)]
json.dump(plan,open(sys.argv[2],'w')); json.dump(meta,open(sys.argv[2]+'.meta.json','w'))
print(len(plan),'series',sum(len(p['slices']) for p in plan),'slices')
