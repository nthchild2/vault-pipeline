"""Read lab values out of each report's text.

  python3 -I pipeline/labs/extract.py pipeline [--show report.pdf ...] [--json]

Which tests are read, and every wording a report may print for each, come from the lab catalogue (catalogue/labs.json), so a new lab's
wording is added in one place. A test is read when its panel shows numbers, or when the test says "read": true, and never when it says
"read": false (those are read by hand or by another script). A line goes to the test of the longest wording it starts with, among the
wordings of every test, read or not: "Colesterol HDL" is never read as "Colesterol", and "Glucosa en orina" (urine glucose, not read
here) never as blood glucose. A wording of four letters or fewer must be followed by its value, so "IgG anti toxoplasma" is not IgG. The
first value of a test on a date wins, across all the reports of that date. Lines that look like a result but start with no wording are
listed in labs/unmatched.json. --show prints, for the reports named, each value read (marked "read?" when words stand between the wording
and the value: worth a look), each line skipped and why (its test is not read here, it has no value, or the date already has one), and
each line left unmatched; with --json it prints them as one object, {file: {date, read, skipped, unmatched}}.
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
# the tests to read (key, name, Spanish label, panel), and every test's wordings: a test not read here still claims the lines it names
TESTS=[];READ=set();NAME={};BY=collections.defaultdict(set)
for p in json.load(open(CATALOGUE,encoding='utf-8'))['panels']:
    for t in p['tests']:
        NAME[t['key']]=t['name']
        words={re.sub(r'\s+',' ',norm(w)).strip() for w in t.get('printed',[]) if w.strip()}
        if not words: continue   # a test with no wording is worked out, not read
        if t.get('read',not p.get('show')): READ.add(t['key']); TESTS.append((t['key'],t['name'],t.get('es') or t['name'],p['name']))
        for w in words: BY[w].add(t['key'])
# longest first; a wording two tests share (Glucosa, in blood and in urine) goes to the one read here, as it always has
WORDS=[(re.compile(r'\+?'+re.escape(w)+r'([^0-9]*?)\s*(?=[<>]?\s*\d|$)'),w,min(ks,key=lambda k:(k not in READ,k))) for w,ks in sorted(BY.items(),key=lambda x:(-len(x[0]),x[0]))]
def wordings(nl):
    """the wordings a line starts with that belong to the test of the longest one, longest first, each with whether words stand between it
    and the value (loose: worth a look). A wording of four letters or fewer must be followed by its value: IgG, not IgG anti toxoplasma"""
    hits=[]
    for rx,w,k in WORDS:
        m=rx.match(nl)
        if not m or hits and k!=hits[0][2]: continue
        loose=bool(re.search(r'[^\W\d_]',m.group(1)))
        if loose and len(w)<=4: continue
        hits.append((m,w,k,loose))
    return hits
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
# ...unless its name is the patient's or the lab's details; whole words, so CPK or anti CCP is not taken for a postal code (CP)
NOT_RESULT=re.compile(r'(?i)\b(?:folio|cliente|edad|fecha|sexo|p[aá]gina|orden|id paciente|tel[eé]fono|c[eé]dula)|\b(?:tel|cp|col|ced)\b|\bc\.p\.')
res=collections.defaultdict(dict);read=collections.defaultdict(list);skipped=collections.defaultdict(list);unmatched=[]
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
        key=hits[0][2]
        skip=lambda why,**x: skipped[f].append(dict(line=l,key=key,test=NAME[key],reason=why,**x))
        if key not in READ: skip('not read from report lines (results in words, or entered by hand)'); continue
        for m,w,_,loose in hits:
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
            try: v=float(raw.replace(',',''))
            except ValueError: continue
            x=dict(v=v,raw=raw,unit=unit,lo=float(lo.replace(',','')) if lo else None,hi=float(hi.replace(',','')) if hi else None,src=f)
            if d in res.get(key,{}):   # the first value of a test on a date wins: say where it came from
                o=res[key][d]['src']
                skip('already read from an earlier line' if o==f else f'already given for {d} by {o}',file=o,value=v,raw=raw,unit=unit,lo=x['lo'],hi=x['hi'],loose=loose)
            else: res[key][d]=x; read[f].append((key,l,loose))
            break
        else: skip('no value on the line')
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
                                      lo=res[key][d]['lo'],hi=res[key][d]['hi'],line=l,loose=loose) for key,l,loose in read[f]],
                    skipped=skipped[f],unmatched=[u['line'] for u in unmatched if u['file']==f])
    print(json.dumps(out,ensure_ascii=False))
    sys.exit(0)
if SHOW:
    for f in SHOW:
        d=next((d for d,x in DOCS if x==f),None)
        if d is None: print(f'{f}: not among the lab reports in record/labs.json'); continue
        print(f'{f} (sample taken {d})')
        for key,l,loose in read[f]:
            x=res[key][d]; print(f'  {"read?" if loose else "read ":8s} {meta[key][0]:28s} {x["raw"]:>8s} {x["unit"] or "":10s} {"" if x["lo"] is None and x["hi"] is None else f"{x[chr(108)+chr(111)]} - {x[chr(104)+chr(105)]}"}   from: {l}')
        for s in skipped[f]: print(f'  SKIPPED  {s["line"]}   ({s["test"]}: {s["reason"]})')
        for u in unmatched:
            if u['file']==f: print(f'  NOT READ {u["line"]}')
    sys.exit(0)
dates=sorted({d for d,_ in DOCS})
print('tests',len(res),'| lines that look like results but match no wording:',len(unmatched),'(labs/unmatched.json)')
print(' '*10,' '.join(x[2:7] for x in dates))
for key,name,es,panel in TESTS:
    r=res.get(key,{})
    print(f'{key:8}',' '.join((str(r[d]['v'])[:5].rjust(5) if d in r else '    .') for d in dates),(list(r.values())[-1]['unit'],list(r.values())[-1]['lo'],list(r.values())[-1]['hi']) if r else '')
