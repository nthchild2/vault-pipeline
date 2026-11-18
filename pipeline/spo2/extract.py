import sys,re,json,collections
X=sys.argv[1]; out=[]; src=collections.Counter()
pat=re.compile(r'<Record type="HKQuantityTypeIdentifierOxygenSaturation"([^>]*)')
for line in open(X,encoding='utf-8'):
    if 'OxygenSaturation' not in line: continue
    m=pat.search(line)
    if not m: continue
    a=dict(re.findall(r'(\w+)="([^"]*)"',m.group(1)))
    v=float(a['value']); v=v*100 if v<=1.5 else v
    src[a.get('sourceName','?')]+=1
    out.append((a['startDate'][:19],a['startDate'][20:],round(v,1)))
out.sort(); print(len(out),src.most_common(5),out[0],out[-1])
json.dump(out,open(sys.argv[2],'w'))
