import os,re,json,sys,unicodedata,collections
SP=sys.argv[1]
rows=json.load(open(SP+'/docs_unique.json'))
def text(f):
    for d in('txt','txt2'):
        p=f'{SP}/{d}/{f}.txt'
        if os.path.exists(p): return open(p,errors='replace').read()
    return ''
NAMES=json.load(open(os.path.join(os.environ.get('VAULT_RECORD') or os.path.join(os.path.dirname(os.path.abspath(SP)),'record'),'labs.json'),encoding='utf-8'))['report_names']
# a lab report is a file named by a long id, or one whose name starts as the record lists; names the record excludes are invoices
LAB=[r for r in rows if re.search(r'^[0-9a-fA-F-]{20,}\.pdf$|'+'|'.join('^'+x for x in NAMES['include']),r[0]) and not re.search('^('+'|'.join(NAMES['exclude'])+')',r[0])]
num=r'[<>≤≥]?\s*\d[\d,]*\.?\d*'
L=re.compile(r'^[+*]?\s*([A-ZÁÉÍÓÚÑ][A-ZÁÉÍÓÚÑa-záéíóúñ0-9 .,/()%\-+]{1,60}?)\s+('+num+r')\s*(\*|↑|↓|H|L)?\s*([a-zA-Zµμ%/\^0-9.³²]+(?:/[a-zA-Zµμ0-9.\^³²]+)*)?\s*(?:\*\s*)?('+num+r'\s*-\s*'+num+r'|(?:<|>|≤|≥|Menor|Mayor|Hasta)\s*(?:a\s*|de\s*)?'+num+r')?\s*$')
out=[];D={}
for f,n,pg,ch,first in LAB:
    t=text(f); 
    if not t: continue
    m=re.findall(r'(\d{2})/(\d{2})/(\d{4})',t)
    lines=t.splitlines()
    res=[]
    for i,l in enumerate(lines):
        l=l.strip()
        m2=L.match(l)
        if m2 and m2.group(5) or (m2 and m2.group(4)):
            name=re.sub(r'\s+',' ',m2.group(1)).strip()
            if re.search(r'(?i)folio|cliente|edad|fecha|sexo|p[aá]gina|orden|id paciente|tel|cp|col\b',name): continue
            res.append((name,m2.group(2),m2.group(4),m2.group(5)))
    out.append(dict(f=f,n=len(res),res=res,dates=collections.Counter('-'.join(x[::-1]) for x in m).most_common(4)))
json.dump(out,open(SP+'/labs/raw.json','w'),ensure_ascii=False)
names=collections.Counter()
for o in out:
    print(o['f'][:40],o['n'],o['dates'][:3])
    for r in o['res']: names[r[0].upper()]+=1
print(len(names))
print(sorted(names.items(),key=lambda x:(-x[1],x[0]))[:400])
