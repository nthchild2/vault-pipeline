#!/usr/bin/env python3
"""Take a person's exports and build their vault, with nothing set up by hand.

  python3 -I loaders/intake.py <person folder> <file or folder> ... [--tz Area/City] [--quiet] [--json]
  python3 -I loaders/intake.py --check <file or folder> ...      say what each file is, as JSON, and build nothing

--json is for an app: the scripts' own output goes to stderr, and stdout holds one JSON answer, the result or {"error": …}
({"error": …, "needs": "tz"} when no time zone could be read). --check answers a list of {file, kind, label} or {file, kind: null, reason}.

Each file is recognised by what is inside it, not by its name:
- an Apple Health export: the zip the Health app makes ("Export All Health Data"), or its unpacked folder
- a ResMed CPAP card: a copy of the card, as a folder or a zip (STR.edf and DATALOG/)
- a Google Takeout that holds Google Fit (Takeout/Fit/)

The person's folder is made if it isn't there. Each file is kept as given in <person folder>/originals/, and only a CPAP card that arrives as a
zip is also unpacked there, since its files are read in place. The record's sources.json says where each one is; other record files are left
as they are, so a person's own record can sit beside their exports. Then the scripts in pipeline/, build2.py and build_db.py run with
VAULT_HOME set to the person's folder, which ends up holding the vault, health.sqlite. This repository's own folder is not written to.

The home time zone is the one the Apple Watch or iPhone named most often (HKTimeZone), or --tz. Nothing else is guessed: a file that is
none of the above is reported and left out.
"""
import os, sys, json, shutil, zipfile, subprocess, collections, re, datetime as dt

CODE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPTS = ['pipeline/ah/all.py', 'pipeline/ah/ecg.py', 'pipeline/ah/routes.py', 'pipeline/cpap/str.py', 'pipeline/cpap/full.py', 'pipeline/img/us2jpg.py']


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
    return None, None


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


NOT_ONE = 'not an Apple Health export, a CPAP card or a Google Takeout'


def describe(path):
    """What a file given to intake is, in words, without building anything: {file, kind, label} or {file, kind: None, reason}."""
    name = os.path.basename(os.path.normpath(path))
    if not os.path.exists(path): return dict(file=name, kind=None, reason='not found')
    try: kind, top = recognise(path)
    except (zipfile.BadZipFile, OSError) as e: return dict(file=name, kind=None, reason=f'could not be opened ({e})')
    if kind == 'apple': return dict(file=name, kind=kind, label=f'Apple Health export of {export_date(path, top)}')
    if kind == 'cpap': return dict(file=name, kind=kind, label='CPAP card')
    if kind == 'fit':
        if os.path.isdir(path): return dict(file=name, kind=None, reason='a Google Takeout folder; give it as the zip Takeout made')
        return dict(file=name, kind=kind, label='Google Fit, from a Google Takeout')
    return dict(file=name, kind=None, reason=NOT_ONE)


def keep(src, dst):
    """Copy a file or folder into the person's originals, unless the same name is already there."""
    if os.path.exists(dst): return False
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    (shutil.copytree if os.path.isdir(src) else shutil.copy2)(src, dst)
    return True


def intake(person, paths, tz=None, quiet=False, to_stderr=False):
    person = os.path.abspath(person); home = os.path.join(person, 'originals'); rec = os.path.join(person, 'record')
    os.makedirs(home, exist_ok=True); os.makedirs(rec, exist_ok=True)
    sp = os.path.join(rec, 'sources.json')
    src = json.load(open(sp, encoding='utf-8')) if os.path.exists(sp) else {}
    src['originals'] = home
    read, left_out, zone = [], [], None
    for p in paths:
        p = os.path.abspath(p); kind, top = recognise(p)
        if kind == 'apple':
            day = export_date(p, top)
            if os.path.isdir(p):
                name = f'apple_health_export_{day}'; keep(p if not top else os.path.join(p, top), os.path.join(home, name))
                src['apple_health'] = name; src.pop('apple_health_zip', None)
            else:
                name = f'apple-health-{day}.zip'; keep(p, os.path.join(home, name))
                # the zip is read in place; apple_health names the folder inside it, which is never unpacked
                src['apple_health'] = top or 'apple_health_export'; src['apple_health_zip'] = name
            zone = zone or home_zone(p, top)
            read.append(f'Apple Health export of {day}')
        elif kind == 'cpap':
            day = dt.date.today().isoformat()
            name = f'cpap-{day}'
            if os.path.isdir(p): keep(os.path.join(p, top) if top else p, os.path.join(home, name))
            else:
                keep(p, os.path.join(home, name + '.zip'))
                if not os.path.exists(os.path.join(home, name)):   # the card's files are read in place, so a zipped card is unpacked beside its zip
                    z = zipfile.ZipFile(p); pre = top + '/' if top else ''
                    for m in z.namelist():
                        if m.startswith(pre) and not m.endswith('/'):
                            out = os.path.join(home, name, m[len(pre):]); os.makedirs(os.path.dirname(out), exist_ok=True)
                            with z.open(m) as a, open(out, 'wb') as b: shutil.copyfileobj(a, b)
            src['cpap'] = name
            read.append('CPAP card')
        elif kind == 'fit':
            name = 'google-takeout-fit.zip'
            if os.path.isdir(p):
                left_out.append(f'{os.path.basename(p)}: a Google Takeout folder; give it as the zip Takeout made'); continue
            keep(p, os.path.join(home, name)); src['google_fit_zip'] = name
            read.append('Google Fit, from a Google Takeout')
        else:
            left_out.append(f'{os.path.basename(p)}: {NOT_ONE}')
    src['home_time_zone'] = tz or src.get('home_time_zone') or zone
    if not src['home_time_zone']:
        raise NoZone('No time zone could be read from the exports. Give the home time zone with --tz, for example --tz America/Mexico_City')
    json.dump(src, open(sp, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    env = {k: v for k, v in os.environ.items() if k not in ('VAULT_RECORD', 'VAULT_DB')}
    env['VAULT_HOME'] = person
    out = subprocess.DEVNULL if quiet else (sys.stderr if to_stderr else None)
    for script in SCRIPTS + ['pipeline/build2.py', 'loaders/build_db.py']:
        if not quiet: print(f'Running {script}', file=sys.stderr if to_stderr else sys.stdout, flush=True)
        subprocess.run([sys.executable, '-I', os.path.join(CODE, script)], env=env, cwd=person, check=True, stdout=out)
    return dict(vault=os.path.join(person, 'health.sqlite'), read=read, left_out=left_out, home_time_zone=src['home_time_zone'])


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
        except subprocess.CalledProcessError as e:
            print(json.dumps(dict(error=f'{os.path.relpath(e.cmd[2], CODE)} stopped with an error (exit {e.returncode}).'))); sys.exit(1)
        print(json.dumps(got, ensure_ascii=False)); sys.exit()
    got = intake(args[0], args[1:], tz, quiet)
    print('Read:', '; '.join(got['read']) or 'nothing')
    for x in got['left_out']: print('Left out:', x)
    print('Home time zone:', got['home_time_zone'])
    print(got['vault'])
