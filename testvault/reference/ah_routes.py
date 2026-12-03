import glob,re,os,json,sys,math
sys.path.insert(0,os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),'pipeline')); import originals   # where this person's originals are
X=originals.Files('apple_health','apple_health_zip')   # the Apple Health export, from its folder or, when that is gone, its archive
out=originals.out('ah/routes.json')
if not X.here: json.dump([],open(out,'w')); print('No Apple Health export in sources.json: wrote an empty '+out); sys.exit()   # nothing to read is not an error
O=[]
for p in X.names('workout-routes/*.gpx'):
    t=X.open(p).read()
    pts=[(re.search(r'lat="(-?[\d.]+)"',m).group(1),re.search(r'lon="(-?[\d.]+)"',m).group(1)) for m in re.findall(r'<trkpt[^>]*>',t)]
    if len(pts)<20: continue
    lat0=float(pts[0][0]);lon0=float(pts[0][1]);k=math.cos(math.radians(lat0))
    xy=[((float(b)-lon0)*k*111.32,(float(a)-lat0)*111.32) for a,b in pts]
    step=max(1,len(xy)//70)
    xy=[(round(x,3),round(y,3)) for x,y in xy[::step]]
    dist=sum(math.hypot(xy[i+1][0]-xy[i][0],xy[i+1][1]-xy[i][1]) for i in range(len(xy)-1))
    d=re.search(r'route_(\d{4}-\d{2}-\d{2})',p)
    O.append(dict(d=d.group(1) if d else None,km=round(dist,2),xy=xy))
json.dump(O,open(out,'w'),separators=(',',':'));print(len(O),os.path.getsize(out),*(O[0]['d'],O[-1]['d']) if O else ())
