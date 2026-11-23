"""Read lab values out of each report's text.

  python3 -I pipeline/labs/extract.py pipeline [--show report.pdf ...]

Which tests are read, and every wording a report may print for each, come from the lab catalogue (catalogue/labs.json), so a new lab's
wording is added in one place. A test is read when its panel shows numbers, or when the test says "read": true, and never when it says
"read": false (those are read by hand or by another script). A line is matched to the longest wording it starts with, so "Colesterol HDL"
is never read as "Colesterol", and the first value of a test in a report wins. Lines that look like a result but start with no wording at
all are listed in labs/unmatched.json, so nothing a report prints is dropped without a trace. --show prints, for the reports named, each
value read and each line left unmatched; with --json it prints them as one object, {file: {date, read, unmatched}}.
"""
import os,re,json,sys,collections,unicodedata
SP=sys.argv[1]
JSON='--json' in sys.argv
SHOW=[a for a in sys.argv[sys.argv.index('--show')+1:] if a!='--json'] if '--show' in sys.argv else []
LP=os.path.join(os.environ.get('VAULT_RECORD') or os.path.join(os.path.dirname(os.path.abspath(SP)),'record'),'labs.json')
LABCFG=json.load(open(LP,encoding='utf-8')) if os.path.exists(LP) else {}   # a person with no lab reports has none
DOCS=[(x['d'],x['file']) for x in LABCFG.get('reports',[])]   # each lab report on file, with the date its sample was taken
CATALOGUE=os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),'catalogue','labs.json')
def norm(s): return ''.join(c for c in unicodedata.normalize('NFD',s) if unicodedata.category(c)!='Mn').upper()
# the tests to read (key, name, Spanish label, panel) and every wording for them, longest first
TESTS=[];WORDS=set()
for p in json.load(open(CATALOGUE,encoding='utf-8'))['panels']:
    for t in p['tests']:
        words={(re.sub(r'\s+',' ',norm(w)).strip(),t['key']) for w in t.get('printed',[]) if w.strip()}
        if not words or not t.get('read',not p.get('show')): continue   # a test with no wording is worked out, not read
        TESTS.append((t['key'],t['name'],t.get('es') or t['name'],p['name'])); WORDS|=words
WORDS=[(re.compile(r'\+?'+re.escape(w)+r'(?:[^0-9]*?)\s*(?=[<>]?\s*\d|$)'),w,k) for w,k in sorted(WORDS,key=lambda x:(-len(x[0]),x))]
def wordings(nl):
    """the wordings a line starts with, longest first; a shorter wording of another test that the longest one starts with is not a match"""
    hits=[(m,w,k) for rx,w,k in WORDS for m in [rx.match(nl)] if m]
    return [h for h in hits if h is hits[0] or h[2]==hits[0][2] or not hits[0][1].startswith(h[1])]
N=r'\d[\d,]*\.?\d*'
def parse_after(rest):
    """returns raw value, unit, lo, hi"""
    rest=rest.strip().replace('µ','µ')
    m=re.match(r'^[*↑↓\s]*(<|>)?\s*('+N+r')\s*[*↑↓]?\s*(.*)$',rest)
    if not m: return None
    raw=m.group(2); tail=m.group(3).strip()
    unit=None;lo=hi=None
    m2=re.search(r'('+N+r')\s*-\s*('+N+r')',tail)
    if m2: lo,hi=m2.group(1),m2.group(2)
    else:
        m3=re.search(r'(?:<|≤|MENOR( IGUAL)?( A)?|Menor( igual)?( a)?|HASTA)\s*('+N+')',tail)
        m4=re.search(r'(?:>|≥|MAYOR( IGUAL)?( A)?|Mayor( igual)?( a)?)\s*('+N+')',tail)
        if m3: hi=m3.group(5)
        if m4: lo=m4.group(5)
    u=re.search(r'([a-zA-Zµμ%][a-zA-Zµμ%0-9/\^.³²]*(?:\s*/\s*[a-zA-Zµμ0-9.²³]+)*)',re.sub(N+r'\s*-\s*'+N,'',tail))
    if u: unit=u.group(1)
    return raw,unit,lo,hi
# a line that looks like a result: a name, a number, and a unit or a range (the same shape parse.py lists)
RESULT=re.compile(r'^[+*]?\s*([A-ZÁÉÍÓÚÑ%][A-ZÁÉÍÓÚÑa-záéíóúñ0-9 .,/()%\-+]{1,60}?)\s+([<>≤≥]?\s*\d[\d,]*\.?\d*)\s*(\*|↑|↓|H|L)?\s*([a-zA-Zµμ%/\^0-9.³²]+(?:\s*/\s*[a-zA-Zµμ0-9.\^³²]+)*)?\s*(?:\*\s*)?(\d[\d,]*\.?\d*\s*-\s*\d[\d,]*\.?\d*|(?:<|>|≤|≥|Menor|Mayor|Hasta)\s*(?:a\s*|de\s*)?\d[\d,]*\.?\d*)?\s*$')
NOT_RESULT=re.compile(r'(?i)folio|cliente|edad|fecha|sexo|p[aá]gina|orden|id paciente|tel|cp|col\b|ced|c\.p\.')
res=collections.defaultdict(dict);read=collections.defaultdict(list);unmatched=[]
for d,f in DOCS:
    p=None
    for dd in('txt','txt2'):
        q=f'{SP}/{dd}/{f}.txt'
        if os.path.exists(q): p=q;break
    lines=[l.strip() for l in open(p,errors='replace')]
    for i,l in enumerate(lines):
        nl=norm(l)
        hits=wordings(nl)
        if not hits:
            r=RESULT.match(l)
            if r and (r.group(4) or r.group(5)) and not NOT_RESULT.search(r.group(1)): unmatched.append(dict(file=f,d=d,line=l))
            continue
        for m,w,key in hits:
            rest=l[m.end():] if len(l)==len(nl) else nl[m.end():]
            pa=parse_after(rest) if rest.strip() else None
            if pa is None and not rest.strip() and i+1<len(lines):
                nxt=lines[i+1]
                pa=parse_after(nxt) if re.match(r'^[<>]?\s*\d',nxt) else None
            if pa is None: continue
            raw,unit,lo,hi=pa
            # continuation range on next line
            if lo is None and hi is None and i+1<len(lines):
                m5=re.match(r'^('+N+r')\s*-\s*('+N+r')$',lines[i+1].replace('*','').strip())
                if m5: lo,hi=m5.groups()
            if key in res and d in res[key]:
                continue
            try: v=float(raw.replace(',',''))
            except: continue
            res[key][d]=dict(v=v,raw=raw,unit=unit,lo=float(lo.replace(',','')) if lo else None,hi=float(hi.replace(',','')) if hi else None,src=f)
            read[f].append((key,l))
            break
# units and ranges a report prints on other lines; the record says which, test by test
FIX={(x['test'],x['d']):x['set'] for x in LABCFG.get('fixes',[])}
for (k,d),v in FIX.items():
    if d in res.get(k,{}): res[k][d].update(v)
for d in res.get('usg',{}).values(): d['unit']=d['unit'] or ''
meta={k:(name,es,panel) for k,name,es,panel in TESTS}
json.dump(dict(res=res,meta=meta),open(SP+'/labs/all.json','w'),ensure_ascii=False)
json.dump(unmatched,open(SP+'/labs/unmatched.json','w'),ensure_ascii=False,indent=1)
if SHOW and JSON:
    out={}
    for f in SHOW:
        d=next((d for d,x in DOCS if x==f),None)
        if d is None: continue
        out[f]=dict(date=d,read=[dict(key=key,test=meta[key][0],value=res[key][d]['v'],raw=res[key][d]['raw'],unit=res[key][d]['unit'],
                                      lo=res[key][d]['lo'],hi=res[key][d]['hi'],line=l) for key,l in read[f]],
                    unmatched=[u['line'] for u in unmatched if u['file']==f])
    print(json.dumps(out,ensure_ascii=False))
    sys.exit(0)
if SHOW:
    for f in SHOW:
        d=next((d for d,x in DOCS if x==f),None)
        if d is None: print(f'{f}: not among the lab reports in record/labs.json'); continue
        print(f'{f} (sample taken {d})')
        for key,l in read[f]:
            x=res[key][d]; print(f'  read     {meta[key][0]:28s} {x["raw"]:>8s} {x["unit"] or "":10s} {"" if x["lo"] is None and x["hi"] is None else f"{x[chr(108)+chr(111)]} - {x[chr(104)+chr(105)]}"}   from: {l}')
        for u in unmatched:
            if u['file']==f: print(f'  NOT READ {u["line"]}')
    sys.exit(0)
dates=sorted({d for d,_ in DOCS})
print('tests',len(res),'| lines that look like results but match no wording:',len(unmatched),'(labs/unmatched.json)')
print(' '*10,' '.join(x[2:7] for x in dates))
for key,name,es,panel in TESTS:
    r=res.get(key,{})
    print(f'{key:8}',' '.join((str(r[d]['v'])[:5].rjust(5) if d in r else '    .') for d in dates),(list(r.values())[-1]['unit'],list(r.values())[-1]['lo'],list(r.values())[-1]['hi']) if r else '')
