#!/usr/bin/env python3
"""Archive the original files into verified zip files, one per collection.

  python3 -I archive.py            build every collection, then verify it (when some archived originals are gone, the archive keeps them and only new files are added)
  python3 -I archive.py NAME ...   build only the named collections; the others stay untouched
  python3 -I archive.py verify     re-verify existing archives against the manifest

Writes <originals>/archive/<collection>.zip and archive/manifest.json, in the folder of originals that sources.json names.
Each file's SHA-256 is recorded before zipping, and after zipping every member is read
back and compared. Nothing is deleted: removing an original stays a separate, manual step.
"""
import os, sys, json, shutil, zipfile, hashlib, datetime as dt

ME = os.path.abspath(os.environ.get('VAULT_HOME') or os.path.dirname(os.path.dirname(os.path.abspath(__file__))))   # the person's folder
SRC = json.load(open(os.path.join(os.environ.get('VAULT_RECORD') or os.path.join(ME, 'record'), 'sources.json'), encoding='utf-8'))
HOME = os.path.expanduser(SRC['originals'])
OUT = os.path.join(HOME, 'archive')
# what goes into each archive, from the record's sources: a list of folders and files, or the loose files of given types at the top of the folder
def _collection(c):
    if 'loose_files' in c:
        ext = tuple(c['loose_files']); return {'what': c['what'], 'match': lambda rel: '/' not in rel and rel.lower().endswith(ext)}
    return {'what': c['what'], 'paths': c['paths']}
COLLECTIONS = {name: _collection(c) for name, c in SRC['archive_collections'].items()}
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

if __name__ == '__main__':
    verify() if sys.argv[1:] == ['verify'] else build(tuple(sys.argv[1:]))
