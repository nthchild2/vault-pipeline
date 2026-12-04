#!/usr/bin/env python3
"""Preview pictures for a study made of slices, read straight from its DICOM folder (CT, PET, and the colour pictures a clinic adds).

  python3 -I slices2jpg.py <study id> <folder> <series folder>     one series
  python3 -I slices2jpg.py merge                                   gather what every run wrote into slices_meta.json (read by build2.py)

Writes health-data/previews/imaging/<study id>/<series folder>/NNNN.jpg, slices in order from feet to head when the files say where
each one lies, otherwise in the order they were numbered. A long series keeps every Nth slice, at most CAP of them. Pictures keep their
own size. CT is shown through the window its own header gives. PET has none: an attenuation-corrected PET series is shown from 0 to 10
on the standard uptake scale (SUV by body weight, worked out from the dose, the weight and the times in its header), the scale the
clinic's own fused pictures use; an uncorrected one has no such scale, so its window runs from zero to a level that only the brightest
0.5% of its values exceed. A window is the same for every slice of a series. The DICOM originals are not changed.
"""
import os, sys, json, array, struct, subprocess, tempfile
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import dcmscan, us2jpg
import originals
HOME = us2jpg.HOME; OUT = us2jpg.OUT; PARTS = os.path.join(originals.PIPE, 'img', 'slices_meta')   # in the person's folder
CAP = 400

def num(x, d=None):
    try: return float(str(x).split('\\')[0])
    except Exception: return d

def normal(r):
    try: v = [float(x) for x in r['iop'].split('\\')]
    except Exception: return None
    return [v[1] * v[5] - v[2] * v[4], v[2] * v[3] - v[0] * v[5], v[0] * v[4] - v[1] * v[3]]

def plane(r):
    n = normal(r)
    return {0: 'Sagittal', 1: 'Coronal', 2: 'Axial'}[max(range(3), key=lambda i: abs(n[i]))] if n else None

def ordered(items):
    """By position along the direction the slices are stacked in, when every file gives it; otherwise by image number."""
    n = normal(items[0][1])
    if n and len({r.get('iop') for _, r in items}) == 1 and all(r.get('ipp') for _, r in items):
        return sorted(items, key=lambda it: sum(p * q for p, q in zip([float(x) for x in it[1]['ipp'].split('\\')], n)))
    return sorted(items, key=lambda it: (num(it[1].get('inst'), 0), it[0]))

def suv_per_bqml(path):
    """What one Bq/ml is worth on the standard uptake scale, or None when the file does not hold what that needs."""
    b = open(path, 'rb').read()
    def tag(g, e, vr):
        i = b.find(struct.pack('<HH', g, e) + vr)
        return b[i + 8:i + 8 + struct.unpack_from('<H', b, i + 6)[0]].decode('latin1').strip(' \x00') if i >= 0 else None
    secs = lambda t: int(t[0:2]) * 3600 + int(t[2:4]) * 60 + float(t[4:] or 0)
    try:
        if tag(0x54, 0x1001, b'CS') != 'BQML' or tag(0x54, 0x1102, b'CS') != 'START' or 'ATTN' not in (tag(0x28, 0x51, b'CS') or ''): return None
        weight, dose, half = float(tag(0x10, 0x1030, b'DS')), float(tag(0x18, 0x1074, b'DS')), float(tag(0x18, 0x1075, b'DS'))
        wait = secs(tag(0x08, 0x31, b'TM')) - secs(tag(0x18, 0x1072, b'TM'))   # from injection to the start of the series
        if not (weight > 0 and dose > 0 and half > 0 and 0 <= wait < 6 * 3600): return None
        return weight * 1000 / (dose * 2 ** (-wait / half))
    except Exception: return None

def raw16(p, r):
    b = open(p, 'rb').read()
    if r['ts'] in ('1.2.840.10008.1.2.4.70', '1.2.840.10008.1.2.4.57'): return us2jpg.ljpeg(us2jpg.fragments(b, int(r['_pix'])))[4]
    n = int(r['rows']) * int(r['cols']); off = int(r['_pix']); return array.array('H', b[off:off + 2 * n])

def one_series(sid, folder, sdir):
    d = os.path.join(HOME, folder, sdir)
    m = make(sid, [os.path.join(d, f) for f in os.listdir(d) if f.lower().endswith('.dcm')], sdir.lower())
    if not m: return
    m['folder'] = folder
    os.makedirs(PARTS, exist_ok=True); json.dump(m, open(os.path.join(PARTS, f'{sid}__{sdir.lower()}.json'), 'w'), ensure_ascii=False)
    print(sid, sdir, m['n'], 'of', m['orig'], 'window', m['window'], flush=True)

def make(sid, paths, sdir, out_root=None):
    """The previews of one series, from its files: <out_root>/<sid>/<sdir>/NNNN.jpg, and what they are (a dict), or None when no file
    holds a picture. A preview already there is kept as it is."""
    items = []
    for p in paths:
        try: r = dcmscan.parse(p)
        except Exception: continue
        if r.get('rows'): items.append((p, r))
    if not items: return None
    items = ordered(items); orig = len(items); r0 = items[len(items) // 2][1]
    if orig > CAP: items = items[::-(-orig // CAP)]   # every Nth slice, N a whole number
    out = os.path.join(out_root or OUT, sid, sdir); os.makedirs(out, exist_ok=True)
    colour = int(r0.get('spp') or 1) == 3; mono16 = not colour and int(r0.get('bits') or 8) > 8
    window = None
    if mono16:
        signed = str(r0.get('signed')) == '1'
        val = lambda u, rs, ri: ((u - 65536) if signed and u >= 32768 else u) * rs + ri
        wc, ww = num(r0.get('wc')), num(r0.get('ww'))
        frames = None; unit = 'HU' if r0.get('mod') == 'CT' else None; shown = None
        f = suv_per_bqml(items[len(items) // 2][0]) if (wc is None or not ww) and r0.get('mod') == 'PT' else None
        if f: wc, ww = 5 / f, 10 / f; unit = 'SUV'; shown = [0, 10]
        elif wc is None or not ww:   # no window in the header: one for the whole series, from its own values
            frames = [raw16(p, r) for p, r in items]; sample = []
            for (p, r), px in zip(items, frames):
                rs, ri = num(r.get('rs'), 1.0), num(r.get('ri'), 0.0)
                sample += [v for v in (val(u, rs, ri) for u in px[::53]) if v > 0]
            sample.sort(); top = sample[int(len(sample) * 0.995)] if sample else 1.0
            wc, ww = top / 2, top
        window = shown or [round(wc - ww / 2, 3), round(wc + ww / 2, 3)]; lo = wc - ww / 2; k = 255.0 / ww; tables = {}
    for i, (p, r) in enumerate(items):
        dst = os.path.join(out, f'{i:04d}.jpg')
        if os.path.exists(dst): continue
        if mono16:
            rs, ri = num(r.get('rs'), 1.0), num(r.get('ri'), 0.0)
            t = tables.get((rs, ri))
            if t is None:
                t = bytes(max(0, min(255, int((val(u, rs, ri) - lo) * k))) for u in range(65536))
                if len(tables) < 4: tables[(rs, ri)] = t
            px = frames[i] if frames else raw16(p, r)
            w, h, ch, data = int(r['cols']), int(r['rows']), 1, bytes(t[v] for v in px)
        else: w, h, ch, data = us2jpg.picture(p, r)
        with tempfile.TemporaryDirectory() as tmp:
            png = os.path.join(tmp, 'a.png'); us2jpg.png(png, w, h, ch, data)
            subprocess.run(['sips', '-s', 'format', 'jpeg', '-s', 'formatOptions', '85', png, '--out', dst], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return dict(study=sid, dir=sdir, desc=(r0.get('series') or '').strip(), mod=r0.get('mod'), plane=plane(r0), n=len(items), orig=orig, thick=num(r0.get('thick')),
                rows=int(r0['rows']), cols=int(r0['cols']), date=r0.get('date'), window=window, unit=unit if mono16 else None)

if __name__ == '__main__':
    if sys.argv[1:] == ['merge']:
        parts = [json.load(open(os.path.join(PARTS, f))) for f in sorted(os.listdir(PARTS)) if f.endswith('.json')]
        json.dump(parts, open(os.path.join(originals.PIPE, 'img', 'slices_meta.json'), 'w'), ensure_ascii=False, indent=1); print(len(parts), 'series,', sum(p['n'] for p in parts), 'pictures')
    else: one_series(*sys.argv[1:4])
