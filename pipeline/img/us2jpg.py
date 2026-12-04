#!/usr/bin/env python3
"""Preview pictures for the studies that are single images, not slices: ultrasound and plain X-ray.

  python3 -I us2jpg.py

Reads every folder of scans named by scan_folder_pattern in sources.json (<starts><date><ends>) whose images are ultrasound (US) or
X-ray (DX, CR), writes one JPEG per image to
health-data/previews/imaging/<id>/images/NNNN.jpg, in the order the images were taken, and lists what it made in us_meta.json
(read by build2.py). The DICOM originals are not changed. Pixels are either stored plain or as lossless JPEG; both are read here
without any outside library, and the picture is then handed to macOS `sips` to be saved as a JPEG.
"""
import os, sys, json, zlib, struct, subprocess, tempfile, array

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__))); sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import dcmscan, originals
HOME = originals.HOME   # the folder of originals
OUT = os.path.join(originals.ME, 'previews', 'imaging')   # in the person's folder

KIND = {'US': ('ultrasound', 'Ultrasound'), 'DX': ('xray', 'X-ray'), 'CR': ('xray', 'X-ray')}

def fragments(b, off):
    """Encapsulated pixel data: the first item is an offset table, the rest are the pieces of the picture."""
    out = []; first = True
    while off + 8 <= len(b):
        g, e, ln = struct.unpack_from('<HHI', b, off); off += 8
        if (g, e) != (0xFFFE, 0xE000): break
        if not first: out.append(b[off:off + ln])
        first = False; off += ln
    return b''.join(out)

def ljpeg(d):
    """Lossless JPEG (process 14). Returns (width, height, components, precision, samples) with samples interleaved."""
    i = 2; tabs = {}; ri = 0; comps = []; P = X = Y = 0
    while i < len(d):
        if d[i] != 0xFF: i += 1; continue
        m = d[i + 1]; ln = struct.unpack_from('>H', d, i + 2)[0] if m not in (0xD8, 0xD9) else 0
        seg = d[i + 4:i + 2 + ln]
        if m == 0xC3:
            P, Y, X, nf = seg[0], struct.unpack_from('>H', seg, 1)[0], struct.unpack_from('>H', seg, 3)[0], seg[5]
            comps = [seg[6 + 3 * k] for k in range(nf)]
        elif m in (0xC0, 0xC1, 0xC2): raise ValueError('not a lossless JPEG')
        elif m == 0xC4:
            p = 0
            while p < len(seg):
                th = seg[p] & 15; counts = seg[p + 1:p + 17]; n = sum(counts); syms = seg[p + 17:p + 17 + n]; p += 17 + n
                # a table that answers, for any 16 bits, how long the code is and what it stands for
                lut_len = bytearray(65536); lut_sym = bytearray(65536); code = 0; k = 0
                for length in range(1, 17):
                    for _ in range(counts[length - 1]):
                        lo = code << (16 - length); hi = lo + (1 << (16 - length))
                        lut_len[lo:hi] = bytes([length]) * (hi - lo); lut_sym[lo:hi] = bytes([syms[k]]) * (hi - lo)
                        code += 1; k += 1
                    code <<= 1
                tabs[th] = (lut_len, lut_sym)
        elif m == 0xDD: ri = struct.unpack_from('>H', seg, 0)[0]
        elif m == 0xDA:
            ns = seg[0]; td = [seg[2 + 2 * k] >> 4 for k in range(ns)]; ss = seg[1 + 2 * ns]; pt = seg[3 + 2 * ns] & 15
            scan = d[i + 2 + ln:]
            break
        i += 2 + ln
    else: raise ValueError('no scan')
    if ri: raise ValueError('restart intervals are not handled')
    end = scan.find(b'\xff\xd9'); scan = (scan if end < 0 else scan[:end]).replace(b'\xff\x00', b'\xff') + b'\x00\x00\x00\x00'
    nc = len(comps); luts = [tabs[t] for t in td]; mask = 0xFFFF; start = 1 << (P - pt - 1)
    out = array.array('H', bytes(2 * X * Y * nc)); pos = 0; buf = 0; nbits = 0; o = 0; row = X * nc
    for y in range(Y):
        for x in range(X):
            for c in range(nc):
                lut_len, lut_sym = luts[c]
                while nbits < 16: buf = (buf << 8) | scan[pos]; pos += 1; nbits += 8
                peek = (buf >> (nbits - 16)) & 0xFFFF
                nbits -= lut_len[peek]; s = lut_sym[peek]
                if s == 0: diff = 0
                elif s == 16: diff = 32768
                else:
                    while nbits < s: buf = (buf << 8) | scan[pos]; pos += 1; nbits += 8
                    v = (buf >> (nbits - s)) & ((1 << s) - 1); nbits -= s
                    diff = v if v >= (1 << (s - 1)) else v - (1 << s) + 1
                buf &= (1 << nbits) - 1
                if y == 0: pred = start if x == 0 else out[o - nc]
                elif x == 0: pred = out[o - row]
                elif ss == 1: pred = out[o - nc]
                else:
                    ra, rb, rc = out[o - nc], out[o - row], out[o - row - nc]
                    pred = (rb, rc, ra + rb - rc, ra + ((rb - rc) >> 1), rb + ((ra - rc) >> 1), (ra + rb) >> 1)[ss - 2]
                out[o] = (pred + diff) & mask; o += 1
    return X, Y, nc, P, out

def png(path, w, h, channels, data):
    raw = bytearray(); stride = w * channels
    for y in range(h): raw.append(0); raw += data[y * stride:(y + 1) * stride]
    def chunk(tag, body): return struct.pack('>I', len(body)) + tag + body + struct.pack('>I', zlib.crc32(tag + body) & 0xFFFFFFFF)
    with open(path, 'wb') as f:
        f.write(b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('>IIBBBBB', w, h, 8, 2 if channels == 3 else 0, 0, 0, 0)) + chunk(b'IDAT', zlib.compress(bytes(raw), 3)) + chunk(b'IEND', b''))

def picture(p, r):
    """One image as 8-bit grey or RGB bytes, exactly as stored (a 16-bit X-ray is shown through the window its header gives)."""
    b = open(p, 'rb').read(); rows, cols, spp = int(r['rows']), int(r['cols']), int(r.get('spp') or 1); bits = int(r.get('bits') or 8)
    if r['ts'] in ('1.2.840.10008.1.2.4.70', '1.2.840.10008.1.2.4.57'):
        w, h, nc, P, px = ljpeg(fragments(b, int(r['_pix'])))
        assert (w, h, nc) == (cols, rows, spp), (w, h, nc)
    elif r['ts'] in ('1.2.840.10008.1.2.1', '1.2.840.10008.1.2'):
        n = rows * cols * spp; off = int(r['_pix'])
        px = array.array('H', b[off:off + 2 * n]) if bits > 8 else b[off:off + n]; P = bits
        if r.get('planar') in ('1', 1) and spp == 3:   # stored colour by colour: weave it back into pixels
            q = bytearray(n); q[0::3] = px[0:rows * cols]; q[1::3] = px[rows * cols:2 * rows * cols]; q[2::3] = px[2 * rows * cols:]; px = q
    else: raise ValueError('transfer syntax ' + r['ts'])
    if P > 8:
        try: wc, ww = float(str(r['wc']).split('\\')[0]), float(str(r['ww']).split('\\')[0])
        except Exception: s = sorted(px[::97]); wc, ww = (s[len(s) // 100] + s[-len(s) // 100]) / 2, max(1, s[-len(s) // 100] - s[len(s) // 100])
        lo = wc - ww / 2; k = 255.0 / ww; inv = r.get('photo') == 'MONOCHROME1'
        lutv = bytes((255 - v if inv else v) for v in (max(0, min(255, int((x - lo) * k))) for x in range(1 << P)))
        px = bytes(lutv[v] for v in px)
    elif isinstance(px, array.array): px = bytes(px.tolist())
    elif r.get('photo') == 'MONOCHROME1': px = bytes(255 - v for v in px)
    return cols, rows, spp, bytes(px)

def images(sid, paths, out_root=None):
    """Previews of a study made of single pictures (ultrasound, X-ray), from its files: <out_root>/<sid>/images/NNNN.jpg in the order the
    pictures were taken, and how many there are (0 when no file holds one). A preview already there is kept as it is."""
    items = []
    for p in paths:
        try: r = dcmscan.parse(p)
        except Exception: continue
        if r.get('rows'): items.append((int(r.get('inst') or 0), p, r))
    items.sort(key=lambda x: (x[0], x[1])); out = os.path.join(out_root or OUT, sid, 'images')
    if items: os.makedirs(out, exist_ok=True)
    for i, (_, p, r) in enumerate(items):
        dst = os.path.join(out, f'{i:04d}.jpg')
        if os.path.exists(dst): continue
        w, h, ch, data = picture(p, r)
        with tempfile.TemporaryDirectory() as t:
            tmp = os.path.join(t, 'a.png'); png(tmp, w, h, ch, data)
            fit = ['-Z', '1600'] if max(w, h) > 1600 else []   # only ever made smaller, never enlarged
            subprocess.run(['sips', '-s', 'format', 'jpeg', '-s', 'formatOptions', '88'] + fit + [tmp, '--out', dst], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return len(items)

def main():
    meta = []
    for top, date in originals.scan_folders():
        items = []
        for root, _, fs in os.walk(os.path.join(HOME, top)):
            for f in fs:
                if not f.lower().endswith('.dcm'): continue
                p = os.path.join(root, f)
                try: r = dcmscan.parse(p)
                except Exception: continue
                if r.get('mod') in KIND and r.get('rows'): items.append((int(r.get('inst') or 0), p, r))
        if not items: continue
        items.sort(key=lambda x: (x[0], x[1])); mod = items[0][2]['mod']
        sid = f'{KIND[mod][0]}-{date}'; out = os.path.join(OUT, sid, 'images'); os.makedirs(out, exist_ok=True)
        for i, (_, p, r) in enumerate(items):
            dst = os.path.join(out, f'{i:04d}.jpg')
            if os.path.exists(dst): continue
            w, h, ch, data = picture(p, r)
            with tempfile.TemporaryDirectory() as t:
                tmp = os.path.join(t, 'a.png'); png(tmp, w, h, ch, data)
                fit = ['-Z', '1600'] if max(w, h) > 1600 else []   # only ever made smaller, never enlarged
                subprocess.run(['sips', '-s', 'format', 'jpeg', '-s', 'formatOptions', '88'] + fit + [tmp, '--out', dst], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            print(sid, i + 1, 'of', len(items), flush=True)
        meta.append(dict(id=sid, folder=top, date=date, mod=KIND[mod][1], dir='images', n=len(items), study=(items[0][2].get('study') or '').strip(), rows=int(items[0][2]['rows']), cols=int(items[0][2]['cols'])))
    json.dump(meta, open(originals.out('img/us_meta.json', 99), 'w'), ensure_ascii=False, indent=1)
    print(len(meta), 'studies,', sum(m['n'] for m in meta), 'images')

if __name__ == '__main__': main()
