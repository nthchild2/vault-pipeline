import os,re,json,sys,collections,unicodedata
SP=sys.argv[1]
LABCFG=json.load(open(os.path.join(os.environ.get('VAULT_RECORD') or os.path.join(os.path.dirname(os.path.abspath(SP)),'record'),'labs.json'),encoding='utf-8'))
DOCS=[(x['d'],x['file']) for x in LABCFG['reports']]   # each lab report on file, with the date its sample was taken
T=[ # key,name,es,group,regex on normalized (accent-free, upper) line start
('glucose','Glucose','Glucosa','Metabolic',r'\+?GLUCOSA\b(?! EN ORINA)'),('insulin','Insulin','Insulina','Metabolic',r'INSULINA EN SUERO'),('a1c','HbA1c','Hemoglobina glucosilada','Metabolic',r'HEMOGLOBINA GLUCOSILADA A1C|HBA1C'),('homa','HOMA-IR (lab reported)','Índice de resistencia','Metabolic',r'INDICE DE RESISTENCIA A LA INSULINA'),('uric','Uric acid','Ácido úrico','Metabolic',r'\+?ACIDO URICO'),
('chol','Total cholesterol','Colesterol total','Lipids',r'\+?COLESTEROL( TOTAL)?\b(?! (HDL|LDL|VLDL|NO))'),('hdl','HDL cholesterol','Colesterol HDL','Lipids',r'\+?COLESTEROL HDL'),('ldl','LDL cholesterol','Colesterol LDL','Lipids',r'\+?COLESTEROL LDL'),('vldl','VLDL cholesterol','Colesterol VLDL','Lipids',r'\+?(COLESTEROL VLDL|VLDL COLESTEROL)'),('tg','Triglycerides','Triglicéridos','Lipids',r'\+?TRIGLICERIDOS'),('nonhdl','Non-HDL cholesterol','Colesterol no HDL','Lipids',r'COLESTEROL NO-?\s?HDL'),('ldlhdl','LDL/HDL ratio','Relación LDL/HDL','Lipids',r'RELACION (COLESTEROL )?LDL/(COLESTEROL )?HDL'),('tghdlr','TG/HDL ratio (lab reported)','Relación TG/HDL','Lipids',r'RELACION TG/HDL'),('athero','Atherogenic index','Índice aterogénico','Lipids',r'INDICE (DE RIESGO )?ATEROGENIC'),('lipids','Total lipids','Lípidos totales','Lipids',r'LIPIDOS TOTALES'),('phosl','Phospholipids','Fosfolípidos','Lipids',r'FOSFOLIPIDOS'),('sdldl','Small dense LDL','LDL pequeña y densa','Lipids',r'(COLESTEROL )?LDL (PEQUENA|DENSA)'),
('alt','ALT','TGP','Liver',r'\+?(ALANINO AMINOTRANSFERASA|ALT \(TGP\))'),('ast','AST','TGO','Liver',r'\+?(ASPARTATO AMINOTRANSFERASA|AST \(TGO\))'),('astalt','AST/ALT ratio','Relación AST/ALT','Liver',r'RELACION AST/ALT'),('ggt','GGT','Gamma glutamil','Liver',r'\+?(GAMMAGLUTAMIL TRANSPEPTIDASA|GAMA GLUTAMIL)'),('alp','Alkaline phosphatase','Fosfatasa alcalina','Liver',r'\+?(FOSFATASA ALCALINA|F\. ALCALINA)'),('bili','Total bilirubin','Bilirrubina total','Liver',r'\+?BILIRRUBINA TOTAL'),('bilid','Direct bilirubin','Bilirrubina directa','Liver',r'\+?BILIRRUBINA DIRECTA'),('bilii','Indirect bilirubin','Bilirrubina indirecta','Liver',r'\+?BILIRRUBINA INDIRECTA'),('ldh','LDH','Deshidrogenasa láctica','Liver',r'\+?(DESHIDROGENASA LACTICA|LDH\b)'),('tprot','Total protein','Proteínas totales','Liver',r'\+?PROTEINAS TOTALES'),('alb','Albumin','Albúmina','Liver',r'\+?ALBUMINA'),('glob','Globulin','Globulina','Liver',r'\+?GLOBULINAS?\b'),('ag','Albumin/globulin ratio','Relación A/G','Liver',r'RELACION A/G'),
('lipase','Lipase','Lipasa','Pancreas',r'\+?LIPASA'),('amylase','Amylase','Amilasa','Pancreas',r'\+?AMILASA'),
('creat','Creatinine','Creatinina','Kidney',r'\+?CREATININA'),('urea','Urea','Urea','Kidney',r'\+?UREA\b'),('bun','Blood urea nitrogen','BUN','Kidney',r'\+?(NITROGENO UREICO|NITROGENO DE UREA)'),('buncr','BUN/creatinine ratio','Relación BUN/creatinina','Kidney',r'RELACION BUN/CREAT'),('egfr','eGFR (lab reported)','Filtración glomerular','Kidney',r'TASA DE FILTRACION'),
('ca','Calcium','Calcio','Minerals',r'\+?CALCIO'),('phos','Phosphorus','Fósforo','Minerals',r'\+?FOSFORO'),('mg','Magnesium','Magnesio','Minerals',r'\+?MAGNESIO'),('na','Sodium','Sodio','Minerals',r'\+?SODIO'),('k','Potassium','Potasio','Minerals',r'\+?POTASIO'),('cl','Chloride','Cloro','Minerals',r'\+?(CLORURO|CLORO)\b'),('fe','Iron','Hierro','Minerals',r'\+?HIERRO\b'),('uibc','UIBC','UIBC','Minerals',r'UIBC'),('tibc','Iron binding capacity','Captación de hierro','Minerals',r'CAPTACION DE HIERRO'),
('rbc','Red blood cells','Eritrocitos','Blood count',r'\+?ERITROCITOS'),('hgb','Hemoglobin','Hemoglobina','Blood count',r'\+?HEMOGLOBINA\b(?! (CORPUSCULAR|GLUCO))'),('hct','Hematocrit','Hematocrito','Blood count',r'\+?HEMATOCRITO'),('mcv','Mean red cell volume','VCM','Blood count',r'\+?VOLUMEN CORPUSCULAR MEDIO'),('mch','Mean red cell hemoglobin','HCM','Blood count',r'\+?HEMOGLOBINA CORPUSCULAR MEDIA'),('mchc','Red cell Hb concentration','CMHC','Blood count',r'\+?CONC\. MEDIA'),('rdwcv','Red cell width (CV)','ADE CV','Blood count',r'\+?ANCHO DE DISTRIBUCION ERITROCITARIA \(C\.V\.\)'),('rdwsd','Red cell width (SD)','ADE DE','Blood count',r'\+?ANCHO DE DISTRIBUCION ERITROCITARIA \(D\.E\.\)'),('plt','Platelets','Plaquetas','Blood count',r'\+?PLAQUETAS'),('mpv','Mean platelet volume','VPM','Blood count',r'\+?VOLUMEN PLAQUETARIO'),('wbc','White blood cells','Leucocitos','Blood count',r'\+?LEUCOCITOS'),('neut','Neutrophils','Neutrófilos','Blood count',r'\+?NEUTROFILOS\b(?! \(%\))'),('lymph','Lymphocytes','Linfocitos','Blood count',r'\+?LINFOCITOS\b(?! \(%\))'),('mono','Monocytes','Monocitos','Blood count',r'\+?MONOCITOS\b(?! \(%\))'),('eos','Eosinophils','Eosinófilos','Blood count',r'\+?EOSINOFILOS\b(?! \(%\))'),('baso','Basophils','Basófilos','Blood count',r'\+?BASOFILOS\b(?! \(%\))'),('neutp','Neutrophils %','Neutrófilos %','Blood count',r'\+?NEUTROFILOS \(%\)'),('lymphp','Lymphocytes %','Linfocitos %','Blood count',r'\+?LINFOCITOS \(%\)'),('monop','Monocytes %','Monocitos %','Blood count',r'\+?MONOCITOS \(%\)'),('eosp','Eosinophils %','Eosinófilos %','Blood count',r'\+?EOSINOFILOS \(%\)'),('basop','Basophils %','Basófilos %','Blood count',r'\+?BASOFILOS \(%\)'),
('pt','Prothrombin time','Tiempo de protrombina','Clotting',r'TIEMPO DE PROTROMBINA'),('ptt','Partial thromboplastin time','TTP','Clotting',r'TIEMPO DE TROMBOPLASTINA'),('inr','INR','INR','Clotting',r'INR\b'),
('tsh','TSH','TSH','Hormones',r'TSH'),('ft3','Free T3','T3 libre','Hormones',r'T3 LIBRE'),('tt3','Total T3','T3 total','Hormones',r'T3 TOTAL'),('ft4','Free T4','T4 libre','Hormones',r'T4 LIBRE'),('tt4','Total T4','T4 total','Hormones',r'T4 TOTAL'),('testo','Total testosterone','Testosterona total','Hormones',r'TESTOSTERONA TOTAL'),('ftesto','Free testosterone','Testosterona libre','Hormones',r'TESTOSTERONA LIBRE'),('antitg','Anti-thyroglobulin antibodies','Ac. anti tiroglobulina','Hormones',r'AC\. ANTI TIROGLOBULINA'),('usg','Urine specific gravity','Gravedad específica','Kidney',r'GRAVEDAD ESPECIFICA'),('prl','Prolactin','Prolactina','Hormones',r'PROLACTINA'),('fsh','FSH','FSH','Hormones',r'(FSH|HORMONA FOLICULO)'),('dhea','DHEA','DHEA','Hormones',r'DEHIDROEPIANDROSTERONA'),('cort','Cortisol','Cortisol','Hormones',r'\+?CORTISOL'),('vitd','Vitamin D','Vitamina D','Hormones',r'(VITAMINA D|25.?HIDROXI)'),
('crp','High-sensitivity CRP','PCR ultrasensible','Immune',r'PROTEINA C REACTIVA'),('iga','Immunoglobulin A','IgA','Immune',r'INMUNOGLOBULINA A'),('igg','Immunoglobulin G','IgG','Immune',r'INMUNOGLOBULINA G'),('igm','Immunoglobulin M','IgM','Immune',r'INMUNOGLOBULINA M'),('tpo','Anti-TPO antibodies','Anti-TPO','Immune',r'AC\. ANTI PEROXIDASA'),
]
def norm(s): return ''.join(c for c in unicodedata.normalize('NFD',s) if unicodedata.category(c)!='Mn').upper()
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
res=collections.defaultdict(dict)
miss=collections.Counter()
for d,f in DOCS:
    p=None
    for dd in('txt','txt2'):
        q=f'{SP}/{dd}/{f}.txt'
        if os.path.exists(q): p=q;break
    lines=[l.strip() for l in open(p,errors='replace')]
    for i,l in enumerate(lines):
        nl=norm(l)
        for key,name,es,g,rx in T:
            m=re.match(rx+r'(?:[^0-9]*?)\s*(?=[<>]?\s*\d|$)',nl)
            if not m: continue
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
                else:
                    m6=re.match(r'^('+N+r')\s*-\s*$',lines[i+1])
            if key in res and d in res[key]: 
                continue
            try: v=float(raw.replace(',',''))
            except: continue
            res[key][d]=dict(v=v,raw=raw,unit=unit,lo=float(lo.replace(',','')) if lo else None,hi=float(hi.replace(',','')) if hi else None,src=f)
            break
# units and ranges a report prints on other lines; the record says which, test by test
FIX={(x['test'],x['d']):x['set'] for x in LABCFG['fixes']}
for (k,d),v in FIX.items():
    if d in res.get(k,{}): res[k][d].update(v)
for d in res.get('usg',{}).values(): d['unit']=d['unit'] or ''
meta={t[0]:t[1:4] for t in T}
json.dump(dict(res=res,meta=meta),open(SP+'/labs/all.json','w'),ensure_ascii=False)
dates=sorted({d for d,_ in DOCS})
print('tests',len(res))
print(' '*10,' '.join(x[2:7] for x in dates))
for key,name,es,g,rx in T:
    r=res.get(key,{})
    print(f'{key:8}',' '.join((str(r[d]['v'])[:5].rjust(5) if d in r else '    .') for d in dates),(list(r.values())[-1]['unit'],list(r.values())[-1]['lo'],list(r.values())[-1]['hi']) if r else '')
