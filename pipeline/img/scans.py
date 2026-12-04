#!/usr/bin/env python3
"""The person's scans as studies, worked out from the vault's list of scan files (dicom_files), written to img/scans.json for build2.py.

  python3 -I scans.py [out.json]

A study is what one folder of the scans holds on one day (a clinic's viewer hands over a study per folder): its kind and title come from
the files' own headers, each series is a folder of slices (or a series number inside one folder), and its previews are made here, once:
previews/imaging/<study id>/<series>/NNNN.jpg. A study of single pictures (ultrasound, X-ray) has one series of its pictures as taken.
What the person confirmed about a study (record/confirmed.json, its `scans`) is put on top by build2.py; a study whose series the person
fixed gets no previews of its own here, since its previews are the ones that person's confirmation names.

Everything here is worked out from the headers by rules that hold for any clinic; nothing names one person's studies.
"""
import os, re, sys, json, collections
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE); sys.path.insert(0, os.path.dirname(HERE))
import originals, vault, us2jpg, slices2jpg

OUT = os.path.join(originals.ME, 'previews', 'imaging')
SINGLE = {'US', 'DX', 'CR', 'MG', 'XA', 'RF', 'IO', 'PX'}   # studies of single pictures, not of slices
MOD = {'MR': ('mri', 'MRI'), 'CT': ('ct', 'CT'), 'PT': ('pet-ct', 'PET-CT'), 'US': ('ultrasound', 'Ultrasound'), 'DX': ('xray', 'X-ray'), 'CR': ('xray', 'X-ray'),
       'MG': ('mammogram', 'Mammogram'), 'NM': ('nuclear', 'Nuclear medicine'), 'XA': ('angiogram', 'Angiogram'), 'RF': ('fluoroscopy', 'Fluoroscopy'),
       'IO': ('dental-xray', 'Dental X-ray'), 'PX': ('panoramic-xray', 'Panoramic X-ray')}
PRIORITY = ['PT', 'MR', 'CT', 'NM', 'XA', 'RF', 'MG', 'PX', 'IO', 'DX', 'CR', 'US']   # the kind a study is named after, when it holds several
BODY = {'HEAD': 'Head', 'BRAIN': 'Brain', 'NECK': 'Neck', 'CHEST': 'Chest', 'THORAX': 'Chest', 'ABDOMEN': 'Abdominal', 'PELVIS': 'Pelvic', 'ABDOMENPELVIS': 'Abdomen and pelvis',
        'SPINE': 'Spine', 'CSPINE': 'Neck spine', 'TSPINE': 'Upper back', 'LSPINE': 'Lower back', 'SHOULDER': 'Shoulder', 'KNEE': 'Knee', 'HIP': 'Hip', 'ANKLE': 'Ankle',
        'FOOT': 'Foot', 'HAND': 'Hand', 'WRIST': 'Wrist', 'ELBOW': 'Elbow', 'EXTREMITY': 'Limb', 'BREAST': 'Breast', 'HEART': 'Heart', 'JAW': 'Jaw', 'TMJ': 'Jaw joint',
        'WHOLEBODY': 'Whole-body', 'KIDNEY': 'Kidney', 'LIVER': 'Liver', 'THYROID': 'Thyroid', 'SKULL': 'Skull', 'SINUS': 'Sinus'}
PLANE = [(r'\b(AX|AXIAL|TRA|TRANS|TRANSVERSAL)\b', 'Axial'), (r'\b(COR|CORONAL)\b', 'Coronal'), (r'\b(SAG|SAGITAL|SAGITTAL)\b', 'Sagittal')]
WHAT = [(r'\bFLAIR\b', 'FLAIR'), (r'\b(DWI|DIFUSION|DIFFUSION|TRACEW)\b', 'diffusion'), (r'\bADC\b', 'ADC map'), (r'\b(SWI|SWAN)\b', 'susceptibility'),
        (r'\bT1\b', 'T1'), (r'\bT2\*?', 'T2'), (r'\b(PD|DP)\b', 'proton density'), (r'\b(STIR)\b', 'STIR'), (r'\b(MIP)\b', 'maximum intensity'),
        (r'\b(ART|ARTERIAL)\b', 'arterial phase'), (r'\b(VEN|VENOSA?|VENOUS|PORTAL|PORTAL VENOUS)\b', 'venous phase'), (r'\b(TARDIA|DELAYED|LATE|EQUILIBRIUM)\b', 'delayed phase'),
        (r'\b(SIMPLE|NATIVE|SIN CONTRASTE|NON ?CONTRAST|PRE)\b', 'no contrast'), (r'\b(FAT ?SAT|FS|SPIR|SPAIR)\b', 'fat suppressed'),
        (r'\b(LOCALI[SZ]ER|SCOUT|TOPOGRAM|SURVEY|3-?PLANE LOC)\b', 'localizer'), (r'\b(FUSED|FUSION)\b', 'fused')]
CONTRAST = r'(\+ ?C\b|\+ ?GAD|\bGAD\b|\bGADO|CONTRAST(?!E\b)|\bC\+|\bCON CONTRASTE\b|\bPOST\b)'


def series_name(desc, plane):
    """A readable name for a series, from its description in the header and the plane its slices lie in: 'AX T1 +C' becomes
    'Axial T1 with contrast'. A description the rules do not read is kept as it is, after the plane."""
    d = (desc or '').upper().replace('_', ' ')
    pl = next((name for pat, name in PLANE if re.search(pat, d)), plane)
    what = []
    for pat, name in WHAT:
        if re.search(pat, d) and name not in what: what.append(name)
    if re.search(CONTRAST, d) and 'no contrast' not in what: what.append('with contrast')
    if not what:
        rest = re.sub(r'\s+', ' ', re.sub('|'.join(p for p, _ in PLANE), ' ', d)).strip(' -.')
        return ' '.join(x for x in (pl, rest.capitalize() if rest else None) if x) or 'Images'
    if what[0][0].islower(): what[0] = what[0][0].upper() + what[0][1:] if not pl else what[0]
    return ' '.join(x for x in (pl, ' '.join(what)) if x)


def title(mods, bodies, descs):
    """A study's title: its kind, and the part of the body when the headers name one ('Head MRI', 'Chest X-ray')."""
    kind = next((m for m in PRIORITY if m in mods), sorted(mods)[0] if mods else '')
    word = MOD.get(kind, (kind.lower(), kind))[1]
    if kind == 'CT' and 'PT' in mods: word = 'PET-CT'
    part = next((BODY[b] for b in (re.sub(r'[^A-Z]', '', x.upper()) for x in bodies) if b in BODY), None)
    if not part:   # some clinics leave the body part out and say it in the study's description
        part = next((BODY[w] for x in descs for w in re.findall(r'[A-Z]+', (x or '').upper()) if w in BODY), None)
    return (f'{part} {word}' if part else word), MOD.get(kind, (kind.lower(), kind))[0], word


def corrections():
    """What the person confirmed about each study (record/confirmed.json, `scans`): {(folder, date): the fields set}, the latest last."""
    p = os.path.join(originals.REC, 'confirmed.json'); out = {}
    if not os.path.exists(p): return out
    with open(p, encoding='utf-8') as f: data = json.load(f)
    for e in sorted(data.get('scans') or [], key=lambda e: e.get('seq') or 0):
        if e.get('kind') == 'study': out.setdefault((e['folder'], e['date']), {}).update(e.get('set') or {})
    return out


def main():
    out = originals.out('img/scans.json'); con = vault.open()
    if not vault.has(con, 'dicom_files'):
        json.dump([], open(out, 'w')); print('No scans in the vault: wrote an empty ' + out); return
    rows = con.execute('SELECT path, coalesce(series_number, ""), date, modality, body_part, series, study, rows FROM dicom_files WHERE date IS NOT NULL ORDER BY path').fetchall()
    studies = collections.defaultdict(list)
    for path, snum, date, mod, body, desc, sdesc, nrows in rows:
        parts = path.split('/')
        folder = '/'.join(parts[:3]) if parts[:2] == ['originals', 'imaging'] and len(parts) > 3 else os.path.dirname(path)
        studies[(folder, f'{date[:4]}-{date[4:6]}-{date[6:8]}')].append((path, snum, mod, body, desc, sdesc, nrows))
    fixed = corrections(); taken = set(); res = []
    for (folder, date), files in sorted(studies.items(), key=lambda x: (x[0][1], x[0][0])):
        mods = {f[2] for f in files if f[2] and f[6]}
        if not mods: continue   # a folder of reports and structured documents (SR) only: nothing to look at
        name, slug, word = title(mods, [f[3] for f in files if f[3]], [f[5] for f in files])
        sid = f'{slug}-{date}'; k = 1
        while sid in taken: k += 1; sid = f'{slug}-{date}-{k}'
        taken.add(sid)
        study = dict(id=sid, title=name, d=date, mod=word, file=None, summary=None, report=False, series=[], key=dict(folder=folder, date=date))
        if 'series' in fixed.get((folder, date), {}): res.append(study); continue   # the person's own list of series, with its own previews
        full = lambda p: os.path.join(originals.ME, p)
        if mods <= SINGLE:   # pictures as taken, in one series
            n = us2jpg.images(sid, [full(f[0]) for f in files if f[6]], OUT)
            if n: study['series'] = [dict(dir='images', name='Images as taken', what=None, plane=None, n=n, orig=n, thick=None)]
        else:
            groups = collections.OrderedDict()
            for f in files:
                if f[6]: groups.setdefault((os.path.dirname(f[0]), f[1]), []).append(f)
            per_dir = collections.Counter(d for d, _ in groups)
            for (d, snum), fs in groups.items():
                sdir = os.path.basename(d).lower() + (f'_{snum}' if per_dir[d] > 1 else '')
                m = slices2jpg.make(sid, [full(f[0]) for f in fs], sdir, OUT)
                if not m: continue
                study['series'].append(dict(dir=sdir, name=series_name(m['desc'], m['plane']), what=None, plane=m['plane'], n=m['n'], orig=m['orig'], thick=m['thick'], desc=m['desc']))
            rank = {'Axial': 0, 'Coronal': 1, 'Sagittal': 2}
            study['series'].sort(key=lambda s: ('localizer' in s['name'].lower(), rank.get(s['plane'], 3), s['name']))
        res.append(study)
        print(sid, name, len(study['series']), 'series', flush=True)
    json.dump(res, open(out, 'w'), ensure_ascii=False, indent=1)
    print(len(res), 'studies')


if __name__ == '__main__': main()
