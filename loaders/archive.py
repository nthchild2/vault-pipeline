#!/usr/bin/env python3
"""Keep the original files: in one zip that holds each of them once, or, for a person with no such zip, in verified zips, one per collection.

With sources.json's originals_zip set (one zip for everything, wherever it is kept):
  python3 -I archive.py add KIND LOAD DAY PATH [--keep]   put a given export's files in the zip (KIND: apple, cpap, cpap_earlier, fit; LOAD: its id in the
                                                            vault's loads; DAY: the export's date or the card's last night), then move PATH to the Trash
                                                            when it is inside the person's folder (--keep leaves it)
  python3 -I archive.py restore LOAD FOLDER               put a load's export back into a folder, with the paths it had
  python3 -I archive.py trash PATH                        move a given file to the Trash, when it is inside the person's folder
  python3 -I archive.py verify                            read every member back against the manifest

Without it:

  python3 -I archive.py            build every collection, then verify it (when some archived originals are gone, the archive keeps them and only new files are added)
  python3 -I archive.py NAME ...   build only the named collections; the others stay untouched
  python3 -I archive.py verify     re-verify existing archives against the manifest

Writes <originals>/archive/<collection>.zip and archive/manifest.json, in the folder of originals that sources.json names.
Each file's SHA-256 is recorded before zipping, and after zipping every member is read
back and compared. Nothing is deleted: removing an original stays a separate, manual step.
"""
import os, sys, json, shutil, zipfile, hashlib, subprocess, datetime as dt

ME = os.path.abspath(os.environ.get('VAULT_HOME') or os.path.dirname(os.path.dirname(os.path.abspath(__file__))))   # the person's folder
SRC = json.load(open(os.path.join(os.environ.get('VAULT_RECORD') or os.path.join(ME, 'record'), 'sources.json'), encoding='utf-8'))
HOME = os.path.expanduser(SRC['originals'])
OUT = os.path.join(HOME, 'archive')
# what goes into each archive, from the record's sources: a list of folders and files, or the loose files of given types at the top of the folder
def _collection(c):
    if 'loose_files' in c:
        ext = tuple(c['loose_files']); return {'what': c['what'], 'match': lambda rel: '/' not in rel and rel.lower().endswith(ext)}
    return {'what': c['what'], 'paths': c['paths']}
COLLECTIONS = {name: _collection(c) for name, c in (SRC.get('archive_collections') or {}).items()}
STORE = ('.zip', '.jpg', '.jpeg', '.png', '.opus', '.webp', '.msi', '.exe')

def files_for(c):
    if 'match' in c:
        return sorted(f for f in os.listdir(HOME) if os.path.isfile(os.path.join(HOME, f)) and c['match'](f))
    out = []
    for p in c['paths']:
        full = os.path.join(HOME, p)
        if os.path.isfile(full): out.append(p); continue
        for root, dirs, fs in os.walk(full):
            for f in fs:
                if f == '.DS_Store': continue
                out.append(os.path.relpath(os.path.join(root, f), HOME))
    return sorted(out)

def sha(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for b in iter(lambda: f.read(1 << 20), b''): h.update(b)
    return h.hexdigest()

def put(z, rel):
    """Write one original into an open zip, and return its manifest entry (hash taken from the file on disk)."""
    full = os.path.join(HOME, rel); st = os.stat(full)
    z.write(full, rel, compress_type=zipfile.ZIP_STORED if rel.lower().endswith(STORE) else zipfile.ZIP_DEFLATED, compresslevel=6)
    return {'path': rel, 'bytes': st.st_size, 'sha256': sha(full), 'modified': dt.datetime.fromtimestamp(st.st_mtime).isoformat(timespec='seconds')}

def build(only=()):
    os.makedirs(OUT, exist_ok=True)
    mp = os.path.join(OUT, 'manifest.json'); prev = json.load(open(mp)) if os.path.exists(mp) else {}; old = prev.get('collections', {})
    now = dt.datetime.now().isoformat(timespec='seconds')
    man = {**{k: v for k, v in prev.items() if k != 'verified'}, 'created': prev.get('created', now) if only else now, 'root': HOME, 'collections': {}}   # notes added to the manifest by hand (such as 'removed') carry over
    for name, c in COLLECTIONS.items():
        if only and name not in only:
            if name in old: man['collections'][name] = old[name]
            continue
        rels = files_for(c); entries = []
        gone = [e['path'] for e in old.get(name, {}).get('entries', []) if not os.path.exists(os.path.join(HOME, e['path']))]
        zp = os.path.join(OUT, name + '.zip')
        if gone:   # some originals were moved away after archiving: the archive is their only copy, so it keeps every member as it is, and only
            # files it doesn't hold yet are added, to a copy that replaces it once written (an archived file changed since is left as archived)
            have = {e['path'] for e in old[name]['entries']}; held = {(e['bytes'], e['sha256']) for e in old[name]['entries']}
            # a file moved inside the originals after archiving is already held under its old path: only files with new content are added
            new = [rel for rel in rels if rel not in have and (os.path.getsize(os.path.join(HOME, rel)), sha(os.path.join(HOME, rel))) not in held]
            if not new:
                man['collections'][name] = old[name]; print(f"{name}: {len(gone)} archived originals are no longer here, and nothing is new", flush=True); continue
            shutil.copy2(zp, zp + '.part'); entries = list(old[name]['entries'])
            with zipfile.ZipFile(zp + '.part', 'a', allowZip64=True) as z:
                entries += [put(z, rel) for rel in new]
            os.replace(zp + '.part', zp)
            man['collections'][name] = {**old[name], 'updated': now, 'files': len(entries), 'bytes': sum(e['bytes'] for e in entries), 'archive_bytes': os.path.getsize(zp), 'entries': entries}
            print(f"{name}: {len(gone)} archived originals are no longer here; kept them, added {len(new)} new files", flush=True); continue
        with zipfile.ZipFile(zp + '.part', 'w', allowZip64=True) as z:
            entries = [put(z, rel) for rel in rels]
        os.replace(zp + '.part', zp)
        man['collections'][name] = {'what': c['what'], 'created': now, 'archive': name + '.zip', 'files': len(entries), 'bytes': sum(e['bytes'] for e in entries), 'archive_bytes': os.path.getsize(zp), 'entries': entries}
        print(f"{name}: {len(entries)} files, {sum(e['bytes'] for e in entries)/1e6:.0f} MB -> {os.path.getsize(zp)/1e6:.0f} MB", flush=True)
    json.dump(man, open(os.path.join(OUT, 'manifest.json'), 'w'), ensure_ascii=False, indent=1)
    verify()

def verify():
    man = json.load(open(os.path.join(OUT, 'manifest.json'))); bad = 0
    for name, c in man['collections'].items():
        with zipfile.ZipFile(os.path.join(OUT, c['archive'])) as z:
            names = set(z.namelist()); miss = [e['path'] for e in c['entries'] if e['path'] not in names]
            for e in c['entries']:
                if e['path'] in miss: continue
                h = hashlib.sha256()
                with z.open(e['path']) as f:
                    for b in iter(lambda: f.read(1 << 20), b''): h.update(b)
                if h.hexdigest() != e['sha256']: bad += 1; print('MISMATCH', name, e['path'])
            bad += len(miss)
            print(f"{name}: {len(c['entries']) - len(miss)} of {len(c['entries'])} files present and identical" if not miss else f"{name}: MISSING {len(miss)}", flush=True)
    man['verified'] = dt.datetime.now().isoformat(timespec='seconds') if not bad else None
    json.dump(man, open(os.path.join(OUT, 'manifest.json'), 'w'), ensure_ascii=False, indent=1)
    print('ALL VERIFIED' if not bad else f'{bad} PROBLEMS')

# ---------------------------------------------------------------- one zip of originals
# When the record names a single zip (sources.json's originals_zip), every original the person gives goes into it once, and nothing else
# keeps originals: no collection zips, no copies in the person's folder. The zip's manifest.json lists each member with its size and SHA-256,
# the load that brought it and the collection it belongs to; a copy of the manifest is kept beside the record (originals-manifest.json), so
# the vault's list of archived files can be built without opening the zip, which may be in the cloud only.
ZIP = os.path.expanduser(SRC['originals_zip']) if SRC.get('originals_zip') else None
COPY = os.path.join(os.environ.get('VAULT_RECORD') or os.path.join(ME, 'record'), 'originals-manifest.json')
# where a given export's files go inside the zip, and the collection they are listed under
PLACE = {'scans': (None, 'imaging'), 'cpap': ('cpap/card/', 'cpap-card'), 'cpap_earlier': ('cpap/earlier/', 'cpap-earlier'), 'fit': ('google-fit/', 'google-fit'), 'apple': (None, 'apple-health')}


def manifest():
    """The zip's manifest, from the zip, or from the copy beside the record when the zip is not there yet; an empty one for a new zip."""
    if ZIP and os.path.exists(ZIP):
        with zipfile.ZipFile(ZIP) as z:
            if 'manifest.json' in z.namelist(): return json.loads(z.read('manifest.json'))
    if os.path.exists(COPY) and not (ZIP and os.path.exists(ZIP)): return json.load(open(COPY, encoding='utf-8'))
    return {'created': dt.datetime.now().isoformat(timespec='seconds'), 'what': 'Every original file, once. Paths are as they were inside originals/.', 'collections': {}, 'removed': [], 'loads': [], 'entries': []}


def given_files(path, kind, day):
    """(path inside the zip, a function that opens the file, modified time) for every file of a given export. A folder is taken as it is; an
    Apple Health export and a Google Takeout given as a zip are unpacked, so that the zip of originals holds files and not zips."""
    base = PLACE[kind][0] if PLACE[kind][0] is not None else f'imaging/{os.path.basename(os.path.normpath(path))}/' if kind == 'scans' else f'apple_health_export_{day}/'
    if kind == 'cpap_earlier':   # a copy of the daily summary, or a settings file in its SETTINGS-<date> folder, wherever in the given file it lies
        import re
        inner = lambda n: (re.search(r'((?:SETTINGS-[^/]+/)?[^/]+)$', n.replace(os.sep, '/')) or [None, os.path.basename(n)])[1]
        if os.path.isdir(path):
            for root, dirs, fs in os.walk(path):
                dirs.sort()
                for f in sorted(fs):
                    if f == '.DS_Store' or f.startswith('._'): continue
                    full = os.path.join(root, f)
                    yield base + inner(os.path.relpath(full, path)), (lambda full=full: open(full, 'rb')), dt.datetime.fromtimestamp(os.stat(full).st_mtime)
        else:
            z = zipfile.ZipFile(path)
            for i in z.infolist():
                if not i.is_dir(): yield base + inner(i.filename), (lambda i=i: z.open(i)), dt.datetime(*i.date_time)
        return
    if os.path.isdir(path):
        for root, dirs, fs in os.walk(path):
            dirs.sort()
            for f in sorted(fs):
                if f == '.DS_Store' or f.startswith('._'): continue
                full = os.path.join(root, f)
                yield base + os.path.relpath(full, path).replace(os.sep, '/'), (lambda full=full: open(full, 'rb')), dt.datetime.fromtimestamp(os.stat(full).st_mtime)
    elif zipfile.is_zipfile(path):
        z = zipfile.ZipFile(path); names = [i for i in z.infolist() if not i.is_dir()]
        top = os.path.commonprefix([i.filename for i in names]); top = top[:top.rfind('/') + 1] if kind in ('apple', 'cpap') else ''   # an export's own top folder gives way to ours
        for i in names:
            yield base + i.filename[len(top):], (lambda i=i: z.open(i)), dt.datetime(*i.date_time)
    else:
        yield base + os.path.basename(path), (lambda: open(path, 'rb')), dt.datetime.fromtimestamp(os.stat(path).st_mtime)


def dated(rel, day):
    """Where a later version of a file goes when the zip already holds another under its path: <folder>/earlier/<name>-<day><ext>."""
    folder, name = os.path.split(rel); stem, ext = os.path.splitext(name)
    return f'{folder}/earlier/{stem}-{day}{ext}' if folder else f'earlier/{stem}-{day}{ext}'


def add(path, kind, load, day, keep=False):
    """Put a given export's files into the zip. A file the zip holds with the same content under the same path is skipped; one whose content
    differs goes in under a dated path, with the path it had (as). The new members are read back against their SHA-256, the manifest is
    written into the zip and copied beside the record, and only then is the given file moved to the Trash, when it lies inside the person's
    folder and keep is not asked. Returns the entries added."""
    import warnings
    man = manifest(); held = {}
    for e in man['entries']: held.setdefault(e.get('as') or e['path'], set()).add(e['sha256'])
    names = {e['path'] for e in man['entries']}; new = []
    todo = []
    for rel, opener, modified in given_files(path, kind, day):
        with opener() as f: digest = sha_stream(f)
        if digest in held.get(rel, ()): continue
        todo.append((rel, opener, modified, digest))
    if todo:
        if not os.path.exists(ZIP) and man['entries']:   # the record's copy of the manifest says the zip holds files, and the zip is out of reach
            raise SystemExit(f'archive: {ZIP} is not there (a cloud folder that is not mounted?). Nothing was written and the given file was left where it is.')
        os.makedirs(os.path.dirname(ZIP), exist_ok=True); part = ZIP + '.part'
        if os.path.exists(part): os.remove(part)
        # the zip is the only copy of the originals, so it is never opened for writing itself: the new members go into a copy (a clone where
        # the disk can make one, so it costs no space), are read back there, and only then does the copy take the zip's place
        if os.path.exists(ZIP) and subprocess.run(['cp', '-c', ZIP, part], capture_output=True).returncode: shutil.copy2(ZIP, part)
        try:
            with warnings.catch_warnings():
                warnings.simplefilter('ignore')   # the manifest is written again under its own name; the last one written is the one read
                with zipfile.ZipFile(part, 'a', zipfile.ZIP_DEFLATED, compresslevel=6, allowZip64=True) as z:
                    for rel, opener, modified, digest in todo:
                        member = dated(rel, day) if rel in held else rel
                        while member in names: member = dated(member, day)
                        zi = zipfile.ZipInfo(member, date_time=modified.timetuple()[:6]); zi.external_attr = 0o644 << 16
                        zi.compress_type = zipfile.ZIP_STORED if member.lower().endswith(STORE) else zipfile.ZIP_DEFLATED; n = 0
                        with opener() as f, z.open(zi, 'w', force_zip64=True) as w:
                            for b in iter(lambda: f.read(1 << 20), b''): w.write(b); n += len(b)
                        e = {'path': member, 'bytes': n, 'sha256': digest, 'modified': modified.isoformat(timespec='seconds'), 'collection': PLACE[kind][1], 'load': load}
                        if member != rel: e['as'] = rel
                        new.append(e); names.add(member); held.setdefault(rel, set()).add(digest)
                    man['entries'] = sorted(man['entries'] + new, key=lambda e: e['path'])
                    man.setdefault('loads', []).append({'id': load, 'kind': kind, 'name': os.path.basename(os.path.normpath(path)), 'day': day, 'loaded': dt.datetime.now().isoformat(timespec='seconds')})
                    man.setdefault('collections', {}).setdefault(PLACE[kind][1], WHAT[kind])
                    man['files'] = len(man['entries']); man['bytes'] = sum(e['bytes'] for e in man['entries'])
                    z.writestr('manifest.json', json.dumps(man, ensure_ascii=False, indent=1))
            with zipfile.ZipFile(part) as z:   # read back what was just written, before it counts for anything
                for e in new:
                    if read_back(z, e) != e['sha256']: raise SystemExit(f"archive: {e['path']} does not read back as it was given. The zip was left as it was, and the given file where it is.")
            os.replace(part, ZIP)
        finally:
            if os.path.exists(part): os.remove(part)
        os.makedirs(os.path.dirname(COPY), exist_ok=True)
        json.dump(man, open(COPY, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    print(f'{os.path.basename(os.path.normpath(path))}: {len(new)} files added to {os.path.basename(ZIP)}', flush=True)
    if not keep: trash(path)
    return new


WHAT = {'scans': 'Scans as delivered (DICOM)', 'cpap': 'CPAP card copies', 'cpap_earlier': 'Earlier copies of the CPAP daily summary and settings', 'fit': 'Google Fit, from Google Takeouts', 'apple': 'Apple Health exports'}


def read_back(z, e):
    """The SHA-256 of a member as the zip gives it back."""
    with z.open(e['path']) as f: return sha_stream(f)


def sha_stream(f):
    h = hashlib.sha256()
    for b in iter(lambda: f.read(1 << 20), b''): h.update(b)
    return h.hexdigest()


def trash(path):
    """Move a given file to the Trash when it lies inside the person's folder. One given from elsewhere (a mounted card, a download) is left alone."""
    path = os.path.abspath(path)
    if os.path.commonpath([path, ME]) != ME or not os.path.exists(path): return False
    bin_ = os.path.join(os.path.expanduser('~'), '.Trash'); os.makedirs(bin_, exist_ok=True)
    name = os.path.basename(path); dst = os.path.join(bin_, name); k = 1
    while os.path.exists(dst): k += 1; dst = os.path.join(bin_, f'{name} {k}')
    shutil.move(path, dst); return True


def restore(load, folder):
    """Put back, into a folder, the export a load brought, with the paths it had: every file of its collection as it stood after that load.
    This is how a vault is built from nothing: each load restored in order and given to intake again."""
    man = manifest(); mine = next((l for l in man.get('loads', []) if l['id'] == load), None)
    if not mine: raise SystemExit(f'archive: the manifest lists no load {load}')
    col = PLACE[mine['kind']][1]; base = PLACE[mine['kind']][0] or (f"imaging/{mine['name']}/" if mine['kind'] == 'scans' else f"apple_health_export_{mine['day']}/"); latest = {}
    for e in man['entries']:
        if e.get('collection', col) != col or e.get('load', 0) > load or not (e.get('as') or e['path']).startswith(base): continue   # a member listed with no collection is told by where it lies
        was = e.get('as') or e['path']
        if was not in latest or e.get('load', 0) >= latest[was].get('load', 0): latest[was] = e
    with zipfile.ZipFile(ZIP) as z:
        for was, e in sorted(latest.items()):
            dst = os.path.join(folder, was); os.makedirs(os.path.dirname(dst), exist_ok=True)
            with z.open(e['path']) as a, open(dst, 'wb') as b: shutil.copyfileobj(a, b)
    print(f'load {load}: {len(latest)} files put back in {folder}', flush=True)


def verify_zip():
    man = manifest(); bad = 0
    with zipfile.ZipFile(ZIP) as z:
        names = set(z.namelist())
        for e in man['entries']:
            if e['path'] not in names: bad += 1; print('MISSING', e['path']); continue
            with z.open(e['path']) as f:
                if sha_stream(f) != e['sha256']: bad += 1; print('MISMATCH', e['path'])
    print(f"{len(man['entries']) - bad} of {len(man['entries'])} files present and identical")
    print('ALL VERIFIED' if not bad else f'{bad} PROBLEMS')
    return bad


if __name__ == '__main__':
    args = sys.argv[1:]
    if ZIP:   # one zip of originals
        if args[:1] == ['add'] and len([a for a in args if a != '--keep']) == 5:
            kind, load, day, path = [a for a in args[1:] if a != '--keep']; add(path, kind, int(load), day, keep='--keep' in args)
        elif args[:1] == ['trash'] and len(args) == 2: trash(args[1])
        elif args[:1] == ['restore'] and len(args) == 3: restore(int(args[1]), args[2])
        elif args == ['verify']: sys.exit(1 if verify_zip() else 0)
        else: raise SystemExit(__doc__)
    else: verify() if args == ['verify'] else build(tuple(args))
