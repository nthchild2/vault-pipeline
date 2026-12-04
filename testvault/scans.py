"""Made-up DICOM studies for the tests: files a clinic's viewer would hand over, belonging to no one.

  scans.write(folder, [dict(date='2026-06-02', modality='MR', body='HEAD', series=[dict(desc='AX T1 +C', n=12)])])

Each study goes in its own folder (<folder>/<modality>-<date>/), each series in a subfolder of it, one file per slice or image, as
DICOM Part 10 with explicit little-endian values. Slices are small (32 by 32) and their values are drawn from the series' own name,
so the same series is byte for byte the same in every copy. Returns {study folder: [series folder, ...]}.
"""
import os, struct, random

TS = '1.2.840.10008.1.2.1'   # explicit VR little endian


def _el(g, e, vr, value):
    if isinstance(value, str):
        b = value.encode('latin1')
        if len(b) % 2: b += b'\x00' if vr == 'UI' else b' '
    else: b = value
    if vr in ('OB', 'OW', 'SQ', 'UN', 'UT'): return struct.pack('<HH2sHI', g, e, vr.encode(), 0, len(b)) + b
    return struct.pack('<HH2sH', g, e, vr.encode(), len(b)) + b


def dicom(fields, pixels, rows, cols):
    """One file: the 128-byte preamble, DICM, the file meta group, then the fields given (sorted by tag) and the pixels as 16-bit values."""
    meta = _el(0x0002, 0x0001, 'OB', b'\x00\x01') + _el(0x0002, 0x0002, 'UI', '1.2.840.10008.5.1.4.1.1.4') + _el(0x0002, 0x0003, 'UI', fields[(0x0008, 0x0018)][1]) + \
        _el(0x0002, 0x0010, 'UI', TS)
    head = _el(0x0002, 0x0000, 'UL', struct.pack('<I', len(meta))) + meta
    body = b''.join(_el(g, e, vr, v) for (g, e), (vr, v) in sorted(fields.items()))
    body += _el(0x7FE0, 0x0010, 'OW', struct.pack(f'<{len(pixels)}H', *pixels))
    return b'\x00' * 128 + b'DICM' + head + body


PLANES = {'AX': ('1\\0\\0\\0\\1\\0', 2), 'COR': ('1\\0\\0\\0\\0\\-1', 1), 'SAG': ('0\\1\\0\\0\\0\\-1', 0)}


def write(folder, studies, rows=32, cols=32):
    made = {}
    for k, st in enumerate(studies):
        sdir = os.path.join(folder, f"{st['modality'].lower()}-{st['date']}"); made[sdir] = []
        study_uid = f'1.2.826.0.1.3680043.9.7{k}.{st["date"].replace("-", "")}'
        for s, se in enumerate(st['series'], 1):
            r = random.Random(se['desc'] + st['date']); n = se.get('n', 8)
            word = next((w for w in PLANES if se['desc'].upper().startswith(w)), 'AX'); iop, axis = PLANES[word]
            single = st['modality'] in ('US', 'DX', 'CR')
            d = os.path.join(sdir, se.get('dir') or f"S{s:04d}_{st['modality']}"); os.makedirs(d, exist_ok=True); made[sdir].append(d)
            for i in range(1, n + 1):
                pos = [0.0, 0.0, 0.0]; pos[axis] = i * float(se.get('thick', 3))
                fields = {
                    (0x0008, 0x0018): ('UI', f'{study_uid}.{s}.{i}'), (0x0008, 0x0020): ('DA', st['date'].replace('-', '')), (0x0008, 0x0060): ('CS', st['modality']),
                    (0x0008, 0x0070): ('LO', st.get('maker', 'MADE UP')), (0x0008, 0x103E): ('LO', se['desc']), (0x0008, 0x1030): ('LO', st.get('study', '')),
                    (0x0018, 0x0015): ('CS', st.get('body', '')), (0x0018, 0x0050): ('DS', str(se.get('thick', 3))), (0x0020, 0x000D): ('UI', study_uid),
                    (0x0020, 0x000E): ('UI', f'{study_uid}.{s}'), (0x0020, 0x0011): ('IS', str(s)), (0x0020, 0x0013): ('IS', str(i)),
                    (0x0028, 0x0002): ('US', struct.pack('<H', 1)), (0x0028, 0x0004): ('CS', 'MONOCHROME2'), (0x0028, 0x0010): ('US', struct.pack('<H', rows)),
                    (0x0028, 0x0011): ('US', struct.pack('<H', cols)), (0x0028, 0x0030): ('DS', '0.5\\0.5'), (0x0028, 0x0100): ('US', struct.pack('<H', 16)),
                    (0x0028, 0x0101): ('US', struct.pack('<H', 12)), (0x0028, 0x0103): ('US', struct.pack('<H', 0)),
                    (0x0028, 0x1050): ('DS', '500'), (0x0028, 0x1051): ('DS', '1000')}
                if not single:
                    fields[(0x0020, 0x0032)] = ('DS', '\\'.join(f'{x:g}' for x in pos)); fields[(0x0020, 0x0037)] = ('DS', iop)
                px = [min(4095, max(0, int(r.gauss(500 + 40 * ((x - cols / 2) ** 2 + (y - rows / 2) ** 2 < (rows / 3) ** 2) * i, 30)))) for y in range(rows) for x in range(cols)]
                with open(os.path.join(d, f'I{i:04d}.dcm'), 'wb') as f: f.write(dicom(fields, px, rows, cols))
    return made
