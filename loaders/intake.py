#!/usr/bin/env python3
"""Take a person's exports and build their vault, with nothing set up by hand.

  python3 -I loaders/intake.py <person folder> <file or folder> ... [--tz Area/City] [--quiet] [--json]
  python3 -I loaders/intake.py --check <file or folder> ...      say what each file is, as JSON, and build nothing

--json is for an app: the scripts' own output goes to stderr, and stdout holds one JSON answer, the result or {"error": …}
({"error": …, "needs": "tz"} when no time zone could be read). --check answers a list of {file, kind, label} or {file, kind: null, reason}.

Each file is recognised by what is inside it, not by its name:
- an Apple Health export: the zip the Health app makes ("Export All Health Data"), or its unpacked folder
- a ResMed CPAP card: a copy of the card, as a folder or a zip (STR.edf and DATALOG/). Given more than one, the card whose daily summary
  reaches the latest night is the one read; the others' daily summaries fill the nights it no longer holds
- earlier copies of a CPAP card's daily summary, as a folder or a zip (STR*.edf, with SETTINGS-<date>/ folders if kept): the machine keeps
  about 13 months of daily summaries, so these are the only record of older nights
- a Google Takeout that holds Google Fit (Takeout/Fit/)

The person's folder is made if it isn't there. Given a folder that already holds a vault, what is given is added to it: nights the vault
lacks from a card, a newer export in place of the one before with everything only the vault held kept, and nothing that was read earlier
needs to be on disk. Each file is read where it is. The run works on a copy of the vault and replaces the vault only when every step has
run: the loaders (build_db.py load), the summaries in pipeline/ worked out from the vault, build2.py and the record stages (build_db.py
record), all with VAULT_HOME set to the person's folder. A step that stops leaves the vault and the summaries as they were. What was given is
then kept in <person folder>/originals/. This repository's own folder is not written to.

The home time zone is the one the Apple Watch or iPhone named most often (HKTimeZone), or --tz. Nothing else is guessed: a file that is
none of the above is reported and left out.
"""
import os, sys, json, shutil, zipfile, subprocess, collections, re, datetime as dt

CODE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# in order. The exports go into the vault first; the summaries are worked out from the vault (spo2/agg.py matches the blood oxygen
# readings to what ah/all.py and cpap/full.py wrote); then the record is built from the summaries and loaded
STEPS = [('loaders/build_db.py', 'load'), ('pipeline/ah/all.py',), ('pipeline/ah/ecg.py',), ('pipeline/ah/routes.py',), ('pipeline/cpap/str.py',), ('pipeline/cpap/full.py',),
         ('pipeline/spo2/agg.py',), ('pipeline/img/scans.py',), ('pipeline/build2.py',), ('loaders/build_db.py', 'record')]


def members(path):
    """The names inside a zip, or the files inside a folder, relative to it."""
    if os.path.isdir(path):   # folders count too, written with a closing slash as a zip writes them: a new card's DATALOG can be empty
        return [os.path.relpath(os.path.join(r, f), path).replace(os.sep, '/') + end for r, ds, fs in os.walk(path) for names, end in ((fs, ''), (ds, '/')) for f in names]
    if zipfile.is_zipfile(path): return zipfile.ZipFile(path).namelist()
    return []


def recognise(path):
    """('apple' | 'cpap' | 'fit' | None, the folder inside where its files start)."""
    names = members(path)
    for n in sorted(names, key=len):
        if n == 'export.xml' or n.endswith('/export.xml'):
            return 'apple', n[:-len('export.xml')].rstrip('/')
    for n in sorted(names, key=len):
        if n == 'STR.edf' or n.endswith('/STR.edf'):
            top = n[:-len('STR.edf')].rstrip('/')
            if any(m.startswith((top + '/' if top else '') + 'DATALOG/') for m in names): return 'cpap', top
    if any('/Fit/' in n or n.startswith('Fit/') for n in names): return 'fit', ''
    if os.path.isdir(path) and is_dicom_folder(path): return 'scans', ''
    if any(STR_COPY.search(n) for n in names): return 'cpap_earlier', ''
    return None, None


# a copy of the card's daily summary file kept from an earlier reading (STR.edf, or STR-<date>.edf as the first vault names them),
# and the settings files kept beside one (SETTINGS-<date>/…)
STR_COPY = re.compile(r'(?:^|/)STR[^/]*\.edf$', re.I)
SETTINGS_COPY = re.compile(r'(?:^|/)(SETTINGS-[^/]+/[^/]+)$')


def is_dicom_folder(path, look=400):
    """Whether a folder holds DICOM files (a scan as a clinic's viewer hands it over): one of the first files found carries DICM at byte 128."""
    seen = 0
    for root, dirs, files in os.walk(path):
        dirs[:] = [d for d in dirs if not d.startswith('.')]
        for f in files:
            if f.startswith('.'): continue
            seen += 1
            try:
                with open(os.path.join(root, f), 'rb') as h: h.seek(128); head = h.read(4)
            except OSError: continue
            if head == b'DICM': return True
            if seen >= look: return False
    return False


def inner_bytes(path, inner, n=None):
    """The bytes of a file inside a folder or a zip (the first n of them)."""
    f = open(os.path.join(path, inner), 'rb') if os.path.isdir(path) else zipfile.ZipFile(path).open(inner)
    with f: return f.read(n) if n else f.read()


def str_nights(head):
    """(first night, last night) of a CPAP daily summary file, from its EDF header: the start date and one record a day."""
    try:
        d, m, y = (int(x) for x in head[168:176].decode('ascii').split('.')); n = int(head[236:244])
        first = dt.date(2000 + y, m, d); return first.isoformat(), (first + dt.timedelta(days=n - 1)).isoformat()
    except (ValueError, UnicodeDecodeError): return None


def card_nights(path, top):
    return str_nights(inner_bytes(path, (top + '/' if top else '') + 'STR.edf', 256))


def summary_copies(path):
    """The daily summary copies (with their nights) and settings files in a file of older CPAP copies."""
    names = members(path)
    strs = [(n, str_nights(inner_bytes(path, n, 256))) for n in names if STR_COPY.search(n)]
    return [s for s in strs if s[1]], [n for n in names if SETTINGS_COPY.search(n) and not n.endswith('/')]


def export_date(path, top):
    """The date the Health app wrote the export, from its ExportDate line, for naming the copy kept."""
    inner = (top + '/' if top else '') + 'export.xml'
    f = open(os.path.join(path, inner), 'rb') if os.path.isdir(path) else zipfile.ZipFile(path).open(inner)
    with f:
        head = f.read(200_000).decode('utf-8', 'replace')
    m = re.search(r'<ExportDate value="(\d{4}-\d{2}-\d{2})', head)
    return m.group(1) if m else dt.date.today().isoformat()


def home_zone(path, top):
    """The time zone the person's devices named most often, read from the export's HKTimeZone tags."""
    inner = (top + '/' if top else '') + 'export.xml'
    f = open(os.path.join(path, inner), 'rb') if os.path.isdir(path) else zipfile.ZipFile(path).open(inner)
    seen = collections.Counter()
    tag = re.compile(rb'key="HKTimeZone" value="([^"]+)"')
    with f:
        for line in f:
            if b'HKTimeZone' in line:
                for z in tag.findall(line): seen[z.decode()] += 1
    return seen.most_common(1)[0][0] if seen else None


NOT_ONE = 'not an Apple Health export, a CPAP card, a Google Takeout or a folder of scans (DICOM)'


def describe(path):
    """What a file given to intake is, in words, without building anything: {file, kind, label} or {file, kind: None, reason}."""
    name = os.path.basename(os.path.normpath(path))
    if not os.path.exists(path): return dict(file=name, kind=None, reason='not found')
    try: kind, top = recognise(path)
    except (zipfile.BadZipFile, OSError) as e: return dict(file=name, kind=None, reason=f'could not be opened ({e})')
    if kind == 'apple': return dict(file=name, kind=kind, label=f'Apple Health export of {export_date(path, top)}')
    if kind == 'cpap':
        nights = card_nights(path, top)
        return dict(file=name, kind=kind, label=f'CPAP card, nights to {nights[1]}' if nights else 'CPAP card')
    if kind == 'cpap_earlier':
        strs, _ = summary_copies(path)
        if not strs: return dict(file=name, kind=None, reason='holds CPAP summary files that could not be read')
        first, last = min(s[1][0] for s in strs), max(s[1][1] for s in strs)
        return dict(file=name, kind=kind, label=f'Earlier CPAP summaries ({len(strs)} {"copy" if len(strs) == 1 else "copies"}), nights {first} to {last}')
    if kind == 'scans': return dict(file=name, kind=kind, label='Scans (DICOM)')
    if kind == 'fit':
        if os.path.isdir(path): return dict(file=name, kind=None, reason='a Google Takeout folder; give it as the zip Takeout made')
        return dict(file=name, kind=kind, label='Google Fit, from a Google Takeout')
    return dict(file=name, kind=None, reason=NOT_ONE)


def unpacked(path, top, work, name):
    """A given folder as it is, or a given zip unpacked into the run's working folder: the loaders read a card's files in place."""
    if os.path.isdir(path): return os.path.join(path, top) if top else path
    out = os.path.join(work, name); pre = top + '/' if top else ''
    with zipfile.ZipFile(path) as z:
        for m in z.namelist():
            if m.startswith(pre) and not m.endswith('/'):
                dst = os.path.join(out, m[len(pre):]); os.makedirs(os.path.dirname(dst), exist_ok=True)
                with z.open(m) as a, open(dst, 'wb') as b: shutil.copyfileobj(a, b)
    return out


def copy_folders(path, work, name):
    """The folders of a file of earlier CPAP copies that hold a daily summary (STR*.edf), as folders the loader can read. The settings files
    kept beside a summary (SETTINGS-<date>/) are in the same folder."""
    root = unpacked(path, '', work, name)
    return sorted({os.path.dirname(os.path.join(root, n)) for n in members(root) if STR_COPY.search(n)})


def keep_given(home, kept):
    """Keep what was given in the person's own folder of originals, each under a name that says what it is. This is what happens to a given
    file when the person has no single zip of originals. Something already there under that name is left as it is."""
    for src, name in kept:
        stem, ext = (name, '') if os.path.isdir(src) else os.path.splitext(name); dst = os.path.join(home, name); k = 1
        while os.path.exists(dst) and not same_content(src, dst):   # another file of that name (a second Takeout, a card copied again): kept beside it
            k += 1; dst = os.path.join(home, f'{stem}-{k}{ext}')
        if os.path.exists(dst): continue   # this very file is already kept
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        (shutil.copytree if os.path.isdir(src) else shutil.copy2)(src, dst)


def same_content(a, b):
    """Whether two files, or two folders file by file, hold the same bytes."""
    import filecmp
    if os.path.isdir(a) != os.path.isdir(b): return False
    if not os.path.isdir(a): return filecmp.cmp(a, b, shallow=False)
    files = lambda top: sorted(os.path.relpath(os.path.join(r, f), top) for r, _, fs in os.walk(top) for f in fs if f != '.DS_Store')
    return files(a) == files(b) and all(filecmp.cmp(os.path.join(a, f), os.path.join(b, f), shallow=False) for f in files(a))


SUMMARIES = ('ah', 'cpap', 'spo2', 'img')   # the folders of pipeline/ the steps write to, beside the files at its top
OLD_KEYS = ('apple_health', 'apple_health_zip', 'cpap', 'cpap_earlier', 'google_fit_zip')   # where each export was, when the pipeline read them from the person's folder


def worked_out(pipe):
    """The worked-out files a run may rewrite, by their path inside pipeline/: the .json files at its top and in the summaries' folders."""
    return sorted(os.path.relpath(os.path.join(r, f), pipe) for r, _, fs in os.walk(pipe) for f in fs
                  if f.endswith('.json') and (r == pipe or os.path.relpath(r, pipe).split(os.sep)[0] in SUMMARIES)) if os.path.isdir(pipe) else []


def snapshot(pipe, to):
    """Copy those files aside, so that a run that fails can put them back. Returns their paths."""
    files = worked_out(pipe)
    for rel in files:
        os.makedirs(os.path.dirname(os.path.join(to, rel)), exist_ok=True); shutil.copy2(os.path.join(pipe, rel), os.path.join(to, rel))
    return files


def restore(pipe, saved, existed):
    """Put the worked-out files back as snapshot() found them: files a failed run wrote for the first time are removed."""
    for rel in worked_out(pipe):
        if rel not in existed: os.remove(os.path.join(pipe, rel))
    for rel in existed: shutil.copy2(os.path.join(saved, rel), os.path.join(pipe, rel))


class Busy(SystemExit):
    """Another run, or another writer of this person's record, is at work."""


class StepFailed(Exception):
    """A step of the build stopped. said is the last line it wrote before stopping, which names what was wrong."""
    def __init__(self, script, code, said): self.script, self.code, self.said = script, code, said


def intake(person, paths, tz=None, quiet=False, to_stderr=False):
    import fcntl
    person = os.path.abspath(person); home = os.path.join(person, 'originals'); rec = os.path.join(person, 'record'); pipe = os.path.join(person, 'pipeline')
    os.makedirs(rec, exist_ok=True)
    # one writer at a time: the lock is the one a document being added and an answer being saved hold on the record folder (pipeline/read/confirmed.py),
    # so they wait for a run to end, and a second run says so instead of working on the first one's copy
    lock = os.open(rec, os.O_RDONLY)
    try: fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError: os.close(lock); raise Busy('This vault is already being updated. Try again when that has finished.')
    try: return _intake(person, home, rec, pipe, paths, tz, quiet, to_stderr)
    finally: os.close(lock)


def _intake(person, home, rec, pipe, paths, tz, quiet, to_stderr):
    import sqlite3, tempfile
    sp = os.path.join(rec, 'sources.json')
    src = json.load(open(sp, encoding='utf-8')) if os.path.exists(sp) else {}
    src['originals'] = home
    for k in OLD_KEYS: src.pop(k, None)   # the vault holds what was read; no export is read from the person's folder any more
    read, left_out, zone, kept = [], [], None, []
    held_export = None   # the date of the Apple Health export the vault holds, if it holds one
    if os.path.exists(os.path.join(person, 'health.sqlite')):
        con = sqlite3.connect(f"file:{os.path.join(person, 'health.sqlite')}?mode=ro", uri=True)
        try: held_export = (con.execute("SELECT value FROM _about WHERE key='apple_export_date'").fetchone() or [None])[0]
        except sqlite3.OperationalError: pass
        con.close()
    apples, cards, copies, fits, scans = [], [], [], [], []
    for p in paths:
        p = os.path.abspath(p); kind, top = recognise(p)
        if kind == 'apple':
            day = export_date(p, top); zone = zone or home_zone(p, top)
            if held_export and day < held_export:   # it would put the vault back in time
                left_out.append(f'{os.path.basename(p)}: an Apple Health export of {day}, older than the one the vault holds ({held_export}); not loaded'); continue
            apples.append((day, p))
            kept.append((os.path.join(p, top) if os.path.isdir(p) and top else p, f'apple_health_export_{day}' if os.path.isdir(p) else f'apple-health-{day}.zip'))
            read.append(f'Apple Health export of {day}')
        elif kind == 'cpap':
            cards.append((p, top, card_nights(p, top) or (None, dt.date.today().isoformat())))
        elif kind == 'cpap_earlier':
            copies.append(p)
        elif kind == 'scans':
            scans.append(p); read.append(f'Scans, {os.path.basename(os.path.normpath(p))}')
        elif kind == 'fit':
            if os.path.isdir(p):
                left_out.append(f'{os.path.basename(p)}: a Google Takeout folder; give it as the zip Takeout made'); continue
            fits.append(p); kept.append((p, 'google-takeout-fit.zip')); read.append('Google Fit, from a Google Takeout')
        else:
            left_out.append(f'{os.path.basename(p)}: {NOT_ONE}')
    cards.sort(key=lambda c: c[2][1])   # oldest first: a later copy's daily summary replaces an earlier copy's
    for i, (p, top, (first, last)) in enumerate(cards):
        kept.append((os.path.join(p, top) if os.path.isdir(p) and top else p, f'cpap-{last}' + ('' if os.path.isdir(p) else '.zip')))
        read.append(f'CPAP card, nights to {last}' if i == len(cards) - 1 else f'An earlier CPAP card, nights to {last}')
    for p in copies:
        strs, _ = summary_copies(p); kept.append((p, 'cpap-earlier' if os.path.isdir(p) else os.path.basename(p)))
        read.append(f'Earlier CPAP summaries ({len(strs)})')
    today = dt.date.today().isoformat()
    # each given export as the one zip of originals takes it (loaders/archive.py): its kind, where it is, and the day it is known by
    archived = ([('apple', os.path.join(p, recognise(p)[1]) if os.path.isdir(p) and recognise(p)[1] else p, day) for day, p in sorted(apples)]
                + [('cpap', os.path.join(p, top) if os.path.isdir(p) and top else p, last) for p, top, (first, last) in cards]
                + [('cpap_earlier', p, max((s[1][1] for s in summary_copies(p)[0]), default=today)) for p in copies] + [('fit', p, today) for p in fits])
    src['home_time_zone'] = tz or src.get('home_time_zone') or zone
    if not src['home_time_zone']:
        raise NoZone('No time zone could be read from the exports. Give the home time zone with --tz, for example --tz America/Mexico_City')
    json.dump(src, open(sp, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)

    vault = os.path.join(person, 'health.sqlite'); loading = vault + '.loading'
    for f in (loading, loading + '-wal', loading + '-shm'):   # left by a run that was stopped
        if os.path.exists(f): os.remove(f)
    known = 0
    if os.path.exists(vault):   # the run works on a copy, and the vault is only replaced once every step has run
        a = sqlite3.connect(f'file:{vault}?mode=ro', uri=True); b = sqlite3.connect(loading)
        with b: a.backup(b)
        if b.execute("SELECT 1 FROM sqlite_master WHERE name='loads'").fetchone(): known = b.execute('SELECT coalesce(max(id), 0) FROM loads').fetchone()[0]
        a.close(); b.close()
    out = sys.stderr if to_stderr else sys.stdout
    with tempfile.TemporaryDirectory(prefix='intake-') as work:
        env = {k: v for k, v in os.environ.items() if k not in ('VAULT_RECORD', 'VAULT_DB', 'VAULT_LOADING') and not k.startswith('VAULT_GIVEN_')}
        env.update(VAULT_HOME=person, VAULT_LOADING=loading,   # the steps work on the copy; the name is one nothing else sets
                  
                   # what this run was given, for the loaders (loaders/build_db.py): exports oldest first, cards oldest first, and the folders of earlier summary copies
                   VAULT_GIVEN_APPLE=json.dumps([p for _, p in sorted(apples)]), VAULT_GIVEN_FIT=json.dumps(fits),
                   VAULT_GIVEN_CPAP=json.dumps([unpacked(p, top, work, f'card{i}') for i, (p, top, _) in enumerate(cards)]),
                   VAULT_GIVEN_CPAP_EARLIER=json.dumps([d for i, p in enumerate(copies) for d in copy_folders(p, work, f'copies{i}')]))
        saved = os.path.join(work, 'pipeline-before'); existed = snapshot(pipe, saved)
        fresh = []   # scan folders copied into the person's originals by this run, taken away again if it stops
        try:
            # a folder of scans is kept in the person's originals before anything reads it: the vault lists its files by their place there, and
            # previews and the 3D viewer read them from it later. One already there (the same files under that name) is used as it is
            imaging = os.path.join(home, 'imaging'); placed = []
            for p in scans:
                if os.path.commonpath([os.path.abspath(p), imaging]) == imaging: placed.append(os.path.abspath(p)); continue
                name = os.path.basename(os.path.normpath(p)); dst = os.path.join(imaging, name); k = 1
                while os.path.exists(dst) and not same_content(p, dst): k += 1; dst = os.path.join(imaging, f'{name}-{k}')
                if not os.path.exists(dst):
                    os.makedirs(imaging, exist_ok=True); shutil.copytree(p, dst, ignore=shutil.ignore_patterns('.DS_Store')); fresh.append(dst)
                placed.append(dst)
            env['VAULT_GIVEN_SCANS'] = json.dumps(placed)
            archived += [('scans', d, today) for d in placed]
            for script, *args in STEPS:
                if (script, *args) == STEPS[-1] and src.get('originals_zip'):   # the vault's copy holds what was given: into the zip, so the record stage lists it
                    con = sqlite3.connect(loading); latest = dict(con.execute('SELECT kind, max(id) FROM loads GROUP BY kind')); con.close()
                    for kind, path, day in archived:
                        r = subprocess.run([sys.executable, '-I', os.path.join(CODE, 'loaders', 'archive.py'), 'add', kind, str(latest.get(kind) or 0), day, path, '--keep'],
                                           env={k: v for k, v in env.items() if k != 'VAULT_LOADING'}, cwd=person, stdout=subprocess.DEVNULL if quiet else out, stderr=subprocess.PIPE, text=True)
                        if r.returncode: raise StepFailed('loaders/archive.py', r.returncode, ((r.stderr or '').strip().splitlines() or [''])[-1])
                if not quiet: print(f'Running {script}', *args, file=out, flush=True)
                r = subprocess.run([sys.executable, '-I', os.path.join(CODE, script), *args], env=env, cwd=person, stdout=subprocess.DEVNULL if quiet else out, stderr=subprocess.PIPE, text=True)
                if r.stderr and not quiet: print(r.stderr, end='', file=sys.stderr, flush=True)
                if r.returncode:
                    said = [l for l in (r.stderr or '').strip().splitlines() if l.strip()]
                    raise StepFailed(script, r.returncode, said[-1].strip() if said else '')
            con = sqlite3.connect(loading)
            added = {k: dict(first=a, last=b, rows=n) for k, a, b, n in con.execute('SELECT kind, min(first), max(last), sum(added) FROM loads WHERE id > ? AND sha256 IS NOT NULL GROUP BY kind', (known,))}   # (a load with no hash was written for what the vault already held)
            con.execute('PRAGMA wal_checkpoint(TRUNCATE)'); con.close()
        except BaseException:   # the vault was never touched; the working copy and the summaries the run rewrote go back to what they were
            for d in fresh: shutil.rmtree(d, ignore_errors=True)   # the copies this run made of scan folders given from elsewhere
            for f in (loading, loading + '-wal', loading + '-shm'):
                if os.path.exists(f): os.remove(f)
            restore(pipe, saved, existed)
            raise
        if os.path.exists(vault):   # nothing of the old vault's write-ahead log may be read into the new file
            old = sqlite3.connect(vault)
            try: old.execute('PRAGMA wal_checkpoint(TRUNCATE)')
            except sqlite3.OperationalError: pass
            old.close()
            for f in (vault + '-wal', vault + '-shm'):
                if os.path.exists(f): os.remove(f)
        os.replace(loading, vault)
        for f in (loading + '-wal', loading + '-shm'):
            if os.path.exists(f): os.remove(f)
        if src.get('originals_zip'):   # in the zip and verified there: what lies inside the person's folder goes to the Trash
            for kind, path, day in archived:
                if kind == 'scans': continue   # the scans stay in the person's originals: previews and the 3D viewer read them
                subprocess.run([sys.executable, '-I', os.path.join(CODE, 'loaders', 'archive.py'), 'trash', path], env={k: v for k, v in env.items() if k != 'VAULT_LOADING'}, cwd=person, stdout=subprocess.DEVNULL)
        else: keep_given(home, kept)   # only once the vault holds what was given
    return dict(vault=vault, read=read, left_out=left_out, home_time_zone=src['home_time_zone'], added=added)


class NoZone(SystemExit):
    """No home time zone: none was given and no export named one."""


if __name__ == '__main__':
    args = sys.argv[1:]; tz = None; quiet = '--quiet' in args; as_json = '--json' in args
    args = [a for a in args if a not in ('--quiet', '--json')]
    if args[:1] == ['--check']:
        print(json.dumps([describe(os.path.abspath(p)) for p in args[1:]], ensure_ascii=False)); sys.exit()
    if '--tz' in args: i = args.index('--tz'); tz = args[i + 1]; del args[i:i + 2]
    if not args: raise SystemExit(__doc__)
    if as_json:
        try: got = intake(args[0], args[1:], tz, quiet, to_stderr=True)
        except NoZone as e: print(json.dumps(dict(error=str(e.code), needs='tz'))); sys.exit(2)
        except Busy as e: print(json.dumps(dict(error=str(e.code)))); sys.exit(1)
        except StepFailed as e:
            print(json.dumps(dict(error=e.said or f'{e.script} stopped with an error (exit {e.code}).', step=e.script), ensure_ascii=False)); sys.exit(1)
        print(json.dumps(got, ensure_ascii=False)); sys.exit()
    try: got = intake(args[0], args[1:], tz, quiet)
    except StepFailed as e: raise SystemExit(f'{e.script} stopped (exit {e.code}): {e.said}\nNothing was changed.')
    print('Read:', '; '.join(got['read']) or 'nothing')
    for x in got['left_out']: print('Left out:', x)
    for kind, x in got['added'].items(): print('Added:', kind, x['first'], 'to', x['last'])
    print('Home time zone:', got['home_time_zone'])
    print(got['vault'])
