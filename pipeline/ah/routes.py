import re,os,json,sys,math,collections
sys.path.insert(0,os.path.dirname(os.path.dirname(os.path.abspath(__file__)))); import originals,vault   # the person's folder, and their vault
# Each workout route as a small outline and its length, written to ah/routes.json for build2.py, from the points the vault holds
# (route_points, in the order the route file gave them).
out=originals.out('ah/routes.json')
con=vault.open()
if not vault.has(con,'route_points'): json.dump([],open(out,'w')); print('No workout routes in the vault: wrote an empty '+out); sys.exit()   # nothing to read is not an error
files=collections.OrderedDict()
for f,lat,lon in con.execute('SELECT route_file,lat,lon FROM route_points ORDER BY route_file,rowid'): files.setdefault(f,[]).append((lat,lon))
O=[]
for p,pts in files.items():
    if len(pts)<20: continue
    lat0=float(pts[0][0]);lon0=float(pts[0][1]);k=math.cos(math.radians(lat0))
    xy=[((float(b)-lon0)*k*111.32,(float(a)-lat0)*111.32) for a,b in pts]
    step=max(1,len(xy)//70)
    xy=[(round(x,3),round(y,3)) for x,y in xy[::step]]
    dist=sum(math.hypot(xy[i+1][0]-xy[i][0],xy[i+1][1]-xy[i][1]) for i in range(len(xy)-1))
    d=re.search(r'route_(\d{4}-\d{2}-\d{2})',p)
    O.append(dict(d=d.group(1) if d else None,km=round(dist,2),xy=xy))
json.dump(O,open(out,'w'),separators=(',',':'));print(len(O),os.path.getsize(out),*(O[0]['d'],O[-1]['d']) if O else ())
