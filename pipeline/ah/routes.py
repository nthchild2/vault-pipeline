import glob,re,os,json,sys,math
root=os.path.expanduser('~/Desktop/laboratorios/apple_health_export_2026-11-07/workout-routes')
O=[]
for p in sorted(glob.glob(root+'/*.gpx')):
    t=open(p,errors='replace').read()
    pts=[(re.search(r'lat="(-?[\d.]+)"',m).group(1),re.search(r'lon="(-?[\d.]+)"',m).group(1)) for m in re.findall(r'<trkpt[^>]*>',t)]
    if len(pts)<20: continue
    lat0=float(pts[0][0]);lon0=float(pts[0][1]);k=math.cos(math.radians(lat0))
    xy=[((float(b)-lon0)*k*111.32,(float(a)-lat0)*111.32) for a,b in pts]
    step=max(1,len(xy)//70)
    xy=[(round(x,3),round(y,3)) for x,y in xy[::step]]
    dist=sum(math.hypot(xy[i+1][0]-xy[i][0],xy[i+1][1]-xy[i][1]) for i in range(len(xy)-1))
    d=re.search(r'route_(\d{4}-\d{2}-\d{2})',p)
    O.append(dict(d=d.group(1) if d else None,km=round(dist,2),xy=xy))
json.dump(O,open(sys.argv[1],'w'),separators=(',',':'));print(len(O),os.path.getsize(sys.argv[1]),O[0]['d'],O[-1]['d'])
